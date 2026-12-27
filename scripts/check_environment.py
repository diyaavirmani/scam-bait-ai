"""Read-only configuration checks for the live Render profile. Default: local checks only."""
from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryFile
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import ACCOUNT_SID, BOT_USERNAME, PHONE_NUMBER, Settings, get_settings, valid_origin, valid_telegram_secret
from app.providers import ProviderError, build_clients

APPLICATION_SECRETS = ("DASHBOARD_TOKEN", "API_KEY", "TELEGRAM_WEBHOOK_SECRET")


def writable(value: str, *, database: bool = False) -> bool:
    """Probe a temporary file on the target filesystem without touching an existing database."""
    if not value.strip():
        return False
    try:
        path = Path(value)
        if database:
            if path.exists() and (not path.is_file() or not os.access(path, os.R_OK | os.W_OK)):
                return False
            path = path.parent
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        with TemporaryFile(dir=path) as probe:
            probe.write(b"ok")
            probe.flush()
        return True
    except (OSError, ValueError):
        return False


def valid_notice(value: str) -> bool:
    try:
        parts = urlsplit(value)
        return (valid_origin(f"{parts.scheme}://{parts.netloc}") and not parts.fragment and
                not parts.query and not re.search(r"[\s\\]", value))
    except ValueError:
        return False


def separate_roots(s: Settings) -> bool:
    """Keep exports, reports and the SQLite file out of served assets and each other."""
    db, reports, exports, public = [Path(path).resolve() for path in
                                    (s.db_path or "", s.report_dir, s.export_dir, Path(__file__).resolve().parents[1] / "app/web/dist")]
    if reports.is_relative_to(exports) or exports.is_relative_to(reports) or db.is_relative_to(public):
        return False
    return all(not any(path.is_relative_to(root) for path in (db, public, Path.cwd())) and
               not root.is_relative_to(public) for root in (reports, exports))


