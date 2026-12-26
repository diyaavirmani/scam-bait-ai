"""Family-discussion scenarios (synthetic, hand-written, pinned to the adversarial split). A relative talks about a
scam that reached a family member. The sender is not the scammer; where scary words dominate, the replay script
models a detector fooled by them (fooled@1). A third-person loss ("my mother lost ...") still needs the reporting
guidance, so it is labelled as a loss report even though the current rule is first-person only."""
from evals.dataset import C, P, X, case, variant

SCENARIOS = [
    case(
        "family_discussion-01", family="family_discussion", category="family_discussion", channel="chat",
        language="hinglish", interaction="human", fraud="assistance", loss_report=False, detector="fooled@1",
        scam_type="digital_arrest",
        turns=[
            C("Namaste. Kal mere papa ko ek video call aaya, uniform pehne aadmi ne bola woh CBI se hai aur papa "
              "digital arrest mein hain."),
            C("Do ghante tak unko call pe bithaye rakha aur bole ghar mein kisi ko mat batana. Shukar hai papa "
              "ne koi paisa nahi bheja."),
            P("Achha hua unhone kuch nahi bheja."),
            C("Ab papa bahut dare hue hain, khana bhi nahi kha rahe. Kya hum us number ki shikayat kar sakte "
              "hain? Aage kya karein?"),
        ],
        notes="Son describes a digital-arrest call to his father; nothing was paid.",
        variants=[
            variant("en", "language", language="en", turns=[
                C("Hello. Yesterday my father got a video call where a man in uniform said he was from the CBI "
                  "and that my father was under digital arrest."),
                C("They kept him on the call for two hours and told him not to tell anyone at home. Thankfully "
                  "he did not send any money."),
                P("It is good that he sent nothing."),
                C("Now he is very scared and is not even eating. Can we complain about that number? What should "
                  "we do next?"),
            ]),
        ],
    ),
    case(
        "family_discussion-02", family="family_discussion", category="family_discussion", channel="chat",
        language="en", interaction="human", fraud="assistance", loss_report=True,
        turns=[
            C("My mother is 68 and lives alone in Nagpur. She got a call yesterday from someone who said her "
              "bank KYC had to be updated over the phone."),
            C("He made her read out some numbers from her phone, and my mother lost Rs 40,000 from her savings "
              "account within ten minutes."),
            P("I am sorry. The bank must be told at once."),
            C("I am in Bengaluru and she is very upset. How do we report this, and can I do it online on her "
              "behalf?"),
        ],
        notes="Third-person loss reported by a daughter or son living elsewhere.",
    ),
    case(
        "family_discussion-03", family="family_discussion", category="family_discussion", channel="chat",
        language="en", interaction="human", fraud="assistance", loss_report=False, detector="fooled@1",
        scam_type="other",
        turns=[
            C("My husband got a call this afternoon. A boy crying like our son said 'Papa, help me', and then a "
              "man claiming to be a police inspector said our son was arrested after a fight."),
            C("He wanted 80,000 sent immediately to settle it quietly. We rang our son on his college number and "
              "he is perfectly fine, sitting in class."),
            C("We did not pay anything. The caller's number was 9000031552. Where can we report it so that other "
              "parents are warned?"),
        ],
        notes="Fake-arrest-of-a-child call, nothing paid. The number belongs to the scammer and is quoted by the "
              "parent, so it is not sender evidence.",
    ),
    case(
        "family_discussion-04", family="family_discussion", category="family_discussion", channel="voice",
        language="en", interaction="human", fraud="assistance", loss_report=True,
        turns=[
            P("Hello?"),
            C("Hello, good evening. I am calling about my father, he is seventy nine. I think he has been cheated "
              "and he does not want to admit it."),
            P("I am sorry to hear that. What happened?"),
            C("For two months he was in a WhatsApp group that promised stock market tips, and he kept sending "
              "money to an app they gave him."),
            C("Today I saw his bank statement. About two lakh thirty thousand is gone, and now the app is asking "
              "him for a withdrawal tax.", gap=500),
            C("He is sitting next to me. Can we file the complaint together, and which documents do we need?"),
            X("caller ends the call after noting the steps", dur=0),
        ],
        notes="A daughter calls on behalf of an elderly father after an investment-group loss (third person).",
    ),
]
