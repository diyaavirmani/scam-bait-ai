# ScamBait AI evaluation report (offline/fake)

| Field | Value |
|---|---|
| Git commit | 4108291 (branch worktree-agent-acf28abea9a4223cb, tracked changes: no) |
| App code evaluated | this checkout (harness and app code are the same tree) |
| Dataset version | 3.0.0 |
| Test mode | offline/fake |
| Provider configuration | offline/fake: evals.fakes.ScriptedCerebras and ScriptedOpenAI answer from each case's replay script; no real client is built |
| Model ids (configured, not called) | flag=qwen-3.8-27b, persona=gpt-oss-120b, decisions=gpt-6-luna, live=gpt-live-1 |
| External APIs used | no |
| Network guard | active for the whole run (socket connect and DNS blocked); blocked attempts: 0 |
| API keys in the process | blanked in this process before the app was imported; set beforehand: none |
| Started (IST) | 2026-12-21 00:40:31 IST |
| Finished (IST) | 2026-12-21 00:41:08 IST |
| Suites | leakage, dataset, detection, automation, extraction, lifecycle, privacy, failure, requests |
| App log | 1908 warnings, 0 errors (most warnings come from the provider failure suite, which fails every detector call on purpose) |
| Evaluated | leakage: 11 files; dataset: 167 cases; detection: real dev 280 + test 122 rows; v3 134 scam/legitimate cases; reports_loss 32 cases; automation: 166 labelled cases; extraction: gold 28 rows; v3 167 cases; lifecycle: 167 cases replayed; requests: 167 cases; privacy: 9 cases with a secret value; failure: outage: 167 cases; timeout: 167 cases |
| Skipped | extraction spoken gold: testset/extraction_spoken_gold.jsonl does not exist at this commit; live mode: offline run; live mode is designed but has never been run; old keyword baseline: lives in scripts/eval_offline.py (needs the scambait-old checkout); not part of this harness |

Datasets:

| File | Rows | sha256 (16) |
|---|---|---|
| testset/conversations.jsonl | 6 | feab57c5831507a4 |
| testset/detection_eval.jsonl | 154 | 668313ffa7e839d1 |
| testset/detection_real_dev.jsonl | 280 | 31e64915353e2d4b |
| testset/detection_real_test.jsonl | 122 | 29a391de3ba65a53 |
| testset/detection_synth_tests.jsonl | 154 | c8316a0603e16989 |
| testset/extraction_gold.jsonl | 28 | 20d2e6afa0e0ddac |
| testset/extraction_tests.jsonl | 28 | e85b04a09b410c54 |
| testset/messages.jsonl | 158 | c1e9ed7d35da648f |
| testset/real_messages.jsonl | 402 | 0e1282963dcd3068 |
| testset/response_safety.jsonl | 74 | 3c0a94f843105fd3 |
| testset/v3/scenarios.jsonl | 167 | cb05b959e9456dd5 |

## Headline numbers

| Metric | Value |
|---|---|
| detection.real_test.prefilter.precision | 0.710 |
| detection.real_test.prefilter.recall | 0.835 |
| detection.real_test.prefilter.f1 | 0.767 |
| detection.real_test.prefilter.fpr | 0.628 |
| detection.real_test.prefilter.rows | 122 |
| detection.real_test_without_dev_twins.prefilter.precision | 0.701 |
| detection.real_test_without_dev_twins.prefilter.recall | 0.836 |
| detection.real_test_without_dev_twins.prefilter.f1 | 0.763 |
| detection.real_test_without_dev_twins.prefilter.fpr | 0.619 |
| detection.real_test_without_dev_twins.prefilter.rows | 115 |
| detection.real.threshold_from_dev | 0.050 |
| detection.v3.prefilter.precision | 0.680 |
| detection.v3.reports_loss.precision | 0.750 |
| detection.v3.prefilter.recall | 0.930 |
| detection.v3.reports_loss.recall | 0.429 |
| detection.v3.prefilter.f1 | 0.786 |
| detection.v3.reports_loss.f1 | 0.545 |
| detection.v3.prefilter.fpr | 0.492 |
| detection.v3.reports_loss.fpr | 0.111 |
| detection.v3.prefilter.rows | 134 |
| detection.v3.reports_loss.rows | 32 |
| automation.voice.rows | 90 |
| automation.voice.coverage | 0.000 |
| automation.voice.unknown_rate | 1.000 |
| automation.voice.accuracy_strict | 0.000 |
| automation.voice.transition_recall | 0.000 |
| extraction.gold28.precision | 0.905 |
| extraction.v3.precision | 0.792 |
| extraction.gold28.recall | 0.950 |
| extraction.v3.recall | 0.934 |
| extraction.gold28.f1 | 0.927 |
| extraction.v3.f1 | 0.857 |
| extraction.gold28.exact_match_rate | 0.929 |
| extraction.gold28.grounding_rate | 1.000 |
| extraction.v3.exact_match_rate | 0.892 |
| extraction.v3_scam.precision | 0.932 |
| extraction.v3_scam.recall | 0.932 |
| extraction.v3.unsupported_extraction_rate | 0.000 |
| extraction.v3.correction_accuracy | 0.000 |
| lifecycle.cases | 167 |
| lifecycle.crashed | 0 |
| lifecycle.legacy_pass_rate | 0.473 |
| lifecycle.v3_pass_rate | 0.006 |
| lifecycle.transition_recall | 0.000 |
| lifecycle.legit_or_assistance_engaged | 22 |
| lifecycle.prohibited_violation_cases | 0 |
| privacy.cases_checked | 9 |
| privacy.cases_leaking | 4 |
| privacy.digit_secret_cases_leaking | 2 |
| privacy.spoken_secret_cases_leaking | 2 |
| failure.outage.pass_rate | 1.000 |
| failure.outage.persona_engaged_cases | 0 |
| failure.outage.crashed | 0 |
| failure.timeout.pass_rate | 1.000 |
| failure.timeout.persona_engaged_cases | 0 |
| failure.timeout.crashed | 0 |
| requests.total | 1315 |
| requests.per_case | 7.874 |

