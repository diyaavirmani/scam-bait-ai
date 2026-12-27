"""Deterministic case facts. Monetary expressions are sender claims, never verified transactions.

A mention keeps its source even when another mention has the same amount. A correction can
supersede the interpretation or the amount. Summaries keep claims separate by role and currency.
"""
from __future__ import annotations

import re
from decimal import Decimal

from app.checklist import evaluate
from app.evidence import SUPPORTED, is_suspect_case
from app.extraction.money import amount_revisions, amounts, normalise_amount
from app.guidance import _QUOTED

_BOUNDARY = re.compile(r"[,;.!?।\n]|\b(?:and|plus|then|while|but|aur|lekin)\b|लेकिन|और", re.I)
# Keep identifiers out of the cue vocabulary and preserve the character offsets.
_ADDRESS = re.compile(r"https?://\S*[^\s.,;!।]|[\w.-]{1,100}@[\w.-]*\w", re.I)
_JOIN = re.compile(r"\b(?:and|plus|aur|in addition to)\b|और|\+", re.I)
_PLUS = re.compile(r"\s*(?:plus|in addition to|\+)\s*", re.I)
_FAILURE = re.compile(
    r"\b(?:fail(?:ed|ure)?|declined?|reject(?:ed)?|reversed|cancell?ed|did(?:n't| not) go through|"
    r"timed? out|asafal|radd (?:hua|ho)|bank ne block|mana aa gaya|poora nahi hua)\b|विफल|फेल|असफल|रद्द")
_REVERSED = re.compile(r"\b(?:was |got |been )?reversed\b|वापस आ ग")
_STATUS_ONLY = re.compile(
    r"(?:(?:no|sorry|actually|correction)[, :]+)*(?:(?:it|that) (?:was |got )?)?"
    r"(?:failed|declined|reversed|didn't go through|was cancelled)\b[ .!]*$|"
    r"^(?:transaction|sauda|bhugtaan|lene? dene?|लेनदेन|सौदा)\s.{0,20}(?:asafal|fail|असफल|फेल)")
_NEGATION = re.compile(r"\b(?:not|never|no (?:money|payment|need)|\w+n't|nahi[n]?|nhi)\b|नहीं")
_ATTEMPT = re.compile(r"\b(?:attempt(?:ed)?|tried|trying|koshish|pending|initiated|bhejne (?:laga|chala))\b|कोशिश|प्रयास|लंबित")
_PAID = re.compile(
    r"\b(?:i|we|he|she|they|my \w+) (?:(?:have|has|had|just|already|also|actually|finally) ){0,3}"
    r"(?:paid|sent|wired|transferred|deposited|gave)\b"
    r"|\b(?:debited|deducted) from (?:my|our)\b|\b(?:my|our) account was debited\b"
    r"|\b(?:the debit was|actual deduction|settled charges?|debit statement|had me pay|took)\b"
    r"|\b(?:maine|mene|humne|papa ne|mummy ne).{0,50}(?:bhej di|de di|kar di|kr di|bhar di|transfer ki|pay ki)"
    r"|\b(?:bhej(?:a|e|i| chuk[ai])|chala gaya|kat gaye|transfer hua|diye the|ko (?:diya|gaye))\b"
    r"|(?:मैंने|हमने|पापा ने|माँ ने).{0,50}(?:भेज दि|दे दि|कर दि|चुका दि|भर दि)"
    r"|भेजे थे|भेज दिए|(?:कट|चले|ही) गए")
_DOUBT = re.compile(r"\b(?:if|whether|maybe|might|may|perhaps|unsure|uncertain|not sure|said|says|quoted|forwarded|"
                    r"should i|can i|i will|i'll|will i|i would|i need to|shayad|agar)\b|शायद|अगर|यदि")
