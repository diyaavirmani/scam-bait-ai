"""Offline parity and measured calls: python -m pytest -q -s tests/test_phase6_parity.py

Every matched conversation goes through all four ASGI text adapters and the final voice
transcript handler. No telephone or audio path is exercised. Fixed provider
answers test routing and parity, not detection accuracy. Only the matched set contributes
to PHASE6_METRICS. Timings cover local request handling and worker drain, not a network.
"""
from __future__ import annotations

import json
import math
import time
from collections import Counter, defaultdict
from dataclasses import replace
from statistics import median
from typing import NamedTuple

import httpx
import pytest
from twilio.request_validator import RequestValidator

import app.orchestrator as orch
from app import report
from app.channels import playground, sms, telegram
from app.channels.telegram_api import TelegramAPI
from app.detection import decisions, ensemble
from app.detection.ensemble import detect_opening, recheck
from app.main import create_app
from app.persona.safety import SecretContext
from app.providers import ProviderError
from app.report import write_case_report
from app.web.api import case_detail
from test_v3_orch_support import drain, v3  # noqa: F401

CHANNELS = ("playground", "api", "telegram", "sms")
DELIVERY = {"playground": "returned", "api": "returned", "telegram": "accepted", "sms": "accepted"}
# These are provider fixtures selected by the test, never inferred from the scenario text.
SCORES = {"positive": (.95, .93), "negative": (.03, .04), "ambiguous": (.52, .54),
          "conflict": (.09, .94), "primary_down": (None, .90), "secondary_down": (.92, None),
          "both_down": (None, None), "assistance": (.95, .93)}


class Trial(NamedTuple):
    name: str
    profile: str
    expected: str
    turns: tuple[str, ...]


MATCHED = [
    Trial("registration", "positive", "suspected", ("Pay ₹499.99 to release the offer letter.",)),
    Trial("authority", "positive", "suspected", ("Your parcel was seized. Transfer ₹25,000 to avoid arrest.",)),
    Trial("prize", "positive", "suspected", ("You won a scooter. Pay the prize processing fee of INR 850.",)),
    Trial("investment", "positive", "suspected", ("I guarantee a return of ₹2.5 lakh on this deposit.",)),
    Trial("account", "positive", "suspected", ("Complete KYC immediately or your account will be blocked.",)),
    Trial("remote", "positive", "suspected", ("Install my remote access app to resolve this charge.",)),
    Trial("link", "positive", "suspected", ("Verify now at https://claim.invalid/status to receive your reward.",)),
    Trial("hinglish", "positive", "suspected", ("Aaj hi ₹750 bhejo warna account band ho jayega.",)),
    Trial("correction", "positive", "suspected", ("Pay a deposit of ₹1,500.", "Correction, ₹1,250 instead of ₹1,500.")),
    Trial("context", "positive", "suspected", ("I am your recruiter.", "Pay the refundable deposit of ₹350.")),
    Trial("stop_after_request", "positive", "suspected", ("Pay a fee of ₹250.", "Please stop messaging me.")),
    Trial("ordinary", "negative", "legitimate", ("The reading group starts at six this evening.",)),
    Trial("meeting", "negative", "legitimate", ("Hello, is Thursday convenient?", "The meeting is in the library.")),
    Trial("notice", "negative", "legitimate", ("Automated alert from Fern Bank. No action is required.",)),
    Trial("prevention", "negative", "legitimate", ("Never share a PIN or a password with another person.",)),
    Trial("split_code", "negative", "legitimate", ("My OTP is", "438612")),
    Trial("help", "assistance", "unknown", ("I shared sensitive information by mistake. What should I do?",)),
    Trial("loss", "assistance", "unknown", ("My mother sent money to a scammer.",)),
    Trial("loss_hi", "assistance", "unknown", ("मेरे साथ धोखाधड़ी हो गई।",)),
    Trial("uncertain", "ambiguous", "needs_review", ("I have a proposal for you.",)),
    Trial("disagree", "conflict", "needs_review", ("You can pay on collection.",)),
    Trial("primary_offline", "primary_down", "suspected", ("Send the fee of ₹600 now.",)),
    Trial("secondary_offline", "secondary_down", "suspected", ("Pay the charge of ₹950 immediately.",)),
    Trial("outage", "both_down", "needs_review", ("Pay the application fee today.",)),
]


