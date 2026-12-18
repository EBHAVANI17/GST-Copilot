/* Return filing (ADR 0039, 0040): prepare GSTR-1 from the sales register, or GSTR-3B with
   ITC, set-off, interest and late fee; approve (maker-checker), then file on the GST portal
   or through a GSP, and keep the ARN. */
(function () {
  'use strict';
  const W = () => window.gstcWs;
  const STATUS = { prepared: 'Awaiting approval', approved: 'Approved', uploaded: 'Uploaded to GSTN', filed: 'Filed' };
  const BADGE = { prepared: 'badge-amber', approved: 'badge-indigo', uploaded: 'badge-indigo', filed: 'badge-green' };
  const FORMS = { GSTR1: 'GSTR-1', GSTR3B: 'GSTR-3B' };
  const HEADS = ['igst', 'cgst', 'sgst', 'cess'];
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
          <td class="font-bold" style="white-space:nowrap">${FORMS[f.form] || h(f.form)}</td>
          <td>${h(f.client_name)}<div class="muted">${h(f.gstin)}</div></td>
          <td>${monthLabel(f.period)}</td>
          <td class="num">${rupees(f.summary.total_tax)}</td>
          <td>${h(f.prepared_by || '-')}</td>
          <td>${statusBadge(f)}</td>
          <td class="ws-mono">${h(f.arn || '-')}</td>
        </tr>`).join('') : '<tr><td colspan="7" class="ws-empty">No returns prepared yet. Use "Prepare GSTR-1" or "Prepare GSTR-3B" to start one.</td></tr>'}
      </tbody>`;
    table.querySelectorAll('[data-filing]').forEach((tr) =>
      tr.addEventListener('click', () => openFiling(Number(tr.dataset.filing)).catch((e) => W().toast(e.message, 'error'))));
  }

  // ------------------------------------------------------------ prepare

  async function attachSample(inputId, path, name) {
    const text = await (await fetch(path)).text();
    const dt = new DataTransfer();
    dt.items.add(new File([text], name, { type: 'text/csv' }));
    document.getElementById(inputId).files = dt.files;
  }

  const headInputs = (prefix, title) => `
    <fieldset class="ws-fieldset"><legend>${title}</legend><div class="ws-grid-4">
      ${HEADS.map((x) => `<div class="form-group"><label for="f3-${prefix}-${x}">${x.toUpperCase()}</label>
        <input type="number" id="f3-${prefix}-${x}" class="text-input" min="0" step="0.01" placeholder="0"></div>`).join('')}
    </div></fieldset>`;

  function openNew3b() {
    const { ws, h } = W();
    if (!ws.clients.length) { W().toast('Add a client first, from the Clients tab.', 'error'); return; }
    openDrawer('Prepare GSTR-3B', 'FILING', `
      <form id="f3-form" class="ws-form">
        <div class="form-group"><label for="f3-client">Client</label>
          <select id="f3-client" class="select-input" required>${ws.clients.map((c) => `<option value="${c.id}">${h(c.name)} (${h(c.gstin)})</option>`).join('')}</select></div>
        <div class="ws-grid-2">
          <div class="form-group"><label for="f3-period">Return period</label>
            <input type="month" id="f3-period" class="text-input" required value="${lastMonth()}"></div>
          <div class="form-group"><label for="f3-file-on">Filing and payment date</label>
            <input type="date" id="f3-file-on" class="text-input" required value="${new Date().toISOString().slice(0, 10)}"></div>
        </div>
        <div class="form-group"><label for="f3-turnover">Turnover last year (for the late fee cap)</label>
          <select id="f3-turnover" class="select-input">
            <option value="upto_1_5cr">Up to Rs 1.5 crore</option>
            <option value="1_5cr_to_5cr">Rs 1.5 crore to 5 crore</option>
            <option value="above_5cr">Above Rs 5 crore</option>
          </select></div>
        <div class="form-group"><label for="f3-sales">Sales register (CSV): Table 3.1 and 3.2</label>
          <input type="file" id="f3-sales" accept=".csv,text/csv" required></div>
        <fieldset class="ws-fieldset"><legend>Input tax credit: Table 4</legend>
          <p class="muted">Upload the purchase register and GSTR-2B to take only the credit GSTR-2B supports, or type the eligible ITC below.</p>
          <div class="ws-grid-2">
            <div class="form-group"><label for="f3-books">Purchase register (CSV)</label><input type="file" id="f3-books" accept=".csv,text/csv"></div>
            <div class="form-group"><label for="f3-2b">GSTR-2B (CSV)</label><input type="file" id="f3-2b" accept=".csv,text/csv"></div>
          </div>
        </fieldset>
        ${headInputs('itc', 'Or: eligible ITC typed in, 4(A)(5)')}
        ${headInputs('rcm', 'Tax on inward supplies under reverse charge, 3.1(d)')}
        ${headInputs('open', 'Opening balance in the electronic credit ledger')}
        <div class="ws-actions">
          <button type="submit" class="btn btn-primary" id="f3-submit">Prepare GSTR-3B</button>
          <button type="button" class="btn btn-outline" id="f3-sample">Use the sample registers</button>
        </div>
      </form>`);
    document.getElementById('f3-sample').addEventListener('click', async () => {
      try {
        await attachSample('f3-sales', '/ui/samples/sales_register.csv', 'sales_register_sample.csv');
        await attachSample('f3-books', '/ui/samples/purchase_register.csv', 'purchase_register_sample.csv');
        await attachSample('f3-2b', '/ui/samples/gstr2b.csv', 'gstr2b_sample.csv');
        document.getElementById('f3-period').value = '2026-11';
        W().toast('Sample sales, purchase and GSTR-2B files attached (November 2026).');
      } catch (err) { W().toast(err.message, 'error'); }
    });
    document.getElementById('f3-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const v = (id) => document.getElementById(id).value;
      const fd = new FormData();
      fd.append('client_id', v('f3-client'));
      fd.append('period', v('f3-period'));
      fd.append('file_on', v('f3-file-on'));
      fd.append('turnover_band', v('f3-turnover'));
      fd.append('sales_register', document.getElementById('f3-sales').files[0]);
      const books = document.getElementById('f3-books').files[0];
      const twob = document.getElementById('f3-2b').files[0];
      if (books) fd.append('purchase_register', books);
      if (twob) fd.append('gstr2b', twob);
      for (const [prefix, field] of [['itc', 'itc'], ['rcm', 'rcm'], ['open', 'opening']]) {
        for (const x of HEADS) { const n = v(`f3-${prefix}-${x}`); if (n) fd.append(`${field}_${x}`, n); }
      }
      const btn = document.getElementById('f3-submit');
      btn.disabled = true;
      try {
        const f = await W().api('/filings/gstr3b', { method: 'POST', body: fd });
        W().toast('GSTR-3B prepared. A manager can now review and approve it.');
        await render();
        openFiling(f.id);
      } catch (err) { W().toast(err.message, 'error'); } finally { btn.disabled = false; }
    });
  }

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

  function headRow(label, t, cls = '') {
    t = t || {};
    const total = HEADS.reduce((a, x) => a + Number(t[x] || 0), 0);
    const n = (v) => Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return `<tr class="${cls}"><td>${label}</td>${HEADS.map((x) => `<td class="num">${n(t[x])}</td>`).join('')}<td class="num">${n(total)}</td></tr>`;
  }

  function totals3b(f) {
    const { h } = W();
    const s = f.summary;
    const head = `<thead><tr><th>Rs</th>${HEADS.map((x) => `<th class="num">${x.toUpperCase()}</th>`).join('')}<th class="num">Total</th></tr></thead>`;
    const used = s.setoff.used;
    const g1 = s.gstr1_check || {};
    return `
      <h4 class="panel-subtitle ws-mt">Tax liability: Table 3.1</h4>
      <div class="table-wrapper"><table class="data-table ws-tax" id="g3-liability">${head}<tbody>
        ${headRow('Outward supplies, 3.1(a) and (b)', s.outward_liability)}
        ${headRow('Reverse charge, 3.1(d): cash only', s.reverse_charge_liability)}
      </tbody></table></div>
      <h4 class="panel-subtitle ws-mt">Input tax credit: Table 4 (${h({ reconciled: 'from the purchase register and GSTR-2B', manual: 'typed in', none: 'none' }[s.itc_source] || s.itc_source)})</h4>
      <div class="table-wrapper"><table class="data-table ws-tax" id="g3-itc">${head}<tbody>
        ${headRow('4(A)(3) Reverse charge', s.itc['4(A)(3)'])}
        ${headRow('4(A)(5) All other ITC', s.itc['4(A)(5)'])}
        ${headRow('4(B)(1) Reversed: rules 38, 42, 43, s.17(5)', s.itc['4(B)(1)'])}
        ${headRow('4(B)(2) Reversed: others', s.itc['4(B)(2)'])}
        ${headRow('4(C) Net ITC', s.itc['4(C)'], 'font-bold')}
        ${headRow('Opening credit balance', s.opening_credit)}
        ${headRow('4(D)(1) Reclaimed, 4(D)(2) ineligible: shown, not used', Object.fromEntries(HEADS.map((x) => [x, Number(s.itc['4(D)(1)'][x]) + Number(s.itc['4(D)(2)'][x])])))}
      </tbody></table></div>
      <h4 class="panel-subtitle ws-mt">Set-off: Table 6.1</h4>
      <p class="muted">Rows are the credit used, columns the tax it paid. IGST credit is used first, CGST credit never pays SGST, and cess pays cess only.</p>
      <div class="table-wrapper"><table class="data-table ws-tax" id="g3-setoff">${head}<tbody>
        ${HEADS.map((c) => headRow(`${c.toUpperCase()} credit`, used[c])).join('')}
        ${headRow('Paid in cash (incl. reverse charge)', s.cash_tax, 'font-bold')}
        ${headRow(`Interest, ${s.days_late} day(s) late`, s.interest)}
        ${headRow('Late fee', s.late_fee)}
        ${headRow('Cash to pay (challan PMT-06)', s.payable, 'font-bold')}
        ${headRow('Credit left after set-off', s.setoff.closing_credit)}
      </tbody></table></div>
      <p class="muted">Due ${W().fmtDate(s.due_date)}; filing on ${W().fmtDate(s.filed_on)}.
        ${g1.gstr1_tax ? `GSTR-1 for the month shows tax of ${rupees(g1.gstr1_tax)}; this return ${rupees(g1.gstr3b_tax)}.` : ''}</p>
      <div class="ws-note" id="g3-payable"><strong>Total cash to pay: ${rupees(s.total_payable)}</strong></div>`;
  }

  function steps(f) {
    const { h, can } = W();
    if (f.status === 'filed') {
      return f.practice
        ? `<div class="ws-note">Practice run in the GSP sandbox: nothing was sent to GSTN. Reopen to prepare it for real filing.</div>
           ${can('assign_tasks') ? '<button type="button" class="btn btn-outline ws-mt" id="fd-reopen">Reopen</button>' : ''}`
        : `<div class="ws-note"><strong>Filed.</strong> ARN ${h(f.arn)} on ${W().fmtDate(f.filed_on)}${f.filed_by ? ` by ${h(f.filed_by)}` : ''}. The ${FORMS[f.form] || f.form} task for the period is marked done.</div>`;
    }
    if (f.status === 'prepared') {
      return can('assign_tasks')
        ? `<p>Check the figures and warnings above against the books, then approve. The person who prepared the return cannot approve it.</p>
           <div class="ws-actions"><button type="button" class="btn btn-primary" id="fd-approve">Approve return</button></div>`
        : '<p class="muted">Waiting for a manager to review and approve.</p>';
    }
    if (!can('assign_tasks')) return '<p class="muted">Approved. A manager files it.</p>';
    const portal3b = `
      <h4 class="panel-subtitle ws-mt">File on the GST portal</h4>
      <ol class="ws-steps">
        <li>On gst.gov.in: Returns Dashboard, period ${monthLabel(f.period)}, GSTR-3B, <em>Prepare online</em>.</li>
        <li>Enter Tables 3.1, 3.2 and 4 from the figures above and save. Compare with the portal's auto-filled values.</li>
        <li>Pay the cash amount by challan (PMT-06), then use <em>Payment of tax</em> to offset as in Table 6.1.</li>
        <li>File with DSC or EVC and record the ARN here.</li>
      </ol>`;
    const portal = (f.form === 'GSTR3B' ? portal3b : `
      <h4 class="panel-subtitle ws-mt">File on the GST portal</h4>
      <ol class="ws-steps">
        <li>Download the JSON (button above).</li>
        <li>On gst.gov.in: Returns Dashboard, period ${monthLabel(f.period)}, GSTR-1, <em>Prepare offline</em>, Upload, choose the file.</li>
        <li>When the portal shows it processed, check the summary and file with DSC or EVC.</li>
        <li>Record the ARN here.</li>
      </ol>`) + `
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
    openDrawer(`${FORMS[f.form] || f.form} ${monthLabel(f.period)}`, 'FILING', `
      <dl class="ws-dl">
        <dt>Client</dt><dd>${h(f.client_name)}</dd>
        <dt>GSTIN</dt><dd class="ws-mono">${h(f.gstin)}</dd>
        <dt>Status</dt><dd>${statusBadge(f)}</dd>
        <dt>Prepared by</dt><dd>${h(f.prepared_by || '-')}</dd>
        <dt>Approved by</dt><dd>${f.approved_by ? `${h(f.approved_by)} <span class="muted">${fmtDate(f.approved_at)}</span>` : '-'}</dd>
        ${f.arn ? `<dt>ARN</dt><dd class="ws-mono">${h(f.arn)}</dd>` : ''}
      </dl>
      ${f.form === 'GSTR3B' ? totals3b(f) : totals(f)}
      ${f.warnings.length ? `<div class="ws-warn"><strong>${f.status === 'prepared' ? 'Check before approving' : 'Warnings from the register checks'}:</strong>${f.warnings.map((w) => `<div>${h(w)}</div>`).join('')}</div>` : '<div class="ws-note">No warnings from the register checks.</div>'}
      <div class="ws-actions ws-mt">
        <a class="btn btn-secondary" id="fd-json" href="/filings/${f.id}/json" download>Download ${FORMS[f.form] || f.form} JSON</a>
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
    const btn3b = document.getElementById('btn-new-3b');
    if (btn3b) btn3b.addEventListener('click', openNew3b);
    document.getElementById('filing-filter-status').addEventListener('change', () =>
      render().catch((e) => W().toast(e.message, 'error')));
  }

  window.gstcFilings = { render };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();
})();
