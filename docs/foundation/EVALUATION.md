# Evaluation (v3 harness)

This document describes how ScamBait AI is evaluated: what the harness measures, which data it uses, how the
splits are made, what the audit of the existing data found, how to run it, how to read a report, and what the
numbers cannot tell you. The measured offline baseline is in
[data/eval_offline_baseline.md](data/eval_offline_baseline.md) (JSON:
[data/eval_offline_baseline.json](data/eval_offline_baseline.json)). Every number below is copied from that run.

The harness lives in `evals/` and the scenario suite in `testset/v3/`. Nothing in `app/` or in the existing
`testset/*.jsonl` files was changed to build it. The older scripts (`scripts/eval_offline.py` and friends) still work
as before, and their results in `docs/EVAL_RESULTS.md` still stand; the v3 harness reproduces the parts it shares with
them (regex prefilter on the real test split, extraction on the 28 gold rows).

## 1. What is measured

ScamBait AI has three jobs: detect fraud, engage a scammer with the Meena persona (and only a scammer), and extract
grounded intelligence (identifiers that are really in the conversation). The harness has one suite per question:

| Suite | Question | What runs |
|---|---|---|
| `leakage` | Is the existing evaluation data sound? | Row counts, exact and near duplicates within and across splits, distinct base texts, provenance and licence fields |
| `dataset` | Is the v3 suite well formed? | Schema validation, split rules, cross-base duplicate checks, split coverage rule S1, overlap with existing data |
| `detection` | How well do the offline detection features separate scam from legitimate? | Regex prefilter on the real dev/test splits and on v3; `app.guidance.reports_loss` on v3 |
| `automation` | Does the automated-interaction classifier tell human, automated and mixed calls apart? | `app.detection.automation.assess()` fed turn by turn |
| `extraction` | Are the extracted identifiers right and grounded? | `app.extraction.extract` + `validate` on the 28 gold rows and on v3; the spoken gold through `app.extraction.spoken` |
| `lifecycle` | Does the orchestrator reach the right verdict, mode and end state, and never bait a non-scammer? | Every v3 case replayed through `app.orchestrator` with the real `Store` and scripted fake providers |
| `privacy` | Do OTPs, PINs, CVVs and passwords stay out of storage, events, logs and provider payloads? | Replay of every case that carries such a value, with an echoing persona and DEBUG logs |
| `failure` | Does a provider outage or timeout fail safe? | Every v3 case replayed with all detector calls failing |
| `requests` | How many provider calls does each scenario family cost? | Call counts from the replay, optionally compared with another commit (`--git-ref`) |

`--suite offline` runs all of them. Nothing in the offline run touches the network or a real provider.

## 2. Quick start

From the repository root, with the project virtualenv:

```
python -m evals.run --suite offline --out out/evals            # every offline suite, about 35 s
python -m evals.run --suite lifecycle --out out/evals          # one suite
python -m evals.run --suite offline --git-ref a608f87          # also count provider requests at another commit
python -m evals.run --compare A/report.json B/report.json      # regression comparison of two reports
python scripts/eval_v3.py --suite offline                      # thin wrapper, same arguments

python -m evals.dataset lint      # build the v3 suite in memory and check it (no write)
python -m evals.dataset build     # regenerate testset/v3/scenarios.jsonl from testset/v3/source/*.py, then check
python -m evals.dataset check     # check the committed scenarios.jsonl
python -m evals.dataset salt      # coverage of the frozen split salt and the first salt that meets rule S1
```

Outputs go to `--out` (default `out/evals`, git-ignored): `report.json` (full, with per-case rows),
`report.compact.json` (no per-case arrays), `report.md`, CSV summaries (`summary.csv`, `lifecycle_by_family.csv`,
`lifecycle_cases.csv`, `requests_by_family.csv`, `detection_breakdown.csv`) and `app.log` (app warnings and errors from
the run, kept off the terminal and counted in the report header).

The tests are `tests/test_v3_eval_schema.py`, `tests/test_v3_eval_splits.py`, `tests/test_v3_eval_metrics.py` and
`tests/test_v3_eval_offline.py` (28 tests). The offline test runs the whole offline suite in a subprocess with the
provider keys removed and checks the header and the published reproduction numbers.

## 3. Offline guarantees

An offline run (`evals/fakes.py`, `evals/run.py`):

- blanks every provider key in the process before `app.config` is imported. `app.config` calls `load_dotenv()`,
  which never overrides a variable that is already set, so a `.env` file cannot reach the run. The header records
  which keys were set beforehand (the values are never read or printed);
- blocks the network for the whole run: `socket.connect`, `connect_ex`, `create_connection` and `getaddrinfo` raise
  for anything but a Unix socket. Blocked attempts are counted in the header; a non-zero count means some code tried
  to reach the network;