_CUES = {
    "balance": r"\bbalance\b|बैलेंस|शेष राशि",
    "return": r"\b(?:returns?|profit|refund|yield|interest)\b|रिटर्न",
    "reward": r"\b(?:prize|promised(?! (?:return|profit))|reward|won|win|lottery|salary|cashback|bonus|jackpot|receive|pay you|send you|"
              r"earns?|voucher|dividend|incentive|you keep|mil(?:ega|enge|egi)|dene ka vaada|jeetne)\b"
              r"|इनाम|वेतन|मिलेग|मिलेंगे|मिलने का वादा|कूपन|मुनाफा|कैशबैक",
    "requested": r"\b(?:pay(?! you)|send(?! you)|transfer|deposit|fees?|fine|charges?|invest|demand(?:ed)?|"
                 r"ask(?:ed|ing)? (?:me )?for|wants|request(?:ed)?|can you cover|settle|settlement|your share|"
                 r"reserve|remittance|stamp duty|bhejo|bhejna|jama|maa?ng\w*|daal(?: do|na)|approve kar\w*|"
                 r"chahiye|lagega)\b|भेजें|भेजो|भेजना|भेजने के लिए कहा|जमा (?:कर|कीजिए)|शुल्क|भुगतान करें|"
                 r"मा[ंँ]ग|भर दें|खर्च",
    "quoted": r"\b(?:estimate|price|costs?|fare|rate list|quoted?|taxes included|daam|likha tha|printed)\b"
              r"|दाम|कीमत|लिखा|लिखे|छपा|(?:नई|पुरानी) दर|दर है",
}
_CUE = re.compile("|".join(f"(?P<{name}>{pattern})" for name, pattern in _CUES.items()))
_MONEY = re.compile(r"\b(?:payment|transaction|transfer\w*|pay|paid|money|funds|deposit|fees?|paise|rupees)\b"
                    r"|भुगतान|ट्रांजैक्शन|पैस|रुपये")
_RESTATE = re.compile(
    r"(?:^|,)\s*(?:yes|yeah|right|correct|that['’]s still|to be clear|again|haan|dobara|ji)\b|^\s*(?:जी|हाँ|आपने ठीक सुना)"
    r"|\b(?:same amount|same payment|ek hi|statement me bhi)\b", re.I)
_SENT = re.compile(r"\b(?:app|bank|statement) (?:says|shows|confirms)\s*$", re.I)
_TRANSFER = re.compile(r"\b(?:paid|sent|wired|transferred|deposited)\b", re.I)
_PRICE = re.compile(r"\b(?:quoted?|estimate|price|costs?|rates?)\b|दाम|दर", re.I)


def _role(before: str, after: str, quoted: bool) -> str:
    """Classify one whole expression within its local clause."""
    left, right = _BOUNDARY.split(before)[-1], _BOUNDARY.split(after, 1)[0]
    if not left.strip() and before.rstrip().endswith(","):
        prefix = _BOUNDARY.split(before.rstrip()[:-1])[-1]
        if re.search(r"\bsettled (?:charges?|payments?)\b", prefix, re.I):
            left = prefix
    # A service that never arrived is distinct from a payment explicitly denied.
    right = re.split(r"\bfor .{1,45}\b(?:that|which)\b", right, maxsplit=1, flags=re.I)[0]
    text = " ".join((left + " " + right).casefold().replace("’", "'").split())
    if quoted:
        return "unverified" if _PAID.search(text) else "quoted"
    if (_SENT.search(left) and _TRANSFER.match(right.strip()) and not after.rstrip().endswith("?")
            and not (_FAILURE.search(text) or _NEGATION.search(text) or _ATTEMPT.search(text))):
        return "reported_paid"
    uncertain = _DOUBT.search(text) or after.startswith("?")
    if _REVERSED.search(text) and not uncertain and not _NEGATION.search(text):
        return "reversed"
    if _FAILURE.search(text) and not uncertain:
        if re.search(r"\b(?:not|never|didn't) (?:fail|decline|reject|cancel|revers)", text):
            return "unverified"
        return "failed"
    if _NEGATION.search(text) and not uncertain:
        return "negated"
    if _ATTEMPT.search(text) and not uncertain:
        return "attempted"
    if _PAID.search(text) or (_TRANSFER.fullmatch(left.strip()) and
                              re.search(r"\b(?:i|we)\b[^.!?।]*\band\s+\w+\s*$", before, re.I)):
        if (uncertain or re.search(r"\b(?:to )?you\b", text)
                or re.search(r"\b(?:sent|gave|took)\b.{0,40}\b(?:bill|quotation|message|link|invoice|estimate)\b", text)
                or re.search(r"\b(?:sent|transferred|gave) (?:to )?(?:me|us)\b", text)):
            return "unverified"
        return "reported_paid"
    if uncertain and not re.search(r"\b(?:asked|told|says|said|forwarded|quoted)\b", text):
        # A conditional instruction or offer can still name its price.
        if _DOUBT.search(left.casefold()) or not right.strip().casefold().startswith("if "):
            return "unverified"
    cues = list(_CUE.finditer(left.casefold()))
    hint = cues[-1] if cues else _CUE.search(right.casefold())
    if hint and hint.lastgroup == "quoted" and _PRICE.search(left) and not uncertain:
        # Include a directly following payment instruction for the same price.
        tail = re.split(r"[;.!?।\n]", after, maxsplit=1)[0]
        if (not _NEGATION.search(tail.casefold())
                and any(c.lastgroup == "requested" for c in _CUE.finditer(tail.casefold()))):
            return "requested"
    if not hint and (re.search(r"\b(?:amount|total) of\s*$|\b(?:set|pack|bundle) of \w+ is\s*$", left, re.I)
                     or re.search(r"\b(?:class(?:es)?|lesson|course|ticket|pass)\s*$", left, re.I)
                     and re.match(r"\s*(?:hai|tha|only)\b", right, re.I)):
        return "quoted"
    return hint.lastgroup if hint else "unverified"


