"""Deterministic case facts. Monetary expressions are sender claims, never verified transactions.

A mention keeps its source even when another mention has the same amount. A correction can
supersede the interpretation or the amount. Neither a sum nor an inferred loss is computed.
"""
from __future__ import annotations

import re

from app.checklist import evaluate
from app.evidence import SUPPORTED, is_suspect_case
from app.extraction.money import amount_corrections, amounts, normalise_amount
from app.guidance import _QUOTED

_BOUNDARY = re.compile(r"[,;.!?।\n]|\b(?:and|then|while|but|aur|lekin)\b|लेकिन|और", re.I)
_FAILURE = re.compile(r"\b(?:fail(?:ed|ure)?|declined|reversed|cancelled|did(?:n't| not) go through)\b|विफल|फेल|असफल")
_NEGATION = re.compile(r"\b(?:not|never|no (?:money|payment|need)|\w+n't|nahi[n]?|nhi)\b|नहीं")
_ATTEMPT = re.compile(r"\b(?:attempt(?:ed)?|tried|trying|koshish|pending|initiated)\b|कोशिश|प्रयास|लंबित")
_PAID = re.compile(
    r"\b(?:i|we|my \w+) (?:(?:have|has|had|just|already|also|actually) ){0,3}(?:paid|sent|wired|transferred|deposited)\b"
    r"|\b(?:debited|deducted) from (?:my|our)\b|\b(?:my|our) account was debited\b"
    r"|\b(?:maine|mene|humne|papa ne|mummy ne).{0,50}(?:bhej di|de di|kar di|kr di|bhar di|transfer ki|pay ki)"
    r"|(?:मैंने|हमने|पापा ने|माँ ने).{0,50}(?:भेज दि|दे दि|कर दि|चुका दि|भर दि)|(?:मेरे|पैसे).{0,30}कट गए")
_DOUBT = re.compile(r"\b(?:if|whether|maybe|might|may|perhaps|unsure|uncertain|not sure|said|says|quoted|forwarded|"
                    r"should i|can i|i will|i'll|will i|i would|i need to|shayad|agar)\b|शायद|अगर|यदि")
_CUES = {
    "balance": r"\bbalance\b|बैलेंस|शेष राशि",
    "return": r"\b(?:returns?|profit|refund|earn|yield|interest)\b|मुनाफा|रिटर्न",
    "reward": r"\b(?:prize|reward|won|win|lottery|salary|cashback|bonus|jackpot|receive|pay you|send you)\b|इनाम|वेतन",
    "requested": r"\b(?:pay(?! you)|send(?! you)|transfer|deposit|fees?|fine|charge|invest|demanded|"
                 r"ask(?:ed|ing)? (?:me )?for|bhejo|jama)\b|भेजें|भेजो|भेजने के लिए कहा|जमा करें|शुल्क|भुगतान करें|मांग",
}
_CUE = re.compile("|".join(f"(?P<{name}>{pattern})" for name, pattern in _CUES.items()))
_MONEY = re.compile(r"\b(?:payment|transaction|transfer\w*|pay|paid|money|funds|deposit|fees?|paise|rupees)\b"
                    r"|भुगतान|ट्रांजैक्शन|पैस|रुपये")


def _role(before: str, after: str, quoted: bool) -> str:
    """Use local words on either side of one whole expression. Default to no attribution."""
    left, right = _BOUNDARY.split(before)[-1], _BOUNDARY.split(after, 1)[0]
    text = (left + " " + right).casefold().replace("’", "'")
    uncertain = _DOUBT.search(text) or after.startswith("?")
    if _FAILURE.search(text) and not uncertain:
        if re.search(r"\b(?:not|never|didn't) fail", text):
            return "unverified"
        return "failed"
    if _NEGATION.search(text) and not uncertain:
        return "negated"
    if _ATTEMPT.search(text) and not uncertain:
        return "attempted"
    if _PAID.search(text):
        if quoted or uncertain or re.search(r"\b(?:to )?you\b", text):
            return "unverified"
        return "reported_paid"
    if uncertain and not re.search(r"\b(?:asked|told|says|said|forwarded|quoted)\b", text):
        return "unverified"
    cues = list(_CUE.finditer(left.casefold()))
    hint = cues[-1] if cues else _CUE.search(right.casefold())
    return hint.lastgroup if hint else "unverified"


def _mentions(message: dict) -> list[dict]:
    text, mid = message["text"], message["id"]
    found = list(amounts(text))
    rows = []
    quotes = _QUOTED.finditer(text)
    quote = next(quotes, None)
    for i, (value, (start, end)) in enumerate(found):
        before = text[found[i - 1][1][1] if i else 0:start][-100:]
        after = text[end:found[i + 1][1][0] if i + 1 < len(found) else None][:100]
        while quote and quote.end() <= start:
            quote = next(quotes, None)
        quoted = bool(quote and quote.start() <= start)
        role = _role(before, after, quoted)
        if role in ("reported_paid", "attempted") and _FAILURE.search(after.casefold()) and not (
                _DOUBT.search(after.casefold()) or _NEGATION.search(after.casefold())):
            role = "failed"
        rows.append({"value": value, "role": role, "message_id": mid, "span": [start, end]})
    if not found:
        # An explicit denial or failed payment can correct an earlier claim without repeating a sum.
        line = _QUOTED.sub("", text).strip(" .!।").casefold()
        if _MONEY.search(line):
            role = _role(line, "", False)
            if role in ("negated", "failed", "attempted", "reported_paid", "requested"):
                rows.append({"value": None, "role": role, "message_id": mid, "span": None})
    return rows


