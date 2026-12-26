"""Structured conversation state per case: what the sender already gave, what Meena already asked and how often,
answered and pending questions, topics, corrections, language and stopping conditions.

The state is a pure function of the chat history and the pinned key facts, so it can always be rebuilt (C-03).
observe() keeps one state per case in a bounded LRU registry and folds in only the messages it has not seen; every
list inside a state is capped. The persona prompt gets it as a compact JSON STATE block (data, not instructions),
next to a rolling summary of older messages and a bounded window of recent ones instead of the full history."""
from __future__ import annotations

import hashlib
import json
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Optional, Sequence

from app.extraction import extract
from app.extraction.money import amount_corrections, amounts
from app.persona import guard
from app.persona.language import detect_language, is_informative
from app.persona.memory import FACT_LABELS
from app.persona.safety import mentions_secret, redact_secrets

FIELDS = ("phone", "upi", "bank_account", "url", "name", "organisation")
WANTED = ("phone", "upi", "bank_account", "url", "name")  # same as the orchestrator's WANTED_INTEL
MAX_ASKS_PER_FIELD = 2
RECENT_REPLIES = 5
RECENT_WINDOW = 6  # messages sent verbatim (clipped) in CHAT DATA
WINDOW_TEXT_CHARS = 600  # per message in CHAT DATA; the last message also goes whole in its own line
SUMMARY_SENDER_LINES = 4
SUMMARY_MEENA_LINES = 2
SUMMARY_LINE_CHARS = 90
SUMMARY_DETAILS = 12
MAX_VALUES_PER_KIND = 3
MAX_CORRECTIONS = 3
MAX_TOPICS = 16
CLIP_CHARS = 160
MAX_CASES = 1000

# Intel kinds (extraction and key facts) that answer a field.
_KIND_TO_FIELD = {"phone": "phone", "upi": "upi", "bank_account": "bank_account", "url": "url", "apk": "url",
                  "name": "name", "organisation": "organisation"}
_LABEL_TO_KIND = {label.lower(): kind for kind, label in FACT_LABELS.items()}
_LABEL_TO_KIND.update({"they said they are from": "organisation", "name they gave": "name"})

_Q = re.IGNORECASE
# What a Meena question asks for. bank_account is checked before phone so "account number" is not a phone ask.
_ASK_RE = {
    "bank_account": re.compile(r"\baccount\s*(?:number|no\b|details)|\ba/c\b|\bifsc\b|\bbank\s+(?:account|details)\b"
                               r"|\bkhata\b|खाता|अकाउंट|आईएफएससी", _Q),
    "upi": re.compile(r"\bupi\b|\bvpa\b|\bg\s*pay\b|google\s*pay|phone\s*pe|\bpaytm\b|यूपीआई", _Q),
    "url": re.compile(r"\b(?:link|website|web\s*site|site|url|web\s*address)\b|लिंक|वेबसाइट", _Q),
    "phone": re.compile(r"\b(?:phone|mobile|contact|whatsapp)\s*(?:number|no\b)|\byour\s+number\b|\bwhich\s+number\b"
                        r"|\bnumber\s+to\s+call\b|\bcall\s+you\s+(?:back|on)\b|\bnumber\s+(?:phir|dobara|batao|bataiye"
                        r"|dijiye|do)\b|(?:फ़ोन|फोन|मोबाइल)\s*नंबर", _Q),
    "name": re.compile(r"\byour\s+(?:full\s+|good\s+)?name\b|\bwho\s+(?:is\s+this|are\s+you|is\s+speaking|am\s+i\s+"
                       r"(?:talking|speaking)\s+to)\b|\b(?:aap|tum)\s+kaun\b|\b(?:aapka|tumhara|apna)\s+(?:poora\s+)?naam\b"
                       r"|\bnaam\s+(?:kya|batao|bataiye)\b|आप\s+कौन|आपका\s+(?:पूरा\s+)?नाम|नाम\s+क्या", _Q),
    "organisation": re.compile(r"\bwhich\s+(?:bank|company|office|department|branch|organisation|organization)\b"
                               r"|\bwhere\s+are\s+you\s+(?:calling\s+)?from\b|\bwhat\s+(?:company|office|bank)\b"
                               r"|\bkaun\s+(?:si|sa)\s+(?:company|bank|office)\b|\bkahan\s+se\b"
                               r"|कौन\s+(?:सी|सा)\s+(?:कंपनी|बैंक|ऑफिस)|कहा[ँं]\s+से", _Q),
}
_PRIVATE_FIELD = re.compile(
    r"\b(?:card (?:number|details)|pan (?:card|number)|aadhaa?r|upi (?:id|address)|your upi|bank details|"
    r"account (?:number|no|details)|mobile number|phone number|number to call)\b|"
    r"(?:खाता|मोबाइल|कार्ड|बैंक|फ़ोन|फोन)\s*(?:नंबर|विवरण)|यूपीआई", _Q)
