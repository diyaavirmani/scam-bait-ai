"""Retired Decisions fixture writer. Historical fixtures remain read-only."""

if __name__ == "__main__":
    raise SystemExit(
        "No requests made or fixtures written. Use python scripts/check_environment.py --providers "
        "for authenticated model listings. Run python -m evals.provider_probe for an offline plan. "
        "Live inference requires approval, --live, --max-requests and --max-usd."
    )