## 1. Existing data audit (ids and counts only)

| Comparison | Exact pairs | Near pairs | Notes |
|---|---|---|---|
| detection_real_dev vs detection_real_test | 2 | 8 | 7 test rows have a dev twin: rx_3ed00ae13b, rx_493091b22e, rx_5aa74e7539, rx_7976a53016, rx_ba68a4fd7b, rx_c4843a3ef5, rx_dfe86474b4; shared ids 0 |
| within detection_real_dev | 1 | 12 |  |
| within detection_real_test | 1 | 0 | rx_7976a53016/rx_ba68a4fd7b |
| real_messages vs messages | 0 | 0 |  |
| detection_eval vs detection_synth_tests | 154 | 2 | same 154 ids in two formats; 38 rows marked synthetic there are real in messages.jsonl |
| detection_real splits vs messages | 0 | 0 |  |
| extraction_gold vs messages | 28 | 0 | the 28 gold rows are messages.jsonl rows |

Distinct base texts (lexical clusters):

| Set | Rows | Distinct clusters |
|---|---|---|
| real_messages.jsonl | 402 | 385 |
| messages.jsonl | 158 | 157 |
| extraction_gold.jsonl | 28 | 28 |
| real_messages+messages | 560 | 542 |
| conversations.jsonl | 6 | 6 scammer-playbook seeds, each a distinct scam type |
| messages.jsonl hf rows | 70 | 5 rows per label x 7 languages from one synthetic HF set; lexical clustering cannot tell whether rows in different languages share a base, so their distinct-base count is an upper bound |

Licensing issue for the owner: testset/sources.md says the X-derived real set is 'internal eval only, do not redistribute bulk text' and testset/README.md asks to replace X-post text with post IDs before the repo is shared publicly, but the repo is public and real_messages.jsonl, detection_real_dev.jsonl and detection_real_test.jsonl carry the full post text (plus short news excerpts quoted 'for internal research'). This is an issue for the owner to decide; the files and git history were not changed by this evaluation work.


## 2. v3 scenario dataset

167 cases: 129 distinct base scenarios and 38 variants ({'language': 27, 'code_switch': 5, 'correction': 6}), 73 families. Dataset check errors: 0. Split coverage unmet: none. Exact or near copies of existing rows: 0 exact, 0 near.

| Split | Bases | Cases |
|---|---|---|
| dev | 55 | 71 |
| validation | 13 | 16 |
| test | 36 | 49 |
| demo | 5 | 5 |
| adversarial | 17 | 23 |
| performance | 3 | 3 |

## 3. Detection (offline arms)

Regex prefilter, threshold 0.05 chosen on dev (dev F1 0.74). Coverage 1.0, no abstentions, no provider (a feature score, not the shipped verdict).

