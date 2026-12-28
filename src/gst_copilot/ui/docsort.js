/* Sort scanned documents by type with CLIP (ADR 0061).
   Drop a client's pile of photos; each comes back as a tax invoice, e-way bill, bank
   statement, receipt, notice and so on, with how sure the model is. Low-confidence
   results say "Unsure" so a person checks them. Images stay in memory on the server. */
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const MAX_FILES = 20;
  const urls = [];

  function esc(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function setStatus(text, kind) {
    const el = $('docsort-status');
    el.textContent = text || '';
    el.dataset.kind = kind || '';
    el.hidden = !text;
  }

  function clearThumbs() {
    while (urls.length) URL.revokeObjectURL(urls.pop());
  }

  function render(files, results) {
    clearThumbs();
    const counts = {};
    results.forEach((r) => { counts[r.title] = (counts[r.title] || 0) + 1; });
    const summary = Object.entries(counts)
      .sort((a, b) => b[1] - a[1])
      .map(([t, n]) => `<span class="docsort-chip">${esc(t)} <b>${n}</b></span>`)
      .join('');
    const cards = results.map((r, i) => {
      const url = URL.createObjectURL(files[i]);
      urls.push(url);
      const pct = Math.round(r.confidence * 100);
      const others = r.top.slice(r.key === 'unsure' ? 0 : 1)
        .map((g) => `${esc(g.title)} ${Math.round(g.confidence * 100)}%`).join(', ');
      return `<article class="docsort-card${r.key === 'unsure' ? ' unsure' : ''}" style="--i:${i}">
        <img src="${url}" alt="" loading="lazy">
        <div class="docsort-body">
          <div class="docsort-type">${esc(r.title)}<span class="docsort-pct">${pct}%</span></div>
          <div class="docsort-bar"><i style="width:${pct}%"></i></div>
          <div class="docsort-name" title="${esc(r.filename)}">${esc(r.filename)}</div>
          <p class="docsort-advice">${esc(r.advice)}</p>
          ${others ? `<p class="docsort-others">Also possible: ${others}</p>` : ''}
        </div>
      </article>`;
    }).join('');
    $('docsort-results').innerHTML = `<div class="docsort-summary">${summary}</div><div class="docsort-grid">${cards}</div>`;
  }

  async function sort(fileList) {
    const files = Array.from(fileList).filter((f) => /^image\/(jpeg|png|webp)$/.test(f.type));
    if (!files.length) { setStatus('Choose JPEG, PNG or WebP photos or scans.', 'error'); return; }
    if (files.length > MAX_FILES) { setStatus(`Up to ${MAX_FILES} images at a time.`, 'error'); return; }
    const form = new FormData();
    files.forEach((f) => form.append('files', f, f.name));
    setStatus(`Sorting ${files.length} image${files.length > 1 ? 's' : ''}...`, 'live');
    $('docsort-results').innerHTML = '';
    try {
      const r = await fetch('/documents/classify', { method: 'POST', body: form });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.detail || `Sorting failed (${r.status}).`);
      render(files, data.results);
      const unsure = data.results.filter((x) => x.key === 'unsure').length;
      setStatus(unsure ? `Done. ${unsure} ${unsure === 1 ? 'needs' : 'need'} a look by eye.` : 'Done.', 'done');
    } catch (err) {
      setStatus(err.message, 'error');
    }
  }

  async function bind() {
    const zone = $('dz-docsort');
    if (!zone) return;
    const input = $('input-docsort');
    zone.addEventListener('click', () => input.click());
    zone.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
    input.addEventListener('change', () => { if (input.files.length) sort(input.files); input.value = ''; });
    zone.addEventListener('dragover', (e) => { e.preventDefault(); zone.classList.add('dragover'); });
    zone.addEventListener('dragleave', () => zone.classList.remove('dragover'));
    zone.addEventListener('drop', (e) => { e.preventDefault(); zone.classList.remove('dragover'); sort(e.dataTransfer.files); });
    // Ask only once signed in: a signed-out request would just be refused.
    if (document.body.dataset.wsReady !== '1') {
      new MutationObserver((_, obs) => {
        if (document.body.dataset.wsReady === '1') { obs.disconnect(); loadTypes(zone); }
      }).observe(document.body, { attributes: true, attributeFilter: ['data-ws-ready'] });
      return;
    }
    loadTypes(zone);
  }

  async function loadTypes(zone) {
    try {
      const r = await fetch('/documents/types');
      if (!r.ok) return;
      const data = await r.json();
      $('docsort-types').textContent = data.types.filter((t) => t.key !== 'not_document').map((t) => t.title).join(' / ');
      if (!data.enabled) {
        zone.classList.add('disabled');
        zone.setAttribute('aria-disabled', 'true');
        setStatus('Document sorting is off on this server. An admin turns it on with DOC_CLASSIFIER=clip (see docs/document-sorting.md).', 'info');
      }
    } catch (_) { /* signed out or offline */ }
  }

  window.gstcDocSort = { sort };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();
}());
