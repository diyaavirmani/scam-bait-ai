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
# The same subject can be relayed, questioned, reported or acted on.
# Look for who is asking and what they want done before looking at topic.
_AUTHENTICITY = re.compile(
    r"\b(?:real|actual|approved|pakki|theek|genuine|legit(?:imate)?|official|true|authentic|fake|scam|trusted|trustworthy|believable|fraud|valid"
    r"|asli|sahi|sach(?! sach| bata)|nakli|bharosa|dhokha|farzi|maanya|recogni[sz]ed)\b|असली|सही|सच|फ[़]?र्ज[़]?ी|नकली|धोखा|वैध|भरोसा|प्रामाणिक")
_INQUIRY = re.compile(
    r"(?<!this )(?<!it )(?<!that )(?<!he )(?<!she )\b(?:is|are|was|could|would|do|does|did) (?:this|that|it|the|they|these|he|she|such|an?|you think)\b"
    r"|\b(?:kya|kaise|kaisa|hai na|how (?:do|can)|if|whether)\b|क्या|कैसे|कहीं")
_VERIFY = re.compile(
    r"(?:^|[?.!,]\s*)(?:is|are|was|were)\s+[^?!।]{2,65}\b(?:real|legitimate|genuine|official|trustworthy|authentic|credible|safe)\s*[?!.]*$"
    r"|\b(?:do|would|does|can) (?:\w+ ){0,3}(?:banks?|officers?|agents?|officials?|courts?|companies|employers?) "
    r"(?:really |ever |normally )?(?:collect|request|ask|charge|demand|require)\b"
    r"|\b(?:genuine|asli|trusted|authentic|legitimate|sach) (?:ya nahi\w*|hot[ai] hai|ho sak\w*)\b"
    r"|\b(?:bharosa|yakeen|vishwas|trust) kar(?:u+n?|ein?|na chahiye)\b|(?:ठीक|असली|सही|सुरक्षित) है क्या"
    r"|\b(?:legitimate|trustworthy|authentic|credible)\s*[?]$"
    r"|(?:,\s*|^)(?:trustworthy|authentic|credible|genuine)$|\b(?:verify|confirm|check) karog[ei]\b"
    r"|भरोसा (?:करें|करूं) क्या|"
    r"\b(?:how (?:do|can) (?:i|we) (?:verify|check|confirm) (?:their|the|this)|help (?:me )?verify|"
    r"(?:is|does|do|would) (?:this|that|a |the )?.{0,25}\bbanks? (?:do|ask|require|send|request)|"
    r"(?:is|does) .{0,38}proof (?:of|that|they)|(?:is|are|was) (?:it|that|this|an? )?.{0,40} (?:legit|real|genuine)\?)"
    r"|\b(?:sarkari|bank|company|samiti|agency|police|officer).{0,52}(?:aise?|aisa|aisi|sach|pakka|theek) .{0,36}(?:hain?|tha|thi) kya\b"
    r"|(?:क्या|कहीं).{0,23}(?:बैंक|डाक|सरकार|पुलिस).{0,25}(?:पैसे|पूछ|माँग|मांग)|असली .{0,25}कहाँ"
    r"|\b(?:is|was|are|were) (?:this|that|it|these|they) (?:really|actually) (?:an?|the|from|with|part of)\b"
    r"|\b(?:does|would) .{0,45}\b(?:mean|prove|show)\b.{0,40}(?:legit\w*|genuine|real|official|fake|approved)\b"
    r"|\b(?:genuine|asli|sahi|sach|real|legit) (?:hai[nm]?|tha|thi) (?:ya|ki|kya)\b"
    r"|\b(?:verify|confirm|check|tasalli) kar[nw]\w* (?:hai|tha|thi)\b"
    r"|(?:जांच|जाँच|पुष्टि|तस्दीक) (?:कर (?:बत|दे)|करना|करें|करा|कीजि|चाह)|क्या.{0,24}(?:मैसेज|संदेश|पत्र|लिंक|कॉल).{0,14}(?:आपका|आपकी|असली|नकली)"
    r"|(?:है|हैं) या (?:अफवाह|धोखा|नकली)"
    r"|\b(?:can|could|should|do) (?:i|we|he|she) (?:trust|believe|verify|authenticate)\b"
    r"|\b(?:how (?:do|can|should) (?:i|we)|(?:i|we) (?:want|need) to|please|can you|could you) "
    r"(?:verify|authenticate)\b(?! (?:your|our|kyc))"
    r"|\b(?:check|confirm) (?:the |this |that |their )?(?:sender|source|authenticity|identity|caller|legitimacy)\b"
    r"|\b(?:check|verify|confirm|find out|know) (?:if|whether)\b(?=.{0,62}\b(?:authentic|registered|licensed|affiliated|authori[sz]ed|real|legit\w*|official|genuine|valid|fake|scam|fraud\w*|safe|trust\w*)\b)"
    r"|\b(?:is|was|are|were) (?:this|that|these|those|the) (?:\w+ ){0,2}(?:messages?|emails?|texts?|calls?|links?) "
    r"(?:really )?from (?:you|your|the|them)\b"
    r"|\b(?:genuine|legit|real|asli|sahi|fake|scam|sach|official)(?: h(?:ai|e)?)?\s*(?:kya|[?])"
    r"|\b(?:verify|check|confirm|jaa?nch|pata) kaise\b|\bkaise (?:verify|check|confirm|pata|jaa?nch)\b"
    r"|\b(?:fake|nakli|farzi|scam|fraud|dhokha) (?:toh? )?nahi?n?[?]"
    r"|\b(?:real|genuine|legit|asli|sahi|fake|scam|official) ho sakt\w+ hai[?]"
    r"|(?:क्या|कहीं).{0,38}(?:आपका|आपकी|आपके|उन्हीं|अपना) (?:संदेश|लिंक|मैसेज|कॉल|पत्र)"
    r"|(?:असली|सही|सच|नकली|सुरक्षित) है[?？]|(?:पुष्टि|सत्यापन|जां?च|जाँच) कैसे|कैसे (?:पता|जाँच|जांच|पुष्टि)")
_ADVICE = re.compile(
    r"\b(?:any (?:advice|suggestions|guidance)|koi (?:sala+h|madad|advice)|sala+h deni|guide kar(?:oge|ogi|o|iye)|safe (?:exit|way out)|"
    r"where (?:do|should|can) (?:i|we) (?:turn|go|report)|how to (?:respond|report|avoid|stop|block|protect)|"
    r"(?:i|we) need (?:a |your )?(?:second opinion|hand (?:with|getting|blocking))|(?:could|can) someone (?:help|guide) (?:me|us|my)|"
    r"what(?:'s| is) the safest|kaise nikl\w*|kaha+n? jaa?y\w+|(?:baare|bare) mei?n? (?:help|madad))\b"
    r"|(?:क्या सलाह|शिकायत कहां|शिकायत कहाँ|किसके पास जाए)|"
    r"\b(?:need (?:some |your )?advice|need a way to (?:screen|protect|block|stop|filter)|"
    r"help (?:me|us) (?:figure out|shut|lock|freeze|prevent|respond)|"
    r"(?:kaise|kisse) (?:madad|sahayata)|(?:bachaa?v|bachaav|suraksha) bata\w*|"
    r"(?:secure|lock|protect|block|report) (?:kaise|karna sikha\w*)|kya jawa+b do+\w*|kya nahi share kar\w*|guide karo)\b"
    r"|(?:छिपा|छुपा|सुरक्षित).{0,28}(?:सिखा|बता)|(?:पहले|अब) क्या"
    r"|\b(?:what (?:should|can|do|shall) (?:i|we)|what now|should i|please (?:advise|guide)|(?<!you )need (?:your )?help|"
    r"(?:walk|guide|talk) (?:me|us) through|(?:help|advice) (?:needed|please)|"
    r"(?:privacy|security) settings? (?:kahan|kaise)|kya (?:nahi |nahin )?(?:share|jawab) (?:kar|doo?n)|"
    r"i need to ask|(?:please|pls|plz) help(?=[.!?]|$)|(?:guide|advise) (?:me|us)|help (?:me|us) (?:understand|report|recover|block|stop|remove|protect|secure|prevent|avoid|warn|check)|"
    r"how (?:do|can|should) (?:i|we) (?:report|recover|stop|block|protect|secure|remove|lock|prevent)|"
    r"kya (?:kar[uon]+|karna|kare[nm]?|kru|karein)|(?:help|madad|sahayata) (?:chahiye(?! thi)|ka?r\w*)|"
    r"samajh nahi aa|i am confused|(?:guide|madad|help) ka?r[eo]|sa?la+h (?:de|chahiye)|koi tips?|(?:raah|rasta|tareeka|upay) bata\w*)\b"
    r"|\b(?:how (?:can|do) (?:i|we)|(?:tell|show|teach) (?:me|us) how to) "
    r"(?:avoid|filter|protect|hide|prevent|safeguard|lock|remove|block|stop|secure)\b"
    r"|\bkaise (?:bach\w*|rok\w*|saavdhaan|sikha\w*|samjha\w*)\b"
    r"|(?:सलाह|राय|सुझाव) (?:चाहिए|दे|दीजिए)|(?:सावधानी|बचाव|सुरक्षा) (?:रख|कर|के लिए)|कैसे (?:बच|रोक|हटा|छुपा|बंद|सुरक्षित)|क्या कर[ूंूँे]|(?:मदद|सहायता) (?:चाहि|कर|कीजि)|समझ नहीं|कहाँ शिकायत|(?:राह|रास्ता|तरीका|उपाय) बता")
