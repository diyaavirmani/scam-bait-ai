"""Count model calls per fixed fixture with fake providers (offline; no network, no API keys, no cost).

The real orchestrator, detection ensemble, persona and report code run; only the provider clients are fakes that
answer deterministically from keywords and count every call at the provider boundary (Cerebras steps flag,
persona, call_batch, report; OpenAI Decisions, moderation, Responses). Input size is recorded as characters, and
approximate tokens as characters / 4. These are offline fake-provider counts, not live measurements.

  python scripts/count_model_calls.py                      # counts for this tree, JSON on stdout
  python scripts/count_model_calls.py --root DIR           # counts for the tree at DIR (for example a baseline)
  python scripts/count_model_calls.py --compare DIR --out docs/foundation/data/model_calls.json
                                                           # this tree and the baseline at DIR, side by side

The tree at --root only needs the old public orchestrator API (handle_message, handle_call_transcript with four
arguments, end_call). Calls use call_batch_seconds=0 and every background task is drained after each line, so a
batch may run after every transcript line: the same worst case for both trees. The automated-call classifier is a
stub at this commit, so a scripted keyword stand-in replaces app.detection.automation.assess where it exists.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

SCAM_WORDS = ("police", "arrest", "fine", "kyc", "otp", "upi", "fee", "block", "aadhaar", "laundering", "invest",
              "returns", "pay ", "account number", "officer", "customs", "refund")
AUTOMATED_MARKERS = ("press 1", "press 2", "this is an automated", "to repeat this message", "recorded message")
LEGIT_CHAT = ["Hi, is the team sync still at 4 today?", "ok", "Great, I will bring the slides.",
              "Thanks, see you there."]
SUSPICIOUS_CHAT = ["Hello sir, I am Rahul from SEBI desk, you won a trading bonus.",
                   "Members are earning 30% weekly returns, very safe.", "haan ji",
                   "Install this app and pay the joining fee of 10,000 rupees.",
                   "Pay to UPI fakeinvest.demo@okaxis and send screenshot.", "ok",
                   "Hurry, only 3 slots left today.", "Why are you so slow? Pay now."]
VOICE_CALL = ["Hello madam, I am calling from the cyber police.", "haan", "Your Aadhaar is linked to a money "
              "laundering case.", "hmm", "To avoid arrest you must pay a fine today.", "ji",
              "Pay the fine to UPI cyber.cell@okaxis.", "ok", "My officer number is +91 90000 00001.", "accha",
              "Do it now or the police will come to your house."]
AUTOMATED_NOTICE = ["This is an automated message from your bank. Your card bill of 4,200 rupees is due on the "
                    "fifth.", "To repeat this message press 1.", "This recorded message will now end."]
AUTOMATED_COMMERCIAL = ["This is an automated call from FreshMart. Get 20 percent off on groceries this weekend.",
                        "Press 1 to hear the offers again, press 2 to stop these calls.",
                        "This recorded message will now end."]
MIXED_CALL = ["This is an automated message about your bank account. Press 1 to speak to an officer.",
              "Hello madam, I am the bank officer. Your account will be blocked today.",
              "Tell me the OTP you received to stop the block.", "haan", "Quickly madam, give the OTP now.",
              "ok", "If you do not, your account will be blocked."]
PERSONA_LINES = ["Hello? Who is this?", "Oh dear, what did you say?", "I am writing it down slowly, beta."]


def _scam(text: str) -> bool:
    t = text.lower()
    return any(w in t for w in SCAM_WORDS)


def _sender_text(payload: str) -> str:
    """Every sender turn in the window a detector was given (a real detector reads the whole window)."""
    try:
        data = json.loads(payload.split("DATA:\n", 1)[1])
        return " ".join(t["text"] for t in data.get("conversation") or [] if t.get("role") == "scammer")
    except (IndexError, ValueError, TypeError, KeyError):
        return payload


class Counter:
    def __init__(self) -> None:
        self.calls: dict[str, int] = {}
        self.chars: dict[str, int] = {}

    def add(self, step: str, chars: int) -> None:
        self.calls[step] = self.calls.get(step, 0) + 1
        self.chars[step] = self.chars.get(step, 0) + chars


class FakeCerebras:
    def __init__(self, counter: Counter, outage: bool = False) -> None:
        self.counter, self.outage = counter, outage

    async def chat_json(self, step, model, messages, schema, schema_name, priority, max_completion_tokens,
                        reasoning_effort, case_id=None, cache_key=None, seed=None):
        from app.models import CallMetrics
        from app.providers import ProviderError
        content = " ".join(str(m.get("content", "")) for m in messages)
        self.counter.add(step, len(content))
        if self.outage and step == "flag":
            raise ProviderError("outage", "503")
        user = str(messages[-1].get("content", ""))
        metrics = CallMetrics(step=step, provider="cerebras", model=model, ms=1)
        if step == "flag":
            scam = _scam(user)
            return {"is_scam": scam, "p_scam": 0.95 if scam else 0.05,
                    "scam_type": "digital_arrest" if scam else "not_a_scam", "risk": "high" if scam else "none"}, metrics
        if step == "call_batch":  # judges the new lines with the previous summary, as the real model does
            scam = _scam(user) or "Scam call" in user
            return {"is_scam": scam, "p_scam": 0.9 if scam else 0.05,
                    "scam_type": "digital_arrest" if scam else "not_a_scam", "intel": [],
                    "summary": "Scam call: caller demands money." if scam else "Ordinary call."}, metrics
        if step == "persona":
            return {"reply": "Oh dear, who is this? Say it again slowly.", "intel": [], "summary": "Summary.",
                    "still_scam": True, "confidence": 0.8}, metrics
        if step == "report":
            return {"summary": "Report.", "scam_type": "other", "modus_operandi": "x", "key_points": [],
                    "suspect_identifiers": [], "risk": "low", "recommended_action": "x"}, metrics
        raise ValueError(step)


class FakeOpenAI:
    def __init__(self, counter: Counter, outage: bool = False) -> None:
        self.counter, self.outage = counter, outage

    async def decisions(self, input, questions, cache_key=None, case_id=None) -> dict:
        from app.providers import ProviderError
        self.counter.add("decisions", len(str(input)))
        if self.outage:
            raise ProviderError("outage", "503")
        scam = _scam(_sender_text(str(input)))
        return {"answers": [{"type": "predicate", "name": "is_scam", "probability": 0.9 if scam else 0.05},
                            {"type": "choice", "name": "scam_type",
                             "choice": "digital_arrest" if scam else "not_a_scam"}]}

    async def moderate(self, text: str, case_id=None) -> dict:
        self.counter.add("moderation", len(text))
        return {"flagged": False, "categories": {}}

    async def responses_json(self, **kw) -> dict:
        self.counter.add("responses", len(str(kw.get("input", ""))))
        return {"summary": "Report.", "scam_type": "other", "modus_operandi": "x", "key_points": [],
                "suspect_identifiers": [], "risk": "low", "recommended_action": "x"}


def _scripted_assess(observations, previous=None):
    """Keyword stand-in for the automated-interaction classifier (the real one lands separately)."""
    from app.domain import InteractionAssessment
    kinds = ["automated" if any(m in o.text.lower() for m in AUTOMATED_MARKERS) else "human" for o in observations]
    mixed = len(set(kinds)) > 1
    promo = any("off on" in o.text.lower() or "offer" in o.text.lower() for o in observations)
    return InteractionAssessment(
        interaction_type="mixed" if mixed else kinds[0], initial_interaction_type=kinds[0],
        current_interaction_type=kinds[-1], automation_kind=("marketing" if promo else "transactional")
        if "automated" in kinds else "none", commercial_intent="promotional" if promo else "transactional",
        transition_detected=mixed, confidence=0.8, classification_version=0)


async def _drain(orch) -> None:
    for _ in range(4):
        for _ in range(5):
            await asyncio.sleep(0)
        pending = [t for t in getattr(orch, "_tasks", ()) if not t.done()]
        for st in list(getattr(orch, "_states", {}).values()):
            pending += [t for t in getattr(st, "decision_tasks", ()) if not t.done()]
        if not pending:
            return
        await asyncio.gather(*pending, return_exceptions=True)


async def _fixture(name: str, tmp: Path) -> dict:
    from app import orchestrator as orch
    from app.config import Settings
    from app.events import Bus
    from app.persona.memory import memory
    from app.runtime import Runtime, set_runtime
    from app.store import Store
    try:
        from app.detection.decisions import _reset_status
        _reset_status()
    except ImportError:
        pass
    counter = Counter()
    outage = name == "detector_outage"
    store = Store(str(tmp / f"{name}.db"))
    await store.init()
    set_runtime(Runtime(settings=Settings(call_batch_seconds=0), store=store, bus=Bus(store),
                        cerebras=FakeCerebras(counter, outage), openai=FakeOpenAI(counter, outage)))
    orch.reset_state()
    memory._cases.clear()
    try:
        await FIXTURES[name](orch, store)
        await _drain(orch)
        case = (await store.list_cases(1))[0]
    finally:
        await store.close()
    total = sum(counter.calls.values())
    return {"calls": dict(sorted(counter.calls.items())), "total_calls": total,
            "input_chars": sum(counter.chars.values()), "approx_input_tokens": sum(counter.chars.values()) // 4,
            "final_verdict": case.get("verdict"), "final_status": case.get("status"),
            "fraud_assessment": case.get("fraud_assessment"), "conversation_mode": case.get("conversation_mode")}


async def _chat(orch, store, lines, ext="api:count") -> str:
    cid = (await store.new_case("api", ext))["id"]
    for line in lines:
        await orch.handle_message(cid, "api", line)
        await _drain(orch)
    return cid


async def _call(orch, store, lines, ext="call:COUNT") -> str:
    cid = (await store.new_case("call", ext))["id"]
    for i, line in enumerate(lines):
        await orch.handle_call_transcript(cid, "caller", line, True)
        await _drain(orch)
        if i % 3 == 0:
            await orch.handle_call_transcript(cid, "persona", PERSONA_LINES[i % len(PERSONA_LINES)], True)
            await _drain(orch)
    await orch.end_call(cid)
    return cid


async def _close_with_report(orch, store) -> None:
    await _chat(orch, store, (SUSPICIOUS_CHAT * 2)[:14] + ["ok bye, I have to go now"])


FIXTURES = {
    "normal_chat": lambda orch, store: _chat(orch, store, LEGIT_CHAT),
    "suspicious_chat": lambda orch, store: _chat(orch, store, SUSPICIOUS_CHAT),
    "voice_call": lambda orch, store: _call(orch, store, VOICE_CALL),
    "automated_legit_notification": lambda orch, store: _call(orch, store, AUTOMATED_NOTICE),
    "automated_commercial_call": lambda orch, store: _call(orch, store, AUTOMATED_COMMERCIAL),
    "mixed_call": lambda orch, store: _call(orch, store, MIXED_CALL),
    "detector_outage": lambda orch, store: _chat(orch, store, SUSPICIOUS_CHAT[:3]),
    "case_close_with_report": _close_with_report,
}


def run(root: Path) -> dict:
    sys.path.insert(0, str(root))
    os.environ.setdefault("CALL_BATCH_SECONDS", "0")
    try:
        from app.detection import automation
        automation.assess = _scripted_assess
        classifier = "scripted keyword stand-in"
    except ImportError:
        classifier = "none (module not present)"
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)  # reports are written under ./out
        results = {name: asyncio.run(_fixture(name, Path(tmp))) for name in FIXTURES}
    commit = _git(root, "rev-parse", "--short", "HEAD")
    return {"commit": commit, "classifier": classifier, "fixtures": results,
            "total_calls": sum(r["total_calls"] for r in results.values()),
            "approx_input_tokens": sum(r["approx_input_tokens"] for r in results.values())}


def _git(root: Path, *args: str) -> str:
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _subprocess_run(root: Path) -> dict:
    out = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--root", str(root)], capture_output=True,
                         text=True, check=True, cwd=tempfile.gettempdir())
    return json.loads(out.stdout)


def compare(baseline: Path, out: Optional[Path]) -> dict:
    here = Path(__file__).resolve().parents[1]
    base, cur = _subprocess_run(baseline), _subprocess_run(here)
    diff = {name: {"baseline": base["fixtures"][name]["total_calls"], "current": cur["fixtures"][name]["total_calls"]}
            for name in cur["fixtures"]}
    doc: dict[str, Any] = {
        "label": "offline fake-provider counts, not live measurements",
        "method": __doc__.strip().splitlines()[0] + " See scripts/count_model_calls.py.",
        "baseline": base, "current": cur, "total_calls_per_fixture": diff,
    }
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    return doc


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    ap.add_argument("--compare", type=Path, help="baseline tree to compare this tree against")
    ap.add_argument("--out", type=Path, help="with --compare: where to write the JSON")
    args = ap.parse_args()
    if args.compare:
        doc = compare(args.compare.resolve(), args.out.resolve() if args.out else None)
        print(json.dumps(doc["total_calls_per_fixture"], indent=2))
        return
    import logging
    logging.disable(logging.CRITICAL)
    print(json.dumps(run(args.root.resolve()), indent=2))


if __name__ == "__main__":
    main()
