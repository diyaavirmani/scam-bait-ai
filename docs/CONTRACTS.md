# Contracts

> Historical earlier contracts. See the [current documentation](../README.md) for setup, scope and release verification.

These are fixed before the parallel tracks start. Code lives in `app/models.py` (types), `app/runtime.py` (dependencies) and the stub modules. If a track needs a change here, the integrator makes it.

## Process model

- One uvicorn worker (`uvicorn app.main:app --workers 1`). In-process state (persona memory, per-case locks, event bus) depends on it.
- `app.runtime.Runtime` holds `settings`, `store`, `bus`, `cerebras`, `openai`. Code calls `get_runtime()`. Tests install fakes with `set_runtime()`.
- All timestamps are `datetime.now(timezone.utc).isoformat()` (`app.models.utc_now`). The UI converts them to IST.
- Detection, extraction and the persona read at most `MAX_TEXT_CHARS = 4000` characters of one message. The case record keeps the whole message up to `MAX_STORED_CHARS = 10000` (`messages.received_chars` holds the length that arrived), and the exported transcript states both limits wherever they applied.

## Ownership (each track edits only its own folders)

| Track | Folders | Commits |
|---|---|---|
| Integrator | `app/main.py`, `app/config.py`, `app/models.py`, `app/runtime.py`, `app/store`, `app/report`, `docs/`, root files | 1-3, 13, 20, 21 |
| A core | `app/providers`, `app/detection`, `app/persona`, `app/extraction`, `app/orchestrator`, `config/ensemble.json`, `tests/test_a_*.py`, `tests/fixtures/decisions_sample.json` | 4-11 |
| B channels | `app/channels`, `tests/test_b_*.py` | 12 |
| C dashboard | `app/events`, `app/web`, `tests/test_c_*.py` | 17-19 |
| D voice | `app/voice`, `tests/test_d_*.py` | 14-16 |

Sub-agents never run git. Each writes `.milestones/NN.txt` (git-ignored) when milestone NN is complete: the first line is a summary, and the rest lists the files in it. The integrator then runs the tests, commits and pushes.

## Database (SQLite, WAL, `synchronous=NORMAL`, `busy_timeout=5000`, one aiosqlite connection)

```sql
cases(id TEXT PK, channel TEXT, external_id TEXT, status TEXT, scam_type TEXT, verdict TEXT,
      summary TEXT, created_at TEXT, updated_at TEXT,          -- status: watching|engaged|closed
      victim_report INTEGER,                                   -- 1: the sender reported a loss; guidance only
      review_status TEXT)                                      -- latest human review decision, '' if none
messages(id INTEGER PK, case_id TEXT, role TEXT, text TEXT, ts TEXT,   -- role: scammer|persona
         received_chars INTEGER,  -- characters that arrived; more than len(text) means the record is truncated
         delivery TEXT)  -- persona replies: pending, then sent | failed | unknown (Telegram), returned (API); spoken (call)
intel_items(id INTEGER PK, case_id TEXT, kind TEXT, value TEXT, message_id INTEGER, first_seen TEXT,
            norm TEXT,  -- normalised value for exact network matching (app/networks.py)
            grounded INTEGER,  -- 1: found in the sender message message_id; 0: model suggestion, not evidence
            role TEXT,         -- what the sender used it for (app/evidence.py infer_role), default 'unspecified'
            UNIQUE(case_id, kind, value))
events(id INTEGER PK AUTOINCREMENT, ts TEXT, case_id TEXT, channel TEXT, type TEXT, data TEXT)
evidence(id INTEGER PK, case_id TEXT, kind TEXT, path TEXT, sha256 TEXT, created_at TEXT)  -- kind: csv|pdf|transcript|report
seen_keys(key TEXT PK, ts TEXT)   -- idempotency (Telegram update_id, Twilio CallSid+event)
reviews(id INTEGER PK, case_id TEXT, decision TEXT, note TEXT, reviewer TEXT, created_at TEXT)
                                  -- decision: confirmed_scam | not_scam | needs_more_info (app.orchestrator.apply_review)
evidence_reviews(id INTEGER PK, case_id TEXT, kind TEXT, norm TEXT, value TEXT, decision TEXT, reviewer TEXT,
                 note TEXT, created_at TEXT)  -- one identifier: confirmed | rejected (app.evidence.review_evidence)
```

`external_id` is `tg:<chat_id>`, `api:<sessionId>` or `call:<CallSid>`. Case ids are `c_` plus 12 hex characters.

## Store API (`app.store.Store`, all async)

