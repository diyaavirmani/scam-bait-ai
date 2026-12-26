# Phase 3.5 corrective engineering

The starting revision was 7b2357538d782927f83d043b156d1733aead225a on main. The [Phase 3 evaluation](phase3-summary.md) and [unchanged scoring rules](lifecycle-results.md) apply. No separate Phase 4 implementation was present. The final offline application revision was 1bd9802a3dba165961389848eec067cb16dee947. No new dependencies.

## Regression comparison

| Original lifecycle, 167 sessions | Migration | Phase 2 | Phase 3 rerun | Phase 3.5 |
|---|---:|---:|---:|---:|
| Complete |12|12|138|139|
| Legacy |131|133|154|154|
| Fraud |135|139|157|157|
| Mode |123|127|162|163|
| Interaction |12|12|146|147|
| Ordered targets /380 |229|233|367|369|
| Non-scam engagement /96 |21|18|4|4|
| Voice coverage /90 |14|14|87|87|
| Voice strict /90 |11|11|87|87|
| Voice handoffs /8 |0|0|8|8|
| Prohibited / crashes |0 / 0|0 / 0|0 / 0|0 / 0|

Only v3-promo_telecom-01 changed from fail to pass. No pass regressed. All remaining 28 IDs occur in the [Phase 3 matrix](lifecycle-failures.csv), with that row excluded. They comprise sixteen sparse or weak speaker observations, two short disconnects with missing speaker transitions, nine legitimate lookalikes with misleading scripted assessments and one earlier legitimate state before assistance. We retained uncertain verdicts and the original ordered transition gate.

| Observed regression | V1 before | V1 after | V2 before | V2 after |
|---|---:|---:|---:|---:|
| Sessions |256|256|120|120|
| Strict speaker |170/236|187/236|93/108|103/108|
| Strict binary fraud |144/184|148/184|51/78|55/78|
| TP / TN / FP / decided FN |55 / 89 / 22 / 0|58 / 90 / 21 / 0|22 / 29 / 9 / 4|26 / 29 / 9 / 3|
| Deferred fraud / legitimate |7 / 11|4 / 11|4 / 10|1 / 10|
| Help |24/52|52/52|10/30|29/30|
| First cue |24/52|52/52|9/30|29/30|
| Persona at or after help |13/52|0/52|10/30|0/30|
| Legitimate engaged |20/122|16/122|9/48|4/48|
| Handoffs |10/20|20/20|12/15|15/15|
| Endings |4/10|10/10|1/5|5/5|
| Closed before last turn |0|0|0|0|

Run the [same offline commands](phase3-summary.md) using the Phase 3 archive as BASE. Local out/phase35 includes both original replay matrices, lifecycle-comparison.csv, failure-matrix.csv, observed-summary.json, separate confusion, help, termination and handoff results, and 93 frozen file hashes. The diagnostic matrix records the first available boundary where earlier per-turn output is absent. Its causes are hypotheses. These are observed tests with lexical or scripted detectors.

## What transferred

[Independent results and intervals](phase35-generalisation.md) cover 100 fraud, 100 legitimate, 70 assistance and 30 ambiguous conversations. Input SHA-256 c4b37616f31137bcf813ec5eb90bab4073565b15084475b1692b58eff9b97b30. Label SHA-256 9b963df8a3a4a3784e19f461a7130cee062df71cc484e532e03cd89d612a9e4e. Separate author and reviewer contexts shared a filesystem, so isolation was procedural. Both retained the examples outside the implementation tree until the candidate was frozen. The local manifest records screening thresholds and scorer hashes.

| Problem and change | Baseline | Blind 0ffcb41 | Observed final | Target and limitation |
|---|---:|---:|---:|---|
| Speaker-aware guidance, family reports and late cues |15/70|27/70|36/70|Recall and first cue below 90%. Precision 36/37 passes 95%. Persona at or after help still 12/70.|
| Reported requests, risky combinations and conflicting evidence |128/200|127/200|126/200|Below 85%. Weak multilingual detections and 30 deferrals.|
| Contextual withdrawal and cancellation |10/62|30/62|33/62|Below 95%. Zero false stops on 68 controls. Follow-up replies after missed stops remain unsafe.|
| Ordered observation changes and persistence |4/60|18/60|18/60|Below 90%. Sparse first speakers and implicit changes still missed.|
| Paired provider validation |0 live|0 live|0 live|Contract and cost checks only. Account access unverified.|

Future work should validate multilingual speaker attribution, test a structured assistance and stop signal against actual provider responses, and reassess on unseen examples. The independent lexical fixture gives no reliable measure of real provider quality. Offline development and supervised synthetic demos can continue. Live messages and production use remain inappropriate.

## Reliability and cost

The full Python suite passed 2,012 checks with one optional font skip. The 125 voice and 30 evaluation checks are subsets. Fake call workloads used 1, 5, 10 and 25 sessions. The production dashboard built, 28 browser checks passed, and the synthetic integration check reopened the SQLite store in another process and exercised the seven views, reports, evidence and exports. Typed and spoken gold scores remained 26/28 and 42/42. All 93 frozen checksums matched.

In both replays 565 incoming turns across 167 cases made 1,200 scripted calls (7.19 per case, 2.12 per turn). Counts were 431 Decisions, 210 voice batches, 250 moderation, 122 flags and 187 persona. There were 93 report schedules, zero scripted failures and zero post-close text outputs on this suite. Median/p95 milliseconds changed from 11.8/18.4 to 17.3/28.8 per local chat turn, 4.1/8.8 to 6.7/13.8 per voice callback and 64.7/97.0 to 99.3/156.6 per case including setup and drain. Machine load varied. The candidate serialized 1,382,495 input characters. Actual inference time, tokens, retries and provider queues were NOT MEASURED.

## Bounded live verification, pending owner approval

The installed OpenAI SDK 3.42.0 and HTTPX 0.28.1 contract tests exercise [Decisions](https://developers.openai.com/api/docs/guides/decisions) gpt-6-luna and Cerebras [structured classification](https://inference-docs.cerebras.ai/capabilities/structured-outputs) over REST. Recheck [Cerebras availability](https://inference-docs.cerebras.ai/models/overview) for qwen-3.8-27b and gpt-oss-120b. [Moderation](https://developers.openai.com/api/docs/guides/moderation) uses omni-moderation-latest. Check [gpt-live-1 deprecation](https://developers.openai.com/api/docs/models/gpt-live-1) before voice testing. Configuration stayed unchanged. Neither account entitlement nor provider compatibility was exercised online. Both providers made zero live requests. Valid outputs, accuracy, latency, billed tokens and invoice amounts are NOT MEASURED.

Run `python -m evals.paired_probe` offline first. The detector-only plan uses five redacted synthetic final contexts (13 sender turns), five requests per provider, no retries. Estimated input is 3,179 Cerebras and 4,492 OpenAI tokens with at most 750 Cerebras output tokens and unknown Decisions output. The assumed $0.002 and $0.01 per respective request imply $0.06 total. These estimates cannot bound actual billing.

Only after checking current prices, account limits and obtaining approval for ten requests and a proposed $0.07 cap, set OPENAI_API_KEY and CEREBRAS_API_KEY securely outside CI with APP_MODE=local_dev and DEMO_MODE=0. Use provider spending controls. Run `python -m evals.paired_probe --live --max-requests 10 --max-usd 0.07 > out/phase35/paired-live.json`. Review invalids, refusals, usage and abstention separately. The probe cannot establish end-to-end conversation quality.

**Phase 3.5 partially complete - remaining quality gaps.**
