# Phase 13.5 provider verification

## Status and single proposed authorisation

**No live inference.** The isolated environment check found neither provider key. There is no approved request count or expenditure. Both services remain unverified for this account. Live attempts and estimated expenditure were zero. Billed cost, live token usage and latency are unavailable.

The proposed **one run** covers 10 synthetic API investigations, 11 participant turns and an initial pair of detector probes. Request approval for **up to 13 Cerebras calls and 12 OpenAI calls, 25 total, USD 5.33 maximum reserved**, zero retries. This includes one Cerebras report on the first case. There are no real messages, calls, media or realtime voice requests. The two older standalone probes would require separate approval and are unnecessary here.

| Operation | Endpoint and contract | Standard prices per million tokens, USD | Maximum tokens used for reservation | Reserve per attempt | Calls |
| --- | --- | --- | --- | ---: | ---: |
| Cerebras [qwen-3.8-27b](https://inference-docs.cerebras.ai/models/qwen-3.8-27b.md) | POST /v1/chat/completions, strict scam_flag, reasoning none | 0.99 input, 1.49 output | 131,072 input plus 150 output | $0.14 | 12 |
| OpenAI [gpt-6-luna](https://developers.openai.com/api/docs/models/gpt-6-luna) | POST [/v1/decisions](https://developers.openai.com/api/docs/guides/decisions), six fixed questions | 0.10 input, 0.125 cache write, 0.01 cache read, free Decisions output | 1,050,000 input, output restricted to the six answers | $0.30 | 12 |
| Cerebras [gpt-oss-120b](https://inference-docs.cerebras.ai/models/openai-oss.md) | POST /v1/chat/completions, strict case_report, reasoning low | 0.35 input, 0.75 output | 131,072 input plus 1,500 output | $0.05 | 1 |

The ceiling covers full context even though each JSON body is limited to 65,536 bytes. The OpenAI calculation counts every input token as a cache write with the 2× long-context multiplier and 10% regional premium, yielding $0.28875 before rounding up. The Cerebras bounds are $0.129985 and $0.047001 rounded up. See [chat completions](https://inference-docs.cerebras.ai/api-reference/chat-completions.md) and [structured outputs](https://inference-docs.cerebras.ai/capabilities/structured-outputs.md). These are public documentation checks. Account availability, negotiated rates, taxes and actual schema acceptance require separate verification. Recheck prices and account limits immediately before approval. Stop if the estimate cannot be supported.

## Procedure

Run `python -m evals.run --suite verification` for the local plan. For the approved execution only, use an isolated local process outside CI and demo mode. Inject `OPENAI_API_KEY` and `CEREBRAS_API_KEY` securely and omit all channel credentials. Keep standard processing tiers and configured model IDs. The following command requires explicit approval.

```sh
python -m evals.run --suite verification --live --max-requests 25 --max-usd 5.33 --out out/verification
```

The first pair tests each provider independently on a synthetic prize demand. The combined path uses ordinary detector selection with a temporary SQLite store, redaction, existing policy, committed case detail and one report. Inputs include a prize demand, a library notice, remote-access help, family payment, legitimacy question, quoted instruction, Hindi loss, Hinglish verification, ambiguity and a payment correction. Expected intents enter the output only after each case. This small fixed sample tests integration and cannot estimate population quality.

The runner reserves all slots before constructing a transport. One locked HTTP meter counts every attempt, including timeouts and failures, against the shared per-operation limits. It rejects changed endpoints, out-of-scope models, schemas, body options, output limits and over-budget calls. Both SDK and transport retries are disabled. There are no redirects. Persona, moderation and OpenAI Responses fallback cannot make network calls. A provider failure, incomplete Decisions shape, invalid report provenance, guard failure or over-limit reported usage ends the matrix. A concurrent probe already in flight may finish. A local fallback report does not count as success.

Inspect `report.live.json` for attempted requests, HTTP status, valid shapes, usage and estimated costs when counts are available, median and p95 HTTP latency, independent scores, per-turn routing and committed action, financial roles and report consistency. Unreported usage stays unknown. Generated narratives, credentials, message bodies and raw responses are excluded. Exit codes are 0 for completed verification, 1 for incomplete results and 2 for refusal. Completion measures integration, not classification success.

Live detection now uses only five synthetic demo pairs, with ten calls capped at $2.20. The standalone one-pair smoke check requires $0.44. These replace earlier assumed per-call limits. Offline suites and frozen inputs are unchanged.

## Offline verification

The mocked SDK transport exercised all 11 turns and a current report with matching analytics. One recorded run dispatched four synthetic flags, three Decisions requests and one report, including the probe pair. Local assistance skipped assessment on the family payment. The payment correction changed a reported payment into a negated payment. A separate mocked report outage produced a current deterministic report and stopped the run as incomplete. Malformed responses, timeouts, 403, 429, 503, duplicate concurrent requests, invalid bounds, incompatible environments and model drift have offline tests. No live service behavior follows from these fixtures.
