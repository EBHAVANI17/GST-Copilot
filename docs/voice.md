# Voice: ask by speaking, hear the answer (ADR 0060)

On the Research page:
- **Mic button** (in the question box): click, speak your question, click again. The
  words appear in the box. **Check them before pressing Ask**: a misheard section number
  changes the answer. Recording stops by itself after 60 seconds.
- **Listen** (under the answer): reads the answer aloud. Citation tags and formatting are
  skipped; "u/s 16" is read as "under section 16", "Rs. 5,000" as "rupees 5,000".
  Click again to stop. A new question stops the old answer.

GST words are put back into their written form after transcription: "I T C" → ITC,
"G S T R three B" → GSTR-3B, "asmt 10" → ASMT-10, "e way bill" → e-way bill. Whisper is
also given a short GST glossary as context, so it spells these right more often.

## Who does the listening and speaking

| Setting | What happens | Cost | Audio leaves the device? |
|---|---|---|---|
| (default) `STT_PROVIDER=off` | The browser's own speech recognition (Chrome, Edge, Safari) | Free | To the browser vendor's speech service |
| `STT_PROVIDER=openai` + OpenAI | Whisper `whisper-1` | Paid per minute | To OpenAI |
| `STT_PROVIDER=openai` + Groq | `whisper-large-v3-turbo` | Free tier | To Groq |
| `STT_PROVIDER=openai` + local Speaches | Whisper on your own machine | Free | No |
| `STT_PROVIDER=local` | faster-whisper inside the app (`pip install ".[voice]"`) | Free | No (needs about 1 GB RAM) |
| (default) `TTS_PROVIDER=browser` | The device's own voices, Indian English where installed | Free | No |
| `TTS_PROVIDER=openai` + Kokoro-FastAPI or OpenAI | A server voice (MP3) | Free locally / paid | To that server |

Examples:

```
# Groq (free tier): Whisper large v3 turbo
STT_PROVIDER=openai
STT_BASE_URL=https://api.groq.com/openai/v1
STT_API_KEY=<your Groq key>
STT_MODEL=whisper-large-v3-turbo

# Fully local: Speaches (faster-whisper behind an OpenAI-compatible API)
STT_PROVIDER=openai
STT_BASE_URL=http://localhost:8000/v1
STT_MODEL=Systran/faster-whisper-small.en

# Inside the app, no extra server (not on a 512 MB free host)
STT_PROVIDER=local
STT_MODEL=small.en

# Questions in Hindi or Hinglish: let Whisper detect the language
STT_LANGUAGE=
```

The Render free plan has 512 MB of memory: use the browser default or a hosted Whisper
(Groq) there, not `STT_PROVIDER=local`.

## Privacy

Recordings are transcribed and dropped: nothing is stored, and only the text you then
submit is logged like any typed question. The microphone is allowed for this site only
(`Permissions-Policy: microphone=(self)`), and only while you are recording.

## API

```
GET  /voice/config       {"stt": "server"|"browser", "tts": "server"|"browser", "max_seconds", "language"}
POST /voice/transcribe   multipart "file" (WebM, Ogg, WAV, MP3, M4A; up to 10 MB) -> {"text", "raw", ...}
POST /voice/speak        {"text": "..."} -> audio/mpeg
```

Same sign-in and rate limit as /ask. Files that are not audio are refused before any
model sees them.
