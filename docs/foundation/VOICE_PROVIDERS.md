# Voice providers for Indian languages: what the docs say, and how to compare them

**Status: no live comparison has been run.** We have no accounts, no subscriptions and no keys for any provider on
this page. Nothing here is a measurement. Every fact below comes from the provider's official documentation or
official blog, fetched on 20 Dec 2026. Four pages were re-checked on 21 Dec 2026: the Sarvam realtime STT and TTS
references, the Sarvam pricing page, and the Twilio ConversationRelay voice configuration and Media Streams
messages. Pages were read through a fetch tool that summarises them, so re-check any exact value against the page
before you rely on it.

## Current voice path

Twilio Media Streams carries the caller's audio as `audio/x-mulaw` at 8000 Hz, mono, base64, and expects the same
format back with no file headers ([TW-MS]). `app/voice/bridge.py` passes this audio unchanged to OpenAI GPT-Live as
`audio/pcmu` at 8000 Hz. GPT-Live is a single speech-to-speech session. Every call starts with the neutral,
disclosed AI assistant instructions (`NEUTRAL_INSTRUCTIONS` in `app/voice/modes.py`); the Meena persona
instructions are appended only after the orchestrator commits the `persona` mode, and other modes (assistance,
observation, closed) append their own instructions the same way.

`app/speech/__init__.py` defines the interfaces a replacement would have to implement:

- `SpeechToText`, `TextToSpeech` and `RealtimeVoiceSession` (the shape the bridge already drives);
- `AudioFormat`, with `TELEPHONY` set to mu-law, 8 kHz, mono;
- a registry whose default entry is `gpt-live`.

These interfaces are not wired into the call path.

## Sarvam AI

**Speech-to-text (Saaras)**

- **Models.** `saaras:v4` is the current, recommended model; `saaras:v3` is legacy and `saaras:v2.5` is deprecated
  ([SV-SAARAS]). The model page calls it "Optimized for 8KHz telephony audio".
- **Languages.** REST supports 23 language codes plus `unknown` for automatic detection: hi, bn, kn, ml, mr, od, pa,
  ta, te, en, gu, as, ur, ne, kok, ks, sd, sa, sat, mni, brx, mai, doi, each with `-IN` ([SV-STT-REST]). The realtime
  WebSocket lists the same languages and adds `auto`, but writes Odia as `or-IN` instead of `od-IN`
  ([SV-STT-WS]).
- **Code-mixed speech.** The word "Hinglish" does not appear on the pages we read. The `codemix` mode writes
  English words in English and Indic words in native script; the docs' example is "मेरा phone number है
  9840950950". There are also `transcribe`, `translate` (Indic speech to English text), `verbatim` and `translit`
  (Roman script) modes ([SV-STT-REST]).
- **REST and batch.** REST takes up to 30 seconds of audio; batch takes up to 2 hours per file ([SV-WHICH]). REST
  input formats include WAV, MP3, AAC, OGG, OPUS, FLAC, AMR, WebM and others; raw PCM must be 16-bit little-endian at
  16 kHz ([SV-STT-REST]). The REST docs do not mention mu-law or 8 kHz input.
- **Realtime WebSocket** (`wss://api.sarvam.ai/speech-to-text-realtime/ws`). `encoding` is one of `linear16`
  (default), `linear32`, `mulaw` or `alaw`, mono only. `sample_rate` is `8000` or `16000`; any other value closes
  the connection with code 4000 ([SV-STT-WS]). Partial transcripts are returned ([SV-RT]). The docs do not show
  `mulaw` at `8000` together in one example, but they do not forbid the pairing. If it works, Twilio audio could be
  sent without resampling. This is untested.

**Text-to-speech (Bulbul)**

- **Models.** `bulbul:v4-flash` is recommended for new projects; `bulbul:v3` is the API default when no model is
  given ([SV-TTS]).
- **Languages.** 11: bn, en, gu, hi, kn, ml, mr, od, pa, ta, te, each with `-IN` ([SV-TTS]).
- **Output formats.** Codecs: `mp3`, `linear16`, `mulaw`, `alaw`, `opus`, `flac`, `aac`, `wav`. REST sample rates:
  8000, 16000, 22050 (the default), 24000, 32000, 44100 and 48000; the streaming APIs support only the four lowest
  ([SV-TTS]). The WebSocket TTS takes up to 2,500 characters per message ([SV-TTS-WS]).
- **Text limits.** 1 to 2,500 characters per REST request ([SV-TTS]).
- **Hinglish caveat.** The model guide says code-mixed text is supported, but romanized Hinglish "significantly
  reduces output quality" and Hindi words should be written in Devanagari; there is no SSML ([SV-BULBUL]). Our chat
  persona writes Hinglish in Roman script, so a cascade would need a transliteration step or a Devanagari mode for
  voice.