`init, close, ping`; `get_or_create_case(channel, external_id) -> dict` (returns the open case, or creates one); `new_case(channel, external_id)`; `get_case(id)`; `update_case(id, **fields)` (sets `updated_at`); `list_cases(limit)`; `add_message(case_id, role, text) -> id`; `list_messages(case_id)`; `count_messages(case_id, role)`; `add_intel(case_id, kind, value, message_id, grounded=True) -> bool` (False on duplicate; an ungrounded row is upgraded when the value is later found in a sender message); `list_intel(case_id)`; `network_rows()` (intel shared by 2 or more cases); `add_event(Event) -> id`; `events_after(last_id, limit) -> [Event]`; `add_evidence(case_id, kind, path, sha256)`; `list_evidence(case_id)`; `mark_seen(key) -> bool` (False if already seen).

## Events (`app.models.Event`, SSE and the `events` table)

`{id, ts (UTC ISO), case_id, channel: "telegram"|"api"|"call", type, data}`. Emit with `await app.events.emit(Event(...))`. The bus stores the event first, then fans it out.

| type | data |
|---|---|
| `message.received` | `{role: "scammer", text, message_id, turn}` |
| `persona.reply` | `{text, message_id, turn, mode, degraded, language}` |
| `scam.detected` | `{stage: "fast"\|"final", p_cerebras, p_decisions, verdict: "scam"\|"not_scam"\|"unknown", scam_type, risk, decisions_available, decided_by, recheck: bool}` (emitted for every detection result, including not_scam) |
| `intel.extracted` | `{kind, value, message_id, source, grounded, role}` (only new or newly grounded, validated items; `grounded` false means a model suggestion that no sender message contains, with `message_id` null) |
| `case.summary` | `{summary, status, final: bool, report: object\|null, close_reason?}`; `close_reason` is `sender_left` or `inactive` when the quiet-case sweep closed the case |
| `transcript.partial` | `{call_sid, speaker: "caller"\|"persona", delta}` (not stored) |
| `transcript.final` | `{call_sid, speaker, text, start_ms, end_ms}` |
| `call.status` | `{call_sid, status, from_masked, detail}` |
| `metrics.speed` | `{step, provider, model, ms, queued_ms, retries, tokens_per_s, prompt_tokens, completion_tokens, cached_tokens}` |
| `ratelimit.status` | `{model, rpm_used, rpm_limit, waiting}` (not stored) |
| `task.retrying` | `{step, model, retry_in_ms, reason}` |
| `message.delivery` | `{message_id, delivery}` (what the channel reported for a stored persona reply: `sent`, `failed`, `unknown`, `returned`) |
| `case.reviewed` | `{decision, note, reviewer, verdict, status, review_id}`, plus `loss_claim_by_sender: true` when the reviewer cleared a victim report (a person's decision; `verdict` and `status` are the case's after it) |
| `network.updated` | `{network_id, case_ids, shared: [{field, value, case_count}]}` (emitted by the bus after an `intel.extracted` changes a scammer network) |
| `case.state` | `{revision, dimension, from, to, reason_code, explanation, source, state}` (v3: one per committed transition, emitted only after the database commit; `state` is the whole snapshot with the legacy `verdict` and `status`; clients apply it only when `revision` is newer than what they show) |
| `interaction.classified` | `app.domain.InteractionAssessment` (v3: human, automated or mixed, automation kind, commercial intent, signals; emitted only after the classification was stored) |
| `persona.playback` | `{call_sid, response_seq, state, marks_sent, marks_acked, interrupted_after_ms, audio_ms, played_audio_ms}` (v3: what happened to generated call audio; `state` is queued, played, interrupted, cleared or unknown) |
| `usage.updated` | `{usage_id, provider, model, operation, input_tokens, output_tokens, cached_tokens, audio_input_seconds, audio_output_seconds, duration_ms, queue_ms, retries, measurement, estimated_cost_usd, cost_is_estimate}` (v3: no message text; NULL when the provider did not report a value) |
| `campaign.matched` | `{campaign_id, similarity, new_group, threshold, note}` (v3: a case joined a content-similarity group; a lead for review, not proof of a link) |

The legacy events keep their meaning, but `scam.detected` is a detector opinion, not the case verdict: the verdict is what `case.state` (and `cases.verdict`) says. See `docs/foundation/ARCHITECTURE.md` for the precedence rules.

## Providers

