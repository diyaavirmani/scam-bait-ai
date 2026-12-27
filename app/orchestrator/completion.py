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
_ADDRESS = r"(?:me|us|(?:this|my|our) (?:number|chat|phone|line|desk|office|address))"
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
# In a no-contact request, the recipient can precede or follow a time modifier.
# Match both scripts with the same grammar, keeping the negation next to the verb.
_RECIPIENT = (r"(?:mujhe|mujhse|h[au]me(?:in)?|humse|(?:is|mere|hamare) number (?:pe|par)|is chat (?:me|mein)"
              r"|मुझे|मुझसे|हमें|हमे|हमसे|(?:इस|मेरे|हमारे) नंबर पर|इस चैट में)")
_WHEN = r"(?:ab(?:hi)?|aur|phir|fir|dobara|dubara|kabhi|koi|aage|फिर|दोबारा|दुबारा|कभी|आगे|अब|अभी|और|कोई)"
_NEVER = r"(?:mat|na|मत|न|नहीं|nahi?n?)"
_DO = rf"(?:{_IMPERATIVE}|karna|karni?|करना|करनी)"
_PHONE = r"(?:phone|fon|call|फ़?ोन|कॉल)"
_TALK = r"(?:baat(?:cheet)?|chat|discussion|conversation|बात(?:चीत)?|चैट|चर्चा)"
_WRITING = r"(?:messages?|texts?|msg|reply|sandesh|मैसेज|संदेश|जवाब)"
_OUTREACH = r"(?:contact|sampark|samparq|संपर्क|सम्पर्क)"
_METHOD = rf"(?:{_PHONE}|{_TALK}|{_WRITING}|{_OUTREACH})"
_KEEP = r"(?:rakh(?:na|o|iye)|रख(?:ना|ो|िए|ें))"
_NO_CONTACT = re.compile(
    rf"(?:{_WHEN} ){{0,3}}(?:{_RECIPIENT} )?(?:{_WHEN} ){{0,3}}(?:"
    rf"(?:{_METHOD}|continue) {_NEVER} (?:{_DO}|chahiye|चाहिए)"
    rf"|{_NEVER} {_METHOD} {_DO}"
    rf"|{_PHONE} {_NEVER} (?:laga(?:na|o|iye)|लगाना|लगाएं|लगाइए)"
    rf"|{_OUTREACH} {_NEVER} {_KEEP}"
    rf"|{_WRITING} {_NEVER} (?:bhej(?:na|o|iye|ein)|भेज(?:ना|ो|ें|िए))"
    rf"|{_NEVER} (?:likh(?:na|o|iye)|लिख(?:ना|ो|ें|िए)))"
    # "Bulaana" can also mean an invitation. Require both the recipient and a repeat marker.
    rf"|{_RECIPIENT} (?:phir|fir|d[ou]bara|फिर|दोबारा|दुबारा) (?:mat|na|मत|न) "
    r"(?:bula+(?:na|o|iye)|बुला(?:ना|ओ|इए))"
)
# Keep declarations in first person or the inclusive "let's". Past actions,
# third-party accounts and unrelated objects (e.g. a bank account) do not match.
_SELF = r"(?:(?:main?|मैं|hum|हम) )?"
_HERE = r"(?:(?:yahi?n?|यहीं|ab(?:hi)?|अब|अभी) )?"
_CLOSE = r"(?:khata?m|band|samaa?pt|खत्?म|बंद|समाप्त)"
_FIRST_PERSON = r"(?:(?:ta|ti) (?:hu|hun|hoon)|(?:ता|ती) (?:हूँ|हूं))"
_PRESENT = rf"(?: (?:rah[ai]|rh[ai]|रहा|रही) (?:hu|hun|hoon|हूँ|हूं)|{_FIRST_PERSON})"
_DECLARED_END = re.compile(
    rf"{_SELF}{_HERE}(?:"
    rf"{_PHONE} (?:rakh|kaa?t|रख|काट){_PRESENT}"
    rf"|{_TALK} {_HERE}(?:{_CLOSE} (?:kar|कर)|rok|रोक)(?:{_PRESENT}|te hain|ते हैं)"
    rf"|{_TALK} {_HERE}(?:{_CLOSE}(?: hai| है)?|nahi?n? hogi|नहीं होगी)"
    rf"|(?:rok|रोक) (?:do|dijiye|dein|दो|दीजिए|दें) {_TALK})"
)
_PROCESS_STOP = re.compile(
    rf"(?:(?:yeh?|is|meri|hamari|yahin?|यहीं|aage ki|यह|इस|मेरी|हमारी) )?{_OBJECT}(?: ko| को)? "
    rf"(?:(?:ab(?:hi)?|yahi?n?|bhi|aage|अब|अभी|यहीं|भी|आगे) ){{0,2}}"
    rf"(?:{_END}|(?:mat|na|मत|न) (?:{_IMPERATIVE}|karna|badhao|le jaana|करना|बढ़ाओ))"
    rf"|(?:{_RECIPIENT} )?{_METHOD} {_END}"
    rf"|(?:yahin?|yahaan?|यहीं|यही|यहाँ|यहां)(?: par| pe| पर)? {_END}"
    r"|(?:(?:kuch|meri baat) )?process mat (?:karna|karo)|meri baat pe (?:aur )?kaam mat (?:karna|karo)"
    r"|(?:mujhe )?(?:koi )?(?:aur )?(?:kuch|messages?|texts?|sandesh|msg|reply|calls?) "
    rf"(?:mat bhejna|nahi?n? (?:karna|chahiye)|bhejna band {_IMPERATIVE})"
    r"|(?:meri |मेरी )?(?:arzi|shikayat|ijazat|sahmati|अर्जी|शिकायत|अनुमति|सहमति) "
    r"(?:[wv]a+pas (?:lo|le lo|leta hun|leti hun)|वापस (?:ले लें|ले लीजिए|लो))"
)
# Require clipped commands to stand alone or end the sentence. An initial
# interjection can interrupt an explanation without ending the conversation.
_INTERRUPT = re.compile(
    rf"(?:stop|end|close|finish|rehne do|(?:stop|end|bas|बस) {_IMPERATIVE}"
    r"|(?:(?:yahin?|यहीं) )?(?:rukh?|रुक) (?:jao|jaiye|जाओ|जाइए|जाएं))"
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
    rf"|(?:do not|don'?t|never) (?:reply|message|text|email|contact|call|write|reach out)(?: (?:to )?{_ADDRESS})?"
    rf"|no (?:more|further) {_CONTACT}(?: or {_CONTACT})?"
    r"|(?:i )?(?:withdraw|revoke) (?:my )?(?:permission|consent)"
    rf"(?: (?:for|to) (?:further )?{_CONTACT})?"
    rf"|i (?:do not|don'?t|no longer) (?:want|wish) to (?:continue|talk|chat|speak)(?: (?:the|this) {_CONVERSATION})?"
    r"|(?:aaj ki |yeh? )?(?:conversation |baat(?:cheet)? |chat |call )?(?:khata?m|band) (?:karo|kar do|kijiye|kariye)"
    r"|(?:call|phone|fon) (?:kaa?t|rakh)(?: do|o| dijiye)"
    r"|(?:बात(?:चीत)? |मैसेज |चैट |कॉल |फोन )?(?:यहीं )?(?:बंद|खत्म|समाप्त) (?:करो|कर दें|कीजिए|कर दीजिए)"
    r"|(?:कॉल|फोन) (?:काट|रख) (?:दो|दीजिए)"
    r"|(?:i am|i'm|im) (?:hanging up|ending (?:this|the) (?:call|chat|conversation)|leaving (?:this|the) chat)"
    r"|(?:i|we) (?:won't|will not) (?:be continuing|continue)(?: (?:this|the) (?:call|chat|conversation))?)"
    r"(?: again| back| any ?more| further| here)?"
)
_SIGN_OFF = re.compile(r"(?:i(?:'ll| will)|let me) say (?:good ?bye|farewell)(?: here)?")
_FAREWELL = re.compile(
    rf"(?:bye(?: bye)?|good ?bye|alvida|tata|अलविदा|{_SIGN_OFF.pattern}"
    rf"|{_SELF}{_HERE}(?:(?:aap ?se|आपसे) )?(?:vidaa?|विदा)(?: (?:le|ले){_FIRST_PERSON})?)"
    r"(?: for (?:now|today))?")
