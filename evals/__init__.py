"""ScamBait AI evaluation harness (v3). Offline by default: fake providers, no network, no API keys.

Entry point: python -m evals.run --suite offline [--out out/evals]. Methodology: docs/foundation/EVALUATION.md.
Nothing in this package imports app.* at module import time, so --app-root can point the harness at another
checkout (the --git-ref request-count comparison relies on that).
"""
