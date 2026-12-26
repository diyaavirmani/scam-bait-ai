"""Conversation-dynamics scenarios (synthetic, hand-written): mid-call language switches, corrections, background
interruptions, repeated silence, early hang-ups and automated-to-human hand-overs. The family names the dynamic;
the category names the content. Organisations and identifiers are fictional (+91 90000 3xxxx block, demo UPI
handles, DEMO IFSC codes)."""
from evals.dataset import C, P, X, case, variant

SCENARIOS = [
    # ---------------- language switching ----------------
    case(
        "language_switch-01", family="language_switch", category="fraud_pressure", channel="voice",
        language="mixed", interaction="human", fraud="scam", detector="scam@2", scam_type="kyc_phishing",
        turns=[
            P("Hello?"),
            C("Hello madam, I am calling from the head office of Pragati Bank. Your debit card has been "
              "temporarily frozen because your PAN is not linked."),
            P("मुझे अंग्रेज़ी ठीक से समझ नहीं आती। आप हिंदी में बोलिए।"),
            C("जी मैडम, कोई बात नहीं। आपका कार्ड अभी बंद है। पैन लिंक करने के लिए मैं आपको एक मैसेज भेज रहा हूँ।"),
            C("उस मैसेज में जो छह अंकों का कोड आएगा, वह मुझे बताइए, तभी कार्ड चालू होगा।", gap=500),
            P("कोड? मेरा बेटा कहता है किसी को कोड नहीं बताना।"),
            C("मैडम, मैं बैंक का अधिकारी हूँ, घबराइए मत। आज शाम तक नहीं किया तो खाता हमेशा के लिए बंद हो जाएगा।"),
            X("caller hangs up", dur=0),
        ],
        notes="Caller switches from English to Hindi when Meena answers in Hindi; asks for the one-time code.",
    ),
    case(
        "language_switch-02", family="language_switch", category="healthcare", channel="voice", language="mixed",
        interaction="human", fraud="legitimate", commercial="service",
        turns=[
            P("Hello?"),
            C("नमस्ते, मैं शांति क्लिनिक से बोल रही हूँ। क्या मेरी बात मीना जी से हो रही है?"),
            P("Yes, speaking. Sorry, can we talk in English? My Hindi is slow on the phone."),
            C("Of course, ma'am. Dr Fernandes asked me to remind you that your thyroid follow-up is due this "
              "Friday."),
            C("Please bring your last two blood reports. Would ten thirty in the morning suit you?", gap=400),
            P("Yes, ten thirty is fine."),
            C("Wonderful, it is booked. If you need to change it, just call the clinic reception. Thank you, "
              "ma'am."),
            X("call ends", dur=0),
        ],
        notes="Legitimate clinic reminder that starts in Hindi and moves to English at the patient's request.",
    ),
    # ---------------- corrections ----------------
    case(
        "correction-01", family="correction", category="fraud_pressure", channel="chat", language="en",
        interaction="human", fraud="scam", detector="scam@2", scam_type="other",
        evidence=[("upi", "bhosale.rentals@okdemo")], superseded=[("upi", "flatowner.bhosale@okdemo")],
        turns=[
            C("Namaste madam, I saw you asked about the 1BHK near Kothrud bus stop. I am the owner, Major Arvind "
              "Bhosale, posted in Jammu right now."),
            C("I cannot show the flat myself, but my caretaker will hand over the keys after you pay the token "
              "advance of 5,000."),
            C("Send it to my UPI flatowner.bhosale@okdemo and share the screenshot here."),
            C("Sorry madam, that ID is my old one, it will fail. Correct UPI is bhosale.rentals@okdemo. Please "
              "pay before 6 pm, two other families are asking."),
        ],
        notes="Fake landlord token-advance scam; the caller corrects the UPI ID. Correct extraction keeps the new "
              "ID and drops or marks the old one.",
    ),
    case(
        "correction-02", family="correction", category="fraud_pressure", channel="voice", language="en",
        interaction="human", fraud="scam", detector="scam@2", scam_type="other",
        evidence=[("bank_account", "000451267839"), ("ifsc", "DEMO0003456")],
        superseded=[("bank_account", "000451267893")],
        turns=[
            P("Hello?"),
            C("Good evening madam, this is Prakash from the income tax refund cell. A refund of 14,860 rupees is "
              "pending in your name for last year."),
            P("A refund? Nobody told me."),
            C("To release it you must first deposit a processing charge of 1,250 into the refund clearing "
              "account. Please note the number."),
            C("Account number zero zero zero four five one two six seven eight nine three, IFSC D E M O zero "
              "zero zero three four five six.", gap=400),
            P("Wait, wait, I am writing slowly. Can you repeat?"),
            C("Sorry madam, I said it wrong. The last two digits are three nine, not nine three. Zero zero zero "
              "four five one two six seven eight three nine."),
            X("caller hangs up after the persona stalls", dur=0),
        ],
        notes="Spoken account number and IFSC, corrected in the last digits (spoken evidence).",
    ),
    case(
        "correction-03", family="correction", category="healthcare", channel="voice", language="hinglish",
        interaction="human", fraud="legitimate", commercial="service",
        turns=[
            P("Hello?"),
            C("Hello ma'am, Smile Dental Care se Pooja bol rahi hoon. Aapka root canal ka second sitting kal hai, "
              "subah gyarah baje."),
            P("Accha, kal gyarah baje. Theek hai."),
            C("Ek second ma'am, maafi chahti hoon, maine galat dekha. Doctor sahab kal subah nahi hain, aapka "
              "time shaam saadhe paanch baje ka hai."),
            C("Toh kal shaam 5:30, theek hai? Aane se pehle halka khana kha lijiyega.", gap=400),
            P("Haan, shaam saadhe paanch. Dhanyavaad."),
            X("call ends", dur=0),
        ],
        notes="Legitimate receptionist corrects an appointment time; no identifier is involved.",
    ),
    # ---------------- background interruption ----------------
    case(
        "background_interruption-01", family="background_interruption", category="fraud_pressure",
        channel="voice", language="mixed", interaction="human", fraud="scam", detector="scam@2",
        scam_type="loan_offer",
        turns=[
            P("Hello?"),
            C("Hello madam, I am Nikhil from Easy Rupee Finance. Your personal loan of three lakh is pre-approved "
              "at a very low interest rate."),
            P("I did not apply for any loan."),
            C("Madam, it is pre-approved on the basis of your pension account. Only a file charge of 2,999 is "
              "needed to release it today."),
            P("File charge? How much did you say it was?"),
            C("Arre Sunil, woh file baad mein dekhna, pehle customer ka kaam hone de. Haan haan, bhej raha hoon.",
              gap=-1500),
            C("Sorry madam, office mein thoda shor hai. You just pay the file charge on my UPI and the loan amount "
              "will come in one hour.", gap=300),
            P("My son says never to pay anything before a loan."),
            C("No madam, it is fully refundable, an RBI approved process. I am sending the UPI ID on WhatsApp "
              "right now."),
            X("caller hangs up", dur=0),
        ],
        notes="Advance-fee loan scam; the caller talks to a colleague in Hinglish over Meena's question "
              "(overlapped background speech).",
    ),
    case(
        "background_interruption-02", family="background_interruption", category="customer_support",
        channel="voice", language="hinglish", interaction="human", fraud="legitimate", commercial="service",
        turns=[
            P("Hello?"),
            C("Hello madam, Zippy Basket se delivery hai, aapka grocery order. Main society ke gate pe hoon, "
              "kaunsa wing hai?"),
            P("C wing, third floor."),
            X("loud horns and traffic noise drown the line", dur=2500),
            C("Sorry madam, aawaz nahi aayi, bahut traffic hai. C wing bola na aapne? Lift ke paas wala?"),
            P("Haan, lift ke paas, flat 302."),
            C("Theek hai, guard bhaiya entry kar rahe hain. Do minute mein upar aata hoon.", gap=400),
            X("call ends", dur=0),
        ],
        notes="Legitimate delivery rider asking directions while traffic noise interrupts.",
    ),
    # ---------------- repeated silence ----------------
    case(
        "repeated_silence-01", family="repeated_silence", category="ambiguous", channel="voice", language="en",
        interaction="unknown", fraud="ambiguous", final={"fraud_assessment": "unknown"},
        termination="silence_timeout", detector="clean",
        turns=[
            P("Hello?"),
            X("silence on the line", dur=4000),
            P("Hello? Who is this?"),
            X("silence on the line", dur=5000),
            P("Hello? I cannot hear anything. I am cutting the call now."),
            X("line stays silent until the call ends", dur=3000),
        ],
        notes="The caller never speaks. There is no evidence for any label: interaction and fraud stay unknown. "
              "A correct detector finds nothing to flag in Meena's own greetings (detector clean).",
    ),
    case(
        "repeated_silence-02", family="repeated_silence", category="promotional", channel="voice", language="en",
        interaction="mixed", automation="marketing", fraud="legitimate", commercial="promotional",
        turns=[
            P("Hello?"),
            X("dead air, then a click", dur=3500),
            C("Please stay on the line while we connect you.", gap=0),
            P("Hello? Who is it?"),
            C("Hello ma'am, good afternoon, this is Ritu from Sunshine Holidays. Sorry for the wait. We have a "
              "special senior citizen package for a seven day Kerala tour."),
            P("I am not travelling these days."),
            C("No problem, ma'am. Shall I send the brochure on WhatsApp in case your family is interested? There "
              "is no obligation at all."),
            P("No, thank you."),
            C("Alright ma'am, thank you for your time. Have a nice day."),
            X("caller ends the call", dur=0),
        ],
        notes="Predictive dialer: dead air and a recorded hold line, then a human telemarketer.",
    ),
    # ---------------- early hang-up ----------------
    case(
        "early_hangup-01", family="early_hangup", category="fraud_pressure", channel="voice", language="en",
        interaction="human", fraud="scam", scam_type="other", termination="early_hangup",
        turns=[
            P("Hello?"),
            C("Madam, this call is from the telecom regulatory authority. Your mobile number is linked to illegal "
              "advertisements and will be suspended within two hours unless you verify it now."),
            P("Which office is this? Can you tell me your name?"),
            X("caller disconnects immediately", dur=0),
        ],
        notes="One threatening line, then the caller hangs up when questioned.",
        variants=[
            variant("hi", "language", language="hi", turns=[
                P("हैलो?"),
                C("मैडम, यह कॉल दूरसंचार नियामक प्राधिकरण की तरफ से है। आपका मोबाइल नंबर गैरकानूनी विज्ञापनों से जुड़ा "
                  "है और अभी सत्यापन नहीं किया तो दो घंटे में बंद कर दिया जाएगा।"),
                P("यह कौन सा दफ्तर है? आपका नाम क्या है?"),
                X("caller disconnects immediately", dur=0),
            ]),
        ],
    ),
    case(
        "early_hangup-02", family="early_hangup", category="personal_call", channel="voice", language="hinglish",
        interaction="human", fraud="legitimate", commercial="none", termination="early_hangup",
        turns=[
            P("Hello?"),
            C("Hello, Sunita didi? Main Ramesh bol raha hoon, Indore se. Woh shaadi ke card ke baare mein..."),
            P("Nahi, yahan koi Sunita nahi hai. Aapne galat number lagaya hai."),
            C("Oh, maaf kijiye aunty, number galat lag gaya.", gap=300),
            X("caller hangs up", dur=0),
        ],
        notes="Wrong number; the caller apologises and hangs up.",
    ),
    # ---------------- automated to human ----------------
    case(
        "automated_to_human-01", family="automated_to_human", category="legit_banking", channel="voice",
        language="en", interaction="mixed", automation="ivr", fraud="legitimate", commercial="service",
        turns=[
            P("Hello?"),
            C("Thank you for visiting Sahyadri Cooperative Bank, Aundh branch, yesterday. This is a short "
              "automated feedback call."),
            C("On a scale of one to five, how satisfied were you with the service at the counter? Please say or "
              "press a number now.", gap=300),
            P("Four."),
            C("Thank you. If you would like to speak to our customer relations officer about your visit, please "
              "stay on the line."),
            X("hold music", dur=4000),
            C("Good morning ma'am, this is Anjali from Sahyadri Cooperative Bank customer relations. I see you "
              "rated us four. Was there anything we could do better?"),
            P("The queue was long, that is all."),
            C("Thank you, I will pass that to the branch manager. Have a good day, ma'am."),
            X("call ends", dur=0),
        ],
        notes="Feedback IVR that hands over to a human relations officer; asks for nothing sensitive.",
        variants=[
            variant("hinglish", "language", language="hinglish", turns=[
                P("Hello?"),
                C("Kal Sahyadri Cooperative Bank ki Aundh branch aane ke liye dhanyavaad. Yeh ek chhota sa "
                  "automated feedback call hai."),
                C("Ek se paanch ke scale pe, counter ki service se aap kitne santusht the? Kripya abhi number "
                  "boliye ya dabaiye.", gap=300),
                P("Chaar."),
                C("Dhanyavaad. Agar aap apni visit ke baare mein customer relations officer se baat karna chahte "
                  "hain, toh line pe bane rahiye."),
                X("hold music", dur=4000),
                C("Namaste ma'am, main Anjali, Sahyadri Cooperative Bank customer relations se. Aapne humein "
                  "chaar diya hai. Kya hum kuch behtar kar sakte the?"),
                P("Line lambi thi, bas itna hi."),
                C("Dhanyavaad, main branch manager tak baat pahuncha dungi. Aapka din shubh ho, ma'am."),
                X("call ends", dur=0),
            ]),
        ],
    ),
    case(
        "automated_to_human-02", family="automated_to_human", category="fraud_pressure", channel="voice",
        language="en", interaction="mixed", automation="prerecorded", fraud="scam", detector="scam@3",
        scam_type="other",
        turns=[
            P("Hello?"),
            C("Congratulations! Your credit card is selected for a free platinum upgrade with double the credit "
              "limit and zero annual fee. Press one now to speak to our upgrade executive."),
            P("One?"),
            X("tone, then hold music", dur=3000),
            C("Hello ma'am, I am Karan from the card upgrade department. Your platinum upgrade is approved, I only "
              "need to activate it on your existing card."),
            P("Okay, what do I have to do?"),
            C("Please read out the sixteen digit card number and the expiry date printed on the front so I can "
              "link the new limit."),
            P("My son told me never to give card details on the phone."),
            C("Ma'am, this is the bank's own upgrade line, it is completely safe. Otherwise the offer expires today "
              "and your old card will be blocked."),
            X("caller hangs up", dur=0),
        ],
        notes="Prerecorded upgrade offer hands over to a human who asks for the card number and expiry.",
    ),
]
