"""FastAPI entry point. Run with: uvicorn app.main:app --workers 1 (one process: in-process memory and locks).

Health routes (all answer with names and booleans, never setting values, and never call a paid API):
- GET /health              kept contract: database ping, passive provider health, Decisions status (200 or 503)
- GET /health/live         the process is up; no dependency is touched
- GET /health/ready        database ping, startup check, recent failures, configuration completeness (200 or 503)
- GET /health/voice        voice configuration readiness only; it does not prove a telephone call works
- GET /health/diagnostics  operator detail, needs DASHBOARD_TOKEN (403 when no token is configured)
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.channels import router as channels_router
from app.channels import playground, sms, telegram as telegram_channel
from app.config import Settings, get_settings, valid_origin, valid_telegram_secret
from app.events import Bus
from app.events.sse import router as events_router
from app.logs import log_failure, setup_logging, watch_task
from app.providers import ProviderError, build_clients
from app.providers.health import ProviderHealth
from app.web.pages import destinations
from app.usage import router as usage_router
from app.voice import router as voice_router
from app.web import router as web_router
from app.web_alt import router as alt_router
from app.runtime import Runtime, get_runtime, set_runtime
from app.store import Store

setup_logging()
log = logging.getLogger("scambait")

_selftest: dict = {"ok": False, "detail": "not run"}

VOICE_SCOPE = ("Configuration check only: no call is placed and no provider API is called. It does not prove that "
               "an end-to-end telephone call works.")


def startup_problems(settings: Settings) -> list[str]:
    """Check model credentials or the isolated offline configuration, then apply the live guards."""
    missing = settings.missing_required()
    problems = [f"Missing required settings: {', '.join(missing)} (see .env.example)"] if missing else []
    return problems + settings.offline_problems() + settings.live_problems()


async def _check_catalog(rt: Runtime, name: str, client) -> None:
    """Authenticated metadata only. One bounded retry for transport failure, never for access or quota."""
    for attempt in range(2):
        start = time.monotonic()
        try:
            checked = await client.self_test()
            if not checked.get("ok"):
                raise ProviderError("unavailable", "model self-test failed")
        except Exception as exc:
            kind = exc.kind if isinstance(exc, ProviderError) else "error"
            rt.health.observe(name, "startup", 0, kind)
            if kind in ("outage", "timeout") and not attempt:
                await asyncio.sleep(.5)
                continue
            # Catalog errors contain only status codes, fixed provider and role names.
            if isinstance(exc, ProviderError):
                raise
            raise ProviderError("error", f"{name} catalog check failed") from None
        rt.health.observe(name, "startup", round((time.monotonic() - start) * 1000))
        return


async def start_runtime(settings: Settings) -> Runtime:
    """Open the store, build clients, run the startup self-test. Raises (loudly) on missing config or models."""
    problems = startup_problems(settings)
    if problems:
        raise RuntimeError("Refusing to start" + (" (APP_MODE=live)" if settings.is_live else "") + ": " + "; ".join(problems))
    for note in settings.advisories():
        log.warning("%s", note)
    log.info("app mode: %s", settings.app_mode)
    store = Store(settings.db_path)
    await store.init()
    from app.privacy import ensure_audit_table, install_store_hooks
    await ensure_audit_table(store)
    install_store_hooks(store)  # synthetic marking in synthetic_demo mode, audit records for reviews
    cerebras, openai_client = (None, None) if settings.offline_demo else build_clients(settings)
    rt = Runtime(settings=settings, store=store, bus=Bus(store), cerebras=cerebras, openai=openai_client)
    set_runtime(rt)
    # M-01: fail loudly at startup if the pinned models are not served
    from app.detection.decisions import _reset_status
    _reset_status()
    _selftest.clear()
    _selftest.update(ok=False, detail="not run")
    if settings.offline_demo:
        rt.demo_reports = TemporaryDirectory(prefix="synthetic-reports-")
        log.info("Offline synthetic demo: model providers disabled")
        return rt
    checks = [_check_catalog(rt, "cerebras", cerebras)]
    if settings.is_live:
        checks.append(_check_catalog(rt, "openai", openai_client))
    try:
        # Settle both before releasing their shared runtime on failure.
        outcomes = await asyncio.gather(*checks, return_exceptions=True)
        for outcome in outcomes:
            if isinstance(outcome, BaseException):
                raise outcome
    except BaseException:
        await close_runtime(rt)
        raise
    _selftest.update(ok=True, detail="catalogs checked" if settings.is_live else "primary catalog checked")
    log.info("Model catalog checks passed. Inference remains unverified.")
    return rt


async def drain_channels(timeout: float = 30) -> None:
    """Keep the database and clients open until final channel tasks and reports settle."""
    from app.orchestrator import state
    try:
        async with asyncio.timeout(timeout):
            await asyncio.gather(telegram_channel.drain(), sms.drain(), return_exceptions=True)
            # A task may finish before gather registers its callbacks. Yield
            # to the loop so discard callbacks run even for completed tasks.
            while state._tasks:
                batch = tuple(state._tasks)
                await asyncio.gather(*batch, return_exceptions=True)
                state._tasks.difference_update(batch)
                await asyncio.sleep(0)
    except TimeoutError:
        log.warning("Shutdown timed out while draining channel work")
        pending = list(state._tasks)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)


async def close_runtime(rt: Runtime) -> None:
    for closer in (getattr(rt.cerebras, "client", None), getattr(rt.openai, "client", None)):
        if closer is not None:
            await closer.close()
    if getattr(rt.openai, "http", None) is not None:
        await rt.openai.http.aclose()
    await rt.store.close()
    if rt.demo_reports is not None:
        rt.demo_reports.cleanup()


def config_check(settings: Settings) -> dict:
    """Configuration completeness for readiness: names of what is missing or unsafe, never values."""
    if settings.offline_demo:
        problems = settings.offline_problems()
        return {"ok": not problems, "mode": settings.app_mode, "missing": [], "problems": problems}
    missing = [n for n, v in (("OPENAI_API_KEY", settings.openai_api_key),
                              ("CEREBRAS_API_KEY", settings.cerebras_api_key)) if not v]
    problems = settings.live_problems()
    return {"ok": not missing and not problems, "mode": settings.app_mode, "missing": missing, "problems": problems}


def voice_check(settings: Settings) -> dict:
    """Voice configuration readiness. signature_validation_enabled: the Twilio webhooks can verify
    X-Twilio-Signature (auth token and public URL both set); without them every webhook is refused."""
    checks = {
        "openai_api_key_present": bool(settings.openai_api_key),
        "transport_valid": settings.voice_transport in ("stream", "gather"),
        "public_base_url_https": valid_origin(settings.public_base_url),
        "twilio_auth_token_present": bool(settings.twilio_auth_token),
        "signature_validation_enabled": bool(settings.twilio_auth_token and valid_origin(settings.public_base_url)),
    }
    if settings.voice_transport == "gather":
        checks.update(settings.gather_checks(), cerebras_api_key_present=bool(settings.cerebras_api_key))
        checks.pop("demo_caller_valid", None)  # optional, only operators see this check
    else:
        checks["live_model_set"] = bool(settings.live_model)
    return {"configured": all(checks.values()), "voice_enabled": bool(settings.voice_enabled), "checks": checks,
            "transport": settings.voice_transport if checks["transport_valid"] else "invalid",
            "realtime_audio": "unverified" if settings.uses_stream else "not_required",
            "human_forwarding": "unavailable",
            "missing": [name for name, ok in checks.items() if not ok], "scope": VOICE_SCOPE}


async def channel_status(settings: Settings, db_ok: bool, *, detail: bool = False) -> dict:
    """Configuration and observed pending operations, without credentials or addresses."""
    def state(enabled: bool, configured: bool, pending: int = 0, failed: bool = False) -> dict:
        status = ("disabled" if settings.app_mode == "synthetic_demo" or not enabled
                  else "not_configured" if not configured else "degraded" if failed or not db_ok
                  else "configured")
        return {"state": status, "pending": pending}

    queued, failed = 0, False
    if db_ok and settings.twilio_sms_enabled:
        store = get_runtime().store
        queued = (await store._one(
            "SELECT COUNT(*) AS n FROM sms_inbox WHERE state IN ('queued','processing')"))["n"]
        last = await store._one(
            "SELECT state, outcome FROM sms_inbox WHERE action='text' AND state IN ('interrupted','done') "
            "ORDER BY id DESC LIMIT 1")
        failed = bool(last and (last["state"] == "interrupted" or last["outcome"] in {"unknown","failed","undelivered"}))
    result = {
        "voice": state(bool(settings.voice_enabled), voice_check(settings)["configured"]),
        "sms": state(settings.twilio_sms_enabled, sms.configured(settings), queued, failed),
        "telegram": state(bool(settings.telegram_bot_token or settings.telegram_webhook_secret),
                          bool(settings.telegram_bot_token and valid_telegram_secret(settings.telegram_webhook_secret)
                               and valid_origin(settings.public_base_url)), telegram_channel.pending()),
    }
    try:
        health = get_runtime().channels
    except RuntimeError:
        return result
    for name in ("voice", "telegram"):
        item = result[name]
        observation = getattr(health, name).snapshot(settings.health_freshness_seconds, detail=detail)
        if item["state"] != "configured":
            observation.update(state=item["state"], verified=False)
        item.update(observation)
    return result


class SafeErrors:
    """Pure ASGI: an unhandled exception becomes a JSON 500 with an error category and no stack trace or detail;
    the exception is logged (redacted) with its category instead of being re-raised to the server."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def _send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, _send)
        except Exception as exc:
            category = log_failure(log, exc, "request failed: %s %s", scope.get("method", ""), scope.get("path", ""),
                                   operation="http")
            if started:
                return
            body = json.dumps({"status": "error", "error": "internal error", "error_category": category}).encode()
            await send({"type": "http.response.start", "status": 500,
                        "headers": [(b"content-type", b"application/json"), (b"cache-control", b"no-store")]})
            await send({"type": "http.response.body", "body": body})


