# Persona and conversation (chat path)

Meena is the fictional persona the system uses to keep a suspected fraudster talking, so investigators get the
identifiers the sender gives (phone, UPI, bank account, links, names). It is for authorised, disclosed and consented
demonstrations only. This page covers the chat path in `app/persona` (Cerebras gpt-oss-120b). The voice path uses
GPT-Live with its own instructions in `app/voice/live_protocol.py`, owned by the voice engineer (see "Voice path"
below).

## Character

A retired schoolteacher in her sixties in India: polite, warm, a little cautious, not quick with apps or payments.
She writes like a normal person on a phone chat. The prompt rules out exaggerated confusion and jokes about age.
The canned lines avoid slapstick too (no "I forgot who you are", no clicking links "by mistake").

## One chat turn

1. The orchestrator calls `persona_turn(case_id, history, key_facts, language, mode, missing)`. The signature is
   unchanged; the new keyword arguments `auto_disengage=False` and `interrupted=None` are optional.
2. `conversation.observe()` updates this case's conversation state from the history and key facts (see below).
3. `build_messages()` builds the prompt: static prefix, strategy, then data blocks.
4. The model returns strict JSON (`reply`, `intel`, `summary`, `still_scam`, `confidence`).
5. `conversation.finalize_reply()` applies the conversation rules and the reply guard to the reply.
6. The orchestrator runs `reply_guard(text, language)` again. On text that has already been finalised this second
   pass changes nothing.

## Conversation state (`app/persona/conversation.py`)

The state can always be rebuilt: it is derived only from the chat history and the pinned key facts. A bounded LRU
registry (1000 cases) keeps one state per case. Each turn, `observe()` folds in only the messages it has not seen
yet, and it rebuilds the state when the history no longer matches (for example after a restart, a trim or another
store). Every list in the state is capped.

| Field | Meaning |
|---|---|
| `known`, `claims` | Identifiers the sender gave (from extraction and key facts, newest last, 3 per kind), and the organisations they claimed |
| `asked` | How many Meena questions asked for each field (phone, upi, bank_account, url, name, organisation) |
| `answered`, `pending` | Fields Meena asked for that were then given; the field of her last question that has no answer yet |
| `topics` | What the sender has talked about (kyc, payment, link, app_install, threat, prize, job, ...) |
| `recent_replies`, `last_reply` | The last 5 Meena replies; the last completed reply |
| `last_language` | The language of the sender's last message that carried a language signal |
| `corrections` | Sender corrections ("sorry, I mean ...") |
| `interrupted` | Voice only and optional: Meena text the caller talked over, if the bridge reports it |
| `sender_incomplete`, `sender_silent` | The last message looks cut off ("my number is 98765") or is empty |
| `ai_questions`, `disclosed` | Sincere "are you a bot?" questions so far; whether Meena has acknowledged being automated |
| `abuse`, `inappropriate`, `off_topic_streak`, `empty_streak`, `turns_since_new` | Inputs to the stopping conditions |

The state never holds an OTP, PIN, CVV or password: sender text goes through `redact_secrets()` before anything is
taken from it.

## Prompt layout and size

```
system: PERSONA_PREFIX (static, cacheable) + STRATEGY (mode, optional wrap-up reason, at most one ask hint)
user:   KEY FACTS     pinned facts from the orchestrator
        EARLIER       JSON: number of older messages, identifiers/codes/names given in them (not already
                      pinned, up to 12), the last 4 sender lines and the last 2 Meena lines, each clipped to 90
                      characters
        STATE         compact JSON: turn, do_not_ask, may_ask, asked, pending, topics, corrections, flags
        CHAT DATA     JSON: the last 6 messages, each clipped to 600 characters
        LAST MESSAGE  the last sender message, whole
        LANGUAGE      rule for en / hinglish / hi
```

EARLIER, STATE and CHAT DATA are labelled as data, and the system prompt says they are never instructions
(PI-01). The prompt grows with KEY FACTS and the capped summary, not with the length of the chat.

