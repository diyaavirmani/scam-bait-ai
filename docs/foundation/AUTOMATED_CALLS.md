# Automated calls, campaign groups and monthly statistics

Three local, explainable pieces:

| Piece | Code | Entry points |
|---|---|---|
| Interaction classifier | `app/detection/automation.py` | `assess(observations, previous) -> InteractionAssessment` |
| Campaign groups | `app/campaigns.py` | `match_case(store, case_id)`, `list_campaigns(store, start, end)`, `campaign_detail(store, campaign_id)` |
| Statistics | `app/stats.py` | `monthly(store, "YYYY-MM")`, `date_range(store, "YYYY-MM-DD", "YYYY-MM-DD")` |
| API | `app/web/insights.py` | `/api/v1/insights/monthly`, `/api/v1/insights/range`, `/api/v1/campaigns`, `/api/v1/campaigns/{id}` |

None of them calls a model, a paid API or the network. None of them decides fraud.

## 1. Interaction classifier

### What it does

The orchestrator calls `assess()` on each caller line with the session's observations (`app.domain.TurnObservation`: the text, the role, and when the voice bridge has them, `start_ms`, `end_ms`, `overlapped_persona`, `response_gap_ms`) and the previous assessment. It returns:

- `interaction_type`: `human`, `automated`, `mixed` (an automated part and a live part in one session) or `unknown`.
- `initial_interaction_type` (first confident label) and `current_interaction_type` (what the latest segment looks like).
- `automation_kind`: `prerecorded`, `ivr`, `marketing`, `transactional`, `none` (human) or `unknown`.
- `commercial_intent`: `promotional`, `transactional`, `service`, `other` (automated, no commercial vocabulary), `none` (human, no commercial vocabulary) or `unknown`.
- `transition_detected`, `confidence`, `classification_version` and the `signals` behind the label.

It is deterministic and cheap: each line is capped at `MAX_TEXT_CHARS` (4000), only the newest 120 observations and 24000 characters of caller text are read, and every rule is a set lookup, a padded substring check or a token-window scan. A 4000-character line takes about 2 ms; 1000 lines of 4000 characters take about 12 ms because of the caps.

### What it does not do

- It never says anything about fraud. Automated is not evidence of fraud and human is not evidence of legitimacy. The output has no fraud field, and fraud vocabulary (OTP, KYC, arrest) is not part of any automation signal.
- It does not detect AI-generated or synthetic speech. A cloned voice reading a script live is classified by what it says and how it turns, like anyone else.
- No voice biometrics, no speaker identity, no audio analysis. It reads transcript text and, when present, transcript timings.
- It does not use Twilio Answering Machine Detection (section 2).

### Signals

Each fired signal is a `Signal(name, value, weight, note)`. A positive weight points to automated, a negative weight to a live person. `value` lists what matched (at most 6 items), so a reviewer can see why.

| Signal | Side | Weight | Fires on |
|---|---|---|---|
| `ivr_instructions` | automated | 0.25 (one), 0.4 (two or more) | a selection verb next to an option number ("press 1", "dial 9", "1 dabayein", "ek dabaiye", "0 दबाएं"), or menu phrasing ("main menu", "repeat this menu", "मुख्य मेनू") |
| `scripted_announcement` | automated | 0.3 (one), 0.4 (two or more) | "this is an automated call", "yeh ek swachalit call hai", "यह एक स्वचालित कॉल है", "do not reply", "jawab na dein", "thank you for calling", "dear customer", "प्रिय ग्राहक", "welcome to", "to unsubscribe" and similar. A phrase inside a longer matched phrase counts once |
| `long_uninterrupted_speech` | automated | 0.2 (12 s or more), 0.3 (20 s or more) | the longest caller utterance, from `end_ms - start_ms` |
| `long_line_text` | automated | 0.15 (25 words), 0.2 (40 words) | text stand-in for the above, used only when no line has timings |
| `repeated_phrases` | automated | 0.15 (one), 0.3 (four or more) | distinct 5-word phrases (at least 3 different words) said more than once: a looped recording |
| `talks_over_persona` | automated | 0.1 (one line), 0.2 (two or more) | `overlapped_persona` true on at least half of the lines that report it |
| `no_live_markers` | automated | 0.1 | 20 or more caller words and no live marker or short question |
| `live_conversation_markers` | live | 0.15, 0.25, 0.35, 0.4 (1, 2, 3 to 4, 5 or more distinct markers) | "hello", "can you hear me", "who is this", "my name is", "I am calling", "haan ji", "sun rahe ho", "awaaz aa rahi", "theek hai", "सुन रहे", "आपका नाम" and similar |
| `answers_persona` | live | 0.2 (one), 0.3 (two or more) | a caller line of at most 25 words right after a persona line that reuses a content word of it, or answers its question with yes, no, haan, nahi, ji |
| `responsive_timing` | live | 0.1 (one), 0.2 (two or more) | `response_gap_ms` between 150 and 4000 and not overlapping |
| `short_turns` | live | 0.15 | three or more caller lines with a median of 12 words or fewer |
| `short_questions` | live | 0.1 (one), 0.15 (two or more) | caller lines of 12 words or fewer that ask something |
| `commercial_vocabulary` | none (0) | 0 | promotional (loan, credit card, offer, BHK, लोन), transactional (delivery, debited, appointment, खाते से), service (complaint, maintenance) words. Sets `commercial_intent` only |

