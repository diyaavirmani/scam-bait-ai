# SCAM-BAIT AI

**Every conversation leaves a clue.**

> “Your application has been approved. Pay ₹2,500 to confirm your job.”
>
> “Which company is hiring? And what’s the ₹2,500 for?”

That second line is the idea behind ScamBait AI. A scam warning can tell you to hang up. A follow-up question can give an investigator a company name, a payment address or a link that turns up in another case.

ScamBait AI investigates calls to a **Twilio number** and private messages sent to a **Telegram bot**. Three agents share the work.

1. **Detection** figures out who is making the demand and who might be asking for help.
2. **Persona** keeps a suspected scammer talking in a controlled simulation.
3. **Extraction** ties each finding to the words that support it, so a reviewer can check the evidence and export a case file.

The exchange above is fictional. The current build keeps persona role-play in the synthetic demo. Live channels have separate consent and reply controls. This repo does not claim a verified public deployment.

## Links

| What | Where |
| --- | --- |
| See the product | [Telegram conversation](#telegram) · [Dashboard](#dashboard) · [Guided walkthrough](docs/demo.md) |
| Follow a case | [How it works](#how-it-works) · [Architecture](#architecture) · [Related investigations](#related-investigations) |
| Run it yourself | [Setup](#setup) · [Environment variables](docs/configuration.md) · [API guide](docs/api.md) |
| Connect the channels | [Twilio Voice and Telegram](docs/CHANNEL_SETUP.md) · [Deploy on Render](docs/DEPLOY_RENDER.md) |
| Check the results | [Evaluation](#evaluation) · [Full V9 results](docs/evaluation/challenge-v9-results.md) |

## How it works

![A job offer with an upfront fee leads to a question about the employer, evidence extraction and a human review.](docs/images/readme/workflow.png)

Take the ₹2,500 call. The caller gives a company name and says the offer letter will come from `hiring@example.com` after payment. What can we actually put in a report?

| What the caller said | What the investigator can record |
| --- | --- |
| “Pay ₹2,500 to confirm your job.” | ₹2,500 **requested**. No payment established. |
| “I’m calling from Northbridge Careers.” | Claimed affiliation. The caller’s identity is still unknown. |
| “The letter will come from hiring@example.com.” | A contact address to compare against other cases. Ownership remains unverified. |

Now imagine someone forwards the same pitch and asks, *“Mujhse ₹2,500 maang rahe hain. Kya ye genuine hai?”* The amount is identical. The speaker is asking for help. The system checks that distinction again as the conversation develops, even if a reply is already in progress.

## Architecture

![Incoming Twilio and Telegram conversations pass through detection and policy. Persona and extraction share case context. Reviewers inspect evidence in the dashboard and export reports.](docs/images/readme/architecture.png)

[Edit the architecture diagram](docs/images/readme/architecture.excalidraw) · [Edit the walkthrough](docs/images/readme/workflow.excalidraw) · [Read the engineering notes](docs/architecture.md)

The three agents are roles inside **one FastAPI application**. The [orchestrator](app/orchestrator/__init__.py) checks the conversation history, outstanding questions and review decisions before each reply. A stop request or withdrawn consent takes priority. A human reviewer can correct a finding without rewriting the original message.

### Cerebras + OpenAI

| Component | Responsibility |
| --- | --- |
| Cerebras | Makes the primary assessment in provider-backed text conversations. |
| OpenAI | Can review sensitive or ambiguous decisions and supports the voice path. An unresolved decision can go to review. |
| Twilio Voice | Carries the call audio. The application tracks transcript turns, playback and hang-up separately. |
| Telegram | Receives private text messages. Attachments stay outside the investigation. |
| SQLite + React | Store the case history and show new findings in the protected dashboard through server-sent events. |

## See it working

### Telegram

**An earlier run, 1 November 2026.** A tester sent 20 messages to the original Telegram bot using fictional data. The opening investment pitch included a referral code. Fourteen messages later, the sender asked for it again.

The persona remembered **GOLD77**. Between those two turns the sender had supplied a payment address, a phone number and a link. That sequence is why we keep the conversation alongside the extracted fields.

| The sender tests the agent’s memory | The conversation ends |
| --- | --- |
| ![Earlier Telegram demonstration in which the persona recalls the referral code GOLD77.](docs/images/live/tg-05-gold77-recall.png) | ![Earlier Telegram demonstration ending after a payment demand and goodbye.](docs/images/live/tg-06-goodbye.png) |

[See the start of the conversation](docs/images/live/tg-01-lookalikes-and-opening.png) · [Follow the investment pitch](docs/images/live/tg-02-asks-phone.png)

These screenshots show the previous bot and its historical replies. The handle in the images is not a current contact link.

### Dashboard

The following screens use fictional cases from the current dashboard walkthrough.

**1. Open an investigation.** Start with the activity feed and select the case you want to review.

![Operator overview with case counts, channel activity and the investigation feed.](docs/images/phase14/overview-1440.png)

**2. Follow the evidence.** Select a message reference to see the original wording. A reviewer can confirm, reject or correct a finding. A correction needs another supporting observation from the same case.

![Evidence review showing amounts, links to source messages and reviewer controls.](docs/images/phase14/evidence.png)

### Related investigations

Suppose two callers use the same introduction. That is a lead worth reading. If both also give the same eligible payment identifier, a reviewer can follow a much more specific connection.

The system keeps [shared identifiers](app/networks.py) separate from [similar scripts](app/related.py). A name, amount or IFSC code alone cannot join two cases. If a correction removes the only supporting identifier, the reviewer can check how the relationship changed.

![Related investigations with a link to the other case and the underlying transcript.](docs/images/phase14/related.png)

### Reports and exports

Closing an eligible case schedules a report. A later correction can produce a new version while preserving the earlier one.

| File | What to look for |
| --- | --- |
| CSV | Individual evidence items for comparison across records |
| PDF | A readable case summary and supporting findings |
| JSON | Structured report data and prior report versions |
| Evidence package | Transcript, exports and a manifest for checking file integrity |

![Report view with source references, previous versions and CSV and PDF downloads.](docs/images/phase14/report.png)

An authorized reviewer decides what to share with the relevant authorities. ScamBait AI does not file complaints automatically, establish account ownership or guarantee recovery.

## Setup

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

## Development and tests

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

## Evaluation

We test a particularly costly mistake. When someone quotes a scam to ask for help, does the agent recognize the speaker’s intent?

| V9 run | Correct final intent across 480 cases |
| --- | --- |
| Baseline | 207 / 480 |
| First blind candidate | 219 / 480 |
| Later regression on the same cases | 316 / 480 |

Only the first comparison was blind. The blind candidate also produced simulated bait replies in five previously unaffected conversations after a help cue. That failure matters for any decision to deploy unattended. These are offline results. [Read the full breakdown by language, intent and action](docs/evaluation/challenge-v9-results.md).

## Operating boundaries

* Use [the API guide](docs/api.md) for the authenticated dashboard, imports and exports. Keep all access tokens and provider keys server-side.
* [Channel setup](docs/CHANNEL_SETUP.md) covers inbound Twilio Voice and Telegram private text. Live delivery needs separate configuration, consent and verification.
* [Deployment and recovery](docs/operations.md) covers the isolated demo, persistent operator storage, retention and rollback. Keep demo and operational services separate.
* Automated masking can miss private data. A suspicion, a reported loss and a human-reviewed extraction are different claims. The application does not file complaints, guarantee recovery or verify account ownership.

## Provenance and attribution

This work builds on an existing application. [Migration notes](MIGRATION.md) describe the imported foundation, removed external material and synthetic lexical replacements used by older benchmarks. Subsequent work extended investigation decisions, channels, isolated test tools, evidence review, matching, reports and the dashboard. [Implementation notes](docs/evaluation/routing-through-reporting.md) trace these changes through the code.

The attributed synthetic dataset subset by [bhavya2910](https://huggingface.co/datasets/bhavya2910/indian-scam-sms-synthetic-audited) uses [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Its terms cover that material. The repository has no separate project-wide licence grant.
