# ScamBait AI walkthrough

[Setup](configuration.md) · [Screenshots](images/phase14/) · [Channel configuration](CHANNEL_SETUP.md)

## Public website

Open the [local homepage](http://127.0.0.1:8000/). Show the example job offer. The suspected caller asks for a registration fee and the AI persona asks for the company and the purpose of the payment. The amount establishes a request, with no proof of payment or identity. Explain that the phone and Telegram actions hand off to the device only after publication. The offline configuration keeps both unavailable. An example call on this page never becomes a live transcript.

## Operator walkthrough

Use only the synthetic [browser checks](../scripts/browser_release.py) below or their captured images. Do not display account settings or real cases. For a short recording, allow about 25 seconds for the homepage, 40 for the case, 45 for evidence review, 30 for reports and 20 for limitations.

1. Show [the dashboard](images/phase14/overview-1440.png) and [case list](images/phase14/investigation-1440.png). Distinguish the provisional assessment from the participant's intent. Explain that a request for assistance inhibits persona engagement.
2. Follow [a message reference](images/phase14/source.png). Compare a requested fee to a claimed reward. The evidence screen allows an authorised reviewer to [confirm, reject or correct](images/phase14/evidence.png) supported details.
3. Inspect [a related case](images/phase14/related.png). An identifier is a lead, not proof of ownership. Show the refreshed report after removing the only supporting link, then compare [prior versions](images/phase14/versions.png).
4. Show [the report](images/phase14/report.png) and the current PDF and JSON in the private output directory. Explain that stored findings can be wrong. Synthetic checks do not establish live delivery or model performance.

## Reproduce offline

Use Python 3.12, the project dependencies, the compiled dashboard, Node 22, Playwright Core on the Node module path and Chromium. Set `CHROMIUM_PATH` if using a separate browser executable. The public check expects the [isolated site](configuration.md) running at port 8000 with all services disabled. The operator check starts its own loopback server. Run from the repository root.

```sh
node dashboard/tests/site.cjs http://127.0.0.1:8000 out/recheck/public
PYTHONPATH=. PYTHON_DOTENV_DISABLED=1 .venv/bin/python scripts/browser_release.py --out out/recheck/operator
```

The separate guided and manual test harness is private. Start it in a shell with no service credentials. Share only a new process-local fixture token between the two processes. The fixture uses local synthetic providers and temporary storage.

```sh
export FIXTURE_DASHBOARD_TOKEN="$(.venv/bin/python -c 'import secrets; print(secrets.token_hex(32))')"
PYTHONPATH=. .venv/bin/python scripts/playground_local.py --port 8716 &
fixture_pid=$!
# Wait for the loopback server to announce startup.
node dashboard/tests/phase6-integrated.cjs --url http://127.0.0.1:8716 --out out/recheck/internal
kill "$fixture_pid"
unset FIXTURE_DASHBOARD_TOKEN
```

Keep raw test logs and exports private. The earlier rehearsal recording shows an obsolete interface and should be replaced before publication.
