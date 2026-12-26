# Release verification | ScamBait AI

**Local demonstration verified. Public submission and operational deployment remain blocked.** The release review started at `baac7f4`. The application tested was [168ef8f](https://github.com/diyaavirmani/scam-bait-ai/commit/168ef8f0af29f1ccc26de6ff0b0adcc9b1a4f9a0). All four [application CI jobs](https://github.com/diyaavirmani/scam-bait-ai/actions/runs/52019114821) passed. The subsequent handoff adds documentation, configuration examples, benchmark artifacts and a synthetic voice bridge check. It does not change the application.

## Reproduce the local release

Start with the [quickstart](../../README.md#quickstart) and the [environment guide](../configuration.md). The verification used a clean `git archive` of the authorized application commit, a fresh virtual environment with Python 3.12.14 on macOS and Node 22.24.0. The clean tree contained no inherited secrets or runtime database. Installations used the locked requirements and npm lockfile. The backend served the checked-in dashboard. The following commands run from the project root with the virtual environment active.

```sh
python -m pip check
python -m pytest -q -p no:cacheprovider -rs
python -m pytest -q -p no:cacheprovider tests/test_v3_eval_*.py
python -B scripts/eval_offline.py
python -m evals.run --suite offline --out out/evals
python scripts/sim_calls.py --sessions 1 5 10 25
(cd dashboard && npm ci --no-audit --no-fund && npm run build)
(cd dashboard && node --test tests/phase1.cjs tests/phase2-*.cjs tests/phase5.cjs tests/phase6.cjs)
git diff --exit-code -- app/web/dist
```

The browser tests require the separate [local browser toolchain](phase12-ui-regression.md#evidence-and-reruns). There is no package lint task. Git comparisons apply in a checkout. For the clean archive we used `diff -qr` on the rebuilt and committed asset trees.

| Check | Result |
|---|---|
| Python dependency check and backend import | No broken requirements. Offline startup needed no provider account. |
| Full Python suite | 2,442 passed, zero failures, one skip, zero expected failures in 283.86 s. The Linux DejaVu Sans path was absent on macOS. The separate macOS font case passed. |
| Dataset and split checks | 30/30 passed, also included in the full suite. |
| Dashboard | TypeScript and Vite passed. Byte-identical committed assets. 41/41 frontend tests. |
| Local Chromium with actual FastAPI | Six operator workflow groups, 14 visitor groups including eight guided reports, all ten [browser journeys](phase12-ui-regression.md), 130/130 width checks. |
| Clean visitor | Anonymous root redirected to the playground. App, health, liveness and readiness returned 200. Voice returned 503 as configured. Diagnostics, case list and operator event stream returned 401. |
| SQLite recovery | Reopened a disposable file-backed case, backed it up with SQLite's online API, checked integrity and restored into another fresh file. The stored message matched before and after. 18 tables, schema user version 2, local file mode 0600. |
| Reports | Inspected English, Hinglish and Hindi material across multi-page PDFs and JSON. The optional local shaping toolchain and a suitable font retained Hindi. A missing font can lead to a fallback marker. Verify fonts on the intended host. |

The public-style demo ran on loopback in a fresh browser, using `.env.example` and one worker. One measured launch took 4.398 seconds to ready. The [visitor API example](../api.md) took 322 ms. The wrapper `bash scripts/run.sh` also reached simulated readiness in a clean shell. These single samples include local contention. They cannot predict hosting latency.

## What changed and what remains

* The [import](../../MIGRATION.md), [original engineering record](../foundation/FINAL_REPORT.md), Phase 1 and 2 regression tests, [Phase 3](phase3-summary.md) and [Phase 3.5](phase35-summary.md) remain available. No separate Phase 4 release was present. The current tests exercise inherited and extended access, privacy, consent and usage controls. This is not a security certification.
* [Inbound communications](phase5-summary.md) and the [isolated playground](phase6-summary.md) share the orchestrator. [Routing through reporting](routing-through-reporting.md) covers phases 7 to 11. [Browser checks](phase12-ui-regression.md) and [performance](frontend-performance.md) document the dashboard changes.
* The final changes added credential-free offline operation, tightened withdrawal and help handling, fixed reviewer attribution in reports and preserved evidence collection for disputed recovery follow-ups. A regression on a conditional delivery instruction reduced the lifecycle score to 138 before a recipient-attribution correction restored 139. A slow extraction test passed after narrowing token processing. No benchmark, deadline or assertion was relaxed.
* The service remains single-process. The [Render configuration](../../render.yaml) is only for a disposable, isolated demo. An operator service needs its own protected storage and access configuration. [Operations](../operations.md) covers rollback and backups. No prior working cloud deployment was established.

## Evaluation results and trade-offs

These are separate controlled measurements. External providers and delivery were disabled. No previously recorded model output was used as a live benchmark. An abstention loses strict classification credit. The optional old-repository comparison was omitted. The excluded repository was never needed.

| Suite | Earlier result | Release result |
|---|---|---|
| Detection lexical fixtures | Same 122-row test split | 66 TP, 27 FP, 13 FN and 16 TN. F1 0.767. [Replacement rows](../../MIGRATION.md) rule out natural-language accuracy claims. |
| Extraction | Fixed gold sets | 26/28 exact written rows, 42/42 exact spoken rows. |
| Original lifecycle | Migration 12/167, Phase 3 138/167, Phase 3.5 139/167 | 139/167 strict, 154/167 legacy, zero crashes, zero prohibited-output cases. Three of 96 non-scam cases engaged, down from four. |
| Ordered transitions | Migration 229/380, Phase 3 367/380, Phase 3.5 369/380 | 369/380 |
| V1, 256 cases | Phase 3.5 fraud 148/184, help 52/52 | 147/184, 52/52. Mixed handoffs 20/20. No persona from the help cue. |
| V2, 120 cases | 55/78, 29/30 | 54/78, 29/30. Mixed handoffs 15/15. No persona from the help cue. |
| V3, 300 cases | 126/200 binary, 36/70 help, 33/62 stops, 18/60 mixed handoffs | 123/200 binary, 70/70 protected at cue, 67/70 first exactly on cue, precision 70/78. Stops 62/62, 0/68 false stops, 17/60 mixed handoffs. |
| V4 | First candidate 87/320 strict | 239/320 strict, macro F1 0.721. Help 166/170, precision 166/173, recovery 30/40. No persona response at or after the 170 assistance cues. |
| V5 | First candidate 67/240 allowed actions | 102/240 allowed, 166/240 intent, 89/96 assistance, 0/96 persona from the cue. Exact applicable sets 0/240. |
| V6 | 218/450 related pairs initially | 450/450 in fixture scope, no false matches over 28,230 negatives. Groups after updates 48/48. |
| V7 | 770/776 on each route | Same. 546 audited changes per route. One withdrawn value caused six mismatches. |
| V8 | 200/200 current reports, 46/182 exact monetary mentions | 200/200 current packages, 142/142 revision pairs, 198/200 totals, 155/182 exact mentions. Original update and recovery scores stayed at 71/100 and 19/40. |
| Outage and timeout | Separate scripted failure arms | 167/167 each. No crash or persona engagement and no case became legitimate from unavailability. |

**Earlier regressions remain visible.** In V1 and V2 two ordinary Hindi notifications end with a no-reply instruction. Honoring that instruction leaves the assessment unknown. We preserved suppression. V3 binary and mixed-handoff scores remain below Phase 3.5. All 35 explicit withdrawal turns were silent. Of 27 farewell turns, 12 returned the HTTP goodbye acknowledgement. None of 62 subsequent probes produced output. Persona responses from the assistance cue were 0/70.

V1 and V2 use [the frozen runner](../../evals/challenge/measure.py) and original inputs. V3 used the independent, separately held scorer and sealed inputs described in [the earlier report](phase35-generalisation.md). A fresh clone alone cannot reproduce that private replay. The original testset and V1 and V2 inputs are unchanged. All 32 manifest entries in V4 through V8 were checked against the separately frozen input files and SHA-256 digests. [Intent and checklist results](intent-and-checklist-results.md) include both confusion matrices and unmodified first passes. [Relationships, reviews and reports](relationships-to-reports.md) separates original scores from additional comparisons. After first evaluation every later run is an observed regression check.

## Channels and case consistency

The [adapter replay](../../evals/intent/results/168ef8f-bridge-report.json) exercised 60 distinct conversations through four adapters, 240 executions and 472 sender turns. It delivered duplicate transcript deltas to CallBridge, asserted one submission per voice turn and used the actual SMS, Telegram and playground application endpoints. It agreed with the [final-transcript run](../../evals/intent/results/168ef8f-parity-report.json). All four agreed on final semantics and report facts for 59/60 scenarios and on the full path for 58/60. All three text adapters agreed for 60/60. All 240 reports matched their own case. A disagreement fixture followed the voice batch path differently. One interim speaker observation differed before reconverging. This comparison uses a fresh isolated database per case. Positive relationships are tested separately.

The synthetic call harness passed every recorded condition at 1, 5, 10 and 25 sessions. Median greeting times were 19, 29, 61 and 165 ms. Median turn times were 256, 256, 257 and 258 ms. The tests checked interruption, delayed final lines, one closure, bounded buffers, no lost lines or cross-session mixing and report scheduling. They cannot establish real telephone capacity or network quality. Telegram registration is manual. No bot or phone webhook was changed.

The original lifecycle replay logged 1,192 scripted operations across 167 cases. V4 logged 2,064 across 839 turns compared with 3,108 on the earlier baseline. No extra planning provider or persistent checklist store was added. The [timing and provider tables](intent-and-checklist-results.md) cover fallback and speculative attempts. V4 recorded 16 persona-model attempts at or after an assistance cue despite zero delivered persona replies. The absence of a reply does not mean zero provider work.

In the [three-case rehearsal](../demo.md) a reviewed fictional job link matched a second demand. Removing its only support eliminated that relationship in both cases and refreshed the first report to version 3. A separate participant who reported paying received guidance without suspect identifiers. The operator journey confirmed INR 800, replaced INR 600 with the supported INR 800 and rejected a shared handle. Live evidence counts, checklist, relationship membership and versioned report data changed together. Historical exports remained accessible under the original permissions.

## Release checklist

| Gate | Status and remaining action |
|---|---|
| Source and configuration | Compiled assets retained, local recordings and browser output ignored. No runtime dependency added during release preparation. Legacy guides are marked historical. |
| Publication hygiene | The local credential scan covered reachable main history and staged files with network access disabled. Matches included synthetic examples, configuration names and digests. No active key was established. Treat scans as incomplete evidence. Three superseded dashboard captures were removed because of a possible real test chat identifier. Historical copies remain. Resolve privacy and permissions before making history public. |
| Rights | Preserve the dataset attribution. No project-wide licence was found. Confirm rights to the inherited source and artwork before distribution. |
| Model and channel verification | Offline only. Authorize a bounded model trial separately. [Channel setup](../CHANNEL_SETUP.md) requires explicit approval before live changes. Do not advertise live operation. |
| Demonstration hosting | No authorized hosting project or deployable connected session was identified. Confirm the destination for `scambait-synthetic-demo`. Validate signed-out HTTPS, readiness, private-route denial, visitor isolation, review, events, downloads, mobile view and restart behavior on that host. |
| Submission | [Prepared descriptions and link checks](../submission.md) and [narration](../demo.md) are ready for review. Public source, deployment and video URLs, authenticated form checks, project eligibility and submission approval remain outstanding. |

**Recommendation.** Keep the local demonstration available for review. Withhold public submission until the privacy, access and publication gates are resolved. Do not authorize unrestricted operation on these measurements. Improve uncertain intent, speaker attribution, checklist grounding and report corrections before relying on unattended decisions.