Informational signals: `insufficient_evidence`, `segment_transition` (where the session changed), `previous_label_kept`, `history`.

English, Hindi in Devanagari and romanised Hinglish are matched with the same rules. Text is NFC-normalised and tokenised with a pattern that keeps Devanagari vowel signs inside words (Python's `\w` alone splits "दबाएं" into pieces).

### Decision rule and the unknown policy

The automated score is the sum of the positive weights, the live score the sum of the negative ones (each capped at 1). A side wins only when its score is at least `DECIDE = 0.5` and leads the other side by `MARGIN = 0.2`. No single signal weighs 0.5 or more, so a label always needs at least two signals on one side (a test checks this on every fixture). Everything else is `unknown`:

- fewer than 4 caller words in total: `unknown`, confidence 0.1, signal `insufficient_evidence`;
- evidence on neither side, or both sides close: `unknown`, confidence 0.25.

For a label, confidence is `0.45 + 0.5 * (winning score - other score)`, at most 0.95.

`automation_kind` for an automated segment: `marketing` when the intent is promotional; `ivr` for a menu with two or more options; `transactional` when the intent is transactional or service; `ivr` for a single option; otherwise `prerecorded`. On a tie, the intent order is transactional, service, promotional, so a tie is never called marketing.

### Incremental reassessment and mixed sessions

- The classifier labels each caller line on its own (automated, live or neither) only to find where a session changes: the first live line after the last automated line (or the reverse). The change counts only when the part before and the part after are each confident by the full rule above.
- With a previous assessment: a previous `automated` or `human` label followed by confident evidence of the other kind (inside the observations or in the new lines alone) gives `mixed`, with the earlier `initial_interaction_type` kept and `current_interaction_type` set to the new kind. `mixed` stays `mixed`. When the new lines are not conclusive the previous label is kept (`previous_label_kept`).
- `automation_kind` and `commercial_intent` of a mixed session come from the automated part.
- `classification_version` increases by one each time the label (type, initial, current, kind, intent, transition) changes; 0 means no label yet. Each earlier labelled version is kept in the `history` signal (oldest first, at most 20).

## 2. Why not Twilio Answering Machine Detection

Source: https://www.twilio.com/docs/voice/answering-machine-detection (read 2026-12-20).

- The page describes AMD as a way to "detect whether a human, answering machine, or fax machine has picked up your outbound calls". It works on calls "placed through the Calls API, Participants API, `<Dial><Number>`, or through `<Dial><Sip>`", enabled with the `MachineDetection` parameter of the request that places the call, and the result arrives in "the webhook issued to the URL you provide in the outbound call request".
- It classifies the called party: `Enable` returns `AnsweredBy` "as soon as it identifies the called party", with values `human`, `machine_start`, `fax`, `unknown` (and `machine_end_beep`, `machine_end_silence`, `machine_end_other` with `DetectMessageEnd`). It measures the greeting's speech and silence "to determine the answering party".
- The page never describes inbound calls. The word "inbound" appears only in a sample JSON response.

This system receives inbound calls (`/voice/incoming`) and is itself the answering party. The party to classify is the caller, the robocall, which AMD does not look at. AMD reports one `AnsweredBy` result per call, within `MachineDetectionTimeout` (3 to 59 seconds), so it cannot follow an automated opening that later hands over to a person, and its labels (answering machine, fax) do not cover IVR menus, marketing or transactional announcements. The page also warns that "it's possible that AMD will not always return the right answer". Hence a local transcript classifier.

## 3. Campaign groups

A campaign group gathers cases whose inbound text is nearly the same once per-recipient details are removed: the same robocall or broadcast received many times. **It is a lead for review, not proof** that the cases come from one sender. It never creates network links (`app/networks.py` is untouched and only links confirmed scam cases on exact identifiers), never sets or reads a fraud label to decide anything, and never changes the case.

How `match_case(store, case_id)` works (the orchestrator calls it when a call closes):

1. Text: the case's inbound messages (`messages.role = 'scammer'`, the caller or sender side), at most 4000 characters. Lower-cased; URLs, e-mail and UPI handles, amounts ("Rs 5,000", "10 lakh"), phone numbers and other digit runs become `<url>`, `<email>`, `<upi>`, `<amount>`, `<phone>`, `<num>`, `<id>`. Fewer than 8 tokens: no group.
2. Features: word 1-grams and 2-grams and character 4-grams, TF-IDF weighted (`1 + log tf`, smoothed IDF over the documents compared in this call), L2-normalised.
3. Score against each group: `0.5 * word cosine + 0.5 * character cosine` with the group centroid (the mean of its 3 newest member vectors), over the 100 most recently updated groups. The CPU part runs in a worker thread.
4. The case joins the best group when the score is at least `JOIN_THRESHOLD = 0.5`. Otherwise it starts a one-member group only when it looks automated or commercial (`interaction_type` automated or mixed, `automation_kind` prerecorded, ivr, marketing or transactional, `commercial_intent` promotional or transactional) or has a one-way broadcast shape (at most 3 inbound messages and at least 25 words). A case classified human never starts a group; it can join an existing one when its text matches.
5. The membership row stores the similarity and its reasons: the score, the threshold, the word and character cosines, the shared phrases, why the case was eligible, and the lead-only note. A `campaign.matched` event is emitted when a runtime is set. A case already in a group gets its stored membership back (idempotent).

Threshold, measured with `scripts/campaign_similarity_table.py` on the calibration texts committed in the test fixtures (`tests/test_v3_campaigns.py`, `tests/test_v3_automation.py`; two rows use texts derived from them). Each case is scored against a one-member group, as `match_case` scores it. Offline, no model calls:

| Pair | Score |
|---|---|
| Same loan announcement, different amounts, phone numbers, URLs | 1.00 |
| Same delivery template, different tracking numbers | 0.95 |
| Loan announcement as ASR text (no punctuation, "press one") | 0.71 |
| Loan announcement reworded (no URL or number, "lowest interest rate") | 0.66 |
| Loan announcement followed by an agent's live talk | 0.64 |
| Loan announcement cut off half way | 0.61 |
| English and Hinglish loan announcements | 0.15 |
| Delivery notification and loan announcement | 0.04 |
| Highest of the 95 pairs of different announcements among the 16 calibration texts (CREDIT_CARD and IVR_MENU) | 0.17 |

0.5 keeps ASR, reworded, extended and cut-off copies of one announcement together (0.61 to 0.71) and is about three times the highest score between different announcements (0.17). An English and a Hinglish version of one announcement do not group (0.15). An earlier version of this table also listed a different script from the same lender (0.25) and other texts that were never committed; those numbers could not be reproduced and were replaced by the script's output.

## 4. Statistics

`app/stats.py` counts the cases this deployment stored, by default on the `call` channel (`channel=telegram|api|all` to change it). Every response carries:

- `scope`: counts cover only the conversations this deployment processed. They are not all calls to a phone number and not population statistics. Interaction type and commercial intent come from the local classifier and fraud figures from this system's own assessments; neither is ground truth.
- `synthetic`: synthetic cases (`cases.synthetic = 1`) are left out of the totals unless `include_synthetic=true`, and their number is always given.
- `timezone`: Asia/Kolkata. `cases.created_at` is stored in UTC; a period is the UTC interval between local midnights, and rows are compared as parsed datetimes, not strings. 2026-11-30T18:29:59Z is 30 November 23:59:59 in India; 2026-11-30T18:30:00Z is 1 December 00:00. If the host has no time zone database, a fixed +05:30 offset is used (India has had no daylight saving time since 1945).

Totals: observed, human, automated, mixed, unknown_interaction, promotional, transactional, suspected_fraud (suspected or confirmed), legitimate, needs_review, plus full breakdowns by interaction type, automation kind, commercial intent and fraud assessment, and the top 5 campaign groups among the counted cases. The monthly view adds the previous month's totals and `month_over_month` (current, previous, change, `change_pct`; `change_pct` is null when the previous month had none).

## 5. API

| Route | Input | Errors |
|---|---|---|
| `GET /api/v1/insights/monthly` | `month=YYYY-MM` (default: current month in India time), `channel`, `include_synthetic` | 400 on a bad month or channel |
| `GET /api/v1/insights/range` | `start`, `end` as inclusive local dates `YYYY-MM-DD`, at most 366 days | 400 when missing, invalid, reversed or too long |
| `GET /api/v1/campaigns` | optional `start` and `end` (both or neither), `limit` (1 to 500) | 400 on bad dates |
| `GET /api/v1/campaigns/{id}` | `cg_` and 12 hex characters | 404 when unknown |

With `DASHBOARD_TOKEN` set these routes need the token like the other `/api/v1` case routes: `app/web/access.py` closes every path outside its open prefixes (`/health`, `/telegram/`, `/voice/`, `/api/v1/honeypot`). `tests/test_v3_stats.py::test_insight_routes_need_the_dashboard_token` checks all four.

## 6. Limitations

- Text only, unless the voice bridge passes timings. Without timings, "long speech" falls back to words per line and responsiveness depends on persona lines being in the observations.
- Tuned and tested on hand-written English, Hindi and Hinglish fixtures, not validated on real call audio or real ASR output. ASR errors in Devanagari or romanised Hindi will miss vocabulary; other Indian languages are not covered.
- Vocabulary lists are finite. A recording with none of the phrases and no timings stays `unknown`, which is the intended failure mode. A live caller reading a script with menu instructions can look automated for a line or two.
- Campaign similarity is lexical. Two different senders using the same template group together; one sender rewording heavily does not. Groups are leads for a person to review.
- Statistics cover only what this deployment processed and labelled; a mislabelled case is counted under its stored label.