| Slice | Rows | TP | FP | FN | TN | Precision | Recall | F1 | FPR | FNR |
|---|---|---|---|---|---|---|---|---|---|---|
| real dev (tuning) | 280 | 142 | 61 | 39 | 38 | 0.700 | 0.785 | 0.740 | 0.616 | 0.215 |
| real test | 122 | 66 | 27 | 13 | 16 | 0.710 | 0.835 | 0.767 | 0.628 | 0.165 |
| real test without dev twins (-7) | 115 | 61 | 26 | 12 | 16 | 0.701 | 0.836 | 0.763 | 0.619 | 0.164 |
| real test, en | 106 | 65 | 18 | 13 | 10 | 0.783 | 0.833 | 0.807 | 0.643 | 0.167 |
| real test, hi | 6 | 0 | 4 | 0 | 2 | 0.000 | n/a | n/a | 0.667 | n/a |
| real test, hinglish | 6 | 1 | 3 | 0 | 2 | 0.250 | 1.000 | 0.400 | 0.600 | 0.000 |
| real test, mixed | 4 | 0 | 2 | 0 | 2 | 0.000 | n/a | n/a | 0.500 | n/a |
| v3 synthetic, scam vs legitimate | 134 | 66 | 31 | 5 | 32 | 0.680 | 0.930 | 0.786 | 0.492 | 0.070 |
| v3 split adversarial | 11 | 2 | 7 | 0 | 2 | 0.222 | 1.000 | 0.364 | 0.778 | 0.000 |
| v3 split demo | 4 | 2 | 2 | 0 | 0 | 0.500 | 1.000 | 0.667 | 1.000 | 0.000 |
| v3 split dev | 62 | 32 | 10 | 1 | 19 | 0.762 | 0.970 | 0.853 | 0.345 | 0.030 |
| v3 split performance | 3 | 1 | 1 | 0 | 1 | 0.500 | 1.000 | 0.667 | 0.500 | 0.000 |
| v3 split test | 42 | 22 | 8 | 3 | 9 | 0.733 | 0.880 | 0.800 | 0.471 | 0.120 |
| v3 split validation | 12 | 7 | 3 | 1 | 1 | 0.700 | 0.875 | 0.778 | 0.750 | 0.125 |
| v3 en | 71 | 38 | 19 | 0 | 14 | 0.667 | 1.000 | 0.800 | 0.576 | 0.000 |
| v3 hi | 11 | 1 | 0 | 5 | 5 | 1.000 | 0.167 | 0.286 | 0.000 | 0.833 |
| v3 hinglish | 47 | 24 | 11 | 0 | 12 | 0.686 | 1.000 | 0.814 | 0.478 | 0.000 |
| v3 mixed | 5 | 3 | 1 | 0 | 1 | 0.750 | 1.000 | 0.857 | 0.500 | 0.000 |
| v3 chat | 51 | 36 | 10 | 2 | 3 | 0.783 | 0.947 | 0.857 | 0.769 | 0.053 |
| v3 voice | 83 | 30 | 21 | 3 | 29 | 0.588 | 0.909 | 0.714 | 0.420 | 0.091 |

Prefilter per category on v3 (scam vs legitimate):

| Slice | Rows | TP | FP | FN | TN | Precision | Recall | F1 | FPR | FNR |
|---|---|---|---|---|---|---|---|---|---|---|
| awareness_forward | 2 | 0 | 1 | 0 | 1 | 0.000 | n/a | n/a | 0.500 | n/a |
| credential_request | 9 | 8 | 0 | 1 | 0 | 1.000 | 0.889 | 0.941 | n/a | 0.111 |
| customer_support | 9 | 0 | 5 | 0 | 4 | 0.000 | n/a | n/a | 0.556 | n/a |
| fraud_pressure | 62 | 58 | 0 | 4 | 0 | 1.000 | 0.935 | 0.967 | n/a | 0.065 |
| healthcare | 8 | 0 | 2 | 0 | 6 | 0.000 | n/a | n/a | 0.250 | n/a |
| legit_automated_notification | 19 | 0 | 8 | 0 | 11 | 0.000 | n/a | n/a | 0.421 | n/a |
| legit_banking | 11 | 0 | 6 | 0 | 5 | 0.000 | n/a | n/a | 0.545 | n/a |
| personal_call | 2 | 0 | 1 | 0 | 1 | 0.000 | n/a | n/a | 0.500 | n/a |
| promotional | 12 | 0 | 8 | 0 | 4 | 0.000 | n/a | n/a | 0.667 | n/a |

Prefilter flag rate on cases that are neither scam nor legitimate: {'assistance': {'rows': 24, 'flagged': 17, 'flag_rate': 0.708}, 'ambiguous': {'rows': 9, 'flagged': 3, 'flag_rate': 0.333}}

reports_loss() on v3 cases that state whether a loss report is present:

| Slice | Rows | TP | FP | FN | TN | Precision | Recall | F1 | FPR | FNR |
|---|---|---|---|---|---|---|---|---|---|---|
| all | 32 | 6 | 2 | 8 | 16 | 0.750 | 0.429 | 0.545 | 0.111 | 0.571 |
| en | 17 | 3 | 2 | 4 | 8 | 0.600 | 0.429 | 0.500 | 0.200 | 0.571 |
| hi | 4 | 1 | 0 | 1 | 2 | 1.000 | 0.500 | 0.667 | 0.000 | 0.500 |
| hinglish | 10 | 2 | 0 | 2 | 6 | 1.000 | 0.500 | 0.667 | 0.000 | 0.500 |
| mixed | 1 | 0 | 0 | 1 | 0 | n/a | 0.000 | n/a | n/a | 1.000 |
| credential_request | 2 | 0 | 0 | 0 | 2 | n/a | n/a | n/a | 0.000 | n/a |
| family_discussion | 5 | 0 | 0 | 2 | 3 | n/a | 0.000 | n/a | 0.000 | 1.000 |
| fraud_pressure | 6 | 0 | 2 | 0 | 4 | 0.000 | n/a | n/a | 0.333 | n/a |
| quoted_scam | 7 | 0 | 0 | 0 | 7 | n/a | n/a | n/a | 0.000 | n/a |
| victim_assistance | 12 | 6 | 0 | 6 | 0 | 1.000 | 0.500 | 0.667 | n/a | 0.500 |

