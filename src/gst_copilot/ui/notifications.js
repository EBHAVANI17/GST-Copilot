/* The bell (ADR 0057): notifications for the signed-in person. Checks every minute
   while the page is visible, and at once when the tab comes back into view. A click
   opens the task, filing or ticket it is about and marks it read. */
(function () {
  'use strict';
  const W = () => window.gstcWs;
  const EVERY_MS = 60000;
  const ICON = {
    task: '<path d="M7 5h9M7 10h9M7 15h9" stroke-linecap="round"/><path d="M3 5l1 1 1.5-1.5M3 10l1 1 1.5-1.5M3 15l1 1 1.5-1.5" stroke-linecap="round" stroke-linejoin="round"/>',
    filing: '<path d="M5 2.5h7l3.5 3.5v11.5H5z" stroke-linejoin="round"/><path d="M12 2.5V6h3.5M8 10h5M8 13.5h5" stroke-linecap="round"/>',
    client: '<path d="M4 3.5h8l4 4V16.5H4z" stroke-linejoin="round"/><path d="M12 3.5v4h4M10 9.5v5M7.8 11.7 10 9.5l2.2 2.2" stroke-linecap="round" stroke-linejoin="round"/>',
    support: '<circle cx="10" cy="10" r="7.25"/><path d="M7.9 7.6a2.2 2.2 0 1 1 3 2.05c-.55.24-.9.75-.9 1.35v.4M10 14.1h.01" stroke-linecap="round"/>',
  };
  const state = { unread: 0, items: [], filter: 'all', timer: null, seen: null };

  const $ = (id) => document.getElementById(id);
  function ago(iso) {
    const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
    if (m < 1) return 'just now';
    if (m < 60) return `${m} min ago`;
    if (m < 1440) return `${Math.round(m / 60)} h ago`;
    const d = Math.round(m / 1440);
    return d < 7 ? `${d} d ago` : new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
  }

  function paintCount() {
    const c = $('bell-count');
    c.hidden = state.unread === 0;
    c.textContent = state.unread > 99 ? '99+' : String(state.unread);
    $('bell-btn').setAttribute('aria-label', state.unread ? `Notifications, ${state.unread} unread` : 'Notifications');
    $('bell-read-all').disabled = state.unread === 0;
  }

  function paintList() {
    const { h } = W();
    const items = state.filter === 'unread' ? state.items.filter((n) => !n.read) : state.items;
    $('bell-list').innerHTML = items.length ? items.map((n, i) => {
      const area = n.link.split(':')[0];
      return `
        <li style="--i:${Math.min(i, 8)}">
          <button type="button" class="bell-item${n.read ? '' : ' unread'}" data-note="${n.id}" data-link="${h(n.link)}">
            <span class="bell-icon bell-${h(area)}" aria-hidden="true"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6">${ICON[area] || ICON.task}</svg></span>
            <span class="bell-text"><span class="bell-title">${h(n.title)}</span>
              ${n.body ? `<span class="bell-body">${h(n.body)}</span>` : ''}
              <span class="bell-when">${ago(n.created_at)}</span></span>
            ${n.read ? '' : '<span class="bell-dot" aria-label="Unread"></span>'}
          </button>
        </li>`;
    }).join('') : `<li class="bell-empty"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M10 2.75a4.75 4.75 0 0 0-4.75 4.75v2.6L3.9 12.9a.75.75 0 0 0 .67 1.1h10.86a.75.75 0 0 0 .67-1.1l-1.35-2.8V7.5A4.75 4.75 0 0 0 10 2.75z"/></svg>
        ${state.filter === 'unread' ? 'You are all caught up.' : 'Nothing yet. When someone assigns you work, comments or asks for review, it shows here.'}</li>`;
  }

  async function load() {
    if (!W() || !W().ws.me) return;
    try {
      const box = await W().api('/notifications?limit=30');
      const newest = box.items[0] ? box.items[0].id : 0;
      // Ring the bell when something new arrives after the first look.
      if (state.seen !== null && newest > state.seen && box.unread > state.unread) {
        const btn = $('bell-btn');
        btn.classList.remove('ring');
        void btn.offsetWidth;
        btn.classList.add('ring');
      }
      state.seen = newest;
      // Redraw only when something changed, so a click is never lost to a redraw.
      const sig = (items) => items.map((n) => `${n.id}${n.read ? 'r' : 'u'}`).join(',');
      const changed = sig(box.items) !== sig(state.items);
      state.unread = box.unread;
      state.items = box.items;
      paintCount();
      if (changed && !$('bell-panel').hidden) paintList();
    } catch (_) { /* signed out or offline: try again later */ }
  }

  function setOpen(open) {
    $('bell-panel').hidden = !open;
    $('bell-btn').setAttribute('aria-expanded', String(open));
    if (open) { paintList(); load(); }
  }

  async function markRead(ids) {
    await W().api('/notifications/read', { method: 'POST', json: ids ? { ids } : {} });
    state.items.forEach((n) => { if (!ids || ids.includes(n.id)) n.read = true; });
    state.unread = ids ? Math.max(0, state.unread - ids.length) : 0;
    paintCount();
    paintList();
  }

  async function follow(link) {
    const [area, raw] = link.split(':');
    const id = Number(raw);
    const g = W();
    if (area === 'task' && g.openTask) { g.goto('tab-tasks'); await g.openTask(id); }
    else if (area === 'filing' && window.gstcFilings) { g.goto('tab-returns'); await window.gstcFilings.open(id); }
    else if (area === 'support' && window.gstcSupport) { g.goto('tab-support'); await window.gstcSupport.open(id); }
    else if (area === 'client' && g.openClient) { g.goto('tab-clients'); await g.openClient(id); }
  }

  function bind() {
    const bell = $('bell');
    if (!bell) return;
    $('bell-btn').addEventListener('click', (e) => {
      e.stopPropagation();
      setOpen($('bell-panel').hidden);
    });
    $('bell-panel').addEventListener('click', (e) => e.stopPropagation());
    document.addEventListener('click', () => setOpen(false));
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('bell-panel').hidden) { setOpen(false); $('bell-btn').focus(); } });
    $('bell-read-all').addEventListener('click', () => markRead(null).catch((err) => W().toast(err.message, 'error')));
    bell.querySelectorAll('[data-bell-filter]').forEach((b) => b.addEventListener('click', () => {
      state.filter = b.dataset.bellFilter;
      bell.querySelectorAll('[data-bell-filter]').forEach((x) => {
        x.classList.toggle('on', x === b);
        x.setAttribute('aria-selected', String(x === b));
      });
      paintList();
    }));
    $('bell-list').addEventListener('click', async (e) => {
      const item = e.target.closest('[data-note]');
      if (!item) return;
      const id = Number(item.dataset.note);
      setOpen(false);
      try {
        if (item.classList.contains('unread')) await markRead([id]);
        if (item.dataset.link) await follow(item.dataset.link);
      } catch (err) { W().toast(err.message, 'error'); }
    });
    // Start once the workspace has signed in, then keep checking.
    const wait = setInterval(() => {
      if (W() && W().ws.me && document.body.dataset.wsReady === '1') {
        clearInterval(wait);
        load();
        state.timer = setInterval(() => { if (document.visibilityState === 'visible') load(); }, EVERY_MS);
      }
    }, 300);
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') load(); });
  }

  window.gstcBell = { refresh: load };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();
}());
