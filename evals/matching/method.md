# V6 relationship evaluation

This test asks what leads each frozen matcher returns when upstream decisions are already known. The 240 synthetic transcripts span voice, SMS, Telegram and playground. They include 192 eligible cases, 48 excluded cases, six playground visitors and 30 labeled groups. There are 1,000 annotated sample pairs. The exhaustive set of 28,680 unordered pairs includes all 450 positives and supplies the headline metrics.

## Reproduce

Use a Python 3.11+ environment with the project requirements. Keep the two checkouts and frozen corpus separate. Set these relative paths from a common parent directory, adjusting to your layout.

```sh
RUNNER="$PWD/match_eval"
CORPUS="$PWD/v6"
PYTHON="$PWD/.venv/bin/python"
(cd "$CORPUS" && "$PYTHON" -B verify.py)
run_match() (
  cd "$1" || exit 1
  env -i HOME=/tmp PATH=/usr/bin:/bin PYTHONPATH=.:tests "$PYTHON" -B \
    "$RUNNER/v6_match.py" --mode "$2" --corpus "$CORPUS" \
    --out "$RUNNER/$2.json" --trace "$RUNNER/$2.trace.json" || exit 1
  env -i HOME=/tmp PATH=/usr/bin:/bin PYTHONPATH=.:tests "$PYTHON" -B \
    "$RUNNER/v6_controls.py"
)
run_match 7fd0b1d baseline
run_match 298c47f phase9
```

The optional trace records the initial directed results, source messages by owner, grounded extractions, and changed results per event. The metric JSON files omit transcripts and extracted values. Python assertions must be enabled.

## Method

* The fixture adapter explicitly uses each annotated **reason** to construct upstream case state. Suspicious cases are suspected, victim and assistance cases stay suspected with the victim flag set, and commercial, legitimate and rejected cases are legitimate. Commercial cases are promotional. Rejected cases carry the `not_scam` decision. This isolates matching from fraud detection and review processing. There is no classifier accuracy estimate.
* All cases use the synthetic flag in an isolated, in-memory application Store. Voice maps to the call channel. Every incoming turn goes through the real local extractor, grounding and Store writes, even for excluded cases. Playground ownership comes from the context file. Family IDs, groups, scripts, annotated identifiers and pair labels never enter the matcher. No provider, embedding, transport, API or browser calls run here.
* Baseline projects all peers from `compute_networks` using the existing shared-message evidence. Phase 9 calls `related` at its default five-lead limit for every case. Baseline has no visitor-scoped relationship view. Existing content campaigns do not establish network membership.
* A pair counts as returned if either endpoint lists the other. Channel and language breakdowns count directed results by focal case. The direct metric compares direct evidence against the 346 pairs with an identifier, a script or both. The exact and script metrics test each signal separately. A script citation check verifies the compared source messages, without claiming that the wording establishes a link.
* The scorer also computes connected components across all returned leads. This is a diagnostic. Production networks use shared identifiers only. Exact group matches require identical non-singleton membership. For each independent event, the runner copies the original database, replaces the target state or re-extracts the replacement transcript, and requeries all 240 cases. Group scoring compares entire affected components, including outside members, singleton status and exclusions.
* Timings cover local warm single-case matching, including network computation. Each size uses three warm-ups and 30 measured lookups with a fixed stride. The 500-case pool cycles 141 eligible operational transcripts. Counts denote total cases including the focal case. Timing excludes ingestion, transport and rendering. Hardware and load affect the measurements.

## Findings

| Measure | Baseline 7fd0b1d | Phase 9 298c47f |
| --- | ---: | ---: |
| Related pairs returned | 124/450 | 218/450 |
| Precision | 100% | 100% |
| Recall | 27.56% | 48.44% |
| F1 | 43.21% | 65.27% |
| Direct pairs | 124/346 | 218/346 |
| Identifier only | 72/118 | 118/118 |
| Script only | 0/140 | 12/140 |
| Both signals annotated, any lead | 52/88 | 88/88 |
| Indirect | 0/104 | 0/104 |
| Inferred component pairs | 124/450 | 256/450 |
| Exact groups | 6/30 | 13/30 |
| Exact groups after each independent event | 10/48 | 22/48 |

Phase 9 gained 82 same-visitor identifier pairs and 12 script-only pairs. Both revisions extracted the 220 annotated identifier and message combinations. Phase 9 cited the correct sender messages for 412 directed shared-identifier links and 36 directed script comparisons. Both revisions returned zero false links across 822 same-topic negatives, 8,809 unrelated pairs and 18,599 exclusions. Of the exclusions, 830 shared an identifier or script. These are designed examples and cannot establish a production false-positive rate.

Only 18 of 228 annotated script pairs reached the fixed 0.5 threshold, including six of the 88 pairs with both signals. The remaining 210 fell below the score threshold. Each transcript has at most one identifier, so every indirect path needs a script edge. Production keeps scripts separate from identifier networks. Even the scorer's combined graph connected just 10 of 104 indirect pairs.

All 22 newly excluded targets disappeared from Phase 9 results. Exact affected groups matched in 9/10 review rejections, 11/16 reclassifications, 2/14 corrections and 0/8 splits. All eight split scenarios already had fragmented groups before review. The separate five-case URL chain in `v6_controls.py` passed on both revisions, including indirect peers, item rejection and restoration, victim exclusion and removal of a bridge case.

In two corrections and seven reclassifications, the five-lead display limit hid one exact pair per event. This optional Phase 9 diagnostic raises the limit only after scoring and recovers all nine.

```sh
(cd 298c47f && env -i HOME=/tmp PATH=/usr/bin:/bin PYTHONPATH=.:tests "$PYTHON" -B \
  "$RUNNER/v6_controls.py" --corpus "$CORPUS" --phase9-trace "$RUNNER/phase9.trace.json")
```
