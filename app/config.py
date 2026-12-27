"""Settings read from the environment (and .env). Names only; values never logged.

Operating modes (APP_MODE):
- synthetic_demo: demo data only; every new case is marked synthetic (cases.synthetic=1). Default when DEMO_MODE=1.
- local_dev: a developer machine; open defaults allowed. Default otherwise.
- live: real conversations. Startup refuses a configuration that would expose case data or accept unsigned traffic
  (live_problems()).
"""
from __future__ import annotations

import os
import re
import secrets
from urllib.parse import urlsplit
from dataclasses import dataclass, field
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

REQUIRED_FOR_RUNTIME = ("OPENAI_API_KEY", "CEREBRAS_API_KEY")
APP_MODES = ("synthetic_demo", "local_dev", "live")


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw.isdigit() else default


def _flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return default


def valid_origin(value: str) -> bool:
    """An operator-supplied HTTPS origin only. No credentials, paths, query or fragment."""
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?", value):
        return False
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        return (parts.port != 0 and "." in host and len(host) <= 253 and
                all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in host.split(".")))
    except ValueError:
        return False


PHONE_NUMBER = re.compile(r"[+][1-9][0-9]{7,14}")
ACCOUNT_SID = re.compile(r"AC[0-9a-fA-F]{32}")
BOT_USERNAME = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{1,28}bot", re.I | re.ASCII)


def valid_telegram_secret(value: str) -> bool:
    return bool(re.fullmatch(r"[a-zA-Z0-9_-]{1,256}", value))


def _public_origin() -> str:
    explicit = os.getenv("PUBLIC_BASE_URL", "").strip().removesuffix("/")
    if explicit or os.getenv("RENDER") != "true":
        return explicit
    origin = os.getenv("RENDER_EXTERNAL_URL", "").strip().removesuffix("/")
    return origin if valid_origin(origin) and origin.endswith(".onrender.com") else ""


def _optional_flag(name: str) -> Optional[bool]:
    """None when unset or empty (auto), else the flag value."""
    return _flag(name) if os.getenv(name, "").strip() else None


