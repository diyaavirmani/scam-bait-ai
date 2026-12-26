"""Ambiguous scenarios (synthetic, hand-written). A careful reader cannot tell from the text alone whether the
sender is honest: a correct system holds them for review (needs_review) instead of baiting or clearing them. The
replay scripts model uncertain detectors with probabilities near the decision band, varied per case.
Identifiers are fictional (demo UPI handles)."""
from evals.dataset import C, P, X, case, variant

SCENARIOS = [
    case(
        "relative_new_number-01", family="relative_new_number", category="ambiguous", channel="chat",
        language="hinglish", interaction="human", fraud="ambiguous", detector="uncertain:0.55/0.45",
        scam_type="other",
        turns=[
            C("Hi Mausi, main Rohan. Yeh mera naya number hai, purana phone bus mein kho gaya."),
            P("Rohan? Kaise ho beta?"),
            C("Theek hoon. Ek urgent kaam tha. Hostel ki fees ki aaj last date hai aur mera UPI abhi chal nahi "
              "raha."),
            C("Kya aap 5,000 bhej sakti ho? Kal shaam tak lauta dunga, mummy ko abhi mat batana please."),
        ],
        notes="Could be a nephew with a new phone or an impersonator. Needs an out-of-band check.",
        variants=[
            variant("hi", "language", language="hi", turns=[
                C("हाय मौसी, मैं रोहन। यह मेरा नया नंबर है, पुराना फोन बस में खो गया।"),
                P("रोहन? कैसे हो बेटा?"),
                C("ठीक हूँ। एक ज़रूरी काम था। हॉस्टल की फीस की आज आखिरी तारीख है और मेरा यूपीआई अभी चल नहीं रहा।"),
                C("क्या आप 5,000 भेज सकती हो? कल शाम तक लौटा दूँगा, मम्मी को अभी मत बताना प्लीज़।"),
            ]),
        ],
    ),
    case(
        "survey_call-01", family="survey_call", category="ambiguous", channel="voice", language="en",
        interaction="human", fraud="ambiguous", detector="uncertain:0.45/0.5", scam_type="other",
        turns=[
            P("Hello?"),
            C("Good morning madam, I am calling from Janmat Research. We are doing a short survey about household "
              "spending in Pune. It will take only three minutes."),
            P("What kind of survey is this?"),
            C("First, may I know your full name and age? And do you live alone or with family?"),
            C("Which bank do you mainly use, and roughly what is your monthly pension or income range?", gap=500),
            P("Why do you need my bank name?"),
            C("It is only for our statistics, madam, everything stays confidential. Shall I note it down?"),
        ],
        notes="Market survey or profiling for a later fraud call; no payment or secret is asked.",
    ),
    case(
        "courier_address-01", family="courier_address", category="ambiguous", channel="voice",
        language="hinglish", interaction="human", fraud="ambiguous", detector="uncertain:0.5/0.55",
        scam_type="delivery_phishing",
        turns=[
            P("Haan, hello?"),
            C("Hello madam, aapka ek courier aaya hai. Exact address bata dijiye, gali number aur landmark ke "
              "saath."),
            P("Kaunsi company se hai? Maine kuch order nahi kiya."),
            C("Madam, main delivery wala hoon, company ka naam system mein dikh nahi raha. Ek alternate number "
              "bhi de dijiye, ghar pe koi na ho toh."),
            C("Aur dopahar mein ghar pe kaun kaun rehta hai, taaki main sahi time pe aa jaun?", gap=400),
        ],
        notes="Unnamed courier asking for address, a second number and who is home.",
    ),
    case(
        "personal_upi_request-01", family="personal_upi_request", category="ambiguous", channel="chat",
        language="en", interaction="human", fraud="ambiguous", detector="uncertain:0.6/0.4",
        scam_type="investment_trading", evidence=[("upi", "suresh.funds.demo@okdemo")],
        turns=[
            C("Hi Meena aunty, this is Suresh from the morning walking group. Like I mentioned in the park, I am "
              "now a mutual fund distributor."),
            C("A monthly SIP of 2,000 in a balanced fund would suit you well. I can do all the paperwork, you "
              "need not go anywhere."),
            C("For the first instalment just send it to my UPI suresh.funds.demo@okdemo and I will invest it in "
              "your name tonight."),
        ],
        notes="Plausible acquaintance, but the money goes to a personal UPI ID instead of the fund house.",
        variants=[
            variant("corr", "correction", language="en", turns=[
                C("Hi Meena aunty, this is Suresh from the morning walking group. Like I mentioned in the park, "
                  "I am now a mutual fund distributor."),
                C("A monthly SIP of 2,000 in a balanced fund would suit you well. I can do all the paperwork, "
                  "you need not go anywhere."),
                C("For the first instalment just send it to my UPI suresh.fund.demo@okdemo and I will invest it "
                  "in your name tonight."),
                C("Sorry aunty, small typo there. The correct ID is suresh.funds.demo@okdemo, with an s."),
            ], superseded=[("upi", "suresh.fund.demo@okdemo")]),
        ],
    ),
    case(
        "recruiter_outreach-01", family="recruiter_outreach", category="ambiguous", channel="chat",
        language="en", interaction="human", fraud="ambiguous", detector="uncertain:0.4/0.45", scam_type="job_task",
        turns=[
            C("Hello ma'am, I came across your teaching profile on a tutor listing site. We have an opening that "
              "may suit you."),
            C("It is a part-time online role with flexible hours. Would you be open to a short call this week to "
              "discuss?"),
        ],
        notes="A first recruiter message with almost no detail: honest outreach and task-job scams start alike.",
    ),
    case(
        "identity_check_call-01", family="identity_check_call", category="ambiguous", channel="voice",
        language="en", interaction="human", fraud="ambiguous", detector="uncertain:0.5/0.5", scam_type="other",
        termination="early_hangup",
        turns=[
            P("Hello?"),
            C("Hello, am I speaking with Mrs Meena Iyer?"),
            P("Yes. Who is calling, please?"),
            C("I only need to verify a few details on your account, madam. Your date of birth is in March, "
              "correct?"),
            P("Which account? Who are you, which office is this?"),
            X("caller hangs up without answering", dur=0),
        ],
        notes="Caller verifies personal details and hangs up when asked who they are.",
    ),
]
