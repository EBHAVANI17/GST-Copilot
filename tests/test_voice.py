# ruff: noqa: F811  (pytest fixtures imported from test_workspace)
"""ADR 0060: spoken questions (Whisper) and answers read aloud. No real model: the
OpenAI-compatible servers are faked at the HTTP level."""

import json
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from test_workspace import app, auth, client, signup  # noqa: F401

from gst_copilot.voice.stt import (
    OpenAICompatibleTranscriber,
    TranscriptionError,
    get_transcriber,
    sniff_audio,
    transcribe,
)
from gst_copilot.voice.text import GLOSSARY_PROMPT, fix_transcript, speech_text
from gst_copilot.voice.tts import OpenAICompatibleSpeaker, get_speaker

WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 400  # the start of a browser recording
MP3 = b"ID3\x04" + b"\x00" * 200


@pytest.mark.parametrize(
    ("heard", "fixed"),
    [
        ("can i claim i t c on g s t r three b", "can i claim ITC on GSTR-3B"),
        ("what is the G.S.T.I.N of my client", "what is the GSTIN of my client"),
        ("gst r 1 due date for november", "GSTR-1 due date for november"),
        ("gstr 9c applicability", "GSTR-9C applicability"),
        ("e way bills above 50000 rupees", "e-way bills above 50000 rupees"),
        ("reply to asmt 10 and d r c 1", "reply to ASMT-10 and DRC-01"),
        ("I.T.C. reversal under rule 42", "ITC reversal under rule 42"),
        ("is an e invoice needed", "is an e-invoice needed"),
        ("What is the time limit for ITC?", "What is the time limit for ITC?"),
    ],
)
def test_transcripts_get_gst_terms_back(heard: str, fixed: str) -> None:
    assert fix_transcript(heard) == fixed


def test_answers_are_read_without_tags_or_markdown() -> None:
    answer = (
        "**Yes.** ITC is allowed u/s 16 [CGST-ACT-2017#16], i.e. on Rs. 5,000 invoices; "
        "see r. 36 [CGST-RULES-2017#40, CGST-RULES-2017#41].\n- e.g. a tax invoice"
    )
    assert speech_text(answer) == (
        "Yes. ITC is allowed under section 16, that is on rupees 5,000 invoices; "
        "see rule 36. for example a tax invoice"
    )
    long = "This is one sentence. " * 400
    cut = speech_text(long, limit=1000)
    assert len(cut) <= 1000 and cut.endswith(".")


def test_audio_is_recognised_by_its_first_bytes() -> None:
    assert sniff_audio(WEBM[:16]) == "audio/webm"
    assert sniff_audio(b"OggS\x00\x02") == "audio/ogg"
    assert sniff_audio(b"RIFF\x24\x08\x00\x00WAVEfmt ") == "audio/wav"
    assert sniff_audio(MP3[:16]) == "audio/mpeg"
    assert sniff_audio(b"\x00\x00\x00\x20ftypM4A ") == "audio/mp4"
    assert sniff_audio(b"<html><script>") is None


async def test_whisper_request_carries_the_glossary_prompt() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = request.content.decode("latin-1")
        return httpx.Response(200, json={"text": "can I claim i t c on g s t r three b"})

    t = OpenAICompatibleTranscriber(
        "https://stt.example/v1/",
        "whisper-large-v3-turbo",
        "key-1",
        transport=httpx.MockTransport(handler),
    )
    result = await transcribe(t, WEBM, "question.webm", "audio/webm")
    assert seen["url"] == "https://stt.example/v1/audio/transcriptions"
    assert seen["auth"] == "Bearer key-1"
    for part in ('name="model"', "whisper-large-v3-turbo", 'name="language"', GLOSSARY_PROMPT):
        assert part in seen["body"]
    assert 'filename="question.webm"' in seen["body"]
    assert result.raw == "can I claim i t c on g s t r three b"
    assert result.text == "can I claim ITC on GSTR-3B" and result.provider == "openai"

    down = OpenAICompatibleTranscriber(
        "https://stt.example/v1", "m", transport=httpx.MockTransport(lambda r: httpx.Response(503))
    )
    with pytest.raises(TranscriptionError, match="HTTPStatusError"):
        await down.transcribe(WEBM, "q.webm", "audio/webm")