def checks(s: Settings) -> dict[str, str]:
    result = {}

    def check(key, ok, negative="INVALID"):
        result[key] = "PASS" if ok else negative

    check("APP_MODE", s.is_live)
    check("OFFLINE_DEMO", not s.offline_demo)
    check("DEMO_MODE", not s.demo_mode)
    check("VOICE_ENABLED", s.voice_enabled)
    check("SMS_DISABLED", not s.twilio_sms_enabled and not s.publish_sms)
    check("PUBLIC_BASE_URL", valid_origin(s.public_base_url), "INVALID" if s.public_base_url else "PENDING DEPLOYMENT")
    check("CONSENT_NOTICE_URL", valid_notice(s.consent_notice_url), "INVALID" if s.consent_notice_url else "PENDING DEPLOYMENT")
    check("CONSENT_REQUIRED", s.consent_required)
    check("CONSENT_NOTICE_VERSION", s.consent_notice_version, "MISSING")
    check("RECORDING_ENABLED", not s.recording_enabled)
    check("TRAINING_REUSE_ENABLED", not s.training_reuse_enabled)
    secrets = [getattr(s, name.lower()).strip() for name in APPLICATION_SECRETS]
    for name, value in zip(APPLICATION_SECRETS, secrets):
        check(name, len(value) >= 32 and len(set(value)) >= 8 and value.isascii() and
              not re.search(r"\s", value) and value == getattr(s, name.lower()) and
              (name != "TELEGRAM_WEBHOOK_SECRET" or valid_telegram_secret(value)),
              "WEAK OR INVALID" if value else "MISSING")
    check("INDEPENDENT_SECRETS", len(set(secrets)) == len(secrets))
    for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER", "TELEGRAM_BOT_TOKEN",
                 "OPENAI_API_KEY", "CEREBRAS_API_KEY"):
        value = getattr(s, name.lower())
        check(name, value and not re.search(r"\s", value), "INVALID" if value else "MISSING")
    if s.twilio_account_sid:
        check("TWILIO_ACCOUNT_SID", ACCOUNT_SID.fullmatch(s.twilio_account_sid))
    if s.twilio_phone_number:
        check("TWILIO_PHONE_NUMBER", PHONE_NUMBER.fullmatch(s.twilio_phone_number))
    if s.telegram_bot_token:
        check("TELEGRAM_BOT_TOKEN", re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", s.telegram_bot_token))
    if s.public_telegram_username:
        check("PUBLIC_TELEGRAM_USERNAME", s.public_telegram_username == "auto" or
              BOT_USERNAME.fullmatch(s.public_telegram_username))
    check("DECISIONS_MODEL", s.decisions_model == "gpt-6-luna")
    check("VOICE_TRANSPORT", s.voice_transport in ("gather", "stream"))
    if s.uses_stream:
        check("LIVE_MODEL", s.live_model in ("gpt-live-1", "gpt-live-1.1"))
    if s.telegram_demo_user_ids:
        check("TELEGRAM_DEMO_USER_IDS", bool(s.telegram_testers))
    if s.voice_demo_caller:
        check("VOICE_DEMO_CALLER", s.demo_caller_valid)
    for key in ("PERSONA_MODEL", "FLAG_MODEL"):
        check(key, re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", getattr(s, key.lower())))
    for key in ("CEREBRAS_RPM_OSS", "CEREBRAS_RPM_QWEN", "CALL_BATCH_SECONDS", "RETENTION_DAYS",
                "MAX_TURNS", "GOODBYE_CLOSE_MINUTES", "IDLE_CLOSE_HOURS", "HEALTH_FRESHNESS_SECONDS"):
        check(key, getattr(s, key.lower()) > 0)
    problems = s.live_problems() + s.offline_problems()
    check("RUNTIME_GUARDS", not problems)
    check("STORAGE_ROOTS", separate_roots(s))
    check("DB_PATH", s.is_live and not any("DB_PATH" in issue for issue in problems) and
          writable(s.db_path or "", database=True))
    for key in ("REPORT_DIR", "EXPORT_DIR"):
        check(key, s.is_live and writable(getattr(s, key.lower())))
    font = os.getenv("PDF_FONT_PATH", "").strip()
    if font:
        check("PDF_FONT_PATH", Path(font).is_file() and os.access(font, os.R_OK))
    return result


async def catalog_checks(s: Settings) -> dict[str, str]:
    """Only explicit GET model listings, without prompts or SDK retries."""
    results = {}
    primary, secondary = build_clients(s)
    try:
        for client, roles in ((primary, ("PERSONA_MODEL", "FLAG_MODEL")),
                              (secondary, ("DECISIONS_MODEL", "LIVE_MODEL") if s.uses_stream else ("DECISIONS_MODEL",))):
            try:
                models = await client.available_models()
            except ProviderError as exc:
                for key in roles:
                    results[key + "_ACCOUNT"] = ("ACCESS DENIED" if exc.kind == "unavailable" and
                                                 any(code in str(exc) for code in ("401", "403")) else exc.kind.upper())
            else:
                for key in roles:
                    results[key + "_ACCOUNT"] = "LISTED" if getattr(s, key.lower()) in models else "NOT LISTED"
    finally:
        await primary.client.close()
        await secondary.client.close()
        await secondary.http.aclose()
    return results


async def run(providers=False, telegram=False) -> int:
    s = get_settings()
    results = checks(s)
    if providers or telegram:
        if not s.is_live or s.offline_demo or s.demo_mode or os.getenv("CI"):
            results["EXTERNAL_CHECKS"] = "REFUSED"
        else:
            if providers and (s.openai_api_key.strip() or s.cerebras_api_key.strip()):
                results.update(await catalog_checks(s))
            if telegram and results["TELEGRAM_BOT_TOKEN"] == "PASS":
                from app.channels.telegram_api import verified_username
                results["TELEGRAM_GET_ME"] = "PASS" if await verified_username(s) else "UNVERIFIED"
    for key, status in results.items():
        print(f"{key:34}{status}")
    return int(any(status not in ("PASS", "LISTED") for status in results.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--providers", action="store_true", help="Check authenticated model listings only")
    parser.add_argument("--telegram", action="store_true", help="Check bot identity with getMe only")
    args = parser.parse_args()
    try:
        sys.exit(asyncio.run(run(args.providers, args.telegram)))
    except Exception as exc:
        print(f"Configuration check failed ({type(exc).__name__})", file=sys.stderr)
        sys.exit(2)
