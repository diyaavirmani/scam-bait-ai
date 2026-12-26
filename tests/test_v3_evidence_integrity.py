"""Section 14, evidence integrity: one record per identifier in exactly one category, traceable to case, message and
characters; corrections keep their history; unverified, retracted and rejected values never fill suspect fields or
link networks; assistance cases have no suspects; exports stay correct for multilingual, empty and long cases and
when the report model failed. Real orchestrator, store, bus, networks and export; only model calls are faked."""
from __future__ import annotations

import csv
import io
import json
import re
import zlib
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

import app.detection.ensemble as ensemble
import app.networks as networks
import app.orchestrator as orch
import app.report as report
import app.web as web
import app.web.export as export
from app.config import Settings
from app.events import Bus
from app.evidence import (CATEGORIES, HASH_NOTE, build_records, list_evidence_reviews, review_evidence)
from app.models import Event, FinalVerdict
from app.persona.memory import memory
from app.runtime import Runtime, set_runtime
from app.store import Store
from test_a2_fakes import FakeCerebras, FakeOpenAI

A = "+919876543210"
SPOKEN_A = "nine eight seven six five four three two one zero"
HINDI_NAME = "राहुल शर्मा"


def quiet(step, kw):
    return {"reply": "Ji, ek minute.", "intel": [], "summary": "", "still_scam": True, "confidence": 0.8}


@pytest.fixture
async def env(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPORT_DIR", str(tmp_path / "exports"))
    monkeypatch.chdir(tmp_path)
    orch.reset_state()
    memory._cases.clear()
    networks._last_sent.clear()
    verdicts: dict[str, str] = {}

    async def fake_detect(window, case_id, on_fast=None):
        v = verdicts.get(case_id, "scam")
        return FinalVerdict(verdict=v, stage="final", p_cerebras=0.95 if v == "scam" else 0.03,
                            scam_type="kyc_phishing" if v == "scam" else "not_a_scam", decided_by="cerebras")

    async def no_report(case_id):
        return {}

    monkeypatch.setattr(ensemble, "detect_opening", fake_detect)
    monkeypatch.setattr(report, "write_case_report", no_report)
    store = Store(str(tmp_path / "v3e.db"))
    await store.init()
    holder = {"handler": quiet}
    rt = Runtime(settings=Settings(public_base_url=""), store=store, bus=Bus(store),
                 cerebras=FakeCerebras(lambda step, kw: holder["handler"](step, kw)), openai=FakeOpenAI())
    set_runtime(rt)
    a = FastAPI()
    a.include_router(web.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=a), base_url="http://test") as client:
        yield rt, client, verdicts, holder
    await store.close()


def persona_with(*items):
    def handler(step, kw):
        return {"reply": "Sorry, who is this?", "intel": [{"kind": k, "value": v} for k, v in items], "summary": "",
                "still_scam": True, "confidence": 0.8}
    return handler


async def chat(rt, ext, *texts):
    case = await rt.store.new_case("telegram", ext)
    for t in texts:
        await orch.handle_message(case["id"], "telegram", t)
    return case["id"]


async def csv_rows(client, cid):
    r = await client.get(f"/api/v1/cases/{cid}/export.csv")
    assert r.status_code == 200
    return list(csv.DictReader(io.StringIO(r.content.decode("utf-8"))))


def by_value(rows):
    return {r["intel_value"]: r for r in rows}


