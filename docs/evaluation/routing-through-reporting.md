# Routing through reporting

Use this guide to trace a decision through the current implementation of phases 7 to 11. [Architecture](../architecture.md) shows the flows. [API](../api.md) covers requests and access controls. The evaluation methods linked below describe their frozen builds, whose defaults and fields can differ from today's code.

## 7. Identify the speaker's purpose

[Intent interpretation](../../app/orchestrator/intent.py) separates a sender's own words from quoted demands. A `Signal` carries an `Intent`, reason, assistance kind, transaction state, reported-speech flag and risk flag. A warning sign in a quote can coexist with a request for help.

| Typed intent | Interpretation |
| --- | --- |
| `suspected_fraud_attempt` | The sender appears to direct a risky action. The fraud assessment is separate. |
| `seeking_help` | The sender wants protective advice. No loss is required. |
| `reporting_fraud` | The sender describes another party's conduct or makes a complaint. |
| `recovery_assistance` | The sender reports harm or seeks recovery of money or access. |
| `verifying_legitimacy` | The sender asks whether a request or source is genuine. |
| `legitimate_communication` | The exchange appears routine or informational. |
| `commercial_communication` | The message promotes an offer or service. |
| `unclear` | The sender has supplied insufficient context. |

`project` reads committed sender observations from `message.received` and `transcript.committed`. It skips late observations and references outside the case. Acknowledgements preserve established purpose. The latest transaction can have a different source from the current intent. Help, reporting, recovery and verification are protected purposes.

The [orchestrator](../../app/orchestrator/__init__.py) handles stops before normal replies. The [resolver](../../app/orchestrator/policy.py) preserves final reviewer decisions and assistance against detector updates and rejects stale results. A disputed loss claim during suspected fraud can pause engagement for review. Confirming fraud reported by a victim preserves their protection unless a reviewer explicitly attributes the loss claim to the sender's deception.

## 8. Read the checklist

[Case detail](../../app/web/api.py) and the report writer use the same [assessment](../../app/report/analytics.py). The [checklist](../../app/checklist.py) recommends the next action. Only the orchestrator changes the conversation.

* Every case has intent and outcome. An attempt or protected purpose adds category, support and review. Other cases can acquire a review objective when evidence or assessment needs attention.
* Attempts, reports and verification questions add identity, request and pressure. Attempts include indicators and financial demand even if still pending. Protected cases add harm and can include supplied indicators or a demand. Payment cues or a stated method can make payment method applicable.
* Each objective carries an observation, message and evidence references, and one of `pending`, `established`, `needs_review` or `unavailable`. The checklist counts established and applicable objectives separately. A closed case can have unresolved objectives.

For `next_action`, the first applicable rule wins.

1. Stop or consent exclusion stops processing. Closure, import or wrap-up concludes the investigation. Reviewer rejection selects observation for any remaining open case.
2. A protected purpose or victim flag selects assistance, with separate verification guidance. A remaining review flag requests human review.
3. Automated observation, routine communication and advertising select observation. Only an attempt in persona mode selects continued investigation.
4. Clarification requires clarification mode, no earlier persona question and no refusal. Otherwise the case awaits context.

## 9. Interpret related cases

[Related cases](../../app/related.py) require suspected or confirmed fraud and exclude victim reports. Matching separates real and synthetic records. Playground peers must belong to the same visitor. The default view returns up to 12 leads, ordered by shared identifier count, script similarity and case ID.

* **Shared identifiers.** [Exact networks](../../app/networks.py) require a supported, nonempty normalized key in at least two distinct eligible cases. Keys include payment handles, phone numbers, accounts, cards, URLs, APKs, email, crypto wallets and social handles. Names, amounts and IFSC codes cannot form edges. Bare shared platforms are excluded. Selected generic landing paths lose their edge at three or more cases.
* **Similar scripts.** The search considers the focal case and up to 500 peers, using up to 20 inbound messages per case. It requires eight words after placeholder removal, then compares distinct content words of at least three characters. At least five shared words and a score of 0.5 are required. The score divides the shared count by the square root of the product of both vocabulary sizes.
* **Indirect leads.** Traversal can reach peers through an intermediate case. Inspect `shared`, `script`, `network` and `via` before attributing a direct connection. A script match alone cannot join an exact network. [Campaigns](../../app/campaigns.py) separately compare word and character TF-IDF vectors against group centroids, with equal weights and a 0.5 join threshold.

## 10. Follow a correction

[Evidence records](../../app/evidence.py) group observations by case, kind and normalized value. Each retains source messages, available spans, extraction method, original basis and history. Repeated occurrences can share a review. A sender correction can supersede an earlier value while preserving its source.

1. Select a stored item. Confirmation requires a supported source. A correction must point to a different eligible value of the same kind in this case. Free-form notes cannot supply replacement evidence.
2. Send `confirmed`, `rejected`, `corrected` or `cleared`. Operators can supply `expected_revision`. [Visitors](../../app/channels/playground.py) must supply it and use item IDs. A repeat of the latest identical decision returns the existing review. A conflicting stale revision returns HTTP 409.
3. Reload the case and check the objective references, effective evidence and peers. Rejected or replaced keys lose eligibility. Clearing a decision restores the underlying evidence rules. Case-level review separately governs fraud and closure.

## 11. Verify the report and export

[Financial analysis](../../app/report/analytics.py) assigns roles per mention and retains correction sources. Requested, reported-paid and reward amounts are grouped separately by currency and distinct value. A total can represent one value or an explicit uninterrupted sum in one sender turn. Missing totals are unknown. A payment claim alone cannot establish loss.

[Report state](../../app/report/state.py) tracks a revision over case facts, transcript, evidence, reviews and relationships. Receipts and generated summaries do not invalidate it. The [writer](../../app/report/__init__.py) checks the revision again before saving a version. [Refresh](../../app/report/refresh.py) revisits affected closed cases locally and reconciles on startup.

* Read `report_state.status` independently of closure. It can be `not_generated`, `generating`, `available`, `outdated` or `failed`. An interrupted attempt can leave a retryable local preview. Only saved versions enter history.
* [Operator exports](../../app/web/export.py) include a manifest with transcript, CSV and PDF hashes. Compare the downloaded bytes with the matching revision. Current JSON requires an available report. An explicit `?version=N` can retrieve a historical snapshot.
* Visitor downloads require a closed, owned case. CSV and PDF require a current report. Public projections mask sensitive fields and omit private package paths. Operator files can contain source text and identifiers. Keep exports and replay traces private.

## Channel boundaries and checks

SMS and Telegram delivery receipts are separate from the generated reply. Voice uses final masked caller turns, provisional decisions and a separate final batch. A disconnect can change the assessment. Imported assistant messages cannot prove delivery. The playground limits comparisons and review to its visitor session.

Run the focused tests from the project root with test dependencies installed.

```sh
python -m pytest -q tests/test_phase7.py tests/test_phase8.py tests/test_phase9.py \
  tests/test_phase10.py tests/test_phase11_reports.py tests/test_phase11_exports.py
```

[Intent and checklist replay](../../evals/intent/method.md) uses scripted provider profiles and transcript-only voice. [Matching](../../evals/matching/method.md) controls upstream eligibility. [Review](../../evals/review/method.md) checks route behavior against seeded evidence. [Reporting](../../evals/reporting/method.md) checks persisted facts, exports and local fault recovery. These exercises cannot estimate live detection accuracy, audio quality or delivery reliability.
