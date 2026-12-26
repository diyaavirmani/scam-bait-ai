"""Speech provider interface: the shapes a speech-to-text, text-to-speech or realtime (speech-to-speech) voice
provider must have, and a registry whose default is the existing GPT-Live path in app/voice.

Nothing here is wired into the call path, opens a connection or needs a dependency. app/voice/bridge.py keeps
driving GPT-Live directly; RealtimeVoiceSession describes that same shape so another provider could be compared
behind it later. docs/foundation/VOICE_PROVIDERS.md lists what candidate providers document and what a fair
comparison would measure; no live comparison has been run."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import AsyncIterator, Callable, Literal, Optional, Protocol, runtime_checkable

DEFAULT_PROVIDER = "gpt-live"


@dataclass(frozen=True)
class AudioFormat:
    encoding: Literal["mulaw", "alaw", "linear16"] = "mulaw"
    sample_rate: int = 8000
    channels: int = 1


# Twilio Media Streams audio: audio/x-mulaw, 8000 Hz, mono, base64 payloads. GPT-Live takes it as audio/pcmu 8000.
TELEPHONY = AudioFormat()


@dataclass(frozen=True)
class Transcript:
    text: str
    final: bool
    language: Optional[str] = None  # BCP-47 code when the provider reports one, for example "hi-IN"
    start_ms: Optional[int] = None
    end_ms: Optional[int] = None


VoiceEventKind = Literal["started", "audio", "caller_transcript", "agent_transcript", "speech_started", "closed",
                         "error"]


@dataclass(frozen=True)
class VoiceEvent:
    """A provider event normalised for the bridge: audio to play, a transcript delta of either side, the caller
    starting to speak (barge-in), the session closing, or an error."""
    kind: VoiceEventKind
    audio_b64: Optional[str] = None
    transcript: Optional[Transcript] = None
    detail: Optional[str] = None


@runtime_checkable
class SpeechStream(Protocol):
    """A streaming recognition session: audio in, partial and final transcripts out."""

    async def send(self, audio: bytes) -> None: ...

    def results(self) -> AsyncIterator[Transcript]: ...

    async def close(self) -> None: ...


@runtime_checkable
class SpeechToText(Protocol):
    name: str

    async def transcribe(self, audio: bytes, fmt: AudioFormat, language: Optional[str] = None) -> Transcript: ...

    def stream(self, fmt: AudioFormat, language: Optional[str] = None) -> SpeechStream: ...


@runtime_checkable
class TextToSpeech(Protocol):
    name: str

    async def synthesize(self, text: str, fmt: AudioFormat, language: str, voice: Optional[str] = None) -> bytes: ...


@runtime_checkable
class RealtimeVoiceSession(Protocol):
    """A speech-to-speech session in the shape app/voice/bridge.py drives GPT-Live: start with the neutral, disclosed
    assistant instructions (app/voice/modes.py) and the audio format, stream caller audio in, append instructions
    (conversation-mode changes such as the persona, and orchestrator nudges) and commentary (the greeting), read
    normalised events, close."""

    async def start(self, instructions: str, fmt: AudioFormat, voice: Optional[str] = None) -> None: ...

    async def send_audio(self, audio_b64: str) -> None: ...

    async def append_instructions(self, text: str) -> None: ...

    async def append_commentary(self, text: str) -> None: ...

    def events(self) -> AsyncIterator[VoiceEvent]: ...

    async def close(self) -> None: ...


@dataclass(frozen=True)
class VoiceProvider:
    """A registry entry. kind "realtime" is one speech-to-speech session; "cascade" is speech-to-text, the chat
    persona and text-to-speech in turn. The factories are None until a provider is actually implemented."""
    name: str
    kind: Literal["realtime", "cascade"]
    description: str
    implemented_in: str = ""  # where the working code lives, if anywhere
    languages: tuple = ()  # BCP-47 codes the provider documents for this use; empty when not yet checked
    telephony_format: Optional[AudioFormat] = None  # the 8 kHz format it accepts without resampling, if documented
    session_factory: Optional[Callable[..., RealtimeVoiceSession]] = None
    stt_factory: Optional[Callable[..., SpeechToText]] = None
    tts_factory: Optional[Callable[..., TextToSpeech]] = None
    notes: tuple = field(default_factory=tuple)


GPT_LIVE = VoiceProvider(
    name=DEFAULT_PROVIDER,
    kind="realtime",
    description="OpenAI GPT-Live over WebSocket; Twilio mu-law 8 kHz passed through as audio/pcmu 8000",
    implemented_in="app/voice/bridge.py, app/voice/live_protocol.py",
    telephony_format=TELEPHONY,
    notes=("the only voice path in use; the bridge talks to it directly, not through this registry",),
)


class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: dict[str, VoiceProvider] = {}
        self.default = DEFAULT_PROVIDER

    def register(self, provider: VoiceProvider) -> None:
        self._providers[provider.name] = provider

    def get(self, name: Optional[str] = None) -> VoiceProvider:
        key = name or self.default
        if key not in self._providers:
            raise KeyError(f"unknown voice provider: {key}")
        return self._providers[key]

    def names(self) -> list[str]:
        return sorted(self._providers)


registry = ProviderRegistry()
registry.register(GPT_LIVE)
