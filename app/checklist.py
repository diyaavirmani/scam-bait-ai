"""A projection of a committed case. Only the orchestrator can act or close an investigation."""
from __future__ import annotations

import re
from typing import Literal, TypedDict

from app.evidence import SUPPORTED
from app.extraction.money import amount_revisions, amounts
from app.orchestrator.intent import Intent, PROTECTED, clarification_needed

Status = Literal["established", "pending", "needs_review", "unavailable"]


class Objective(TypedDict):
    id: str
    status: Status
    observation: str
    message_ids: list[int]
    evidence_ids: list[int]


_CATEGORIES = {
    "authority": r"digital arrest|police|court order|arrest order|money laundering|inspector|विभाग|अधिकारी|vibhag|adhikari|सीबीआई|पुलिस|गिरफ्तार",
    "job": r"recruit|interview|registration fee|hiring|placement|shortlist|employment|offer letter|vacancy|bharti|काम के लिए|job\b|naukri|नौकरी|भर्ती|इंटरव्यू",
    "investment": r"invest(?!igat)|trading|guarantee.{0,12}return|portfolio|profit|assured returns?|munafa|मुनाफे|निवेश|मुनाफा|ट्रेडिंग",
    "courier": r"parcel|courier|customs|shipment|delivery|डिलीवरी|पार्सल|कूरियर",
    "reward": r"lottery|jackpot|reward|inaam|prize|लॉटरी|इनाम",
    "loan": r"loan|ऋण|लोन",
    "marketplace": r"marketplace|buyer|seller|खरीदार",
    "support": r"technical support|tech support|remote access|तकनीकी सहायता",
    "banking": r"\bkyc\b|bank|account verification|card verification|khata|खात|बैंक|केवाईसी",
}
_IDENTITY = (
    r"\b(?:our bank|from .{0,32}bank|bank (?:officer|agent|staff|representative|manager)|authority|"
    r"police|government|customs|inspector|courier|recruiter|employer|hiring for|placement cell|"
    r"(?:main|hum) .{0,30}(?:se (?:bol|baat)|adhikari)|i(?:'m| am) (?:a |the )?.{0,22}(?:officer|manager|agent))\b"
    r"|बैंक से|अधिकारी|पुलिस|सरकार|कूरियर|विभाग से|कार्यालय से")
_PAYMENT = (
    r"\b(?:pay\b|asked (?:me )?for (?=₹|\d|money|cash|inr|rs|(?:a )?(?:fee|payment|deposit))|"
    r"want (?:a |the )?(?:fee|payment)|send (?:money|(?:a |the )?(?:refundable )?(?:registration )?fee|rs|inr|(?=₹|\d))|"
    r"deposit\b|transfer\b|(?:processing|registration|advance|verification|joining|service) (?:fee|charge)|"
    r"(?:fee|penalty|fine|commission|postage) (?:first|to me|den|bhar|bhej)|(?:bhej(?:o|na|iye)|jama kar\w*|bharo|chukao)\b)"
    r"|भेज(?:ें|ो|ना)|जमा कर|शुल्क|भुगतान कर|मांग|माँग|फीस|राशि दे|रकम दे")
_ACTION = (_PAYMENT + r"|\b(?:update|verify|share|click|install|download|call back|follow the link|"
           r"open the|confirm your|buy|recharge|scan|kharid|batao|kholo)\b|खोलें|अपडेट|साझा|इंस्टॉल|बताइ|खरीद")
_METHODS = {"UPI": r"\bupi\b|यूपीआई", "Card": r"card payment|by card|कार्ड से", "Wallet": r"wallet|वॉलेट",
            "Bank transfer": r"bank (?:transfer|ke zariye)|neft|imps|rtgs|बैंक ट्रांसफर",
            "Crypto": r"crypto|usdt|bitcoin", "Voucher": r"voucher|gift card|वाउचर",
            "Cheque": r"cheque|चेक से", "Cash": r"(?:in cash|cash payment|nakad|नकद)"}
_PRESSURE = (r"immediat|urgent|suspend|frozen|block|arrest|do not tell|guarantee|only one|limited time|"
             r"within .{1,9} minutes|next .{1,9} minutes|abhi|turant|warna|तुरंत|अभी|वरना|धमकी|बंद|गिरफ्तार")
# Describe a warning sign, separately from ownership or confirmation of an identifier.
_WARNING = (r"\b(?:otp|pin|cvv)\b.{0,20}(?:send|share|bhej|bata)|(?:share|send|tell me).{0,25}\b(?:otp|pin|cvv)\b"
            r"|personal (?:account|wallet|commission)|directly to me|guaranteed? (?:returns?|profit)|advance fee"
            r"|(?:पिन|ओटीपी).{0,16}(?:दें|बता|भेज)|निजी खात")