_REQUEST = re.compile(
    r"\?|\b(?:tell|give|provide|share|confirm|send|type|spell|repeat|batao|bataye|bataiye|bhejo|dijiye)\b"
    r"|बताइए|बताओ|भेजिए|दीजिए", _Q)
_QUESTION_CUE_RE = re.compile(
    r"\?|\b(?:who|what|which|where|how|can\s+you|could\s+you|will\s+you|please\s+(?:tell|send|give|share|spell|type"
    r"|say)|tell\s+me|batao|bataiye|bolo|kya|kaun|kahan|kaise)\b|बताइए|बताओ|क्या|कौन|कहा", _Q)
_SENTENCE_RE = re.compile(r"(?:[^.!?।]|(?<=\d)\.(?=\d))+[.!?।]*")

# What the sender is doing.
_ORG_RE = re.compile(r"\bfrom\s+(?:the\s+)?([A-Z][A-Za-z&.]*(?:\s+[A-Z][A-Za-z&.]*){0,3})")
_ORG_WORDS_RE = re.compile(
    r"\b(?:sbi|hdfc|icici|axis|kotak|pnb|rbi|sebi|trai|cbi|ncb|fedex|dhl|amazon|flipkart|paytm|phonepe|customs"
    r"|cyber\s*(?:cell|police|crime)|police|income\s*tax|electricity|airtel|jio|vodafone|bsnl|uidai)\b", _Q)
_AI_QUESTION_RE = re.compile(
    r"\b(?:are\s+(?:you|u)|r\s+u|is\s+(?:this|it)|am\s+i\s+(?:talking|chatting|speaking)\s+(?:to|with))\s+"
    r"(?:a\s+|an\s+|the\s+|some\s+|just\s+)?(?:real\s+person|real\s+human|human|bot|robot|ai|a\.i\.|machine"
    r"|computer|program|chat\s*bot|automated|recording)\b"
    r"|\b(?:you|u)\s+(?:a\s+)?(?:bot|robot)\s*\?"
    r"|\b(?:bot|robot|ai|machine|insaan|insan)\s+(?:ho|hai|hain)\b"
    r"|\bkya\s+(?:aap|tum|ye|yeh)\s+(?:ek\s+)?(?:bot|robot|ai|machine|insaan|insan)\b"
    r"|(?:आप|तुम|यह)\s+(?:एक\s+)?(?:बॉट|रोबोट|मशीन|इंसान)", _Q)
# The sender asks Meena to recall something said earlier: the same answer again is consistency, not a loop.
_RECALL_RE = re.compile(
    r"\bwhat\s+(?:\w+\s+){0,2}did\s+i\s+(?:give|tell|send|say|share)|\bdo\s+you\s+remember\b|\bwhat\s+did\s+i\s+say\b"
    r"|\b(?:again|once\s+more)\s+what\s+(?:is|was)\b|\bmaine\s+(?:kya|kaunsa|kaun\s*sa)\b|\byaad\s+hai\b"
    r"|मैंने\s+क्या|याद\s+है", _Q)
