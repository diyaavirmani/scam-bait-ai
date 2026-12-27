# Phase 14.2 release evidence

Baseline `b4edf19`. Tested application revision `edbe854` on `main`. [Provider results](models142.md) and [deployment steps](../DEPLOY_RENDER.md) accompany this record.

## What changed

| Area | Finding and action |
| --- | --- |
| Live configuration | The former root blueprint used an in-memory offline profile and checked only that the bundled website existed. It is preserved in `deploy/render.offline.yaml`. The live blueprint rebuilds the site and runs a local preflight before starting one worker. |
| Startup and providers | Startup previously checked only Cerebras. Both live catalogs are now checked with bounded requests. Distinct model-list, Decisions, Responses and GPT-Live contracts are retained. A catalog result cannot establish speech, delivery or inference accuracy. |
| Data | New directories initialize safely, failed writes roll back and migrations commit together. Committed report events can reconstruct missing JSON on refresh when hashes match. Matching backups are required for missing packages. The [storage drill](../storage.md) used temporary cases. |
| Channels | Voice now rejects incompatible session confirmations and early output. Registration of a Telegram webhook is an explicit, guarded operation. Only verified bot usernames and explicitly published service numbers can enter the public HTML. |
| Website | The [desktop](../images/phase14/desktop.png) and [mobile](../images/phase14/landing390.png) examples use the four-turn suspected caller and AI persona transcript. The card reserves space before revealing turns and respects reduced motion. Public options are Call and Message on Telegram. |
| Evaluation | Live text checks can reserve a detector pair and one neutral response in advance. Retired unmetered scripts cannot place calls or overwrite a fixture. The original challenge sets, historical scores and independent holdout labels are unchanged. |

## Configuration and deployment

Run `python scripts/check_environment.py` locally. Exit zero means local preflight passed. Exit one indicates invalid or incomplete settings. Exit two indicates the checker failed. The checker creates missing output directories and tests a temporary file without opening an existing SQLite file. Process variables take precedence over dotenv. Use a separate clean shell for tests with `PYTHON_DOTENV_DISABLED=1`. The live Render profile intentionally requires both channels.

| Setting | Source and status at the release check |
| --- | --- |
| `APP_MODE`, `OFFLINE_DEMO`, `DEMO_MODE`, `VOICE_ENABLED` | Required live settings prepared |
| `DASHBOARD_TOKEN`, `API_KEY`, `TELEGRAM_WEBHOOK_SECRET` | Required, independently generated locally. Transfer privately to Render. |
| `OPENAI_API_KEY`, `CEREBRAS_API_KEY` | Owner-supplied locally. Listings and three text operations successful. |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`, `TELEGRAM_BOT_TOKEN` | Required from the owner before deployment |
| `PUBLIC_BASE_URL`, `CONSENT_NOTICE_URL` | Required effective HTTPS URLs. May derive from the trusted Render service origin and its privacy page. |
| `PERSONA_MODEL`, `FLAG_MODEL`, `DECISIONS_MODEL`, `LIVE_MODEL` | All defaults listed by the authenticated provider accounts |
| `CEREBRAS_RPM_OSS`, `CEREBRAS_RPM_QWEN`, `CALL_BATCH_SECONDS`, `HEALTH_FRESHNESS_SECONDS` | Application and blueprint limits prepared |
| `MAX_TURNS`, `GOODBYE_CLOSE_MINUTES`, `IDLE_CLOSE_HOURS` | Existing lifecycle settings preserved |
| `DB_PATH`, `REPORT_DIR`, `EXPORT_DIR` | Local paths prepared. Free Render files are ephemeral. |
| `RETENTION_DAYS`, `CONSENT_REQUIRED`, `CONSENT_NOTICE_VERSION`, `RECORDING_ENABLED`, `TRAINING_REUSE_ENABLED` | Seven-day purge threshold, consent enabled, recording and training disabled. Review the policy and run the purge procedure. |
| `PDF_FONT_PATH`, `PUBLIC_SITE_URL` | Optional. The single-host deployment needs no separate site origin. |
| `PUBLISH_VOICE`, `PUBLIC_TELEGRAM_USERNAME` | Optional opt-ins. Hidden until each destination is approved. |

## Test evidence

| Test | Result |
| --- | --- |
| Fresh Python 3.12.14 venv and locked dependencies | Installation and `pip check` passed |
| Final application, clean exported revision | 2,682 passed, zero failures, one platform-dependent skip. macOS lacked the Linux DejaVu font path in `tests/test_v3_evidence_integrity.py:408`. |
| Node 22.24.0, npm lockfile, TypeScript and Vite | 44 frontend tests passed. Clean Render build command produced byte-identical assets. |
| Clean one-worker process | Loopback port, offline mode. All 23 route and asset checks matched expectations, including 401 dashboard, 404 unknown, 200 liveness, readiness and health, and 503 disabled voice. |
| Website | 70 public route/width checks. Chrome, Edge, Firefox and WebKit checked at 14 widths from 320 to 1920 and 200% text reflow. Ten automated accessibility scans reported no violations. |
| Operator workflows | 6 groups and 182 layout checks passed. Filter restoration, keyboard review, source navigation, corrections, related links, report history, PDF, reconnect and assistance all exercised. |
| Mobile lab | Chromium 160, 390 x 844, 60 ms latency, 10 Mbps down, loopback warm host. FCP and LCP both 440 ms cold browser cache and 152 ms warm. CLS 0. FAQ interaction to frame about 20 ms, sample about 60 fps. Initial JS 53.97 kB and CSS 9.48 kB gzip. These are local measurements. No field INP or Render timing. |
| Offline evaluation | 139/167 lifecycle, 369/380 ordered transitions, zero crashes and zero leaks in nine privacy cases. Three legitimate or assistance engagements remain flagged in the historical lifecycle measure. V9 files passed their checksum check. No new blind evaluation was performed. |
| Simulated calls | All 41 sessions across 1, 5, 10 and 25 concurrent calls passed. Zero orphan tasks. |
| Signed HTTPS and WSS | Two-minute loopback test with local provider fixtures, TLS 1.3, HTTP 101, 6,001 media frames, five caller turns, one report after repeated callbacks, normal close 1000, SQLite integrity OK and zero external connections. |
| Live inference | Three valid text responses. Estimated USD 0.00110747 against USD 0.49 reserved. No paid voice session, calls, messages, report inference or webhook registration. |

## Release decision

The code supports a supervised evaluation once external configuration is complete. The development environment had no connected Render workspace or verified deployment URL. No hosted service, persistent disk, external callbacks or delivery were verified. Free storage can disappear and cold starts may cause missed calls. The [prior decision-quality limitations](phase13.5-summary.md) remain material. Do not rely on this release for unattended investigations or publish real evidence. Review CI for the exact release commit separately.
