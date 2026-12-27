# ScamBait AI

A caller says, "Pay a fee or your account will be blocked." Someone else forwards those words and asks, "Is this real?" ScamBait AI helps a reviewer distinguish the demand from a request for help, follow the evidence across calls and messages, and see what changed after a correction.

**[See the product](docs/demo.md)** · [Deploy on Render](docs/DEPLOY_RENDER.md) · [Channel setup](docs/CHANNEL_SETUP.md) · [How it works](docs/architecture.md) · [Evaluation and limitations](docs/evaluation/challenge-v9-results.md)

The public website offers Twilio Voice and private Telegram text when the operator enables and publishes each destination. The [Render blueprint](docs/DEPLOY_RENDER.md) requires explicit credentials. The local instructions below disable external communication. Public hosting and real-world delivery have not been verified.

![ScamBait AI homepage with an example call about an upfront job fee](docs/images/phase14/desktop.png)

## From conversation to case

* **Understand the speaker.** Revisit intent as messages arrive in English, Hindi, Romanised Hindi or Hinglish. Separate direct instructions from reports, verification questions and possible losses. Handle requests for help with protective guidance.
* **Decide what is permitted.** The agent uses bounded conversation history, fraud and speaker observations, prior decisions and a context-specific checklist. An explicit stop, withdrawn consent or a reviewer restriction takes precedence. An open objective never authorizes additional contact.
* **Check the evidence.** Follow a proposed amount or identifier to the sender's message. Confirm, reject or correct it against another supported observation. Review shared identifiers and similar scripts as leads. A match cannot prove common ownership.
* **Keep a record.** Closing an eligible case schedules a report. Material changes can supersede it. Compare versions and export PDF or structured data. Amounts requested and payments reported by a participant have different meanings.

## How the agent works

```mermaid
flowchart TD
    A["Twilio Voice · Telegram text"] --> C["FastAPI · channel and access controls"]
    B["Authenticated HTTP · transcript import"] --> C
    C --> D["Redacted context · sender intent · assessment"]
    D --> E["Investigation policy and lifecycle"]
    E --> F["SQLite · messages, decisions and evidence"]
    F --> G["Checklist and permitted next action"]
    F --> H["Evidence review and related cases"]
    H --> I["Versioned reports and exports"]
    F --> J["React dashboard and live updates"]
    G --> J
    I --> J
```

In provider-backed text mode, Cerebras supplies the primary assessment and OpenAI can check ambiguous or sensitive decisions. Voice uses a low-latency stream with separate transcript checks. Provider failure can leave a decision unresolved. A deterministic policy controls the response. The checklist, evidence grounding and relationship matching need no planning-model request. Persona demonstrations are confined to the synthetic environment. Imported transcripts cannot initiate replies.

One Python worker serves the public site and a protected React, TypeScript and Tailwind dashboard. SQLite stores messages and decisions. In-process locks, call state, report scheduling and event streaming require **one worker**. The public call illustration has no connection to live case data.

## Quickstart

Use Python 3.12 on macOS or Linux. In a clean checkout with repository access, run these commands from a terminal without provider or channel environment variables.

```sh
git clone https://github.com/diyaavirmani/scam-bait-ai.git
cd scam-bait-ai
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
PYTHON_DOTENV_DISABLED=1 APP_MODE=synthetic_demo OFFLINE_DEMO=1 DB_PATH=:memory: \
  .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

Open [the local website](http://127.0.0.1:8000/) and check [readiness](http://127.0.0.1:8000/health/ready). The public page and its example require no credentials. A separately configured dashboard token opens [the operator workspace](http://127.0.0.1:8000/dashboard). See the [offline checks](docs/demo.md) to reproduce review and reporting with fictional data.

Use only fictional data. The command above disables live providers and external channels. The tracked configuration template is for the separate live service. Restarting clears the in-memory demo. This command ignores the private file. See [isolated startup and configuration](docs/configuration.md) if you have existing credentials in your shell.

### Development and tests

FastAPI serves the committed assets in `app/web/dist`. Rebuild after frontend changes with Node.js 22. For development, `npm run dev` in `dashboard/` starts Vite on port 5173 with the backend on port 8000.

Run tests in a separate shell without external credentials.

```sh
export PYTHON_DOTENV_DISABLED=1
(cd dashboard && npm ci && npm run build)
.venv/bin/python -m pytest -q -p no:cacheprovider
.venv/bin/python -B scripts/eval_offline.py
.venv/bin/python -m evals.run --suite offline --out out/evals
.venv/bin/python scripts/sim_calls.py --sessions 1 5 10 25
```

In the first independent V9 comparison, final intent matched 219 of 480 labelled cases. Later observed results reuse the same cases. See the [paired results](docs/evaluation/challenge-v9-results.md) for language, assistance, evidence and cross-channel differences. These offline results do not establish live provider accuracy.

## Operating boundaries

* Use [the API guide](docs/api.md) for the authenticated dashboard, imports and exports. Keep all access tokens and provider keys server-side.
* [Channel setup](docs/CHANNEL_SETUP.md) covers inbound Twilio Voice and Telegram private text. Live delivery needs separate configuration, consent and verification.
* [Deployment and recovery](docs/operations.md) covers the isolated demo, persistent operator storage, retention and rollback. Keep demo and operational services separate.
* Automated masking can miss private data. A suspicion, a reported loss and a human-reviewed extraction are different claims. The application does not file complaints, guarantee recovery or verify account ownership.

## Provenance and attribution

This work builds on an existing application. [Migration notes](MIGRATION.md) describe the imported foundation, removed external material and synthetic lexical replacements used by older benchmarks. Subsequent work extended investigation decisions, channels, isolated test tools, evidence review, matching, reports and the dashboard. [Implementation notes](docs/evaluation/routing-through-reporting.md) trace these changes through the code.

The attributed synthetic dataset subset by [bhavya2910](https://huggingface.co/datasets/bhavya2910/indian-scam-sms-synthetic-audited) uses [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Its terms cover that material. The repository has no separate project-wide licence grant.
