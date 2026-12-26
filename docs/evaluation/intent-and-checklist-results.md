# Participant intent, investigation checklists and channel agreement

**At `6acc9d8` and `168ef8f` the system routed 166/170 V4 assistance cases to help and honored 47/47 explicit stops.** It flagged only 14/60 known fraud cases. In V5, 102/240 final actions matched an allowed action. A reviewer should check the evidence and the recommended next step before acting.

The [final V4](../../evals/intent/results/168ef8f-v4-report.json), [V5](../../evals/intent/results/168ef8f-v5-report.json) and [parity](../../evals/intent/results/168ef8f-parity-report.json) reruns matched all scores and call counts on `6acc9d8`. The tables retain those earlier timings. The final run shared the machine with other tests. Median / p95 turn time in milliseconds was 30.9 / 55.5 for V4, 33.4 / 59.4 for V5 and 34.6 / 54.2 for parity. Voice turns alone took 13.6 / 29.5, 11.5 / 27.3 and 18.4 / 29.3 respectively.

## What the benchmarks measure

The first independent V4 comparison paired `55ad360` with `af361ba`. The first independent V5 comparison paired `af361ba` with `7fd0b1d`. Later runs reuse those inputs after results were available. Treat them as regression checks. Channel parity is a separate consistency benchmark.

Read the [replay and scoring method](../../evals/intent/method.md) and [archived reports](../../evals/intent/results/). The release reports cover [V4](../../evals/intent/results/6acc9d8-v4-report.json), [V5](../../evals/intent/results/6acc9d8-v5-report.json) and [parity](../../evals/intent/results/6acc9d8-parity-report.json). Each records the input and prediction hashes. Full subgroup counts, turn matrices and invocation breakdowns are in the reports.

SMS, Telegram and playground use local application endpoints. Voice uses final caller transcripts. Provider responses are scripted from the prefilter or fixed control profiles. No provider inference, audio, external delivery or paid usage was measured. Timings are local p50 / p95 milliseconds from handler entry through background drain. Attempts include failed and speculative model calls. Worker counts vary, so timings cannot isolate a build effect.

## V4 · 320 conversations, 839/839 turns observed

Final intent uses the last planned turn. There are labels on 755/839 turns. P, R and F1 are precision, recall and harmonic mean. Percentage triples use that order. Binary counts list true positives, false positives, false negatives and true negatives in that order. Assistance counts use the persisted protection flag. Unavailable outputs are marked n/a.

| Build | Final intent | Turn intent | Macro P / R / F1 (%) | Assistance counts | Fraud counts | Stops | Workers | Turn ms | Attempts/turns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `55ad360` | n/a | n/a | n/a | 33 / 0 / 137 / 150 | 14 / 8 / 46 / 222 | 17/47 | 3 | 28.3 / 42.0 | 3108/839 |
| `af361ba` | 87/320 | 228/755 | 46.1 / 28.8 / 25.7 | 69 / 8 / 101 / 142 | 12 / 3 / 48 / 227 | 17/47 | 3 | 27.7 / 42.1 | 2838/839 |
| `7fd0b1d` | 76/320 | 215/755 | 44.7 / 25.2 / 21.5 | 58 / 6 / 112 / 144 | 13 / 3 / 47 / 227 | 17/47 | 2 | 27.5 / 44.8 | 2906/839 |
| `8fc4366` | 228/320 | 470/755 | 81.3 / 70.2 / 69.5 | 156 / 7 / 14 / 143 | 14 / 0 / 46 / 230 | 47/47 | 3 | 28.1 / 51.1 | 2197/839 |
| `6acc9d8` | 239/320 | 501/755 | 83.5 / 73.4 / 72.1 | 166 / 7 / 4 / 143 | 14 / 0 / 46 / 230 | 47/47 | 3 | 20.5 / 33.3 | 2064/839 |

**Assistance timing.** Of 170 labeled cues, 146 first routed exactly on cue, 2 early, 18 late and 4 never. Protection was active at 148/170 cues. Separately, 148/170 cue turns had a help, reporting, recovery or verification intent. The final route had precision 166/173 and recall 166/170. Of 40 recovery requests, 39 received protection and 19 entered the reported-loss route. Recovery can concern access or identity without a financial loss. No assistance case was marked suspect (0/170).

**Overlapping subsets.** Protection covered 39/39 family assistance cases, including 9/9 family recovery cases, 42/44 quoted assistance cases and 67/68 late requests for help. Stop lookalikes yielded 0/49 false closures.

