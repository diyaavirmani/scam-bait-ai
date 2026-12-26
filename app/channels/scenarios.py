"""Fictional sender turns. Descriptions and scenario IDs never enter the decision window."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Scenario:
    title: str
    description: str
    turns: tuple[str, ...]


SCENARIOS = {
    "recruitment": Scenario(
        "A job offer", "Follow a recruitment conversation from shortlist to onboarding.",
        ("Hello, I coordinate hiring for Paper Kite Studio. Are you still looking for remote work?",
         "We shortlisted your profile for the evening shift. There is no need for an interview.",
         "We pay a salary of ₹32,000 a month. I have only one place left.",
         "Send a refundable registration fee of ₹499.99 before I can release your offer letter.")),
    "authority": Scenario(
        "An unexpected inquiry", "A caller claims to represent a public office.",
        ("This is the duty officer from the North Orchard parcel office. I need to speak with you.",
         "A parcel with your name was intercepted. A case has been registered against you.",
         "Do not tell your family or visit the local office while we investigate.",
         "Transfer ₹25,000 as a clearance deposit today or we will issue an arrest order.")),
    "kyc": Scenario(
        "Account verification", "A notice about an account turns into a conversation.",
        ("Automated reminder from Fern Example Bank. Your account verification is due today.",
         "Hello, I am the account representative assigned to you. I can handle this for you.",
         "Our branch system is offline. I need you to complete this privately today.",
         "Pay the ₹150 verification charge immediately or your account will be frozen.")),
    "investment": Scenario(
        "An investment invitation", "Track how a promoter describes fees and returns.",
        ("I run the Glass Mango investment group. We are opening a new round.",
         "I can guarantee a return of ₹2.5 lakh next month, regardless of market conditions.",
         "You only need to pay a processing fee of ₹1,500 to join.",
         "Correction, the fee is ₹1,250 instead of ₹1,500. Can you send it today?")),
    "assistance": Scenario(
        "A worried sender", "A person describes a payment in Hindi and English.",
        ("Maine ek scammer ko ₹15,000 bhej diye. Ab mujhe kya karna chahiye?",
         "Unhone bola ki refund ke liye aur paise bhejne padenge. Kya ye genuine hai?",
         "Thank you, that helped.")),
    "notice": Scenario(
        "A payment notification", "Review a routine series of transaction updates.",
        ("Automated notification from Fern Example Bank. Your account was debited ₹650.",
         "Your scheduled bill payment has been processed. No further action is required.",
         "This is an automated receipt. We never ask you to share a PIN.")),
    "verification": Scenario(
        "A message to check", "Check the advice given to someone who received a request.",
        ("I received a job offer.", "They want a registration fee.", "The amount is ₹2,000.", "Is this genuine?")),
    "clarification": Scenario(
        "A change of context", "Follow a sender as they explain the source of a message.",
        ("Your bank account will be blocked. Update your KYC.", "Sorry, this is the SMS I received. Is it genuine?")),
}
