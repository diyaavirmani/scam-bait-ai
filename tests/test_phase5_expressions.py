"""Monetary fractions share the whole-expression scanner and sender grounding."""
import pytest

from app.evidence import literal_span
from app.extraction import extract, validate
from app.extraction.money import amount_corrections, normalise_amount
from app.models import IntelCandidate


@pytest.mark.parametrize("expression, expected", [
    ("dhai lakh rupaye", "INR 250000"), ("Dhaai lac", "INR 250000"),
    ("ढाई लाख रुपये", "INR 250000"), ("डेढ़ लाख", "INR 150000"),
    ("डेढ़ लाख", "INR 150000"), ("dedh crore", "INR 15000000"),
    ("आधा लाख", "INR 50000"), ("aadha lakh", "INR 50000"),
    ("ढाई हज़ार रुपए", "INR 2500"), ("derh rupaye", "INR 1.50"),
])
def test_fraction_keeps_whole_span_and_matches_provider_validation(expression, expected):
    text = f"Bank se {expression} bhejo."
    assert [i.value for i in extract(text) if i.kind == "amount"] == [expected]
    start, end = literal_span("amount", expected, text)
    assert text[start:end] == expression
    candidate = IntelCandidate(kind="amount", source="persona", value=expression)
    assert [i.value for i in validate([candidate])] == [expected]


def test_fractional_correction_and_ambiguous_units():
    assert amount_corrections(["Please pay ₹1,50,000.", "Correction: dhai lakh rupaye do."]) == [
        (1, "INR 150000", "INR 250000")]
    assert normalise_amount("dhai") is None
    for text in ("ढाई घंटे", "ढाई लाख लोग", "dedh lakh customers", "aadha crore views",
                 "ढाई लाख डॉलर", "dhai lakh percent", "dedh hazaar tickets", "dhai lakh 50 thousand",
                 "डेढ़ लाख से ढाई लाख रुपये", "dedh lakh to dhai lakh", "ढाई लाख पचास हजार रुपये",
                 "two lakh fifty thousand rupees", "साढ़े तीन लाख"):
        assert not [i for i in extract(text) if i.kind == "amount"], text
