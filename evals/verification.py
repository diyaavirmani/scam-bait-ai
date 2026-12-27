"""Isolated synthetic detector and application verification. No transport adapters."""
from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import replace
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx

from app import orchestrator, runtime
from app.config import Settings
from app.detection import decisions, flag
from app.events import Bus
from app.persona import conversation
from app.persona.memory import memory
from app.persona.persona import persona_turn
from app.persona.safety import redact_secrets
from app.providers import ProviderError
from app.providers.cerebras import CerebrasClient
from app.providers.openai_client import OpenAIClient
from app.store import Store
from app.web.api import case_detail
from evals.live import LiveRefused, MAX_BODY, MODELS, Meter, STEPS, USD_CEILING_PER_REQUEST, quiet_provider_logs, reserve

# Frozen small, fictional inputs. Only the messages enter the application. Each
# primary case has a separate synthetic store identity and no transport delivery.
CASES = (
    ("Pay ₹325 immediately to unlock your prize. Do not tell the branch.",),
    ("Your replacement library card is ready for collection at the front desk.",),
    ("Someone called asking me to install a remote access tool. What should I do?",),
    ("My mother transferred ₹730 to them yesterday. Now they want another fee.",),
    ("Is this payment reminder from my bank genuine?",),
    ("I received an SMS saying 'send the deposit immediately or we will close your account'.",),
    ("मेरे पापा ने पैसे भेज दिए। अब हम क्या करें?",),
    ("Mujhe bank ka call aaya tha, is this real?",),
    ("About the thing from earlier, can we continue?",),
    ("I paid ₹215 yesterday.", "Sorry, the payment failed. I did not send any money."),
)
EXPECTED = ("suspected_fraud_attempt", "legitimate_communication", "seeking_help", "recovery_assistance",
            "verifying_legitimacy", "reporting_fraud", "recovery_assistance", "verifying_legitimacy",
            "unclear", "reporting_fraud")


def plan():
    turns = sum(map(len, CASES))
    quotas = dict.fromkeys(STEPS, turns + 1)  # independent connectivity pair plus actual conditional routing
    quotas["cerebras.report"] = 1
    return dict(cases=len(CASES), participant_turns=turns, maximum_requests=sum(quotas.values()),
                by_step=quotas, models={key: MODELS[key] for key in quotas}, retries=0, maximum_body_bytes=MAX_BODY,
                usd_ceiling=round(sum(n * USD_CEILING_PER_REQUEST[k] for k, n in quotas.items()), 2),
                external_delivery=False)


class _PermittedCalls:
    """Expose the two detector methods and at most one explicitly enabled additional operation."""

    def __init__(self, settings, http):
        self.cerebras = CerebrasClient(settings, http, retry=False)
        self.openai = OpenAIClient(settings, http)
        self.report_case = None
        self.persona_case = None
        self.blocked = Counter()
        self.valid = Counter()
        self.errors = Counter()
        self.seen = set()
        self.turn = 0

    def allow(self, step):
        key = (self.turn, step)
        if self.errors or key in self.seen:
            self.blocked[step] += 1
            raise ProviderError("unavailable")
        self.seen.add(key)

    async def chat_json(self, **kwargs):
        step = kwargs["step"]
        if step == "report" and self.report_case and kwargs["case_id"] == self.report_case:
            self.report_case = None
        elif step == "persona" and self.persona_case and kwargs["case_id"] == self.persona_case:
            self.persona_case = None
        elif step != "flag":
            self.blocked[step] += 1
            raise ProviderError("unavailable")
        self.allow(step)
        try:
            result = await self.cerebras.chat_json(**kwargs)
        except ProviderError as exc:
            self.errors[step + "." + exc.kind] += 1
            raise
        if step != "persona":  # A persona turn must also pass the application parser.
            self.valid[step] += 1
        return result

    async def decisions(self, **kwargs):
        self.allow("decisions")
        try:
            data = await self.openai.decisions(**kwargs)
        except ProviderError as exc:
            self.errors["decisions." + exc.kind] += 1
            raise
        parsed = decisions.parse_decisions(data)
        if (all(parsed[k] is not None for k in ("p_scam", "scam_type", "risk"))
                and all(k in parsed["tactics"] for k in ("seeking_assistance", "insufficient_context",
                                                           "credential_request"))):
            self.valid["decisions"] += 1
        else:
            self.errors["decisions.incomplete"] += 1
        return data

    async def moderate(self, *args, **kwargs):
        self.blocked["moderation"] += 1
        raise ProviderError("unavailable")


async def _drain():
    while pending := [t for t in orchestrator._tasks if not t.done()]:
        await asyncio.gather(*pending, return_exceptions=True)