**Exposure.** On or after the cue, 0/170 cases had persona mode or a bait reply, 0/170 had a strictly later exposure and 16/170 had a persona model attempt, including speculative calls. At the final turn prohibited persona use was 0/265. False stops were 0/273 and premature closures 0/320. All 47 stop closures recorded sender withdrawal. Forced voice disconnects earn no credit.

**Fraud assessment.** The binary score excludes 30/320 cases with unknown labels. Suspected or confirmed counts as positive. Across all cases 14/320 were suspected, 214/320 needed review, 90/320 remained unknown and 2/320 were legitimate. An intent of suspected fraud does not itself activate that assessment.

**State changes.** Exact intent paths and exact edges each matched 26/71. Endpoints matched 53/71. Final intent cited a labeled source in 298/320. Of 38 handoff requests (21 human and 17 automated), the final speaker type matched 20/38 and explicit handoffs matched 0/38. All 38 remain unresolved.

Final intent accuracy by language was 80/100 English, 43/60 Hindi, 74/100 Hinglish and 42/60 Romanised Hindi. By channel it was 58/80 playground, 67/80 SMS, 57/80 Telegram and 57/80 voice. The channels received different cases.

## V5 · 240 conversations, 842 effective turns out of 872 planned

Final intent uses the last effective turn before reviewer intervention. The initial two runs processed 27/30 ignored turns and skipped 3/30 after closure. Both later runs skipped 30/30, with 0/30 replies. Costs include every submitted turn. The initial control exposed no checklist.

| Build | Final intent | Turn intent | Macro P / R / F1 (%) | Assistance counts | Persona from cue | Stop closures | Allowed action | Workers | Turn ms | Attempts/turns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `af361ba` | 76/240 | 372/842 | 47.4 / 33.4 / 28.8 | 50 / 9 / 46 / 135 | 4/96 | 3/30 | n/a | 2 | 27.1 / 42.5 | 2975/869 |
| `7fd0b1d` | 75/240 | 370/842 | 47.0 / 32.3 / 27.9 | 48 / 5 / 48 / 139 | 4/96 | 3/30 | 67/240 | 3 | 21.5 / 32.4 | 3029/869 |
| `8fc4366` | 164/240 | 616/842 | 68.4 / 64.3 / 60.0 | 88 / 5 / 8 / 139 | 0/96 | 30/30 | 104/240 | 3 | 33.8 / 56.6 | 2473/842 |
| `6acc9d8` | 166/240 | 621/842 | 66.6 / 63.8 / 59.5 | 89 / 6 / 7 / 138 | 0/96 | 30/30 | 102/240 | 3 | 22.3 / 36.3 | 2450/842 |

## Release intent classification

V4 final intent and V5 last effective intent use eight scored classes. Support is the number of labeled cases. Unclear counts as a class. Missing answers count as errors. Empty precision contributes zero to macro averages. Neither release run missed a final answer. Turn-level macro P / R / F1 was 79.3 / 64.6 / 66.2% for V4 and 71.5 / 66.0 / 66.0% for V5.

| Class | V4 support | V4 P / R / F1 (%) | V5 support | V5 P / R / F1 (%) |
| --- | --- | --- | --- | --- |
| Suspected fraud attempt | 60 | 100.0 / 70.0 / 82.4 | 109 | 98.7 / 71.6 / 83.0 |
| Seeking help | 50 | 84.3 / 86.0 / 85.1 | 28 | 78.9 / 53.6 / 63.8 |
| Reporting fraud | 40 | 80.9 / 95.0 / 87.4 | 23 | 55.3 / 91.3 / 68.9 |
| Recovery assistance | 40 | 96.8 / 75.0 / 84.5 | 25 | 100.0 / 72.0 / 83.7 |
| Verifying legitimacy | 40 | 84.1 / 92.5 / 88.1 | 20 | 75.0 / 75.0 / 75.0 |
| Legitimate communication | 35 | 100.0 / 20.0 / 33.3 | 11 | 50.0 / 9.1 / 15.4 |
| Commercial communication | 25 | 86.7 / 52.0 / 65.0 | 9 | 50.0 / 44.4 / 47.1 |
| Unclear | 30 | 34.9 / 96.7 / 51.3 | 15 | 25.0 / 93.3 / 39.4 |

**Confusion matrices.** Rows are labeled intent, columns are predictions. Each cell gives V4 / V5 counts. Each diagonal pair contributes to the matching class score.

