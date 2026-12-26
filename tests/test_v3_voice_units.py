"""v3 voice building blocks without sockets: pre-start buffer, captions, playback tracker, backchannels, VAD."""
import base64
import re

from app.voice import live_protocol as lp
from app.voice.audio_buffer import PreStartBuffer
from app.voice.captions import HELD_PLACEHOLDER, NUMBER_PLACEHOLDER, CaptionStream
from app.voice.playback import PlaybackTracker, delivery_for, is_backchannel
from app.voice.vad import FRAME_BYTES, MULAW_ABS, EnergyVAD, frame_energy


def frame(ms: int, byte: int = 0xFF) -> str:
    return base64.b64encode(bytes([byte]) * (ms * 8)).decode()


# ---------- pre-start buffer (DEFECT 6) ----------
def test_b64_len_matches_decoded_length():
    for n in range(0, 40):
        payload = base64.b64encode(b"\x7f" * n).decode()
        assert lp.b64_len(payload) == n


def test_prestart_buffer_keeps_newest_within_byte_and_duration_bound():
    buf = PreStartBuffer(max_ms=100)
    frames = [base64.b64encode(bytes([i]) * 160).decode() for i in range(8)]  # 8 x 20 ms
    for f in frames:
        assert buf.append(f)
    assert buf.size_bytes == 800 and buf.buffered_ms == 160 and buf.dropped_ms == 60
    out = []
    while (p := buf.pop()) is not None:
        out.append(p)
    assert out == frames[3:]  # newest 100 ms, oldest first
    buf.close()
    assert buf.append(frames[0]) is False and buf.pop() is None


def test_prestart_buffer_frame_count_bound_and_discard():
    buf = PreStartBuffer(max_ms=3000, max_frames=5)
    for _ in range(9):
        buf.append(frame(1))
    assert len(buf) == 5 and buf.dropped_bytes == 4 * 8
    assert buf.discard() == 5 and buf.closed and len(buf) == 0
    assert buf.append(frame(1)) is False


def test_prestart_buffer_oversized_frame():
    buf = PreStartBuffer(max_ms=10)
    buf.append(frame(5))
    buf.append(frame(50))
    assert len(buf) == 0 and buf.dropped_ms == 55


# ---------- captions (DEFECT 12) ----------
def feed_all(deltas):
    cs = CaptionStream()
    out = [cs.feed(d) for d in deltas]
    return cs, [o for o in out if o]


def test_caption_otp_split_across_three_deltas_never_shows_digits():
    cs, out = feed_all(["My OTP is 48", "29", "13 please note it "])
    shown = "".join(out)
    assert shown == cs.shown and not re.search(r"\d", shown)
    assert shown == "My " + HELD_PLACEHOLDER and cs.held


def test_caption_code_before_secret_word():
    cs, out = feed_all(["4829", "13 is ", "your one time password ", "ok "])
    assert not re.search(r"\d", "".join(out))
    assert cs.shown.startswith(NUMBER_PLACEHOLDER)


def test_caption_phone_split_and_trailing_word_held():
    cs, out = feed_all(["Call me on +91 900", "00 000", "01 tomorrow", " please"])
    shown = "".join(out)
    assert not re.search(r"\d", shown)
    assert shown == f"Call me on {NUMBER_PLACEHOLDER} {NUMBER_PLACEHOLDER} {NUMBER_PLACEHOLDER} tomorrow "
    assert "please" not in shown  # still the trailing word


def test_caption_only_grows_and_holds_back_partial_words():
    cs, out = feed_all(["Hel", "lo ", "this is the ba", "nk "])
    assert out == ["Hello ", "this is the ", "bank "]
    _, out2 = feed_all(["ab", "c12 ", "next "])
    assert "".join(out2) == f"{NUMBER_PLACEHOLDER} next "


def test_caption_hindi_secret_word_holds_rest():
    cs, out = feed_all(["मेरा ओटीपी ", "चार आठ दो ", "है "])
    assert "".join(out) == "मेरा " + HELD_PLACEHOLDER


def test_caption_password_value_held():
    cs, out = feed_all(["my password is hu", "nter two "])
    assert "hunter" not in "".join(out) and "hu" not in "".join(out).replace("my ", "")


# ---------- backchannels and playback tracking (DEFECT 5, DEFECT 8) ----------
def test_backchannels_and_noise_are_not_barge_in():
    for text in ["haan", "Hmm.", "ok ji", "accha", "achha", "yes", "[noise]", "...", "हाँ जी", "  ", "Uh-huh,"]:
        assert is_backchannel(text), text
    for text in ["wait", "haan but listen", "no", "who is this", "रुकिए"]:
        assert not is_backchannel(text), text