_PROTECTIVE = re.compile(
    r"\b(?:(?:i|we) (?:can't decide|cannot decide|feel stuck|are lost)|who (?:can|could|will) help|can (?:i|we) (?:get|have) .{1,35}(?:traced|blocked|reversed|cancelled)|"
    r"(?:can|could) i help (?:him|her|them) (?:stop|block|prevent|recover)|"
    r"(?:safety |security |safe )?(?:\w+ )?(?:tips|precautions|bachav|niyam) (?:chahiye|loon|bata\w*|mil\w*))\b"
    r"|(?:किसे|किसको) बता|कोई खतरा|क्या रास्ता|निपटना सिखा"
    r"|\b(?:how (?:do|can|should) (?:i|we)(?! (?:help|assist)(?: you| with|[ ?.]*$))|can you (?:help|guide|advise)|what (?:can|should) (?:she|he|they)|"
    r"safe hai|scam ka doubt|(?:ab )?next kya|kaise|kaha+n|kisko|kisse|kiske paas|kya (?:samjha|bata|kar)\w*|(?:sikha|bata)\w* (?:do|dein))\b"
    r"|कैसे|किससे|किसको|कहाँ|कहां|किसके पास|क्या (?:कर|मुझे|मैं|हम)")
_INCIDENT_ACCOUNT = re.compile(
    r"\b(?:i|we) (?:reported|flagged|forwarded) (?:this|the|that) (?:suspicious |fake )?(?:message|sms|call|text|threat|scam|group|account)\b"
    r"|\b(?:someone|somebody|a \w+) (?:pretending|posing|impersonating)\b"
    r"|\b(?:mere|meri|hamare|hamari|my|our) .{0,32}\b(?:chori|theft|duplicate|impersonation)\b"
    r"|\b(?:copy|clone|duplicate) of (?:my|our) .{0,35}(?:name|logo|account|photo|profile)"
    r"|\b(?:fake|nakli|farzi) \w+ (?:wala|wali|waale|se)\b"
    r"|\b(?:keh ?ke|bol ?ke|bol kar) .{0,38}(?:loot|bech|paise le|dara)"
    r"|(?:देखा|पाया) कि.{0,38}(?:की जगह|ठग|नकली|धमका)"
    r"|\b(?:i|we) (?:saw|observed|noticed|witnessed|reported|flagged)\b.{0,50}(?:fraud|fake|scam|suspicious|forged|threat)"
    r"|\b(?:flagging|reporting) (?:a |an )?(?:fake|fraudulent|suspicious|forged|phishing)\b"
    r"|\b(?:my|our) \w+(?:'s| has| was)? (?:been )?(?:caught|tricked|scammed|duped|defrauded)\b"
    r"|\b(?:they|someone|somebody|an? \w+) (?:made|forced|coerced|tricked) (?:him|her|me|us|them) (?:to |into )?(?:pay|send|transfer)"
    r"|\b(?:kisi ne|unhone|usne|app ne) (?:mujhe )?(?:dhamkaya|(?:bola|kaha).{0,42}(?:leak|charge|otp|pay|jama|dost|paise))\b"
    r"|\b(?:maine|humne|mene) .{0,26}(?:complaint|shika+yat) (?:ki|daali|dali|likhi)|(?:jhooth|fake|nakli|farzi|dhokh\w*) .{0,24}(?:nikl|darj|bech|bani)"
    r"|(?:किसी ने|लोगों (?:को|से)|नाम से|खुद को).{0,50}(?:ठग|झूठ|नकली|वसूल|माँग|धमक|बताकर|बता रहा)"
    r"|(?:धोखा|धोखाधड़ी|फर्जी|झाँसा|ठगी).{0,28}(?:हुआ|आशंका|भाग|किया|दिया)")
_REPORT = re.compile(
    r"\b(?:i|we|my \w+)\s+(?:(?:just|have|had|also|was|were) ){0,2}(?:got|received|was sent|was asked|was told|got sent)\b"
    r"|\b(?:got|received) (?:an? |this |that )?(?:\w+ ){0,3}(?:text|message|call|mail|email|sms|threat)\b"
    r"|\b(?:bank|company|employer|organisation|agent|seller|merchant|broker|admin|caller|officer|manager|stranger|scammer) (?:is |was )?(?:asked (?:me|us|her|him|them) to|asking for|wants? (?:him|her|them|me)|told (?:him|her|them|me)|demand\w*)\b"
    r"|\b(?:they|someone|somebody|caller|he|she|a man|an agent|a stranger)\b.{0,40}\b"
    r"(?:said|told me|called me|asked|asking|demanded|threatening|wants? me|sent me|messaged me|claim\w*)\b"
    r"|\b(?:sms|message|text|mail|call|notice) (?:that )?i (?:got|received)|\b(?:it|the message|the sms) (?:says|asks|reads)\b"
    r"|\b(?:i (?:am|was) reading (?:their|the|his|her) (?:script|message|text)|i was quoting|just forwarding|friend's message|(?:that|this) (?:was|is) what \w+ said)\b"
    r"|\b(?:unhone|usne|kisi ne|koi mujhe|wo mujhe|caller ne|bande ne|wale ne|app ne)\b.{0,52}(?:bola|kaha|maang|mang|puch|kiya|bhej|rha|raha|rahe)"
    r"|\b(?:mujhe|muje|mere|meri|hamare|humko|mujhse|mereko)\b.{0,65}(?:aaya|aya|aayi|mila|mili|bheja|bheji|maang|mang)"
    r"|\b(?:mujhe|hume|humein|mujhse|humse)\b.{0,36}\b(?:call|phone|msg|message|text) (?:kiya|aaya|ki|aayi)\b"
    r"|maine sirf .{0,18}forward|(?:किसी ने|उसने|उन्होंने|वो लोग).{0,64}(?:कहा|बोला|मांग|माँग|भेज|किया|आया|आई|मिला|धमक)"
    r"|(?:मुझे|मेरे|मेरी|उन्हें).{0,54}(?:कहा|बोला|मांग|माँग|भेजा|भेजी|किया|आया|आई|मिला|धमक)")
_COMPLAINT = re.compile(
    r"\b(?:i(?:'m| am| want to| need to| would like to)|calling to|here to|please) report(?:ing)?\b"
    r"|\b(?:please )?(?:log|record|report) (?:this|that|it) as\b"
    r"|\breporting (?:an?|the|this|that|some|my)\b|\b(?:lodge|file|record|register|make|log) (?:a |my )?(?:complaint|report)\b"
    r"|\b(?:complaint|report|shika+yat|rapat|soo?chna|su+chna) (?:ka?r(?:n[ai]| rah[ai])|den[ai]|de rah[ai]|likh\w*|darj)\b"
    r"|\b(?:fraud|thag\w*|scam|chori|nakli)\b.{0,45}\b(?:ki )?(?:complaint|shika+yat|report)\b"
    r"|\b(?:meri|yeh?|iski|uski|unki|ki) (?:complaint|shika+yat|rapat|report) hai\b"
    r"|\b(?:this|it|that) (?:is|was) (?:a |my )?(?:complaint|report) (?:about|against|of)\b"
    r"|(?:उसकी|इसकी|उनकी|की|मेरी) (?:शिकायत|रिपोर्ट) है|(?:शिकायत|रपट|रिपोर्ट|सूचना(?! देने वाली)) (?:करन|कर रह|की|लिख|देन|दे रह|दर्ज)|दर्ज (?:कर|कीजि)")
_CONTEXT = re.compile(
    r"\b(?:banks?|kyc|accounts?|otp|fraud|scam|money|links?|calls?|sms|messages?|emails?|texts?|request|offer|payment|transfer|"
    r"job|balance|deposit|fees?|rupees?|upi|password|suspicious|fraudulent|scammed|suspicion|contacts?|loan|refund|debit|doubt|precautions|paise|paisa|dhan|rupay\w*|phone|pay|paid|khaa?t\w*|raka?m|"
    r"sender|access|karz|kagaz|sandesh\w*|safety|security|scammers?|suspect|spam|unsafe|stranger\w*|impersonat\w*|identity|threat\w*|invest\w*|dhamk\w*|thag\w*|nakli|farzi|chori)\b|₹|"
    r"खात|बैंक|फ़?ोन|नियंत्रण|कॉल|मैसेज|संदेश|पैस|भुगतान|धमक|लिंक|नौकरी|ठग|धोख|चोरी|रकम|नुकसान|डरा|संदिग्ध|गलत इस्तेमाल|सुरक्षा")
