# HTTP API

[Start the offline demo](configuration.md) · [Decision and evidence flow](architecture.md) · [Health and recovery](operations.md)

The dashboard and API share one origin. All examples use fictional data. Run them only against your isolated demo. A provider-backed service may process messages externally.

## Run one visitor investigation

Start the local server on port 8000. This example uses the installed `httpx` package. It keeps the session cookie in memory, walks through the guided account scenario and waits for the report.

```python
import time
import httpx

base = "http://127.0.0.1:8000/api/v1/playground/"
with httpx.Client(base_url=base, headers={"X-Playground": "1"}) as client:
    def post(path, **payload):
        return client.post(path, json=payload).raise_for_status().json()

    session = post("session")
    assert session["provider"] == "simulated"
    scenario = next(s for s in session["scenarios"] if s["id"] == "kyc")
    data = post("cases", mode="guided", scenario="kyc", client_id="start")
    path = "cases/" + data["case"]["id"]
    for step in range(scenario["steps"]):
        data = post(path + "/next", step=step, client_id=f"step-{step}")
    print(data["case"]["fraud_assessment"], data["evidence"])
    for _ in range(50):
        data = client.get(path).raise_for_status().json()
        if data["report_state"]["status"] in {"available", "failed"}:
            break
        time.sleep(0.1)
    print(data["report_state"]["status"])
    if data["report_state"]["status"] == "available":
        report = client.get(path + "/export.json").raise_for_status().json()
        print(report["report"]["generated_by"])
```

The offline scenario should end with a suspected assessment and a deterministic report. The first reminder alone is inconclusive. Model confidence stays null.

## Visitor routes

All paths below start with `/api/v1/playground`. The host must have a dashboard token. POST requests require JSON and `X-Playground: 1`. The server rejects cross-site browser requests and checks any supplied `Origin`. A session uses an HTTP-only, SameSite Strict cookie scoped to this prefix. HTTPS requests set Secure. The maximum POST body is 256 KiB.

| Method and path | Input or response |
|---|---|
| `POST /session` with `{}`, `GET /session` | Create or resume a session, or read its cases, scenarios, limits and expiry. |
| `POST /reset` with `{}` | Revoke the current session, remove its investigations and return a new session. |
| `POST /cases` | Send `mode: interactive` or `mode: guided` plus a scenario ID. |
| `GET /cases/{id}` | Read the masked conversation, participant, assessment, evidence, related cases, checklist, activity and report state. |
| `POST /cases/{id}/next` | Advance a guided case with the current zero-based `step`. |
| `POST /cases/{id}/messages` | Send `text` up to 4,000 characters. A manual turn switches a guided case to interactive mode. |
| `POST /preview`, `POST /import` | Preview masked messages or create a closed, independent imported case. |
| `POST /cases/{id}/review` | Supply `item_id`, `decision` and `expected_revision`. A correction also needs a supported `replacement_id` of the same kind. |
| `POST /cases/{id}/finish`, `POST /cases/{id}/report` | Close an investigation or request a report for a closed case. |
| `GET /cases/{id}/export.{kind}` | Download masked JSON, CSV or PDF for a closed case. Select an earlier JSON report with `?version=1`. |
| `GET /events` | Receive server-sent events containing only this visitor's changed case IDs. Fetch a fresh snapshot after reconnecting. |

Include a unique `client_id` on each POST except session, reset and preview. Use 1 to 64 letters, digits, underscores or hyphens. Retry the same command with the same ID and body. A different command with that ID conflicts.

A missing or expired session returns 401. A case outside the session returns 404. Refresh after a 409 before retrying a changed step, revision or report. Request errors include 403 for origin or header checks, 413 for size, 415 for content type, 422 for invalid input and 429 for limits. A 503 can indicate missing host configuration.

## Integrations and imports

`POST /api/v1/honeypot` uses `x-api-key: <API_KEY>`. A minimal request body is

```json
{"sessionId":"demo_01","message":{"sender":"scammer","text":"Pay a refundable registration fee of ₹499.","timestamp":1}}
```

The API owns session history. It ignores the optional `conversationHistory` field. The sender label is fixed by the contract. The text limit is 10,000 characters and the analysis window is 4,000 per message. Inspect `status`, `reply`, `meta.sessionStatus`, `meta.decision` and `meta.degraded`. A successful HTTP response can contain a fallback or an empty reply.

`POST /api/v1/investigations/analyse-transcript` requires operator access. It accepts the same message format as visitor preview and import.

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

The exact network endpoint is **`GET /api/networks`**. Treat all operator responses, exports and event streams as sensitive. Visitor masking is a separate response format. Operators can access visitor cases.

## Channel callbacks

* `POST /telegram/webhook` requires `X-Telegram-Bot-Api-Secret-Token`. The adapter handles private text.
* `POST /sms/incoming` and `POST /sms/status` require signed Twilio form data.
* `POST /voice/incoming`, `POST /voice/status` and `POST /voice/stream-status` verify Twilio signatures. The `/voice/stream` WebSocket also requires a single-use stream token. `GET /voice/incoming` only serves readiness text.

Synthetic mode disables those channels. See [operations](operations.md) for the health routes and what their checks establish.
