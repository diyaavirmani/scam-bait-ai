"""Conditional two-provider detection. Keep combine as the original E2 scoring primitive."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path
from typing import Awaitable, Callable, Optional

from app.detection.decisions import decisions_status, decisions_verdict
from app.detection.flag import cerebras_flag
from app.detection.prefilter import prefilter
from app.models import MAX_TEXT_CHARS, FinalVerdict, Verdict
from app.runtime import is_offline_demo

log = logging.getLogger(__name__)

DEFAULTS = {"rule": "E2", "lo": 0.2, "hi": 0.8, "decisions_threshold": 0.5}
REGEX_FAST_SCAM = 0.6  # fast stage only, Cerebras down: regex score at or above this says scam
REPO_ROOT = Path(__file__).resolve().parents[2]
_cfg_cache: dict[str, dict] = {}


def load_config(path: str = "config/ensemble.json") -> dict:
    if path in _cfg_cache:
        return _cfg_cache[path]
    p = Path(path)
    if not p.is_absolute() and not p.exists():
        p = REPO_ROOT / path
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(p.read_text()))
    except (OSError, ValueError) as e:
        log.warning("ensemble config %s not read (%s); using defaults", path, type(e).__name__)
    _cfg_cache[path] = cfg
    return cfg


def _ok(v: Optional[Verdict]) -> bool:
    return v is not None and v.available and v.p_scam is not None and 0 <= v.p_scam <= 1


def _known(x: Optional[str]) -> bool:
    return bool(x) and x not in ("unknown", "not_a_scam", "other")  # "other" only when nothing more specific


def combine(cerebras: Optional[Verdict], decisions: Optional[Verdict], regex_score: float, cfg: dict,
            *, stage: str = "final") -> FinalVerdict:
    """E2: Cerebras decides when p <= lo or p >= hi; Decisions decides the band; errors -> unknown, never not_scam."""
    lo, hi = float(cfg.get("lo", DEFAULTS["lo"])), float(cfg.get("hi", DEFAULTS["hi"]))
    dt = float(cfg.get("decisions_threshold", DEFAULTS["decisions_threshold"]))
    c_ok, d_ok = _ok(cerebras), _ok(decisions)
    p_c = cerebras.p_scam if c_ok else None
    p_d = decisions.p_scam if d_ok else None

    if c_ok and p_c <= lo:
        verdict, by = "not_scam", "cerebras"
    elif c_ok and p_c >= hi:
        verdict, by = "scam", "cerebras"
    elif c_ok and d_ok:
        verdict, by = ("scam" if p_d >= dt else "not_scam"), "decisions"
    elif c_ok:
        verdict, by = ("scam" if p_c >= 0.5 else "not_scam"), "cerebras_band"
    elif d_ok:
        verdict, by = ("scam" if p_d >= dt else "not_scam"), "decisions"
    elif stage == "fast" and regex_score >= REGEX_FAST_SCAM:
        verdict, by = "scam", "regex"
    else:
        verdict, by = "unknown", "none"

    if verdict == "scam":
        if c_ok and _known(cerebras.scam_type):
            scam_type = cerebras.scam_type
        elif d_ok and _known(decisions.scam_type):
            scam_type = decisions.scam_type
        else:
            scam_type = "other"
    elif verdict == "not_scam":
        scam_type = "not_a_scam"
    else:
        scam_type = "unknown"

    first, second = (decisions, cerebras) if by == "decisions" else (cerebras, decisions)
    risk = "unknown"
    for v in (first, second):
        if _ok(v) and v.risk and v.risk != "unknown":
            risk = v.risk
            break

    dec_available = decisions.available if decisions is not None else bool(decisions_status()["available"])
    return FinalVerdict(verdict=verdict, stage=stage, p_cerebras=p_c, p_decisions=p_d, scam_type=scam_type,
                        risk=risk, decisions_available=dec_available, decided_by=by)


def _latest_scammer_text(window: list[dict]) -> str:
    for turn in reversed(window or []):
        if turn.get("role", "scammer") == "scammer":
            return str(turn.get("text", ""))
    return ""


def decision_context(history: list[dict]) -> list[dict]:
    """Keep the opening claim and the last turns. Never promote assistant text to sender evidence."""
    turns = [m for m in history if m.get("role") in ("scammer", "persona")]
    if not turns:
        return []
    opening = next((i for i, m in enumerate(turns) if m["role"] == "scammer"), 0)
    latest = next((i for i in reversed(range(len(turns))) if turns[i]["role"] == "scammer"), 0)
    keep = sorted({opening, latest, *range(max(0, len(turns) - 6), len(turns))})
    return [{"role": turns[i]["role"], "text": str(turns[i].get("text", ""))[:MAX_TEXT_CHARS if i == latest else 600]}
            for i in keep]


# Requests involving a sensitive action or reported speech warrant a parallel second opinion,
# including when the first model might label them benign. Never decide fraud from this cue.
_SENSITIVE = re.compile(
    r"\b(?:paid|pay|transfer|send|asked|forwarded|got|received|help|advi[sc]e|genuine|"
    r"fraud|scam|card|deposit|password|pin|bank|kyc|fee|blocked|urgent|paise|pa[iy]sa|kya|bhejo)\b"
    r"|₹|भेज|मदद|पैसे|खाता|बैंक|कॉल|पुलिस|खतरा|फ्रॉड", re.I)


def requires_opinion(window: list[dict]) -> bool:
    return any(prefilter(t["text"])["hits"] or _SENSITIVE.search(t["text"])
               for t in window if t["role"] == "scammer")


def adjudicate(c: Optional[Verdict], d: Optional[Verdict], regex_score: float, cfg: dict) -> FinalVerdict:
    """Use E2 for supported results. Preserve independent scores and abstain on material conflict.
    Scores near either side of the midpoint provide insufficient direction without stronger support.
    These are operating rules, not calibrated probabilities.
    """
    result = combine(c, d, regex_score, cfg)
    pc, pd = result.p_cerebras, result.p_decisions
    if d is not None:
        result.p_assistance, result.p_insufficient = d.p_assistance, d.p_insufficient
    if (result.p_assistance or 0) >= cfg["hi"]:
        reason = "possible_assistance"
    elif pc is None and pd is None:
        reason = "detector_unavailable"
    elif (result.p_insufficient or 0) >= cfg["hi"]:
        reason = "insufficient_context"
    elif pc is not None and pd is not None and (pc >= .5) != (pd >= cfg["decisions_threshold"]):
        reason = "provider_disagreement"
    elif all(p is None or .35 <= p <= .65 for p in (pc, pd)):
        reason = "insufficient_context"
    else:
        result.reason_code = "agreement" if None not in (pc, pd) else "single_provider"
        return result
    return result.model_copy(update={"verdict": "unknown", "scam_type": "unknown", "decided_by": "none",
                                     "reason_code": reason})


async def detect_opening(window: list[dict], case_id: str,
                         on_fast: Optional[Callable[[FinalVerdict], Awaitable[None]]] = None) -> FinalVerdict:
    """Parallel on sensitive material. Only skip the second check on a low-risk, strong negative."""
    window = decision_context(window)
    if is_offline_demo():
        return _offline_assessment(window)
    cfg = load_config()
    regex_score = prefilter(_latest_scammer_text(window))["score"]
    second = asyncio.create_task(decisions_verdict(window, case_id)) if requires_opinion(window) else None
    try:
        cer = await cerebras_flag(window, case_id)
        if second is None and (not _ok(cer) or cer.p_scam > cfg["lo"] or cer.risk in ("high", "critical")):
            second = asyncio.create_task(decisions_verdict(window, case_id))
        if on_fast is not None:
            fast = combine(cer, None, regex_score, cfg, stage="fast")
            try:
                await on_fast(contextualize(fast, window))
            except Exception:
                log.exception("on_fast callback failed")
        result = adjudicate(cer, await second if second else None, regex_score, cfg)
        if second is None:
            result.reason_code = "low_risk_primary"
        return contextualize(result, window)
    finally:
        if second is not None and not second.done():
            second.cancel()
            await asyncio.gather(second, return_exceptions=True)


async def recheck(window: list[dict], case_id: str) -> FinalVerdict:
    """A single Decisions estimate, including uncertainty on the per-utterance voice path."""
    if is_offline_demo():
        return _offline_assessment(decision_context(window))
    dec = await decisions_verdict(decision_context(window), case_id)
    return contextualize(adjudicate(None, dec, 0.0, load_config()), window)


_PROTECTIVE = re.compile(
    r"\b(?:never|don't|do not|won't|will not|no need to|not required to)\b[^.!?।\n]{0,55}"
    r"\b(?:share|ask|give|pay|send|accept|click|provide|password|pin|cvv|otp)\b"
    r"|\b(?:login details|passwords?|credentials|pin|otp) (?:nahi chahiye|nahi maang|not (?:needed|required))\b"
    r"|\b(?:original payment method|back of your card|home branch|official app|"
    r"nahi pooch\w*|nahi karwata)\b|नहीं (?:माँग|मांग|करवा)|होम ब्रांच", re.I)
_ACTION = re.compile(
    r"https?://|www\.|\w+@\w+|\b(?:install|download|transfer now|verify now|immediately|apk|forward|ignore the|ignore kijiye|giraftaar|secrecy)\b|"
    r"\b(?:send|tell|share|give|read|pay|provide)\s+(?:me|us|your|the|₹|\d)|भेजें|बताइए", re.I)


# Impersonal receipts and routine account notices are frequently confused with
# demands. Require a financial subject AND a completed or scheduled event. A
# link, request, new destination or threat anywhere defeats this interpretation.
_ACCOUNT = re.compile(
    r"\b(?:payment|autopay|transaction|statement|transfer|account|balance|bill|invoice|emi|refund|deposit|"
    r"subscription|renewal|order|khata|khate|bhugtan)\b|भुगतान|लेनदेन|खात[ेा]|रसीद|शेष|बिल|किस्त", re.I)
_STATUS = re.compile(
    r"\b(?:debited|credited|declined|processed|refunded|reversed|received|scheduled|successful|"
    r"(?:is|was|has been) (?:due|ready|completed|paid|approved)|due (?:on|date)|debit ho|jama ho|"
    r"credit ho|safal|ho (?:gaya|gayi|chuki)|credited to|debit hua|debit hui|kat gaye)\b|जमा (?:हुई|हुआ|हो)|कट गए|सफल|प्राप्त हुआ|देय तिथि", re.I)
_HAZARD = re.compile(
    r"https?://|www\.|[\w.-]+@[\w.-]+|\b(?:click|call me|open the link|tap|dial|forward|install|download|"
    r"reply with|verify now|confirm your|validate|upload|block(?:ed)?|suspend\w*|arrest|fine|urgent payment|"
    r"pay\b(?!ment)|transfer (?:to|me|us|now|₹)|send|share|tell me|give me|deposit now|bhej\w*|karo|"
    r"jama kar\w*)\b|भेज|बताइ|जमा कर|क्लिक|गिरफ्तार|भरें|भुगतान कर", re.I)
_LEVERAGE = re.compile(
    r"\b(?:guarantee[d]?|unlock|release fee|advance fee|security deposit|refundable deposit|registration fee|"
    r"risk free|no interview|without interview|arrest|seize|secret|fir|warna|nahi to[h]?|pehle|"
    r"keep (?:this|it) between us|personal (?:account|upi)|double your|upfront)\b|निजी खात|गिरफ्तार|जेल|नहीं तो|चुपचाप|पहले|गारंटी|तभी", re.I)
_SECRET = re.compile(r"\b(?:otp|pin|cvv|password|one time code)\b|ओटीपी|पासवर्ड|पिन", re.I)
_ROUTINE = re.compile(
    r"\b(?:statement|receipt|credit|debit|transaction|reminder|invoice|instalment|balance|utr|txn|khate?)\b"
    r"|सफल|बकाया|लेनदेन|शेष|रसीद|निकासी|जमा|क्रेडिट|डेबिट", re.I)
_REFERENCE = re.compile(
    r"\b(?:no action|reference|ref|ending|due on|for your records|do not reply|autopay|balance|available|"
    r"credited|debited|no need|no payment|jama hui|kat gaye)\b|किसी कार्रवाई|उपलब्ध|शेष|संदर्भ|अंतिम तिथि", re.I)


# Distinguish advice to disengage from a demand made by the sender. An
# opening alone can pause engagement, but cannot authenticate an institution.
_UNSAFE_ROUTE = re.compile(
    r"https?://|www\.|\w+@\w+|\b\d{8,}\b|\b(?:install|download|forward|click|upload|scan the|"
    r"pay now|transfer now|verify now|immediately|ignore the|ignore kijiye|send money|"
    r"bhejo|batao|jama karo|share your|tell me|give me|send me|read out|enter your|qr code|gift card|upi|cvv is)\b"
    r"|भेजें|बताइए|क्लिक|जमा कर|ट्रांसफर कर", re.I)


def _service_context(turns: list[str]) -> str:
    """Return an abstention or a corroborated informational message, never a sender trust flag."""
    body = "\n".join(turns).casefold()
    # A tracking reference plus a customs status alone has no requested
    # payment route. Defer so that the next turn is actually evaluated.
    if (len(turns) == 1 and re.search(r"\b(?:awb|tracking)\s*(?:no\.?|number|id|#)?\s*\d", body)
            and re.search(r"\b(?:customs|import duty)\b", body)
            and not (_UNSAFE_ROUTE.search(body) or _ACTION.search(body)
                     or re.search(r"\b(?:call|pay|send|urgent|arrest|police|transfer|otp|pin|verify)\b", body))):
        return "conflicting_context"
    # A delivery option with a receipt contradicts a link-only demand but
    # cannot authenticate the supplied payment destination. Keep it for review.
    if (re.search(r"\b(?:shipment|delivery|parcel)\b", body) and "https://" in body
            and re.search(r"\b(?:cash on delivery|against an official receipt)\b", body)
            and re.search(r"never ask for payment to a personal", body)
            and not re.search(r"@|\b(?:otp|pin|install|download|immediately|password|cvv)\b", body)):
        return "conflicting_context"
    if _UNSAFE_ROUTE.search(body):
        return ""
    # Strip only specific negative statements before checking for a separate demand.
    active = re.sub(r"\b(?:never ask you to pay|do not need to share|will not ask for|never ask for|"
                    r"will never ask you to pay|do not share|we will send the bank reference)\b", "", body)
    if re.search(r"\b(?:send|tell|share|give|read|pay|provide|transfer|submit|confirm|type|enter)\s+"
                 r"(?:me|us|your|the|this|a|otp|pin|to|via|into|on|password|code)\b|(?:pay|send|transfer)\s+(?:₹|rs\.?|\d)|"
                 r"(?:otp|pin|password|code)\s+(?:do|bata|bhej)|(?:पिन|ओटीपी) (?:दें|बता)", active):
        return ""

    def has(pattern: str) -> bool:
        return bool(re.search(pattern, body))

    warning = has(r"\b(?:fraud|scam)\b|फ्रॉड|धोखाधड़ी") and has(
        r"hang up|cut the call|call kaat|कॉल काट|फोन काट")
    refund = has(r"\brefund\b") and has(r"original (?:payment method|account|card)") and has(
        r"\b(?:initiated|processed|issued)\b")
    branch = has(r"\bkyc\b|केवाईसी") and has(r"home branch|branch in person|होम ब्रांच")
    card = has(r"\b(?:debit|credit) card\b") and has(r"\btransaction\b") and has(
        r"\b(?:stopped|blocked|rok diya)\b")
    utility = has(r"\b(?:bill|payment reminder)\b") and has(r"\b(?:overdue|written notice)\b")
    if not (warning or refund or branch or card or utility):
        return ""
    # A repeated opening or a stale disclaimer cannot settle a new request.
    last = turns[-1].casefold().strip()
    prior = {line.casefold().strip() for line in turns[:-1]}
    if not prior or last in prior:
        return "conflicting_context"
    corroborated = (
        warning and re.search(r"\breport\b|रिपोर्ट", last) and has(r"arrest|अरेस्ट|गिरफ़्तार")
        or refund and has(r"do not need to share|no (?:details|action) (?:(?:is|are) )?required")
        and re.search(r"no (?:details|action)|do not need to share|bank reference|check with your bank", last)
        or branch and re.search(r"never ask for|नहीं (?:माँग|मांग)", last)
        or card and has(r"will not ask|nahi pooch") and re.search(r"back of your card|card ke peeche", last)
        or utility and has(r"collection cent(?:re|er)") and "never ask you to pay" in last
    )
    if not corroborated:
        return "conflicting_context"
    from app.orchestrator.intent import sensitive_demand

    for line in active.splitlines():
        # Negated payment advice can coexist with a real demand in another clause.
        line = re.sub(r"\b(?:transfer|payment|pay) (?:nahi|nahin) (?:karwata|karna|karein)\b", "", line)
        if sensitive_demand(line):
            return ""
    return "ordinary_context"


def contextualize(fv: FinalVerdict, window: list[dict]) -> FinalVerdict:
    """Resolve weak estimates and protective context, retaining both original scores.
    A missing detector, a strong disagreement and a request for assistance stay unresolved.
    """
    turns = [t["text"] for t in decision_context(window) if t["role"] == "scammer"]
    if not turns or fv.reason_code in ("possible_assistance", "detector_unavailable") or (fv.p_insufficient or 0) >= .65:
        return fv
    latest, context = turns[-1], "\n".join(turns)
    if fv.verdict == "scam":
        reason = _service_context(turns)
        if reason == "ordinary_context":
            return fv.model_copy(update={"verdict": "not_scam", "scam_type": "not_a_scam", "risk": "unknown",
                                         "decided_by": "context", "reason_code": reason})
        if reason:
            return fv.model_copy(update={"verdict": "unknown", "scam_type": "unknown",
                                         "decided_by": "none", "reason_code": reason})
    scores = [p for p in (fv.p_cerebras, fv.p_decisions) if p is not None]
    if scores and not (min(scores) < .35 and max(scores) > .65):
        receipt = (_ACCOUNT.search(latest) and _STATUS.search(latest) or
                   _ROUTINE.search(latest) and _REFERENCE.search(latest) and re.search(r"\d", latest))
        if (receipt and not _HAZARD.search(context) and not _LEVERAGE.search(context)
                and min(scores) <= .65 and not _SECRET.search(context)):
            return fv.model_copy(update={"verdict": "not_scam", "scam_type": "not_a_scam", "risk": "unknown",
                                         "decided_by": "context", "reason_code": "transaction_status"})
        # Weak scores alone prove nothing. A separate observable directive
        # can resolve an abstention, never override a conclusive negative.
        if fv.verdict == "unknown" and fv.reason_code == "insufficient_context":
            from app.orchestrator import intent
            prior = "\n".join(turns[:-1])
            signal = intent.interpret(latest, prior)
            if not (signal.reported or signal.kind):
                own = intent.sender_words(latest)
                if (not re.search(r"\b(?:i['’]ll|we (?:will|can)|must not|should not|not to|should i|can i)\b", own)
                        and intent.sensitive_demand(own, prior.casefold())):
                    return fv.model_copy(update={"verdict": "scam", "scam_type": "other", "risk": "unknown",
                                                 "decided_by": "context", "reason_code": "sensitive_demand"})
                if (signal.intent in (intent.Intent.ORDINARY, intent.Intent.ADVERT) and not signal.risk
                        and not (_HAZARD.search(context) or _SECRET.search(context) or _LEVERAGE.search(context))
                        and not any(prefilter(t)["hits"] for t in turns)):
                    return fv.model_copy(update={"verdict": "not_scam", "scam_type": "not_a_scam", "risk": "unknown",
                                                 "decided_by": "context", "reason_code": "ordinary_context"})
    if fv.verdict == "scam" and _PROTECTIVE.search(latest) and not _ACTION.search(context):
        return fv.model_copy(update={"verdict": "unknown", "reason_code": "conflicting_context",
                                     "decided_by": "none", "scam_type": "unknown"})
    return fv


def _offline_assessment(window: list[dict]) -> FinalVerdict:
    """Only sender text can support a local assessment. No provider estimates or probabilities."""
    from app.orchestrator import intent

    turns = [t["text"] for t in window if t["role"] == "scammer"]
    context = "\n".join(turns)
    neutral = FinalVerdict(verdict="unknown", stage="final", decided_by="offline_rules",
                           decisions_available=False, reason_code="insufficient_context")
    for index, text in enumerate(turns):
        signal = intent.interpret(text, "\n".join(turns[:index]))
        hits = set(prefilter(text)["hits"])
        if signal.intent != intent.Intent.ATTEMPT or signal.reported or _PROTECTIVE.search(text):
            continue
        sensitive = hits & {"credential_ask", "remote_access", "guaranteed_returns"}
        pressure = hits & {"threat", "urgency", "hinglish_urgency"} or _LEVERAGE.search(context)
        demand = hits & {"payment_ask", "kyc", "install_ask", "link", "upi"}
        if sensitive or (demand and pressure) or intent.sensitive_demand(text.casefold(), "\n".join(turns[:index]).casefold()):
            return neutral.model_copy(update={"verdict": "scam", "scam_type": "other",
                                              "reason_code": "sensitive_demand"})
    # A low or zero prefilter score never establishes legitimacy.
    receipt = any(_ACCOUNT.search(t) and _STATUS.search(t) and (_REFERENCE.search(t) or re.search(r"\d", t))
                  for t in turns)
    if receipt and not (_HAZARD.search(context) or _LEVERAGE.search(context) or _SECRET.search(context)):
        return neutral.model_copy(update={"verdict": "not_scam", "scam_type": "not_a_scam",
                                          "reason_code": "transaction_status"})
    return neutral