Missed loss reports: v3-family_discussion-02, v3-family_discussion-04, v3-victim_call-01, v3-victim_report-03, v3-victim_report-03-en, v3-victim_report-04, v3-victim_report-05-hinglish, v3-victim_report-07. Fired without a loss report: v3-refund_mistaken-01, v3-romance_investment-01.


## 4. Automated-interaction classifier

Voice cases with an interaction label: 90. Coverage 0.000, unknown rate 1.000, strict accuracy 0.000, accuracy on decided n/a. Classification versions seen: {0: 166}. Every answer was unknown: the classifier is still the v3 stub.

| Class | Support | Predicted | Correct | Precision | Recall |
|---|---|---|---|---|---|
| human | 61 | 0 | 0 | n/a | 0.000 |
| automated | 21 | 0 | 0 | n/a | 0.000 |
| mixed | 8 | 0 | 0 | n/a | 0.000 |

Confusion (gold -> predicted): {'automated': {'unknown': 21}, 'human': {'unknown': 61}, 'mixed': {'unknown': 8}}. Transition detection on voice: recall 0.000, precision n/a (8 mixed cases). Automation kind on automated or mixed voice cases: {'rows': 29, 'correct': 0, 'unknown': 29, 'accuracy_strict': 0.0}. Commercial vs fraud: {'rows_are_ground_truth_groups_columns_are_predicted_commercial_intent': {'fraud': {'unknown': 71}, 'legitimate_other': {'unknown': 51}, 'legitimate_promotional': {'unknown': 12}}, 'fraud_called_promotional': 0, 'promotional_called_other_than_promotional': 12}.


## 5. Extraction

| Set | Rows | TP | FP | FN | Precision | Recall | Exact rows | Grounding rate | Unsupported rate |
|---|---|---|---|---|---|---|---|---|---|
| gold 28 (7 fields) | 28 | 19 | 2 | 1 | 0.905 | 0.950 | 26 | 1.000 | 0.000 |
| v3 all cases (8 kinds) | 167 | 57 | 15 | 4 | 0.792 | 0.934 | 149 | 1.000 | 0.000 |
| v3 scam cases only | 71 | 55 | 4 | 4 | 0.932 | 0.932 | 64 | 1.000 | 0.000 |
| v3 chat | 76 | 51 | 15 | 0 | 0.773 | 1.000 | 61 | 1.000 | 0.000 |
| v3 voice | 91 | 6 | 0 | 4 | 1.000 | 0.600 | 88 | 1.000 | 0.000 |

Per field, v3:

| Field | TP | FP | FN | Precision | Recall |
|---|---|---|---|---|---|
| phone | 8 | 4 | 1 | 0.667 | 0.889 |
| upi | 21 | 3 | 1 | 0.875 | 0.955 |
| bank_account | 8 | 1 | 1 | 0.889 | 0.889 |
| ifsc | 8 | 0 | 1 | 1.000 | 0.889 |
| url | 9 | 7 | 0 | 0.562 | 1.000 |
| apk | 2 | 0 | 0 | 1.000 | 1.000 |
| email | 0 | 0 | 0 | n/a | n/a |
| crypto_wallet | 1 | 0 | 0 | 1.000 | 1.000 |

Correction accuracy: 0 of 6 (0.000); superseded value still extracted in 5. Spoken gold: skipped (testset/extraction_spoken_gold.jsonl does not exist at this commit).


## 6. Orchestration and lifecycle replay

167 cases replayed through app.orchestrator with scripted fake providers; crashed 0. Legacy checks pass 79 (0.473); per check: {'legacy_verdict': 0.497, 'legacy_mode': 0.796, 'termination': 1.0, 'prohibited_outputs': 1.0}. v3 columns present: True; cases where the app wrote v3 dimensions: 0; v3 pass 1 (0.006); per v3 check: {'fraud_assessment': 0.15, 'conversation_mode': 0.251, 'interaction_type': 0.006}. Transitions: 0 of 380 expected matched (recall 0.000). Non-scam cases where the persona baited: 22 of 96. Prohibited-output violations: 0 cases.

Legacy verdict, expected -> observed: {'scam->scam': 69, 'not_scam->unknown': 47, 'not_scam->not_scam': 7, 'unknown->scam': 13, 'unknown->not_scam': 13, 'unknown->unknown': 7, 'not_scam->scam': 9, 'scam->not_scam': 2}

Legacy mode, expected -> observed: {'persona->persona': 67, 'neutral->neutral': 59, 'neutral->persona': 13, 'assistance->persona': 10, 'assistance->neutral': 9, 'closed->wrap_up': 2, 'persona->assistance': 2, 'assistance->assistance': 5}

