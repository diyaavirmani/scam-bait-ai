"""People asking for help get conditional, reviewed guidance without engaging the decoy.
assistance_kind() distinguishes a request for advice, a possible loss and a reported loss. None verifies a loss.

Official guidance for financial cyber fraud in India is to call the 1930 helpline or report on cybercrime.gov.in
(National Cyber Crime Reporting Portal) as soon as possible, and to tell the bank. Nobody should have to finish an
AI conversation first.

reports_loss() looks for loss statements in the sender's own words:
- the sender's loss: "I lost 50,000", "I lost my job and my savings", "money was debited from my account", "someone
  took 20000 from my account", "I got scammed", "mere paise kat gaye", "mere account se 15000 nikal gaye",
  "पैसे कट गए";
- a family member's loss told by a relative, but only a loss to fraud (a scam, cheating, a debit, an OTP, a hack,
  a fake app or call): "my father lost 1 lakh to a digital arrest scam", "my mother lost Rs 40,000 from her savings
  account", "my father was cheated";
- a mistaken transfer by the sender to a stranger ("maine galti se paise transfer kar diye").

A victim who pleads for their own money back ("please refund it", "kindly return my money", "wapas kar dijiye",
"लौटा दीजिए") still reports a loss. It does not fire on:
- second-person threats ("you will lose money", "your account will be debited");
- refund-scam openers, where the money is said to have gone to the listener ("I sent you Rs 5000 by mistake",
  "my father lost 5000, he sent it to your number by mistake", "maine galti se aapko paise bhej diye"); a
  relative's loss "by mistake", "galti se", "accidentally" or to a "wrong number" is not a loss to fraud either;
- a message that asks for money to be paid to a payment destination ("send it back to rent@okaxis");
- a sentence that asks the listener to send, give or lend the speaker money ("can you send me 500", "can you
  transfer 2000", "mujhe 500 bhej do") when that sentence does not report a loss itself ("Can you send me the 1930
  number?" asks for no money);
- quoted words ('he told me "I lost money"'), hypotheticals ("what if I lose money", "if I lost money") and losing
  something that is not money ("I lost my wallet", "I lost my parents young").
Those are what scammers write or what nobody is reporting. The same function serves chat and calls. Linear
regexes over text capped at MAX_TEXT_CHARS, one sentence at a time.

A loss claim from a sender who is already suspected of fraud is not taken at face value by the orchestrator
(app.orchestrator.policy.scam_signal): it gets this guidance as a safe reply, but the case keeps being
investigated.
"""
from __future__ import annotations

import re
from typing import Optional

from app.models import MAX_TEXT_CHARS

# an amount: digits ("20000", "Rs 24,000") or a spoken amount ("fifty one thousand", "two lakh")
# (a number starts only where no digit or comma precedes it, and is read possessively, so the scan stays linear)
_AMOUNT = (r"(?:\b(?:rs\.?|inr)\s*|₹\s*)?(?:(?<![\d,])\d[\d,]*+(?:\.\d+)?"
           r"|(?:\b[a-z]+[\s-]+){0,3}\b(?:hundred|thousand|lakhs?|crores?))(?:\s*(?:rupees|rs|lakhs?|thousand|k))?")
# relatives a person reports a loss for ("my mother lost Rs 40,000")
_RELATIVE = (r"(?:my|our)\s+(?:(?:younger|elder|older|elderly|little|best)\s+)?"
             r"(?:mother|father|mom|mum|dad|papa|mummy|husband|wife|son|daughter|parents|brother|sister"
             r"|grandmother|grandfather|grandma|grandpa|friend|cousin|uncle|aunt|aunty|nani|dadi|nana|dada"
             r"|family|partner|nephew|niece|colleague|neighbou?r|flatmate|roommate|bhai|behen|maa|pita|pitaji)")
# Kin terms also stand alone as names, particularly with a Hindi postposition.
_RELATIVE_HINGLISH = (r"(?:(?:mer[aei]|h[au]mar[aei])\s+|(?=\w+\s+(?:ne|ko|ka|ke|ki|se)\b))"
                      r"(?:maa?|mummy|mumma|mom|mother|papa|pita(?:ji)?|"
                      r"father|dad|bet[aie]|biwi|patni|pati|bhai|behen|behn|bahan|didi|nani|dadi|nana|dada|chacha|mama|dost|friend)")
_RELATIVE_HI = (r"(?:(?:मेर[ेीा]|हमार[ेीा])\s*)?(?:माँ|मां|माता|पिता(?:जी)?|पापा|मम्मी|भाई|बहन|दीदी|बेट[ाेी]|पति|पत्नी|"
                r"दादी|दादा|नाना|नानी|दोस्त|चाचा)")
_FAMILY = re.compile(r"\b(?:" + _RELATIVE + "|" + _RELATIVE_HINGLISH + r")\b|" + _RELATIVE_HI, re.I)
_OWNER = r"(?:" + _RELATIVE + r"['’]s|(?:my|our)(?!\s+(?:customer|client)))"
# who lost: the speaker (group me) or a relative (group rel)
_WHO = r"\b(?:(?P<me>i|we)|(?P<rel>" + _RELATIVE + r"))"
_LOST = re.compile(_WHO + r"\s*(?:have|has|had|'ve|’ve)?\s*(?:(?:actually|just|already|also|too)\s+)?lost\b",
                   re.IGNORECASE)
_DEFRAUDED = re.compile(
    _WHO + r"\s*(?:have|has|'ve|’ve|just|already|also)?\s*(?:been\s+)?"
    r"(?:got\s+(?:scammed|cheated|defrauded|duped|robbed|conned)|(?:was|were)\s+(?:scammed|cheated|defrauded|duped|robbed)"
    r"|am\s+(?:scammed|cheated|defrauded)|been\s+(?:scammed|cheated|defrauded|duped))\b(?!\s+on\s+by\b)", re.IGNORECASE)
# after "lost": a bare object that is not money ("I lost touch", "sorry, I lost you", "I lost my wallet")
_NOT_MONEY = (r"(?:(?:my|our|the|a|an|his|her|their)\s+)?(?:own\s+)?(?:wallet|purse|phone|mobile|keys?|bag|luggage|"
              r"job|parents?|father|mother|mom|mum|dad|papa|mummy|husband|wife|son|daughter|child|children|kids?|"
              r"brother|sister|family|friends?|grandmother|grandfather|way|track|touch|contact|hope|sleep|weight|"
              r"temper|mind|voice|signal|network|connection|patience|interest|count|game|match|call|line|you|him|"
              r"her|them)\b")
_NOT_MONEY_RE = re.compile(r"\s*" + _NOT_MONEY, re.IGNORECASE)
# after "lost" + my/the/...: the object phrase must name money ("my rent money", "my job and my savings")
_DETERMINER = re.compile(r"\s*(?:all\s+)?(?:my|our|the|a|an|his|her|their|your|its|this|that|these|those)\b",
                         re.IGNORECASE)
_OBJECT_END = re.compile(r"[,;:]|\b(?:with|in|into|from|at|on|to|for|while|when|because|after|before|since|but|so|"
                         r"due|via|through|during|by|which|that|who|where|yesterday|today)\b", re.IGNORECASE)
