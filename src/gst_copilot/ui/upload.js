/* Client upload page (ADR 0067). The link's token sits after "#", which browsers never
   send to the server; this page passes it in a header instead of a URL path. */
(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const token = decodeURIComponent((window.location.hash || '').slice(1));
  const state = { info: null, files: [] };
  const TYPES = /\.(pdf|jpe?g|png|webp|xlsx|csv)$/i;

  const mb = (n) => `${(n / (1024 * 1024)).toFixed(n < 1024 * 1024 ? 2 : 1)} MB`;
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

  function show(id) {
    ['up-loading', 'up-gone', 'up-main'].forEach((s) => $(s).classList.toggle('hidden', s !== id));
  }

  function gone(message) {
    if (message) $('up-gone-text').textContent = message;
    show('up-gone');
  }

  function setStatus(text, kind) {
    const el = $('up-status');
    el.textContent = text;
    el.className = `up-status${kind ? ` ${kind}` : ''}`;
  }

  function paintInfo() {
    const i = state.info;
    $('up-firm').textContent = i.firm;
    $('up-client').textContent = i.client;
    $('up-title').textContent = i.title;
    $('up-note').textContent = i.note;
    $('up-note').classList.toggle('hidden', !i.note);
    $('up-received').textContent = i.files_received
      ? `${plural(i.files_received, 'file', 'files')} received so far.`
      : 'Nothing received yet.';
    const until = new Date(i.expires_at).toLocaleDateString('en-IN', { day: 'numeric', month: 'long', year: 'numeric' });
    $('up-expires').textContent = `Link open until ${until}.`;
    $('up-limits').textContent = `PDF, photos, Excel or CSV. Up to ${i.max_files_per_upload} files at a time, ${i.max_file_mb} MB each.`;
    document.title = `Send documents to ${i.firm}`;
    paintChecklist();
  }

  // ADR 0072: the checklist, ticked as files arrive, and the "These files are for" choice.
  function paintChecklist() {
    const items = state.info.items || [];
    $('up-check').classList.toggle('hidden', !items.length);
    $('up-item-row').classList.toggle('hidden', !items.length);
    if (!items.length) return;
    const left = items.filter((it) => !it.files).length;
    $('up-check-head').textContent = left
      ? `${plural(left, 'item', 'items')} still needed, of ${items.length}`
      : 'Everything on the list has arrived. Thank you!';
    $('up-check-list').innerHTML = '';
    items.forEach((it) => {
      const li = document.createElement('li');
      li.className = it.files ? 'done' : '';
      const mark = document.createElement('span');
      mark.className = 'up-check-mark';
      mark.setAttribute('aria-hidden', 'true');
      mark.textContent = it.files ? '\u2713' : '';
      const name = document.createElement('span');
      name.className = 'up-check-name';
      name.textContent = it.name;
      const got = document.createElement('span');
      got.className = 'up-check-got';
      got.textContent = it.files ? `${plural(it.files, 'file', 'files')} received` : 'Needed';
      li.append(mark, name, got);
      $('up-check-list').appendChild(li);
    });
    const select = $('up-item');
    const keep = select.value;
    select.innerHTML = '';
    items.forEach((it) => {
      const o = document.createElement('option');
      o.value = it.name;
      o.textContent = it.files ? `${it.name} (received)` : it.name;
      select.appendChild(o);
    });
    const other = document.createElement('option');
    other.value = '';
    other.textContent = 'Something else';
    select.appendChild(other);
    const firstMissing = items.find((it) => !it.files);
    select.value = keep && items.some((it) => it.name === keep) ? keep : (firstMissing ? firstMissing.name : items[0].name);
  }

  function paintFiles() {
    const max = state.info.max_file_mb * 1024 * 1024;
    let ok = state.files.length > 0 && state.files.length <= state.info.max_files_per_upload;
    $('up-list').innerHTML = '';
    state.files.forEach((f) => {
      const li = document.createElement('li');
      const name = document.createElement('span');
      name.textContent = f.name;
      const info = document.createElement('span');
      let problem = '';
      if (f.size > max) problem = `over ${state.info.max_file_mb} MB`;
      else if (!TYPES.test(f.name) && !/^image\//.test(f.type)) problem = 'not a PDF, photo, Excel or CSV';
      info.textContent = problem || mb(f.size);
      if (problem) { li.className = 'bad'; ok = false; }
      li.append(name, info);
      $('up-list').appendChild(li);
    });
    if (state.files.length > state.info.max_files_per_upload) {
      setStatus(`Choose up to ${state.info.max_files_per_upload} files at a time.`, 'err');
    } else {
      setStatus('');
    }
    $('up-send').disabled = !ok;
    $('up-send').textContent = state.files.length ? `Send ${plural(state.files.length, 'file', 'files')}` : 'Send files';
  }

  function send() {
    const form = new FormData();
    state.files.forEach((f) => form.append('files', f, f.name));
    form.append('sender_name', $('up-name').value.trim());
    form.append('note', $('up-msg').value.trim());
    const sentFor = (state.info.items || []).length ? $('up-item').value : '';
    if (sentFor) form.append('item', sentFor);
    try { localStorage.setItem('gstc.uploadName', $('up-name').value.trim()); } catch (_) { /* private mode */ }

    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/public/document-request/files');
    xhr.setRequestHeader('X-Upload-Token', token);
    $('up-send').disabled = true;
    $('up-progress').classList.remove('hidden');
    $('up-bar').style.width = '0%';
    setStatus('Sending...');
    xhr.upload.addEventListener('progress', (e) => {
      if (e.lengthComputable) $('up-bar').style.width = `${Math.round((e.loaded / e.total) * 100)}%`;
    });
    xhr.addEventListener('load', () => {
      $('up-progress').classList.add('hidden');
      let body = null;
      try { body = JSON.parse(xhr.responseText); } catch (_) { body = null; }
      if (xhr.status === 201 && body) {
        const parts = [];
        if (body.received.length) parts.push(`Sent ${plural(body.received.length, 'file', 'files')}. Thank you!`);
        if (body.already_had.length) parts.push(`${plural(body.already_had.length, 'file was', 'files were')} already received earlier.`);
        setStatus(parts.join(' '), 'ok');
        state.info.files_received = body.files_received;
        if (sentFor && body.received.length) {
          const it = state.info.items.find((x) => x.name === sentFor);
          if (it) it.files += body.received.length;
          $('up-item').value = ''; // pick the next missing item
        }
        state.files = [];
        $('up-files').value = '';
        $('up-list').innerHTML = '';
        $('up-send').textContent = 'Send more files';
        paintInfo();
        return;
      }
      if (xhr.status === 404) { gone(body && body.detail); return; }
      if (xhr.status === 429) { setStatus('Too many tries. Please wait a minute and send again.', 'err'); }
      else setStatus((body && typeof body.detail === 'string' && body.detail) || `Could not send (error ${xhr.status}). Please try again.`, 'err');
      $('up-send').disabled = false;
    });
    xhr.addEventListener('error', () => {
      $('up-progress').classList.add('hidden');
      setStatus('No connection. Check your internet and send again.', 'err');
      $('up-send').disabled = false;
    });
    xhr.send(form);
  }

  async function start() {
    if (!/^gdr_[A-Za-z0-9_-]{20,}$/.test(token)) { gone('This link is not complete. Open it again from the message your accountant sent, or ask for a new one.'); return; }
    let res;
    try {
      res = await fetch('/public/document-request', { headers: { 'X-Upload-Token': token }, credentials: 'omit' });
    } catch (_) {
      gone('No connection. Check your internet and open the link again.');
      return;
    }
    if (!res.ok) {
      let body = null;
      try { body = await res.json(); } catch (_) { body = null; }
      gone(res.status === 404 ? body && body.detail : 'Something went wrong. Please try again in a minute.');
      return;
    }
    state.info = await res.json();
    paintInfo();
    show('up-main');
    try { $('up-name').value = localStorage.getItem('gstc.uploadName') || ''; } catch (_) { /* private mode */ }

    const input = $('up-files');
    input.addEventListener('change', () => { state.files = Array.from(input.files); paintFiles(); });
    const drop = $('up-drop');
    drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('over'); });
    drop.addEventListener('dragleave', () => drop.classList.remove('over'));
    drop.addEventListener('drop', (e) => {
      e.preventDefault();
      drop.classList.remove('over');
      state.files = Array.from(e.dataTransfer.files);
      paintFiles();
    });
    $('up-form').addEventListener('submit', (e) => { e.preventDefault(); if (!$('up-send').disabled) send(); });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