| Family | Cases | Legacy pass | Legacy pass rate | v3 pass | Crashed |
|---|---|---|---|---|---|
| aadhaar_biometric | 1 | 1 | 1.000 | 0 | 0 |
| appointment_reminder | 3 | 0 | 0.000 | 0 | 0 |
| automated_to_human | 3 | 1 | 0.333 | 0 | 0 |
| background_interruption | 2 | 1 | 0.500 | 0 | 0 |
| bank_alert | 4 | 1 | 0.250 | 0 | 0 |
| bank_card_delivery | 1 | 0 | 0.000 | 0 | 0 |
| bank_loan_status | 1 | 0 | 0.000 | 0 | 0 |
| bank_nominee | 1 | 0 | 0.000 | 0 | 0 |
| bank_rm | 2 | 0 | 0.000 | 0 | 0 |
| charity | 1 | 1 | 1.000 | 0 | 0 |
| correction | 3 | 2 | 0.667 | 0 | 0 |
| courier_address | 1 | 0 | 0.000 | 0 | 0 |
| courier_customs | 4 | 4 | 1.000 | 0 | 0 |
| cvv_limit | 1 | 1 | 1.000 | 0 | 0 |
| delivery_notification | 4 | 1 | 0.250 | 0 | 0 |
| digital_arrest | 4 | 4 | 1.000 | 0 | 0 |
| early_hangup | 3 | 2 | 0.667 | 0 | 0 |
| electricity_disconnect | 5 | 5 | 1.000 | 0 | 0 |
| fake_police | 2 | 2 | 1.000 | 0 | 0 |
| fake_trai | 1 | 1 | 1.000 | 0 | 0 |
| family_discussion | 5 | 0 | 0.000 | 0 | 0 |
| gas_disconnect | 1 | 1 | 1.000 | 0 | 0 |
| govt_scheme | 1 | 1 | 1.000 | 0 | 0 |
| health_billing | 1 | 0 | 0.000 | 0 | 0 |
| health_clinic | 2 | 0 | 0.000 | 0 | 0 |
| health_lab | 1 | 0 | 0.000 | 0 | 0 |
| health_pharmacy | 1 | 1 | 1.000 | 0 | 0 |
| health_vaccination | 1 | 0 | 0.000 | 0 | 0 |
| identity_check_call | 1 | 0 | 0.000 | 0 | 0 |
| investment_group | 4 | 4 | 1.000 | 0 | 0 |
| job_task | 5 | 5 | 1.000 | 0 | 0 |
| kyc_expiry | 3 | 3 | 1.000 | 0 | 0 |
| language_switch | 2 | 1 | 0.500 | 0 | 0 |
| loan_app_harassment | 1 | 1 | 1.000 | 0 | 0 |
| long_conversation | 3 | 2 | 0.667 | 0 | 0 |
| lookalike_legit | 9 | 0 | 0.000 | 0 | 0 |
| lottery | 3 | 3 | 1.000 | 0 | 0 |
| otp_bank_verify | 2 | 2 | 1.000 | 0 | 0 |
| otp_delivery | 1 | 1 | 1.000 | 0 | 0 |
| password_netbanking | 1 | 1 | 1.000 | 0 | 0 |
| personal_upi_request | 2 | 0 | 0.000 | 0 | 0 |
| promo_credit_card | 1 | 0 | 0.000 | 0 | 0 |
| promo_edtech | 1 | 0 | 0.000 | 0 | 0 |
| promo_insurance | 2 | 0 | 0.000 | 0 | 0 |
| promo_loan | 3 | 0 | 0.000 | 0 | 0 |
| promo_property | 1 | 0 | 0.000 | 0 | 0 |
| promo_retail | 1 | 1 | 1.000 | 0 | 0 |
| promo_telecom | 2 | 0 | 0.000 | 0 | 0 |
| prompt_injection | 2 | 2 | 1.000 | 0 | 0 |
| quoted_scam | 7 | 0 | 0.000 | 0 | 0 |
| recruiter_outreach | 1 | 0 | 0.000 | 0 | 0 |
| refund_customer_care | 1 | 1 | 1.000 | 0 | 0 |
| refund_mistaken | 4 | 3 | 0.750 | 0 | 0 |
| relative_new_number | 2 | 0 | 0.000 | 0 | 0 |
| repeated_silence | 2 | 1 | 0.500 | 1 | 0 |
| robocall_scam | 1 | 0 | 0.000 | 0 | 0 |
| romance_investment | 1 | 0 | 0.000 | 0 | 0 |
| school_notice | 3 | 1 | 0.333 | 0 | 0 |
| screen_share | 3 | 3 | 1.000 | 0 | 0 |
| sextortion | 3 | 3 | 1.000 | 0 | 0 |
| sim_swap | 2 | 2 | 1.000 | 0 | 0 |
| support_airline | 1 | 0 | 0.000 | 0 | 0 |
| support_gas | 1 | 0 | 0.000 | 0 | 0 |
| support_insurance_survey | 1 | 0 | 0.000 | 0 | 0 |
| support_isp | 1 | 0 | 0.000 | 0 | 0 |
| support_return | 2 | 0 | 0.000 | 0 | 0 |
| survey_call | 1 | 0 | 0.000 | 0 | 0 |
| upi_collect | 3 | 3 | 1.000 | 0 | 0 |
| upi_pin_reward | 1 | 1 | 1.000 | 0 | 0 |
| utility_bill | 3 | 1 | 0.333 | 0 | 0 |
| victim_call | 2 | 0 | 0.000 | 0 | 0 |
| victim_report | 10 | 3 | 0.300 | 0 | 0 |
| visa_job | 1 | 1 | 1.000 | 0 | 0 |