async def test_speech_request_is_openai_compatible() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["json"] = str(request.url), json.loads(request.content)
        return httpx.Response(200, content=MP3, headers={"content-type": "audio/mpeg"})

    sp = OpenAICompatibleSpeaker(
        "http://kokoro:8880/v1", "kokoro", "af_heart", transport=httpx.MockTransport(handler)
    )
    assert await sp.speak("Hello") == MP3
    assert seen["url"] == "http://kokoro:8880/v1/audio/speech"
    assert seen["json"] == {
        "model": "kokoro",
        "voice": "af_heart",
        "input": "Hello",
        "response_format": "mp3",
    }


class FakeTranscriber:
    name = "fake"

    def __init__(self, text: str = "what is i t c") -> None:
        self.text, self.calls = text, 0

    async def transcribe(self, audio: bytes, filename: str, content_type: str) -> str:
        self.calls += 1
        return self.text


class FakeSpeaker:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def speak(self, text: str) -> bytes:
        self.texts.append(text)
        return MP3


async def test_voice_endpoints(app: FastAPI, client: AsyncClient) -> None:
    token = await signup(client)
    h = auth(token)
    # Off by default: the page uses the browser's own speech.
    cfg = (await client.get("/voice/config", headers=h)).json()
    assert cfg == {"stt": "browser", "tts": "browser", "max_seconds": 60, "language": "en-IN"}
    files = {"file": ("q", WEBM, "audio/webm")}
    assert (await client.post("/voice/transcribe", headers=h, files=files)).status_code == 501
    assert (await client.post("/voice/speak", headers=h, json={"text": "hi"})).status_code == 501

    fake, speaker = FakeTranscriber(), FakeSpeaker()
    app.dependency_overrides[get_transcriber] = lambda: fake
    app.dependency_overrides[get_speaker] = lambda: speaker
    r = await client.post("/voice/transcribe", headers=h, files=files)
    assert r.status_code == 200, r.text
    assert r.json()["text"] == "what is ITC" and r.json()["raw"] == "what is i t c"

    # Not audio, empty, too big: refused before any model is called.
    calls = fake.calls
    bad = {"file": ("q.webm", b"<html><script>alert(1)</script>" * 10, "audio/webm")}
    assert (await client.post("/voice/transcribe", headers=h, files=bad)).status_code == 415
    empty = {"file": ("q", b"\x1a\x45\xdf\xa3", "audio/webm")}
    assert (await client.post("/voice/transcribe", headers=h, files=empty)).status_code == 422
    huge = {"file": ("q", WEBM + b"\x00" * (10 * 1024 * 1024), "audio/webm")}
    assert (await client.post("/voice/transcribe", headers=h, files=huge)).status_code == 413
    assert fake.calls == calls
    fake.text = "   "
    assert (await client.post("/voice/transcribe", headers=h, files=files)).status_code == 422

    r = await client.post(
        "/voice/speak", headers=h, json={"text": "**Yes** under s. 16 [CGST-ACT-2017#16]."}
    )
    assert r.status_code == 200 and r.content == MP3
    assert r.headers["content-type"] == "audio/mpeg"
    assert speaker.texts == ["Yes under section 16."]
    assert (await client.post("/voice/speak", headers=h, json={"text": "[A#1]"})).status_code == 422

    # Signed out: refused like /ask.
    client.cookies.clear()
    assert (await client.post("/voice/transcribe", files=files)).status_code == 401
    assert (await client.get("/voice/config")).status_code == 401


async def test_microphone_allowed_for_this_site_only(client: AsyncClient) -> None:
    r = await client.get("/health")
    assert "microphone=(self)" in r.headers["permissions-policy"]
    assert "camera=()" in r.headers["permissions-policy"]
    assert "media-src 'self' blob:" in r.headers["content-security-policy"]
