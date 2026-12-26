"""Optional live mode (--live). Designed and unit-tested for its refusals only: it has never been run.

Rules, all enforced before any client is built:
- refused in CI (any of CI_ENV_VARS set) and while DEMO_MODE=1;
- refused unless both provider keys are present (OPENAI_API_KEY, CEREBRAS_API_KEY);
- refused unless --max-requests and --max-usd are given explicitly and are positive;
- refused for any suite other than "detection" (the only live suite designed so far).
During a run every provider call is charged to a Budget first: the call is refused once max_requests or the USD
ceiling would be passed. The USD figure is an upper-bound estimate from USD_CEILING_PER_REQUEST (an assumption, not
a price list; the report says so). A provider error is recorded as an abstention for that row. Live mode never
substitutes a fake or mock answer, and offline reports never contain live numbers.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

CI_ENV_VARS = ("CI", "GITHUB_ACTIONS", "GITLAB_CI", "BUILDKITE", "CIRCLECI", "JENKINS_URL", "TF_BUILD")
REQUIRED_KEYS = ("OPENAI_API_KEY", "CEREBRAS_API_KEY")
LIVE_SUITES = ("detection",)
# Conservative upper bound per call in USD, used only to stop early. Replace with measured usage before trusting it.
USD_CEILING_PER_REQUEST = {"cerebras.flag": 0.002, "openai.decisions": 0.01}


class LiveRefused(Exception):
    pass


class BudgetExceeded(Exception):
    pass


def refusal_reasons(suite: str, max_requests: Optional[int], max_usd: Optional[float],
                    env: Optional[Mapping[str, str]] = None) -> list[str]:
    env = os.environ if env is None else env
    reasons = []
    ci = [v for v in CI_ENV_VARS if (env.get(v) or "").strip()]
    if ci:
        reasons.append(f"live mode never runs in CI ({', '.join(ci)} set)")
    if (env.get("DEMO_MODE") or "") == "1":
        reasons.append("DEMO_MODE=1 blocks evaluation runs")
    missing = [k for k in REQUIRED_KEYS if not (env.get(k) or "").strip()]
    if missing:
        reasons.append(f"missing provider keys: {', '.join(missing)}")
    if max_requests is None or max_requests <= 0:
        reasons.append("--max-requests must be given and positive")
    if max_usd is None or max_usd <= 0:
        reasons.append("--max-usd must be given and positive")
    if suite not in LIVE_SUITES:
        reasons.append(f"suite {suite!r} has no live mode (live suites: {', '.join(LIVE_SUITES)})")
    return reasons


def check_live_allowed(suite: str, max_requests: Optional[int], max_usd: Optional[float],
                       env: Optional[Mapping[str, str]] = None) -> None:
    reasons = refusal_reasons(suite, max_requests, max_usd, env)
    if reasons:
        raise LiveRefused("; ".join(reasons))


@dataclass
class Budget:
    max_requests: int
    max_usd: float
    requests: int = 0
    usd_upper_bound: float = 0.0
    by_step: dict = field(default_factory=dict)

    def charge(self, step: str) -> None:
        cost = USD_CEILING_PER_REQUEST.get(step, max(USD_CEILING_PER_REQUEST.values()))
        if self.requests + 1 > self.max_requests:
            raise BudgetExceeded(f"max requests {self.max_requests} reached")
        if self.usd_upper_bound + cost > self.max_usd:
            raise BudgetExceeded(f"USD ceiling {self.max_usd} would be passed")
        self.requests += 1
        self.usd_upper_bound = round(self.usd_upper_bound + cost, 6)
        self.by_step[step] = self.by_step.get(step, 0) + 1


class _Budgeted:
    """Wraps a real client: every call is charged before it is made."""

    def __init__(self, inner: Any, budget: Budget, provider: str) -> None:
        self.inner, self.budget, self.provider = inner, budget, provider

    async def chat_json(self, step, *a, **k):
        self.budget.charge(f"{self.provider}.{step}")
        return await self.inner.chat_json(step, *a, **k)

    async def decisions(self, *a, **k):
        self.budget.charge(f"{self.provider}.decisions")
        return await self.inner.decisions(*a, **k)

    async def moderate(self, *a, **k):
        self.budget.charge(f"{self.provider}.moderation")
        return await self.inner.moderate(*a, **k)


async def run_live_detection(rows: list[dict], max_requests: int, max_usd: float) -> dict:
    """E2 ensemble on real detection rows with real providers, within the budget. NEVER RUN by the author."""
    check_live_allowed("detection", max_requests, max_usd)
    from app.config import get_settings
    from app.detection.decisions import decisions_verdict
    from app.detection.ensemble import combine, load_config
    from app.detection.evaluation import score_ensemble
    from app.detection.flag import cerebras_flag
    from app.detection.prefilter import prefilter
    from app.providers import build_clients
    from app.runtime import Runtime, set_runtime

    class _NullBus:
        async def emit(self, event):
            return event

    settings = get_settings()
    cerebras, openai_client = build_clients(settings)
    budget = Budget(max_requests=max_requests, max_usd=max_usd)
    set_runtime(Runtime(settings=settings, store=None, bus=_NullBus(), cerebras=_Budgeted(cerebras, budget, "cerebras"),
                        openai=_Budgeted(openai_client, budget, "openai")))
    cfg = load_config()
    scores, stopped = [], ""
    for i, row in enumerate(rows):
        text, y = row["vars"]["message"], row["vars"]["expected"] == "scam"
        window = [{"role": "scammer", "text": text}]
        try:
            cv = await cerebras_flag(window, f"live-eval-{i}")
            dv = await decisions_verdict(window, f"live-eval-{i}")
        except BudgetExceeded as e:
            stopped = str(e)
            break
        final = combine(cv, dv, prefilter(text)["score"], cfg)
        scores.append({"id": (row.get("metadata") or {}).get("id"), "y_scam": y, "e2": final.verdict,
                       "cerebras_ok": cv.available, "decisions_ok": dv.available})
    return {"mode": "live", "rows_scored": len(scores), "rows_available": len(rows), "stopped": stopped,
            "budget": {"requests": budget.requests, "usd_upper_bound": budget.usd_upper_bound,
                       "by_step": budget.by_step, "usd_note": "upper bound from USD_CEILING_PER_REQUEST, not billed cost"},
            "ensemble": score_ensemble(scores) if scores else None,
            "model_ids": {"flag": settings.flag_model, "decisions": settings.decisions_model}}
