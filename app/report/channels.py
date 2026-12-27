"""Case communication counts from committed messages and channel receipts, with no provider identifiers.

Read under the caller's store snapshot. These observations can change after closure. They belong to the
export snapshot and the report at writing time, never the input revision that triggers a model request.
"""
from __future__ import annotations

import json
from collections import Counter

from app.stats import parse_utc

_SMS_ACCEPTED = {"accepted", "scheduled", "queued", "sending", "sent", "delivered", "undelivered"}


async def _sms(store, cid: str, replies: list[dict]) -> dict:
    # Only the rows for this case's replies. Consent notices and commands are outside the conversation.
    rows = await store._all(
        "SELECT reply_id, outbound_sid IS NOT NULL AS accepted, estimated_segments, reported_segments "
        "FROM sms_inbox WHERE case_id=? AND reply_id IS NOT NULL", (cid,))
    receipts = {r["reply_id"]: r for r in rows}
    accepted = sum(bool(receipts.get(m["id"], {}).get("accepted")) or m.get("delivery") in _SMS_ACCEPTED
                   for m in replies)
    result = {"accepted": accepted}
    for field in ("estimated_segments", "reported_segments"):
        counts = [r[field] for r in receipts.values() if r[field] is not None]
        result[field] = sum(counts) if counts else None
        result[field + "_replies"] = len(counts)
    return result


async def _voice(store, cid: str, delivery: Counter) -> dict:
    # A single spoken line can overlap several audio responses. Count a response once, even if both
    # queued and settled observations were emitted. Do not count partial captions or infer call length.
    rows = await store._all("SELECT type, data FROM events WHERE case_id=? "
                            "AND type IN ('call.status','persona.playback') ORDER BY id", (cid,))
    duration = None
    voice = {}
    playback = {}
    for row in rows:
        data = json.loads(row["data"])
        if row["type"] == "call.status":
            if data.get("voice_transport") in ("gather", "stream"):
                voice["voice_transport"] = data["voice_transport"]
                if data.get("practice") is True:
                    voice["practice"] = True
            seconds = data.get("duration_seconds")
            if type(seconds) is int and seconds >= 0:
                duration = seconds
        else:
            seq, state = data.get("response_seq"), data.get("state")
            if type(seq) is int and (state in ("played", "interrupted", "cleared", "unknown")
                                     or state == "queued" and seq not in playback):
                playback[seq] = state
    # Older cases have line-level outcomes only. "spoken" alone does not establish playback.
    counts = Counter(playback.values()) if playback else delivery
    return {**voice, "duration_seconds": duration, "duration_source": "call.status" if duration is not None else None,
            "playback_source": "persona.playback" if playback else "messages.delivery",
            "played": counts["played"], "interrupted": counts["interrupted"], "cleared": counts["cleared"],
            "unknown": sum(counts.values()) - counts["played"] - counts["interrupted"] - counts["cleared"]}


async def channel_stats(store, case: dict, messages: list[dict]) -> dict:
    """Outgoing counts recorded responses, including unsent ones. Acceptance and final outcomes can overlap."""
    incoming = sum(m["role"] == "scammer" for m in messages)
    replies = [m for m in messages if m["role"] == "persona"]
    if case.get("imported"):
        return {"incoming": 0, "outgoing": 0, "imported_sender": incoming, "imported_assistant": len(replies)}
    delivery = Counter(m.get("delivery") or "unknown" for m in replies)
    stats = {"incoming": incoming, "outgoing": len(replies), "delivery": dict(delivery)}
    channel = case["channel"]
    if channel == "call":
        # Only final transcript lines enter the message store, including final lines at hang-up.
        return {**stats, "final_transcript_segments": incoming + len(replies),
                **await _voice(store, case["id"], delivery)}

    start, end = parse_utc(case.get("created_at")), parse_utc(case.get("completed_at"))
    elapsed = (end - start).total_seconds() if start and end and end >= start else None
    stats.update(duration_seconds=elapsed, duration_source="case_timestamps" if elapsed is not None else None,
                 failed=delivery["failed"] + delivery["undelivered"], canceled=delivery["canceled"],
                 pending=delivery["pending"] + delivery["submitted"], unknown=delivery["unknown"])
    if channel == "sms":
        stats.update(await _sms(store, case["id"], replies), delivered=delivery["delivered"])
    elif channel == "telegram":
        if case.get("synthetic"):
            stats["practice"] = True
        # Older Bot API responses were recorded as "sent". Telegram does not provide read receipts.
        stats["accepted"] = delivery["accepted"] + delivery["sent"]
    elif channel == "api":
        stats["returned"] = delivery["returned"]
    return stats