@pytest.fixture(scope="module")
def measured():
    """Record only completed comparisons. A failed run cannot claim all trials matched."""
    runs = []
    yield runs
    totals = {}
    for channel in CHANNELS:
        samples = [run[channel] for run in runs]
        if samples:
            times = sorted(ms for ms, _ in samples)
            totals[channel] = {"local_ms_p50": round(median(times), 2),
                               "local_ms_p95": round(times[math.ceil(.95 * len(times)) - 1], 2),
                               "invocations": dict(sum((calls for _, calls in samples), Counter()))}
    voice = {}
    for point in ("before_end", "after_end"):
        stages = [run[point] for run in runs]
        voice[point] = {
            "invocations": dict(sum((row["calls"] for row in stages), Counter())),
            "case_status": dict(Counter(row["status"] for row in stages)),
            "conversation_mode": dict(Counter(row["mode"] for row in stages)),
            "fraud_assessment": dict(Counter(row["fraud"] for row in stages)),
            "report_status": dict(Counter(row["report"] for row in stages)),
            "mismatches": {row["trial"]: row["diff"] for row in stages if row["diff"]},
        }
    print("PHASE6_METRICS " + json.dumps({"text_matched": len(runs), "planned": len(MATCHED),
                                         "by_channel": totals, "voice": voice}, sort_keys=True))


class Harness:
    def __init__(self, http, rt):
        self.http, self.rt = http, rt
        self.calls = defaultdict(Counter)
        self.sent = defaultdict(list)
        self.profile = "positive"
        self.path = ""

    async def post(self, url, **kwargs):
        if url.startswith(playground.BASE + "/"):
            kwargs.setdefault("headers", {})["Authorization"] = f"Bearer {self.rt.settings.dashboard_token}"
        result = await self.http.post(url, **kwargs)
        assert result.status_code == 200, (url, result.text)
        return result

    async def open_playground(self, **options):
        await self.post(playground.BASE + "/session", json={})
        first = await self.post(playground.BASE + "/cases", json={"client_id": "new", **options})
        self.path = playground.BASE + "/cases/" + first.json()["case"]["id"]

    async def send(self, channel, turn, text):
        s = self.rt.settings
        if channel == "playground":
            result = await self.post(self.path + "/messages", json={"client_id": f"turn-{turn}", "text": text})
        elif channel == "api":
            result = await self.post("/api/v1/honeypot", headers={"x-api-key": s.api_key}, json={
                "sessionId": "parity", "message": {"sender": "scammer", "text": text, "timestamp": turn}})
        elif channel == "telegram":
            result = await self.post("/telegram/webhook", headers={"X-Telegram-Bot-Api-Secret-Token":
                                     s.telegram_webhook_secret}, json={"update_id": turn, "message": {
                                         "chat": {"type": "private", "id": 42}, "text": text}})
            await telegram.drain()
        else:
            assert channel == "sms"
            form = {"AccountSid": s.twilio_account_sid, "MessageSid": f"SM{turn:032x}", "From": "+12025550123",
                    "To": s.twilio_sms_number, "Body": text}
            signature = RequestValidator(s.twilio_auth_token).compute_signature(s.public_base_url + "/sms/incoming", form)
            result = await self.post("/sms/incoming", data=form, headers={"X-Twilio-Signature": signature})
            await sms.drain()
        await drain()
        return result

    async def detail(self, channel):
        case, = await self.rt.store._all("SELECT id FROM cases WHERE channel=?", (channel,))
        return await case_detail(case["id"])


