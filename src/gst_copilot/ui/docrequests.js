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
      <p class="ws-cal-ok">Link ready. Send it to the client now: for safety it is shown only once.</p>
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
          ${r.state === 'open' ? `open until ${when(r.expires_at)}` : `asked ${when(r.created_at)}`}</div>
        <div class="dr-req-actions">
          <button type="button" class="btn btn-outline btn-sm" data-dr-renew="${r.id}">${r.state === 'open' ? 'New link' : 'Reopen with a new link'}</button>
          ${r.state === 'open' ? `<button type="button" class="btn btn-outline btn-sm" data-dr-close="${r.id}">Close</button>` : ''}
        </div>
      </li>`).join('') : '<li class="ws-empty">No requests yet.</li>';
    const docRows = docs.length ? docs.map((d) => `
      <li class="dr-doc">
        <a class="dr-doc-name" href="/client-documents/${d.id}/download" download>${h(d.filename)}</a>
        <span class="dr-doc-sub">${size(d.size)} &middot; ${when(d.uploaded_at)}${d.sender_name ? ` &middot; from ${h(d.sender_name)}` : ''}${d.request_title ? ` &middot; ${h(d.request_title)}` : ''}</span>
        ${d.sender_note ? `<span class="dr-doc-note">&ldquo;${h(d.sender_note)}&rdquo;</span>` : ''}
        ${can('assign_tasks') ? `<button type="button" class="ws-chip-x dr-doc-del" data-dr-del="${d.id}" aria-label="Delete ${h(d.filename)}">&times;</button>` : ''}
      </li>`).join('') : '<li class="ws-empty">Nothing received yet.</li>';
    return `<ul class="dr-reqs">${reqRows}</ul>
      <h5 class="dr-h5">Files received (${docs.length})</h5>
      <ul class="dr-docs">${docRows}</ul>`;
  }

  async function load(clientId, client, made) {
    const box = $('cl-docs');
    if (!box) return;
    const { api, h, toast } = W();
    let reqs = [];
    let docs = [];
    try {
      [reqs, docs] = await Promise.all([
        api(`/clients/${clientId}/document-requests`),
        api(`/clients/${clientId}/documents`),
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
        <div class="form-group"><label for="dr-days">Link stays open for</label>
          <select id="dr-days" class="select-input"><option value="7">7 days</option><option value="14" selected>14 days</option><option value="30">30 days</option></select></div>
        <div class="ws-cal-actions"><button type="submit" class="btn btn-primary">Make upload link</button>
          <button type="button" class="btn btn-outline" id="dr-cancel">Cancel</button></div>
      </form>
      ${made ? shareHtml(made, client) : ''}
      ${listHtml(reqs, docs)}`;
    bind(clientId, client);
  }

  function bind(clientId, client) {
    const { api, toast } = W();
    const on = (id, ev, fn) => { const el = $(id); if (el) el.addEventListener(ev, fn); };
    on('dr-ask', 'click', () => { $('dr-form').classList.remove('hidden'); $('dr-title').focus(); });
    on('dr-cancel', 'click', () => $('dr-form').classList.add('hidden'));
    on('dr-form', 'submit', async (e) => {
      e.preventDefault();
      const title = $('dr-title').value.trim();
      if (title.length < 3) { toast('Say what you need, for example "Purchase invoices, Dec 2026".', 'error'); return; }
      try {
        const made = await api(`/clients/${clientId}/document-requests`, {
          method: 'POST', json: { title, note: $('dr-note').value.trim(), days: Number($('dr-days').value) },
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
    document.querySelectorAll('[data-dr-del]').forEach((b) => b.addEventListener('click', async () => {
      if (!window.confirm('Delete this file for good?')) return;
      try { await api(`/client-documents/${b.dataset.drDel}`, { method: 'DELETE' }); toast('File deleted.'); await load(clientId, client); } catch (err) { toast(err.message, 'error'); }
    }));
  }

  window.gstcDocReq = { load };
})();
