"""Deterministic text completion. Physical call termination belongs to the voice transport."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.evidence import build_records, list_evidence_reviews, sourced_intel
from app.runtime import get_runtime

# Match a stand-alone speech act, including polite and regional variants.
# Stopping a payment, recording, or explanation is not withdrawal of contact.
_CONTACT = r"(?:calls?|messages?|texts?|e?mails?|contact|communication|replies)"
_ADDRESS = r"(?:me|us|this (?:number|chat|phone))"
_CONVERSATION = r"(?:conversation|chat|investigation|call|discussion|session)"
_STOP = re.compile(
    rf"(?:stop(?: (?:replying|messaging|contacting|calling|texting|responding|talking|writing)(?: (?:to )?{_ADDRESS})?)?"
    rf"|stop (?:sending (?:me )?)?{_CONTACT}"
    rf"|(?:end|finish|close|wrap up)(?: (?:this|it|(?:this |the |our )?{_CONVERSATION}))?(?: here)?"
    rf"|hang up(?: the phone)?|leave (?:me|us) alone"
    rf"|(?:do not|don'?t|never) (?:reply|message|text|contact|call|write|reach out)(?: (?:to )?{_ADDRESS})?"
    rf"|no (?:more|further) {_CONTACT}|(?:i )?(?:withdraw|revoke) (?:my )?(?:permission|consent)"
    rf"(?: (?:for|to) (?:further )?{_CONTACT})?"
    rf"|i (?:do not|don'?t|no longer) (?:want|wish) to (?:continue|talk|chat|speak)(?: (?:the|this) {_CONVERSATION})?"
    r"|(?:aaj ki |yeh? )?(?:conversation |baat(?:cheet)? |chat |call )?(?:khata?m|band) (?:karo|kar do|kijiye|kariye)"
    r"|bas (?:karo|kijiye|kar do)|(?:call|phone|fon) (?:kaa?t|rakh)(?: do|o| dijiye)"
    r"|(?:(?:mujhe|mujhse|is number (?:pe|par)) )?(?:aur )?(?:message|msg|reply|call|baat|phone)"
    r" (?:mat (?:karna|karo|kijiye|bhejna|bhejo)|nahi?n? (?:chahiye|karni?|karna))"
    r"|(?:aur )?(?:baat|continue|chat) nahi?n? (?:karna|karni)|rehne do"
    r"|(?:बात(?:चीत)? |मैसेज |चैट |कॉल |फोन )?(?:यहीं )?(?:बंद|खत्म|समाप्त) (?:करो|कर दें|कीजिए|कर दीजिए)"
    r"|(?:कॉल|फोन) (?:काट|रख) (?:दो|दीजिए)|बस करो|बात नहीं करनी"
    r"|(?:(?:मुझे|मुझसे) )?(?:मैसेज|बात|कॉल|फोन|संदेश) मत (?:करना|करो|कीजिए|भेजो)"
    r"|(?:i am|i'm|im) (?:hanging up|ending (?:this|the) (?:call|chat|conversation)|leaving (?:this|the) chat)"
    r"|(?:main|mai) (?:ab )?(?:(?:phone|call|fon) (?:rakh|kaat)|(?:chat|baat) (?:band|khatam) kar)"
    r" (?:rah[ai]|rh[ai]) (?:hu|hun|hoon)"
    r"|मैं (?:अब )?(?:(?:फोन|फ़ोन|कॉल) (?:रख|काट)|(?:चैट|बातचीत|बात) (?:बंद|खत्म|समाप्त) कर)"
    r" (?:रहा|रही) (?:हूँ|हूं)"
    r"|(?:यह |इस )?(?:बातचीत|बात|कॉल|चैट) (?:अब |यहीं )?(?:खत्म|समाप्त|बंद) (?:कर दें|कर दीजिए|कीजिए|करो)"
    r"|(?:(?:मुझे|मुझसे) )?(?:(?:फिर|दोबारा|आगे|अब|और) )?(?:संपर्क|कॉल|फोन|मैसेज|संदेश|बात) "
    r"(?:मत|न|नहीं) (?:करें|करना|कीजिए|भेजें|भेजना|चाहिए)"
    r"|(?:mujhe |mujhse )?(?:phir |dobara )?(?:contact|call|message|msg) (?:mat|na) (?:karein|karna|karo))"
    r"(?: again| back| any ?more| further)?"
)
_BYE = re.compile(
    r"(?:bye(?: bye)?|good ?bye|alvida|tata|alright bye|(?:that(?:'s| is)|thats) (?:enough|all(?: i needed)?)"
    r"|i(?:'m| am|m) done(?: here)?|ho gaya (?:thanks?|thank you)|bas itna hi|अलविदा|बस इतना ही)"
    r"(?: for (?:now|today))?")
_PREFIX = re.compile(r"^(?:(?:ok(?:ay)?|alright|kindly|please|pls|thanks?|thank you|can you|could you|"
                     r"let'?s|chalo|ab|aage|dobara|phir|फिर|दोबारा|yaar|theek hai|ji|बस|अब|कृपया|bas(?= (?!itna|kar|kijiye))) +)+")
_SUFFIX = re.compile(r"(?: (?:please|now|thanks?|thank you|busy now|for now|take care|sir|ji|ab|धन्यवाद|dhanyavaad))+$")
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
    line = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    last = re.split(r"[.!?।;\n]+", line.rstrip(" .!?।;\n"))[-1].strip()
    if re.search(r"\b(?:if|when|said|told|wrote|suppose|example|asked|quoted)\b|कहा|बोला", last):
        return ""
    # A no-contact instruction takes precedence over a trailing courtesy.
    result = ""
    before, _, after = last.rpartition(",")
    if _STOP.fullmatch(_PREFIX.sub("", before.strip())) and _BYE.fullmatch(after.strip()):
        return "sender_stop"
    for part in (last, after):
        phrase = " ".join(part.replace(",", " ").split())
        stripped = _PREFIX.sub("", phrase)
        for core in (stripped, _SUFFIX.sub("", stripped)):
            if _STOP.fullmatch(core):
                return "sender_stop"
            if _BYE.fullmatch(core):
                result = "goodbye"
    return result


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
