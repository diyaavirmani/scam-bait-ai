# What changed during the hackathon period

The hackathon asks for projects that are new, or significantly changed, after 1 December 2026. This file separates
the work that existed before that date from the work done after it, using git history. Dates are commit dates.

## Before 1 December 2026

31 commits, 2026-11-01 to 2026-11-24, ending at `c76e14d`. This was the first version of ScamBait AI: chat and
Telegram honeypot, the Meena persona on Cerebras, detection with a regex prefilter, Cerebras flag and OpenAI
Decisions, extraction of identifiers, the GPT-Live voice bridge over Twilio Media Streams, the dashboard and
evidence export.

## 12 and 13 December 2026: review fixes (pull requests #1 and #2)

20 commits, merged as pull requests #1 (`e55a3fa`) and #2 (`a608f87`). They fixed problems found in a review of the
first version, for example:

- an unknown verdict means needs review, not engagement (`eb994d4`);
- the persona never asks for, repeats or stores an OTP, PIN, CVV or password (`adee38c`);
- a model-reported identifier is evidence only if the sender wrote it (`55083e5`);
- legitimate chats never form scammer networks (`b970bf5`);
- a late verdict never reopens an ended call (`dbabb1e`);
- one immutable evidence package per case version (`898b969`);
- a sender who reports a loss gets the 1930 helpline and the portal (`38b5817`);
- human review of a case (`1992d3e`).

`a608f87` is the baseline of the foundation work below (`BASELINE.md`).

## 20 and 21 December 2026: v3 foundation

Everything after `a608f87` (`git log --oneline a608f87..` lists it). The main changes, each with its document:

| Area | What changed | Commits | Document |
|---|---|---|---|
| Session state | Separate dimensions for transport, interaction, fraud, commercial intent, mode and review; additive migration; transitions table | `3d654aa`, merge `5e1801b` | `ARCHITECTURE.md` |
| One resolver | Precedence closed > review > assistance > final > provisional > failure; stale results dropped; commit then announce `case.state` | merge `5e1801b`, `3fc2d34` | `ARCHITECTURE.md` |
| Voice | Neutral disclosed start, pre-start buffer, playback tracking through Twilio marks, one clear per response, deterministic shutdown, private captions, bounded call registry, readiness | merge `d6cce64` | `VOICE_RELIABILITY.md` |
| Victims on calls | The loss-report check now runs on calls; victims get assistance and never become suspects | merge `5e1801b` | `ARCHITECTURE.md` |
| Automated calls | Rule-based classifier (human, automated, mixed; commercial intent), campaign grouping, IST monthly statistics and insights API | merge `8dbf068` | `AUTOMATED_CALLS.md` |
| Persona | Conversation state (no re-asking, no repeats), language mirroring, no claim to be human, bounded memory, smaller prompts | merge `5a71c9f`, `668c2fd` | `PERSONA.md` |
| Spoken identifiers | Spoken numbers read and normalised with provenance; only the sender's words become evidence; item review | merge `b9356a7`, `06bf648`, `cf29c70` | `ARCHITECTURE.md`, `PRIVACY.md` |
| Privacy | App modes, retention purge, log redaction, spoken codes masked before storage, consent settings recorded | merge `1a615e8`, `8733def`, `5084263` | `PRIVACY.md` |
| Cost | One usage row per provider request, list-price estimates, `/api/v1/usage` | `7e64606`, merge `1a615e8`, `9af0d91` | `PERFORMANCE.md` |
| Evaluation | Offline harness, 167 synthetic scenarios, replay of whole conversations with fakes | merge `08737e7` | `EVALUATION.md` |
| Dashboard | Applies only committed state, newest revision first | `201e73c` | `ARCHITECTURE.md` |
| CI | Backend tests, repository rules, dashboard build check, offline evaluation and call simulation on every push | `b3f4e03`, `105840e`, `61a2aa0`, `83a5281` | `.github/workflows/ci.yml` |
| Independent review | Two review rounds by separate agents with reproduction scripts; every confirmed defect fixed with a regression test (loss claims, stale verdicts, OTP masking and evidence keeping, shutdown, barge-in, purge, transport failures) | merges `991f36c`, `3020c1e`, `d91505d`, `e84193e`, `e1cba2a`, `615b063` | `FINAL_REPORT.md` |

## What was not changed

The detection prefilter, the Cerebras and OpenAI model choices, the channels (API, Telegram, Twilio voice), the
existing API contract, and the dashboard design.
