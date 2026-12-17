/* GSTR-1 filing (ADR 0039): prepare from the sales register, approve (maker-checker),
   then file on the GST portal with the downloaded JSON or through a GSP, and keep the ARN. */
(function () {
  'use strict';
  const W = () => window.gstcWs;
  const STATUS = { prepared: 'Awaiting approval', approved: 'Approved', uploaded: 'Uploaded to GSTN', filed: 'Filed' };
  const BADGE = { prepared: 'badge-amber', approved: 'badge-indigo', uploaded: 'badge-indigo', filed: 'badge-green' };
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  let gsp = null;

  const monthLabel = (p) => { const [y, m] = p.split('-'); return `${MONTHS[Number(m) - 1]} ${y}`; };
  const rupees = (v) => 'Rs ' + Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const statusBadge = (f) => f.practice
    ? '<span class="badge badge-gray">Practice run</span>'
    : `<span class="badge ${BADGE[f.status]}">${STATUS[f.status]}</span>`;

  function lastMonth() {
    const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
  }

  async function render() {
    const { api, h } = W();
    if (!gsp) gsp = await api('/filings/gsp');
    const mode = document.getElementById('filing-mode');
    mode.textContent = gsp.mode === 'off' ? 'Portal upload' : gsp.live ? `GSP: ${gsp.mode}` : 'GSP sandbox';
    mode.title = gsp.note || '';
    const st = document.getElementById('filing-filter-status').value;
    const rows = await api(`/filings${st ? `?status=${st}` : ''}`);
    const table = document.getElementById('filings-table');
    table.innerHTML = `
      <thead><tr><th>Return</th><th>Client</th><th>Period</th><th class="num">Total tax</th><th>Prepared by</th><th>Status</th><th>ARN</th></tr></thead>
      <tbody>${rows.length ? rows.map((f) => `
        <tr data-filing="${f.id}" class="ws-clickable">
          <td class="font-bold" style="white-space:nowrap">GSTR-1</td>
          <td>${h(f.client_name)}<div class="muted">${h(f.gstin)}</div></td>
          <td>${monthLabel(f.period)}</td>
          <td class="num">${rupees(f.summary.total_tax)}</td>
          <td>${h(f.prepared_by || '-')}</td>
          <td>${statusBadge(f)}</td>
          <td class="ws-mono">${h(f.arn || '-')}</td>
        </tr>`).join('') : '<tr><td colspan="7" class="ws-empty">No returns prepared yet. Use "Prepare GSTR-1" to start one.</td></tr>'}
      </tbody>`;
    table.querySelectorAll('[data-filing]').forEach((tr) =>
      tr.addEventListener('click', () => openFiling(Number(tr.dataset.filing)).catch((e) => W().toast(e.message, 'error'))));
  }

  // ------------------------------------------------------------ prepare

  function openNew() {
    const { ws, h } = W();
    if (!ws.clients.length) { W().toast('Add a client first, from the Clients tab.', 'error'); return; }
    openDrawer('Prepare GSTR-1', 'FILING', `
      <form id="filing-new-form" class="ws-form">
        <div class="form-group"><label for="fn-client">Client</label>
          <select id="fn-client" class="select-input" required>${ws.clients.map((c) => `<option value="${c.id}">${h(c.name)} (${h(c.gstin)})</option>`).join('')}</select></div>
        <div class="ws-grid-2">
          <div class="form-group"><label for="fn-period">Return period</label>
            <input type="month" id="fn-period" class="text-input" required value="${lastMonth()}"></div>
          <div class="form-group"><label for="fn-b2cl">B2CL threshold (Rs, optional)</label>
            <input type="number" id="fn-b2cl" class="text-input" min="0" step="1" placeholder="by date"></div>
        </div>
        <div class="form-group"><label for="fn-file">Sales register (CSV)</label>
          <input type="file" id="fn-file" accept=".csv,text/csv" required>
          <div class="muted">Same columns as the template above. The file is read and discarded; the prepared return is kept.</div></div>
        <div class="ws-actions">
          <button type="submit" class="btn btn-primary" id="fn-submit">Prepare return</button>
          <button type="button" class="btn btn-outline" id="fn-sample">Use the sample register</button>
        </div>
      </form>`);
    document.getElementById('fn-sample').addEventListener('click', async () => {
      try {
        const text = await (await fetch('/ui/samples/sales_register.csv')).text();
        const dt = new DataTransfer();
        dt.items.add(new File([text], 'sales_register_sample.csv', { type: 'text/csv' }));
        document.getElementById('fn-file').files = dt.files;
        document.getElementById('fn-period').value = '2026-11';
        W().toast('Sample register attached (November 2026).');
      } catch (err) { W().toast(err.message, 'error'); }
    });
    document.getElementById('filing-new-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const fd = new FormData();
      fd.append('client_id', document.getElementById('fn-client').value);
      fd.append('period', document.getElementById('fn-period').value);
      const b2cl = document.getElementById('fn-b2cl').value;
      if (b2cl) fd.append('b2cl_limit', b2cl);
      fd.append('sales_register', document.getElementById('fn-file').files[0]);
      const btn = document.getElementById('fn-submit');
      btn.disabled = true;
      try {
        const f = await W().api('/filings', { method: 'POST', body: fd });
        W().toast('Return prepared. A manager can now review and approve it.');
        await render();
        openFiling(f.id);
      } catch (err) { W().toast(err.message, 'error'); } finally { btn.disabled = false; }
    });
  }

  // ------------------------------------------------------------ detail

  function totals(f) {
    const s = f.summary;
    const c = s.counts || {};
    return `
      <table class="data-table ws-mt">
        <tbody>
          <tr><td>Taxable value</td><td class="num">${rupees(s.taxable_value)}</td></tr>
          <tr><td>IGST</td><td class="num">${rupees(s.igst)}</td></tr>
          <tr><td>CGST</td><td class="num">${rupees(s.cgst)}</td></tr>
          <tr><td>SGST</td><td class="num">${rupees(s.sgst)}</td></tr>
          <tr><td>Cess</td><td class="num">${rupees(s.cess)}</td></tr>
          <tr><td class="font-bold">Total tax</td><td class="num font-bold">${rupees(s.total_tax)}</td></tr>
        </tbody>
      </table>
      <p class="muted">${s.rows || 0} sales rows: ${c.b2b_invoices || 0} B2B, ${c.b2cl_invoices || 0} B2CL and
        ${c.export_invoices || 0} export invoices, ${c.b2cs_rows || 0} B2CS rows, ${(c.cdnr_notes || 0) + (c.cdnur_notes || 0)} credit/debit notes.
        Credit notes are netted off.</p>`;
  }

  function steps(f) {
    const { h, can } = W();
    if (f.status === 'filed') {
      return f.practice
        ? `<div class="ws-note">Practice run in the GSP sandbox: nothing was sent to GSTN. Reopen to prepare it for real filing.</div>
           ${can('assign_tasks') ? '<button type="button" class="btn btn-outline ws-mt" id="fd-reopen">Reopen</button>' : ''}`
        : `<div class="ws-note"><strong>Filed.</strong> ARN ${h(f.arn)} on ${W().fmtDate(f.filed_on)}${f.filed_by ? ` by ${h(f.filed_by)}` : ''}. The GSTR-1 task for the period is marked done.</div>`;
    }
    if (f.status === 'prepared') {
      return can('assign_tasks')
        ? `<p>Check the figures and warnings above against the books, then approve. The person who prepared the return cannot approve it.</p>
           <div class="ws-actions"><button type="button" class="btn btn-primary" id="fd-approve">Approve return</button></div>`
        : '<p class="muted">Waiting for a manager to review and approve.</p>';
    }
    if (!can('assign_tasks')) return '<p class="muted">Approved. A manager files it.</p>';
    const portal = `
      <h4 class="panel-subtitle ws-mt">File on the GST portal</h4>
      <ol class="ws-steps">
        <li>Download the JSON (button above).</li>
        <li>On gst.gov.in: Returns Dashboard, period ${monthLabel(f.period)}, GSTR-1, <em>Prepare offline</em>, Upload, choose the file.</li>
        <li>When the portal shows it processed, check the summary and file with DSC or EVC.</li>
        <li>Record the ARN here.</li>
      </ol>
      <form id="fd-record" class="ws-form">
        <div class="ws-grid-2">
          <div class="form-group"><label for="fd-arn">ARN</label><input id="fd-arn" class="text-input ws-mono" maxlength="40" required placeholder="AA291226012345X"></div>
          <div class="form-group"><label for="fd-filed-on">Filed on</label><input type="date" id="fd-filed-on" class="text-input" required value="${new Date().toISOString().slice(0, 10)}"></div>
        </div>
        <button type="submit" class="btn btn-secondary">Record as filed</button>
      </form>`;
    let viaGsp = '';
    if (gsp && gsp.available) {
      const tag = gsp.live ? '' : ' <span class="badge badge-gray">Sandbox</span>';
      const errs = f.gsp_errors.length
        ? `<div class="ws-warn"><strong>GSTN reported errors; fix the register and prepare again:</strong>${f.gsp_errors.map((e) => `<div>${h(e)}</div>`).join('')}</div>` : '';
      viaGsp = f.status === 'approved' ? `
        <h4 class="panel-subtitle ws-mt">File through the GSP${tag}</h4>
        <p class="muted">${h(gsp.note)}</p>${errs}
        <form id="fd-upload" class="ws-form">
          <div class="ws-grid-2">
            <div class="form-group"><label for="fd-user">Client's GST portal username</label><input id="fd-user" class="text-input" maxlength="60" required></div>
            <div class="form-group"><label for="fd-otp">OTP</label><input id="fd-otp" class="text-input" maxlength="10" inputmode="numeric" placeholder="Send OTP first"></div>
          </div>
          <div class="ws-actions">
            <button type="button" class="btn btn-secondary" id="fd-send-otp">Send OTP</button>
            <button type="submit" class="btn btn-primary">Upload to GSTN</button>
          </div>
        </form>` : `
        <h4 class="panel-subtitle ws-mt">File through the GSP${tag}</h4>
        <div class="ws-note">GSTN accepted the upload (reference ${h(f.gsp_reference)}). File with the authorised signatory's EVC.</div>
        <form id="fd-file" class="ws-form">
          <div class="ws-grid-2">
            <div class="form-group"><label for="fd-pan">Signatory PAN</label><input id="fd-pan" class="text-input ws-mono" maxlength="10" required placeholder="ABCDE1234F"></div>
            <div class="form-group"><label for="fd-evc">EVC OTP</label><input id="fd-evc" class="text-input" maxlength="10" inputmode="numeric" placeholder="Send EVC OTP first"></div>
          </div>
          <div class="ws-actions">
            <button type="button" class="btn btn-secondary" id="fd-send-evc">Send EVC OTP</button>
            <button type="submit" class="btn btn-primary">File return</button>
          </div>
        </form>`;
    }
    return viaGsp + portal + '<button type="button" class="btn btn-outline ws-mt" id="fd-reopen">Reopen for changes</button>';
  }

  async function openFiling(id) {
    const { api, h, fmtDate, can } = W();
    const f = await api(`/filings/${id}`);
    openDrawer(`GSTR-1 ${monthLabel(f.period)}`, 'FILING', `
      <dl class="ws-dl">
        <dt>Client</dt><dd>${h(f.client_name)}</dd>
        <dt>GSTIN</dt><dd class="ws-mono">${h(f.gstin)}</dd>
        <dt>Status</dt><dd>${statusBadge(f)}</dd>
        <dt>Prepared by</dt><dd>${h(f.prepared_by || '-')}</dd>
        <dt>Approved by</dt><dd>${f.approved_by ? `${h(f.approved_by)} <span class="muted">${fmtDate(f.approved_at)}</span>` : '-'}</dd>
        ${f.arn ? `<dt>ARN</dt><dd class="ws-mono">${h(f.arn)}</dd>` : ''}
      </dl>
      ${totals(f)}
      ${f.warnings.length ? `<div class="ws-warn"><strong>${f.status === 'prepared' ? 'Check before approving' : 'Warnings from the register checks'}:</strong>${f.warnings.map((w) => `<div>${h(w)}</div>`).join('')}</div>` : '<div class="ws-note">No warnings from the register checks.</div>'}
      <div class="ws-actions ws-mt">
        <a class="btn btn-secondary" id="fd-json" href="/filings/${f.id}/json" download>Download GSTR-1 JSON</a>
        ${can('assign_tasks') && !(f.status === 'filed' && !f.practice) ? '<button type="button" class="btn btn-outline ws-danger" id="fd-delete">Delete</button>' : ''}
      </div>
      ${steps(f)}
      <details class="ws-mt"><summary class="muted">Assumptions</summary>
        <ul class="muted">${f.assumptions.map((a) => `<li>${h(a)}</li>`).join('')}</ul></details>
      <p class="muted">${h(f.disclaimer)}</p>`);

    const act = async (path, json, msg) => {
      try {
        const r = await api(`/filings/${id}${path}`, { method: 'POST', json });
        if (msg) W().toast(msg);
        if (r) { await render(); await openFiling(id); }
        return true;
      } catch (err) { W().toast(err.message, 'error'); return false; }
    };
    const on = (elId, ev, fn) => { const el = document.getElementById(elId); if (el) el.addEventListener(ev, fn); };
    const val = (elId) => document.getElementById(elId).value.trim();

    on('fd-approve', 'click', () => act('/approve', undefined, 'Return approved.'));
    on('fd-reopen', 'click', () => { if (confirm('Reopen this return? The approval is cleared.')) act('/reopen', undefined, 'Reopened.'); });
    on('fd-delete', 'click', async () => {
      if (!confirm('Delete this prepared return?')) return;
      try { await api(`/filings/${id}`, { method: 'DELETE' }); closeDrawer(); W().toast('Deleted.'); render(); } catch (err) { W().toast(err.message, 'error'); }
    });
    on('fd-record', 'submit', (e) => { e.preventDefault(); act('/record', { arn: val('fd-arn'), filed_on: val('fd-filed-on') }, 'Recorded as filed.'); });
    on('fd-send-otp', 'click', async () => {
      if (!val('fd-user')) { W().toast('Enter the GST portal username first.', 'error'); return; }
      if (await act('/gsp/otp', { username: val('fd-user') })) W().toast('OTP sent to the registered mobile and email.');
    });
    on('fd-upload', 'submit', (e) => {
      e.preventDefault();
      act('/gsp/upload', { username: val('fd-user'), otp: val('fd-otp') }, 'Uploaded. GSTN has checked the return.');
    });
    on('fd-send-evc', 'click', async () => {
      if (await act('/gsp/evc', { pan: val('fd-pan') })) W().toast('EVC OTP sent to the authorised signatory.');
    });
    on('fd-file', 'submit', (e) => {
      e.preventDefault();
      act('/gsp/file', { pan: val('fd-pan'), otp: val('fd-evc') }, 'Filed.');
    });
  }

  function bind() {
    const btn = document.getElementById('btn-new-filing');
    if (!btn) return;
    btn.addEventListener('click', openNew);
    document.getElementById('filing-filter-status').addEventListener('change', () =>
      render().catch((e) => W().toast(e.message, 'error')));
  }

  window.gstcFilings = { render };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();
})();
