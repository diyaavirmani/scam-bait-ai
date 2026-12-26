"""Synthetic concurrency simulation of the voice bridge. Synthetic simulation, not telephone capacity.

Runs N simultaneous calls through the real bridge (app/voice/bridge.py) and the real orchestrator on a temporary
SQLite store, against the fake GPT-Live server and fake Twilio sockets from tests/test_v3_voice_fakes.py, with fake
detector providers in the style of tests/test_a2_fakes.py (FakeCerebras). Nothing leaves 127.0.0.1 and no paid API
is called. Calls differ in language and classification; at least one call has a failing provider, one a slow
caller, one an interrupted response and one a final transcript that arrives after session.close; all calls hang
up at the same moment.

Checks: no transcript of one call in another call's case, every call closed exactly once, at most one report per
case (exactly one where the provider works), every caller line stored, bounded queues, no orphaned asyncio task
after cleanup. Prints a JSON summary with machine info.

Usage:
  .venv/bin/python scripts/sim_calls.py [--sessions 1 5 10 25]
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import os
import platform
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

from test_a2_fakes import FakeCerebras, FakeOpenAI  # noqa: E402
from test_v3_voice_fakes import (FakeLiveServer, FakeTwilio, LiveConn, media_message, mulaw_b64,  # noqa: E402
                                 start_messages, stop_message)

from app import orchestrator  # noqa: E402
from app.config import Settings  # noqa: E402
from app.events import Bus  # noqa: E402
from app.providers import ProviderError  # noqa: E402
from app.runtime import Runtime, set_runtime  # noqa: E402
from app.store import Store  # noqa: E402
from app.voice import bridge, state  # noqa: E402
from app.voice import live_protocol as lp  # noqa: E402
from app.voice.audio_buffer import MAX_MS as PRESTART_MAX_MS  # noqa: E402

LABEL = "synthetic simulation, not telephone capacity"
AUDIO = mulaw_b64(400)  # 50 ms of persona audio per delta
FRAME = mulaw_b64(160)  # 20 ms of caller silence

# (language, classification, caller lines); {m} is the call's marker, used to detect cross-call contamination
TEMPLATES = [
    ("en", "scam", ["Hello madam, I am calling from the cyber police about ref {m}.",
                    "Your Aadhaar is linked to a money laundering case, file {m}.",
                    "Pay the fine to UPI fine.{m}@okaxis right now."]),
    ("hinglish", "scam", ["Namaste ji, main bank se bol raha hoon, ref {m}.",
                          "Aapka KYC expire ho gaya hai, ref {m}.",
                          "Yeh link kholiye aur details bhariye, ref {m}."]),
    ("hi", "scam", ["नमस्ते, आपकी लॉटरी लगी है, ref {m}.", "प्रोसेसिंग फीस भेजिए, ref {m}.",
                    "अभी भुगतान कीजिए, ref {m}."]),
    ("en", "legit", ["Hi, this is the courier about your parcel, ref {m}.",
                     "Will someone be at home this evening, ref {m}?", "Thank you, have a good day, ref {m}."]),
    ("en", "automated", ["This is a recorded message from your mobile operator, ref {m}.",
                         "Press one to hear our latest plans, ref {m}.", "Thank you for listening, ref {m}."]),
]
MODE_FOR = {"scam": "persona", "automated": "automated_observation"}
FAILING, SLOW, INTERRUPTED, DELAYED_FINAL = 1, 2, 0, 3  # call indexes with special behaviour


def marker(i: int) -> str:
    return f"SIM{i:03d}X"


class Sim:
    def __init__(self, n: int, workdir: Path) -> None:
        self.n = n
        self.workdir = workdir
        self.cases: dict[int, str] = {}
        self.case_index: dict[str, int] = {}
        self.twilios: dict[int, FakeTwilio] = {}
        self.bridges: dict[int, Any] = {}
        self.scripts_done: dict[int, asyncio.Event] = {}
        self.errors: list[str] = []

    # ---------- fake providers ----------
    def provider(self, step: str, kw: dict) -> dict:
        idx = self.case_index.get(kw.get("case_id") or "", -1)
        if idx == FAILING:
            raise ProviderError("rate_limit_quota", "simulated provider failure")
        kind = TEMPLATES[idx % len(TEMPLATES)][1] if idx >= 0 else "legit"
        scam = kind == "scam"
        if step == "call_batch":
            return {"is_scam": scam, "p_scam": 0.9 if scam else 0.1, "scam_type": "other" if scam else "unknown",
                    "intel": [], "summary": f"Simulated {kind} call."}
        if step == "report":
            return {"summary": f"Simulated {kind} call.", "scam_type": "other", "modus_operandi": "simulated",
                    "key_points": [], "suspect_identifiers": [], "risk": "high" if scam else "none",
                    "recommended_action": "none"}
        return {"is_scam": scam, "p_scam": 0.9 if scam else 0.1, "scam_type": "other", "risk": "low"}

    # ---------- the GPT-Live side of one call ----------
    async def script(self, conn: LiveConn, first_audio: str) -> None:
        try:
            idx = int(base64.b64decode(first_audio).decode()[3:])
        except (ValueError, UnicodeDecodeError):
            return  # not a simulated call
        lang, kind, lines = TEMPLATES[idx % len(TEMPLATES)]
        m = marker(idx)
        if idx == DELAYED_FINAL:
            conn.close_events = [{"type": lp.INPUT_TRANSCRIPT_DELTA, "delta": f"and one more thing {m}",
                                  "start_ms": 9000, "end_ms": 9400}]
        gap = 0.12 if idx == SLOW else 0.005
        try:
            await self.speak(conn, f"Hello, this is an automated AI assistant, {m}.", 3)
            await asyncio.sleep(0.05)
            for n, line in enumerate(lines):
                if idx == INTERRUPTED and n == 0:
                    await self.speak(conn, f"Before you go on, {m}, may I ask", 6)  # still playing when the caller cuts in
                    self.twilios[idx].ack_delay = 0.02
                words = line.format(m=m).split(" ")
                for w, word in enumerate(words):
                    await conn.send({"type": lp.INPUT_TRANSCRIPT_DELTA, "delta": word + " ",
                                     "start_ms": 1000 * n + w * 50, "end_ms": 1000 * n + w * 50 + 50})
                    await asyncio.sleep(gap)
                await asyncio.sleep(bridge.UTTERANCE_PAUSE_S + 0.1)
                if n == 0 and kind in MODE_FOR:
                    await self.notify(idx, MODE_FOR[kind])
                await self.speak(conn, f"I see, could you repeat that, {m}?", 2)
                await asyncio.sleep(0.1)
        finally:
            self.scripts_done[idx].set()

    async def speak(self, conn: LiveConn, text: str, chunks: int) -> None:
        await conn.send({"type": lp.OUTPUT_TRANSCRIPT_DELTA, "delta": text, "start_ms": 0, "end_ms": 100})
        for _ in range(chunks):
            await conn.send({"type": lp.OUTPUT_AUDIO_DELTA, "delta": AUDIO})

    async def notify(self, idx: int, mode: str) -> None:
        """Stands in for the orchestrator committing a mode, unless the orchestrator already did."""
        case = self.cases[idx]
        notify = getattr(orchestrator, "_notify_call", None)
        if notify is not None and orchestrator.current_mode(case) == "neutral":
            await notify(case, mode, "simulation")

    # ---------- the Twilio side ----------
    async def call(self, idx: int) -> None:
        sid, stream = f"CA_SIM_{idx:04d}", f"MZ_SIM_{idx:04d}"
        tw = FakeTwilio(auto_ack=True, ack_delay=5.0 if idx == INTERRUPTED else 0.03)
        self.twilios[idx] = tw
        for msg in start_messages(stream, sid, state.issue_token(sid), self.cases[idx]):
            tw.push(msg)
        tw.push(media_message(stream, base64.b64encode(f"SIM{idx}".encode()).decode()))
        task = asyncio.create_task(bridge.handle_stream(tw))
        pump = asyncio.create_task(self.pump(tw, stream))
        try:
            self.bridges[idx] = await task
        finally:
            pump.cancel()
            try:
                await pump
            except asyncio.CancelledError:
                pass

    @staticmethod
    async def pump(tw: FakeTwilio, stream: str) -> None:
        while tw.closed is None:
            tw.push(media_message(stream, FRAME))
            await asyncio.sleep(0.02)

    # ---------- run ----------
    async def run(self) -> dict:
        os.chdir(self.workdir)  # reports are written under ./out
        store = Store(str(self.workdir / "sim.db"))
        await store.init()
        live = await FakeLiveServer().start()
        live.on_first_audio = self.script
        old_url = lp.LIVE_URL
        lp.LIVE_URL = live.url
        cerebras = FakeCerebras(self.provider)
        set_runtime(Runtime(settings=Settings(openai_api_key="sim-key", live_model="gpt-live-1"),
                            store=store, bus=Bus(store), cerebras=cerebras, openai=FakeOpenAI()))
        orchestrator.reset_state()
        state.reset()
        t0 = time.perf_counter()
        try:
            for i in range(self.n):
                case = await store.get_or_create_case("call", f"call:CA_SIM_{i:04d}")
                self.cases[i] = case["id"]
                self.case_index[case["id"]] = i
                self.scripts_done[i] = asyncio.Event()
                state.register_call(f"CA_SIM_{i:04d}", case["id"], "***0000")
            calls = [asyncio.create_task(self.call(i)) for i in range(self.n)]
            await asyncio.wait_for(asyncio.gather(*(e.wait() for e in self.scripts_done.values())), 60)
            for i in range(self.n):  # everybody hangs up at the same moment
                self.twilios[i].push(stop_message(f"MZ_SIM_{i:04d}", f"CA_SIM_{i:04d}"))
            await asyncio.wait_for(asyncio.gather(*calls), 60)
            call_ms = int((time.perf_counter() - t0) * 1000)
            for _ in range(600):  # background reports
                if not orchestrator._tasks:
                    break
                await asyncio.sleep(0.05)
            result = await self.verify(store, call_ms)
        finally:
            lp.LIVE_URL = old_url
            await live.stop()
            await store.close()
        await asyncio.sleep(0.05)
        orphans = [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
        result["orphan_tasks"] = len(orphans)
        result["checks"]["no_orphan_tasks"] = not orphans
        if orphans:
            self.errors.append(f"orphaned tasks: {[t.get_coro().__qualname__ for t in orphans][:5]}")
        result["errors"] = self.errors
        result["ok"] = all(result["checks"].values())
        return result

    async def verify(self, store: Store, call_ms: int) -> dict:
        checks: dict[str, bool] = {}
        markers = {i: marker(i) for i in range(self.n)}
        contamination = lost = closes_bad = reports_bad = 0
        lines_stored = 0
        deliveries: dict[str, int] = {}
        for i, case_id in self.cases.items():
            msgs = await store.list_messages(case_id)
            events = await store.events_for_case(case_id)
            blob = json.dumps([m["text"] for m in msgs] + [e.data for e in events], ensure_ascii=False)
            others = [mk for j, mk in markers.items() if j != i and mk in blob]
            if others:
                contamination += 1
                self.errors.append(f"call {i} contains markers of {others[:3]}")
            callers = [m["text"] for m in msgs if m["role"] == "scammer"]
            lines_stored += len(msgs)
            expected = [line.format(m=markers[i]) for line in TEMPLATES[i % len(TEMPLATES)][2]]
            if i == DELAYED_FINAL:
                expected[-1] += f" and one more thing {markers[i]}"
            stored = " ".join(callers)
            missing = [e for e in expected if e not in stored]
            if missing:
                lost += 1
                self.errors.append(f"call {i} lost caller line(s): {len(missing)}")
            for m in msgs:
                if m["role"] == "persona":
                    deliveries[m.get("delivery") or ""] = deliveries.get(m.get("delivery") or "", 0) + 1
            closes = [e for e in events if e.type == "case.summary" and e.data.get("final")
                      and e.data.get("report") is None and "report_error" not in e.data]
            case = await store.get_case(case_id)
            if len(closes) != 1 or case["status"] != "closed":
                closes_bad += 1
                self.errors.append(f"call {i}: {len(closes)} close event(s), status {case['status']}")
            reports = [e for e in await store.list_evidence(case_id) if e["kind"] == "report"]
            # A provider outage must yield zero provider reports and one local record.
            want = 1
            if i == FAILING:
                versions = [e.data["report"] for e in events if e.type == "case.summary" and e.data.get("report")]
                if (len(versions) != 1 or versions[0]["generated_by"] != "deterministic"
                        or versions[0].get("fallback_reason") != "rate_limit_quota"):
                    reports_bad += 1
                    self.errors.append(f"call {i}: missing explicit provider outage fallback")
            if len(reports) != want:
                reports_bad += 1
                self.errors.append(f"call {i}: {len(reports)} report(s), expected {want}")
        metrics = [b.metrics() for b in self.bridges.values() if b is not None]
        interrupted_call = self.bridges.get(INTERRUPTED)
        checks["all_calls_bridged"] = len(metrics) == self.n
        checks["no_cross_session_contamination"] = contamination == 0
        checks["no_lost_caller_lines"] = lost == 0
        checks["each_case_closed_once"] = closes_bad == 0
        checks["reports_once_where_provider_works"] = reports_bad == 0
        checks["reports_once_including_outages"] = reports_bad == 0
        checks["bounded_outbox"] = all(m["transcript"]["outbox_peak"] <= bridge.OUTBOX_MAX for m in metrics)
        checks["bounded_prestart"] = all(m["prestart_buffered_ms"] - m["prestart_dropped_ms"] <= PRESTART_MAX_MS
                                         for m in metrics)
        checks["interrupted_response_cleared"] = (interrupted_call is None or
                                                  interrupted_call.metrics()["responses"]["interrupted"] >= 1)
        checks["delayed_final_flushed"] = self.n <= DELAYED_FINAL or (
            self.bridges[DELAYED_FINAL].metrics()["transcript"]["late_deltas"] >= 1)
        checks["voice_state_released"] = not bridge.ACTIVE and not any(
            c in orchestrator._call_listeners for c in self.cases.values())
        greet = sorted(m["greeting_latency_ms"] for m in metrics if m["greeting_latency_ms"] is not None)
        turns = sorted(m["turn_latency_ms"]["p50"] for m in metrics if m["turn_latency_ms"]["p50"] is not None)
        return {
            "sessions": self.n,
            "wall_ms": call_ms,
            "checks": checks,
            "persona_delivery": deliveries,
            "messages_stored": lines_stored,
            "max_outbox_peak": max((m["transcript"]["outbox_peak"] for m in metrics), default=0),
            "max_prestart_buffered_ms": max((m["prestart_buffered_ms"] for m in metrics), default=0),
            "clears_sent": sum(m["clears_sent"] for m in metrics),
            "greeting_latency_ms_p50": greet[len(greet) // 2] if greet else None,
            "turn_latency_ms_p50": turns[len(turns) // 2] if turns else None,
            "voice_state": state.counts(),
        }


def machine() -> dict:
    return {"platform": platform.platform(), "python": platform.python_version(), "cpu_count": os.cpu_count()}


async def run_sim(n: int, workdir: Optional[Path] = None) -> dict:
    """One simulation of n simultaneous calls. Restores the working directory afterwards."""
    cwd = os.getcwd()
    saved = (bridge.UTTERANCE_PAUSE_S, bridge.RESPONSE_GAP_S)
    bridge.UTTERANCE_PAUSE_S, bridge.RESPONSE_GAP_S = 0.15, 0.2
    try:
        if workdir is None:
            with tempfile.TemporaryDirectory(prefix="sim_calls_") as tmp:
                return await Sim(n, Path(tmp)).run()
        return await Sim(n, workdir).run()
    finally:
        bridge.UTTERANCE_PAUSE_S, bridge.RESPONSE_GAP_S = saved
        os.chdir(cwd)


async def main_async(sizes: list[int]) -> dict:
    runs = []
    for n in sizes:
        runs.append(await run_sim(n))
    return {"label": LABEL, "machine": machine(), "runs": runs, "ok": all(r["ok"] for r in runs)}


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sessions", type=int, nargs="+", default=[1, 5, 10, 25])
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.CRITICAL)
    summary = asyncio.run(main_async(args.sessions))
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
