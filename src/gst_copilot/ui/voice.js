/* Voice (ADR 0060): speak a question, hear the answer.
   Mic: records with MediaRecorder and sends it to /voice/transcribe when the server
   transcribes (Whisper); otherwise uses the browser's own speech recognition, where
   it has one. The words go into the question box for a check before asking: a
   misheard section number would change the answer.
   Listen: reads the answer with the server's voice if it has one, else the browser's
   (Indian English where the device has it). Citation tags and Markdown are skipped. */
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  let config = null;
  const rec = { recorder: null, stream: null, chunks: [], timer: null, started: 0, recognition: null };
  const play = { audio: null, url: null, speaking: false };

  function status(text, kind) {
    const el = $('ask-voice-status');
    if (!el) return;
    el.textContent = text || '';
    el.dataset.kind = kind || '';
    el.hidden = !text;
  }

  async function getConfig() {
    if (config) return config;
    try {
      const r = await fetch('/voice/config');
      if (r.ok) config = await r.json();
    } catch (_) { /* offline: fall back to the browser below */ }
    return config || { stt: 'browser', tts: 'browser', max_seconds: 60, language: 'en-IN' };
  }

  // ---------------------------------------------------------------- the mic
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const canRecord = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);

  function setMic(state) {
    const mic = $('ask-mic');
    mic.dataset.state = state;
    mic.setAttribute('aria-pressed', String(state === 'recording'));
    mic.setAttribute('aria-label', state === 'recording' ? 'Stop recording' : 'Ask by voice');
    mic.title = state === 'recording' ? 'Stop and turn into text' : 'Ask by voice';
    mic.disabled = state === 'busy';
  }

  function tick() {
    const secs = Math.floor((Date.now() - rec.started) / 1000);
    const max = (config && config.max_seconds) || 60;
    status(`Listening ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')}. Click the mic again when you finish.`, 'live');
    if (secs >= max) stopRecording();
  }

  function putQuestion(text) {
    const box = $('ask-input');
    box.value = text;
    box.dispatchEvent(new Event('input', { bubbles: true }));
    box.focus();
    status('Check the question, then press Ask.', 'done');
  }

  async function startRecording() {
    const cfg = await getConfig();
    if (cfg.stt === 'server' && canRecord) return startServerRecording();
    if (Recognition) return startBrowserRecognition(cfg);
    status('Voice input needs a newer browser, or a transcription server (see docs/voice.md).', 'error');
  }

  async function startServerRecording() {
    try {
      rec.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    } catch (err) {
      status(err && err.name === 'NotAllowedError'
        ? 'Microphone blocked. Allow it in the browser\'s site settings to ask by voice.'
        : 'No microphone was found.', 'error');
      return;
    }
    const type = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg'].find((t) => MediaRecorder.isTypeSupported(t));
    rec.recorder = new MediaRecorder(rec.stream, type ? { mimeType: type } : undefined);
    rec.chunks = [];
    rec.recorder.addEventListener('dataavailable', (e) => { if (e.data.size) rec.chunks.push(e.data); });
    rec.recorder.addEventListener('stop', upload);
    rec.recorder.start(250);
    rec.started = Date.now();
    setMic('recording');
    tick();
    rec.timer = setInterval(tick, 500);
  }

  function stopRecording() {
    clearInterval(rec.timer);
    if (rec.recognition) { rec.recognition.stop(); return; }
    if (rec.recorder && rec.recorder.state !== 'inactive') rec.recorder.stop();
    if (rec.stream) rec.stream.getTracks().forEach((t) => t.stop());
  }

  async function upload() {
    setMic('busy');
    status('Turning speech into text...', 'live');
    const blob = new Blob(rec.chunks, { type: rec.recorder.mimeType || 'audio/webm' });
    rec.recorder = null;
    rec.stream = null;
    const form = new FormData();
    form.append('file', blob, 'question');
    try {
      const r = await fetch('/voice/transcribe', { method: 'POST', body: form });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.detail || `Transcription failed (${r.status}).`);
      putQuestion(data.text);
    } catch (err) {
      status(err.message, 'error');
    } finally {
      setMic('idle');
    }
  }

  function startBrowserRecognition(cfg) {
    const r = new Recognition();
    r.lang = cfg.language || 'en-IN';
    r.interimResults = true;
    r.continuous = false;
    const box = $('ask-input');
    const before = box.value;
    let finalText = '';
    r.addEventListener('result', (e) => {
      let interim = '';
      for (let i = e.resultIndex; i < e.results.length; i += 1) {
        if (e.results[i].isFinal) finalText += e.results[i][0].transcript;
        else interim += e.results[i][0].transcript;
      }
      box.value = (finalText + interim).trim() || before;
    });
    r.addEventListener('error', (e) => {
      status(e.error === 'not-allowed' ? 'Microphone blocked. Allow it in the site settings.' : 'Did not catch that. Try again.', 'error');
    });
    r.addEventListener('end', () => {
      clearInterval(rec.timer);
      rec.recognition = null;
      setMic('idle');
      if (finalText.trim()) putQuestion(finalText.trim());
      else if ($('ask-voice-status').dataset.kind === 'live') status('', '');
    });
    rec.recognition = r;
    r.start();
    rec.started = Date.now();
    setMic('recording');
    tick();
    rec.timer = setInterval(tick, 500);
  }

  // ---------------------------------------------------------------- listen
  function speechText(answer) {
    return (answer || '')
      .replace(/\s*\[[A-Z0-9][A-Z0-9-]*#\d+(?:\s*,\s*[A-Z0-9][A-Z0-9-]*#\d+)*\]/g, '')
      .replace(/`{1,3}/g, '')
      .replace(/\*\*|__|\*|#{1,6}\s*/g, '')
      .replace(/^\s*[-*\u2022]\s+/gm, '')
      .replace(/\bRs\.?\s*(?=\d)/g, 'rupees ')
      .replace(/\u20b9\s*(?=\d)/g, 'rupees ')
      .replace(/\bu\/s\.?\s*/gi, 'under section ')
      .replace(/\bs\.\s*(?=\d)/g, 'section ')
      .replace(/\br\.\s*(?=\d)/g, 'rule ')
      .replace(/\bi\.e\./gi, 'that is')
      .replace(/\be\.g\./gi, 'for example')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function setListen(on) {
    play.speaking = on;
    const b = $('ask-listen');
    b.classList.toggle('on', on);
    b.setAttribute('aria-pressed', String(on));
    b.querySelector('span').textContent = on ? 'Stop reading' : 'Listen';
  }

  function stopListening() {
    if (window.speechSynthesis) window.speechSynthesis.cancel();
    if (play.audio) { play.audio.pause(); play.audio = null; }
    if (play.url) { URL.revokeObjectURL(play.url); play.url = null; }
    setListen(false);
  }

  function pickVoice(lang) {
    const voices = window.speechSynthesis.getVoices();
    return voices.find((v) => v.lang === lang)
      || voices.find((v) => v.lang && v.lang.startsWith('en-IN'))
      || voices.find((v) => v.lang && v.lang.startsWith('en'))
      || null;
  }

  async function listen() {
    if (play.speaking) { stopListening(); return; }
    const text = speechText($('ask-answer-text').dataset.raw || $('ask-answer-text').textContent);
    if (!text) return;
    const cfg = await getConfig();
    setListen(true);
    if (cfg.tts === 'server') {
      try {
        const r = await fetch('/voice/speak', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text: $('ask-answer-text').dataset.raw || text }),
        });
        if (!r.ok) throw new Error(`Speech failed (${r.status})`);
        play.url = URL.createObjectURL(await r.blob());
        play.audio = new Audio(play.url);
        play.audio.addEventListener('ended', stopListening);
        await play.audio.play();
        return;
      } catch (_) {
        /* fall through to the browser's voice */
      }
    }
    if (!window.speechSynthesis) { setListen(false); status('This browser cannot read aloud.', 'error'); return; }
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = cfg.language || 'en-IN';
    const voice = pickVoice(u.lang);
    if (voice) u.voice = voice;
    u.rate = 1;
    u.addEventListener('end', () => setListen(false));
    u.addEventListener('error', () => setListen(false));
    window.speechSynthesis.speak(u);
  }

  function bind() {
    const mic = $('ask-mic');
    if (!mic) return;
    if (!canRecord && !Recognition) mic.hidden = true;
    setMic('idle');
    mic.addEventListener('click', () => {
      if (mic.dataset.state === 'recording') stopRecording();
      else startRecording();
    });
    $('ask-listen').addEventListener('click', listen);
    // A new question stops the old answer being read.
    $('ask-form').addEventListener('submit', () => { stopListening(); status('', ''); });
    if (window.speechSynthesis) window.speechSynthesis.getVoices(); // voices load lazily
  }

  window.gstcVoice = { speechText, stopListening };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();
}());
