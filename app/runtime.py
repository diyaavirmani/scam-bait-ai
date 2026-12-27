"""Process-wide dependencies. One uvicorn worker, so one Runtime. Tests install fakes with set_runtime()."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Optional

from app.config import Settings
from app.practice import Viewers
from app.channel_health import ChannelHealth
from app.providers.health import ProviderHealth


@dataclass
class Runtime:
    settings: Settings
    store: Any  # app.store.Store
    bus: Any  # app.events.Bus
    cerebras: Any = None  # app.providers.cerebras.CerebrasClient
    openai: Any = None  # app.providers.openai_client.OpenAIClient
    health: ProviderHealth = field(default_factory=ProviderHealth)
    demo_reports: Optional[TemporaryDirectory] = None

    channels: ChannelHealth = field(default_factory=ChannelHealth)
    viewers: Viewers = field(default_factory=Viewers)

    @property
    def report_root(self) -> Path:
        return Path(self.demo_reports.name) if self.demo_reports is not None else Path(self.settings.report_dir)


_runtime: Optional[Runtime] = None


def set_runtime(rt: Runtime) -> None:
    global _runtime
    _runtime = rt


def get_runtime() -> Runtime:
    if _runtime is None:
        raise RuntimeError("Runtime not initialised; create_app() lifespan or a test fixture must call set_runtime()")
    return _runtime


def is_offline_demo() -> bool:
    """The ensemble can also run standalone, with no application runtime installed."""
    return _runtime is not None and _runtime.settings.offline_demo