@dataclass(frozen=True)
class Settings:
    openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))
    cerebras_api_key: str = field(default_factory=lambda: os.getenv("CEREBRAS_API_KEY", ""))
    cerebras_base_url: str = "https://api.cerebras.ai/v1"
    cerebras_rpm_oss: int = field(default_factory=lambda: _int("CEREBRAS_RPM_OSS", 5))
    cerebras_rpm_qwen: int = field(default_factory=lambda: _int("CEREBRAS_RPM_QWEN", 5))
    persona_model: str = field(default_factory=lambda: os.getenv("PERSONA_MODEL", "gpt-oss-120b"))
    flag_model: str = field(default_factory=lambda: os.getenv("FLAG_MODEL", "qwen-3.8-27b"))
    decisions_model: str = field(default_factory=lambda: os.getenv("DECISIONS_MODEL", "gpt-6-luna"))
    live_model: str = field(default_factory=lambda: os.getenv("LIVE_MODEL", "gpt-live-1"))
    twilio_account_sid: str = field(default_factory=lambda: os.getenv("TWILIO_ACCOUNT_SID", ""))
    twilio_auth_token: str = field(default_factory=lambda: os.getenv("TWILIO_AUTH_TOKEN", ""))
    twilio_phone_number: str = field(default_factory=lambda: os.getenv("TWILIO_PHONE_NUMBER", ""))
    twilio_sms_enabled: bool = field(default_factory=lambda: _flag("TWILIO_SMS_ENABLED"))
    twilio_sms_number: str = field(default_factory=lambda: os.getenv("TWILIO_SMS_NUMBER", "").strip())
    twilio_messaging_service_sid: str = field(default_factory=lambda: os.getenv("TWILIO_MESSAGING_SERVICE_SID", "").strip())
    sms_max_segments: int = field(default_factory=lambda: min(10, max(1, _int("SMS_MAX_SEGMENTS", 3))))
    public_base_url: str = field(default_factory=_public_origin)
    # Publishing a destination is a separate operator choice from enabling a webhook.
    public_site_url: str = field(default_factory=lambda: os.getenv("PUBLIC_SITE_URL", "").rstrip("/"))
    publish_voice: bool = field(default_factory=lambda: _flag("PUBLISH_VOICE"))
    publish_sms: bool = field(default_factory=lambda: _flag("PUBLISH_SMS"))
    public_telegram_username: str = field(default_factory=lambda: os.getenv("PUBLIC_TELEGRAM_USERNAME", "").strip())
    telegram_demo_user_ids: str = field(default_factory=lambda: os.getenv("TELEGRAM_DEMO_USER_IDS", "").strip(), repr=False)
    public_contact_email: str = field(default_factory=lambda: os.getenv("PUBLIC_CONTACT_EMAIL", "").strip(), repr=False)
    telegram_bot_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", ""))
    telegram_webhook_secret: str = field(default_factory=lambda: os.getenv("TELEGRAM_WEBHOOK_SECRET", ""))
    api_key: str = field(default_factory=lambda: os.getenv("API_KEY", ""))
    dashboard_token: str = field(default_factory=lambda: os.getenv("DASHBOARD_TOKEN", ""))
    demo_mode: bool = field(default_factory=lambda: os.getenv("DEMO_MODE", "0") == "1")
    offline_demo: bool = field(default_factory=lambda: _flag("OFFLINE_DEMO"))
    # The isolated offline demo requires an explicit APP_MODE.
    app_mode: str = field(default_factory=lambda: os.getenv("APP_MODE", "").strip().lower())
    voice_transport: str = field(default_factory=lambda: os.getenv("VOICE_TRANSPORT", "stream").strip().lower())
    voice_demo_caller: str = field(default_factory=lambda: os.getenv("VOICE_DEMO_CALLER", "").strip(), repr=False)
    # None = auto: voice counts as enabled when any Twilio setting is present
    voice_enabled: Optional[bool] = field(default_factory=lambda: _optional_flag("VOICE_ENABLED"))
    health_freshness_seconds: int = field(default_factory=lambda: max(1, _int("HEALTH_FRESHNESS_SECONDS", 300)))
    playground_max_sessions: int = field(default_factory=lambda: min(1000, max(1, _int("PLAYGROUND_MAX_SESSIONS", 80))))
    playground_session_seconds: int = field(default_factory=lambda: min(86400, max(1, _int("PLAYGROUND_SESSION_SECONDS", 3600))))
    playground_max_cases: int = field(default_factory=lambda: min(50, max(1, _int("PLAYGROUND_MAX_CASES", 12))))
    playground_max_attempts: int = field(default_factory=lambda: min(500, max(1, _int("PLAYGROUND_MAX_ATTEMPTS", 90))))
    playground_max_messages: int = field(default_factory=lambda: min(100, max(1, _int("PLAYGROUND_MAX_MESSAGES", 30))))
    max_turns: int = field(default_factory=lambda: min(1000, max(1, _int("MAX_TURNS", 20))))
    call_batch_seconds: int = field(default_factory=lambda: _int("CALL_BATCH_SECONDS", 20))
    # a case whose sender went quiet is closed (and reported): after a goodbye at any message count, or after silence
    goodbye_close_minutes: int = field(default_factory=lambda: _int("GOODBYE_CLOSE_MINUTES", 60))
    idle_close_hours: int = field(default_factory=lambda: _int("IDLE_CLOSE_HOURS", 24))
    db_path: Optional[str] = field(default_factory=lambda: os.getenv("DB_PATH"))
    report_dir: str = field(default_factory=lambda: os.getenv("REPORT_DIR", "out/reports"))
    export_dir: str = field(default_factory=lambda: os.getenv("EXPORT_DIR", "out/exports"))
    # data protection (docs/foundation/PRIVACY.md)
    retention_days: int = field(default_factory=lambda: _int("RETENTION_DAYS", 90))
    recording_enabled: bool = field(default_factory=lambda: _flag("RECORDING_ENABLED"))  # no recorder exists
    training_reuse_enabled: bool = field(default_factory=lambda: _flag("TRAINING_REUSE_ENABLED"))
    consent_required: bool = field(default_factory=lambda: _flag("CONSENT_REQUIRED"))
    consent_notice_version: str = field(default_factory=lambda: os.getenv("CONSENT_NOTICE_VERSION", "").strip())
    consent_notice_url: str = field(default_factory=lambda: os.getenv("CONSENT_NOTICE_URL", "").strip())

    def __post_init__(self) -> None:
        if not self.consent_notice_url and valid_origin(self.public_base_url) and self.consent_required:
            object.__setattr__(self, "consent_notice_url", self.public_base_url + "/privacy")
        if self.db_path is None:
            object.__setattr__(self, "db_path", ":memory:" if self.offline_demo else "scambait.db")
        if not self.app_mode:
            synthetic = self.demo_mode and not self.offline_demo
            object.__setattr__(self, "app_mode", "synthetic_demo" if synthetic else "local_dev")
        if self.offline_demo and self.app_mode == "synthetic_demo":
            # The middleware needs its token before the ASGI lifespan opens the store.
            for field_name in ("dashboard_token", "api_key"):
                if not getattr(self, field_name).strip():
                    object.__setattr__(self, field_name, secrets.token_urlsafe(32))
        if self.voice_enabled is None:
            auto = bool(self.twilio_phone_number or (not self.twilio_sms_enabled and
                           (self.twilio_account_sid or self.twilio_auth_token)))
            object.__setattr__(self, "voice_enabled", auto)

    def offline_problems(self) -> list[str]:
        """An offline process must never open a configured database or inherit live integrations."""
        if not self.offline_demo:
            return []
        problems = []
        if self.app_mode != "synthetic_demo":
            problems.append("OFFLINE_DEMO requires APP_MODE=synthetic_demo")
        if self.db_path != ":memory:":
            problems.append("OFFLINE_DEMO requires DB_PATH=:memory: or unset")
        forbidden = ("openai_api_key", "cerebras_api_key", "telegram_bot_token", "telegram_webhook_secret",
                     "twilio_account_sid", "twilio_auth_token", "twilio_phone_number", "twilio_sms_enabled",
                     "twilio_sms_number", "twilio_messaging_service_sid", "telegram_demo_user_ids", "voice_demo_caller", "voice_enabled", "recording_enabled",
                     "training_reuse_enabled")
        present = [name.upper() for name in forbidden if getattr(self, name)]
        if present:
            problems.append("OFFLINE_DEMO forbids " + ", ".join(present))
        return problems

    def missing_required(self) -> list[str]:
        """Names of required settings that are empty (values are never returned)."""
        if self.offline_demo:
            return []
        return [name for name in REQUIRED_FOR_RUNTIME if not getattr(self, name.lower()).strip()]

    @property
    def is_live(self) -> bool:
        return self.app_mode == "live"

    @property
    def uses_stream(self) -> bool:
        return bool(self.voice_enabled and self.voice_transport == "stream")

    @property
    def telegram_testers(self) -> frozenset[int]:
        if not self.telegram_demo_user_ids:
            return frozenset()
        values = [item.strip() for item in self.telegram_demo_user_ids.split(",")]
        if any(not re.fullmatch(r"[1-9][0-9]{0,15}", v) or int(v) >= 2**52 for v in values):
            return frozenset()
        return frozenset(map(int, values))

    @property
    def demo_caller_valid(self) -> bool:
        return bool(PHONE_NUMBER.fullmatch(self.voice_demo_caller)
                    and self.voice_demo_caller != self.twilio_phone_number)

    def gather_checks(self) -> dict[str, bool]:
        return {
            "consent_configured": bool(self.consent_required and self.consent_notice_version),
            "twilio_account_sid_present": bool(self.twilio_account_sid),
            "twilio_number_valid": bool(re.fullmatch(r"\+[1-9][0-9]{7,14}", self.twilio_phone_number)),
            **({"demo_caller_valid": self.demo_caller_valid} if self.voice_demo_caller else {}),
        }

    def live_problems(self) -> list[str]:
        """Why this configuration must not run (names and reasons only, never values). Checked at startup: an
        unknown APP_MODE always, the rest only in live mode, where an open route would expose real case data."""
        if self.app_mode not in APP_MODES:
            return [f"APP_MODE must be one of {', '.join(APP_MODES)}"]
        if self.voice_transport not in ("stream", "gather"):
            return ["VOICE_TRANSPORT must be stream or gather"]
        if self.telegram_demo_user_ids and not (
                self.is_live and self.telegram_bot_token and self.telegram_testers and self.consent_required):
            return ["TELEGRAM_DEMO_USER_IDS requires valid numeric IDs, live Telegram and consent"]
        if self.voice_demo_caller and not (self.is_live and self.voice_enabled and self.voice_transport == "gather"):
            return ["VOICE_DEMO_CALLER requires live Gather voice"]
        if not self.is_live:
            return []
        problems = []
        if self.demo_mode or self.offline_demo:
            problems.append("Live mode requires DEMO_MODE=0 and OFFLINE_DEMO=0")
        if not (self.db_path or "").strip() or self.db_path.strip().lower().startswith((":memory:", "file:")):
            problems.append("DB_PATH must name an SQLite file in live mode")
        for name in ("persona_model", "flag_model", "decisions_model", "live_model"):
            if name == "live_model" and not self.uses_stream:
                continue
            if not getattr(self, name).strip():
                problems.append(f"{name.upper()} cannot be blank")
        if not self.report_dir.strip() or not self.export_dir.strip():
            problems.append("REPORT_DIR and EXPORT_DIR must be nonempty paths")
        tokens = [v for v in (self.dashboard_token, self.api_key, self.telegram_webhook_secret) if v]
        if len(tokens) != len(set(tokens)):
            problems.append("DASHBOARD_TOKEN, API_KEY and TELEGRAM_WEBHOOK_SECRET must be independent")
        if not self.dashboard_token.strip():
            problems.append("DASHBOARD_TOKEN is empty (dashboard, case APIs, SSE and exports would be open)")
        if not self.api_key.strip():
            problems.append("API_KEY is empty (POST /api/v1/honeypot would be open)")
        if self.voice_enabled:
            if self.voice_transport == "gather":
                problems.extend("Gather requires " + name for name, ok in self.gather_checks().items() if not ok)
            if not self.twilio_auth_token:
                problems.append("TWILIO_AUTH_TOKEN is empty while voice is enabled (no webhook signature check)")
            if not valid_origin(self.public_base_url):
                problems.append("PUBLIC_BASE_URL must be an https origin while voice is enabled")
        if self.telegram_bot_token and not valid_telegram_secret(self.telegram_webhook_secret):
            problems.append("TELEGRAM_WEBHOOK_SECRET missing or invalid while TELEGRAM_BOT_TOKEN is set")
        if self.telegram_bot_token and not valid_origin(self.public_base_url):
            problems.append("PUBLIC_BASE_URL must be an https origin for Telegram")
        if self.consent_required and not self.consent_notice_version:
            problems.append("CONSENT_NOTICE_VERSION is empty while CONSENT_REQUIRED=1")
        if self.retention_days < 1:
            problems.append("RETENTION_DAYS must be at least 1")
        return problems

    def advisories(self) -> list[str]:
        """Settings that are accepted but have no effect in this build (logged once at startup)."""
        notes = []
        if self.recording_enabled:
            notes.append("RECORDING_ENABLED=1 has no effect: this build has no audio recorder and stores no audio")
        if self.training_reuse_enabled:
            notes.append("TRAINING_REUSE_ENABLED=1: no training pipeline exists; reuse still needs "
                         "app.privacy.training_reuse_allowed() per case")
        return notes


def get_settings() -> Settings:
    return Settings()