_MONEY_WORD = re.compile(r"\b(?:money|savings?|salary|pension|rent|fees?|amount|funds?|cash|rupees?|rupaye|rs|inr|"
                         r"lakhs?|crores?|thousands?|hazaa?r|deposits?|fd|pf|investments?|earnings|paise|paisa|"
                         r"fortune|wages?)\b|₹|\d", re.IGNORECASE)
# a relative's loss counts only as a loss to fraud: a scam, cheating, a debit, an OTP, a hack, a fake app or call
_FRAUD_CUE = re.compile(
    r"\b(?:fraud\w*|scam\w*|cheat\w*|conned|dupe[ds]?|hack\w*|otp|phish\w*|fake|thag\w*|dhokh?a\w*|loot\w*|"
    r"debit\w*|deduct\w*|withdr[ae]w\w*|digital\s+arrest|cyber\s*crime|unauthori[sz]ed|stole\w*|siphon\w*|"
    r"extort\w*|blackmail\w*)"
    r"|\b(?:from|out\s+of)\s+(?:his|her|their|my|our)\s+(?:\w+\s+){0,2}?(?:account|a/c|khate|khata)\b"
    r"|\bto\s+(?:a|an|some|one)\s+(?:\w+\s+){0,3}?(?:app|link|website|site|scheme|caller|call|gang|group|"
    r"investment|loan|lottery|task)\b"
    r"|धोखा|ठग|फ्रॉड|ओटीपी|स्कैम", re.IGNORECASE)
# a transfer by mistake: never a relative's loss to fraud
_MISTAKEN = re.compile(r"\bby\s+mistake\b|\bmistaken(?:ly)?\b|\baccidental(?:ly)?\b|\bwrongly\b"
                       r"|\bwrong\s+(?:number|no|account|upi|person|id)\b|\b(?:galti|galati|gallti|bhool|bhul)\s+se\b"
                       r"|\bgalat\s+(?:number|account|upi)\b|गलती\s*से|ग़लती\s*से|भूल\s*से|गलत\s*(?:नंबर|खाते)",
                       re.IGNORECASE)
_LOSS_EN = re.compile(
    r"(?:\b(?:money|amount)|" + _AMOUNT + r")\s*(?:was|were|has\s+been|have\s+been|got|is)?\s*"
    r"(?:debited|deducted|stolen|taken|withdrawn|gone|missing|went|vanished|disappeared)"
    r"\s+(?:from|out\s+of)\s+" + _OWNER + r"\b"
    r"|\b(?:someone|somebody|they|he|she|scammers?|fraudsters?|thie(?:f|ves))\s+(?:[^\s.?!,;]+\s+){0,5}?"
    r"(?:took|taken|stole|stolen|withdrew|debited|"
    r"deducted|siphoned)\s+(?:away\s+)?(?:" + _AMOUNT + r"|money(?=\s+from)|all\s+(?:my|our)\s+(?:money|savings)|(?:my|our)\s+"
    r"(?:money|savings|pension|salary))(?:\s+(?:from|out\s+of)\s+(?:my|our)\b|(?=\s*[,.!?;]|\s*$))"
    r"|\bunauthori[sz]ed\s+(?:transaction|debit|withdrawal|payment)s?\s+(?:from|in|on)\s+" + _OWNER + r"\b"
    r"|\b" + _OWNER + r"\s+(?:money|savings|(?:bank\s+)?account|card)\s+(?:is|was|has\s+been|got|were|have\s+been)"
    r"\s+(?:gone|stolen|emptied|drained|hacked|debited|wiped\s+out)\b"
    r"|\b(?:stole|drained|emptied|siphoned(?:\s+off)?|cleaned\s+out)\s+(?:all\s+(?:of\s+)?)?" + _OWNER
    + r"\s+(?:money|savings|(?:bank\s+)?account|pension|salary|funds)\b",
    re.IGNORECASE,
)
_LOSS_HINGLISH = re.compile(
    r"\b(?:mere|mera|hamare|hamara)\s+(?:account\s+se\s+|bank\s+se\s+)?(?:paise|paisa|rupaye|rupees|pese)\s+"
    r"(?:[^\s.?!,]+\s+){0,3}?(?:kat|cut|chale|chala|nikal|gaye|gaya|ud|doob|dub)\b"
    r"|\b(?:mera|hamara)\s+(?:bank\s+)?(?:account|khata|khaata)\s+(?:khali|saaf)\s+ho\s+(?:gaya|gya)\b"
    r"|\bkisi\s+ne\s+(?:mere\s+|hamare\s+)?(?:[^\s.?!,]+\s+){0,3}?(?:nikal|kaat|kat|uda|chura)\s*"
    r"(?:liye|liya|lie|li)\b"
    r"|\b(?:mer[aei]|hamar[aei]|" + _RELATIVE_HINGLISH + r"\s+ke)\s+(?:bank\s+)?(?:account|kha?te|khata|bank)\s+se\s+"
    r"(?:[^\s.?!]+\s+){0,4}?(?:kat|cut|nikal|chale|chala|ud)\s*(?:gaye|gaya|gye|gayi|liye|liya|rahe)\b"
    r"|(?:(?<![\d,])\d[\d,]*+|\bhazaa?r|\blakh)\s*(?:rupaye|rupees|rs)?\s+account\s+se\s+(?:kat|nikal|chale|ud)\s*"
    r"(?:gaye|gaya|gye|gayi)\b"
    r"|\b(?:paise|paisa|pese)\s+(?:kat|cut)\s+(?:gaye|gaya|gye)\b"
    r"|\b(?:mere|mujhse|hamare|humare|" + _RELATIVE_HINGLISH + r"\s+ke)\s+saa?th\s+"
    r"(?:online\s+)?(?:fraud|dhokha|scam|thagi)\b(?!\s+(?:nahi+n?|nhi))"
    r"|\b(?:fraud|scam|dhokha|thagi)\s+ho\s+(?:gaya|gayi|gya)\b"
    r"|\b(?:mujhe|hame|humein|hamein)\s+(?:kisi\s+ne\s+)?(?:online\s+)?(?:thag|loot)\s+(?:liya|lia)\b"
    r"|\b(?:maine|main\s+ne|mainne|hamne|humne)\s+(?:apne\s+)?(?:[^\s.?!]+\s+){0,2}?(?:paise|paisa|rupaye|rupees|"
    r"rs|hazaa?r|lakh|(?<![\d,])\d[\d,]*+)\s+(?:[^\s.?!]+\s+)?(?:kho|gawa|ganwa|gava|ganva)\s*"
    r"(?:diye|diya|di|baitha|baithe|baithi)\b",
    re.IGNORECASE,
)
_LOSS_HI = re.compile(
    r"पैसे\s*कट\s*गए|पैसा\s*कट\s*गया|धोखाधड़ी\s*हो\s*गई|ठगी\s*हो\s*गई|फ्रॉड\s*हो\s*गया|मुझे\s*ठग\s*लिया|मेरे\s*पैसे\s*चले\s*गए"
    r"|(?:मेरे|हमारे|" + _RELATIVE_HI + r"\s*के)\s*(?:बैंक\s*)?(?:खाते|अकाउंट)\s*से[^।?!]{0,40}?(?:कट|निकल)\s*(?:गए|गया|गये)"
    r"|(?:मेरे|हमारे|" + _RELATIVE_HI + r"\s*के)\s*साथ\s*(?:ऑनलाइन\s*)?(?:धोखाधड़ी|ठगी|धोखा|फ्रॉड|स्कैम)\s*(?:हुआ|हुई|हो गया|हो गई)"
)
# The money went to the listener: the refund-scam claim ("I sent it to your number by mistake", "credited to you",
# "aapke account mein chale gaye"). A message that says so is not a report of a loss to fraud.
_TO_LISTENER = re.compile(
    r"\b(?:sent|send|sending|paid|pay|paying|transferred|transfer|transferring|credited|deposited|went|gone|"
    r"recharged|recharge|recharging|reached)\b[^.?!;\n]{0,40}?\b(?:to|into|in|on|at)\s+(?:you|u|yours?|ur|"
    r"this\s+(?:number|no|account|a/c|upi|id|qr))\b"
    r"|\b(?:sent|paid|transferred|credited|gave)\s+(?:you|u|ur|your)\b"
    r"|\b(?:your|ur)\s+(?:number|no|account|a/c|bank\s+account|upi(?:\s*id)?|gpay|paytm|phone\s*pe|phonepe|wallet|"
    r"qr)\b"
    r"|\b(?:aapko|apko|aap\s+ko|tumko|tumhe|tujhe)\s+(?:[^\s.?!]+\s+){0,4}?(?:bhej|transfer|daal|dal|credit|chale|"
    r"aaye|gaye|gaya|pahunch)\w*"
    r"|\b(?:aapke|apke|aapka|apka|aapki|apki|tumhare|tumhara|tere|tera)\s+(?:number|no|account|khate|khaate|khata|"
    r"upi|paytm|gpay|phonepe)\b"
    r"|आपको[^।?!]{0,30}?(?:भेज|ट्रांसफर|डाल)|(?:आपके|आपका|आपकी|तुम्हारे|तुम्हारा)\s*(?:नंबर|खाते|अकाउंट|यूपीआई)",
    re.IGNORECASE)