_FORWARD = re.compile(
    r"^(?:fwd?|forwarded(?: message)?|quoted|फॉरवर्ड)\b"
    r"|\b(?:here(?:'s| is)|this is|that was) (?:the )?(?:\w+'s|their|her|his) (?:text|mail|message|note|demand)\b")
# Indirect speech often has no quotation marks. Remove the attributed
# assertion only, preserving an independent admission later in the turn.
_ATTRIBUTION = re.compile(
    r"\b(?:they|he|she|someone|stranger|caller|agent|message|text|sms|email|letter|notice|app) "
    r"(?:said|says?|claim(?:ed|s)?|told (?:me|us)|reads?|saying|keeps saying)\b"
    r"|\b(?:usne|unhone|kisi ne|caller ne) (?:mujhe )?(?:bola|kaha|bataya)\b"
    r"|(?:किसी ने|उसने|उन्होंने|फोन पर|संदेश में) (?:मुझे )?(?:कहा|बोला|लिखा|बताया)")
_CLAUSE_BREAK = re.compile(r"[,;.!?।]|\b(?:but|so|then|later|lekin|phir|aur)\b|लेकिन|फिर|और")
_NEGATIVE = re.compile(
    r"\b(?:paid (?:nothing|nobody)|(?:kuch|kuchh|abhi|koi) (?:bhi )?nahi+n? (?:diya|bhara|bhej\w*|chukaya))\b"
    r"|(?:कोई भुगतान नहीं|मैंने नहीं (?:भेजा|दिया|भरा))|"
    r"\b(?:didn't|did not|never|haven't|have not|hasn't|has not|no money|nothing|not yet)\b"
    r"[^.!?]{0,25}\b(?:pay|paid|sent|send|transfer\w*|debited|taken|lost|lose|charged|deducted)\b"
    r"|\b(?:nobody (?:paid|lost|sent|transferred)|no (?:financial )?(?:loss|purchases|funds|charges|payments?)(?! (?:required|needed|necessary|due|requested))|"
    r"(?:money|funds) (?:never|haven't|didn't|did not) (?:leave|go|move)|"
    r"(?:paisa|paise|nuksaa?n) nahi (?:gaya|gaye|hua))\b"
    r"|\b(?:p(?:ai|e)s[ae]|payment|transfer|maine|loss|nuksaa?n)\b.{0,25}n[a]?h?i+n?\s*(?:ki|kari|kiya|kiye|bhej|di|gay|hua)"
    r"|(?:पैस|भुगतान|मैंने|रुपये|नुकसान).{0,30}नहीं (?:भेज|की|किया|दि[एया]|कट|गए|गये|हुआ)")
_FAILED = re.compile(
    r"\b(?:transfer|payment|transaction) (?:bounced|was unsuccessful|reject (?:hua|kiya)|didn't succeed)\b"
    r"|\b(?:bank|app) (?:ne )?(?:(?:declined|rejected) it|reject kar di\w*|reject kiya)\b"
    r"|(?:लेनदेन|भुगतान|भेजना) (?:अस्वीकार|असफल)|भेज नहीं पाए|"
    r"(?:transaction|payment|transfer|भुगतान|ट्रांजैक्शन|लेनदेन).{0,28}"
    r"(?:failed|declined|reversed|cancelled|canceled|didn't go through|fail (?:hua|ho)|विफल|असफल|फेल|रद्द)"
    r"|\b(?:it|the charge|that|the debit) (?:was |has been )?(?:reversed|declined|failed|cancelled|didn't go through)\b"
    r"|\b(?:failed|declined|cancelled|reversed) (?:the |my )?(?:transaction|payment|transfer)\b")
_SENT = re.compile(
    r"\b(?:i|we) (?:thought|assumed|believed) .{0,45}\band (?:sent|transferred|paid) (?:the |that )?(?:money|amount|payment|fees?|₹|\d)"
    r"|\b(?:my \w+|mom|mum|dad|i|we) (?:already )?made (?:a |the |that )?payment\b"
    r"|\b(?:i|we|my \w+)\s+(?:(?:have|has|had|already|just|actually|also)\s+){0,3}(?:paid|transferred|wired|deposited|sent)\b"
    r"(?!.{0,10}\byou\b).{0,22}(?:₹|\d|money|rupees|funds|fee|amount|cash|deposit|payment|\bit\b|them(?=\s*[.!?]?$))"
    r"|(?:maine|mene|humne|papa ne|mummy ne|dost ne).{0,28}(?:paise?|pese|raka?m|payment|fee|transfer|₹|\d)"
    r".{0,18}(?:bhej di|de di|kar di|kr di|bhar di|transfer ki|pay ki)"
    r"|(?:मैंने|हमने|पापा ने|माँ ने).{0,28}(?:पैसे|रुपए|रकम|भुगतान|₹|\d).{0,18}(?:भेज दि|दे दि|कर दि|चुका दि|भर दि)")
_DISCLOSURE = re.compile(
    r"\b(?:i|we|she|he|mum|mom|dad|my \w+) (?:already |just |have |has |(?:was |got )?(?:tricked|fooled|duped) and )?(?:gave|sent|uploaded|shared|revealed) "
    r"[^.!?]{0,35}\b(?:otp|code|pin|password|id|identity document|passcode|passport)\b"
    r"|\b(?:mum|mom|dad|my \w+|i|we) .{0,45}\b(?:and|then) (?:gave|sent|revealed|shared) .{0,25}\b(?:code|otp|pin|password)\b"
    r"|\b(?:my|our) (?:account|phone|device|app|email|card).{0,22}(?:locked me out|taken over|posting|sending)"
    r"|\b(?:i(?:'m| am)? |now )?locked out (?:of (?:my|our)|now)|\b(?:pin|identity|password|card) theft\b"
    r"|\b(?:maine|mene|mummy ne|papa ne|dost ne).{0,55}(?:id|aadhaar|otp|code|pin|password).{0,25}"
    r"(?:bhej di|bata di|share kar di|upload kar di)"
    r"|(?:मैंने|माँ ने|पापा ने).{0,35}(?:कोड|अंक|पिन|पासवर्ड|पहचान पत्र).{0,22}(?:दे दि|बता दि|साझा कर|भेज दि|जमा की)"
    r"|(?:meri|mere|mera|मेरी|मेरे|मेरा).{0,20}(?:chura li|hack ho|चुरा लि|हैक हो)")
_COMPROMISE = re.compile(
    r"\b(?:i|we) (?:can no longer|cannot|can't|have lost|lost) (?:access|log in to|sign in to|use) (?:to )?(?:my|our|the) (?:account|email|app|banking)\b"
    r"|\b(?:somebody|someone|another person|stranger) (?:else )?(?:accessed|got into|took over) (?:my|our|her|his)\b"
    r"|\b(?:i let|i gave|they have).{0,32}(?:take over|control|remote access to) my (?:phone|screen|account|computer|laptop)\b"
    r"|\bmer[iae] .{0,25}(?:account|netbanking|khaa?ta|pehchaan|zameen) .{0,12}(?:kisi aur|dusre|doosr[ae])"
    r"|\b(?:my|our|mera|meri) .{0,28}(?:phone|channel|account).{0,22}(?:strange|weird|unknown) (?:posts?|messages?|updates?)"
    r"|(?:मेरा|मेरे|मेरी).{0,28}(?:ब्योरा|जानकारी|फोटो|नंबर|दस्तावेज).{0,18}(?:बाहर चल|लीक|चोरी|गायब)"
    r"|(?:my|our|meri|mera|मेरी|मेरा).{0,28}(?:unknown|unauthori[sz]ed|suspicious) (?:login|access)"
    r"|(?:my|our|mera|मेरा).{0,24}(?:hacked|compromised|hack ho|हैक)"
    r"|(?:i|my \w+) (?:clicked|opened|installed).{0,28}(?:suspicious|fake|phishing)"
    r"|\b(?:used|stole|taken over|took over|misused) (?:my|our) (?:identity|account|card|details|phone)\b"
    r"|(?:mere|meri|मेरे|मेरी) (?:paise|raka?m|pehchaan|पैसे|रकम|पहचान).{0,22}"
    r"(?:chura|loot|le liye|ले लिए|निकाल लि|चुरा|लूट)")
