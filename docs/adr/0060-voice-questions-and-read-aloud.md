# ADR 0060: Spoken questions (Whisper) and answers read aloud

Status: accepted (v0.55.0)

## Context

Staff ask GST questions while reading a notice or talking to a client, and some prefer
speaking to typing long questions. Some prefer listening to a long answer. Speech models
also mishear GST terms ("I T C", "G S T R three B"), and the law search needs exact terms.

## Decision

1. **Speech to text, three ways.** `STT_PROVIDER=off` (default) uses the browser's own
   recognition, so the free deployment needs nothing new. `openai` calls any
   OpenAI-compatible `/audio/transcriptions` server (OpenAI, Groq, a local Speaches),
   which covers Whisper hosted and self-hosted with one client. `local` runs
   faster-whisper in the process for machines with the memory.
2. **GST-aware transcription.** Whisper gets a short glossary as its `prompt`, and the
   transcript goes through `fix_transcript`, which restores ITC, GSTIN, GSTR-3B,
   ASMT-10, DRC-01, e-way bill and similar from their spoken forms.
3. **Check before asking.** The transcript fills the question box; it is not asked
   automatically. A misheard number ("rule 42" for "rule 43") would give a confident
   answer to the wrong question.
4. **Text to speech.** The browser's `speechSynthesis` (Indian English voice where the
   device has one) by default: free, offline, nothing uploaded. Optionally an
   OpenAI-compatible `/audio/speech` server (Kokoro-FastAPI locally, or OpenAI).
   `speech_text` removes citation tags and Markdown and expands "u/s", "Rs.", "s. 16",
   "i.e."; the same rules are in voice.js for the browser voice.
5. **Security.** `Permissions-Policy` now allows the microphone for this site only
   (`microphone=(self)`); the CSP gains `media-src 'self' blob:` for server audio. Uploads
   are sniffed by their first bytes (WebM, Ogg, WAV, MP3, M4A) and capped at 10 MB;
   anything else is refused before a model sees it. Same sign-in and rate limit as /ask.
   Audio is never stored.

## Verification

- Unit tests: transcript fixes, speech text, audio sniffing, the exact OpenAI-compatible
  requests (multipart fields, glossary prompt, auth header, errors), and the endpoints
  (off by default, refusals, sign-in).
- Browser test: Chromium's fake microphone records real WebM through MediaRecorder,
  which is uploaded; the transcript fills the box; Listen speaks the cleaned answer in
  en-IN and stops on a second click.
- Not verified here: a real Whisper model (model downloads were not reachable from the
  build environment). The client follows the OpenAI audio API that Groq, OpenAI and
  Speaches implement.

## Consequences

- With the browser default, recognition quality and privacy depend on the browser
  (Chrome sends audio to Google's speech service). Firms that need audio to stay in
  house should run Speaches or `STT_PROVIDER=local`.
- `STT_PROVIDER=local` needs about 1 GB of RAM for the small model: not for the 512 MB
  free host.
