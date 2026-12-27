# HTTP API

[Start the offline demo](configuration.md) · [Decision and evidence flow](architecture.md) · [Health and recovery](operations.md)

The dashboard and API share one origin. All examples use fictional data. Run them only against your isolated demo. A provider-backed service may process messages externally.

## Public website and operator tools

`GET /`, `/contact`, `/privacy` and `/terms` are informational. The site lists only deliberately published channels. It never accepts a private chat transcript. The existing developer simulation routes require the same operator credentials as the dashboard as well as an isolated session cookie. See the [automated local checks](demo.md). No synthetic investigation API is available to anonymous visitors.

## Integrations and imports

`POST /api/v1/honeypot` uses `x-api-key: <API_KEY>`. A minimal request body is

```json
{"sessionId":"demo_01","message":{"sender":"scammer","text":"Pay a refundable registration fee of ₹499.","timestamp":1}}
```

The API owns session history. It ignores the optional `conversationHistory` field. The sender label is fixed by the contract. The text limit is 10,000 characters and the analysis window is 4,000 per message. Inspect `status`, `reply`, `meta.sessionStatus`, `meta.decision` and `meta.degraded`. A successful HTTP response can contain a fallback or an empty reply.

`POST /api/v1/investigations/analyse-transcript` requires operator access. Supply messages with sender or assistant roles. Only sender statements can support evidence.

```json
{"messages":[{"role":"sender","text":"I received a job offer."},{"role":"sender","text":"They want a registration fee. Is this genuine?"}]}
```

Use 1 to 100 messages, at least one `sender`, and at most 20,000 characters total. Each message allows 4,000 characters and an optional timezone-qualified ISO 8601 `timestamp`. The other role is `assistant`. Operator imports deduplicate by masked content. Supplied roles and times are unverified. No reply is sent.

## Operator access

Use `Authorization: Bearer <DASHBOARD_TOKEN>` or HTTP Basic with any username and the token as password. Use a separately configured token for local operator tests. The generated offline token is private to the process. `/docs` and `/openapi.json` expose the detailed schemas behind the same control.

| Route under `/api/v1` | Purpose |
|---|---|
| `GET /dashboard`, `GET /cases` | Dashboard totals and page cursor (`before`, `before_id`), or case list with `channel`, `limit` and `with_evidence`. |
| `GET /cases/{id}`, `GET /cases/{id}/state`, `GET /sessions/active` | Investigation detail, decision history and open sessions. |
| `POST /cases/{id}/review` | Set `decision` to `confirmed_scam`, `not_scam` or `needs_more_info`. Optional `reviewer` and `note` are stored. Confirming a reported incident normally preserves sender protection. |
| `POST /cases/{id}/evidence/review` | Use `kind`, `value` and a decision of `confirmed`, `rejected`, `corrected` or `cleared`. Include the item's `expected_revision`. Corrections require a supported `corrected_value`. |
| `POST /cases/{id}/finish`, `POST /cases/{id}/report/regenerate` | Close a case or request a new report. Pass the current report `revision` to reject stale requests. |
| `GET /cases/{id}/export.json`, `GET /cases/{id}/export.csv`, `GET /cases/{id}/export.pdf`, `GET /cases/{id}/evidence-package` | Current or explicitly selected historical JSON report, package files and manifest. Check `X-SHA256`, `X-Report-Status` and the package revision. |
| `GET /events/stream` | Operator event stream. Resume with `Last-Event-ID` or `?last_id=`. |
| `GET /insights/monthly`, `GET /insights/range` | India-time month or inclusive `start` and `end` dates. Defaults to calls and excludes synthetic data. |
| `GET /campaigns`, `GET /campaigns/{campaign_id}`, `GET /usage` | Content groups, group details and usage by `case_id`, `since` or `until`. |

The exact network endpoint is **`GET /api/networks`**. Treat all operator responses, exports and event streams as sensitive. Protect synthetic test records as well.

## Channel callbacks

* `POST /telegram/webhook` requires `X-Telegram-Bot-Api-Secret-Token`. The adapter handles private text.
* The legacy SMS adapter is disabled in the live Render profile and has no public action.
* `POST /voice/incoming`, `POST /voice/status` and `POST /voice/stream-status` verify Twilio signatures. The `/voice/stream` WebSocket also requires a single-use stream token. `GET /voice/incoming` only serves readiness text.

Synthetic mode disables those channels. See [operations](operations.md) for the health routes and what their checks establish.