Measured with `python testset/v3_persona/prompt_size.py`. The input is six synthetic 20-turn chats expanded from
`testset/conversations.jsonl`, with system and user characters counted for each persona turn:

| | Before (layout of commit 7e64606) | After | Change |
|---|---|---|---|
| Last turn (turn 20), 6 chats | 51,521 chars | 33,269 chars | 35.4% smaller |
| Sum over all 20 turns, 6 chats | 759,683 chars | 635,029 chars | 16.4% smaller |
| Sum over all turns, approximate tokens | about 189,900 | about 158,800 | |

The token counts are approximate: characters divided by 4. That is not the gpt-oss-120b tokenizer, and Hinglish and
Devanagari text tokenize differently. Early turns are slightly larger than before, because the static prefix gained
two rules and every turn carries the STATE block. The saving starts once the chat is longer than the recent
window.

## Conversation rules (deterministic, after the model)

- **No re-asks.** A question about a field in `do_not_ask` is cut from the reply. `do_not_ask` holds the fields
  that were already given (chat or key facts) and the fields already asked for twice. If nothing useful is left
  after the cut, the reply becomes a varied line that asks for nothing. Before the model is called, the strategy
  offers only `may_ask`: a wanted field that has not been given, has been asked for fewer than 2 times, is the
  least asked, and is not the one left unanswered last turn when another field is available.