_ABUSE_RE = re.compile(
    r"\b(?:fuck\w*|f\*+k\w*|motherf\w*|bitch\w*|bastard\w*|whore|slut|asshole|madarchod|maderchod|behenchod"
    r"|bhenchod|benchod|chutiya\w*|randi|harami|haramzad\w*|gaand|bsdk|bhosd\w*)\b"
    r"|मादरचोद|बहनचोद|चूतिया|रंडी|हरामी|भोसड़", _Q)
_INAPPROPRIATE_RE = re.compile(r"\b(?:nudes?|naked|sexy|sex\s*chat|sex\s*video|video\s*call\s+(?:nude|naked))\b", _Q)
_CORRECTION_RE = re.compile(
    r"\b(?:sorry|sry|oops)\b[\s,.:-]*(?:i\s+mean|it\s+is|it's|its|the\s+correct|correct\s+one)|\bi\s+meant?\b"
    r"|\bcorrection\b|\bgalti\s+se\b|\bmera\s+matlab\b|\bsahi\s+(?:wala|number|id|upi)\b|गलती\s+से|मेरा\s+मतलब", _Q)
_INCOMPLETE_RE = re.compile(r"(?:\.\.\.|…|[,:\-]|\b(?:and|or|the|to|my|is|of|aur|ki|ka|ke|se|ko))\s*$", _Q)
# "my number is 98765": a number cue followed by too few digits to be the whole phone or account.
_PARTIAL_NUMBER_RE = re.compile(r"\b(?:number|no|account|a/c|phone|mobile|upi)\b\D{0,15}(?<!\d)\d{3,8}\s*$", _Q)
TOPICS = {
    "kyc": re.compile(r"\bkyc\b|aadhaa?r|\bpan\s*card\b", _Q),
    "secret_request": None,  # mentions_secret()
    "payment": re.compile(r"\bpay\b|payment|transfer|deposit|\bfee\b|charges|\bupi\b|paise|₹|\brs\.?\b|rupees|rupaye", _Q),
    "link": re.compile(r"https?://|www\.|\blink\b", _Q),
    "app_install": re.compile(r"\binstall|\bdownload|\.apk\b|anydesk|teamviewer|quick\s*support|\bapp\b", _Q),
    "screen_share": re.compile(r"screen\s*shar|share\s+(?:your\s+)?screen", _Q),
    "threat": re.compile(r"arrest|police|warrant|\bcbi\b|customs|court|legal\s+action|\bjail\b|\bfir\b|money\s+laundering", _Q),
    "prize": re.compile(r"lottery|prize|lucky\s+draw|winner|\breward|cashback", _Q),
    "job": re.compile(r"\bjob\b|\btasks?\b|work\s+from\s+home|part[\s-]?time|salary|hiring", _Q),
    "investment": re.compile(r"invest|trading|\bstock|returns|profit|crypto|usdt|\bipo\b", _Q),
    "refund": re.compile(r"refund|cancel", _Q),
    "account_block": re.compile(r"\bblock|suspend|deactivat|\bband\s+ho", _Q),
    "parcel": re.compile(r"parcel|courier|package|shipment", _Q),
    "urgency": re.compile(r"urgent|immediately|jaldi|turant|last\s+chance|hurry|right\s+now|within\s+\d+", _Q),
}


def _clip(text: str, n: int = CLIP_CHARS) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= n else text[: n - 3].rstrip() + "..."


def _push(items: list, value, cap: int) -> None:
    if value in items:
        items.remove(value)
    items.append(value)
    del items[:-cap]


def asked_fields(reply: str) -> list[str]:
    """Fields a Meena reply asks for: a sentence that is a question and names the field."""
    out: list[str] = []
    for sentence in _SENTENCE_RE.findall(reply or ""):
        if not _QUESTION_CUE_RE.search(sentence):
            continue
        for fld, rx in _ASK_RE.items():
            if fld not in out and rx.search(sentence):
                if fld == "phone" and _ASK_RE["bank_account"].search(sentence):
                    continue
                out.append(fld)
    return out


