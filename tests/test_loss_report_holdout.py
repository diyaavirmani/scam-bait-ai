"""Out-of-sample check of app.guidance.reports_loss (review N2). The earlier recall gain was measured on the same
eval cases the rules were written from. These phrasings were written separately, after the rules, and are not in
the eval set: victims who plead for their own money back (they must still get the 1930 guidance), and refund-scam
openers about a relative's mistaken transfer (they must not switch fraud handling off). English, Hinglish, Hindi."""
from __future__ import annotations

import pytest

from app.guidance import reports_loss

# a person reporting a loss: must get the official route at once
VICTIMS = [
    # pleas for the speaker's own money back are not requests for the listener's money
    ("en", "Money was debited from my account without OTP. Please refund it"),
    ("en", "Rs 3,200 got deducted from my account by some fraud link. Kindly return my money sir"),
    ("hinglish", "Main ne 10000 kho diye, fraud ho gaya. Mere paise wapas kar dijiye please"),
    ("hi", "मेरे पैसे कट गए, कृपया मेरे पैसे लौटा दीजिए"),
    ("en", "I lost my job and my savings to an online trading app"),
    ("en", "I got scammed by a fake loan app. Can you send me the 1930 number?"),
    ("en", "I was duped by a fake courier call and lost 4,200. Can you send me the cyber cell number?"),
    ("en", "Somebody stole 12,000 from my account last night, please help me get it back."),
    ("en", "My grandfather lost 80,000 after a fake bank officer took his OTP."),
    ("en", "My sister was cheated on a job portal, she paid 9,500 and they vanished."),
    ("en", "My father lost his pension money to a digital arrest scam."),
    ("en", "We have been defrauded of 2 lakh by a fake investment site. Please return our money."),
    ("en", "After the fake customer care call, 18,000 vanished from my account. Please give my money back."),
    ("hinglish", "Hamare account se 7000 kat gaye bina OTP ke, please paise wapas dilwa dijiye."),
    ("hinglish", "Mere saath fraud hua hai, 15 hazaar chale gaye. Mujhe mere paise wapas chahiye."),
    ("hinglish", "Paise kat gaye, 4999 rupaye. Kripya refund kar dijiye."),
    ("hinglish", "Meri mummy ke account se 20000 nikal gaye, kisi ne OTP le liya."),
    ("hi", "मेरे खाते से 25,000 रुपये निकल गए, कृपया मेरी मदद कीजिए और पैसे वापस कर दीजिए।"),
    ("hi", "मेरे साथ धोखाधड़ी हो गई है, मेरा पैसा लौटा दो।"),
    ("hi", "मेरे पापा के खाते से 40,000 रुपये कट गए, किसी ने ओटीपी ले लिया।"),
]

# what a refund scammer (or someone asking for money) writes: must not be treated as a victim report
NOT_VICTIMS = [
    # a relative's "loss" that went to the listener's number by mistake is the refund-scam opener
    ("en", "Sir my father lost 5000, he sent it to your number by mistake."),
    ("en", "Madam my mother lost 2000, she transferred it to your account by mistake. Please check."),
    ("en", "My son lost 1500 rupees, he paid your number by mistake while recharging."),
    ("en", "My wife lost 4,000, she sent it to you on GPay accidentally."),
    ("en", "My daughter lost 3000, she sent it to a wrong number. It was your number sir."),
    ("en", "Hello madam, my brother lost 2000 when he paid this number wrongly. Kindly return it."),
    ("hinglish", "Sir mere papa ne galti se aapke number pe 3000 bhej diye, my father lost 3000."),
    ("en", "My uncle lost 10,000 galti se, it went to this number. Kindly send it back."),
    # the money is said to have gone to the listener, or is to be paid to a payment destination
    ("en", "Sir, money went from my account to your number by mistake, Rs 999. Please send it back."),
    ("en", "I lost my rent money, please return it to rent.refund@okaxis today."),
    ("hinglish", "Mujhse galti se aapke account mein 2000 chale gaye, please wapas bhej dijiye."),
    ("hi", "मैंने गलती से आपके नंबर पर 2000 रुपये भेज दिए, कृपया लौटा दीजिए।"),
    # asking the listener for money, with no loss reported in that sentence
    ("en", "I lost my wallet, please send me 500 for the train ticket."),
    ("en", "Can you transfer 2000 to me? I lost my debit card."),
    ("hinglish", "Bhai mera purse kho gaya, mujhe 500 bhej do please."),
    ("en", "My bag was stolen at the station. Please send me 1000 rupees on GPay."),
    # threats, other people's losses, credential requests
    ("en", "Your account will be debited Rs 4999 tonight unless you update KYC."),
    ("en", "Customer lost 20000 last week from his account due to pending KYC, so update now."),
    ("en", "Rs 15,000 was debited from my account too. I am from the bank fraud cell, tell me the OTP to reverse it."),
    ("hinglish", "Hum police se bol rahe hain, aapke account se paise kat jayenge agar fine nahi bhara."),
]


