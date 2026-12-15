/* Draft Returns tab (M9, ADR 0033): upload a sales register, show GSTR-1 tables and
   GSTR-3B 3.1/3.2, and let each table be saved as CSV. Nothing is stored server-side. */
(function () {
  'use strict';
  const form = document.getElementById('returns-form');
  if (!form) return;
  const input = document.getElementById('input-sales');
  const zone = document.getElementById('dz-sales');
  const out = document.getElementById('returns-output');
  const err = document.getElementById('returns-error');
  const label = document.getElementById('file-label-sales');

  const h = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  zone.addEventListener('click', () => input.click());
  zone.addEventListener('dragover', (e) => { e.preventDefault(); zone.classList.add('dragover'); });
  zone.addEventListener('dragleave', () => zone.classList.remove('dragover'));
  zone.addEventListener('drop', (e) => {
    e.preventDefault();
    zone.classList.remove('dragover');
    if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; showName(); }
  });
  input.addEventListener('change', showName);
  function showName() { label.textContent = input.files[0] ? input.files[0].name : 'Drop CSV or click to browse'; }

  // Flatten a document row (with per-rate amounts) into one row per rate.
  function flat(rows) {
    const res = [];
    rows.forEach((r) => {
      if (!Array.isArray(r.rates)) { res.push(r); return; }
      r.rates.forEach((rate) => {
        const row = Object.assign({}, r, rate);
        delete row.rates;
        row.row_ids = (r.row_ids || []).join(' ');
        res.push(row);
      });
    });
    return res;
  }

  function csv(rows) {
    if (!rows.length) return '';
    const cols = Object.keys(rows[0]);
    const cell = (v) => { const s = String(v == null ? '' : v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
    return [cols.join(','), ...rows.map((r) => cols.map((c) => cell(r[c])).join(','))].join('\n') + '\n';
  }

  const SECTIONS = [
    ['b2b', '4A B2B invoices'], ['b2cl', '5 B2C large invoices'], ['b2cs', '7 B2C small (by state and rate)'],
    ['exports', '6A Exports'], ['cdnr', '9B Credit/debit notes (registered)'], ['cdnur', '9B Credit/debit notes (unregistered)'],
    ['nil_exempt_non_gst', '8 Nil rated, exempted and non-GST'], ['hsn_b2b', '12 HSN summary - B2B'],
    ['hsn_b2c', '12 HSN summary - B2C'], ['documents', '13 Documents issued'],
  ];
  const T31 = [
    ['a_outward_taxable', '(a) Outward taxable supplies (other than zero rated, nil rated and exempted)'],
    ['b_zero_rated', '(b) Outward taxable supplies (zero rated)'],
    ['c_nil_exempt', '(c) Other outward supplies (nil rated, exempted)'],
    ['d_inward_reverse_charge', '(d) Inward supplies (liable to reverse charge)'],
    ['e_non_gst', '(e) Non-GST outward supplies'],
  ];
  let tables = {};

  function table(id, title, rows) {
    tables[id] = rows;
    if (!rows.length) return `<details class="returns-section"><summary>${h(title)} <span class="muted">(none)</span></summary></details>`;
    const cols = Object.keys(rows[0]);
    return `<details class="returns-section" ${rows.length ? 'open' : ''}>
      <summary>${h(title)} <span class="muted">(${rows.length})</span>
        <button type="button" class="btn btn-outline btn-sm returns-csv" data-id="${h(id)}">CSV</button></summary>
      <div class="table-wrapper"><table class="data-table"><thead><tr>${cols.map((c) => `<th>${h(c)}</th>`).join('')}</tr></thead>
      <tbody>${rows.map((r) => `<tr>${cols.map((c) => `<td>${h(r[c])}</td>`).join('')}</tr>`).join('')}</tbody></table></div></details>`;
  }

  function render(d) {
    tables = {};
    const amt = ['taxable_value', 'igst', 'cgst', 'sgst', 'cess'];
    const t31 = T31.map(([k, name]) => {
      const row = d.gstr3b.table_3_1[k];
      return `<tr><td>${h(name)}</td>${amt.map((a) => `<td class="num">${h(row[a])}</td>`).join('')}</tr>`;
    }).join('');
    const warn = d.warnings.length
      ? `<div class="alert alert-warning"><strong>${d.warnings.length} thing(s) to check</strong><ul>${d.warnings.map((w) => `<li>${h(w)}</li>`).join('')}</ul></div>` : '';
    const assume = `<div class="alert"><strong>Assumptions (not verified against the official text)</strong><ul>${d.assumptions.map((a) => `<li>${h(a.note)}</li>`).join('')}</ul></div>`;
    tables.table_3_1 = T31.map(([k, name]) => Object.assign({ row: name }, d.gstr3b.table_3_1[k]));
    out.innerHTML = `
      <p class="card-desc">State ${h(d.supplier_state)}; B2CL limit Rs ${h(d.b2cl_limit)}; ${d.counts.documents} documents from ${d.counts.rows} rows (${d.counts.cancelled_rows} cancelled).</p>
      ${warn}
      <h3 class="card-title">GSTR-3B Table 3.1 <button type="button" class="btn btn-outline btn-sm returns-csv" data-id="table_3_1">CSV</button></h3>
      <div class="table-wrapper"><table class="data-table"><thead><tr><th>Nature of supplies</th><th>Taxable value</th><th>IGST</th><th>CGST</th><th>SGST/UTGST</th><th>Cess</th></tr></thead><tbody>${t31}</tbody></table></div>
      ${table('table_3_2', 'GSTR-3B Table 3.2 Inter-state supplies to unregistered persons', d.gstr3b.table_3_2)}
      <h3 class="card-title">GSTR-1</h3>
      ${SECTIONS.map(([k, name]) => table(k, name, flat(d.gstr1[k]))).join('')}
      ${assume}
      <p class="muted">${h(d.disclaimer)}</p>`;
    out.classList.remove('hidden');
  }

  out.addEventListener('click', (e) => {
    const btn = e.target.closest('.returns-csv');
    if (!btn) return;
    e.preventDefault();
    const blob = new Blob([csv(tables[btn.dataset.id] || [])], { type: 'text/csv' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${btn.dataset.id}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    err.classList.add('hidden');
    if (!input.files[0]) { err.textContent = 'Choose a sales register CSV first.'; err.classList.remove('hidden'); return; }
    const q = new URLSearchParams();
    const st = document.getElementById('returns-state').value.trim();
    const lim = document.getElementById('returns-b2cl').value.trim();
    if (st) q.set('supplier_state', st.padStart(2, '0'));
    if (lim) q.set('b2cl_limit', lim);
    const fd = new FormData();
    fd.append('sales_register', input.files[0]);
    const btn = document.getElementById('returns-submit');
    btn.disabled = true;
    try {
      const res = await fetch(`/returns/outward${q.toString() ? `?${q}` : ''}`, { method: 'POST', body: fd });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        const msg = Array.isArray(body.detail) ? body.detail.map((x) => x.msg).join('; ') : body.detail;
        throw new Error(msg || `Request failed (${res.status})`);
      }
      render(body);
    } catch (ex) {
      err.textContent = ex.message;
      err.classList.remove('hidden');
      out.classList.add('hidden');
    } finally {
      btn.disabled = false;
    }
  });
})();
