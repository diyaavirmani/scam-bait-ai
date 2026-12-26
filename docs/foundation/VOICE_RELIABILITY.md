# Voice reliability (draft)

How the Twilio Media Streams <-> GPT-Live bridge behaves when calls start, overlap, get interrupted and end, and
what is verified offline versus what still needs a real phone call. Code: `app/voice/`. Protocol facts and their
sources: the docstring of `app/voice/live_protocol.py` (Twilio Media Streams WebSocket messages, the `<Stream>`
TwiML reference, and the GPT-Live voice-websockets, live-conversations, server-controls and prompting guides).

Bidirectional Media Streams (`<Connect><Stream>`) stays the integration. Audio is G.711 mu-law 8 kHz in both
directions and passes through unchanged (`audio/pcmu`, rate 8000).

## Facts the design rests on

| Fact | Source |
| --- | --- |
| No audio or commands before `session.started` | voice-websockets |
| Output audio deltas have no response id, no timing and no done event | voice-websockets, live-conversations |
| No speech-started, interruption or response-done event; transcripts have no turn id | live-conversations |
| No cancel or truncate event; stop audio at the media relay, discarded speech stays in the model's context | voice-server-controls |
| Prompts cannot guarantee silence; enforce it with application-controlled playback | live-prompting |
| `session.closed` carries `usage.seconds` and a reason (close_requested, expired, content, remote_hangup, connection_lost) | live-conversations |
| Twilio echoes a mark when the audio before it has played, or at once if nothing is buffered | Media Streams WebSocket messages |
| On `clear` Twilio drops buffered audio and sends every pending mark back | Media Streams WebSocket messages |
| With `<Connect><Stream>` Twilio runs the next TwiML verb only after the server closes the socket | `<Stream>` TwiML reference |

## Call lifecycle

1. `POST /voice/incoming` (signed) creates the case, a one-time token and answers `<Connect><Stream>`.
2. Twilio sends `connected` and `start` (bounded by `START_WAIT_S`); a bad or reused token closes with 1008.
3. The bridge reads Twilio at once and connects to GPT-Live in parallel. Caller audio before `session.started`
   goes into the pre-start buffer. `session.start` carries the neutral, disclosed assistant instructions.
