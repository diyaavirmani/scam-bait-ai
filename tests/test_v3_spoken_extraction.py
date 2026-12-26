"""Defect 9: identifiers spoken as words, read without guessing (app/extraction/spoken.py) and returned by extract()."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from app.extraction import extract
from app.extraction.spoken import analyse_message, analyse_transcript, score_spoken

A = "+919876543210"  # the placeholder number every row below uses
GOLD = Path(__file__).resolve().parent.parent / "testset" / "extraction_spoken_gold.jsonl"


def read(text):
    return [(c.kind, c.value, c.status, c.method) for c in analyse_message(text, 1)]


def spoken(text):
    return [(c.kind, c.value) for c in extract(text) if c.source == "spoken"]


@pytest.mark.parametrize("text,method", [
    ("Sir my number is nine eight seven six five four three two one zero, call me.", "spoken_digits_en"),
    ("Mera number nau aath saat chhe paanch chaar teen do ek shunya hai ji.", "spoken_digits_hi"),
    ("मेरा नंबर नौ आठ सात छह पांच चार तीन दो एक शून्य है।", "spoken_digits_hi"),
    ("नंबर लिखिए नौ आठ सात छः पाँच चार तीन दो एक शून्य", "spoken_digits_hi"),
    ("Number note karo, nine eight saat chhe five four teen do one zero.", "mixed"),
    ("Call our desk on 98 76 54 32 10 before 6 pm.", "spaced_digits"),
    ("Number is nine eight 76 54 three two 10.", "mixed"),
    ("Dial plus nine one nine eight seven six five four three two one zero.", "spoken_digits_en"),
])
def test_number_spoken_as_words_is_normalised(text, method):
    assert read(text) == [("phone", A, "normalised", method)]
    assert spoken(text) == [("phone", A)]


def test_double_and_triple():
    assert read("WhatsApp nine double zero triple zero double zero zero one only.")[0][:3] == (
        "phone", "+919000000001", "normalised")


def test_span_and_excerpt_point_at_the_spoken_words():
    text = "Sir my number is nine eight seven six five four three two one zero, call me."
    c = analyse_message(text, 7)[0]
    assert c.message_ids == [7] and text[c.span[0]:c.span[1]] == "nine eight seven six five four three two one zero"
    assert "nine eight seven" in c.excerpt and c.form == "spoken_digits_en"


@pytest.mark.parametrize("text", [
    "Note it, nine eight seven six five four three two one zero, I repeat, nine eight seven six five four three two "
    "one zero.",
    "nine eight seven six five four three two one zero, nine eight seven six five four three two one zero",
    "My number is nine eight seven, nine eight seven six five four three two one zero.",
])
def test_repeated_number_is_one_candidate(text):
    got = analyse_message(text, 1)
    assert [(c.kind, c.value, c.status) for c in got] == [("phone", A, "normalised")]


def test_repeated_group_that_needs_dropping_is_only_unverified():
    got = read("Number nine eight, seven six, seven six, five four three two one zero.")
    assert got == [("phone", A, "unverified", "spoken_digits_en")]


@pytest.mark.parametrize("text", [
    "Call nine eight seven six five four three two one.",  # nine digits
    "nine eight seven six five",
    "Your OTP is four eight two nine one three.",
    "Hi, kal meeting 4 baje hai na?",
    "Minimum investment only 10,000 rupees.",
    "one two three four five six seven eight nine ten",
])
def test_incomplete_or_non_phone_digits_give_no_candidate(text):
    assert read(text) == [] and spoken(text) == []


@pytest.mark.parametrize("text", [
    "Call 0871-872-9755 to claim your prize.",  # a UK premium number, not an Indian mobile
    "FREEPHONE 0808 145 4742 between 8am and 8pm.",
])
def test_grouped_digits_with_a_leading_zero_are_not_a_phone(text):
    assert read(text) == [] and spoken(text) == []


def test_grouped_digits_after_an_account_cue_are_an_unverified_account_not_a_phone():
    assert read("Transfer the fee to account 6580-2910-77 today.") == [
        ("bank_account", "6580291077", "unverified", "spaced_digits")]
    # validate() keeps its rule that an account which also reads as a mobile is dropped, so extract() adds nothing
    assert spoken("Transfer the fee to account 6580-2910-77 today.") == []


def test_digits_are_never_joined_across_messages():
    msgs = [{"id": 1, "role": "scammer", "text": "My number is nine eight seven six five."},
            {"id": 2, "role": "scammer", "text": "four three two one zero."}]
    assert analyse_transcript(msgs) == []


def test_ambiguous_hindi_word_after_an_english_number_is_not_a_digit():
    assert read("nine eight seven six five four three two one zero, do it fast.")[0][:3] == ("phone", A, "normalised")
    assert read("nine eight seven six five four three two one zero oh")[0][:3] == ("phone", A, "unverified")


def test_correction_not_five_it_is_six():
    got = analyse_message("Call nine eight seven six five four three two one zero. No no, not five, it is six.", 3)
    by = {c.value: c for c in got}
    assert by[A].status == "rejected" and by[A].superseded_by == "+919876643210"
    new = by["+919876643210"]
    assert new.status == "corrected" and new.method == "correction" and new.form == "spoken_digits_en"
    assert [(h.previous, h.new, h.message_id, h.how) for h in new.history] == [
        (A, "+919876643210", 3, "digit_replaced")]
    assert spoken("Call nine eight seven six five four three two one zero. No no, not five, it is six.") == [
        ("phone", "+919876643210")]


def test_correction_in_a_later_message_keeps_history_and_both_messages():
    msgs = [{"id": 10, "role": "scammer", "text": "My number is nine eight seven six five four three two one zero."},
            {"id": 11, "role": "persona", "text": "Sorry, say again?"},
            {"id": 12, "role": "scammer", "text": "Sorry, last digit is four."}]
    by = {c.value: c for c in analyse_transcript(msgs)}
    new = by["+919876543214"]
    assert by[A].status == "rejected" and new.status == "corrected"
    assert new.message_ids == [10, 12] and new.history[0].message_id == 12 and new.history[0].how == "position"
    assert msgs[0]["text"][new.span[0]:new.span[1]].startswith("nine eight")


def test_galat_bola_restatement_wins():
    msgs = [{"id": 1, "role": "scammer", "text": "Number nau aath saat chhe paanch chaar teen do ek shunya."},
            {"id": 2, "role": "scammer", "text": "Galat bola, nau aath saat chhe paanch chaar teen do ek chaar."}]
    by = {c.value: c for c in analyse_transcript(msgs)}
    assert by[A].status == "rejected"
    assert by["+919876543214"].status == "corrected"
    assert [(h.previous, h.new, h.how) for h in by["+919876543214"].history] == [(A, "+919876543214", "restated")]


def test_written_number_corrected_in_words_drops_the_written_value_from_extract():
    out = [(c.kind, c.value, c.source) for c in extract("Call 90000 00001, sorry, last digit is two.")]
    assert out == [("phone", "+919000000002", "spoken")]


@pytest.mark.parametrize("text,why", [
    ("nine eight seven six five five four three two one, not five, six.", "appears 2 times"),
    ("nine eight seven six five four three two one zero, galat, wait", "could not be read"),
])
def test_correction_that_cannot_be_applied_leaves_only_an_unverified_value(text, why):
    got = analyse_message(text, 1)
    assert len(got) == 1 and got[0].status == "unverified" and why in got[0].reason and got[0].doubted


def test_apology_is_not_a_correction():
    got = read("Call 98765 43210. Sorry for the delay. WhatsApp me on nine zero zero zero zero zero zero zero zero one.")
    assert [(k, v, s) for k, v, s, _m in got] == [("phone", A, "observed"), ("phone", "+919000000001", "normalised")]


@pytest.mark.parametrize("text,kind,value", [
    ("Mail the documents to kyc dot desk at the rate example dot com today.", "email", "kyc.desk@example.com"),
    ("Write to support underscore team at the rate fake-bank dot example.", "email", "support_team@fake-bank.example"),
    ("Payment karo demo dot payee at the rate okaxis par.", "upi", "demo.payee@okaxis"),
    ("Pay on UPI fakeinvest dot demo at okaxis", "upi", "fakeinvest.demo@okaxis"),
    ("Visit www dot fake-kyc dot example slash login and fill the form.", "url", "www.fake-kyc.example/login"),
    ("मेरा ईमेल demo.user एट द रेट example डॉट com है", "email", "demo.user@example.com"),
])
def test_spoken_punctuation(text, kind, value):
    assert read(text) == [(kind, value, "normalised", "spoken_punctuation")]
    assert spoken(text) == [(kind, value)]


@pytest.mark.parametrize("text", [
    "Call me at 5pm if any doubt.", "Send it to rahul at the rate gmail.", "Like the dot com bubble, this is huge.",
    "Update KYC at sbi-kyc-update.in today.", "I am at okaxis office", "Interest at the rate of twelve percent.",
])
def test_ordinary_words_are_not_addresses(text):
    assert spoken(text) == []


def test_doubtful_addresses_are_unverified_never_confirmed():
    assert read("UPI id is demo dot collect at the rate okdemo.") == [
        ("upi", "demo.collect@okdemo", "unverified", "spoken_punctuation")]
    assert read("send to rahul sharma at the rate okaxis") == [
        ("upi", "sharma@okaxis", "unverified", "spoken_punctuation")]
    assert read("Account number five zero two zero zero zero one two three four five six.") == [
        ("bank_account", "502000123456", "unverified", "spoken_digits_en")]


def test_spoken_secret_near_a_candidate_is_masked_in_the_excerpt():
    text = "my OTP is four eight two nine one three and my number is nine eight seven six five four three two one zero"
    c = analyse_message(text, 1)[0]
    assert c.value == A and "four eight two" not in c.excerpt and "[redacted]" in c.excerpt


def test_persona_lines_are_never_read():
    msgs = [{"id": 1, "role": "scammer", "text": "What is your number madam?"},
            {"id": 2, "role": "persona", "text": "nine eight seven six five four three two one zero"}]
    assert analyse_transcript(msgs) == []


@pytest.mark.parametrize("text", ["one " * 2000, "one, " * 1000, "nine eight " * 600, "at the rate dot " * 400,
                                  "a dot " * 1000, "double " * 2000, "not five, six " * 400, "nau " * 2000,
                                  "नौ " * 2000, "1 " * 20000])
def test_timing_adversarial_spoken_input(text):
    t = time.perf_counter()
    extract(text + " unique")  # unique: the per-message cache must not hide the cost
    assert time.perf_counter() - t < 0.25


def _gold():
    return [json.loads(line) for line in GOLD.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_gold_file_is_synthetic_and_well_formed():
    rows = _gold()
    assert len(rows) >= 30 and len({r["id"] for r in rows}) == len(rows)
    for r in rows:
        assert r["synthetic"] is True and r["language"] and r["transcript"] and "expected" in r
        for e in r["expected"]:
            assert e["status"] in ("observed", "normalised", "corrected", "unverified", "rejected")
            if e["kind"] in ("email", "url", "apk"):
                host = e["value"].split("@")[-1].split("/")[0]
                assert host.endswith((".example", "example.com")), e  # reserved names only


def test_gold_score():
    score = score_spoken(_gold())
    assert score["precision"] == 1.0 and score["recall"] == 1.0 and score["unsupported_rate"] == 0.0
    assert score["grounded_rate"] == 1.0 and score["correction_accuracy"] == 1.0 and score["exact"] >= 0.95


def test_gold_methods_where_stated():
    for r in _gold():
        got = {(c.kind, c.value): c for c in analyse_transcript(r["transcript"])}
        for e in r["expected"]:
            if e.get("method"):
                assert got[(e["kind"], e["value"])].method == e["method"], r["id"]
