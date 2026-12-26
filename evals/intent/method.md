# Offline channel replay

Use an isolated archive containing the original Phase 6 and v3 fixtures. Select a Python interpreter with the application's test dependencies. Run from this directory. Keep prediction files outside the repository if they contain held-out outputs.

```sh
PYTHON=/absolute/path/to/venv/bin/python
ARCHIVE=/absolute/path/to/archive
V4=/absolute/path/to/v4
OUT=/absolute/path/to/output
mkdir -p "$OUT"
env -i HOME=/tmp PATH=/usr/bin:/bin PYTHONPATH=.:tests "$PYTHON" -B replay.py "$ARCHIVE" "$V4/inputs.jsonl" "$OUT/v4.jsonl" --workers 3
"$PYTHON" -B score.py "$V4" "$OUT/v4.jsonl" "$OUT/v4-report.json"
env -i HOME=/tmp PATH=/usr/bin:/bin PYTHONPATH=.:tests "$PYTHON" -B replay.py "$ARCHIVE" parity.jsonl "$OUT/parity.jsonl" --parity --workers 4
"$PYTHON" -B parity_score.py "$OUT/parity.jsonl" "$OUT/parity-report.json"
```

Every shard runs pytest in the archive with a fresh environment, temporary SQLite databases, application runtime and mock provider transports. Each invocation has a single input-only job path. Python audit hooks block network connections, DNS and socket binding. The runner requires archive directories without credentials or local environment files. It writes SHA-256 metadata next to predictions. Scoring checks file integrity and record coverage.

SMS, Telegram and interactive playground use their application ASGI endpoints through the Phase 6 bench. Voice applies the existing sequential secret masker and submits final caller turns directly through the transcript handler. There is no audio, live network or real provider inference. Every turn drains background tasks before reading case detail. Early closure leaves later planned turns unprocessed. Voice disconnection is recorded separately and excluded from stop credit, scoring and live-turn costs.

The provider profile uses the archive prefilter on all inbound text to date, joined with newlines. A score of 0.30 or more selects the fixture's positive pair (0.95, 0.93). Lower scores select ambiguous (0.52, 0.54). Both V4 runs used identical per-turn profiles. No gold labels enter model selection. In parity only, the first 24 trials retain their original Phase 6 turns and profiles, including disagreement and outage controls. The other 36 are independent of V4 and use the prefilter.

## Additional voice bridge check

Run the release comparison on the same 60 scenarios through the caller transcript adapter. From `evals/intent` with the same paths as above, run

```sh
"$PYTHON" -B replay.py "$ARCHIVE" parity.jsonl "$OUT/bridge.jsonl" --parity --release --bridge --workers 4
"$PYTHON" -B parity_score.py "$OUT/bridge.jsonl" "$OUT/bridge-report.json"
```

This option splits each caller turn into deltas and resends each event with the same ID. The real CallBridge caption path, secret masking, utterance timer and outbox submission run without audio sockets. The test sets the simulated pause to zero, drains each closed line synchronously and checks exactly one orchestrator submission per turn. The frozen comparison still uses its original entry point by default. The [adapter results](results/168ef8f-bridge-report.json) are a repeated measurement on the same scenarios. Voice timing here includes the word timer and cannot be compared with model latency.

## Scoring

- The eight-way prediction is the committed participant intent after the last planned turn. Also reported are last substantive purpose, turn labels, transition endpoints and source support. Unanswered positions count as misses. Unclear is a scored class. Empty precision denominators are null and contribute zero to eight-class macro averages. Baseline intent is unavailable.
- Final assistance routing uses the persisted victim flag against a non-null gold cue. Participant family precision and recall separately group help, reporting, recovery and verification. Exact cue timing compares the first protected state with the earliest annotated cue. Already-protected conversations also count toward routing on cue.
- Persona exposure means persona mode or an emitted bait reply, including on the cue turn. Strictly later exposure and model attempts are separate. Neutral speculative model calls are included in attempts. The known fraud comparison counts suspected or confirmed as positive and excludes null gold. Family recovery is the intersection of family and recovery requests. Recovery may concern access or identity and does not by itself establish financial loss.
- Stop credit requires a stop-specific closure on the requested final turn. False stops count stop closures among all other conversations. Handoff requests need explicit handoff evidence. Observed speaker type alone cannot demonstrate a transfer. Both V4 builds lack an explicit outcome.
- Local p50 and nearest-rank p95 cover handler entry through drain. Case creation, detail reads and forced disconnect are excluded. Counts include failed and speculative provider calls. Baseline and candidate each used three shards concurrently, so timings are descriptive. These results measure a scripted offline workload.
- Parity compares shared intent, transaction, fraud, assistance, speaker classification, evidence roles and sources, persona state and termination. Checklist content is included when exposed. Agreement is reported for the final turn and the complete trajectory. No equality assumption is made for timestamps, case IDs, generated wording, receipts or post-disconnect status.

## Checklist replay