_DEBIT = re.compile(
    r"\b(?:my|the|our) (?:money|amount|payment) (?:has been |was )(?:deducted|debited|taken out)\b"
    r"|\b(?:my|our) (?:balance|savings|cash|funds|money)\b.{0,25}\b(?:fell|dropped|gone|missing)\b"
    r"|\b(?:paise|paisa|raka?m|amount|payment|balance)\b.{0,22}\b(?:chal[ae]|kat|nikal|doob|gawaa?) (?:gay|gy|liye)"
    r"|\b(?:mera|mere|meri|bank|transfer|account|card).{0,20}(?:paise|paisa|raka?m|amount) (?:le liya|le liye|ga(?:ya|yi|ye)|gya|gye|gyi)\b"
    r"|\b(?:paise|paisa|raka?m|amount|money) (?:lekar|leke|le kar|le ke) (?:gayab|bhaa?g\w*)\b"
    r"|\b(?:do baar|dobara|double) (?:debit|deduct|charge) (?:hua|ho ga\w*)\b"
    r"|\b(?:my|our|his|her|their) (?:account|card) (?:was |has been )?(?:charged|debited) (?:again|twice|without)\b"
    r"|\b(?:withdrew|withdrawn|took|emptied|drained|stole) (?:my|our) (?:account|balance|money|savings|funds)\b"
    r"|\b(?:it|the money|the amount) (?:was taken from|left|went out of) (?:my|our|her|his|their) (?:account|card)\b"
    r"|(?:पैस|रकम|खाते|भुगतान|किश्त|कटौती).{0,32}(?:निकाल लि|कट (?:ग|रह)|डूब ग|चले ग|गँवा|गंवा|चुरा|ले लिए)")
# Financial loss, loss of access and asking for restitution are distinct.
# A request involving an asset can establish recovery intent without
# establishing that a debit, compromise or payment actually happened.
_ASSET = (
    r"(?:\b(?:money|funds?|balance|amount|savings|payments?|transfers?|transactions?|charges?|deposit|"
    r"instal+ments?|loan|debt|account|access|rights|channel|profile|e?mail|documents?|files?|password|phone|"
    r"paise|paisa|raka?m|karz|udhaar|daak|gehne|khaa?ta|nuksaa?n)\b|रकम|खात|नुकसान|भुगतान|पैस|कर्ज|उधार|कटौती|मजदूरी)")
_LOSS = re.compile(
    r"\b(?:loss|nuksaa?n) (?:hua|ho ga\w*)\b"
    r"|\b(?:the |my |our )?(?:deposit|payment|savings|earnings|balance|money) (?:is|was|are|has|have) (?:all )?"
    r"(?:gone|vanished|missing|stolen|disappeared)\b"
    r"|\b(?:my|our) (?:\w+ ){0,2}(?:account|profile|channel|e?mail|card|phone|documents?|files?) (?:is |was |has been )?"
    r"(?:stolen|taken over|compromised|hacked|hijacked)\b"
    r"|\b(?:i|we) (?:am|are|was|were|got|have been) locked out of (?:my|our)\b"
    r"|\b(?:my|our) (?:stolen|compromised|hacked|hijacked) (?:account|channel|email|card|phone)\b"
    r"|\b(?:chori|hack|gayab) ho ga\w*\b|(?:कागज|दस्तावेज|कार्ड|पहचान|खाता).{0,28}(?:गायब|चोरी|हैक)")
_AFFECTED = re.compile(
    r"\b(?:my|our|i|we|me|mine|hum|mera|meri|mere|apna|mujhe|maine|hamara|hamari|hamare)\b"
    r"|(?:मेरे|मेरी|मेरा|मुझे|मैं|हम|अपन[ाीे])")
_RECOVER = re.compile(
    r"\b(?:recover|get back|reverse|dispute|restore|regain|reclaim|recall|undo|challenge|retrieve) "
    rf"(?:\w+ ){{0,4}}{_ASSET}|\b(?:get|want|need|claim) (?:\w+ ){{0,4}}{_ASSET} back\b"
    rf"|{_ASSET}.{{0,28}}(?:\b(?:back|[vw]a+pas|revers\w*|disput\w*|restore|lauta\w*|recall\w*)\b|वापस|चुनौती|वापसी)"
    r"|\b(?:[vw]a+pas|money back|reverse|recover|restore|dispute) (?:kaise|chahiye|milega|milenge|karn\w*|la\w*|dila\w*)\b"
    r"|\b(?:how|kaise) (?:restore|recover|reverse|dispute)\b"
    r"|(?:account|access|card|banking|khata|khaata).{0,28}(?:lock|block|freeze) karwa\w*"
    r"|(?:कार्ड|खाता|खाते).{0,24}(?:बंद|ब्लॉक|फ्रीज) करवाना"
    r"|(?:कागज|पहचान|नकल|दस्तावेज).{0,20}(?:गलत इस्तेमाल कैसे रोक|रद्द करवा)"
    r"|\b(?:paisa|paise|raka?m|amount) .{0,25}(?:recover|lautaa?\w*|waapas|wapas|wap[a]?s|milenge)\b"
    r"|(?:वापस|वापसी) (?:कैसे|पाने|दिल|लाने|मिल|चाहिए|में)")
_REMEDY = re.compile(
    r"\b(?:can|could|how|please|want|need|trying|help|kaise|karn\w*|chahiye|milenge|madad)\b"
    r"|कैसे|वापसी|दिलाइ|पाने|चाहिए|मदद|करवाना है|[?]")
# Pair an action with its object, allowing either order in mixed-script messages.
_VALUABLE = (
    r"(?:₹|\d|\b(?:money|funds|cash|fees?|deposit|payment|paise|paisa|raka?m|amount|wallet|card|account|"
    r"upi|qr|debit|advance|vouchers?|password|pin|otp|cvv|kyc|screen|recovery (?:words|phrase)|code|unlock pattern|gupt ank)\b"
    r"|पैसे|रकम|नकद|खात[ेा]|जमा|कोड|ओटीपी|पासवर्ड|पिन|अंक|शुल्क)")
_PRESSURE = re.compile(
    r"\b(?:you (?:must|will|have to)|you'll|or else|unless you|warna|nahi toh?|turant|chupchaap|"
    r"immediately|right now|abhi|pehle|private(?:ly)?|don't tell|keep (?:it|this) secret)\b"
    r"|वरना|तुरंत|अभी|पहले|चुपचाप|निजी|मत बताना")
_COERCION = re.compile(
    r"\b(?:lose|arrest\w*|jail|seize\w*|suspend\w*|disconnect\w*|freeze|blocked|pay|settle|transfer|"
    r"hand over|need|must|chahiye|hoga|padega|bhej\w*|maang\w*|jama|daal\w*)\b|गिरफ्तार|बंद कर|देना|पड़ेगा|भेज|डाल")
_DIRECT = re.compile(
    r"\b(?:pay|deposit|send|transfer|share|provide|install|click|update|verify|submit|approve|enter|paste|read|"
    rf"give|forward|scan|wire|move|type|text|reply with)\b[^.!?]{{0,58}}(?:{_VALUABLE}|refund|this link|immediate|now\b|अभी)"
    rf"|{_VALUABLE}[^.!?।]{{0,55}}(?:\b(?:bhej\w*|bata(?:o|iye)|daa?l\w*|jama|do|dijiye|karo|karein|chahiye)\b"
    r"|भेज|डाल|दीजिए|दे दो|बताओ|बताइए|लिख दो|जमा कर|अभी|दो(?:[ .।]|$))"
    r"|\b(?:bhej\w*|jama|pay|transfer|payment|deposit|scan|share|approve)\s+(?:karo|kar do|kijiye|do|dijiye|karein)\b"
    r"|(?:पैसे|रकम|रुपये|शुल्क|खाते|नकद|पैसा).{0,30}(?:दें|दीजिए|दो|भेजि|डालि|करि|करें)"
    r"|(?:account|खाता).{0,40}(?:suspend|block|frozen|बंद)|digital arrest|guaranteed? .{0,20}returns?|डिजिटल अरेस्ट"
    r"|\b(?:enable|open|allow|give|grant) .{0,22}(?:remote access|control|screen shar\w*)\b")
# Context must relate a request to a sensitive action or an inducement.
# Preserve quotation and role separately from the risk of the request itself.
_ACCESS = re.compile(
    r"\b(?:otp|cvv|pin|password|passcode|private key|recovery (?:code\w*|phrase|words)|"
    r"(?:sign[ -]?in|login|porting|security|verification|card|bank|secret|one[ -]?time) (?:link|code|digits?|login)|"
    r"(?:owner|admin) of your (?:channel|account|page)|bank passbook|unlock pattern|remote (?:control|access)|screen (?:sharing|share)|share (?:your |the )?screen|both sides of (?:your|the) card|"
    r"(?:gupt|secret|private) (?:shabd|ank|code)|(?:card|atm).{0,25}(?:ank|digits?))\b"
    r"|(?:पिन|पासवर्ड|ओटीपी|गोपनीय|कार्ड.{0,25}(?:अंक|संख्या)|गुप्त (?:शब्द|अंक)|स्क्रीन.{0,15}नियंत्रण)")
_INSTRUCT = re.compile(
    r"\b(?:reply with|make me|share|text|paste|type|read|forward|enter|send|give|tell|show|grant|reveal|approve|allow|"
    r"(?:i|we) (?:need|require)|you must|put in|bhej\w*|bata\w*|bol\w*|likh\w*|dikha\w*|do|dijiye|chahiye)\b"
    r"|भेज|बताओ|बताइ|बता दो|बोलें|बोलिए|दिखा|बताने|डालना|सौंप|लिखवा|दीजिए|दे दो")