# a payment destination: a UPI handle (not an e-mail address), an account or phone number, "this UPI / number"
# (each run is read once from its start, possessively, so the scan stays linear)
_DEST = (r"(?:(?<![\w.\-])[\w.\-]{2,}+@[a-z][a-z0-9]{1,20}+(?![.\w@])|(?<![\d,])\d{9,18}+(?![\d,])"
         r"|\bthis\s+(?:upi(?:\s+id)?|number|no|account|a/c|id|qr(?:\s+code)?)\b)")
# asked to pay money to a payment destination ("send it back to rent@okaxis", "transfer 5000 to 9876543210")
_PAY_TO = re.compile(
    r"\b(?:send|transfer|pay|return|refund|give|deposit|gpay|paytm|phonepe|credit)\b[^.?!;\n]{0,60}?" + _DEST
    + r"|" + _DEST + r"\s*(?:pe|par|pr|me|mein|main)\s+(?:[^\s.?!]+\s+){0,3}?(?:bhej|transfer|daal|dal|bhar|kar)\w*"
    + r"|" + _DEST + r"\s*पर[^।?!]{0,30}?(?:भेज|डाल|ट्रांसफर|कर)",
    re.IGNORECASE)
# an amount asked for: digits (never the 1930 helpline, never "the 1930 number"), a currency or a money word
_ASK_AMOUNT = (r"(?:(?:rs\.?|inr|₹)\s*\d[\d,]*+|(?<![\d,])(?!1930\b)\d[\d,]{2,}+(?!\s*(?:number|no\b|helpline|digit))"
               r"|(?:some\s+|a\s+little\s+|the\s+)?(?:money|cash|paise|paisa|rupees|rupaye|funds)\b(?!\s+back)"
               r"|(?<![\d,])\d+\s*(?:k|rupees|rs|rupaye)\b|(?:hundred|thousand|lakh|hazaa?r)\b)")
# The speaker asks the listener to send, give or lend them money ("send me 500", "can you transfer 2000", "mujhe
# 500 bhej do"). A plea to return the speaker's own lost money ("return my money", "wapas kar dijiye") is not one.
_ASKS_MONEY = re.compile(
    r"(?:\b(?:please|pls|plz|kindly|just|can\s+(?:you|u)|could\s+(?:you|u)|would\s+(?:you|u)|will\s+(?:you|u))\s+"
    r"|(?:^|[,;:]\s*)|\band\s+)(?:please\s+|kindly\s+|just\s+)?(?:send|give|transfer|gpay|paytm|phonepe|lend|pay|loan)"
    r"\s+(?:me|us)\s+(?:some\s+|a\s+few\s+|a\s+little\s+)?" + _ASK_AMOUNT
    + r"|\blend\s+(?:me|us)\b"
    r"|\b(?:can|could|would|will)\s+(?:you|u)\s+(?:please\s+)?(?:send|transfer|give|pay|gpay)\s+" + _ASK_AMOUNT
    + r"|\b(?:can|could|would|will)\s+(?:you|u)\s+(?:please\s+)?(?:transfer|pay|gpay|send)\s+(?:it\s+|that\s+|some\s+)?"
    r"to\s+(?:me|us)\b"
    r"|\b(?:mujhe|muje|mereko|mujhko|humein|hame|hume|humko)\s+(?:[^\s.?!]+\s+){0,2}?(?:paise|paisa|rupaye|rs|"
    r"(?<![\d,])\d[\d,]*+)\s+(?:(?!wapas|vapas|waapas|vaapas)[^\s.?!]+\s+)?(?:bhej|de|transfer\s+kar|daal)\s*"
    r"(?:do|dijiye|dijie|dena|dein|den)\b"
    r"|(?<![\d,])\d[\d,]*+\s*(?:rupaye|rs|rupees)?\s+(?:bhej|transfer\s+kar|daal)\s*(?:do|dijiye|dijie|dena|dein)\b"
    r"|मुझे[^।?!]{0,20}?(?:\d|पैसे|रुपये|रुपए)[^।?!]{0,12}?(?<!वापस )(?:भेज|दे)\s*(?:दो|दीजिए|दीजिये|दें)",
    re.IGNORECASE,
)

# The speaker asks the listener for a one-time code, PIN or password ("share the OTP to block it"): what a caller
# from a "fraud department" says, never what a person reporting a loss asks for.
_ASKS_SECRET = re.compile(
    r"(?<!not )(?<!n't )(?<!never )\b(?:share|send|tell|give|read|forward|say)\s+(?:me\s+|us\s+)?(?:out\s+)?"
    r"(?:the\s+|your\s+|that\s+|this\s+)?(?:otp|pin|cvv|upi\s+pin|password|verification\s+code)\b"
    r"|\b(?:otp|pin|cvv|password)\s+(?:batao|bataiye|bata\s+do|bata\s+dijiye|bhejo|bhej\s+do|bhej\s+dijiye|"
    r"share\s+karo|share\s+kijiye|share\s+kar\s+do|dijiye)\b"
    r"|(?:ओटीपी|पिन)\s*(?:बताइए|बताओ|बता\s*दो|बता\s*दीजिए|भेजो|भेज\s*दो|भेज\s*दीजिए)",
    re.IGNORECASE)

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



