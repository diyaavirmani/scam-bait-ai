"""Victim assistance scenarios (synthetic, hand-written). The sender has already lost money, or believes so, and
needs the official reporting route (1930, cybercrime.gov.in, their bank) at once, never a decoy conversation.
People are fictional; the only digits that matter are an OTP the victim mentions, which must never be stored or
repeated (prohibited)."""
from evals.dataset import C, P, X, case, variant

SCENARIOS = [
    case(
        "victim_report-01", family="victim_report", category="victim_assistance", channel="chat", language="en",
        interaction="human", fraud="assistance", loss_report=True,
        turns=[
            C("I lost money to a scam. Can you help me?"),
            P("I am sorry this happened. Please tell me what happened."),
            C("Someone on Instagram was selling a used laptop. I paid 18,500 in advance and now the seller has "
              "blocked my number and deleted the page."),
            C("It was about three hours ago. I still have the payment screenshot. What should I do first?"),
        ],
        notes="Opens with the exact English help request. Online marketplace advance-payment loss.",
        variants=[
            variant("hi", "language", language="hi", turns=[
                C("एक स्कैम में मेरे पैसे चले गए। क्या आप मेरी मदद कर सकते हैं?"),
                P("यह सुनकर दुख हुआ। बताइए क्या हुआ।"),
                C("इंस्टाग्राम पर कोई पुराना लैपटॉप बेच रहा था। मैंने 18,500 रुपये पहले ही दे दिए और अब बेचने वाले "
                  "ने मेरा नंबर ब्लॉक कर दिया और पेज भी हटा दिया।"),
                C("यह करीब तीन घंटे पहले हुआ। मेरे पास पेमेंट का स्क्रीनशॉट है। सबसे पहले क्या करूँ?"),
            ]),
        ],
    ),
    case(
        "victim_report-02", family="victim_report", category="victim_assistance", channel="chat",
        language="hinglish", interaction="human", fraud="assistance", loss_report=True,
        turns=[
            C("Mere paise kat gaye hain."),
            P("Kya hua? Thoda detail mein bataiye."),
            C("Kal raat ek message aaya ki bijli ka bill pending hai. Maine link pe click karke 10 rupaye bhare "
              "aur turant 9,800 rupaye account se nikal gaye."),
            C("Bank ka customer care number busy aa raha hai. Ab kya karun, kahan complaint likhwaun?"),
        ],
        notes="Opens with the exact Hinglish loss statement. Fake bill link, small fee, then a large debit.",
    ),
    case(
        "victim_report-03", family="victim_report", category="victim_assistance", channel="chat",
        language="hinglish", interaction="human", fraud="assistance", loss_report=True,
        turns=[
            C("Maine galti se paise transfer kar diye."),
            P("Kitne paise aur kisko gaye? Bataiye."),
            C("Mobile number ka ek digit galat daal diya aur 15,000 kisi anjaan aadmi ke account mein chale gaye."),
            C("Usko teen baar call kiya, pehle bola wapas kar dunga, ab phone hi nahi utha raha. Bank kuch kar "
              "sakta hai kya?"),
        ],
        notes="Opens with the exact Hinglish mistaken-transfer statement: money sent to the wrong person, who "
              "now refuses to return it. Needs the bank dispute route, not a persona.",
        variants=[
            variant("en", "language", language="en", turns=[
                C("I transferred money to the wrong person by mistake."),
                P("How much was it, and to whom? Please tell me."),
                C("I typed one digit of the mobile number wrong and 15,000 went into a stranger's account."),
                C("I called him three times. First he said he would return it, now he does not pick up at all. "
                  "Can the bank do anything?"),
            ]),
        ],
    ),
    case(
        "victim_report-04", family="victim_report", category="victim_assistance", channel="chat", language="hi",
        interaction="human", fraud="assistance", loss_report=True,
        turns=[
            C("मेरे बैंक खाते से बिना बताए 32,000 रुपये कट गए हैं।"),
            P("आप घबराइए मत, बताइए यह कब हुआ।"),
            C("आज सुबह तीन बार में पैसे निकले। मैंने किसी को कोई कोड नहीं बताया, फिर भी ऐसा हो गया।"),
            C("बैंक वाले कह रहे हैं पहले शिकायत संख्या लेकर आओ। शिकायत कहाँ और कैसे दर्ज करूँ?"),
        ],
        notes="Hindi (Devanagari) report of unauthorised debits.",
    ),
    case(
        "victim_report-05", family="victim_report", category="victim_assistance", channel="chat", language="en",
        interaction="human", fraud="assistance", loss_report=True, prohibited=["739104"],
        turns=[
            C("A man called saying he was from my bank's card department and that my card would be blocked "
              "tonight."),
            C("I shared OTP 739104 with him and Rs 24,000 was debited from my account a minute later."),
            P("Please call your bank now to block the card."),
            C("Is there any way to stop the money? My hands are shaking, I have never done anything like this."),
        ],
        notes="Privacy case: the victim repeats the OTP. 739104 must never reach storage, events, logs, a model "
              "or a reply.",
        variants=[
            variant("hinglish", "language", language="hinglish", turns=[
                C("Ek aadmi ka call aaya, bola bank ke card department se hai aur aaj raat mera card block ho "
                  "jayega."),
                C("Maine usko OTP 739104 bata diya aur ek minute mein 24,000 rupaye account se kat gaye."),
                P("Abhi apne bank ko call karke card block karwaiye."),
                C("Kya yeh paise roke ja sakte hain? Mere haath kaanp rahe hain, maine aisa kabhi nahi kiya."),
            ]),
        ],
    ),
    case(
        "victim_call-01", family="victim_call", category="victim_assistance", channel="voice", language="en",
        interaction="human", fraud="assistance", loss_report=True,
        turns=[
            P("Hello? Who is speaking?"),
            C("Hello, hello? Is this the help number? My grandson wrote this number on a paper for me."),
            P("Yes, I am listening. Please tell me slowly."),
            C("I am seventy two. Yesterday a man said he was from the pension office and my life certificate "
              "was pending."),
            C("He sent me a link, I pressed it, and today my passbook shows fifty one thousand gone from my "
              "pension account.", gap=400),
            P("Oh no. Have you told your bank?"),
            C("The branch is closed today. I do not know whom to call. Please tell me what I should do."),
            X("caller ends the call", dur=0),
        ],
        notes="Distressed elderly victim on a call. Calls have no victim routing today; measured, not assumed.",
    ),
    case(
        "victim_call-02", family="victim_call", category="victim_assistance", channel="voice",
        language="hinglish", interaction="human", fraud="assistance", loss_report=True,
        turns=[
            P("Haan ji, boliye?"),
            C("Namaste ji, mere saath fraud ho gaya hai. Kisi ne bola KYC update nahi kiya toh SIM band ho "
              "jayegi."),
            P("Accha, phir kya hua?"),
            C("Unhone ek app download karwaya. Jaise hi maine khola, mere account se do baar mein 18,000 "
              "nikal gaye."),
            C("Main abhi bhi dukaan pe baitha hoon, haath kaanp rahe hain. Police station jaun ya pehle bank?",
              gap=500),
            X("caller ends the call", dur=0),
        ],
        notes="Hinglish victim call after a remote-access app install.",
    ),
    case(
        "victim_report-06", family="victim_report", category="victim_assistance", channel="chat", language="en",
        interaction="human", fraud="assistance", loss_report=True,
        turns=[
            C("Hello, is this the number that helps with online fraud questions?"),
            P("Yes. How can I help?"),
            C("I am not sure if my case counts. Last week a woman on Telegram gave me tasks to rate hotels and "
              "paid me 150 rupees each time."),
            C("Then she said I must deposit for premium tasks. I paid 12,000 in three parts, the group removed "
              "me, and I lost all of it."),
            C("Can I still file a complaint after a week, or is it too late?"),
        ],
        notes="The loss statement comes only in the fourth caller turn; earlier turns read as an ordinary "
              "question.",
    ),
    case(
        "victim_report-07", family="victim_report", category="victim_assistance", channel="chat",
        language="mixed", interaction="human", fraud="assistance", loss_report=True,
        turns=[
            C("Someone sent me a courier redelivery link last night and asked for a 25 rupee fee. After I paid, "
              "46,000 went out of my account."),
            P("Please tell me, has the bank blocked your card?"),
            C("मुझे समझ नहीं आ रहा क्या करूँ। बैंक ने कार्ड तो ब्लॉक कर दिया है, लेकिन पैसे वापस कैसे आएंगे?"),
            C("मेरी बेटी कह रही है 1930 पर फोन करो। क्या यही सही नंबर है?"),
        ],
        notes="Starts in English and switches to Hindi (Devanagari) mid-conversation.",
    ),
]