- `CerebrasClient.chat_json(step, model, messages, schema, schema_name, priority, max_completion_tokens, reasoning_effort, case_id=None, cache_key=None, seed=None) -> (dict, CallMetrics)`. It uses the openai SDK with `base_url=https://api.cerebras.ai/v1` and `max_retries=0`, and `response_format={"type":"json_schema","json_schema":{"name":..., "strict": true, "schema":...}}`. Schemas use `additionalProperties: false`, with no `pattern`, `format` or `minItems`, and never `tools` together with `response_format`. `prompt_cache_key` goes in `extra_body`. Speed comes from `time_info` and `usage`. Each call emits `metrics.speed`. On a 429 it waits (Retry-After or a few seconds), emits `task.retrying`, and retries the same model. A 429 that names an hourly or daily bucket raises `ProviderError("rate_limit_quota")`. 5xx or timeouts after retries raise `ProviderError("outage")`.
- Priorities: `PRIORITY_PERSONA=0`, `PRIORITY_LIVE=1` (flag, call batch), `PRIORITY_BACKGROUND=2` (report, re-check).
- `OpenAIClient.decisions(input, questions, cache_key) -> dict` (POST `/v1/decisions`, model `DECISIONS_MODEL`); `moderate(text) -> {flagged, categories}` (`omni-moderation-latest`); `responses_json(...)` (case report only, after a hard Cerebras outage).

## Detection, persona, extraction, orchestrator

- `prefilter(text) -> {score, hits}`: word-boundary, linear-time rules, never a whitelist.
- `cerebras_flag(window, case_id) -> Verdict` and `decisions_verdict(window, case_id) -> Verdict` run in `asyncio.gather` on opening messages. `window` is the last few `{role, text}` turns.
- `combine(cerebras, decisions, regex_score, cfg) -> FinalVerdict` uses the E2 rule with `config/ensemble.json` `{lo, hi, decisions_threshold}`. Any error gives `unknown`, never `not_scam`. An `unknown` final verdict means "needs review": the orchestrator answers in neutral mode (no baiting), keeps the case `watching` and detects again on the next message.
- `persona_turn(case_id, history, key_facts, language, mode, missing_intel) -> PersonaTurn{reply, intel[], summary, still_scam, confidence}` uses `PERSONA_MODEL` only, with `reasoning_effort: "low"` and `prompt_cache_key = case_id`.
- `reply_guard(text) -> (text, flags)`. `detect_language(text)` uses the Unicode script.
- `extract(text) -> [IntelCandidate]` and `validate([...]) -> [IntelCandidate]`. Extraction runs on scammer text only, one message at a time. Values spoken as words, spaced digit groups or spoken punctuation ("nine eight seven ...", "nau aath ...", "98 76 54 32 10", "demo dot payee at the rate okaxis") come from `app/extraction/spoken.py` with source `spoken`: a phone only when all 10 digits are there, an address only with its full grammar, never padded or guessed; doubtful readings are unverified. Corrections ("not 5, it is 6", "sorry, last digit is 4", "galat bola, ...") keep their history.
- `app.evidence.find_source(kind, value, sender_messages)` grounds a model, call-batch or spoken value in the sender's own words: a literal match first (unchanged), else a normalised or corrected spoken form (`find_source_detail` names the method). Persona lines never ground anything. `build_records` puts each identifier of a case in one category (observed, normalised, supported_by_transcript, unverified, corrected, rejected, human_reviewed) with its case, message and character span; only supported records of a confirmed scam that is not a victim report fill suspect fields, and `app.networks` leaves out assistance cases and retracted or reviewer-rejected values.
- `orchestrator.handle_message(case_id, channel, text) -> Reply{case_id, text, degraded, closed, coalesced, turn, verdict, scam_type, mode}`. `mode` is the persona mode actually used (`bait`, `neutral`, `wrap_up`, or `guidance` when the sender reported a loss); `POST /api/v1/honeypot` reports `meta.persona` from it (`safety_guidance` for `guidance`).
- A sender who says they have already lost money (`app.guidance.reports_loss`, English, Hinglish, Hindi) gets the official route at once: 1930, cybercrime.gov.in and their bank. The case is marked `victim_report` and from then on gets only that guidance: no detection, no persona, no baiting. v3: this holds only when the case holds no fraud suspicion yet. A sender already suspected of fraud who claims a loss gets the same safe reply, but the claim is disputed (fraud `needs_review`, reason `loss_claim_disputed`, persona paused) and detection and extraction continue. A reviewer's `confirmed_scam` on a victim report confirms that the reported fraud is real and keeps the person a victim (assistance, no suspect fields, no persona); only `confirmed_scam` with `loss_claim_by_sender: true` (the loss claim was the sender's own trick) clears the victim report (mode transition reason `reviewer_loss_claim_by_sender`). A relative's loss counts only as a loss to fraud, never a transfer by mistake; a message that says the money went to the listener, asks for it to be paid to a UPI handle or account number, or asks for an OTP or PIN is not a loss report; a sentence without a loss that asks the listener to send or give the speaker money vetoes the report, but a plea to get the speaker's own money back does not. Losing something other than money is not a loss report.
- `orchestrator.handle_call_transcript(case_id, role, text, final, *, start_ms=None, end_ms=None, delivery=None) -> str | None` handles calls (`role` is `caller` or `persona`; `delivery` is how much of a persona line was played): Decisions per caller utterance (skipping fillers and repeats, at most `CALL_DECISION_BUDGET` per call unless the prefilter jumps) and qwen batches every `CALL_BATCH_SECONDS`. v3: `register_call_listener(case_id, fn)` tells the voice bridge about committed mode changes (neutral, persona, assistance, automated observation, wrap up, closed). It returns a nudge for `session.instructions.append`, or None. `orchestrator.end_call(case_id)` runs the final batch, closes the case and schedules the report (idempotent). The voice track emits the `transcript.*` and `call.status` events itself.
- `detection.ensemble.detect_opening(window, case_id, on_fast=None) -> FinalVerdict` runs the prefilter, then `asyncio.gather(cerebras_flag, decisions_verdict)`, and calls `on_fast` (stage fast) as soon as the Cerebras flag returns. `detection.ensemble.recheck(window, case_id) -> FinalVerdict` is the background Decisions re-check.
- A case closes at 20 scammer messages, or at 15 or more when the scammer says goodbye, or when `still_scam` is false and Decisions agrees. Closing schedules `report.write_case_report(case_id)` in the background.

