# Baseline provenance

This repository starts from the existing ScamBait AI implementation on
[diyaavirmani/scam-bait-ai-original at af19f26](https://github.com/diyaavirmani/scam-bait-ai-original/commit/af19f26c8a0b80b2e09a7b77d234a67ed21e93ba).
The source was main, commit `af19f26c8a0b80b2e09a7b77d234a67ed21e93ba`, repository ID 1441578874.
The independent destination is `diyaavirmani/scam-bait-ai`, repository ID 1512801572.
Only main was fetched. No PR refs or other branches were imported.

The original repository retains the 142 commits credited to diyaavirmani and Diya virmani.
The first of those commits already contained restricted third-party text. This import therefore
starts a new history from a screened snapshot. The application, dashboard, built assets, tests,
dependency specifications, CI workflow, historical documentation and README are unchanged.

## Evaluation data in this checkout

The original testset README, source notes, append log, reports and their numbers describe the
source revision. Its external data preparation scripts and inputs are outside this import.
The following six files under `testset/` belong to that offline collection process and include
quoted material, source selectors or dependencies on those inputs.

- `build_testset.py`, `curated_v2_spec.py`, `overrides.json`
- `build_realset.py`, `append_realset.py`, `finalize_realset.py`

The 402 rows from external posts and publications and the 42 non-synthetic starter messages
use synthetic lexical fixtures in all six JSONL views. The two summary files describe the imported
data. Names such as `detection_real_test` and metric keys containing `real` are retained for
compatibility. IDs, split membership, labels and source strata (including language) describe the
original rows. No external message text or personal links are needed to run CI.

For each replacement, a fixed vocabulary supplies representative terms for the original regex
feature names, plus a neutral synthetic phrase. Normalised exact duplicates share a fixture.
Generation was independent of the label, score, threshold and split. Each replacement was
checked against its original feature list and score. The regression tests still exercise the
prefilter, threshold selection, classification accounting, outages and extraction. These fixtures
cannot measure natural-language detection accuracy, multilingual performance or the original
near-duplicate rate. For those checks, use separately authorised input in a private, isolated
source checkout. Do not upload that content or use proxy rows to benchmark live providers.

The 116 existing synthetic starter messages, gold extraction sets, persona cases, conversation
seeds and v3 scenarios remain intact. The 70 Hugging Face synthetic rows and their derived
views retain attribution to [bhavya2910](https://huggingface.co/datasets/bhavya2910/indian-scam-sms-synthetic-audited)
under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Per-row generator details are
in `testset/messages.jsonl`.
