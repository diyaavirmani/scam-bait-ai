# Evidence and report reliability in Phase 13.5

The unchanged [Phase 13 results](../../evals/release/168ef8f/) and local baseline agree. The application baseline is `168ef8f` and the starting repository revision is `6d28982`. The [review and report changes](../../app/evidence.py) landed in `cf6a0c2`. Development replays ran on the shared checkout while other teams were still changing the surrounding application. The measurements below describe the evidence workstream. The separate V9 conversation holdout did not inform it.

All runs used local synthetic data, real SQLite state and scripted providers. No telecommunication or paid inference took place. These are repeated operations on observed scenarios. Shared-host timings can vary with concurrent work.

## Evidence review

| Original V7 measure | Phase 13 | Corrected |
| --- | ---: | ---: |
| [Channel review outcomes](../../evals/operations_v9/results/v7.channels.json) | 770/776 | 776/776 |
| [Operator-only control](../../evals/operations_v9/results/v7.operator.json) | 770/776 | 776/776 |
| Distinct reviewable references | 522/528 | 524/528 |
| Changes recorded in history and the audit log | 546/550 | 550/550 |
| Duplicate requests without another write | 43/43 | 43/43 |
| Stale revision refusals | 37/38 | 38/38 |
| Report invalidation aligned with committed edits | 746/746 | 746/746 |
| Cross-surface isolation before and after edits | 241/241 | 241/241 |

All six outcome mismatches arose in one investigation. Extraction discarded a written address that the sender immediately corrected, so review lacked a source and revision history. The shared literal reader now retains the old address with its original span. Where both alternatives are explicitly written in one message, a reviewer can confirm its **wording**. The withdrawn address remains rejected even if the reviewer confirms or clears that attestation. It cannot independently support a suspect field, replacement or network edge. A standalone withdrawal does not grant this permission. A later independent occurrence needs its own confirmation. Four repeated occurrences still share an earlier item. A currency-prefixed day pass now parses as a price.

The interpreter applies targeted withdrawals to recent, unambiguous identifiers. Quoted commands, generic apologies around links and multiple plausible targets need care. An early development attempt mistook requests to fix page content for retractions of the page URL. It scored 758/776 and was corrected before acceptance. Six same-scope direct link checks still differ (361/367 matched). Every difference concerned the same withdrawn address between v7-124 and v7-143. Keeping it out of the active graph is deliberate. V7 counts evidence kinds while the application evaluates supported objectives. The channel run's checklist change flag matched 309/746, previously 310/746. The changes concern v7-e0365, v7-e0467 and v7-e0729. Neither metric is a review accuracy measure.

## Monetary interpretation and report state

| Frozen V8 measure | Phase 13 | Corrected |
| --- | ---: | ---: |
| Initial report packages and current JSON | 200/200 | 200/200 |
| Updated and historical JSON revision pairs | 142/142 | 142/142 |
| Initial totals compared directly by role and currency | 198/200 | 200/200 |
| Exact currency, value, turn, span and role | 155/182 | 162/182 |
| Requests | 55/58 | 58/58 |
| Reported payments | 33/33 | 33/33 |
| Failed and denied payments | 39/40 | 40/40 |
| Claimed rewards | 16/16 | 16/16 |
| Quoted prices | 11/15 | 15/15 |
| Historical superseded amounts with their original values | 1/20 | 0/20 |
| Direct links within the permitted scope before and after review | 82/82 | 82/82 |
| Update postconditions | 71/100 | 71/100 |
| Recovery outcomes | 19/40 | 19/40 |

The original [scorer](../../evals/reporting/v8_score.py) derives totals from its own view of the mentions. The [additional observer](../../evals/operations_v9/v8_projection.py) checks the totals in the saved report. The candidate gained two correct totals without losing any (198 retained). It gained eight exact mention matches and lost one previously exposed superseded value (154 retained, 19 still missed). Role and span precision was 162/166. Three historical quotes and one balance still used those roles despite expected supersession.

Earlier parsing lost shared payment verbs across currencies, read service failures as payment failures, and confused quoted prices, requested fees and rewards. Role selection now uses clause boundaries, sender attribution and the nearest grounded monetary expressions. A correction such as a failed transfer without a repeated amount can revise an immediately preceding claim. A revised price can replace an existing demand. A bare correction cannot establish another completed payment. The product reports these as participant statements. Totals are grouped by role and currency, and repeated references do not multiply a claim.

The application preserves the transcript and restricted version history. It omits withdrawn monetary values from current report facts, including one formerly visible value. The new `financial_history` separately stores message, span and correction references for explicit supersessions without copying the old number. It located 13/20 superseded mentions with 13/13 precision. As more withdrawn figures are excluded from the current report, active mention spans decreased from 175/182 to 169/182 and identifier references from 373/398 to 367/398. The 90% supersession target remains unmet. Ambiguous changes of branch, time period, unit price or account balance can still appear as separate quotations or unverified claims. Recovering implicit corrections safely requires clearer links between claims.

Report input schema 12 invalidates stale projections while retaining prior versions. A lost final event cannot announce an available report over SSE. Startup reconciliation can recover an interrupted write. A committed review also triggers refresh directly, even when persisting the secondary network notification fails. These faults were covered in [new application tests](../../tests/test_financial_reliability.py). The historical recovery score does not address every fault.

## Every V8 update and recovery discrepancy

[Per-operation inventory](../../evals/operations_v9/results/v8.projection.json) maps **every** event and recovery ID to its category. The [strict result](../../evals/operations_v9/results/v8.strict.json) remains authoritative. The following additional projection uses the same replay. It records a compatible contract separately, without changing the original labels, scorer or denominators.

