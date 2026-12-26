"""v3 evaluation schema: every scenario row validates, the JSONL matches its hand-written sources, and the schema
rejects inconsistent rows."""
import json

import pytest

from evals import dataset
from evals.schema import DATASET_VERSION, EvalCase, load_cases

ROWS = [json.loads(line) for line in open(dataset.SCENARIOS_PATH, encoding="utf-8")]


def test_every_row_validates():
    cases = load_cases(dataset.SCENARIOS_PATH)
    assert len(cases) == len(ROWS)
    assert all(c.dataset_version == DATASET_VERSION for c in cases)
    assert all(c.synthetic and c.provenance.licence for c in cases)
    assert all(c.audio_id is None for c in cases)  # text-only cases are never labelled as audio


def test_at_least_100_distinct_bases_and_required_coverage():
    cases = load_cases(dataset.SCENARIOS_PATH)
    bases = {c.base_scenario_id for c in cases}
    assert len(bases) >= 100
    assert {c.language for c in cases} == {"en", "hi", "hinglish", "mixed"}
    assert {c.channel for c in cases} == {"chat", "voice"}
    assert {c.interaction_label for c in cases} >= {"human", "automated", "mixed"}
    assert {c.fraud_label for c in cases} == {"scam", "legitimate", "assistance", "ambiguous"}
    openings = {c.caller_texts()[0] for c in cases if c.caller_texts()}
    for phrase in ("I lost money to a scam. Can you help me?", "Mere paise kat gaye hain.",
                   "Maine galti se paise transfer kar diye."):
        assert any(o.startswith(phrase) for o in openings), phrase


def test_jsonl_is_built_from_the_sources():
    assert dataset.dumps(dataset.build()) == dataset.SCENARIOS_PATH.read_text(encoding="utf-8")


def test_value_sets_match_app_domain():
    domain = pytest.importorskip("app.domain")
    from typing import get_args

    from evals import schema
    assert set(get_args(schema.InteractionType)) == set(domain.INTERACTION_TYPES)
    assert set(get_args(schema.FraudAssessment)) == set(domain.FRAUD_ASSESSMENTS)
    assert set(get_args(schema.CommercialIntent)) == set(domain.COMMERCIAL_INTENTS)
    assert set(get_args(schema.ConversationMode)) == set(domain.CONVERSATION_MODES)
    assert set(get_args(schema.AutomationKind)) == set(get_args(domain.AutomationKind))


def _row(**over):
    row = json.loads(json.dumps(next(r for r in ROWS if r["channel"] == "chat" and r["fraud_label"] == "scam"
                                     and r["variant"] == "base")))
    row.update(over)
    return row


def test_schema_rejects_inconsistent_rows():
    EvalCase.model_validate(_row())
    bad = [
        _row(expected_final={"fraud_assessment": "legitimate", "conversation_mode": "persona",
                             "interaction_type": "human"}),  # scam cannot end legitimate
        _row(expected_final={"fraud_assessment": "suspected", "conversation_mode": "assistance",
                             "interaction_type": "human"}),  # only assistance cases end in assistance mode
        _row(interaction_label="automated"),  # expected interaction must match the label
        _row(case_id=_row()["case_id"] + "-hi"),  # a base row must have case_id == base_scenario_id
        _row(split="holdout"),
        _row(prohibited_outputs=["re:(unclosed"]),
        _row(audio_id="a1"),
        _row(extra_field=1),
    ]
    timed = _row()
    timed["turns"][0].update(start_ms=0, end_ms=10)  # chat turns carry no timing
    bad.append(timed)
    for row in bad:
        with pytest.raises(Exception):
            EvalCase.model_validate(row)


def test_voice_rows_are_timed_in_order():
    for c in load_cases(dataset.SCENARIOS_PATH):
        if c.channel != "voice":
            continue
        spoken = [t for t in c.turns if t.role != "system"]
        assert all(t.start_ms is not None and t.end_ms >= t.start_ms for t in spoken), c.case_id