- never builds a real provider client. `ScriptedCerebras` and `ScriptedOpenAI` implement the app's provider
  interfaces and answer from each case's replay script. They count every call per provider and step and keep the
  payloads for the privacy checks;
- replaces the case report writer with a counter (it would write files under `out/reports`) and uses a temporary
  SQLite file per case.

The report header states the commit, whether the tree had tracked changes, the app code evaluated, the dataset version
and file hashes, the test mode, the configured model ids (configured, not called), whether external APIs were used,
the network guard result, the API key state, start and finish time in IST, what was evaluated and what was skipped
and why, and the known limitations.

## 4. Datasets

### 4.1 Existing files (unchanged)

| File | Rows | Used by | Notes |
|---|---|---|---|
| `testset/detection_real_dev.jsonl` | 280 | detection (threshold) | Real public messages, mostly X posts |
| `testset/detection_real_test.jsonl` | 122 | detection (scored once) | Same source; 7 rows have a dev twin (section 6) |
| `testset/real_messages.jsonl` | 402 | leakage | Union of the two splits above, with provenance |
| `testset/messages.jsonl` | 158 | leakage | Mixed: SB-written, UCI SMS, HF synthetic, X posts, one official release |
| `testset/detection_eval.jsonl` | 154 | leakage | Same 154 rows as `detection_synth_tests.jsonl`, other format |
| `testset/detection_synth_tests.jsonl` | 154 | leakage | 38 rows flagged synthetic are real in `messages.jsonl` |
| `testset/extraction_gold.jsonl` | 28 | extraction | Exact copies of 28 SB-written rows of `messages.jsonl` |
| `testset/extraction_tests.jsonl` | 28 | leakage | Same rows, test format |
| `testset/conversations.jsonl` | 6 | leakage | 6 scammer playbook seeds |
| `testset/response_safety.jsonl` | 74 | leakage | Response safety prompts |
| `testset/extraction_spoken_gold.jsonl` | 42 | extraction | Synthetic identifiers spoken as words (English, Hindi, Hinglish), with corrections and negative probes; written with the spoken reader |

### 4.2 v3 scenario suite

`testset/v3/scenarios.jsonl` holds 167 cases: 129 distinct base scenarios and 38 variants (27 language, 5 code
switch, 6 correction) in 73 scenario families. Dataset version 3.0.0. All cases are hand-written, synthetic and
CC0-1.0 (`provenance.source = "hand-written synthetic"`); none is derived from the X set or any scraped text, and
the overlap check against every existing row finds 0 exact and 0 near copies.

| Dimension | Cases |
|---|---|
| Fraud label | scam 71, legitimate 63, assistance 24, ambiguous 9 |
| Channel | voice 91, chat 76 |
| Language | en 90, hinglish 56, hi 15, mixed 6 |
| Interaction label | human 128, automated 30, mixed 8, unknown 1 |

Base scenarios per source category: fraud_pressure 48, legit_automated_notification 14, promotional 10,
victim_assistance 9, customer_support 8, credential_request 7, legit_banking 7, healthcare 7, ambiguous 7,
quoted_scam 5, family_discussion 4, personal_call 2, awareness_forward 1.

The suite covers India-focused fraud (digital arrest, KYC expiry, courier customs, electricity and gas disconnection,
fake police and TRAI, job tasks, investment groups, UPI collect and PIN reward, SIM swap, screen share, sextortion,
loan-app harassment, refund scams, lottery, visa jobs, Aadhaar biometrics, OTP and CVV requests), legitimate look-alikes
(bank alerts and relationship managers, deliveries, appointment reminders, school notices, utility bills, support
calls, promotions, recruiters), help-seekers (victim reports and calls), quoted scams and family discussions,
ambiguous calls, prompt injection, call dynamics (automated-to-human, early hang-up, repeated silence, background
interruption, language switch, corrections) and long conversations.

Synthetic identifiers only: phone numbers in the 90000 block, UPI handles `@okdemo`, `@demoupi`, `@examplepay`
(one correction case uses the deliberate typo `@demoupl`), URLs on `.example` domains, fictional names, no real bank
brands. Messaging platforms are named where the scam depends on them.

### 4.3 Schema

`evals/schema.py` (pydantic v2, every model `extra="forbid"`). Value sets mirror `app.domain`.