async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """422 without echoing the submitted values (FastAPI's default includes them as "input")."""
    errors = [{"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")}
              for e in exc.errors()]
    return JSONResponse({"detail": errors}, status_code=422)


def create_app(settings: Settings | None = None, *, run_startup: bool = True) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        sweeper = None
        if run_startup:
            await start_runtime(settings)
            if settings.is_live and settings.public_telegram_username:
                from app.channels.telegram_api import verified_username
                username = await verified_username(settings)
                if not username:
                    log.warning("Telegram link hidden: bot identity could not be confirmed")
                app.state.settings = replace(settings, public_telegram_username=username)
            from app.voice.state import recover_interrupted_calls
            await recover_interrupted_calls()
            await playground.expire_sessions()
            await sms.recover()
            get_runtime().bus.report_refresh.recover()
            from app.orchestrator import quiet_case_sweeper
            # closes cases whose sender went quiet; a crash is logged, not lost
            sweeper = watch_task(asyncio.create_task(quiet_case_sweeper()), "quiet_case_sweeper")
        try:
            yield
        finally:
            if sweeper is not None:
                sweeper.cancel()
                await asyncio.gather(sweeper, return_exceptions=True)
            if run_startup:
                await drain_channels()
                await telegram_channel.close_api()
                await close_runtime(get_runtime())

    app = FastAPI(title="SCAM-BAIT AI", version="2.0.0", lifespan=lifespan)
    app.state.settings = settings
    from app.web.access import DashboardAccess, authorised
    from app.web.pages import page
    from fastapi.exception_handlers import http_exception_handler

    @app.exception_handler(404)
    async def missing_page(request: Request, exc):
        if request.method == "GET" and "text/html" in request.headers.get("accept", "") and not request.scope.get("endpoint"):
            return await asyncio.to_thread(page, "", "", 404)
        return await http_exception_handler(request, exc)

    app.add_middleware(DashboardAccess, token=settings.dashboard_token)
    app.add_middleware(SafeErrors)  # outermost of ours: also covers errors raised inside DashboardAccess
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.include_router(events_router)
    app.include_router(voice_router)
    app.include_router(channels_router)
    app.include_router(playground.router)
    app.include_router(web_router)
    app.include_router(alt_router)
    app.include_router(usage_router)

    async def _db_ok() -> bool:
        try:
            return bool(await get_runtime().store.ping())
        except Exception:
            return False

    def provider_snapshot() -> dict:
        try:
            observations = get_runtime().health
        except RuntimeError:
            observations = ProviderHealth()
        return observations.snapshot(settings)

    @app.get("/health")
    async def health():
        """Preserve the old checks. Publish observation freshness and configuration separately."""
        db_ok = await _db_ok()
        providers = provider_snapshot()
        primary = providers["cerebras"]["state"]
        models = dict(_selftest)
        if primary != "not_checked":
            models.update(ok=primary == "healthy", detail=primary)
        decisions = providers["openai"]["decisions_state"]
        ok = (db_ok and models["ok"] and decisions != "unavailable"
              and providers["openai"]["state"] not in ("unavailable", "not_configured"))
        if settings.offline_demo:
            ok = db_ok and not settings.offline_problems()
        body = {"status": "ok" if ok else "degraded",
                "checks": {"database": db_ok, "models": models, "decisions": {
                    "available": decisions == "healthy", "reason": "" if decisions == "healthy" else decisions}},
                "providers": providers, "health_freshness_seconds": settings.health_freshness_seconds,
                "channel_status": await channel_status(settings, db_ok),
                "channels": {"voice": voice_check(settings)["configured"], "sms": sms.configured(settings),
                             "telegram": bool(settings.telegram_bot_token and valid_telegram_secret(settings.telegram_webhook_secret)
                                              and valid_origin(settings.public_base_url))},
                "dashboard_auth": bool(settings.dashboard_token), "mode": settings.app_mode}
        if settings.offline_demo:
            body.update(offline_demo=True, provider="simulated")
        return JSONResponse(body, status_code=200 if ok else 503, headers={"Cache-Control": "no-store"})

    @app.get("/health/live")
    async def health_live():
        return JSONResponse({"status": "ok"}, headers={"Cache-Control": "no-store"})

    @app.get("/health/ready")
    async def health_ready():
        """A recent primary failure blocks readiness. Idle traffic alone must not prevent recovery."""
        db_ok = await _db_ok()
        config = config_check(settings)
        providers = provider_snapshot()
        ok = db_ok and bool(_selftest["ok"]) and config["ok"] and providers["cerebras"]["state"] != "unavailable"
        if settings.is_live:
            ok = (ok and providers["openai"]["state"] != "unavailable"
                  and providers["openai"]["decisions_state"] != "unavailable")
        if settings.offline_demo:
            ok = db_ok and config["ok"]
        body = {"status": "ready" if ok else "not_ready",
                "checks": {"database": db_ok, "model_self_test": bool(_selftest["ok"]), "config": config},
                "providers": providers}
        if settings.offline_demo:
            body.update(offline_demo=True, provider="simulated")
        return JSONResponse(body, status_code=200 if ok else 503, headers={"Cache-Control": "no-store"})

    @app.get("/health/voice")
    async def health_voice():
        body = voice_check(settings)
        return JSONResponse(body, status_code=200 if body["configured"] else 503, headers={"Cache-Control": "no-store"})

    @app.get("/health/diagnostics")
    async def health_diagnostics(request: Request):
        """Operator detail behind DASHBOARD_TOKEN (the middleware checks it too). Names, booleans and counts only."""
        if not settings.dashboard_token:
            return JSONResponse({"detail": "diagnostics need DASHBOARD_TOKEN"}, status_code=403)
        if not authorised(request.headers.get("authorization", ""), settings.dashboard_token):
            return JSONResponse({"detail": "case data requires DASHBOARD_TOKEN"}, status_code=401)
        from app.privacy import consent_metadata
        from app.usage import usage_summary
        present = {name: bool(getattr(settings, attr)) for name, attr in (
            ("OPENAI_API_KEY", "openai_api_key"), ("CEREBRAS_API_KEY", "cerebras_api_key"),
            ("TWILIO_ACCOUNT_SID", "twilio_account_sid"), ("TWILIO_AUTH_TOKEN", "twilio_auth_token"),
            ("TWILIO_PHONE_NUMBER", "twilio_phone_number"), ("PUBLIC_BASE_URL", "public_base_url"),
            ("TELEGRAM_BOT_TOKEN", "telegram_bot_token"), ("TELEGRAM_WEBHOOK_SECRET", "telegram_webhook_secret"),
            ("API_KEY", "api_key"), ("DASHBOARD_TOKEN", "dashboard_token"))}
        body: dict = {"mode": settings.app_mode, "settings_present": present, "config": config_check(settings),
                      "voice": voice_check(settings), "advisories": settings.advisories(),
                      "data_protection": {"retention_days": settings.retention_days,
                                          "recording_enabled": settings.recording_enabled,
                                          "training_reuse_enabled": settings.training_reuse_enabled,
                                          **consent_metadata(settings)},
                      "model_self_test": bool(_selftest["ok"]), "database": await _db_ok(),
                      "providers": provider_snapshot()}
        try:
            rt = get_runtime()
            body["channel_status"] = await channel_status(settings, body["database"], detail=True)
            voice = body["voice"]
            voice.update(voice_configured=voice["configured"], voice_published="voice" in destinations(settings),
                         publication_enabled=settings.publish_voice, consent_enabled=settings.consent_required,
                         demo_caller_configured=bool(settings.voice_demo_caller),
                         demo_caller_valid=settings.demo_caller_valid,
                         practice_available=bool(settings.is_live and settings.voice_enabled and voice["configured"]
                                                 and settings.voice_transport == "gather" and settings.demo_caller_valid))
            if settings.is_live and settings.telegram_bot_token and valid_origin(settings.public_base_url):
                from app.channels.telegram_api import registration
                body["telegram_registration"] = await registration(settings, rt.channels)
            limiters = getattr(rt.cerebras, "limiters", {}) or {}
            body["rate_limits"] = [lim.status() for lim in limiters.values()]
            body["sse_subscribers"] = getattr(rt.bus, "subscriber_count", None)
            since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
            body["usage_last_24h"] = (await usage_summary(rt.store, since=since))["totals"]
        except Exception as exc:
            body["runtime_error_category"] = log_failure(log, exc, "diagnostics incomplete", level=logging.WARNING)
        return body

    return app


app = create_app()
