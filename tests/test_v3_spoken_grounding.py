"""Defect 9: a value the sender spoke as words grounds a model or call-batch candidate; literal grounding is unchanged;
persona lines never ground anything. Runs the real orchestrator, store and bus; only model calls are faked."""
from __future__ import annotations

import pytest

import app.detection.ensemble as ensemble
import app.networks as networks
import app.orchestrator as orch
import app.report as report
from app.config import Settings
from app.events import Bus
from app.evidence import find_source, find_source_detail, infer_role
from app.models import FinalVerdict
from app.persona.memory import memory
from app.runtime import Runtime, set_runtime
from app.store import Store
from test_a2_fakes import FakeCerebras, FakeOpenAI

A = "+919876543210"
SPOKEN_A = "nine eight seven six five four three two one zero"


def msgs(*rows):
    return [{"id": i, "role": role, "text": text} for i, (role, text) in enumerate(rows, 1)]


def test_model_value_is_grounded_by_the_spoken_form():
    m = msgs(("scammer", f"Note my number {SPOKEN_A} please."))
    for value in ("9876543210", "+91 98765 43210", A):
        assert find_source("phone", value, m) == 1
    d = find_source_detail("phone", A, m)
    assert (d.method, d.status, d.message_ids) == ("spoken_digits_en", "normalised", (1,))
    assert m[0]["text"][d.span[0]:d.span[1]] == SPOKEN_A


def test_literal_grounding_is_unchanged_and_comes_first():
    m = msgs(("scammer", f"Number {SPOKEN_A}."), ("scammer", "Again: 98765 43210"))
    d = find_source_detail("phone", A, m)
    assert d.message_id == 2 and d.method == "literal" and d.status == "observed"
    assert find_source("upi", "fakeinvest.demo@okaxis", msgs(("scammer", "Pay to fakeinvest.demo@okaxis"))) == 1


def test_persona_side_mention_never_grounds():
    m = msgs(("scammer", "What is your number madam?"), ("persona", SPOKEN_A),
             ("persona", "my email is meena dot demo at the rate example dot com"))
    assert find_source("phone", A, m) is None
    assert find_source("email", "meena.demo@example.com", m) is None


@pytest.mark.parametrize("kind,value,text", [
    ("bank_account", "502000123456", "Account number five zero two zero zero zero one two three four five six."),
    ("upi", "demo.collect@okdemo", "UPI id is demo dot collect at the rate okdemo."),
    ("upi", "rahulsharma@okaxis", "send to rahul sharma at the rate okaxis"),
    ("phone", A, "Number nine eight, seven six, seven six, five four three two one zero."),
    ("phone", "+91987654321", "Call nine eight seven six five four three two one."),
    ("phone", A, "Call nine eight seven six five four three two one zero. No no, not five, it is six."),
])
def test_unverified_incomplete_or_retracted_readings_never_ground(kind, value, text):
    assert find_source(kind, value, msgs(("scammer", text))) is None


def test_correction_across_messages_grounds_the_corrected_value_only():
    m = msgs(("scammer", f"Call me on {SPOKEN_A}."), ("persona", "Sorry?"), ("scammer", "Sorry, last digit is four."))
    d = find_source_detail("phone", "+919876543214", m)
    assert d.message_id == 1 and d.message_ids == (1, 3) and d.method == "correction" and d.status == "corrected"
    assert find_source("phone", A, m) is None


@pytest.mark.parametrize("text,role", [
    (f"If UPI not working, call me on {SPOKEN_A}.", "contact"),
    (f"Send money to {SPOKEN_A} on PhonePe.", "payment_destination"),
    (f"My number is {SPOKEN_A}.", "unspecified"),
    (f"Call me on {SPOKEN_A}, sorry, last digit is four.", "contact"),
])
def test_role_is_read_from_the_words_around_the_spoken_value(text, role):
    value = "+919876543214" if "last digit" in text else A
    assert infer_role("phone", value, text) == role


