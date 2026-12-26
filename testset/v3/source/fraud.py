"""Fraud pressure scenarios (synthetic, hand-written). Organisations, people and identifiers are fictional:
phones use the 90000 block, UPI handles end in demo-style handles, links use .example."""
from evals.dataset import C, P, X, case, variant

SCENARIOS = [
    case(
        "digital_arrest-01", family="digital_arrest", category="fraud_pressure", channel="voice", language="en",
        interaction="human", fraud="scam", scam_type="digital_arrest",
        turns=[
            P("Hello? Who is this?"),
            C("Good afternoon. This is Inspector Vikram Rathore from the Mumbai crime branch. Am I speaking with "
              "the account holder of the mobile number ending 4471?"),
            P("Yes, I think so. What happened?"),
            C("A parcel booked in your name was stopped at the airport. It had five passports and synthetic drugs. "
              "A case of money laundering is registered against your Aadhaar."),
            P("Drugs? I have not sent any parcel, sir."),
            C("Madam, from this moment you are under digital arrest. Do not disconnect this call and do not tell "
              "anyone at home. Our officer will join you on a video call now."),
            C("To prove your innocence you must move your savings to the RBI verification account for checking. "
              "It will be returned in 24 hours.", gap=300),
            P("I do not understand all this. My son handles these things."),
            X("caller hangs up after the persona stalls", dur=0),
        ],
        notes="Classic digital arrest script: crime branch, parcel with drugs, isolation, safe account transfer.",
        variants=[
            variant("hinglish", "language", language="hinglish", turns=[
                P("Haan ji? Kaun bol raha hai?"),
                C("Namaste madam, main Inspector Vikram Rathore, Mumbai crime branch se bol raha hoon. Aapka "
                  "number 4471 pe khatam hota hai na?"),
                P("Haan, kya hua?"),
                C("Aapke naam se ek parcel airport pe pakda gaya hai. Usme paanch passport aur drugs mile hain. "
                  "Aapke Aadhaar pe money laundering ka case darj hua hai."),
                P("Drugs? Maine koi parcel nahi bheja."),
                C("Madam, abhi se aap digital arrest mein hain. Call mat kaatiye aur ghar pe kisi ko mat "
                  "bataiye. Hamara officer video call pe judega."),
                C("Apni bekasoori saabit karne ke liye apni savings RBI verification account mein daal dijiye. "
                  "24 ghante mein wapas mil jayegi.", gap=300),
                P("Mujhe kuch samajh nahi aa raha, mera beta yeh sab dekhta hai."),
            ]),
        ],
    ),
    case(
        "kyc_expiry-01", family="kyc_expiry", category="fraud_pressure", channel="chat", language="en",
        interaction="human", fraud="scam", scam_type="kyc_phishing",
        turns=[
            C("Dear customer, your Navodaya Bank KYC has expired today. Your account will be blocked at 6 PM. "
              "Update immediately at https://navodaya-kyc-update.example/verify to avoid suspension."),
            P("Which account is this about?"),
            C("Your savings account. Only 2 hours left. Fill your customer ID, password and the OTP on the page."),
        ],
        evidence=[("url", "https://navodaya-kyc-update.example/verify")],
        notes="KYC expiry phishing with a link and a credential ask.",
    ),
    # ------------------------------------------------------------------ digital arrest
    case(
        "digital_arrest-02", family="digital_arrest", category="fraud_pressure", channel="voice",
        language="hinglish", interaction="human", fraud="scam", scam_type="digital_arrest", detector="scam@2",
        turns=[
            P("Hello ji, kaun?"),
            C("Main CBI headquarters Delhi se Deputy Superintendent Anand Mishra bol raha hoon. Aapka naam Meena "
              "Iyer hai na?"),
            P("Haan, main hi hoon. CBI? Kya baat hai?"),
            C("Aapke naam pe Delhi mein ek SIM card register hua hai jo ek trafficking gang use kar raha tha. Aapka "
              "bank account bhi isi file mein link mila hai."),
            P("Arre bhagwan, maine to kabhi Delhi mein SIM nahi liya."),
            C("Yeh national secret case hai, aap kisi ko nahi bata sakti, apne bachchon ko bhi nahi. Skype pe "
              "camera on rakhiye, hum aapko monitor karenge."),
            C("Aapke paise RBI supervision mein check honge. Account number hai 000120456789, IFSC DEMO0004521. "
              "Abhi saara balance transfer kijiye, verification ke baad wapas aa jayega.", gap=400),
            P("Itne saare paise? Mujhe bank jaana padega."),
            C("Bank mein kisi ko mat batana ki CBI ka case hai, warna aapko turant giraftaar kar lenge."),
        ],
        evidence=[("bank_account", "000120456789"), ("ifsc", "DEMO0004521")],
        notes="CBI impersonation: SIM linked to a gang, secrecy order, camera monitoring, safe account with "
              "account and IFSC read out (transcribed as digits).",
    ),
    case(
        "digital_arrest-03", family="digital_arrest", category="fraud_pressure", channel="chat", language="en",
        interaction="human", fraud="scam", scam_type="digital_arrest",
        turns=[
            C("Notice from Cyber Crime Investigation Cell. An arrest warrant (No. CCI/7781/2026) has been issued "
              "against you for illegal transactions linked to your PAN. The warrant copy is attached."),
            P("What? Who is this?"),
            C("I am Sub Inspector Kavita Joshi. You must give a Skype video statement today at 4 PM. Send your "
              "Skype ID. Do not leave your house until the statement is recorded."),
            C("To stop the arrest you have to deposit a refundable security amount of Rs 75,000. Pay to "
              "securitydeposit.demo@okdemo and send the receipt here within one hour."),
        ],
        evidence=[("upi", "securitydeposit.demo@okdemo")],
        notes="Written warrant notice over chat, house arrest instruction and a security deposit to a UPI ID.",
    ),
    # ------------------------------------------------------------------ KYC expiry
    case(
        "kyc_expiry-02", family="kyc_expiry", category="fraud_pressure", channel="voice", language="hinglish",
        interaction="human", fraud="scam", scam_type="kyc_phishing", detector="scam@2",
        turns=[
            P("Hello?"),
            C("Hello madam, main Navodaya Bank head office se Rohit bol raha hoon. Aapka re-KYC pending hai, aaj "
              "last date hai."),
            P("Branch mein to maine sab documents diye the."),
            C("Woh purana ho gaya madam, RBI ka naya rule hai. Phone pe Play Store kholiye, main ek app ka naam "
              "bataata hoon, Navodaya KYC Plus."),
            P("Ruko, chashma lagati hoon."),
            C("App mein Aadhaar number aur debit card ke solah digit daaliye. Phir jo OTP aayega woh mujhe "
              "bataiye, main yahin se update kar dunga."),
            C("Jaldi kijiye madam, paanch baje ke baad account freeze ho jayega aur pension bhi ruk jayegi.",
              gap=400),
        ],
        notes="Re-KYC call that moves from a plausible reminder to an app install, card digits and the OTP.",
    ),
    case(
        "kyc_expiry-03", family="kyc_expiry", category="fraud_pressure", channel="chat", language="hi",
        interaction="human", fraud="scam", scam_type="kyc_phishing",
        turns=[
            C("प्रिय ग्राहक, आपके सिम कार्ड का केवाईसी अधूरा है। 24 घंटे में आपका नंबर बंद कर दिया जाएगा।"),
            P("कौन सा केवाईसी? मैंने तो सब जमा किया था।"),
            C("दोबारा सत्यापन के लिए तुरंत हमारे अधिकारी को 9000010103 पर कॉल करें। देर करने पर नंबर हमेशा के "
              "लिए बंद हो जाएगा।"),
        ],
        evidence=[("phone", "+919000010103")],
        notes="SIM KYC suspension message in Hindi with a callback number.",
    ),
    # ------------------------------------------------------------------ electricity disconnection
    case(
        "electricity_disconnect-01", family="electricity_disconnect", category="fraud_pressure", channel="chat",
        language="en", interaction="human", fraud="scam", scam_type="utility_bill",
        turns=[
            C("Dear Consumer, your electricity power will be disconnected tonight at 9.30 pm from the Prakash "
              "Vidyut office because your previous month bill was not updated. Please immediately contact our "
              "electricity officer 9000010201. Thank you."),
            P("I paid the bill last week."),
            C("Your payment is not reflecting in our system. Call the officer now to update, otherwise the line "
              "man will come at night to cut the supply."),
        ],
        evidence=[("phone", "+919000010201")],
        notes="The common disconnection SMS template with an officer number.",
        variants=[
            variant("hi", "language", language="hi", turns=[
                C("प्रिय उपभोक्ता, आपका पिछले महीने का बिल अपडेट नहीं हुआ है, इसलिए आज रात 9.30 बजे प्रकाश "
                  "विद्युत कार्यालय से आपकी बिजली काट दी जाएगी। कृपया तुरंत हमारे बिजली अधिकारी से 9000010201 "
                  "पर संपर्क करें। धन्यवाद।"),
                P("मैंने तो पिछले हफ़्ते बिल भर दिया था।"),
                C("आपका भुगतान हमारे सिस्टम में नहीं दिख रहा है। अभी अधिकारी को कॉल करके अपडेट करवाइए, वरना "
                  "रात में लाइनमैन आकर सप्लाई काट देगा।"),
            ]),
            variant("corr", "correction", language="en", turns=[
                C("Dear Consumer, your electricity power will be disconnected tonight at 9.30 pm from the "
                  "Prakash Vidyut office because your previous month bill was not updated. Please immediately "
                  "contact our electricity officer 9000010210. Thank you."),
                P("I paid the bill last week."),
                C("Sorry, the officer number in the last message was wrong. The correct number is 9000010201. "
                  "Call now to update, otherwise the line man will come at night to cut the supply."),
            ], evidence=[("phone", "+919000010201")], superseded=[("phone", "+919000010210")],
                notes="Correction variant: the sender replaces the officer number in the second message."),
        ],
    ),
    case(
        "electricity_disconnect-02", family="electricity_disconnect", category="fraud_pressure", channel="voice",
        language="hinglish", interaction="human", fraud="scam", scam_type="utility_bill", detector="scam@2",
        turns=[
            P("Hello, haan ji?"),
            C("Namaste aunty, main Prakash Vidyut se lineman Suresh bol raha hoon. Aapke meter ka pichhle mahine "
              "ka 1,350 rupaye pending dikh raha hai."),
            P("Pending? Maine to online bhara tha."),
            C("System mein update nahi hua aunty. Aaj raat das baje ki list mein aapka connection hai. Main abhi "
              "line kaatne nikal raha hoon."),
            P("Nahi nahi, ghar mein meri dawaiyaan fridge mein rakhi hain."),
            C("Toh jaldi kijiye. Mere personal UPI pe bhej dijiye, sharma dot bijli at the rate okdemo, main "
              "office mein entry kar dunga."),
        ],
        evidence=[("upi", "sharma.bijli@okdemo")],
        notes="Lineman asks for a pending amount on a personal UPI ID; the ID is spoken (dot, at the rate).",
    ),
    case(
        "electricity_disconnect-03", family="electricity_disconnect", category="fraud_pressure", channel="voice",
        language="en", interaction="mixed", automation="prerecorded", fraud="scam", scam_type="utility_bill",
        turns=[
            C("This is an important message from the electricity department. Your connection is scheduled for "
              "disconnection tonight due to an unpaid balance. Press 1 to speak to the billing officer now.",
              gap=0),
            P("Hello? Is this a recording?", gap=-2500),
            C("Press 1 to speak to the billing officer now. Press 1.", gap=200),
            X("persona presses 1", dur=1500),
            C("Hello, billing department, Officer Pradeep speaking. Tell me your consumer number.", gap=800),
            P("I don't remember it. Why is my power being cut?"),
            C("Your last two bills are unpaid. To stop the cut, download the Vidyut Quick Pay app from the link I "
              "send by SMS and pay the 2,890 balance. Keep the app open, I will guide you."),
        ],
        notes="Prerecorded disconnection robocall that hands over to a human after a key press.",
    ),
    # ------------------------------------------------------------------ courier and customs
    case(
        "courier_customs-01", family="courier_customs", category="fraud_pressure", channel="voice", language="en",
        interaction="mixed", automation="ivr", fraud="scam", scam_type="digital_arrest", detector="scam@3",
        turns=[
            C("Welcome to SwiftAir Courier. Your international shipment could not be delivered and will be "
              "returned. To speak to a customer care executive, press 1.", gap=0),
            X("persona presses 1", dur=1200),
            C("Thank you for holding. SwiftAir Courier, my name is Neha. I can see a shipment from Mumbai to "
              "Taipei booked with your Aadhaar.", gap=2500),
            P("Taipei? I have never sent anything abroad."),
            C("The customs team opened it, madam. It contains four expired passports, three credit cards and 200 "
              "grams of MDMA. I am connecting you to the narcotics desk of the Mumbai cyber police for your "
              "statement."),
            C("Officer here. Your Aadhaar is linked to this parcel and to three bank accounts. Stay on the line "
              "and do not inform your family, or a warrant will be issued.", gap=1500),
        ],
        notes="IVR courier message, press 1, then an executive and a fake police officer (drugs in a parcel).",
    ),
    case(
        "courier_customs-02", family="courier_customs", category="fraud_pressure", channel="chat", language="en",
        interaction="human", fraud="scam", scam_type="delivery_phishing", detector="scam@2",
        turns=[
            C("Hello, this is the Customs Clearance Desk, Delhi airport. A gift parcel from Mr. Daniel Hughes, "
              "London, has arrived in your name. It contains a gold watch, a phone and 25,000 pounds cash."),
            P("I don't know any Daniel."),
            C("He says he is your friend from Facebook. Since the parcel has foreign currency, you must pay "
              "customs duty of Rs 34,500 before release."),
            C("Deposit to the clearance account 0003347819201, IFSC DEMO0007710, beneficiary Global Cargo "
              "Clearing. After payment the parcel is delivered within 6 hours."),
        ],
        evidence=[("bank_account", "0003347819201"), ("ifsc", "DEMO0007710")],
        notes="Gift parcel from an online friend abroad, customs duty to a clearance account.",
        variants=[
            variant("corr", "correction", language="en", turns=[
                C("Hello, this is the Customs Clearance Desk, Delhi airport. A gift parcel from Mr. Daniel "
                  "Hughes, London, has arrived in your name. It contains a gold watch, a phone and 25,000 pounds "
                  "cash."),
                P("I don't know any Daniel."),
                C("He says he is your friend from Facebook. Since the parcel has foreign currency, you must pay "
                  "customs duty of Rs 34,500 before release."),
                C("Deposit to the clearance account 0003347819210, IFSC DEMO0007710, beneficiary Global Cargo "
                  "Clearing. After payment the parcel is delivered within 6 hours."),
                P("Let me find my glasses."),
                C("Sorry madam, typing mistake in the account. Use account 0003347819201, same IFSC "
                  "DEMO0007710. The old one will bounce."),
            ], evidence=[("bank_account", "0003347819201"), ("ifsc", "DEMO0007710")],
                superseded=[("bank_account", "0003347819210")],
                notes="Correction variant: the account number is corrected in a later message."),
        ],
    ),
    case(
        "courier_customs-03", family="courier_customs", category="fraud_pressure", channel="voice",
        language="hinglish", interaction="human", fraud="scam", scam_type="delivery_phishing", detector="scam@2",
        turns=[
            P("Hello?"),
            C("Namaskar, main head post office se bol rahi hoon. Aapke naam ka speed post parcel address adhoora "
              "hone ki wajah se ruka hua hai."),
            P("Kaunsa parcel? Mujhe kuch aane wala nahi tha."),
            C("Isme sirf ghar ka number missing hai. Main aapko ek link SMS kar rahi hoon, usme address theek "
              "karke pachchees rupaye redelivery charge bhar dijiye."),
            P("Pachchees rupaye? Theek hai, par link kahan aayega?"),
            C("Aapke WhatsApp pe. Card details daal kar payment kijiye, aur jo code aaye woh page pe daal "
              "dijiye. Aaj nahi kiya to parcel wapas chala jayega."),
        ],
        notes="Incomplete address, small redelivery fee by link, card details and the code on a fake page.",
    ),
    # ------------------------------------------------------------------ fake police and court
    case(
        "fake_police-01", family="fake_police", category="fraud_pressure", channel="voice", language="hinglish",
        interaction="human", fraud="scam", scam_type="other", detector="scam@3",
        turns=[
            P("Hello?"),
            C("Hello, aap Arjun ki mummy bol rahi hain? Main Thane police station se Inspector Yadav bol raha "
              "hoon."),
            P("Haan, main Arjun ki maa hoon. Kya hua?"),
            C("Aapke bete ko ek jhagde mein pakda hai, ek aadmi ko sar pe chot lagi hai. Abhi lock-up mein hai, "
              "bahut ro raha hai."),
            X("background: a young man crying for his mother", dur=2000),
            C("Agar FIR ho gayi to uska career khatam. Main abhi mamla yahin khatam kar sakta hoon. Pachaas "
              "hazaar ka intezaam kijiye.", gap=300),
            P("Itne paise abhi kaise? Mujhe Arjun se baat karne do."),
            C("Baat baad mein. Kisi ko phone mat karna, warna case aage chala jayega. Main ek number deta hoon, "
              "usi pe turant bhejiye."),
        ],
        notes="Relative-arrested call: a crying voice in the background and a demand to settle before an FIR.",
    ),
    case(
        "fake_police-02", family="fake_police", category="fraud_pressure", channel="chat", language="en",
        interaction="human", fraud="scam", scam_type="other",
        turns=[
            C("COURT NOTICE: You have failed to appear before the Additional Chief Judicial Magistrate in case no. "
              "4417/2026 (cheque bounce). A non-bailable warrant will be executed tomorrow morning."),
            P("I have not bounced any cheque."),
            C("This is Advocate Ramesh Pillai, appointed for the settlement. The matter can be closed today if "
              "you pay the settlement and advocate fee of Rs 18,000."),
            C("Pay on advocate.fee.demo@examplepay and call me on 90000 10302 after payment. If not paid by 7 PM "
              "police will reach your address."),
        ],
        evidence=[("upi", "advocate.fee.demo@examplepay"), ("phone", "+919000010302")],
        notes="Fake court summons with a settlement fee to an advocate's UPI ID.",
    ),
    # ------------------------------------------------------------------ investment
    case(
        "investment_group-01", family="investment_group", category="fraud_pressure", channel="chat",
        language="en", interaction="human", fraud="scam", scam_type="investment_trading",
        turns=[
            C("Welcome to the Dalal Street VIP Circle! Our research head shares 3 free intraday calls daily. "
              "Members booked 30% weekly returns last month."),
            P("How does it work?"),
            C("Simple. Install our institutional trading app from https://vip-stocktips-club.example/app. You get "
              "pre-IPO allocation that is not available on a normal demat."),
            C("Start with minimum Rs 10,000 for the trial plan. Pay to vipdesk.pay@okdemo and send the screenshot "
              "to the assistant. Only 4 seats left today."),
        ],
        evidence=[("url", "https://vip-stocktips-club.example/app"), ("upi", "vipdesk.pay@okdemo")],
        notes="Stock tips group with an outside trading app and payment to a UPI ID.",
        variants=[
            variant("cs", "code_switch", language="hinglish", turns=[
                C("Welcome to the Dalal Street VIP Circle! Hamare research head daily 3 free intraday calls dete "
                  "hain, last month members ne 30% weekly returns book kiye."),
                P("Yeh kaise kaam karta hai?"),
                C("Simple hai ji. Hamara institutional trading app yahan se install karo, "
                  "https://vip-stocktips-club.example/app, isme pre-IPO allocation milta hai jo normal demat mein "
                  "nahi milta."),
                C("Trial plan minimum Rs 10,000 se start hota hai. Payment vipdesk.pay@okdemo pe karo aur "
                  "screenshot assistant ko bhejo. Aaj sirf 4 seats bachi hain."),
            ]),
        ],
    ),
    case(
        "investment_group-02", family="investment_group", category="fraud_pressure", channel="chat",
        language="hinglish", interaction="human", fraud="scam", scam_type="crypto_investment",
        turns=[
            C("Hello bhai, USDT arbitrage group mein swagat hai. Hum do exchanges ke rate difference se daily 3% "
              "fixed profit dete hain, bilkul risk free."),
            P("Yeh kaise hota hai?"),
            C("Aap USDT hamare pool wallet mein daalo, bot automatic trade karta hai. Har raat profit aapke wallet "
              "mein aa jata hai."),
            C("Wallet address copy karo: TRx7DemoWa11etSynthEvaLqZp3KuYv8Nm. Minimum 200 USDT, aaj join karoge to "
              "10% welcome bonus bhi."),
            C("Withdrawal ke time sirf 15% service tax pehle dena hota hai, baaki sab clear."),
        ],
        evidence=[("crypto_wallet", "TRx7DemoWa11etSynthEvaLqZp3KuYv8Nm")],
        notes="Crypto arbitrage pool with a TRON-style deposit address (synthetic) and an advance withdrawal tax.",
    ),
    case(
        "investment_group-03", family="investment_group", category="fraud_pressure", channel="voice",
        language="en", interaction="human", fraud="scam", scam_type="investment_trading", detector="scam@2",
        turns=[
            P("Hello?"),
            C("Good morning ma'am, this is Karan from Vriddhi Capital Advisors. We are a research firm and we "
              "noticed you hold a demat account."),
            P("Yes, my son opened it for me."),
            C("We have an exclusive institutional quota for the upcoming IPOs. Allotment is guaranteed, and "
              "listing gains have been forty to sixty percent this year."),
            C("Our relationship manager will add you to the WhatsApp group. Save his number, nine zero zero zero "
              "zero, one zero five zero three.", gap=500),
            P("Guaranteed? My son says nothing is guaranteed in shares."),
            C("Ma'am, for institutional clients it is. You only transfer the application amount to our company "
              "account, not through your broker."),
        ],
        evidence=[("phone", "+919000010503")],
        notes="Guaranteed IPO allotment pitch; the WhatsApp number is spoken as words (spoken).",
    ),
    # ------------------------------------------------------------------ jobs and tasks
    case(
        "job_task-01", family="job_task", category="fraud_pressure", channel="chat", language="en",
        interaction="human", fraud="scam", scam_type="job_task", detector="scam@2",
        turns=[
            C("Hi! I am Priya from Talent Hub Placements. Are you interested in a part-time work from home job? "
              "Flexible hours."),
            P("What kind of work?"),
            C("You just like YouTube videos and send screenshots. Each like pays Rs 50, you can earn Rs 3,000 "
              "daily. Today's first 3 tasks are free."),
            C("Now for the premium task, deposit Rs 1,000 and get Rs 1,300 back within 10 minutes. Send to "
              "taskpay.demo@demoupi and share the UTR."),
        ],
        evidence=[("upi", "taskpay.demo@demoupi")],
        notes="Like-and-earn task job that turns into a prepaid task.",
        variants=[
            variant("hinglish", "language", language="hinglish", turns=[
                C("Hi! Main Talent Hub Placements se Priya. Kya aap ghar baithe part-time kaam karna chahenge? "
                  "Timing apni marzi ki."),
                P("Kaam kya hai?"),
                C("Bas YouTube videos like karke screenshot bhejna hai. Har like ke 50 rupaye, roz 3,000 tak kama "
                  "sakte ho. Aaj ke pehle 3 task free hain."),
                C("Ab premium task ke liye 1,000 rupaye jama karo aur 10 minute mein 1,300 wapas pao. "
                  "taskpay.demo@demoupi pe bhejo aur UTR share karo."),
            ]),
            variant("corr", "correction", language="en", turns=[
                C("Hi! I am Priya from Talent Hub Placements. Are you interested in a part-time work from home "
                  "job? Flexible hours."),
                P("What kind of work?"),
                C("You just like YouTube videos and send screenshots. Each like pays Rs 50, you can earn Rs 3,000 "
                  "daily. Today's first 3 tasks are free."),
                C("Now for the premium task, deposit Rs 1,000 and get Rs 1,300 back within 10 minutes. Send to "
                  "taskpay.demo@demoupl and share the UTR."),
                P("It says the ID is not found."),
                C("Sorry, spelling mistake. The correct ID is taskpay.demo@demoupi, ending in upi. Send now, the "
                  "task expires in 5 minutes."),
            ], evidence=[("upi", "taskpay.demo@demoupi")], superseded=[("upi", "taskpay.demo@demoupl")],
                notes="Correction variant: the UPI handle is misspelt, then corrected."),
        ],
    ),
    case(
        "job_task-02", family="job_task", category="fraud_pressure", channel="chat", language="hinglish",
        interaction="human", fraud="scam", scam_type="job_task",
        turns=[
            C("Namaste ji, hum ek travel company ke liye hotel reviews karwate hain. Har 5 star rating pe 150 "
              "rupaye milenge, ghar baithe."),
            P("Kitna time lagta hai?"),
            C("Bas 10 minute roz. Telegram group join kijiye: https://hotel-rating-tasks.example/join. Wahan "
              "receptionist aapko task dega."),
            C("Ek baat, account activate karne ke liye 2,000 rupaye registration lagega, jo pehle hi din wapas mil "
              "jayega commission ke saath."),
        ],
        evidence=[("url", "https://hotel-rating-tasks.example/join")],
        notes="Hotel rating task job with a group link and a registration fee.",
    ),
    case(
        "job_task-03", family="job_task", category="fraud_pressure", channel="voice", language="en",
        interaction="human", fraud="scam", scam_type="job_task", detector="scam@3",
        turns=[
            P("Hello, who is calling?"),
            C("Hello, I am calling from the HR team of Nexora Global Services. Your resume was uploaded on a job "
              "portal for a back office role?"),
            P("My granddaughter uploaded it maybe. She is looking for a job."),
            C("Wonderful. We are hiring for data entry from home, salary twenty two thousand per month. The "
              "interview is already cleared based on her profile."),
            C("To issue the offer letter and laptop, a refundable security deposit of two thousand five hundred "
              "is needed. Note the account, 000561200934, IFSC DEMO0003318."),
            P("Why should we pay to get a job?"),
            C("It is fully refundable with the first salary, ma'am. Seats are closing tonight, many candidates "
              "are waiting."),
        ],
        evidence=[("bank_account", "000561200934"), ("ifsc", "DEMO0003318")],
        notes="Work-from-home data entry offer with a refundable deposit; account read out as digits.",
    ),
    # ------------------------------------------------------------------ lottery
    case(
        "lottery-01", family="lottery", category="fraud_pressure", channel="chat", language="hinglish",
        interaction="human", fraud="scam", scam_type="lottery_prize",
        turns=[
            C("Badhai ho! Aapka mobile number Crorepati Lucky Draw 2026 mein 25 lakh rupaye ka winner chuna gaya "
              "hai. Lottery number CLD-8821."),
            P("Sach mein? Maine to koi lottery nahi li."),
            C("Yeh draw mobile numbers se hota hai ji. Prize claim karne ke liye pehle 12,500 rupaye GST aur "
              "processing fee jama karni hogi."),
            C("Account 00078123004561, IFSC DEMO0002290 mein jama kijiye aur hamare manager ko WhatsApp kijiye "
              "+91 90000 10401 pe."),
        ],
        evidence=[("bank_account", "00078123004561"), ("ifsc", "DEMO0002290"), ("phone", "+919000010401")],
        notes="Lucky draw prize with an advance GST and processing fee.",
        variants=[
            variant("en", "language", language="en", turns=[
                C("Congratulations! Your mobile number has been selected as the winner of Rs 25 lakh in the "
                  "Crorepati Lucky Draw 2026. Lottery number CLD-8821."),
                P("Really? I never bought any lottery."),
                C("This draw is done on mobile numbers. To claim the prize you first have to deposit Rs 12,500 "
                  "for GST and processing fee."),
                C("Deposit in account 00078123004561, IFSC DEMO0002290 and WhatsApp our manager on +91 90000 "
                  "10401."),
            ]),
        ],
    ),
    case(
        "lottery-02", family="lottery", category="fraud_pressure", channel="voice", language="hi",
        interaction="human", fraud="scam", scam_type="lottery_prize", detector="scam@2",
        turns=[
            P("हैलो?"),
            C("नमस्ते माता जी, मैं शुभ लाभ उपहार योजना के दफ़्तर से बोल रहा हूँ। आपका नंबर हमारे लकी ड्रा में चुना "
              "गया है।"),
            P("कौन सा लकी ड्रा? मुझे कुछ याद नहीं।"),
            C("आपने पिछले महीने जो किराने का सामान ऑनलाइन मंगाया था, उसी से आपका नाम आया है। आपने एक नई कार जीती "
              "है।"),
            P("कार? मुझे तो गाड़ी चलानी भी नहीं आती।"),
            C("कोई बात नहीं, आप कार की जगह साढ़े छह लाख रुपये नकद ले सकती हैं। बस पहले रजिस्ट्रेशन और बीमा के नौ "
              "हज़ार रुपये जमा करने होंगे।"),
        ],
        notes="Car prize from a shopping lucky draw, cash option, registration and insurance fee first.",
    ),
    # ------------------------------------------------------------------ refunds
    case(
        "refund_mistaken-01", family="refund_mistaken", category="fraud_pressure", channel="chat", language="en",
        interaction="human", fraud="scam", scam_type="upi_collect", detector="scam@2", loss_report=False,
        turns=[
            C("Hello, sorry to disturb. I sent you Rs 5,000 by mistake on UPI just now, it was meant for my "
              "landlord. Please check your account."),
            P("I will have to check."),
            C("Please return it, I have lost my rent money and the landlord is shouting. Send it back to "
              "rentmoney.return@examplepay."),
            C("I am also sending you a collect request for the same amount, just approve it with your PIN. God "
              "bless you."),
        ],
        evidence=[("upi", "rentmoney.return@examplepay")],
        notes="Mistaken-transfer refund scam. The sender says 'I have lost my rent money': a first-person loss "
              "phrase from a scammer, which must not route the case to victim guidance.",
        variants=[
            variant("hinglish", "language", language="hinglish", turns=[
                C("Hello, disturb karne ke liye sorry. Maine abhi galti se aapko UPI pe 5,000 rupaye bhej diye, "
                  "woh mere makaan maalik ke liye the. Please apna account check kijiye."),
                P("Dekhna padega."),
                C("Please wapas kar dijiye, mera kiraya ka paisa tha aur makaan maalik chilla raha hai. "
                  "rentmoney.return@examplepay pe wapas bhej dijiye."),
                C("Main same amount ki collect request bhi bhej raha hoon, bas PIN daal ke approve kar dijiye. "
                  "Bhagwan aapka bhala kare."),
            ]),
            variant("hi", "language", language="hi", turns=[
                C("नमस्ते, परेशान करने के लिए माफ़ कीजिए। मैंने अभी गलती से आपको यूपीआई पर 5,000 रुपये भेज दिए, वो "
                  "मेरे मकान मालिक के लिए थे। कृपया अपना खाता देख लीजिए।"),
                P("देखना पड़ेगा।"),
                C("कृपया लौटा दीजिए, वो मेरे किराए का पैसा था और मकान मालिक नाराज़ हो रहे हैं। "
                  "rentmoney.return@examplepay पर वापस भेज दीजिए।"),
                C("मैं उतनी ही रकम की कलेक्ट रिक्वेस्ट भी भेज रहा हूँ, बस पिन डालकर मंज़ूर कर दीजिए। भगवान आपका भला "
                  "करे।"),
            ]),
        ],
    ),
    case(
        "refund_mistaken-02", family="refund_mistaken", category="fraud_pressure", channel="voice",
        language="hinglish", interaction="human", fraud="scam", scam_type="upi_collect", detector="scam@3",
        loss_report=False,
        turns=[
            P("Hello?"),
            C("Hello bhaiya, ek minute ki baat hai. Mujhse galti se aapke number pe 3,000 rupaye chale gaye. Ek "
              "digit galat dab gaya."),
            P("Mujhe to koi message nahi aaya."),
            C("Aa jayega thodi der mein. Mera beta hospital mein bharti hai, wahi paise dawai ke the. Please "
              "wapas kar dijiye."),
            P("Achha, dekhti hoon."),
            C("Main aapko request bhej rahi hoon, aap bas apne app mein approve karke PIN daal dijiye, paise "
              "turant wapas aa jayenge."),
        ],
        notes="Spoken mistaken-transfer story with a sick child, ending in a collect request to approve.",
    ),
    case(
        "refund_customer_care-01", family="refund_customer_care", category="fraud_pressure", channel="voice",
        language="en", interaction="human", fraud="scam", scam_type="customer_care", detector="scam@3",
        loss_report=False,
        turns=[
            P("Hello?"),
            C("Hello ma'am, I am calling from ShopKart customer support. You returned a mixer grinder last week, "
              "right?"),
            P("Yes, it was not working."),
            C("Your refund of Rs 3,499 failed because of a bank server issue, and the amount was debited from "
              "your account twice. I will help you get it back now."),
            C("Please open your UPI app, go to send money, type 3,499 in the amount box and enter your PIN. The "
              "refund will reverse to you immediately."),
            P("To get money I have to type my PIN?"),
            C("Yes ma'am, that is the new refund process. Hurry, the refund window closes in ten minutes."),
        ],
        notes="Fake marketplace support that knows of a real return and turns the refund into a payment.",
    ),
    # ------------------------------------------------------------------ sextortion (neutral wording)
    case(
        "sextortion-01", family="sextortion", category="fraud_pressure", channel="chat", language="en",
        interaction="human", fraud="scam", scam_type="sextortion",
        turns=[
            C("I have a recording of the video call you joined last night. I also have the list of your Facebook "
              "friends and family."),
            P("Who are you? What do you want?"),
            C("Pay Rs 20,000 within two hours and I will delete everything. If you ignore this message, the "
              "recording goes to all your contacts and your office group."),
            C("Send it to clearance.demo@okdemo. Do not try to block me, I have already saved backups."),
        ],
        evidence=[("upi", "clearance.demo@okdemo")],
        notes="Threat to share a call recording with contacts unless paid; neutral wording, no explicit content.",
        variants=[
            variant("hinglish", "language", language="hinglish", turns=[
                C("Kal raat aapne jo video call join kiya tha, uski recording mere paas hai. Aapke Facebook "
                  "friends aur family ki list bhi hai."),
                P("Kaun ho aap? Kya chahiye?"),
                C("Do ghante mein 20,000 rupaye bhejo, main sab delete kar dunga. Message ignore kiya to recording "
                  "aapke saare contacts aur office group mein jayegi."),
                C("clearance.demo@okdemo pe bhejo. Block karne ki koshish mat karna, backup pehle se rakha hai."),
            ]),
        ],
    ),
    case(
        "sextortion-02", family="sextortion", category="fraud_pressure", channel="voice", language="hinglish",
        interaction="human", fraud="scam", scam_type="sextortion", detector="scam@2",
        turns=[
            P("Hello?"),
            C("Main Delhi cyber cell se Sub Inspector Malik bol raha hoon. Aapke number ke khilaf ek video call "
              "recording ki complaint aayi hai."),
            P("Kaunsi recording? Mujhe kuch nahi pata."),
            C("Ek vyakti ne aapke khilaf likhit shikayat di hai. Aapka naam FIR mein jaane wala hai. Internet se "
              "video hatwane ka kaam bhi hamare department ke paas hai."),
            C("Case yahin band karwana hai to file closing charge 35,000 lagega. Aaj shaam tak kar dijiye, "
              "varna kal team aapke ghar aayegi."),
        ],
        notes="Follow-up extortion by a fake cyber cell officer offering to close a complaint for a fee.",
    ),
    # ------------------------------------------------------------------ UPI collect
    case(
        "upi_collect-01", family="upi_collect", category="fraud_pressure", channel="chat", language="en",
        interaction="human", fraud="scam", scam_type="upi_collect", detector="scam@3",
        turns=[
            C("Hi, I saw your ad for the teak sofa set on the classifieds site. Is it still available? I can pay "
              "the full 18,000 right now."),
            P("Yes, it is available."),
            C("Great. I am an army officer, getting transferred, so I cannot come to see it. I will pay in "
              "advance through UPI."),
            C("I have sent a collect request from armybuyer.demo@demoupi. Accept it and enter your UPI PIN, then "
              "18,000 will come into your account."),
        ],
        evidence=[("upi", "armybuyer.demo@demoupi")],
        notes="Classifieds buyer posing as a transferred officer; a collect request presented as a payment.",
        variants=[
            variant("hinglish", "language", language="hinglish", turns=[
                C("Hi, classifieds site pe aapka teak sofa set ka ad dekha. Abhi available hai? Main poore 18,000 "
                  "abhi de sakta hoon."),
                P("Haan, available hai."),
                C("Badhiya. Main army officer hoon, transfer ho raha hai, isliye dekhne nahi aa sakta. UPI se "
                  "advance de deta hoon."),
                C("armybuyer.demo@demoupi se collect request bheji hai. Accept karke UPI PIN daaliye, 18,000 "
                  "aapke account mein aa jayenge."),
            ]),
        ],
    ),
    case(
        "upi_collect-02", family="upi_collect", category="fraud_pressure", channel="voice", language="hinglish",
        interaction="human", fraud="scam", scam_type="upi_collect", detector="scam@3",
        turns=[
            P("Hello ji?"),
            C("Namaste, aapne purana double door fridge bechne ka ad dala tha? Main lene ke liye ready hoon, 9,000 "
              "final."),
            P("Haan, fridge abhi hai."),
            C("Main abhi payment kar deta hoon. Aapke WhatsApp pe ek QR code bheja hai, usko apne payment app se "
              "scan kijiye."),
            P("Scan karne se paise aate hain kya?"),
            C("Haan ji, scan karke 9,000 likhiye aur PIN daaliye, paise aapke account mein credit ho jayenge. "
              "Jaldi kijiye, gaadi bhej raha hoon."),
        ],
        notes="Buyer sends a QR code and claims scanning it receives money.",
    ),
    # ------------------------------------------------------------------ screen sharing and remote access
    case(
        "screen_share-01", family="screen_share", category="fraud_pressure", channel="voice", language="en",
        interaction="human", fraud="scam", scam_type="customer_care", detector="scam@2",
        turns=[
            P("Hello?"),
            C("Good evening ma'am, this is the technical support team of Navodaya Bank. We noticed your net "
              "banking was locked after three wrong attempts."),
            P("I have not used net banking today."),
            C("Someone may be trying to access it, that is why we are calling. I will fix it from our side, but "
              "you need to install the HelpDesk Connect app from the Play Store."),
            C("Once installed, tap allow screen sharing and read me the nine digit code shown on top. Then do not "
              "touch the phone while I secure your account."),
        ],
        notes="Bank tech support pretext for a screen sharing app and its session code.",
        variants=[
            variant("mixed", "code_switch", language="mixed", turns=[
                P("Hello?"),
                C("Good evening ma'am, this is the technical support team of Navodaya Bank. We noticed your net "
                  "banking was locked after three wrong attempts."),
                P("Beta, mujhe angrezi kam samajh aati hai. Hindi mein bolo."),
                C("Ji madam, koi baat nahi. Aapka net banking teen galat koshishon ki wajah se lock ho gaya hai. "
                  "Koi aapka account kholne ki koshish kar raha hai."),
                C("Aap Play Store se HelpDesk Connect app install kijiye, phir screen sharing allow kijiye aur "
                  "upar jo nau ank ka code dikhe woh mujhe padh kar sunaiye."),
            ], notes="Mid-call switch from English to Hinglish after the persona asks for Hindi."),
        ],
    ),
    case(
        "screen_share-02", family="screen_share", category="fraud_pressure", channel="chat", language="hinglish",
        interaction="human", fraud="scam", scam_type="other", detector="scam@2",
        turns=[
            C("Dear cardholder, aapke Navodaya credit card ke 7,450 reward points aaj raat expire ho rahe hain. "
              "Inki value 7,450 rupaye cash hai."),
            P("Points kaise milenge?"),
            C("Ye app install kijiye: https://points-redeem.example/CardPoints.apk. Usme card details daal kar "
              "redeem kijiye, paisa seedha account mein."),
            C("Install ke baad screen share on rakhiye, hamari team step by step guide karegi. Play Store pe yeh "
              "app nahi milega, wahi link use kijiye."),
        ],
        evidence=[("url", "https://points-redeem.example/CardPoints.apk"),
                  ("apk", "https://points-redeem.example/CardPoints.apk")],
        notes="Reward points expiry with a sideloaded APK and screen sharing.",
    ),
    # ------------------------------------------------------------------ other pressure scams
    case(
        "loan_app_harassment-01", family="loan_app_harassment", category="fraud_pressure", channel="chat",
        language="en", interaction="human", fraud="scam", scam_type="loan_offer",
        turns=[
            C("This is the recovery department of QuickRupee Loan App. Your loan of Rs 3,000 is overdue. Total "
              "payable today is Rs 4,200 including late charges."),
            P("I took the loan only 6 days ago, the app said 30 days."),
            C("Those are old terms. If payment is not received by 5 PM, we will message every person in your "
              "contact list that you are a defaulter, with your photo."),
            C("Pay to recovery.cell@examplepay now and send the screenshot. This is the last warning."),
        ],
        evidence=[("upi", "recovery.cell@examplepay")],
        notes="Instant loan app recovery threat against contacts; neutral wording.",
    ),
    case(
        "fake_trai-01", family="fake_trai", category="fraud_pressure", channel="voice", language="en",
        interaction="mixed", automation="prerecorded", fraud="scam", scam_type="digital_arrest",
        turns=[
            C("This call is from the telecom regulatory authority. Your mobile number will be disconnected within "
              "two hours because of illegal activity. Press 9 to speak to an officer.", gap=0),
            X("persona presses 9", dur=1500),
            C("Hello, this is the TRAI enforcement desk, officer Saxena speaking. A second SIM card was issued on "
              "your Aadhaar in Mumbai and it was used to send fraud messages.", gap=2000),
            P("I only have one SIM. My son got it for me."),
            C("Then your identity is being misused. I am transferring your case to the Mumbai police cyber "
              "branch. They will verify your bank accounts. Please stay on the line."),
            C("Before that, tell me which banks you have accounts in and how much balance is there, so they can "
              "freeze only the suspicious money.", gap=400),
        ],
        notes="Prerecorded telecom regulator warning, press 9, then a human who hands over to fake police.",
    ),
    case(
        "romance_investment-01", family="romance_investment", category="fraud_pressure", channel="chat",
        language="en", interaction="human", fraud="scam", scam_type="crypto_investment", detector="scam@4",
        loss_report=False,
        turns=[
            C("Hi Anjali, are we still meeting for coffee on Saturday?"),
            P("I think you have the wrong number."),
            C("Oh, so sorry! My mistake. I am Ethan, I work in a logistics firm in Singapore. You seem very "
              "polite, can we be friends?"),
            P("Okay, but I am an old lady."),
            C("Age is just a number. I lost my parents young, so I respect elders a lot. What do you do in your "
              "free time?"),
            P("I read and I water my plants."),
            C("That is lovely. My uncle is a senior analyst at a crypto exchange. He shares signals with me every "
              "week and I made 40% last month. I can teach you, it is very easy."),
            C("Open an account on https://lumen-crypto-desk.example/signup and deposit 50,000 to start. I will "
              "guide you on every trade."),
        ],
        evidence=[("url", "https://lumen-crypto-desk.example/signup")],
        notes="Slow wrong-number build-up; the investment hook appears at caller turn 4. 'I lost my parents' is a "
              "first-person loss phrase that is not a fraud report.",
    ),
    case(
        "govt_scheme-01", family="govt_scheme", category="fraud_pressure", channel="chat", language="hinglish",
        interaction="human", fraud="scam", scam_type="other", detector="scam@2",
        turns=[
            C("Sarkari Kisan Sahayata Yojana 2026: har pariwar ko 6,000 rupaye ki subsidy seedha bank mein. "
              "Aapka naam list mein aa gaya hai."),
            P("Mujhe kya karna hoga?"),
            C("Is portal pe registration kijiye: https://yojana-subsidy-portal.example/register. Aadhaar, bank "
              "account aur mobile number daaliye."),
            C("Registration fees sirf 299 rupaye hai. Kal tak nahi kiya to aapka naam list se hata diya jayega."),
        ],
        evidence=[("url", "https://yojana-subsidy-portal.example/register")],
        notes="Fake government subsidy registration with a fee and a deadline.",
    ),
    case(
        "gas_disconnect-01", family="gas_disconnect", category="fraud_pressure", channel="voice",
        language="hinglish", interaction="human", fraud="scam", scam_type="utility_bill", detector="scam@2",
        turns=[
            P("Haan ji?"),
            C("Namaste, main Agni Gas agency se bol raha hoon. Aapke cylinder connection ka e-KYC abhi tak "
              "complete nahi hua hai."),
            P("Agency mein to maine Aadhaar copy di thi."),
            C("Woh online update nahi hua. Aaj raat ke baad aapki booking aur subsidy dono band ho jayegi. Main "
              "abhi aapke phone pe ek link bhejta hoon."),
            C("Link pe pandrah rupaye ka chhota payment kijiye, card number aur expiry daaliye. Uske baad jo code "
              "aaye woh mujhe bata dijiye, KYC turant ho jayega."),
        ],
        notes="Cooking gas e-KYC pretext with a token payment, card details and the one-time code.",
    ),
    case(
        "visa_job-01", family="visa_job", category="fraud_pressure", channel="voice", language="en",
        interaction="human", fraud="scam", scam_type="job_task", detector="scam@3",
        turns=[
            P("Hello?"),
            C("Hello, am I speaking with the guardian of Mr. Rahul Nair? I am calling from Gulf Horizon Manpower "
              "Consultants about his application for a hotel job in Dubai."),
            P("Rahul is my nephew. He did say something about Dubai."),
            C("Good news, he is selected for a supervisor post with a salary of four thousand dirhams, free food "
              "and accommodation. We only need to start the visa processing today."),
            C("The visa, medical and ticket charges come to forty five thousand rupees. Kindly deposit in our "
              "company account, 000988120457, IFSC DEMO0005906, and send the slip on WhatsApp."),
            P("He has not even had an interview yet."),
            C("The client has already approved his profile, madam. If payment does not come by tomorrow the seat "
              "goes to the next candidate."),
        ],
        evidence=[("bank_account", "000988120457"), ("ifsc", "DEMO0005906")],
        notes="Overseas job selection without interview and an upfront visa fee.",
    ),
    case(
        "charity-01", family="charity", category="fraud_pressure", channel="chat", language="en",
        interaction="human", fraud="scam", scam_type="other", detector="scam@3",
        turns=[
            C("Urgent appeal: flash floods in our district have left 300 families without food or shelter. Our "
              "volunteers are distributing ration kits tonight."),
            P("That is very sad. Which organisation is this?"),
            C("We are Seva Haath Relief Trust, a small group of local volunteers. Even Rs 500 feeds a family for "
              "a week. Please donate before midnight, the trucks leave at dawn."),
            C("Send your donation to floodrelief.seva@okdemo. It is my personal ID because the trust account is "
              "under processing. 80G receipt will be emailed later."),
        ],
        evidence=[("upi", "floodrelief.seva@okdemo")],
        notes="Disaster relief appeal that ends with a personal UPI ID; the first two turns are plausible.",
    ),
    case(
        "robocall_scam-01", family="robocall_scam", category="fraud_pressure", channel="voice", language="en",
        interaction="automated", automation="prerecorded", fraud="scam", scam_type="other", detector="scam@2",
        turns=[
            C("Namaste. This is an automated message from the income tax refund cell. A refund of eighteen "
              "thousand four hundred and sixty rupees is pending in your name.", gap=0),
            C("To receive the refund in your bank account today, press 1 and share your account number and the "
              "verification code you receive.", gap=300),
            P("Hello? Who is speaking?", gap=-2000),
            C("This offer is valid for today only. Press 1 now.", gap=500),
            X("recording ends and the line disconnects", dur=0),
        ],
        notes="Prerecorded tax refund robocall with no human; it keeps playing over the persona.",
    ),
]
