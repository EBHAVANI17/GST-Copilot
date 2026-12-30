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
    const btn = $('btn-task-ics');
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

  function bind() {
    if (!$('tasks-calendar') || !window.gstcWs) return;
    document.querySelectorAll('[data-task-view]').forEach((b) => b.addEventListener('click', () => setView(b.dataset.taskView)));
    $('cal-prev').addEventListener('click', () => move(-1));
    $('cal-next').addEventListener('click', () => move(1));
    $('cal-today').addEventListener('click', () => move(0));
    $('btn-task-ics').addEventListener('click', downloadIcs);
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
