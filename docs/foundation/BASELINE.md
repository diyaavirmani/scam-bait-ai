# Baseline before the v3 foundation work

Measured on 20 Dec 2026 (IST), before any v3 change, from a fresh clone of `diyaavirmani/scam-bait-ai`.

| Item | Value |
|---|---|
| Baseline commit | `a608f8714131a49908b09e3ddb370986c8055ff7` (main, "Merge pull request #2 from diyaavirmani/review-fixes") |
| Other remote branches | `review-fixes` (already merged into main by PR #1 and PR #2) |
| Open pull requests | none (PR #1 and PR #2 merged on 12 Dec 2026) |
| CI workflows | none (`.github/` did not exist); `scripts/prepush_check.sh` was the only gate |
| Licence file | none (GitHub reports no licence) |
| Machine | macOS 26.6.2, Intel Core i7-9750H (12 logical CPUs), 16 GB RAM |
| Python | 3.12.14 in an isolated `.venv` (README asks for 3.12) |
| Node / npm | Node 26.15.0, npm 11.21.3 (dashboard `engines`: node >= 20) |

All numbers on this page are from single local runs at `a608f87` on the machine above. Their raw console output was not kept in the repository; rerun the same commands at `a608f87` to reproduce them (the prefilter and extraction numbers are deterministic; timings vary).

## Install

- `python -m venv .venv && .venv/bin/pip install -r requirements.txt`: succeeded, `pip check` reports no broken requirements. All 57 dependencies are pinned.
- `cd dashboard && npm ci`: succeeded. npm 11 printed that the `esbuild` postinstall and `fsevents` install scripts were not run (install-scripts approval); the build still worked.

## Tests

`.venv/bin/python -m pytest -q -p no:cacheprovider`: **430 passed, 0 failed, 0 skipped** in 45 s. No warnings were printed. Every model, Telegram and Twilio call in the suite is faked; no test touches the network except local fake WebSocket servers on 127.0.0.1.

## Dashboard build

`npm run build` (`tsc --noEmit && vite build`): passed in 5 s. The output (`index-dADOD30v.js` 602.77 kB, `index-3EXBefF1.css` 19.65 kB) was byte-identical to the committed `app/web/dist`, so the committed build matched its source.

## Offline evaluation (`scripts/eval_offline.py`, no keys, no network)

Ran in 1.7 s. The old-repository keyword arm was skipped (no old checkout given). Numbers are for the **regex prefilter only**, which is one feature of the detector and not the system's detection accuracy.

| Arm | Data | Result |
|---|---|---|
| Regex prefilter, threshold 0.05 chosen on the dev split (dev F1 0.74) | 122-row held-out real split (79 scam, 43 legitimate look-alikes) | TP 66, FP 27, FN 13, TN 16; precision 0.710, recall 0.835, F1 0.767; 27 of 43 look-alikes flagged |
| Same, per language | en 106 rows F1 0.807; hinglish 6 rows F1 0.40; hi 6 rows (0 scam) 4 FP; mixed 4 rows (0 scam) 2 FP | Hindi and mixed rows are too few to mean much |
| Regex extraction + validators | 28 gold rows | precision 0.905, recall 0.95, exact rows 26 of 28 |
| Local step latency p50 / p95 | this machine | prefilter 0.064 / 0.072 ms; extraction 0.29 / 0.33 ms; DB message write 0.54 / 0.77 ms; event store + SSE fan-out 0.57 / 0.78 ms |

## Datasets as found

| File | Rows |
|---|---|
| `testset/messages.jsonl` | 158 |
| `testset/real_messages.jsonl` | 402 |
| `testset/detection_real_dev.jsonl` | 280 |
| `testset/detection_real_test.jsonl` | 122 |
| `testset/detection_eval.jsonl` | 154 |
| `testset/detection_synth_tests.jsonl` | 154 |
| `testset/extraction_gold.jsonl` | 28 |
| `testset/extraction_tests.jsonl` | 28 |
| `testset/response_safety.jsonl` | 74 |
| `testset/conversations.jsonl` | 6 |

There was no voice transcript dataset. Overlap between these files is analysed in `EVALUATION.md`.

## Issues found during the baseline (not code defects)

- **Licensing.** The repository is public and has no licence file. The Twilio hackathon summaries ask for an open-source licence shown at the top of the repository; the official rules page (https://twilio.devpost.com/rules) returned HTTP 403 to automated fetches, so this needs checking by the owner. A licence is an ownership decision and was not added.
- **Dataset redistribution.** `testset/sources.md` says the X-derived real set (`real_messages.jsonl` and the splits built from it) is "internal eval only, do not redistribute bulk text", but the files are in a public repository. Nothing was deleted or rewritten; the remediation options are in `KNOWN_LIMITATIONS.md`.
