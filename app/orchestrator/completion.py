"""Deterministic text completion. Physical call termination belongs to the voice transport."""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.evidence import build_records, list_evidence_reviews, sourced_intel
from app.runtime import get_runtime

_STOP = re.compile(
    r"(?:(?:please|kindly|bas|ab|अब|कृपया)[ ,]+)*"
    r"(?:stop(?: (?:replying|messaging|contacting|calling|texting|responding|talking)(?: (?:to )?me)?)?"
    r"|stop sending (?:me )?(?:messages|texts|emails)"
    r"|(?:end|finish|close) (?:this|the|our) (?:conversation|chat|investigation|call)"
    r"|(?:do not|don't) (?:reply|message|text|contact|call)(?: me)?(?: again| any ?more| further)?"
    r"|i (?:do not|don't) want to (?:continue|talk|chat)(?: anymore)?"
    r"|(?:conversation |baat |chat )?(?:khatam|khatm|band) (?:karo|kar do|kijiye|kariye)"
    r"|(?:mujhe )?(?:message|msg|reply|call) mat (?:karna|karo)"
    r"|(?:बात |मैसेज |चैट )?(?:बंद|खत्म) (?:करो|कीजिए)|(?:मुझे )?(?:मैसेज|कॉल|फोन) मत (?:करना|करो|कीजिए))"
    r"(?: please)?"
)
_BYE = re.compile(r"(?:(?:ok(?:ay)?|thanks?|thank you|alright|ji|theek hai)[ ,]+)*"
                  r"(?:bye(?: bye)?|good ?bye|alvida|tata|that's all|that is all|अलविदा|बस इतना ही)"
                  r"(?: for (?:now|today))?(?:[ ,]+(?:thanks?|thank you|busy now|for now|take care|sir|ji))?")
_RESOLVED = re.compile(r"(?:(?:ok|thanks?|thank you|great)[ ,]+)*(?:that (?:helped|answers my question|solved it)"
                       r"|(?:problem|issue) resolved|all clear|understood|samajh gaya|ho gaya)")
_FINAL_DETAILS = re.compile(r"\b(?:no (?:other|more|further) (?:details|information)(?: (?:are )?needed)?"
                            r"|(?:those|these) are all (?:the )?details|nothing else (?:is )?(?:needed|required))$")
_STALLED = re.compile(r"(?:no (?:more|other|further) (?:details|information)(?: to share)?|nothing else"
                      r"|i (?:don't|do not) know|pata nahi|can't help|no comment)")


def _clean(text: str) -> str:
    return " ".join(text.casefold().replace("’", "'").split()).strip(" .!,।")


def termination(text: str) -> str:
    """Match a direct final utterance, never a substring in quoted or hypothetical speech."""
    line = _clean(text)
    if re.search(r"\b(?:if|when|said|told|wrote|suppose|example|asked)\b", line):
        return ""
    last = re.split(r"[.!।\n]+\s*", line)[-1]
    if _STOP.fullmatch(last):
        return "sender_stop"
    return "goodbye" if _BYE.fullmatch(last) else ""


@dataclass(frozen=True)
class Completion:
    reason: str = ""
    evidence_ids: tuple[int, ...] = ()
    needs_review: bool = False
    clarify: bool = False

    @property
    def complete(self) -> bool:
        return bool(self.reason)

    @property
    def schedule_report(self) -> bool:
        return self.complete


async def decide(st, latest: str, history: list[dict]) -> Completion:
    """A final cue plus independent, supported facts can suffice. A single value never suffices."""
    rt = get_runtime()
    if st.termination_pending:
        return Completion(st.termination_pending)
    if st.scammer_count >= getattr(rt.settings, "max_turns", 20):
        return Completion("turn_limit")
    if st.legit_close:
        return Completion("legit_close")
    text = _clean(latest)
    if _RESOLVED.fullmatch(text):
        if st.snap.victim:
            return Completion("assistance_complete")
        if st.snap.fraud == "legitimate":
            return Completion("legitimate_resolved")
    recent = [_clean(m["text"]) for m in history if m["role"] == "scammer"][-4:]
    if len(recent) == 4 and all(_STALLED.fullmatch(line) for line in recent):
        return Completion("no_progress", needs_review=True)
    if st.snap.mode == "persona" and _FINAL_DETAILS.search(text):
        cid, store = st.case_id, rt.store
        records = build_records(await store.get_case(cid), await store.list_messages(cid),
                                await sourced_intel(store, cid), await list_evidence_reviews(store, cid))
        facts = [r for r in records if r["suspect"] and r["grounded"] and r["message_id"]]
        kinds = {r["kind"] for r in facts}
        ids = tuple(sorted({r["message_id"] for r in facts}))
        if (len(ids) >= 2 and len(kinds) >= 2 and kinds & {"upi", "bank_account", "apk", "url", "crypto_wallet"}
                and kinds & {"amount", "phone", "email", "social_handle"}):
            return Completion("sufficient_evidence", ids, needs_review=True)
    return Completion(needs_review=st.snap.fraud == "needs_review", clarify=st.snap.mode == "clarification")
