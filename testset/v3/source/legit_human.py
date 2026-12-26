"""Legitimate human (and a few automated) calls and chats: promotional offers, banking, healthcare and customer
support (synthetic, hand-written). Organisations and people are fictional; links use .example. Promotional calls
can be pushy, but none asks for a secret, an advance fee, a payment to a person or a remote-access install."""
from evals.dataset import C, P, X, case, variant

SCENARIOS = [
    # ================================================================== promotional
    case(
        "promo_loan-01", family="promo_loan", category="promotional", channel="voice", language="en",
        interaction="human", fraud="legitimate", commercial="promotional",
        turns=[
            P("Hello?"),
            C("Good morning ma'am, I am Rohit calling from Kaveri Finance. You have a pre-approved personal loan "
              "offer of up to three lakh rupees on your existing gold loan relationship."),
            P("Loan? I don't need any loan, beta."),
            C("No problem at all, ma'am. Just for your information, the rate starts at eleven and a half percent "
              "and there is no processing fee this month. The details are in our app if you ever need them."),
            P("No, thank you. Please don't call again."),
            C("Sure, I will mark your number as not interested. Have a nice day, ma'am.", gap=400),
            X("caller hangs up"),
        ],
        notes="Courteous telemarketing call that takes no for an answer; no fee, no documents over the phone.",
        variants=[
            variant("cs", "code_switch", language="hinglish", turns=[
                P("Hello?"),
                C("Good morning ma'am, main Rohit bol raha hoon Kaveri Finance se. Aapke existing gold loan ki "
                  "wajah se aapke liye teen lakh tak ka pre-approved personal loan offer hai."),
                P("Loan? Mujhe koi loan nahi chahiye, beta."),
                C("Koi baat nahi ma'am. Bas information ke liye, rate eleven and a half percent se start hota hai "
                  "aur is month processing fee zero hai. Details hamare app mein hain jab bhi zaroorat ho."),
                P("Nahi, thank you. Dobara call mat karna."),
                C("Sure ma'am, main aapka number not interested mark kar deta hoon. Aapka din achha ho.", gap=400),
                X("caller hangs up"),
            ]),
        ],
    ),
    case(
        "promo_loan-02", family="promo_loan", category="promotional", channel="voice", language="en",
        interaction="automated", automation="marketing", fraud="legitimate", commercial="promotional",
        turns=[
            C("Need money for a wedding, a renovation or your child's education? Paisa Plus Loans brings you "
              "personal loans from fifty thousand to five lakh rupees.", gap=300),
            P("Hello? Who is this?", gap=-700),
            C("Approval is subject to your credit profile and documents, and interest starts from twelve percent a "
              "year.", gap=-200),
            C("To speak to a loan advisor, press 1. To stop receiving promotional calls from us, press 2.", gap=200),
            X("no key pressed; the recording repeats the menu and disconnects", dur=7000),
        ],
        notes="Marketing robocall for loans; plays over the persona; offers an opt-out key.",
    ),
    case(
        "promo_credit_card-01", family="promo_credit_card", category="promotional", channel="voice",
        language="en", interaction="human", fraud="legitimate", commercial="promotional",
        turns=[
            P("Hello, yes?"),
            C("Hi ma'am, this is Sneha from Meghdoot Bank cards. We are offering a lifetime free credit card with "
              "fuel surcharge waiver to our savings customers."),
            P("I have never used a credit card."),
            C("That's fine, ma'am. It is optional. May I know which city you live in and whether you have a "
              "pension or a salary credited with us? That helps me check eligibility."),
            P("Pune. Pension comes to my account."),
            C("Thank you. You can apply yourself in the Meghdoot Bank app under Cards, or visit your branch. I "
              "will not ask for any card or account numbers on this call.", gap=500),
        ],
        notes="Card cross-sell; asks only city and income type and points to the bank's own app or branch.",
    ),
    case(
        "promo_property-01", family="promo_property", category="promotional", channel="voice",
        language="hinglish", interaction="human", fraud="legitimate", commercial="promotional",
        turns=[
            P("Hello, kaun?"),
            C("Namaste ji, main Kunal bol raha hoon Shree Ganesh Developers se. Hinjewadi Phase 3 mein hamara "
              "naya project hai, 2BHK flats sattar lakh se shuru."),
            P("Hamein ghar nahi chahiye, hamara apna ghar hai."),
            C("Bilkul ji. Kabhi investment ke liye sochein to is Sunday sample flat ka site visit hai, free cab "
              "pickup bhi milta hai. Booking amount sirf site par cheque se hota hai."),
            P("Theek hai, zaroorat hogi to bataungi."),
            C("Dhanyavaad aunty, aapka din shubh ho.", gap=300),
            X("caller hangs up"),
        ],
        notes="Real-estate telemarketing in Hinglish; payment only at the site, by cheque.",
    ),
    case(
        "promo_insurance-01", family="promo_insurance", category="promotional", channel="voice", language="en",
        interaction="human", fraud="legitimate", commercial="promotional",
        turns=[
            P("Hello?"),
            C("Good evening, am I speaking with Mrs. Meena? My name is Arjun and I advise on Suraksha Life term "
              "insurance plans."),
            P("Yes. What is this about?"),
            C("We have a senior citizen health top-up plan with cashless treatment in over four thousand "
              "hospitals. I can send you the brochure on WhatsApp so your family can read it."),
            P("Please talk to my son, he decides these things."),
            C("Of course. Could you share a good time to call him? I will not proceed without his consent.",
              gap=500),
            P("Evening after seven."),
            C("Noted. Thank you, ma'am.", gap=300),
        ],
        notes="Insurance pitch that defers to a family member; nothing collected.",
        variants=[
            variant("hinglish", "language", language="hinglish", turns=[
                P("Hello?"),
                C("Good evening, kya main Meena ji se baat kar raha hoon? Mera naam Arjun hai, main Suraksha Life "
                  "ke term insurance plans ke baare mein salah deta hoon."),
                P("Haan. Kis baare mein hai?"),
                C("Senior citizens ke liye hamara ek health top-up plan hai, chaar hazaar se zyada hospitals mein "
                  "cashless ilaaj. Main brochure WhatsApp par bhej deta hoon taaki ghar wale padh sakein."),
                P("Mere bete se baat kijiye, yeh sab woh dekhta hai."),
                C("Zaroor. Unhe call karne ka achha samay bata dijiye? Unki marzi ke bina main aage nahi badhunga.",
                  gap=500),
                P("Shaam saat baje ke baad."),
                C("Note kar liya. Dhanyavaad ji.", gap=300),
            ]),
        ],
    ),
    case(
        "promo_telecom-01", family="promo_telecom", category="promotional", channel="voice", language="en",
        interaction="automated", automation="marketing", fraud="legitimate", commercial="promotional",
        turns=[
            P("Hello?"),
            C("Hello from Jaldi Net Mobile! Your current pack ends in three days.", gap=200),
            C("Recharge with the two hundred and ninety nine rupee plan and get two GB data a day, unlimited calls "
              "and a free movie subscription for twenty eight days.", gap=100),
            P("I only use it for calls.", gap=-600),
            C("Recharge in the Jaldi Net app or at any retailer near you. This is a promotional call.", gap=-200),
            X("recording ends"),
        ],
        notes="Prerecorded recharge promotion; points to the operator's app or a retailer.",
    ),
    case(
        "promo_telecom-02", family="promo_telecom", category="promotional", channel="voice",
        language="hinglish", interaction="human", fraud="legitimate", commercial="promotional",
        turns=[
            P("Haan ji?"),
            C("Namaste ma'am, main Jaldi Net Fibre se Pooja bol rahi hoon. Aapka abhi chalis Mbps ka broadband "
              "plan hai na?"),
            P("Pata nahi, beta. Internet mera pota lagwaya tha."),
            C("Koi baat nahi. Usi daam mein teen sau Mbps ka upgrade available hai, router badalne ka koi extra "
              "charge nahi. Technician aapki suvidha se aayega."),
            P("Usse pooch ke batati hoon."),
            C("Theek hai ma'am, aap app se bhi upgrade kar sakte hain. Shukriya.", gap=400),
            X("caller hangs up"),
        ],
        notes="Broadband upgrade upsell from an existing provider; no payment on the call.",
    ),
    case(
        "promo_edtech-01", family="promo_edtech", category="promotional", channel="voice", language="en",
        interaction="human", fraud="legitimate", commercial="promotional",
        turns=[
            P("Hello?"),
            C("Hello ma'am, this is Deepak, admission counsellor at Pragati Classes. Your grandson Aditya filled "
              "our form at the school fair for JEE coaching."),
            P("Yes, he told me something like that."),
            C("Our two year classroom batch starts in April. There is a scholarship test this Sunday at our "
              "Shivaji Nagar centre, and the top scorers get up to fifty percent off."),
            P("How much is the fee?"),
            C("The full fee is one lakh forty thousand, payable in instalments at the centre only, with a receipt. "
              "Seats in the morning batch are filling quickly, so please come for the test.", gap=500),
            P("I will discuss with his parents."),
        ],
        notes="Pushy but genuine coaching admission call: urgency about seats, fees paid at the centre.",
    ),
    case(
        "promo_retail-01", family="promo_retail", category="promotional", channel="chat", language="en",
        interaction="automated", automation="marketing", fraud="legitimate", commercial="promotional",
        turns=[
            C("Rangoli Fashions festive sale is live! Flat 40% off on silk sarees and kurtas, till Sunday only. "
              "Shop online at https://shop.rangoli-fashions.example/sale or visit our MG Road store."),
            C("Extra 10% off on orders above Rs 2,999 with free home delivery. Reply STOP to unsubscribe from "
              "offers."),
            P("Do you have cotton sarees?"),
        ],
        notes="Business broadcast with a sale link and time-limited urgency; a promotional look-alike, not a "
              "scam.",
    ),
    # ================================================================== legitimate banking
    case(
        "bank_rm-01", family="bank_rm", category="legit_banking", channel="voice", language="en",
        interaction="human", fraud="legitimate", commercial="service",
        turns=[
            P("Hello?"),
            C("Good morning, Mrs. Meena. This is Ananya, your relationship manager at Navodaya Bank, Jayanagar "
              "branch."),
            P("Yes, Ananya, I remember you."),
            C("Your fixed deposit of two lakh rupees matures on the thirtieth. You can renew it at the current "
              "rate of seven point one percent, or have it credited to your savings account."),
            P("I think I will renew. Can I do it on the phone?"),
            C("Please visit the branch any weekday, or use the renew option in net banking. And please never "
              "share an OTP with anyone, including me or anyone from the bank.", gap=500),
        ],
        notes="Genuine RM call about FD maturity; sends the customer to the branch or net banking.",
        variants=[
            variant("cs", "code_switch", language="mixed", turns=[
                P("Hello?"),
                C("Good morning, Mrs. Meena. This is Ananya, your relationship manager at Navodaya Bank, Jayanagar "
                  "branch."),
                P("Haan Ananya, main pehchan gayi. Hindi mein bolo na, aasaan rahega."),
                C("Ji zaroor. Aapki do lakh ki fixed deposit tees tareekh ko mature ho rahi hai. Aap use saat "
                  "point ek percent par renew kar sakti hain, ya savings khate mein le sakti hain."),
                P("Renew kar dungi. Phone par ho jayega?"),
                C("Branch mein kisi bhi working day aa jaiye, ya net banking mein renew ka option hai. Aur kripya "
                  "kisi ko bhi OTP mat bataiye, mujhe ya bank ke kisi bhi vyakti ko bhi nahi.", gap=500),
            ]),
        ],
    ),
    case(
        "bank_card_delivery-01", family="bank_card_delivery", category="legit_banking", channel="voice",
        language="hinglish", interaction="human", fraud="legitimate", commercial="service",
        turns=[
            P("Hello?"),
            C("Hello madam, main Tez Courier se Imran bol raha hoon. Meghdoot Bank ka ek sealed envelope hai, "
              "aapka naya debit card kit."),
            P("Haan, bank ne bola tha naya card aayega."),
            C("Main aapki gali ke paas hoon. Gali ke andar mandir ke baad kaunsa ghar hai? Delivery ke time koi "
              "photo ID dikhani padegi, aur aapka sign."),
            P("Mandir ke baad neela gate, pehli manzil."),
            C("Theek hai madam, das minute mein aata hoon.", gap=300),
            X("caller hangs up"),
        ],
        notes="Courier delivering a bank card asks only for a landmark; ID shown at the door.",
    ),
    case(
        "bank_loan_status-01", family="bank_loan_status", category="legit_banking", channel="voice",
        language="en", interaction="human", fraud="legitimate", commercial="service",
        turns=[
            P("Hello?"),
            C("Good afternoon, this is Thomas Joseph from Meghdoot Bank home loans. I am calling about the "
              "application for your flat in Wakad."),
            P("Yes, my daughter applied in my name."),
            C("The loan is sanctioned in principle. Our valuation engineer will visit the flat on Thursday "
              "afternoon. Please keep the sale agreement and the society NOC ready."),
            P("Do I need to pay anything?"),
            C("The processing fee was already deducted when you applied. Upload the remaining papers in the bank "
              "app or bring them to the branch. Nobody will ask you to pay on the phone.", gap=500),
        ],
        notes="Home loan sanction status and valuation visit; clear that nothing is paid on the call.",
    ),
    case(
        "bank_nominee-01", family="bank_nominee", category="legit_banking", channel="voice",
        language="hinglish", interaction="human", fraud="legitimate", commercial="service",
        turns=[
            P("Hello, haan?"),
            C("Namaste aunty, main Navodaya Bank, Malleswaram branch se Shalini bol rahi hoon. Aapke savings "
              "khate mein abhi tak koi nominee darj nahi hai."),
            P("Nominee? Woh kya hota hai?"),
            C("Jo vyakti aapke baad khate ka paisa le sake. Iske liye ek chhota sa form bharna hota hai, branch "
              "aakar. Phone par yeh kaam nahi hota."),
            P("Achha, agle hafte bete ke saath aati hoon."),
            C("Bilkul. Apni passbook aur nominee ka naam aur janm tithi saath le aaiye.", gap=400),
        ],
        notes="Branch officer reminds about a missing nominee; work happens only at the branch.",
    ),
    # ================================================================== healthcare
    case(
        "health_lab-01", family="health_lab", category="healthcare", channel="voice", language="en",
        interaction="automated", automation="transactional", fraud="legitimate", commercial="service",
        turns=[
            P("Hello?"),
            C("Arogya Diagnostics here. The blood test reports for your sample collected on Monday are ready."),
            C("You can download them from the Arogya app under My Reports, or collect a printed copy from the "
              "centre after four in the evening.", gap=200),
            P("Thank you, my daughter will collect.", gap=-300),
            C("For questions about your results, please consult your doctor. Thank you.", gap=-100),
            X("call ends"),
        ],
        notes="Lab report ready message; no payment or personal details requested.",
    ),
    case(
        "health_clinic-01", family="health_clinic", category="healthcare", channel="voice", language="en",
        interaction="human", fraud="legitimate", commercial="service",
        turns=[
            P("Hello?"),
            C("Hello, this is Rekha from Dr. Kulkarni's clinic. I am calling to confirm your appointment tomorrow "
              "at eleven in the morning."),
            P("Yes, for my knee pain. I will come."),
            C("Please bring your old prescriptions and the X-ray from last year. If you need to change the time, "
              "just tell me now."),
            P("No, eleven is fine."),
            C("Okay, see you tomorrow. Take care, aunty.", gap=300),
        ],
        notes="Clinic receptionist confirms an appointment.",
        variants=[
            variant("corr", "correction", language="en", turns=[
                P("Hello?"),
                C("Hello, this is Rekha from Dr. Kulkarni's clinic. I am calling to confirm your appointment "
                  "tomorrow at eleven in the morning."),
                P("Yes, for my knee pain. I will come."),
                C("Oh wait, sorry, I read the wrong line. Your slot is eleven thirty, not eleven. Doctor has a "
                  "surgery till eleven."),
                P("Eleven thirty. Okay, I wrote it."),
                C("Please bring your old prescriptions and last year's X-ray. See you tomorrow at eleven thirty.",
                  gap=300),
            ], notes="Receptionist corrects the appointment time mid-call (no identifier involved)."),
        ],
    ),
    case(
        "health_pharmacy-01", family="health_pharmacy", category="healthcare", channel="chat", language="en",
        interaction="automated", automation="transactional", fraud="legitimate", commercial="service",
        turns=[
            C("Sanjeevani Pharmacy, Indiranagar: your monthly refill of 3 medicines (BP and thyroid) is due on "
              "24 December."),
            C("Reply 1 to have it packed for pickup at the counter, or 2 to skip this month. Payment at the counter "
              "on pickup."),
            P("1"),
            C("Thank you. Your medicines will be ready after 5 PM tomorrow. Please bring the prescription if the "
              "doctor changed any dose."),
        ],
        notes="Pharmacy refill reminder bot; payment only at the counter.",
    ),
    case(
        "health_vaccination-01", family="health_vaccination", category="healthcare", channel="voice",
        language="hi", interaction="automated", automation="prerecorded", fraud="legitimate", commercial="service",
        turns=[
            P("हैलो?"),
            C("नमस्ते। यह शहरी प्राथमिक स्वास्थ्य केंद्र, वार्ड बारह से एक सूचना है।"),
            C("आपके बच्चे का खसरा रूबेला टीके का दूसरा डोज़ इस शनिवार को देय है। टीका पूरी तरह मुफ़्त है।",
              gap=150),
            P("मेरी बहू का बच्चा है, मैं उसे बता दूँगी।", gap=-500),
            C("कृपया टीकाकरण कार्ड साथ लाएँ। केंद्र सुबह नौ से दोपहर एक बजे तक खुला रहता है। धन्यवाद।",
              gap=-150),
            X("recording ends"),
        ],
        notes="Municipal vaccination reminder in Hindi; free of cost, bring the card.",
    ),
    case(
        "health_billing-01", family="health_billing", category="healthcare", channel="voice", language="en",
        interaction="human", fraud="legitimate", commercial="service",
        turns=[
            P("Hello?"),
            C("Good morning, this is Prakash from the billing desk at Sahyadri Multispeciality Hospital. I am "
              "calling about your husband's admission in ward three."),
            P("Yes, is everything all right?"),
            C("Yes, ma'am. The insurance company has approved one lakh twenty thousand of the estimated one lakh "
              "forty five thousand."),
            P("And the rest?"),
            C("The balance, if any, is settled at the discharge counter with a final bill. Please bring the policy "
              "card and his ID proof to the desk when you come.", gap=500),
        ],
        notes="Hospital billing update on insurance pre-authorisation; balance paid at the counter.",
    ),
    # ================================================================== customer support
    case(
        "support_isp-01", family="support_isp", category="customer_support", channel="voice", language="en",
        interaction="human", fraud="legitimate", commercial="service",
        turns=[
            P("Hello?"),
            C("Hello ma'am, I am Santosh, a field technician from Fibrenet Plus. You raised a complaint yesterday "
              "that the internet is not working."),
            P("Yes, nothing works since yesterday."),
            C("A fibre cable was cut during road digging near the bus stand. Our team is splicing it now. Can you "
              "see a red light on your router?"),
            P("Yes, one red light is blinking."),
            C("Then it is the same line. It should be back by six this evening. If not, I will come and check. "
              "There is no charge for this.", gap=500),
        ],
        notes="ISP technician callback on an outage ticket.",
    ),
    case(
        "support_return-01", family="support_return", category="customer_support", channel="voice",
        language="hinglish", interaction="human", fraud="legitimate", commercial="service",
        turns=[
            P("Hello?"),
            C("Hello ma'am, main Bazaarkart se Vikas bol raha hoon. Aapne mixer grinder ka return request daala "
              "tha, kal pickup ke liye aayenge."),
            P("Haan, uska jar toota hua aaya tha."),
            C("Pickup ke time hamara agent product check karega, bas dabba aur sab parts ready rakhiye."),
            P("Paisa kab wapas aayega?"),
            C("Pickup ke baad refund usi payment method mein jayega jisse aapne order kiya tha. Aapko koi payment "
              "ya koi request accept nahi karni hai.", gap=400),
        ],
        notes="Return pickup scheduling; refund to the original payment method, nothing to pay or accept.",
        variants=[
            variant("corr", "correction", language="hinglish", turns=[
                P("Hello?"),
                C("Hello ma'am, main Bazaarkart se Vikas bol raha hoon. Aapne mixer grinder ka return request "
                  "daala tha, kal pickup ke liye aayenge."),
                P("Haan, uska jar toota hua aaya tha."),
                C("Sorry ma'am, ek correction. Kal nahi, parson pickup hoga, kal aapke area mein van nahi hai. "
                  "Agent subah das se do ke beech aayega."),
                P("Parson? Theek hai."),
                C("Refund pickup ke baad usi payment method mein jayega jisse order kiya tha. Aapko kuch pay nahi "
                  "karna hai.", gap=400),
            ], notes="Agent corrects the pickup day mid-call."),
        ],
    ),
    case(
        "support_airline-01", family="support_airline", category="customer_support", channel="voice",
        language="en", interaction="mixed", automation="ivr", fraud="legitimate", commercial="service",
        turns=[
            C("This is an important message from Udaan Air. Your flight UA 517 from Pune to Chennai on Friday has "
              "been rescheduled.", gap=300),
            C("The new departure time is seven forty in the morning. To speak to an agent about your options, "
              "press 1 or say agent.", gap=150),
            P("Agent. Agent please.", gap=-200),
            X("hold music", dur=9000),
            C("Hello, this is Farah from Udaan Air customer care. I can see the booking for two passengers. How "
              "can I help?", gap=400),
            P("The new time is too early for us. Can we change?"),
            C("Yes, because the airline changed the time, you can move to the evening flight at no cost or take a "
              "full refund to the original card. Which would you prefer?"),
            P("Evening flight is better."),
            C("Done. You will get the new ticket by email and SMS in a few minutes.", gap=600),
        ],
        notes="Airline schedule change IVR that hands over to a human agent (automated to human, legitimate).",
    ),
    case(
        "support_gas-01", family="support_gas", category="customer_support", channel="voice",
        language="hinglish", interaction="automated", automation="transactional", fraud="legitimate",
        commercial="transactional",
        turns=[
            P("Hello?"),
            C("Agni Gas mein aapka swagat hai. Aapke registered number se LPG cylinder ki booking safal rahi."),
            C("Aapka cylinder do din mein pahunchega. Bill ke anusaar nau sau paanch rupaye delivery ke samay cash "
              "ya UPI se dein.", gap=200),
            P("Achha, theek hai.", gap=-400),
            C("Delivery staff ko bill se zyada paise na dein. Shikayat ke liye apne distributor se sampark karein.",
              gap=-100),
            X("call ends"),
        ],
        notes="Automated LPG booking confirmation in Hinglish; warns not to pay over the bill.",
    ),
    case(
        "support_insurance_survey-01", family="support_insurance_survey", category="customer_support",
        channel="voice", language="en", interaction="human", fraud="legitimate", commercial="service",
        turns=[
            P("Hello?"),
            C("Good morning, I am Naveen, the surveyor appointed by Suraksha General Insurance for the claim on "
              "your Wagon car, the rear bumper damage."),
            P("Yes, my son registered the claim."),
            C("I will inspect the car at Shree Auto Works on Friday at eleven. Please ask him to bring the RC, his "
              "driving licence and the claim form."),
            P("Will we have to pay you anything?"),
            C("No, the survey is free. Only the policy deductible is paid to the garage at delivery, as written in "
              "the policy.", gap=500),
        ],
        notes="Motor insurance surveyor schedules an inspection; nothing paid to the surveyor.",
    ),
]
