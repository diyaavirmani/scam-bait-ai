"""Masking keeps the evidence (second privacy review): the sender's previous message or line only masks a code that
the next one starts with or is made of (N4), context only ever adds masks (N5), a grouped number near "OTP" is a code
only right after the secret word (N6), a caller line is held only when it ends in a bare code and is closed as soon
as the persona starts answering (N7), and captions hide digit words separated by fillers (#8). Phone numbers, UPI
IDs, account numbers, IFSC codes, links, APK names, amounts and reference ids are evidence and are never masked."""
import asyncio
import json
import re

import pytest

import app.orchestrator as orch
from app.extraction import extract
from app.persona import safety
from app.persona.safety import REDACTED, SecretContext, awaits_secret_word, redact_secrets
from app.voice import bridge, state
from app.voice import live_protocol as lp
from test_a2_fakes import a2_cleanup, install  # noqa: F401
from test_v3_mask_fixes import CALL, CASE, STREAM, feed_all, run_call, scam_chat, voice  # noqa: F401
from test_v3_voice_fakes import FakeTwilio, mulaw_b64, start_messages, stop_message, until

# ---------------------------------------------------------------- N4: context never masks evidence
SECRET_CONTEXTS = [
    "Sir share the OTP you received",
    "I will send you an OTP, don't share it with anyone",
    "Madam, verification code aayega, mujhe batana",
    "OTP batao jaldi",
    "ओटीपी बताइए",
    "Check the SMS for the code",
    "Enter your UPI PIN to receive the refund",
]

# the 37 messages whose evidence the reviewer saw masked only because the previous message named a secret
EVIDENCE_AFTER_CONTEXT = [
    ("Transfer 15000 to account 123456789012 IFSC SBIN0001234", ["15000", "123456789012", "SBIN0001234"]),
    ("Pay 4999 processing fee to refund.desk@okaxis", ["4999", "refund.desk@okaxis"]),
    ("pay to 48291300@ybl", ["48291300@ybl"]),
    ("UPI: sbirefund-4829@okaxis", ["sbirefund-4829@okaxis"]),
    ("mail to help-desk-4829@gmail.com", ["help-desk-4829@gmail.com"]),
    ("my employee id is 482913", ["482913"]),
    ("Employee ID: EMP-48291", ["EMP-48291"]),
    ("My employee code is 48291", ["48291"]),
    ("Your complaint number is 48291736", ["48291736"]),
    ("Ticket no. 482913 has been raised", ["482913"]),
    ("Ref#48291 for your refund", ["Ref#48291"]),
    ("Reference number: 4829 1736", ["4829 1736"]),
    ("Pay 50000 today or account blocked", ["50000"]),
    ("amount 25000 will be debited", ["25000"]),
    ("15000 रुपये भेजो", ["15000"]),
    ("15000 rupay bhejo", ["15000"]),
    ("15000 rupiya bhejo", ["15000"]),
    ("15000 ka payment karo", ["15000"]),
    ("Valid till 30/11/2026", ["30/11/2026"]),
    ("Valid till Dec 2026", ["2026"]),
    ("by 1030 hrs today", ["1030"]),
    ("Download https://bit.ly/4829135 now", ["https://bit.ly/4829135"]),
    ("open http://sbi-kyc.in/verify?id=482913", ["id=482913"]),
    ("install SBI-KYC-4829.apk", ["SBI-KYC-4829.apk"]),
    ("install kyc-4829.apk from the link", ["kyc-4829.apk"]),
    ("install https://sbi-update.xyz/app-2026.apk", ["app-2026.apk"]),
    ("Call SBI helpline 1800 1234", ["1800 1234"]),
    ("our office landline 2345 6789", ["2345 6789"]),
    ("account 12345678", ["12345678"]),
    ("card ending 4321 will be blocked", ["4321"]),
    ("number nine eight seven six five, then four three two one zero",
     ["nine eight seven six five", "four three two one zero"]),
    ("number nine eight seven six five and four three two one zero",
     ["nine eight seven six five", "four three two one zero"]),
    ("employee id four eight two nine one", ["four eight two nine one"]),
    ("mera naam Rahul hai, ek do teen din mein refund aayega", ["ek do teen"]),
    ("Version 4.8.2.9 of the app", ["4.8.2.9"]),
    ("Order 4829-1736 is shipped", ["4829-1736"]),
    ("Parcel 48291736 held at customs", ["48291736"]),
]