_HUMAN = (r"\b(?:human|senior|real|live) (?:review|person|agent|officer|representative)|speak to (?:a |an )?"
          r"(?:person|someone|supervisor)|किसी अधिकारी से|इंसान से|senior se baat")
_DISAVOW = (r"\b(?:i(?:'m| am) not (?:a |the |from )|actually i (?:do not|don't) work|"
            r"(?:office|bank|company|cell) se nahi|i never asked|ignore (?:that|the) (?:fee|demand))"
            r"|से नहीं बोल|ने नहीं माँग|कोई शुल्क नहीं")
_DECLINE = re.compile(r"\b(?:i (?:don't|do not) know|no more details|can't remember|rather not|won't share|prefer not|no more information|not comfortable|pata nahi|nahi bata)\b|पता नहीं|नहीं बताना", re.I)
_EXCLUDE = re.compile(r"reward|prize|salary|balance|return of|lottery|cashback|इनाम|वेतन|बैलेंस", re.I)
_STOP = {"sender_stop", "opt_out", "sms_stop", "telegram_stop", "consent_withdrawn", "consent_denied"}


def clarification_available(messages: list[dict]) -> bool:
    """One unanswered clarification is enough, also after reload."""
    return not any(("?" in m["text"] if m["role"] == "persona" else _DECLINE.search(m["text"]))
                   for m in messages)


def _action(case, purpose, mandatory, messages, enough):
    """Recommend communication only. A review flag can outlive a conversation."""
    if case.get("completion_reason") in _STOP:
        return "stop_processing"
    if case["status"] == "closed" or case.get("imported") or case["conversation_mode"] in ("closed", "wrap_up"):
        return "conclude_investigation"
    if case.get("review_status") == "rejected_by_reviewer":
        return "observe"
    if mandatory:
        return "request_human_review"
    if case.get("victim_report") or purpose in PROTECTED:
        return "provide_verification_guidance" if purpose == Intent.VERIFY else "provide_assistance"
    if enough:
        return "conclude_investigation"
    if case["conversation_mode"] == "automated_observation" or purpose in (Intent.ORDINARY, Intent.ADVERT):
        return "observe"
    if case["conversation_mode"] == "persona" and purpose == Intent.ATTEMPT:
        return "continue_authorised_investigation"
    if (case["conversation_mode"] in ("neutral", "clarification") and purpose == Intent.UNKNOWN
            and case.get("review_status", "unreviewed") == "unreviewed"
            and clarification_available(messages) and clarification_needed(messages)):
        return "request_clarification"
    return "await_more_context"


