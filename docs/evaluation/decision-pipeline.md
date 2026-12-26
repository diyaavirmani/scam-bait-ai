# Decision pipeline

## Processing order

```text
Incoming text or final call segment
  -> mask secrets, persist speaker and message ID
  -> stop or closure check, help and loss context, local interaction observation
  -> reviewer constraints and assistance protection
  -> detector evidence when still needed
     text     Cerebras flag + conditional OpenAI Decisions
     voice    provisional Decisions + Cerebras batch
  -> one session resolver, revision-checked SQLite commit, then events
  -> vetted guidance | silent observation | clarification | guarded response
  -> completion policy, report scheduling, revision-bound exports
```

The text detector keeps the first sender turn, recent six turns and latest sender, with bounded text per role. The full case remains available to reviewers. Imported lines keep their provenance. Assistant messages provide context only. Contact direction, quoted instructions, uncertainty, family references and later clarification matter. An apparent loss following suspicion can still require human review. A model assessment cannot replace a terminal reviewer decision. The current speaker and the overall interaction have separate persisted fields so a handoff can leave an overall mixed classification.

## Resolving evidence

- A low-risk primary result at or below 0.20 can skip Decisions. Potential financial harm, requests, help and reported speech can start the second opinion in parallel. Otherwise unavailable, elevated or uncertain primary results trigger it after the first call. The cue list affects routing only.
- Retain the existing 0.20/0.80 primary band and 0.50 secondary threshold as operating parameters. There is no calibration claim. Strong assistance evidence takes precedence. Missing scores, insufficient context, conflicting votes and protective notices have distinct reasons. If all available estimates lie within 0.35 to 0.65, the system defers. A provider outage alone never establishes legitimacy. Decisions scores and human verification are separate.
- A fast opinion can start speculative work. Only an eligible committed decision may release the reply. Sequence numbers, message IDs, review, stop and victim state suppress superseded results. A final batch can still correct the same provisional assessment. A late transcript can supply evidence without reopening engagement.
- The existing interaction classifier combines menu structure, broadcast disclosures, impersonal status updates, repeated lines, personal references and contextual responses. It scores adjacent segments for handoffs. Text and voice use the same observation path. A generic greeting can remain unknown.
- Roleplay is restricted to `synthetic_demo`. Other modes use an automated assistant prompt and neutral replacements. The historical internal `bait` mode remains for compatibility and counts conservatively in evaluation. A voice stop clears and withholds playback while transport ends separately. A final text reply enters wrap-up before generation. Automated observations stay silent.
- Explicit, unambiguous amount corrections preserve the old evidence and its source. Superseded sums leave current memory and verified claims. Recognisable unsupported currency expressions in generated prose fail the report attempt. Only current grounded identifiers enter the validated list. Free prose still warrants review.

## Provider boundaries

Checked the documented interfaces and installed OpenAI SDK 3.42.0. Account entitlements, quotas and live behaviour remain unverified.

- [OpenAI Decisions](https://developers.openai.com/api/docs/guides/decisions) uses `POST /v1/decisions` with `DECISIONS_MODEL` (default `gpt-6-luna`). One text request contains six typed questions about sender risk, category, help, missing context, credential requests and risk level. Reject invalid scores, duplicate answers and unsuccessful envelopes. Preserve an independent valid help signal when the fraud question has no usable score. The deadline is 15 seconds.
- [Moderation](https://developers.openai.com/api/docs/guides/moderation) retains `omni-moderation-latest`. The five-second background check records a session flag. It does not decide fraud. [Responses](https://developers.openai.com/api/docs/models/gpt-6-luna) supplies the structured report fallback on primary outage or timeout. [Live voice](https://developers.openai.com/api/docs/models/gpt-live-1) keeps `LIVE_MODEL=gpt-live-1` and the existing bridge. Mock sockets exercise protocol behaviour. No live call was placed.
- [Cerebras models](https://inference-docs.cerebras.ai/models/overview) use `FLAG_MODEL=qwen-3.8-27b` for flags and call batches and `PERSONA_MODEL=gpt-oss-120b` for conversation and reports. The app uses non-streaming [strict JSON](https://inference-docs.cerebras.ai/capabilities/structured-outputs), completion budgets and local validation. Invalid, truncated or refused results cannot become a successful classification. The shared deadline includes queueing and backoff, 12 seconds interactive and 30 seconds background. Transient outages allow two retries and temporary throttles at most six attempts within the remaining budget. Respect [provider limits](https://inference-docs.cerebras.ai/support/rate-limits), including Retry-After. Quota and invalid configuration require intervention.

## Optional live smoke test

`python -m evals.provider_probe` is a dry run. Outside CI and demo mode only, after owner approval, verify model access, provider-side limits and billing controls. Set `OPENAI_API_KEY` and `CEREBRAS_API_KEY` through the process environment. With an approved positive cap, run `python -m evals.provider_probe --live --max-requests 2 --max-usd "$APPROVED_CAP"`. One synthetic message reserves one flag and one Decisions request with no retries. The budget guard uses historical estimates. It cannot guarantee a billing limit. This does not evaluate persona, reports, moderation or live audio.
