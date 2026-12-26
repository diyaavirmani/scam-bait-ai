# ScamBait AI

A caller says, "Pay a fee or your account will be blocked." Someone else forwards those words and asks, "Is this real?" ScamBait AI helps a reviewer distinguish the demand from a request for help, follow the evidence across calls and messages, and see what changed after a correction.

**[Try three fictional cases locally](docs/demo.md)** · [How it works](docs/architecture.md) · [Evaluation and limitations](docs/evaluation/phase13-summary.md)

The local playground works without credentials. It uses deterministic rules and simulated replies. A public deployment and public video are pending.

![A fictional job offer, its payment demand and the supporting message in the playground](docs/images/demo/investigation.png)

## From conversation to case

* **Understand the speaker.** Revisit intent as messages arrive in English, Hindi, Romanised Hindi or Hinglish. Separate direct instructions from reports, verification questions and possible losses. Handle requests for help with protective guidance.
* **Decide what is permitted.** The agent uses bounded conversation history, fraud and speaker observations, prior decisions and a context-specific checklist. An explicit stop, withdrawn consent or a reviewer restriction takes precedence. An open objective never authorizes additional contact.
* **Check the evidence.** Follow a proposed amount or identifier to the sender's message. Confirm, reject or correct it against another supported observation. Review shared identifiers and similar scripts as leads. A match cannot prove common ownership.
* **Keep a record.** Closing an eligible case schedules a report. Material changes can supersede it. Compare versions and export PDF or structured data. Amounts requested and payments reported by a participant have different meanings.

## How the agent works

```mermaid
flowchart TD
    A["Twilio voice and SMS · Telegram text"] --> C["FastAPI · channel and access controls"]
    B["Isolated playground · HTTP · transcript import"] --> C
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

The Python service serves a compiled React, TypeScript and Tailwind dashboard. SQLite, per-case locks, report scheduling and event streaming run with **one worker**. The playground keeps each visitor's synthetic cases separate from operator investigations.

## Quickstart

Use Python 3.12 on macOS or Linux. In a clean checkout with repository access, run these commands from a terminal without provider or channel environment variables.

```sh
git clone https://github.com/diyaavirmani/scam-bait-ai.git
cd scam-bait-ai
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
cp .env.example .env
bash scripts/run.sh
```

Open [the local playground](http://127.0.0.1:8000/playground). Choose **A job offer**, advance the scenario, expand **Investigation checklist** and follow a message reference. Finish the investigation and open **View report** to download a PDF or JSON. Try a new interactive chat with "I already paid a registration fee. What should I do?" Compare how the case is handled.

Use only fictional data. The example configuration disables live providers and external channels. Restarting clears the in-memory demo. Process variables override `.env`. See [isolated startup and configuration](docs/configuration.md) if you have existing credentials in your shell.

### Development and tests

FastAPI serves the committed assets in `app/web/dist`. Rebuild after frontend changes with Node.js 22. For development, `npm run dev` in `dashboard/` starts Vite on port 5173 with the backend on port 8000.

```sh
(cd dashboard && npm ci && npm run build)
.venv/bin/python -m pytest -q -p no:cacheprovider
.venv/bin/python -B scripts/eval_offline.py
.venv/bin/python -m evals.run --suite offline --out out/evals
.venv/bin/python scripts/sim_calls.py --sessions 1 5 10 25
```

The four adapters agreed on report facts in 59 of 60 synthetic scenarios. This measures consistency under controlled inputs. It does not establish real model accuracy. Indirect requests, ambiguous payments, speaker changes and missing evidence remain difficult. See the [release checks](docs/evaluation/phase13-summary.md) for the exact builds, first-pass results and observed reruns.

## Operating boundaries

* Use [the API guide](docs/api.md) for the visitor session, authenticated dashboard, imports and exports. Keep all access tokens and provider keys server-side.
* [Channel setup](docs/CHANNEL_SETUP.md) covers inbound Twilio calls, SMS and Telegram text only. Live delivery needs separate configuration, consent and verification.
* [Deployment and recovery](docs/operations.md) covers the isolated demo, persistent operator storage, retention and rollback. Keep demo and operational services separate.
* Automated masking can miss private data. A suspicion, a reported loss and a human-reviewed extraction are different claims. The application does not file complaints, guarantee recovery or verify account ownership.

## Provenance and attribution

This work builds on an existing application. [Migration notes](MIGRATION.md) describe the imported foundation, removed external material and synthetic lexical replacements used by older benchmarks. Subsequent work extended investigation decisions, channels, the playground, evidence review, matching, reports and the dashboard. [Implementation notes](docs/evaluation/routing-through-reporting.md) trace these changes through the code.

The attributed synthetic dataset subset by [bhavya2910](https://huggingface.co/datasets/bhavya2910/indian-scam-sms-synthetic-audited) uses [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Its terms cover that material. The repository has no separate project-wide licence grant.