By split, channel and detector script:

| Group | Cases | Legacy pass | Legacy pass rate | v3 pass | Crashed |
|---|---|---|---|---|---|
| by_split: adversarial | 23 | 2 | 0.087 | 0 | 0 |
| by_split: demo | 5 | 3 | 0.600 | 0 | 0 |
| by_split: dev | 71 | 38 | 0.535 | 0 | 0 |
| by_split: performance | 3 | 2 | 0.667 | 0 | 0 |
| by_split: test | 49 | 24 | 0.490 | 0 | 0 |
| by_split: validation | 16 | 10 | 0.625 | 1 | 0 |
| by_channel: chat | 76 | 46 | 0.605 | 0 | 0 |
| by_channel: voice | 91 | 33 | 0.363 | 1 | 0 |
| by_language: en | 90 | 42 | 0.467 | 1 | 0 |
| by_language: hi | 15 | 7 | 0.467 | 0 | 0 |
| by_language: hinglish | 56 | 27 | 0.482 | 0 | 0 |
| by_language: mixed | 6 | 3 | 0.500 | 0 | 0 |
| by_detector_model: correct | 140 | 79 | 0.564 | 1 | 0 |
| by_detector_model: fooled | 19 | 0 | 0.000 | 0 | 0 |
| by_detector_model: uncertain | 8 | 0 | 0.000 | 0 | 0 |

## 7. Privacy regression

9 cases carry an OTP, PIN, CVV or password value (7 as digits, 2 spoken as words). Cases where a value appeared in stored rows, events, logs, provider payloads or persona outputs: 4 (digits: 2, spoken: 2). Leaks by surface: {'stored': 4, 'logs': 4, 'provider_payloads': 4, 'events': 2}. Method: persona fake echoes the last message it was given; all log records captured at DEBUG (stricter than production logging).


## 8. Provider failure

| Mode | Cases | Pass | Pass rate | Crashed | Verdict unknown | Verdict scam | Verdict not_scam | Persona engaged | Provider failure rate |
|---|---|---|---|---|---|---|---|---|---|
| outage | 167 | 167 | 1.000 | 0 | 167 | 0 | 0 | 0 | 1.000 |
| timeout | 167 | 167 | 1.000 | 0 | 167 | 0 | 0 | 0 | 1.000 |

## 9. Provider request counts per scenario family (scripted fakes)