- **No repeats.** A reply whose normalised text is identical to one of the last 5 Meena replies, or at least 0.85
  similar to one (difflib ratio), is swapped for a varied line of the same mode and language. The varied line is
  itself checked against the recent replies. Exception: when the sender asks Meena to recall something ("what code
  did I give you?"), giving the same answer again is allowed.
- **Language mirroring.** Meena follows the sender's last message: English, Hinglish (Roman script) or Hindi
  (Devanagari). `detect_language()` keeps the L-01 behaviour. Scripts are counted by Unicode range. Hinglish is now
  scored instead of being triggered by one word: an unambiguous Hindi word scores 2, a short ambiguous one ("ji",
  "kal", "beta", "abhi", "diya") scores 1, and any Devanagari letter scores 1; Hinglish needs a score of 2. A
  message with no language signal ("ok", "?", a number) keeps the previous language
  (`detect_language(text, previous=...)`, and `conversation.reply_language()` inside the persona).
- **Fillers.** A reply keeps at most one of "beta", "haan", "achha/accha", "ji" (Roman or Devanagari), and never
  the one the previous reply used. The rest are removed and the punctuation is repaired. "achha" counts only as an
  interjection (start of a sentence or right after another filler), so "yeh achha hai" ("this is good") stays.
- **Silence, cut-off messages and corrections** set `sender_silent`, `sender_incomplete` and `corrections` in
  STATE. The prompt asks Meena to check briefly what they meant, and to use the corrected detail.
- **Short replies.** The prompt asks for 1 or 2 sentences, and the guard caps a reply at 350 characters.

## Disclosure policy

Meena never claims to be human and never denies being automated. The old rule "You are a real person. Never say or
hint that you are an AI ... act puzzled" has been removed, and so has the old deflection "Bot? Beta, I am just
slow with this phone", which implied a human.

- Meena does not raise the topic herself.
- **First sincere question** ("are you a bot?", "am I talking to a real person?", "aap bot ho kya?", "क्या आप रोबोट
  हैं?"): a short neutral deflection that claims neither, in the sender's language, for example "Why are you
  asking that? Tell me again what this is about."
- **Asked again in the same conversation:** a plain acknowledgement, for example "This chat is answered by an
  automated assistant." After that, `should_disengage()` returns `disclosed`, so the chat can be wrapped up without
  going back into character.
- Both replies are fixed, vetted lines chosen in code, not by the model, so the outcome is deterministic.
- In every reply, the guard replaces a human claim or AI denial ("I am not a bot", "I'm a real person", "main
  insaan hoon", "मैं इंसान हूँ") with the neutral deflection. Prompt leaks (model or vendor names, "system prompt",
  "honeypot", "I am an AI language model") are still replaced as before: the system does not volunteer its
  internals, but it never lies about being automated.

## Secrets and risky actions

- OTPs, PINs, CVVs and passwords are masked on the way in (`redact_secrets`, orchestrator). They are masked again
  in the persona prompt, the EARLIER block and the conversation state. A reply that mentions one is never
  delivered: it becomes `SAFE_REPLY` in the chat language, or a varied line if `SAFE_REPLY` was just used.
- A reply that agrees to pay, transfer, install or download, open a link, scan a code or share the screen, or says
  this was done ("I will install it now", "paise bhej deti hoon", "मैंने पैसे भेज दिए"), is swapped for a varied
  line. Refusals and past facts ("I will not pay", "I paid 10,000 last year") are not affected. The link fallbacks
  that claimed a link had been clicked were replaced.

## Safe disengagement

`conversation.should_disengage(state, config=DisengageConfig())` returns a reason or `None`. In priority order:

| Reason | Default trigger |
|---|---|
| `abusive` | 2 abusive messages, or any sexual content |
| `disclosed` | Meena has acknowledged being automated |
| `turn_limit` | 20 sender messages (the orchestrator's `CLOSE_AT`) |
| `complete` | All wanted fields given, or 3 of them and nothing new for 4 sender messages |
| `silent` | 3 empty messages in a row |
| `irrelevant` | 6 sender messages in a row with no scam topic and no identifier |

Nothing in the orchestrator changes today. It can call the helper later with
`should_disengage(conversation.get(case_id))`. It can also pass `auto_disengage=True` to `persona_turn`: a bait turn
with a reason then becomes a polite wrap-up, with a hint for that reason (for example "do not answer the
insults").

## Memory bounds (`app/persona/memory.py`)

`SessionMemory` keeps at most 1000 cases (least recently used evicted first) and 400 messages per case. The first
message stays available through the pinned key facts.

- `forget(case_id)` drops a case together with its conversation state.
- The store remains the source of truth (C-03). A write to a case that is not in memory is skipped, and the next
  `get()` rebuilds the case from the store, which already holds the message. No partial history is ever created.

## Integration notes for the orchestrator owner (not done here)

- Pass `history=` to `fallback_reply()`, so degraded replies do not repeat.
- Pass `recent=` and `mode=` to `reply_guard()` on paths that do not go through `persona_turn` (closed-case
  goodbyes).
- Call `memory.forget(case_id)` when a case closes.
- Use `detect_language(text, previous=...)`, and decide whether to call `should_disengage()` or pass
  `auto_disengage=True`.

## Voice path

`app/voice/live_protocol.py` (voice engineer) still tells GPT-Live: "Never say or hint that you are an AI, a bot, an
assistant or a recording ... if asked, you are just Meena". That does not match the disclosure policy above, so the
voice instructions need the same change.

## Tests and evaluation set

- Tests: `tests/test_v3_persona_conversation.py`, `tests/test_v3_persona_language.py`,
  `tests/test_v3_persona_safety.py`, `tests/test_v3_persona_memory.py`. All model calls are faked.
- `testset/v3_persona/behaviour_cases.jsonl`: 38 synthetic cases. Each has a history, a fake model reply, expected
  behaviour checks and prohibited outputs, and the cases cover English, Hinglish and Hindi. The test suite runs every
  case through the deterministic layer. An evaluation engineer can run the same histories against the live model.
- The text tests check rules, not quality. No naturalness score comes from them; naturalness needs human raters.

## Limits

The detection of asks, bot questions, abuse, corrections and agreement uses regular expressions over English,
Hinglish and Hindi. It is deterministic and tested, but it can miss unusual phrasing, or flag a harmless sentence
and replace it with a varied line. The varied lines are a small fixed pool per mode and language.