4. `session.started`: the buffer is flushed once, in order, then the greeting (instructions plus commentary,
   as in Twilio's GPT-Live tutorial). If the session has not started within `VOICE_LIVE_START_TIMEOUT_S`
   (default 12 s from the stream start) the call fails with a status and ends instead of staying silent.
5. During the call: mode changes from the orchestrator, persona playback tracking, barge-in, captions, and
   transcript lines sent in order through one outbox worker.
6. Shutdown (below): `finish_call` runs `orchestrator.end_call` once and emits `call.status ended` with metrics;
   any transcript lines the orchestrator had no time for are then stored, flagged late.

## Conversation modes

Every call starts **neutral**. The Meena decoy text is sent only after the orchestrator commits `persona`
(`orchestrator.register_call_listener`; the bridge registers at start and unregisters in cleanup). Texts are in
`app/voice/modes.py`, each append at most 1500 characters (the API cap is 500 tokens), split at sentence ends.

| Mode | GPT-Live is told | The bridge also |
| --- | --- | --- |
| neutral (start) | Automated AI assistant, says so in the greeting and when asked, asks who is calling and why, short Indian English, mirrors Hindi and Hinglish, never asks for or repeats OTP, PIN, password or CVV, never pays, installs or opens links | |
| persona | Meena, a polite retired schoolteacher, not a caricature; short phone sentences; fillers only now and then; mirrors the caller's language; asks for one identifier at a time and moves on; if sincerely asked, does not claim to be human | |
| assistance | Drop any character; give the reviewed guidance from `app/guidance.py` (1930, cybercrime.gov.in, call the bank) in the caller's language | |
| automated_observation | Stay silent while the recording plays | Clears queued playback, withholds all output audio while in this mode |
| clarification | One short clarifying question as the assistant | |
| wrap_up | One short polite goodbye | |
| closed | Drop any character, one short polite goodbye | Clears playback, stops sending transcript lines and captions, ends the stream after the goodbye has played or `VOICE_CLOSED_GRACE_S` (default 8 s) |

A newer mode supersedes one whose instructions have not been sent yet. After `closed` further modes are ignored.

## Pre-start audio (DEFECT 6)

`PreStartBuffer` keeps the base64 frames Twilio sent, bounded by bytes and duration (3 s of mu-law, 24000 bytes)
and by frame count (400). On overflow the oldest frames go and their duration is counted. The flush runs once in
the `session.started` handler; frames that arrive during the flush join the same buffer and the "ready" flag
flips only when it is empty, with no await in between, so order is kept and nothing is sent twice. A stop, a
connect failure or the start timeout before readiness discards the buffer. A stop during the flush ends the flush:
the frames not yet sent are counted as dropped, the greeting is not sent, and nothing reaches GPT-Live after
`session.close` (once shutdown has begun the bridge sends GPT-Live nothing but `session.close`).

## Playback, barge-in and delivery (DEFECT 5, DEFECT 8)

- Each output audio delta is sent as `media` followed by a numbered `mark` (`m1`, `m2`, ...), registered before
  it is sent.
- Responses are numbered by the bridge: a new one starts after `VOICE_RESPONSE_GAP_S` (default 0.8 s) without
  output audio, after a clear, or when the caller spoke after the previous response finished playing.
- States: generated, queued, played (every mark echoed and no audio for the gap), interrupted (a barge-in clear
  cut it), cleared (a clear for a mode change), unknown (the call ended with marks pending).
- Marks echoed after a clear are never counted as played.
- Barge-in: while a response still has marks pending, caller transcript text received since it started is
  checked, complete words only. A delta can end inside a word ("Ac" before "cha"), so the trailing word waits for
  whitespace or punctuation in a later delta; if no caller delta follows within `VOICE_WORD_HOLD_S` (default
  0.3 s), the trailing word counts as complete and is judged then. Acknowledgements never interrupt: "haan", "ji",
  "haan ji", "hmm", "ok", "okay", "yes", "right", "accha" (achha, acha), "theek" (thik), "sahi", "bilkul" and their
  Devanagari forms (हाँ, जी, अच्छा, ठीक, सही, बिल्कुल), with "hai"/"है" and "sir"/"madam" allowed next to one of
  them ("theek hai", "ठीक है", "ok sir") but not alone. Noise (punctuation, `[noise]`) never interrupts. One
  clear per playing response; a sentence while the persona speaks clears at its first complete word that is not
  an acknowledgement.
- Caller text from just before a response started is context for that response, never judged itself: the
  caller's latest run of deltas, each at most `VOICE_WORD_HOLD_S` after the previous one. It completes a word cut
  at the start ("Ac" before the first persona audio, "cha" after it, is "Accha") and gives a companion word its
  acknowledgement ("theek" before, "hai" after). A word that ends after the start is judged whole, so "Wa" | "it"
  still clears, once. Context older than the word hold is dropped ("Ac", 0.3 s of nothing, "cha" is judged as
  "cha"), as it would be inside a response.
- Optional local VAD (`VOICE_LOCAL_VAD=1`, default off): mean absolute amplitude of each 20 ms frame through a
  256-entry mu-law table; speech must last `VOICE_VAD_MIN_SPEECH_MS` (400) with gaps of at most
  `VOICE_VAD_HANGOVER_MS` (200) above `VOICE_VAD_THRESHOLD` (900).
- A persona transcript line is linked to the responses whose audio arrived while it was open (or within the gap
  of its deltas). The outbox waits, bounded by the remaining queued audio plus a grace, for those responses to
  settle, then passes `delivery` to `orchestrator.handle_call_transcript`: `played` only when every linked
  response was fully played, `interrupted` when a clear cut one, `unknown` otherwise (including no linked audio,
  audio withheld in automated_observation, audio that arrived after the Twilio socket had gone, or a timeout).
  Lines reach the orchestrator in the order they closed, so a caller line can wait behind a persona line whose
  playback is still settling (seconds, bounded).
- `persona.playback` events: `{call_sid, response_seq, state, marks_sent, marks_acked, interrupted_after_ms,
  audio_ms, played_audio_ms}` on queued and on the final state. `interrupted_after_ms` is wall time from the first
  chunk sent to the clear; `played_audio_ms` is the audio before acknowledged marks (a lower bound).

Limits:
- Playback is known per audio chunk (per mark), never per word.
- GPT-Live gives no id on output audio, so after a clear the bridge cannot tell a stale tail of the interrupted
  speech from new speech. Post-clear audio is forwarded as a new response; while the caller keeps talking (not a
  backchannel) it is cleared again.
- The energy VAD cannot tell the caller from line echo or loud background noise.

## Shutdown (DEFECT 7)

In the order `CallBridge.cleanup` runs it:

1. stop, socket close or a failed Twilio send -> stop accepting media; after a Twilio send that failed on the
   socket, the reader first reads what Twilio already sent (at most `TWILIO_DRAIN_S`, 0.2 s) and the call fails
   unless a stop was among it (see below); then `call.status disconnecting`;
2. stop the Twilio reader, the start watchdog and the closed-mode grace task; cancel the utterance and word-hold
   timers and the playback settle timer; discard the pre-start buffer if the flush has not finished;
3. `session.close` (unless GPT-Live never started, already closed, or stalled), then keep reading until
   `session.closed` or `CLOSE_WAIT_S` (2 s), so late transcript deltas are kept;
4. stop the GPT-Live reader and close the GPT-Live socket (bounded by `VOICE_SEND_TIMEOUT_S`, then aborted);
5. flush every open utterance (caller and persona) into the outbox;
6. settle playback: pending marks become unknown;
7. drain the outbox, waiting at most `SIDE_TASK_WAIT_S` (5 s). On timeout the line already inside
   `orchestrator.handle_call_transcript` is never cancelled (it keeps running and `end_call` waits up to its own
   10 s for it), and the lines still queued are set aside;
8. wait at most `SIDE_TASK_WAIT_S` for other bridge tasks (events, timers), then cancel them;
9. unregister the mode listener, record usage;
10. close the Twilio socket (bounded by `VOICE_SEND_TIMEOUT_S`);
11. `finish_call` (idempotent): `end_call` seals the call, then `call.status ended` with metrics;
12. the set-aside lines go to `handle_call_transcript` after the seal, so the orchestrator stores each one masked
    and flagged late (`message.received` with `late: true`) and judges none of them (no detection, extraction or
    batch); a report that already exists gets a new version. The bridge waits at most `SIDE_TASK_WAIT_S` and never
    cancels this work;
13. the call leaves `bridge.ACTIVE`.

## Malformed frames and stalled sockets

- A Twilio frame that is not a JSON object, a `mark` without a `{"name": "..."}` object, or a `media` without a
  `media` object holding a non-empty base64 payload is ignored and counted (`twilio_malformed`); it never ends the
  call and never reaches GPT-Live or the pre-start buffer. The payload check is a strict base64 decode (alphabet,
  padding, nothing after the padding; about 1 microsecond per 20 ms frame). Before `start`, such frames are
  skipped.
- Every send to GPT-Live or Twilio, waiting for the socket lock included, is bounded by `VOICE_SEND_TIMEOUT_S`
  (default 5 s, long enough that a short network pause does not end a call; not yet checked on a real line).
  Without the bound, a GPT-Live peer that stopped reading blocks `send` until the WebSocket ping
  timeout (20 to 40 s), and with it the Twilio reader, so stop and mark messages wait. A GPT-Live send that times
  out marks the live side failed: the socket is aborted, nothing more is sent, and the call ends with
  `transport failed` unless shutdown had already begun. Both directions count in `send_timeouts`.
- A Twilio send that times out or fails on the socket means no persona audio can reach the caller, so the call
  ends at once instead of running on silent while GPT-Live keeps talking (and billing): nothing more is sent to
  Twilio, playback tracking stops (responses with marks pending become `unknown`; output audio that arrives later
  is counted in `audio_unsent_ms` and makes any persona line over it `unknown`, never `played` or `interrupted`),
  and shutdown closes the GPT-Live session. A timeout ends the call with `call.status error` (`Twilio send timed
  out after 5 s`, transport failed), end reason `twilio_send_timeout`. A socket error (`twilio_send_errors`) can
  race a hang-up, because Twilio sends `stop` and then closes the socket, and a persona send can fail before the
  reader has read the stop; so cleanup lets the reader read what Twilio already sent first. With a stop among it
  the call simply ended (`twilio_stop`); without one the call fails (`Twilio socket failed on send: ...`, end
  reason `twilio_send_error`). A send that fails once shutdown has begun or after Twilio's stop is counted but is
  no failure. A socket close that only the reader notices, with no stop, still ends the call as `ended`
  (`twilio_disconnect`), as before.

## Captions (DEFECT 12)

`transcript.partial` never carries a raw delta. Per speaker, the cumulative utterance is redacted with
`redact_secrets`, the trailing word is held back, every word with a digit is shown as `[number]`, and from the
first word naming a secret (OTP, PIN, CVV, password, in English, Hinglish or Hindi) the rest of the utterance
shows `[...]`. Captions only grow (`delta` is what to append, `text` is the caption so far). The full line comes
with `transcript.final`, redacted. The orchestrator redacts again before storing. Logs carry no transcript text.

## Transport status (P0-7)

`call.status` data: `{call_sid, status, transport, from_masked, detail}` and, on the final `ended`, `metrics`.
`status` keeps the strings the dashboards read; `transport` is `app.domain.TransportStatus`.

| status | transport |
| --- | --- |
| ringing (incoming webhook or Twilio), queued, initiated | created |
| connecting (bridge start), stream-started | connecting |
| live (session.started) | live |
| disconnecting (shutdown begins), stream-stopped | disconnecting |
| ended (after end_call) | ended, or failed if the transport failed |
| completed, canceled (Twilio) | ended |
| busy, no-answer, failed (Twilio) | failed |
| error that ends the call (no API key, connect failure, start timeout, unexpected session end, a GPT-Live or Twilio send that timed out, a Twilio send that failed with no stop from Twilio, stream-error) | failed |
| error the call survives (GPT-Live error event, orchestrator failure) | null |
| in-progress (Twilio) | null |

## Metrics (P1-8)

In the final `call.status` (`data.metrics`) and one log line per call, numbers only: `session_start_ms`,
`end_reason` (`twilio_stop`, `twilio_disconnect`, `closed`, `failed`, `twilio_send_timeout`,
`twilio_send_error`, ...), `greeting_latency_ms` (stream start to first output audio), `first_response_latency_ms`
and `turn_latency_ms` (last caller transcript delta to the first audio of the next response; includes
transcription delay), `interruption_latency_ms` (first caller speech evidence to the clear), `prestart_buffered_ms`,
`prestart_flushed_ms`, `prestart_dropped_ms`, `audio_in_ms`, `audio_out_ms`, `audio_withheld_ms`,
`audio_after_close_ms`, `audio_unsent_ms` (output audio after the Twilio socket had gone), response outcome counts,
marks and clears, and transcript completeness (`closed_cleanly`, `late_deltas`, lines submitted, failed, dropped,
late (set aside at hang-up and stored late), running at end (left inside the orchestrator, not cancelled), withheld
after close, outbox peak), `twilio_malformed`, `send_timeouts` and `twilio_send_errors`.

## Usage

At shutdown, `record_usage(operation="live_session")` writes one provider row: `measurement="actual"` with
`duration_ms` from `usage.seconds` when GPT-Live reported it, otherwise `"unavailable"` with nothing filled in.
A second row, `measurement="estimated"`, has audio input and output seconds from our own byte counts. Missing
values stay NULL.

## Bounded state (DEFECT 10, voice side)

- `bridge.ACTIVE` loses a call in cleanup; all bridge tasks and timers are cancelled and both sockets closed.
- `state._calls`: ended calls leave after `VOICE_ENDED_TTL_S` (600 s) into a tombstone LRU of 1000 call SIDs
  (call SID to case id), so late status callbacks are recognised and never end a call twice. Entries never
  bridged are dropped after `VOICE_STALE_ENTRY_S` (3600 s). Tokens expire after 120 s; at most 5000 are kept.
- The outbox holds at most 500 lines; a longer utterance than 8000 characters is cut into several lines.
- Orchestrator work a finished bridge leaves running (a line inside `handle_call_transcript` at hang-up, the late
  hand-over) is referenced from `bridge._LINGERING` so it can finish, never cancelled. Work still running after
  `VOICE_LINGER_MAX_S` (default 900 s) is let go: the reference is dropped, the task is not cancelled, and
  `bridge.LINGER_STATS["dropped"]` counts it with a warning log, so hung orchestrator calls cannot grow the set
  without limit on a long-running server.

## Simulator

`scripts/sim_calls.py` runs 1, 5, 10 and 25 simultaneous synthetic calls through the real bridge and orchestrator
on a temporary SQLite store with fake GPT-Live, fake Twilio and fake detector providers, and prints a JSON summary
with machine info. It is a synthetic simulation, not telephone capacity. `tests/test_v3_voice_sim.py` runs it at
10 calls.

## Still needs a real phone call

- Barge-in feel and interruption latency on a real line (transcription delay, network), and whether the 0.3 s word
  hold suits GPT-Live's real transcript delta cadence.
- Whether GPT-Live keeps talking after a caller interruption, and how long a stale tail is.
- Local VAD thresholds against line echo and noise.
- That closing the socket after `closed` ends the call with no further TwiML (documented, not observed here).
- Greeting latency and the effect of flushing up to 3 s of early audio at once.
- That Twilio always sends `stop` before it closes the socket (a send error without one is reported as a failed
  transport), and whether a 5 s send bound suits a real Twilio socket under network loss.
- Whether a 0.3 s word hold is long enough for an acknowledgement split across the start of persona audio.
- Whether the model follows the neutral, persona and observation instructions mid-call as intended.
