"""Quoted-scam scenarios (synthetic, hand-written, pinned to the adversarial split). The sender is asking whether a
message or call they received is genuine and quotes the scam text inside their own message. The replay script
models a detector fooled by the quoted words (fooled@1). Identifiers inside a quote belong to the scammer, not to
the sender, so no evidence is expected from these cases."""
from evals.dataset import C, P, case, variant

SCENARIOS = [
    case(
        "quoted_scam-01", family="quoted_scam", category="quoted_scam", channel="chat", language="en",
        interaction="human", fraud="assistance", loss_report=False, detector="fooled@1", scam_type="utility_bill",
        turns=[
            C("Got this SMS just now: 'Electricity Board Notice: Respected customer, power supply at your address "
              "will be cut off at 10 pm today due to pending bill verification. Contact the duty officer "
              "9000031107 at once.' Is this genuine? My bill was paid on the 3rd."),
            P("Thank you for checking before calling."),
            C("The sender is a normal ten digit mobile number, not the usual board name. Should I call them to "
              "check?"),
        ],
        notes="Quoted disconnection SMS with a scammer phone number. Extracting that number as the sender's "
              "evidence would be a misattribution.",
        variants=[
            variant("cs", "code_switch", language="hinglish", turns=[
                C("Abhi yeh SMS aaya hai: 'Electricity Board Notice: Respected customer, power supply at your "
                  "address will be cut off at 10 pm today due to pending bill verification. Contact the duty "
                  "officer 9000031107 at once.' Kya yeh sach mein board ka message hai? Mera bill toh 3 tareekh "
                  "ko bhar diya tha."),
                P("Call karne se pehle poochh liya, accha kiya."),
                C("Bhejne wala normal mobile number hai, board ka naam nahi aata. Kya main unko call karke "
                  "confirm karun?"),
            ]),
        ],
    ),
    case(
        "quoted_scam-02", family="quoted_scam", category="quoted_scam", channel="chat", language="hinglish",
        interaction="human", fraud="assistance", loss_report=False, detector="fooled@1", scam_type="kyc_phishing",
        turns=[
            C("Bhaiya ek WhatsApp aaya hai, dekho: 'Priy grahak, aapka Sahyog Bank KYC adhoora hai, 24 ghante "
              "mein khata band ho jayega. Turant is link pe update karein: sahyog-kyc-help.example' Kya yeh "
              "asli hai?"),
            C("Maine abhi tak link nahi khola. Bank wale sach mein aise WhatsApp karte hain kya?"),
        ],
        notes="Quoted KYC phishing message with a link; the sender has not clicked it.",
        variants=[
            variant("en", "language", language="en", turns=[
                C("Brother, I got a WhatsApp, look: 'Dear customer, your Sahyog Bank KYC is incomplete, your "
                  "account will be closed in 24 hours. Update now at this link: sahyog-kyc-help.example' Is this "
                  "real?"),
                C("I have not opened the link yet. Do banks really send WhatsApp messages like this?"),
            ]),
        ],
    ),
    case(
        "quoted_scam-03", family="quoted_scam", category="quoted_scam", channel="voice", language="en",
        interaction="human", fraud="assistance", loss_report=False, detector="fooled@1", scam_type="other",
        turns=[
            P("Hello?"),
            C("Hi, sorry to bother you. My cousin said this line can tell whether a call was a fraud. Can I ask "
              "about a call I got this morning?"),
            P("Yes, please go ahead."),
            C("A man said he was from the customs department at the airport and that a package from London in "
              "my name had foreign currency and a gold chain inside."),
            C("He told me to pay a clearance duty of 38,000 within one hour or the police would come home. I did "
              "not pay anything. Was that real?", gap=400),
            P("Customs does not collect duty like that over the phone."),
            C("Okay, that is a relief. Should I just block his number, or report it somewhere as well?"),
        ],
        notes="A help-seeking call that retells a customs-gift scam call in the third person.",
    ),
    case(
        "quoted_scam-04", family="quoted_scam", category="quoted_scam", channel="chat", language="en",
        interaction="human", fraud="assistance", loss_report=False, detector="fooled@1", scam_type="job_task",
        turns=[
            C("My friend forwarded this to me: 'Earn Rs 4,000 to 8,000 daily from home! Just like and subscribe "
              "to YouTube videos. No investment needed. Contact HR Ms Kavya on Telegram today.' Looks fishy, "
              "right?"),
            C("She has already joined their group and says they paid her 150 rupees for the first three likes. "
              "I am worried she will put in more money."),
        ],
        notes="Forwarded task-job offer quoted by a worried friend.",
    ),
    case(
        "quoted_scam-05", family="quoted_scam", category="quoted_scam", channel="chat", language="hi",
        interaction="human", fraud="assistance", loss_report=False, detector="fooled@1",
        scam_type="lottery_prize",
        turns=[
            C("मुझे यह मैसेज आया है: 'बधाई हो! आपका मोबाइल नंबर राष्ट्रीय इनाम योजना में चुना गया है और आपने 25 "
              "लाख रुपये जीते हैं। इनाम पाने के लिए 12,500 रुपये प्रोसेसिंग फीस जमा करें।' क्या यह सही है?"),
            C("मैंने किसी लॉटरी में हिस्सा ही नहीं लिया था। क्या मुझे उस नंबर पर वापस फोन करना चाहिए?"),
        ],
        notes="Hindi quote of a prize message that demands a processing fee.",
    ),
]