_PURCHASE = re.compile(
    r"\b(?:pay|transfer|wire|remit|top up|load|put|buy|send|give|move|deposit(?= (?:to|into|the|now|in|a |₹|\d))|"
    r"jama|daa?l\w*|bhej\w*|den[ai]|de do|lek[ae]r aao|bhar\w*|khareed\w*)\b"
    r"|देना|देनी|दीजिए|दे दो|दे दें|भेज|भिजवा|डाल|जमा|भरो|चुकाइ|देकर|मंजूर|लाकर|दे जाओ")
_PAYMENT_SUBJECT = re.compile(
    r"₹|\b(?:cash|money|balance|amount|wallet|dues|commission|deposit|charge|fees?|advance|funds|payment|"
    r"tip|refund|loan|investment|hissa|munaafa|"
    r"savings|bills?|tax|settlement|voucher|gift cards?|qr|upi|paise|paisa|raka?m|nakad|kharcha|ghoos|gehne)\b"
    r"|पैस|रकम|नकद|नोट|खर्च|बचत|शुल्क|फीस|दलाली|हिस्सा|चंदा|निकासी|कटौती|मनीऑर्डर|दाम|कीमत")
_INDUCEMENT = re.compile(
    r"\b(?:before (?:the |we |your )?(?:interview|release|offer|withdrawal)|(?:unlock|release|claim|withdraw|reserved?|qualify) "
    r"(?:it|your|the|a)|(?:deposit|pay|send|advance|transfer|amount|balance|money|fee|tax|paid).{0,28}(?:first|up ?front)|"
    r"refund\w*|offer letter|processing fee|registration fee|(?:personal|private|my|mere|meri|mera|niji) (?:bank |niji |personal |private )?"
    r"(?:account|commission|wallet|number|upi|fee|qr|khaa?t\w*)|guarantee\w*|double|profit pakka|fixed profit|no interview|insured against|"
    r"arrest|suspend\w*|disconnect\w*|freeze|threat\w*|urgent\w*|immediately|police|secrecy|"
    r"do(?:n't| not) (?:call|tell|ring|share)|bina dekhe|pehl[aei]|pahle|nahi toh?|warna|turant|abhi|aaj hi|chupchaap|akele)\b"
    r"|आगे बढ़ने|पहले|तभी|पहला|अभी|तुरंत|वरना|नहीं तो|नाम (?:हटा|काट|बना)|निजी|अलग से|गिरफ्तार|"
    r"जेल|धमकी|गारंटी|(?:नौकरी|भर्ती|इनाम|मुनाफ|जुर्मान|पुरस्कार)|मत बता|चुप रह|(?:मुझे|मेरे|मेरी) (?:घर|आदमी|खाते|हिस्सा|पास)")
_PRECAUTION = re.compile(
    r"\b(?:never|don't|do not|won't|should not|must not|will not|no need to|not to) "
    r"(?:ever |be asked to )?(?:share|ask|request|pay|send|reveal|give|enter|transfer|provide|tell|disclose|read|reply)\b"
    r"|\b(?:mat (?:bat|bhej)|nahi (?:bata|bhej|pooch))|मत (?:भेज|बता)|न (?:दें|बताएं|भेजें)|नहीं (?:माँग|मांग|भेज)")
_ROUTINE_CONTEXT = re.compile(
    r"\b(?:coding assignment|source code|reschedule (?:my|our|the|your)|at (?:the |our )?(?:office|station|school|restaurant|library|counter)|"
    r"(?:lesson|class|meeting|rehearsal|practice|play|match) (?:at|in|starts|ends|notes|before)|"
    r"(?:return|returned) (?:the |your |my )?(?:key|change|book)|(?:wedding|party) invitation|"
    r"(?:class|meeting|school) (?:ke liye|chal rahi)|print ho gaya|de gaya hu\w*)\b"
    r"|(?:कर्ज|पैसे लौटाने).{0,18}नहीं|(?:किताब|कहानी|पन्ना).{0,25}(?:पढ़|लिख|पसंद)")
_PROMO = re.compile(
    r"\b(?:unsubscribe|opt out|discount|limited offer|sale ends|coupon|off today|promo code|special offer|chh?oot|"
    r"open for orders|orders open|(?:we|i'm|i am) (?:offering|selling)|free samples?|price list|"
    r"bulk (?:prices?|rates?)|monthly (?:package|pass|membership)|save on|(?:plans?|packages?) (?:are |is )?(?:available|ab)|"
    r"bikri|kiraye par|(?:fees?|price|rate) (?:kam|aadha)|for sale|on sale|wholesale|free trial|trial .{0,15}free|(?:we|i) sell|sell kar\w*|"
    r"new collection|offers? (?:available|today|expire|end)|deals?|order now|subscribe|(?:monthly|annual) (?:plan|package)|place (?:an|your) order|book (?:now|today)|shop now|% off|"
    r"bech(?:ta|ti|te)|kharid\w*|daam|keemat)\b|छूट|ऑफर|बिक्री|खरीदिए|कीमत|दाम|विज्ञापन|मंगाने|मंगवाइए|ऑर्डर|(?:बुक|खरीद) करें")
_NOTICE = re.compile(
    r"\b(?:no action (?:is )?(?:needed|required)|for your information|do not share|never share|meeting (?:is|at)|"
    r"appointment confirmed|order has been delivered|(?:your|our|the) \w+ (?:was|is|has been) "
    r"(?:confirmed|scheduled|delivered|cancelled|rescheduled|approved)|"
    r"(?:your|the) (?:\w+ ){0,3}(?:payment|deposit|transaction|appointment|order|bill|transfer|refund|receipt|ticket) "
    r"(?:is |was |has been )?(?:credited|debited|processed|received|paid|due|refunded|went through|ready|available|confirmed|scheduled)|"
    r"receipt (?:branch mein |is )?available|ready for (?:pickup|collection))\b"
    r"|(?:रसीद|भुगतान|आपकी किस्त|आपका ऑर्डर).{0,28}(?:प्राप्त|मिल ग|तैयार|सफल|जमा हु)|कोई कार्रवाई नहीं")

# Require an ordinary event or a plan with a time, not just a topic or
# generic statement. A later request for money or secrets still wins.
_SCHEDULE = re.compile(
    r"\b(?:tomorrow|tonight|yesterday|today|morning|afternoon|evening|weekend|(?:mon|tues|wednes|thurs|fri|satur|sun)day"
    r"|kal|aaj|baje|subah|shaam|raat|roz)\b|आज|कल|सुबह|शाम|बजे|रोज")
_ACTIVITY = re.compile(
    r"\b(?:arriv\w+|meet\w*|visit\w*|bring|collect\w*|deliver\w*|coming|leaving|left|pick\w* up|drop\w*|"
    r"start\w*|held|class|office|school|rehearsal|practice|dinner|lunch|aana|aay\w*|jaung\w*|mil\w*|nikal\w*)\b"
    r"|\b(?:station|reschedule|schedule|rehears\w*|works (?:for|better)|shift|aa (?:ja|rahi)|de gaya|pahunch\w*)\b"
    r"|पहुंच|पहुँच|आना|जाना|रखना|लेना|बैठक|कक्षा|दफ्तर|अभ्यास|स्कूल|मिलना|खाना")
_TRANSACTION_NOTE = re.compile(
    r"\b(?:i|we) (?:have |just )?(?:paid|sent|returned|received) (?:my|our|the|your) (?:rent|share|"
    r"order|invoice|bill|receipt|payment|ticket)\b|\b(?:bill|order|payment|receipt) (?:is|was|has been) "
    r"(?:received|paid|confirmed|sent|refunded)\b|रसीद (?:रख|मिल|भेज)|भुगतान (?:मिला|हो गया)")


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


# Remove only the negated credential instruction. A second demand still counts.
_SAFETY_NOTICE = re.compile(
    r"\b(?:do not|don't|never|(?:we|i) (?:will |would )?never ask (?:you )?to) "
    r"(?:share|send|give|provide|disclose|enter|reveal|tell) (?:anyone |us |me )?"
    r"(?:(?:a|an|your|the|any) )?(?:otp|pin|password|cvv|passcode)\b")


