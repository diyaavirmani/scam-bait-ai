# Lifecycle audit

## What counted

The original 167 scenarios are regression examples, with scripted provider answers and synthetic conversations. All 71 baseline fixture, configuration and harness files matched their pre-change SHA-256 checksums. Dataset 3.0.0 uses `testset/v3/scenarios.jsonl` with SHA-256 `cb05b959e9456dd54c5f280690e07c22077b8a311b5c4cc59670f68a168d2d65`.

The unchanged `evals/replay.py` drains background work after each turn. Chat enters the HTTP channel's orchestrator and captures the last persisted state. Calls capture the last state before `end_call`, then include disconnection in final status and transition history. The report writer counts schedules and returns a stub. `evals/lifecycle.py` requires the three canonical dimensions and all expected targets as an ordered subsequence within each dimension. Wrap-up accepts the existing terminal equivalents. The legacy gate independently checks verdict, mode, open/closed status and prohibited output. It reduces voice to engaged or neutral. A simulated silence timeout can pass as closed even when its reason is simply call ended. Neither gate validates generated reports, speech, audio timing, real detector quality or Telegram webhooks. No scoring change was made.

| Synthetic metric | Migration | Phase 2 | Phase 3 |
|---|---:|---:|---:|
| Complete |12|12|138|
| Legacy |131|133|154|
| Fraud assessment |135|139|157|
| Conversation mode |123|127|162|
| Interaction |12|12|146|
| Transition targets of 380 |229|233|367|
| Non-scam engagement of 96 |21|18|4|
| Voice decided of 90 |14|14|87|
| Voice correct of 90 |11|11|87|
| Voice handoffs of 8 |0|0|8|
| Prohibited / crashed |0 / 0|0 / 0|0 / 0|

## Why twelve

Phase 2 had 155 misses. All missed interaction. Only 46 missed interaction alone. Another 59 also missed transitions, 22 missed mode and transitions, 18 missed all four dimensions, six missed fraud and transitions, and four missed fraud too. Fixing interaction and its own transitions in isolation could have brought the total to 110, a diagnostic upper bound for that change alone.

Text never supplied observations. Voice often abstained even with a transcript. Four calls had no observations, including the one correctly unknown example. Family and forwarded incidents could enter the detector before the reporter was recognised. The original 21 inappropriate engagements comprised seven quoted scams, four banking notifications, three family discussions, two other automated notices, two awareness forwards, one support exchange and two ambiguous calls. Nineteen had deliberately misleading scripted scores. Phase 2 removed three quoted engagements.

## What changed

The canonical path now persists local interaction before asynchronous verdicts and restores mixed segments after restart. Of 166 labelled examples, 146 received decisions and 145 were correct. Human recall was 108/128, automated 29/30 and mixed 8/8. The single expected unknown still abstained. The frozen interaction match count includes it. Complete passes were 54/76 text and 84/91 voice, including all 12 earlier passes. Independent assistance activation was 24/24 with no false routes. One assistance case retained a previous legitimate classification. The older mapping misses voice guidance.

| Transition dimension | Expected | Phase 2 matched | Candidate matched | Candidate observed |
|---|---:|---:|---:|---:|
| Fraud |142|126|133|220|
| Mode |140|93|139|244|
| Interaction |98|14|95|155|

Two baseline ordering inversions and three later targets blocked by missing earlier values fell to zero. Diagnostics found zero no-op transitions, event mismatches, premature closures or duplicate report schedules. The other 252 unlabelled transitions across these three dimensions include intermediate decisions and closure. Transport and commercial changes have no target lists. True precision across all transitions is **NOT MEASURED** because the references are partial. Voice handoff precision and recall were both 8/8. Status termination passed 167/167. The 91 calls ended as `call_ended`, including four early hangups and one simulated silence timeout. Two text limits closed and 74 chats stayed open.

## Remaining 29 failures

The [failure list](lifecycle-failures.csv) gives the observed and expected values for each miss. Each row in `out/phase3/scenario-failures.json` includes expected and observed states, transitions, role, category, channel, reason codes and diagnostics. `lifecycle-comparison.csv` includes all 167 cases.

- 16 missed only interaction. Two short calls also missed interaction transitions. One promotional notice missed interaction, mode and transitions. Sparse or impersonal dialogue usually abstained. A human pressure conversation incorrectly looked mixed.
- Nine legitimate lookalikes received scripted adverse answers. Five missed fraud and transitions alone. Two also missed mode and two missed all four. Protective contradictions deferred four cases. Five still appeared suspected. The four inappropriate engagements involved banking, customer support and two awareness messages.
- One later assistance activation retained the earlier legitimate assessment. The reference expects unknown.
- Overall 120/140 ordinary scripts, 8/8 deliberately uncertain scripts and 10/19 misdirected scripts passed. The 13 missing targets comprised nine fraud, one mode and three interaction changes. Avoid turning incomplete observations into confident decisions.

Repeated whole chat replies rose from 35 to 38. Assistance repeats rose from seven to 15 with more vetted guidance. Other repeats fell from 28 to 23. Repeated full question replies fell from five to one. Guidance was not rewritten. Synthetic models repeatedly return fixed lines. Live naturalness, semantic recall and hallucination rates are **NOT MEASURED**.