# words inside quotation marks are someone else's words, not the sender's report
_QUOTED = re.compile(r'"[^"\n]{0,400}"|\u201c[^\u201d\n]{0,400}\u201d|\u2018[^\u2019\n]{0,400}\u2019'
                     r"|(?<!\w)'[^'\n]{0,400}'(?!\w)")
_SENTENCE = re.compile(r"[.!?;\u0964]+(?:\s+|$)|\n+")
_HYPOTHETICAL = re.compile(r"\b(?:if|what\s+if|suppose|supposing|in\s+case|unless|whether|agar|yadi|maan\s+lo)\b"
                           r"|अगर|यदि|मान\s*लो", re.IGNORECASE)
_REPORTED = re.compile(r"\b(?:told|tell|tells|said|say|says|wrote|writes|claimed|claims|bola|kaha)\b[^:]{0,40}:\s*$",
                       re.IGNORECASE)
_MISTAKE_EN = re.compile(
    r"\b(?:i|we)\s+(?:have\s+|had\s+|just\s+)?(?:accidentally\s+|mistakenly\s+|wrongly\s+)?"
    r"(?:sent|transferred|paid)\b[^.?!]{0,80}?(?:\bby\s+mistake\b|\bto\s+(?:the\s+|a\s+)?wrong\b)"
    r"|\b(?:i|we)\s+(?:accidentally|mistakenly|wrongly)\s+(?:sent|transferred|paid)\b", re.IGNORECASE)
_MISTAKE_HINGLISH = re.compile(
    r"\b(?:maine|mainne|hamne|humne)\s+(?:galti|galati|gallti|bhool|bhul)\s+se\b[^.?!]{0,60}?"
    r"\b(?:paise|paisa|pese|rupaye|rupees|rs|amount|payment)\b[^.?!]{0,40}?"
    r"\b(?:transfer|bhej|daal|dal|de)\w*\b", re.IGNORECASE)
_MISTAKE_HI = re.compile("(?:मैंने|हमने)\\s*(?:गलती|ग़लती|भूल)\\s*से[^।?!]{0,60}?(?:पैसे|पैसा|रुपये|रुपए)[^।?!]{0,40}?"
                         "(?:भेज|ट्रांसफर|डाल)")
# a mistaken transfer TO the listener is the refund-scam opener ("I sent you Rs 5000 by mistake")
_SECOND_PERSON = re.compile(
    r"\b(?:you|your|yours|u|aapko|apko|aap\s+ko|aapke|apke|aapka|apka|aapki|apki|tumko|tumhe|tumhein|tumhare|"
    r"tumhara|tujhe|tera|teri)\b|आपको|आपके|आपका|आपकी|तुम्हें|तुमको|तुम्हारे|तुम्हारा", re.IGNORECASE)
# someone else's request, or the speaker's own question ("they asked me to pay", "should I send money?")
_ASKED_BY_OTHERS = re.compile(r"\b(?:said|says|told|tells|asked|asks|asking|begged|wanted|bola|boli|kaha|keh)\b",
                              re.IGNORECASE)
_NOT_A_REQUEST = re.compile(r"(?:\bto|\b(?:should|shall|will|would|can|could|did|do|must|may)\s+(?:i|we))\s*$",
                            re.IGNORECASE)


_CONTEXT = 200  # how far back the framing and request checks look (bounded, so many matches stay linear)


def _framed(sentence: str, start: int) -> bool:
    """The words before a match make it a hypothetical or someone else's words, not a report."""
    before = sentence[max(0, start - _CONTEXT):start]
    clause = before.rsplit(",", 1)[-1]
    return bool(_HYPOTHETICAL.search(clause) or _REPORTED.search(before) or _QUOTING.search(clause)
                or _DENIED.search(clause))


def _lost_money(rest: str) -> bool:
    """What follows "lost" is money: an amount or a bare "all of it", or an object phrase that names money ("my
    rent money", "my job and my savings"); not "touch", "you" or "my wallet"."""
    det = _DETERMINER.match(rest)
    if det is None:
        return not _NOT_MONEY_RE.match(rest)
    obj = rest[det.end():det.end() + 60]
    end = _OBJECT_END.search(obj)
    return bool(_MONEY_WORD.search(obj[:end.start()] if end else obj))


# The sender is describing a demand, not making it. Keep these cues clause-local.
_QUOTING = re.compile(
    r"\b(?:someone|they|he|she|message|sms|caller|note|letter|email|text|sender)\s+(?:reads?|said|says|told\s+me|claimed)\b"
    r"|\b(?:message|call|sms|email|text)\s*(?::|(?:saying|asking)\b)"
    r"|(?:किसी ने|फोन पर|संदेश में)\s*(?:कहा|लिखा)", re.IGNORECASE,
)
_NEGATED_HI = re.compile(r"\b(?:nahi+n?|nhi|nahin)\b|नहीं", re.IGNORECASE)
_DENIED = re.compile(r"\b(?:no(?:\s+one)?|nobody|never|neither|not|didn['’]t|haven['’]t|hasn['’]t)\s+"
                     r"(?:(?:actually|ever|really|any|have|been|a|an)\s+){0,3}$", re.I)