- **Voices.** The reference lists 37 speakers for v3 and "200+ personas" for v4-flash ([SV-TTS]). The launch blog
  says 83 voices and 224 voice-and-style combinations ([SV-BLOG-BULBUL]). The figures disagree.

**Latency claims (vendor statements, not measured by us)**

- Bulbul v4 Flash: "under 250 ms time-to-first-audio in production" ([SV-BLOG-BULBUL]).
- Saaras v4 streaming: "time to first token below 150 ms" ([SV-BLOG-SAARAS]).
- The speech-to-text product page says "<250ms Median latency" ([SV-STT-PAGE]).
- The API reference gives no latency SLA.

**Pricing (published, INR, excluding GST)** ([SV-PRICE])

- Speech-to-text costs ₹0.49 per minute pay-as-you-go (down to ₹0.38 on Business), billed per second, for REST,
  realtime and batch.
- Text-to-speech costs per 1,000 characters: ₹2.00 for Bulbul v4 Flash and ₹3.00 for Bulbul v3 (pay-as-you-go).

**Telephony guides**

- A Twilio voice-agent guide built on Pipecat: 8 kHz in and out, `saaras:v4` realtime, `bulbul:v4-flash` at
  `sample_rate=8000` ([SV-TWILIO]). It does not name mu-law explicitly.
- Guides for Exotel ([SV-EXOTEL]) and LiveKit ([SV-LIVEKIT]).
- The Voice Agents product lists bring-your-own telephony, including Twilio, Exotel, Plivo and SIP ([SV-TEL]).

## Twilio

**`<Say>` text-to-speech** ([TW-SAY])

- en-IN and hi-IN have Google Standard, WaveNet, Neural2 and Chirp3-HD voices, plus Amazon Polly:
  - en-IN: Aditi and Raveena (Standard), Kajal (Neural and Generative);
  - hi-IN: Aditi and Kajal (Neural).
- bn-IN, gu-IN, kn-IN, ml-IN and mr-IN have Google Standard, WaveNet and Chirp3-HD voices.
- ta-IN has Standard, WaveNet and Chirp3-HD voices. te-IN has Standard and Chirp3-HD voices. pa-IN has Standard and
  WaveNet voices.
- No Polly voices are listed outside en-IN and hi-IN, and no Basic man/woman voices for any `-IN` locale.

**`<Gather>` speech recognition** ([TW-GATHER])

- `speechModel` options include `phone_call`, the `experimental_*` models, the Google V2 models (including
  `googlev2_telephony` and `googlev2_chirp_3`) and Deepgram `nova-2` and `nova-3`.
- The `experimental_*` models list en-IN and hi-IN.
- For the other models, the language lists are on the providers' sites, which we did not fetch.

**ConversationRelay** (Twilio runs STT and TTS; the app exchanges text over a WebSocket)

- **Providers.** Speech-to-text comes from Google or Deepgram (Deepgram is the default). Text-to-speech comes from
  Google, Amazon or ElevenLabs (ElevenLabs is the default). Automatic language detection (`multi`) needs Deepgram
  and ElevenLabs ([TW-CR]).
- **Default settings per language** ([TW-CR-VOICE]):
  - en-IN and hi-IN: ElevenLabs TTS with Deepgram `nova-3-general`;
  - kn-IN, ml-IN, mr-IN and te-IN: Google TTS (Standard-A) with Google STT `long`;
  - ta-IN: ElevenLabs TTS with Google STT `long`;
  - bn-IN, gu-IN and pa-IN: not listed.
- **Messages.** Twilio sends `setup`, `prompt` (`voicePrompt`, `lang`, `last`), `interrupt` (with
  `utteranceUntilInterrupt`), `dtmf`, `info` and `error`. The app sends `text` tokens (`token`, `last`, `lang`,
  `interruptible`), `play`, `sendDigits`, `language`, `end` and others ([TW-CR-WS]).
- **Latency.** No figure is published. The best-practices page says that streaming tokens reduces latency
  ([TW-CR-BP]). The turn-detection defaults are `turnMinSilence` 300 ms and `speechTimeout` 2000 ms ([TW-CR-TURN]).

## Possible architectures (none built)

