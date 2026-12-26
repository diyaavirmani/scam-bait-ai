# ScamBait AI v3 foundation: final report

Period: 20 and 21 December 2026. Baseline: `a608f87` (`BASELINE.md`). Every result below was measured locally and
offline, with fake providers. **No real phone call, Twilio stream, GPT-Live session or paid model request was made.**

## 1. Executive summary

The backend now has one explicit state model and one resolver instead of a verdict string and booleans spread over
several code paths. Calls start with a disclosed, neutral assistant; Meena takes over only on suspected fraud; a
person reporting a loss gets help on calls as well as chat; a reviewer's decision reaches a live call; and the
dashboard shows only what the database committed. The voice bridge buffers early audio, tracks what was actually
played, handles interruptions on whole words, keeps every transcript line at hang-up and cannot be blocked by a
stalled socket. Automated calls are classified and grouped into campaigns with IST statistics. Usage and cost
estimates are recorded per request. A 167-scenario offline evaluation harness, a concurrent call simulator and a
four-job CI pipeline check all of it.

Two independent review rounds (separate agents with reproduction scripts) found 32 defects in the new work: 20 in
the first round and 12 in the second, most of the second-round ones introduced by the first round of fixes. All
but two minor ones were fixed with regression tests; those two are listed in `KNOWN_LIMITATIONS.md`. The
full suite went from 430 tests at the baseline to 1407 passing (1 skipped: a font that is not installed locally).

## 2. GitHub status

- Repository: `diyaavirmani/scam-bait-ai`, default branch `main`.
- At the owner's request the work was pushed straight to `main` as a fast-forward of `a608f87`, with no pull
  request and no feature branch on GitHub. No force push and no history rewrite.
- Every commit is authored and committed by `diyaavirmani`; no commit carries a co-author trailer or AI
  attribution (checked before the push, and by a CI rule on every push).
- CI: `.github/workflows/ci.yml`, jobs `backend` (imports, full test suite, repository rules), `frontend`
  (`npm ci`, build, check that the committed `app/web/dist` matches), `evaluation` (offline harness) and `voice`
  (call simulator at 1, 5, 10 and 25 sessions). The result of each push is on the repository's Actions tab.
- The first CI run (on `9aeeb10`) failed 7 call tests that passed locally: a call's first batch was "due" only
  when the machine had been up longer than the batch interval, because the last-batch time started at 0 and was
  compared with `time.monotonic()` (time since boot). A freshly booted runner, or server, waited. Fixed in
  `4740b18` with a regression test; the whole suite also passes with the clock set to 30 s after boot.
- Not changed: branch protection, visibility, collaborators, production configuration, Twilio or Telegram
  webhooks.

## 3. Defect resolution

All twelve are fixed in code and covered by tests with fakes. None was checked on a real call.

| # | Defect | Resolution | Where |
|---|---|---|---|
| 1 | Calls started as Meena before any detection | A disclosed neutral assistant starts every call ("Hello, this is an automated AI assistant answering this phone. May I know who is calling, and why?"); persona instructions are sent only when the mode becomes `persona` | `app/voice/modes.py`, `app/voice/bridge.py` |
| 2 | No victim assistance on calls | The loss-report check runs on caller lines; victims get guidance, never become suspects, and a loss claim from an already suspected sender is disputed rather than trusted | `app/orchestrator`, `app/guidance.py` |
| 3 | Verdict in the database and on the dashboard disagreed | One resolver, commit first, then a `case.state` event with a revision; the dashboard applies only newer revisions and no longer reads verdicts from detector events | `app/orchestrator/policy.py`, `state.py`, `dashboard/src/lib/store.ts` |
| 4 | A review did not reach a live call | Committed mode changes notify call listeners; a reviewer's "not a scam" ends the persona and closes the call | `register_call_listener`, `apply_review` |
| 5 | Interruptions handled poorly | Barge-in judged on whole words, acknowledgements ignored, at most one `clear` per response | `app/voice/playback.py` |
| 6 | Opening audio lost before GPT-Live started | Bounded pre-start buffer (3 s, 24 KB, 400 frames) flushed once in order; 12 s start timeout | `app/voice/audio_buffer.py` |
| 7 | Final transcript lost at shutdown | Shutdown reads until `session.closed` or a deadline; no line is cancelled midway; lines left over are stored, masked, flagged late and still extracted | `app/voice/bridge.py`, `app/orchestrator` |
| 8 | Generated speech recorded as if delivered | Twilio marks track playback; each persona line is stored as played, interrupted or unknown | `app/voice/playback.py` |
| 9 | Spoken identifiers not grounded | Spoken numbers and addresses are read with provenance (observed, corrected, normalised, supported, unverified); only the sender's own words become evidence; one identifier can be reviewed over HTTP | `app/extraction/spoken.py`, `app/evidence.py` |
| 10 | Resources never released | Case state evicted after close, voice entries become bounded tombstones, persona memory is LRU-bounded, lingering tasks bounded | `app/orchestrator/state.py`, `app/voice/state.py` |
| 11 | No voice readiness check | `/health/live`, `/health/ready`, `/health/voice`, `/health/diagnostics` | `app/main.py` |
| 12 | Partial transcripts leaked secrets | Captions are redacted cumulatively, including spoken digit words; secrets are masked before storage, including spoken, grouped and split codes | `app/voice/captions.py`, `app/persona/safety.py` |

