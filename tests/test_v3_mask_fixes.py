"""Masking fixes from the privacy review: OTPs in digit groups, tens words and spelled-out names (1), a code split
from its name across two voice lines or chat messages (2), digit words in live captions (3) and the order of log
redaction (4). The scammer's own identifiers (phone numbers, accounts, amounts, pincodes) are evidence and stay."""
import asyncio
import json
import re

import pytest

import app.detection.ensemble as ensemble
import app.networks as networks
import app.orchestrator as orch
import app.report as report
from app.config import Settings
from app.logs import redact
from app.models import FinalVerdict
from app.persona.memory import memory
from app.persona.safety import REDACTED, SecretContext, awaits_secret_word, mentions_secret, redact_secrets
from app.privacy import redact_text
from app.runtime import Runtime, set_runtime
from app.voice import bridge, state
from app.voice import live_protocol as lp
from app.voice.captions import NUMBER_PLACEHOLDER, CaptionStream
from test_a2_fakes import a2_cleanup, install  # noqa: F401
from test_v3_voice_fakes import FakeBus, FakeLiveServer, FakeTwilio, start_messages, stop_message, until


# ---------------------------------------------------------------- 1. grouped, tens-word and spelled-out codes
@pytest.mark.parametrize("text,gone", [
    ("Read the OTP: 48 29 13", "48 29 13"),
    ("otp is 4829 13", "4829 13"),
    ("Please tell me the OTP you just received, it is 482 913 right?", "482 913"),
    ("OTP is 482-913", "482-913"),
    ("OTP 48 - 29 - 13 hai", "48 - 29 - 13"),
    ("otp: 48.29.13", "48.29.13"),
    ("OTP is forty eight twenty nine thirteen", "forty eight twenty nine thirteen"),
    ("OTP is forty-eight twenty-nine thirteen", "forty-eight twenty-nine thirteen"),
    ("the otp is twelve thirty four fifty six", "twelve thirty four fifty six"),
    ("OTP hai paach chhey nao ek do teen", "paach chhey nao"),
    ("O T P is 482913", "482913"),
    ("o.t.p. 482913", "482913"),
    ("ओ.टी.पी. 482913", "482913"),
    ("ओटीपी 48 29 13 है", "48 29 13"),
    ("the code is 48 29 13", "48 29 13"),
    ("Code: 4-8-2-9-1-3", "4-8-2-9-1-3"),
    ("Sir the code they sent me is 482913", "482913"),
])
def test_grouped_and_spoken_codes_next_to_a_secret_word_are_masked(text, gone):
    out, n = redact_secrets(text)
    assert n >= 1 and REDACTED in out
    assert gone not in out
    assert not re.search(r"\d{2}", out)


@pytest.mark.parametrize("text,kept", [
    ("Do not share your OTP. Call me on 98765 43210", "98765 43210"),
    ("OTP aayega, call +91 98765-43210 now", "98765-43210"),
    ("OTP mat batana, mera number ninety eight seventy six fifty four thirty two ten hai",
     "ninety eight seventy six fifty four thirty two ten"),
    ("Share the OTP and pay Rs 4,829 now", "Rs 4,829"),
    ("Share the OTP after you pay 4829 rupees", "4829 rupees"),
    ("Send the OTP, then transfer to account 1234 5678 9012 3456", "1234 5678 9012 3456"),
    ("The OTP is valid till 2026-11-30", "2026-11-30"),
    ("The OTP is valid till 30.11.2026", "30.11.2026"),
    ("The OTP expires at 10.30 tonight", "10.30"),
])
def test_evidence_next_to_a_secret_word_is_kept(text, kept):
    assert kept in redact_secrets(text)[0]


@pytest.mark.parametrize("text", [
    "My pin code is 110 001, near the post office",
    "Pincode 110001, Delhi",
    "Your reference code is 48 29 13 for the complaint",
    "Use promo code 4455 at checkout",
    "Call me on 98765 43210",
    "Pay Rs 4,829 today",
])
def test_numbers_without_a_secret_word_are_kept(text):
    assert redact_secrets(text) == (text, 0)


def test_spelled_out_otp_is_a_secret_word():
    for text in ("O T P", "o.t.p.", "O. T. P.", "ओ.टी.पी.", "ओटीपी", "ओ टी पी"):
        assert mentions_secret(text), text
    assert not mentions_secret("go to page two")


# ---------------------------------------------------------------- 2. a code split from its name
@pytest.mark.parametrize("context,text,gone", [
    ("my OTP is", "4 8 2 9 1 3", "4 8 2 9 1 3"),
    ("my OTP is", "482913", "482913"),
    ("the code is", "48 29 13", "48 29 13"),
    ("OTP hai", "char aath do nau ek teen", "char aath do nau ek teen"),
    ("my OTP is 4 8 2", "9 1 3", "9 1 3"),
    ("my OTP is 48", "29 13", "29 13"),
])
def test_previous_text_names_the_code(context, text, gone):
    assert redact_secrets(text) == (text, 0)  # on its own the line names nothing
    out, n = redact_secrets(text, context)
    assert n == 1 and gone not in out and out.startswith(REDACTED)
    assert "OTP" not in out and "code" not in out  # the context is read, never returned


