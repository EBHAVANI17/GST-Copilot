"""Text to speech (ADR 0060).

TTS_PROVIDER:
- "browser" (default): the page reads the answer with the browser's own voices
  (speechSynthesis; Indian English where the device has it). Free, offline, no upload.
- "openai": any OpenAI-compatible /audio/speech endpoint: OpenAI (tts-1), or a local
  server such as Kokoro-FastAPI. Returns MP3.
"""

from functools import lru_cache

import httpx

from gst_copilot.config import get_settings


class SpeechError(RuntimeError):
    pass


class OpenAICompatibleSpeaker:
    def __init__(
        self,
        base_url: str,
        model: str,
        voice: str,
        api_key: str = "",
        timeout: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"), headers=headers, timeout=timeout, transport=transport
        )
        self._model, self._voice = model, voice

    async def speak(self, text: str) -> bytes:
        payload = {
            "model": self._model,
            "voice": self._voice,
            "input": text,
            "response_format": "mp3",
        }
        try:
            r = await self._client.post("/audio/speech", json=payload)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise SpeechError(f"Speech failed: {type(exc).__name__}") from exc
        if not r.content:
            raise SpeechError("The speech server sent no audio")
        return r.content


@lru_cache
def get_speaker() -> OpenAICompatibleSpeaker | None:
    s = get_settings()
    if s.tts_provider != "openai":
        return None
    base = s.tts_base_url or s.llm_base_url
    if not base:
        return None
    return OpenAICompatibleSpeaker(
        base, s.tts_model, s.tts_voice, s.tts_api_key, s.stt_timeout_seconds
    )