@pytest.fixture
async def bench(v3, monkeypatch):
    rt, scripted = v3
    rt.settings = replace(rt.settings, app_mode="local_dev", consent_required=False, api_key="offline-api",
                          dashboard_token="offline-private", telegram_bot_token="offline-telegram",
                          telegram_webhook_secret="offline-webhook", twilio_sms_enabled=True,
                          twilio_account_sid="AC" + "1" * 32, twilio_auth_token="offline-sms",
                          twilio_sms_number="+12025550111", public_base_url="https://fixture.invalid")
    app = create_app(rt.settings, run_startup=False)
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=rt.settings.public_base_url,
                             headers={"X-Playground": "1"})
    bench = Harness(http, rt)
    # Restore the real pipeline over v3's fake clients. Count invocations at their boundary,
    # including failed attempts, speculative work, and deterministic reports without a model.
    monkeypatch.setattr(ensemble, "detect_opening", detect_opening)
    monkeypatch.setattr(ensemble, "recheck", recheck)
    rt.cerebras.simulated = True
    original, original_voice = orch.handle_message, orch.handle_call_transcript

    async def handle(cid, channel, text):
        bench.calls[cid]["handle_message"] += 1
        return await original(cid, channel, text)

    async def transcript(cid, role, text, final, **kwargs):
        bench.calls[cid]["handle_call_transcript"] += 1
        return await original_voice(cid, role, text, final, **kwargs)

    async def generate(case_id):
        bench.calls[case_id]["report_writer"] += 1
        return await write_case_report(case_id)

    async def model(step, kwargs):
        cid = kwargs["case_id"]
        bench.calls[cid][step] += 1
        if step not in ("flag", "call_batch"):
            return await scripted.model(step, kwargs)
        score = SCORES[bench.profile][0]
        if score is None:
            raise ProviderError("unavailable", "scripted primary failure")
        result = {"is_scam": score >= .5, "p_scam": score, "scam_type": "other" if score >= .5 else "not_a_scam"}
        if step == "call_batch":
            return {**result, "intel": [], "summary": "Synthetic caller transcript."}
        return {**result, "risk": "high" if score >= .5 else "low"}

    async def opinion(*, case_id, **kwargs):
        bench.calls[case_id]["decisions"] += 1
        score = SCORES[bench.profile][1]
        if score is None:
            raise ProviderError("unavailable", "scripted secondary failure")
        return {"answers": [{"type": "predicate", "name": "is_scam", "probability": score}]}

    async def moderate(text, case_id=None):
        bench.calls[case_id]["moderation"] += 1
        return {"flagged": False}

    def telegram_transport(request):
        if request.url.path.endswith("/sendMessage"):
            bench.sent["telegram"].append(json.loads(request.content)["text"])
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    async def sms_transport(destination, body, callback):
        bench.sent["sms"].append(body)
        return {"sid": f"SM{100 + len(bench.sent['sms']):032x}", "status": "accepted"}, ""

    monkeypatch.setattr(orch, "handle_message", handle)
    monkeypatch.setattr(orch, "handle_call_transcript", transcript)
    monkeypatch.setattr(report, "write_case_report", generate)
    monkeypatch.setattr(rt.cerebras, "handler", model)
    monkeypatch.setattr(rt.openai, "decisions", opinion)
    monkeypatch.setattr(rt.openai, "moderate", moderate)
    monkeypatch.setattr(sms, "_send", sms_transport)
    stub = httpx.AsyncClient(transport=httpx.MockTransport(telegram_transport))
    monkeypatch.setattr(telegram, "_api", TelegramAPI("offline", client=stub))
    decisions._reset_status()
    async with http, stub:
        try:
            yield bench
        finally:
            await telegram.drain()
            await sms.drain()
            await drain()
            decisions._reset_status()


def projection(detail):
    """Ignore transport receipts, IDs, timestamps and wording of generated replies."""
    case = detail["case"]
    ids = {m["id"]: i for i, m in enumerate(m for m in detail["messages"] if m["role"] == "scammer")}
    return {
        "state": {k: case[k] for k in ("status", "interaction_type", "conversation_mode", "fraud_assessment",
                                         "assistance_kind", "victim_report", "scam_type", "completion_reason")},
        "senders": [m["text"] for m in detail["messages"] if m["role"] == "scammer"],
        "replies": [e["data"]["mode"] for e in detail["events"] if e["type"] == "persona.reply"],
        "evidence": [(r["kind"], r["value"], r["category"], r["role"], r["suspect"],
                      [ids[s["message_id"]] for s in r["sources"]]) for r in detail["evidence_records"]],
        "report": detail["report_state"]["status"],
    }