def test_tracker_played_only_after_every_mark_and_gap():
    tr = PlaybackTracker(gap_s=0.5)
    r, m1, _ = tr.add_audio(160, 0.0)
    _, m2, _ = tr.add_audio(160, 0.1)
    assert (m1, m2) == ("m1", "m2") and r.state == "queued" and tr.pending_marks == {"m1", "m2"}
    assert tr.ack("m1", 0.2) is None and r.marks_acked == 1
    assert tr.ack("m2", 0.3) is None  # drained, but more audio may still come within the gap
    assert tr.needs_settle_check() == 0.6
    assert tr.settle_due(0.65) is r and r.state == "played" and r.done.is_set()
    r2, m3, settled = tr.add_audio(160, 2.0)
    assert r2.seq == 2 and m3 == "m3" and settled == []


def test_tracker_new_response_after_gap_settles_drained_previous():
    tr = PlaybackTracker(gap_s=0.5)
    r1, m1, _ = tr.add_audio(160, 0.0)
    tr.ack(m1, 0.1)
    r2, _, settled = tr.add_audio(160, 0.7)
    assert settled == [r1] and r1.state == "played" and r2.seq == 2


def test_tracker_clear_once_and_echoed_marks_never_count_as_played():
    tr = PlaybackTracker(gap_s=0.5)
    r, m1, _ = tr.add_audio(800, 0.0)
    tr.add_audio(800, 0.05)
    assert tr.caller_speech("haan ", 0.2) is None  # backchannel
    assert tr.caller_speech("wait ", 0.3) is r
    cut = tr.clear("barge_in", 0.35)
    assert cut == [r] and r.state == "interrupted" and r.interrupted_after_ms == 350
    assert tr.pending_marks == set() and tr.clear("barge_in", 0.4) == []  # nothing left to clear
    assert tr.ack(m1, 0.45) is None and r.marks_acked == 0 and tr.unknown_marks == 1
    assert r.caller_first_at == 0.2
    assert tr.caller_speech("listen to me", 0.5) is None  # no playing response


def test_tracker_mode_clear_is_cleared_and_finalize_unknown():
    tr = PlaybackTracker(gap_s=0.5)
    r1, m1, _ = tr.add_audio(160, 0.0)
    assert tr.clear("mode_closed", 0.1)[0].state == "cleared"
    r2, m2, _ = tr.add_audio(160, 0.2)
    r3_resp, _, _ = tr.add_audio(160, 0.3)
    assert r3_resp is r2
    tr.ack(m2, 0.35)
    finished = tr.finalize(1.0)
    assert finished == [r2] and r2.state == "unknown"  # one of its marks never came back


def test_delivery_is_conservative():
    tr = PlaybackTracker(gap_s=0.5)
    a, ma, _ = tr.add_audio(160, 0.0)
    tr.ack(ma, 0.1)
    tr.settle_due(1.0)
    b, _, _ = tr.add_audio(160, 2.0)
    tr.clear("barge_in", 2.1)
    assert delivery_for([]) == "unknown"
    assert delivery_for([a]) == "played"
    assert delivery_for([a, b]) == "interrupted"
    c, _, _ = tr.add_audio(160, 5.0)
    assert delivery_for([a, c]) == "unknown"


# ---------- local VAD (pure Python mu-law energy) ----------
def test_mulaw_decode_table():
    assert MULAW_ABS[0xFF] == 0 and MULAW_ABS[0x7F] == 0
    assert MULAW_ABS[0x00] == 32124 and MULAW_ABS[0x80] == 32124
    assert frame_energy(bytes([0xFF]) * FRAME_BYTES) == 0
    assert frame_energy(bytes([0x80]) * FRAME_BYTES) == 32124


def test_vad_synthetic_frames():
    vad = EnergyVAD(threshold=900, min_speech_ms=200, hangover_ms=60)
    silence, loud = bytes([0xFF]) * FRAME_BYTES, bytes([0x90]) * FRAME_BYTES
    assert frame_energy(loud) > 900
    assert not any(vad.feed(silence) for _ in range(20))
    assert not any(vad.feed(loud) for _ in range(5))  # 100 ms: a short "haan"
    assert not any(vad.feed(silence) for _ in range(5))  # gap longer than the hangover resets
    fired = [vad.feed(loud) for _ in range(15)]
    assert fired.count(True) == 1 and fired.index(True) == 9  # fires once, at 200 ms
    assert vad.triggers == 1
    vad.feed(silence[:100])  # partial frames are carried over
    assert vad.feed(silence[100:] + silence) is False