def test_the_reviewer_matrix_has_37_messages():
    assert len(EVIDENCE_AFTER_CONTEXT) == 37


@pytest.mark.parametrize("text,keep", EVIDENCE_AFTER_CONTEXT, ids=[t for t, _ in EVIDENCE_AFTER_CONTEXT])
def test_context_keeps_the_evidence_in_the_next_message(text, keep):
    for context in SECRET_CONTEXTS:
        out = redact_secrets(text, context)[0]
        assert all(k in out for k in keep), (context, out)


@pytest.mark.parametrize("context,text,gone", [
    ("Sir share the OTP you received", "482913", "482913"),
    ("Sir share the OTP you received", "it is 4 8 2 9 1 3", "4 8 2 9 1 3"),
    ("OTP batao jaldi", "haan ji, 482913", "482913"),
    ("ओटीपी बताइए", "482913 है", "482913"),
    ("Check the SMS for the code", "48 29 13", "48 29 13"),
    ("Enter your UPI PIN to receive the refund", "ok 4829", "4829"),
    ("OTP hai", "char aath do nau ek teen", "char aath do nau ek teen"),
    ("my OTP is", "482913, jaldi karo", "482913"),
    ("I paid Rs 5000 to them. Now OTP aaya hai", "482913 is the number", "482913"),
    ("my OTP is 48", "29 13", "29 13"),
])
def test_context_masks_a_code_that_the_next_message_starts_with_or_is_made_of(context, text, gone):
    assert gone in redact_secrets(text)[0]  # on its own the message names nothing
    out, n = redact_secrets(text, context)
    assert n >= 1 and gone not in out and REDACTED in out


@pytest.mark.parametrize("context,text", [
    ("Madam OTP aayega, mera number note karo", "nine eight seven six five"),
    ("Don't share the OTP with anyone. My employee ID is", "four eight two nine one"),
    ("OTP will come. Pay the fee of", "15000"),
    ("Sir, what is the code?", "48291 hai mera employee number"),
    ("OTP aayega", "1800 1234 pe call karo"),
    ("OTP will come, call SBI helpline 1800 1234", "1800 1234"),  # the number again: still evidence
    ("Don't share OTP; office landline 2345 6789", "2345 6789"),
])
def test_context_that_moved_on_to_evidence_masks_nothing(context, text):
    assert redact_secrets(text, context) == (text, 0)


def test_a_code_said_again_is_still_masked():
    assert redact_secrets("482913", "my OTP is 482913") == (REDACTED, 1)
    assert redact_secrets("48 29 13", "Read the OTP: 48 29 13") == (REDACTED, 1)


VOICE_EVIDENCE = [
    ("Sir, an OTP will come on your phone", "transfer to account 12345678"),
    ("Sir, an OTP will come on your phone", "pay 5000 now"),
    ("Sir, an OTP will come on your phone", "send to 98765@ybl"),
    ("Sir, an OTP will come on your phone", "my employee id is 4471"),
    ("the code will come by SMS", "my extension is 4471"),
    ("Don't share your PIN with anyone", "my badge number is 58213"),
    ("OTP mat batana kisi ko", "paanch hazaar bhejo 98765@ybl pe"),
]


@pytest.mark.parametrize("first,second", VOICE_EVIDENCE)
def test_voice_context_keeps_the_evidence_in_the_next_line(first, second):
    ctx = SecretContext()
    ctx.redact(first, 0.0, 1.0)
    assert ctx.redact(second, 4.0, 5.0) == second