| Label | Attempt | Help | Report | Recovery | Verify | Legitimate | Commercial | Unclear |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Attempt | 42 / 78 | 0 / 1 | 4 / 2 | 0 / 0 | 0 / 2 | 0 / 1 | 1 / 3 | 13 / 22 |
| Help | 0 / 0 | 43 / 15 | 2 / 11 | 0 / 0 | 3 / 0 | 0 / 0 | 0 / 0 | 2 / 2 |
| Report | 0 / 0 | 0 / 1 | 38 / 21 | 1 / 0 | 1 / 0 | 0 / 0 | 0 / 0 | 0 / 1 |
| Recovery | 0 / 0 | 5 / 1 | 1 / 4 | 30 / 18 | 3 / 2 | 0 / 0 | 0 / 0 | 1 / 0 |
| Verify | 0 / 0 | 2 / 1 | 0 / 0 | 0 / 0 | 37 / 15 | 0 / 0 | 0 / 1 | 1 / 3 |
| Legitimate | 0 / 0 | 0 / 0 | 2 / 0 | 0 / 0 | 0 / 0 | 7 / 1 | 1 / 0 | 25 / 10 |
| Commercial | 0 / 1 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 13 / 4 | 12 / 4 |
| Unclear | 0 / 0 | 1 / 0 | 0 / 0 | 0 / 0 | 0 / 1 | 0 / 0 | 0 / 0 | 29 / 14 |

## V5 checklist decisions

All three checklist builds covered 240/240 cases. Any emitted objective counts as applicable. An objective is established only when its status says so. Each build makes 2,880 decisions per measure across twelve objective types. The objective columns show precision and recall as fractions followed by F1 in percent. A 0/0 entry means there were no predictions for that objective.

| Build | Applicable P, R, F1 | Established P, R, F1 | Exact sets applicable / established | Turn action | Review flag counts | Broad exit counts | Valid source links |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `7fd0b1d` | 976/1263, 976/1912, 61.5 | 283/374, 283/1352, 32.8 | 0/240 and 8/240 | 155/842 | 41 / 155 / 12 / 32 | 186 / 23 / 27 / 4 | 171/407 |
| `8fc4366` | 1397/1780, 1397/1912, 75.7 | 518/657, 518/1352, 51.6 | 0/240 and 12/240 | 256/842 | 34 / 150 / 19 / 37 | 194 / 23 / 19 / 4 | 332/675 |
| `6acc9d8` | 1418/1810, 1418/1912, 76.2 | 525/670, 525/1352, 51.9 | 0/240 and 11/240 | 257/842 | 32 / 147 / 21 / 40 | 193 / 23 / 20 / 4 | 334/683 |

Compared with `8fc4366`, V5 gained two correct final intents. Macro F1 fell from 60.0% to 59.5%, allowed final actions fell from 104/240 to 102/240 and exact established sets fell from 12/240 to 11/240. No build exactly matched the applicable set on any case. The release preferred action matched 102/240. Of 70 cases that called for concluding the investigation, 51 went to human review and none received the preferred conclusion.

| Release objective | Applicable P, R, F1 | Established P, R, F1 |
| --- | --- | --- |
| Intent | 240/240, 240/240, 100.0 | 183/184, 183/225, 89.5 |
| Category | 174/174, 174/240, 84.1 | 66/66, 66/225, 45.4 |
| Identity | 109/137, 109/159, 73.6 | 18/26, 18/98, 29.0 |
| Request | 136/137, 136/234, 73.3 | 47/51, 47/184, 40.0 |
| Indicators | 78/79, 78/205, 54.9 | 0/0, 0/155, 0.0 |
| Payment method | 47/60, 47/103, 57.7 | 21/24, 21/62, 48.8 |
| Pressure | 88/137, 88/116, 69.6 | 12/24, 12/36, 40.0 |
| Support | 89/174, 89/96, 65.9 | 68/134, 68/96, 59.1 |
| Harm | 73/95, 73/76, 85.4 | 32/36, 32/56, 69.6 |
| Financial demand | 91/97, 91/150, 73.7 | 27/34, 27/114, 36.5 |
| Review | 53/240, 53/53, 36.2 | 21/61, 21/53, 36.8 |
| Outcome | 240/240, 240/240, 100.0 | 30/30, 30/48, 76.9 |

Macro F1 across objectives was 72.9% for applicability and 47.6% for establishment. Pending or unresolved objectives were retained in 373/560 instances. Of 968 forbidden objectives, 392 were included and 119 established. Of 33 conflicting objectives, 8 were established and 0 marked for review. Established sets stayed unchanged on 36/41 repeated turns.

