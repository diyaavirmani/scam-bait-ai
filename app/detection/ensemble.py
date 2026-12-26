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
    dec = await decisions_verdict(decision_context(window), case_id)
    return contextualize(adjudicate(None, dec, 0.0, load_config()), window)


_PROTECTIVE = re.compile(
    r"\b(?:never|don't|do not|won't|will not|no need to|not required to)\b[^.!?।\n]{0,55}"
    r"\b(?:share|ask|give|pay|send|accept|click|provide|password|pin|cvv|otp)\b"
    r"|\b(?:original payment method|back of your card|home branch|official app|"
    r"nahi pooch\w*|nahi karwata)\b|नहीं (?:माँग|मांग|करवा)|होम ब्रांच", re.I)
_ACTION = re.compile(
    r"https?://|www\.|\w+@\w+|\b(?:install|download|transfer now|verify now|immediately|apk|forward|ignore the|ignore kijiye|giraftaar|secrecy)\b|"
    r"\b(?:send|tell|share|give|read|pay|provide)\s+(?:me|us|your|the|₹|\d)|भेजें|बताइए", re.I)


def contextualize(fv: FinalVerdict, window: list[dict]) -> FinalVerdict:
    """A protective notice contradicting a fraud verdict is a reason for review, never an allowlist."""
    if fv.verdict != "scam":
        return fv
    # An old security warning is not evidence against a later demand. A preceding
    # link or explicit instruction still matters when assessing a new disclaimer.
    latest = _latest_scammer_text(window)
    if _PROTECTIVE.search(latest) and not any(
            _ACTION.search(t["text"]) for t in window if t["role"] == "scammer"):
        return fv.model_copy(update={"verdict": "unknown", "reason_code": "conflicting_context",
                                     "decided_by": "none", "scam_type": "unknown"})
    return fv
