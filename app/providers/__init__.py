"""Model providers. Track A, commit 4."""
PRIORITY_PERSONA = 0  # served first
PRIORITY_LIVE = 1  # detection flag, call batches
PRIORITY_BACKGROUND = 2  # reports, re-checks, evals


class ProviderError(Exception):
    """kind: rate_limit_quota (hourly/daily bucket: stop), outage (5xx/timeout after retries), bad_output, unavailable."""

    def __init__(self, kind: str, message: str = "") -> None:
        super().__init__(f"{kind}: {message}")
        self.kind = kind


def status_error(operation: str, status: int) -> ProviderError:
    if status in (401, 403, 404):
        kind = "unavailable"
    elif status == 429:
        kind = "rate_limit"
    elif 400 <= status < 500 and status not in (408, 409):
        kind = "bad_request"
    else:
        kind = "outage"
    return ProviderError(kind, f"{operation}: HTTP {status}")


def build_clients(settings, http_client=None):
    """(CerebrasClient, OpenAIClient) for the Runtime. One pooled client each (F-02)."""
    from app.providers.cerebras import CerebrasClient
    from app.providers.openai_client import OpenAIClient
    return CerebrasClient(settings, http_client=http_client), OpenAIClient(settings, http_client=http_client)