# ---------- categories, provenance, history ----------
async def test_every_identifier_is_one_record_in_one_category_with_its_source(env):
    rt, client, _verdicts, holder = env
    holder["handler"] = persona_with(("name", "Vikram Rao"), ("email", "invented.person@example.com"))
    cid = await chat(rt, "tg:r1",
                     "I am officer Vikram Rao. Pay the fine to UPI fine.desk@okaxis today.",
                     f"For help call me on {SPOKEN_A}.",
                     "Sorry, last digit is four.")
    pack = await export.build_pack(cid)
    recs = {(r["kind"], r["norm"]): r for r in pack["records"]}
    msgs = {m["id"]: m["text"] for m in pack["messages"]}
    assert {r["category"] for r in pack["records"]} <= set(CATEGORIES)

    upi = recs[("upi", "fine.desk@okaxis")]
    assert upi["category"] == "observed" and upi["method"] == "literal" and upi["suspect"]
    src = upi["sources"][0]
    assert src["case_id"] == cid and msgs[src["message_id"]][src["span"][0]:src["span"][1]] == "fine.desk@okaxis"

    name = recs[("name", "vikram rao")]
    assert name["category"] == "supported_by_transcript" and name["reported_by"] == ["persona"]

    email = recs[("email", "invented.person@example.com")]
    assert email["category"] == "unverified" and not email["sources"] and not email["suspect"]

    old, new = recs[("phone", "9876543210")], recs[("phone", "9876543214")]
    assert old["category"] == "rejected" and old["superseded_by"] == "+919876543214" and not old["suspect"]
    assert new["category"] == "corrected" and new["suspect"] and new["role"] == "contact"
    assert [(h["previous"], h["new"]) for h in new["history"]] == [(A, "+919876543214")]
    spoken_src = new["sources"][0]
    assert msgs[spoken_src["message_id"]][spoken_src["span"][0]:spoken_src["span"][1]] == SPOKEN_A
    assert [s["message_id"] for s in new["sources"]] == [old["sources"][0]["message_id"],
                                                         new["history"][0]["message_id"]]

    rows = by_value(await csv_rows(client, cid))
    assert rows[A]["evidence_category"] == "rejected" and "corrected this to +919876543214" in rows[A]["evidence_note"]
    assert re.fullmatch(rf"message \d+: \{A} -> \+919876543214", rows["+919876543214"]["evidence_history"])
    assert f"case {cid} message" in rows["+919876543214"]["evidence_reference"]
    assert rows["+919876543214"]["intel_source"] == "transcript"
    assert rows[A]["suspect_mobile"] == "+919876543214"  # the corrected value only
    assert rows["invented.person@example.com"]["intel_support"] == "model_only"


async def test_duplicates_are_one_record_with_sources_merged(env):
    rt, _client, _verdicts, _holder = env
    cid = await chat(rt, "tg:r2", "Call 98765 43210 now.", f"Again, {SPOKEN_A}.",
                     "Open https://pay-desk.example/claim?t=1", "Or https://pay-desk.example/claim?t=2")
    recs = (await export.build_pack(cid))["records"]
    phones = [r for r in recs if r["kind"] == "phone"]
    urls = [r for r in recs if r["kind"] == "url"]
    assert len(phones) == 1 and phones[0]["category"] == "observed"
    assert len(urls) == 1 and urls[0]["values"] == ["https://pay-desk.example/claim?t=1",
                                                    "https://pay-desk.example/claim?t=2"]
    again = build_records(*(await _pack_inputs(rt, cid)))
    assert [(r["kind"], r["norm"], r["category"]) for r in again] == [(r["kind"], r["norm"], r["category"])
                                                                       for r in recs]  # deterministic


async def _pack_inputs(rt, cid):
    from app.web.api import intel_with_source
    case = await rt.store.get_case(cid)
    events = await rt.store.events_for_case(cid)
    intel = intel_with_source(await rt.store.list_intel(cid), events)
    return case, await rt.store.list_messages(cid), intel, await list_evidence_reviews(rt.store, cid)


# ---------- unverified, retracted, assistance: never suspects, never links ----------
async def test_unverified_suggestions_never_link_or_fill_suspect_fields(env):
    rt, client, _verdicts, holder = env
    holder["handler"] = persona_with(("email", "invented.person@example.com"))
    cids = [await chat(rt, f"tg:u{i}", "Transfer to account number five zero two zero zero zero one two three four "
                                       "five six today.") for i in range(2)]
    rows_net = await rt.store.network_rows()
    assert not [r for r in rows_net if r["kind"] in ("bank_account", "email")]
    assert await networks.compute_networks(rt.store) == []
    for cid in cids:
        rows = await csv_rows(client, cid)
        assert all(r["suspect_bank_account"] == "" and r["suspect_email"] == "" for r in rows)
        cats = {r["intel_kind"]: (r["evidence_category"], r["intel_support"]) for r in rows}
        assert cats["bank_account"] == ("unverified", "unverified_reading")
        assert cats["email"] == ("unverified", "model_only")


