# Architecture after the v3 foundation work

Baseline: `a608f87` (see `BASELINE.md`). This document covers the backend; the dashboard was not redesigned.

## What stayed the same

The product is still an India-focused, defensive fraud-intelligence system with three responsibilities:

1. **Detection** (`app/detection`): regex prefilter, Cerebras `qwen-3.8-27b` flag and OpenAI Decisions, combined by the E2 rule. Unchanged in this phase, apart from the new automated-call classifier next to it.
2. **Persona** (`app/persona` for chat on Cerebras `gpt-oss-120b`, `app/voice` for calls on GPT-Live `gpt-live-1`): Meena, a fictional retired schoolteacher, engages only suspected fraud.
3. **Extraction and evidence** (`app/extraction`, `app/evidence.py`, `app/web/export.py`): validated identifiers, grounded in the sender's own words, exported as a hashed package.

Channels, contracts and storage are unchanged: `POST /api/v1/honeypot`, Telegram, Twilio `<Connect><Stream>` bidirectional Media Streams, SQLite (WAL, one writer connection), SSE with `Last-Event-ID` replay, the React dashboard and the `/alt` pages. One uvicorn worker is still required.

## What was wrong before

The old orchestrator kept a single verdict string plus booleans (`confirmed`, `closed`, `legit_close`, `victim_report`). Each path wrote the verdict its own way, so:

- a call started as Meena before any detection (Defect 1);
- the call path never ran the loss-report check that chat had (Defect 2);
- call checks never stored a legitimate verdict, and a scam verdict was sticky, so the dashboard (which showed detector events) and the database disagreed (Defect 3);
- a reviewer's decision did not reach a live call (Defect 4);
- per-case state, voice call entries and persona memory were never freed (Defect 10).

## Session state (app/domain.py, app/orchestrator/session.py)

Each case has independent dimensions, stored as columns on `cases` (additive migration, `tests/test_v3_migration.py`):

| Dimension | Values |
|---|---|
| transport (calls) | created, connecting, live, disconnecting, ended, failed |
| interaction | unknown, human, automated, mixed |
| fraud | unknown, suspected, confirmed, legitimate, needs_review |
| commercial | unknown, promotional, transactional, service, other, none |
| mode | neutral, clarification, persona, assistance, automated_observation, wrap_up, closed |
| review | unreviewed, confirmed_by_reviewer, rejected_by_reviewer, more_info_required |

The legacy columns are derived, never written separately: `cases.verdict` is `scam` for suspected or confirmed, `not_scam` for legitimate, else `unknown`; `cases.status` follows the mode. `decision_revision` counts committed changes.

Transition rules, in short (full tables in `app/orchestrator/session.py`):

- `closed` and the transport end states are terminal. `assistance` can be entered from any open mode and then only leads to `closed`, except that a reviewer who confirms the scam and marks the loss claim as the sender's own trick (`loss_claim_by_sender`) clears the victim report and moves the case back to neutral (reason `reviewer_loss_claim_by_sender`). A plain `confirmed_scam` on a victim report confirms the reported fraud and keeps the person a victim.
- `persona` only from neutral or clarification (from automated observation it steps through neutral), and only while fraud is suspected or confirmed, the case is not a victim report, no reviewer rejected it, and the current segment is not automated. Persona can go back to neutral when that stops being true.
- `confirmed` fraud is set and left only by a reviewer. After a reviewer confirms or rejects, detectors cannot change the fraud value. A person reporting a loss is never made a suspect.
- `legitimate -> suspected` needs a detector final verdict, not a provisional one.
- Interaction and commercial intent are changed only by the classifier and never go back to unknown; `mixed` is final.
- Each dimension lists who may change it (`SOURCES`): for example only a reviewer changes the review state.
- A change the table does not allow is rejected with reason code `invalid_transition` and never applied.

## One resolver (app/orchestrator/policy.py)

Precedence, highest first: closed lifecycle, human review, assistance (victim report), detector final verdict, provisional verdict, detector failure.

- Every detector request carries a dispatch sequence number. Final and provisional results are tracked separately: a final result is discarded (`stale_result`) only when a newer final result was applied, a provisional result when a newer final or provisional result was applied. A result that changed nothing does not count as applied. Reviews win in any order.
- A loss claim (`reports_loss`) makes a victim report only when the case holds no fraud suspicion yet. A sender already suspected of fraud who claims a loss (a refund scam: "I lost my rent money, send it back") gets a safe reply, fraud `needs_review` (`loss_claim_disputed`) and the persona paused, while detection and extraction continue until a final verdict or a reviewer decides.
- A provisional "safe" never declares a case legitimate. A final "not a scam" overturns a provisional scam, unless it was dispatched before the provisional scam that made the case suspected: then it is discarded (`older_than_provisional`) and a fresh batch judges the newer words at once. Two final verdicts that disagree give `needs_review` (`conflicting_final_verdicts`).
- On a call, a provisional scam after an earlier final "legitimate" gives `needs_review` and forces a final batch on the new words at once.
- A detector failure or timeout gives `needs_review` with engagement restricted; it never authorises the persona.