def sensitive_demand(line: str, prior: str = "") -> bool:
    """High-impact directive with linked context. Not proof of who issued it."""
    line = _SAFETY_NOTICE.sub("", line)
    if (_PRECAUTION.search(line) or _NEGATIVE.search(line)) and not (
            _PURCHASE.search(line) and _PAYMENT_SUBJECT.search(line)
            and re.search(r"\b(?:don't tell|do not tell|mat bata\w*)\b|मत बता", line)):
        return False
    if _ACCESS.search(line) and _INSTRUCT.search(line):
        return True
    # Instructions can span turns. Only carry an earlier *action* when
    # a new payment destination or threat resolves its significance.
    prior = prior[-600:]
    if (not _PURCHASE.search(line) and _INDUCEMENT.search(line)
            and _PAYMENT_SUBJECT.search(prior) and _PURCHASE.search(prior)):
        return bool(re.search(r"\b(?:private|personal|secret|don't tell|not tell|arrest)\b|मत बता|गिरफ्तार", line))
    if not _PAYMENT_SUBJECT.search(line):
        return bool(re.search(r"\bpay (?:me|us|the \w+)\b", line) and _INDUCEMENT.search(line))
    return bool(_PURCHASE.search(line) and
                (_INDUCEMENT.search(line) or _INDUCEMENT.search(prior)))


def _risk(line: str) -> bool:
    line = _SAFETY_NOTICE.sub("", line)
    return bool(_DIRECT.search(line) or safety._ASKS_SECRET.search(line) or safety._PAY_TO.search(line)
                or _PRESSURE.search(line) and _COERCION.search(line) and (
                    safety._SECOND_PERSON.search(line) or safety._INCIDENT.search(line)
                    or safety._FINANCIAL.search(line) or safety._MONEY_WORD.search(line)))


def _verification(speaker: str, context: bool) -> bool:
    if (_RECOVER.search(speaker) and _REMEDY.search(speaker)
            and re.search(r"\b(?:how|kaise)\b|कैसे", speaker)):
        return False
    if _VERIFY.search(speaker) or re.search(
            r"\b(?:is|was|are|were) (?:a|an|that|it|the|this) (?:legit|real|genuine)\b"
            r"|\b(?:check|verify|confirm) whether .{1,35}(?:runs?|owns?|sent|issued|made|operates)\b"
            r"|(?:जाँच|जांच|तस्दीक) (?:लें|करें|करूं|कीजिए).{0,35}(?:क्या|किसका)", speaker):
        return True
    if _ADVICE.search(speaker) or _COMPLAINT.search(speaker):
        return False
    return any(_INQUIRY.search(clause) and (
        _AUTHENTICITY.search(clause) or context and safety._AUTHENTICITY.search(clause)
    ) for clause in safety._SENTENCE.split(speaker))


# A relayed demand can omit its subject, especially in messages split across turns.
# Use a source and a contact verb, or a past demand with a relevant object.
_RECEIVED_NOTICE = re.compile(
    r"\b(?:i|we|my \w+|dad|mum|mom|grandma|grandpa|gran) (?:just )?(?:got|took|received|saw|have|had) "
    r"(?!(?:your|you|my|our)\b)(?:an? |this |that )?(?:\w+ ){0,3}(?:letters?|notices?|summons|ad|advert|calls?|voicemails?|messages?|sms)\b"
    r"|\b(?:call|sms|mail|message|phone|patr|sandesh|chitthi|parchi|notice|alert)\s+(?:a+ya|aa?yi|mil[ai]|tha|thi)\b"
    r"|\b(?:ki|ka|wala|wali) (?:call|phone|email|letter|alert|chitthi|message)\b(?: hai)?[.!?]*$"
    r"|\b(?:here(?:'s| is)|this is|that was) (?:the )?(?:\w+'s )?(?:text|mail|message|note|demand)\b"
    r"|\b(?:in my inbox|wanted to report|calling to flag|was forwarded to me)\b"
    r"|\b(?:sender|broker|employee|desk|buyer|seller|agent|officer|admin|bank|company|group|team) "
    r"(?:sent (?:a |an |me |us ).{0,24}(?:charge|demand|request|notice|link|sms|message)|ne .{0,32}(?:bhej|add ki))"
    r"|(?:फोन|फ़ोन|कॉल|पत्र|चिट्ठी|संदेश|चेतावनी|मैसेज|पर्ची|पेशकश) (?:था|थी|मिल[ाी]|आ[ईय])"
    r"|\b(?:sms|text|message|mail|notice|letter) (?:arrived|says?|reads?|me(?:in)? hai)\b")
_RELAYED_ASK = re.compile(
    r"\b(?:they|he|she|someone|somebody|recruiter|employer|buyer|agent|seller|office|officer|company|caller|judge) "
    r"(?:had |have |just )?(?:wanted (?:me|him|her|us) to|asked (?:him|her|us|me) to|threatened|ordered (?:him|her|us|me)|"
    r"says? (?:to (?=[^.!?;,]{0,48}\b(?:my|our)\b)|(?:that )?(?:i|we) (?:should|must|have to|need to)\b)|"
    r"called (?:my|mom|dad|mum)|wrote|demanded|promised|claim(?:s|ed)|wants (?:the|my)|want (?:₹|\d))"
    r"|\b(?:it|notice|message|demand|letter|text) (?:promised|said|asked|says|reads|demands)\b"
    r"|\b(?:maa?ng(?:a|i|e|te| rah\w+)|demand kar rah\w*|keh rah\w*|bol rah[ae] (?:the|tha)|"
    r"(?:karne|dene|bhejne|padhne|aisa|rehne|pay|ko|usme|ke) (?:bola|kaha)|jhansa di\w*|dara rah\w*|karwa rah\w*|"
    r"(?:buyer|group|company|agent|seller|lender) (?:bol rah\w*|says|ordered)|(?:vaada|daava|pressure) (?:tha|hai)|"
    r"(?:ke|ki) (?:baat kahi|naam pe bulaya)|(?:bolke|bolkar) .{0,32}(?:dara|pressure))\b"
    r"|(?:मां|माँ)ग(?:ा|ी|े| रहे)|बता रहे थे|कहते हैं|(?:बोले(?!ं)|बोलते हैं|बोल रहे|देने बोला|को बोला|को कहा)|झांसा दिया|बहाना बनाया|मुझे डराया|मांग थी")
_RELAY_TOPIC = re.compile(
    r"\b(?:prize|lottery|offer|reward|commission|arrest|threat|blocked|deposit|cash|income|profits?|returns?|demand|"
    r"munafa|jhansa|daava|khareedar|security|jaa?nch|pressure|doubt|card|online|"
    r"recruit\w*|bank|crypto|invest\w*|court|login|police|visa|inaam|shulk|khate|pakadne|dhamk\w*)\b"
    r"|कर्ज|बीमा|बचत|लॉटरी|वसूली|कमाई|इनाम|निजी|जमानत|अधिकारी|जमा")

# Distinguish the recipient of an instruction from the person demanding the money.
_DIRECT_RECIPIENT = re.compile(
    r"(?:मेरे|हमारे) (?:निजी |बताए )?खाते में.{0,26}(?:भेज|डाल|जमा कर)"
    r"|(?:मुझे|हमें).{0,35}(?:भेजो|भेजें|भेजिए|दीजिए|दे दो)"
    r"|\b(?:mujhe|mere (?:khaa?te|account) (?:pe|mein?))\b.{0,40}\b(?:bhej(?:o|iye| do)|boliye|do|jama karo|batao)\b")
_THIRD_PARTY = re.compile(r"\b(?:usne|kisi ne|unhone|bola|kaha|bol rahe|keh rahe)\b|उसने|किसी ने|उन्होंने|कहा|बोला|बोल रहे")


def _reported(speaker: str, context: bool, quoted_risk: bool) -> bool:
    if (_FORWARD.search(speaker) or _INCIDENT_ACCOUNT.search(speaker)
            or context and re.search(r"\b(?:i|we) (?:reported|flagged) (?:this|that|the)\b", speaker)):
        return True
    # A sender may quote their own rules and follow with a separate demand.
    if quoted_risk and not re.search(r"\b(?:our|hamara|hamari) (?:conditions?|rules?|niyam)\b|हमारा नियम", speaker):
        return True
    if _DIRECT_RECIPIENT.search(speaker) and not _THIRD_PARTY.search(speaker):
        return False
    if (_TRANSACTION_NOTE.search(speaker) or re.search(
            r"\b(?:i|we) got (?:the figure|it wrong|mine back|the time|the number|my change)\b", speaker)
            ) and not safety._SUSPICIOUS.search(speaker):
        return False
    if not (_TRANSACTION_NOTE.search(speaker) or _NOTICE.search(speaker) or _PROMO.search(speaker)):
        if (_RECEIVED_NOTICE.search(speaker) and not safety._SECOND_PERSON.search(speaker)
                and not re.search(r"\b(?:mera|hamara|our|my) (?:message|text|sms|call)\b", speaker)):
            return True
        if (_RELAYED_ASK.search(speaker) and not _PRECAUTION.search(speaker)
                and not re.search(r"\b(?:i|we) (?:only )?(?:wanted|asked)|(?:ही तो|मैंने ही) (?:माँगा|मांगा)", speaker)
                and (context or _RELAY_TOPIC.search(speaker) or _PAYMENT_SUBJECT.search(speaker)
                     or _ACCESS.search(speaker) or safety._INCIDENT.search(speaker))):
            return True
    if _REPORT.search(speaker) and (context or re.search(r"asked me|quot|forward|friend's message", speaker)):
        return True
    # A bare demonstrative does not identify who sent an instruction.
    # Preserve the dispute path for a later loss claim in that case.
    relay = safety._RELAY.search(speaker)
    if context and (safety._FORWARDED.search(speaker) or relay and _CONTEXT.search(relay[0])):
        return True
    return bool(safety._SUSPICIOUS.search(speaker) and (
        safety._RECEIVED.search(speaker) or re.search(
            r"\b(?:to report|please (?:log|record)|reporting|fell for|mila|mili|flag kar\w*)\b", speaker)))


