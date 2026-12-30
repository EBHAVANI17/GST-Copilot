"""Voice endpoints (ADR 0060): speak a question, hear an answer.

GET  /voice/config      what this server offers, so the page can pick its mic and
                        speaker (server, browser, or none)
POST /voice/transcribe  audio (webm, ogg, wav, mp3, m4a; up to 10 MB) -> text
POST /voice/speak       {"text": ...} -> audio/mpeg (only with TTS_PROVIDER=openai)

The audio is transcribed and dropped: nothing is stored. Same sign-in and rate limit
as /ask.
"""

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, Field

from gst_copilot.config import get_settings
from gst_copilot.voice.stt import (
    EXTENSION,
    Transcriber,
    TranscriptionError,
    get_transcriber,
    sniff_audio,
    transcribe,
)
from gst_copilot.voice.text import speech_text
from gst_copilot.voice.tts import OpenAICompatibleSpeaker, SpeechError, get_speaker
from gst_copilot.workspace.deps import ToolUser

log = logging.getLogger("gst_copilot.voice")
router = APIRouter(prefix="/voice", tags=["voice"])

MAX_AUDIO_BYTES = 10 * 1024 * 1024  # about 10 minutes of browser Opus; we ask for 2


class VoiceConfig(BaseModel):
    stt: Literal["server", "browser"]  # "browser" = use the browser's recognition if any
    tts: Literal["server", "browser"]
    max_seconds: int
    language: str  # BCP 47 tag for browser recognition and voices, e.g. "en-IN"


class TranscriptOut(BaseModel):
    text: str
    raw: str
    language: str | None
    duration_ms: float
    provider: str


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


@router.get("/config", response_model=VoiceConfig)
async def voice_config(principal: ToolUser) -> VoiceConfig:
    s = get_settings()
    return VoiceConfig(
        stt="server" if get_transcriber() is not None else "browser",
        tts="server" if get_speaker() is not None else "browser",
        max_seconds=s.stt_max_seconds,
        language=s.voice_locale,
    )


@router.post("/transcribe", response_model=TranscriptOut)
async def transcribe_audio(
    file: UploadFile,
    principal: ToolUser,
    transcriber: Annotated[Transcriber | None, Depends(get_transcriber)],
) -> TranscriptOut:
    if transcriber is None:
        raise HTTPException(
            status.HTTP_501_NOT_IMPLEMENTED,
            "This server does not transcribe audio. Set STT_PROVIDER, or use the browser's.",
        )
    audio = await file.read(MAX_AUDIO_BYTES + 1)
    if len(audio) > MAX_AUDIO_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Audio over 10 MB.")
    if len(audio) < 100:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "No audio was recorded.")
    kind = sniff_audio(audio[:16])
    if kind is None:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Send WebM, Ogg, WAV, MP3 or M4A audio."
        )
    try:
        t = await transcribe(transcriber, audio, f"question.{EXTENSION[kind]}", kind)
    except TranscriptionError as exc:
        log.warning("Transcription failed: %s", exc)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    if not t.text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "No speech was heard.")
    return TranscriptOut(
        text=t.text, raw=t.raw, language=t.language, duration_ms=t.duration_ms, provider=t.provider
    )


@router.post("/speak", response_class=Response)
async def speak(
    body: SpeakIn,
    principal: ToolUser,
    speaker: Annotated[OpenAICompatibleSpeaker | None, Depends(get_speaker)],
) -> Response:
    if speaker is None:
        raise HTTPException(
            status.HTTP_501_NOT_IMPLEMENTED,
            "This server does not make speech. The page reads answers with the browser's voices.",
        )
    text = speech_text(body.text)
    if not text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Nothing to read aloud.")
    try:
        audio = await speaker.speak(text)
    except SpeechError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return Response(audio, media_type="audio/mpeg", headers={"cache-control": "no-store"})
