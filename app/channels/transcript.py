"""Independent, dashboard-authorised analysis of redacted, user-supplied transcripts.

Roles and timestamps are claims made by the importer. They never establish delivery or sender identity.
The API stores the supplied order, assesses all turns together, and never generates or delivers a persona turn.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import weakref
from datetime import datetime, timezone
from typing import Callable, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

import app.orchestrator as orch
from app.channels.decision import case_decision
from app.detection import ensemble
from app.orchestrator import intent
from app.models import MAX_TEXT_CHARS, FinalVerdict
from app.persona.safety import chain_context, redact_secrets
from app.runtime import get_runtime

router = APIRouter()
_import_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


class ImportedMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["sender", "assistant"]
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    timestamp: str | None = Field(default=None, max_length=48, description="ISO 8601 with timezone")

    @field_validator("timestamp")
    @classmethod
    def timestamp_with_zone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                raise ValueError
            return parsed.astimezone(timezone.utc).isoformat()
        except (ValueError, OverflowError):
            raise ValueError("Use an ISO 8601 timestamp with a timezone offset") from None


class Transcript(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messages: list[ImportedMessage] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_messages(self):
        if not any(m.role == "sender" for m in self.messages):
            raise ValueError("At least one sender message is required")
        if any(not m.text.strip() for m in self.messages):
            raise ValueError("Messages cannot be blank")
        if sum(len(m.text) for m in self.messages) > 20_000:
            raise ValueError("Limit the transcript to 20000 characters")
        return self


def _prepare(body: Transcript, *, mask: Callable[[str], str] | None = None) -> tuple[list[dict], str]:
    history: dict[str, list[str]] = {"sender": [], "assistant": []}
    lines, kind = [], ""
    for msg in body.messages:
        previous = chain_context(history[msg.role])
        text, _ = redact_secrets(msg.text, previous)
        if mask:
            text = mask(text)
        history[msg.role].append(text)
        if msg.role == "sender":
            signal = intent.interpret(text, "\n".join(history["sender"][:-1][-6:]))
            kind = signal.kind if signal.transaction in ("denied", "failed") else orch._combine_help(kind, signal.kind)
        lines.append({"role": "scammer" if msg.role == "sender" else "persona",
                      "text": text, "source_timestamp": msg.timestamp})
    return lines, kind


async def _assess(st: orch.CaseState, lines: list[dict], kind: str) -> None:
    # This case already holds the complete imported history. Observe the claimed roles in order.
    st.observations.clear()
    previous = []
    for msg in lines:
        if msg["role"] == "scammer":
            st.last_scammer_mid = msg["id"]
            signal = intent.interpret(msg["text"], "\n".join(previous[-6:]))
            previous.append(msg["text"][:600])
            await orch._emit(st, "transcript.committed", {"message_id": msg["id"], "speaker": "sender",
                                                         "participant": signal.observation()})
            await orch._classify(st, msg["text"], None, None, reconcile=False)
        else:
            st.observations.append(orch.TurnObservation(role="persona", text=msg["text"]))
    if kind:
        # Consider a follow-up clarification before attributing anything from an earlier quoted request.
        await orch._enter_assistance(st, kind)
        if not st.snap.victim:
            raise HTTPException(503, "Could not save assistance status")
        return
    window = [{"role": m["role"], "text": m["text"]} for m in lines]
    final, reason = await orch._detect(ensemble.detect_opening(window, st.case_id), "transcript")
    data = orch._verdict_data(final or FinalVerdict(verdict="unknown", stage="final"))
    if reason:
        data["failure_reason"] = reason
    if final and final.reason_code == "possible_assistance":
        await orch._enter_assistance(st, "help")
        return
    result = orch._result_from(final, "final", st.next_seq(), "transcript", reason)
    if await orch._apply_detector(st, result, reconcile=False) is None:
        raise HTTPException(503, "Could not save transcript assessment")
    await orch._emit_detection(st, data)
    for msg in lines:
        if msg["role"] == "scammer":
            await orch._extract_and_store(st, msg["text"], msg["id"])


async def _import(lines: list[dict], kind: str, *, case_id: str | None = None) -> dict:
    store = get_runtime().store
    # A separate namespace cannot collide with any api:<sessionId>. Duplicate submissions after
    # restart find the same case. If interrupted, resume from its durable prefix without appending twice.
    # Public imports already have their own case. Equal transcripts in different sessions must stay independent.
    key = "playground:" + case_id if case_id else "import:" + hashlib.sha256(
        json.dumps(lines, sort_keys=True).encode()).hexdigest()
    async with _import_locks.setdefault(key, asyncio.Lock()):
        if case_id:
            case = await store.get_case(case_id)
            if not case or case["channel"] != "playground" or not case["imported"] or not case["synthetic"]:
                raise HTTPException(404, "Investigation not found")
        else:
            case = await store.latest_case("api", key) or await store.new_case("api", key)
        cid = case["id"]
        duplicate = case["status"] == "closed"
        if not duplicate:
            await store.update_case(cid, imported=1, synthetic=1)
            existing = await store.list_messages(cid)
            prefix = [{k: old[k] for k in ("role", "text", "source_timestamp")} for old in existing]
            if prefix != lines[:len(existing)]:
                raise HTTPException(409, "The earlier import no longer matches this transcript")
            for msg in lines[len(existing):]:
                await store.add_message(cid, **msg, provenance="imported",
                                        delivery="imported" if msg["role"] == "persona" else "")
            st = await orch._state(cid, case["channel"])
            await _assess(st, await store.list_messages(cid), kind)
            await orch._close(st, "transcript_imported")
            if not st.closed:
                raise HTTPException(503, "Could not finish transcript analysis")
            case = await store.get_case(cid)
        info = await case_decision(store, case)
        return {"case_id": cid, "imported": True, "duplicate": duplicate, "status": case["status"],
                "message_count": len(lines), "fraud_assessment": info.fraudAssessment,
                "assistance_kind": case["assistance_kind"], "confidence": info.confidence, "decision": info}


@router.post("/api/v1/investigations/analyse-transcript")
async def analyse_transcript(body: Transcript) -> dict:
    """Analyse up to 100 synthetic or redacted messages (20,000 characters total), in supplied order.

    Use sender for the unknown sender and assistant for replies already in the transcript. Supply only
    redacted text. Repeating the same masked content, roles and timestamps returns the existing case.
    The server-managed /honeypot session remains independent. No external channel sends a message.
    """
    lines, kind = _prepare(body)
    return await orch.state.run_shielded(_import(lines, kind))
