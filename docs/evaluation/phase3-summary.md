# Phase 3 offline measurements

Migration `1cfc049e344397737f3b073208cdef140c6f6bdd`, Phase 2 `4ab9a6aa403119a647c8e3acf68672f10b1e5967`, application candidate `1132c15a52eac9ddbe22ef0c76a3efc6c22f0671`. See [lifecycle failures](lifecycle-results.md) and [decisions and provider boundaries](decision-pipeline.md).

**Recommendation** Keep live rollout on hold. The original lifecycle suite improved from 12/167 to 138/167. New synthetic scenarios still expose missed requests for help, false positives, uncertain scores and missed end requests. No paid inference, real communication, recorded model benchmark or production test took place.

## Independent challenges

A separate evaluator wrote and labelled the examples by intended outcome before predictions. Only sender turns and channel enter the application. Stand-ins apply lexical rules to the prefix so far and inject faults by prefix digest. They do not reproduce actual provider quality or supply the new provider-specific assistance signal. Each case has its own SQLite database. Voice is scored before disconnect. The runner checks ordered handoffs, first actionable help, engagement, final state and completion reasons. Labels have no second reviewer.

| Challenge | Phase 2 | First blind application | Candidate rerun |
|---|---:|---:|---:|
| V1 interaction strict |9/236|170/236|170/236|
| V1 fraud strict |153/184|144/184|144/184|
| V1 help |14/52|15/52|24/52|
| V1 persona at or after help cue |22/52|16/52|13/52|
| V2 interaction strict |3/108|93/108|93/108|
| V2 fraud strict |57/78|51/78|51/78|
| V2 help |8/30|10/30|10/30|
| V2 persona at or after help cue |11/30|10/30|10/30|

- V1 froze independently against `ce5c808`. Its aggregate findings prompted broader language tests and protection work. Later scores are observed regressions. 256 cases, 512 turns, 29 families, 130 English, 72 Hinglish, 54 Hindi. API 95, Telegram 74, simulated voice 87. SHA-256 `6af9665c052db238dc86f153d6b09ae82eef9879a5e9fc9313eddfa3c5889900`.
- V2 was sealed separately against `199c90c`. 120 cases, 260 turns, 22 families, 58 English, 33 Hinglish, 29 Hindi. API 39, Telegram 38, simulated voice 43. SHA-256 `ddf5d78b5d5ac3d809fea29f683b655fa7926395bb46eb2eba6a25451918e447`. V2 predictions and summary were byte-identical after the final contact and closure fixes. Treat future use of either set as regression coverage.
- Exact and near-duplicate screening covered whole sequences and turns, using normalised word trigrams at Jaccard 0.80 or containment 0.90 with eight tokens minimum. No overlap was found internally or against tests, dashboard tests and testset, including V1 for the V2 check. Intentional within-case repetition was retained.
- Decided interactions scored 170/181 and 93/97. Ordered handoffs scored 10/20 and 12/15. Sparse abstentions were 19/20 and 12/12. Explicit endings scored only 4/10 and 1/5. Call disconnects passed 87/87 and 43/43. No premature closure.
- Help precision was 24/24 and 10/10, with first-cue recognition 24/52 and 9/30. Quoted instructions, worried relatives, later disclosures and uncertain harm remain difficult. Legitimate engagement fell from 26 to 20 of 122 and 15 to 9 of 48.
- Strict fraud accuracy declined. V1 abstentions increased 5 to 18 and false positives fell 26 to 22. V2 abstentions increased 3 to 14, false positives fell 15 to 9 and decided false negatives rose 3 to 4. A scripted job-fraud example was newly missed. Decided accuracy rose from 153/179 to 144/166 and 57/75 to 51/64. More conservative routing does not establish better overall detection.

## Decision comparison

Each arm receives the same final sender prefix and scripted scores on 166 cases. One case has no sender. All 134 binary labels enter accuracy. Assistance and ambiguous inputs have separate outcomes. The first four arms each gave 71 true positives, 54 true negatives, nine false positives and zero false negatives. The selected rule gave 71, 54, three and zero with six legitimate abstentions. Paired answers disagreed 5/166 for E2 and 5/150 with selective routing.

| Arm | Precision | Recall | F1 | Coverage | Flag / Decisions calls | Local median / p95, microseconds |
|---|---:|---:|---:|---:|---:|---:|
| A Original E2 |88.8%|100%|94.0%|100%|166 / 166|272 / 374|
| B Flag |88.8%|100%|94.0%|100%|166 / 0|145 / 212|
| C Decisions |88.8%|100%|94.0%|100%|0 / 166|142 / 217|
| D Band only |88.8%|100%|94.0%|100%|166 / 8|143 / 206|
| E Risk and uncertainty |95.9%|100%|97.9%|95.5%|166 / 150|384 / 601|

E defers all nine ambiguous cases while retaining independent checks on sensitive material. The faster band-only rule decides eight of nine despite unresolved context. Synthetic outputs are strongly correlated. Inference latency and optimal thresholds are **NOT MEASURED**.

Across the full workflow, calls fell from 1,281 to 1,200 across 565 sender turns. Serialized fake inputs fell from 1,821,460 to 1,382,495 characters. Local chat wall time rose from 10.09/15.25 to 11.84/18.40 milliseconds median/p95. This includes additional classification and persistence and omits external inference. The runner replaces report generation with a scheduling counter, 93 in both runs. No output followed closure in the candidate versus three baseline outputs. Queue time, provider latency, retries under live load, actual token use, cost and live quality are **NOT MEASURED**.

## Reproduction

Use Python 3.12 and repository dependencies from the checkout root. Set `BASE` to an isolated checkout or archive of the Phase 2 commit from this repository. Paths under `out` are ignored. The separate diagnostics verify every replay against its original score. Use a fresh process per arm.

```sh
mkdir -p out/phase3
python -m evals.run --suite offline --app-root "$BASE" --out out/phase3/before
cp out/phase3/before/report.json out/phase3/baseline.json
python -m evals.phase3 baseline --app-root "$BASE"
python -m evals.run --suite offline --out out/evals
cp out/evals/report.json out/phase3/candidate.json
python -m evals.phase3 candidate
python -m evals.strategies
python -m evals.replay_timing --app-root "$BASE" > out/phase3/latency-baseline.json
python -m evals.replay_timing > out/phase3/latency-candidate.json
for v in v1 v2
do
  d="$PWD/out/phase3/$v"
  mkdir -p "$d"
  cp evals/challenge/measure.py evals/challenge/"$v"/*.json* "$d/"
  python "$d/measure.py" "$BASE" "$d/phase2"
  python "$d/measure.py" "$PWD" "$d/scored"
done
```
