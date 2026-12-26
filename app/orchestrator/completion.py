"""Deterministic text completion. Physical call termination belongs to the voice transport."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app import guidance
from app.evidence import build_records, list_evidence_reviews, sourced_intel
from app.runtime import get_runtime

# Match a stand-alone speech act, including polite and regional variants.
# Stopping a payment, recording, or explanation is not withdrawal of contact.
_CONTACT = r"(?:calls?|messages?|texts?|e?mails?|contact|communication|replies)"
_ADDRESS = r"(?:me|us|this (?:number|chat|phone))"
_CONVERSATION = r"(?:conversation|chat|investigation|enquiry|inquiry|call|discussion|session)"
_PROCESS = rf"(?:(?:this|the|our|my) )?(?:{_CONVERSATION}|{_CONTACT}|data|request|complaint|case)"
# Hindi and mixed-script turns put the object before the command. Keep a
# closed set of contact/process objects so "account band karo" cannot match.
_OBJECT = (r"(?:baat(?:cheet)?|chat|call|phone|fon|line|conversation|investigation|[ei]nquiry|jaa?nch|process|complaint"
           r"|बात(?:चीत)?|चैट|कॉल|फ़?ोन|लाइन|जा[ँं]च|कार्यवाही|कार्रवाई|शिकायत|अर्जी)")
_IMPERATIVE = r"(?:karo|kar[ei](?:ye|in|n)?|kijiye|kar (?:do|dein|dijiye)|करो|करें|करिए|कीजिए|कर (?:दो|दें|दीजिए))"
_END = (rf"(?:(?:band|khata?m|samaa?pt|end|stop|close|cut|बंद|खत्?म|समाप्त) {_IMPERATIVE}"
        r"|(?:kaa?t|rakh) sakte (?:hain|ho)|(?:rok|kaa?t|rakh) ?(?:o|do|dein|dijiye|iye)"
        r"|(?:रोक|काट|रख) ?(?:दो|दें|दीजिए|ो|िए))")
_PROCESS_STOP = re.compile(
    rf"(?:(?:yeh?|is|meri|hamari|yahin?|यहीं|aage ki|यह|इस|मेरी|हमारी) )?{_OBJECT}(?: ko| को)? "
    rf"(?:(?:ab(?:hi)?|yahi?n?|bhi|aage|अब|अभी|यहीं|भी|आगे) ){{0,2}}"
    rf"(?:{_END}|(?:mat|na|मत|न) (?:{_IMPERATIVE}|karna|badhao|le jaana|करना|बढ़ाओ))"
    rf"|(?:yahin?|यहीं) {_END}"
    r"|(?:yahin?|ab) rukh? jao"
    r"|(?:(?:kuch|meri baat) )?process mat (?:karna|karo)|meri baat pe (?:aur )?kaam mat (?:karna|karo)"
    r"|(?:mujhe )?(?:koi )?(?:aur )?(?:kuch|messages?|texts?|sandesh|msg|reply|calls?) "
    rf"(?:mat bhejna|nahi?n? (?:karna|chahiye)|bhejna band {_IMPERATIVE})"
    r"|(?:meri |मेरी )?(?:arzi|shikayat|ijazat|sahmati|अर्जी|शिकायत|अनुमति|सहमति) "
    r"(?:[wv]a+pas (?:lo|le lo|leta hun|leti hun)|वापस (?:ले लें|ले लीजिए|लो))"
)
_STOP = re.compile(
    rf"(?:stop(?: (?:replying|messaging|contacting|calling|texting|responding|talking|writing)(?: (?:to )?{_ADDRESS})?)?"
    rf"|stop (?:sending (?:me )?)?{_CONTACT}"
    rf"|(?:end|finish|close|wrap up)(?: (?:this|it|(?:this |the |our )?{_CONVERSATION}))?(?: here)?"
    r"|(?:hang up|disconnect)(?: (?:this|the) (?:line|call|phone))?"
    rf"|stop (?:here|{_PROCESS}|(?:processing|investigating|saving)(?: {_PROCESS})?)"
    rf"|(?:do not|don'?t) (?:process|investigate|save|continue) {_PROCESS}(?: any further)?"
    rf"|i (?:want|need) {_PROCESS} (?:closed|ended|stopped)"
    r"|i(?:'m| am) (?:withdrawing|revoking) (?:my )?(?:permission|consent)"
    r"|leave (?:me|us) alone"
    rf"|(?:do not|don'?t|never) (?:reply|message|text|contact|call|write|reach out)(?: (?:to )?{_ADDRESS})?"
    rf"|no (?:more|further) {_CONTACT}|(?:i )?(?:withdraw|revoke) (?:my )?(?:permission|consent)"
    rf"(?: (?:for|to) (?:further )?{_CONTACT})?"
    rf"|i (?:do not|don'?t|no longer) (?:want|wish) to (?:continue|talk|chat|speak)(?: (?:the|this) {_CONVERSATION})?"
    r"|(?:aaj ki |yeh? )?(?:conversation |baat(?:cheet)? |chat |call )?(?:khata?m|band) (?:karo|kar do|kijiye|kariye)"
    r"|bas (?:karo|kijiye|kar do)|(?:call|phone|fon) (?:kaa?t|rakh)(?: do|o| dijiye)"
    r"|(?:(?:mujhe|mujhse|h[au]me(?:in)?|humse|is number (?:pe|par)) )?"
    r"(?:(?:ab|abhi|aur|phir|dobara|kabhi) ){0,3}(?:message|msg|reply|call|baat|phone)"
    r" (?:mat (?:karna|karo|kijiye|bhejna|bhejo)|nahi?n? (?:chahiye|karni?|karna))"
    r"|(?:aur )?(?:baat|continue|chat) nahi?n? (?:karna|karni)|rehne do"
    r"|(?:बात(?:चीत)? |मैसेज |चैट |कॉल |फोन )?(?:यहीं )?(?:बंद|खत्म|समाप्त) (?:करो|कर दें|कीजिए|कर दीजिए)"
    r"|(?:कॉल|फोन) (?:काट|रख) (?:दो|दीजिए)|बस करो|बात नहीं करनी"
    r"|(?:(?:मुझे|मुझसे|हमें|हमे|हमसे) )?(?:मैसेज|बात|कॉल|फोन|संदेश) मत (?:करना|करो|कीजिए|भेजो)"
    r"|(?:i am|i'm|im) (?:hanging up|ending (?:this|the) (?:call|chat|conversation)|leaving (?:this|the) chat)"
    r"|(?:main|mai) (?:ab )?(?:(?:phone|call|fon) (?:rakh|kaat)|(?:chat|baat) (?:band|khatam) kar)"
    r" (?:rah[ai]|rh[ai]) (?:hu|hun|hoon)"
    r"|मैं (?:अब )?(?:(?:फोन|फ़ोन|कॉल) (?:रख|काट)|(?:चैट|बातचीत|बात) (?:बंद|खत्म|समाप्त) कर)"
    r" (?:रहा|रही) (?:हूँ|हूं)"
    r"|(?:यह |इस )?(?:बातचीत|बात|कॉल|चैट) (?:अब |यहीं )?(?:खत्म|समाप्त|बंद) (?:कर दें|कर दीजिए|कीजिए|करो)"
    r"|(?:(?:मुझे|मुझसे|हमें|हमे|हमसे) )?(?:(?:फिर|दोबारा|कभी|आगे|अब|और|कोई) ){0,3}(?:संपर्क|कॉल|फोन|मैसेज|संदेश|बात) "
    r"(?:मत|न|नहीं) (?:करें|करना|कीजिए|करिए|भेजें|भेजिए|भेजना|चाहिए)"
    r"|(?:(?:mujhe|mujhse|h[au]me(?:in)?|humse) )?(?:phir |dobara )?(?:contact|call|message|msg) (?:mat|na) (?:karein|karna|karo))"
    r"(?: again| back| any ?more| further| here)?"
)
_BYE = re.compile(
    r"(?:bye(?: bye)?|good ?bye|alvida|tata|alright bye|(?:that(?:'s| is)|thats) (?:enough|all(?: i needed)?)"
    r"|i(?:'m| am|m) done(?: here)?|ho gaya (?:thanks?|thank you)|bas itna hi|अलविदा|बस इतना ही)"
    r"(?: for (?:now|today))?")
_PREFIX = re.compile(r"^(?:(?:actually|just|never mind|rehne do|meri taraf se|मेरी ओर से|"
                     r"ok(?:ay)?|all ?right|oh|kindly|please|pls|thanks?|thank you|can you|could you|"
                     r"let'?s|chalo|ab(?:hi)?(?: ke liye)?|aage(?! ki )|dobara|phir|aur|aap|फिर|दोबारा|"
                     r"yaar|theek hai|ji|बस(?= (?!करो|इतना))|अब|अभी|कृपया|bas(?= (?!itna|kar|kijiye))) +)+")
_SUFFIX = re.compile(r"(?: (?:please|now|thanks?|thank you|busy now|for now|take care|sir|ji|ab|धन्यवाद|dhanyavaad))+$")
_RESOLVED = re.compile(r"(?:(?:ok|thanks?|thank you|great)[ ,]+)*(?:that (?:helped|answers my question|solved it)"
                       r"|(?:problem|issue) resolved|all clear|understood|samajh gaya|ho gaya)")
_FINAL_DETAILS = re.compile(r"\b(?:no (?:other|more|further) (?:details|information)(?: (?:are )?needed)?"
                            r"|(?:those|these) are all (?:the )?details|nothing else (?:is )?(?:needed|required))$")
_STALLED = re.compile(r"(?:no (?:more|other|further) (?:details|information)(?: to share)?|nothing else"
                      r"|i (?:don't|do not) know|pata nahi|can't help|no comment)")


def _clean(text: str) -> str:
    return " ".join(text.casefold().replace("’", "'").split()).strip(" .!,।")


_REPORTED = re.compile(
    r"\b(?:if|when|unless|said|says?|told|wrote|suppose|example|asked|quoted|forwarded|reply with|type|press"
    r"|bola|boli|kaha|likha|agar|toh|warna)\b|कहा|बोला|लिखा|अगर|यदि|वरना")
_CLAUSE = re.compile(r",|\b(?:but|and)\b")
_COURTESY = re.compile(r"(?:thank(?:s| you)|please|take care|dhanyavaad|धन्यवाद)[ .!,]*")


def termination(text: str) -> str:
    """Recognise withdrawal of contact or processing, not quoted or conditional examples."""
    # Mask *before* splitting: punctuation inside a quote cannot create a command.
    line = guidance._QUOTED.sub(" [quote] ", unicodedata.normalize("NFKC", text)).casefold().replace("’", "'")
    sentences = [s.strip() for s in re.split(r"[.!?।;\n]+", line) if s.strip()]
    while sentences and _COURTESY.fullmatch(sentences[-1]):
        sentences.pop()
    if not sentences:
        return ""
    last = sentences[-1]
    if _REPORTED.search(last):
        return ""
    clauses = _CLAUSE.split(last)
    result = ""
    for part in (last, *clauses):
        phrase = " ".join(part.replace(",", " ").split())
        stripped = _PREFIX.sub("", phrase)
        for core in (stripped, _SUFFIX.sub("", stripped)):
            if _STOP.fullmatch(core) or _PROCESS_STOP.fullmatch(core):
                # A bare interjection can interrupt an explanation or payment.
                if core in {"stop", "end", "close", "finish", "rehne do"} and part != last and part != clauses[-1]:
                    continue
                return "sender_stop"
            if _BYE.fullmatch(core) and part in (last, clauses[-1]):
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
