"""Victims first (review P0 13): a person who says they have already lost money gets official reporting guidance at
once, never a decoy conversation.

Official guidance for financial cyber fraud in India is to call the 1930 helpline or report on cybercrime.gov.in
(National Cyber Crime Reporting Portal) as soon as possible, and to tell the bank. Nobody should have to finish an
AI conversation first.

reports_loss() looks for first-person loss statements ("I lost 50,000", "money was debited from my account",
"I got scammed", "mere paise kat gaye", "पैसे कट गए"). It deliberately does not fire on second-person threats
("you will lose money", "your account will be debited") or on refund-scam openers ("I sent you Rs 5000 by
mistake"), which are what scammers write. Linear regexes over text capped at MAX_TEXT_CHARS.
"""
from __future__ import annotations

import re

_LOSS_EN = re.compile(
    r"\b(?:i|we)\s*(?:have|'ve|’ve|just|already)?\s*(?:been\s+)?"
    r"(?:lost|got\s+(?:scammed|cheated|defrauded|duped|robbed)|was\s+(?:scammed|cheated|defrauded|duped|robbed)"
    r"|am\s+(?:scammed|cheated|defrauded)|been\s+(?:scammed|cheated|defrauded|duped))\b"
    r"|\b(?:money|amount|rs\.?|inr|₹|\d[\d,]*)\s*(?:was|has\s+been|got|is)?\s*(?:debited|deducted|stolen|taken|withdrawn)"
    r"\s+(?:from|out\s+of)\s+(?:my|our)\b"
    r"|\bunauthori[sz]ed\s+(?:transaction|debit|withdrawal|payment)s?\s+(?:from|in|on)\s+(?:my|our)\b"
    r"|\b(?:my|our)\s+(?:money|savings|account)\s+(?:is|was|has\s+been|got)\s+(?:gone|stolen|emptied|hacked|debited)\b"
    r"|\b(?:i|we)\s+(?:want|need|have)\s+to\s+(?:report|complain\s+about)\s+(?:a\s+)?(?:fraud|scam|cyber\s*crime)\b",
    re.IGNORECASE,
)
_LOSS_HINGLISH = re.compile(
    r"\b(?:mere|mera|hamare|hamara)\s+(?:account\s+se\s+|bank\s+se\s+)?(?:paise|paisa|rupaye|rupees|pese)\s+"
    r"(?:kat|cut|chale|chala|nikal|gaye|gaya|ud)\b"
    r"|\b(?:paise|paisa|pese)\s+(?:kat|cut)\s+(?:gaye|gaya|gye)\b"
    r"|\b(?:mere|mujhse|hamare)\s+(?:sath|saath)\s+(?:fraud|dhokha|scam)\b"
    r"|\b(?:fraud|scam|dhokha|thagi)\s+ho\s+(?:gaya|gayi|gya)\b"
    r"|\b(?:mujhe|hame|humein)\s+(?:thag|loot)\s+liya\b",
    re.IGNORECASE,
)
_LOSS_HI = re.compile("पैसे\\s*कट\\s*गए|पैसा\\s*कट\\s*गया|धोखाधड़ी\\s*हो\\s*गई|ठगी\\s*हो\\s*गई|फ्रॉड\\s*हो\\s*गया|मुझे\\s*ठग\\s*लिया|मेरे\\s*पैसे\\s*चले\\s*गए")

GUIDANCE = {
    "en": ("If you have lost money to a fraud, call the cyber crime helpline 1930 now, or report it at "
           "cybercrime.gov.in. Call your bank at once too, to block the account or card and stop the transaction. "
           "The sooner you report, the better the chance to hold the money."),
    "hinglish": ("Agar aapke paise fraud mein gaye hain, abhi 1930 cyber crime helpline par call kijiye, ya "
                 "cybercrime.gov.in par report kijiye. Apne bank ko bhi turant call karke account ya card block "
                 "karwaiye. Jitni jaldi report karenge, paise rukne ka chance utna zyada hai."),
    "hi": ("अगर आपके पैसे धोखाधड़ी में गए हैं, तो अभी 1930 साइबर क्राइम हेल्पलाइन पर कॉल करें या cybercrime.gov.in पर "
           "शिकायत दर्ज करें। अपने बैंक को भी तुरंत कॉल करके खाता या कार्ड ब्लॉक करवाएं। जितनी जल्दी शिकायत करेंगे, "
           "पैसे रुकने की संभावना उतनी ज़्यादा है।"),
}
FOLLOW_UP = {
    "en": "Please call 1930 or report at cybercrime.gov.in now. This chat cannot recover money.",
    "hinglish": "Kripya abhi 1930 par call kijiye ya cybercrime.gov.in par report kijiye. Yeh chat paise wapas nahi la sakti.",
    "hi": "कृपया अभी 1930 पर कॉल करें या cybercrime.gov.in पर शिकायत करें। यह चैट पैसे वापस नहीं ला सकती।",
}


def reports_loss(text: str) -> bool:
    """True when the sender says they have already lost money or been defrauded (first person)."""
    t = text or ""
    return bool(_LOSS_EN.search(t) or _LOSS_HINGLISH.search(t) or _LOSS_HI.search(t))


def guidance(language: str, first: bool = True) -> str:
    table = GUIDANCE if first else FOLLOW_UP
    return table.get(language, table["en"])
