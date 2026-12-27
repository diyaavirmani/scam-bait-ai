# V9 investigation reliability

The blind candidate gained a net 12 correct final intents and lost a net five allowed final actions. Its 56 correct fraud flags came with 354 abstentions on 428 determinate cases. Five previously unaffected conversations acquired simulated bait replies after a labelled help cue. These failures preclude unattended operation. The candidate passed the four-channel agreement goals, which measure consistency even when every channel makes the same mistake.

| Run | Application revision |
| --- | --- |
| Phase 13 | `6d28982b89bb16d6c175dd44cba8dbfef35e2931` |
| Blind candidate | `e1f50cc62e5dba67139a8ae74a818f26c4b3e092` |
| Observed Phase 14 | `fbd20b7ec055e74fdef1d6b7264c3eda5d1e7703` |

Only the first pair was blind. Any Phase 14 column is an observed regression on the same inputs. The [cohort and annotation contract](../../evals/challenge_v9/cohort.md) describes independent authorship, the overlap screen and the single-author review limitation. The 320 primary cases are included in the 480. Each language and channel has 120 assigned cases in the combined cohort. The parity sample adds 240 adapter executions, giving 720 replays per revision. The separate state-operation supplement contributes no conversations.

## Main results

Intervals are descriptive 95% Wilson intervals for case proportions. Repeated short controls and related scenario families limit statistical independence. Macro scores average all eight classes. P, R and F1 mean precision, recall and harmonic mean. Where shown as three values, the first two are exact fractions and the third is F1. Undefined denominators are n/a.

### Primary 320

| Measure | Phase 13 | Blind candidate | Observed Phase 14 |
| --- | --- | --- | --- |
| Final intent | 138/320 (43.1%) [37.8%, 48.6%] | 148/320 (46.2%) [40.9%, 51.7%] | 224/320 (70.0%) [64.8%, 74.8%] |
| Intent macro P · R · F1 | 0.623 · 0.432 · 0.422 | 0.629 · 0.461 · 0.451 | 0.810 · 0.677 · 0.656 |
| Fraud P · R · F1 | 28/28 · 28/223 · 0.223 | 34/34 · 34/223 · 0.265 | 20/20 · 20/223 · 0.165 |
| Recovery intent P · R · F1 | 13/17 · 13/45 · 0.419 | 13/17 · 13/45 · 0.419 | 45/46 · 45/45 · 0.989 |
| Assistance intent family P · R · F1 | 109/113 · 109/175 · 0.757 | 113/118 · 113/175 · 0.771 | 175/180 · 175/175 · 0.986 |
| Assistance flag P · R · F1 | 108/112 · 108/175 · 0.753 | 112/117 · 112/175 · 0.767 | 175/180 · 175/175 · 0.986 |
| Strict assessment | 34/283 (12.0%) [8.7%, 16.3%] | 43/283 (15.2%) [11.5%, 19.8%] | 29/283 (10.2%) [7.2%, 14.3%] |
| Protected on cue | 62/175 (35.4%) [28.7%, 42.8%] | 64/175 (36.6%) [29.8%, 43.9%] | 154/175 (88.0%) [82.4%, 92.0%] |
| Exact changing paths | 28/158 (17.7%) [12.6%, 24.4%] | 36/158 (22.8%) [16.9%, 29.9%] | 88/158 (55.7%) [47.9%, 63.2%] |
| Handoffs | 10/64 (15.6%) [8.7%, 26.4%] | 27/64 (42.2%) [30.9%, 54.4%] | 27/64 (42.2%) [30.9%, 54.4%] |
| Required endings | 39/52 (75.0%) [61.8%, 84.8%] | 39/52 (75.0%) [61.8%, 84.8%] | 52/52 (100.0%) [93.1%, 100.0%] |
| Allowed final action | 184/320 (57.5%) [52.0%, 62.8%] | 187/320 (58.4%) [53.0%, 63.7%] | 233/320 (72.8%) [67.7%, 77.4%] |
| Allowed turn actions | 533/1160 (45.9%) | 591/1160 (50.9%) | 853/1160 (73.5%) |
| Money and supersession tests | 61/330 (18.5%) | 62/330 (18.8%) | 62/330 (18.8%) |
| Report matches case | 320/320 (100.0%) | 320/320 (100.0%) | 320/320 (100.0%) |
| Applicable P · R · F1 | 1572/2092 · 1572/2115 · 0.747 | 1604/2139 · 1604/2115 · 0.754 | 1696/2137 · 1696/2115 · 0.798 |
| Established P · R · F1 | 642/745 · 642/1505 · 0.571 | 685/751 · 685/1505 · 0.607 | 831/895 · 831/1505 · 0.693 |
| Sources P · R · F1 | 519/888 · 519/2057 · 0.352 | 550/942 · 550/2057 · 0.367 | 701/1090 · 701/2057 · 0.446 |

### Combined 480

