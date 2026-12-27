# Investigation reliability handoff

The Phase 13 application (`168ef8f`, repository `6d28982`) supplied the baseline. The first independent V9 comparison used `e1f50cc`. After seeing both results, we corrected additional problems. The final observed application is `ecab0b4381f45c7278e2f1adc05f9f64f36bb35e`. These are offline replays with synthetic cases and scripted providers. Use the [Phase 14 handoff](phase14.md) for browser, channel and release checks.

## What changed

| Boundary | Cause and correction | Residual risk |
|---|---|---|
| Assessment and context | The V4 script chooses between positive and inconclusive scores using the prefilter. It has no negative profile. A weak provider score could obscure direct demands. The shared detector now checks for supported demands in sender speech while keeping provider failure, disagreement, reports and quoted statements distinct. | High abstention on V9. A negative flag in V4 does not by itself mean legitimate. See [decision paths](decision-reliability.md). |
| Assistance and recovery | Family reports, omitted subjects and indirect statements lost the perspective of the speaker. Use the affected party, recent context, transaction status and corrections. Recognise account compromise separately from payment. The last V5 fix covers an attributed present-tense instruction concerning the participant's own credentials. | First-cue delays persist in multilingual and fragmentary reports. Protective intent does not verify a loss. |
| Reply sequencing | Provisional risk could start a persona draft before adjudication. Check eligibility before dispatch and cancel superseded work on a new help cue. Keep the late-result and delivery guards. | The frozen replay counts attempted calls. Cancellation after dispatch is independently tested with a gated task. The historical traces cannot tell how many requests were billed or cancelled in transport. |
| Speakers and timing | A transfer announcement could substitute for a new speaker. Distinguish announced and observed transitions, attributed speech and current versus cumulative type. After an inconclusive opening, allow one bounded voice reassessment on later ordinary context. | An intermediate bridge replay fell to 57/60 final and 56/60 complete agreement. The bounded change restored 59 and 58. Real transcription timing remains untested. |
| Objectives and attribution | Every emitted objective counts as applicable in V5. The app used broad pending placeholders. Scope optional entries by purpose and support. Omit irrelevant objectives, retain pending or unavailable ones, and mark conflicts for review. Link effective sender observations and eligible evidence by case. | V5 still found 19/968 forbidden establishments, 10/33 disputed objectives established and only 1/33 conflicts flagged. Identifier presence does not verify ownership. A valid ID alone cannot establish relevance. |
| Communication and closure | A broad review default displaced guidance, observation and closure. Separate review state from the next permitted communication. Preserve mandatory reviewer restrictions, explicit ends and consent. Bound questions using previous replies and refusals. A recommendation does not disconnect a phone call. | Poor clarification timing and conclusion recall remain. Review flags also missed 29/53 labelled cases. Mandatory flags and evaluator preferences are different contracts. |
| Evidence and reports | Speech extraction could recreate a retracted observation. Normalisation and history now track eligible independent support, restricted prior amounts and replacement facts. Preserve the transcript, refresh links and reports, and keep retry and duplicate suppression. | [Operation inventory](financial-reliability.md) distinguishes unsupported requests and fault injections from actual recovery. Never publish a superseded figure as current to satisfy a historical scorer. |

## Observed regression scores

The [previous release](phase13-summary.md) was checked against the original score files and reproduced offline. V1 to V5 and channel agreement used the final application archive. The evidence paths were measured separately as described in the [operation report](financial-reliability.md). V8 also reproduced byte-identical strict and compatible summaries on `fbd20b7`. The final changes addressed the public shell, voice timing and participant attribution.