def test_previous_text_keeps_evidence():
    assert redact_secrets("call me on 98765 43210", "my OTP is") == ("call me on 98765 43210", 0)
    assert redact_secrets("pay Rs 4829 first", "OTP is coming") == ("pay Rs 4829 first", 0)


def test_secret_context_rolls_over_lines_within_its_window():
    ctx = SecretContext(window_s=10.0)
    assert ctx.redact("my OTP is", 0.0, 0.5) == "my OTP is"
    assert ctx.redact("4 8 2", 1.0, 1.6) == REDACTED
    assert ctx.redact("9 1 3", 2.0, 2.4) == REDACTED  # "my OTP is" is two lines back
    late = SecretContext(window_s=10.0)
    late.redact("my OTP is", 0.0, 0.5)
    assert late.redact("482913", 30.0, 30.5) == "482913"  # a line half a minute later stands on its own


def test_a_line_ending_in_an_unnamed_code_awaits_its_name():
    assert awaits_secret_word("482913")
    assert awaits_secret_word("it is four eight two nine one three")
    assert not awaits_secret_word("my OTP is 482913")  # already named and masked
    assert not awaits_secret_word("call me on 98765 43210")
    assert not awaits_secret_word("pay 4829 rupees")
    assert not awaits_secret_word("hello sir, this is the bank")


# voice: the bridge closes a line after a pause, and each line was redacted on its own
CALL, STREAM, CASE = "CA_MASK_1", "MZ_MASK_1", "c_00000000mask"


@pytest.fixture
async def voice(monkeypatch):
    state.reset()
    bus = FakeBus()
    set_runtime(Runtime(settings=Settings(openai_api_key="test-key", live_model="gpt-live-1",
                                          twilio_auth_token="t", public_base_url="https://x.example"),
                        store=None, bus=bus))
    live = await FakeLiveServer().start()
    monkeypatch.setattr(lp, "LIVE_URL", live.url)
    monkeypatch.setattr(bridge, "UTTERANCE_PAUSE_S", 0.1)
    monkeypatch.setattr(bridge, "CODE_PAUSE_FACTOR", 10, raising=False)  # 1 s for a line ending in a code
    monkeypatch.setattr(bridge, "CLOSE_WAIT_S", 1.0)
    monkeypatch.setattr(bridge, "RESPONSE_GAP_S", 0.15)
    handled: list[str] = []

    async def fake_handle(case_id, role, text, final, *, start_ms=None, end_ms=None, delivery=None):
        handled.append(text)

    async def fake_end(case_id):
        return None
    monkeypatch.setattr(orch, "handle_call_transcript", fake_handle)
    monkeypatch.setattr(orch, "end_call", fake_end)
    state.register_call(CALL, CASE, "***1234")
    yield {"bus": bus, "live": live, "handled": handled}
    await live.stop()


async def run_call(env, deltas):
    tw = FakeTwilio()
    for m in start_messages(STREAM, CALL, state.issue_token(CALL), CASE):
        tw.push(m)
    task = asyncio.create_task(bridge.handle_stream(tw))
    await until(lambda: CALL in bridge.ACTIVE and bridge.ACTIVE[CALL].live_started.is_set()
                and env["live"].conns and env["live"].conn.of(lp.COMMENTARY_APPEND))
    conn = env["live"].conn
    for d in deltas:
        if isinstance(d, float):
            await asyncio.sleep(d)
            continue
        await conn.send({"type": lp.INPUT_TRANSCRIPT_DELTA, "delta": d, "start_ms": 0, "end_ms": 0})
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.2)
    tw.push(stop_message(STREAM, CALL))
    await asyncio.wait_for(task, 8)
    finals = [e.data["text"] for e in env["bus"].of("transcript.final")]
    partials = "".join(e.data["delta"] for e in env["bus"].of("transcript.partial"))
    return finals, env["handled"], partials


def _no_code(texts, *codes):
    joined = json.dumps(texts, ensure_ascii=False)
    return not any(c in joined for c in codes)


async def test_voice_code_said_after_a_pause_is_masked(voice):
    """'my OTP is' ... pause ... '4 8 2 9 1 3': two lines, and the second names nothing."""
    finals, handled, partials = await run_call(voice, ["my OTP is ", 0.3, "4 8 2 ", "9 1 3"])
    assert finals == ["my OTP is", REDACTED] and handled == finals
    assert _no_code([finals, handled, partials], "4 8 2", "9 1 3")