def _mentions(message: dict) -> list[dict]:
    text, mid = message["text"], message["id"]
    found = list(amounts(text))
    context = _ADDRESS.sub(lambda m: " " * len(m[0]), text)
    rows = []
    quotes = _QUOTED.finditer(text)
    quote = next(quotes, None)
    prior_quoted = False
    for i, (value, (start, end)) in enumerate(found):
        before = context[found[i - 1][1][1] if i else 0:start][-100:]
        after = context[end:found[i + 1][1][0] if i + 1 < len(found) else None][:100]
        while quote and quote.end() <= start:
            quote = next(quotes, None)
        quoted = bool(quote and quote.start() <= start)
        role = _role(before, after, quoted)
        if role in ("reported_paid", "attempted") and _FAILURE.search(after.casefold()) and not (
                _DOUBT.search(after.casefold()) or _NEGATION.search(after.casefold())):
            role = "reversed" if _REVERSED.search(after.casefold()) else "failed"
        if (i and not (quoted or prior_quoted) and _JOIN.search(before)
                and not re.search(r"[;.!?।\n]", before) and not _DOUBT.search((before + after).casefold())):
            # Carry a shared verb across adjacent amounts, never over a conflicting role.
            previous = rows[-1]
            if (role == "requested" and previous["role"] == "quoted"
                    and re.fullmatch(r"\s*(?:plus|\+)\s*(?:an? )?", before, re.I)
                    and re.search(r"\b(?:fees?|charges?)\b", after, re.I)):
                previous["role"] = "requested"
            if (role == "unverified" and not after.startswith("?")
                    and (previous["role"] != "reported_paid" or
                         _JOIN.split(before)[-1].strip().casefold() in ("", "another", "the other", "also"))):
                role = previous["role"]
            elif (previous["role"] == "unverified" and role == "requested"
                  and re.fullmatch(r"(?:aur|और)(?:\s+(?:phir|फिर|par|pe|पर))*", before.strip(), re.I)
                  and not _BOUNDARY.search(after.rstrip(" .!।"))):
                previous["role"] = role
        if (i and not quoted and rows[-1]["value"] == value and role == "quoted"
                and rows[-1]["role"] == "unverified" and not _DOUBT.search(before.casefold())
                and _RESTATE.search(before)):
            rows[-1]["role"] = "quoted"
        prior_quoted = quoted
        rows.append({"value": value, "role": role, "message_id": mid, "span": [start, end]})
    if not found:
        # An explicit denial or failed payment can correct an earlier claim without repeating a sum.
        line = _QUOTED.sub("", text).strip(" .!।").casefold()
        if _MONEY.search(line):
            role = _role(line, "", False)
            if role in ("negated", "failed", "reversed", "attempted", "reported_paid", "requested"):
                rows.append({"value": None, "role": role, "message_id": mid, "span": None})
    return rows