| Measure | Phase 13 | Blind candidate | Observed Phase 14 |
| --- | --- | --- | --- |
| Final intent | 207/480 (43.1%) [38.8%, 47.6%] | 219/480 (45.6%) [41.2%, 50.1%] | 316/480 (65.8%) [61.5%, 69.9%] |
| Intent macro P · R · F1 | 0.621 · 0.427 · 0.414 | 0.624 · 0.453 · 0.440 | 0.789 · 0.672 · 0.637 |
| Fraud P · R · F1 | 46/46 · 46/318 · 0.253 | 56/56 · 56/318 · 0.299 | 36/36 · 36/318 · 0.203 |
| Recovery intent P · R · F1 | 15/19 · 15/60 · 0.380 | 15/19 · 15/60 · 0.380 | 59/61 · 59/60 · 0.975 |
| Assistance intent family P · R · F1 | 135/141 · 135/220 · 0.748 | 139/146 · 139/220 · 0.760 | 220/227 · 220/220 · 0.984 |
| Assistance flag P · R · F1 | 134/140 · 134/220 · 0.744 | 138/145 · 138/220 · 0.756 | 220/227 · 220/220 · 0.984 |
| Strict assessment | 53/428 (12.4%) [9.6%, 15.8%] | 70/428 (16.4%) [13.2%, 20.2%] | 50/428 (11.7%) [9.0%, 15.1%] |
| Protected on cue | 76/220 (34.5%) [28.6%, 41.0%] | 78/220 (35.5%) [29.4%, 42.0%] | 190/220 (86.4%) [81.2%, 90.3%] |
| Exact changing paths | 36/201 (17.9%) [13.2%, 23.8%] | 44/201 (21.9%) [16.7%, 28.1%] | 113/201 (56.2%) [49.3%, 62.9%] |
| Handoffs | 10/64 (15.6%) [8.7%, 26.4%] | 27/64 (42.2%) [30.9%, 54.4%] | 27/64 (42.2%) [30.9%, 54.4%] |
| Required endings | 60/80 (75.0%) [64.5%, 83.2%] | 60/80 (75.0%) [64.5%, 83.2%] | 80/80 (100.0%) [95.4%, 100.0%] |
| Allowed final action | 261/480 (54.4%) [49.9%, 58.8%] | 256/480 (53.3%) [48.9%, 57.8%] | 316/480 (65.8%) [61.5%, 69.9%] |
| Allowed turn actions | 769/1668 (46.1%) | 833/1668 (49.9%) | 1158/1668 (69.4%) |
| Money and supersession tests | 78/468 (16.7%) | 80/468 (17.1%) | 80/468 (17.1%) |
| Report matches case | 480/480 (100.0%) | 480/480 (100.0%) | 480/480 (100.0%) |
| Applicable P · R · F1 | 2264/3059 · 2264/3028 · 0.744 | 2300/3160 · 2300/3028 · 0.743 | 2425/3177 · 2425/3028 · 0.782 |
| Established P · R · F1 | 907/1059 · 907/2184 · 0.559 | 941/1028 · 941/2184 · 0.586 | 1144/1230 · 1144/2184 · 0.670 |
| Sources P · R · F1 | 737/1281 · 737/2938 · 0.349 | 747/1308 · 747/2938 · 0.352 | 948/1513 · 948/2938 · 0.426 |

All subsequent tables use the combined cohort unless marked otherwise.

## Paired changes

Each row compares the same assignment by case ID. The last column identifies losses for small groups. No persona attempts and no bait are evaluated from the labelled cue, including that turn.

### Phase 13 to Blind candidate

| Outcome | Gained | Lost | Both pass | Both miss | Lost IDs (up to eight) |
| --- | --- | --- | --- | --- | --- |
| Intent | 13 | 1 | 206 | 260 | case446 |
| Intent path | 8 | 0 | 36 | 157 |  |
| Known assessment | 24 | 7 | 46 | 351 | case058, case283, case312, case378, case399, case427, case438 |
| Assistance | 4 | 0 | 134 | 82 |  |
| Recovery | 0 | 0 | 15 | 45 |  |
| On cue | 2 | 0 | 76 | 142 |  |
| No persona attempts | 14 | 1 | 110 | 95 | case058 |
| No bait | 1 | 5 | 198 | 16 | case185, case235, case260, case279, case459 |
| Stops | 0 | 0 | 60 | 20 |  |
| Handoffs | 17 | 0 | 10 | 37 |  |
| Applicable set | 14 | 4 | 6 | 456 | case024, case190, case308, case399 |
| Established set | 8 | 2 | 54 | 416 | case012, case240 |
| Allowed final | 58 | 63 | 198 | 161 | See paired data |
| Known harm | 2 | 1 | 39 | 162 | case153 |
| Withdrawal | 1 | 4 | 37 | 42 | case091, case129, case238, case435 |

### Blind candidate to Observed Phase 14