## 4. Architecture summary

See `ARCHITECTURE.md`. In short: each case has six independent dimensions (transport, interaction, fraud,
commercial intent, mode, review) with explicit transition tables and a list of who may change each one. The
resolver's precedence is closed > human review > assistance > final verdict > provisional verdict > detector
failure; stale results are discarded by dispatch sequence; a state change is committed with a transition row and
only then announced. Legacy columns (`verdict`, `status`) are derived, so old clients keep working. Everything
runs in one process with one uvicorn worker.

## 5. Test results

- `python -m pytest -q -p no:cacheprovider`: **1407 passed, 1 skipped** (about 3.5 minutes on the machine in
  `BASELINE.md`). Baseline: 430 passed.
- Dashboard: `npm ci && npm run build` passes, and the output is byte-identical to the committed `app/web/dist`.
- Repository rules: no em dash or emoji in tracked files outside `testset/`, no co-author trailers.

## 6. Evaluation results

Offline harness, 167 synthetic scenarios, fake providers, network blocked (0 attempts). Full report:
`data/eval_offline_final.md`; see `EVALUATION.md` section 9a.

| Measure | Before | After |
|---|---|---|
| Privacy: cases leaking a secret (of 9) | 4 | 0 |
| Victim detection (`reports_loss`) precision / recall, 32 cases (in-sample) | 0.75 / 0.43 | 1.00 / 0.93 |
| Lifecycle legacy / v3 pass rate, 167 replays | 0.473 / 0.006 | 0.784 / 0.072 |
| Lifecycle transition recall | 0.000 | 0.603 |
| Extraction gold 28 precision / recall | 0.905 / 0.950 | 0.905 / 0.950 |
| Spoken extraction gold, 42 rows (development set) | not scored | 1.00 / 1.00 |
| Automated-call classifier coverage / accuracy when decided | n/a | 0.156 / 0.786 |

The regex prefilter is unchanged (F1 0.767 on the 122-row real test split). The low v3 pass rate is mostly the
classifier abstaining on replayed calls.

## 7. Performance results

See `PERFORMANCE.md`. Concurrent synthetic calls through the real bridge (fakes for Twilio and GPT-Live): all 11
checks pass at 1, 5, 10 and 25 sessions, no tasks left running; greeting p50 19 to 122 ms, turn p50 256 ms flat.
Model requests over eight fixed fixtures: 150 before, 121 after (voice call 27 to 13), approximate input tokens
51,282 to 46,213. These are not telephone capacity or real latency.

## 8. Privacy and data governance

See `PRIVACY.md`. App modes (`synthetic_demo`, `local_dev`, `live`; live refuses to start without tokens),
secrets masked before storage and before any model sees them, evidence identifiers kept, redacted logs and
captions, retention purge that removes every derived row and file (dry run by default), an audit log for reviews
and deletions, recording off. No compliance claim is made; the lawful-basis and consent questions are listed for
a lawyer.

## 9. Remaining blockers

See `KNOWN_LIMITATIONS.md`. The ones that need the owner:

1. **Licence.** The repository has no `LICENSE`; the hackathon asks for an open-source licence.
2. **Dataset.** `testset/real_messages.jsonl` and the splits built from it hold X post text marked "do not
   redistribute" in a public repository.
3. **Live test.** Nothing has been tried on a real phone or with real models; a short list of calls to make is in
   `KNOWN_LIMITATIONS.md`.
4. **Consent and notice** for callers are not collected.

Also open: no dashboard controls yet for reviewing one identifier or for `loss_claim_by_sender`; GPT-Live has no
response ids, so stale audio after a `clear` cannot be identified; the classifier abstains often; one worker only.

## 10. Local run instructions

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q -p no:cacheprovider          # all providers faked, no keys needed
.venv/bin/python -m evals.run --suite offline --out out/eval  # offline evaluation, network blocked
.venv/bin/python scripts/sim_calls.py --sessions 1 5 10 25   # concurrent synthetic calls
cd dashboard && npm ci && npm run build && cd ..             # rebuilds app/web/dist (must not change)
cp .env.example .env && ./scripts/run.sh                     # one uvicorn worker on 127.0.0.1:8000
```

Set `APP_MODE=synthetic_demo` for demos with synthetic data only. Never commit `.env`.

## 11. Next phase recommendation

1. Choose a licence and fix the dataset redistribution issue before the submission deadline.
2. Make the five real calls listed in `KNOWN_LIMITATIONS.md` (scam script, bank notification, marketing IVR, victim,
   barge-in) and record `/health/voice` and the case state after each; tune the word hold and send timeout from
   real timings.
3. Add the two missing dashboard controls (identifier review, "the loss claim was the sender's").
4. Collect a small, consented, de-identified set of real call transcripts to evaluate the automated-call
   classifier and victim detection out of sample.
5. Only after measuring a real need, move locks and fan-out to a shared store to allow more than one worker.