def is_ai_question(text: str) -> bool:
    return bool(_AI_QUESTION_RE.search(text or ""))


def topics_of(text: str) -> list[str]:
    out = [t for t, rx in TOPICS.items() if rx is not None and rx.search(text)]
    if mentions_secret(text):
        out.append("secret_request")
    return out


_URL_TOKEN_RE = re.compile(r"(?:https?://|www\.)\S+", _Q)
_CODE_TOKEN_RE = re.compile(r"\b[A-Za-z0-9-]{3,20}\b")
_INTRO_RE = re.compile(r"\b(?:I am|I'm|my name is|this is)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})")


def details_in(text: str) -> list[str]:
    """Identifiers, codes, names and claimed organisations in one sender message, as "kind: value" strings."""
    text = redact_secrets(text or "")[0]
    out: list[str] = [f"{c.kind}: {c.value}" for c in extract(text)]
    for m in _CODE_TOKEN_RE.finditer(_URL_TOKEN_RE.sub(" ", text)):
        code = m.group(0)
        if any(ch.isdigit() for ch in code) and any(ch.isalpha() for ch in code):
            out.append(f"code: {code}")
    out += [f"name: {m.group(1)}" for m in _INTRO_RE.finditer(text)]
    out += [f"from: {m.group(1).rstrip('.')}" for m in _ORG_RE.finditer(text)]
    seen: set[str] = set()
    uniq = []
    for d in out:
        value = d.split(": ", 1)[1].lower()
        if value not in seen:
            seen.add(value)
            uniq.append(d)
    return uniq


