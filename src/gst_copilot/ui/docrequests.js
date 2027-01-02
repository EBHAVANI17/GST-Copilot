/* Documents from the client (ADR 0067): ask a client for papers with a secure upload
   link, and see what they sent. Shown in the client drawer. */
(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const W = () => window.gstcWs;
  const STATE_BADGE = { open: 'badge-green', expired: 'badge-gray', closed: 'badge-gray' };
  const STATE_LABEL = { open: 'Open', expired: 'Expired', closed: 'Closed' };

  function lastMonth() {
    const d = new Date();
    d.setDate(1);
    d.setMonth(d.getMonth() - 1);
    return d.toLocaleDateString('en-IN', { month: 'short', year: 'numeric' });
  }

  // ADR 0072: a checklist typed one item per line.
  const parseItems = (text) => text.split(/\r?\n/).map((x) => x.trim()).filter(Boolean).slice(0, 20);
  const ITEMS_HINT = 'One per line, such as Sales invoices, Purchase invoices, Bank statement. The client ticks each off as they upload.';

  function checklistHtml(r) {
    const h = W().h;
    if (!r.items || !r.items.length) return '';
    const have = r.items.filter((i) => i.files).length;
    return `<div class="dr-items" aria-label="Checklist">
      <span class="dr-items-sum">${have} of ${r.items.length} item${r.items.length === 1 ? '' : 's'} received</span>
      <ul>${r.items.map((i) => `<li class="${i.files ? 'got' : 'miss'}"><span aria-hidden="true">${i.files ? '&#10003;' : '&#9675;'}</span>${h(i.name)}${i.files ? ` <small>(${i.files})</small>` : ''}</li>`).join('')}</ul>
    </div>`;
  }

  const size = (n) => (n >= 1024 * 1024 ? `${(n / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
  const when = (iso) => new Date(iso).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });

  function suggestions() {
    const m = lastMonth();
    return [
      `Purchase invoices, ${m}`,
      `Sales invoices, ${m}`,
      `Bank statement, ${m}`,
      'Reply documents for the GST notice',
      'Expense bills and receipts',
    ];
  }

  function shareHtml(made, client) {
    const h = W().h;
    const msg = `Hello${client.contact_name ? ` ${client.contact_name}` : ''}, please send "${made.title}" using this secure link (no sign-in needed): ${made.url}`;
    const mail = `mailto:${encodeURIComponent(client.contact_email || '')}?subject=${encodeURIComponent(`Documents needed: ${made.title}`)}&body=${encodeURIComponent(msg)}`;
    const phone = (client.contact_phone || '').replace(/[^\d]/g, '');
    const wa = `https://wa.me/${phone.length >= 10 ? (phone.length === 10 ? `91${phone}` : phone) : ''}?text=${encodeURIComponent(msg)}`;
    return `<div class="dr-made">
      <p class="ws-cal-ok">Link ready for &ldquo;${h(made.title)}&rdquo;. Send it to the client: anyone with it can upload, so send it only to them.</p>
      <div class="ws-cal-linkrow"><input id="dr-link" class="ws-cal-linkbox" readonly value="${h(made.url)}" aria-label="Upload link for the client">
        <button type="button" class="btn btn-secondary" id="dr-copy">Copy</button></div>
      <div class="ws-cal-apps">
        <a class="btn btn-primary" id="dr-wa" href="${h(wa)}" target="_blank" rel="noopener noreferrer">Send on WhatsApp</a>
        <a class="btn btn-secondary" id="dr-mail" href="${h(mail)}">Send by email</a>
      </div></div>`;
  }

  function listHtml(reqs, docs) {
    const { h, can } = W();
    const reqRows = reqs.length ? reqs.map((r) => `
      <li class="dr-req">
        <div class="dr-req-main"><strong>${h(r.title)}</strong>
          <span class="badge ${STATE_BADGE[r.state]}">${STATE_LABEL[r.state]}</span></div>
        <div class="dr-req-sub">${r.files} file${r.files === 1 ? '' : 's'} received &middot;
          ${r.state === 'open' ? `open until ${when(r.expires_at)}` : `asked ${when(r.created_at)}`}
          ${r.reminders_sent ? ` &middot; reminded ${r.reminders_sent} time${r.reminders_sent === 1 ? '' : 's'}, last ${when(r.last_reminder_at)}` : ''}</div>
        ${checklistHtml(r)}
        ${r.state === 'open' ? `<label class="dr-auto"><input type="checkbox" data-dr-auto="${r.id}" ${r.auto_remind ? 'checked' : ''}>
          ${r.items && r.items.length ? 'Email the client a reminder every 3 days while items are missing (up to 3)' : 'Email the client a reminder every 3 days while nothing arrives (up to 3)'}</label>` : ''}
        <div class="dr-req-actions">
          ${r.state === 'open' ? `<button type="button" class="btn btn-secondary btn-sm" data-dr-share="${r.id}" title="Show the link again to copy it or send it on WhatsApp">Send link</button>` : ''}
          ${r.state === 'open' ? `<button type="button" class="btn btn-secondary btn-sm" data-dr-remind="${r.id}" ${r.can_remind ? '' : 'disabled'}
            title="${r.can_remind ? 'Email the client the upload link again now' : 'Add the client\u2019s email address, or make a new link, to send reminders'}">Remind now</button>` : ''}
          <button type="button" class="btn btn-outline btn-sm" data-dr-renew="${r.id}">${r.state === 'open' ? 'New link' : 'Reopen with a new link'}</button>
          ${r.state === 'open' ? `<button type="button" class="btn btn-outline btn-sm" data-dr-close="${r.id}">Close</button>` : ''}
        </div>
      </li>`).join('') : '<li class="ws-empty">No requests yet.</li>';
    const fresh = docs.filter((d) => !d.reviewed_at).length;
    const docRows = docs.length ? docs.map((d) => `
      <li class="dr-doc ${d.reviewed_at ? '' : 'dr-doc-new'}">
        <a class="dr-doc-name" href="/client-documents/${d.id}/download" download>${h(d.filename)}</a>
        ${d.reviewed_at ? '' : '<span class="badge badge-amber dr-new-tag">New</span>'}
        <span class="dr-doc-sub">${size(d.size)} &middot; ${when(d.uploaded_at)}${d.sender_name ? ` &middot; from ${h(d.sender_name)}` : ''}${d.request_title ? ` &middot; ${h(d.request_title)}` : ''}${d.item ? ` &middot; <span class="dr-doc-item">for ${h(d.item)}</span>` : ''}${d.reviewed_at ? ` &middot; checked ${when(d.reviewed_at)}${W().userName && d.reviewed_by ? ` by ${h(W().userName(d.reviewed_by) || 'a former member')}` : ''}` : ''}</span>
        ${d.sender_note ? `<span class="dr-doc-note">&ldquo;${h(d.sender_note)}&rdquo;</span>` : ''}
        <button type="button" class="btn btn-outline btn-sm dr-doc-check" data-dr-check="${d.id}" data-dr-to="${d.reviewed_at ? '0' : '1'}">${d.reviewed_at ? 'Mark as new' : 'Mark checked'}</button>
        ${can('assign_tasks') ? `<button type="button" class="ws-chip-x dr-doc-del" data-dr-del="${d.id}" aria-label="Delete ${h(d.filename)}">&times;</button>` : ''}
      </li>`).join('') : '<li class="ws-empty">Nothing received yet.</li>';
    return `<ul class="dr-reqs">${reqRows}</ul>
      <h5 class="dr-h5">Files received (${docs.length})${fresh ? ` &middot; <span class="dr-new-count">${fresh} new</span>` : ''}</h5>
      <ul class="dr-docs">${docRows}</ul>`;
  }

  async function load(clientId, client, made) {
    const box = $('cl-docs');
    if (!box) return;
    const { api, h, toast } = W();
    let reqs = [];
    let docs = [];
    let sched = null;
    try {
      [reqs, docs, sched] = await Promise.all([
        api(`/clients/${clientId}/document-requests`),
        api(`/clients/${clientId}/documents`),
        api(`/clients/${clientId}/document-schedule`),
      ]);
    } catch (err) { box.innerHTML = `<p class="ws-empty">${h(err.message)}</p>`; return; }
    box.innerHTML = `
      <div class="dr-head">
        <h4 class="panel-subtitle">Documents from the client</h4>
        ${client.is_active ? '<button type="button" class="btn btn-secondary btn-sm" id="dr-ask">Ask for documents</button>' : ''}
      </div>
      <form id="dr-form" class="ws-form dr-form hidden">
        <div class="form-group"><label for="dr-title">What do you need?</label>
          <input id="dr-title" class="select-input" list="dr-suggest" maxlength="200" required placeholder="Purchase invoices, ${h(lastMonth())}">
          <datalist id="dr-suggest">${suggestions().map((s) => `<option value="${h(s)}">`).join('')}</datalist></div>
        <div class="form-group"><label for="dr-note">Note for the client (optional)</label>
          <textarea id="dr-note" class="ask-textarea" rows="2" maxlength="1000" placeholder="Please include the bills from both branches."></textarea></div>
        <div class="form-group"><label for="dr-items">Checklist (optional)</label>
          <textarea id="dr-items" class="ask-textarea" rows="3" maxlength="4000" placeholder="Sales invoices&#10;Purchase invoices&#10;Bank statement"></textarea>
          <small class="dr-hint">${ITEMS_HINT}</small></div>
        <div class="form-group"><label for="dr-days">Link stays open for</label>
          <select id="dr-days" class="select-input"><option value="7">7 days</option><option value="14" selected>14 days</option><option value="30">30 days</option></select></div>
        <label class="dr-auto"><input type="checkbox" id="dr-remind" ${client.contact_email ? 'checked' : 'disabled'}>
          ${client.contact_email ? `Email ${h(client.contact_email)} a reminder every 3 days while nothing arrives (up to 3)` : 'Automatic email reminders need the client\u2019s email address (Edit client)'}</label>
        <div class="ws-cal-actions"><button type="submit" class="btn btn-primary">Make upload link</button>
          <button type="button" class="btn btn-outline" id="dr-cancel">Cancel</button></div>
      </form>
      ${client.is_active ? monthlyHtml(sched, client) : ''}
      ${made ? shareHtml(made, client) : ''}
      ${listHtml(reqs, docs)}`;
    bind(clientId, client, sched);
  }

  // Monthly requests (ADR 0069): the same papers every month, made and sent by the app.
  const TEMPLATE = 'Purchase and sales invoices, {month}';
  const dayName = (d) => `${d}${d % 10 === 1 && d !== 11 ? 'st' : d % 10 === 2 && d !== 12 ? 'nd' : d % 10 === 3 && d !== 13 ? 'rd' : 'th'}`;

  function monthlyHtml(sched, client) {
    const { h } = W();
    const s = sched || { title: TEMPLATE, note: '', items: [], day_of_month: 1, days_open: 14, auto_remind: true, active: true };
    const days = Array.from({ length: 28 }, (_, i) => i + 1);
    const summary = sched ? `
      <div class="dr-month-sum">
        <span class="dr-month-icon" aria-hidden="true">&#8635;</span>
        <div><strong>Every month on the ${dayName(sched.day_of_month)}</strong>${sched.active ? '' : ' <span class="badge badge-gray">Paused</span>'}
          <div class="dr-req-sub">${sched.active && sched.next_run
            ? `Next: &ldquo;${h(sched.next_title)}&rdquo;${sched.items && sched.items.length ? ` (${sched.items.length} item${sched.items.length === 1 ? '' : 's'})` : ''} on ${when(sched.next_run)}, ${client.contact_email ? `emailed to ${h(client.contact_email)}` : 'you will be told to send the link (no client email)'}`
            : 'No requests are made while paused.'}</div></div>
        <div class="dr-req-actions">
          <button type="button" class="btn btn-outline btn-sm" id="dr-month-edit">Change</button>
          <button type="button" class="btn btn-outline btn-sm" id="dr-month-pause">${sched.active ? 'Pause' : 'Resume'}</button>
          <button type="button" class="btn btn-outline btn-sm" id="dr-month-stop">Stop</button>
        </div>
      </div>` : '<button type="button" class="btn btn-outline btn-sm dr-month-start" id="dr-month-edit">&#8635; Ask every month</button>';
    return `<div class="dr-month">${summary}
      <form id="dr-month-form" class="ws-form dr-form hidden">
        <div class="form-group"><label for="dr-month-title">What do you need each month?</label>
          <input id="dr-month-title" class="select-input" maxlength="200" required value="${h(s.title)}">
          <small class="dr-hint">{month} becomes last month, such as &ldquo;${h(lastMonth())}&rdquo;.</small></div>
        <div class="form-group"><label for="dr-month-note">Note for the client (optional)</label>
          <textarea id="dr-month-note" class="ask-textarea" rows="2" maxlength="1000">${h(s.note)}</textarea></div>
        <div class="form-group"><label for="dr-month-items">Checklist (optional)</label>
          <textarea id="dr-month-items" class="ask-textarea" rows="3" maxlength="4000" placeholder="Sales register&#10;Purchase register&#10;Bank statement">${h((s.items || []).join('\n'))}</textarea>
          <small class="dr-hint">${ITEMS_HINT}</small></div>
        <div class="dr-month-row">
          <div class="form-group"><label for="dr-month-day">Ask on the</label>
            <select id="dr-month-day" class="select-input">${days.map((d) => `<option value="${d}" ${d === s.day_of_month ? 'selected' : ''}>${dayName(d)} of the month</option>`).join('')}</select></div>
          <div class="form-group"><label for="dr-month-open">Link stays open for</label>
            <select id="dr-month-open" class="select-input">${[7, 10, 14, 21, 30].map((d) => `<option value="${d}" ${d === s.days_open ? 'selected' : ''}>${d} days</option>`).join('')}</select></div>
        </div>
        <label class="dr-auto"><input type="checkbox" id="dr-month-remind" ${s.auto_remind ? 'checked' : ''}>
          Email reminders every 3 days while nothing arrives (up to 3)</label>
        <div class="ws-cal-actions"><button type="submit" class="btn btn-primary">${sched ? 'Save' : 'Start monthly requests'}</button>
          <button type="button" class="btn btn-outline" id="dr-month-cancel">Cancel</button></div>
      </form></div>`;
  }

  function bind(clientId, client, sched) {
    const { api, toast } = W();
    const on = (id, ev, fn) => { const el = $(id); if (el) el.addEventListener(ev, fn); };
    const saveMonthly = async (body, msg) => {
      try {
        await api(`/clients/${clientId}/document-schedule`, { method: 'PUT', json: body });
        toast(msg);
        await load(clientId, client);
      } catch (err) { toast(err.message, 'error'); }
    };
    on('dr-month-edit', 'click', () => { $('dr-month-form').classList.remove('hidden'); $('dr-month-title').focus(); });
    on('dr-month-cancel', 'click', () => $('dr-month-form').classList.add('hidden'));
    on('dr-month-form', 'submit', (e) => {
      e.preventDefault();
      saveMonthly({
        title: $('dr-month-title').value.trim(),
        note: $('dr-month-note').value.trim(),
        items: parseItems($('dr-month-items').value),
        day_of_month: Number($('dr-month-day').value),
        days_open: Number($('dr-month-open').value),
        auto_remind: $('dr-month-remind').checked,
        active: sched ? sched.active : true,
      }, sched ? 'Monthly request saved.' : 'Monthly requests started.');
    });
    on('dr-month-pause', 'click', () => {
      const { title, note, items, day_of_month: day, days_open: open, auto_remind: remind, active } = sched;
      saveMonthly({ title, note, items, day_of_month: day, days_open: open, auto_remind: remind, active: !active },
        active ? 'Monthly requests paused.' : 'Monthly requests resumed.');
    });
    on('dr-month-stop', 'click', async () => {
      if (!window.confirm('Stop asking this client every month? Requests already sent stay open.')) return;
      try { await api(`/clients/${clientId}/document-schedule`, { method: 'DELETE' }); toast('Monthly requests stopped.'); await load(clientId, client); } catch (err) { toast(err.message, 'error'); }
    });
    document.querySelectorAll('[data-dr-share]').forEach((b) => b.addEventListener('click', async () => {
      try {
        const { url } = await api(`/document-requests/${b.dataset.drShare}/link`);
        const title = b.closest('.dr-req').querySelector('strong').textContent;
        await load(clientId, client, { title, url });
        const panel = document.querySelector('.dr-made');
        if (panel) panel.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      } catch (err) { toast(err.message, 'error'); }
    }));
    on('dr-ask', 'click', () => { $('dr-form').classList.remove('hidden'); $('dr-title').focus(); });
    on('dr-cancel', 'click', () => $('dr-form').classList.add('hidden'));
    on('dr-form', 'submit', async (e) => {
      e.preventDefault();
      const title = $('dr-title').value.trim();
      if (title.length < 3) { toast('Say what you need, for example "Purchase invoices, Dec 2026".', 'error'); return; }
      try {
        const made = await api(`/clients/${clientId}/document-requests`, {
          method: 'POST',
          json: { title, note: $('dr-note').value.trim(), days: Number($('dr-days').value), auto_remind: $('dr-remind').checked, items: parseItems($('dr-items').value) },
        });
        await load(clientId, client, made);
      } catch (err) { toast(err.message, 'error'); }
    });
    on('dr-copy', 'click', async () => {
      const box = $('dr-link');
      try { await navigator.clipboard.writeText(box.value); toast('Link copied.'); } catch (_) { box.select(); toast('Press Ctrl+C to copy the selected link.'); }
    });
    document.querySelectorAll('[data-dr-renew]').forEach((b) => b.addEventListener('click', async () => {
      if (!window.confirm('Make a new link for this request? The old link stops working.')) return;
      try { await load(clientId, client, await api(`/document-requests/${b.dataset.drRenew}/new-link`, { method: 'POST' })); } catch (err) { toast(err.message, 'error'); }
    }));
    document.querySelectorAll('[data-dr-close]').forEach((b) => b.addEventListener('click', async () => {
      try { await api(`/document-requests/${b.dataset.drClose}/close`, { method: 'POST' }); toast('Request closed. The link no longer works.'); await load(clientId, client); } catch (err) { toast(err.message, 'error'); }
    }));
    document.querySelectorAll('[data-dr-remind]').forEach((b) => b.addEventListener('click', async () => {
      b.disabled = true;
      try {
        await api(`/document-requests/${b.dataset.drRemind}/remind`, { method: 'POST' });
        toast(`Reminder emailed to ${client.contact_email}.`);
        await load(clientId, client);
      } catch (err) { b.disabled = false; toast(err.message, 'error'); }
    }));
    document.querySelectorAll('[data-dr-auto]').forEach((box) => box.addEventListener('change', async () => {
      try {
        await api(`/document-requests/${box.dataset.drAuto}`, { method: 'PATCH', json: { auto_remind: box.checked } });
        toast(box.checked ? 'Automatic reminders on.' : 'Automatic reminders off.');
      } catch (err) { box.checked = !box.checked; toast(err.message, 'error'); }
    }));
    document.querySelectorAll('[data-dr-del]').forEach((b) => b.addEventListener('click', async () => {
      if (!window.confirm('Delete this file for good?')) return;
      try { await api(`/client-documents/${b.dataset.drDel}`, { method: 'DELETE' }); toast('File deleted.'); await load(clientId, client); } catch (err) { toast(err.message, 'error'); }
    }));
    document.querySelectorAll('[data-dr-check]').forEach((b) => b.addEventListener('click', async () => {
      const reviewed = b.dataset.drTo === '1';
      b.disabled = true;
      try {
        await api('/client-documents/reviewed', { method: 'POST', json: { ids: [Number(b.dataset.drCheck)], reviewed } });
        toast(reviewed ? 'Marked as checked.' : 'Marked as new.');
        await load(clientId, client);
      } catch (err) { b.disabled = false; toast(err.message, 'error'); }
    }));
  }

  // Dashboard: files clients sent that nobody has checked yet (ADR 0071).
  async function renderInbox() {
    const card = $('dash-inbox-card');
    if (!card) return;
    const { api, h, toast, openClient, goto } = W();
    let rows = [];
    try { rows = await api('/client-documents'); } catch (_) { card.classList.add('hidden'); return; }
    card.classList.toggle('hidden', !rows.length);
    if (!rows.length) return;
    const clients = new Set(rows.map((d) => d.client_id)).size;
    $('dash-inbox-sum').textContent = `${rows.length}${rows.length === 200 ? '+' : ''} file${rows.length === 1 ? '' : 's'} from ${clients} client${clients === 1 ? '' : 's'}`;
    const day = 24 * 3600 * 1000;
    $('dash-inbox').innerHTML = rows.slice(0, 10).map((d) => {
      const age = Math.max(0, Math.floor((Date.now() - new Date(d.uploaded_at)) / day));
      return `<li class="dr-wait-row dr-inbox-row" data-dr-doc="${d.id}">
        <span class="dr-wait-main">
          <button type="button" class="dr-inbox-client" data-dr-client="${d.client_id}">${h(d.client_name || '')}</button>
          <a href="/client-documents/${d.id}/download" download class="dr-inbox-file">${h(d.filename)}</a>
          <span>${d.request_title ? h(d.request_title) : 'No request'}${d.item ? ` &middot; for ${h(d.item)}` : ''}${d.sender_note ? ` &middot; &ldquo;${h(d.sender_note)}&rdquo;` : ''}</span>
        </span>
        <span class="dr-wait-meta">
          <span>${size(d.size)}</span>
          <span>${age ? `${age} day${age === 1 ? '' : 's'} ago` : 'today'}</span>
          <button type="button" class="btn btn-outline btn-sm" data-dr-inbox-check="${d.id}">Mark checked</button>
        </span></li>`;
    }).join('') + (rows.length > 10 ? `<li class="dr-wait-more">and ${rows.length - 10} more</li>` : '');
    const mark = async (ids, msg) => {
      try {
        const r = await api('/client-documents/reviewed', { method: 'POST', json: { ids, reviewed: true } });
        toast(msg(r.changed));
        await renderInbox();
      } catch (err) { toast(err.message, 'error'); }
    };
    $('dash-inbox').querySelectorAll('[data-dr-inbox-check]').forEach((b) => b.addEventListener('click', () => {
      b.disabled = true;
      mark([Number(b.dataset.drInboxCheck)], () => 'Marked as checked.');
    }));
    $('dash-inbox').querySelectorAll('[data-dr-client]').forEach((b) => b.addEventListener('click', () => {
      goto('tab-clients'); openClient(Number(b.dataset.drClient));
    }));
    const all = $('dash-inbox-all');
    all.onclick = () => {
      if (!window.confirm(`Mark all ${rows.length} files as checked?`)) return;
      mark(rows.map((d) => d.id), (n) => `${n} file${n === 1 ? '' : 's'} marked as checked.`);
    };
  }

  // Dashboard: open requests across the firm, the longest waiting first (ADR 0068).
  async function renderWaiting() {
    const card = $('dash-waiting-card');
    if (!card) return;
    const { api, h, openClient, goto } = W();
    let rows = [];
    try { rows = await api('/document-requests'); } catch (_) { card.classList.add('hidden'); return; }
    card.classList.toggle('hidden', !rows.length);
    if (!rows.length) return;
    const day = 24 * 3600 * 1000;
    const nothing = rows.filter((r) => !r.files).length;
    $('dash-waiting-sum').textContent = `${rows.length} open request${rows.length === 1 ? '' : 's'}${nothing ? `, ${nothing} with nothing received` : ''}`;
    $('dash-waiting').innerHTML = rows.slice(0, 8).map((r) => {
      const waited = Math.max(0, Math.floor((Date.now() - new Date(r.created_at)) / day));
      const left = Math.max(0, Math.ceil((new Date(r.expires_at) - Date.now()) / day));
      return `<li class="dr-wait-row ws-clickable" data-dr-client="${r.client_id}" tabindex="0" role="button">
        <span class="dr-wait-main"><strong>${h(r.client_name || '')}</strong><span>${h(r.title)}</span></span>
        <span class="dr-wait-meta">
          ${r.items && r.items.length
            ? `<span class="badge ${r.missing.length ? 'badge-amber' : 'badge-green'}">${r.items.length - r.missing.length} of ${r.items.length} items</span>`
            : (r.files ? `<span class="badge badge-green">${r.files} file${r.files === 1 ? '' : 's'}</span>` : '<span class="badge badge-amber">Nothing yet</span>')}
          <span>${waited ? `${waited} day${waited === 1 ? '' : 's'} waiting` : 'asked today'}</span>
          <span>${left <= 2 ? `<strong class="dr-wait-soon">link ends in ${left} day${left === 1 ? '' : 's'}</strong>` : `${left} days left`}</span>
          ${r.reminders_sent ? `<span>reminded ${r.reminders_sent}&times;</span>` : (r.auto_remind && r.can_remind ? '<span>auto reminders on</span>' : '')}
        </span></li>`;
    }).join('') + (rows.length > 8 ? `<li class="dr-wait-more">and ${rows.length - 8} more</li>` : '');
    $('dash-waiting').querySelectorAll('[data-dr-client]').forEach((el) => {
      const open = () => { goto('tab-clients'); openClient(Number(el.dataset.drClient)); };
      el.addEventListener('click', open);
      el.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } });
    });
  }

  // Many clients at once (ADR 0070), from the Clients tab's selection.
  function openBulk(chosen) {
    const { h } = W();
    const withEmail = chosen.filter((c) => c.contact_email).length;
    const names = chosen.slice(0, 6).map((c) => h(c.name)).join(', ') + (chosen.length > 6 ? ` and ${chosen.length - 6} more` : '');
    const days = Array.from({ length: 28 }, (_, i) => i + 1);
    openDrawer(`Ask ${chosen.length} client${chosen.length === 1 ? '' : 's'} for documents`, 'DOCUMENTS', `
      <form id="drb-form" class="ws-form">
        <p class="dr-bulk-who">${names}</p>
        <fieldset class="dr-bulk-mode"><legend class="visually-hidden">When</legend>
          <label><input type="radio" name="drb-mode" value="once" checked> Once, now</label>
          <label><input type="radio" name="drb-mode" value="monthly"> Every month</label>
        </fieldset>
        <div class="form-group"><label for="drb-title">What do you need?</label>
          <input id="drb-title" class="select-input" list="drb-suggest" maxlength="200" required value="Purchase and sales invoices, ${h(lastMonth())}">
          <datalist id="drb-suggest">${suggestions().map((s) => `<option value="${h(s)}">`).join('')}</datalist>
          <small class="dr-hint hidden" id="drb-month-hint">{month} becomes last month, such as &ldquo;${h(lastMonth())}&rdquo;.</small></div>
        <div class="form-group"><label for="drb-note">Note for the clients (optional)</label>
          <textarea id="drb-note" class="ask-textarea" rows="2" maxlength="1000"></textarea></div>
        <div class="form-group"><label for="drb-items">Checklist (optional)</label>
          <textarea id="drb-items" class="ask-textarea" rows="3" maxlength="4000" placeholder="Sales invoices&#10;Purchase invoices&#10;Bank statement"></textarea>
          <small class="dr-hint">${ITEMS_HINT}</small></div>
        <div class="dr-month-row">
          <div class="form-group hidden" id="drb-day-group"><label for="drb-day">Ask on the</label>
            <select id="drb-day" class="select-input">${days.map((d) => `<option value="${d}">${dayName(d)} of the month</option>`).join('')}</select></div>
          <div class="form-group"><label for="drb-days">Link stays open for</label>
            <select id="drb-days" class="select-input">${[7, 10, 14, 21, 30].map((d) => `<option value="${d}" ${d === 14 ? 'selected' : ''}>${d} days</option>`).join('')}</select></div>
        </div>
        <label class="dr-auto" id="drb-email-row"><input type="checkbox" id="drb-email" checked>
          Email each client its own link now (${withEmail} of ${chosen.length} have an email address)</label>
        <label class="dr-auto"><input type="checkbox" id="drb-remind" checked>
          Email reminders every 3 days while nothing arrives (up to 3)</label>
        <div class="ws-cal-actions"><button type="submit" class="btn btn-primary" id="drb-go">Ask ${chosen.length} client${chosen.length === 1 ? '' : 's'}</button></div>
      </form>
      <div id="drb-result"></div>`);
    const monthly = () => document.querySelector('input[name="drb-mode"]:checked').value === 'monthly';
    document.querySelectorAll('input[name="drb-mode"]').forEach((r) => r.addEventListener('change', () => {
      const m = monthly();
      const title = $('drb-title');
      if (m && !title.value.includes('{month}')) title.value = 'Purchase and sales invoices, {month}';
      if (!m && title.value.includes('{month}')) title.value = title.value.replace('{month}', lastMonth());
      $('drb-day-group').classList.toggle('hidden', !m);
      $('drb-month-hint').classList.toggle('hidden', !m);
      $('drb-email-row').classList.toggle('hidden', m);
      $('drb-go').textContent = m ? `Set monthly for ${chosen.length} client${chosen.length === 1 ? '' : 's'}` : `Ask ${chosen.length} client${chosen.length === 1 ? '' : 's'}`;
    }));
    $('drb-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const { api, toast } = W();
      const title = $('drb-title').value.trim();
      if (title.length < 3) { toast('Say what you need.', 'error'); return; }
      const ids = chosen.map((c) => c.id);
      const common = { client_ids: ids, title, note: $('drb-note').value.trim(), auto_remind: $('drb-remind').checked, items: parseItems($('drb-items').value) };
      $('drb-go').disabled = true;
      try {
        const rows = monthly()
          ? await api('/document-schedules/bulk', { method: 'PUT', json: { ...common, day_of_month: Number($('drb-day').value), days_open: Number($('drb-days').value) } })
          : await api('/document-requests/bulk', { method: 'POST', json: { ...common, days: Number($('drb-days').value), send_email: $('drb-email').checked } });
        const ok = rows.filter((r) => r.ok).length;
        const mailed = rows.filter((r) => r.emailed).length;
        $('drb-form').classList.add('hidden');
        $('drb-result').innerHTML = `
          <p class="ws-cal-ok">${monthly() ? `Monthly request set for ${ok} of ${rows.length}.` : `Asked ${ok} of ${rows.length}${mailed ? `; ${mailed} emailed` : ''}.`}</p>
          <ul class="dr-bulk-list">${rows.map((r) => `<li class="${r.ok ? '' : 'dr-bulk-skip'}">
            <strong>${h(r.client_name || 'Unknown client')}</strong><span>${h(r.detail)}</span></li>`).join('')}</ul>
          <button type="button" class="btn btn-outline" id="drb-done">Done</button>`;
        $('drb-done').addEventListener('click', closeDrawer);
        toast(monthly() ? 'Monthly requests set.' : `Asked ${ok} client${ok === 1 ? '' : 's'}.`);
        if (window.gstcDocReq) renderWaiting();
      } catch (err) { $('drb-go').disabled = false; toast(err.message, 'error'); }
    });
  }

  window.gstcDocReq = { load, renderWaiting, renderInbox, openBulk };
})();