def _financial(senders: list[dict], records: list[dict], active: list[dict], participant: dict) -> list[dict]:
    by_value = {normalise_amount(r["value"]): r for r in active if r["kind"] == "amount"}
    blocked = {normalise_amount(r["value"]) for r in records if r["kind"] == "amount"
               and (r["category"] not in SUPPORTED or r.get("superseded_by"))}
    changes = {}
    for index, old, new in amount_corrections([m["text"] for m in senders]):
        blocked.add(old)
        changes[new] = (old, senders[index]["id"])
    for value, record in by_value.items():
        for change in record.get("history", []):
            changes[value] = (normalise_amount(change["previous"]), change["message_id"])

    rows, last_roles = [], {}
    for m in senders:
        found = _mentions(m)
        if participant.get("transaction_message_id") == m["id"]:
            status = {"denied": "negated", "failed": "failed", "reported_paid": "reported_paid",
                      "uncertain": "unverified"}.get(participant.get("transaction"))
            # One message can report a request with an amount and a refusal without one.
            if status and (not found or status in ("negated", "failed") and all(
                    r["role"] == "requested" for r in found)):
                found.append({"value": None, "role": status, "message_id": m["id"], "span": None})
        for row in found:
            value = row["value"]
            mid = row["message_id"]
            if value and value in blocked:
                if value not in last_roles:
                    last_roles[value] = row["role"]
                continue
            rec = by_value.get(value) or {}
            refs = []
            if value in changes:
                old, changed = changes[value]
                if mid == changed:
                    refs.append(changed)
                    if row["role"] in ("unverified", "negated") and old in last_roles:
                        row["role"] = last_roles[old]
            if row["role"] in ("failed", "negated"):
                prior = [r for r in rows if r["role"] in ("reported_paid", "attempted")
                         and (not value or r["value"] == value)]
                if prior:
                    # Preserve the source of the amount and cite the separate correction. Do not
                    # attach an unspecified failure to one of several different alleged transfers.
                    unique = len({r["value"] for r in prior}) == 1
                    for claim in prior:
                        claim.update(role=row["role"] if unique else "unverified", corrected=True)
                        claim["correction_message_ids"].append(mid)
                    if unique:
                        continue
            rows.append({**row, "corrected": bool(refs), "correction_message_ids": refs,
                         "evidence_ids": rec.get("intel_ids", []) if rec.get("message_id") == mid else []})
            last_roles[value] = row["role"]
    return rows


def analyse(case: dict, messages: list[dict], records: list[dict], participant: dict | None,
            checklist: dict, leads: list[dict]) -> dict:
    cid = case["id"]
    senders = [m for m in messages if m["role"] == "scammer" and m.get("case_id", cid) == cid]
    mids = {m["id"] for m in senders}
    local = [r for r in records if r.get("case_id", cid) == cid]
    active = [r for r in local if r["category"] in SUPPORTED and r.get("message_id") in mids
              and (r.get("grounded") or r["category"] == "human_reviewed") and not r.get("superseded_by")]
    status = {"active": len(active),
              "human_reviewed": sum(r["category"] == "human_reviewed" for r in active),
              "corrected": sum(r["category"] == "corrected" or bool(r.get("history")) for r in active),
              "rejected": sum(r["category"] == "rejected" for r in local),
              "unverified": sum(r["category"] == "unverified" for r in local)}
    history = [h for h in (participant or {}).get("history", []) if h.get("message_id") in mids]
    return {"financial": _financial(senders, local, active, participant or {}), "evidence": status,
            "related": leads if is_suspect_case(case) else [], "intent_history": history,
            "unresolved": [o["id"] for o in checklist["objectives"] if o["status"] in ("pending", "needs_review")]}


def assess(case: dict, messages: list[dict], records: list[dict], participant: dict | None,
           leads: list[dict]) -> tuple[dict, dict]:
    """Keep the checklist's demand aligned with the current, separately classified sender mentions."""
    plan = evaluate(case, messages, records, participant)
    facts = analyse(case, messages, records, participant, plan, leads)
    demand = next((o for o in plan["objectives"] if o["id"] == "financial_demand"), None)
    if demand is not None:
        requests = [r for r in facts["financial"] if r["role"] == "requested"]
        values = list(dict.fromkeys(r["value"] for r in requests if r["value"]))
        demand.update(observation=", ".join(values) or ("Amount unspecified" if requests else ""),
                      message_ids=list(dict.fromkeys(r["message_id"] for r in requests)),
                      evidence_ids=sorted({i for r in requests for i in r["evidence_ids"]}),
                      status="established" if requests else "pending")
        plan["established"] = sum(o["status"] == "established" for o in plan["objectives"])
        facts["unresolved"] = [o["id"] for o in plan["objectives"] if o["status"] in ("pending", "needs_review")]
    return plan, facts