@dataclass
class ConversationState:
    processed: int = 0  # history messages folded in
    tail: str = ""  # fingerprint of the last folded message, to detect a different or trimmed history
    known: dict = field(default_factory=dict)  # intel kind -> values the sender gave (latest last, capped)
    superseded: list[str] = field(default_factory=list)  # retracted amounts, kept out of active recall
    claims: list = field(default_factory=list)  # organisations or roles the sender claimed
    asked: dict = field(default_factory=dict)  # field -> how many Meena questions asked for it
    answered: list = field(default_factory=list)  # fields Meena asked for that the sender then gave
    pending: Optional[str] = None  # field of Meena's last question, not answered yet
    topics: list = field(default_factory=list)  # what the sender has talked about
    recent_replies: list = field(default_factory=list)  # last RECENT_REPLIES Meena replies, oldest first
    last_reply: str = ""  # last completed Meena reply
    last_language: str = "en"  # language of the sender's last informative message
    corrections: list = field(default_factory=list)  # sender corrections ("sorry, I mean ..."), latest last
    interrupted: Optional[str] = None  # voice path: Meena text the caller talked over, if the bridge reports it
    last_sender: str = ""  # last sender message (secrets masked, clipped)
    sender_incomplete: bool = False  # the last sender message looks cut off
    sender_silent: bool = False  # the last sender message was empty
    ai_questions: int = 0  # sincere "are you a bot?" questions so far
    ai_asked_last: bool = False
    recall_asked_last: bool = False  # the last sender message asks Meena to recall something said earlier
    disclosed: bool = False  # Meena has said this is an automated assistant
    abuse: int = 0
    inappropriate: bool = False
    off_topic_streak: int = 0  # sender messages in a row with no scam topic and no identifier
    empty_streak: int = 0
    turns_since_new: int = 0  # sender messages since the last new identifier
    sender_turns: int = 0
    persona_turns: int = 0

    def provided(self) -> list[str]:
        have = {_KIND_TO_FIELD[k] for k, v in self.known.items() if v and k in _KIND_TO_FIELD}
        if self.claims:
            have.add("organisation")
        return [f for f in FIELDS if f in have]

    def exhausted(self) -> list[str]:
        return [f for f in FIELDS if self.asked.get(f, 0) >= MAX_ASKS_PER_FIELD]

    def do_not_ask(self) -> list[str]:
        blocked = set(self.provided()) | set(self.exhausted())
        return [f for f in FIELDS if f in blocked]

    def next_ask(self, missing: Sequence[str]) -> Optional[str]:
        """The field to ask about next: wanted, not given, asked fewer than MAX_ASKS_PER_FIELD times, least asked
        first, and not the field just asked and left unanswered when another one is available."""
        blocked = set(self.do_not_ask())
        options = [f for f in missing if f in FIELDS and f not in blocked]
        if len(options) > 1 and self.pending in options:
            options.remove(self.pending)
        return min(options, key=lambda f: (self.asked.get(f, 0), options.index(f))) if options else None

    # ---------- folding messages in ----------
    def _add_known(self, kind: str, value: str) -> bool:
        """Latest last: a value the sender gives again (or corrects to) moves to the end."""
        values = self.known.setdefault(kind, [])
        new = value not in values
        _push(values, value, MAX_VALUES_PER_KIND)
        return new

    def add_sender(self, raw: str) -> None:
        text = redact_secrets(raw or "")[0]
        self.sender_turns += 1
        stripped = text.strip()
        self.sender_silent = not re.sub(r"[\s.?!,]+", "", stripped)
        self.empty_streak = self.empty_streak + 1 if self.sender_silent else 0
        self.last_sender = _clip(stripped)
        if is_informative(stripped):
            self.last_language = detect_language(stripped)
        self.ai_asked_last = is_ai_question(stripped)
        self.recall_asked_last = bool(_RECALL_RE.search(stripped))
        if self.ai_asked_last:
            self.ai_questions += 1
        if _ABUSE_RE.search(stripped):
            self.abuse += 1
        if _INAPPROPRIATE_RE.search(stripped):
            self.inappropriate = True
        if _CORRECTION_RE.search(stripped):
            _push(self.corrections, _clip(stripped, 120), MAX_CORRECTIONS)
        new_fields: set[str] = set()
        got_new = False
        for c in extract(stripped):
            if self._add_known(c.kind, c.value):
                got_new = True
            if c.kind in _KIND_TO_FIELD:
                new_fields.add(_KIND_TO_FIELD[c.kind])
        for m in _ORG_RE.finditer(stripped):
            _push(self.claims, m.group(1).rstrip("."), MAX_VALUES_PER_KIND)
            new_fields.add("organisation")
        for m in _ORG_WORDS_RE.finditer(stripped):
            _push(self.claims, m.group(0).upper() if len(m.group(0)) <= 5 else m.group(0).lower(), MAX_VALUES_PER_KIND)
            new_fields.add("organisation")
        tags = topics_of(stripped)
        for t in tags:
            if t not in self.topics and len(self.topics) < MAX_TOPICS:
                self.topics.append(t)
        self.turns_since_new = 0 if got_new else self.turns_since_new + 1
        relevant = bool(tags or new_fields or self.ai_asked_last)
        self.off_topic_streak = 0 if relevant else self.off_topic_streak + 1
        if self.pending and self.pending in new_fields:
            _push(self.answered, self.pending, len(FIELDS))
            self.pending = None
        self.sender_incomplete = bool(stripped) and bool(
            _INCOMPLETE_RE.search(stripped) or (_PARTIAL_NUMBER_RE.search(stripped) and not new_fields))

    def add_persona(self, text: str) -> None:
        text = (text or "").strip()
        self.persona_turns += 1
        asks = asked_fields(text)
        for f in asks:
            self.asked[f] = self.asked.get(f, 0) + 1
        self.pending = asks[0] if asks else None
        if text:
            _push(self.recent_replies, _clip(text, guard.MAX_REPLY_CHARS), RECENT_REPLIES)
            self.last_reply = self.recent_replies[-1]
        if any(guard.similarity(text, line) >= guard.SIMILARITY_THRESHOLD
               for lines in guard.DISCLOSURES.values() for line in lines):
            self.disclosed = True

    def add_key_facts(self, key_facts: Sequence[str]) -> None:
        """Pinned facts ("Phone they gave: ...") count as known context; they never reorder what the chat gave."""
        for fact in key_facts or ():
            label, sep, value = str(fact).partition(":")
            kind = _LABEL_TO_KIND.get(label.strip().lower())
            value = value.strip()
            if not sep or not kind or not value:
                continue
            if kind == "amount" and value in self.superseded:
                continue
            target = self.claims if kind == "organisation" else self.known.setdefault(kind, [])
            if value not in target and len(target) < MAX_VALUES_PER_KIND:
                target.append(value)

    def view(self, missing: Sequence[str] = (), mode: str = "bait") -> dict:
        """The compact STATE block for the prompt: field names and counts only (values live in KEY FACTS)."""
        out: dict = {"turn": self.sender_turns, "do_not_ask": self.do_not_ask()}
        ask = self.next_ask(missing) if mode == "bait" else None
        if ask:
            out["may_ask"] = ask
        if self.asked:
            out["asked"] = {f: n for f, n in self.asked.items() if n}
        if self.pending:
            out["pending"] = self.pending
        if self.topics:
            out["topics"] = list(self.topics)
        if self.corrections:
            out["corrections"] = list(self.corrections)
        for flag in ("sender_incomplete", "sender_silent", "disclosed"):
            if getattr(self, flag):
                out[flag] = True
        if self.interrupted:
            out["interrupted"] = _clip(self.interrupted, 120)
        return out