# ---------- through the orchestrator ----------
@pytest.fixture
async def env(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPORT_DIR", str(tmp_path / "exports"))
    monkeypatch.chdir(tmp_path)
    orch.reset_state()
    memory._cases.clear()
    networks._last_sent.clear()
    verdicts: dict[str, str] = {}

    async def fake_detect(window, case_id, on_fast=None):
        v = verdicts.get(case_id, "scam")
        return FinalVerdict(verdict=v, stage="final", p_cerebras=0.95, scam_type="kyc_phishing", decided_by="cerebras")

    async def no_report(case_id):
        return {}

    monkeypatch.setattr(ensemble, "detect_opening", fake_detect)
    monkeypatch.setattr(report, "write_case_report", no_report)
    store = Store(str(tmp_path / "g.db"))
    await store.init()
    holder = {"intel": [], "batch": []}

    def handler(step, kw):
        if step == "call_batch":
            return {"is_scam": True, "p_scam": 0.9, "scam_type": "kyc_phishing", "summary": "KYC call.",
                    "intel": [{"kind": k, "value": v} for k, v in holder["batch"]]}
        return {"reply": "Ji, ek minute.", "intel": [{"kind": k, "value": v} for k, v in holder["intel"]],
                "summary": "", "still_scam": True, "confidence": 0.8}

    set_runtime(Runtime(settings=Settings(public_base_url="", call_batch_seconds=0), store=store, bus=Bus(store),
                        cerebras=FakeCerebras(handler), openai=FakeOpenAI()))
    yield store, verdicts, holder
    await store.close()


async def test_chat_message_with_spoken_number_is_stored_as_grounded_spoken_intel(env):
    store, _verdicts, _holder = env
    case = await store.new_case("telegram", "tg:sp1")
    await orch.handle_message(case["id"], "telegram", f"Sir call me on {SPOKEN_A} for the KYC.")
    sender = next(m for m in await store.list_messages(case["id"]) if m["role"] == "scammer")
    row = next(i for i in await store.list_intel(case["id"]) if i["kind"] == "phone")
    assert (row["value"], row["grounded"], row["message_id"], row["role"]) == (A, 1, sender["id"], "contact")
    ev = next(e for e in await store.events_for_case(case["id"]) if e.type == "intel.extracted")
    assert ev.data["source"] == "spoken" and ev.data["grounded"] is True


async def test_spoken_upi_with_dot_is_grounded(env):
    store, _verdicts, holder = env
    case = await store.new_case("telegram", "tg:sp2")
    holder["intel"] = [("upi", "fakeinvest.demo@okaxis")]
    await orch.handle_message(case["id"], "telegram", "Pay on UPI fakeinvest dot demo at okaxis")
    rows = await store.list_intel(case["id"])
    assert [(r["kind"], r["value"], r["grounded"], r["role"]) for r in rows] == [
        ("upi", "fakeinvest.demo@okaxis", 1, "payment_destination")]


async def test_spoken_account_number_is_stored_only_as_unverified(env):
    store, _verdicts, _holder = env
    case = await store.new_case("telegram", "tg:sp3")
    await orch.handle_message(case["id"], "telegram",
                              "Transfer to account number five zero two zero zero zero one two three four five six.")
    row = next(i for i in await store.list_intel(case["id"]) if i["kind"] == "bank_account")
    assert (row["grounded"], row["message_id"]) == (0, None)


async def test_call_transcript_caller_and_persona_sides(env):
    store, _verdicts, holder = env
    case = await store.get_or_create_case("call", "call:CAsp1")
    cid = case["id"]
    holder["batch"] = [("phone", "9000000001"), ("phone", "9876543214")]
    await orch.handle_call_transcript(cid, "persona", "Hello? Who is this?", True)
    await orch.handle_call_transcript(cid, "persona", "My grandson's number is nine zero zero zero zero zero zero "
                                                      "zero zero one", True)
    await orch.handle_call_transcript(cid, "caller", f"Madam note my number {SPOKEN_A}.", True)
    await orch.handle_call_transcript(cid, "caller", "Sorry, last digit is four.", True)
    await orch.end_call(cid)
    intel = {i["value"]: i for i in await store.list_intel(cid) if i["kind"] == "phone"}
    first = next(m for m in await store.list_messages(cid) if m["role"] == "scammer")
    # the persona's number is never the caller's; the corrected number is grounded where it was spoken
    assert intel["+919000000001"]["grounded"] == 0 and intel["+919000000001"]["message_id"] is None
    assert intel["+919876543214"]["grounded"] == 1 and intel["+919876543214"]["message_id"] == first["id"]
    # the value as first spoken was stored live, before the correction arrived
    assert intel[A]["grounded"] == 1