def test_voice_context_reaches_only_the_next_line():
    ctx = SecretContext()
    lines = ["your OTP is coming", "fine, tell me the steps", "account 12345678", "482913"]
    assert [ctx.redact(t, 3.0 * i, 3.0 * i + 1) for i, t in enumerate(lines)] == lines
    chain = SecretContext()  # a code split over lines still rolls on, while each line is only the code
    assert [chain.redact(t, i, i + 0.5) for i, t in enumerate(["OTP", "4 8 2", "9 1 3"])] == ["OTP", REDACTED,
                                                                                             REDACTED]
    phone = SecretContext()  # a number that was kept does not carry the context on to its second half
    lines = ["Madam OTP aayega, mera number note karo", "nine eight seven six five", "four three two one zero"]
    assert [phone.redact(t, 2.0 * i, 2.0 * i + 1) for i, t in enumerate(lines)] == lines
    pause = SecretContext()  # a filler line in between: the code is still masked
    assert [pause.redact(t, i, i + 0.5) for i, t in enumerate(["my OTP is", "umm", "482913"])] == ["my OTP is", "umm",
                                                                                                   REDACTED]


def test_chat_context_is_the_last_message_and_only_rolls_over_a_bare_code():
    assert safety.chain_context(["my OTP is", "Pay 4999 to refund-4829@okaxis now"]) == "Pay 4999 to refund-4829@okaxis now"
    assert safety.chain_context(["Pay 50000", "my OTP is", REDACTED]).endswith("my OTP is " + REDACTED)
    assert "Pay" not in safety.chain_context(["Pay 50000", "my OTP is", REDACTED])
    assert safety.chain_context([]) == ""


@pytest.mark.usefixtures("a2_cleanup")
async def test_chat_context_is_only_the_senders_last_message(tmp_path, scam_chat):
    rt = await install(tmp_path, _quiet)
    case = await rt.store.new_case("telegram", "tg:evid0")
    for t in ["Sir I am calling from SBI KYC desk, your account will be blocked today.", "my OTP is",
              "Pay 4999 to refund-4829@okaxis now"]:
        await orch.handle_message(case["id"], "telegram", t)
    assert await orch._sender_context(case["id"]) == "Pay 4999 to refund-4829@okaxis now"
    await orch.handle_message(case["id"], "telegram", "my OTP is")
    await orch.handle_message(case["id"], "telegram", "4 8 2 9 1 3")
    assert await orch._sender_context(case["id"]) == "my OTP is " + REDACTED  # a bare code rolls the context on


def _quiet(step, kw):
    return {"reply": "Ji, ek minute.", "intel": [], "summary": "", "still_scam": True, "confidence": 0.8}


@pytest.mark.usefixtures("a2_cleanup")
async def test_chat_evidence_after_an_otp_request_is_stored_and_extracted(tmp_path, scam_chat):
    rt = await install(tmp_path, _quiet)
    case = await rt.store.new_case("telegram", "tg:evid1")
    evidence = ["Pay 4999 to refund-4829@okaxis now", "Download https://bit.ly/4829135",
                "install kyc-4829.apk", "Ticket no. 482913 raised, call helpline 1800 1234",
                "50000 rupay bhejo warna account block", "help-desk-4829@gmail.com pe mail karo"]
    texts = ["Sir I am calling from SBI KYC desk, your account will be blocked today."]
    for e in evidence:
        texts += ["Sir share the OTP you received", e]
    for t in texts:
        await orch.handle_message(case["id"], "telegram", t)
    stored = [m["text"] for m in await rt.store.list_messages(case["id"]) if m["role"] == "scammer"]
    assert [s for s in stored if s in evidence] == evidence, stored
    received = [e.data["text"] for e in rt.bus.events if e.type == "message.received"]
    assert all(e in received for e in evidence)
    intel = {(i["kind"], i["value"]) for i in await rt.store.list_intel(case["id"])}
    for e in evidence:  # what the extractor finds in the raw text is what the case keeps
        for c in extract(e):
            if c.kind in ("upi", "url", "apk", "email"):
                assert (c.kind, c.value) in intel, (c.kind, c.value, intel)


