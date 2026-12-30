/* Notice Desk (M13, ADR 0037): read a GST notice, keep its reply date as a task, and
   draft the reply. The uploaded file is read and discarded; only the saved facts and the
   reply draft are stored. */
(function () {
  'use strict';
  const W = () => window.gstcWs;
  const STATUS = { open: 'Open', hearing: 'Hearing', replied: 'Replied', closed: 'Closed' };
  const BADGE = { open: 'badge-amber', hearing: 'badge-indigo', replied: 'badge-green', closed: 'badge-gray' };

  function dueBadge(n) {
    if (!n.reply_due) return '<span class="muted">No date</span>';
    const { fmtDate } = W();
    if (n.status === 'replied' || n.status === 'closed') return fmtDate(n.reply_due);
    const d = n.days_left;
    const cls = d < 0 ? 'badge-red' : d <= 7 ? 'badge-amber' : 'badge-gray';
    const txt = d < 0 ? `${-d} days late` : d === 0 ? 'Due today' : `${d} days left`;
    return `${fmtDate(n.reply_due)} <span class="badge ${cls}">${txt}</span>`;
  }

  function rupees(v) {
    if (v == null) return '-';
    return 'Rs ' + Number(v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  async function render() {
    const { api, h } = W();
    const f = document.getElementById('notice-filter-status').value;
    const params = new URLSearchParams();
    if (f === 'open_only') params.set('open_only', 'true');
    else if (f) params.set('status', f);
    const rows = await api(`/notices?${params}`);
    const table = document.getElementById('notices-table');
    table.innerHTML = `
      <thead><tr><th>Notice</th><th>Client</th><th>Period</th><th>Amount</th><th>Reply due</th><th>Status</th></tr></thead>
      <tbody>${rows.length ? rows.map((n) => `
        <tr data-notice="${n.id}" class="ws-clickable ${n.days_left != null && n.days_left < 0 && (n.status === 'open' || n.status === 'hearing') ? 'ws-row-overdue' : ''}">
          <td><span class="font-bold">${h(n.form || 'Notice')}</span> ${h(n.reference_no || '')}
            <div class="muted">${h(n.form_title || '')}</div></td>
          <td>${h(n.client_name)}</td>
          <td>${h(n.period || '-')}</td>
          <td class="num">${rupees(n.amount)}</td>
          <td>${dueBadge(n)}</td>
          <td><span class="badge ${BADGE[n.status]}">${STATUS[n.status]}</span></td>
        </tr>`).join('') : '<tr><td colspan="6" class="ws-empty">No notices recorded. Use "Record notice" to add one.</td></tr>'}
      </tbody>`;
    table.querySelectorAll('[data-notice]').forEach((tr) =>
      tr.addEventListener('click', () => openNotice(Number(tr.dataset.notice)).catch((e) => W().toast(e.message, 'error'))));
  }

  // ------------------------------------------------------------ add notice

  function openNew() {
    const { ws } = W();
    openDrawer('Record notice', 'NOTICE', `
      <form id="notice-read-form" class="ws-form">
        <div class="form-group"><label for="nr-file">Notice (PDF or text file)</label>
          <input type="file" id="nr-file" accept=".pdf,.txt,application/pdf,text/plain"></div>
        <div class="form-group"><label for="nr-text">Or paste the notice text</label>
          <textarea id="nr-text" class="ask-textarea" rows="6" maxlength="200000" placeholder="Paste the text of the notice here (needed for a scanned PDF)"></textarea></div>
        <button type="submit" class="btn btn-primary">Read notice</button>
      </form>
      <div id="nr-result"></div>`);
    document.getElementById('notice-read-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const fd = new FormData();
      const file = document.getElementById('nr-file').files[0];
      const text = document.getElementById('nr-text').value.trim();
      if (file) fd.append('file', file);
      else if (text) fd.append('text', text);
      else { W().toast('Choose a file or paste the text.', 'error'); return; }
      try {
        const facts = await W().api('/notices/read', { method: 'POST', body: fd });
        showFacts(facts);
      } catch (err) { W().toast(err.message, 'error'); }
    });
    if (!ws.clients.length) W().toast('Add a client first: every notice belongs to a client.', 'error');
  }

  function showFacts(r) {
    const { ws, h, can, userOptions } = W();
    const info = r.form_info;
    const src = {
      notice_date: 'date stated in the notice',
      notice_days: 'days allowed in the notice, counted from its date',
      typical: 'usual period for this form: check the notice',
      none: 'not found: enter it from the notice',
    }[r.reply_due_source];
    document.getElementById('nr-result').innerHTML = `
      ${r.warnings.length ? `<div class="ws-warn">${r.warnings.map((w) => `<div>${h(w)}</div>`).join('')}</div>` : ''}
      ${info ? `<div class="ws-note"><strong>${h(info.form)}</strong>: ${h(info.title)}${info.reply_form ? `. Reply in ${h(info.reply_form)}` : ''}.
        <div class="muted">${h(info.provisions.join(', '))}</div></div>` : ''}
      <form id="notice-save-form" class="ws-form">
        <div class="form-group"><label for="ns-client">Client</label>
          <select id="ns-client" class="select-input" required>${ws.clients.map((c) => `<option value="${c.id}" ${c.id === r.client_id ? 'selected' : ''}>${h(c.name)} (${h(c.gstin)})</option>`).join('')}</select></div>
        <div class="ws-grid-2">
          <div class="form-group"><label for="ns-form">Form</label><input id="ns-form" class="text-input" maxlength="20" value="${h(r.form || '')}"></div>
          <div class="form-group"><label for="ns-ref">Reference no.</label><input id="ns-ref" class="text-input" maxlength="60" value="${h(r.reference_no || '')}"></div>
          <div class="form-group"><label for="ns-din">DIN</label><input id="ns-din" class="text-input" maxlength="30" value="${h(r.din || '')}"></div>
          <div class="form-group"><label for="ns-period">Period</label><input id="ns-period" class="text-input" maxlength="60" value="${h(r.period || '')}"></div>
          <div class="form-group"><label for="ns-issued">Issued on</label><input type="date" id="ns-issued" class="text-input" value="${h(r.issued_on || '')}"></div>
          <div class="form-group"><label for="ns-due">Reply due</label><input type="date" id="ns-due" class="text-input" value="${h(r.reply_due || '')}">
            <div class="muted">${h(src)}</div></div>
          <div class="form-group"><label for="ns-amount">Amount (Rs)</label><input type="number" step="0.01" min="0" id="ns-amount" class="text-input" value="${h(r.amount || '')}"></div>
          <div class="form-group"><label for="ns-assignee">Who replies</label>
            <select id="ns-assignee" class="select-input">${can('assign_tasks') ? userOptions(null).replace('Unassigned', 'Client lead, else me') : `<option value="">Me</option>`}</select></div>
        </div>
        <div class="form-group"><label for="ns-sections">Sections</label><input id="ns-sections" class="text-input" value="${h(r.sections.join(', '))}"></div>
        <div class="form-group"><label for="ns-rules">Rules</label><input id="ns-rules" class="text-input" value="${h(r.rules.join(', '))}"></div>
        <div class="form-group"><label for="ns-summary">What the officer asks (your summary)</label>
          <textarea id="ns-summary" class="ask-textarea" rows="3" maxlength="5000" placeholder="For example: ITC claimed in GSTR-3B exceeds GSTR-2B by Rs 4,20,000"></textarea></div>
        <p class="muted">${h(r.disclaimer)}</p>
        <button type="submit" class="btn btn-primary">Save notice and open reply task</button>
      </form>`;
    document.getElementById('notice-save-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const v = (id) => document.getElementById(id).value.trim();
      const list = (id) => v(id).split(',').map((x) => x.trim()).filter(Boolean);
      const body = {
        client_id: Number(v('ns-client')),
        form: v('ns-form') || null, reference_no: v('ns-ref') || null, din: v('ns-din') || null,
        period: v('ns-period') || null, issued_on: v('ns-issued') || null, reply_due: v('ns-due') || null,
        amount: v('ns-amount') || null, sections: list('ns-sections'), rules: list('ns-rules'),
        summary: v('ns-summary') || null, assignee_id: v('ns-assignee') ? Number(v('ns-assignee')) : null,
      };
      try {
        const n = await W().api('/notices', { method: 'POST', json: body });
        W().toast('Notice saved and a reply task opened.');
        await render();
        openNotice(n.id);
      } catch (err) { W().toast(err.message, 'error'); }
    });
  }

  // ---------------------------------------------------------- notice detail

  async function openNotice(id) {
    const { api, h, fmtDate, userName, can } = W();
    const n = await api(`/notices/${id}`);
    openDrawer(`${n.form || 'Notice'} ${n.reference_no || ''}`.trim(), 'NOTICE', `
      <dl class="ws-dl">
        <dt>Client</dt><dd>${h(n.client_name)}</dd>
        <dt>Form</dt><dd>${h(n.form || '-')}${n.form_title ? ` <span class="muted">${h(n.form_title)}</span>` : ''}</dd>
        <dt>DIN</dt><dd>${h(n.din || '-')}</dd>
        <dt>Issued</dt><dd>${fmtDate(n.issued_on)}</dd>
        <dt>Reply due</dt><dd>${dueBadge(n)}</dd>
        <dt>Period</dt><dd>${h(n.period || '-')}</dd>
        <dt>Amount</dt><dd>${rupees(n.amount)}</dd>
        <dt>Provisions</dt><dd>${h([...n.sections.map((s) => `s.${s}`), ...n.rules.map((r) => `r.${r}`)].join(', ') || '-')}</dd>
        <dt>Replies</dt><dd>${h(userName(n.assignee_id) || 'Unassigned')}</dd>
      </dl>
      ${n.summary ? `<p>${h(n.summary)}</p>` : ''}
      <form id="notice-status-form" class="ws-form">
        <div class="ws-grid-2">
          <div class="form-group"><label for="nd-status">Status</label>
            <select id="nd-status" class="select-input">${Object.entries(STATUS).map(([k, v]) => `<option value="${k}" ${k === n.status ? 'selected' : ''}>${v}</option>`).join('')}</select></div>
          <div class="form-group"><label for="nd-hearing">Hearing on</label><input type="date" id="nd-hearing" class="text-input" value="${h(n.hearing_on || '')}"></div>
          <div class="form-group"><label for="nd-due">Reply due</label><input type="date" id="nd-due" class="text-input" value="${h(n.reply_due || '')}"></div>
        </div>
        <button type="submit" class="btn btn-secondary">Save</button>
      </form>
      <h4 class="panel-subtitle ws-mt">Reply draft</h4>
      <div id="nd-law" class="muted"></div>
      <textarea id="nd-draft" class="ask-textarea ws-mono" rows="18" maxlength="100000" placeholder="Generate a first draft, then edit it here.">${h(n.reply_draft || '')}</textarea>
      <div class="ws-actions">
        <button type="button" class="btn btn-primary" id="nd-generate">${n.reply_draft ? 'Regenerate draft' : 'Generate draft'}</button>
        <button type="button" class="btn btn-secondary" id="nd-save-draft">Save draft</button>
        <button type="button" class="btn btn-outline" id="nd-download">Download .txt</button>
        ${n.task_id ? `<button type="button" class="btn btn-outline" id="nd-task">Open task</button>` : ''}
      </div>
      ${can('assign_tasks') ? '<button type="button" class="btn btn-outline ws-danger ws-mt" id="nd-delete">Delete notice</button>' : ''}`);
    const patch = async (body, msg) => {
      try { await api(`/notices/${id}`, { method: 'PATCH', json: body }); W().toast(msg); await render(); } catch (err) { W().toast(err.message, 'error'); }
    };
    document.getElementById('notice-status-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      await patch({
        status: document.getElementById('nd-status').value,
        hearing_on: document.getElementById('nd-hearing').value || null,
        reply_due: document.getElementById('nd-due').value || null,
      }, 'Notice updated.');
      openNotice(id);
    });
    document.getElementById('nd-generate').addEventListener('click', async () => {
      const ta = document.getElementById('nd-draft');
      if (ta.value.trim() && !confirm('Replace the current draft with a new one?')) return;
      try {
        const d = await api(`/notices/${id}/draft`, { method: 'POST' });
        ta.value = d.reply_draft;
        document.getElementById('nd-law').textContent =
          (d.law_found.length ? `Quoted from the indexed law: ${d.law_found.join(', ')}. ` : '') +
          (d.law_missing.length ? `Not in the law index, quote by hand: ${d.law_missing.join(', ')}.` : '');
        W().toast('Draft ready. Fill in the bracketed parts before sending.');
      } catch (err) { W().toast(err.message, 'error'); }
    });
    document.getElementById('nd-save-draft').addEventListener('click', () =>
      patch({ reply_draft: document.getElementById('nd-draft').value }, 'Draft saved.'));
    document.getElementById('nd-download').addEventListener('click', () => {
      const blob = new Blob([document.getElementById('nd-draft').value], { type: 'text/plain' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `reply-${(n.form || 'notice').toLowerCase()}-${n.id}.txt`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    });
    const taskBtn = document.getElementById('nd-task');
    if (taskBtn) taskBtn.addEventListener('click', () => { closeDrawer(); W().goto('tab-tasks'); });
    const del = document.getElementById('nd-delete');
    if (del) del.addEventListener('click', async () => {
      if (!confirm('Delete this notice and its reply task?')) return;
      try { await api(`/notices/${id}`, { method: 'DELETE' }); closeDrawer(); W().toast('Notice deleted.'); render(); } catch (err) { W().toast(err.message, 'error'); }
    });
  }

  function bind() {
    const btn = document.getElementById('btn-new-notice');
    if (!btn) return;
    btn.addEventListener('click', openNew);
    document.getElementById('notice-filter-status').addEventListener('change', () =>
      render().catch((e) => W().toast(e.message, 'error')));
  }

  window.gstcNotices = { render, open: openNotice };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();
})();