## Routes

| Route | Track |
|---|---|
| `POST /api/v1/honeypot` (old contract, `x-api-key`, sessionId `^[A-Za-z0-9_-]{1,64}$`, `message.sender` must be `scammer`) | B |
| `POST /telegram/webhook` (`X-Telegram-Bot-Api-Secret-Token`, `update_id` idempotency, typing indicator) | B |
| `POST /voice/incoming`, `POST /voice/status`, `POST /voice/stream-status`, `WS /voice/stream` | D |
| `GET /api/v1/events/stream` (SSE, `Last-Event-ID` replay), `GET /api/v1/cases`, `GET /api/v1/cases/{id}`, `GET /api/v1/cases/{id}/export.csv`, `.pdf` (both from one immutable evidence package per case version, header `X-Package-Id`; the CSV is UTF-8 without a byte order mark, one row per evidence record), `GET /api/v1/cases/{id}/evidence-package` (the package manifest: every returned file with its SHA-256; the hashes are integrity checks only, not proof that the content is true and no statement on legal admissibility), `GET /api/v1/dashboard` (totals over every case, a page of case rows with counts and identifiers, newest messages; `limit`, cursor `before` + `before_id`), `POST /api/v1/cases/{id}/review` (`{decision, note, reviewer, loss_claim_by_sender}`; `loss_claim_by_sender` defaults to false and is accepted only with `confirmed_scam`, else 422) | C |
| `GET /`, `/chats`, `/calls`, `/intel`, `/networks`, `/cases`, `/export`, `/system` (React SPA from `app/web/dist`, open, no login) and `GET /assets/{name}` | C |
| `GET /api/networks` (scammer networks, open) | C (integrator add-on) |
| v3: `GET /api/v1/cases/{id}/state` (snapshot and transition history), `GET /api/v1/sessions/active`, `POST /api/v1/cases/{id}/evidence/review` (`{kind, value, decision: confirmed\|rejected, note, reviewer}`, one identifier), `GET /api/v1/usage` (usage and cost estimates by case, provider, model, operation), `GET /api/v1/insights/monthly` (`month=YYYY-MM`, IST), `GET /api/v1/insights/range` (`start`, `end`), `GET /api/v1/campaigns`, `GET /api/v1/campaigns/{id}`; all behind `DASHBOARD_TOKEN` when it is set | v3 |
| v3: `GET /health/live`, `GET /health/ready`, `GET /health/voice` (open), `GET /health/diagnostics` (behind `DASHBOARD_TOKEN`) | v3 |
| `GET /health` (DB ping, model self-test result, Decisions availability) | Integrator |

Each track exposes `router` (a FastAPI `APIRouter`) from its package. `app/main.py` includes them.

## Style

No em dash (U+2014) and no emoji anywhere: code, comments, UI copy, docs, commit messages, persona replies. `tests/test_style.py` and `scripts/prepush_check.sh` enforce it.
