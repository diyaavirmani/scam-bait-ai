# V7 review replay

The primary run uses each channel's review route. A second run sends all cases to the operator route to isolate changes to that common API. Both runs use the same 200 synthetic investigations and 776 requests in file order. There are 557 existing operational requests, 189 playground requests and 30 missing-case requests.

## Reproduce

Use the project's Python 3.11+ environment with test dependencies. In Bash or Zsh, set paths from a directory containing the frozen corpus, two checkouts and these scripts.

```sh
RUNNER="$PWD/review_eval"
CORPUS="$PWD/v7"
PYTHON="$PWD/.venv/bin/python"
(cd "$CORPUS" && "$PYTHON" -B source/verify.py)
run_review() (
  cd "$1" || exit 1
  for mode in channels operator
  do
    flags=()
    if test "$mode" = operator; then flags=(--operator-only --reviews-only); fi
    result="$RUNNER/$2.$mode"
    env -i HOME=/tmp PATH=/usr/bin:/bin PYTHONPATH=.:tests "$PYTHON" -B \
      "$RUNNER/v7_review.py" --mode "$2" --corpus "$CORPUS" --trace "$result.trace.json" "${flags[@]}" || exit 1
    "$PYTHON" -B "$RUNNER/v7_score.py" --corpus "$CORPUS" --trace "$result.trace.json" \
      --out "$result.json" || exit 1
  done
)
run_review 298c47f phase9
run_review becf7c6 phase10
```

The replay reads only inputs and events. The scorer verifies the manifest and joins sealed answers after replay. Keep assertions enabled. Trace files contain synthetic evidence and are unnecessary for a fresh run.

## What was measured

* The repository's offline HTTPX ASGI clients call the actual dashboard and playground routes. Real Store, Bus, extraction, evidence, checklist, related-case and report-state code runs in memory. Test setup seeds incoming turns and suspected state on every case. No fraud classifier, external provider, voice service, browser or live transport runs.
* Voice maps to call. The challenge supplies no playground visitor identities, so one synthetic test visitor holds all 50 cases. The fixture uses the configured maxima of 50 cases and 500 processing attempts. Missing investigations go through the operator API with an absent case key. No such case may be created.
* Review verbs map to the application's confirmed, rejected, corrected and cleared decisions. The operator receives kind, value, expected revision and any replacement value. Confirmations also send the selected message ID. The visitor endpoint requires observation IDs. A missing source or replacement uses a nonexistent ID so that the route itself rejects the request.
* Exact attempts require matching acceptance, change, revision, current decision and replacement. Change comes from the committed item-review count. Phase 9 exposes no observation revision, so the scorer uses the count of matching history rows. The Phase 9 visitor review route is absent. All 189 attempts count as unavailable there, including error requests that incidentally returned 404. The operator-only comparison removes this route difference. All stale attempts request a clear, which Phase 9 cannot perform. Any matching stale results there are incidental refusals.
* A current saved summary is a fixture. Before each request on an existing case the runner stores a versioned summary with the current application input revision. It then checks the actual report status after the request. It tests invalidation without generating narrative text. The run checks that all sender turns remain unchanged and compares review, audit and mutation counts.
* V7 defines checklist changes as changes to evidence-kind sets. The application checklist tracks objectives and references. The primary run supplies participant observations from the local intent interpreter. The operator-only control omits participant observations and is excluded from objective checklist scoring. Metrics show the actual checklist change separately from kind sets derived from application evidence categories. The diagnostic decisions projection follows V7 semantics, treating a correction's effective replacement as verified and only explicit rejection as rejected.
* V7 asks about exact identifier overlap even across surfaces. The scorer computes those comparisons offline with the latest state of each peer. Only same-scope pairs are compared to the application's direct links. Cross-surface checks measure isolation. The application has no separate verified-only relationship list.

## Findings

| Exact outcome | Phase 9 298c47f | Phase 10 becf7c6 |
| --- | ---: | ---: |
| Channel routes | 438/776 | 770/776 |
| Operator-only control | 576/776 | 770/776 |
| Confirm | 181/240 | 239/240 |
| Reject | 96/130 | 129/130 |
| Supported correction | 0/120 | 119/120 |
| Reversal | 0/60 | 59/60 |
| Duplicate | 23/43 | 43/43 |
| Stale revision | 18/38 | 37/38 |
| Unsupported confirmation | 50/60 | 60/60 |
| Unsupported correction | 40/55 | 54/55 |
| Unavailable case | 30/30 | 30/30 |

Category rows refer to the channel routes. The Phase 10 visitor route matched 189/189 attempts. Phase 10 wrote 546 review rows and 546 corresponding audit rows. All 43 duplicates succeeded without another review. No stale, unsupported or unavailable request mutated a review. All sender messages survived unchanged.

Both versions exposed 522 of 528 mentions as separate review records. Four repeated values collapse to their first source. The local amount extractor excluded “INR 250 day pass” as a count. The sender in v7-124 explicitly replaced a UPI address within one message, so extraction omitted that original address from reviewable items. V7 requires the withdrawn observation to remain reviewable. This single case caused all six Phase 10 attempt mismatches, including two correctly refused attempts that lacked the expected revision.

The following results refer to Phase 10's channel run.

* Current reports became outdated for 546 of 550 expected changes. All 196 unchanged requests left their reports current. Report staleness agreed with the actual committed change in all 746 checks.
* Direct identifier links matched the expected available state in 361 of 367 same-scope checks and changed correctly in 366 of 367. No cross-surface link appeared before or after any of the 241 cross-surface checks.
* The offline overlap calculation matched 602 of 608 available-sharing states and 604 of 608 verified-sharing states. It detected 163 of 165 expected relationship changes with no additional changes. These are repeated event checks across 80 pairs.
* The actual evidence categories matched all three expected kind sets after 573 of 746 requests. They captured 471 of 502 expected kind changes and showed 48 additional changes. The app marks a corrected source as rejected and records a reference in the replacement history. The replacement still needs separate human confirmation. V7 treats the correction as verification of the replacement. Applying those V7 semantics to stored decisions yielded 737 of 746 exact kind sets and 742 of 746 correct change flags. These last two numbers measure a scorer projection.
* With local participant signals, the Phase 10 objective checklist changed on 99 of 502 expected kind changes and 47 additional requests. That gives 296 of 746 matching change flags, compared with 295 of 746 for Phase 9. The observed Phase 10 changes followed 73 rejections, 47 corrections and 26 reversals. A confirmation can change verified status while leaving the objective's evidence reference unchanged.

These are descriptive results on authored synthetic material. The sample contains no true concurrency, and the repeated observations do not exercise independent edits to each repeated occurrence. They cannot establish live classification, exposure rates or end-to-end channel performance.