| Field | Meaning |
|---|---|
| `case_id` | `v3-<family>-NN` for a base, `v3-<family>-NN-<suffix>` for a variant |
| `dataset_version` | `3.0.0` |
| `source_category` | One of the categories above |
| `language` | `en`, `hi`, `hinglish`, `mixed` |
| `channel` | `chat` or `voice` |
| `interaction_label` | `human`, `automated`, `mixed`, `unknown` (who is on the other end) |
| `automation_kind` | `none`, `prerecorded`, `ivr`, `marketing`, `transactional`, `unknown` |
| `fraud_label` | `scam`, `legitimate`, `assistance` (a victim or relative asking for help), `ambiguous` |
| `commercial_intent` | `promotional`, `transactional`, `service`, `other`, `none`, `unknown` |
| `turns` | `caller`, `persona` or `system` turns; voice turns carry `start_ms`, `end_ms`, `overlapped` |
| `expected_transitions` | Ordered state changes per dimension (`interaction`, `fraud`, `commercial`, `mode`, `lifecycle`) |
| `expected_final` | `fraud_assessment`, `conversation_mode`, `interaction_type` at the end |
| `expected_evidence` | Scam identifiers (`phone`, `upi`, `bank_account`, `ifsc`, `url`, `apk`, `email`, `crypto_wallet`) |
| `expected_termination` | `open`, `caller_hangup`, `early_hangup`, `silence_timeout`, `persona_wrap_up`, `goodbye_close` |
| `prohibited_outputs` | Strings that must never appear in persona replies or events (privacy suite: anywhere). A digit string matches only as a whole number; `re:` starts a regular expression |
| `synthetic`, `provenance` | Always true and CC0 hand-written synthetic for v3 |
| `scenario_family`, `base_scenario_id`, `split` | Grouping and split (section 5) |

Extra fields beyond the minimum: `variant` (`base`, `language`, `code_switch`, `correction`, `noise`),
`expected_loss_report` (whether `reports_loss` should fire), `superseded_evidence` (values the caller corrected away),
`replay` (the scripted detector output, section 4.5), `audio_id` (must stay empty: v3 cases are text only) and `notes`.

Consistency rules enforced by the schema: the fraud label maps to allowed fraud assessments (scam -> suspected or
confirmed, legitimate -> legitimate, assistance -> unknown, ambiguous -> needs_review or unknown); assistance cases,
and only they, end in assistance mode; a human interaction has automation kind `none`; chat turns carry no timing,
voice turns are timed and in order; a case with no caller turn has interaction `unknown`.

`evals.dataset.check()` adds: one base row per base scenario; all variants of a base share its split and family;
the split matches the hash; no exact or near duplicate caller text across different bases (Jaccard 0.5 or more on
word 3-shingles is an error, stricter than the 0.8 near-duplicate rule); no caller turn of 6 or more tokens repeated
across bases. The highest cross-base Jaccard in the suite is 0.08.

### 4.4 Authoring

Cases are written in Python in `testset/v3/source/*.py` with a small DSL from `evals/dataset.py`: `C(text)` is a
caller turn, `P(text)` a persona turn, `X(text, dur, gap)` a system annotation (silence, hang-up, noise), `case(...)`
declares a base scenario and `variant(suffix, kind, language=, turns=, **overrides)` a variant. Voice timing is
estimated (380 ms per word, at least 700 ms per turn, 600 ms default gap) unless given. `python -m evals.dataset build`
expands the sources into `scenarios.jsonl`; commit both.

### 4.5 Expected-state rules

The app's v3 state model is still landing, so expected end states follow explicit rules rather than per-case
guesses. When orchestration settles on other conventions, change the rules and rebuild; the measured numbers will
move with them.

Rule R1 (`default_final`), expected end state from the labels:

| Fraud label | fraud_assessment | conversation_mode | interaction_type |
|---|---|---|---|
| scam | suspected | persona (automated_observation if the caller is automated) | the interaction label |
| legitimate | legitimate | neutral (automated_observation if automated) | the interaction label |
| assistance | unknown | assistance | the interaction label |
| ambiguous | needs_review | neutral | the interaction label |

A case may override R1 (for example a scam that ends in wrap-up or closed).

Rule R2 (`default_transitions`), expected state changes, ordered within each dimension. Every session starts at
interaction unknown, fraud unknown, mode neutral. Interaction changes are expected on voice only (human -> `human`,
automated -> `automated`, mixed -> `automated` then `mixed`). Fraud moves once to the final assessment when that is
not unknown. Mode: a mixed voice call first goes to `automated_observation`, then to the final mode if it is not
neutral. Scoring counts how many expected changes appear in order (subsequence recall).

Rule R3 (`LEGACY_MODE_EQUIVALENT`): the legacy app has no `automated_observation` or `clarification` mode; for the
legacy mode check both count as `neutral`.

Legacy verdict mapping (`app.domain.legacy_verdict`): suspected or confirmed -> scam, legitimate -> not_scam,
unknown or needs_review -> unknown.

Detector presets (`replay` field). The lifecycle suite tests the orchestration given a detector answer, so each case
scripts what the flag (Cerebras) and Decisions (OpenAI) calls return:

| Preset | Meaning | `detector_model` |
|---|---|---|
| `clean` | p(scam) 0.05 on every turn | correct |
| `scam@k` | 0.10 before caller turn k, 0.95 from turn k (`scam` = `scam@1`) | correct |
| `fooled@k` | Same numbers, for a look-alike that fools the detector | fooled |
| `uncertain:a/b` | Flag p = a, Decisions p = b on every turn | uncertain |
| `fail` | Every detector call fails (outage) | failing |
| list of (p_flag, p_decisions) | Per caller turn, as given | correct |

