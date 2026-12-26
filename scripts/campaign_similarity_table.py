"""The campaign similarity table in docs/foundation/AUTOMATED_CALLS.md (section 3), recomputed from the calibration
texts committed in the test fixtures (tests/test_v3_campaigns.py, tests/test_v3_automation.py). Offline, no model
calls, no database.

Each score is what app.campaigns.match_case computes for a case against a one-member group: the inbound text
normalised by app.campaigns.normalise_tokens, then app.campaigns._compare (TF-IDF word and character n-grams, IDF
over the two documents, 0.5 * word cosine + 0.5 * character cosine). Two rows use texts derived from the fixtures:
the loan announcement followed by the agent's lines, and its first half.

  .venv/bin/python scripts/campaign_similarity_table.py           # prints the Markdown table
"""
from __future__ import annotations

import importlib.util
import itertools
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.campaigns import JOIN_THRESHOLD, MAX_CASE_CHARS, _compare, normalise_tokens  # noqa: E402


def _fixtures(name: str):
    spec = importlib.util.spec_from_file_location(f"_calibration_{name}", ROOT / "tests" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def calibration_texts() -> dict[str, tuple[str, list[str]]]:
    """name -> (family, inbound messages). The family says which texts are one announcement."""
    g, a = _fixtures("test_v3_campaigns"), _fixtures("test_v3_automation")
    words = g.LOAN_A.split()
    return {
        "LOAN_A": ("loan", [g.LOAN_A]), "LOAN_B": ("loan", [g.LOAN_B]), "LOAN_ASR": ("loan", [g.LOAN_ASR]),
        "LOAN": ("loan", [a.LOAN]), "LOAN_HINGLISH": ("loan", [a.LOAN_HINGLISH]),
        "LOAN_A+AGENT": ("loan", [g.LOAN_A] + [t.text for t in a.AGENT]),
        "LOAN_A_HALF": ("loan", [" ".join(words[:len(words) // 2])]),
        "DELIVERY": ("delivery", [g.DELIVERY]), "DELIVERY_EN": ("delivery", [a.DELIVERY_EN]),
        "DELIVERY_HINGLISH": ("delivery", [a.DELIVERY_HINGLISH]),
        "BANK_ALERT_EN": ("bank_alert", [a.BANK_ALERT_EN]), "BANK_ALERT_HINDI": ("bank_alert", [a.BANK_ALERT_HINDI]),
        "PROPERTY": ("property", [a.PROPERTY]), "CREDIT_CARD": ("credit_card", [a.CREDIT_CARD]),
        "IVR_MENU": ("ivr", [a.IVR_MENU]), "HUMAN_CHAT": ("job_chat", list(g.HUMAN_CHAT)),
    }


def score(case: list[str], member: list[str]) -> float:
    """Similarity of a case to a group whose only member has the texts in member (as match_case scores it)."""
    tokens = [normalise_tokens("\n".join(t)[:MAX_CASE_CHARS]) for t in (case, member)]
    return _compare(tokens[0], {"group": [tokens[1]]})["score"]


PAIRS = (
    ("Same loan announcement, different amounts, phone numbers, URLs", "LOAN_B", "LOAN_A"),
    ("Same delivery template, different tracking numbers", "DELIVERY_EN", "DELIVERY"),
    ("Loan announcement as ASR text (no punctuation, \"press one\")", "LOAN_ASR", "LOAN_A"),
    ("Loan announcement reworded (no URL or number, \"lowest interest rate\")", "LOAN", "LOAN_A"),
    ("Loan announcement followed by an agent's live talk", "LOAN_A+AGENT", "LOAN_A"),
    ("Loan announcement cut off half way", "LOAN_A_HALF", "LOAN_A"),
    ("English and Hinglish loan announcements", "LOAN_HINGLISH", "LOAN"),
    ("Delivery notification and loan announcement", "DELIVERY", "LOAN_A"),
)


def measure() -> dict:
    texts = calibration_texts()
    rows = [(label, score(texts[c][1], texts[m][1])) for label, c, m in PAIRS]
    cross = [(score(texts[x][1], texts[y][1]), x, y) for x, y in itertools.combinations(texts, 2)
             if texts[x][0] != texts[y][0]]
    top, x, y = max(cross)
    return {"rows": rows, "texts": len(texts), "cross_pairs": len(cross), "cross_max": (top, x, y)}


def table(m: dict | None = None) -> str:
    m = m or measure()
    top, x, y = m["cross_max"]
    lines = ["| Pair | Score |", "|---|---|"]
    lines += [f"| {label} | {s:.2f} |" for label, s in m["rows"]]
    lines.append(f"| Highest of the {m['cross_pairs']} pairs of different announcements among the {m['texts']} "
                 f"calibration texts ({x} and {y}) | {top:.2f} |")
    return "\n".join(lines)


def main() -> int:
    m = measure()
    print(table(m))
    print(f"\nJOIN_THRESHOLD = {JOIN_THRESHOLD}; highest score between different announcements: "
          f"{m['cross_max'][0]:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