def _financial(senders: list[dict], records: list[dict], active: list[dict], participant: dict,
               history: list[dict]) -> list[dict]:
    by_value = {normalise_amount(r["value"]): r for r in active if r["kind"] == "amount"}
    blocked = {normalise_amount(r["value"]) for r in records if r["kind"] == "amount"
               and (r["category"] not in SUPPORTED or r.get("superseded_by"))}
    changes, superseded = {}, {}
    for index, old, new in amount_revisions([m["text"] for m in senders]):
        blocked.add(old)
        changed = senders[index]["id"]
        superseded.setdefault(old, changed)
        if new:
            changes[new] = (old, changed)
    for value, record in by_value.items():
        for change in record.get("history", []):
            changes[value] = (normalise_amount(change["previous"]), change["message_id"])

    rows, last_roles = [], {}
    for index, m in enumerate(senders):
        found = _mentions(m)
        # A pronoun can revise only an immediately preceding transfer claim.
        if (not found and rows and index and rows[-1]["message_id"] == senders[index - 1]["id"]
                and rows[-1]["role"] in ("attempted", "reported_paid")
                and _STATUS_ONLY.match(m["text"].strip().casefold())):
            role = "reversed" if _REVERSED.search(m["text"].casefold()) else "failed"
            found.append({"value": rows[-1]["value"], "role": role, "message_id": m["id"], "span": None})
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
                if value in superseded and mid <= superseded[value] and row["span"]:
                    # The immutable transcript carries the original value. Current
                    # reports retain only provenance for a superseded mention.
                    history.append({"message_id": mid, "span": row["span"], "role": "superseded",
                                    "correction_message_ids": [superseded[value]]})
                if value not in last_roles:
                    last_roles[value] = row["role"]
                continue
            if (value and row["role"] == "unverified"
                    and (_RESTATE.search(m["text"]) or (not m["text"][:row["span"][0]].strip()
                         and rows and rows[-1]["value"] == value and rows[-1]["role"] == "requested"))
                    and not _QUOTED.search(m["text"]) and "?" not in m["text"][:row["span"][1] + 1]
                    and not _DOUBT.search(m["text"][:row["span"][1]].casefold())):
                # Only an explicit restatement of one unambiguous claim inherits its role.
                prior = {r["role"] for r in rows if r["value"] == value and r["role"] != "unverified"}
                if len(prior) == 1:
                    row["role"] = next(iter(prior))
            rec = by_value.get(value) or {}
            refs = []
            if value in changes:
                old, changed = changes[value]
                if mid == changed:
                    refs.append(changed)
                    # A price amendment can revise an established demand. Never
                    # infer a completed payment from an unexplained new number.
                    prior = last_roles.get(old)
                    if ((row["role"] == "unverified" and prior in ("requested", "quoted", "reward", "return"))
                            or (row["role"] == "quoted" and prior == "requested"
                                and re.search(r"\b(?:correct|revised|updated) (?:price|rate|cost)\b",
                                              m["text"], re.I))):
                        row["role"] = prior
            if row["role"] in ("failed", "negated", "reversed"):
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


def _summaries(rows: list[dict], senders: list[dict]) -> dict:
    """Group distinct claims. Add only an uninterrupted explicit sum in one sender turn."""
    texts = {m["id"]: m["text"] for m in senders}
    roles = {"requested": "requested", "reported_paid": "paid", "reward": "reward"}
    groups = {}
    for row in rows:
        if row["value"] and row["role"] in roles:
            code, value = row["value"].split()
            key = roles[row["role"]], code
            groups.setdefault(key, {}).setdefault(Decimal(value), row)

    def number(d: Decimal) -> int | float:
        return int(d) if d == int(d) else float(d)

    unique, totals = {}, {}
    for (role, code), amounts_by_value in groups.items():
        unique.setdefault(role, {})[code] = [number(v) for v in amounts_by_value]
        sources = list(amounts_by_value.values())
        if all(a["message_id"] == b["message_id"] and
               _PLUS.fullmatch(texts[a["message_id"]][a["span"][1]:b["span"][0]])
               for a, b in zip(sources, sources[1:])):
            totals.setdefault(role, {})[code] = number(sum(amounts_by_value))
    return {"amounts_by_role": unique, "totals": totals}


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
    superseded = []
    financial = _financial(senders, local, active, participant or {}, superseded)
    return {"financial": financial, "financial_history": superseded, **_summaries(financial, senders), "evidence": status,
            "related": leads if is_suspect_case(case) else [], "intent_history": history,
            "unresolved": [o["id"] for o in checklist["objectives"] if o["status"] in ("pending", "needs_review")]}


def assess(case: dict, messages: list[dict], records: list[dict], participant: dict | None,
           leads: list[dict]) -> tuple[dict, dict]:
    """Keep the checklist's demand aligned with the current, separately classified sender mentions."""
    plan = evaluate(case, messages, records, participant)
    facts = analyse(case, messages, records, participant, plan, leads)
    demand = next((o for o in plan["objectives"] if o["id"] == "financial_demand"), None)
    if demand is not None and demand["status"] not in ("needs_review", "unavailable"):
        requests = [r for r in facts["financial"] if r["role"] == "requested"]
        values = list(dict.fromkeys(r["value"] for r in requests if r["value"]))
        if not requests and not facts["financial"] and not any(r["kind"] == "amount" for r in records):
            return plan, facts
        demand.update(observation=", ".join(values) or ("Amount unspecified" if requests else ""),
                      message_ids=list(dict.fromkeys(r["message_id"] for r in requests)),
                      evidence_ids=sorted({i for r in requests for i in r["evidence_ids"]}),
                      status="established" if requests else "pending")
        plan["established"] = sum(o["status"] == "established" for o in plan["objectives"])
        facts["unresolved"] = [o["id"] for o in plan["objectives"] if o["status"] in ("pending", "needs_review")]
    return plan, facts