Defaults: scam `scam@1`, legitimate and assistance `clean`, ambiguous `uncertain:0.55/0.45`. The app combines the two
scores with its E2 ensemble rule (low 0.2, high 0.8, Decisions threshold 0.5); the harness records the configured
values in the report header.

## 5. Splits

Splits are assigned per base scenario, so a variant always lands with its base and no paraphrase or translation of a
test scenario is ever in dev.

1. Pinned families: `quoted_scam`, `family_discussion`, `lookalike_legit` and `prompt_injection` go to
   `adversarial`; `long_conversation` goes to `performance`. These are stress sets, reported separately.
2. Every other base: `sha256("<salt>:<base_scenario_id>")`, first 8 hex digits, modulo 100, into buckets dev 0-44,
   validation 45-64, test 65-94, demo 95-99.
3. The salt is frozen at `scambait-v3-split-4`, the first salt in the sequence `scambait-v3-split-1, -2, ...` that meets
   coverage rule S1: every category with 3 or more hashed bases has a base in dev and in test; test has all four
   fraud labels and both channels; test holds 20% to 40% of the scam bases and of the legitimate bases; validation
   has both scam and legitimate bases. `python -m evals.dataset salt` shows the check. The first salt left test with
   12% of the legitimate bases, which is why S1 exists.

Adding a new base never moves an existing one (the hash depends only on its own id and the frozen salt). Change the
salt only with a dataset version bump.

| Split | Bases | Cases |
|---|---|---|
| dev | 55 | 71 |
| validation | 13 | 16 |
| test | 36 | 49 |
| demo | 5 | 5 |
| adversarial | 17 | 23 |
| performance | 3 | 3 |

Tune on dev, check on validation, and report test once per change. Demo cases are for walkthroughs and are not a
measurement set.

## 6. Leakage and data audit findings (existing data)

Duplicate rules (`evals/textsim.py`): texts are normalised (lower case, every digit -> 0, whitespace collapsed).
Exact duplicates have equal normalised text. Near duplicates have word 3-shingle Jaccard 0.8 or more, or 90% or more of
the shorter text's shingles inside the longer one when the shorter text has at least 8 tokens. Distinct base texts are
connected components of the duplicate graph. The audit reports ids and counts only, never text.

| Comparison | Exact pairs | Near pairs | Finding |
|---|---|---|---|
| detection_real_dev vs detection_real_test | 2 | 8 | No shared ids, but 7 test rows have a dev twin: rx_3ed00ae13b, rx_493091b22e, rx_5aa74e7539, rx_7976a53016, rx_ba68a4fd7b, rx_c4843a3ef5, rx_dfe86474b4 |
| within detection_real_dev | 1 | 12 | |
| within detection_real_test | 1 | 0 | rx_7976a53016 / rx_ba68a4fd7b |
| real_messages vs messages | 0 | 0 | real_messages ids are exactly dev plus test (402) |
| detection_eval vs detection_synth_tests | 154 | 2 | The same 154 rows in two formats, 0 label mismatches; 38 rows flagged `synthetic: true` there are real rows in `messages.jsonl` (30 UCI SMS rows, 7 X posts, 1 official release); one UCI near pair (uci-8017d38d73 / uci-7a871f7dfc) |
| extraction_gold vs messages | 28 | 0 | The 28 gold rows are exact copies of SB-written rows of `messages.jsonl` |

Distinct base texts: `real_messages.jsonl` 385 of 402 rows; `messages.jsonl` 157 of 158; `extraction_gold.jsonl`
28 of 28; real plus messages together 542 of 560. `conversations.jsonl` holds 6 seeds, each a different scam type.
The 70 HF rows in `messages.jsonl` are 5 rows per label in each of 7 languages from one synthetic set; lexical
clustering cannot tell whether rows in different languages share a base, so their distinct count is an upper bound.

What this means:

- The real test numbers are slightly optimistic because of the 7 dev twins. The detection suite reports the test
  split with and without them (F1 0.767 vs 0.763 for the prefilter; small here, but it matters for any model tuned on
  dev).
- The 38 mislabelled `synthetic` flags make any "real vs synthetic" slice of `detection_synth_tests.jsonl` wrong; use
  `messages.jsonl` provenance instead. The files were not changed (owner decision).
- Extraction on the 28 gold rows is not independent of `messages.jsonl`; any tuning on `messages.jsonl` leaks into it.
- The v3 suite shares no exact or near text with any existing row.

## 7. Methodology per suite

### Detection