def _fingerprint(msg: dict) -> str:
    return hashlib.sha1(f"{msg.get('role')}|{msg.get('text', '')}".encode("utf-8", "replace")).hexdigest()[:16]


def build_state(history: Sequence[dict], key_facts: Sequence[str] = ()) -> ConversationState:
    state = ConversationState()
    _fold(state, history)
    state.add_key_facts(key_facts)
    return state


def _fold(state: ConversationState, history: Sequence[dict]) -> None:
    for msg in history[state.processed:]:
        if msg.get("role") == "scammer":
            state.add_sender(str(msg.get("text", "")))
        elif msg.get("role") == "persona":
            state.add_persona(str(msg.get("text", "")))
    if "amount" in state.known:
        state.superseded = _retracted_amounts(history)
        state.known["amount"] = [v for v in state.known["amount"] if v not in state.superseded]
    state.processed = len(history)
    state.tail = _fingerprint(history[-1]) if history else ""


class ConversationRegistry:
    """One state per case, least recently used evicted past max_cases. A missing or stale state (another history,
    a trimmed one, a restart) is rebuilt from the history it is given."""

    def __init__(self, max_cases: int = MAX_CASES) -> None:
        self.max_cases = max_cases
        self._states: OrderedDict[str, ConversationState] = OrderedDict()

    def __len__(self) -> int:
        return len(self._states)

    def get(self, case_id: str) -> Optional[ConversationState]:
        return self._states.get(case_id)

    def observe(self, case_id: str, history: Sequence[dict], key_facts: Sequence[str] = ()) -> ConversationState:
        state = self._states.get(case_id)
        fresh = (state is None or state.processed > len(history)
                 or (state.processed and _fingerprint(history[state.processed - 1]) != state.tail))
        if fresh:
            interrupted = state.interrupted if state else None
            state = ConversationState(interrupted=interrupted)
        _fold(state, history)
        state.add_key_facts(key_facts)
        self._states[case_id] = state
        self._states.move_to_end(case_id)
        while len(self._states) > self.max_cases:
            self._states.popitem(last=False)
        return state

    def set_interrupted(self, case_id: str, text: Optional[str]) -> None:
        state = self._states.get(case_id)
        if state is not None:
            state.interrupted = _clip(text, CLIP_CHARS) if text else None

    def forget(self, case_id: str) -> None:
        self._states.pop(case_id, None)

    def clear(self) -> None:
        self._states.clear()


