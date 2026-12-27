"""Retired multi-service probe. Running this script must never open a billable voice session."""

if __name__ == "__main__":
    raise SystemExit(
        "No requests made. Run python scripts/check_environment.py --providers for authenticated "
        "model listings, or use --telegram for bot identity. Use python -m evals.run --suite verification "
        "to preview the guarded synthetic evaluation. Voice inference requires separate authorization."
    )
