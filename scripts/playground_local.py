"""Loopback-only browser QA. Ephemeral DB, existing provider doubles, no outbound connections."""
import argparse
import asyncio
import json
import os
import secrets
import sys
import tempfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import uvicorn
from fastapi import HTTPException, Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def offline(event, args):
    if event == "socket.connect":
        raise RuntimeError("Outgoing connections disabled for local browser tests")


class Fixture:
    mode = "normal"
    failed = waiting = 0

    def __init__(self):
        self.calls = Counter()
        self.gate = asyncio.Event()

    async def enter(self, step):
        from app.providers import ProviderError
        self.calls[step] += 1
        if self.mode == "delay" and step != "moderation":
            self.waiting += 1
            try:
                await self.gate.wait()
            finally:
                self.waiting -= 1
        if self.mode == "outage":
            self.failed += 1
            raise ProviderError("unavailable")

    def record(self, *_):
        pass  # Do not retain provider payloads.

    def clients(self, settings):
        from app.detection.prefilter import prefilter
        from evals.fakes import Cursor, ScriptedCerebras, ScriptedOpenAI, _metrics

        def observation(payload):
            # Drive the existing test doubles from prefilter observations only.
            turns = json.loads(payload.rsplit("\n", 1)[-1])["conversation"]
            text = "\n".join(t["text"] for t in turns if t["role"] == "scammer")
            # A positive-only prefilter supplies no evidence of legitimacy.
            # Simulate an undecided score when there are few or no positive signals.
            score = max(0.5, prefilter(text)["score"])
            return SimpleNamespace(fault=None, p_scam=score, scam_type="other" if score >= .5 else "not_a_scam",
                                   risk="high" if score >= .5 else "none")

        fixture = self

        class Primary(ScriptedCerebras):
            @property
            def simulated(self):
                return fixture.mode != "outage"

            async def self_test(self):
                return {"ok": True, "models": ["simulated"]}

            async def chat_json(self, step, model, messages, **kwargs):
                await fixture.enter(step)
                if step == "report":
                    facts = json.loads(messages[-1]["content"])
                    n = len(facts["transcript"])
                    count = len(facts["validated_identifiers"])
                    return {"summary": f"Simulation with {n} messages and {count} supported observations.",
                            "scam_type": facts["case"]["scam_type"], "risk": "unknown", "key_points": [],
                            "modus_operandi": "", "recommended_action": "Review the supporting messages.",
                            "suspect_identifiers": []}, _metrics(step, model)
                if step == "flag":
                    self.script.flag = [observation(messages[-1]["content"])]
                return await super().chat_json(step, model, messages, **kwargs)

        class Secondary(ScriptedOpenAI):
            async def decisions(self, input, **kwargs):
                await fixture.enter("decisions")
                self.script.decisions = [observation(input)]
                return await super().decisions(input, **kwargs)

            async def moderate(self, *args, **kwargs):
                await fixture.enter("moderation")
                return await super().moderate(*args, **kwargs)

        return Primary(SimpleNamespace(), Cursor(), self), Secondary(SimpleNamespace(), Cursor(), self)


def serve(port):
    sys.addaudithook(offline)
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ.update(OPENAI_API_KEY="synthetic", CEREBRAS_API_KEY="synthetic")
    from app import main
    from app.config import Settings
    fixture = Fixture()
    main.build_clients = fixture.clients
    settings = Settings(app_mode="synthetic_demo", openai_api_key="synthetic", cerebras_api_key="synthetic",
                        dashboard_token=secrets.token_hex(32), api_key=secrets.token_hex(32), db_path="demo.db")
    app = main.create_app(settings)

    @app.get("/__fixture__/metrics")
    async def metrics():
        return {"mode": fixture.mode, "calls": sum(fixture.calls.values()), "by_step": dict(fixture.calls),
                "waiting": fixture.waiting, "failed": fixture.failed}

    @app.post("/__fixture__/mode")
    async def change(request: Request):
        if request.headers.get("content-type") != "application/json":
            raise HTTPException(415)
        mode = (await request.json()).get("mode")
        if mode not in {"normal", "delay", "outage", "release"}:
            raise HTTPException(422)
        fixture.mode = "normal" if mode == "release" else mode
        fixture.gate.clear() if mode == "delay" else fixture.gate.set()
        return await metrics()

    from app.web import access
    access.PUBLIC_PATHS = access.PUBLIC_PATHS | {"/__fixture__/metrics", "/__fixture__/mode"}
    uvicorn.run(app, host="127.0.0.1", port=port, access_log=False, timeout_graceful_shutdown=3)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8716)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        os.chdir(folder)
        serve(args.port)