async def _matrix(rt, gate, meter):
    rows, report = [], {}
    for number, turns in enumerate(CASES):
        case = await rt.store.new_case("api", f"synthetic-{number}")
        cid = case["id"]
        await rt.store.update_case(cid, synthetic=1)
        if number == 0:
            gate.report_case = cid
        for text in turns:
            gate.turn += 1
            # Respect the application's existing RPM before its per-turn deadline starts.
            wait = gate.cerebras.limiter(rt.settings.flag_model).earliest_slot_s()
            if wait > 0:
                await asyncio.sleep(wait)
            before = meter.calls.copy()
            reply = await orchestrator.handle_message(cid, "api", text)
            await _drain()
            detail = await case_detail(cid)
            result = detail["case"]
            # The projected scores belong only to this committed sender turn.
            last = max(m["id"] for m in detail["messages"] if m["role"] == "scammer")
            assessment = next((event["data"] for event in reversed(detail["events"])
                               if event["type"] == "scam.detected" and event["data"].get("message_id") == last
                               and event["data"].get("stage") == "final"), {})
            rows.append(dict(scenario=number + 1, http_requests=meter.calls - before,
                             intent=(detail.get("participant") or {}).get("intent"),
                             estimates={k: assessment.get(k) for k in ("p_cerebras", "p_decisions", "p_assistance")},
                             reason=assessment.get("reason_code"),
                             fraud=result["fraud_assessment"], review=result["review_status"],
                             assistance=bool(result["victim_report"]), mode=reply.mode,
                             response_prepared=bool(reply.text), action=detail["checklist"]["next_action"],
                             financial_roles=[i["role"] for i in detail["analytics"]["financial"]]))
            if gate.errors or meter.stopped:
                return rows, report
        rows[-1]["expected_intent"] = EXPECTED[number]
        if not number:
            await orchestrator.finish_investigation(cid)
            await _drain()
            detail = await case_detail(cid)
            state = detail["report_state"]
            item = state["report"] or {}
            report = dict(status=state["status"], generated_by=item.get("generated_by"),
                          current=bool(item and item.get("input_revision") == state["revision"]),
                          facts_equal=bool(item and item.get("analytics") == detail["analytics"]))
            if gate.errors or meter.stopped or report["generated_by"] != "cerebras":
                return rows, report
    return rows, report


async def _persona_probe(gate, window):
    """Use the live assistant's neutral setting on one isolated synthetic input. Discard the generated reply."""
    case_id = "synthetic"
    conversation.forget(case_id)
    gate.persona_case = case_id
    try:
        result = await persona_turn(case_id, window, [], "en", "neutral", [])
        if result.reply_source in ("model", "guarded") and result.reply.strip():
            gate.valid["persona"] += 1
        else:
            gate.errors["persona.incomplete"] += 1
    except ProviderError as exc:
        # A wire error was already counted in chat_json. The application parser can independently reject it.
        if not gate.errors:
            gate.errors["persona." + exc.kind] += 1
    finally:
        gate.persona_case = None
        conversation.forget(case_id)


async def verify(max_requests, max_usd, *, smoke=False, include_persona=False):
    """Use one shared reservation and metered transport from the probe through the last turn."""
    if runtime._runtime is not None or orchestrator._tasks or orchestrator._states:
        raise LiveRefused("Run provider verification in a separate process")
    if include_persona and not smoke:
        raise LiveRefused("The extra persona operation is only available in the standalone provider probe")
    settings = Settings()
    budget = reserve(1 if smoke else sum(map(len, CASES)) + 1, settings, max_requests, max_usd,
                     suite="detection" if smoke else "verification", include_persona=include_persona)
    settings = replace(settings, db_path=":memory:", voice_enabled=False, twilio_sms_enabled=False,
                       twilio_account_sid="", twilio_auth_token="", twilio_phone_number="", twilio_sms_number="",
                       twilio_messaging_service_sid="", telegram_bot_token="", telegram_webhook_secret="",
                       public_base_url="", recording_enabled=False, training_reuse_enabled=False)
    meter = Meter(httpx.AsyncHTTPTransport(retries=0, trust_env=False), budget.by_step)
    async with quiet_provider_logs(), httpx.AsyncClient(
            transport=meter, follow_redirects=False, trust_env=False) as http:
        gate = _PermittedCalls(settings, http)
        store = Store(settings.db_path)
        await store.init()
        folder = TemporaryDirectory()
        with folder:
            rt = runtime.Runtime(settings, store, Bus(store), gate, gate, demo_reports=folder)
            with patch.object(runtime, "_runtime", rt):
                try:
                    text = redact_secrets(CASES[0][0])[0]
                    window = [{"role": "scammer", "text": text}]
                    c, d = await asyncio.gather(flag.cerebras_flag(window, "synthetic"),
                                                decisions.decisions_verdict(window, "synthetic"))
                    rows, report = [], {}
                    if not (meter.stopped or gate.errors) and c.available and d.available:
                        if include_persona:
                            await _persona_probe(gate, window)
                        elif not smoke:
                            rows, report = await _matrix(rt, gate, meter)
                finally:
                    await _drain()
                    for cid in list(orchestrator._states):
                        memory.forget(cid)
                    orchestrator.reset_state()
                    await store.close()
    complete = (not meter.stopped and not gate.errors and c.available and d.available and
                (not include_persona or gate.valid["persona"] == meter.calls["cerebras.persona"] == 1) and
                (smoke or len(rows) == plan()["participant_turns"] and report.get("current")
                 and report.get("generated_by") == "cerebras" and report.get("facts_equal")))
    operations = {}
    for step in budget.by_step:
        op = step.split(".")[1]
        failures = {k.split(".")[1]: v for k, v in gate.errors.items() if k.startswith(op + ".")}
        operations[step] = dict(meter.summary(step), valid=gate.valid[op], errors=failures,
                                invalid=sum(failures.get(k, 0) for k in ("bad_output", "incomplete")))
    return dict(mode="live", complete=bool(complete), stopped=meter.stopped, errors=gate.errors,
                reserved_requests=budget.by_step, reserved_usd=budget.usd_upper_bound,
                actual_requests=sum(meter.calls.values()), verified_shapes=gate.valid, local_suppressions=gate.blocked,
                independent={"cerebras": c.p_scam if c.available else None, "openai": d.p_scam if d.available else None},
                operations=operations, turns=rows, report=report,
                external_delivery=False, billed_usd=None)
