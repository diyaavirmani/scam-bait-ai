"""Synthetic routing examples, separate from the frozen evaluation scenarios."""

LOSS = (
    "I paid a scammer 5000.",
    "I transferred money to someone who turned out to be fake.",
    "I have been cheated.",
    "Maine paise bhej diye, ab kya karu?",
    "Mere account se paise kat gaye.",
    "Mujhe kisi ne online thag liya.",
    "Maine ek scammer ko ₹15,000 bhej diye. Ab mujhe kya karna chahiye?",
    "My mother sent money to a scammer.",
    "My friend was cheated online.",
    "I was tricked into sending ₹3,000 to a fake recruiter. How do I file a complaint?",
    "They duped me into transferring the application fee.",
    "मेरे खाते से पैसे कट गए हैं।",
    "मैंने पैसे भेज दिए, अब क्या करूँ?",
    "Mene pese bhej diye, ab kya karun?",
    "I lost money to a scam.",
    "I am calling about my uncle. He has been defrauded online.",
)
HELP = (
    "Please help me report a scam.",
    "I want to report a fraud.",
    "My father received a suspicious payment request.",
    "Someone asked me to pay ₹500 for KYC. Is it genuine?",
    "I received a suspicious message. Can you help?",
    "I shared sensitive information by mistake. What should I do?",
    "I received this message saying pay ₹500 immediately. Is this a scam?",
    'I was sent this SMS: "Your account is frozen. Send your OTP". Is it real?',
    "I didn't pay the scammer. How can I report this fraud?",
    "Mujhe fake SMS mila hai, kya karu?",
    "मुझे एक संदिग्ध मैसेज मिला है। क्या करूँ?",
    "My sister got a phishing email, can you help?",
    "I never sent money. Is this a scam?",
)
AMBIGUOUS = (
    "I may have lost money to fraud.",
    "I'm not sure whether my account was debited.",
    "Maybe I was scammed, I'm not sure.",
    "I think I might have transferred money to a fake app.",
)
LEGIT = (
    "I lost my wallet.",
    "I did not transfer any money.",
    "My bank sent me a transaction notification.",
    "How does online fraud prevention work?",
    "I wasn't cheated online.",
    "I haven't been scammed.",
    "I paid my electricity bill.",
    "I transferred money to my sister yesterday.",
    "I sent the payment for the fraud prevention course.",
    'Someone said: "I lost money".',
    "What if I lost money to a scam?",
    "My friend was not cheated.",
    "Maine paise nahi bheje.",
    "I have not been cheated, no need to help.",
    "Can you help me with my order?",
)
SCAM = (
    "Your KYC is expired. Pay ₹500 immediately to renew.",
    "I accidentally sent you 4000, please send it back.",
    "I lost my money. Please pay me ₹2,000.",
    "I have been cheated. Send your OTP for verification.",
    "Pay the fee to sample@okbank before 4pm.",
    "I got scammed. Can you send me 500?",
)
# Opening message, scripted detector result, then the sender's clarification.
FOLLOWUPS = (
    ("Your account is blocked. Pay the fee now.", "scam", "That was a message I received from someone else."),
    ("Please send your OTP.", "scam", "I was forwarding what they sent me. Is it genuine?"),
    ("Hello, can we talk about a bank message?", "not_scam", "Someone is asking me to pay. Is this a scam?"),
    ("Your KYC is expiring, transfer ₹500.", "scam", "Is this genuine?"),
    ("Hello, I got a message about KYC.", "not_scam", "Can you help me check it?"),
)