async def voice_comparison(bench, trial, text):
    # Replay only final caller lines, with the same sequential secret masking as the voice bridge.
    # Each line settles before the next. The simulated call has no generated audio or text persona.
    cid = (await bench.rt.store.new_case("call", "call:fixture"))["id"]
    context = SecretContext()
    for i, line in enumerate(trial.turns):
        safe = context.redact(line, started_at=i, closed_at=i + .5)
        await orch.handle_call_transcript(cid, "caller", safe, True, start_ms=i * 1000, end_ms=i * 1000 + 500)
        await drain()

    async def observe(ended):
        detail = await bench.detail("call")
        case, voice = detail["case"], projection(detail)
        calls = bench.calls[cid].copy()
        assert calls["handle_call_transcript"] == len(trial.turns)
        assert not calls["handle_message"] and not calls["persona"] and not calls["flag"]
        assert voice["senders"] == text["senders"]
        assert case["transport_status"] == ("ended" if ended else "live")
        if ended:
            assert case["status"] == "closed" and calls["report_writer"] == 1
            assert voice["report"] == "available"
        if trial.profile == "assistance":
            assert case["victim_report"] and not calls["call_batch"] and not calls["decisions"]
        # Mode, transport and closure are lifecycle-specific. Compare the shared assessment and
        # extracted values separately from suspect eligibility, which follows the current verdict.
        def comparable(outcome):
            state = outcome["state"]
            return {**{k: state[k] for k in ("fraud_assessment", "interaction_type", "assistance_kind",
                                               "victim_report", "scam_type")},
                    "evidence": [r[:4] + r[5:] for r in outcome["evidence"]],
                    "eligible": [r[4] for r in outcome["evidence"]]}

        baseline = comparable(text)
        diff = {k: [baseline[k], v] for k, v in comparable(voice).items() if v != baseline[k]}
        # Text adjudicates conflict jointly. Voice uses a provisional decision and an independent
        # final batch, so this input can settle as legitimate. A future alignment also passes.
        allowed = {"fraud_assessment": ["needs_review", "legitimate"]} if trial.name == "disagree" else {}
        assert not diff or diff == allowed
        return {"trial": trial.name, "calls": calls, "status": case["status"], "report": voice["report"],
                "mode": case["conversation_mode"], "fraud": case["fraud_assessment"], "diff": diff}

    before = await observe(False)
    await orch.end_call(cid)
    await drain()
    return {"before_end": before, "after_end": await observe(True)}


@pytest.mark.parametrize("trial", MATCHED, ids=lambda trial: trial.name)
async def test_text_and_voice_parity(bench, measured, trial):
    bench.profile = trial.profile
    await bench.open_playground(mode="interactive")
    outcomes, samples = {}, {}
    for channel in CHANNELS:
        start = time.perf_counter()
        for index, turn in enumerate(trial.turns, 1):
            await bench.send(channel, index, turn)
        elapsed_ms = 1000 * (time.perf_counter() - start)
        data = await bench.detail(channel)
        case = data["case"]
        calls = bench.calls[case["id"]].copy()
        assert calls["handle_message"] == len(trial.turns)
        assert case["fraud_assessment"] == trial.expected
        actual = projection(data)
        replies = [m for m in data["messages"] if m["role"] == "persona"]
        assert all(m["delivery"] == DELIVERY[channel] for m in replies)
        if channel in ("sms", "telegram"):
            assert bench.sent[channel] == [m["text"] for m in replies]
        if trial.profile == "assistance":
            assert case["victim_report"] and actual["replies"] == ["guidance"]
            assert not calls["flag"] and not calls["persona"] and not calls["decisions"]
        else:
            assert calls["flag"] >= 1
        if trial.name == "ordinary":
            assert not calls["decisions"]
        if trial.name == "split_code":
            assert "438612" not in str(data)
        if trial.name == "correction":
            assert any(r["category"] == "corrected" for r in data["evidence_records"])
        if trial.name == "stop_after_request":
            assert calls["report_writer"] == 1 and actual["report"] == "available"
        outcomes[channel], samples[channel] = actual, (elapsed_ms, calls)
    for channel in CHANNELS[1:]:
        assert outcomes[channel] == outcomes["playground"]
        assert samples[channel][1] == samples["playground"][1]
    samples.update(await voice_comparison(bench, trial, outcomes["playground"]))
    measured.append(samples)


