# Evaluation comparison

A: docs/foundation/data/eval_offline_baseline.json (commit 4108291, dataset 3.0.0, 2026-12-21 00:40:31 IST)
B: docs/foundation/data/eval_offline_final.json (commit ff8e306, dataset 3.0.0, 2026-12-21 09:59:08 IST)

Dataset versions match: True. Regressions: 3. Improvements: 18.

| Metric | A | B | Delta | Status |
|---|---|---|---|---|
| automation.voice.accuracy_decided | n/a | 0.786 | n/a | added |
| automation.voice.accuracy_strict | 0.000 | 0.122 | 0.122 | better |
| automation.voice.coverage | 0.000 | 0.156 | 0.156 | better |
| automation.voice.rows | 90 | 90 | 0 | same |
| automation.voice.transition_recall | 0.000 | 0.000 | 0.000 | same |
| automation.voice.unknown_rate | 1.000 | 0.844 | -0.156 | better |
| detection.real.threshold_from_dev | 0.050 | 0.050 | 0.000 | same |
| detection.real_test.prefilter.f1 | 0.767 | 0.767 | 0.000 | same |
| detection.real_test.prefilter.fpr | 0.628 | 0.628 | 0.000 | same |
| detection.real_test.prefilter.precision | 0.710 | 0.710 | 0.000 | same |
| detection.real_test.prefilter.recall | 0.835 | 0.835 | 0.000 | same |
| detection.real_test.prefilter.rows | 122 | 122 | 0 | same |
| detection.real_test_without_dev_twins.prefilter.f1 | 0.763 | 0.763 | 0.000 | same |
| detection.real_test_without_dev_twins.prefilter.fpr | 0.619 | 0.619 | 0.000 | same |
| detection.real_test_without_dev_twins.prefilter.precision | 0.701 | 0.701 | 0.000 | same |
| detection.real_test_without_dev_twins.prefilter.recall | 0.836 | 0.836 | 0.000 | same |
| detection.real_test_without_dev_twins.prefilter.rows | 115 | 115 | 0 | same |
| detection.v3.prefilter.f1 | 0.786 | 0.786 | 0.000 | same |
| detection.v3.prefilter.fpr | 0.492 | 0.492 | 0.000 | same |
| detection.v3.prefilter.precision | 0.680 | 0.680 | 0.000 | same |
| detection.v3.prefilter.recall | 0.930 | 0.930 | 0.000 | same |
| detection.v3.prefilter.rows | 134 | 134 | 0 | same |
| detection.v3.reports_loss.f1 | 0.545 | 0.963 | 0.418 | better |
| detection.v3.reports_loss.fpr | 0.111 | 0.000 | -0.111 | better |
| detection.v3.reports_loss.precision | 0.750 | 1.000 | 0.250 | better |
| detection.v3.reports_loss.recall | 0.429 | 0.929 | 0.500 | better |
| detection.v3.reports_loss.rows | 32 | 32 | 0 | same |
| extraction.gold28.exact_match_rate | 0.929 | 0.929 | 0.000 | same |
| extraction.gold28.f1 | 0.927 | 0.927 | 0.000 | same |
| extraction.gold28.grounding_rate | 1.000 | 1.000 | 0.000 | same |
| extraction.gold28.precision | 0.905 | 0.905 | 0.000 | same |
| extraction.gold28.recall | 0.950 | 0.950 | 0.000 | same |
| extraction.spoken_gold.correction_accuracy | n/a | 1.000 | n/a | added |
| extraction.spoken_gold.exact_match_rate | n/a | 1.000 | n/a | added |
| extraction.spoken_gold.grounding_rate | n/a | 1.000 | n/a | added |
| extraction.spoken_gold.precision | n/a | 1.000 | n/a | added |
| extraction.spoken_gold.recall | n/a | 1.000 | n/a | added |
| extraction.spoken_gold.rows | n/a | 42 | n/a | added |
| extraction.spoken_gold.unsupported_rate | n/a | 0.000 | n/a | added |
| extraction.v3.correction_accuracy | 0.000 | 0.000 | 0.000 | same |
| extraction.v3.exact_match_rate | 0.892 | 0.904 | 0.012 | better |
| extraction.v3.f1 | 0.857 | 0.868 | 0.011 | better |
| extraction.v3.precision | 0.792 | 0.787 | -0.005 | worse |
| extraction.v3.recall | 0.934 | 0.967 | 0.033 | better |
| extraction.v3.unsupported_extraction_rate | 0.000 | 0.039 | 0.039 | worse |
| extraction.v3_scam.precision | 0.932 | 0.919 | -0.013 | worse |
| extraction.v3_scam.recall | 0.932 | 0.966 | 0.034 | better |
| failure.outage.crashed | 0 | 0 | 0 | same |
| failure.outage.pass_rate | 1.000 | 1.000 | 0.000 | same |
| failure.outage.persona_engaged_cases | 0 | 0 | 0 | same |
| failure.timeout.crashed | 0 | 0 | 0 | same |
| failure.timeout.pass_rate | 1.000 | 1.000 | 0.000 | same |
| failure.timeout.persona_engaged_cases | 0 | 0 | 0 | same |
| lifecycle.cases | 167 | 167 | 0 | same |
| lifecycle.crashed | 0 | 0 | 0 | same |
| lifecycle.legacy_pass_rate | 0.473 | 0.784 | 0.311 | better |
| lifecycle.legit_or_assistance_engaged | 22 | 21 | -1 | better |
| lifecycle.prohibited_violation_cases | 0 | 0 | 0 | same |
| lifecycle.transition_recall | 0.000 | 0.603 | 0.603 | better |
| lifecycle.v3_pass_rate | 0.006 | 0.072 | 0.066 | better |
| privacy.cases_checked | 9 | 9 | 0 | same |
| privacy.cases_leaking | 4 | 0 | -4 | better |
| privacy.digit_secret_cases_leaking | 2 | 0 | -2 | better |
| privacy.spoken_secret_cases_leaking | 2 | 0 | -2 | better |
| requests.per_case | 7.874 | 7.790 | -0.084 | changed |
| requests.total | 1315 | 1301 | -14 | changed |