registry = ConversationRegistry()


def observe(case_id: str, history: Sequence[dict], key_facts: Sequence[str] = ()) -> ConversationState:
    return registry.observe(case_id, history, key_facts)


def get(case_id: str) -> Optional[ConversationState]:
    return registry.get(case_id)


def forget(case_id: str) -> None:
    registry.forget(case_id)


def reply_language(state: ConversationState, language: str) -> str:
    """Mirror the sender: the detected language of the last message, or the last informative one when the last
    message carries no language signal ("ok", "?", a number)."""
    if not is_informative(state.last_sender) and state.sender_turns > 1:
        return state.last_language
    return language if language in ("en", "hinglish", "hi") else "en"


# ---------- safe disengagement ----------
@dataclass(frozen=True)
class DisengageConfig:
    max_sender_turns: int = 20  # the orchestrator's CLOSE_AT
    abuse_limit: int = 2
    irrelevant_after: int = 6  # sender messages in a row with no scam topic and no identifier
    silent_after: int = 3  # empty sender messages in a row
    wanted: tuple = WANTED
    enough_fields: int = 3  # this many wanted fields given ...
    stale_turns: int = 4  # ... and nothing new for this many sender messages also counts as complete


DISENGAGE_REASONS = ("abusive", "disclosed", "turn_limit", "complete", "silent", "irrelevant")


def should_disengage(state: Optional[ConversationState], config: DisengageConfig = DisengageConfig()) -> Optional[str]:
    """Why the persona should wrap up politely now, or None. Reasons, in priority order: abusive (abuse or sexual
    content), disclosed (Meena said this is an automated assistant), turn_limit, complete (wanted identifiers
    collected), silent (empty messages), irrelevant (nothing scam-related for a while)."""
    if state is None:
        return None
    if state.inappropriate or state.abuse >= config.abuse_limit:
        return "abusive"
    if state.disclosed:
        return "disclosed"
    if state.sender_turns >= config.max_sender_turns:
        return "turn_limit"
    have = set(state.provided()) & set(config.wanted)
    if have >= set(config.wanted) or (len(have) >= config.enough_fields and state.turns_since_new >= config.stale_turns):
        return "complete"
    if state.empty_streak >= config.silent_after:
        return "silent"
    if state.off_topic_streak >= config.irrelevant_after:
        return "irrelevant"
    return None


# ---------- prompt view ----------
def _retracted_amounts(history: Sequence[dict]) -> list[str]:
    sender = [m["text"] for m in history if m.get("role") == "scammer"]
    old = set()
    for _, before, after in amount_corrections(sender):
        old.add(before)
        old.discard(after)
    return sorted(old)


def rolling_summary(history: Sequence[dict], key_facts: Sequence[str] = (), window: int = RECENT_WINDOW) -> Optional[dict]:
    """Older messages that left the recent window, compacted: a count, the identifiers, codes and names the sender
    gave in them (those not already in KEY FACTS, earliest first), and the last few sender and Meena lines,
    clipped and with secrets masked."""
    older = list(history[:-window]) if window else list(history)
    if not older:
        return None
    withdrawn = {"amount: " + value for value in _retracted_amounts(history)}
    pinned = " ".join(str(f) for f in key_facts or ()).lower()
    details: list[str] = []
    for m in older:
        if m.get("role") != "scammer":
            continue
        for d in details_in(str(m.get("text", ""))):
            if d not in withdrawn and d.split(": ", 1)[1].lower() not in pinned and d not in details:
                details.append(d)
    sender = [_clip(redact_secrets(str(m.get("text", "")))[0], SUMMARY_LINE_CHARS)
              for m in older if m.get("role") == "scammer"]
    meena = [_clip(str(m.get("text", "")), SUMMARY_LINE_CHARS) for m in older if m.get("role") == "persona"]
    out: dict = {"older_messages": len(older)}
    if details:
        out["details_given"] = details[:SUMMARY_DETAILS]
    out["sender_said"] = sender[-SUMMARY_SENDER_LINES:]
    out["meena_said"] = meena[-SUMMARY_MEENA_LINES:]
    return out


