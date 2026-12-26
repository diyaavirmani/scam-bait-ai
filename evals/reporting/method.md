# V8 report evaluation

Compare Phase 10 `becf7c6` and Phase 11 `c8ac88b` on the same 200 synthetic cases, 100 ordered updates and 40 independent recovery specifications. This checks reporting given controlled upstream state. It does not measure fraud classification, model quality or live channels.

## Reproduce

Use the project's Python 3.11+ environment with test dependencies. Adjust these paths from a directory containing the two frozen checkouts and the unmodified `v8` corpus. Run with assertions enabled. The working directory for reports and SQLite files is a disposable directory under the selected trace directory.

```sh
RUNNER="$PWD/report_eval"
CORPUS="$PWD/v8"
PYTHON="$PWD/.venv/bin/python"
run_reports() (
  cd "$1" || exit 1
  for part in replay recovery
  do
    env -i HOME=/tmp PATH=/usr/bin:/bin PYTHONPATH=.:tests "$PYTHON" -B \
      "$RUNNER/v8_$part.py" --mode "$2" --corpus "$CORPUS" --trace "$RUNNER/$2.$part.trace.json" || exit 1
  done
  "$PYTHON" -B "$RUNNER/v8_score.py" --corpus "$CORPUS" --replay "$RUNNER/$2.replay.trace.json" \
    --recovery "$RUNNER/$2.recovery.trace.json" --out "$RUNNER/$2.json"
)
run_reports becf7c6 phase10
run_reports c8ac88b phase11
```

Recovery deliberately logs an injected SQLite failure. The scorer needs the two local traces from the same revision. The small result files omit transcripts and evidence values.

## Method and boundaries

* The replay verifies all frozen file digests. Every case uses synthetic suspected status to exercise the evidence path, even if the story concerns legitimate activity or a request for help. Voice maps to call. The challenge provides no visitor IDs, so playground cases share one synthetic visitor. The ten finalization targets begin open. All others start closed.
* Initial reports use only sender text, channel, case identity and the open/closed fixture. Real extraction, grounding, participant interpretation, SQLite, event storage, report writing and exports run locally. The repository's Scripted and FakeCerebras fixtures return the same generic prose. No model service is contacted. Initial predictions finish before review payloads are applied.
* Each report is compared to the stored evidence hash and persisted report event. The package check verifies the byte hashes of the transcript, CSV and PDF and the current report version. It does not assess PDF typography. Phase 11 JSON checks compare the entire report and download digest. Explicit version-one downloads after later writes are checked against the original report.
* The update runner calls the real review and finish handlers, then drains background work. Duplicate events replay the exact original request. The harness verifies their idempotency keys, which these application handlers do not take. After the 100 requests, the remaining 60 assigned review actions from the reference file run as additional human inputs. No financial roles, expected links, totals or expected outputs enter the application.
* Every correction's prior value is absent from the sender's messages. The fixture stores that value only as an ungrounded suggestion. This preserves provenance and prevents reproducing the specified active prior value. Replacements must already have been extracted. The two revisions have no explicit per-link accept/dismiss operation or observation-level unresolved decision. Pending and untouched observations therefore remain separate groups of undecided observations in scoring.
* Financial scoring uses exact sender turn, Unicode span, currency, amount and role. Phase 10's only comparable amount signal is requested_amount. Phase 11 supplies per-mention analytics. The scorer maps requested_amount to requested and reported_paid to paid. Unspecified and unverified abstain. Quoted or superseded roles require an explicit match. Repeated values count once in the distinct-fact score and separately in the 182-mention score. The 402 reference occurrences yield 398 distinct case, kind, value and turn keys.
* Neither report exports totals. The scorer's diagnostic sums distinct requested, paid and reward values per currency. It never converts currencies or declares loss. The native totals coverage is zero. Finalization checks for the required totals therefore fail even when closure succeeds and the underlying evidence survives.
* Recovery cases use a separate file-backed Store, target, referenced peer when applicable and one unrelated sentinel. The harness injects failures at SQLite commit, tests invalid and conflicting reviews, reopens a connection and resets process-local state, drops a network invalidation notification, interrupts a projection read or replays a request after ignoring its response. These are local fault injections. They do not simulate a process crash, distributed cache or remote transport. Eight relationship operations and three finalization faults have no matching interface. They are recorded as unsupported.

## Initial reports

| Check | Phase 10 | Phase 11 |
| --- | ---: | ---: |
| Saved file and event agree | 200/200 | 200/200 |
| Evidence packages verified | 200/200 | 200/200 |
| Current structured JSON downloads | Unavailable | 200/200 |
| Distinct reference values | 370/380 | 370/380 |
| Exact amount spans | 150/182 | 172/182 |
| Exact role and span | 12/182 | 46/182 |
| Distinct financial facts | 12/162 | 46/162 |
| Diagnostic sums, nonempty expected | 8/78 | 15/78 |

Phase 11 found all 20 negations, 9 of 20 failed attempts, 5 of 33 reported payments and 12 of 58 requested amounts. None of 16 rewards, 15 quotations or 20 superseded mentions received the exact role. Of 56 definite role assignments, 46 were correct. The two regressions against Phase 10 were the rupee requests in `iv-pxrz85t9pw` and `iv-ix884ywng5`, both following USD requests. Both revisions missed seven USD, two EUR and one GBP reference.

## Review and recovery

All 65 first item updates reached the expected item state. The 20 corrections began as ungrounded suggestions. Only 11 of 20 rejection fixtures could expose their requested prior link, because nine peers were on a different surface. The 10 finalizations closed the case with its active references preserved, but supplied no totals. The eight supported duplicates left state unchanged. Fifteen explicit relationship decisions and their two duplicate replays were unsupported. Thus 71 of 100 complete postconditions matched, comprising 65 item changes and six duplicate item actions.

After injecting faults, both revisions persisted exactly one logical write and preserved the unrelated control for 29/29 exercised cases. The recovered report was current in 5/29 Phase 10 cases and 29/29 Phase 11 cases. Strict checks of both immediate and recovered state matched 19/40 scenarios on each build. Eleven scenarios were unsupported. Of the remaining ten misses, five finalizations lacked totals, four prior values could not be grounded and one rejected case had a cross-surface peer. Dropping a notification tests local invalidation. The clean reopen and repeated application calls are narrower than actual crashes and network failures.

Phase 11 refreshed each of the 65 item updates without another provider call. After the full sequence and additional reviews, 200/200 reports were current, up from 68/200 in Phase 10. The 140 newly versioned cases each passed current and historical JSON checks. The initial 200 scripted report calls and ten finalization calls were the only report calls in either run. Phase 11 recorded 48/50 confirmations, 35/35 corrections and 40/40 rejections. The two missing confirmations targeted foreign-currency amounts.

Both versions returned all 39 initial same-scope direct links and removed the 11 observable rejected links. Neither crossed surfaces. V8 expects 21 direct links across surfaces before review and 12 afterward, so the full-pair score counts those intentional exclusions as misses. Both versions also linked 19 same-scope pairs on common-service addresses alone. These yielded all 19 false positives among 120 pairs. Direct membership matched 80/120 before review and 89/120 afterward. Seven of 15 expected indirect peers appeared as indirect leads.
