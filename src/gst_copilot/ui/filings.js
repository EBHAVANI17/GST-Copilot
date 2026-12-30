/* Return filing (ADR 0039, 0040): prepare GSTR-1 from the sales register, or GSTR-3B with
   ITC, set-off, interest and late fee; approve (maker-checker), then file on the GST portal
   or through a GSP, and keep the ARN. */
(function () {
  'use strict';
  const W = () => window.gstcWs;
  const STATUS = { prepared: 'Awaiting approval', approved: 'Approved', uploaded: 'Uploaded to GSTN', filed: 'Filed' };
  const BADGE = { prepared: 'badge-amber', approved: 'badge-indigo', uploaded: 'badge-indigo', filed: 'badge-green' };
  const FORMS = { GSTR1: 'GSTR-1', GSTR3B: 'GSTR-3B', VAT201: 'VAT 201', TDS140: 'TDS Form 140', TDS144: 'TDS Form 144', TCS143: 'TCS Form 143' };
  const TDS = {
    TDS140: {
      title: 'Form 140: TDS, payments to residents (was 26Q)', path: '/filings/tds140', field: 'deductee_register',
      sample: 'tds_deductee_register.csv', fileOn: '2027-01-20',
      help: 'Columns: deductee_pan, deductee_name, nature (CONTRACT, PROF_FEES, TECH_FEES, RENT_BUILDING, RENT_PLANT, COMMISSION, INTEREST, PURCHASE_GOODS), payment_date, amount, tds_deducted, deduction_date, deposit_date, challan_no; optional paid_earlier_in_year. Salary TDS (Form 138) is not covered.',
    },
    TDS144: {
      title: 'Form 144: TDS, payments to non-residents (was 27Q)', path: '/filings/tds144', field: 'deductee_register',
      sample: 'tds144_nonresident_register.csv', fileOn: '2027-01-20',
      help: 'Columns as for Form 140 with nature NR_INTEREST, NR_ROYALTY, NR_FTS, NR_DIVIDEND, NR_LTCG, NR_STCG_EQUITY or NR_OTHER, plus country, dtaa_rate (treaty %), trc (Y if a tax residency certificate and Form 10F are on file) and foreign_tin.',
    },
    TCS143: {
      title: 'Form 143: TCS, tax collected by a seller (was 27EQ)', path: '/filings/tcs143', field: 'collectee_register',
      sample: 'tcs_collectee_register.csv', fileOn: '2027-01-14',
      help: 'Columns: collectee_pan, collectee_name, nature (SCRAP, TIMBER, TENDU, MINERALS, LIQUOR, LEASE_TOLL, MOTOR_VEHICLE, LUXURY_GOODS), receipt_date, amount, tcs_collected, collection_date, deposit_date, challan_no.',
    },
  };
  const isTds = (f) => Object.prototype.hasOwnProperty.call(TDS, f.form);
  const HEADS = ['igst', 'cgst', 'sgst', 'cess'];
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  let gsp = null;

  const monthLabel = (p) => { const [y, m] = p.split('-'); return `${MONTHS[Number(m) - 1]} ${y}`; };
  const periodLabel = (f) => (isTds(f) && f.summary && f.summary.quarter ? `${f.summary.quarter} FY${f.summary.financial_year}` : monthLabel(f.period));
  const rupees = (v) => 'Rs ' + Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const aed = (v) => 'AED ' + Number(v || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const money = (v, cur) => (cur === 'AED' ? aed(v) : rupees(v));
  const clientsIn = (country) => W().ws.clients.filter((c) => (c.country || 'IN') === country);
  const statusBadge = (f) => (f.practice
    ? '<span class="badge badge-gray">Practice run</span>'
    : `<span class="badge ${BADGE[f.status]}">${STATUS[f.status]}</span>`)
    + (f.open_notes ? ` <span class="badge badge-red" title="Open review points">${f.open_notes} review</span>` : '');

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
          <td>${periodLabel(f)}</td>
          <td class="num">${money(f.summary.total_tax, f.currency)}</td>
          <td>${h(f.prepared_by || '-')}</td>
          <td>${statusBadge(f)}</td>
          <td class="ws-mono">${h(f.arn || '-')}</td>
        </tr>`).join('') : '<tr><td colspan="7" class="ws-empty">No returns prepared yet. Use the Prepare buttons above to start one.</td></tr>'}
      </tbody>`;
    table.querySelectorAll('[data-filing]').forEach((tr) =>
      tr.addEventListener('click', () => openFiling(Number(tr.dataset.filing)).catch((e) => W().toast(e.message, 'error'))));
    renderTdsRates().catch((e) => W().toast(e.message, 'error'));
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
    const { h } = W();
    if (!clientsIn('IN').length) { W().toast('Add an Indian GST client first, from the Clients tab.', 'error'); return; }
    openDrawer('Prepare GSTR-3B', 'FILING', `
      <form id="f3-form" class="ws-form">
        <div class="form-group"><label for="f3-client">Client</label>
          <select id="f3-client" class="select-input" required>${clientsIn('IN').map((c) => `<option value="${c.id}">${h(c.name)} (${h(c.gstin)})</option>`).join('')}</select></div>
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

  // ------------------------------------------------------------ TDS Form 140

  function quarterOptions() {
    const out = [];
    const now = new Date();
    for (let y = 2026; y <= now.getFullYear() + 1; y += 1) {
      for (const m of [3, 6, 9, 12]) {
        const end = new Date(y, m, 0);
        if (y * 100 + m < 202606 || end > new Date(now.getFullYear(), now.getMonth() + 3, 0)) continue;
        const fy = m >= 4 ? y : y - 1;
        const q = ((m - 4 + 12) % 12) / 3 + 1;
        out.push({ value: `${y}-${String(m).padStart(2, '0')}`, label: `Q${q} FY${fy}-${String((fy + 1) % 100).padStart(2, '0')} (${MONTHS[m - 3]}-${MONTHS[m - 1]} ${y})`, end });
      }
    }
    const done = out.filter((o) => o.end < now);
    const pick = (done.length ? done[done.length - 1] : out[0] || {}).value;
    return out.reverse().map((o) => `<option value="${o.value}" ${o.value === pick ? 'selected' : ''}>${o.label}</option>`).join('');
  }

  function openNewTds(form) {
    const { h } = W();
    const cfg = TDS[form];
    const list = clientsIn('IN').filter((c) => c.tan);
    if (!list.length) { W().toast('Add the client\'s TAN first: Clients, open the client, TAN.', 'error'); return; }
    openDrawer('Prepare TDS / TCS statement', 'FILING', `
      <form id="ft-form" class="ws-form">
        <div class="form-group"><label for="ft-form-kind">Statement</label>
          <select id="ft-form-kind" class="select-input">${Object.entries(TDS).map(([k, v]) => `<option value="${k}" ${k === form ? 'selected' : ''}>${h(v.title)}</option>`).join('')}</select></div>
        <div class="form-group"><label for="ft-client">${form === 'TCS143' ? 'Collector' : 'Deductor'}</label>
          <select id="ft-client" class="select-input" required>${list.map((c) => `<option value="${c.id}">${h(c.name)} (TAN ${h(c.tan)})</option>`).join('')}</select></div>
        <div class="ws-grid-2">
          <div class="form-group"><label for="ft-period">Quarter</label>
            <select id="ft-period" class="select-input" required>${quarterOptions()}</select></div>
          <div class="form-group"><label for="ft-file-on">Filing date</label>
            <input type="date" id="ft-file-on" class="text-input" required value="${new Date().toISOString().slice(0, 10)}"></div>
        </div>
        <div class="form-group"><label for="ft-file">${form === 'TCS143' ? 'Collectee' : 'Deductee'} register (CSV)</label>
          <input type="file" id="ft-file" accept=".csv,text/csv" required>
          <div class="muted">${h(cfg.help)} Rates and thresholds: the firm's TDS rate table below the returns list.</div></div>
        <div class="ws-actions">
          <button type="submit" class="btn btn-primary" id="ft-submit">Check and prepare</button>
          <button type="button" class="btn btn-outline" id="ft-sample">Use the sample register</button>
        </div>
      </form>`);
    document.getElementById('ft-form-kind').addEventListener('change', (e) => openNewTds(e.target.value));
    document.getElementById('ft-sample').addEventListener('click', async () => {
      try {
        await attachSample('ft-file', `/ui/samples/${cfg.sample}`, cfg.sample);
        const sel = document.getElementById('ft-period');
        if (![...sel.options].some((o) => o.value === '2026-12')) sel.add(new Option('Q3 FY2026-27 (Oct-Dec 2026)', '2026-12'));
        sel.value = '2026-12';
        document.getElementById('ft-file-on').value = cfg.fileOn;
        W().toast('Sample register attached (Q3 FY2026-27).');
      } catch (err) { W().toast(err.message, 'error'); }
    });
    document.getElementById('ft-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const v = (id) => document.getElementById(id).value;
      const fd = new FormData();
      fd.append('client_id', v('ft-client'));
      fd.append('period', v('ft-period'));
      fd.append('file_on', v('ft-file-on'));
      fd.append(cfg.field, document.getElementById('ft-file').files[0]);
      const btn = document.getElementById('ft-submit');
      btn.disabled = true;
      try {
        const f = await W().api(cfg.path, { method: 'POST', body: fd });
        W().toast('Statement prepared. A manager can now review and approve it.');
        await render();
        openFiling(f.id);
      } catch (err) { W().toast(err.message, 'error'); } finally { btn.disabled = false; }
    });
  }

  function totalsTds(f) {
    const { h } = W();
    const s = f.summary;
    const tax = s.tax || 'TDS';
    const party = s.party || 'deductee';
    const nat = Object.values(s.by_nature);
    const ex = s.exceptions;
    return `
      <p class="muted">FY ${h(s.financial_year)} ${h(s.quarter)}: ${s.rows} rows for ${s.deductees} ${h(party)}s${s.below_threshold ? `, ${s.below_threshold} below the threshold` : ''}. Due ${W().fmtDate(s.due_date)}; filing on ${W().fmtDate(s.filed_on)}.</p>
      ${s.rates_overridden && s.rates_overridden.length ? `<div class="ws-note">The firm's own rates or thresholds were used for ${h(s.rates_overridden.join(', '))}.</div>` : ''}
      <h4 class="panel-subtitle ws-mt">By nature</h4>
      <div class="table-wrapper"><table class="data-table ws-tax" id="tds-nature"><thead><tr><th>Nature (old section)</th><th class="num">Rate</th><th class="num">Rows</th><th class="num">Amount (Rs)</th><th class="num">${tax} (Rs)</th><th class="num">Expected (Rs)</th></tr></thead><tbody>
        ${nat.map((n) => `<tr><td>${h(n.label)} <span class="muted">${h(n.old_section)}</span></td><td class="num">${h(n.rate || '')}%</td><td class="num">${n.rows}</td><td class="num">${rupees(n.amount).slice(3)}</td><td class="num">${rupees(n.tds).slice(3)}</td><td class="num">${rupees(n.expected).slice(3)}</td></tr>`).join('')}
      </tbody></table></div>
      <h4 class="panel-subtitle ws-mt">Exceptions (${ex.length})</h4>
      ${ex.length ? `<div class="table-wrapper"><table class="data-table ws-tax" id="tds-exceptions"><thead><tr><th>Line</th><th>${party === 'collectee' ? 'Collectee' : 'Deductee'}</th><th>Issue</th><th class="num">Amount</th><th class="num">Interest</th></tr></thead><tbody>
        ${ex.map((e) => `<tr><td>${e.line}</td><td>${h(e.deductee)}</td><td>${h(e.issue)}</td><td class="num">${rupees(e.amount).slice(3)}</td><td class="num">${rupees(e.interest).slice(3)}</td></tr>`).join('')}
      </tbody></table></div>` : '<div class="ws-note">No exceptions: thresholds, rates, PANs and deposit dates check out.</div>'}
      <table class="data-table ws-tax ws-mt" id="tds-payable"><tbody>
        <tr><td>${tax} short ${party === 'collectee' ? 'collected' : 'deducted'}</td><td class="num">${rupees(s.short_deduction)}</td></tr>
        <tr><td>Interest on it (${h(s.short_rate || '1')}% a month)</td><td class="num">${rupees(s.interest_short_deduction)}</td></tr>
        <tr><td>${tax} not deposited</td><td class="num">${rupees(s.not_deposited)}</td></tr>
        <tr><td>Interest on late deposit (${h(s.late_rate || '1.5')}% a month)</td><td class="num">${rupees(s.interest_late_deposit)}</td></tr>
        <tr><td>Late statement fee (Rs 200 a day)</td><td class="num">${rupees(s.late_fee)}</td></tr>
      </tbody></table>
      <div class="ws-note" id="tds-total"><strong>To pay before filing: ${rupees(s.total_payable)}</strong> (${tax} in the statement: ${rupees(s.total_tds)})</div>`;
  }

  // ------------------------------------------------------------ TDS rate table

  async function renderTdsRates() {
    const { api, h, can } = W();
    const box = document.getElementById('tds-rates');
    if (!box) return;
    const tables = await api('/tds-rates');
    const admin = can('manage_team');
    const kind = document.getElementById('tds-rates-form');
    const pick = kind.value || 'TDS140';
    kind.innerHTML = tables.map((t) => `<option value="${t.form}" ${t.form === pick ? 'selected' : ''}>${h(FORMS[t.form] || t.form)} (was ${h(t.replaces)})</option>`).join('');
    const t = tables.find((x) => x.form === pick) || tables[0];
    const money0 = (v) => (v == null ? '-' : rupees(v).replace('.00', ''));
    box.innerHTML = `<table class="data-table" id="tds-rates-table"><thead><tr><th>Nature (old section)</th><th class="num">Rate</th><th class="num">Companies, firms</th><th class="num">Per payment above</th><th class="num">Per year above</th>${admin ? '<th></th>' : ''}</tr></thead><tbody>
      ${t.natures.map((n) => {
        const mark = (k) => (n.overridden.includes(k) ? ` <span class="badge badge-amber" title="Built-in: ${h(n.built_in[k] ?? 'none')}">firm</span>` : '');
        return `<tr><td>${h(n.label)} <span class="muted">${h(n.old_section)}</span></td>
          <td class="num">${h(n.rate)}%${mark('rate')}</td>
          <td class="num">${n.rate_company != null ? `${h(n.rate_company)}%` : '-'}${mark('rate_company')}</td>
          <td class="num">${money0(n.single)}${mark('single')}</td>
          <td class="num">${money0(n.aggregate)}${n.above_only ? ' (on the excess)' : ''}${mark('aggregate')}</td>
          ${admin ? `<td><button type="button" class="text-link" data-tds-edit="${n.code}">Change</button>${n.overridden.length ? ` <button type="button" class="text-link" data-tds-reset="${n.code}">Reset</button>` : ''}</td>` : ''}</tr>`;
      }).join('')}
    </tbody></table>`;
    box.querySelectorAll('[data-tds-reset]').forEach((b) => b.addEventListener('click', async () => {
      try { await api(`/tds-rates/${t.form}/${b.dataset.tdsReset}`, { method: 'DELETE' }); W().toast('Back to the built-in rate.'); renderTdsRates(); } catch (err) { W().toast(err.message, 'error'); }
    }));
    box.querySelectorAll('[data-tds-edit]').forEach((b) => b.addEventListener('click', () => {
      const n = t.natures.find((x) => x.code === b.dataset.tdsEdit);
      openDrawer(`${n.label} (${FORMS[t.form]})`, 'TDS RATE', `
        <form id="tr-form" class="ws-form">
          <p class="muted">Built-in: ${h(n.built_in.rate)}%${n.built_in.rate_company ? `, companies and firms ${h(n.built_in.rate_company)}%` : ''}; per payment ${h(n.built_in.single || 'none')}; per year ${h(n.built_in.aggregate || 'none')}. Your change applies to statements prepared from now on and is kept in the activity log.</p>
          <div class="ws-grid-2">
            <div class="form-group"><label for="tr-rate">Rate %</label><input id="tr-rate" class="text-input" required inputmode="decimal" value="${h(n.rate)}"></div>
            <div class="form-group"><label for="tr-rate-company">Companies and firms %</label><input id="tr-rate-company" class="text-input" inputmode="decimal" value="${h(n.rate_company ?? '')}" ${n.built_in.rate_company == null ? 'disabled' : ''}></div>
            <div class="form-group"><label for="tr-single">Liable when one payment is above (Rs)</label><input id="tr-single" class="text-input" inputmode="decimal" value="${h(n.single ?? '')}" placeholder="No threshold"></div>
            <div class="form-group"><label for="tr-aggregate">Liable when the year's total is above (Rs)</label><input id="tr-aggregate" class="text-input" inputmode="decimal" value="${h(n.aggregate ?? '')}" placeholder="No threshold"></div>
          </div>
          <div class="ws-actions"><button type="submit" class="btn btn-primary" id="tr-save">Save for the firm</button></div>
        </form>`);
      document.getElementById('tr-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const v = (id) => document.getElementById(id).value.trim() || null;
        try {
          await api(`/tds-rates/${t.form}/${n.code}`, { method: 'PUT', json: {
            rate: v('tr-rate'), rate_company: n.built_in.rate_company == null ? null : v('tr-rate-company'),
            single: v('tr-single'), aggregate: v('tr-aggregate') } });
          W().toast('Rate saved for the firm.');
          closeDrawer();
          renderTdsRates();
        } catch (err) { W().toast(err.message, 'error'); }
      });
    }));
  }

  // ------------------------------------------------------------ UAE VAT 201

  function openNewVat() {
    const { h } = W();
    const list = clientsIn('AE');
    if (!list.length) { W().toast('Add a UAE VAT client first: Clients, Add client, country United Arab Emirates.', 'error'); return; }
    openDrawer('Prepare VAT 201 (UAE)', 'FILING', `
      <form id="fv-form" class="ws-form">
        <div class="form-group"><label for="fv-client">Client</label>
          <select id="fv-client" class="select-input" required>${list.map((c) => `<option value="${c.id}">${h(c.name)} (TRN ${h(c.gstin)})</option>`).join('')}</select></div>
        <div class="ws-grid-2">
          <div class="form-group"><label for="fv-period">Tax period (last month)</label>
            <input type="month" id="fv-period" class="text-input" required value="${lastMonth()}"></div>
          <div class="form-group"><label for="fv-file-on">Filing and payment date</label>
            <input type="date" id="fv-file-on" class="text-input" required value="${new Date().toISOString().slice(0, 10)}"></div>
        </div>
        <div class="form-group"><label for="fv-sales">Sales register (CSV): boxes 1 to 5</label>
          <input type="file" id="fv-sales" accept=".csv,text/csv" required>
          <div class="muted">Columns: doc_no, doc_date, customer_trn, customer_name, emirate (AD, DU, SH, AJ, UQ, RK, FU), supply_type (standard, zero_rated, exempt, out_of_scope), amount, vat.</div></div>
        <div class="form-group"><label for="fv-purchases">Purchase register (CSV): boxes 3, 6, 9 and 10</label>
          <input type="file" id="fv-purchases" accept=".csv,text/csv">
          <div class="muted">Columns: doc_no, doc_date, supplier_trn, supplier_name, purchase_type (standard, reverse_charge, import), amount, vat, recoverable (Y or N).</div></div>
        <label class="ws-check"><input type="checkbox" id="fv-repeat"> The client filed a VAT return late in the last 24 months</label>
        <div class="ws-actions">
          <button type="submit" class="btn btn-primary" id="fv-submit">Prepare VAT 201</button>
          <button type="button" class="btn btn-outline" id="fv-sample">Use the sample registers</button>
        </div>
      </form>`);
    document.getElementById('fv-sample').addEventListener('click', async () => {
      try {
        await attachSample('fv-sales', '/ui/samples/uae_sales_register.csv', 'uae_sales_register.csv');
        await attachSample('fv-purchases', '/ui/samples/uae_purchase_register.csv', 'uae_purchase_register.csv');
        document.getElementById('fv-period').value = '2026-12';
        W().toast('Sample UAE sales and purchase registers attached (December 2026).');
      } catch (err) { W().toast(err.message, 'error'); }
    });
    document.getElementById('fv-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const v = (id) => document.getElementById(id).value;
      const fd = new FormData();
      fd.append('client_id', v('fv-client'));
      fd.append('period', v('fv-period'));
      fd.append('file_on', v('fv-file-on'));
      fd.append('repeat_late', document.getElementById('fv-repeat').checked ? 'true' : 'false');
      fd.append('sales_register', document.getElementById('fv-sales').files[0]);
      const p = document.getElementById('fv-purchases').files[0];
      if (p) fd.append('purchase_register', p);
      const btn = document.getElementById('fv-submit');
      btn.disabled = true;
      try {
        const f = await W().api('/filings/vat201', { method: 'POST', body: fd });
        W().toast('VAT 201 prepared. A manager can now review and approve it.');
        await render();
        openFiling(f.id);
      } catch (err) { W().toast(err.message, 'error'); } finally { btn.disabled = false; }
    });
  }

  const VAT_ROWS = [
    ['1a', 'Standard rated supplies in Abu Dhabi'], ['1b', 'Standard rated supplies in Dubai'],
    ['1c', 'Standard rated supplies in Sharjah'], ['1d', 'Standard rated supplies in Ajman'],
    ['1e', 'Standard rated supplies in Umm Al Quwain'], ['1f', 'Standard rated supplies in Ras Al Khaimah'],
    ['1g', 'Standard rated supplies in Fujairah'], ['2', 'Tax refunds to tourists'],
    ['3', 'Supplies subject to the reverse charge'], ['4', 'Zero rated supplies'], ['5', 'Exempt supplies'],
    ['6', 'Goods imported into the UAE'], ['7', 'Adjustments to goods imported'], ['8', 'Totals'],
  ];
  const VAT_IN = [['9', 'Standard rated expenses'], ['10', 'Supplies subject to the reverse charge'], ['11', 'Totals']];

  function totalsVat(f) {
    const s = f.summary;
    const n = (v) => Number(v || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const row = ([k, label]) => {
      const b = s.boxes[k];
      return `<tr class="${k === '8' || k === '11' ? 'font-bold' : ''}"><td>${k}</td><td>${label}</td><td class="num">${n(b.amount)}</td><td class="num">${n(b.vat)}</td></tr>`;
    };
    const head = '<thead><tr><th>Box</th><th></th><th class="num">Amount (AED)</th><th class="num">VAT (AED)</th></tr></thead>';
    const pay = Number(s.box14_payable);
    return `
      <h4 class="panel-subtitle ws-mt">VAT on sales and all other outputs</h4>
      <div class="table-wrapper"><table class="data-table ws-tax" id="vat-out">${head}<tbody>${VAT_ROWS.map(row).join('')}</tbody></table></div>
      <h4 class="panel-subtitle ws-mt">VAT on expenses and all other inputs</h4>
      <div class="table-wrapper"><table class="data-table ws-tax" id="vat-in">${head}<tbody>${VAT_IN.map(row).join('')}</tbody></table></div>
      <h4 class="panel-subtitle ws-mt">Net VAT due</h4>
      <table class="data-table ws-tax" id="vat-net"><tbody>
        <tr><td>12</td><td>Total value of due tax for the period</td><td class="num">${aed(s.boxes['12'].vat)}</td></tr>
        <tr><td>13</td><td>Total value of recoverable tax for the period</td><td class="num">${aed(s.boxes['13'].vat)}</td></tr>
        <tr class="font-bold"><td>14</td><td>${pay < 0 ? 'Excess recoverable tax (carried forward or refund)' : 'Payable tax for the period'}</td><td class="num">${aed(Math.abs(pay))}</td></tr>
        ${s.days_late ? `<tr><td></td><td>Late return penalty (estimate)</td><td class="num">${aed(s.late_return_penalty)}</td></tr>
        <tr><td></td><td>Late payment penalty, ${s.days_late} day(s) late (estimate)</td><td class="num">${aed(s.late_payment_penalty)}</td></tr>` : ''}
      </tbody></table>
      <p class="muted">Due ${W().fmtDate(s.due_date)}; filing on ${W().fmtDate(s.filed_on)}. ${s.sales_rows} sales and ${s.purchase_rows} purchase rows.</p>
      <div class="ws-note" id="vat-payable"><strong>Total to pay the FTA: ${aed(s.total_payable)}</strong></div>`;
  }

  function openNew() {
    const { h } = W();
    if (!clientsIn('IN').length) { W().toast('Add an Indian GST client first, from the Clients tab.', 'error'); return; }
    openDrawer('Prepare GSTR-1', 'FILING', `
      <form id="filing-new-form" class="ws-form">
        <div class="form-group"><label for="fn-client">Client</label>
          <select id="fn-client" class="select-input" required>${clientsIn('IN').map((c) => `<option value="${c.id}">${h(c.name)} (${h(c.gstin)})</option>`).join('')}</select></div>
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
        : `<div class="ws-note"><strong>Filed.</strong> ${f.form === 'VAT201' ? 'Reference' : isTds(f) ? 'Token' : 'ARN'} ${h(f.arn)} on ${W().fmtDate(f.filed_on)}${f.filed_by ? ` by ${h(f.filed_by)}` : ''}. The ${FORMS[f.form] || f.form} task for the period is marked done.</div>`;
    }
    if (f.status === 'prepared') {
      if (can('assign_tasks') && f.open_notes) {
        return `<p class="muted">Clear the ${f.open_notes} open review point(s) above before approving.</p>`;
      }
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
    const portalVat = `
      <h4 class="panel-subtitle ws-mt">Submit on EmaraTax</h4>
      <ol class="ws-steps">
        <li>Sign in to EmaraTax (tax.gov.ae), open the client's VAT 201 for ${monthLabel(f.period)}.</li>
        <li>Enter boxes 1 to 11 from the figures above; the portal works out 12 to 14. Compare them.</li>
        <li>Submit, pay the amount due by the due date (GIBAN or e-Dirham), and record the submission reference here.</li>
      </ol>`;
    const portalTds = `
      <h4 class="panel-subtitle ws-mt">File the statement</h4>
      <ol class="ws-steps">
        <li>Pay any short deduction, interest and fee shown above by challan first.</li>
        <li>Prepare Form 140 in the return preparation utility from the deductee rows (Download JSON above lists them with challans), validate it with the file validation utility.</li>
        <li>Upload it on the e-filing portal or at a TIN facilitation centre, and record the token number here.</li>
        <li>Issue TDS certificates to deductees once the statement is processed.</li>
      </ol>`;
    const portal = (f.form === 'GSTR3B' ? portal3b : f.form === 'VAT201' ? portalVat : isTds(f) ? portalTds : `
      <h4 class="panel-subtitle ws-mt">File on the GST portal</h4>
      <ol class="ws-steps">
        <li>Download the JSON (button above).</li>
        <li>On gst.gov.in: Returns Dashboard, period ${monthLabel(f.period)}, GSTR-1, <em>Prepare offline</em>, Upload, choose the file.</li>
        <li>When the portal shows it processed, check the summary and file with DSC or EVC.</li>
        <li>Record the ARN here.</li>
      </ol>`) + `
      <form id="fd-record" class="ws-form">
        <div class="ws-grid-2">
          <div class="form-group"><label for="fd-arn">${f.form === 'VAT201' ? 'Submission reference' : isTds(f) ? 'Token number' : 'ARN'}</label><input id="fd-arn" class="text-input ws-mono" maxlength="40" required placeholder="AA291226012345X"></div>
          <div class="form-group"><label for="fd-filed-on">Filed on</label><input type="date" id="fd-filed-on" class="text-input" required value="${new Date().toISOString().slice(0, 10)}"></div>
        </div>
        <button type="submit" class="btn btn-secondary">Record as filed</button>
      </form>`;
    let viaGsp = '';
    if (gsp && gsp.available && (f.form === 'GSTR1' || f.form === 'GSTR3B')) {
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
    openDrawer(`${FORMS[f.form] || f.form} ${periodLabel(f)}`, 'FILING', `
      <dl class="ws-dl">
        <dt>Client</dt><dd>${h(f.client_name)}</dd>
        <dt>${isTds(f) ? 'TAN' : f.currency === 'AED' ? 'TRN' : 'GSTIN'}</dt><dd class="ws-mono">${h(f.gstin)}</dd>
        <dt>Status</dt><dd>${statusBadge(f)}</dd>
        <dt>Prepared by</dt><dd>${h(f.prepared_by || '-')}</dd>
        <dt>Approved by</dt><dd>${f.approved_by ? `${h(f.approved_by)} <span class="muted">${fmtDate(f.approved_at)}</span>` : '-'}</dd>
        ${f.arn ? `<dt>ARN</dt><dd class="ws-mono">${h(f.arn)}</dd>` : ''}
      </dl>
      ${f.form === 'GSTR3B' ? totals3b(f) : f.form === 'VAT201' ? totalsVat(f) : isTds(f) ? totalsTds(f) : totals(f)}
      ${f.warnings.length ? `<div class="ws-warn"><strong>${f.status === 'prepared' ? 'Check before approving' : 'Warnings from the register checks'}:</strong>${f.warnings.map((w) => `<div>${h(w)}</div>`).join('')}</div>` : '<div class="ws-note">No warnings from the register checks.</div>'}
      <div class="ws-actions ws-mt">
        <a class="btn btn-secondary" id="fd-json" href="/filings/${f.id}/json" download>Download ${FORMS[f.form] || f.form} JSON</a>
        <a class="btn btn-secondary" id="fd-workpaper" href="/filings/${f.id}/workpaper" target="_blank" rel="noopener">Working paper</a>
        ${can('assign_tasks') && !(f.status === 'filed' && !f.practice) ? '<button type="button" class="btn btn-outline ws-danger" id="fd-delete">Delete</button>' : ''}
      </div>
      <h4 class="panel-subtitle ws-mt">Review points</h4>
      <div id="fd-notes"><p class="muted">Loading...</p></div>
      ${f.status === 'prepared' ? `
        <form id="fd-note-form" class="ws-form">
          <div class="form-group"><label for="fd-note-text">Raise a review point</label>
            <textarea id="fd-note-text" class="ask-textarea" rows="2" maxlength="2000" required minlength="3" placeholder="e.g. Tie the B2B total to the sales ledger"></textarea></div>
          <button type="submit" class="btn btn-outline">Add review point</button>
        </form>` : ''}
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
    api(`/filings/${id}/notes`).then((notes) => {
      const box = document.getElementById('fd-notes');
      if (!box) return;
      box.innerHTML = notes.length ? `<ol class="ws-notes">${notes.map((n) => `
        <li class="${n.status === 'open' ? 'ws-note-open' : 'ws-note-cleared'}">
          <div>${h(n.text)}</div>
          <div class="muted">${h(n.author || '-')}, ${fmtDate(n.created_at)} - ${n.status === 'open' ? '<strong>open</strong>' : `cleared by ${h(n.cleared_by || '-')}, ${fmtDate(n.cleared_at)}`}</div>
          ${n.response ? `<div class="ws-note-reply">${h(n.response)}</div>` : ''}
          ${n.status === 'open' ? `<div class="ws-actions"><input class="text-input" id="fd-reply-${n.id}" maxlength="2000" placeholder="Response (optional)"><button type="button" class="btn btn-outline" data-clear="${n.id}">Clear</button></div>` : ''}
        </li>`).join('')}</ol>` : '<p class="muted">No review points raised.</p>';
      box.querySelectorAll('[data-clear]').forEach((b) => b.addEventListener('click', () => {
        const nid = b.dataset.clear;
        act(`/notes/${nid}/clear`, { response: document.getElementById(`fd-reply-${nid}`).value.trim() }, 'Review point cleared.');
      }));
    }).catch((e) => W().toast(e.message, 'error'));
    on('fd-note-form', 'submit', (e) => {
      e.preventDefault();
      act('/notes', { text: val('fd-note-text') }, 'Review point raised. Approval waits until it is cleared.');
    });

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
    const btnTds = document.getElementById('btn-new-tds');
    if (btnTds) btnTds.addEventListener('click', () => openNewTds('TDS140'));
    const tdsKind = document.getElementById('tds-rates-form');
    if (tdsKind) tdsKind.addEventListener('change', () => renderTdsRates().catch((e) => W().toast(e.message, 'error')));
    const btnVat = document.getElementById('btn-new-vat');
    if (btnVat) btnVat.addEventListener('click', openNewVat);
    const btn3b = document.getElementById('btn-new-3b');
    if (btn3b) btn3b.addEventListener('click', openNew3b);
    document.getElementById('filing-filter-status').addEventListener('change', () =>
      render().catch((e) => W().toast(e.message, 'error')));
  }

  window.gstcFilings = { render, open: openFiling };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();
})();
