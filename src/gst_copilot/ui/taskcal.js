/* Task calendar (ADR 0065): the task register as a month grid, and the same tasks as a
   calendar file for Google, Outlook or Apple Calendar. The list filters apply to both. */
(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  const SHOWN = 3; // chips per day before "+N more"
  const state = { month: null }; // first day of the month on screen

  const pad = (n) => String(n).padStart(2, '0');
  const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const firstOfMonth = (d) => new Date(d.getFullYear(), d.getMonth(), 1);
  const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);

  function chipClass(t) {
    if (t.status === 'done') return 'ws-cal-chip-done';
    if (t.overdue) return 'ws-cal-chip-overdue';
    if (t.status === 'review') return 'ws-cal-chip-review';
    return 'ws-cal-chip-open';
  }

  function chip(t, h) {
    const label = `${t.title} (${t.client_name || ''})`;
    return `<button type="button" class="ws-cal-chip ${chipClass(t)}" data-cal-task="${t.id}" title="${h(label)}">`
      + `${t.priority === 'high' ? '<span class="ws-cal-high" aria-label="High priority">!</span>' : ''}`
      + `<span class="ws-cal-chip-text">${h(t.title)}</span>`
      + `<span class="ws-cal-chip-client">${h(t.client_name || '')}</span></button>`;
  }

  async function render(params) {
    const g = window.gstcWs;
    if (!state.month) state.month = firstOfMonth(new Date());
    const month = state.month;
    // Weeks run Monday to Sunday; show whole weeks around the month.
    const start = addDays(month, -((month.getDay() + 6) % 7));
    const last = new Date(month.getFullYear(), month.getMonth() + 1, 0);
    const end = addDays(last, 6 - ((last.getDay() + 6) % 7));
    const p = new URLSearchParams(params);
    p.set('due_from', iso(start));
    p.set('due_to', iso(end));
    p.set('limit', '1000');
    const tasks = await g.api(`/tasks?${p}`);

    const byDay = new Map();
    tasks.forEach((t) => {
      if (!t.due_date) return;
      if (!byDay.has(t.due_date)) byDay.set(t.due_date, []);
      byDay.get(t.due_date).push(t);
    });

    $('cal-title').textContent = month.toLocaleDateString('en-IN', { month: 'long', year: 'numeric' });
    const today = iso(new Date());
    let html = WEEKDAYS.map((w) => `<div class="ws-cal-weekday" aria-hidden="true">${w}</div>`).join('');
    for (let d = start; d <= end; d = addDays(d, 1)) {
      const key = iso(d);
      const items = byDay.get(key) || [];
      const outside = d.getMonth() !== month.getMonth();
      const long = d.toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long' });
      const count = items.length ? `, ${items.length} task${items.length === 1 ? '' : 's'}` : '';
      html += `<div class="ws-cal-day${outside ? ' ws-cal-outside' : ''}${key === today ? ' ws-cal-today' : ''}${items.length ? '' : ' ws-cal-empty'}"
        data-day="${key}" role="group" aria-label="${g.h(long + count)}">
        <span class="ws-cal-date"><span class="ws-cal-date-num">${d.getDate()}</span><span class="ws-cal-date-long">${g.h(long)}</span></span>
        ${items.slice(0, SHOWN).map((t) => chip(t, g.h)).join('')}
        ${items.length > SHOWN ? `<span class="ws-cal-more-items hidden">${items.slice(SHOWN).map((t) => chip(t, g.h)).join('')}</span>
          <button type="button" class="ws-cal-more" data-more="${key}">+${items.length - SHOWN} more</button>` : ''}
      </div>`;
    }
    const grid = $('cal-grid');
    grid.innerHTML = html;
    grid.querySelectorAll('[data-cal-task]').forEach((b) => b.addEventListener('click', () => g.openTask(Number(b.dataset.calTask))));
    grid.querySelectorAll('[data-more]').forEach((b) => b.addEventListener('click', () => {
      b.previousElementSibling.classList.remove('hidden');
      b.classList.add('hidden');
    }));

    const inMonth = tasks.filter((t) => t.due_date && t.due_date.slice(0, 7) === key7(month));
    const overdue = inMonth.filter((t) => t.overdue).length;
    $('cal-note').textContent = inMonth.length
      ? `${inMonth.length} task${inMonth.length === 1 ? '' : 's'} due this month${overdue ? `, ${overdue} overdue` : ''}. Tasks without a due date are in the List view.`
      : 'No tasks due this month with these filters.';
  }

  const key7 = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}`;

  function setView(view) {
    const g = window.gstcWs;
    g.ws.taskView = view;
    document.querySelectorAll('[data-task-view]').forEach((b) => {
      const on = b.dataset.taskView === view;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    $('tasks-list').classList.toggle('hidden', view === 'calendar');
    $('tasks-calendar').classList.toggle('hidden', view !== 'calendar');
    try { localStorage.setItem('gstc.taskView', view); } catch (_) { /* private mode */ }
    g.renderTasks().catch((e) => g.toast(e.message, 'error'));
  }

  function move(months) {
    const m = state.month || firstOfMonth(new Date());
    state.month = months === 0 ? firstOfMonth(new Date()) : new Date(m.getFullYear(), m.getMonth() + months, 1);
    const g = window.gstcWs;
    render(g.taskParams()).catch((e) => g.toast(e.message, 'error'));
  }

  async function downloadIcs() {
    const g = window.gstcWs;
    const btn = $('cal-download') || $('btn-task-ics');
    btn.disabled = true;
    try {
      const res = await fetch(`/tasks/calendar.ics?${g.taskParams()}`);
      if (!res.ok) throw new Error(`Could not make the calendar file (${res.status}).`);
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement('a');
      a.href = url;
      a.download = 'gst-copilot-tasks.ics';
      document.body.appendChild(a);
      a.click();
      a.parentNode.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      g.toast('Calendar file downloaded. Open it, or import it in Google Calendar (Settings, Import) or Outlook. Importing again updates the same events.');
    } catch (err) {
      g.toast(err.message, 'error');
    } finally {
      btn.disabled = false;
    }
  }

  // ------------------------------------------------ calendar apps (ADR 0066)

  const fmtWhen = (iso) => (iso ? new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : 'not yet');

  async function openCalendarPanel() {
    const g = window.gstcWs;
    let link;
    try { link = await g.api('/calendar/link'); } catch (err) { g.toast(err.message, 'error'); return; }
    window.openDrawer('Add to my calendar', 'CALENDAR', panelHtml(link, g.h));
    bindPanel(link);
  }

  function panelHtml(link, h) {
    const live = link.url
      ? `<p class="ws-cal-ok">Your private link is ready. Copy it now: for your safety it is shown only once.</p>
        <div class="ws-cal-linkrow"><input id="cal-link-url" class="ws-cal-linkbox" readonly value="${h(link.url)}" aria-label="Your private calendar link">
          <button type="button" class="btn btn-secondary" id="cal-link-copy">Copy</button></div>
        <div class="ws-cal-apps">
          <a class="btn btn-primary" id="cal-link-google" target="_blank" rel="noopener noreferrer"
            href="https://calendar.google.com/calendar/r?cid=${encodeURIComponent(link.webcal_url)}">Add to Google Calendar</a>
          <a class="btn btn-secondary" id="cal-link-webcal" href="${h(link.webcal_url)}">Open in Outlook or Apple Calendar</a>
        </div>
        <p class="ws-cal-hint">Outlook on the web: Add calendar, Subscribe from web, paste the link. Google refreshes subscribed calendars every few hours, so a change can take a while to appear.</p>`
      : link.active
        ? `<dl class="ws-dl"><dt>Status</dt><dd><span class="badge badge-green">On</span></dd>
            <dt>Shows</dt><dd>${link.scope === 'all' ? 'All tasks you can see' : 'Tasks assigned to you'}</dd>
            <dt>Made</dt><dd>${h(fmtWhen(link.created_at))}</dd>
            <dt>Last fetched</dt><dd>${h(fmtWhen(link.last_used_at))}</dd></dl>
          <p class="ws-cal-hint">Lost the link? Make a new one: the old one stops working at once.</p>`
        : '<p class="ws-cal-hint">A private link your calendar app checks every few hours, so new and finished tasks show up on their own.</p>';
    const scope = link.scope || 'mine';
    return `
      <section class="ws-cal-panel">
        <h4 class="panel-subtitle">Live link (keeps itself up to date)</h4>
        ${live}
        <fieldset class="ws-cal-scope" ${link.url ? 'hidden' : ''}>
          <legend>The link shows</legend>
          <label><input type="radio" name="cal-scope" value="mine" ${scope === 'mine' ? 'checked' : ''}> Tasks assigned to me</label>
          <label><input type="radio" name="cal-scope" value="all" ${scope === 'all' ? 'checked' : ''}> All tasks I can see</label>
        </fieldset>
        <div class="ws-cal-actions">
          ${link.url ? '' : `<button type="button" class="btn btn-primary" id="cal-link-make">${link.active ? 'Make a new link' : 'Make my private link'}</button>`}
          ${link.active ? '<button type="button" class="btn btn-outline ws-danger" id="cal-link-off">Turn off</button>' : ''}
        </div>
        <p class="ws-cal-warn">Anyone who has the link can see these task titles and client names, without signing in. Keep it to yourself.
          It stops working if you turn it off, make a new one, sign out everywhere or change your password, or if your account is deactivated.</p>
      </section>
      <section class="ws-cal-panel">
        <h4 class="panel-subtitle">One-time download</h4>
        <p class="ws-cal-hint">A calendar file of the tasks on screen now (with the filters you chose). It does not update; import it again to refresh.</p>
        <button type="button" class="btn btn-secondary" id="cal-download">Download calendar file (.ics)</button>
      </section>`;
  }

  function bindPanel(link) {
    const g = window.gstcWs;
    const on = (id, fn) => { const el = $(id); if (el) el.addEventListener('click', fn); };
    on('cal-download', downloadIcs);
    on('cal-link-copy', async () => {
      const box = $('cal-link-url');
      try { await navigator.clipboard.writeText(box.value); g.toast('Link copied.'); } catch (_) { box.select(); g.toast('Press Ctrl+C to copy the selected link.'); }
    });
    on('cal-link-make', async () => {
      if (link.active && !window.confirm('Make a new link? Calendars using the old link stop updating.')) return;
      const picked = document.querySelector('input[name="cal-scope"]:checked');
      try {
        const made = await g.api('/calendar/link', { method: 'POST', json: { scope: picked ? picked.value : 'mine' } });
        $('drawer-body').innerHTML = panelHtml(made, g.h);
        bindPanel(made);
      } catch (err) { g.toast(err.message, 'error'); }
    });
    on('cal-link-off', async () => {
      if (!window.confirm('Turn off your calendar link? Calendars using it stop updating.')) return;
      try {
        await g.api('/calendar/link', { method: 'DELETE' });
        g.toast('Calendar link turned off.');
        const now = { active: false };
        $('drawer-body').innerHTML = panelHtml(now, g.h);
        bindPanel(now);
      } catch (err) { g.toast(err.message, 'error'); }
    });
  }

  function bind() {
    if (!$('tasks-calendar') || !window.gstcWs) return;
    document.querySelectorAll('[data-task-view]').forEach((b) => b.addEventListener('click', () => setView(b.dataset.taskView)));
    $('cal-prev').addEventListener('click', () => move(-1));
    $('cal-next').addEventListener('click', () => move(1));
    $('cal-today').addEventListener('click', () => move(0));
    $('btn-task-ics').addEventListener('click', openCalendarPanel);
    let saved = null;
    try { saved = localStorage.getItem('gstc.taskView'); } catch (_) { /* private mode */ }
    if (saved === 'calendar') {
      window.gstcWs.ws.taskView = 'calendar';
      document.querySelectorAll('[data-task-view]').forEach((b) => {
        const on = b.dataset.taskView === 'calendar';
        b.classList.toggle('active', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
      $('tasks-list').classList.add('hidden');
      $('tasks-calendar').classList.remove('hidden');
    }
  }

  window.gstcTaskCal = { render };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();
})();
