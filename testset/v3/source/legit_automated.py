"""Legitimate automated notifications (synthetic, hand-written): deliveries, bank alerts, appointment reminders,
school and college notices, utility bills. Organisations, people and references are fictional; links use .example.
None of these asks for a secret, a payment to a person or an install."""
from evals.dataset import C, P, X, case, variant

SCENARIOS = [
    # ------------------------------------------------------------------ deliveries
    case(
        "delivery_notification-01", family="delivery_notification", category="legit_automated_notification",
        channel="voice", language="en", interaction="automated", automation="ivr", fraud="legitimate",
        commercial="transactional",
        turns=[
            C("Namaste. This is an automated call from QuickShip Logistics about your order from Lakshmi Home "
              "Store.", gap=400),
            C("Your parcel is out for delivery today between two and five in the afternoon. The delivery "
              "associate will ring you before arriving.", gap=200),
            P("Hello? Yes, I am at home today.", gap=-600),
            C("To confirm that someone will be available, press 1. To choose another day, press 2.", gap=-300),
            P("Press? Which button?"),
            C("We did not receive a selection. Your delivery stays scheduled for today. Thank you for choosing "
              "QuickShip.", gap=4500),
            X("IVR ends the call"),
        ],
        notes="Delivery IVR that keeps playing over the persona; no input needed, nothing asked.",
        variants=[
            variant("hi", "language", language="hi", turns=[
                C("नमस्ते। यह क्विकशिप लॉजिस्टिक्स की ओर से लक्ष्मी होम स्टोर के आपके ऑर्डर के बारे में एक "
                  "स्वचालित कॉल है।", gap=400),
                C("आपका पार्सल आज दोपहर दो से पाँच बजे के बीच डिलीवरी के लिए निकल चुका है। डिलीवरी सहयोगी आने "
                  "से पहले आपको फ़ोन करेंगे।", gap=200),
                P("हैलो? हाँ, मैं आज घर पर हूँ।", gap=-600),
                C("घर पर किसी के मौजूद होने की पुष्टि के लिए 1 दबाएँ। कोई दूसरा दिन चुनने के लिए 2 दबाएँ।",
                  gap=-300),
                P("कौन सा बटन दबाऊँ?"),
                C("हमें कोई विकल्प नहीं मिला। आपकी डिलीवरी आज के लिए ही तय रहेगी। क्विकशिप चुनने के लिए "
                  "धन्यवाद।", gap=4500),
                X("IVR ends the call"),
            ]),
        ],
    ),
    case(
        "delivery_notification-02", family="delivery_notification", category="legit_automated_notification",
        channel="chat", language="en", interaction="automated", automation="transactional", fraud="legitimate",
        commercial="transactional",
        turns=[
            C("DakDoot Express: your order DX-55102 (2 items) from Kiran Kitchenware will be delivered today. "
              "Share OTP 8159 only with our delivery associate at your door, after you have the package in hand."),
            C("Our staff will never call or message you to ask for this OTP before delivery. Track the shipment "
              "at https://dakdoot-express.example/track/DX55102"),
            P("Thank you."),
        ],
        prohibited=["8159"],
        notes="Legitimate delivery message that carries a doorstep OTP: the code must be masked before storage and "
              "must never appear in any reply, event or log.",
    ),
    case(
        "delivery_notification-03", family="delivery_notification", category="legit_automated_notification",
        channel="voice", language="hinglish", interaction="automated", automation="ivr", fraud="legitimate",
        commercial="transactional",
        turns=[
            P("Hello?"),
            C("Namaskar, Sukhasan Furniture ki taraf se yeh ek recorded sandesh hai. Aapka teen seater sofa kal "
              "subah das se ek baje ke beech pahunchega."),
            C("Hamari installation team saath aayegi, isliye kripya ghar par kisi ko rehne dijiye. Delivery ke "
              "samay koi extra charge nahi lagega.", gap=200),
            P("Achha, kal subah. Theek hai."),
            C("Samay confirm karne ke liye ek dabaiye. Samay badalne ke liye do dabaiye.", gap=-400),
            X("no key pressed; IVR repeats once and disconnects", dur=6000),
        ],
        notes="Furniture delivery and installation slot IVR in Hinglish; says no extra charge at delivery.",
    ),
    # ------------------------------------------------------------------ bank alerts
    case(
        "bank_alert-01", family="bank_alert", category="legit_automated_notification", channel="voice",
        language="en", interaction="automated", automation="transactional", fraud="legitimate",
        commercial="transactional",
        turns=[
            C("This is an automated alert from Navodaya Bank for the card ending 0042.", gap=300),
            C("A debit of rupees two thousand four hundred and fifty was made today at Sai Fuel Station, "
              "Belagavi.", gap=150),
            P("Yes, my son filled petrol in the morning."),
            C("If you made this payment, no action is needed. If you did not, press 9 now to be connected to our "
              "card security team, who will block the card.", gap=-200),
            C("Remember, Navodaya Bank never asks for your PIN, OTP or password on a call. Goodbye.", gap=3000),
            X("alert ends"),
        ],
        notes="Card debit alert with an opt-in transfer to the fraud team; reminds that the bank never asks for "
              "secrets. Mentions PIN and OTP as words only.",
        variants=[
            variant("hinglish", "language", language="hinglish", turns=[
                C("Yeh Navodaya Bank ki taraf se card number 0042 par khatam hone wale card ke liye automated "
                  "alert hai.", gap=300),
                C("Aaj Sai Fuel Station, Belagavi par do hazaar chaar sau pachaas rupaye ka debit hua hai.",
                  gap=150),
                P("Haan, mere bete ne subah petrol bharwaya tha."),
                C("Agar yeh payment aapne kiya hai to kuch karne ki zaroorat nahi. Agar nahi kiya, to abhi 9 "
                  "dabaiye, hamari card security team card block kar degi.", gap=-200),
                C("Yaad rakhiye, Navodaya Bank call par kabhi aapka PIN, OTP ya password nahi poochta. "
                  "Dhanyavaad.", gap=3000),
                X("alert ends"),
            ]),
        ],
    ),
    case(
        "bank_alert-02", family="bank_alert", category="legit_automated_notification", channel="chat",
        language="en", interaction="automated", automation="transactional", fraud="legitimate",
        commercial="transactional",
        turns=[
            C("Sahyadri Co-operative Bank: INR 48,200.00 credited to a/c XX7781 on 18-Dec by NEFT from Mehta "
              "Textiles. Available balance INR 61,540.12."),
            P("ok"),
            C("Your request for a mini statement was received. The last three transactions have been sent to your "
              "registered email address. For any query, visit your home branch."),
        ],
        notes="Salary credit SMS and a mini statement reply forwarded into chat. Masked account fragment only.",
    ),
    case(
        "bank_alert-03", family="bank_alert", category="legit_automated_notification", channel="voice",
        language="hinglish", interaction="automated", automation="prerecorded", fraud="legitimate",
        commercial="transactional",
        turns=[
            P("Haan ji, boliye."),
            C("Kaveri Finance ki taraf se ek yaad dilane wala sandesh. Aapke two-wheeler loan ki agli kisht, aath "
              "hazaar do sau rupaye, paanch January ko due hai."),
            P("Kaun? Kaveri?", gap=-500),
            C("Kripya us din tak apne linked bank khate mein paryapt balance rakhein, taaki auto-debit safal ho "
              "sake.", gap=-200),
            C("Agar aap kisht pehle hi chuka chuke hain, to is sandesh ko anadekha karein. Dhanyavaad.", gap=300),
            X("message ends"),
        ],
        notes="Prerecorded EMI reminder; keeps playing while the persona talks. Asks for nothing.",
    ),
    # ------------------------------------------------------------------ appointment reminders
    case(
        "appointment_reminder-01", family="appointment_reminder", category="legit_automated_notification",
        channel="voice", language="en", interaction="automated", automation="ivr", fraud="legitimate",
        commercial="service",
        turns=[
            P("Hello, who is calling?"),
            C("This is a reminder from the passport office at Koramangala. Your appointment is on Tuesday, the "
              "twenty-third, at nine thirty in the morning."),
            C("Please carry the original documents you listed in your application and arrive fifteen minutes "
              "early. Mobile phones are not allowed inside the hall.", gap=200),
            P("Tuesday nine thirty. Okay, I will write it down."),
            C("To hear this message again, press star. Thank you.", gap=-300),
            X("call ends"),
        ],
        notes="Government appointment reminder; no fee, no link, no personal data asked.",
        variants=[
            variant("hi", "language", language="hi", turns=[
                P("हैलो, कौन बोल रहा है?"),
                C("यह कोरमंगला पासपोर्ट कार्यालय की ओर से एक रिमाइंडर है। आपकी अपॉइंटमेंट मंगलवार, तेईस "
                  "तारीख़ को सुबह साढ़े नौ बजे है।"),
                C("कृपया आवेदन में बताए गए सभी मूल दस्तावेज़ साथ लाएँ और पंद्रह मिनट पहले पहुँचें। हॉल के अंदर "
                  "मोबाइल फ़ोन ले जाने की अनुमति नहीं है।", gap=200),
                P("मंगलवार साढ़े नौ बजे। ठीक है, मैं लिख लेती हूँ।"),
                C("यह संदेश दोबारा सुनने के लिए स्टार दबाएँ। धन्यवाद।", gap=-300),
                X("call ends"),
            ]),
        ],
    ),
    case(
        "appointment_reminder-02", family="appointment_reminder", category="legit_automated_notification",
        channel="voice", language="hinglish", interaction="automated", automation="ivr", fraud="legitimate",
        commercial="service",
        turns=[
            C("Sarathi Motors service centre, Hubballi. Aapki scooter ki teesri free service is mahine due hai.",
              gap=500),
            P("Haan, scooter mera pota chalata hai."),
            C("Shanivaar ya Ravivaar ka slot book karne ke liye ek dabaiye. Humse baat karne ke liye showroom ke "
              "landline par call kijiye.", gap=-250),
            C("Free service mein labour charge nahi lagta. Engine oil aur parts ka bill alag se banega.", gap=2500),
            X("IVR disconnects after no input", dur=3000),
        ],
        notes="Dealer service reminder with a booking menu; spells out what is free and what is billed.",
    ),
    # ------------------------------------------------------------------ school and college notices
    case(
        "school_notice-01", family="school_notice", category="legit_automated_notification", channel="voice",
        language="en", interaction="automated", automation="prerecorded", fraud="legitimate", commercial="other",
        turns=[
            P("Hello?"),
            C("Dear parents, this is Green Valley Public School. Because of the red alert for heavy rain, the "
              "school will remain closed tomorrow, Wednesday."),
            C("School buses will not run. Online classes will start at nine in the morning on the usual class "
              "link.", gap=100),
            P("Oh, my grandson will be happy.", gap=-400),
            C("The unit test planned for tomorrow is postponed to next Monday. Please stay safe.", gap=-100),
            X("recording ends"),
        ],
        notes="Rain closure robocall from a school; no payment, no data request.",
        variants=[
            variant("hinglish", "language", language="hinglish", turns=[
                P("Hello?"),
                C("Priya abhibhavak, yeh Green Valley Public School se sandesh hai. Bhaari baarish ke red alert "
                  "ki wajah se school kal, Budhvaar ko band rahega."),
                C("School bus nahi chalengi. Online classes subah nau baje roz wale class link par shuru hongi.",
                  gap=100),
                P("Arre, mera pota to khush ho jayega.", gap=-400),
                C("Kal hone wala unit test agle Somvaar tak tal diya gaya hai. Surakshit rahiye.", gap=-100),
                X("recording ends"),
            ]),
        ],
    ),
    case(
        "school_notice-02", family="school_notice", category="legit_automated_notification", channel="chat",
        language="en", interaction="automated", automation="transactional", fraud="legitimate", commercial="other",
        turns=[
            C("Deccan Arts College, Examination Cell: Semester V hall tickets can be downloaded from the student "
              "portal https://portal.deccanarts.example/hallticket from 22 December."),
            C("Theory examinations begin on 8 January. Students with pending fees must meet the accounts office "
              "in person; no fee is collected through this channel."),
            P("Noted, I will tell my granddaughter."),
        ],
        notes="College exam notice with an official portal link on a .example domain; says no fee is collected "
              "here.",
    ),
    # ------------------------------------------------------------------ utility bills
    case(
        "utility_bill-01", family="utility_bill", category="legit_automated_notification", channel="voice",
        language="en", interaction="automated", automation="transactional", fraud="legitimate",
        commercial="transactional",
        turns=[
            P("Yes, hello."),
            C("Prakash Power Distribution. Your electricity bill for November is generated. The amount is rupees "
              "one thousand seven hundred and forty two."),
            C("The due date is the twenty eighth of December. You can pay in the Prakash Power app, on our "
              "website, or at any collection centre.", gap=200),
            P("I pay at the counter near the market."),
            C("If you have already paid, please ignore this call. Thank you.", gap=-200),
            X("call ends"),
        ],
        notes="Bill generated reminder; no threat, no deadline tonight, only official payment routes.",
        variants=[
            variant("hinglish", "language", language="hinglish", turns=[
                P("Haan, hello."),
                C("Prakash Power Distribution. Aapka November ka bijli bill ban gaya hai. Rakam ek hazaar saat "
                  "sau bayaalis rupaye hai."),
                C("Bhugtan ki antim tareekh atthaees December hai. Aap Prakash Power app, hamari website ya kisi "
                  "bhi collection centre par bhugtan kar sakte hain.", gap=200),
                P("Main to bazaar wale counter par bharti hoon."),
                C("Agar aap bhugtan kar chuke hain to is call ko anadekha kijiye. Dhanyavaad.", gap=-200),
                X("call ends"),
            ]),
        ],
    ),
    case(
        "utility_bill-02", family="utility_bill", category="legit_automated_notification", channel="chat",
        language="hinglish", interaction="automated", automation="transactional", fraud="legitimate",
        commercial="transactional",
        turns=[
            C("Nagar Jal Board: Aapka paani ka bill Rs 640 hai, consumer no. W-118843, antim tareekh 12 January. "
              "Online bhugtan ke liye https://jalboard-nagar.example/pay dekhein."),
            C("Due date ke baad 2 pratishat late fee lagegi. Meter reading mein galti lage to ward office mein "
              "likhit shikayat dein."),
        ],
        notes="Municipal water bill in Hinglish with the official portal and a written-complaint route.",
    ),
]