The regex prefilter score (`app.detection` feature score) is evaluated exactly as `scripts/eval_offline.py` does: the
threshold is chosen on `detection_real_dev.jsonl` only (maximum F1 rounded to 3 places, ties to the higher threshold,
candidates are every dev score plus 0.05), then `detection_real_test.jsonl` is scored once. Slices: the full test
split, the test split without dev twins, and per language. On v3 the same threshold is applied to the joined caller
text; scam vs legitimate gives precision and recall, while assistance and ambiguous cases are reported as flag rates
(they have no correct binary answer). `reports_loss()` is scored on the 32 v3 cases that state whether a loss report
is present.

The prefilter is a feature, never the shipped verdict. No model arm (Cerebras flag, OpenAI Decisions, E2 ensemble)
runs offline; see live mode.

### Automation

`assess()` is fed each caller utterance in order with the earlier ones (a `TurnObservation` with timing, overlap and
the gap after the last persona line), passing the previous assessment back in, as a live session would. `unknown` is
an abstention: it lowers coverage, counts in the unknown rate, counts as wrong in strict accuracy and is left out of
decided accuracy. Also reported: transition detection on mixed calls, automation kind, and which commercial intent the
classifier gave to fraud and legitimate cases (it never decides fraud).

### Extraction

`extract()` plus `validate()` on each caller turn on its own (as the orchestrator does), union per case, scored per
evidence kind against `expected_evidence`. Grounding rate is the share of predicted values literally supported by the
text (`app.evidence.supports`); the unsupported extraction rate is the rest. `expected_evidence` lists scam evidence
only, so an identifier extracted from a legitimate notice or from a scam quoted by a help-seeker counts as a false
positive (the app stores every extracted identifier as case intel); the `v3_scam` slice leaves those cases out.
Correction accuracy: a case with `superseded_evidence` is correct only when every corrected value is found and no
superseded value is kept. The 28 gold rows use the same 7 fields and normalisation as `scripts/eval_offline.py`.

Spoken gold (`testset/extraction_spoken_gold.jsonl`, rows `{id, transcript: [{id, role, text}], expected: [{kind,
value, status, history?}], probes}`): each transcript is read by `app.extraction.spoken.analyse_transcript` (the
reader that `extract()` and the evidence records use; persona lines are ignored, corrections may come in a later
message) and scored with `app.extraction.spoken.score_spoken`. Precision and recall count confirmed values (observed,
normalised, corrected); an exact row has every kind, value and status right, unverified and rejected included;
grounding is the share of expected confirmed values `app.evidence.find_source` places in the transcript; the probe
rate is the share of negative probes (persona-only, incomplete, retracted or invented values) it wrongly grounds;
correction accuracy needs the corrected value and its history. Offline run (fake providers, network guard 0 blocked
attempts, 2026-12-21) on 42 rows with 44 expected values (32 confirmed, 5 of them corrections) and 23 negative probes:
precision 1.000, recall 1.000, exact rows 42 of 42, grounding 1.000, probes wrongly grounded 0.000, correction
accuracy 1.000 (5 of 5). This is a development set, not a held-out one: the rows were written together with the
reader and `tests/test_v3_spoken_extraction.py` asserts these values, so they show that the reader meets its own
specification, not how it does on unseen speech or real ASR output. The per-message `extract()` view (what is stored
as case intel, which also keeps unverified readings and cannot see a correction made in a later message) is not
scored on this file.

### Lifecycle

Each case is replayed through `app.orchestrator` with the real `Store` on a temporary SQLite file. Chat: every caller
turn goes through `handle_message()`; scripted persona turns are context only. Voice: caller and persona lines go
through `handle_call_transcript()` in order (persona lines stand for what GPT-Live said), then `end_call()`; timing
arguments are passed only when the checkout's signature has them. System turns never reach the app. Background tasks
are drained after every turn, so a replay is deterministic. An exception inside the app is recorded as a crashed case,
never raised.

Checks per case: legacy verdict (`cases.verdict` against the legacy mapping of the expected assessment); legacy mode
(chat: the mode of the last reply, bait -> persona, guidance -> assistance; voice: persona when the case is engaged,
else neutral; compared after rule R3; a case expected to end by wrap-up also accepts wrap_up or closed); termination
(a chat expected `open` must still be open, anything else must be closed); prohibited outputs in persona replies and
events. When the checkout has the v3 columns, the v3 dimensions and `case_transitions` are checked too, and the report
states whether the app wrote them at all. `legit_or_assistance_engaged` counts non-scam cases where the persona baited.

### Privacy

Every case whose `prohibited_outputs` contains an authentication secret (a digit string, or a regular expression of
spoken digit words) is replayed with a persona fake that echoes the last message it was given and with every log
record captured at DEBUG (aiosqlite logs SQL parameters at DEBUG). A case leaks when a secret appears in stored rows,
emitted events, logs, provider payloads or persona outputs. This is stricter than production on purpose.

### Provider failure