# ---------------------------------------------------------------- N5: context only adds masks
UNMASKED_BY_CONTEXT = [
    ("my number is 9876543210", "4829 is my PIN", "4829"),
    ("I paid Rs 5000", "482913 is the OTP I got", "482913"),
    ("account 50100123456789", "482913 is the OTP", "482913"),
    ("call me on nine eight seven six five four three two one zero", "four eight two nine is my PIN",
     "four eight two nine"),
    ("I am 45 years old", "48 29 13 is the OTP", "48 29 13"),
    ("I have 2", "4829 is my PIN", "4829"),
    ("ok 1", "482913 is OTP", "482913"),
]


@pytest.mark.parametrize("context,text,gone", UNMASKED_BY_CONTEXT)
def test_context_never_unmasks_a_code(context, text, gone):
    assert gone not in redact_secrets(text)[0]
    out, n = redact_secrets(text, context)
    assert gone not in out and n >= 1


@pytest.mark.parametrize("context", ["my number is 9876543210", "I paid Rs 5000", "4 8", "my OTP is", "", "Rs"])
@pytest.mark.parametrize("text", ["4829 is my PIN", "482913 is the OTP I got", "OTP: 48 29 13", "pin is 1234",
                                  "Your OTP for HDFC Bank login is 482913. Do not share it with anyone."])
def test_every_mask_on_the_text_alone_survives_any_context(context, text):
    alone = redact_secrets(text)[0]
    with_ctx = redact_secrets(text, context)[0]
    for code in re.findall(r"\d+", text):
        if code not in alone:
            assert code not in with_ctx, (context, with_ctx)


@pytest.mark.usefixtures("a2_cleanup")
async def test_chat_context_ending_in_digits_never_unmasks_a_pin(tmp_path, scam_chat):
    rt = await install(tmp_path, _quiet)
    case = await rt.store.new_case("telegram", "tg:evid2")
    for t in ["Hello, I got a call from someone saying he is from SBI", "my number is 9876543210",
              "4829 is my PIN", "I paid Rs 5000", "482913 is the OTP I got"]:
        await orch.handle_message(case["id"], "telegram", t)
    stored = [m["text"] for m in await rt.store.list_messages(case["id"]) if m["role"] == "scammer"]
    assert stored[2] == REDACTED + " is my PIN" and stored[4] == REDACTED + " is the OTP I got", stored
    events = json.dumps([e.data for e in rt.bus.events if e.type == "message.received"], ensure_ascii=False)
    assert "4829 is" not in events and "482913" not in events
    calls = json.dumps([c["messages"] for c in rt.cerebras.calls], ensure_ascii=False)
    assert "4829 is" not in calls and "482913" not in calls
    assert "9876543210" in stored[1]  # the number is evidence


async def test_voice_context_ending_in_digits_never_unmasks_a_pin(voice):
    finals, handled, partials = await run_call(voice, ["my number is 9876543210 ", 0.3, "4829 is my PIN ", 0.3,
                                                       "I paid Rs 5000 ", 0.3, "482913 is the OTP I got"])
    assert finals == ["my number is 9876543210", REDACTED + " is my PIN", "I paid Rs 5000",
                      REDACTED + " is the OTP I got"] and handled == finals
    joined = json.dumps([finals, handled, partials])
    assert "4829 is" not in joined and "482913" not in joined


# ---------------------------------------------------------------- N6: grouped numbers near "OTP"
@pytest.mark.parametrize("text,kept", [
    ("OTP will come, call SBI helpline 1800 1234", "1800 1234"),
    ("OTP aayega. Reference number 4829 1736", "4829 1736"),
    ("Reference number 4829 1736 for your OTP request", "4829 1736"),
    ("Don't share OTP; office landline 2345 6789", "2345 6789"),
    ("OTP aayega, order 4829-1736 shipped", "4829-1736"),
    ("Share the OTP after you call 1800 2345", "1800 2345"),
])
def test_grouped_evidence_near_a_secret_word_is_kept(text, kept):
    assert kept in redact_secrets(text)[0]