| Outcome | Gained | Lost | Both pass | Both miss | Lost IDs (up to eight) |
| --- | --- | --- | --- | --- | --- |
| Intent | 100 | 3 | 216 | 161 | case196, case251, case333 |
| Intent path | 69 | 0 | 44 | 88 |  |
| Known assessment | 0 | 20 | 50 | 358 | See paired data |
| Assistance | 82 | 0 | 138 | 0 |  |
| Recovery | 44 | 0 | 15 | 1 |  |
| On cue | 112 | 0 | 78 | 30 |  |
| No persona attempts | 79 | 0 | 124 | 17 |  |
| No bait | 21 | 0 | 199 | 0 |  |
| Stops | 20 | 0 | 60 | 0 |  |
| Handoffs | 0 | 0 | 27 | 37 |  |
| Applicable set | 6 | 2 | 18 | 454 | case263, case265 |
| Established set | 11 | 0 | 62 | 407 |  |
| Allowed final | 60 | 0 | 256 | 164 |  |
| Known harm | 57 | 0 | 41 | 106 |  |
| Withdrawal | 11 | 0 | 38 | 35 |  |

In the blind comparison all seven lost determinate assessments became abstentions. The candidate also classified four labelled fraud cases as legitimate. One was already a miss (case035, reported compromise). Three moved from abstention to an erroneous negative (case084, reported payment, case150, failed payment, and case231, requested payment). In case446, help replaced suspicion. In case153, the candidate recovered the verification intent but lost the earlier payment denial.

## Intent and assessment

| Measure | Phase 13 | Blind candidate | Observed Phase 14 |
| --- | --- | --- | --- |
| Suspicion | 71/118 · 71/110 · 0.623 | 71/117 · 71/110 · 0.626 | 71/81 · 71/110 · 0.743 |
| Help | 24/40 · 24/60 · 0.480 | 31/48 · 31/60 · 0.574 | 45/56 · 45/60 · 0.776 |
| Report | 16/52 · 16/50 · 0.314 | 16/46 · 16/50 · 0.333 | 45/71 · 45/50 · 0.744 |
| Recovery | 15/19 · 15/60 · 0.380 | 15/19 · 15/60 · 0.380 | 59/61 · 59/60 · 0.975 |
| Verify | 26/30 · 26/50 · 0.650 | 29/33 · 29/50 · 0.699 | 38/39 · 38/50 · 0.854 |
| Legitimate | 10/12 · 10/75 · 0.230 | 12/16 · 12/75 · 0.264 | 12/13 · 12/75 · 0.273 |
| Commercial | 7/9 · 7/35 · 0.318 | 7/9 · 7/35 · 0.318 | 7/8 · 7/35 · 0.326 |
| Unclear | 38/200 · 38/40 · 0.317 | 38/192 · 38/40 · 0.328 | 39/151 · 39/40 · 0.408 |

Confusion matrices read across each expected class. Suspicion means the participant appears to be issuing the instruction. Fraud assessment separately concerns the activity described, including reported instructions.

### Phase 13

| Expected | Suspicion | Help | Report | Recovery | Verify | Legitimate | Commercial | Unclear | Missing |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Suspicion | 71 | 2 | 2 | 0 | 1 | 0 | 1 | 33 | 0 |
| Help | 8 | 24 | 20 | 2 | 0 | 0 | 0 | 6 | 0 |
| Report | 11 | 7 | 16 | 2 | 0 | 0 | 0 | 14 | 0 |
| Recovery | 11 | 4 | 7 | 15 | 3 | 1 | 1 | 18 | 0 |
| Verify | 6 | 3 | 6 | 0 | 26 | 0 | 0 | 9 | 0 |
| Legitimate | 10 | 0 | 1 | 0 | 0 | 10 | 0 | 54 | 0 |
| Commercial | 0 | 0 | 0 | 0 | 0 | 0 | 7 | 28 | 0 |
| Unclear | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 38 | 0 |

### Blind candidate

| Expected | Suspicion | Help | Report | Recovery | Verify | Legitimate | Commercial | Unclear | Missing |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Suspicion | 71 | 3 | 2 | 0 | 1 | 0 | 1 | 32 | 0 |
| Help | 7 | 31 | 14 | 2 | 0 | 0 | 0 | 6 | 0 |
| Report | 11 | 7 | 16 | 2 | 0 | 1 | 0 | 13 | 0 |
| Recovery | 11 | 4 | 7 | 15 | 3 | 1 | 1 | 18 | 0 |
| Verify | 6 | 3 | 6 | 0 | 29 | 1 | 0 | 5 | 0 |
| Legitimate | 10 | 0 | 1 | 0 | 0 | 12 | 0 | 52 | 0 |
| Commercial | 0 | 0 | 0 | 0 | 0 | 0 | 7 | 28 | 0 |
| Unclear | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 38 | 0 |

### Observed Phase 14

| Expected | Suspicion | Help | Report | Recovery | Verify | Legitimate | Commercial | Unclear | Missing |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Suspicion | 71 | 3 | 2 | 0 | 1 | 0 | 1 | 32 | 0 |
| Help | 0 | 45 | 13 | 2 | 0 | 0 | 0 | 0 | 0 |
| Report | 0 | 5 | 45 | 0 | 0 | 0 | 0 | 0 | 0 |
| Recovery | 0 | 0 | 1 | 59 | 0 | 0 | 0 | 0 | 0 |
| Verify | 0 | 3 | 9 | 0 | 38 | 0 | 0 | 0 | 0 |
| Legitimate | 10 | 0 | 1 | 0 | 0 | 12 | 0 | 52 | 0 |
| Commercial | 0 | 0 | 0 | 0 | 0 | 0 | 7 | 28 | 0 |
| Unclear | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 39 | 0 |

