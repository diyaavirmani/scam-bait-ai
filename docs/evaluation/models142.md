# Phase 14.2 provider verification

## Scope and evidence

Checked the official catalogs and API guides on 27 December 2026. The four configured IDs are documented, so this change preserves all four defaults. Authenticated model-list requests on 27 December 2026 returned all four IDs for the supplied accounts. No prompts were involved in those requests. The offline tests use the pinned OpenAI Python SDK 3.42.0 and simulated transports. They establish request construction, response handling and local policy behavior. They cannot establish inference permissions, live response quality, latency or delivery.

Run `python scripts/check_environment.py` for local checks. With authorized credentials in the private environment, `python scripts/check_environment.py --providers` adds authenticated metadata checks against the [OpenAI model list](https://developers.openai.com/api/reference/resources/models/methods/list) and [Cerebras model list](https://inference-docs.cerebras.ai/api-reference/models/list-models). Each uses bearer authentication and GET `/v1/models`. The command reports whether each configured role is listed for that account. A listing alone does not test inference.

| Role | Prior and current default | Documented operation | Account check | Live inference |
| --- | --- | --- | --- | --- |
| Persona and report | [gpt-oss-120b](https://inference-docs.cerebras.ai/models/openai-oss.md) | Cerebras Chat Completions, low reasoning, strict JSON | Listed | Valid text output |
| Flag and call batch | [qwen-3.8-27b](https://inference-docs.cerebras.ai/models/qwen-3.8-27b.md) | Cerebras Chat Completions, reasoning disabled, strict JSON | Listed | Valid text output |
| Decisions | [gpt-6-luna](https://developers.openai.com/api/docs/models/gpt-6-luna) | OpenAI Decisions and report-only Responses fallback | Listed | Decisions valid, fallback untested live |
| Voice | [gpt-live-1](https://developers.openai.com/api/docs/models/gpt-live-1) | OpenAI GPT-Live WebSocket | Listed | Pending |

**Voice migration needed before 1 June 2027.** OpenAI lists that shutdown date for GPT-Live-1 and recommends [GPT-Live-1.1](https://developers.openai.com/api/docs/models/gpt-live-1.1). Verify account access, concurrent-session quota, actual startup, duplex speech, interruptions and transcript handling before changing `LIVE_MODEL`. Never switch a failing call to a different model automatically.

## What the service checks

Live startup lists the configured provider models in parallel. Voice is required only when enabled. Each catalog read has an eight-second wall-clock deadline, no SDK retries and up to four pages to support OpenAI's cursor. The normal response takes one page. Startup allows one additional attempt after a transient timeout or outage. It stops for missing required models, invalid responses, failed access or rate limits. Check the key or project on HTTP 401 or 403, the endpoint or model on 404, quota on 429 and provider availability on 5xx. Errors exclude raw bodies and unrelated account model names.

Health endpoints use process observations. A successful startup observation means the catalog was reachable and contained the configured IDs. Check the operation, timestamp and independent Decisions state. A successful moderation or fallback operation cannot prove a healthy Decisions request. Observations expire at `HEALTH_FRESHNESS_SECONDS`. The next successful request can restore a failed operation without restarting.

## Request contracts

- **Cerebras.** The OpenAI-compatible SDK posts to [Chat Completions](https://inference-docs.cerebras.ai/api-reference/chat-completions.md) with a system message and a user message. The flag request preserves bounded role-labeled context. The neutral assistant uses a recent window, earlier summary and supported facts. JSON must match the [strict schema](https://inference-docs.cerebras.ai/capabilities/structured-outputs.md) for the requested operation. Output limits are 150 tokens for a flag, 600 for a call batch, 900 for a persona turn and 1,500 for a report. Both models have roughly 65K free-trial and 131K paid context windows. The default limit of five requests per minute per model fits published trial request rates. Account token and daily quotas still apply. A large report may exceed a quota despite the request limit.
- **OpenAI Decisions.** The [official guide](https://developers.openai.com/api/docs/guides/decisions) specifies POST `https://api.openai.com/v1/decisions` with `gpt-6-luna`. The existing client sends bounded conversation input, six named questions and a cache key. Predicate probabilities, categorical choices and ordinal risk scores are distinct. An invalid or refused fraud answer cannot supply a fraud score. Other valid protective information may still be used. The text probe requires all six answers to validate.
- **OpenAI Responses and moderation.** Only a Cerebras report outage or timeout can select POST `/v1/responses`. A 429 cannot trigger this fallback. The request uses [structured output](https://developers.openai.com/api/docs/guides/structured-outputs), an output limit of 4,096 tokens and [store=false](https://developers.openai.com/api/docs/guides/your-data). This disables saving the response for later retrieval. Other provider retention policies may apply. The application checks for a completed assistant message, valid JSON, required fields, types and allowed values before applying existing report provenance checks. The separate [moderation model](https://developers.openai.com/api/docs/models/omni-moderation-latest) uses POST `/v1/moderations`. OpenAI request deadlines are 15 seconds for Decisions, five for moderation and 30 for reporting, with zero retries.
- **Voice.** The [GPT-Live WebSocket](https://developers.openai.com/api/docs/guides/voice-websockets) uses `wss://api.openai.com/v1/live/sessions` with bearer authentication. It has a different event protocol from the [Realtime API](https://developers.openai.com/api/docs/guides/realtime). The bridge sends `session.start` with neutral instructions, Marin and mono 8 kHz PCMU. It waits for `session.started`. [Twilio Media Streams](https://www.twilio.com/docs/voice/media-streams/websocket-messages) use matching base64 G.711 mu-law, so the relay passes frames through without transcoding. The bridge exchanges `session.input_audio.append` and `session.output_audio.delta`. It groups input and output [transcript deltas](https://developers.openai.com/api/docs/guides/live-conversations) separately for the shared orchestrator. Live retains session context. Committed mode changes update the instructions. Interruption handling clears queued output locally and at Twilio, using transcript activity and optional local voice detection. This follows [server control guidance](https://developers.openai.com/api/docs/guides/voice-server-controls). A lost transport ends the session without automatic replay. Final usage requires `session.closed`. Verify live audio separately.

## Authorized text verification

The owner approved a single bounded run. The [redacted aggregate result](provider-probe142.json) contains counters and model scores only. All three requests returned HTTP 200 with a valid response under application validation. The synthetic prize demand scored 0.95 on the primary model and 0.99 on Decisions. The neutral persona reply passed the application parser. The probe directly exercises both detectors and then one reply. It cannot establish how often the full pipeline chooses a second opinion or how accurate it is in a population.

| Operation | Observed HTTP time in ms | Input tokens | Output tokens | Estimated USD |
| --- | ---: | ---: | ---: | ---: |
| Cerebras flag | 569.02 | 492 | 47 | 0.00055711 |
| OpenAI Decisions | 2763.16 | 1095 | 0 | 0.00015056 |
| Cerebras neutral reply | 421.26 | 883 | 121 | 0.00039980 |
| Total | Concurrent detector pair | 2470 | 168 | 0.00110747 |

Each time represents one observation. No retries, timeouts, refusals, external delivery, audio or additional inference. All three reserved slots were used. The USD 0.49 reservation is an upper estimate. The actual invoice is unknown. No further paid requests are authorized by this run.

## Budget and reproduction

Preview the optional three-text probe with `python -m evals.provider_probe --include-persona`. It uses the existing fictional prize demand. It sends the primary flag and independent Decisions request together. Only valid detector responses permit the neutral reply probe. No generated text is delivered. The run excludes reports, moderation, tools, channel delivery, audio, retries and redirects. The original detector-only pair is unchanged. The older `scripts/smoke_providers.py` and `scripts/smoke_decisions.py` entrypoints now stop before any network request or fixture write.

| Request | Conservative input reservation | Output limit | Standard USD per million tokens, input / output | Reserved USD |
| --- | ---: | --- | --- | ---: |
| One Qwen flag | 131,072 | 150 | 0.99 / 1.49 | 0.14 |
| One GPT OSS persona | 131,072 | 900 | 0.35 / 0.75 | 0.05 |
| One GPT-6 Luna Decisions | 1,050,000 | Six typed answers | 0.10 / free | 0.30 |

The input estimates reserve full contexts even though each request body is limited to 65,536 bytes. For Decisions, the estimate assumes every token incurs a [default cache write](https://developers.openai.com/api/docs/guides/prompt-caching), the [long-context multiplier and regional premium](https://developers.openai.com/api/docs/models/gpt-6-luna). The result is 1.05 × 0.125 × 2 × 1.10 = USD 0.28875, rounded up. Both Cerebras estimates use their model pages linked above.

**Only after new approval** for three text requests and USD 0.49, recheck prices, account limits and IDs. Use an isolated process outside CI and demo mode with only the provider credentials. Stop if the account terms exceed the assumptions.

```sh
python -m evals.provider_probe --include-persona --live --max-requests 3 --max-usd 0.49
```

The meter reserves all three slots before opening HTTP and charges a slot before dispatch, including failed requests. Check `complete`, `actual_requests`, `reserved_usd` and per-operation status, latency, validation, tokens and estimated costs. Missing usage remains unknown. These are estimates. Only provider billing can establish the charge. A successful shape check says little about broad decision quality.

**Separate voice proposal only.** One synthetic GPT-Live-1 WebSocket for up to 60 active seconds would cost USD 0.05 at the [published per-second rate](https://developers.openai.com/api/docs/pricing#live-session-duration). Allow USD 0.06 with margin, for a combined proposed reservation of USD 0.55. The text command never opens this session. Voice needs explicit authorization, a reliable duration bound and separate usage confirmation. Exclude Twilio, real callers, backend inference, automatic reconnection and additional sessions. Test the session handshake, synthetic PCMU input, transcript and audio output, then finalization. If duration or cost cannot be bounded, keep voice verification offline.
