"""Thin wrapper for the v3 evaluation harness: python scripts/eval_v3.py [args] is python -m evals.run [args].

  .venv/bin/python scripts/eval_v3.py --suite offline --out out/evals
See docs/foundation/EVALUATION.md.
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from evals.run import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