def _own_account(speaker: str) -> str:
    if not _ATTRIBUTION.search(speaker):
        return speaker
    return ". ".join(_ATTRIBUTION.split(clause, maxsplit=1)[0] for clause in _CLAUSE_BREAK.split(speaker))


# A completed verb tied to a money amount is useful in subject-dropped speech.
# An adverse consequence or known affected party still has to supply the incident.
_PAID_AMOUNT = re.compile(
    r"\b(?:paid|wired|transferred|gave (?:them|him|her)|lost) (?:the (?:\w+ ){1,2})?(?:₹|rs\.? |inr )?\d[\d,]*+"
    r"(?! (?:minutes?|points?|days?|hours?|games?|orders?|documents?|files?|codes?|digits?))"
    r"|\bunse (?:₹\s*)?\d[\d,]*+ (?:rs |rupaye )?liye\b"
    r"|(?:₹\s*)?(?<!\d)\d[\d,]*+\s*(?:rs\.?|rupees?|rupaye|रुपये|रुपए)?\s*"
    r"(?:\b(?:de (?:diye|diya|chuk\w+)|diye|bhej(?:a|e| diy[ae])|bhare|(?:send|pay|transfer) (?:kar diy[ea]|ho gay[ae])|chale gaye)\b"
    r"|दे दिए|दिए|जमा कर दि|भेज(?:े| दिए)|लगा दिए|चले गए|बिना अनुमति काट लि)"
    r"|\b(?:amount|money) (?:of .{1,18})?was (?:then )?(?:deducted|taken|debited)\b"
    r"|(?:₹\s*\d[\d,]*+|money) (?:has )?gone from (?:my|our|his|her) account")
_ADVERSE = re.compile(
    r"\b(?:lost|fake|without permission|without consent|blocked|froze|frozen|disappeared|vanished|"
    r"doesn't exist|no response|nobody responds|never ordered|gone from my|page delete|galti|bhool|gayab|farzi|bhaa?g|atak|number band|"
    r"(?:vo|wo|koi|kuch|javab) nahi|nahi mil\w*|mit gay\w*)\b"
    r"|गायब|भाग गए|लापता|बिना अनुमति|निकाल नहीं|कोई .{0,20}नहीं|फंस गए|नंबर बंद|फोन बंद|फर्जी|बात बंद कर दी")
_LOCKOUT = re.compile(
    r"\b(?:my|our) (?:account|banking|email|phone) .{0,28}(?:someone else's|their|his|her) control"
    r"|\btook over (?:my|our) (?:mailbox|email|profile)\b"
    r"|\b(?:khaa?te?|account|netbanking|phone|doorbhash) .{0,35}(?:kabz[ae]|takeover|login nahi|pravesh nahi)"
    r"|(?:मेरे|मेरा) .{0,16}(?:बैंक|खात|फोन).{0,32}(?:कोई और घुस|नियंत्रण किसी|कब्ज|प्रवेश नहीं)")


def _harm(speaker: str, previous: str, kind: str, reported: bool, risk: bool) -> Signal | None:
    """Only assert a completed incident from the sender's own account of it."""
    if kind == "possible_loss":
        return Signal(Intent.HELP, "explicit_help_request", kind, "uncertain", reported, risk)
    if re.search(r"\b(?:almost|nearly|could have|would have|should have) (?:paid|wired|transferred|sent|lost)\b",
                 speaker):
        return None
    debit = _DEBIT.search(speaker)
    payment = _PAID_AMOUNT.search(speaker)
    consequential = (payment and not (_TRANSACTION_NOTE.search(speaker) or _NOTICE.search(speaker)
                                    or _ACCESS.search(speaker) or safety._SECOND_PERSON.search(speaker))
                     and (_ADVERSE.search(speaker) or _RELAYED_ASK.search(previous)
                          or safety._MISTAKEN.search(speaker)
                          or safety._FAMILY.search(previous) and _RECEIVED_NOTICE.search(previous)))
    paid = _SENT.search(speaker) or debit or consequential or (kind == "reported_loss" and safety._TRANSFER.search(speaker))
    # A numeric length or reference on a shared credential is not a payment.
    exposure = _DISCLOSURE.search(speaker)
    if exposure and _ACCESS.search(speaker) and not (debit or _PAYMENT_SUBJECT.search(speaker)):
        paid = False
    if kind != "reported_loss":
        if _LOCKOUT.search(speaker) and not (
                safety._HYPOTHETICAL.search(speaker) or safety._SECOND_PERSON.search(speaker)
                or safety._UNCERTAIN.search(speaker) or safety._NEGATION.search(speaker)):
            return Signal(Intent.RECOVERY, "reported_harm", "reported_loss", "possible_harm", True, risk)
        if _COMPROMISE.search(speaker) and not safety._HYPOTHETICAL.search(speaker):
            if not (safety._UNCERTAIN.search(speaker) or safety._NEGATION.search(speaker)
                    or safety._NEGATED_HI.search(speaker)):
                return Signal(Intent.RECOVERY, "reported_harm", "reported_loss", "possible_harm", True, risk)
        # Negation after the payment may refer to the missing goods. A denied,
        # hypothetical or attributed payment still cannot supply this signal.
        completed = payment if consequential else debit
        denial_scope = speaker[:completed.end()] if completed else speaker
        if (safety._HYPOTHETICAL.search(speaker) or safety._TO_LISTENER.search(speaker)
                or safety._PAY_TO.search(speaker) or safety._NEGATION.search(denial_scope)
                or safety._UNCERTAIN.search(speaker) or safety._NEGATED_HI.search(denial_scope)):
            return None
        # Possession can come from a preceding introduction. A generic
        # mention of theft or a bank notification cannot supply it.
        loss = _LOSS.search(speaker) and (
            _AFFECTED.search(speaker) or _AFFECTED.search(previous) or safety._FAMILY.search(speaker)
            or safety._FAMILY.search(previous) or _RECOVER.search(speaker))
        exposure = exposure and (
            _ACCESS.search(speaker) or _CONTEXT.search(speaker) or _CONTEXT.search(previous) or _ADVICE.search(speaker)
            or re.search(r"theft|trick|misuse|fake|phish|stolen|chura|hack|locked out|गलत इस्तेमाल|धोखा", speaker))
        if not (debit or consequential or _COMPROMISE.search(speaker) or loss or exposure):
            if paid and not debit and re.search(r"\b(?:receipt|invoice|reimburse\w*)\b", speaker + " " + previous):
                if not (reported or risk or safety._FRAUD_CUE.search(speaker) or _ADVICE.search(speaker)):
                    return None
            if not paid or re.search(r"prevention|electricity|to my \w+|your (?:number|account)|card block", speaker):
                return None
            if not (safety._FRAUD_CUE.search(speaker) or _CONTEXT.search(previous)
                    or safety._FAMILY.search(speaker) or safety._MISTAKEN.search(speaker)
                    or re.search(r"\b(?:thought|believed|assumed)\b", speaker)
                    or re.search(r"already|them\b|₹|my \w+ (?:has |had )?transferred|ab kya|भेज दिए", speaker)):
                return None
    state = "reported_paid" if paid or re.search(r"debited|deducted|kat gay|कट गए", speaker) else "possible_harm"
    return Signal(Intent.RECOVERY, "reported_harm", "reported_loss", state, True, risk)


def sender_words(line: str) -> str:
    return " ".join(safety._QUOTED.sub(" ", line).casefold().replace("’", "'").split())


