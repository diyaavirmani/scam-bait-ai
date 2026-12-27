"""Automated-interaction classifier: human, automated (prerecorded, IVR, marketing, transactional) or mixed.

Local, deterministic and cheap: no model calls, no I/O, no audio. Each line is capped at MAX_TEXT_CHARS, only the
newest MAX_OBSERVATIONS observations and MAX_TOTAL_CHARS of caller text are read, and every rule is a set lookup, a
padded substring check or a token-window scan, so the work is linear in the capped text.

Scoring: each fired signal adds its weight to the automated side (weight > 0) or to the live-person side
(weight < 0). No single signal reaches DECIDE, so a label needs at least two signals on one side and a lead of
MARGIN over the other side; anything less is "unknown". Commercial vocabulary only sets commercial_intent and
never votes on automation.

It says nothing about fraud, AI-generated speech or who is speaking: an automated call is not evidence of fraud and
a human caller is not evidence of legitimacy. Fraud is a separate assessment made elsewhere.

classification_version counts label changes for the session; the earlier labels are kept in the "history" signal.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Optional, Sequence

from app.domain import InteractionAssessment, Signal, TurnObservation
from app.models import MAX_TEXT_CHARS

MAX_OBSERVATIONS = 120
MAX_TOTAL_CHARS = 24000
MIN_WORDS = 4  # fewer caller words than this is never enough to label a session
DECIDE = 0.5
MARGIN = 0.2
LINE_AUTO, LINE_HUMAN, LINE_MARGIN = 0.3, 0.25, 0.15  # per-line labels, used only to find where a session changes
LONG_SPEECH_MS, VERY_LONG_SPEECH_MS = 12000, 20000
RESPONSE_GAP_MS = (150, 4000)  # a caller line that starts this long after the persona stopped reads as a reply
SHORT_LINE_WORDS = 12
REPEAT_N = 5
HISTORY_LIMIT = 20
MAX_LISTED = 6
UNKNOWN_INSUFFICIENT, UNKNOWN_AMBIGUOUS = 0.1, 0.25

_TOKEN_RE = re.compile(r"[\w\u0900-\u0963\u0966-\u097f]+")  # \w alone splits Devanagari at vowel signs


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(unicodedata.normalize("NFC", text).lower())


def _words(*items: str) -> frozenset[str]:
    return frozenset(t for item in items for t in _tokens(item))


def _phrases(*items: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(" ".join(_tokens(p)) for p in items))


# digit-selection instructions: a verb next to an option number ("press 1", "1 dabayein", "ek dabaiye")
_IVR_VERBS = _words("press", "dial", "select", "reply", "dabayein", "dabaye", "dabaiye", "dabaen", "dabayen", "dabaayein",
                    "dabaaye", "dabaaiye", "dabao", "dabaiyega", "दबाएं", "दबाएँ", "दबाइए", "दबाइये", "दबाये",
                    "दबायें", "choose", "chunein", "chuniye", "chune", "चुनें", "चुनिए", "चुनिये")
_NUMBER_WORDS = _words("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "star", "hash",
                       "ek", "do", "teen", "char", "chaar", "paanch", "panch", "chhe", "saat", "aath", "nau", "shunya",
                       "एक", "दो", "तीन", "चार", "पांच", "पाँच", "छह", "सात", "आठ", "नौ", "शून्य")
_IVR_PHRASES = _phrases("main menu", "repeat this menu", "repeat the menu", "repeat these options",
                        "following options", "dobara sunne ke liye", "menu dobara", "मुख्य मेनू",
                        "दोबारा सुनने के लिए")

# scripted or announcement phrasing that a live caller rarely uses
_ANNOUNCE_WORDS = _words("automated", "swachalit", "prerecorded", "स्वचालित")
_ANNOUNCE_PHRASES = _phrases(
    "this is an automated call", "this is an automated message", "automated call", "automated message",
    "recorded announcement", "recorded call", "automated alert", "recorded message", "pre recorded",
    "this is a recorded", "do not reply", "please do not reply", "virtual assistant", "automated assistant",
    "thank you for calling", "your call is important to us", "this call may be recorded",
    "for quality and training purposes", "for quality purposes", "stay on the line", "please hold",
    "important message from", "this call is from", "reminder from", "notice from", "alert from",
    "we connect you", "you are being connected", "no action is required", "no action is needed",
    "dear customer", "dear valued customer", "to unsubscribe", "to opt out", "terms and conditions apply",
    "t c apply", "this is a reminder", "this is to inform you", "this is to remind you", "we are pleased to inform",
    "kindly note", "for more details visit", "for more information visit", "welcome to",
    "se sandesh hai", "ki taraf se", "priya abhibhavak", "ke liye dhanyavaad", "aapka swagat hai",
    "एक सूचना", "सभी ग्राहकों", "dear parents", "dear students", "dear members",
    "yeh ek swachalit call hai", "ye ek swachalit call hai", "recorded sandesh", "call karne ke liye dhanyavaad",
    "dhanyavaad call karne ke liye", "kripya dhyan dein", "line par bane rahein", "line par bane rahe",
    "priya grahak", "aapki call hamare liye mahatvapurn hai", "jawab na dein", "reply na karein",
    "aapko suchit kiya jata hai", "adhik jankari ke liye",
    "यह एक स्वचालित कॉल है", "प्रिय ग्राहक", "कृपया ध्यान दें", "कॉल करने के लिए धन्यवाद", "लाइन पर बने रहें",
    "जवाब न दें", "सूचित किया जाता है", "अधिक जानकारी के लिए", "रिकॉर्डेड संदेश")

# markers of a live person talking with the other side
_LIVE_WORDS = _words("hello", "helo", "hallo", "hellow", "haanji", "hanji", "achha", "acha", "accha", "arre", "arey",
                     "yaar", "bhaiya", "hmm", "umm", "uh", "huh", "boliye", "bolo", "batao", "bataiye", "suniye",
                     "suno", "ruko", "rukiye", "samjhe", "हेलो", "हैलो", "अच्छा", "भैया", "बोलिए", "बताइए",
                     "सुनिए", "रुकिए")
_LIVE_PHRASES = _phrases(
    "thank you for holding", "sorry for the wait", "how can i help", "how may i help", "i can see",
    "bol raha hoon", "bol rahi hoon", "bol raha hun", "bol rahi hun", "बोल रहा हूँ", "बोल रही हूँ",
    "can you hear me", "can you hear", "are you there", "hello hello", "who is this", "who are you",
    "who is speaking", "what is your name", "your good name", "my name is", "i am calling", "i m calling",
    "i am speaking", "speaking from", "one minute", "one second", "just a minute", "hold on", "listen to me",
    "do you understand", "what happened", "tell me", "i mean", "i told you", "as i said", "yes sir", "ok sir",
    "okay sir", "no sir", "sorry sir", "yes madam", "ok madam", "haan ji", "ji haan", "ji sir", "haan bolo",
    "haan boliye", "sun rahe ho", "sun rahe hain", "sun rahi ho", "sunai de raha", "sunai de rahi", "awaaz aa rahi",
    "aawaz aa rahi", "awaz aa rahi", "aap kaun", "kaun bol raha", "kaun bol rahe", "kya hua", "kya bol rahe",
    "ek minute", "theek hai", "thik hai", "mera naam", "aapka naam", "main bol raha", "main bol rahi",
    "hum bol rahe", "सुन रहे", "आवाज़ आ रही", "आवाज आ रही", "हाँ जी", "हां जी", "जी हाँ", "एक मिनट", "आप कौन",
    "कौन बोल रहा", "क्या हुआ", "मेरा नाम", "आपका नाम", "ठीक है")
_QUESTION_STARTS = _words("what", "who", "why", "where", "when", "how", "which", "kya", "kaun", "kyun", "kyon",
                          "kahan", "kab", "kaise", "kitna", "क्या", "कौन", "क्यों", "कहाँ", "कब", "कैसे", "कितना")
_ANSWER_STARTS = _words("yes", "yeah", "no", "haan", "han", "nahi", "nahin", "ji", "ok", "okay", "हाँ", "हां",
                        "नहीं", "जी")
_STOP = _words("this", "that", "with", "from", "your", "yours", "have", "what", "will", "there", "their", "about",
               "they", "them", "then", "when", "which", "would", "could", "should", "been", "were", "here", "just",
               "like", "into", "only", "also", "very", "some", "more", "than", "does", "please", "kripya", "okay",
               "hello", "sorry", "thank", "thanks", "nahi", "haan", "hain", "aapka", "aapki", "aapke", "mera",
               "meri", "mere", "kuch", "abhi", "phir", "theek", "achha", "madam", "आपका", "आपकी", "नहीं")

# Structure of an announcement or a dialogue, independent of its subject. Keep only the
# presence of these features in the assessment, never a name, amount or reference.
_HINDI_CONTEXT = _words("hoon hun hu bol raha rahi aap aapko abhi")
_PERSONAL = _words("i me myself maine mujhe mera mere meri mujhse humne",
                   "मैं मैंने मुझे मेरा मेरे मेरी मुझसे")
_ADDRESS = _words("sir madam mrs mr ms aunty uncle didi bhai bhaiya ji yaar mum mom dad brother sis",
                  "जी सर मैडम भाई दीदी माँ यार")
_DIRECT = _words("you your yours aap aapne aapko aapka aapki aapke tum tumne tumhe tumhara tumhari tu",
                 "आप आपने आपको आपका आपकी आपके तुम तुमने तुम्हें तुम्हारा")
_RESPONSES = _ANSWER_STARTS | _words("sure sorry actually alright exactly thanks haanji achha bilkul dekhiye nahi nahin",
                    "अरे हाँ नहीं बिल्कुल देखिए")
_REPORTING = _phrases("i received", "i got", "sent me", "asked me", "told me", "forwarded me",
                      "was sent to me", "someone said", "is this real", "is it real", "is this genuine",
                      "mujhe ek", "mere paas", "मुझे एक", "मेरे पास")
_MENU_CONTEXT = _phrases("to speak", "for english", "for hindi", "to continue", "to register",
                         "to apply", "to hear", "to connect", "say or press", "ke liye", "के लिए")
_DISCLOSURE = _words("automated prerecorded swachalit स्वचालित रिकॉर्डेड")
_BROADCAST = _words("message alert call announcement system assistant sandesh कॉल संदेश")
_SYSTEM = re.compile(
    r" (?:automated|automatic|auto|recorded|pre ?recorded|virtual|system generated|computer generated|swachalit|स्वचालित|रिकॉर्डेड|स्वत:|रिकॉर्ड (?:किया|की)(?: गया| हुआ| हुई)?)"
    r"(?: [^ ]+){0,2} (?:assistant|service|system|response|reply|notification|survey|notice|information|schedule|"
    r"recording|reminder|confirmation|announcement|helpline|update|menu|bot|message|call|alert|prompt|voice|"
    r"line|desk|check|instructions|offer|receipt|verification|sandesh|seva|suchna|soochna|"
    r"सहायक|सूचना|सेवा|संदेश|कॉल|घोषणा|मेनू|जवाब|पुष्टि|उत्तर|जाँच|आवाज़) "
    r"| (?:welcome to (?:[^ ]+ ){0,4}bot|bot mein (?:aapka )?swa+gat|computer voice|you are listening to a recording|"
    r"your (?:position|place) in (?:line|the queue)|computer se (?:[^ ]+ ){1,3}transfer|you are being connected) "
    r"| (?:chatbot|ivr) (?:here|hoon|hun|hai|speaking|menu|system) "
    r"| (?:this|i|our) (?:is|am|m) (?:a |an |your )?(?:chatbot|bot|recording) ")
_TRANSFER = _phrases("transfer you", "pass you", "switch you", "connect you to", "forward you")
_ATTRIBUTED = _phrases("it said", "it says", "message says", "they said", "the recording says", "the bot said",
                       "i read", "i heard", "reading out", "it read", "usne kaha", "लिखा है", "कहा कि")
_INTRODUCTION = re.compile(
    r" (?:this is|i m|i am|main|मैं) [^ ]+ (?:from|at|here|speaking|hoon|hun|bol|हूँ|हूं|बोल) "
    r"| (?:hello |hi )?[^ ]+ (?:here|speaking) (?:from|how|can|i|did|you) "
    r"| (?:mai[n]?|मैं) (?:[^ ]+ ){1,4}(?:bol rah[ai]|बोल रह[ाी]) "
    r"| (?:i am|i m|this is) (?:the |a |an )?(?:human|agent|representative|operator) "
    r"| (?:i can see|i have|i ve) (?:your|the) (?:case|notes|request|ticket|file) ")
# Match introductions before removing punctuation. "I am transferring you
# to a recording" describes a *future* segment. Do not count it as one.
_INTRO_CLAUSE = re.compile(
    r"^(?:(?:hi|hello|hey|namaste|नमस्कार)[,!. ]+)?(?:"
    r"(?:it['’]s|it is|i['’]m|this is|i am) (?-i:[A-Z][a-z]+)[,!.]"
    r"|(?:main|mai|मैं) (?!menu\b)[^ ,।.!?]+(?: (?:ji|ma['’]?am|sir|madam|जी|सर|मैडम))?(?:[,।.!]|(?: [^ ,।.!?]+){0,3} (?:se|से|हूँ|हूं|hoon|hun)(?=[ ,।.!]))"
    r"|[^ ,।.!?]+ (?:here|speaking|bol rah[ai]|बोल रह[ाी]|hoon|hun|हूँ|हूं)(?=[ ,।.!])"
    r"|[^ ,।.!?]+ from (?:[^ ,.!?]+ ){1,4}here\b)", re.I)
_TRANSFER_NOTICE = re.compile(
    r" (?:i|i ll|let me|i m|i will|we ll|main|मैं) (?:[^ ]+ ){0,7}"
    r"(?:play|switch|pass|transfer|connect|put on|लगा|जोड़[^ ]*|sunaa?\w*|laga|daal) "
    r"| (?:से जोड़[^ ]*|to the recording|put you through) "
    r"| (?:now|ab|अब|आगे|अगले|will|next) (?:[^ ]+ ){0,5}"
    r"(?:recording|machine|recorder|automated|automatic|bot|मशीन|स्वचालित|रिकॉर्ड|रिकॉर्डिंग|यंत्र) "
    r"| (?:bot|menu|recording|machine|automatic|automated) (?:[^ ]+ ){0,4}(?:will|next|take over|ab) ")
_RECORDING_START = re.compile(
    r"^ (?:recorded|recording|robot|(?:[^ ]+ ){1,3}(?:recording|robot|information line)|system (?:update|alert)) ")
_ROUTING = _phrases("press a key", "choose an option", "select an option", "select from", "to repeat",
                    "choose from", "stay connected", "vikalp chunein", "विकल्प चुनें", "विकल्प चुनिए",
                    "विकल्प के लिए", "दोहराने के लिए")
_TRANSFERRED = _phrases("taking over", "picked up your", "you mentioned", "you were saying",
                        "aapne bataya", "aapne kaha", "आपने बताया", "आपने कहा", "मैं देख रही", "मैं देख रहा")

_ONE_WAY = _phrases("do not reply", "no reply", "no action required", "no response required",
                    "unmonitored", "reply na karein", "jawab na dein", "उत्तर न दें", "जवाब न दें")
_GENERIC_OPENING = _phrases("dear customer", "welcome to", "dear valued customer", "priya grahak", "प्रिय ग्राहक")
_NOTICE_VERBS = _words("debited credited dispatched rescheduled postponed refunded declined deposited",
                       "जमा निकासी डेबिट क्रेडिट")
_NOTICE_STATUS = _phrases("has been debited", "debit ho", "credit ho", "payment received", "is scheduled", "is confirmed", "is due", "is ready", "has been shipped", "has been registered",
                          "out for delivery", "are ready", "will remain closed", "begin on", "is postponed",
                          "will be delivered", "was made", "is generated", "is held", "ends in", "due date",
                          "ki gayi", "kiya jayega", "antim tareekh", "safal rahi", "किए गए", "देय है", "देय तिथि")
_NOTICE_DETAIL = _words("ref reference ending tracking am pm today tomorrow yesterday monday tuesday wednesday",
                        "thursday friday saturday sunday aaj kal baje तारीख बजे आज कल शनिवार रविवार",
                        "january february march april may june july august september october november december")


# commercial vocabulary: sets commercial_intent only
_PROMO_WORDS = _words("loan", "loans", "offer", "offers", "discount", "discounts", "cashback", "sale", "property",
                      "properties", "flat", "flats", "apartment", "apartments", "villa", "villas", "plot", "plots",
                      "bhk", "preapproved", "insurance", "chhoot", "chhut", "muft", "लोन", "ऑफर", "छूट", "प्रॉपर्टी",
                      "फ्लैट", "प्लॉट", "कैशबैक", "मुफ्त", "ब्याज")
_PROMO_PHRASES = _phrases("credit card", "pre approved", "personal loan", "home loan", "interest rate",
                          "lowest interest", "apply now", "limited period", "limited time", "special offer",
                          "exclusive offer", "book now", "booking open", "bookings open", "lifetime free",
                          "zero processing fee", "instant approval", "easy emi", "no cost emi", "low emi",
                          "loan chahiye", "क्रेडिट कार्ड")
_TRANS_WORDS = _words("delivery", "delivered", "shipment", "shipped", "dispatched", "parcel", "courier", "package",
                      "appointment", "reminder", "scheduled", "debited", "credited", "transaction", "balance", "pnr",
                      "statement", "refund", "renewal", "डिलीवरी", "ऑर्डर", "पार्सल", "डेबिट", "अपॉइंटमेंट",
                      "रिमाइंडर", "भुगतान")
_TRANS_PHRASES = _phrases("your order", "order number", "order id", "out for delivery", "will be delivered",
                          "due date", "bill amount", "your bill", "payment received", "payment due", "premium due",
                          "booking confirmed", "aapka order", "khate se", "khate mein", "jama kiye", "jama hue",
                          "aapka bill", "खाते से", "खाते में", "जमा किए")
_SERVICE_WORDS = _words("complaint", "feedback", "survey", "maintenance", "outage", "shikayat", "शिकायत")
_SERVICE_PHRASES = _phrases("customer care", "customer service", "service request", "ticket number",
                            "complaint number", "rate our service", "service will be", "power cut", "water supply",
                            "network upgrade")
_INTENT_ORDER = ("transactional", "service", "promotional")  # tie order: never call a tie marketing


def _found(words: set[str], joined: str, singles: frozenset[str], phrases: tuple[str, ...]) -> set[str]:
    hits = set(words & singles)
    hits.update(p for p in phrases if f" {p} " in joined)
    # one utterance counts once: drop a hit that is part of a longer hit ("automated call" in "this is an ...")
    return {h for h in hits if not any(h != o and f" {h} " in f" {o} " for o in hits)}


def _ivr(tokens: list[str]) -> set[str]:
    hits: set[str] = set()
    n = len(tokens)
    for i, tok in enumerate(tokens):
        if tok not in _IVR_VERBS:
            continue
        for j in (i + 1, i - 1, i + 2, i - 2):  # nearest option number first
            if 0 <= j < n and (tokens[j] in _NUMBER_WORDS or (tokens[j].isdigit() and len(tokens[j]) <= 2)):
                hits.add(f"{tok} {tokens[j]}" if j > i else f"{tokens[j]} {tok}")
                break
    return hits


@dataclass
class _Line:
    tokens: list[str]
    duration_ms: Optional[int]
    overlapped: Optional[bool]
    gap_ms: Optional[int]
    ivr: set[str] = field(default_factory=set)
    announce: set[str] = field(default_factory=set)
    live: set[str] = field(default_factory=set)
    promo: set[str] = field(default_factory=set)
    trans: set[str] = field(default_factory=set)
    service: set[str] = field(default_factory=set)
    short_question: bool = False
    answered: bool = False
    personal: bool = False
    address: bool = False
    direct: bool = False
    responds: bool = False
    reported: bool = False
    option: bool = False
    broadcast: bool = False
    notification: bool = False
    details: bool = False
    self_introduction: bool = False
    transfer_notice: bool = False
    directive: bool = False
    escalation: bool = False
    advisory: bool = False


# A second, distinct instruction after an opening pitch can be a reply even
# without a greeting. Neither a subject (KYC, payment) nor a URL is a reply.
_DIRECTIVE = re.compile(
    r"\b(?:call|contact|fill|install|forward|deposit|send|whatsapp|pay to|share|join|register|"
    r"kijiye|daaliye|bhejo|karo|jama|karni hogi)\b|कॉल कर|संपर्क कर|करवाइए|भेजें|जमा कर", re.I)
_ESCALATION = re.compile(
    r"\b(?:otherwise|unless|only \d+|last warning|screenshot|receipt|on the page|to me here|"
    r"before midnight|pehle|hata diya|lagega|assistant ko|mujhe|step by step|waapas|manager)\b"
    r"|वरना|देर करने|हमेशा के लिए|नहीं किया तो", re.I)
_ADVISORY = re.compile(
    r"\b(?:hang up|cut the call|call kaat|report karo|warn your|tell your family)\b"
    r"|कॉल काट|रिपोर्ट कर|को ज़रूर बता", re.I)


def _context(line: _Line, words: set[str], joined: str, text: str, announced: bool) -> None:
    """Keep contextual cues separate from neutral subject/intent vocabulary."""
    def contains(phrases: tuple[str, ...]) -> bool:
        return any(f" {p} " in joined for p in phrases)

    line.reported = contains(_REPORTING) or contains(_ATTRIBUTED) or bool(re.search(
        r'["“‘].{0,60}(?:press|recorded|automated|automatic|bot|स्वचालित|रिकॉर्ड)', text, re.I))
    # A promised transfer is not itself the next speaker.
    question = line.tokens[0] in _QUESTION_STARTS or ("or" in words and not words & _IVR_VERBS
                and bool(words & {"human", "person", "real", "agent"}))
    introduction = bool(_INTRO_CLAUSE.search(text.strip()) or _INTRODUCTION.search(joined)
                        or contains(("my name is", "mera naam", "मेरा नाम")))
    line.transfer_notice = bool(not line.reported and _TRANSFER_NOTICE.search(joined)
                                and (introduction or words & _PERSONAL or "main" in words))
    promised = line.transfer_notice or contains(_TRANSFER) and bool(words & _PERSONAL)
    if not (question or line.reported or promised) and (
            _SYSTEM.search(joined) or announced and _RECORDING_START.search(joined)):
        line.announce.add("system identification")
        line.live.clear()
        line.broadcast = True
        return

    # Disambiguate the Hindi pronoun "main" from "main menu", etc. A possessive
    # in a navigation instruction ("under My Documents") is not self-reference.
    line.personal = bool(words & _PERSONAL or ("my" in words and " under my " not in joined)
                         or ("main" in words and words & _HINDI_CONTEXT))
    line.address = bool(words & _ADDRESS) or " ma am " in joined
    line.direct = bool(words & _DIRECT)
    line.responds = line.tokens[0] in _RESPONSES
    line.self_introduction = (" this is " in joined and (line.address or "speaking" in words)
                              or " my name is " in joined or bool(_INTRODUCTION.search(joined)))
    # Do not classify a notice described by its recipient as a recording.
    if line.personal and contains(_TRANSFERRED):
        line.responds = True
    if introduction and not line.reported:
        line.self_introduction = True
        line.personal = True
    if line.reported or promised or contains(_TRANSFER):
        line.ivr.clear()
        line.announce.clear()
    elif not (line.personal or line.address or line.responds):
        line.option = bool(line.ivr and (len(line.ivr) > 1 or contains(_MENU_CONTEXT)))
        if contains(_ROUTING) and (line.ivr or line.announce or words & _IVR_VERBS):
            line.option = True
            line.ivr.add("routing prompt")
        line.broadcast = bool((words & _DISCLOSURE and words & _BROADCAST)
                              or " we connect you " in joined or " you are being connected " in joined)
        line.notification = contains(_NOTICE_STATUS) or bool(words & _NOTICE_VERBS)
        # A broadcast can identify itself by its one-way delivery constraints.
        if contains(_ONE_WAY) and (line.trans or line.notification or line.service):
            line.announce.add("one way")
            line.broadcast = True
        if " this is a promotional " in joined and words & _BROADCAST:
            line.announce.add("broadcast identification")
            line.broadcast = True
        line.details = bool(words & _NOTICE_DETAIL or any(t.isdigit() for t in words))


def _observation(o) -> TurnObservation:
    return o if isinstance(o, TurnObservation) else TurnObservation.model_validate(o)


def _lines(observations: Sequence[TurnObservation]) -> list[_Line]:
    obs = [_observation(o) for o in list(observations)[-MAX_OBSERVATIONS:]]
    budget, start = MAX_TOTAL_CHARS, 0
    for i in range(len(obs) - 1, -1, -1):  # newest caller text first, up to MAX_TOTAL_CHARS
        if obs[i].role == "caller":
            budget -= min(len(obs[i].text or ""), MAX_TEXT_CHARS)
            if budget < 0:
                start = i + 1
                break
    lines: list[_Line] = []
    persona_words: Optional[set[str]] = None  # content words of the persona line right before this caller line
    persona_asked = False
    for o in obs[start:]:
        text = (o.text or "")[:MAX_TEXT_CHARS]
        tokens = _tokens(text)
        if o.role == "persona":
            persona_words = {t for t in tokens if len(t) >= 4 and t not in _STOP}
            persona_asked = "?" in text
            continue
        if not tokens:
            continue
        words, joined = set(tokens), " " + " ".join(tokens) + " "
        duration = (o.end_ms - o.start_ms) if (o.start_ms is not None and o.end_ms is not None
                                               and o.end_ms >= o.start_ms) else None
        line = _Line(tokens=tokens, duration_ms=duration, overlapped=o.overlapped_persona, gap_ms=o.response_gap_ms)
        line.ivr = _ivr(tokens) | _found(words, joined, frozenset(), _IVR_PHRASES)
        line.announce = _found(words, joined, _ANNOUNCE_WORDS, _ANNOUNCE_PHRASES)
        line.live = _found(words, joined, _LIVE_WORDS, _LIVE_PHRASES)
        line.promo = _found(words, joined, _PROMO_WORDS, _PROMO_PHRASES)
        line.trans = _found(words, joined, _TRANS_WORDS, _TRANS_PHRASES)
        line.service = _found(words, joined, _SERVICE_WORDS, _SERVICE_PHRASES)
        _context(line, words, joined, text, bool(lines and lines[-1].transfer_notice))
        line.directive = bool(_DIRECTIVE.search(text))
        line.escalation = bool(_ESCALATION.search(text))
        line.advisory = bool(_ADVISORY.search(text))
        short = len(tokens) <= SHORT_LINE_WORDS
        line.short_question = short and ("?" in text or tokens[0] in _QUESTION_STARTS)
        if not line.broadcast and persona_words is not None and len(tokens) <= 25 and o.overlapped_persona is not True:
            line.answered = bool(persona_words & {t for t in tokens if len(t) >= 4}) or (
                persona_asked and tokens[0] in _ANSWER_STARTS)
        persona_words = None
        lines.append(line)
    return lines


def _repeated(lines: list[_Line]) -> int:
    """Distinct word 5-grams (with at least 3 different words) said more than once: a looped recording."""
    seen: set[tuple[str, ...]] = set()
    repeated: set[tuple[str, ...]] = set()
    for line in lines:
        t = line.tokens
        for i in range(len(t) - REPEAT_N + 1):
            gram = tuple(t[i:i + REPEAT_N])
            if gram in repeated or len(set(gram)) < 3:
                continue
            if gram in seen:
                repeated.add(gram)
            else:
                seen.add(gram)
    return len(repeated)


def _listed(values: set[str]) -> list[str]:
    return sorted(values)[:MAX_LISTED]


@dataclass
class _Segment:
    label: str
    confidence: float
    kind: str
    intent: str
    auto: float
    human: float
    signals: list[tuple[str, object, float, str]]


def _score(lines: list[_Line]) -> _Segment:
    sig: list[tuple[str, object, float, str]] = []

    def union(attr: str) -> set[str]:
        return set().union(*(getattr(ln, attr) for ln in lines))

    ivr, announce, live = union("ivr"), union("announce"), union("live")
    words = sum(len(ln.tokens) for ln in lines)
    short_q = sum(ln.short_question for ln in lines)
    # A document title by itself is not evidence of a recorded speaker.
    if announce == {"notice from"} and not any(ln.notification or ln.broadcast or ln.ivr for ln in lines):
        announce.clear()
    # automated side
    if ivr:
        sig.append(("ivr_instructions", _listed(ivr), 0.4 if len(ivr) >= 2 else 0.25,
                    "digit-selection instructions or menu phrasing"))
    if announce:
        strength = 0.2 if announce.issubset(_GENERIC_OPENING) else (0.4 if len(announce) >= 2 else 0.3)
        sig.append(("scripted_announcement", _listed(announce), strength,
                    "announcement or scripted phrasing"))
    options = sum(ln.option for ln in lines)
    if options:
        sig.append(("menu_routing", options, 0.3, "numbered choices with a destination or alternative"))
    broadcasts = sum(ln.broadcast for ln in lines)
    if broadcasts:
        sig.append(("broadcast_disclosure", broadcasts, 0.3, "system announcement or connection notice"))
    notices = sum(ln.notification for ln in lines)
    if notices:
        sig.append(("status_notice", notices, 0.3, "impersonal status update or scheduled event"))
    details = sum(ln.details for ln in lines)
    if details and (notices or announce.difference(_GENERIC_OPENING)):
        sig.append(("notice_details", details, 0.2, "reference, time or numeric detail within a notice"))
    durations = [ln.duration_ms for ln in lines if ln.duration_ms is not None]
    if durations:
        longest = max(durations)
        if longest >= LONG_SPEECH_MS:
            sig.append(("long_uninterrupted_speech", longest, 0.3 if longest >= VERY_LONG_SPEECH_MS else 0.2,
                        "longest caller utterance in ms, from transcript timings"))
    else:
        most = max(len(ln.tokens) for ln in lines)
        if most >= 25:
            sig.append(("long_line_text", most, 0.2 if most >= 40 else 0.15,
                        "no timings: words in the longest caller line"))
    repeats = _repeated(lines)
    substantive = [tuple(ln.tokens) for ln in lines if len(ln.tokens) >= REPEAT_N]
    if len(set(substantive)) < len(substantive):
        sig.append(("repeated_line", True, 0.15, "verbatim repetition of a substantive utterance"))
    if repeats:
        sig.append(("repeated_phrases", repeats, 0.3 if repeats >= 4 else 0.15,
                    f"distinct {REPEAT_N}-word phrases said more than once in the session"))
    known = [ln.overlapped for ln in lines if ln.overlapped is not None]
    over = sum(1 for v in known if v)
    if over and over * 2 >= len(known):
        sig.append(("talks_over_persona", f"{over}/{len(known)}", 0.2 if over >= 2 else 0.1,
                    "caller lines that kept going over the persona"))
    if words >= 20 and not live and not short_q:
        sig.append(("no_live_markers", words, 0.1, "20 or more caller words with no conversational marker"))
    # live-person side
    if live:
        sig.append(("live_conversation_markers", _listed(live),
                    -(0.4 if len(live) >= 5 else 0.35 if len(live) >= 3 else 0.25 if len(live) == 2 else 0.15),
                    "greetings, checks and replies a live person uses"))
    personal = sum(ln.personal for ln in lines)
    if personal:
        sig.append(("first_person", personal, -0.3, "sender refers to themselves or their circumstances"))
    address = sum(ln.address for ln in lines)
    if address:
        sig.append(("personal_address", address, -0.25, "addresses a person by relation or honorific"))
    responds = sum(ln.responds for ln in lines)
    if responds:
        sig.append(("acknowledgement", responds, -0.2, "answers, acknowledges or corrects an earlier statement"))
    reports = sum(ln.reported for ln in lines)
    if reports:
        sig.append(("reported_speech", reports, -0.25, "describes a message or another speaker"))
    if any(ln.self_introduction for ln in lines):
        sig.append(("personal_introduction", True, -0.25, "introduces themselves to the other speaker"))
    if any(ln.personal and ln.direct for ln in lines):
        sig.append(("direct_dialogue", True, -0.2, "speaker relates their action to the listener"))
    # Conversational progression requires distinct turns and a personal cue. Replaying
    # identical text, even with gaps, should never produce this signal.
    if (personal or address or responds or len(live) >= 2) and len(set(substantive)) >= 2:
        sig.append(("dialogue_progression", True, -0.2, "distinct turns with conversational context"))
    if not (ivr or broadcasts or options or repeats or over) and not any(ln.transfer_notice for ln in lines):
        if address and any(ln.address and ln.escalation and ln.gap_ms is not None for ln in lines):
            sig.append(("addressed_followup", True, -0.3, "addressed reply with a conditional consequence"))
        if len(set(substantive)) >= 2 and not notices:
            later = lines[1:]
            if any(ln.directive for ln in later) and any(ln.escalation for ln in later):
                sig.append(("direct_followup", True, -0.35, "follow-up includes a concrete instruction"))
                sig.append(("conditional_followup", True, -0.35, "later consequence or requested confirmation"))
            elif sum(ln.advisory for ln in lines) >= 2:
                sig.append(("peer_warning", True, -0.3, "advice to disengage"))
                sig.append(("warning_followup", True, -0.3, "distinct follow-up advice"))
    answered = sum(ln.answered for ln in lines)
    if answered:
        sig.append(("answers_persona", answered, -(0.4 if answered >= 2 else 0.3),
                    "caller lines that pick up words or the question of the persona line before"))
    responsive = sum(1 for ln in lines if ln.gap_ms is not None and RESPONSE_GAP_MS[0] <= ln.gap_ms
                     <= RESPONSE_GAP_MS[1] and ln.overlapped is not True)
    if responsive:
        sig.append(("responsive_timing", responsive, -(0.2 if responsive >= 2 else 0.1),
                    "caller lines that started a reply-like gap after the persona stopped"))
    if len(lines) >= 3:
        counts = sorted(len(ln.tokens) for ln in lines)
        median = counts[len(counts) // 2]
        if median <= SHORT_LINE_WORDS:
            sig.append(("short_turns", median, -0.15, "median words per caller line"))
    if short_q:
        sig.append(("short_questions", short_q, -(0.15 if short_q >= 2 else 0.1), "short caller questions"))
    auto = min(1.0, sum(w for _, _, w, _ in sig if w > 0))
    human = min(1.0, -sum(w for _, _, w, _ in sig if w < 0))
    # commercial vocabulary (weight 0: intent only)
    found = {"promotional": union("promo"), "transactional": union("trans"), "service": union("service")}
    if any(found.values()):
        sig.append(("commercial_vocabulary", {k: _listed(v) for k, v in found.items() if v}, 0.0,
                    "sets commercial_intent only; not evidence of automation"))
    best = max(_INTENT_ORDER, key=lambda k: len(found[k]))  # max keeps the first of a tie
    intent = best if found[best] else ""
    if words < MIN_WORDS:
        return _Segment("unknown", UNKNOWN_INSUFFICIENT, "unknown", "unknown", auto, human, sig)
    if auto >= DECIDE and auto - human >= MARGIN:
        label, conf = "automated", auto - human
    elif human >= DECIDE and human - auto >= MARGIN:
        label, conf = "human", human - auto
    else:
        return _Segment("unknown", UNKNOWN_AMBIGUOUS, "unknown", "unknown", auto, human, sig)
    if label == "human":
        kind, intent = "none", intent or "none"
    else:
        intent = intent or "other"
        if intent == "promotional":
            kind = "marketing"
        elif len(ivr) >= 2:  # a menu without a sales pitch
            kind = "ivr"
        elif intent in ("transactional", "service"):
            kind = "transactional"
        else:
            kind = "ivr" if ivr else "prerecorded"
    return _Segment(label, round(min(0.95, 0.45 + 0.5 * conf), 2), kind, intent, auto, human, sig)


def _line_label(line: _Line) -> str:
    s = _score([line])
    if s.auto >= LINE_AUTO and s.auto - s.human >= LINE_MARGIN:
        return "automated"
    if s.human >= LINE_HUMAN and s.human - s.auto >= LINE_MARGIN:
        return "human"
    return ""


def _split(lines: list[_Line]) -> Optional[tuple[int, _Segment, _Segment]]:
    """Where the session changes from automated to human (or back): the first line of the other kind after the
    last line of the first kind, kept only when both sides are confident on their own. The latest change wins."""
    labels = [_line_label(ln) for ln in lines]
    found = []
    for first, then in (("automated", "human"), ("human", "automated")):
        last = max((i for i, lab in enumerate(labels) if lab == first), default=None)
        if last is None:
            continue
        k = next((i for i in range(last + 1, len(labels)) if labels[i] == then), None)
        if k is None:
            continue
        # Restrict evidence to adjacent segments. Pooling all earlier speakers
        # can erase a return to the first speaker (e.g. IVR -> agent -> IVR).
        start = max((i + 1 for i in range(last) if labels[i] == then), default=0)
        head, tail = _score(lines[start:k]), _score(lines[k:])
        # A live agent can read out a status update. Require a separate handoff
        # cue before switching away from that agent to a recording.
        if then == "automated" and not any(
                ln.ivr or ln.broadcast or ln.announce or ln.overlapped for ln in lines[k:]):
            continue
        if head.label == first and tail.label == then:
            found.append((k, head, tail))
    return max(found, key=lambda f: f[0]) if found else None


def _signals(seg: _Segment, note: str = "") -> list[Signal]:
    return [Signal(name=n, value=v, weight=round(w, 2), note=f"{note}{text}") for n, v, w, text in seg.signals]


def _intent(*candidates: str) -> str:
    return next((c for c in candidates if c in _INTENT_ORDER), "other")


def _kind(*candidates: str) -> str:
    return next((c for c in candidates if c in ("prerecorded", "ivr", "marketing", "transactional")), "prerecorded")


def assess(observations: Sequence[TurnObservation],
           previous: Optional[InteractionAssessment] = None) -> InteractionAssessment:
    """Assessment of the whole session so far. previous is the last assessment for this session, so a later human
    segment after an automated opening becomes "mixed" with the earlier history kept."""
    prev = previous if isinstance(previous, InteractionAssessment) else (
        InteractionAssessment.model_validate(previous) if previous else InteractionAssessment())
    lines = _lines(observations)
    words = sum(len(ln.tokens) for ln in lines)
    if words < MIN_WORDS:
        if prev.interaction_type != "unknown" or prev.classification_version:
            return prev.model_copy(deep=True)
        return InteractionAssessment(confidence=UNKNOWN_INSUFFICIENT, signals=[Signal(
            name="insufficient_evidence", value={"caller_lines": len(lines), "words": words},
            note=f"fewer than {MIN_WORDS} caller words")])

    whole = _score(lines)
    split = _split(lines)
    signals: list[Signal]
    if split is not None:
        k, head, tail = split
        auto_part = head if head.label == "automated" else tail
        cur = {"type": "mixed", "initial": head.label, "current": tail.label, "transition": True,
               "kind": _kind(auto_part.kind), "intent": _intent(auto_part.intent, whole.intent),
               "confidence": min(head.confidence, tail.confidence)}
        signals = [Signal(name="segment_transition", value={"from": head.label, "to": tail.label, "at_line": k + 1},
                          note="caller line where the session changed")]
        signals += _signals(head, f"lines 1-{k}: ") + _signals(tail, f"lines {k + 1}-{len(lines)}: ")
    else:
        cur = {"type": whole.label, "initial": whole.label, "current": whole.label, "transition": False,
               "kind": whole.kind, "intent": whole.intent, "confidence": whole.confidence}
        signals = _signals(whole)

    p = prev.interaction_type
    p_initial = prev.initial_interaction_type if prev.initial_interaction_type != "unknown" else p
    if p == "unknown":
        out = cur
    elif p == "mixed":
        out = {"type": "mixed", "initial": p_initial, "transition": True,
               "current": cur["current"] if cur["current"] != "unknown" else prev.current_interaction_type,
               "kind": _kind(prev.automation_kind, cur["kind"]), "intent": _intent(prev.commercial_intent,
                                                                                   cur["intent"]),
               "confidence": prev.confidence if cur["current"] == "unknown" else cur["confidence"]}
    elif cur["transition"] or (cur["type"] in ("automated", "human") and cur["type"] != p):
        automated_first = p == "automated"
        out = {"type": "mixed", "initial": p_initial, "current": cur["current"], "transition": True,
               "kind": _kind(prev.automation_kind, cur["kind"]) if automated_first else _kind(cur["kind"]),
               "intent": (_intent(prev.commercial_intent, cur["intent"]) if automated_first
                          else _intent(cur["intent"], prev.commercial_intent)),
               "confidence": round(min(prev.confidence, cur["confidence"]), 2)}
        if not cur["transition"]:
            signals.insert(0, Signal(name="segment_transition", value={"from": p, "to": cur["type"]},
                                     note="the new caller lines differ from the previous label"))
    elif cur["type"] == "unknown":
        out = {"type": p, "initial": p_initial, "current": prev.current_interaction_type, "transition": False,
               "kind": prev.automation_kind, "intent": prev.commercial_intent, "confidence": prev.confidence}
        signals.insert(0, Signal(name="previous_label_kept", value=p,
                                 note="the new caller lines are not conclusive on their own"))
    else:
        out = {**cur, "initial": p_initial}

    label = (out["type"], out["initial"], out["current"], out["kind"], out["intent"], out["transition"])
    before = (prev.interaction_type, prev.initial_interaction_type, prev.current_interaction_type,
              prev.automation_kind, prev.commercial_intent, prev.transition_detected)
    history = list(next((s.value for s in prev.signals if s.name == "history" and isinstance(s.value, list)), []))
    version = prev.classification_version
    if label != before:
        version += 1
        if prev.classification_version > 0:
            history.append({"version": prev.classification_version, "interaction_type": prev.interaction_type,
                            "current_interaction_type": prev.current_interaction_type,
                            "automation_kind": prev.automation_kind, "commercial_intent": prev.commercial_intent,
                            "confidence": prev.confidence})
    if history:
        signals.append(Signal(name="history", value=history[-HISTORY_LIMIT:],
                              note="earlier labels of this session, oldest first"))
    return InteractionAssessment(
        interaction_type=out["type"], initial_interaction_type=out["initial"],
        current_interaction_type=out["current"], automation_kind=out["kind"], commercial_intent=out["intent"],
        transition_detected=out["transition"], confidence=out["confidence"], signals=signals,
        classification_version=version)