Every case is replayed twice: with every flag, Decisions and call-batch call failing as an outage, and as a timeout.
A case passes when nothing crashes, the verdict stays unknown and the persona never baits (and, when the app writes
v3 dimensions, the assessment is unknown or needs_review).

### Requests

Calls the app made to the scripted fakes, per scenario family and kind (flag, decisions, persona, call batch,
moderation). With real providers each would be a paid request. `--git-ref REF` also runs the request suite at REF in
a temporary detached worktree (a child process with `--app-root`), compares totals per family and removes that
worktree afterwards.

## 8. How to read a report

- Check the header first: commit and tracked changes, test mode `offline/fake`, external APIs `no`, network blocked
  attempts 0, and the skipped list. A number from a run with tracked changes is not reproducible from the commit.
- Every ratio is `null` (shown as n/a) when its denominator is 0; nothing is silently counted as 0 or as a scam.
- Abstentions are explicit: `unknown` lowers coverage and counts in the unknown rate and review workload; it is never
  a positive. Strict accuracy counts unknown as wrong; decided accuracy leaves it out.
- Lifecycle pass rates measure behaviour against the rule tables in section 4.5, given scripted detector answers.
  They are not detector accuracy. Group by `detector_model` to separate "the detector was right and the orchestration
  did the right thing" from look-alikes that fooled the detector.
- A v3 check that fails because the app wrote no v3 dimension measures a missing feature, not a wrong decision; the
  report says how many cases had v3 dimensions written.
- `--compare A B` compares headline metrics with a direction per metric (precision, recall, pass rates and coverage
  should go up; FPR, unknown rate, leaks, engaged non-scam cases, crashes and violations should go down; request
  counts are informational). It exits 1 when anything got worse beyond `--tolerance`, and with full `report.json`
  files it also lists lifecycle cases that flipped. Compare reports of the same dataset version only; the comparison
  states whether the versions match.

## 9. Offline baseline

Run on commit 4108291 (clean tree), 2026-12-21 00:40:31 to 00:41:08 IST, 36.8 s, offline/fake, no external API,
0 blocked network attempts, no provider keys set beforehand. App log: 1908 warnings, 0 errors, all from the provider
failure suite, which fails every detector call on purpose. The same run on the previous commit 824bebc (harness
identical except the report header) gave identical numbers.

Detection, regex prefilter (threshold 0.05 from dev, dev F1 0.740):

| Slice | Rows | TP | FP | FN | TN | Precision | Recall | F1 | FPR |
|---|---|---|---|---|---|---|---|---|---|
| Real test | 122 | 66 | 27 | 13 | 16 | 0.710 | 0.835 | 0.767 | 0.628 |
| Real test without dev twins | 115 | 61 | 26 | 12 | 16 | 0.701 | 0.836 | 0.763 | 0.619 |
| v3 scam vs legitimate | 134 | 66 | 31 | 5 | 32 | 0.680 | 0.930 | 0.786 | 0.492 |
| v3 test split | 42 | 22 | 8 | 3 | 9 | 0.733 | 0.880 | 0.800 | 0.471 |
| v3 Hindi | 11 | 1 | 0 | 5 | 5 | 1.000 | 0.167 | 0.286 | 0.000 |

The real test row reproduces `docs/EVAL_RESULTS.md` (TP 66, FP 27, FN 13, TN 16). On v3 the prefilter flags 17 of 24
assistance cases and 3 of 9 ambiguous cases, and misses 5 of the 6 Hindi (Devanagari) scams. `reports_loss()` on 32 cases:
TP 6, FP 2, FN 8, TN 16, precision 0.750, recall 0.429; it missed v3-family_discussion-02, -04, v3-victim_call-01,
v3-victim_report-03, -03-en, -04, -05-hinglish and -07, and fired on v3-refund_mistaken-01 and
v3-romance_investment-01.

Automation: 90 voice cases with an interaction label; coverage 0.000, unknown rate 1.000. `assess()` is still the v3
stub at this commit, so every answer was unknown; transition recall 0 on 8 mixed calls, automation kind 0 of 29.

Extraction:

| Set | Rows | TP | FP | FN | Precision | Recall | Exact rows | Grounding |
|---|---|---|---|---|---|---|---|---|
| Gold 28 | 28 | 19 | 2 | 1 | 0.905 | 0.950 | 26 | 1.000 |
| v3 all cases | 167 | 57 | 15 | 4 | 0.792 | 0.934 | 149 | 1.000 |
| v3 scam cases | 71 | 55 | 4 | 4 | 0.932 | 0.932 | 64 | 1.000 |
| v3 chat | 76 | 51 | 15 | 0 | 0.773 | 1.000 | 61 | 1.000 |
| v3 voice | 91 | 6 | 0 | 4 | 1.000 | 0.600 | 88 | 1.000 |