def evaluate(case: dict, messages: list[dict], records: list[dict], participant: dict | None) -> dict:
    """Scope every reference to the sender and this case, including after review and correction."""
    messages = [m for m in messages if m.get("case_id", case["id"]) == case["id"]]
    lines = {m["id"]: m["text"] for m in messages if m["role"] == "scammer"
             and not (case.get("completed_at") and m.get("ts", "") > case["completed_at"])}
    supported = participant if participant and participant["message_id"] in lines else {}
    purpose = supported.get("intent", Intent.UNKNOWN)
    items: list[Objective] = []

    def add(key, ids=(), text="", state: Status | None = None, evidence=()):
        refs = list(dict.fromkeys(i for i in ids if i in lines))
        items.append({"id": key, "message_ids": refs, "evidence_ids": sorted(set(evidence)),
                      "observation": text, "status": state or ("established" if refs else "pending")})

    def find(pattern):
        return [mid for mid, line in lines.items() if re.search(pattern, line, re.I)]

    records = [r for r in records if r.get("case_id", case["id"]) == case["id"]]
    conflicts = find(_DISAVOW)
    escalations = find(_HUMAN)
    mandatory = (case.get("review_status") == "more_info_required" or bool(conflicts or escalations)
                 or any(r["category"] in ("ambiguous", "conflicting") for r in records))
    review = mandatory or case.get("fraud_assessment") == "needs_review" or any(
        r["category"] == "unverified" for r in records)
    enough = False
    add("intent", [supported.get("message_id")], state="pending" if purpose == Intent.UNKNOWN else "established")
    category = None
    if purpose in PROTECTED or purpose == Intent.ATTEMPT:
        category, refs = next(((k, matches) for k, pattern in _CATEGORIES.items() if (matches := find(pattern))),
                              (None, []))
        add("category", refs, category or "Unknown")
        request, pressure = find(_ACTION), find(_PRESSURE)
        if purpose == Intent.ATTEMPT or purpose == Intent.VERIFY or find(_IDENTITY):
            identities = find(_IDENTITY)
            add("identity", identities, "Affiliation mentioned, unverified" if identities else "",
                "unavailable" if not identities and any(_DECLINE.search(s) for s in lines.values()) else None)
        add("request", request, "Action mentioned" if request else "")
        if purpose == Intent.ATTEMPT or pressure:
            add("pressure", pressure, "Possible urgency or pressure" if pressure else "")
        eligible = [r for r in records if r["category"] in SUPPORTED and r["grounded"] and not r.get("superseded_by")
                    and r.get("case_id", case["id"]) == case["id"] and r.get("message_id") in lines]
        indicators = [r for r in eligible if r["kind"] not in ("name", "amount", "ifsc")]
        warnings = [i for i in find(_WARNING) if not re.search(r"never|do not|don't|नहीं", lines[i], re.I)]
        if purpose == Intent.ATTEMPT or indicators or warnings:
            sources = [mid for r in indicators for mid in
                       [r["message_id"], *(source["message_id"] for source in r.get("sources", []))]]
            add("indicators", [*sources, *warnings],
                "Supplied details, ownership unknown" if indicators else "Warning sign mentioned" if warnings else "",
                evidence=[i for r in indicators for i in r["intel_ids"]])

        demand = [i for i in find(_PAYMENT) if not _EXCLUDE.search(lines[i])
                  and not re.search(r"\b(?:not|never|failed|didn't|haven't|no need to)\b|नहीं", lines[i], re.I)]
        transaction = supported.get("transaction") if supported.get("transaction_message_id") in lines else None
        if demand or purpose == Intent.ATTEMPT:
            values = {r["value"]: r["message_id"] for r in eligible if r["kind"] == "amount"}
            # Protected reports intentionally have no suspect-intel rows.
            if purpose in PROTECTED:
                blocked = {r["value"] for r in records if r["kind"] == "amount" and r not in eligible}
                for mid, line in lines.items():
                    for value, _ in amounts(line):
                        if value not in blocked:
                            values.setdefault(value, mid)
            for _, old, _ in amount_revisions(list(lines.values())):
                values.pop(old, None)
            amounts_in_context = {v: i for v, i in values.items() if not _EXCLUDE.search(lines[i]) and (i in demand or (demand and
                                  re.search(r"^(?:actually|correction|the amount|of |₹|rs\.?)", lines[i], re.I)))}
            add("financial_demand", [*demand, *amounts_in_context.values()],
                ", ".join(amounts_in_context) or ("Amount unspecified" if demand else ""),
                evidence=[i for r in eligible if r["kind"] == "amount" and r["value"] in amounts_in_context
                          for i in r["intel_ids"]])
        methods = {k: matches for k, pattern in _METHODS.items() if (matches := find(pattern))}
        if methods or (demand and purpose == Intent.ATTEMPT and category != "banking"):
            add("payment_method", [mid for refs in methods.values() for mid in refs], ", ".join(methods))
        if purpose in PROTECTED and (purpose != Intent.VERIFY or transaction):
            if transaction in ("possible_harm", "uncertain"):
                review = True
            add("harm", [supported.get("transaction_message_id")] if transaction else [],
                transaction or "No harm disclosed", "needs_review" if transaction in ("possible_harm", "uncertain") else None)
        if purpose in PROTECTED or any(r["category"] == "unverified" for r in records):
            add("support", [i for item in items[1:] for i in item["message_ids"]])
        # Recommend ending contact once the request and how to fulfil it are clear.
        # Only completion.decide can close the investigation or schedule a report.
        enough = bool(purpose == Intent.ATTEMPT and demand and methods and len(set(
            [*demand, *(i for ids in methods.values() for i in ids)])) > 1 and
            (category or pressure or indicators))
        if conflicts:
            for item in items:
                if item["id"] in ("identity", "financial_demand") and item["message_ids"]:
                    item.update(status="needs_review", observation="Conflicting statements",
                                message_ids=list(dict.fromkeys(item["message_ids"] + conflicts)))
    elif purpose == Intent.UNKNOWN and lines:
        add("category")
        add("request")
    elif purpose in (Intent.ORDINARY, Intent.ADVERT):
        enough = bool(find(r"no (?:further )?action (?:is )?required|no reply (?:is )?needed|सूचना मात्र"))
    if review:
        add("review", [*conflicts, *escalations], text="Review needed", state="needs_review")
    add("outcome", text=case.get("completion_reason") or "In progress",
        state="established" if case["status"] == "closed" else "pending")
    return {"category": category, "objectives": items, "review": review,
            "next_action": _action(case, purpose, mandatory, messages, enough),
            "established": sum(x["status"] == "established" for x in items), "applicable": len(items)}