| | Pipeline | Persona rules | Telephony audio |
|---|---|---|---|
| A (current) | GPT-Live speech-to-speech | Voice instructions (separate from chat) | mu-law 8 kHz passed through |
| B | Sarvam STT (realtime) -> chat persona (`app/persona`) -> Sarvam TTS | Same as chat (state, guard, disclosure) | mu-law 8 kHz in and out per docs, untested |
| C | Twilio ConversationRelay (Deepgram/Google STT, ElevenLabs/Google/Amazon TTS) -> chat persona over WebSocket | Same as chat | Handled by Twilio |

B and C would reuse the chat persona, so the conversation state, the reply guard and the disclosure policy would
apply to calls too. Both add a speech-to-text step and a text-to-speech step, so each turn takes longer than a
single speech-to-speech session.

## What a fair comparison would measure

Run the same scripted calls on every arm. Use the same Twilio numbers and region and the same network, with
consenting speakers reading synthetic scam scripts. Never use real victims or real fraudsters.

- **Latency.** Time from the end of caller speech to the first agent audio byte at the bridge, p50 and p95, over at
  least 50 turns per arm and language. Also measure time to first partial transcript (STT) and time to first audio
  (TTS) separately, and barge-in stop time: caller speech to `clear` to silence.
- **Recognition.** Word and character error rate on 8 kHz telephony recordings in three conditions: Hindi
  (Devanagari reference), code-mixed Hinglish, and Indian English. Report the accuracy of digit strings, UPI IDs and
  names separately, because those are the identifiers investigators need. Report language detection on mid-call
  switches.
- **Naturalness.** Blind ratings by native-speaker human raters: a MOS-style 1 to 5 scale for naturalness and
  intelligibility per language, plus a pairwise preference between arms. Rate how numbers are read out and how
  code-switching sounds. Text-only tests cannot give this score.
- **Cost.** Price per call-minute at each provider's published rates on the test date, including STT, TTS, the
  persona model and Twilio.
- **Operations.** Data residency and retention terms, rate limits, failure behaviour (timeouts, reconnects) and how
  well each arm follows the persona rules (no secrets, no human claims) on the same scripts.

Report every arm with the date, the model versions and the configuration. If an arm could not be run, say so; do
not substitute vendor claims for measurements.

## Sources (fetched 20 Dec 2026)

- [TW-MS] https://www.twilio.com/docs/voice/media-streams/websocket-messages (re-checked 21 Dec 2026)
- [TW-SAY] https://www.twilio.com/docs/voice/twiml/say/text-speech
- [TW-GATHER] https://www.twilio.com/docs/voice/twiml/gather
- [TW-CR] https://www.twilio.com/docs/voice/twiml/connect/conversationrelay
- [TW-CR-VOICE] https://www.twilio.com/docs/voice/conversationrelay/voice-configuration (re-checked 21 Dec 2026)
- [TW-CR-WS] https://www.twilio.com/docs/voice/conversationrelay/websocket-messages
- [TW-CR-BP] https://www.twilio.com/docs/voice/conversationrelay/best-practices
- [TW-CR-TURN] https://www.twilio.com/docs/voice/conversationrelay/turn-detection
- [SV-SAARAS] https://docs.sarvam.ai/api/api-guides-tutorials/models/saaras
- [SV-STT-REST] https://docs.sarvam.ai/api-reference-docs/speech-to-text/transcribe and
  https://docs.sarvam.ai/api-reference/speech-to-text/transcribe.md
- [SV-STT-WS] https://docs.sarvam.ai/api-reference/speech-to-text/transcribe/realtime/ws.md (re-checked 21 Dec 2026)
- [SV-RT] https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming
- [SV-WHICH] https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/which-api-to-use
- [SV-TTS] https://docs.sarvam.ai/api-reference-docs/text-to-speech/convert (re-checked 21 Dec 2026)
- [SV-TTS-WS] https://docs.sarvam.ai/api-reference-docs/text-to-speech/stream
- [SV-BULBUL] https://docs.sarvam.ai/api/api-guides-tutorials/models/bulbul
- [SV-PRICE] https://docs.sarvam.ai/api/getting-started/pricing (re-checked 21 Dec 2026)
- [SV-TWILIO] https://docs.sarvam.ai/api/integration/build-voice-agent-with-twilio
- [SV-EXOTEL] https://docs.sarvam.ai/api/integration/build-voice-agent-with-exotel
- [SV-LIVEKIT] https://docs.sarvam.ai/api/integration/build-voice-agent-with-live-kit
- [SV-TEL] https://docs.sarvam.ai/voice-agents/deploy/telephony
- [SV-STT-PAGE] https://www.sarvam.ai/apis/speech-to-text
- [SV-BLOG-BULBUL] https://www.sarvam.ai/blogs/bulbul-v4-flash
- [SV-BLOG-SAARAS] https://www.sarvam.ai/blogs/introducing-saaras-v4
