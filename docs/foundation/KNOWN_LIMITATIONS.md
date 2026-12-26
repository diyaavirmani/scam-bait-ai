# Known limitations and open decisions

What this phase did not do, could not verify, or left for the owner to decide. Numbers come from
`docs/foundation/data/` and are offline, with fake providers.

## Decisions only the repository owner can make

1. **No licence file.** The repository has no `LICENSE`. Without one, others have no right to use, copy or modify
   the code. Hackathon rules ask for an open-source licence shown in the repository. This phase did not choose
   one for you. If you choose one, add `LICENSE` at the root and a licence line in `README.md`.
2. **Third-party text in a public repository.** `testset/real_messages.jsonl` (and the splits built from it:
   `testset/splits/*`) hold excerpts of public X posts whose own `license` field says "internal research/eval only
   ... do not redistribute bulk text (share post IDs/URLs instead)". The repository is public. Options: keep only
   post ids/URLs and a fetch script, replace them with synthetic rewrites, or make the dataset private. Nothing was
   deleted or rewritten in this phase. Git history will still hold the text whatever you choose.
3. **Lawful basis, notice and consent.** Consent settings are recorded (`app.privacy.consent_metadata`) but no
   notice is played and no consent is collected in any channel. `PRIVACY.md` lists the questions for a lawyer. No
   compliance claim is made.

## Not tested live

- No real phone call, no real Twilio Media Stream, no real GPT-Live session, no real Cerebras or OpenAI request
  was made in this phase. Every voice result comes from fakes (`tests/test_v3_voice_fakes.py`,
  `scripts/sim_calls.py`). Twilio and GPT-Live protocol details were taken from their documentation, as listed in
  `VOICE_RELIABILITY.md`.
- Before relying on the voice path: one real call each for a scam script, a recorded bank notification, a
  marketing IVR, a victim describing a loss, and a barge-in while Meena speaks; check `/health/voice`, the stored
  `delivery` values and the case state after each.

## Voice

- GPT-Live has no response ids and no cancel or truncate. After a `clear`, audio already generated for the
  interrupted response may still arrive, and the bridge cannot tell it from a new response. It is played. The
  bridge sends at most one `clear` per response and ignores backchannels, which limits the effect.
- GPT-Live sends no speech-started event. Barge-in is detected from the first caller transcript delta, which
  arrives later than the speech itself. An optional local energy detector (`app/voice/vad.py`,
  `VOICE_LOCAL_VAD=1`) can fire earlier but is off by default: it cannot tell the caller from line echo or noise
  and has not been tuned on a real line.
- The neutral greeting says it is an automated assistant. A scammer who hears that may hang up before detection
  has enough to go on. This is deliberate (no false claim to be human), but it costs engagement.
- The pre-start buffer holds at most 3 s of caller audio. On overflow the oldest audio is dropped and its
  duration counted.
- Barge-in waits for a whole word (up to 0.3 s for a word still being transcribed) so acknowledgements like
  "accha" or "theek hai" do not cut Meena off. Halves of a word that arrive more than 0.3 s apart are judged
  separately. The timings were chosen on fakes, not on real GPT-Live delta timing.
- A caller line that ends in a bare code (digits or digit words, not after an amount or evidence word) is held a
  little longer so a following "that is the OTP" lands in the same line and is masked. When Meena starts to answer,
  the held line is closed at once.
- A failed or timed-out send to Twilio ends the call as failed, unless Twilio's `stop` arrived just before (a
  normal hang-up). This assumes Twilio always sends `stop` before it closes the socket; a real line must confirm
  it. A stall of the GPT-Live socket longer than `VOICE_SEND_TIMEOUT_S` (5 s) also ends the call.

## Classification and detection

- The automated-call classifier (`app/detection/automation.py`) is rule based and conservative. On the 90 voice
  replay cases it abstains most of the time (it decides only when the signals are clear); when it decides it is
  right about 4 times in 5. It was tuned on hand-written English, Hindi and Hinglish text, not on real call audio
  or real speech-recognition output. Other Indian languages are not covered. See `AUTOMATED_CALLS.md`.
- Because the classifier often abstains, most replayed calls end with interaction type `unknown`, which is why
  the strict v3 lifecycle pass rate in the evaluation is low. This is reported as measured, not tuned away.
