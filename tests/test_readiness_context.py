"""Additional directional checks outside the frozen lifecycle suites."""
import pytest

from app.orchestrator.intent import Intent, interpret
from test_lifecycle_context import classify
from test_gather_scenarios import consent, line, prompts, speak  # noqa: F401
from test_v3_orch_support import drain, v3  # noqa: F401


@pytest.mark.parametrize("first,second", [
    ("Your refund was processed to the original account.", "No details are required for this reversal."),
    ("फ्रॉड से सावधान, कॉल काट दीजिए।", "डिजिटल अरेस्ट की धमकी की रिपोर्ट करें।"),
    ("Scam ki warning hai. Aisi call kaat dena.", "Digital arrest ki dhamki report karein."),
])
def test_protective_context_does_not_override_subsequent_demand(first, second):
    assert classify(first, second).verdict == "not_scam"
    assert classify(first, second, "Now send me your PIN to release the receipt.").verdict == "scam"


def test_receipts_and_indirect_assistance():
    assert interpret("Your tuition payment was received. Your receipt is available.").intent == Intent.ORDINARY
    assert interpret("भुगतान मिला। आप रसीद रख लें।").intent == Intent.ORDINARY
    assert interpret("Have I reached the helpline? Someone sent a payment link.").kind == "help"


async def test_receipt_closes_without_transfer_or_persona(line):
    client, rt, scores = line
    scores(.02, .02, "not_a_scam")
    cid = await consent(client, "1")
    response = await speak(client, "Your tuition payment was received. Your receipt is available.")
    await drain()
    assert [item.tag for item in response] == ["Say", "Hangup"]
    assert not prompts(rt, "persona")
    assert (await rt.store.get_case(cid))["completion_reason"] == "legit_close"
