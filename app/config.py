"""Settings read from the environment (and .env). Names only; values never logged.

Operating modes (APP_MODE):
- synthetic_demo: demo data only; every new case is marked synthetic (cases.synthetic=1). Default when DEMO_MODE=1.
- local_dev: a developer machine; open defaults allowed. Default otherwise.
- live: real conversations. Startup refuses a configuration that would expose case data or accept unsigned traffic
  (live_problems()).
"""
from __future__ import annotations

import os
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
    public_base_url: str = field(default_factory=lambda: os.getenv("PUBLIC_BASE_URL", "").rstrip("/"))
    telegram_bot_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", ""))
    telegram_webhook_secret: str = field(default_factory=lambda: os.getenv("TELEGRAM_WEBHOOK_SECRET", ""))
    api_key: str = field(default_factory=lambda: os.getenv("API_KEY", ""))
    dashboard_token: str = field(default_factory=lambda: os.getenv("DASHBOARD_TOKEN", ""))
    demo_mode: bool = field(default_factory=lambda: os.getenv("DEMO_MODE", "0") == "1")
    # "" resolves in __post_init__: synthetic_demo when demo_mode, else local_dev
    app_mode: str = field(default_factory=lambda: os.getenv("APP_MODE", "").strip().lower())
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
    db_path: str = field(default_factory=lambda: os.getenv("DB_PATH", "scambait.db"))
    # data protection (docs/foundation/PRIVACY.md)
    retention_days: int = field(default_factory=lambda: _int("RETENTION_DAYS", 90))
    recording_enabled: bool = field(default_factory=lambda: _flag("RECORDING_ENABLED"))  # no recorder exists
    training_reuse_enabled: bool = field(default_factory=lambda: _flag("TRAINING_REUSE_ENABLED"))
    consent_required: bool = field(default_factory=lambda: _flag("CONSENT_REQUIRED"))
    consent_notice_version: str = field(default_factory=lambda: os.getenv("CONSENT_NOTICE_VERSION", "").strip())
    consent_notice_url: str = field(default_factory=lambda: os.getenv("CONSENT_NOTICE_URL", "").strip())

    def __post_init__(self) -> None:
        if not self.app_mode:
            object.__setattr__(self, "app_mode", "synthetic_demo" if self.demo_mode else "local_dev")
        if self.voice_enabled is None:
            auto = bool(self.twilio_phone_number or (not self.twilio_sms_enabled and
                           (self.twilio_account_sid or self.twilio_auth_token)))
            object.__setattr__(self, "voice_enabled", auto)

    def missing_required(self) -> list[str]:
        """Names of required settings that are empty (values are never returned)."""
        return [name for name in REQUIRED_FOR_RUNTIME if not os.getenv(name, "").strip()]

    @property
    def is_live(self) -> bool:
        return self.app_mode == "live"

    def live_problems(self) -> list[str]:
        """Why this configuration must not run (names and reasons only, never values). Checked at startup: an
        unknown APP_MODE always, the rest only in live mode, where an open route would expose real case data."""
        if self.app_mode not in APP_MODES:
            return [f"APP_MODE must be one of {', '.join(APP_MODES)}"]
        if not self.is_live:
            return []
        problems = []
        if not self.dashboard_token:
            problems.append("DASHBOARD_TOKEN is empty (dashboard, case APIs, SSE and exports would be open)")
        if not self.api_key:
            problems.append("API_KEY is empty (POST /api/v1/honeypot would be open)")
        if self.voice_enabled:
            if not self.twilio_auth_token:
                problems.append("TWILIO_AUTH_TOKEN is empty while voice is enabled (no webhook signature check)")
            if not self.public_base_url.startswith("https://"):
                problems.append("PUBLIC_BASE_URL is not https while voice is enabled")
        if self.telegram_bot_token and not self.telegram_webhook_secret:
            problems.append("TELEGRAM_WEBHOOK_SECRET is empty while TELEGRAM_BOT_TOKEN is set")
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
