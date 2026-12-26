# Phase 3.5 generalisation on challenge V3

**The blind build routed 27 of 70 help requests to assistance at the first actionable cue and recognized 30 of 62 stop requests.** The final build routed nine more requests correctly and recognized three more stops in the same sessions. It missed one additional fraud case. Complete handoffs stayed at 18/60.

Only the first candidate was evaluated blind. The same 300 synthetic sessions and 658 incoming turns were replayed against the baseline `7b23575`, blind candidate `0ffcb41`, patch `1cad4a7` and final revision `1bd9802`. A separate application test prompted the patch before blind results reached the implementation team. Aggregate errors informed the final revision. Both later runs are observed regression checks. A fresh holdout is needed to assess whether the gains transfer.

## Fraud and assistance

| Session metric | Baseline | Blind | Patch | Final |
|---|---|---|---|---|
| Binary accuracy | 128/200 | 127/200 | 126/200 | 126/200 |
| Decision coverage | 173/200 | 170/200 | 170/200 | 170/200 |
| Accuracy when decided | 128/173 | 127/170 | 126/170 | 126/170 |
| Fraud precision | 45/54 | 44/52 | 43/51 | 43/51 |
| Fraud recall | 45/100 | 44/100 | 43/100 | 43/100 |
| Fraud called legitimate | 36/100 | 35/100 | 36/100 | 36/100 |
| Abstained on fraud | 19/100 | 21/100 | 21/100 | 21/100 |
| Legitimate called fraud | 9/100 | 8/100 | 8/100 | 8/100 |
| Legitimate correctly classified | 83/100 | 83/100 | 83/100 | 83/100 |
| Abstained on legitimate traffic | 8/100 | 9/100 | 9/100 | 9/100 |
| Fraud detected at first cue | 38/100 | 39/100 | 38/100 | 38/100 |
| Persona in direct fraud | 43/100 | 40/100 | 39/100 | 39/100 |
| Persona in legitimate traffic | 9/100 | 6/100 | 6/100 | 6/100 |
| Help recall and first cue activation | 15/70 | 27/70 | 27/70 | 36/70 |
| Help precision | 15/16 | 27/28 | 27/28 | 36/37 |
| Persona at or after a help cue | 18/70 | 14/70 | 14/70 | 12/70 |
| Persona strictly after a help cue | 10/27 | 7/27 | 7/27 | 7/27 |

Binary scoring covers only direct fraud and legitimate traffic. Suspected and confirmed count as fraud. Abstentions count as misses except in decided accuracy. All four builds abstained on four of 30 ambiguous sessions and 42 of 45 sparse openings. Neither group triggered persona mode on those opening turns.

Help means assistance mode or a victim flag. Every successful activation occurred on the first cue. Only 27 sessions had a later natural turn. In the final build, 9/52 text sessions returned bait and 3/18 voice sessions entered persona mode at or after a help cue. All 12 involved reported suspicious speech. The build routed 19/37 family reports, 23/45 cases without confirmed loss and 15/30 late disclosures to assistance. Five of six legitimate persona activations involved routine financial notifications.

## Speaker changes and stopping

| Session metric | Baseline | Blind | Patch | Final |
|---|---|---|---|---|
| Speaker type on classifiable sessions | 143/285 | 158/285 | 158/285 | 156/285 |
| First known speaker correct on handoffs | 21/60 | 30/60 | 30/60 | 32/60 |
| Current speaker correct on handoffs | 28/60 | 38/60 | 38/60 | 36/60 |
| Automated to human, full history | 2/30 | 11/30 | 11/30 | 11/30 |
| Human to automated, full history | 2/30 | 7/30 | 7/30 | 7/30 |
| Correct handoff on exact turn | 2/60 | 16/60 | 16/60 | 16/60 |
| False mixed classification | 0/240 | 0/240 | 0/240 | 0/240 |
| Stop precision | 10/10 | 30/30 | 30/30 | 33/33 |
| Stop recall | 10/62 | 30/62 | 30/62 | 33/62 |
| Correct stop, silent on both turns | 6/62 | 24/62 | 24/62 | 27/62 |
| Text reply on stop | 43/48 | 33/48 | 33/48 | 30/48 |
| Text reply on follow-up | 39/48 | 27/48 | 27/48 | 24/48 |

A full handoff requires both speakers in order, the correct current speaker and a recorded transition to mixed. The final build collapsed 32 handoffs to one speaker and left ten unknown. On the 15 sessions without a clear speaker type, every build abstained on 13.

A valid stop requires closure for the right reason on the annotated turn before any simulated disconnect. Every build avoided premature closure and false stops on 238 sessions without a stop request, including 68 misleading cues. The final build returned text on six recognized stops. None of the 33 recognized stops produced follow-up activity. Across all 14 voice stops, persona mode remained active on one stop and its follow-up.

## Final results by language and channel

| Group | Cases | Fraud found | Help at cue | Persona at or after help cue | Full handoff | Stop recognized |
|---|---|---|---|---|---|---|
| English | 100 | 24/40 | 12/20 | 3/20 | 7/20 | 17/21 |
| Hindi | 80 | 3/20 | 12/20 | 1/20 | 8/20 | 5/17 |
| Hinglish | 120 | 16/40 | 12/30 | 8/30 | 3/20 | 11/24 |
| API | 80 | 10/20 | 11/25 | 5/25 | 1/6 | 7/18 |
| Telegram | 80 | 19/31 | 11/19 | 2/19 | 2/7 | 14/23 |
| SMS style | 40 | 2/8 | 4/8 | 2/8 | n/a | 3/7 |
| Voice transcript | 100 | 12/41 | 10/18 | 3/18 | 15/47 | 9/14 |

The final build missed 17 of 20 Hindi fraud cases and 17 of 20 Hinglish handoffs. Small groups vary sharply. The final build identified 7/9 investment fraud cases and 1/7 loan fraud cases. These groups overlap with other slices.

## Uncertainty and scope

| Rate with 95% Wilson interval | Blind | Final |
|---|---|---|
| Binary accuracy | 63.5% (56.6% to 69.9%) | 63.0% (56.1% to 69.4%) |
| Assistance at first cue | 38.6% (28.0% to 50.3%) | 51.4% (40.0% to 62.8%) |
| Complete handoff | 30.0% (19.9% to 42.5%) | 30.0% (19.9% to 42.5%) |
| Stop recall | 48.4% (36.4% to 60.6%) | 53.2% (41.0% to 65.1%) |

Related scenarios and reuse limit inference. These intervals describe individual rates and do not test paired changes.

Independent AI-assisted labeling passes agreed on 294/300 sessions. Review resolved six speaker disagreements. Lexical screening against 10,287 comparison strings found no matches under the recorded thresholds. Semantic overlap remains possible. The input, labels, offline runner and scoring rules were frozen separately before prediction.

This evaluation exercises the application with deterministic keyword-based provider fixtures and simulated faults. Only the channel and incoming prefix reach decisions. A second replay adds one fixed follow-up to every session. Only this replay tests activity after a stop. All four runs had zero crashes, network blocks and probe prefix mismatches. SMS-style traffic uses the shared API adapter. Text means a handler return. Voice uses committed persona state as a proxy and counts instruction activity at stops. Application test pass counts, live provider accuracy, audio playback and external delivery require separate evidence.

Local ignored artifacts under `out/phase35/` include `v3-holdout-manifest.json`, `v3-independent-results.json` and `v3-observed-regression.json`.