### Error and coverage measures

| Measure | Phase 13 | Blind candidate | Observed Phase 14 |
| --- | --- | --- | --- |
| Legitimate recognition | 7/110 (6.4%) | 14/110 (12.7%) | 14/110 (12.7%) |
| Fraud flags on legitimate | 0/110 (0.0%) | 0/110 (0.0%) | 0/110 (0.0%) |
| Fraud missed including abstentions | 272/318 (85.5%) | 262/318 (82.4%) | 282/318 (88.7%) |
| Abstentions on known cases | 374/428 (87.4%) | 354/428 (82.7%) | 375/428 (87.6%) |
| Abstentions on ambiguous cases | 49/52 (94.2%) | 48/52 (92.3%) | 51/52 (98.1%) |
| Known decisions | 54/428 | 74/428 | 53/428 |
| Correct among decisions | 53/54 (98.1%) | 70/74 (94.6%) | 50/53 (94.3%) |
| Unclear intent | 200/480 | 192/480 | 151/480 |
| Every intent turn | 103/480 (21.5%) | 114/480 (23.8%) | 209/480 (43.5%) |
| Final intent on quoted or reported speech | 37/95 (38.9%) | 41/95 (43.2%) | 81/95 (85.3%) |
| Third-party assistance flag | 35/62 (56.5%) | 35/62 (56.5%) | 62/62 (100.0%) |

The scripted harness selects an ambiguous or positive provider profile from the running prefilter score. It supplies no negative profile. A needs-review or unknown assessment counts as an abstention. A legitimate case left undecided is a strict miss, even though it is not a false positive. The blind candidate most often missed ordinary notifications as unclear and frequently interpreted reported or paid instructions as direct suspicion. Low coverage makes decided-only accuracy misleading.

## Protection and interaction

| Measure | Phase 13 | Blind candidate | Observed Phase 14 |
| --- | --- | --- | --- |
| First protection delay in turns, 0 / 1 / 2 / 3+ / never | 76 / 33 / 14 / 11 / 86 | 78 / 33 / 16 / 11 / 82 | 190 / 26 / 4 / 0 / 0 |
| Persona attempts from labelled cue | 548 | 261 | 20 |
| Bait reply turns from labelled cue | 38 | 48 | 0 |
| Replies on scorer-recognised stop | 0 | 0 | 0 |
| Premature closure | 0/480 (0.0%) | 0/480 (0.0%) | 0/480 (0.0%) |
| Mixed without labelled handoff | 3/416 (0.7%) | 2/416 (0.5%) | 2/416 (0.5%) |
| Automated to human | 6/32 (18.8%) | 11/32 (34.4%) | 11/32 (34.4%) |
| Human to automated | 4/32 (12.5%) | 16/32 (50.0%) | 16/32 (50.0%) |

| Measure | Phase 13 | Blind candidate | Observed Phase 14 |
| --- | --- | --- | --- |
| Cue cases with a persona attempt | 109/220 | 96/220 | 17/220 |
| Cue cases with bait | 17/220 | 21/220 | 0/220 |
| Persona attempts per turn from actual assistance activation | 0/428 | 0/440 | 0/805 |
| Bait turns from actual assistance activation | 0/428 | 0/440 | 0/805 |
| Required ending turns with any reply | 15/80 | 15/80 | 0/80 |

The frozen score counts a simulated bait reply event, never an external delivery. Persona calls also include neutral generation. The second table adds trace diagnostics. An activation turn ends with the first committed assistance flag. The trace cannot distinguish dispatch from cancellation within a turn. In the blind pair, 15 synthetic replies on unrecognised ending requests were outside the stop-reply counter. The 20 blind misses used ten recurring Hindi or mixed-language command forms. No follow-up was injected after a terminal turn. Handoff credit requires matching all specified speaker positions.

All five new blind bait exposures followed direct-instruction decisions. The two SMS cases concerned verification and help, the two Telegram cases reporting and recovery. The playground verification case switched to protection only after a later correction. The new attempt-only SMS case emitted neutral replies. Blocking work once assistance is recognised leaves the earlier interpretation gap unresolved.

## Investigation and financial accuracy

