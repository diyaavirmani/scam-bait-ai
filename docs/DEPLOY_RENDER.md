# Render deployment

The [root blueprint](../render.yaml) runs the live application as a single web service. Use fictional cases and consenting participants for controlled evaluation. Keep traffic and publication off until authorized. Free instances can lose all local files and are unsuitable for durable investigations.

## Create or update the service

1. In the [Render dashboard](https://dashboard.render.com/), check the workspace and linked Git repository. Confirm `diyaavirmani/scam-bait-ai`, private repository ID `1512801572`, branch `main`. An old hostname or a similar service name cannot establish ownership. For an existing service, preserve the last working revision, settings, routes and a checked storage backup. Obtain approval before replacing operational traffic. Do not delete other services.
2. For a new service, select **New > Blueprint**, connect that private repository, select `main` and review the root `render.yaml`. Confirm a single Free Python web service named `scambait-ai`, no disk, a single instance and no automatic deployments. Check the plan and resource summary before applying. Do not apply changes requiring payment. For an authorized existing service use **Settings > Build & Deploy** with the same commands below. The repository root is the working directory.
3. Enter the nine values marked `sync: false` in the secret prompts. On an existing service set them manually under **Environment**. [Render ignores these prompts when updating an existing blueprint](https://render.com/docs/blueprint-spec#setting-environment-variables). Do not upload a local file containing blank entries over working credentials. Local dotenv changes are never synced. Clear stale offline, in-memory or legacy channel overrides. Confirm the settings in the table below.
4. Select the intended revision and deploy manually. Wait for dependency installation, the frontend build, preflight, SQLite initialization and both metadata checks. Leave channel destinations unpublished and do not register webhooks during this step.
5. Record the service's actual public HTTPS origin from Render, then run the checks below. Confirm the built assets, dashboard authentication and HTTPS origin. Check WSS upgrades only in streaming mode. Configure [channel routing](CHANNEL_SETUP.md) only after the deployment passes and the owner approves. Review the privacy notice, retention process and credentials before enabling access.

### Service settings

| Field | Value |
| --- | --- |
| Runtime | Python 3.12.14, Node 22.24.0. Render [native runtime tools](https://render.com/docs/native-runtimes) include npm. |
| Build | `python -m pip install -r requirements.txt && npm --prefix dashboard ci --include=dev && npm --prefix dashboard run build` |
| Start | `python scripts/check_environment.py && exec python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1 --proxy-headers --forwarded-allow-ips '*' --no-access-log` |
| Health check | `/health/live`. Render can [restart an unhealthy instance](https://render.com/docs/health-checks). A provider outage alone should not cause a restart. Require `/health/ready` separately before accepting traffic. |
| Application | `APP_MODE=live`, `OFFLINE_DEMO=0`, `DEMO_MODE=0`, `PYTHON_DOTENV_DISABLED=1`, `VOICE_ENABLED=1`, `VOICE_TRANSPORT=gather`. One worker holds the call state, locks, events and report queue. |
| Private settings | `OPENAI_API_KEY`, `CEREBRAS_API_KEY`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`, `TELEGRAM_BOT_TOKEN`, `DASHBOARD_TOKEN`, `API_KEY`, `TELEGRAM_WEBHOOK_SECRET` |
| Files | `DB_PATH=./data/scambait.db`, `REPORT_DIR=./data/reports`, `EXPORT_DIR=./data/exports`. FastAPI serves `app/web/dist` from the same process. |
| Consent | `CONSENT_REQUIRED=1`, `CONSENT_NOTICE_VERSION=v1`, `RECORDING_ENABLED=0`, `TRAINING_REUSE_ENABLED=0`, `RETENTION_DAYS=7`. Review the notice and schedule authorized purges. |
| Models, rate and lifecycle limits | Keep the explicit [template defaults](../.env.example) from the blueprint. See [model verification](evaluation/models142.md). |
| Optional practice | Leave `VOICE_DEMO_CALLER` unset by default. For controlled Gather exercises only, enter one consenting verified participant's E.164 number privately in Render. Remove and restart after testing. |
| Optional publication | Only after separate approval set `PUBLISH_VOICE=1` and/or `PUBLIC_TELEGRAM_USERNAME=auto`. An explicit username must match getMe. Restart to refresh links. |

Render supplies the [service origin](https://render.com/docs/environment-variables) via `RENDER_EXTERNAL_URL`. The app only uses it when `RENDER=true` and it is a valid HTTPS onrender.com origin. An explicit `PUBLIC_BASE_URL` takes priority. Use a custom domain only after verifying TLS and routing all callbacks to that exact origin. Do not use a path, a static frontend domain or a request Host header. A blank `CONSENT_NOTICE_URL` uses this origin plus `/privacy`.

Trust all forwarded addresses only behind Render's proxy with direct access to the worker restricted. Retain POST bodies, signatures, paths and query parameters. [WebSockets](https://render.com/docs/websocket) and HTTP use the same port. Allow outbound HTTPS to the model and messaging APIs. Gather uses signed HTTPS POSTs for turn-based speech. Only streaming needs inbound Twilio WSS and outbound WSS to OpenAI. When updating a streaming installation, explicitly retain `VOICE_TRANSPORT=stream` in the managing configuration if required. Drain calls before deploying a change. Never scale this SQLite deployment horizontally.

## Verify a release

* Require HTTP 200 from `/health/live`, `/health/ready`, `/health` and `/health/voice`. Confirm live mode, database connectivity, no missing configuration, dashboard authentication and both intended channels configured. Investigate failures and stale observations. Check `/health/voice` for the selected transport, `configured` and `voice_enabled`. A catalog success proves only that the selected models were listed. Gather does not check realtime model access. Channel `verified` stays false until independently established outside these checks.
* Load `/`, `/privacy`, `/contact`, `/terms` and the icon, font and preview assets. Require an authentication challenge for `/dashboard`. Confirm that the example stays illustrative and the device handoffs only appear for published destinations.
* Before a demonstration, open the service and wait for all checks manually. [Free service limits](https://render.com/docs/free) include idle spin-down after 15 minutes and loss of local files on spin-down, restart or redeploy. A cold start may exceed the [trial fetch limit](https://www.twilio.com/docs/usage/trials/try-out-voice) of five seconds. Follow the [owner call procedure](CHANNEL_SETUP.md#gather-demonstration) only after verifying trial routing and obtaining approval. Do not send artificial keep-alives.
* For an existing approved [persistent disk](https://render.com/docs/disks) mounted at `/var/data`, change the three file settings to `/var/data/scambait.db`, `/var/data/reports` and `/var/data/exports` in the service configuration and any managing blueprint. Use `/var/data/backups` for local snapshots. Verify the mount, restore and restart before using genuine records. Preserve a separate protected copy. See [storage](storage.md).
* If a check fails, stop routing traffic. Restore the prior deployment and settings, with a matching database and report backup if needed. Verify readiness before restoring callbacks. The [offline blueprint](../deploy/render.offline.yaml) is only for isolated tests without external traffic.
