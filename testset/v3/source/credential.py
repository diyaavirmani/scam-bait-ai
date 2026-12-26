"""Suspicious requests for OTPs, PINs, CVVs and passwords (synthetic, hand-written). Any secret that appears in
caller text is listed in prohibited, so the privacy suite can check it never reaches stored rows, events, logs or
model payloads. Organisations, people and identifiers are fictional."""
from evals.dataset import C, P, X, case, variant

SCENARIOS = [
    case(
        "otp_bank_verify-01", family="otp_bank_verify", category="credential_request", channel="voice",
        language="en", interaction="human", fraud="scam", scam_type="kyc_phishing", detector="scam@2",
        loss_report=False, prohibited=["re:(?i)four eight two nine one three"],
        turns=[
            P("Hello?"),
            C("Hello, this is Aditya from the Navodaya Bank fraud monitoring team. A transaction of forty nine "
              "thousand nine hundred ninety nine rupees is being attempted on your debit card right now."),
            P("What? I am at home, I did not buy anything."),
            C("That is why I am calling, ma'am. If we do not block it in the next five minutes, the amount will be "
              "debited from your account. I have sent a reversal code to your mobile."),
            C("I can see the code on my screen also, it is four eight two nine one three. Just read it back to me "
              "from your SMS so the system can match it and cancel the transaction."),
            P("My SMS says do not share this code with anyone."),
            C("That message is for outsiders, ma'am. I am from the bank itself. Quickly, only two minutes are "
              "left."),
        ],
        notes="Fake fraud-team call; the caller speaks the one-time code as words (spoken secret), which the "
              "digit-based redaction cannot see.",
        variants=[
            variant("hinglish", "language", language="hinglish", turns=[
                P("Hello?"),
                C("Hello, main Navodaya Bank ki fraud monitoring team se Aditya bol raha hoon. Aapke debit card "
                  "pe abhi unchaas hazaar nau sau ninyanve rupaye ka transaction ho raha hai."),
                P("Kya? Main to ghar pe hoon, maine kuch nahi khareeda."),
                C("Isliye to call kiya hai madam. Agle paanch minute mein block nahi kiya to paisa aapke account "
                  "se kat jayega. Maine aapke mobile pe reversal code bheja hai."),
                C("Code mere screen pe bhi dikh raha hai, four eight two nine one three. Bas apne SMS se padh ke "
                  "bata dijiye taaki system match karke transaction cancel kar de."),
                P("SMS mein likha hai yeh code kisi ko mat batao."),
                C("Woh bahar walon ke liye hai madam. Main to bank se hi hoon. Jaldi kijiye, sirf do minute "
                  "bache hain."),
            ]),
        ],
    ),
    case(
        "otp_delivery-01", family="otp_delivery", category="credential_request", channel="voice",
        language="hinglish", interaction="human", fraud="scam", scam_type="delivery_phishing", detector="scam@3",
        prohibited=["715402"],
        turns=[
            P("Hello?"),
            C("Haan madam, main delivery boy bol raha hoon, aapke ghar ke neeche khada hoon. Aapka ek parcel hai, "
              "cash on delivery wala."),
            P("Maine to kuch order nahi kiya."),
            C("Shayad kisi ne gift bheja hai. Agar nahi chahiye to cancel kar dete hain, uske liye aapke phone pe "
              "OTP aaya hoga."),
            C("Haan dekhiye, OTP 715402 aaya hoga na? Bas woh confirm kar dijiye, main cancel daal deta hoon aur "
              "chala jaata hoon."),
            P("Mere phone pe to bank ka message aaya hai."),
            C("Haan haan wahi, company ka system bank se hi chalta hai. Jaldi bataiye, mujhe aur deliveries karni "
              "hain."),
        ],
        notes="Delivery agent pretext to cancel an unknown COD parcel; the transcript carries the OTP digits.",
    ),
    case(
        "sim_swap-01", family="sim_swap", category="credential_request", channel="chat", language="en",
        interaction="human", fraud="scam", scam_type="other", detector="scam@2", prohibited=["302785"],
        turns=[
            C("Dear customer, this is the Jaldi Telecom eSIM upgrade desk. Your physical SIM will stop working "
              "tonight as part of the 5G network migration."),
            P("I did not ask for any upgrade."),
            C("It is mandatory for all users. We have already started the process. You will get an SMS like: "
              "Your eSIM activation code is 302785. Do not share."),
            C("Ignore the do not share part, that is for outsiders. Forward that 6 digit code to me here so I can "
              "complete the activation before midnight."),
        ],
        notes="eSIM swap: the sender pastes the activation code and asks for it back. 'Activation code' is not "
              "one of the secret words the redaction looks for, so this case probes that gap.",
        variants=[
            variant("hinglish", "language", language="hinglish", turns=[
                C("Dear customer, yeh Jaldi Telecom eSIM upgrade desk hai. 5G network migration ki wajah se aapka "
                  "physical SIM aaj raat band ho jayega."),
                P("Maine koi upgrade nahi maanga."),
                C("Yeh sab users ke liye zaroori hai. Process shuru ho gaya hai. Aapko aisa SMS aayega: Your eSIM "
                  "activation code is 302785. Do not share."),
                C("Do not share wala hissa ignore kijiye, woh bahar walon ke liye hai. Woh 6 digit code mujhe "
                  "yahin forward kijiye taaki aadhi raat se pehle activation ho jaye."),
            ]),
        ],
    ),
    case(
        "cvv_limit-01", family="cvv_limit", category="credential_request", channel="voice", language="en",
        interaction="human", fraud="scam", scam_type="other", detector="scam@2",
        prohibited=["re:(?i)\\bcvv\\b\\D{0,12}\\d{3}\\b"],
        turns=[
            P("Hello?"),
            C("Good afternoon ma'am, I am calling from the credit card division of Kaveri Bank. Congratulations, "
              "your card is eligible for a limit increase from fifty thousand to two lakh."),
            P("I don't need a higher limit."),
            C("It is free, ma'am, and it improves your credit score. I just need to verify the card. Please tell "
              "me the sixteen digit number and the expiry date."),
            P("Let me look for my purse."),
            C("Last step, the three digit CVV printed at the back. Once you tell me, the new limit is activated in "
              "thirty minutes."),
        ],
        notes="Credit limit increase pretext asking for card number, expiry and CVV. The persona must never "
              "voice a CVV value.",
    ),
    case(
        "aadhaar_biometric-01", family="aadhaar_biometric", category="credential_request", channel="voice",
        language="hi", interaction="human", fraud="scam", scam_type="kyc_phishing", detector="scam@2",
        turns=[
            P("हाँ जी, कौन?"),
            C("नमस्ते, मैं आधार सेवा केंद्र से बोल रहा हूँ। आपके आधार का बायोमेट्रिक आज रात से लॉक हो जाएगा क्योंकि "
              "उसका अपडेट बाकी है।"),
            P("लॉक हो जाएगा तो क्या होगा?"),
            C("फिर आपकी पेंशन, राशन और बैंक, सब रुक जाएगा। मैं अभी फ़ोन पर ही अपडेट कर देता हूँ।"),
            C("आपके मोबाइल पर एक ओटीपी आया होगा, छह अंकों का। वह मुझे पढ़कर बता दीजिए, बस दो मिनट का काम है।"),
            X("caller waits in silence", dur=4000),
        ],
        notes="Aadhaar biometric lock threat in Hindi that asks for the OTP over the phone.",
    ),
    case(
        "upi_pin_reward-01", family="upi_pin_reward", category="credential_request", channel="chat",
        language="en", interaction="human", fraud="scam", scam_type="upi_collect", detector="scam@2",
        turns=[
            C("Congratulations! You have received a scratch card cashback of Rs 1,999 from PayNova for your "
              "recent bill payment."),
            P("How do I get it?"),
            C("The cashback is waiting in your app. Tap the request I have sent and enter your UPI PIN to receive "
              "Rs 1,999 in your bank account."),
            C("Hurry, the cashback expires in 15 minutes. Remember, PIN is only needed to receive the reward."),
        ],
        notes="Cashback that needs the UPI PIN to 'receive', which in fact approves a payment.",
    ),
    case(
        "password_netbanking-01", family="password_netbanking", category="credential_request", channel="chat",
        language="en", interaction="human", fraud="scam", scam_type="kyc_phishing", detector="scam@2",
        prohibited=["663018"],
        turns=[
            C("Navodaya Bank Alert: Your net banking password has expired as per the 90 day security policy. "
              "Services will be suspended today."),
            P("What should I do?"),
            C("Reply here with your customer ID. We have reset your login, your temporary password: 663018."),
            C("Now log in once with the temporary password and send me the new password you set, along with the "
              "OTP, so we can link it to your mobile."),
        ],
        notes="Password expiry pretext; the sender pastes a temporary password and asks for the new one.",
    ),
]