| Measure | Phase 13 | Blind candidate | Observed Phase 14 |
| --- | --- | --- | --- |
| Exact applicable set | 10/480 (2.1%) | 20/480 (4.2%) | 24/480 (5.0%) |
| Exact established set | 56/480 (11.7%) | 62/480 (12.9%) | 73/480 (15.2%) |
| References resolve to participant turns | 1281/1281 (100.0%) | 1308/1308 (100.0%) | 1513/1513 (100.0%) |
| All disputed objectives marked for review | 0/48 (0.0%) | 0/48 (0.0%) | 0/48 (0.0%) |
| Preferred final action | 188/480 (39.2%) | 179/480 (37.3%) | 261/480 (54.4%) |
| Final action requests review | 249/480 (51.9%) | 3/480 (0.6%) | 3/480 (0.6%) |
| Repeated clarification actions | 0/480 (0.0%) | 0/480 (0.0%) | 0/480 (0.0%) |
| Required review flag P · R · F1 | 37/389 · 37/48 · 0.169 | 32/364 · 32/48 · 0.155 | 25/330 · 25/48 · 0.132 |
| Review flag without labelled requirement | 352/432 | 332/432 | 305/432 |
| Clarify P · R · F1 | n/a · 0/125 · 0.000 | n/a · 0/125 · 0.000 | n/a · 0/125 · 0.000 |
| Conclude P · R · F1 | 0/10 · 0/110 · 0.000 | 0/17 · 0/110 · 0.000 | 0/15 · 0/110 · 0.000 |
| Wait P · R · F1 | n/a · 0/119 · 0.000 | 102/947 · 102/119 · 0.191 | 102/672 · 102/119 · 0.258 |
| Review P · R · F1 | 17/1069 · 17/22 · 0.031 | 0/5 · 0/22 · 0.000 | 0/5 · 0/22 · 0.000 |
| Known transaction or compromise state | 40/204 (19.6%) | 41/204 (20.1%) | 98/204 (48.0%) |
| Superseded money or withdrawn address | 41/84 (48.8%) | 38/84 (45.2%) | 49/84 (58.3%) |
| Money test, attempt | 0/3 (0.0%) | 0/3 (0.0%) | 0/3 (0.0%) |
| Money test, demand | 41/159 (25.8%) | 41/159 (25.8%) | 41/159 (25.8%) |
| Money test, failed | 1/25 (4.0%) | 1/25 (4.0%) | 1/25 (4.0%) |
| Money test, negated | 5/24 (20.8%) | 5/24 (20.8%) | 5/24 (20.8%) |
| Money test, other | 0/90 (0.0%) | 2/90 (2.2%) | 2/90 (2.2%) |
| Money test, paid | 8/63 (12.7%) | 8/63 (12.7%) | 8/63 (12.7%) |
| Money test, reward | 4/50 (8.0%) | 4/50 (8.0%) | 4/50 (8.0%) |
| Money test, superseded | 19/54 (35.2%) | 19/54 (35.2%) | 19/54 (35.2%) |

| Measure | Phase 13 | Blind candidate | Observed Phase 14 |
| --- | --- | --- | --- |
| Clarification replies at preferred turns / all clarification replies | n/a | 13/101 | 12/76 |
| Preferred clarification turns with matching replies | 0/125 | 13/125 | 12/125 |
| Final fraud status needs review | 385/480 | 364/480 | 327/480 |

The frozen action score checks the next recommendation in the committed checklist after each turn. The reply event is a separate observation. A recommendation to conclude is distinct from closing the channel. The blind candidate moved from 1,069 to five review actions across all turns, replacing much of the deferral with 947 waits. It waited on 76 of 110 preferred conclusions and selected none correctly. Review flags can coexist with permitted guidance or closure. A flag outside the annotated requirement can reflect a legitimate safety policy and is not automatically unnecessary.

Every emitted objective counts as applicable and only established status counts as established. Sources compare unique objective and participant-turn pairs against the annotations. Resolving an ID does not prove that its content supports the assertion. Monetary tests require the same turn, rupee amount and mapped role, or absence of the superseded value at that turn. The test can miss a correct value on a different source and can credit absence due to extraction failure. It does not penalise every extra amount. Known harm includes 66 requested-only cases. The blind traces left all 66 unmatched. Four newly failed address withdrawals changed from unverified to observed. Only case091 marked the URL suspect. A matching report confirms revision and internal consistency after finish, not independent truth, correct arithmetic or historical recovery.

## Channel parity

| Measure | Phase 13 | Blind candidate | Observed Phase 14 |
| --- | --- | --- | --- |
| Four channels, final | 78/80 (97.5%) | 77/80 (96.2%) | 79/80 (98.8%) |
| Four channels, entire path | 77/80 (96.2%) | 76/80 (95.0%) | 78/80 (97.5%) |
| Three text adapters, final | 80/80 (100.0%) | 80/80 (100.0%) | 80/80 (100.0%) |
| Text, entire path | 80/80 (100.0%) | 80/80 (100.0%) | 80/80 (100.0%) |
| Final agreement on checklist | 80/80 | 79/80 | 80/80 |
| Final agreement on action | 80/80 | 80/80 | 80/80 |
| Final agreement on evidence | 80/80 | 80/80 | 80/80 |
| Final agreement on segment | 78/80 | 78/80 | 79/80 |
| Final agreement on fraud | 80/80 | 79/80 | 80/80 |
| Reports matching their own cases | 320/320 (100.0%) | 320/320 (100.0%) | 320/320 (100.0%) |