@pytest.mark.parametrize("text,gone", [
    ("Read the OTP: 48 29 13", "48 29 13"),
    ("otp is 4829 13", "4829 13"),
    ("the code is 48 29 13", "48 29 13"),
    ("Code: 4-8-2-9-1-3", "4-8-2-9-1-3"),
    ("Please tell me the OTP you just received, it is 482 913 right?", "482 913"),
    ("48 29 13 is your OTP", "48 29 13"),
])
def test_grouped_code_right_after_its_name_is_still_masked(text, gone):
    out, n = redact_secrets(text)
    assert n >= 1 and gone not in out


# ---------------------------------------------------------------- evidence next to a secret word, same message
@pytest.mark.parametrize("text,kept", [
    ("Enter OTP on this link: https://bit.ly/3829104", "https://bit.ly/3829104"),
    ("OTP verify karo is link pe http://sbi-kyc.in/k?id=482913", "id=482913"),
    ("Install kyc-4829.apk and enter the OTP", "kyc-4829.apk"),
    ("Pay 15000 then share the OTP", "15000"),
    ("OTP bhejo aur 15000 रुपये भेजो", "15000"),
    ("Don't share OTP. My employee ID is 482913", "482913"),
    ("Don't share OTP. My employee ID is EMP-48291", "EMP-48291"),
    ("OTP will come. Pay to sbirefund-4829@okaxis", "sbirefund-4829@okaxis"),
    ("OTP will come. Pay to 48291300@ybl", "48291300@ybl"),
    ("OTP valid till 30/11/2026", "30/11/2026"),
    ("OTP valid till 1030 hrs", "1030"),
    ("Your complaint no 48291736, OTP aayega", "48291736"),
])
def test_evidence_in_the_same_message_as_a_secret_word_is_kept(text, kept):
    assert kept in redact_secrets(text)[0]


@pytest.mark.parametrize("text,gone", [
    ("The OTP sent to your mobile is 482913", "482913"),
    ("OTP number 482913", "482913"),
    ("otp no 482913", "482913"),
    ("UPI PIN no 4829", "4829"),
    ("OTP:482913,", "482913"),
    ("OTP-482913", "482913"),
    ("OTP(482913)", "482913"),
    ("Code:4829", "4829"),
    ("No, 482913 is not my OTP", "482913"),
    ("Your OTP to add a payee to your account is 482913", "482913"),
    ("Card ending 4411, CVV 123, expiry 09/29", "CVV 123"),
])
def test_a_secret_named_next_to_an_evidence_word_is_still_masked(text, gone):
    out, n = redact_secrets(text)
    assert n >= 1 and gone not in out


# ---------------------------------------------------------------- N7: the caller-line hold
@pytest.mark.parametrize("text", [
    "I lost 50000 yesterday, what do I do", "order id 55821 hai sir", "I lost 50000", "maine 50000 bheje",
    "Sir please pay 5000", "in 2024", "my pincode is 110001", "transfer to account 12345678",
    "my employee id is 4471", "call 1800 2345", "valid till Dec 2026",
])
def test_a_line_not_ending_in_a_bare_code_is_not_held(text):
    assert not awaits_secret_word(text)


@pytest.mark.parametrize("text", ["482913", "it is four eight two nine one three", "yes 4 8 2 9 1 3.",
                                  "haan ji, 48 29 13"])
def test_a_line_ending_in_a_bare_code_is_held(text):
    assert awaits_secret_word(text)


@pytest.fixture
async def ordered(voice, monkeypatch):
    loop = asyncio.get_running_loop()
    log: list = []

    async def fake_handle(case_id, role, text, final, *, start_ms=None, end_ms=None, delivery=None):
        log.append((role, text, loop.time()))
    monkeypatch.setattr(orch, "handle_call_transcript", fake_handle)
    return {**voice, "log": log, "loop": loop}


async def _started(env):
    tw = FakeTwilio()
    for m in start_messages(STREAM, CALL, state.issue_token(CALL), CASE):
        tw.push(m)
    task = asyncio.create_task(bridge.handle_stream(tw))
    await until(lambda: CALL in bridge.ACTIVE and bridge.ACTIVE[CALL].live_started.is_set()
                and env["live"].conns and env["live"].conn.of(lp.COMMENTARY_APPEND))
    return tw, task, env["live"].conn