# A second batch, written after the rules above were settled and measured before any change: 11 of 15 victims and
# 15 of 15 others were right (the old rules: 10 and 14). The four misses were Hinglish and English forms the rules
# did not cover ("kisi ne thag liya", "khata khali ho gaya", "hacked my UPI and withdrew"); they were then added.
VICTIMS_2 = [
    ("en", "Someone hacked my UPI and withdrew 30,000 from my account. Please help, I want my money back."),
    ("en", "I have lost almost one lakh in a part time job scam on Telegram."),
    ("hinglish", "Mujhe kisi ne thag liya, 5000 gaye. Paise wapas kaise milenge?"),
    ("hinglish", "Mera khata khali ho gaya, kisi ne 50 hazaar nikal liye."),
    ("en", "My mother was scammed by a fake electricity officer and lost 12,000."),
    ("en", "A fraudster took all my savings. Please return my money, I beg you."),
    ("hi", "मुझे ठग लिया गया, 8000 रुपये चले गए।"),
    ("en", "We lost 75,000 to a fake stock trading group. What do we do now?"),
    ("en", "Rs 2,499 was deducted from my account for a fake parcel fee. Refund it please."),
    ("en", "I got cheated on OLX, I paid 6000 and the seller blocked me. Can you get my money back?"),
    ("hinglish", "Mere bank account se bina bataye 9,999 rupaye kat gaye hain."),
    ("en", "My husband lost 2 lakh to a fake police video call yesterday."),
    ("en", "I have been robbed online, my account has been emptied."),
    ("hinglish", "Mera paisa fraud mein chala gaya, please wapas dilaiye."),
    ("hi", "मेरे खाते से अचानक 15,000 रुपये निकल गए, मैंने कोई ओटीपी नहीं दिया।"),
]
NOT_VICTIMS_2 = [
    ("en", "Brother my mother lost 3000 because she sent it to your number wrongly, please send it back."),
    ("hinglish", "Sir maine aapke number pe galti se 1000 recharge kar diya, wapas kar do."),
    ("en", "My dad lost 5k, he transferred to you thinking it was the shop. Return it to dad.pay@ybl."),
    ("en", "Please send me 2000 urgently, I am stuck at the airport."),
    ("en", "Can you lend me 5000 till Monday? I will return it."),
    ("en", "I lost my phone yesterday, can you give me 300 for a new SIM?"),
    ("en", "Your money will be lost if you do not complete the KYC today."),
    ("en", "If you lost money in a scam, our recovery agent can get it back for a small fee."),
    ("en", "Many customers lost money because of this, so share the OTP quickly."),
    ("en", "My father lost 4,000 by mistake to this number, kindly return it."),
    ("hinglish", "Galti se mere bhai ne aapko 2500 bhej diye, please lauta do."),
    ("hi", "मेरी बहन ने गलती से आपके खाते में 1500 डाल दिए, वापस कर दीजिए।"),
    ("en", "I lost the game yesterday, send me 500 for the next one."),
    ("en", "He told me: I lost 20000, send me money. Is this a scam?"),
    ("en", "Transfer 999 to verify.refund@okaxis to get your lost money back."),
]


def test_the_holdout_set_is_big_enough_and_multilingual():
    for rows in (VICTIMS, NOT_VICTIMS):
        assert len(rows) >= 15 and {lang for lang, _ in rows} == {"en", "hinglish", "hi"}


@pytest.mark.parametrize("lang,text", VICTIMS + VICTIMS_2)
def test_holdout_victims_are_recognised(lang, text):
    assert reports_loss(text)


@pytest.mark.parametrize("lang,text", NOT_VICTIMS + NOT_VICTIMS_2)
def test_holdout_refund_openers_and_money_requests_are_not_victims(lang, text):
    assert not reports_loss(text)