_BYE = re.compile(
    r"(?:(?:that(?:'s| is)|thats) (?:enough|all(?: i needed)?)"
    r"|i(?:'m| am|m) done(?: here)?|ho gaya (?:thanks?|thank you)|bas itna hi|बस इतना ही)"
    r"(?: for (?:now|today))?")
_PREFIX = re.compile(r"^(?:(?:actually|just|never mind|rehne do|meri taraf se|मेरी ओर से|"
                     r"ok(?:ay)?|all ?right|oh|kindly|please|pls|thanks?|thank you|can you|could you|"
                     r"let'?s|chalo|chaliye|achha|(?:ab(?:hi)?|aaj)(?: ke liye)?|aage(?! ki )|dobara|phir|"
                     r"aur|aap|फिर|दोबारा|yaar|theek hai|ji|अच्छा|जी|आप|चलिए|(?:अभी|आज) के लिए|"
                     r"बस(?= (?!कर|कीजिए|इतना))|अब|अभी|कृपया|kripya|bas(?= (?!itna|kar|kijiye))) +)+")
_SUFFIX = re.compile(r"(?: (?:please|now|thanks?|thank you|busy now|for now|take care|sir|ji|जी|ab(?:hi)?|अब|अभी|धन्यवाद|dhanyavaad))+$")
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
    r"|saying|quoting|means|whether|reads|bola|boli|kaha|likha|agar|toh|warna)\b|कहा|बोला|लिखा|अगर|यदि|वरना")