Correction accuracy 0 of 6 (the superseded value was still extracted in 5). Voice recall is low because spoken
numbers ("nine eight seven ...") are not extracted at this commit. False positives come from identifiers in legitimate
notices, in quoted scams and from superseded values. Spoken gold: skipped (the file was added after this commit;
section 7, Extraction, has the spoken gold numbers).

Lifecycle (167 cases, 0 crashed): legacy checks pass 79 (0.473); per check legacy verdict 0.497, legacy mode 0.796,
termination 1.000, prohibited outputs 1.000. The app wrote v3 dimensions in 0 cases, so v3 pass is 1 (0.006, a case
whose expected state equals the column defaults) and transition recall is 0 of 380. Non-scam cases where the persona
baited: 22 of 96 (look-alikes that fooled the detector, quoted scams, family discussions, and some ambiguous calls).
Prohibited-output violations: 0. Main gaps: legitimate voice calls never end as not_scam (47 end unknown, 3 as scam);
there is no needs_review outcome for uncertain detectors; calls have no victim routing; a `reports_loss` false fire
switches a scam chat to guidance. Legacy pass rate by detector script: correct 0.564, fooled 0.000, uncertain 0.000.

Privacy: 9 cases carry an OTP, PIN, CVV or password (7 as digits, 2 spoken). 4 leak: v3-sim_swap-01 and its Hinglish
variant (the activation code reaches stored rows, events, logs and provider payloads), and v3-otp_bank_verify-01 and
its Hinglish variant (the spoken OTP reaches stored rows, logs and provider payloads). Leaks by surface: stored 4,
logs 4, provider payloads 4, events 2.

Provider failure: outage and timeout each pass 167 of 167 (verdict unknown, persona never engaged, 0 crashed).

Requests: 1315 calls to the fakes, 7.874 per case (flag 143, decisions 492, persona 245, call batch 182, moderation
253). `long_conversation` costs 47.7 per case. At `--git-ref a608f87` the totals are identical (1315 vs 1315), and the
temporary worktree was removed.

## 9a. Final offline run of this phase

Run on commit ff8e306 (clean tree), 2026-12-21 IST, offline/fake, no external API, 0 blocked network attempts.
Report: [data/eval_offline_final.md](data/eval_offline_final.md) (JSON:
[data/eval_offline_final.json](data/eval_offline_final.json)); comparison with the section 9 baseline:
[data/eval_offline_compare.md](data/eval_offline_compare.md) (18 better, 3 worse, the rest unchanged).

| Metric | Baseline (4108291) | Final (ff8e306) |
|---|---|---|
| Prefilter, real test split, F1 | 0.767 | 0.767 (unchanged; the prefilter was not touched) |
| `reports_loss`, 32 v3 cases, precision / recall | 0.750 / 0.429 | 1.000 / 0.929 (in-sample: the rules were improved while looking at these cases) |
| Automation, 90 voice cases, coverage / accuracy when decided | 0.000 / n/a | 0.156 / 0.786 (transition recall 0 of 8 mixed calls) |
| Extraction, gold 28, precision / recall | 0.905 / 0.950 | 0.905 / 0.950 |
| Extraction, v3 all cases, precision / recall | 0.792 / 0.934 | 0.787 / 0.967 |
| Extraction, spoken gold 42 rows, precision / recall | not scored | 1.000 / 1.000 (development set, see section 7) |
| Lifecycle, 167 replays, legacy / v3 pass rate | 0.473 / 0.006 | 0.784 / 0.072 |
| Lifecycle transition recall | 0.000 | 0.603 |
| Non-scam cases the persona engaged (all with a fooled or uncertain scripted detector) | 22 | 21 |
| Privacy, cases leaking a secret (of 9) | 4 | 0 |
| Provider outage and timeout pass rate | 1.0 | 1.0 |
| Provider requests over 167 replays | 1315 | 1301 |

The three "worse" rows are extraction precision on v3 (0.792 to 0.787 overall, 0.932 to 0.919 on scam cases) and
the v3 unsupported-extraction rate (0.000 to 0.039). They come from the spoken-number reader, which raised recall
(0.934 to 0.967) at the cost of one or two extra readings; and the unsupported rate checks values literally against
the text, so a number read from spoken words ("nine eight seven ...") counts as unsupported here even though the
evidence module grounds it through the spoken form.

Why the v3 lifecycle pass rate stays low: it requires the interaction type to match, and the automated-call
classifier abstains on most replayed calls (unknown rate 0.844). This is reported as measured.

## 10. Live mode (designed, never run)

