"""Speech to text (ADR 0060).

Providers (STT_PROVIDER):
- "off" (default): the server does not transcribe; the browser's own speech
  recognition is used where it exists (Chrome, Edge, Safari), otherwise no mic button.
- "openai": any OpenAI-compatible /audio/transcriptions endpoint running Whisper:
  OpenAI (whisper-1), Groq (whisper-large-v3-turbo), or a local server such as
  Speaches / faster-whisper-server. The audio goes only to the server you configure.
- "local": faster-whisper inside this process (pip install ".[voice]"). Free and
  private; the model is downloaded once. Needs ~1 GB RAM for "small", so not on a
  512 MB free host.
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Protocol

import httpx

from gst_copilot.config import get_settings
from gst_copilot.voice.text import GLOSSARY_PROMPT, fix_transcript

log = logging.getLogger("gst_copilot.voice")


class TranscriptionError(RuntimeError):
    pass


@dataclass(frozen=True)
class Transcript:
    text: str  # cleaned (fix_transcript)
    raw: str  # as the model wrote it
    language: str | None
    duration_ms: float  # how long transcription took
    provider: str


class Transcriber(Protocol):
    name: str

    async def transcribe(self, audio: bytes, filename: str, content_type: str) -> str: ...


class OpenAICompatibleTranscriber:
    name = "openai"

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        language: str = "en",
        timeout: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"), headers=headers, timeout=timeout, transport=transport
        )
        self._model, self._language = model, language

    async def transcribe(self, audio: bytes, filename: str, content_type: str) -> str:
        data = {"model": self._model, "prompt": GLOSSARY_PROMPT, "response_format": "json"}
        if self._language:
            data["language"] = self._language
        try:
            r = await self._client.post(
                "/audio/transcriptions",
                data=data,
                files={"file": (filename, audio, content_type)},
            )
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise TranscriptionError(f"Transcription failed: {type(exc).__name__}") from exc
        try:
            return str(r.json()["text"])
        except (ValueError, KeyError) as exc:
            raise TranscriptionError("The transcription server sent an unexpected reply") from exc


class LocalWhisperTranscriber:
    """faster-whisper in this process. Loaded on first use, then kept."""

    name = "local"

    def __init__(self, model: str, language: str = "en") -> None:
        self._model_name, self._language = model, language
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise TranscriptionError('Install the voice extra: pip install ".[voice]"') from exc
            self._model = WhisperModel(self._model_name, device="cpu", compute_type="int8")
        return self._model

    def _run(self, audio: bytes) -> str:
        import io

        model = self._load()
        segments, _info = model.transcribe(
            io.BytesIO(audio),
            language=self._language or None,
            initial_prompt=GLOSSARY_PROMPT,
            vad_filter=True,  # skip silence at the start and end
            beam_size=1,
        )
        return " ".join(s.text.strip() for s in segments)

    async def transcribe(self, audio: bytes, filename: str, content_type: str) -> str:
        return await asyncio.to_thread(self._run, audio)


@lru_cache
def get_transcriber() -> Transcriber | None:
    s = get_settings()
    if s.stt_provider == "openai":
        base = s.stt_base_url or s.llm_base_url
        if not base:
            log.warning("STT_PROVIDER=openai needs STT_BASE_URL; voice input is off")
            return None
        return OpenAICompatibleTranscriber(
            base, s.stt_model, s.stt_api_key, s.stt_language, s.stt_timeout_seconds
        )
    if s.stt_provider == "local":
        return LocalWhisperTranscriber(s.stt_model, s.stt_language)
    return None


async def transcribe(
    transcriber: Transcriber, audio: bytes, filename: str, content_type: str
) -> Transcript:
    t0 = time.perf_counter()
    raw = (await transcriber.transcribe(audio, filename, content_type)).strip()
    return Transcript(
        text=fix_transcript(raw),
        raw=raw,
        language=get_settings().stt_language or None,
        duration_ms=round((time.perf_counter() - t0) * 1000, 1),
        provider=transcriber.name,
    )


# Audio the browser records (MediaRecorder) or a user uploads, by its first bytes.
def sniff_audio(head: bytes) -> str | None:
    """'audio/webm', 'audio/ogg', 'audio/wav', 'audio/mpeg', 'audio/mp4' or None."""
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "audio/webm"
    if head.startswith(b"OggS"):
        return "audio/ogg"
    if head.startswith(b"RIFF") and head[8:12] == b"WAVE":
        return "audio/wav"
    if head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        return "audio/mpeg"
    if head[4:8] == b"ftyp":
        return "audio/mp4"
    return None


EXTENSION = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/wav": "wav",
    "audio/mpeg": "mp3",
    "audio/mp4": "m4a",
}