_CLAUSE = re.compile(r",|\b(?:but|and)\b")
_COURTESY = re.compile(r"(?:thank(?:s| you)|please|take care|good night|शुभ रात्रि|dhanyavaad|धन्यवाद)[ .!,]*")


# Preserve quotations across newlines and apostrophes inside contractions.
_QUOTED = re.compile(r'"[^"]*"|“[^”]*”|«[^»]*»'
                     r"|(?<!\w)[‘'](?:[^’']|[’'](?=\w))*[’'](?!\w)")
_CONTINUATION = re.compile(
    r"^(?:but|before|can|could|would|what|how|why|where|is|tell|please|do|don't|wait|"
    r"who|should|may|are|will|did|does|have|which|was|were|kya|lekin|क्या|लेकिन|बताओ|मत)(?: |$)"
)


def termination(text: str) -> str:
    """Recognise withdrawal of contact or processing, not quoted or conditional examples."""
    # Mask *before* splitting: punctuation inside a quote cannot create a command.
    line = _QUOTED.sub(" [quote] ", unicodedata.normalize("NFKC", text)).casefold().replace("’", "'")
    line = re.sub(r"([:,]) *\n+", r"\1 ", line)
    sentences = [s.strip() for s in re.split(r"[.!?।;\n]+", line) if s.strip()]
    while sentences and _COURTESY.fullmatch(sentences[-1]):
        sentences.pop()
    if not sentences:
        return ""
    # A trailing farewell does not restore permission to reply.
    result = _sentence_ending(sentences[-1])
    if result == "goodbye" and len(sentences) > 1 and _sentence_ending(sentences[-2]) == "sender_stop":
        return "sender_stop"
    return result


def _sentence_ending(last: str) -> str:
    # A speaker can contrast a quoted instruction with their own request.
    # Limit that reset to an explicit contrast immediately after the quote.
    last = re.split(r"\[quote\]\s*,?\s+(?:but|lekin|लेकिन)\s+", last)[-1]
    if _REPORTED.search(_SIGN_OFF.sub(" ", last)):
        return ""
    clauses = _CLAUSE.split(last)
    continued = _CONTINUATION.match(clauses[-1].strip())
    result = ""
    parts = [last, *clauses] if len(clauses) > 1 else [last]
    for index, part in enumerate(parts):
        final = index in (0, len(parts) - 1)
        phrase = " ".join(part.replace(",", " ").split())
        stripped = _PREFIX.sub("", phrase)
        for core in dict.fromkeys((stripped, _SUFFIX.sub("", stripped))):
            if _INTERRUPT.fullmatch(core):
                if not final and not _FAREWELL.fullmatch(clauses[-1].strip()):
                    continue
                return "sender_stop"
            if any(rule.fullmatch(core) for rule in (_STOP, _PROCESS_STOP, _NO_CONTACT, _DECLARED_END)):
                return "sender_stop"
            # A clear sign-off may introduce an explanation for leaving.
            # Ambiguous phrases like "I'm done" must end the sentence.
            if (_BYE.fullmatch(core) and final) or (_FAREWELL.fullmatch(core) and (final or not continued)):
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
