"""A projection of a committed case. Only the orchestrator can act or close an investigation."""
from __future__ import annotations

import re
from typing import Literal, TypedDict

from app.evidence import SUPPORTED
from app.extraction.money import amount_corrections, amounts
from app.orchestrator.intent import Intent, PROTECTED

Status = Literal["established", "pending", "needs_review", "unavailable"]


class Objective(TypedDict):
    id: str
    status: Status
    observation: str
    message_ids: list[int]
    evidence_ids: list[int]


_CATEGORIES = {
    "authority": r"digital arrest|police|court order|arrest order|money laundering|सीबीआई|पुलिस|गिरफ्तार",
    "job": r"recruit|interview|registration fee|hiring|job\b|naukri|नौकरी|भर्ती|इंटरव्यू",
    "investment": r"invest|trading|guarantee.{0,12}return|portfolio|निवेश|मुनाफा|ट्रेडिंग",
    "courier": r"parcel|courier|customs|पार्सल|कूरियर",
    "reward": r"lottery|jackpot|prize|लॉटरी|इनाम",
    "loan": r"loan|ऋण|लोन",
    "marketplace": r"marketplace|buyer|seller|खरीदार",
    "support": r"technical support|tech support|remote access|तकनीकी सहायता",
    "banking": r"\bkyc\b|bank|account verification|खात|बैंक|केवाईसी",
}
_IDENTITY = r"\bbank\b|authority|police|government|customs|courier|recruiter|employer|hiring for|बैंक|पुलिस|सरकार|कूरियर"
_PAYMENT = r"\b(?:pay|asked (?:me )?for|want (?:a |the )?(?:fee|payment)|send money|send (?:a |the )?(?:refundable )?(?:registration )?fee|deposit|transfer|processing fee|registration fee|bhejo|jama)\b|भेजें|जमा करें|शुल्क|भुगतान करें|मांग"
_ACTION = _PAYMENT + r"|update|verify|share|click|install|download|call back|follow the link|खोलें|अपडेट|साझा|इंस्टॉल"
_METHODS = {"UPI": r"\bupi\b|यूपीआई", "Card": r"card payment|by card|कार्ड से", "Wallet": r"wallet|वॉलेट",
            "Bank transfer": r"bank transfer|neft|imps|rtgs|बैंक ट्रांसफर", "Crypto": r"crypto|usdt|bitcoin"}
_PRESSURE = r"immediat|urgent|suspend|frozen|block|arrest|do not tell|guarantee|only one|limited time|abhi|turant|तुरंत|अभी|बंद|गिरफ्तार"
_DECLINE = re.compile(r"\b(?:i (?:don't|do not) know|no more details|can't remember|rather not|won't share|pata nahi)\b|पता नहीं|नहीं बताना", re.I)
_EXCLUDE = re.compile(r"reward|prize|salary|balance|return of|lottery|cashback|इनाम|वेतन|बैलेंस", re.I)
_STOP = {"sender_stop", "opt_out", "sms_stop", "telegram_stop", "consent_withdrawn", "consent_denied"}


def clarification_available(messages: list[dict]) -> bool:
    """One unanswered clarification is enough, also after reload."""
    return not any(("?" in m["text"] if m["role"] == "persona" else _DECLINE.search(m["text"]))
                   for m in messages)


