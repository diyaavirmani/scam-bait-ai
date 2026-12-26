"""Run the real built SPA against a protected, temporary loopback-only application."""
import argparse
import asyncio
import json
import os
import secrets
import socket
import sys
import tempfile
from pathlib import Path

from playground_local import Fixture, ROOT, offline
import uvicorn


async def populate(store):
    from app import campaigns, orchestrator
    from app.voice import state
    fixture = {}
    for n in range(2):
        case = await store.new_case("call", f"call:demo-ad-{n}")
        await store.update_case(case["id"], interaction_type="automated", automation_kind="marketing",
                                commercial_intent="promotional")
        await store.add_message(case["id"], "scammer", "Automated offer for household members. Choose a convenient "
                                "monthly repayment plan and get a printable schedule for your loan. Press one for details.")
        await campaigns.match_case(store, case["id"])

    async def create(channel, messages, closed=False):
        case = await store.new_case(channel, f"{channel}:synthetic-{len(fixture)}")
        cid = case["id"]
        fixture[channel] = cid
        for m in messages:
            if channel == "call":
                await orchestrator.handle_call_transcript(cid, "caller", m, True)
            else:
                await orchestrator.handle_message(cid, channel, m)
        if closed:
            await orchestrator.finish_investigation(cid)
        return cid

    await create("telegram", ["मेरे पैसे कट गए हैं।", "What should I do now?"])
    await create("sms", ["Your account will be blocked. Update KYC, pay ₹800 via UPI to lantern.demo@okaxis now."])
    cid = await create("call", ["Hello, this is the delivery office.", "Aapka parcel customs mein hai."])
    state.register_call("CA_BROWSER_DEMO", cid, "***0000")
    await create("api", ["Earn ₹5000 daily from home! Send a registration fee of ₹600 to lantern.demo@okaxis by UPI now.",
                         "Pay the ₹800 deposit via https://lamp.invalid/start immediately.",
                         "अभी भुगतान करें।"], True)
    return fixture


async def run(output, check):
    from app import main
    from app.config import Settings
    from app.runtime import get_runtime
    seed = Fixture()
    main.build_clients = seed.clients
    settings = Settings(app_mode="synthetic_demo", dashboard_token=secrets.token_hex(32),
                        api_key=secrets.token_hex(32), db_path="browser.db")
    app = main.create_app(settings)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False,
                                              log_level="warning", timeout_graceful_shutdown=3))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(15):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Server failed to start")
                    await asyncio.sleep(.05)
            proc = await asyncio.create_subprocess_exec("node", check, f"http://127.0.0.1:{port}", str(output),
                                                        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
            proc.stdin.write((settings.dashboard_token + "\n").encode())
            await proc.stdin.drain()
            if await proc.stdout.readline() != b"SEED\n":
                raise RuntimeError("Browser did not complete initial checks")
            cases = await populate(get_runtime().store)
            proc.stdin.write((json.dumps(cases) + "\n").encode())
            await proc.stdin.drain()
            proc.stdin.close()
            async for line in proc.stdout:
                print(line.decode().strip(), flush=True)
            if await proc.wait():
                raise SystemExit(1)
        finally:
            server.should_exit = True
            await task


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--check", type=Path, default=ROOT / "dashboard/tests/release.cjs")
    args = parser.parse_args()
    output = args.out.resolve()
    output.mkdir(exist_ok=True, parents=True)
    check = args.check.resolve()
    sys.addaudithook(offline)
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        os.environ.update(OPENAI_API_KEY="synthetic", CEREBRAS_API_KEY="synthetic", TELEGRAM_AUTO_WEBHOOK="0")
        asyncio.run(run(output, check))