## Commit, then announce (app/orchestrator/state.py)

`Store.commit_state` writes the new dimensions, the legacy columns and one `case_transitions` row per change in one transaction, checking the expected revision. Only after it commits:

1. a `case.state` event goes out with `{revision, dimension, from, to, reason_code, explanation, source, state}`;
2. registered call listeners are told about a mode change (`register_call_listener`), so the voice bridge switches instructions or ends the call.

A failed write emits no event and leaves memory unchanged. The dashboard applies `case.state` only when its revision is newer than the one it shows, and no longer reads verdicts from detector events (`dashboard/src/lib/store.ts`).

## Agent flow

```
inbound text or caller utterance
  -> persist first (OTP/PIN/CVV and purpose-named codes masked, including spoken digits)
  -> assistance check (reports_loss): victim -> mode assistance, guidance, no suspect records
     (a loss claim from an already suspected sender is disputed instead: needs_review, persona paused)
  -> automated-call classifier (calls; local, no model): interaction, commercial intent
  -> detection (skipped for fillers, repeats, over the per-call budget; immediate on a prefilter jump)
  -> resolver -> commit -> case.state -> listeners
  -> persona only in mode persona (chat reply, or GPT-Live instructions on a call)
  -> extraction (regex + spoken-number reader) -> grounding against sender messages -> intel rows
  -> at close: report (deterministic for victims and automated legitimate calls), campaign match, evidence package
```

## Voice bridge (app/voice)

See `VOICE_RELIABILITY.md` for detail and doc sources. In short: a disclosed neutral assistant starts every call; Meena's instructions are sent only on mode `persona`. Audio arriving before `session.started` is buffered (3 s, 24 KB, 400 frames at most) and flushed once in order. Each response's playback is tracked through Twilio marks, so a persona line is stored as `played`, `interrupted` or `unknown`. There is at most one `clear` per response; barge-in is judged on whole words, and acknowledgements ("haan", "accha", "theek hai", "ठीक है") do not interrupt. Shutdown keeps reading for transcript deltas until `session.closed` or a deadline, then flushes and drains before `end_call`; a line the orchestrator has not taken by then is never cancelled midway, and lines still queued are stored afterwards, masked and flagged late. Every send is bounded (`VOICE_SEND_TIMEOUT_S`), so a stalled socket cannot block hang-up. Captions are redacted cumulatively (digits and spoken digit words) and never carry raw deltas; a caller line is masked with the previous line as context, so a code said just after "my OTP is" is masked too.

## Failure handling

| Failure | Behaviour |
|---|---|
| Detector error or timeout | needs_review, persona restricted, uncertainty kept |
| Extraction error | the message is stored; no intel from that message |
| Report error | case data kept; export marks the report unavailable |
| GPT-Live connect failure or no `session.started` within 12 s | error status, transport failed, stream closed (no indefinite silence) |
| Database write failure on a state change | no success event, in-memory state unchanged |
| One call's provider fails | other calls continue (`scripts/sim_calls.py` checks this) |

## Data lifecycle

Stored per case: messages (secrets masked), intel items with provenance, events, transitions, usage rows, reviews, evidence files. Retention purge (`scripts/purge_cases.py`, dry run by default) deletes a case and its derived rows and files. In memory: per-case state is evicted after close (120 s grace), bounded at 2000 states; voice call entries leave after 600 s as bounded tombstones; persona memory is LRU-bounded at 1000 cases. See `PRIVACY.md`.

## Concurrency limits

Everything runs in one process on one event loop. Per-case locks, the call registry, persona memory and the event bus are in-process. Concurrent calls are isolated within that process (simulated up to 25 at once, `PERFORMANCE.md`). No multi-process or multi-host deployment has been built or tested: keep `--workers 1`.

## Future scaling (not built)

To run more than one worker: move per-case locks and listener fan-out to Redis (or Postgres advisory locks plus LISTEN/NOTIFY), move SQLite to Postgres (the store is already behind one class with explicit transactions), and run reports, campaign matching and batch analysis in a worker queue separate from the latency-sensitive call path. Do this only after measuring a real need.