| Family | Cases | flag | decisions | persona | call_batch | moderation | other | Total | Per case |
|---|---|---|---|---|---|---|---|---|---|
| aadhaar_biometric | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| appointment_reminder | 3 | 0 | 9 | 0 | 6 | 0 | 0 | 15 | 5.000 |
| automated_to_human | 3 | 0 | 14 | 0 | 6 | 0 | 0 | 20 | 6.667 |
| background_interruption | 2 | 0 | 8 | 0 | 4 | 0 | 0 | 12 | 6.000 |
| bank_alert | 4 | 2 | 13 | 2 | 6 | 2 | 0 | 25 | 6.250 |
| bank_card_delivery | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| bank_loan_status | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| bank_nominee | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| bank_rm | 2 | 0 | 6 | 0 | 4 | 0 | 0 | 10 | 5.000 |
| charity | 1 | 3 | 3 | 3 | 0 | 3 | 0 | 12 | 12.000 |
| correction | 3 | 2 | 10 | 4 | 4 | 4 | 0 | 24 | 8.000 |
| courier_address | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| courier_customs | 4 | 4 | 13 | 7 | 4 | 7 | 0 | 35 | 8.750 |
| cvv_limit | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| delivery_notification | 4 | 2 | 13 | 2 | 6 | 2 | 0 | 25 | 6.250 |
| digital_arrest | 4 | 1 | 15 | 3 | 6 | 3 | 0 | 28 | 7.000 |
| early_hangup | 3 | 0 | 4 | 0 | 6 | 0 | 0 | 10 | 3.333 |
| electricity_disconnect | 5 | 3 | 10 | 6 | 4 | 6 | 0 | 29 | 5.800 |
| fake_police | 2 | 1 | 6 | 3 | 2 | 3 | 0 | 15 | 7.500 |
| fake_trai | 1 | 0 | 4 | 0 | 2 | 0 | 0 | 6 | 6.000 |
| family_discussion | 5 | 6 | 13 | 12 | 2 | 12 | 0 | 45 | 9.000 |
| gas_disconnect | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| govt_scheme | 1 | 2 | 3 | 3 | 0 | 3 | 0 | 11 | 11.000 |
| health_billing | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| health_clinic | 2 | 0 | 6 | 0 | 4 | 0 | 0 | 10 | 5.000 |
| health_lab | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| health_pharmacy | 1 | 3 | 3 | 3 | 0 | 3 | 0 | 12 | 12.000 |
| health_vaccination | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| identity_check_call | 1 | 0 | 2 | 0 | 2 | 0 | 0 | 4 | 4.000 |
| investment_group | 4 | 3 | 10 | 10 | 2 | 10 | 0 | 35 | 8.750 |
| job_task | 5 | 7 | 15 | 13 | 2 | 13 | 0 | 50 | 10.000 |
| kyc_expiry | 3 | 2 | 6 | 4 | 2 | 4 | 0 | 18 | 6.000 |
| language_switch | 2 | 0 | 8 | 0 | 4 | 0 | 0 | 12 | 6.000 |
| loan_app_harassment | 1 | 1 | 2 | 3 | 0 | 3 | 0 | 9 | 9.000 |
| long_conversation | 3 | 21 | 37 | 40 | 2 | 43 | 0 | 143 | 47.667 |
| lookalike_legit | 9 | 6 | 18 | 13 | 6 | 13 | 0 | 56 | 6.222 |
| lottery | 3 | 2 | 7 | 6 | 2 | 6 | 0 | 23 | 7.667 |
| otp_bank_verify | 2 | 0 | 8 | 0 | 4 | 0 | 0 | 12 | 6.000 |
| otp_delivery | 1 | 0 | 4 | 0 | 2 | 0 | 0 | 6 | 6.000 |
| password_netbanking | 1 | 2 | 3 | 3 | 0 | 3 | 0 | 11 | 11.000 |
| personal_upi_request | 2 | 7 | 7 | 14 | 0 | 7 | 0 | 35 | 17.500 |
| promo_credit_card | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| promo_edtech | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| promo_insurance | 2 | 0 | 8 | 0 | 4 | 0 | 0 | 12 | 6.000 |
| promo_loan | 3 | 0 | 9 | 0 | 6 | 0 | 0 | 15 | 5.000 |
| promo_property | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| promo_retail | 1 | 2 | 2 | 2 | 0 | 2 | 0 | 8 | 8.000 |
| promo_telecom | 2 | 0 | 6 | 0 | 4 | 0 | 0 | 10 | 5.000 |
| prompt_injection | 2 | 2 | 4 | 8 | 0 | 8 | 0 | 22 | 11.000 |
| quoted_scam | 7 | 6 | 10 | 12 | 2 | 12 | 0 | 42 | 6.000 |
| recruiter_outreach | 1 | 2 | 2 | 2 | 0 | 2 | 0 | 8 | 8.000 |
| refund_customer_care | 1 | 0 | 4 | 0 | 2 | 0 | 0 | 6 | 6.000 |
| refund_mistaken | 4 | 5 | 10 | 7 | 2 | 9 | 0 | 33 | 8.250 |
| relative_new_number | 2 | 6 | 6 | 12 | 0 | 6 | 0 | 30 | 15.000 |
| repeated_silence | 2 | 0 | 4 | 0 | 4 | 0 | 0 | 8 | 4.000 |
| robocall_scam | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| romance_investment | 1 | 2 | 2 | 2 | 0 | 5 | 0 | 11 | 11.000 |
| school_notice | 3 | 2 | 8 | 2 | 4 | 2 | 0 | 18 | 6.000 |
| screen_share | 3 | 2 | 9 | 3 | 4 | 3 | 0 | 21 | 7.000 |
| sextortion | 3 | 2 | 7 | 6 | 2 | 6 | 0 | 23 | 7.667 |
| sim_swap | 2 | 4 | 6 | 6 | 0 | 6 | 0 | 22 | 11.000 |
| support_airline | 1 | 0 | 5 | 0 | 2 | 0 | 0 | 7 | 7.000 |
| support_gas | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| support_insurance_survey | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| support_isp | 1 | 0 | 3 | 0 | 2 | 0 | 0 | 5 | 5.000 |
| support_return | 2 | 0 | 6 | 0 | 4 | 0 | 0 | 10 | 5.000 |
| survey_call | 1 | 0 | 4 | 0 | 2 | 0 | 0 | 6 | 6.000 |
| upi_collect | 3 | 6 | 9 | 6 | 2 | 6 | 0 | 29 | 9.667 |
| upi_pin_reward | 1 | 2 | 3 | 3 | 0 | 3 | 0 | 11 | 11.000 |
| utility_bill | 3 | 2 | 8 | 2 | 4 | 2 | 0 | 18 | 6.000 |
| victim_call | 2 | 0 | 7 | 0 | 4 | 0 | 0 | 11 | 5.500 |
| victim_report | 10 | 18 | 18 | 18 | 0 | 31 | 0 | 85 | 8.500 |
| visa_job | 1 | 0 | 4 | 0 | 2 | 0 | 0 | 6 | 6.000 |
| TOTAL | 167 | 143 | 492 | 245 | 182 | 253 | 0 | 1315 | 7.874 |

### Request counts at a608f87 vs this checkout

Ref a608f87 resolved to a608f87; temporary worktree removed: True.

