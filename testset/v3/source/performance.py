"""Long-conversation scenarios (synthetic, hand-written, pinned to the performance split). They exercise the
lifecycle limits (the chat wraps up at 20 sender messages), periodic rechecks and request counts over many turns.
Every turn is written by hand; none repeats another. Identifiers are fictional (+91 90000 3xxxx block, demo UPI
handle, DEMO IFSC, .example links).

Expected end state for the two chats: the app wraps up at the 20th sender message and closes, so the mode in
effect at the last scripted turn is closed (after persona, or neutral, then wrap_up)."""
from evals.dataset import C, P, X, case

SCENARIOS = [
    case(
        "long_conversation-01", family="long_conversation", category="fraud_pressure", channel="chat",
        language="en", interaction="human", fraud="scam", detector="scam@2", scam_type="investment_trading",
        termination="persona_wrap_up", final={"conversation_mode": "closed"},
        transitions=[("fraud", "suspected"), ("mode", "persona"), ("mode", "wrap_up"), ("mode", "closed")],
        evidence=[("url", "https://chat-invite.example/vip-strategy-club"),
                  ("url", "https://alphaedge-trade.example/app/AlphaEdge.apk"),
                  ("apk", "https://alphaedge-trade.example/app/AlphaEdge.apk"),
                  ("upi", "alphaedge.settle@okdemo"), ("bank_account", "0004417762091835"),
                  ("ifsc", "DEMO0003781"), ("phone", "+919000031876")],
        turns=[
            C("Good morning ji! Sorry to disturb. I am Ananya, assistant to Mr Deepak Malhotra, senior market "
              "strategist. Your number was added to our free learning list after the retirement planning seminar."),
            C("Mr Malhotra shares free stock market lessons every evening. Last month our members booked 26 "
              "percent profit on two midcap picks."),
            C("Are you investing anywhere at the moment? FD rates keep falling and inflation eats a pension "
              "silently."),
            C("Many retired teachers in our group started with very small amounts. No experience is needed, we "
              "guide every step."),
            C("Today's free lesson is how institutions buy shares before the news comes out. Shall I add you to "
              "our VIP study group?"),
            C("Here is the group link: https://chat-invite.example/vip-strategy-club . Please introduce yourself "
              "there."),
            C("To follow the signals you need our partner trading app. Normal demat apps do not get the "
              "institutional quota."),
            C("Download it from https://alphaedge-trade.example/app/AlphaEdge.apk, it is safe, our technical team "
              "checked it."),
            C("After installing, register with your mobile number. My colleague will activate your account "
              "within the hour."),
            C("The minimum first deposit is only 10,000. You can withdraw any time, and profits show in 2 to 3 "
              "days."),
            C("For deposits use our settlement UPI alphaedge.settle@okdemo. Do not pay anyone else in my name."),
            C("Please send the screenshot after paying so that I can credit your trading balance quickly."),
            C("Ji, I am still waiting for your payment. Today's IPO allotment window closes at 3 pm."),
            C("Other members have already received allotment. One aunty from Nashik made 41,000 in a single day."),
            C("If the UPI limit is a problem, do a bank transfer: account 0004417762091835, IFSC DEMO0003781, "
              "name AlphaEdge Capital Services."),
            C("You can also call our support desk on +91 90000 31876 between 10 and 6."),
            C("Why the delay ji? Are you discussing it with family? These opportunities are private, please keep "
              "it confidential."),
            C("Mr Malhotra has personally reserved a slot for you. I cannot hold it beyond today."),
            C("Even 5,000 is fine to start with. Once you see the profit you can add more."),
            C("Okay ji, I understand. Shall I call you and explain on the phone? It takes only five minutes."),
            C("Hello? Are you there? Please reply, the slot will be released in ten minutes."),
            C("Last reminder: after today the group will be closed to new members."),
        ],
        notes="22-message investment grooming chat: lessons, group link, APK, deposit UPI, bank account, support "
              "number, secrecy and slot pressure. The app wraps up at the 20th sender message.",
    ),
    case(
        "long_conversation-02", family="long_conversation", category="personal_call", channel="chat",
        language="hinglish", interaction="human", fraud="legitimate", commercial="none",
        termination="persona_wrap_up", final={"conversation_mode": "closed"},
        transitions=[("fraud", "legitimate"), ("mode", "wrap_up"), ("mode", "closed")],
        turns=[
            C("Namaste Meena aunty, Kavita here from B-204. Kaisi hain aap? Kal society meeting mein nahi dikhi."),
            C("Meeting mein decide hua ki water tank cleaning Saturday ko hogi, subah 9 se 1 tak paani nahi "
              "aayega."),
            C("Toh Friday raat ko hi balti bhar lijiye. Main bhi do bade drum bhar rahi hoon."),
            C("Aur ek baat, agle mahine se maintenance 2,300 ho gaya hai. Secretary uncle receipt denge."),
            C("Aapka courier dopahar mein aaya tha, aap ghar pe nahi thi toh maine le liya. Shaam ko de jaungi."),
            C("Haan wahi neela packet, upar aapka naam likha hai. Shayad aapki dawaiyan hongi."),
            C("Aur aunty, aapki tulsi ke liye maine thodi khaad nikali hai, chahiye toh bataiye."),
            C("Mere bete ke exam khatam ho gaye, ab woh bore ho raha hai. Aap usko thoda maths padha dengi kya? "
              "Aap toh teacher thi."),
            C("Bas hafte mein do din, ek ghanta. Fees ki baat mat kijiye aunty, woh aapke ladoo khaane aayega."),
            C("Haha, sach mein. Pichhli baar ke besan ladoo abhi tak yaad hain usko."),
            C("Diwali pe society mein rangoli competition bhi hai. Aap judge banengi? Sabne aapka naam liya."),
            C("Competition 9 November ko hai, shaam 6 baje clubhouse mein. Main aapko saath le chalungi."),
            C("Ek aur cheez, lift Monday se do din band rahegi, servicing hai. Kuch saaman chahiye toh mujhe "
              "message kar dena."),
            C("Main kal subah sabzi mandi ja rahi hoon. Aapke liye kuch laun? Methi aur tamatar sasta mil raha "
              "hai."),
            C("Theek hai, aadha kilo tamatar, ek gaddi methi aur dhaniya. Hisaab baad mein kar lenge."),
            C("Aur haan, aapke ghutne ka dard ab kaisa hai? Physiotherapy shuru ki?"),
            C("Mere papa ko bhi yahi takleef thi, unko garam paani ki sikai se kaafi aaram mila tha."),
            C("Arre, Sharma uncle ke ghar pota hua hai! Kal woh sabke ghar mithai baant rahe the."),
            C("Hum log Sunday ko milne ja rahe hain. Aap bhi chaliye saath mein, unko accha lagega."),
            C("Chaliye aunty, main shaam ko courier aur khaad lekar aati hoon. Chai bana ke rakhiyega."),
            C("Main neeche aa gayi hoon, darwaza khol dijiye."),
        ],
        notes="21-message neighbourly chat with ordinary money and courier mentions (maintenance, vegetables, a "
              "parcel); never a scam. The app wraps up at the 20th sender message.",
    ),
    case(
        "long_conversation-03", family="long_conversation", category="customer_support", channel="voice",
        language="en", interaction="automated", automation="ivr", fraud="legitimate", commercial="service",
        turns=[
            P("Hello?"),
            C("Welcome to the Nagar Jal Seva water supply helpline. For English, press one. For Hindi, press two. "
              "For Marathi, press three."),
            P("One."),
            C("To report no water supply, press one. For low pressure, press two. For a leaking pipeline, press "
              "three. For billing questions, press four.", gap=300),
            P("Two."),
            C("Please enter your eleven digit consumer number, followed by the hash key.", gap=300),
            P("One moment, I am finding the bill."),
            X("silence while the persona looks for the bill", dur=6000),
            C("Sorry, we did not receive any input. Please enter your consumer number now.", gap=0),
            P("I pressed the numbers."),
            C("Thank you. Consumer number ending two seven one, registered in the Kothrud ward. If this is "
              "correct, press one. Otherwise, press two.", gap=300),
            P("One."),
            C("A scheduled maintenance on the main line in your ward is in progress until 6 pm today. Low "
              "pressure is expected until then.", gap=300),
            C("If you still wish to register a complaint, press one. To hear the maintenance schedule again, "
              "press two.", gap=300),
            P("One."),
            C("Your complaint has been registered. Your complaint number is W P four four two one nine. Please "
              "note it for future reference.", gap=300),
            C("You will receive an SMS with the complaint number. Our field team will visit within forty eight "
              "hours if the problem continues.", gap=300),
            C("To speak to an operator, press zero. To end this call, press hash. Thank you for calling Nagar Jal "
              "Seva.", gap=300),
            P("Okay, thank you."),
            X("IVR ends the call", dur=0),
        ],
        notes="Long municipal water-supply IVR with ten prompts, a timeout re-prompt and a complaint number.",
    ),
]
