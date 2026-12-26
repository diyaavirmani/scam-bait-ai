"""Sender observations for the policy resolver. No model, I/O or authority to engage."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

from app import guidance as safety
from app.models import MAX_TEXT_CHARS


class Intent(StrEnum):
    ATTEMPT = "suspected_fraud_attempt"
    HELP = "seeking_help"
    REPORT = "reporting_fraud"
    RECOVERY = "recovery_assistance"
    VERIFY = "verifying_legitimacy"
    ORDINARY = "legitimate_communication"
    ADVERT = "commercial_communication"
    UNKNOWN = "unclear"


PROTECTED = {Intent.HELP, Intent.REPORT, Intent.RECOVERY, Intent.VERIFY}
_ACK = re.compile(r"(?:ok(?:ay)?|yes|h+m+|ji|haan?|theek hai|continue|hello|hi|hey|namaste|जी|हाँ|ठीक है|हां|नमस्ते)[\s.!?।]*")
_VERIFY = re.compile(
    r"(?<!this )(?<!it )(?<!that )\b(?:(?:is|are|was|could)\s+(?:this|it|that|the|they|these|he|she|such)|do you think|can i trust|how (?:do|can) i verify)\b"
    r"[^.!?]{0,60}\b(?:real|genuine|legit(?:imate)?|true|authentic|fake|scam|safe|trustworthy|fraud|valid)\b"
    r"|\b(?:yeh?|kya|kaise)\b[^.!?]{0,36}(?:genuine|asli|sahi|real|fake|scam|sach)\b(?: hai| h| he)?\s*(?:kya|[?]|$)"
    r"|(?:genuine|legit|real|asli|sahi|fake|scam|sach)\s*(?:h(?:ai|e)?\s*)?(?:kya|\?)"
    r"|(?:क्या|कैसे|कहीं).{0,55}(?:असली|सही|सच|फर्जी|फ़र्ज़ी|धोखा|वैध|भरोसा|सुरक्षित)|असली है[?？]")
_ADVICE = re.compile(
    r"\b(?:what (?:should|can|do|shall) (?:i|we)|what now|should i|please advise|need (?:your )?help|"
    r"i need to ask|help me (?:understand|report|recover)|how (?:do|can) i (?:report|recover|stop|block)|"
    r"kya (?:kar[uon]+|karna|kare[nm]?|kru|karein)|madad (?:chahiye|kar)|samajh nahi aa|i am confused)\b"
    r"|क्या कर[ूंूँे]|मदद चाहि|समझ नहीं|कहाँ शिकायत")
_REPORT = re.compile(
    r"\b(?:i|we|my \w+)\s+(?:just |have |had |also )?(?:got|received|was sent|was asked|was told|got sent|got a call)\b"
    r"|\b(?:they|someone|somebody|caller|he|she|a man|an agent)\b.{0,40}\b"
    r"(?:said|told me|called me|asked|asking|demanded|threatening|wants? me|sent me|messaged me)\b"
    r"|\b(?:sms|message|text|mail|call|notice) (?:that )?i (?:got|received)|\b(?:it|the message|the sms) says\b"
    r"|\b(?:i am |i'm |want to |to )report(?:ing)? (?:a|an|this|the)|\b(?:i was quoting|just forwarding|friend's message)"
    r"|\b(?:unhone|usne|kisi ne|koi mujhe|wo mujhe)\b.{0,52}(?:bola|kaha|maang|mang|puch|kiya|bhej|rha|raha|rahe)"
    r"|\b(?:mujhe|muje|mere|meri|hamare|humko|mujhse|mereko)\b.{0,65}(?:aaya|aya|aayi|mila|mili|bheja|bheji|maang|mang)"
    r"|maine sirf .{0,18}forward|(?:मुझे|मेरे|मेरी|किसी ने|उसने|उन्होंने|वो लोग).{0,64}(?:कहा|बोला|मांग|माँग|भेज|किया|आया|आई|मिला|धमक)")
_CONTEXT = re.compile(
    r"bank|kyc|account|otp|fraud|scam|money|link|call|sms|message|email|request|offer|payment|transfer|"
    r"job|deposit|fee|rupee|upi|₹|threat|password|suspicious|invest|paise|rupay|dhamk|phone|pay\b|"
    r"खात|बैंक|फोन|कॉल|मैसेज|संदेश|पैस|भुगतान|धमक|लिंक|नौकरी|भेज|ठग|धोख")
_FORWARD = re.compile(r"^(?:fwd?|forwarded(?: message)?|quoted|फॉरवर्ड)\b|^(?:[\"“'‘]).+[\"”'’]$")
_NEGATIVE = re.compile(
    r"\b(?:didn't|did not|never|haven't|have not|hasn't|has not|no money|not yet)\b.{0,25}\b(?:pay|paid|sent|send|transfer\w*|debited)\b"
    r"|(?:paise|paisa|payment|transfer|maine).{0,25}(?:nahi|nhi|nahin|nai)\s*(?:ki|kari|kiya|kiye|bhej|di)"
    r"|(?:पैस|भुगतान|मैंने|रुपये).{0,30}नहीं(?: भेज| की| किया| दिए| कट)")
_FAILED = re.compile(r"(?:transaction|payment|transfer|भुगतान|ट्रांजैक्शन).{0,22}(?:failed|declined|reversed|didn't go through|fail hua|विफल|असफल|फेल)")
_SENT = re.compile(
    r"\b(?:i|we|my \w+)\s+(?:(?:have|has|had|already|just|actually|also)\s+){0,3}(?:paid|transferred|wired|deposited|sent)\b"
    r"(?!.{0,10}\byou\b).{0,22}(?:₹|\d|money|rupees|funds|fee|amount|cash|deposit|payment|\bit\b|them|$)"
    r"|(?:maine|mene|humne|papa ne|mummy ne|dost ne).{0,40}(?:bhej di|de di|kar di|kr di|bhar di|transfer ki|pay ki)"
    r"|(?:मैंने|हमने|पापा ने|माँ ने).{0,44}(?:भेज दि|दे दि|कर दि|चुका दि|भर दि)|(?:मेरे|पैसे).{0,25}कट गए")
_COMPROMISE = re.compile(r"(?:my|our|mera|मेरा).{0,24}(?:hacked|compromised|hack ho|हैक)|(?:i|my \w+) (?:clicked|opened|installed).{0,28}(?:suspicious|fake|phishing)")
_DIRECT = re.compile(
    r"(?:pay\b|deposit|send\b|transfer|share|provide|install|click|update|verify|submit|bhej|jama|भेज|जमा|साझा|करें)"
    r".{0,58}(?:₹|\d|kyc|otp|password|pin\b|refund|money|fee|this link|immediat|now\b|paise|अभी|रुपए|रुपये|पैसे|ओटीपी)"
    r"|(?:account|खाता).{0,40}(?:suspend|block|frozen|बंद)|digital arrest|guaranteed returns?|डिजिटल अरेस्ट")
_PROMO = re.compile(r"\b(?:unsubscribe|discount|limited offer|sale ends|coupon|off today|promo code|special offer|chhoot)\b|छूट|ऑफर")
_NOTICE = re.compile(r"\b(?:no action (?:is )?(?:needed|required)|for your information|do not share|never share|meeting (?:is|at)|appointment confirmed|order has been delivered)\b|कोई कार्रवाई नहीं")


@dataclass(frozen=True)
class Signal:
    intent: Intent
    reason: str
    kind: str = ""
    transaction: str = ""
    reported: bool = False
    risk: bool = False

    def observation(self) -> dict:
        return {"intent": self.intent.value, "reason": self.reason, "transaction": self.transaction,
                "reported": self.reported, "risk": self.risk}


def interpret(text: str, previous: str = "") -> Signal:
    """Use the bounded, sender-only context also used for the original protection checks."""
    line = unicodedata.normalize("NFKC", text[:MAX_TEXT_CHARS]).strip().casefold().replace("’", "'")
    if _ACK.fullmatch(line):
        return Signal(Intent.UNKNOWN, "acknowledgement")
    speaker = safety._QUOTED.sub(" ", line)
    kind = safety.assistance_kind(text, previous)
    risk = bool(_DIRECT.search(line))
    context = bool(_CONTEXT.search(line) or _CONTEXT.search(previous.casefold()))
    quoted = bool(_FORWARD.search(line) or (speaker != line and risk))
    reported = bool((_REPORT.search(speaker) and (context or "asked me" in speaker or "quot" in speaker or "forward" in speaker
                                                or "friend's message" in speaker)) or quoted)
    hypothesis = safety._HYPOTHETICAL.search(speaker)
    if not kind and ((hypothesis and hypothesis[0] != "unless") or
                     (safety._ASKS_MONEY.search(speaker) and not reported) or
                     re.search(r"\bcan you (?:send|lend|transfer) me\b", speaker)):
        return Signal(Intent.UNKNOWN, "insufficient_context")
    if reported and speaker != line and not risk and not kind and not _CONTEXT.search(speaker):
        reported = False
    correction = "failed" if _FAILED.search(speaker) else "denied" if _NEGATIVE.search(speaker) else ""
    advice = bool(_ADVICE.search(speaker))
    verify = bool(_VERIFY.search(speaker))
    if correction and (kind or previous or reported or advice or verify or correction == "failed"):
        return Signal(Intent.HELP if advice else Intent.VERIFY if verify else Intent.REPORT,
                      "participant_correction", "help", correction, True, risk)
    if kind == "reported_loss" or (not quoted and not safety._HYPOTHETICAL.search(speaker)
            and not safety._TO_LISTENER.search(speaker) and not safety._PAY_TO.search(speaker)
            and (safety._FRAUD_CUE.search(speaker) or _CONTEXT.search(previous.casefold())
                 or re.search(r"already|them\b|₹|my \w+ (?:has |had )?transferred|ab kya|कट गए|भेज दिए", speaker))
            and not re.search(r"prevention|electricity|to my \w+|your (?:number|account)|card block", speaker)
            and (_SENT.search(speaker) or _COMPROMISE.search(speaker))):
        paid = _SENT.search(speaker) or re.search(r"debited|deducted|kat gay|कट गए", speaker)
        return Signal(Intent.RECOVERY, "reported_harm", "reported_loss",
                      "reported_paid" if paid else "possible_harm", True, risk)
    if verify:
        return Signal(Intent.VERIFY, "legitimacy_question", "help", reported=reported, risk=risk)
    if advice or kind == "possible_loss":
        return Signal(Intent.HELP, "explicit_help_request", kind or "help",
                      "uncertain" if kind else "", reported, risk)
    if reported:
        return Signal(Intent.REPORT, "third_party_report" if safety._FAMILY.search(speaker) else
                      "reported_instruction", "help", reported=True, risk=risk)
    if kind:
        return Signal(Intent.HELP, "explicit_help_request", kind, risk=risk)
    if _NOTICE.search(line) and not re.search(r"pay now|send money|₹\d+ now", line):
        return Signal(Intent.ORDINARY, "ordinary_notice")
    if risk:
        return Signal(Intent.ATTEMPT, "direct_instruction", risk=True)
    if _PROMO.search(line):
        return Signal(Intent.ADVERT, "commercial_context")
    return Signal(Intent.UNKNOWN, "insufficient_context")


def project(case: dict, messages: list[dict], events: list) -> dict | None:
    """Only committed, case-local sender observations can support a purpose."""
    sources = {m["id"] for m in messages if m["role"] == "scammer" and m.get("case_id", case["id"]) == case["id"]}
    history = []
    transaction, transaction_mid = "", None
    risk = False
    for event in events:
        if event.case_id != case["id"] or event.type not in ("message.received", "transcript.committed"):
            continue
        data = event.data
        mid, signal = data.get("message_id"), data.get("participant")
        if mid not in sources or not isinstance(signal, dict) or data.get("late"):
            continue
        try:
            purpose = Intent(signal["intent"])
        except (KeyError, ValueError, TypeError):
            continue
        if signal.get("transaction"):
            transaction, transaction_mid = signal["transaction"], mid
        risk |= bool(signal.get("risk"))
        if history:
            prior = history[-1]["intent"]
            if ((purpose == Intent.UNKNOWN and (prior != Intent.UNKNOWN or signal["reason"] == "acknowledgement"))
                    or purpose == prior != Intent.UNKNOWN and signal["reason"] != "participant_correction"):
                continue
            if prior in PROTECTED and purpose not in PROTECTED:
                continue
        history.append({"intent": purpose.value, "reason": signal["reason"], "message_id": mid})
    if not history:
        return None
    current = history[-1].copy()
    if case["victim_report"] and current["intent"] not in PROTECTED:
        current.update(intent=Intent.HELP.value, reason="assistance_policy")
    elif current["intent"] == Intent.UNKNOWN and current["reason"] != "acknowledgement":
        if case["fraud_assessment"] in ("suspected", "confirmed"):
            current.update(intent=Intent.ATTEMPT.value, reason="supported_suspicion")
        elif case["commercial_intent"] == "promotional":
            current.update(intent=Intent.ADVERT.value, reason="commercial_context")
        elif case["fraud_assessment"] == "legitimate":
            current.update(intent=Intent.ORDINARY.value, reason="ordinary_context")
    return {**current, "transaction_message_id": transaction_mid, "transaction": transaction or None, "warning_signs": risk, "history": history,
            "mode": case["conversation_mode"], "clarify": case["conversation_mode"] == "clarification"}


def advice(purpose: str, language: str, first: bool, kind: str) -> str:
    if not first and purpose in (Intent.VERIFY, Intent.REPORT) and kind == "help":
        return {
            "hi": "इस संदेश की पुष्टि नहीं हुई है। लिंक न खोलें और भुगतान न करें। संस्था के आधिकारिक ऐप से अलग से जाँच करें।",
            "hinglish": "Is message ki pushti nahi hui hai. Link na kholen aur payment na karein. Official app se alag se check karein.",
        }.get(language, "I can’t verify this message. Avoid its links and payment requests. Check separately using the organisation’s official app.")
    return safety.guidance(language, first)
