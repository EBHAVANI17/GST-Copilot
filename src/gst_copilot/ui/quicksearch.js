/* Quick search (Ctrl+K, ADR 0057): jump to a section, or find a client (by name or
   GSTIN), a task or a notice. The server applies the same access rules as the lists. */
(function () {
  'use strict';
  const W = () => window.gstcWs;
  const $ = (id) => document.getElementById(id);
  const GROUP = { section: 'Go to', client: 'Clients', task: 'Tasks', notice: 'Notices' };
  const ICON = {
    section: '<path d="M4 10h12M11 5l5 5-5 5" stroke-linecap="round" stroke-linejoin="round"/>',
    client: '<path d="M3 17V6l7-3 7 3v11M7 17v-5h6v5M3 17h14" stroke-linejoin="round"/>',
    task: '<path d="M7 5h9M7 10h9M7 15h9" stroke-linecap="round"/><path d="M3 5l1 1 1.5-1.5M3 10l1 1 1.5-1.5M3 15l1 1 1.5-1.5" stroke-linecap="round" stroke-linejoin="round"/>',
    notice: '<path d="M3 5l7 5 7-5M3 5h14v10H3z" stroke-linejoin="round"/>',
  };
  const state = { hits: [], active: 0, seq: 0, timer: null, opener: null };

  function sections(q) {
    const words = q.toLowerCase();
    return [...document.querySelectorAll('#app-nav .nav-tab:not(.hidden)')]
      .map((t) => ({ kind: 'section', id: t.dataset.tab, title: t.textContent.trim(), sub: 'Section' }))
      .filter((s) => !words || s.title.toLowerCase().includes(words));
  }

  function paint() {
    const { h } = W();
    const box = $('qs-results');
    const q = $('qs-input').value.trim();
    if (!state.hits.length) {
      box.innerHTML = `<div class="qs-empty">${q.length >= 2 ? `Nothing matches "${h(q)}".` : 'Type at least 2 letters to search.'}</div>`;
      return;
    }
    let last = '';
    box.innerHTML = state.hits.map((hit, i) => {
      const head = hit.kind !== last ? `<div class="qs-group">${GROUP[hit.kind]}</div>` : '';
      last = hit.kind;
      return `${head}<button type="button" class="qs-hit${i === state.active ? ' on' : ''}" role="option" id="qs-hit-${i}" aria-selected="${i === state.active}" data-i="${i}">
        <span class="qs-icon qs-${hit.kind}" aria-hidden="true"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6">${ICON[hit.kind]}</svg></span>
        <span class="qs-text"><span class="qs-title">${h(hit.title)}</span><span class="qs-sub">${h(hit.sub)}</span></span>
        <span class="qs-enter" aria-hidden="true">&crarr;</span>
      </button>`;
    }).join('');
    $('qs-input').setAttribute('aria-activedescendant', `qs-hit-${state.active}`);
    const on = $(`qs-hit-${state.active}`);
    if (on) on.scrollIntoView({ block: 'nearest' });
  }

  async function run() {
    const q = $('qs-input').value.trim();
    const seq = ++state.seq;
    const local = sections(q);
    state.hits = local.slice(0, q ? 4 : 12);
    state.active = 0;
    paint();
    if (q.length < 2) return;
    try {
      const found = await W().api(`/search?q=${encodeURIComponent(q)}`);
      if (seq !== state.seq) return; // a newer query is on its way
      state.hits = [...local.slice(0, 3), ...found];
      state.active = 0;
      paint();
    } catch (_) { /* keep the sections */ }
  }

  function open() {
    if (!W() || !W().ws.me) return;
    state.opener = document.activeElement;
    $('qs').hidden = false;
    $('qs-input').value = '';
    run();
    requestAnimationFrame(() => $('qs-input').focus());
  }
  function close() {
    if ($('qs').hidden) return;
    $('qs').hidden = true;
    if (state.opener && state.opener.focus) state.opener.focus();
  }

  async function choose(i) {
    const hit = state.hits[i];
    if (!hit) return;
    close();
    const g = W();
    try {
      if (hit.kind === 'section') g.goto(hit.id);
      else if (hit.kind === 'client') { g.goto('tab-clients'); await g.openClient(hit.id); }
      else if (hit.kind === 'task') { g.goto('tab-tasks'); await g.openTask(hit.id); }
      else if (hit.kind === 'notice' && window.gstcNotices) { g.goto('tab-notices'); await window.gstcNotices.open(hit.id); }
    } catch (err) { g.toast(err.message, 'error'); }
  }

  function bind() {
    if (!$('qs')) return;
    $('qs-open').addEventListener('click', open);
    $('qs').addEventListener('mousedown', (e) => { if (e.target === $('qs')) close(); });
    $('qs-input').addEventListener('input', () => {
      clearTimeout(state.timer);
      state.timer = setTimeout(run, 160);
    });
    $('qs-input').addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!state.hits.length) return;
        const step = e.key === 'ArrowDown' ? 1 : -1;
        state.active = (state.active + step + state.hits.length) % state.hits.length;
        paint();
      } else if (e.key === 'Enter') {
        e.preventDefault();
        choose(state.active);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        close();
      }
    });
    $('qs-results').addEventListener('click', (e) => {
      const b = e.target.closest('[data-i]');
      if (b) choose(Number(b.dataset.i));
    });
    document.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'k') {
        if (!W() || !W().ws.me) return;
        e.preventDefault();
        if ($('qs').hidden) open(); else close();
      } else if (e.key === 'Escape' && !$('qs').hidden) {
        e.preventDefault(); // wherever focus is, Escape closes the palette
        close();
      } else if (e.key === '/' && $('qs').hidden && !/input|textarea|select/i.test(e.target.tagName) && !e.target.isContentEditable) {
        if (!W() || !W().ws.me) return;
        e.preventDefault();
        open();
      }
    });
  }

  window.gstcQuickSearch = { open, close };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();
}());
