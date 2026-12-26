# Relationships, reviews and reports

**Snapshot `5d6bfab` recovered all 450 labeled relationships, matched 770 of 776 review requests on each route and kept all 200 reports current.** These are regression results on previously seen synthetic cases. Each initial candidate was frozen before its first evaluation. Later work used the observed errors, so only the initial comparison measures performance on unseen cases.

| Measure | Earlier build | Initial candidate | Observed on `5d6bfab` |
| --- | ---: | ---: | ---: |
| V6 related pairs found | 124/450 | 218/450 | 450/450 |
| V6 exact groups after changes | 10/48 | 22/48 | 48/48 |
| V7 exact channel review outcomes | 438/776 | 770/776 | 770/776 |
| V7 exact operator outcomes | 576/776 | 770/776 | 770/776 |
| V8 exact amount, currency, role, turn and span | 12/182 | 46/182 | 155/182 |
| V8 direct link decisions within scope | 63/82 | 63/82 | 82/82 |
| V8 current reports after updates | 68/200 | 200/200 | 200/200 |

The [final replay](../../evals/release/168ef8f/) matched these scores on `168ef8f`. One V7 case changed checklist guidance on three channel requests. The operator results and V8 report projections were unchanged. The [comparison](../../evals/release/168ef8f/comparison.json) records the exact baselines. Final V6 median / p95 lookup times under concurrent load were 6.5 / 9.0, 17.6 / 21.8 and 90.4 / 104.0 ms for the three pools.

## V6 relationships

[Matching method](../../evals/matching/method.md) compares `7fd0b1d` with `298c47f`. The fixture controls eligibility and visitor scope for 240 cases. The snapshot returned zero links across 28,230 negative pairs. It matched 345/346 direct pairs and reached the remaining pair indirectly. Script evidence matched 225/228 pairs. Use `all.script_signal` for this measure. The historical diagnostic still runs the earlier campaign comparator.

| Local lookup pool | Initial median / p95 | Snapshot median / p95 |
| ---: | ---: | ---: |
| 25 | 6.8 / 8.6 ms | 5.0 / 8.7 ms |
| 100 | 18.5 / 25.5 ms | 16.2 / 20.9 ms |
| 500 | 88.2 / 124.2 ms | 83.4 / 86.6 ms |

Each pool used 30 warm lookups. The largest reused 141 transcripts. Other replays shared the host, and timings exclude ingestion and transport.

## V7 reviews

[Review method](../../evals/review/method.md) compares `298c47f` with `becf7c6`. Both routes replay the same 776 sequential requests across 200 investigations and missing-case controls. One withdrawn UPI address caused all six misses. Each run recorded 546 changes with matching audit entries. All 43 duplicates avoided another write. Checklist change agreement rose from 296/746 to 310/746. The application tracks objectives and references while V7 compares evidence kinds. Concurrent edits remain untested.

## V8 reports

[Reporting method](../../evals/reporting/method.md) compares `becf7c6` with `c8ac88b`. The snapshot eliminated 19 false links from common services. Scope isolation still excluded 21 expected links before review and 12 afterward. All 200 initial packages and all 142 updated and historical JSON pairs passed integrity checks.

Neither initial build supplied totals. Snapshot totals matched 76/78 nonempty cases and 122/122 empty cases. They summarize sender claims by role and currency. They cannot establish loss. Superseded mentions remain difficult at 1/20 exact, including seven withdrawn values omitted from current evidence.

The original scorer matched 71/100 update outcomes and 19/40 recovery scenarios on all three builds. It assumes finalization totals are unavailable. Separate checks found 9/10 matching finalizations and 4/5 matching supported finalization recoveries. Seventeen update requests and eleven recovery scenarios lacked a supported operation. All 29 exercised recoveries preserved the unrelated case and committed one logical change.

These offline fixtures use scripted report prose and local fault injection. They cannot establish live channel performance, fraud classification accuracy or crash recovery. Explicit finalization exercises a different path from detecting a sender's request to stop.