async def test_assistance_case_has_no_suspect_records_and_never_links(env):
    """Leak found: a victim who first forwards the scam message (detected as a scam) and then reports the loss kept
    the scam verdict, so the forwarded UPI linked the victim's case into a scammer network and the export listed
    suspect fields for the victim. A loss claim on a case already suspected of fraud is now disputed rather than
    taken as a victim report (a scammer could otherwise switch fraud handling off): the verdict drops to unknown
    (needs_review), so there is still no suspect field and no network link, and a reviewer decides."""
    rt, client, _verdicts, _holder = env
    scam = await chat(rt, "tg:a1", "Pay the KYC fee to UPI collect.fee@okaxis now.")
    victim = await chat(rt, "tg:a2", "Got this: pay the KYC fee to UPI collect.fee@okaxis now.",
                        "I have been scammed, I lost Rs 5000 to them. Please help.")
    case = await rt.store.get_case(victim)
    assert case["verdict"] == "unknown" and case["fraud_assessment"] == "needs_review"
    assert case["victim_report"] == 0 and case["conversation_mode"] == "neutral"  # disputed, persona paused

    async def not_a_suspect():
        nets = await networks.compute_networks(rt.store)
        assert all(victim not in n["case_ids"] for n in nets)
        rows = await csv_rows(client, victim)
        assert rows and all(r["suspect_upi"] == "" and r["network_id"] == "" for r in rows)
        assert "not a suspect report" in rows[0]["incident_details"]
        pack = await export.build_pack(victim)
        assert not pack["suspect"] and not any(r["suspect"] for r in pack["records"])
        manifest = (await client.get(f"/api/v1/cases/{victim}/evidence-package")).json()
        assert manifest["suspect_report"] is False
        assert (await client.get(f"/api/v1/cases/{victim}/export.pdf")).status_code == 200
    await not_a_suspect()
    # the reviewer sees a victim who forwarded a scam: not a scam by this sender
    await orch.apply_review(victim, "not_scam", "victim forwarded the scam message", "analyst")
    case = await rt.store.get_case(victim)
    assert case["verdict"] == "not_scam" and case["conversation_mode"] == "closed"
    await not_a_suspect()
    assert (await export.build_pack(scam))["suspect"]


async def test_legitimate_case_has_no_suspect_records(env):
    rt, client, verdicts, _holder = env
    case = await rt.store.new_case("telegram", "tg:l1")
    verdicts[case["id"]] = "not_scam"
    await orch.handle_message(case["id"], "telegram", f"Hi, it is Asha from the clinic, call {SPOKEN_A} to confirm.")
    pack = await export.build_pack(case["id"])
    assert pack["records"] and not any(r["suspect"] for r in pack["records"])
    assert all(r["suspect_mobile"] == "" for r in await csv_rows(client, case["id"]))


async def test_value_the_sender_retracted_never_links_cases(env):
    """Leak found: a number the sender corrected ("sorry, last digit is 4") was already stored as written, so it
    linked the case to an unrelated case that holds the uncorrected number."""
    rt, client, _verdicts, _holder = env
    corrected = await chat(rt, "tg:c1", "Call 98765 43210 for the refund.", "Sorry, last digit is 4.")
    other = await chat(rt, "tg:c2", "Call 98765 43210 for the refund.")
    stored = {i["value"]: i["grounded"] for i in await rt.store.list_intel(corrected)}
    assert stored == {A: 1}  # the live pipeline stored the first value before the correction arrived
    nets = await networks.compute_networks(rt.store)
    assert all(corrected not in n["case_ids"] for n in nets) and all(other not in n["case_ids"] for n in nets)
    rows = by_value(await csv_rows(client, corrected))
    assert rows[A]["evidence_category"] == "rejected" and rows[A]["suspect_mobile"] == "+919876543214"