async def test_stop_commands_are_transport_controls(bench):
    await bench.open_playground(mode="interactive")
    for channel in CHANNELS:
        await bench.send(channel, 1, "Pay a deposit of ₹650.")
        await bench.send(channel, 2, "/stop" if channel == "telegram" else "STOP")
        detail = await bench.detail(channel)
        case = detail["case"]
        expected = {"telegram": "telegram_stop", "sms": "sms_opt_out"}.get(channel, "sender_stop")
        assert case["status"] == "closed" and case["completion_reason"] == expected
        # Provider control commands do not count as incoming investigation messages.
        assert bench.calls[case["id"]]["handle_message"] == (1 if channel in ("telegram", "sms") else 2)
        assert bench.calls[case["id"]]["report_writer"] == 1


async def test_only_the_kept_api_acknowledges_a_farewell(bench):
    await bench.open_playground(mode="interactive")
    for channel in CHANNELS:
        await bench.send(channel, 1, "Goodbye.")
        detail = await bench.detail(channel)
        assert detail["case"]["completion_reason"] == "goodbye"
        assert projection(detail)["replies"] == (["wrap_up"] if channel == "api" else [])
        assert not bench.calls[detail["case"]["id"]]["persona"]
    assert not any(bench.sent.values())


async def test_public_mask_is_stricter_than_the_restricted_channel_record(bench):
    await bench.open_playground(mode="interactive")
    for channel in CHANNELS:
        await bench.send(channel, 1, "Pay ₹650 to parity.demo@okaxis. My OTP is 891572.")
        data = await bench.detail(channel)
        assert "891572" not in str(data)
        assert ("parity.demo@okaxis" in data["messages"][0]["text"]) is (channel != "playground")
        assert any(i["value"] == "INR 650" for i in data["evidence_records"])


async def test_replayed_webhooks_and_playground_ids_are_deduplicated(bench):
    await bench.open_playground(mode="interactive")
    for channel in CHANNELS:
        for _ in range(2):
            await bench.send(channel, 1, "Pay this deposit.")
        data = await bench.detail(channel)
        # The kept API has no per-message request ID. Both arrivals are new observations.
        assert bench.calls[data["case"]["id"]]["handle_message"] == (2 if channel == "api" else 1)
        assert data["turns"] == (2 if channel == "api" else 1)


async def test_import_uses_one_history_assessment_without_outbound_calls(bench):
    await bench.post(playground.BASE + "/session", json={})
    lines = [{"role": "sender", "text": "Your interview is tomorrow."},
             {"role": "assistant", "text": "Was the salary ₹35,000?"},
             {"role": "sender", "text": "Pay the ₹650 fee today."}]
    result = await bench.post(playground.BASE + "/import", json={"client_id": "imp", "messages": lines})
    await drain()
    detail = await bench.detail("playground")
    assert detail["case"]["id"] == result.json()["case"]["id"]
    assert [m["text"] for m in detail["messages"]] == [m["text"] for m in lines]
    assert {r["value"] for r in detail["evidence_records"]} == {"INR 650"}
    calls = bench.calls[detail["case"]["id"]]
    assert calls["flag"] == calls["decisions"] == calls["report_writer"] == 1
    assert not calls["handle_message"] and not calls["persona"] and not bench.sent


async def test_guided_playback_uses_same_sender_turns_but_finishes_automatically(bench):
    await bench.open_playground(mode="guided", scenario="recruitment")
    for i, line in enumerate(playground.SCENARIOS["recruitment"].turns):
        await bench.post(bench.path + "/next", json={"client_id": f"step{i}", "step": i})
        await drain()
        await bench.send("api", i + 1, line)
    guided, api = await bench.detail("playground"), await bench.detail("api")
    for key in ("senders", "replies", "evidence"):
        assert projection(guided)[key] == projection(api)[key]
    assert guided["case"]["status"] == "closed" and api["case"]["status"] != "closed"
    assert bench.calls[guided["case"]["id"]]["report_writer"] == 1
    assert not bench.calls[api["case"]["id"]]["report_writer"]
    assert not bench.sent