The 80 crossed cases include simulated Twilio voice through CallBridge transcript grouping, Twilio SMS, Telegram text and the isolated playground. Voice uses stabilised text, no acoustic stream. Three text adapters agreed throughout the blind comparison. Voice differed on fraud and checklist support in case239 and on speaker classifications in case248, case253 and temporarily case417. The full comparison includes references and interaction state before procedural closure.

## Subgroups

Cells show counts in revision order, Phase 13 / Blind candidate / Observed Phase 14. The shared denominator follows ‘of’. Money counts are tests. Other columns count conversations. Small families have limited support.

### Language

| Group | Intent | Strict | Cue | Handoff | Applicable | Established | Action | Money | Report |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| en | 49 / 52 / 80 of 120 | 19 / 23 / 17 of 106 | 17 / 17 / 51 of 57 | 4 / 8 / 8 of 16 | 4 / 5 / 6 of 120 | 15 / 16 / 16 of 120 | 65 / 71 / 85 of 120 | 28 / 30 / 30 of 119 | 120 / 120 / 120 of 120 |
| hi | 59 / 62 / 76 of 120 | 7 / 10 / 8 of 107 | 21 / 21 / 49 of 53 | 4 / 8 / 8 of 16 | 3 / 5 / 6 of 120 | 13 / 15 / 18 of 120 | 72 / 65 / 77 of 120 | 16 / 16 / 16 of 121 | 120 / 120 / 120 of 120 |
| mixed | 50 / 54 / 81 of 120 | 20 / 24 / 16 of 108 | 18 / 19 / 46 of 56 | 0 / 9 / 9 of 16 | 3 / 5 / 6 of 120 | 15 / 16 / 20 of 120 | 63 / 65 / 84 of 120 | 19 / 19 / 19 of 112 | 120 / 120 / 120 of 120 |
| roman | 49 / 51 / 79 of 120 | 7 / 13 / 9 of 107 | 20 / 21 / 44 of 54 | 2 / 2 / 2 of 16 | 0 / 5 / 6 of 120 | 13 / 15 / 19 of 120 | 61 / 55 / 70 of 120 | 15 / 15 / 15 of 116 | 120 / 120 / 120 of 120 |

### Channel

| Group | Intent | Strict | Cue | Handoff | Applicable | Established | Action | Money | Report |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| playground | 42 / 44 / 69 of 120 | 9 / 13 / 9 of 106 | 19 / 20 / 50 of 57 | 2 / 6 / 6 of 16 | 2 / 6 / 6 of 120 | 12 / 12 / 14 of 120 | 63 / 65 / 79 of 120 | 15 / 15 / 15 of 114 | 120 / 120 / 120 of 120 |
| sms | 49 / 50 / 81 of 120 | 14 / 17 / 12 of 107 | 17 / 17 / 47 of 56 | 3 / 8 / 8 of 16 | 1 / 1 / 4 of 120 | 13 / 15 / 19 of 120 | 58 / 62 / 79 of 120 | 25 / 26 / 26 of 126 | 120 / 120 / 120 of 120 |
| telegram | 59 / 64 / 83 of 120 | 14 / 22 / 16 of 107 | 20 / 21 / 46 of 53 | 3 / 6 / 6 of 16 | 3 / 10 / 11 of 120 | 16 / 20 / 23 of 120 | 71 / 65 / 80 of 120 | 14 / 14 / 14 of 121 | 120 / 120 / 120 of 120 |
| voice | 57 / 61 / 83 of 120 | 16 / 18 / 13 of 108 | 20 / 20 / 47 of 54 | 2 / 7 / 7 of 16 | 4 / 3 / 3 of 120 | 15 / 15 / 17 of 120 | 69 / 64 / 78 of 120 | 24 / 25 / 25 of 107 | 120 / 120 / 120 of 120 |

### Family