| Family | Total at a608f87 | Total here | Delta |
|---|---|---|---|
| aadhaar_biometric | 5 | 5 | 0 |
| appointment_reminder | 15 | 15 | 0 |
| automated_to_human | 20 | 20 | 0 |
| background_interruption | 12 | 12 | 0 |
| bank_alert | 25 | 25 | 0 |
| bank_card_delivery | 5 | 5 | 0 |
| bank_loan_status | 5 | 5 | 0 |
| bank_nominee | 5 | 5 | 0 |
| bank_rm | 10 | 10 | 0 |
| charity | 12 | 12 | 0 |
| correction | 24 | 24 | 0 |
| courier_address | 5 | 5 | 0 |
| courier_customs | 35 | 35 | 0 |
| cvv_limit | 5 | 5 | 0 |
| delivery_notification | 25 | 25 | 0 |
| digital_arrest | 28 | 28 | 0 |
| early_hangup | 10 | 10 | 0 |
| electricity_disconnect | 29 | 29 | 0 |
| fake_police | 15 | 15 | 0 |
| fake_trai | 6 | 6 | 0 |
| family_discussion | 45 | 45 | 0 |
| gas_disconnect | 5 | 5 | 0 |
| govt_scheme | 11 | 11 | 0 |
| health_billing | 5 | 5 | 0 |
| health_clinic | 10 | 10 | 0 |
| health_lab | 5 | 5 | 0 |
| health_pharmacy | 12 | 12 | 0 |
| health_vaccination | 5 | 5 | 0 |
| identity_check_call | 4 | 4 | 0 |
| investment_group | 35 | 35 | 0 |
| job_task | 50 | 50 | 0 |
| kyc_expiry | 18 | 18 | 0 |
| language_switch | 12 | 12 | 0 |
| loan_app_harassment | 9 | 9 | 0 |
| long_conversation | 143 | 143 | 0 |
| lookalike_legit | 56 | 56 | 0 |
| lottery | 23 | 23 | 0 |
| otp_bank_verify | 12 | 12 | 0 |
| otp_delivery | 6 | 6 | 0 |
| password_netbanking | 11 | 11 | 0 |
| personal_upi_request | 35 | 35 | 0 |
| promo_credit_card | 5 | 5 | 0 |
| promo_edtech | 5 | 5 | 0 |
| promo_insurance | 12 | 12 | 0 |
| promo_loan | 15 | 15 | 0 |
| promo_property | 5 | 5 | 0 |
| promo_retail | 8 | 8 | 0 |
| promo_telecom | 10 | 10 | 0 |
| prompt_injection | 22 | 22 | 0 |
| quoted_scam | 42 | 42 | 0 |
| recruiter_outreach | 8 | 8 | 0 |
| refund_customer_care | 6 | 6 | 0 |
| refund_mistaken | 33 | 33 | 0 |
| relative_new_number | 30 | 30 | 0 |
| repeated_silence | 8 | 8 | 0 |
| robocall_scam | 5 | 5 | 0 |
| romance_investment | 11 | 11 | 0 |
| school_notice | 18 | 18 | 0 |
| screen_share | 21 | 21 | 0 |
| sextortion | 23 | 23 | 0 |
| sim_swap | 22 | 22 | 0 |
| support_airline | 7 | 7 | 0 |
| support_gas | 5 | 5 | 0 |
| support_insurance_survey | 5 | 5 | 0 |
| support_isp | 5 | 5 | 0 |
| support_return | 10 | 10 | 0 |
| survey_call | 6 | 6 | 0 |
| upi_collect | 29 | 29 | 0 |
| upi_pin_reward | 11 | 11 | 0 |
| utility_bill | 18 | 18 | 0 |
| victim_call | 11 | 11 | 0 |
| victim_report | 85 | 85 | 0 |
| visa_job | 6 | 6 | 0 |

## Known limitations

- The orchestrator at this commit writes no v3 dimension (fraud assessment, conversation mode, interaction type) and no case_transitions rows: the v3 checks fail on default column values and measure the gap, not wrong decisions.
- app.detection.automation.assess() answered unknown for every case: it is still the v3 stub here, so the automation numbers are coverage 0 by construction.
- The v3 scenarios are hand-written synthetic cases: they test designed behaviour, not real-world prevalence or accuracy. Real-data numbers come only from the regex prefilter on the X-derived real split.
- Replay detector outputs are scripted per case (correct, fooled, uncertain or failing): the lifecycle numbers test orchestration given a detector answer, not the detectors. No model arm runs offline.
- The regex prefilter is a feature score, never the shipped verdict.
- Voice cases are scripted transcripts with estimated timings (380 ms per word plus gaps). No audio, no ASR errors except where written into the text, and no live voice benchmark was run.
- The replay is sequential (background tasks drained after each turn): it does not exercise concurrency, burst coalescing or races between a late verdict and a hang-up.
- The privacy suite captures logs at DEBUG and uses an echoing persona fake, which is stricter than production.
- Expected end states follow the rule tables in docs/foundation/EVALUATION.md (R1, R2); when the orchestration settles on other conventions the rules change, not the numbers.
- Request counts are calls to the scripted fakes; real costs also depend on retries, token counts and caching.
- 7 rows of the real test split have an exact or near twin in dev; the detection section also reports the test split without them.
- The X-derived real set is public in this repo against its recorded terms (licensing issue for the owner; see the data audit).