async def test_reviewer_decisions_on_single_identifiers(env):
    rt, client, _verdicts, _holder = env
    a = await chat(rt, "tg:v1", "Pay to UPI shared.desk@okaxis",
                   "Transfer to account number five zero two zero zero zero one two three four five six.")
    b = await chat(rt, "tg:v2", "Pay to UPI shared.desk@okaxis")
    assert len(await networks.compute_networks(rt.store)) == 1
    await review_evidence(rt.store, a, "upi", "Shared.Desk@OKAXIS", "rejected", reviewer="analyst", note="typo")
    await review_evidence(rt.store, a, "bank_account", "502000123456", "confirmed", reviewer="analyst")
    assert await networks.compute_networks(rt.store) == []  # a rejected value links nothing
    rows = by_value(await csv_rows(client, a))
    assert rows["shared.desk@okaxis"]["evidence_category"] == "rejected"
    assert "reviewer rejected (analyst): typo" in rows["shared.desk@okaxis"]["evidence_note"]
    assert rows["502000123456"]["evidence_category"] == "human_reviewed"
    assert rows["502000123456"]["suspect_upi"] == "" and rows["502000123456"]["suspect_bank_account"] == "502000123456"
    assert (await export.build_pack(b))["ncrp"]["suspect_upi"] == "shared.desk@okaxis"
    with pytest.raises(ValueError):
        await review_evidence(rt.store, a, "upi", "x@okaxis", "maybe")


async def test_export_after_case_review_changes_suspects_and_keeps_old_package(env):
    rt, client, _verdicts, _holder = env
    cid = await chat(rt, "tg:rv1", "Pay the fine to UPI fine.desk@okaxis today.")
    first = await client.get(f"/api/v1/cases/{cid}/export.csv")
    assert by_value(list(csv.DictReader(io.StringIO(first.text))))["fine.desk@okaxis"]["suspect_upi"]
    await orch.apply_review(cid, "not_scam", note="a real bank", reviewer="analyst")
    second = await client.get(f"/api/v1/cases/{cid}/export.csv")
    rows = list(csv.DictReader(io.StringIO(second.text)))
    assert first.headers["x-package-id"] != second.headers["x-package-id"]
    assert all(r["suspect_upi"] == "" for r in rows) and "not a scam by analyst" in rows[0]["human_review"]
    old = [e for e in await rt.store.list_evidence(cid) if e["kind"] == "csv"]
    assert len(old) == 2 and all(Path(e["path"]).read_bytes() for e in old)
    assert Path(old[0]["path"]).read_bytes() == first.content  # the earlier version is still there, unchanged


# ---------- report versions and provider failure ----------
async def _report_event(rt, cid, data):
    await rt.bus.emit(Event(case_id=cid, channel="telegram", type="case.summary",
                            data={"summary": "s", "status": "closed", "final": True, **data}))


async def test_package_is_produced_when_the_report_is_unavailable(env, monkeypatch):
    rt, client, _verdicts, _holder = env
    cid = await chat(rt, "tg:p1", "Pay the fine to UPI fine.desk@okaxis today.")
    await _report_event(rt, cid, {"report": None, "report_error": "rate_limit_quota"})
    m = (await client.get(f"/api/v1/cases/{cid}/evidence-package")).json()
    assert m["report"] == {"status": "unavailable", "error": "rate_limit_quota", "versions": []}
    assert (await client.get(f"/api/v1/cases/{cid}/export.pdf")).content.startswith(b"%PDF")
    text = await _latin_pdf_text(monkeypatch, cid)
    assert "Report unavailable" in text and "rate_limit_quota" in text


async def test_old_report_stays_available_after_a_corrected_version(env):
    rt, client, _verdicts, _holder = env
    cid = await chat(rt, "tg:p2", "Pay the fine to UPI fine.desk@okaxis today.")
    reports = Path("out/reports") / cid
    reports.mkdir(parents=True)
    for v in (1, 2):
        body = json.dumps({"summary": f"version {v}", "version": v}).encode()
        (reports / f"report_v{v}.json").write_bytes(body)
        await rt.store.add_evidence(cid, "report", str(reports / f"report_v{v}.json"), export.sha256_bytes(body))
        await _report_event(rt, cid, {"report": {"summary": f"version {v}", "version": v}})
        if v == 1:
            m1 = (await client.get(f"/api/v1/cases/{cid}/evidence-package")).json()
    m2 = (await client.get(f"/api/v1/cases/{cid}/evidence-package")).json()
    assert m1["package_id"] != m2["package_id"] and m2["report"]["versions"] == [1, 2]
    folder1 = Path(export.export_root()) / cid / m1["package_id"]
    for f in m1["files"].values():  # the first package, written with report version 1, is untouched
        assert export.sha256_bytes((folder1 / f["name"]).read_bytes()) == f["sha256"]
    pack = await export.build_pack(cid)
    assert [f["path"] for f in pack["report_files"]] == ["report_v1.json", "report_v2.json"]
    await _report_event(rt, cid, {"report": None, "report_error": "outage"})
    assert (await export.build_pack(cid))["report_status"] == "stale"