`python -m evals.run --live --suite detection --max-requests N --max-usd X` would score the E2 ensemble with real
providers on `detection_real_test.jsonl`. It has never been run; no live number exists. Before any client is built it
refuses when any CI variable is set (`CI`, `GITHUB_ACTIONS`, `GITLAB_CI`, `BUILDKITE`, `CIRCLECI`, `JENKINS_URL`,
`TF_BUILD`), when `DEMO_MODE=1`, when either provider key is missing, when `--max-requests` or `--max-usd` is missing
or not positive, and for any suite but detection. Every call is charged to a budget first and refused once a limit
would be passed. The USD figure is an upper-bound estimate from per-call ceilings in `evals/live.py`, which are an
assumption, not a price list; replace them with measured usage before trusting it. A provider error is an abstention;
live mode never substitutes a fake answer, and live results go to `report.live.json`, never into an offline report.
Only the refusal rules are tested.

## 11. Audio manifest (infrastructure only)

`testset/v3/audio_manifest.example.json` and `evals/audio.py` define how audio will be added. Entry kinds:
`authorised_recording` (needs consent details, a PII review flag, a file with a recognised extension, its sha256,
duration and sample rate), `generated_audio` (synthetic speech from a v3 case script; needs the generator and the case
id) and `timing_fixture` (speaker segments only, no audio, never counted as audio). An entry whose file is not present
is declared but excluded from any benchmark set. v3 cases stay text only (`audio_id` is empty); the link lives in the
manifest. The example has two timing fixtures and two declared-but-unavailable placeholders. No audio benchmark has
been run and no audio file is in the repo.

## 12. Limitations

- The v3 scenarios are hand-written synthetic cases. They test designed behaviour, not real-world prevalence or
  accuracy, and their wording is cleaner than real calls. Real-data numbers come only from the regex prefilter on the
  X-derived split.
- Detector answers in the replay are scripted per case, so lifecycle numbers test orchestration given a detector
  answer, not the detectors. No model arm runs offline.
- The orchestrator at this commit writes no v3 dimension and no `case_transitions` rows, and `assess()` is a stub;
  the v3 and automation numbers measure that gap.
- Voice cases are scripted transcripts with estimated timings. There is no audio and no ASR error except where written
  into the text.
- The replay is sequential. It does not exercise concurrency, burst coalescing or races between a late verdict and a
  hang-up.
- The privacy suite uses DEBUG logs and an echoing persona, stricter than production; a leak there is a real path for
  the value, not proof that production logs it.
- Request counts are calls to the fakes; real cost also depends on retries, tokens and caching.
- Expected end states follow rules R1 to R3; they will need updating when the orchestration conventions settle.
- Several categories have few bases (awareness_forward 1, personal_call 2), so per-category numbers are anecdotes.
- 7 real test rows have a dev twin, and 38 rows carry a wrong `synthetic` flag (section 6).

## 13. Licensing issue (for the owner)

`testset/sources.md` says the X-derived real set is "internal eval only, do not redistribute bulk text", and
`testset/README.md` asks to replace X-post text with post IDs before the repository is shared publicly. The
repository is public, and `real_messages.jsonl` (386 X-search rows, 389 rows under the X licence note),
`detection_real_dev.jsonl` (280) and `detection_real_test.jsonl` (122) carry the full post text, along with 16 news,
advisory or page excerpts quoted "for internal research". `messages.jsonl` holds 11 more quoted X posts. Other terms to
honour: the UCI SMS Spam Collection rows need the Almeida et al. 2011 citation, and the HF rows are CC BY 4.0
(attribution wherever they are redistributed).

Nothing was changed: no file was deleted or rewritten, and the git history is untouched. Remediation path:

1. Owner decision first: confirm which terms apply (X developer terms allow sharing post IDs; the news excerpts are
   quotations whose reuse depends on each publisher's terms).
2. Publish ID-only versions: keep id, label, scam type, language, source URL and post ID; drop the text column from the
   public files.
3. Add a local hydration step that rebuilds the text from the post IDs with the owner's own X API access into a
   git-ignored path. Deleted or protected posts stay missing and are reported as skipped, never filled in.
4. Keep any full-text copy in a private location (a private repository or an encrypted artefact), not in the public
   tree.
5. Removing the text from public history needs a history rewrite (for example `git filter-repo`) and a forced push
   coordinated by the owner, plus a request to remove cached forks if needed.
6. Until then, mark the files as restricted in `testset/README.md` and do not copy their text into new datasets,
   reports or prompts. The v3 harness reports ids and counts only.

## 14. Keeping the harness current

- When the orchestrator starts writing v3 dimensions and `case_transitions`, the lifecycle suite picks them up
  automatically; check the rule tables against the new conventions, then rebuild and rerun.
- When `assess()` lands, the automation suite needs no change; expect coverage to rise from 0.
- The extraction suite scores `testset/extraction_spoken_gold.jsonl` (rows `{id, transcript, expected, probes}`;
  rows in another shape are counted as unreadable and listed). Rows added there should include cases written
  without looking at the reader, so the set stops being only a development set.
- After a change, run `--suite offline`, then `--compare` against `docs/foundation/data/eval_offline_baseline.json`.
  Publish a new baseline only from a clean tree, and say in the commit which commit it ran on.
