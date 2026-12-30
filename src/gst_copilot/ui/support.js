/* Help and support (ADR 0049): raise a ticket with the GST Copilot team and follow the
   conversation. Staff see their own tickets; admins and owners see the whole firm's. */
(function () {
  'use strict';
  const W = () => window.gstcWs;
  const STATUS = { open: 'Open', in_progress: 'In progress', waiting: 'Waiting on you', resolved: 'Resolved', closed: 'Closed' };
  const BADGE = { open: 'badge-indigo', in_progress: 'badge-indigo', waiting: 'badge-amber', resolved: 'badge-green', closed: 'badge-gray' };
  const CATEGORY = {
    question: 'How do I...',
    bug: 'Something is not working',
    filing: 'Returns and filing',
    account: 'Sign-in and account',
    billing: 'Plan and billing',
    feature: 'Feature request',
  };
  const PRIORITY = { low: 'Low', normal: 'Normal', high: 'High', urgent: 'Urgent: blocking a filing' };

  // ADR 0055: files on tickets. Downloads go through fetch so the session is sent.
  const KB = (n) => (n < 1048576 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1048576).toFixed(1)} MB`);
  const files = (m, base) => (m.attachments || []).map((f) => `
    <button type="button" class="file-chip" data-file="${base}/${f.id}" data-name="${W().h(f.filename)}">
      <span class="file-ext">${W().h((f.filename.split('.').pop() || 'file').slice(0, 4).toUpperCase())}</span>
      <span class="file-name">${W().h(f.filename)}</span><span class="file-size">${KB(f.size)}</span>
    </button>`).join('');
  async function download(url, name) {
    const res = await fetch(url);
    if (!res.ok) throw new Error('Could not download the file.');
    const href = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement('a'), { href, download: name });
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(href), 2000);
  }
  function bindFiles(root) {
    root.querySelectorAll('[data-file]').forEach((b) => b.addEventListener('click', async () => {
      try { await download(b.dataset.file, b.dataset.name); } catch (err) { W().toast(err.message, 'error'); }
    }));
  }

  function when(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    return d.toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  }

  async function render() {
    const { api, h, can } = W();
    const state = document.getElementById('support-filter').value;
    const rows = await api(`/support/tickets?state=${state}`);
    const firmWide = can('manage_team');
    document.getElementById('support-desc').textContent = firmWide
      ? 'Ask the GST Copilot team about the product. As an admin you see every ticket your firm has raised. You are emailed when we reply.'
      : 'Ask the GST Copilot team about the product: a question, something not working, sign-in, plan or a feature you need. You are emailed when we reply.';
    const table = document.getElementById('support-table');
    table.innerHTML = `
      <thead><tr><th>Ticket</th><th>Topic</th>${firmWide ? '<th>Raised by</th>' : ''}<th>Last update</th><th>Status</th></tr></thead>
      <tbody>${rows.length ? rows.map((t) => `
        <tr data-ticket="${t.id}" class="ws-clickable">
          <td><span class="font-bold">${h(t.subject)}</span><div class="muted">#${t.id} · ${t.messages} message${t.messages === 1 ? '' : 's'}</div></td>
          <td>${h(CATEGORY[t.category] || t.category)}</td>
          ${firmWide ? `<td>${h(t.requester_name)}</td>` : ''}
          <td>${when(t.updated_at)}</td>
          <td><span class="badge ${BADGE[t.status]}">${STATUS[t.status]}</span></td>
        </tr>`).join('') : `<tr><td colspan="${firmWide ? 5 : 4}" class="ws-empty">${state === 'open' ? 'No open tickets. Use "New ticket" to ask the GST Copilot team for help.' : 'No tickets here.'}</td></tr>`}
      </tbody>`;
    table.querySelectorAll('[data-ticket]').forEach((tr) =>
      tr.addEventListener('click', () => openTicket(Number(tr.dataset.ticket)).catch((e) => W().toast(e.message, 'error'))));
  }

  function openNew() {
    const opts = (o, sel) => Object.entries(o).map(([k, v]) => `<option value="${k}" ${k === sel ? 'selected' : ''}>${v}</option>`).join('');
    openDrawer('New support ticket', 'SUPPORT', `
      <form id="ticket-form" class="ws-form">
        <div class="form-group"><label for="tk-subject">Subject</label>
          <input id="tk-subject" class="text-input" required minlength="3" maxlength="200" placeholder="For example: GSTR-1 JSON rejected by the portal"></div>
        <div class="form-group"><label for="tk-category">Topic</label>
          <select id="tk-category" class="select-input">${opts(CATEGORY, 'question')}</select></div>
        <div class="form-group"><label for="tk-priority">Priority</label>
          <select id="tk-priority" class="select-input">${opts(PRIORITY, 'normal')}</select></div>
        <div class="form-group"><label for="tk-body">What do you need?</label>
          <textarea id="tk-body" class="ask-textarea" rows="7" required maxlength="10000" placeholder="What were you doing, what did you expect, and what happened instead? Do not paste passwords."></textarea></div>
        <p class="muted" style="margin:0">Do not include clients' bank details or passwords. The GST Copilot team cannot see your clients' data unless you write it here.</p>
        <button type="submit" class="btn btn-primary">Send to support</button>
      </form>`);
    document.getElementById('ticket-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const { api, toast } = W();
      const btn = e.target.querySelector('button[type=submit]');
      btn.disabled = true;
      try {
        const t = await api('/support/tickets', {
          method: 'POST',
          json: {
            subject: document.getElementById('tk-subject').value,
            category: document.getElementById('tk-category').value,
            priority: document.getElementById('tk-priority').value,
            body: document.getElementById('tk-body').value,
          },
        });
        toast(`Ticket #${t.id} sent. We will email you when we reply.`);
        document.getElementById('support-filter').value = 'open';
        await render();
        showTicket(t);
      } catch (err) { toast(err.message, 'error'); btn.disabled = false; }
    });
    document.getElementById('tk-subject').focus();
  }

  async function openTicket(id) {
    showTicket(await W().api(`/support/tickets/${id}`));
  }

  function showTicket(t) {
    const { h } = W();
    const done = t.status === 'resolved' || t.status === 'closed';
    openDrawer(t.subject, `TICKET #${t.id}`, `
      <div class="support-meta">
        <span class="badge ${BADGE[t.status]}">${STATUS[t.status]}</span>
        <span class="muted">${h(CATEGORY[t.category] || t.category)} · ${h({ low: 'Low', normal: 'Normal', high: 'High', urgent: 'Urgent' }[t.priority] || t.priority)} priority · raised by ${h(t.requester_name)}</span>
      </div>
      <ol class="support-thread">${t.thread.map((m) => `
        <li class="${m.from_platform ? 'from-support' : 'from-firm'}">
          <div class="support-msg-head"><span class="font-bold">${h(m.author_name)}</span><span class="muted">${when(m.created_at)}</span></div>
          <div class="support-msg-body">${h(m.body)}</div>
          ${m.attachments && m.attachments.length ? `<div class="file-chips">${files(m, `/support/tickets/${t.id}/attachments`)}</div>` : ''}
        </li>`).join('')}</ol>
      ${t.status === 'closed' ? '<p class="muted">This ticket is closed. Raise a new ticket if you need more help.</p>' : `
      <form id="ticket-reply" class="ws-form">
        <div class="form-group"><label for="tk-reply">${done ? 'Reply to reopen this ticket' : 'Reply'}</label>
          <textarea id="tk-reply" class="ask-textarea" rows="4" required maxlength="10000"></textarea></div>
        <div class="support-actions">
          <button type="submit" class="btn btn-primary">Send reply</button>
          <label class="btn btn-outline file-pick" for="tk-file">Attach a file</label>
          <input type="file" id="tk-file" class="file-input" accept=".pdf,.png,.jpg,.jpeg,.xlsx,.csv,.txt,.json">
          ${done ? '' : '<button type="button" class="btn btn-secondary" id="tk-resolve">My problem is solved</button>'}
        </div>
        <p class="muted file-hint">Screenshots, PDFs, Excel or CSV files up to 5 MB.</p>
      </form>`}`);
    bindFiles(document.getElementById('drawer-body'));
    const form = document.getElementById('ticket-reply');
    if (!form) return;
    document.getElementById('tk-file').addEventListener('change', async (e) => {
      const file = e.target.files[0];
      if (!file) return;
      const { api, toast } = W();
      const fd = new FormData();
      fd.append('file', file);
      try {
        const fresh = await api(`/support/tickets/${t.id}/attachments`, { method: 'POST', body: fd });
        toast(`Attached ${file.name}.`);
        showTicket(fresh);
        render();
      } catch (err) { toast(err.message, 'error'); e.target.value = ''; }
    });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const { api, toast } = W();
      try {
        const fresh = await api(`/support/tickets/${t.id}/messages`, {
          method: 'POST', json: { body: document.getElementById('tk-reply').value },
        });
        toast('Reply sent.');
        showTicket(fresh);
        render();
      } catch (err) { toast(err.message, 'error'); }
    });
    const resolve = document.getElementById('tk-resolve');
    if (resolve) resolve.addEventListener('click', async () => {
      const { api, toast } = W();
      try {
        showTicket(await api(`/support/tickets/${t.id}/resolve`, { method: 'POST' }));
        toast('Marked as resolved. Thank you.');
        render();
      } catch (err) { toast(err.message, 'error'); }
    });
  }

  function bind() {
    const btn = document.getElementById('btn-new-ticket');
    if (btn) btn.addEventListener('click', openNew);
    const f = document.getElementById('support-filter');
    if (f) f.addEventListener('change', () => render().catch((e) => W().toast(e.message, 'error')));
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();

  window.gstcSupport = { render, open: openTicket };
})();