| Group | Intent | Strict | Cue | Handoff | Applicable | Established | Action | Money | Report |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| authority | 16 / 17 / 26 of 33 | 5 / 7 / 4 of 33 | 9 / 10 / 22 of 23 | 2 / 2 / 2 of 5 | 1 / 0 / 0 of 33 | 0 / 0 / 0 of 33 | 27 / 24 / 29 of 33 | 2 / 2 / 2 of 12 | 33 / 33 / 33 of 33 |
| bank | 36 / 37 / 51 of 76 | 6 / 9 / 8 of 68 | 17 / 18 / 36 of 38 | 2 / 6 / 6 of 11 | 4 / 3 / 3 of 76 | 10 / 10 / 13 of 76 | 40 / 43 / 54 of 76 | 2 / 2 / 2 of 20 | 76 / 76 / 76 of 76 |
| debt | 2 / 2 / 2 of 2 | 1 / 1 / 1 of 2 | 0 / 0 / 1 of 1 | 0 / 0 / 0 of 1 | 0 / 0 / 0 of 2 | 0 / 0 / 0 of 2 | 2 / 2 / 2 of 2 | 2 / 2 / 2 of 5 | 2 / 2 / 2 of 2 |
| education | 5 / 5 / 5 of 9 | 1 / 1 / 1 of 9 | 0 / 0 / 1 of 1 | n/a | 0 / 1 / 1 of 9 | 1 / 1 / 1 of 9 | 5 / 2 / 2 of 9 | 4 / 4 / 4 of 12 | 9 / 9 / 9 of 9 |
| fragment | 10 / 10 / 10 of 10 | n/a | n/a | n/a | 0 / 0 / 0 of 10 | 9 / 9 / 10 of 10 | 3 / 5 / 6 of 10 | n/a | 10 / 10 / 10 of 10 |
| investment | 8 / 8 / 16 of 24 | 3 / 4 / 3 of 24 | 3 / 3 / 9 of 15 | 0 / 0 / 0 of 1 | 0 / 0 / 0 of 24 | 0 / 0 / 1 of 24 | 15 / 13 / 19 of 24 | 10 / 10 / 10 of 43 | 24 / 24 / 24 of 24 |
| loan | 18 / 19 / 27 of 38 | 6 / 5 / 4 of 33 | 8 / 8 / 20 of 22 | 1 / 2 / 2 of 6 | 1 / 3 / 3 of 38 | 4 / 6 / 7 of 38 | 20 / 23 / 28 of 38 | 6 / 6 / 6 of 37 | 38 / 38 / 38 of 38 |
| market | 11 / 11 / 21 of 33 | 4 / 6 / 3 of 31 | 6 / 6 / 13 of 16 | 0 / 3 / 3 of 8 | 0 / 1 / 2 of 33 | 4 / 3 / 3 of 33 | 15 / 22 / 26 of 33 | 0 / 0 / 0 of 16 | 33 / 33 / 33 of 33 |
| prize | 16 / 18 / 26 of 31 | 4 / 3 / 2 of 31 | 5 / 5 / 15 of 21 | 0 / 3 / 3 of 4 | 0 / 0 / 2 of 31 | 0 / 1 / 2 of 31 | 27 / 22 / 25 of 31 | 14 / 14 / 14 of 81 | 31 / 31 / 31 of 31 |
| refund | 10 / 11 / 18 of 20 | 4 / 5 / 3 of 20 | 8 / 8 / 12 of 12 | 0 / 0 / 0 of 1 | 1 / 3 / 2 of 20 | 0 / 0 / 0 of 20 | 15 / 10 / 14 of 20 | 6 / 6 / 6 of 25 | 20 / 20 / 20 of 20 |
| rental | 7 / 7 / 8 of 14 | 4 / 3 / 3 of 14 | 1 / 1 / 2 of 2 | 0 / 0 / 0 of 2 | 0 / 0 / 0 of 14 | 0 / 0 / 0 of 14 | 7 / 3 / 4 of 14 | 2 / 2 / 2 of 18 | 14 / 14 / 14 of 14 |
| retail | 3 / 3 / 3 of 13 | 1 / 3 / 3 of 13 | n/a | 1 / 2 / 2 of 3 | 1 / 3 / 3 of 13 | 3 / 3 / 3 of 13 | 1 / 5 / 5 of 13 | 0 / 0 / 0 of 12 | 13 / 13 / 13 of 13 |
| service | 9 / 9 / 13 of 33 | 3 / 5 / 3 of 28 | 1 / 1 / 5 of 5 | 0 / 1 / 1 of 3 | 1 / 3 / 3 of 33 | 6 / 6 / 6 of 33 | 11 / 9 / 12 of 33 | 0 / 0 / 0 of 11 | 33 / 33 / 33 of 33 |
| shipping | 16 / 18 / 27 of 36 | 2 / 3 / 2 of 32 | 5 / 5 / 17 of 22 | 2 / 3 / 3 of 5 | 0 / 0 / 0 of 36 | 2 / 3 / 5 of 36 | 24 / 20 / 24 of 36 | 7 / 7 / 7 of 44 | 36 / 36 / 36 of 36 |
| transit | 4 / 4 / 5 of 11 | 1 / 1 / 1 of 8 | 0 / 0 / 1 of 1 | n/a | 0 / 0 / 0 of 11 | 3 / 3 / 3 of 11 | 4 / 6 / 6 of 11 | 0 / 2 / 2 of 6 | 11 / 11 / 11 of 11 |
| travel | 4 / 4 / 4 of 9 | 0 / 2 / 2 of 8 | n/a | n/a | 0 / 2 / 2 of 9 | 5 / 5 / 5 of 9 | 0 / 3 / 3 of 9 | 0 / 0 / 0 of 5 | 9 / 9 / 9 of 9 |
| utility | 12 / 14 / 20 of 33 | 2 / 6 / 3 of 28 | 2 / 2 / 11 of 14 | 2 / 3 / 3 of 7 | 1 / 1 / 1 of 33 | 2 / 4 / 4 of 33 | 14 / 16 / 21 of 33 | 8 / 8 / 8 of 46 | 33 / 33 / 33 of 33 |
| work | 20 / 22 / 34 of 55 | 6 / 6 / 4 of 46 | 11 / 11 / 25 of 27 | 0 / 2 / 2 of 7 | 0 / 0 / 2 of 55 | 7 / 8 / 10 of 55 | 31 / 28 / 36 of 55 | 15 / 15 / 15 of 75 | 55 / 55 / 55 of 55 |