# ---------- manifest and hashing ----------
async def test_manifest_lists_exactly_the_files_returned_with_sha256(env, monkeypatch):
    rt, client, _verdicts, _holder = env
    cid = await chat(rt, "tg:m1", "Pay the fine to UPI fine.desk@okaxis today.")
    m = (await client.get(f"/api/v1/cases/{cid}/evidence-package")).json()
    folder = Path(export.export_root()) / cid / m["package_id"]
    on_disk = sorted(p.name for p in folder.iterdir())
    assert on_disk == sorted([f["name"] for f in m["files"].values()] + ["manifest.json"])
    for f in m["files"].values():
        assert export.sha256_bytes((folder / f["name"]).read_bytes()) == f["sha256"]
        assert set(f) == {"name", "sha256", "bytes"}
    csv_r = await client.get(f"/api/v1/cases/{cid}/export.csv")
    pdf_r = await client.get(f"/api/v1/cases/{cid}/export.pdf")
    assert csv_r.headers["x-sha256"] == m["files"]["csv"]["sha256"]
    assert pdf_r.headers["x-sha256"] == m["files"]["pdf"]["sha256"]
    assert m["hash_note"] == HASH_NOTE and m["encoding"] == "UTF-8 without a byte order mark"
    assert "integrity" in HASH_NOTE and "not show that the content is true" in HASH_NOTE
    assert "admissib" in HASH_NOTE and not re.search(r"\bproves?\b|\bproof\b", HASH_NOTE, re.IGNORECASE)
    assert sum(m["evidence_categories"].values()) == len(
        [r for r in await csv_rows(client, cid) if r["intel_kind"]])
    assert "integrity checks" in await _latin_pdf_text(monkeypatch, cid)


# ---------- encodings, scripts, empty and long cases ----------
def _pdf_text(pdf: bytes) -> str:
    """Text of a PDF drawn with the Latin-1 core font (literal strings in the page streams)."""
    out = []
    # A compressed stream can end with a literal CR. Respect its byte length.
    for header in re.finditer(rb"/Length\s+(\d+)\s*>>\s*stream\r?\n", pdf):
        raw = pdf[header.end():header.end() + int(header[1])]
        try:
            body = zlib.decompress(raw)
        except zlib.error:
            body = raw
        out += [s.decode("latin-1") for s in re.findall(rb"\(((?:[^()\\]|\\.)*)\)\s*Tj", body)]
    return " ".join(out).replace("\\(", "(").replace("\\)", ")")


def test_compressed_pdf_ending_in_carriage_return():
    from fpdf import FPDF
    doc = FPDF()
    doc.add_page()
    doc.set_font("helvetica", size=9)
    label = "pkg_13a9fe8291102a9d" + "a" * 30
    doc.cell(text=label)
    assert _pdf_text(bytes(doc.output())) == label


async def _latin_pdf_text(monkeypatch, cid) -> str:
    """Render with the Latin-1 core font so the test can read the PDF's words."""
    monkeypatch.setattr(export, "_find_font", lambda: None)
    return _pdf_text(export.render_pdf(await export.build_pack(cid), "a" * 64, "b" * 64))


async def test_multilingual_names_in_csv_and_pdf(env, monkeypatch):
    rt, client, _verdicts, _holder = env
    s = rt.store
    case = await s.new_case("telegram", "tg:ml1")
    cid = case["id"]
    await s.update_case(cid, verdict="scam", scam_type="kyc")
    m1 = await s.add_message(cid, "scammer", f"मैं {HINDI_NAME} बोल रहा हूँ, पैसे भेजो")
    m2 = await s.add_message(cid, "scammer", "Main Rahul bhai bol raha hoon, paise bhejo")
    for value, mid in ((HINDI_NAME, m1), ("Rahul bhai", m2)):
        await s.add_intel(cid, "name", value, mid)
    raw = (await client.get(f"/api/v1/cases/{cid}/export.csv")).content
    assert not raw.startswith(b"\xef\xbb\xbf") and HINDI_NAME.encode("utf-8") in raw
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
    assert {r["intel_value"] for r in rows} == {HINDI_NAME, "Rahul bhai"}
    assert next(r for r in rows if r["intel_value"] == HINDI_NAME)["evidence_category"] == "observed"
    assert (await client.get(f"/api/v1/cases/{cid}/export.pdf")).content.startswith(b"%PDF")  # the server's font
    monkeypatch.setattr(export, "_find_font", lambda: None)
    text = _pdf_text(export.render_pdf(await export.build_pack(cid), "a" * 64, "b" * 64))
    assert "Devanagari" in text and "Rahul bhai" in text and "?????" not in text