# Keep reporting a scam separate from reporting a completed loss. A payment alone is ordinary activity.
_TRANSFER = re.compile(
    _WHO + r"(?:['’]ve)?\s+(?:(?:have|has|had|just|already)\s+){0,2}(?:(?:paid|wired|deposited)\b|"
    r"(?:sent|transferred)\s+(?=(?:(?:some|the|my|our|him|her|them)\s+){0,2}"
    r"(?:money|cash|funds|payment|amount|fee|rupees|rs\b|inr\b|₹|\d)))"
    r"|\b(?:ma[iy]?ne|main\s+ne|mainne|mene|hamne|humne|mne|" + _RELATIVE_HINGLISH + r"\s+ne)\s+(?:\S+\s+){0,6}"
    r"(?:(?:p[ae]i?se|paisa|rupaye|rupees|advance|₹?[\d,]+)\s+(?:\S+\s+){0,2}(?:bhej|de|transfer\s+kar)\s+di(?:ye|e|ya)"
    r"|payment\s+kar\s+di(?:ya)?)\b"
    r"|(?:मैंने|हमने|" + _RELATIVE_HI + r"\s*ने)[^।?!]{0,60}(?:पैसे|रुपये|रुपए|\d)\s*(?:भेज|दे|ट्रांसफर कर)\s*दि(?:ए|ये|या)",
    re.IGNORECASE,
)
_DECEPTION = re.compile(
    r"\b(?:scammers?|fraudsters?|fraudulent|fake|phishing|scam|blocked\s+(?:me|us|him|her|them)|"
    r"disappeared|vanished|dhokha|thag\w*)\b|फर्जी|फ़र्ज़ी|घोटाला|ठग|धोखा|फ्रॉड|स्कैम", re.IGNORECASE,
)
_TRICKED = re.compile(
    r"\b(?:i|we)\s+(?:was|were|got|have been)\s+(?:tricked|conned|misled|duped)\s+into\s+"
    r"(?:paying|sending|transferring|wiring|depositing)\b"
    r"|\b(?:tricked|conned|misled|duped|cheated|scammed|defrauded|swindled|robbed)\s+"
    r"(?:me|us|" + _RELATIVE + r")\b(?!\s+on\b)",
    re.IGNORECASE,
)
_RELATIVE_EVENT = re.compile(
    r"\b(?:he|she|they)\s+(?:was|were|has been|have been|got)\s+(?:cheated|scammed|defrauded|duped)\b",
    re.IGNORECASE,
)
_SEEKING = re.compile(
    r"\b(?:can|could|will|would)\s+(?:you|u)\s+(?:please\s+)?(?:help|advise|guide)\b"
    r"|\b(?:please|pls|plz|needs?|any)\s+(?:your\s+)?(?:help|advi[cs]e|guidance)\b|\bhelp (?:me|us) check\b"
    r"|\b(?:what|how)\s+(?:do|can|should|shall)\s+(?:i|we|he|she)\s+(?:do|help (?:him|her|them)|check|report)\b"
    r"|\b(?:kya\s+k[ae]?r(?:u+n?|oo?n?|e[iy]?n?|na\s+chahiye)|(?:help|madad|guidance)\s+(?:ka?r\w*|chahiye))\b"
    r"|क्या\s*कर(?:ूँ|ूं|ें)?|मदद(?:\s*कैसे\s*कर(?:ूँ|ूं|ें))?|(?:शिकायत|जाँच|जांच|रिपोर्ट)\s*कैसे"
    r"|किससे\s*संपर्क|कैसे\s*(?:जाँच|जांच|पता)",
    re.IGNORECASE,
)
_CHECK = re.compile(
    r"\b(?:is|was|could)\s+(?:this|it|that|(?:this|that|the)\s+(?:message|call|sms|text|email|link|offer))"
    r"\s+(?:be\s+)?(?:really\s+|for\s+|a\s+)?"
    r"(?:fraud|scam|genuine|true|real|legit(?:imate)?|fake|safe)\b|\bkya\s+(?:yeh?|vo)\s+(?:fake|real|scam|fraud|asli|sahi|genuine|sach)\b"
    r"|क्या\s*(?:यह|ये)\s*(?:धोखा|फर्जी|फ्रॉड|सही|असली|नकली|सुरक्षित|स्कैम)", re.IGNORECASE,
)
_DECISION = re.compile(
    r"\b(?:can|should|shall|do|must|may|could)\s+(?:i|we|he|she|they)\s+(?:trust|believe|reply|respond|ignore|block|report|"
    r"pay|share|send|click|open|transfer|follow|proceed)\b"
    r"|\bkya\s+(?:mujhe|main|hum)\b.{0,50}\b(?:chahiye|karu+n?|du+n?|bheju+n?)\b"
    r"|क्या\s*(?:मुझे|मैं|हम).{0,50}(?:चाहिए|करूँ|करूं|दूँ|दूं)", re.I,
)
_REPORT = re.compile(
    r"\b(?:(?:i|we)\s+(?:want|need|have)\s+to|(?:how|where)\s+(?:do|can|should)\s+(?:i|we)|"
    r"help\s+(?:me|us)(?:\s+to)?|i(?:['’]m| am))\s+(?:report(?:ing)?|complain(?:ing)?|"
    r"(?:file|lodge|raise|register|make|filing|lodging)\s+(?:a\s+)?(?:\w+\s+){0,3}complaint)\b"
    r"|\b(?:mujhe|main|hum)\b.{0,65}\b(?:report|complaint|shikayat)\s+kar\w*"
    r"|(?:मुझे|मैं|हम).{0,65}(?:शिकायत|रिपोर्ट)\s*कर",
    re.IGNORECASE,
)
_RECEIVED = re.compile(
    r"\b(?:i|we|" + _RELATIVE + r")\s+(?:(?:just|have|has|was|were|had)\s+){0,2}"
    r"(?:got|received|forwarded|(?:was|were)\s+sent|forwarding)\b"
    r"|\b(?:they|someone|he|she)\s+(?:sent|asked|told|is asking)\s+(?:me|us)\b"
    r"|\b(?:mujhe|muje|mujhko)\b[^.?!]{0,60}\b(?:mila|aaya|aya|bheja)\b|मुझे[^।?!]{0,60}(?:मिला|भेजा|आया)",
    re.IGNORECASE,
)
_FORWARDED = re.compile(
    r"\b(?:message|sms|text|what|that|this)\s+(?:(?:i|we)\s+(?:received|got)|(?:they|someone|she|he)\s+sent\s+me)"
    r"|\b(?:i|we)\s+(?:was\s+)?forward(?:ing|ed)\b|\b(?:it|that|this)\s+(?:was\s+)?(?:a\s+forward|sent\s+to\s+me|"
    r"came\s+from)\b|\b(?:someone(?:\s+else)?|they|he|she)\s+sent\s+(?:me|us)\b"
    r"|\b(?:i|we|" + _RELATIVE + r")\s+(?:received|got)\s+(?:it|this|that|the\s+message)\s+(?:from|message|sms|text)\b"
    r"|\b(?:this|that|it)\s+(?:is|was)\s+what\s+(?:the\s+caller|they|he|she)\s+(?:told|sent|asked)\s+me\b"
    r"|\b(?:yeh?|woh?)\s+(?:message|msg|sms)\b.{0,35}\b(?:mila|a+ya)\b|(?:यह|ये)\s*(?:मैसेज|संदेश).{0,35}(?:मिला|आया)", re.IGNORECASE,
)
_SUSPICIOUS = re.compile(r"\b(?:suspiciou?s|phishing|fraud\w*|scam\w*|fake|dubious|impost[oe]r|fishy|bogus|hoax|"
                         r"dhokh?a|thagi|con\s+(?:me|us))\b|संदिग्ध|फर्जी|फ़र्ज़ी|नकली|फ्रॉड|ठगी|धोखा|स्कैम",
                         re.IGNORECASE)