- A call that starts harmlessly can get a final "legitimate" verdict from the first batch check. If the caller
  later turns to fraud, the case goes to `needs_review` and a new batch check runs at once; the persona starts only
  when that check says scam. With a correct detector this works in 29 of 33 replayed voice scams; in the other 4
  the call ends before the new verdict arrives.
- `reports_loss()` (victim assistance) is a set of regular expressions. On the 32 evaluation cases it scores
  precision 1.0 and recall 0.929 (0.75 and 0.429 at the baseline), but the rules were improved while looking at
  those cases, so this is not an unbiased estimate. `tests/test_loss_report_holdout.py` adds 70 fresh phrasings
  (35 victims, 35 not), all passing; they too were written during the fix, and the last 30 were blind only until
  four forms were widened. Expect misses on new wording: a victim who writes "sent it to you" or "your account", or
  asks for an OTP, is not recognised. A missed victim is treated like any other caller: the neutral assistant,
  then the persona only if the detector says scam. In the replayed lifecycle, the 21 cases where a non-scam caller
  was engaged all had a scripted detector that was fooled or uncertain.
- A loss claim from a sender already suspected of fraud is disputed, not trusted: the persona pauses and a
  reviewer or the next final verdict decides. A real victim who first forwarded the scam text they received is
  therefore not latched as a victim at once, and a later final scam verdict could engage the persona again; a
  reviewer is the safety valve.
- The detection prefilter was not changed in this phase.

## Evidence and export

- The PDF export cannot shape Devanagari text without a suitable font and text shaper. Where they are missing it
  prints a marker ("[Devanagari text: see CSV and transcript]"); the CSV and transcript keep the exact text.
- Spoken identifiers are read from transcripts, which can mishear. Every identifier keeps its provenance
  (`observed`, `corrected`, `normalised`, `supported_by_transcript`, `unverified`) and only the sender's own words
  reach suspect fields. A reviewer can confirm or reject one identifier with
  `POST /api/v1/cases/{id}/evidence/review`; the dashboard has no button for it yet.
- A reviewer's "confirm scam" on a victim report confirms the reported fraud and keeps the person a victim. To say
  the loss claim was the sender's own trick, the API takes `loss_claim_by_sender: true`; the dashboard has no
  control for it yet. A confirmed victim case has verdict `scam`, so the dashboard total of confirmed scams also
  counts it (suspect fields, networks and intel exclude it).
- Hashes show a file has not changed since it was made. They say nothing about truth or legal admissibility.

## Dashboard

- The dashboard total of "confirmed scams" counts every case whose verdict is `scam`, which includes cases a
  detector only suspects and confirmed victim reports, not only reviewer-confirmed scams. Exports, networks and
  suspect fields use the stricter rules.
- A page or detail load can briefly overwrite a newer `case.state` revision the dashboard already showed; the next
  refresh (about 4 s) corrects it.

## Privacy and data

- Retention purge exists (`scripts/purge_cases.py`; the command line, its `purge()` function and
  `app.privacy.purge_cases()` are all dry runs by default) but does not run on a schedule.
- Recording is off by default and no audio is stored by this code, but Twilio account settings are outside the
  repository; check them.
- Secret masking is rule based. Known gaps (see also `PRIVACY.md`): a code more than 60 characters
  after its name in one message, a code glued to a word ("otp482913"), mixed digits and words ("48 twenty nine
  13"), "48 aur 29 aur 13", a code two messages after its name with other text in between, and captions of "four
  hundred eighty two". Known over-masking: a postal "PIN 110001", and an id after an evidence word when a secret
  word appears earlier in the same unpunctuated clause. The final transcript, not the caption, is the record.
- Dataset issues found and documented, not fixed: 7 texts appear in both the dev and test splits; 38
  `detection_synth_tests` rows carry a synthetic flag that does not match their source; the 28 extraction gold
  rows are copies of rows in `messages.jsonl`. See `EVALUATION.md`.

## Scale

- One process, one uvicorn worker, SQLite. Per-case locks, call registry, event bus and persona memory are in
  memory. Do not run more than one worker. The concurrency simulation went up to 25 synthetic calls; nothing
  larger was tried. See `ARCHITECTURE.md` for what a multi-worker design would need.

## Cost

- Cost estimates use list prices read on 2026-12-20 (`config/pricing.json`). They are not invoices. The OpenAI
  pricing page does not list the Decisions endpoint, so Decisions requests have no cost estimate.
- No paid evaluation was run. `python -m evals.run --live` exists with request and spend caps but must be started
  by a person with keys and a budget.