async def test_voice_code_named_after_a_pause_is_masked(voice):
    """'482913' ... pause ... 'that is the OTP': the line waits for the name instead of closing on the code."""
    finals, handled, partials = await run_call(voice, ["482913", 0.3, "that is the OTP"])
    assert _no_code([finals, handled, partials], "482913", "4829")
    assert finals == [REDACTED + " that is the OTP"] and handled == finals


async def test_voice_evidence_after_the_secret_word_is_kept(voice):
    finals, handled, _ = await run_call(voice, ["my OTP is ", 0.3, "call me on 98765 43210 ", "now"])
    assert finals == ["my OTP is", "call me on 98765 43210 now"] and handled == finals


# chat: "my OTP is" in one message and the code in the next
@pytest.fixture
def scam_chat(monkeypatch):
    orch.reset_state()
    memory._cases.clear()
    networks._last_sent.clear()
    windows: list[str] = []

    async def fake_detect(window, case_id, on_fast=None):
        windows.append(json.dumps(window, ensure_ascii=False))
        return FinalVerdict(verdict="scam", stage="final", p_cerebras=0.95, scam_type="kyc_phishing",
                            decided_by="cerebras")

    async def no_report(case_id):
        return {}
    monkeypatch.setattr(ensemble, "detect_opening", fake_detect)
    monkeypatch.setattr(report, "write_case_report", no_report)
    return windows


@pytest.mark.usefixtures("a2_cleanup")
async def test_chat_codes_never_reach_the_record_or_a_model(tmp_path, scam_chat):
    def quiet(step, kw):
        return {"reply": "Ji, ek minute.", "intel": [], "summary": "", "still_scam": True, "confidence": 0.8}
    rt = await install(tmp_path, quiet)
    case = await rt.store.new_case("telegram", "tg:mask1")
    texts = ["Sir I am calling from SBI KYC desk, your account will be blocked today.",
             "Please tell me the OTP you just received, it is 482 913 right?",
             "Read the OTP: 48 29 13",
             "otp is 4829 13",
             "my OTP is",
             "7 3 1 9 0 5",
             "Call me back on 98765 43210 if it fails"]
    for t in texts:
        await orch.handle_message(case["id"], "telegram", t)
    stored = [m["text"] for m in await rt.store.list_messages(case["id"]) if m["role"] == "scammer"]
    codes = ("482 913", "48 29 13", "4829 13", "7 3 1 9 0 5")
    assert _no_code(stored, *codes), stored
    assert _no_code([e.data for e in rt.bus.events], *codes)
    assert _no_code([c["messages"] for c in rt.cerebras.calls], *codes)
    assert _no_code(scam_chat + rt.openai.moderated, *codes)
    assert stored[5] == REDACTED
    assert "98765 43210" in stored[6]  # the scammer's number is evidence


# ---------------------------------------------------------------- 3. digit words in live captions
def feed_all(deltas):
    cs = CaptionStream()
    out = [o for o in (cs.feed(d) for d in deltas) if o]
    assert "".join(out) == cs.shown  # captions only grow
    return cs.shown


DIGIT_WORD_RE = re.compile(r"\b(?:four|eight|two|nine|one|three|forty|twenty|thirteen|char|aath|do|nau|ek|teen)\b"
                           r"|चार|आठ|दो|नौ", re.IGNORECASE)


@pytest.mark.parametrize("deltas", [
    ["four eight two ", "nine one three, ", "that is the ", "OTP ", "ok "],
    ["char aath do ", "nau ek teen ", "yeh OTP hai "],
    ["forty eight ", "twenty nine ", "thirteen ", "please note "],
    ["four-eight-two ", "nine ", "one ", "three ", "done "],
    ["चार आठ ", "दो नौ ", "है "],
    ["four ", "eight ", "two ", "nine ", "one ", "three"],
    ["my number is four ", "8 2 nine one ", "three ", "ok "],
])
def test_caption_never_shows_a_run_of_digit_words(deltas):
    shown = feed_all(deltas)
    assert not DIGIT_WORD_RE.search(shown), shown
    assert not re.search(r"\d", shown)


def test_caption_holds_a_trailing_digit_word_until_the_next_word():
    cs = CaptionStream()
    assert cs.feed("I have four ") == "I have "  # "four" may start a code
    assert cs.feed("eight ") == f"{NUMBER_PLACEHOLDER} {NUMBER_PLACEHOLDER} "
    assert feed_all(["I have four ", "children ", "at home "]) == "I have four children at home "


# ---------------------------------------------------------------- 4. log redaction order
@pytest.mark.parametrize("text", [
    "caller said: my secret code is 4829",
    "caller said: OTP is 482 913",
    "token for secret code 4829",
])
def test_log_redaction_masks_the_value_after_a_secret_code(text):
    for out in (redact_text(text), redact(text)):
        assert "4829" not in out and "913" not in out, out
    assert "Bearer <redacted>" in redact_text("Bearer abc.def")  # keyword credentials are still masked