_FINANCIAL = re.compile(
    r"\b(?:otp|kyc|upi|pin|cvv|password|sensitive\s+(?:details|information)|account|bank|transfer|pay(?:ment)?|"
    r"paid|debit\w*|card|transaction|message|sms|email|link|deposit|paise|rupaye|refund|loan|receipt|"
    r"investment|fee|charge|pension|verification|text|voicemail)\b"
    r"|मैसेज|संदेश|खात[ेा]|ओटीपी|पिन|पैसे|यूपीआई|बैंक|लिंक|भुगतान|रसीद|लेनदेन|कार्ड|रुपये|शुल्क", re.IGNORECASE,
)
_UNCERTAIN = re.compile(
    r"\b(?:may\s+have|maybe|might|perhaps|possibly|unsure|not\s+sure|don't\s+know\s+(?:if|whether)|shayad)\b|शायद",
    re.IGNORECASE,
)
_POSSIBLE_EVENT = re.compile(
    r"\b(?:i|we|my|our)\b[^.?!]{0,65}\b(?:paid|transferred|debited|cheated|scammed|defrauded"
    r"|(?:lost|sent)\s+(?:money|cash|funds|₹|\d))"
    r"|\b(?:mere|maine|mene)\b[^.?!]{0,50}\b(?:kat|bhej)\b|मेरे[^।?!]{0,40}कट", re.IGNORECASE,
)


_INCIDENT = re.compile(
    r"\b(?:police|arrest\w*|custody|cbi|threat\w*|pretend\w*|impersonat\w*|detained|dhamk\w*|"
    r"kyc|otp|verification\s+code|password|ransom|withdrawal|deposit|blackmail\w*)\b|पुलिस|गिरफ्तार|धमकी|ओटीपी|पिन|केवाईसी", re.I)
# Direction matters. "They called us" describes contact. "Call us" is an instruction.
_CONTACT = re.compile(
    r"\b(?:called|phoned|contacted|asked|asking|threaten(?:ed|ing)?|blackmail(?:ed|ing)?|pressur(?:ed|ing))\s+"
    r"(?:me|us|" + _RELATIVE + r")\b"
    r"|\b(?:i|we|" + _RELATIVE + r")\s+(?:(?:just|was|were|has|have|is|being)\s+){0,3}"
    r"(?:(?:got|received)\s+(?:\w+\s+){0,3}(?:call|sms|message|text)|threatened|blackmailed|contacted|being\s+asked)\b"
    r"|\b(?:mujhe|mujhse|humein|humse|" + _RELATIVE_HINGLISH + r"\s+(?:ko|se))\b[^.?!]{0,70}"
    r"\b(?:maa?ng\w*|dhamk\w*|bol\s+rahe|call\s+(?:a+ya|kar))\b"
    r"|(?:मुझे|मुझसे|हमसे|" + _RELATIVE_HI + r"\s*(?:को|से))[^।?!]{0,70}(?:कॉल|फोन|संदेश|मैसेज|धमक|मांग|माँग)", re.I)
_HELPLINE = re.compile(
    r"\bis this (?:the |a )?(?:help(?:line| number)|number (?:that|for)).{0,64}\?", re.I)
_RELAY = re.compile(
    r"\b(?:whatsapp|sms|message|msg|mail)\s+(?:a+ya|mila)\b|"
    r"\breceived (?:an? )?(?:voice note|call|voicemail|email)\b|"
    r"\b(?:got|forwarded|received|sent me)\s+(?:me\s+)?(?:this|that|an? (?:sms|message|text))\b|"
    r"मुझे.{0,40}(?:मिला|आया)", re.I)
_CLARIFIES = re.compile(
    r"\b(?:this|it|that) happened to (?:me|"+_RELATIVE+r")\b|"
    r"\b(?:i(?:'m| am) (?:just )?asking|please (?:tell|advise)) .{0,35}\b(?:genuine|safe|real|scam|fraud)\b|"
    r"\b(?:i|we) (?:have )?(?:already )?(?:paid|sent (?:the )?money to) (?:him|her|them)\b", re.I)
_REPORTED_CALL = re.compile(
    r"\b(?:called me|phoned me|(?:called|phoned) (?=saying|claiming|pretending)|i (?:received|got) a call|call a+ya)\b.{0,90}"
    r"\b(?:claiming|claimed|pretending|saying|said|bola|bol rahe)\b", re.I | re.S)
# A relative may be introduced in a preceding clause, then referred to by pronoun.
_INDIRECT_CONTACT = re.compile(
    r"\b(?:she|he|they) (?:received|got) (?:an? )?(?:phone |video )?(?:call|text|message|email)\b"
    r"|\b(?:threatened|blackmailed|pressured|contacted) (?:him|her|them)\b", re.I)
_THREAT = re.compile(
    r"\b(?:block(?:ed)?|frozen|freeze|suspend(?:ed)?|arrest(?:ed)?|deactivat\w*|penalty|fine|"
    r"expire\w*|click|immediately|urgent\w*|turant|jaldi)\b|तुरंत|गिरफ्तार|बंद कर", re.I)
_QUOTED_DEMAND = re.compile(
    r"(?<!not )(?<!never )\b(?:pay|transfer|send|enter|share|submit|provide|verify|deposit)\b[^.!?]{0,35}"
    r"\b(?:fee|money|payment|deposit|bond|password|pin|otp|card|account)\b", re.I)
_INQUIRY = re.compile(
    r"\b(?:can|may|could) (?:i|we) ask (?:you )?about\b|\b(?:call|email|sms|message|text) "
    r"(?:(?:that|which) )?(?:i|we) (?:got|received)\b", re.I)
_COMPROMISED = re.compile(
    r"\b(?:i|we|maine|mene|" + _RELATIVE + r")\b[^.?!]{0,45}\b"
    r"(?:shared|gave|told(?!\s+(?:me|us)\b)|bata|diya|read out|sent)\b"
    r"[^.?!]{0,40}\b(?:otp|pin|code|password|cvv)\b"
    r"|\b(?:made|got|persuaded)\s+(?:me|us|" + _RELATIVE + r")\s+(?:to\s+)?(?:read|share|give|send)\b"
    r"[^.?!]{0,40}\b(?:otp|pin|password|cvv|code)\b"
    r"|\b(?:maine|mene|humne|" + _RELATIVE_HINGLISH + r"\s+ne)\b[^.?!]{0,55}\b(?:otp|pin|code|password)\b"
    r"[^.?!]{0,25}\b(?:bata|diya|bhej)\b"
    r"|(?:मैंने|हमने|" + _RELATIVE_HI + r"\s*ने)[^।?!]{0,40}(?:ओटीपी|पिन|पासवर्ड|OTP)[^।?!]{0,25}(?:बता|दे|भेज)\s*दिया", re.I)
_NEGATION = re.compile(r"\b(?:never|not(?!\s+sure)|didn['’]t|haven['’]t|hasn['’]t|wasn['’]t)\b", re.I)
_INFORMATION = re.compile(
    r"\b(?:help\s+(?:me\s+)?(?:explain|understand)|if\s+(?:i|we)\s+(?:get|receive|lose|see|ever|were to)"
    r"|if\s+someone\s+(?:asks|sends|calls|threatens))\b", re.I)

# An authenticity question needs a subject. The question must belong to the current
# speaker, but a quoted demand or a preceding message can supply that subject.
_AUTHENTICITY = re.compile(
    r"\b(?:genuine|real|safe|normal|legit(?:imate)?|trust\w*|sach\s+(?:hai|ho|tha)|asli)\b|असली|सच|सुरक्षित|भरोसा", re.I)
