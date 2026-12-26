"""Independent interaction cues. No fraud label or provider result is used here."""
import pytest

from app.detection.automation import DECIDE, assess
from app.domain import TurnObservation


def sender(text):
    return TurnObservation(role="caller", text=text)


def reply(text):
    return TurnObservation(role="persona", text=text)


@pytest.mark.parametrize("text,kind", [
    ("A/c ending 3012 credited INR 849.50 on 17 Feb. Ref 8931.", "transactional"),
    ("Your parcel #380 is out for delivery by 5 PM.", "transactional"),
    ("Appointment reminder: your dentist visit is scheduled for Wednesday at 3 pm.", "transactional"),
    ("प्रिय ग्राहक, आपके खाते में ५०० रुपये जमा किए गए हैं।", "transactional"),
    ("Please press three for bookings or press six for changes.", "ivr"),
    ("For service in English, reply 1. For French, reply 2.", "ivr"),
    ("This is a prerecorded announcement from your local council.", "prerecorded"),
    ("Limited time discount on 2 BHK flats. Press 5 to register.", "marketing"),
])
def test_structured_notices_and_menus(text, kind):
    result = assess([sender(text)])
    assert (result.interaction_type, result.automation_kind) == ("automated", kind)
    assert len([s for s in result.signals if s.weight > 0]) >= 2
    assert all(abs(s.weight) < DECIDE for s in result.signals)


@pytest.mark.parametrize("lines", [
    ["Mum, I left your tiffin on the counter, can you pick it up?"],
    ["अरे भाई, मैंने तुम्हें कल भी फोन किया था।", "तुम आज घर पर हो क्या?"],
    ["Didi, main abhi bus mein hoon.", "Aap mujhe lene aa sakti ho?"],
    ["I received this: 'Dear customer, press 9 to speak to an agent.' Is it real?"],
    ["Sorry, I meant tomorrow morning, are you available then?"],
    ["Hello, this is Jay from the help desk, how can I help you?"],
])
def test_personal_context_and_quoted_material(lines):
    result = assess([sender(line) for line in lines])
    assert result.interaction_type == "human"
    assert not result.transition_detected


@pytest.mark.parametrize("text", [
    "Hey, hello?", "[background music]", "I was just ...", "Two account numbers",
    "Credit cards and insurance offers", "Maybe later this week", "What is the time?",
    "Recorded announcement or real agent?", "Looks like your order was shipped.",
])
def test_fragment_or_subject_alone_cannot_identify_sender(text):
    result = assess([sender(text)])
    assert result.interaction_type == "unknown"
    assert result.classification_version == 0


def test_contextual_reply_and_irrelevant_interruption():
    turns = [reply("Are those parcels for the library?"), sender("Yes, both parcels are for the library.")]
    with_context = assess(turns)
    assert with_context.interaction_type == "human"
    assert "answers_persona" in {signal.name for signal in with_context.signals}
    noise = TurnObservation(role="caller", text="[unrelated background noise]", overlapped_persona=True)
    interrupted = assess(turns + [noise], with_context)
    assert interrupted.current_interaction_type == "human"
    assert interrupted.classification_version == with_context.classification_version


def test_repeat_is_support_for_a_recording_not_a_short_acknowledgement():
    phrase = "Welcome to the central ticket office."
    assert assess([sender(phrase)]).interaction_type == "unknown"
    assert assess([sender(phrase), sender(phrase)]).interaction_type == "automated"
    assert assess([sender("OK sure")] * 4).interaction_type == "unknown"


MENU = "Press one for reservations or press two to speak to us."
AGENT = "Thank you for holding. My name is Neeraj and I can see your request."


@pytest.mark.parametrize("first,second,initial,current", [
    (MENU, AGENT, "automated", "human"),
    (AGENT, MENU, "human", "automated"),
])
def test_handoff_needs_new_segment_and_keeps_history(first, second, initial, current):
    turns = [sender("Hello?"), sender(first)]
    assert assess(turns[:1]).interaction_type == "unknown"
    start = assess(turns)
    assert start.interaction_type == initial
    turns.append(sender(second))
    result = assess(turns, start)
    assert result.initial_interaction_type == initial
    assert result.interaction_type == "mixed" and result.current_interaction_type == current
    assert result.transition_detected
    assert result.classification_version == start.classification_version + 1
    assert assess(turns + [sender("OK")], result).classification_version == result.classification_version
    assert assess(turns).current_interaction_type == current
    assert assess(turns + [sender(first)], result).current_interaction_type == initial


def test_agent_reading_status_is_not_a_handoff_to_a_recording():
    turns = [sender(AGENT)]
    start = assess(turns)
    turns.append(sender("Your delivery is scheduled for Tuesday at 3 pm."))
    result = assess(turns, start)
    assert result.interaction_type == "human"
    assert not result.transition_detected