| Test | Phase 13 | Corrected | Interpretation |
|---|---|---|---|
| Detection, lifecycle, ordered transitions | F1 0.767, 139/167, 369/380 | F1 0.767, 139/167, 369/380 | 122 detection rows. No lifecycle crashes. |
| V1, 256 investigations | 147/184, help 52/52 | 148/184, help 52/52 | Strict determinate subset |
| V2, 120 | 54/78, help 29/30 | 55/78, help 29/30 | One missed help case remains |
| V3, 300 | 123/200, help 70/70, stops 62/62, mixed 17/60 | 128/200, help 70/70, stops 62/62, mixed 60/60 | 57/60 timely handoffs and zero output after closure |
| V4, 320 | Intent 239, macro F1 0.721, fraud 14/60 | Intent 299, macro F1 0.925, fraud 53/60 | Flag precision 53/53, recall 53/60, F1 0.938. Zero flags among 230 negatives. 119 review, 103 unknown. |
| V4 protection | Assistance 166/170, recovery 30/40, protected 148/170, attempts in 16/170 | Assistance 170/170 with 2 false positives, recovery 38/40, protected 168/170, attempts in 0/170 | No bait replies at or after cue. Exact changing paths 43/71. All 47 explicit stops, no false stops. |
| V5, 240 | Intent 166, recovery 18/25, allowed 102, turns 257/842 | Intent 208, recovery 22/25, allowed 118, turns 346/842 | Preferred final action 114/240. No persona exposure from cue in 96 help cases. All 30 explicit closures. |
| V5 applicable | F1 0.762, exact 0/240 | P 0.917, R 0.839, F1 0.876, exact 45/240 | 1,605 matches of 1,751 predictions |
| V5 established | F1 0.519, exact 11/240 | P 0.919, R 0.477, F1 0.628, exact 12/240 | 645/702 assertions match. Indicator recall 0 to 13/155. Known harm 32 to 35/56. |
| V5 annotated sources | 334/683 | 471/792 | 30 assertions without message sources, zero invalid IDs. At least one matching source for 462/1,352 target findings. |
| V5 conclusion and review | 0/70 preferred conclusions, 51 sent to review | 7/70 conclusions, none displaced by review | 30 continued, 24 waited, 8 observed, one provided assistance. Review recall fell from 32 to 24/53. Excess flags fell from 147 to 106/187. |
| V6 | 450/450, 0/28,230 false links | Same | 48/48 relationship changes |
| V7 | 770/776 | 776/776 | Both adapter and operator runs. 550/550 history entries. |
| V8, 200 | Packages 200, pairs 142/142, totals 198, mentions 155/182 | Packages 200, pairs 142/142, totals 200, mentions 162/182 | Strict superseded 1 to 0/20. Restricted provenance 13/20. |
| V8 state operations | Updates 71/100, recovery 19/40 | Unchanged strict | 83/83 and 29/29 on the separate supported contract. 17 updates and 11 recovery cases lack supported operations. |
| Four-adapter regression | 59/60 final, 58/60 paths | Same, including actual CallBridge grouping | All text paths agreed. Reports matched own state 240/240. |
| V9 intent | 207/480 | 219 blind, 316 observed | Primary 320 subset 138 to 148 blind to 224 observed |
| V9 separate operations | 96/160 | 131 first, 135 observed | Single-support diagnostic 121 to 160/160. The original 25 overlapping support conflicts remain in the strict denominator. |

The reported 20 final clarification cases could not be reproduced as a single frozen V5 denominator. Four prefer clarification, 18 allow it, and 38 turns in 34 cases prefer it. Zero next-action snapshots matched those 38 turns. The app sent 22 clarification replies, 21 at turns labelled observe and one at a turn labelled continue. The next snapshot can correctly avoid repeating an already delivered question and still disagree with the expected action. This does not explain all the misses.

## Independent comparison and release decision

The [frozen cohort](../../evals/challenge_v9/cohort.md) has 480 investigations, including the original 320-case stratum, with 120 per language group and channel. The 80 four-way replays are repeated measurements. See [paired scores, confusion matrices, precision, recall, interval estimates, timings and hashes](challenge-v9-results.md), the [intermediate observed summary](../../evals/challenge_v9/observed.summary.json) and the [final summary](../../evals/challenge_v9/final.summary.json). Later corrections used exposed results. No model received scenario names or labels.

* **Critical for live operation.** The first blind build regressed on help safety. The observed run produced zero bait replies after the cue, but 26 cases first received protection one turn late and four were two turns late. The reply provider had 20 attempts from the annotated cue and zero from actual activation. Verify attribution and short disclosures with new independent speakers before enabling unattended replies.
* **High.** The final run made 55 decisions on 428 determinate cases. It got 52 right. Only 36/318 positive events and 16/110 legitimate events were recognised. Reporters can describe real fraud while the system correctly protects the speaker. Track the described incident and participant role separately and assess real, bounded provider output before changing calibration.
* **High.** 27/64 speaker handoffs, 113/201 changing paths and 316/480 allowed final actions passed. Only 12/125 preferred clarification turns got that reply and 0/110 preferred conclusion turns got that recommendation. Preserve closure protections while evaluating question timing and when further questioning has no value.
* **High.** Grounding remains incomplete. 948/1,513 source links agreed with annotations. Only 80/468 financial checks matched and 98/204 harm checks passed. Report consistency with stored facts is insufficient evidence for accurate financial advice. Require independent human inspection of the transcript, disputed sources and amounts.

[Provider verification](provider-verification.md) is prepared with a shared, fail-closed budget. No live provider traffic, chargeable communication or real delivery was authorised. A supervised local synthetic walkthrough remains appropriate. Public operational use requires further corrections and independent confirmation.