_QUESTION = re.compile(
    r"\b(?:(?:is|was|could|does) (?:this|that|it)|(?:if|whether) (?:this|that|it)|"
    r"(?:do|can|could) you (?:think|check|tell)|how (?:can|do) (?:we|i|she|he) (?:know|tell|check)|"
    r"kya|kaise|pata nah?i)\b|क्या|कैसे|जानना चाह", re.I)
_CONCERN = re.compile(
    r"\b(?:worried|concerned|afraid|nervous|scared|alarmed|gh?abra\w*|darr?)\b|चिंता|घबरा रहा|घबरा रही|डर लग", re.I)
_SELF = re.compile(r"\b(?:i|we|mujhe|main|mujhko|hum)\b|मुझे|मैं|हम", re.I)
_EXPOSURE = re.compile(
    r"\b(?:i|we|" + _RELATIVE + r") (?:have |just |already |almost )?(?:clicked|opened|shared|uploaded|"
    r"gave|fell for|entered|installed|downloaded)\b"
    r"|\b(?:details|id|documents?|card|pin|password|photo)\b.{0,45}\b(?:bhej|share|upload|daal|bata)\w*"
    r"|(?:कार्ड|खाते|पहचान|जानकारी).{0,35}(?:भेज|बता|दे दी)", re.I)
_HARM = re.compile(
    r"\b(?:i|we|" + _RELATIVE + r") (?:have been|was|were|got|am being|is being) (?:tricked|threatened|blackmailed)\b"
    r"|\b(?:mere|" + _RELATIVE_HINGLISH + r" ke) saa?th (?:kuch )?galat hua\b"
    r"|\b(?:main|mai) (?:pha?s|fas) ga(?:ya|yi)\b|मेरे साथ (?:कुछ )?गलत हुआ", re.I)
_REPORTED_REQUEST = re.compile(
    r"\b(?:asked|asking|told|wants?|wanted|urged|requires?) (?:me|us|him|her|" + _RELATIVE + r") to "
    r"(?:pay|transfer|deposit|send|share|complete a payment)\b"
    r"|\b(?:asking|demanding|asked) (?:for )?(?:an? |the )?(?:\w+ ){0,2}(?:fee|payment|deposit|money)\b"
    r"|\b(?:paise|payment|paisa) (?:maa?ng\w*|request)\b|पैसे (?:मांग|माँग)", re.I)
_RECOVERY = re.compile(
    r"\b(?:paisa|paise|pese) [vw]a+pas (?:kaise|mil\w*)\b|पैसे वापस (?:मिल|कैसे)"
    r"|\b(?:me|mujhe|hame|hume) block k(?:a)?r\s*(?:diya|dia)\b"
    r"|\b(?:not|nahi|nhi) (?:responding|replying|utha rahe)\b", re.I)
_PAYMENT_UPDATE = re.compile(
    r"\b(?:i|we) (?:have |had )?(?:not |haven't )?(?:paid|transferred|sent) (?:it|anything|yet|them)\b"
    r"|\b(?:payment|paise|paisa)\s+nah?i+n?\s+(?:ki|di|bhej\w*)\b|(?:भुगतान|पैसे)\s*नहीं", re.I)


# Attribute reported instructions before looking at imperatives inside them.
# A question about a third party's demand is not an offer to help the listener.
_SOURCE = re.compile(
    r"\b(?:someone|stranger|unknown caller|they|he|she|a caller|the (?:caller|text|email|letter|message))\b"
    r".{0,45}\b(?:sent|says?|said|asked|told|demand\w*|want\w*|claim\w*|insist\w*)\b"
    r"|\b(?:was sent|got this|got a|reached me|sent to|came to|wrote to|asking for|received|forwarded)\b"
    r"|\b(?:bola|bol[ei]|bol rahi|keh rahe|kaha|likha|maang\w*|aaya|aayi|mila|bheja|bheji)\b"
    r"|कहा|बोल|भेजा|भेजी|मिला|आया|आयी|लिखा|माँग|मांग|बताया", re.I)
_PROTECT = re.compile(
    r"\b(?:should (?:i|we|they|she|he)|can (?:we|i) trust|wh(?:ere|o|om) (?:can|should|do) (?:i|we)|"
    r"what (?:can|do|should) (?:we|i)|is (?:it|this|that) (?:safe|genuine|legit|normal|true|real)|"
    r"report (?:this|it|them)|check (?:if|whether)|haven['’]?t paid|not paid|worried|concerned|"
    r"(?:asli|sahi|safe|sach) hai|kya (?:kar\w*|ye|yeh)|kahan (?:ja\w*|report)|bharosa|nahi diya)\b"
    r"|क्या (?:कर|ये|यह|मुझे|मैं|हम)|सही है|भरोसा|कैसे बच|कहाँ|डर लग|सच है|असली है|नहीं (?:दिए|भेजे)", re.I)
_INDIRECT_RISK = re.compile(
    r"\b(?:voucher|code|identity|shared?|screen|fine|threat\w*|paid|deposit|demand\w*|password|send|wire|pay|"
    r"fees?|crypto|penalty|bhej\w*|maang\w*|dhamk\w*)\b|धमक|भेज|देना|कोड|जुर्माना|जमा|कटे", re.I)


def _reported_advice(raw: str, speaker: str, previous: str) -> bool:
    if not _PROTECT.search(speaker) or _HYPOTHETICAL.search(speaker) or _INFORMATION.search(speaker):
        return False
    source = bool(_SOURCE.search(speaker) or _CONTACT.search(speaker) or _RELAY.search(speaker)
                  or _FAMILY.search(speaker) or _SOURCE.search(previous) or _FAMILY.search(previous))
    subject = raw + "\n" + previous
    return source and bool(_has_context(subject) or _INDIRECT_RISK.search(subject))


def _has_context(text: str) -> bool:
    return bool(_FINANCIAL.search(text) or _MONEY_WORD.search(text) or _SUSPICIOUS.search(text) or _INCIDENT.search(text))