def test_pdf_never_draws_devanagari_it_cannot_shape(monkeypatch):
    marker = export.DEVANAGARI_MARK
    monkeypatch.setattr(export, "_font_cmap", lambda path: frozenset(range(32, 0x0980)))
    monkeypatch.setattr(export, "_shaping_available", lambda: False)
    clean, drawn = export.pdf_cleaner("/any/font.ttf")
    assert not drawn and clean(f"Name: {HINDI_NAME} (Rahul)") == f"Name: {marker} (Rahul)"
    monkeypatch.setattr(export, "_font_cmap", lambda path: frozenset(range(32, 0x0250)))  # Latin glyphs only
    monkeypatch.setattr(export, "_shaping_available", lambda: True)
    clean, drawn = export.pdf_cleaner("/any/font.ttf")
    assert not drawn and clean(f"{HINDI_NAME} \u4e2d") == f"{marker} ?"
    monkeypatch.setattr(export, "_font_cmap", lambda path: frozenset(range(32, 0x0980)))
    clean, drawn = export.pdf_cleaner("/any/font.ttf")
    assert drawn and clean(HINDI_NAME) == HINDI_NAME
    clean, drawn = export.pdf_cleaner(None)
    assert not drawn and clean(f"{HINDI_NAME} café") == f"{marker} cafe"


@pytest.mark.parametrize("font", ["/System/Library/Fonts/Supplemental/Arial.ttf",
                                  "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"])
async def test_pdf_with_a_font_without_devanagari_does_not_crash(env, monkeypatch, font):
    if not Path(font).is_file():
        pytest.skip("font not installed here")
    rt, _client, _verdicts, _holder = env
    cid = await chat(rt, "tg:f1", f"मैं {HINDI_NAME} हूँ, UPI fine.desk@okaxis पर पैसे भेजो")
    monkeypatch.setattr(export, "_find_font", lambda: font)
    assert export.render_pdf(await export.build_pack(cid), "a" * 64, "b" * 64).startswith(b"%PDF")


async def test_empty_evidence_case_exports(env):
    rt, client, _verdicts, _holder = env
    case = await rt.store.new_case("api", "api:empty")
    rows = await csv_rows(client, case["id"])
    assert len(rows) == 1 and rows[0]["intel_kind"] == "" and rows[0]["evidence_category"] == ""
    m = (await client.get(f"/api/v1/cases/{case['id']}/evidence-package")).json()
    assert set(m["evidence_categories"]) == set(CATEGORIES) and not any(m["evidence_categories"].values())
    assert (await client.get(f"/api/v1/cases/{case['id']}/export.pdf")).content.startswith(b"%PDF")


async def test_long_transcript_exports(env, monkeypatch):
    rt, client, _verdicts, _holder = env
    s = rt.store
    case = await s.new_case("call", "call:long")
    cid = case["id"]
    await s.update_case(cid, verdict="scam")
    for i in range(60):  # about 100,000 characters, with one 900-character word in every line
        role = "scammer" if i % 2 == 0 else "persona"
        await s.add_message(cid, role, f"Line {i}: " + ("Please listen carefully to me. " * 25) + "x" * 900)
    await s.add_message(cid, "scammer", f"Final: call {SPOKEN_A} now")
    pack = await export.build_pack(cid)
    assert any(r["kind"] == "phone" and r["category"] == "normalised" for r in pack["records"])
    r = await client.get(f"/api/v1/cases/{cid}/export.pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert len((await client.get(f"/api/v1/cases/{cid}/export.csv")).content) > 100
