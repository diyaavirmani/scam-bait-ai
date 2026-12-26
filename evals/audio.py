"""Audio benchmark manifest: format and loader. Infrastructure only; no audio benchmark has been run.

A manifest (see testset/v3/audio_manifest.example.json) lists three kinds of entries:
- authorised_recording: a real recording used with written authorisation. Needs consent details, a PII review
  flag, an audio file with a recognised extension, its sha256, duration and sample rate.
- generated_audio: synthetic speech generated from a v3 case script. Needs the generator (tool, voice), the case it
  was generated from, and the same file fields. Always synthetic.
- timing_fixture: deterministic timing only (segments with start/end per speaker). Has NO audio file and is
  never counted as audio.
Rules: a text-only v3 case is never labelled as audio (EvalCase.audio_id stays None; the link lives here). An entry
whose file is not present (available: false) is declared but excluded from any benchmark set and reported as such.
With check_files=True every available entry's file must exist and match its sha256.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

AUDIO_EXTENSIONS = (".wav", ".flac", ".mp3", ".ogg", ".opus", ".m4a", ".ulaw", ".mulaw")


class Consent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    authorised_by: str
    reference: str
    date: str
    scope: str


class Generator(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: str
    voice: str
    script_case_id: str


class Segment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    speaker: Literal["caller", "persona", "silence", "noise"]
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    text: str = ""

    @model_validator(mode="after")
    def _order(self) -> "Segment":
        if self.end_ms < self.start_ms:
            raise ValueError("segment ends before it starts")
        return self


class AudioEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audio_id: str
    kind: Literal["authorised_recording", "generated_audio", "timing_fixture"]
    case_id: Optional[str] = None
    available: bool = False
    path: Optional[str] = None
    sha256: Optional[str] = None
    duration_ms: Optional[int] = Field(default=None, ge=0)
    sample_rate_hz: Optional[int] = Field(default=None, gt=0)
    channels: Optional[int] = Field(default=None, gt=0)
    language: Optional[str] = None
    synthetic: bool
    licence: str
    pii_reviewed: bool = False
    consent: Optional[Consent] = None
    generator: Optional[Generator] = None
    segments: list[Segment] = Field(default_factory=list)
    notes: str = ""

    @model_validator(mode="after")
    def _rules(self) -> "AudioEntry":
        if self.kind == "timing_fixture":
            if self.path or self.sha256 or self.available:
                raise ValueError("a timing fixture has no audio file and is never available as audio")
            if not self.segments:
                raise ValueError("a timing fixture needs segments")
            return self
        if not self.path or not self.path.lower().endswith(AUDIO_EXTENSIONS):
            raise ValueError(f"{self.kind} needs an audio file path ending in one of {AUDIO_EXTENSIONS}")
        if self.available and not (self.sha256 and len(self.sha256) == 64):
            raise ValueError("an available audio entry needs its sha256")
        if self.available and not (self.duration_ms and self.sample_rate_hz):
            raise ValueError("an available audio entry needs duration_ms and sample_rate_hz")
        if self.kind == "authorised_recording":
            if self.consent is None:
                raise ValueError("an authorised recording needs consent details")
            if not self.pii_reviewed:
                raise ValueError("an authorised recording must be PII-reviewed before use")
            if self.synthetic:
                raise ValueError("an authorised recording is not synthetic")
        if self.kind == "generated_audio":
            if self.generator is None:
                raise ValueError("generated audio names its generator")
            if not self.synthetic:
                raise ValueError("generated audio is synthetic")
            if self.case_id and self.generator.script_case_id != self.case_id:
                raise ValueError("generated audio must come from the case it is linked to")
        return self

    @property
    def is_audio(self) -> bool:
        return self.kind != "timing_fixture"


class AudioManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    manifest_version: str
    description: str = ""
    entries: list[AudioEntry]


def load_manifest(path, case_ids: Optional[set] = None, check_files: bool = False) -> dict:
    """Validate a manifest. Returns {manifest, benchmark_audio, timing_fixtures, declared_unavailable, errors}."""
    path = pathlib.Path(path)
    manifest = AudioManifest.model_validate(json.loads(path.read_text(encoding="utf-8")))
    errors = []
    ids = [e.audio_id for e in manifest.entries]
    errors += [f"duplicate audio_id {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    for e in manifest.entries:
        if case_ids is not None and e.case_id and e.case_id not in case_ids:
            errors.append(f"{e.audio_id}: unknown case_id {e.case_id}")
        if check_files and e.available:
            f = (path.parent / e.path) if not pathlib.Path(e.path).is_absolute() else pathlib.Path(e.path)
            if not f.is_file():
                errors.append(f"{e.audio_id}: file {e.path} missing")
            elif hashlib.sha256(f.read_bytes()).hexdigest() != e.sha256:
                errors.append(f"{e.audio_id}: sha256 mismatch")
    return {"manifest": manifest, "errors": errors,
            "benchmark_audio": [e.audio_id for e in manifest.entries if e.is_audio and e.available],
            "timing_fixtures": [e.audio_id for e in manifest.entries if e.kind == "timing_fixture"],
            "declared_unavailable": [e.audio_id for e in manifest.entries if e.is_audio and not e.available]}