def _action(case, purpose, review, messages):
    if case.get("completion_reason") in _STOP:
        return "stop_processing"
    if case["status"] == "closed" or case.get("imported") or case["conversation_mode"] in ("closed", "wrap_up"):
        return "conclude_investigation"
    if case.get("review_status") == "rejected_by_reviewer":
        return "observe"
    if case.get("victim_report") or purpose in PROTECTED:
        return "provide_verification_guidance" if purpose == Intent.VERIFY else "provide_assistance"
    if review:
        return "request_human_review"
    if case["conversation_mode"] == "automated_observation" or purpose in (Intent.ORDINARY, Intent.ADVERT):
        return "observe"
    if case["conversation_mode"] == "persona" and purpose == Intent.ATTEMPT:
        return "continue_authorised_investigation"
    if case["conversation_mode"] == "clarification" and clarification_available(messages):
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

    review = case.get("review_status") == "more_info_required" or case.get("fraud_assessment") == "needs_review"
    review |= any(r["category"] in ("ambiguous", "conflicting", "unverified") for r in records)
    add("intent", [supported.get("message_id")], state="pending" if purpose == Intent.UNKNOWN else "established")
    category = None
    if purpose in PROTECTED or purpose == Intent.ATTEMPT:
        category, refs = next(((k, matches) for k, pattern in _CATEGORIES.items() if (matches := find(pattern))),
                              (None, []))
        add("category", refs, category or "Unknown")
        request, pressure = find(_ACTION), find(_PRESSURE)
        if purpose in (Intent.ATTEMPT, Intent.REPORT, Intent.VERIFY):
            identities = find(_IDENTITY)
            add("identity", identities, "Affiliation mentioned, unverified" if identities else "",
                "unavailable" if not identities and any(_DECLINE.search(s) for s in lines.values()) else None)
            add("request", request, "Action mentioned" if request else "")
            add("pressure", pressure, "Possible urgency or pressure" if pressure else "")
        eligible = [r for r in records if r["category"] in SUPPORTED and r["grounded"] and not r.get("superseded_by")
                    and r.get("case_id", case["id"]) == case["id"] and r.get("message_id") in lines]
        indicators = [r for r in eligible if r["kind"] not in ("name", "amount", "ifsc")]
        if purpose == Intent.ATTEMPT or indicators:
            add("indicators", [r["message_id"] for r in indicators],
                "Supplied details, ownership unknown" if indicators else "",
                evidence=[i for r in indicators for i in r["intel_ids"]])

        demand = [i for i in find(_PAYMENT) if not _EXCLUDE.search(lines[i])
                  and not re.search(r"\b(?:not|never|failed|didn't|haven't|no need to)\b|नहीं", lines[i], re.I)]
        transaction = supported.get("transaction")
        if demand or purpose == Intent.ATTEMPT:
            values = {r["value"]: r["message_id"] for r in eligible if r["kind"] == "amount"}
            # Protected reports intentionally have no suspect-intel rows.
            if purpose in PROTECTED:
                blocked = {r["value"] for r in records if r["kind"] == "amount" and r not in eligible}
                for mid, line in lines.items():
                    for value, _ in amounts(line):
                        if value not in blocked:
                            values.setdefault(value, mid)
            for _, old, _ in amount_corrections(list(lines.values())):
                values.pop(old, None)
            amounts_in_context = {v: i for v, i in values.items() if not _EXCLUDE.search(lines[i]) and (i in demand or (demand and
                                  re.search(r"^(?:actually|correction|the amount|of |₹|rs\.?)", lines[i], re.I)))}
            add("financial_demand", [*demand, *amounts_in_context.values()],
                ", ".join(amounts_in_context) or ("Amount unspecified" if demand else ""),
                evidence=[i for r in eligible if r["kind"] == "amount" and r["value"] in amounts_in_context
                          for i in r["intel_ids"]])
        methods = {k: matches for k, pattern in _METHODS.items() if (matches := find(pattern))}
        if demand or methods:
            add("payment_method", [mid for refs in methods.values() for mid in refs], ", ".join(methods))
        if purpose in PROTECTED:
            if transaction in ("possible_harm", "uncertain"):
                review = True
            add("harm", [supported.get("transaction_message_id")] if transaction else [],
                transaction or "No harm disclosed", "needs_review" if transaction in ("possible_harm", "uncertain") else None)
        add("support", [i for item in items[1:] for i in item["message_ids"]])
    if review or purpose in PROTECTED or purpose == Intent.ATTEMPT:
        add("review", text="Review needed" if review else "No current review flag",
            state="needs_review" if review else "established")
    add("outcome", text=case.get("completion_reason") or "In progress",
        state="established" if case["status"] == "closed" else "pending")
    return {"category": category, "objectives": items, "review": review,
            "next_action": _action(case, purpose, review, messages),
            "established": sum(x["status"] == "established" for x in items), "applicable": len(items)}