| Operation | Count | Finding |
| --- | ---: | --- |
| Confirm, reject or correct | 65 | All expected postconditions matched. All 20 original correction values were ungrounded suggestions. Nine pre-rejection links were across isolated surfaces. These initial assumptions differ from the fixture. |
| Duplicate item decisions | 6 | Unchanged state after redelivery. |
| Finish | 10 | The original scorer refuses expected totals and preserved references. All ten closed with current reports, matching totals and intact active sources. A separate Phase 13 check matched 9/10. |
| Duplicate finish | 2 | The same scorer condition applies. Both complete snapshots remained unchanged. |
| Explicit relationship review and repeats | 15 + 2 | Unsupported. Links change through underlying evidence review. No independent relationship approval API exists. |
| Ordinary recoveries | 19 | Strict passes. |
| Recovery before correction | 4 | The prior suggestion is absent from participant messages. Pre-commit failure preserved the actual unchanged snapshot, with the expected corrected state on retry. |
| Recovery before rejection | 1 | The other investigation was on a different surface. The actual prior snapshot remained unchanged and retry succeeded. |
| Finish recovery | 5 | All five passed closure, totals and source checks. Phase 13 matched 4/5 in its supplemental replay. |
| Relationship fault injection | 8 | Unsupported relationship review for cache invalidation, commit, duplicate delivery, projection, reader, validation, worker and write faults. |
| Finish fault injection | 3 | No finish operation corresponding to evidence validation, stale observation revision or the review-specific invalidation fault. |

The compatible checks passed **83/83 supported update postconditions** and **29/29 supported recoveries**. All 29 required an injected fault, one logical change, successful retry, unrelated investigation preservation and an available report. The strict results remain 71/100 and 19/40. Surface isolation intentionally precludes 21 before-review and 12 after-review matches across 38 cross-surface comparisons.

## V9 deterministic operation supplement

The [inputs](../../evals/operations_v9/inputs.jsonl) and [expectations](../../evals/operations_v9/expected.jsonl) were fixed before replay. The evidence developer authored these synthetic transitions separately from the sealed conversation challenge. They provide deterministic checks on application state. They do not measure unseen conversational quality. The [runner](../../evals/operations_v9/run.py) uses a fresh disposable database for each transition and controls initial eligibility through the existing V8 fixture. It exercises source, reviewer and checklist references, versioning, JSON integrity, mirrored relationships and isolation. It uses API, call, SMS and Telegram case types without simulating transport.

The original harness gave the peer **both** addresses in every correction scenario, although the expectation assumed only the original address was shared. The independent replacement correctly kept a link. All 25 resulting misses are retained. The separate `--single-support` control gives the peer only the original target. Neither the assertion nor any input or label file changed. The distinction was identified after seeing failures, so this control is an observed diagnostic.

| Transition | Count | Baseline | First local build | Corrected | Baseline, single support | Corrected, single support |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Participant withdrawal | 30 | 0 | 27 | 30 | 0 | 30 |
| Supported correction | 25 | 0 | 0 | 0 | 25 | 25 |
| Reconsideration | 20 | 20 | 20 | 20 | 20 | 20 |
| Financial review | 20 | 20 | 20 | 20 | 20 | 20 |
| Supersession | 15 | 6 | 14 | 15 | 6 | 15 |
| Relationship invalidation or independent support | 15 | 15 | 15 | 15 | 15 | 15 |
| Material report update | 15 | 15 | 15 | 15 | 15 | 15 |
| Duplicate or immaterial update | 10 | 10 | 10 | 10 | 10 | 10 |
| Interrupted generation and recovery | 10 | 10 | 10 | 10 | 10 | 10 |
| Total | 160 | 96 | 131 | 135 | 121 | 160 |

The first build missed three email withdrawals after a preceding written “at” and one amendment to an existing demand. The corrected run gained 39 over baseline, lost none, retained 96 correct and left 25 contract disagreements. See the [original, observed and control results](../../evals/operations_v9/results/). A second complete run of each peer fixture reproduced every scored outcome and failure ID. These operations use scripted models. The timing samples cover 136 review API writes and 160 initial target report writes, excluding peer setup. Median / p95 rose from 19.74 / 34.68 to 21.84 / 44.14 ms for reviews and 30.06 / 45.93 to 33.63 / 58.20 ms for reports under varying concurrent load. A second replay measured 16.89 / 22.76 ms and 25.94 / 33.65 ms under lighter load. These observations do not isolate the cost of any one correction.

| SHA-256 | File |
| --- | --- |
| `4d38daa12a8ab484b9da96a74cf06b0906cbd45c5c0fd3d00e10520ead1877c2` | inputs.jsonl |
| `8f8b4abfa75d716d6ad73aa77acd3eacd2795954455100a5fb6ba325da8f5a46` | expected.jsonl |
| `01abce4ad0a9c61b98c3171ed879bc0de0839d8995465664baf6c9130fbd8df9` | Original development runner before the peer control |
| `884208ad83bf83a00532cc50b1c1f5e1e3fa1c06126335ddde3120c120fe843d` | run.py with opt-in peer control |
| `81a23916a783df01df0e09c6c9ff664c6259fabc574a9567d57e0081495564ab` | v8_projection.py |

### Reproduction

Use the repository Python environment from the checkout in an offline shell without credentials. See the [V7 method](../../evals/review/method.md) for its replay flags and the [V8 method](../../evals/reporting/method.md) for historical context.

```sh
mkdir -p out/operations
export PYTHON_DOTENV_DISABLED=1 PYTHONPATH=.:tests:evals/reporting
python -B evals/operations_v9/v8_projection.py --out out/operations/v8
python -B evals/operations_v9/run.py --out out/operations/strict.json
python -B evals/operations_v9/run.py --single-support --out out/operations/single.json
```
