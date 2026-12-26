"""Offline contract checks against the installed SDK, with no account or transport outside MockTransport."""
import json

import httpx
import pytest
from openai.types.decision_create_params import DecisionCreateParams
from pydantic import TypeAdapter

from app.config import Settings
from app.detection import decisions
from app.providers import ProviderError
from app.providers.openai_client import OpenAIClient, usage_counts
from app.runtime import Runtime


def predicate(p, name="is_scam"):
    return {"name": name, "type": "predicate", "probability": p}


@pytest.mark.parametrize("answers", [
    [predicate(x)] for x in (True, -0.01, 1.01, "nan", "inf", float("-inf"), [], None)
] + [
    [dict(predicate(0.8), type="choice")],
    [predicate(0.95), predicate(0.05)],
    [dict(predicate(0.8), type="refusal"), predicate(0.8)],
    [dict(predicate(0.8), confidence=1.1)],
])
def test_no_score_on_malformed_or_duplicate_predicate(answers):
    assert decisions.parse_decisions({"answers": answers})["p_scam"] is None


@pytest.mark.parametrize("response", [
    {"status": "incomplete"}, {"error": {"code": "unknown"}}, {"answers": None, "output": [predicate(0.8)]},
])
def test_failed_envelope_never_decides(response):
    assert decisions.parse_decisions({"answers": [predicate(0.9)], **response})["p_scam"] is None


def test_auxiliary_questions_are_independent_of_primary_answer():
    result = decisions.parse_decisions({"answers": [
        predicate(0.31), predicate(0.89, "seeking_assistance"), predicate(0.6, "insufficient_context"),
        {"name": "scam_type", "type": "choice", "choice": "job_task", "confidence": -1},
        {"name": "risk", "type": "score", "score": 4},
        {"name": "credential_request", "type": "refusal"},
        predicate(0.9, "unexpected"),
    ]})
    assert result["p_scam"] == 0.31
    assert result["scam_type"] is result["risk"] is None
    assert result["tactics"] == {"seeking_assistance": 0.89, "insufficient_context": 0.6}


def test_usage_is_optional_and_malformed_counts_are_not_charged():
    assert usage_counts({"input_tokens": -50, "output_tokens": False, "input_tokens_details": {"cached_tokens": -4}}) == {
        "input_tokens": None, "output_tokens": None, "cached_tokens": None}


@pytest.fixture
async def stub(monkeypatch):
    seen, replies = [], []

    def respond(req):
        seen.append(req)
        status, body = replies.pop(0)
        return httpx.Response(status, json=body)

    settings = Settings(openai_api_key="fixture", cerebras_api_key="")
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as transport:
        app = Runtime(settings, None, None, openai=OpenAIClient(settings, http_client=transport))
        monkeypatch.setattr("app.runtime._runtime", app)
        yield app, seen, replies


async def test_decisions_preserve_roles_and_uncertainty_in_one_request(stub):
    app, seen, replies = stub
    replies.append((200, {"answers": [predicate(0.7), predicate(0.95, "seeking_assistance"),
                                      predicate(0.3, "insufficient_context")]}))
    result = await decisions.decisions_verdict([
        {"role": "system", "text": "not attributed"},
        {"role": "persona", "text": "Was it a request for money?"},
        {"role": "scammer", "text": "My father got this demand."},
    ], "c_test")
    assert result.p_scam == 0.7 and result.p_assistance == 0.95 and result.p_insufficient == 0.3
    req, = seen
    data = json.loads(req.content)
    assert data["model"] == app.settings.decisions_model
    assert "not attributed" not in data["input"]
    assert [t["role"] for t in json.loads(data["input"].split("DATA:\n")[1])["conversation"]] == ["persona", "scammer"]
    params = TypeAdapter(DecisionCreateParams).validate_python(data)
    names = {q["name"] for q in params["questions"]}
    assert {"seeking_assistance", "insufficient_context"} <= names
    assert len(names) == len(decisions.QUESTIONS)


@pytest.mark.parametrize("status,kind", [(400, "bad_request"), (429, "rate_limit"), (503, "outage")])
async def test_status_categories_and_no_payload_in_errors(stub, status, kind):
    app, seen, replies = stub
    replies.extend([(status, {"error": {"message": "private message"}})] * 2)
    for request in (lambda: app.openai.moderate("private message"),
                    lambda: app.openai.decisions(input="x", questions=[], cache_key="k")):
        with pytest.raises(ProviderError) as exc:
            await request()
        assert exc.value.kind == kind
        assert "private" not in str(exc.value)
    assert len(seen) == 2


async def test_malformed_moderation_is_not_a_negative(stub):
    app, _, replies = stub
    replies.append((200, {"id": "m", "model": "omni-moderation-latest", "results": []}))
    with pytest.raises(ProviderError, match="bad_output"):
        await app.openai.moderate("text")


@pytest.mark.parametrize("status,content", [
    ("incomplete", []), ("completed", [{"type": "refusal", "refusal": "declined"}]),
])
async def test_incomplete_or_refused_report_never_accepted(stub, status, content):
    app, _, replies = stub
    replies.append((200, {"status": status, "output": [{"type": "message", "role": "assistant",
        "status": "completed", "content": [{"type": "output_text", "text": '{"ok":true}'}, *content]}]}))
    with pytest.raises(ProviderError, match="bad_output"):
        await app.openai.responses_json(instructions="x", input="x", schema={}, schema_name="r")


async def test_refusing_fraud_question_preserves_independent_protection_signal(stub):
    app, _, replies = stub
    replies.append((200, {"answers": [{"name": "is_scam", "type": "refusal"},
                                      predicate(0.91, "seeking_assistance")]}))
    result = await decisions.decisions_verdict([{"role": "scammer", "text": "I need some advice"}], "c_test")
    assert result.p_scam is None and not result.available
    assert result.p_assistance == 0.91
    assert app.health.snapshot(app.settings)["openai"]["decisions_state"] == "unavailable"