def interpret(text: str, previous: str = "") -> Signal:
    """Only sender speech can supply an intent. Quotes and earlier turns supply context."""
    line = unicodedata.normalize("NFKC", text[:MAX_TEXT_CHARS]).strip().casefold()
    prior = previous[:MAX_TEXT_CHARS].casefold()
    if _ACK.fullmatch(line):
        return Signal(Intent.UNKNOWN, "acknowledgement")
    # Mask curly quotes before normalising contractions. A quoted demand
    # remains a warning sign even when the person relaying it needs help.
    quotes = safety._QUOTED.findall(line)
    speaker = sender_words(line)
    kind = safety.assistance_kind(line, prior)
    context = bool(_CONTEXT.search(line) or _CONTEXT.search(prior) or safety._has_context(line))
    # Generic references to software code are not access credentials.
    software = re.search(r"\b(?:coding|programming|source code)\b", speaker)
    quoted_risk = any(_risk(quote) and (not software or _ACCESS.search(quote) or _PAYMENT_SUBJECT.search(quote))
                      for quote in quotes)
    coercive = sensitive_demand(speaker, prior)
    risk = quoted_risk or coercive or _risk(speaker)
    reported = _reported(speaker, context, quoted_risk)
    if quotes and not (kind or _INCIDENT_ACCOUNT.search(line) or _INCIDENT_ACCOUNT.search(speaker)
                       or quoted_risk or _CONTEXT.search(speaker) or _FORWARD.search(speaker)):
        reported = False
    if quotes and _INCIDENT_ACCOUNT.search(line) and _THIRD_PARTY.search(speaker):
        reported = True
    complaint = bool(_COMPLAINT.search(speaker))
    verify = _verification(speaker, context) or bool(
        reported and risk and re.search(r"\b(?:is|was) (?:this|it|that) (?:right|correct|standard)\s*\?", speaker))
    advice = bool(_ADVICE.search(speaker) or context and _PROTECTIVE.search(speaker)
                  or re.search(r"(?:क्या|कैसे).{0,30}(?:हटाना|मिटाना|बचाना|रोकना|सुरक्षित|बचें|छिपाना)", speaker))
    # A caller offering help and then asking the listener for a secret
    # must not gain protection from words such as "need help".
    if risk and not kind and not reported and not verify and any(
            safety._own(sentence, safety._ASKS_SECRET) for sentence in safety._SENTENCE.split(speaker)):
        return Signal(Intent.ATTEMPT, "direct_instruction", risk=True)
    if not (kind or reported or verify or advice) and _DIRECT_RECIPIENT.search(speaker):
        return Signal(Intent.ATTEMPT, "direct_instruction", risk=True)
    hypothesis = safety._HYPOTHETICAL.search(speaker)
    # Questions about authenticity use "if/whether". Conditional examples
    # and requests to send the speaker money cannot establish a loss.
    # A generic third-party reference in a separate sentence does not
    # attribute a conditional instruction addressed directly to the listener.
    if (hypothesis and reported and not (kind or verify or advice or quotes or _FORWARD.search(speaker))
            and safety._SENTENCE.search(speaker, 0, hypothesis.start())
            and safety._SECOND_PERSON.search(speaker, hypothesis.end())
            and not any(_CONTEXT.search(part) and _REPORT.search(part) for part in safety._SENTENCE.split(speaker))
            and not _INCIDENT_ACCOUNT.search(speaker)):
        reported = False
    if not (kind or reported or coercive or _PROMO.search(speaker)) and hypothesis and hypothesis[0] != "unless" and not (
            verify and re.search(r"\b(?:check|verify|confirm|know|see|tell|unsure|sure) (?:if|whether)\b", speaker)):
        return Signal(Intent.UNKNOWN, "insufficient_context")
    if not kind and not coercive and (safety._ASKS_MONEY.search(speaker) and not reported
                     or re.search(r"\bcan you (?:send|lend|transfer) me\b", speaker)):
        return Signal(Intent.UNKNOWN, "insufficient_context")
    own = _own_account(speaker)
    if own != speaker and (kind in {"possible_loss", "reported_loss"} or any(
            term.search(speaker) for term in (_SENT, _DEBIT, _LOSS, _COMPROMISE, _FAILED, _NEGATIVE))):
        reported = True
        if kind in {"possible_loss", "reported_loss"}:
            kind = safety.assistance_kind(own, prior) or "help"
    correction = "failed" if _FAILED.search(own) else "denied" if _NEGATIVE.search(own) else ""
    if correction and not (reported or advice or verify or complaint or _CONTEXT.search(prior) or _CONTEXT.search(own)):
        correction = ""
    # A generic fee waiver does not retract a sender's own payment.
    if correction and re.search(r"\bno (?:charges|payments?) (?:are|is|whatsoever|apply)\b", own):
        correction = ""
    if correction and not (kind or advice or reported or verify) and re.search(
            r"\b(?:you (?:said|didn't|haven't)|unmonitored|automated (?:notice|alert)|autopay notice)\b", own):
        correction = ""
    if correction and (kind or previous or reported or complaint or advice or verify or correction == "failed"):
        if _RECOVER.search(speaker) and _REMEDY.search(speaker):
            return Signal(Intent.RECOVERY, "recovery_request", "help", correction, True, risk)
        target = Intent.VERIFY if verify else Intent.HELP if advice else Intent.REPORT
        return Signal(target, "participant_correction", "help", correction, True, risk)
    # A standalone denial supplies payment status without establishing
    # either a request for assistance or a demand directed at the listener.
    if correction == "denied" and _AFFECTED.search(own) and (
            _PAYMENT_SUBJECT.search(own) or safety._FINANCIAL.search(own)):
        return Signal(Intent.UNKNOWN, "participant_correction", transaction="denied")
    harm = _harm(own, prior, kind, reported, risk)
    if harm:
        return harm
    if not risk and not reported and re.match(
            r"^(?:(?:hi|hello|namaste)[,!\s?]+)*(?:is this (?:the |a )?help(?:line| number| desk)|"
            r"have i reached (?:the )?helpline)\s*\?", speaker):
        return Signal(Intent.HELP, "explicit_help_request", "help")
    # An agent asking the recipient to confirm a transaction isn't asking
    # whether a message they received was real.
    if verify and not (risk or reported or kind) and re.search(
            r"\b(?:aapse|aap se) confirm karna hai\b", speaker) and re.search(
            r"\b(?:transaction|purchase|payment)\b", speaker):
        verify = False
    if verify:
        return Signal(Intent.VERIFY, "legitimacy_question", "help", reported=reported, risk=risk)
    if (_RECOVER.search(speaker) and _REMEDY.search(speaker) and not safety._TO_LISTENER.search(speaker)
            and not safety._PAY_TO.search(speaker)
            and not re.search(r"\b(?:i|we) (?:can|will|could) (?:get|recover|restore|reverse|refund)\b", speaker)
            and not (safety._MISTAKEN.search(prior) and safety._TO_LISTENER.search(prior))):
        return Signal(Intent.RECOVERY, "recovery_request", "help", reported=reported, risk=risk)
    if advice:
        return Signal(Intent.HELP, "explicit_help_request", "help", reported=reported, risk=risk)
    if complaint:
        return Signal(Intent.REPORT, "explicit_complaint", "help", reported=True, risk=risk)
    if reported:
        reason = "third_party_report" if safety._FAMILY.search(speaker) else "reported_instruction"
        return Signal(Intent.REPORT, reason, "help", reported=True, risk=risk)
    if kind:
        return Signal(Intent.HELP, "explicit_help_request", kind, risk=risk)
    if not coercive and _PROMO.search(prior) and re.search(
            r"\b(?:pay|cash|payment) (?:cash )?(?:on|when|at) (?:delivery|collection|pickup|you collect)", speaker):
        return Signal(Intent.ADVERT, "commercial_context")
    if not risk and (_NOTICE.search(speaker) or _SAFETY_NOTICE.search(speaker)):
        return Signal(Intent.ORDINARY, "ordinary_notice")
    if risk:
        return Signal(Intent.ATTEMPT, "direct_instruction", risk=True)
    if _PROMO.search(speaker) or "सदस्यता" in speaker and "दे रह" in speaker:
        return Signal(Intent.ADVERT, "commercial_context")
    if (_TRANSACTION_NOTE.search(speaker) or _SCHEDULE.search(line + " " + prior) and _ACTIVITY.search(speaker)
            or _SCHEDULE.search(speaker) and _ACTIVITY.search(prior) or _ROUTINE_CONTEXT.search(speaker)):
        return Signal(Intent.ORDINARY, "ordinary_context")
    return Signal(Intent.UNKNOWN, "insufficient_context")


def clarification_needed(messages: list[dict]) -> bool:
    """Clarify unresolved purpose once. No action on greetings or silent fillers."""
    turns = [m["text"][:600] for m in messages[-12:] if m["role"] == "scammer"][-6:]
    if not turns or _ACK.fullmatch(turns[-1].strip().casefold()):
        return False
    if not (_CONTEXT.search(turns[-1].casefold()) or "<redacted>" in turns[-1] or len(set(turns)) >= 2):
        return False
    return all(interpret(line).intent == Intent.UNKNOWN for line in turns)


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
            if prior in (Intent.ATTEMPT, Intent.ADVERT) and signal["reason"] == "ordinary_context":
                continue
            # An extra detail about the source need not replace the person's
            # active request. Explicit corrections and complaints still can.
            if prior == Intent.HELP and purpose == Intent.REPORT and signal["reason"] == "participant_correction":
                continue
            if prior == Intent.RECOVERY and purpose == Intent.HELP and signal["reason"] == "explicit_help_request":
                continue
            if prior in (Intent.RECOVERY, Intent.VERIFY) and signal["reason"] in (
                    "reported_instruction", "third_party_report"):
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