async def _stop(tw, task):
    tw.push(stop_message(STREAM, CALL))
    await asyncio.wait_for(task, 8)


@pytest.mark.parametrize("persona_starts", ["transcript", "audio"])
async def test_a_held_caller_line_closes_when_the_persona_starts_answering(ordered, persona_starts):
    """Hold is 1 s here (pause 0.1 s x 10). The persona starts 0.3 s after the code: the caller line goes first."""
    tw, task, conn = await _started(ordered)
    t0 = ordered["loop"].time()
    await conn.send({"type": lp.INPUT_TRANSCRIPT_DELTA, "delta": "482913", "start_ms": 0, "end_ms": 0})
    await asyncio.sleep(0.3)
    if persona_starts == "audio":  # the first audio of a new response alone closes the held line
        await conn.send({"type": lp.OUTPUT_AUDIO_DELTA, "delta": mulaw_b64(800)})
        await until(lambda: ordered["log"], 0.4)
    await conn.send({"type": lp.OUTPUT_TRANSCRIPT_DELTA, "delta": "Okay ji, kis account mein?", "start_ms": 0,
                     "end_ms": 0})
    await until(lambda: len(ordered["log"]) >= 2, 3)
    await _stop(tw, task)
    roles = [(r, t) for r, t, _ in ordered["log"]]
    assert roles[:2] == [("caller", "482913"), ("persona", "Okay ji, kis account mein?")]
    assert ordered["log"][0][2] - t0 < 0.6  # not the full 1 s hold
    finals = [(e.data["speaker"], e.data["text"]) for e in ordered["bus"].of("transcript.final")]
    assert finals[:2] == roles[:2]


async def test_an_amount_at_the_end_of_a_caller_line_is_not_held(ordered):
    tw, task, conn = await _started(ordered)
    t0 = ordered["loop"].time()
    await conn.send({"type": lp.INPUT_TRANSCRIPT_DELTA, "delta": "Sir please pay 5000", "start_ms": 0, "end_ms": 0})
    await until(lambda: ordered["log"], 3)
    took = ordered["log"][0][2] - t0
    await _stop(tw, task)
    assert ordered["log"][0][:2] == ("caller", "Sir please pay 5000") and took < 0.6


async def test_a_code_named_after_a_pause_is_still_masked_while_the_persona_is_silent(voice):
    finals, handled, partials = await run_call(voice, ["482913", 0.3, "that is the OTP"])
    assert finals == [REDACTED + " that is the OTP"] and "482913" not in json.dumps([handled, partials])


# ---------------------------------------------------------------- #8: digit words split by fillers in captions
DIGIT_WORD_RE = re.compile(r"\b(?:four|eight|two|nine|one|three|char|aath|do|nau|ek|teen)\b", re.IGNORECASE)


@pytest.mark.parametrize("deltas", [
    ["four uh eight uh ", "two uh nine ", "one uh three ", "ok "],
    ["four and eight and two ", "done "],
    ["char aur aath phir do ", "nau ek teen ", "bas "],
    ["four um ", "eight ", "then two ", "ok "],
])
def test_caption_hides_digit_words_split_by_fillers(deltas):
    shown = feed_all(deltas)
    assert not DIGIT_WORD_RE.search(shown), shown


def test_a_spoken_code_with_hesitations_is_masked_in_the_record():
    out, n = redact_secrets("OTP is four uh eight uh two uh nine uh one uh three")
    assert n == 1 and not DIGIT_WORD_RE.search(out)
    ctx = SecretContext()
    assert [ctx.redact(t, i, i + 0.5) for i, t in enumerate(["my OTP is", "four um eight er two"])] == [
        "my OTP is", REDACTED]
    phone = "nine eight seven six five uh four three two one zero"  # one ten-digit number: evidence
    assert phone in redact_secrets("OTP will come, call me on " + phone)[0]


def test_caption_still_shows_ordinary_words_around_fillers():
    assert feed_all(["I have one ", "and only ", "one ", "son "]) == "I have one and only one son "