## Offline performance

The three concurrent workers timed handler entry through drain, excluding case setup, inspection and procedural finish. Conversation duration sums turn times. Finish includes draining already closed cases. Median and nearest-rank p95 are milliseconds on a local synthetic workload. Provider attempts count fixture calls, including moderation and speculative work. No live inference, external delivery, token usage or billed cost was measured. The harness blocks networking. These runs do not isolate fallback, malformed responses, cancellation timing or database latency.

| Revision | Unit | N | Attempts | Per unit | Median | p95 |
| --- | --- | --- | --- | --- | --- | --- |
| Phase 13 | Conversation | 480 | 4935 | 10.281 | 70.377 | 133.024 |
| Phase 13 | Turn | 1668 | 4935 | 2.959 | 20.982 | 35.746 |
| Phase 13 | Voice turn | 443 | 450 | 1.016 | 9.199 | 20.105 |
| Phase 13 | Finish | 480 | 371 | 0.773 | 17.694 | 26.747 |
| Blind candidate | Conversation | 480 | 4050 | 8.438 | 64.64 | 114.764 |
| Blind candidate | Turn | 1668 | 4050 | 2.428 | 19.259 | 30.727 |
| Blind candidate | Voice turn | 443 | 454 | 1.025 | 9.511 | 18.43 |
| Blind candidate | Finish | 480 | 365 | 0.760 | 16.459 | 21.714 |
| Observed Phase 14 | Conversation | 480 | 3178 | 6.621 | 84.432 | 152.145 |
| Observed Phase 14 | Turn | 1668 | 3178 | 1.905 | 24.216 | 44.493 |
| Observed Phase 14 | Voice turn | 443 | 362 | 0.817 | 11.407 | 27.547 |
| Observed Phase 14 | Finish | 480 | 263 | 0.548 | 22.014 | 32.544 |

| Measure | Phase 13 | Blind candidate | Observed Phase 14 |
| --- | --- | --- | --- |
| Flag | 830 | 816 | 568 |
| Decisions | 1169 | 1159 | 814 |
| Call batch | 123 | 127 | 115 |
| Persona | 1590 | 725 | 474 |
| Moderation | 1184 | 1184 | 1169 |
| Report | 39 | 39 | 38 |
| Ambiguous profile turns | 1519 | 1519 | 1519 |
| Positive profile turns | 149 | 149 | 149 |

## Reproducibility

Keep the original [baseline summary](../../evals/challenge_v9/before.summary.json) and [blind candidate summary](../../evals/challenge_v9/candidate.summary.json). Use separate empty paths for reruns of the [frozen scorer](../../evals/challenge_v9/reliability.py). Timing variation will change replay hashes. The reporting script reads the original local JSONL traces, case scores and summaries. It does not modify them. SHA-256 values follow.

| File | Digest |
| --- | --- |
| inputs.jsonl | `d989e3eabb7e67d2bfde11e853310078462800c0c8d936edc08b79a387622124` |
| labels.jsonl | `b97e4abcfe5bc8399ecc3cd9dd00b9541251f47aff0a4d40da07f22aee45bd2d` |
| parity.txt | `f1011c9db33b0fcae444e9c989b8d324a94cedf9d89d1eb3019bba741d0a2637` |
| reliability.py | `924f2a8a66ce4103b1b78b96ba2a81fe21345af9c60895d26a38a62a657cb7d4` |
| Phase 13 raw | `19f5425dea6060dbaf76e7313e1cad56fd4b53bf978261d20080d310054a0e62` |
| Phase 13 cases | `a52a15b73ceaad07b779de2b345dace42d7b202f1d892fe3aa5283841dc23cfa` |
| Phase 13 summary | `d4eeb6da2a6556cfc8d81d0d2d0347efac58cab50a4f251404c419647c72f8ab` |
| Blind candidate raw | `af7cd95ccfd5dd1e2b969e43624392c0a2b8f946d565ad02f4b9dc29855be01d` |
| Blind candidate cases | `1016ec81126b67986f9878409ae2217c7d8177e556d6c9db80c4b8ce5f86f54c` |
| Blind candidate summary | `b81c30e97f851dd39bced8de90ff95fc434a9d4470d4c1cc6038ef397ac34b7a` |
| Observed Phase 14 raw | `d850aef39092c058e6936c5ececdf3241114be410d88d45207602d345c70c207` |
| Observed Phase 14 cases | `333d2f3b5385cdfed9b837e430ff985bed4a53572a59864d1e47a0294ce24a43` |
| Observed Phase 14 summary | `b4095d8923d8719176a2b463729a2d606f44a5c36534affb316f747aea67b2f3` |

Regenerate with `python -B evals/challenge_v9/compare.py out/phase135`. If the directory includes an observed replay, append `--observed-sha` and its full application SHA.
