"""Review P0 13: a person who has already lost money gets the official route (1930, cybercrime.gov.in, their bank)
at once, in their language, and is never baited, even if the detector would call the chat a scam."""
from __future__ import annotations

import pytest

import app.detection.ensemble as ensemble
import app.orchestrator as orch
import app.report as report
from app.channels.honeypot import build_response
from app.guidance import FOLLOW_UP, GUIDANCE, reports_loss
from app.models import FinalVerdict
from app.persona.memory import memory
from test_a2_fakes import a2_cleanup, install  # noqa: F401

pytestmark = pytest.mark.usefixtures("a2_cleanup")

LOSS = [
    ("en", "I lost 50,000 rupees to a fake trading app, what do I do?"),
    ("en", "Rs 20000 was debited from my account, I never shared anything"),
    ("en", "I have been scammed by someone claiming to be from SBI"),
    ("en", "There is an unauthorised transaction from my account"),
    ("hinglish", "Mere account se paise kat gaye, fraud ho gaya"),
    ("hi", "मेरे पैसे कट गए हैं, क्या करूं?"),
]
NOT_LOSS = [
    "Your account will be debited, you will lose money",
    "I have sent you Rs 5000 by mistake, please return it",  # refund scam opener
    "Aapke account se paise kat jayenge agar KYC nahi kiya",
    "Many people lost money last year, invest safely with us",
    "Pay to UPI fakeinvest.demo@okaxis and send screenshot.",
]


@pytest.mark.parametrize("lang,text", LOSS)
def test_loss_reports_are_recognised(lang, text):
    assert reports_loss(text)


@pytest.mark.parametrize("text", NOT_LOSS)
def test_scammer_lines_are_not_loss_reports(text):
    assert not reports_loss(text)


@pytest.fixture
def scam_detector(monkeypatch):
    orch.reset_state()
    memory._cases.clear()
    calls = {"detect": 0}

    async def detect(window, case_id, on_fast=None):  # a victim describing a scam looks like a scam to a detector
        calls["detect"] += 1
        return FinalVerdict(verdict="scam", stage="final", p_cerebras=0.97, scam_type="investment_trading",
                            decided_by="cerebras")

    async def no_report(case_id):
        return {}

    monkeypatch.setattr(ensemble, "detect_opening", detect)
    monkeypatch.setattr(report, "write_case_report", no_report)
    return calls


def bait_persona(step, kw):
    return {"reply": "Oh no beta, which app was it? Send me the link?", "intel": [], "summary": "", "still_scam": True,
            "confidence": 0.9}


@pytest.mark.parametrize("lang,text", LOSS)
async def test_victim_gets_official_guidance_at_once_and_is_never_baited(tmp_path, scam_detector, lang, text):
    rt = await install(tmp_path, bait_persona)
    case = await rt.store.new_case("telegram", "tg:1")
    r = await orch.handle_message(case["id"], "telegram", text)
    assert r.mode == "guidance" and r.text == GUIDANCE[lang]
    assert "1930" in r.text and "cybercrime.gov.in" in r.text
    assert rt.cerebras.calls == [] and scam_detector["detect"] == 0  # no persona, no detector first
    assert build_response(r).meta.persona == "safety_guidance"
    # the next message, even one that reads like a scam, still gets guidance: never the persona
    r2 = await orch.handle_message(case["id"], "telegram", "They told me to pay to UPI fake.ring@okaxis first")
    assert r2.mode == "guidance" and r2.text == FOLLOW_UP["en"] and rt.cerebras.calls == []
    stored = await rt.store.get_case(case["id"])
    assert stored["victim_report"] == 1 and stored["verdict"] in (None, "unknown")
    persona_msgs = [m for m in await rt.store.list_messages(case["id"]) if m["role"] == "persona"]
    assert [m["text"] for m in persona_msgs] == [GUIDANCE[lang], FOLLOW_UP["en"]]


async def test_guidance_survives_a_restart(tmp_path, scam_detector):
    rt = await install(tmp_path, bait_persona)
    case = await rt.store.new_case("api", "api:v1")
    await orch.handle_message(case["id"], "api", LOSS[0][1])
    orch.reset_state()  # process restart: in-memory state is gone, the case row remembers
    memory._cases.clear()
    r = await orch.handle_message(case["id"], "api", "Hello? Are you there?")
    assert r.mode == "guidance" and rt.cerebras.calls == []
