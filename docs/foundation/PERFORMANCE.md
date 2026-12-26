# Performance and cost: measured results

Every number here comes from a local, offline run with fake providers. **None of it is telephone capacity, real
model latency or a real bill.** No live calls, no real Twilio streams and no paid model requests were made in this
phase. Machine: macOS 26.6.2, Intel i7-9750H, 12 logical CPUs, 16 GB, Python 3.12.14.

## Concurrent call simulation

`scripts/sim_calls.py` runs N synthetic calls at once through the real bridge code (`app/voice/bridge.py`,
orchestrator, store) with fake Twilio sockets and a fake GPT-Live server (`tests/test_v3_voice_fakes.py`) that
answers with scripted transcripts and audio, and fake detector providers. Nothing leaves 127.0.0.1. Raw output: [data/sim_calls.json](data/sim_calls.json). CI runs the same
command (job `voice`).

| Sessions | Wall ms | Greeting p50 ms | Turn p50 ms | Messages stored | Persona lines played / interrupted / unknown | Orphan tasks |
|---|---|---|---|---|---|---|
| 1 | 2428 | 19 | 256 | 7 | 3 / 1 / 0 | 0 |
| 5 | 3250 | 19 | 256 | 36 | 16 / 1 / 3 | 0 |
| 10 | 3316 | 44 | 256 | 71 | 33 / 1 / 6 | 0 |
| 25 | 3530 | 122 | 257 | 176 | 84 / 1 / 15 | 0 |

All 11 checks passed at every size: every call bridged, no transcript reached another session, no caller line was
lost, each case closed once, one report where the provider worked, bounded outbox (peak 1 frame) and pre-start
buffer, the interrupted response was cleared once, a delayed final transcript was flushed, voice state was released
and no tasks were left running.

How to read it:

- "Turn p50" is the time from the caller's last transcript delta to the first audio of the reply. With fakes it is
  mostly the scripted gaps of the fake server; it stays flat from 1 to 25 calls, so the bridge adds no measurable
  queueing at this size. It says nothing about real GPT-Live latency.
- "Greeting p50" grows with session count because all sessions start in the same instant on one event loop.
- "unknown" delivery: all simulated callers hang up at the same moment, so a line whose Twilio mark had not been
  echoed yet is stored as `unknown`, never as played.
- The `wall_ms` growth (2.4 s to 3.5 s) is the fixed script length plus start-up of more sessions.

## Model requests per conversation

`scripts/count_model_calls.py` replays eight fixed fixtures with counting fake providers, at the baseline commit
(temporary worktree at `a608f87`) and at the current tree. Raw output:
[data/model_calls.json](data/model_calls.json). Token counts are approximate (characters / 4).

| Fixture | Requests before | Requests after | Approx. input tokens before | after | Outcome after |
|---|---|---|---|---|---|
| normal_chat | 16 | 14 | 5548 | 5321 | not_scam, legitimate |
| suspicious_chat | 22 | 22 | 9993 | 10304 | scam, persona |
| voice_call | 27 | 13 | 4519 | 2487 | scam, closed |
| automated_legit_notification | 8 | 6 | 1335 | 883 | not_scam (was unknown) |
| automated_commercial_call | 8 | 6 | 1339 | 897 | not_scam (was unknown) |
| mixed_call | 18 | 11 | 3153 | 2059 | scam, closed |
| detector_outage | 12 | 10 | 4257 | 3920 | needs_review, restricted |
| case_close_with_report | 39 | 39 | 21138 | 20342 | scam, closed |
| **Total** | **150** | **121** | **51282** | **46213** | |

Where the savings come from:

- Calls: fillers ("haan", "hello?") and repeated lines are not sent to detection; a call has a budget of 8
  per-utterance Decisions checks, after which only a prefilter jump or a changed signal triggers one; batch checks
  merge pending lines. A call that turns into a scam after an earlier legitimate verdict forces one batch at once,
  which costs a request but fixes the verdict (see `ARCHITECTURE.md`).
- Automated legitimate calls get a deterministic report, so no report model call.
- Chat: the persona prompt now carries a capped summary and a recent window instead of the whole history. Measured
  with `python testset/v3_persona/prompt_size.py` on six synthetic 20-turn chats: 35.4% fewer prompt characters at
  turn 20 and 16.4% fewer over all 20 turns (see `PERSONA.md`). Early turns are slightly larger.
- `suspicious_chat` uses slightly more input tokens than before because the prompt now carries the conversation
  state (asked questions, collected details) so Meena does not re-ask.

## Cost accounting

Each Cerebras and OpenAI request writes one `usage_records` row (provider, model, operation, input, output and cached
tokens, duration, retries, estimated cost) and a `usage.updated` event without text. `GET /api/v1/usage` sums them by
case, provider, model and operation. Estimates use `config/pricing.json`, whose entries carry the source URL and the
date they were read (2026-12-20); an unverified or missing price gives no estimate rather than a guess. The OpenAI
pricing page does not list the Decisions endpoint, so Decisions rows have no cost estimate. GPT-Live usage is
recorded from `session.closed` `usage.seconds`.

Known gap: Decisions, moderation and report rows are written without a `case_id`, so per-case cost undercounts
them. See `KNOWN_LIMITATIONS.md`.

## Not measured

- Real GPT-Live latency, first-audio time or barge-in time on a phone.
- Twilio jitter, packet loss, carrier behaviour.
- Throughput above 25 simulated sessions, or with more than one uvicorn worker (not supported).
- Real token counts and real cost of a conversation.

## Reproduce

```bash
python scripts/sim_calls.py --sessions 1 5 10 25
python scripts/count_model_calls.py            # add --compare <baseline checkout> for the before column
```