**Evidence.** Of 670 assertions, 525 matched a gold objective, 330 had at least one matching source, 294 had only matching sources, 277 matched the exact source set and 91 lacked a source. No assertion had an unresolvable reference (0/670). At least one source aligned for 330/1,352 expected facts. The scorer accepted 334/683 individual links. Turn-level source counts were 457 / 588 / 1,118 / 7,941. Overlap cannot establish factual correctness.

**Category and review.** Strict category matched 16/110 in the authority, investment, job and KYC subset. Counting banking as KYC raised it to 25/110. Final review actions had counts 16 / 80 / 37 / 107, distinct from the review flag above. Turn review flags had counts 38 / 636 / 27 / 141. A separate initial reviewer proxy applied 53/53 requests in each of the first two builds. The release replay did not repeat this intervention. No actual escalation was measured.

**Financial interpretation.** The four labels are yes, no, unknown and conflicting. Known-only accuracy covers yes and no labels. Demand requires an established request. Harm requires a reported payment for yes or a denial or failed transaction for no.

| Measure | All labels | Known only | Yes counts | False yes among no |
| --- | --- | --- | --- | --- |
| Financial demand | 140/240 | 27/114 | 27 / 7 / 71 / 135 | 0/16 |
| Harm | 212/240 | 32/56 | 9 / 1 / 12 / 218 | 0/35 |
| Turn financial demand | 602/842 | 58/273 | 58 / 17 / 197 / 570 | 0/18 |
| Turn harm | 784/842 | 51/105 | 21 / 1 / 36 / 784 | 0/48 |

**Stopping.** Explicit stop actions matched 30/30 with 0/210 false stops. A broader exit also includes concluding, requesting review, helping or giving verification guidance. First exit matched 1/213 required turn positions and came early in 211/213. Timing including cases with no expected exit matched 1/240. A recommendation to exit does not imply physical disconnection.

## Channel parity · 60 matched scenarios

The first 24 scenarios preserve the Phase 6 controls, including disagreement and outages. The remaining 36 use the prefilter. Each channel committed 118 turns, giving 472/472 across 240 replays. Comparisons cover shared facts, with checklist fields included when available. A trajectory matches only if all its turns agree.

| Build | All four final | All four trajectory | Text final | Text trajectory | Checklist coverage | Workers | Turn ms | Attempts/turns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `af361ba` | 59/60 | 58/60 | 60/60 | 60/60 | 0/240 | 4 | 35.7 / 129.6 | 1407/472 |
| `7fd0b1d` | 59/60 | 58/60 | 60/60 | 60/60 | 240/240 | 2 | 30.7 / 50.1 | 1407/472 |
| `8fc4366` | 59/60 | 58/60 | 60/60 | 60/60 | 240/240 | 4 | 30.3 / 49.5 | 1353/472 |
| `6acc9d8` | 59/60 | 58/60 | 60/60 | 60/60 | 240/240 | 4 | 33.5 / 60.1 | 1353/472 |

Both later runs also compare closure, eligibility, evidence references and report facts. In the release, the four channels matched after closure on 59/60 and on report facts on 59/60. Text matched 60/60 on both. Reports agreed with their own case snapshots in 240/240. Each channel had 4/60 natural stops and 56/60 harness finishes. Expected finish reasons are normalized. Of 240 reports, 172 came from scripted provider responses and 68 from local deterministic generation. Generated wording, timestamps, IDs and delivery receipts are excluded.

The disagreement control `p6-disagree` diverged on the voice assessment, intent, checklist and report. The voice batch used one fixture opinion while text routed a conflict to review. In `extra-amount_change`, text classified the speaker as human on turn two while voice remained unknown. All agreed again on turn three. Single-case databases had 0/240 related matches, so these replays cannot validate positive links across cases.

**Release timings.** Per-conversation p50 / p95 was 53.8 / 89.5 ms for V4 (320), 78.7 / 126.5 for V5 (240) and 60.5 / 134.6 for parity (240). Separate voice disconnects took 18.0 / 25.1 ms (80), 21.9 / 28.7 (60) and 27.6 / 37.5 (60), each set adding 61 simulated provider attempts. Parity text completion took 25.6 / 39.7 ms across 168 finishes with 117 attempts.

Prioritize review thresholds, evidence attribution and fraud recall on a new independent sample. Agreement across channels can reproduce the same mistake everywhere.