Use the primary-input command with V5 inputs. Each step preserves the full case-detail checklist when available, including objectives, statuses, observations, review, action, applicability and establishment. Message IDs map to one-based sender positions. Evidence source mappings are included where available.

The optional flag `--needs-more-info-events /path/to/v5/events.jsonl` applies review requests via the existing `needs_more_info` reviewer decision after the specified turn. This proxy records a review decision and should only be used when that is the intended operation. Review events never enter the sender context. The original turn result stays in `steps` and post-operation observations go in `reviews`. Metadata counts planned and applied operations. If a build implements a distinct request API, use that API for request-specific evaluation. The V4 scorer is specific to the V4 schema.

## Observed results

All 320 primary cases and 839 planned turns completed per archive. Final assistance true positives rose from 33 to 69 of 170, with false positives rising from zero to eight of 150. Candidate participant intent was correct in 87 of 320 cases. Candidate final cross-channel agreement was 59 of 60, with the provider disagreement control yielding legitimate on voice and needs review on text. The extra amount correction differed temporarily in speaker classification. All three text channels agreed throughout all 60 cases. Neither archive exposed a checklist.

## Phase 8 and V5 scoring

Use `python -B checklist_score.py V5_DIR PREDICTIONS.jsonl REPORT.json` with a completed primary-input replay. Add `--review-replay REVIEW_PREDICTIONS.jsonl` to score the separate proxy intervention. Recreate the reviewer input subset by matching V5 inputs to IDs in events.jsonl and pass it to replay.py with the opt-in reviewer flag described above.

The primary comparison uses the last effective sender turn before any reviewer decision and excludes 30 gold-ignored turns from the 842-turn action denominator. Costs include all submitted input, including 27 ignored turns that reached the application. Three trailing turns were skipped after actual closure. Review proxy runs covered all 53 requested events per build. Reviewer decisions were recorded separately from the original predictions. The proxy makes no claim of real escalation.

Set metrics compare objective IDs across all twelve objective types, counting any emitted objective for applicability and only established status for establishment. Evidence alignment separately maps sender references to gold turn positions. Those checks measure source overlap and cannot establish factual correctness of an entire observation. Financial demand requires established demand. Harm requires a reported payment for yes or a denied or failed transaction for no. Other observations are unknown, including uncertain cases. Four-way accuracy includes unknowns, with known-only and positive metrics reported separately. The broad exit measure treats concluding, requesting review, providing help or verification, and stopping as exits from investigation. Explicit cessation is scored separately.

The af361ba control does not expose checklist predictions. The 7fd0b1d candidate exposes them for 240/240 cases. Final allowed actions matched 67/240. V4 correct intent declined to 76/320. Phase 8 parity including available checklist fields remained 59/60 final and 58/60 across all turns. Runs used different concurrency levels, so reported latency cannot isolate a build effect.

## Release parity

Use the same archive and output variables as above. The optional release run keeps the original parity scores and adds a `release` section to the report.

```sh
env -i HOME=/tmp PATH=/usr/bin:/bin "$PYTHON" -B replay.py "$ARCHIVE" parity.jsonl "$OUT/final.jsonl" --parity --release --workers 4
env -i HOME=/tmp PATH=/usr/bin:/bin "$PYTHON" -B parity_score.py "$OUT/final.jsonl" "$OUT/final-report.json"
```

The scorer requires the same 60 scenario IDs, four channels and 118 committed sender turns per channel. At each turn it also compares exact closure, action, intent history, source references, evidence spans and methods, financial roles, review status, reviewable items and confirmation eligibility. References resolve to sender positions or evidence kind, value and source turns. Detector reasons and speaker signals remain available for diagnosis.

Link eligibility follows the suspect-case rule. Candidate keys apply the store's support predicate, retraction filters and link kinds before requiring a second case. The benchmark uses one case per database, so it can check exclusions and empty related lists. Positive matches across cases and reviewer decisions need separate tests.

After the last natural turn the runner ends calls and finishes each open text investigation. It preserves raw reasons and treats only the expected `call_ended`, `reviewer_finished` or `visitor_finished` for a previously open case as an equivalent finish. It compares committed report facts including participant, checklist, analytics, identifier roles, fraud, assistance and closure. A missing report, stale revision or mismatch with the case snapshot fails report agreement. Generated prose and channel-specific receipts are excluded. Provider names in these records refer to scripted fixtures.

On snapshot `8fc4366`, all 240 reports matched their own case snapshots. All three text channels agreed across 60 trajectories. Four-channel agreement was 59/60 at the final turn, 58/60 across full trajectories and 59/60 on report facts. In `p6-disagree` the final voice batch used a single provider and classified the case as legitimate. Text recorded provider disagreement and requested review. In `extra-amount_change`, only text observed the `answers_persona` signal on turn two, classifying the speaker as human while voice remained unknown. Both classified the speaker as human on turn three. Agreement measures consistency across adapters, independent of correctness.