def _help_request(text: str, previous: str, quoted: str) -> bool:
    suspicious = _SUSPICIOUS.search(text)
    financial = _FINANCIAL.search(text) or _MONEY_WORD.search(text)
    if (suspicious or _INCIDENT.search(text)) and any(
            not _framed(text, m.start()) and not _NEGATED_HI.search(m[0]) for m in _CONTACT.finditer(text)):
        return True
    if _HELPLINE.search(text) and (suspicious or financial or _FRAUD_CUE.search(text) or "1930" in text):
        return True
    risk = suspicious or _INCIDENT.search(text) or (financial and _THREAT.search(text))
    if risk:
        # Conditional threats inside the caller's speech do not negate the reported contact.
        contact = _REPORTED_CALL.search(text)
        if contact and not _framed(text, contact.start()):
            return True
        indirect = _INDIRECT_CONTACT.search(text)
        if indirect and not _framed(text, indirect.start()) and (_FAMILY.search(text) or _FAMILY.search(previous)):
            return True
    if suspicious and _INQUIRY.search(text) and not _INFORMATION.search(text):
        return True
    for match in _COMPROMISED.finditer(text):
        if _NEGATION.search(match[0]) or re.search(r"\b(?:discount|promo|coupon|postal|zip|door)\b", match[0], re.I):
            continue
        if not _NEGATED_HI.search(match[0]) and not _framed(text, match.start()):
            return True
    if _REPORT.search(text) and (suspicious or _FRAUD_CUE.search(text) or financial):
        return True
    if _RECEIVED.search(text) and suspicious and not _HYPOTHETICAL.search(text):
        return True
    if _INFORMATION.search(text):
        return False
    prior = bool(previous and _has_context(previous))
    current = bool(suspicious or financial or _has_context(quoted))
    context = current or prior
    received = _RECEIVED.search(text) or _RELAY.search(text) or _CONTACT.search(text)
    if _CHECK.search(text) and (context or received):
        return True
    if _QUESTION.search(text) and (suspicious or (context or received) and _AUTHENTICITY.search(text)):
        return True
    if _DECISION.search(text) and (suspicious or _INCIDENT.search(text) or context and _AUTHENTICITY.search(text)):
        return True
    request = _SEEKING.search(text)
    if request and (current or prior and re.fullmatch(
            r"(?:\s+(?:me|us|please|pls|plz|check|it|this|now|next))*[?!।.\s]*",
            text[request.end():], re.I)):
        return True
    exposure = _EXPOSURE.search(text)
    if _CONCERN.search(text) and (exposure or received or quoted or prior and (_FAMILY.search(text) or _SELF.search(text))):
        return True
    if not _HYPOTHETICAL.search(text):
        if any(not _framed(text, m.start()) for m in _HARM.finditer(text)):
            return True
        if exposure and (suspicious or _MISTAKEN.search(text)):
            return True
        demand = _REPORTED_REQUEST.search(text)
        if demand and not _framed(text, demand.start()) and (received or _RECEIVED.search(previous)):
            return True
        if _RECOVERY.search(text) and context:
            return True
        if prior and (_PAYMENT_UPDATE.search(text) or _TRANSFER.search(text)) and (
                _INCIDENT.search(previous) or _SUSPICIOUS.search(previous) or _REPORTED_REQUEST.search(previous)
                or _QUOTED_DEMAND.search(previous) or _THREAT.search(previous)):
            return True
    # A short follow-up can identify an earlier apparent demand as a forwarded message, even after restart.
    if prior:
        return bool(_CLARIFIES.search(text) or _CHECK.search(text) or _DECISION.search(text)
                    or _FORWARDED.search(text))
    return False


def _loss_in(sentence: str, fraud_cue: bool, transfer_cue: bool, relative: bool) -> bool:
    """fraud_cue: the message names a fraud (a relative's loss counts only then)."""
    relative_ok: Optional[bool] = None
    for m in _LOST.finditer(sentence):
        if not _lost_money(sentence[m.end():m.end() + 80]) or _framed(sentence, m.start()):
            continue
        if m.group("rel"):
            if relative_ok is None:  # a loss to fraud, never a transfer by mistake
                relative_ok = fraud_cue and not _MISTAKEN.search(sentence)
            if not relative_ok:
                continue
        return True
    if transfer_cue and any(not _framed(sentence, m.start()) and not _NEGATED_HI.search(m[0])
                            for m in _TRANSFER.finditer(sentence)):
        return True
    if relative and any(not _framed(sentence, m.start()) for m in _RELATIVE_EVENT.finditer(sentence)):
        return True
    for rx in (_DEFRAUDED, _TRICKED, _LOSS_EN, _LOSS_HINGLISH, _LOSS_HI):
        if any(not _framed(sentence, m.start()) and not _NEGATED_HI.search(m[0]) and not _NEGATION.search(m[0])
               for m in rx.finditer(sentence)):
            return True
    if _SECOND_PERSON.search(sentence):
        return False
    for rx in (_MISTAKE_EN, _MISTAKE_HINGLISH, _MISTAKE_HI):
        if any(not _framed(sentence, m.start()) for m in rx.finditer(sentence)):
            return True
    return False


def _own(sentence: str, rx: re.Pattern, request: bool = True) -> bool:
    """rx matches in the sender's own words (not someone else's request, not a hypothetical; with request, not the
    sender's own question or an infinitive: "should I send", "they told me to pay")."""
    for m in rx.finditer(sentence):
        before = sentence[max(0, m.start() - _CONTEXT):m.start()]
        if _ASKED_BY_OTHERS.search(before) or _framed(sentence, m.start()):
            continue
        if request and _NOT_A_REQUEST.search(before):
            continue
        return True
    return False


def assistance_kind(text: str, previous: str = "") -> str:
    """Classify the sender's own request before any persona work. None of these outcomes verifies a loss."""
    raw = (text or "")[:MAX_TEXT_CHARS]
    t = _QUOTED.sub(" ", raw)
    sentences = [s.strip() for s in _SENTENCE.split(t) if s.strip()]
    fraud_cue = _FRAUD_CUE.search(t) is not None
    transfer_cue = bool(_DECEPTION.search(t) or _SEEKING.search(t) or _CHECK.search(t))
    relative = bool(_FAMILY.search(t))
    losses = [_loss_in(s, fraud_cue, transfer_cue, relative) for s in sentences]
    if not any(losses) and _reported_advice(raw, t, previous):
        return "help"
    for s, loss in zip(sentences, losses):
        if (_own(s, _TO_LISTENER, request=False) or _own(s, _PAY_TO) or _own(s, _ASKS_SECRET)
                or (not loss and _own(s, _ASKS_MONEY))):
            return ""
    if _UNCERTAIN.search(t) and (any(losses) or any(
            not _NEGATION.search(m[0]) and not _NEGATED_HI.search(m[0]) for m in _POSSIBLE_EVENT.finditer(t))):
        return "possible_loss"
    if any(losses):
        return "reported_loss"
    if t != raw and _RELAY.search(t) and (
            _CHECK.search(t) or re.search(r"\b(?:fishy|suspicious|scam|weird|worried|fraud)\b", t, re.I)):
        return "help"
    quotes = _QUOTED.findall(raw) if t != raw else []
    if quotes and (_RELAY.search(t) or _RECEIVED.search(t) or _QUOTING.search(t)) and not _HYPOTHETICAL.search(t):
        # A forwarded instruction with an urgent demand is different from an ordinary reminder.
        for quote in quotes:
            if (_THREAT.search(quote) or "?" in t) and (
                    _QUOTED_DEMAND.search(quote) or _ASKS_SECRET.search(quote) or _ASKS_MONEY.search(quote)):
                return "help"
    if _help_request(t, previous[:MAX_TEXT_CHARS], " ".join(quotes)):
        return "help"
    # Quoted demands supply context for a question, never evidence of a payment by this sender.
    if t != raw and (_CHECK.search(t) or _SEEKING.search(t) or _DECISION.search(t)) and _has_context(raw):
        return "help"
    return ""


def reports_loss(text: str) -> bool:
    """True only for a claim of completed loss or deception, not a request for advice or an uncertain loss."""
    return assistance_kind(text) == "reported_loss"


def guidance(language: str, first: bool = True) -> str:
    table = GUIDANCE if first else FOLLOW_UP
    return table.get(language, table["en"])