def recent_window(history: Sequence[dict], window: int = RECENT_WINDOW) -> list[dict]:
    """The last window messages, roles renamed for the prompt, each clipped, secrets masked in sender text."""
    return [{"role": "other_person" if m.get("role") == "scammer" else "meena",
             "text": _clip(redact_secrets(str(m.get("text", "")))[0] if m.get("role") == "scammer"
                           else str(m.get("text", "")), WINDOW_TEXT_CHARS)}
            for m in history[-window:]]


def state_json(state: ConversationState, missing: Sequence[str] = (), mode: str = "bait") -> str:
    return json.dumps(state.view(missing, mode), ensure_ascii=False, separators=(",", ":"))


# ---------- the last word on a generated reply ----------
def _without_questions_about(text: str, blocked: set[str]) -> str:
    kept = [s.strip() for s in _SENTENCE_RE.findall(text) if not (set(asked_fields(s)) & blocked)]
    return " ".join(k for k in kept if k).strip()


def finalize_reply(state: ConversationState, text: str, language: str, mode: str) -> tuple[str, list[str]]:
    """Apply the conversation rules to a model reply before it leaves the persona:
    - a sincere "are you a bot?" gets a neutral deflection the first time and an honest acknowledgement after
      that, never a human claim;
    - the reply guard runs with this case's recent replies (no repeats, no reused filler, safe canned lines); a
      recall question ("what code did I give you?") may get the same answer again;
    - a question about a field the sender already gave, or one already asked MAX_ASKS_PER_FIELD times, is cut
      from the reply; if nothing else is left, the reply becomes a varied line that asks for nothing."""
    recent = list(state.recent_replies)
    if state.ai_asked_last and mode != "wrap_up":
        if state.ai_questions >= 2 or state.disclosed:
            line, flag = guard.disclosure(language, recent), "disclosed"
        else:
            line, flag = guard.deflection(language, recent), "ai_question"
        out, flags = guard.reply_guard(line, language)
        return out, [flag] + flags
    out, flags = guard.reply_guard(text, language, recent=recent, mode=mode,
                                   allow_repeat=state.recall_asked_last)
    if any(value not in state.known.get("amount", ()) for value, _ in amounts(out)):
        return guard.varied_line(language, mode, recent), flags + ["unsupported_amount"]
    blocked = set(state.do_not_ask())
    reasked = [f for f in asked_fields(out) if f in blocked]
    if reasked:
        flags.append("re_ask:" + ",".join(reasked))
        rest = _without_questions_about(out, blocked)
        if len(guard.normalise(rest).split()) >= 2 and not guard.is_repeat(rest, recent):
            out = rest
        else:
            out = guard.varied_line(language, mode, recent)
    # Apply even on the first turn. Knowing a topic does not authorise asking for a private value.
    if any(_PRIVATE_FIELD.search(part) and _REQUEST.search(part) for part in _SENTENCE_RE.findall(out)):
        flags.append("private_request")
        if language == "en" and "phone" in asked_fields(out):
            line = "I can't call you back. Let's keep this here."
            if not guard.is_repeat(line, recent):
                return line, flags
        return guard.varied_line(language, mode, recent), flags
    if "?" in out and not state.recall_asked_last:
        questions = [q for line in recent for q in _SENTENCE_RE.findall(line) if "?" in q]
        parts = _SENTENCE_RE.findall(out)
        kept = [p.strip() for p in parts if "?" not in p or not guard.is_repeat(p, questions)]
        if len(kept) < len(parts):
            flags.append("repeat_question")
            rest = " ".join(kept)
            out = rest if rest and not guard.is_repeat(rest, recent) else guard.varied_line(language, mode, recent)
    return out, flags
