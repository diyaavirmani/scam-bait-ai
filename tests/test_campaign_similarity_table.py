"""docs/foundation/AUTOMATED_CALLS.md section 3: the similarity table is the output of
scripts/campaign_similarity_table.py on the committed calibration texts, and JOIN_THRESHOLD separates them."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from app.campaigns import JOIN_THRESHOLD

ROOT = Path(__file__).resolve().parent.parent


def _script():
    spec = importlib.util.spec_from_file_location("campaign_similarity_table",
                                                  ROOT / "scripts" / "campaign_similarity_table.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_doc_table_is_the_script_output():
    mod = _script()
    m = mod.measure()
    assert mod.table(m) in (ROOT / "docs" / "foundation" / "AUTOMATED_CALLS.md").read_text(encoding="utf-8")
    same = dict(m["rows"][:6])  # copies and variants of one announcement
    assert min(same.values()) >= JOIN_THRESHOLD > m["cross_max"][0]
