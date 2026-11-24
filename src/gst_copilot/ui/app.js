
// ==========================================
// In-App Document Preview Modal Controls
// ==========================================
function openDocPreviewModal(title, htmlContent) {
  const modal = document.getElementById('doc-preview-modal');
  const modalTitle = document.getElementById('doc-modal-title');
  const iframe = document.getElementById('doc-preview-iframe');
  if (!modal || !iframe) return;

  if (modalTitle) modalTitle.textContent = title || 'Document Preview';

  // Populate iframe
  iframe.srcdoc = htmlContent;

  modal.classList.remove('hidden');
  modal.setAttribute('aria-hidden', 'false');
  document.body.style.overflow = 'hidden';

  // Wire modal print button
  const printBtn = document.getElementById('btn-modal-print');
  if (printBtn) {
    printBtn.onclick = () => {
      try {
        iframe.contentWindow.focus();
        iframe.contentWindow.print();
      } catch (e) {
        window.print();
      }
    };
  }

  // Wire modal open in new tab
  const newTabBtn = document.getElementById('btn-modal-new-tab');
  if (newTabBtn) {
    newTabBtn.onclick = () => {
      const blob = new Blob([htmlContent], { type: 'text/html;charset=utf-8' });
      const url = window.URL.createObjectURL(blob);
      window.open(url, '_blank');
    };
  }
}

function closeDocPreviewModal() {
  const modal = document.getElementById('doc-preview-modal');
  const iframe = document.getElementById('doc-preview-iframe');
  if (!modal) return;
  modal.classList.add('hidden');
  modal.setAttribute('aria-hidden', 'true');
  document.body.style.overflow = '';
  if (iframe) iframe.srcdoc = 'about:blank';
}

// Global modal close handlers
const docModalClose = document.getElementById('doc-modal-close');
const docModalBackdrop = document.getElementById('doc-modal-backdrop');

if (docModalClose) docModalClose.addEventListener('click', closeDocPreviewModal);
if (docModalBackdrop) docModalBackdrop.addEventListener('click', closeDocPreviewModal);

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    closeDocPreviewModal();
  }
});


// ==========================================
// Professional Statutory Vendor Letterhead Generator
// ==========================================
function formatNoticeAsProfessionalLetterhead(notice) {
  const savedSignature = localStorage.getItem('gst_signatory_signature') || '';
  const savedSeal = localStorage.getItem('gst_company_seal') || '';
  const savedSignatoryName = localStorage.getItem('gst_signatory_name') || '';
  const savedSignatoryTitle = localStorage.getItem('gst_signatory_title') || '';
  const savedCompanyName = localStorage.getItem('gst_company_name') || '';

  // If backend provided HTML and no custom signature/seal is set, we can use it directly
  if (notice.notice_html && notice.notice_html.includes('<!DOCTYPE html') && !savedSignature && !savedSeal && !savedSignatoryName) {
    return notice.notice_html;
  }

  const items = notice.items || [];
  let tableRows = '';
  if (items.length > 0) {
    tableRows = items
      .map(
        (itm) => `
      <tr>
        <td class="font-mono" style="font-weight: 600;">${escapeHtml(itm.invoice_no)}</td>
        <td>${escapeHtml(itm.invoice_date)}</td>
        <td class="num-col font-mono">&#8377; ${formatRupees(itm.taxable_value)}</td>
        <td class="num-col font-mono" style="color: #dc2626; font-weight: 700;">&#8377; ${formatRupees(itm.tax_at_risk)}</td>
        <td><span class="badge ${itm.discrepancy_type === 'missing_in_2b' ? 'badge-amber' : 'badge-red'}">${escapeHtml(itm.discrepancy_type)}</span></td>
      </tr>
    `
      )
      .join('');
  } else if (notice.notice_text) {
    // Parse table lines from notice_text if items list is empty
    const lines = notice.notice_text.split('\n');
    let insideSched = false;
    for (const line of lines) {
      if (line.includes('Invoice No') && line.includes('Tax Risk')) {
        insideSched = true;
        continue;
      }
      if (insideSched && line.startsWith('---')) continue;
      if (insideSched && (line.startsWith('TOTAL:') || line.includes('ACTION REQUIRED'))) {
        insideSched = false;
        continue;
      }
      if (insideSched && line.trim()) {
        const parts = line.trim().split(/\s{2,}/);
        if (parts.length >= 4) {
          tableRows += `
            <tr>
              <td class="font-mono" style="font-weight: 600;">${escapeHtml(parts[0])}</td>
              <td>${escapeHtml(parts[1])}</td>
              <td class="num-col font-mono">&#8377; ${escapeHtml(parts[2])}</td>
              <td class="num-col font-mono" style="color: #dc2626; font-weight: 700;">&#8377; ${escapeHtml(parts[3])}</td>
              <td><span class="badge badge-amber">${escapeHtml(parts[4] || 'missing_in_2b')}</span></td>
            </tr>
          `;
        }
      }
    }
  }

  const urgency = notice.urgency_level || 'STANDARD_INTIMATION';
  const badgeClass = urgency.includes('CRITICAL') || urgency.includes('EXPIRED') ? 'badge-red' : 'badge-amber';

  return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Statutory Demand Notice - ${escapeHtml(notice.notice_reference || 'DEMAND')}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600;700&display=swap" rel="stylesheet">
  <style>
    @page { size: A4 portrait; margin: 12mm 15mm; }
    *, *::before, *::after { box-sizing: border-box; }
    body {
      font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
      color: #0f172a; line-height: 1.55; background: #f8fafc; margin: 0; padding: 24px 12px;
    }
    .action-bar {
      max-width: 860px; margin: 0 auto 16px auto; display: flex; justify-content: space-between;
      align-items: center; background: #ffffff; padding: 12px 20px; border-radius: 8px;
      border: 1px solid #cbd5e1; box-shadow: 0 1px 3px rgba(0,0,0,0.05);
    }
    .action-bar button {
      background: #059669; color: #ffffff; border: 1px solid #047857; padding: 8px 18px;
      border-radius: 6px; font-family: inherit; font-size: 13px; font-weight: 600; cursor: pointer;
      display: inline-flex; align-items: center; gap: 6px; transition: background 0.15s ease;
    }
    .action-bar button:hover { background: #047857; }
    .letter-container {
      max-width: 860px; margin: 0 auto; background: #ffffff; padding: 48px 56px;
      border: 1px solid #cbd5e1; border-radius: 8px; box-shadow: 0 4px 16px rgba(15,23,42,0.06);
    }
    .letterhead {
      border-bottom: 3px double #0f172a; padding-bottom: 16px; margin-bottom: 24px;
    }
    .dispatch-tag {
      float: right; font-size: 11px; font-weight: 700; color: #059669; background: #ecfdf5;
      border: 1px solid #a7f3d0; padding: 4px 10px; border-radius: 4px; text-transform: uppercase;
      letter-spacing: 0.04em;
    }
    .company-name {
      font-size: 22px; font-weight: 800; color: #0f172a; text-transform: uppercase;
      letter-spacing: 0.5px; margin: 0;
    }
    .company-meta { font-size: 12px; color: #475569; margin-top: 4px; font-weight: 500; }
    .meta-grid {
      display: grid; grid-template-columns: 1fr 1fr; gap: 16px; background: #f8fafc;
      border: 1px solid #e2e8f0; padding: 16px 20px; border-radius: 8px; margin: 20px 0;
      font-size: 13px;
    }
    .subject-box {
      background: #f8fafc; border-left: 4px solid #059669; padding: 12px 16px;
      margin: 20px 0; font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase;
      line-height: 1.5;
    }
    .badge {
      display: inline-block; padding: 3px 8px; border-radius: 4px; color: #ffffff;
      font-size: 11px; font-weight: 700;
    }
    .badge-amber { background: #d97706; }
    .badge-red { background: #dc2626; }
    .legal-box {
      background: #fef2f2; border: 1px solid #fecaca; border-left: 4px solid #dc2626;
      padding: 14px 18px; margin: 20px 0; font-size: 13px; color: #991b1b; border-radius: 4px;
    }
    .legal-box strong { color: #7f1d1d; }
    .legal-body { font-size: 13.5px; text-align: justify; line-height: 1.65; margin: 18px 0; color: #334155; }
    .legal-body p { margin-bottom: 12px; }
    .legal-body ol { margin: 8px 0 14px 22px; padding: 0; }
    .legal-body li { margin-bottom: 8px; }
    table.sched-table { width: 100%; border-collapse: collapse; font-size: 12.5px; margin: 22px 0; }
    table.sched-table th, table.sched-table td { border: 1px solid #cbd5e1; padding: 10px 12px; }
    table.sched-table th {
      background: #f1f5f9; color: #0f172a; font-weight: 700; text-transform: uppercase;
      font-size: 11px; letter-spacing: 0.03em;
    }
    table.sched-table th.num-col, table.sched-table td.num-col { text-align: right; }
    table.sched-table td.font-mono { font-family: 'JetBrains Mono', monospace; font-variant-numeric: tabular-nums; }
    table.sched-table tr.total-row td {
      font-weight: 700; background: #f8fafc; border-top: 2px solid #0f172a;
      border-bottom: 3px double #0f172a; color: #0f172a;
    }
    .signoff-section {
      margin-top: 40px; display: flex; justify-content: space-between; align-items: flex-end;
      padding-top: 16px;
    }
    .signoff-block { font-size: 13px; color: #334155; line-height: 1.6; }
    .seal-box {
      border: 2px dashed #94a3b8; padding: 12px 18px; border-radius: 6px; text-align: center;
      font-size: 10px; color: #64748b; text-transform: uppercase; letter-spacing: 0.5px;
      width: 200px; line-height: 1.4;
    }
    @media print {
      body { background: #ffffff; padding: 0; }
      .action-bar { display: none !important; }
      .letter-container {
        border: none !important; box-shadow: none !important; padding: 0 !important;
        max-width: 100% !important;
      }
    }
  </style>
</head>
<body>
  <div class="action-bar">
    <div><strong>GST Copilot 2.0 &bull; Statutory Letterhead Preview</strong></div>
    <div>
      <button type="button" onclick="window.print()">Print / Save as PDF</button>
    </div>
  </div>

  <div class="letter-container">
    <div class="letterhead">
      <div class="dispatch-tag">Transmitted via Registered Email &amp; Speed Post</div>
      <h1 class="company-name">${escapeHtml(notice.recipient_name || 'Corporate Enterprise Limited')}</h1>
      <div class="company-meta">
        Corporate Taxation, Indirect Taxes &amp; Accounts Payable Division &bull;
        <strong>GSTIN:</strong> ${escapeHtml(notice.recipient_gstin || '29TESTG1234F1Z5')}
      </div>
    </div>

    <div class="meta-grid">
      <div>
        <strong>TO (SUPPLIER / VENDOR):</strong><br>
        <span style="font-size: 14px; font-weight: 700; color: #0f172a;">${escapeHtml(notice.supplier_name || 'Valued Vendor')}</span><br>
        <strong>GSTIN:</strong> <span class="font-mono">${escapeHtml(notice.supplier_gstin || '-')}</span>
      </div>
      <div>
        <strong>NOTICE REF:</strong> <span class="font-mono">${escapeHtml(notice.notice_reference || '-')}</span><br>
        <strong>DATE OF ISSUE:</strong> ${escapeHtml(notice.notice_date || '-')}<br>
        <strong>FINANCIAL YEAR:</strong> ${escapeHtml(notice.financial_year || '2026-27')}<br>
        <strong>STATUS:</strong>
        <span class="badge ${badgeClass}">${escapeHtml(urgency.replace(/_/g, ' '))} &mdash; ${escapeHtml(String(notice.minimum_days_remaining || 0))} Days to Cutoff</span>
      </div>
    </div>

    <div class="subject-box">
      SUBJECT: STATUTORY DEMAND NOTICE UNDER SECTION 16(2)(aa) &amp; SECTION 16(4) OF THE CGST ACT,
      2017 READ WITH SECTION 155 AND SECTION 50 &mdash; NON-REFLECTION OF TAX INVOICES IN GSTR-2B
    </div>

    <div class="legal-body">
      <p>Dear Sir / Madam,</p>
      <p>
        On cross-reconciling our Books of Accounts for Financial Year ${escapeHtml(notice.financial_year || '2026-27')} against Form GSTR-2B
        generated by the GST Common Portal, it has been observed that the tax invoices detailed in
        the Schedule below have either <strong>NOT been uploaded by you in Form GSTR-1</strong>,
        or have been furnished with statutory tax-head or invoice value discrepancies.
      </p>

      <div class="legal-box">
        <strong>STATUTORY CONSEQUENCES &amp; LEGAL NOTICE:</strong>
        <ol>
          <li>
            <strong>Section 16(2)(aa) CGST Act:</strong> Input Tax Credit (ITC) can only be availed
            if the supplier furnishes invoice details in Form GSTR-1 and the same is communicated to
            the recipient in Form GSTR-2B.
          </li>
          <li>
            <strong>Section 16(4) Statutory Cutoff:</strong> The statutory cutoff date for availing
            ITC for this Financial Year is <strong>${escapeHtml(notice.nearest_cutoff_date || '30-Nov-2027')}</strong>
            (<strong>${escapeHtml(String(notice.minimum_days_remaining || 0))} days remaining</strong>).
            After this date, ITC stands permanently forfeited by operation of law.
          </li>
          <li>
            <strong>Section 155 Burden of Proof:</strong> The burden of proving ITC eligibility lies
            on the recipient, which is impossible without your valid GSTR-1 upload.
          </li>
          <li>
            <strong>Current Tax Risk:</strong> Due to your non-compliance, Input Tax Credit of
            <strong>INR ${formatRupees(notice.total_tax_at_risk || '0.00')}</strong> is currently blocked
            and at imminent risk of legal lapse.
          </li>
        </ol>
      </div>

      <table class="sched-table">
        <thead>
          <tr>
            <th>Invoice No</th>
            <th>Date</th>
            <th class="num-col">Taxable Value (&#8377;)</th>
            <th class="num-col">Tax at Risk (&#8377;)</th>
            <th>Discrepancy Category</th>
          </tr>
        </thead>
        <tbody>
          ${tableRows}
          <tr class="total-row">
            <td colspan="2">TOTAL</td>
            <td class="num-col font-mono">&#8377; ${formatRupees(notice.total_taxable_value || '0.00')}</td>
            <td class="num-col font-mono" style="color: #dc2626;">&#8377; ${formatRupees(notice.total_tax_at_risk || '0.00')}</td>
            <td><strong>${escapeHtml(String(notice.total_invoices_affected || 0))} Invoices Affected</strong></td>
          </tr>
        </tbody>
      </table>

      <p>
        <strong>MANDATORY ACTION REQUIRED WITHIN 7 (SEVEN) DAYS:</strong><br>
        You are hereby called upon to immediately furnish or amend these invoices in your next
        Form GSTR-1 or through Form GSTR-1A, ensuring complete reflection in our Form GSTR-2B.
      </p>

      <p>
        <strong>NOTICE OF RECOVERY &amp; PAYMENT WITHHOLDING:</strong><br>
        Please note that failing prompt rectification before the statutory cutoff date,
        we shall withhold an amount equivalent to
        <strong>INR ${formatRupees(notice.total_tax_at_risk || '0.00')}</strong> plus statutory
        interest at 18% p.a. under Section 50 from pending vendor payments, and initiate
        commercial and legal proceedings for indemnification of tax loss.
      </p>
    </div>

    <div class="signoff-section">
      <div class="signoff-block">
        Yours faithfully,<br>
        <strong>For ${escapeHtml(savedCompanyName || notice.recipient_name || 'Corporate Enterprise Limited')}</strong><br>
        ${
          savedSignature
            ? `<div style="height: 60px; display: flex; align-items: flex-end; margin: 4px 0;"><img src="${savedSignature}" alt="Signature" style="max-height: 55px; max-width: 180px; object-fit: contain;"></div>`
            : `<div style="height: 48px; border-bottom: 1px dashed #94a3b8; width: 180px; margin: 6px 0 4px 0;"></div>`
        }
        <strong>${escapeHtml(savedSignatoryName || 'Authorized Signatory')}</strong><br>
        ${escapeHtml(savedSignatoryTitle || 'Taxation, Accounts Payable & Regulatory Affairs')}
      </div>
      <div class="seal-box">
        ${
          savedSeal
            ? `<img src="${savedSeal}" alt="Seal" style="max-height: 70px; max-width: 70px; object-fit: contain; margin: 0 auto 6px auto; display: block;">`
            : ''
        }
        <strong>GST Copilot 2.0</strong><br>
        Digitally Generated &amp; Verified<br>
        Ref: ${escapeHtml(notice.notice_reference || 'VERIFIED')}<br>
        Date: ${escapeHtml(notice.notice_date || '-')}
      </div>
    </div>
  </div>
</body>
</html>`;
}

/**
 * GST Copilot Frontend Application
 * Vanilla JS client interfacing directly with FastAPI endpoints:
 * - /ready
 * - /ask and /ask/stream
 * - /feedback
 * - /reconcile (JSON and CSV)
 * - /check-invoice
 *
 * Strict requirements:
 * - No emojis: crisp SVGs only
 * - Strict HTML escaping for untrusted data
 * - Privacy: no invoice rows are stored or logged. Uploads <=1 MB stay in RAM;
 *   larger ones spool to the OS temp directory unless it is mounted as tmpfs.
 */

// ==========================================
// 1. Utilities & Security
// ==========================================

function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

function formatRupees(amount) {
  const num = parseFloat(amount || 0);
  if (isNaN(num)) return '0.00';
  return num.toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function showToast(message) {
  const container = document.getElementById('toast-container');
  if (!container) return;
  const toast = document.createElement('div');
  toast.className = 'toast';
  toast.innerHTML = `
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" style="width:14px;height:14px;flex-shrink:0;">
      <path d="M13.5 4.5l-7 7-3.5-3.5" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>
    <span>${escapeHtml(message)}</span>
  `;
  container.appendChild(toast);
  setTimeout(() => {
    if (toast.parentNode) toast.parentNode.removeChild(toast);
  }, 3000);
}

// SVG Icons helper (Zero emojis)
const ICONS = {
  check: `<svg class="rule-icon success" viewBox="0 0 16 16" fill="currentColor"><path d="M13.78 4.22a.75.75 0 010 1.06l-7.25 7.25a.75.75 0 01-1.06 0L2.22 9.28a.75.75 0 011.06-1.06L6 10.94l6.72-6.72a.75.75 0 011.06 0z"/></svg>`,
  cross: `<svg class="rule-icon error" viewBox="0 0 16 16" fill="currentColor"><path d="M3.72 3.72a.75.75 0 011.06 0L8 6.94l3.22-3.22a.75.75 0 111.06 1.06L9.06 8l3.22 3.22a.75.75 0 11-1.06 1.06L8 9.06l-3.22 3.22a.75.75 0 01-1.06-1.06L6.94 8 3.72 4.78a.75.75 0 010-1.06z"/></svg>`,
  chevronDown: `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" style="width:14px;height:14px;"><path d="M4 6l4 4 4-4" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  external: `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.75" style="width:13px;height:13px;vertical-align:text-bottom;"><path d="M11 3h2v2M8 8l5-5M13 8v5a1 1 0 01-1 1H3a1 1 0 01-1-1V4a1 1 0 011-1h5" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
};

// ==========================================
// 1b. Cursor Movement & Motion Graphics Engine
// ==========================================

function initCursorAndMotion() {
  const dot = document.getElementById('custom-cursor-dot');
  const ring = document.getElementById('custom-cursor-ring');
  const glow = document.getElementById('cursor-glow');

  if (!dot || !ring) return;

  // Disable custom cursor on touch devices
  if (window.matchMedia('(pointer: coarse)').matches) {
    dot.style.display = 'none';
    ring.style.display = 'none';
    if (glow) glow.style.display = 'none';
    return;
  }

  // Dynamic hover reaction over interactive elements vs reading/table areas
  const hoverSelector =
    'button, a, select, .chip-btn, .summary-card, .citation-chip, .nav-tab, .dropzone, .source-card, .inspect-inv-btn, .theme-toggle-btn, .scope-toggle-btn, .scope-banner-header';
  const textSelector =
    'td, th, p, span, .table-wrapper, .data-table, input, textarea, pre, code, .table4-scope-banner';

  let mouseX = window.innerWidth / 2;
  let mouseY = window.innerHeight / 2;
  let ringX = mouseX;
  let ringY = mouseY;
  let isVisible = false;

  window.addEventListener('mousemove', (e) => {
    mouseX = e.clientX;
    mouseY = e.clientY;

    // Check if directly hovering over tables, text, or forms
    const isTextOrTable = e.target.closest(
      '.table-wrapper, .data-table, table, tbody, thead, tr, td, th, pre, code, input, textarea, .table4-scope-banner'
    );
    const isInteractive = e.target.closest(hoverSelector);

    if (isTextOrTable && !isInteractive) {
      ring.classList.add('cursor-text-mode');
      dot.classList.add('cursor-text-mode');
    } else if (isInteractive) {
      ring.classList.remove('cursor-text-mode');
      dot.classList.remove('cursor-text-mode');
      ring.classList.add('cursor-hover');
    } else {
      ring.classList.remove('cursor-text-mode', 'cursor-hover');
      dot.classList.remove('cursor-text-mode');
    }

    if (!isVisible) {
      isVisible = true;
      if (glow) glow.style.opacity = '1';
    }

    // Instant dot movement
    dot.style.transform = `translate3d(${mouseX}px, ${mouseY}px, 0) translate3d(-50%, -50%, 0)`;

    // Global ambient cursor glow
    document.documentElement.style.setProperty('--mouse-x', `${mouseX}px`);
    document.documentElement.style.setProperty('--mouse-y', `${mouseY}px`);
  });

  document.addEventListener('mouseleave', () => {
    isVisible = false;
    dot.style.opacity = '0';
    ring.style.opacity = '0';
    if (glow) glow.style.opacity = '0';
  });

  // Smooth lerp loop for follower ring
  function animateRing() {
    ringX += (mouseX - ringX) * 0.18;
    ringY += (mouseY - ringY) * 0.18;

    ring.style.transform = `translate3d(${ringX.toFixed(2)}px, ${ringY.toFixed(2)}px, 0) translate3d(-50%, -50%, 0)`;

    requestAnimationFrame(animateRing);
  }
  requestAnimationFrame(animateRing);

  document.addEventListener('mouseover', (e) => {
    if (e.target.closest(hoverSelector)) {
      ring.classList.remove('cursor-text-mode');
      dot.classList.remove('cursor-text-mode');
      ring.classList.add('cursor-hover');
    } else if (e.target.closest(textSelector)) {
      ring.classList.remove('cursor-hover');
      ring.classList.add('cursor-text-mode');
      dot.classList.add('cursor-text-mode');
    } else {
      ring.classList.remove('cursor-hover', 'cursor-text-mode');
      dot.classList.remove('cursor-text-mode');
    }
  });

  document.addEventListener('mouseout', (e) => {
    if (e.target.closest(hoverSelector)) {
      ring.classList.remove('cursor-hover');
    }
  });

  document.addEventListener('mousedown', () => ring.classList.add('cursor-down'));
  document.addEventListener('mouseup', () => ring.classList.remove('cursor-down'));

  // Card surface spotlight via delegation (works on all static and dynamic cards)
  document.addEventListener('mousemove', (e) => {
    const card = e.target.closest('.panel-card, .summary-card');
    if (card) {
      const rect = card.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      card.style.setProperty('--card-mouse-x', `${x}px`);
      card.style.setProperty('--card-mouse-y', `${y}px`);
    }
  });
}

// ==========================================
// 1c. Light Theme & Theme Switcher
// ==========================================

function initTheme() {
  const toggleBtn = document.getElementById('theme-toggle');
  const sunIcon = toggleBtn?.querySelector('.sun-icon');
  const moonIcon = toggleBtn?.querySelector('.moon-icon');
  const themeLabel = document.getElementById('theme-label');

  // Enforce light theme by default
  const savedTheme = localStorage.getItem('gst_theme') || 'light';
  applyTheme(savedTheme);

  if (toggleBtn) {
    toggleBtn.addEventListener('click', () => {
      const current = document.documentElement.getAttribute('data-theme') || 'light';
      const next = current === 'dark' ? 'light' : 'dark';
      applyTheme(next);
      localStorage.setItem('gst_theme', next);
    });
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    if (theme === 'dark') {
      sunIcon?.classList.add('hidden');
      moonIcon?.classList.remove('hidden');
      if (themeLabel) themeLabel.textContent = 'Dark';
    } else {
      sunIcon?.classList.remove('hidden');
      moonIcon?.classList.add('hidden');
      if (themeLabel) themeLabel.textContent = 'Light';
    }
  }
}

function initScopeAccordion() {
  const toggle = document.getElementById('scope-banner-toggle');
  const details = document.getElementById('scope-banner-details');
  const expandBtn = document.getElementById('scope-expand-btn');
  if (!toggle || !details) return;

  function toggleAccordion(e) {
    if (e) e.stopPropagation();
    const isHidden = details.classList.contains('hidden');
    if (isHidden) {
      details.classList.remove('hidden');
      toggle.classList.add('is-open');
      if (expandBtn) {
        const span = expandBtn.querySelector('span');
        if (span) span.textContent = 'Hide Circular 170 Advisory';
      }
    } else {
      details.classList.add('hidden');
      toggle.classList.remove('is-open');
      if (expandBtn) {
        const span = expandBtn.querySelector('span');
        if (span) span.textContent = 'View Circular 170 Advisory';
      }
    }
  }

  toggle.addEventListener('click', toggleAccordion);
  toggle.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      toggleAccordion(e);
    }
  });

  if (expandBtn) {
    expandBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      toggleAccordion(e);
    });
  }
}

// Initialize motion, theme, and scope accordion on script load
initCursorAndMotion();
initTheme();
initScopeAccordion();

// ==========================================
// 2. State & Slide-Over Drawer
// ==========================================

const state = {
  currentAskId: null,
  currentPassages: [],
  passagesMap: new Map(),
  reconcileData: null,
  booksFile: null,
  twobFile: null,
};

function openDrawer(title, tag, bodyHtml) {
  document.getElementById('drawer-title').textContent = title;
  const tagEl = document.getElementById('drawer-tag');
  tagEl.textContent = tag || 'INSPECTION';
  document.getElementById('drawer-body').innerHTML = bodyHtml;
  const drawer = document.getElementById('detail-drawer');
  drawer.classList.add('open');
  drawer.setAttribute('aria-hidden', 'false');
}

function closeDrawer() {
  const drawer = document.getElementById('detail-drawer');
  drawer.classList.remove('open');
  drawer.setAttribute('aria-hidden', 'true');
}

document.getElementById('drawer-close').addEventListener('click', closeDrawer);
document.getElementById('drawer-overlay').addEventListener('click', closeDrawer);
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') closeDrawer();
});

// ==========================================
// 3. Navigation & Header Status
// ==========================================

const moduleHistory = [];
let currentModule = 'tab-ask';

function activateModule(target) {
  document.querySelectorAll('.nav-tab').forEach((tab) => {
    const isActive = tab.getAttribute('data-tab') === target;
    tab.classList.toggle('active', isActive);
    tab.setAttribute('aria-selected', String(isActive));
  });
  document.querySelectorAll('.tab-pane').forEach((pane) => {
    pane.classList.toggle('active', pane.id === target);
  });
}

document.querySelectorAll('.nav-tab').forEach((tab) => {
  tab.addEventListener('click', () => {
    const target = tab.getAttribute('data-tab');
    if (!target || target === currentModule) return;
    moduleHistory.push(currentModule);
    currentModule = target;
    activateModule(target);
  });
});

const sidebarBack = document.getElementById('sidebar-back');
if (sidebarBack) {
  sidebarBack.addEventListener('click', () => {
    if (moduleHistory.length > 0) {
      currentModule = moduleHistory.pop();
      activateModule(currentModule);
      return;
    }
    if (currentModule !== 'tab-ask') {
      currentModule = 'tab-ask';
      activateModule('tab-ask');
      return;
    }
    window.location.href = '/';
  });
}

// Getting-started guide: module jump links, dismissal, and sidebar restore
const onboardingCard = document.getElementById('onboarding-card');
const onboardingHide = document.getElementById('onboarding-hide');
const onboardingKey = 'gstcopilot.onboarding.dismissed';

document.querySelectorAll('[data-goto-module]').forEach((btn) => {
  btn.addEventListener('click', () => {
    const target = btn.getAttribute('data-goto-module');
    if (!target || target === currentModule) return;
    moduleHistory.push(currentModule);
    currentModule = target;
    activateModule(target);
  });
});

let onboardingDismissed = false;
try {
  onboardingDismissed = localStorage.getItem(onboardingKey) === '1';
} catch (error) {
  onboardingDismissed = false;
}
if (onboardingCard && !onboardingDismissed) {
  onboardingCard.hidden = false;
}
if (onboardingHide && onboardingCard) {
  onboardingHide.addEventListener('click', () => {
    onboardingCard.hidden = true;
    try {
      localStorage.setItem(onboardingKey, '1');
    } catch (error) {
      // Storage blocked: the guide simply reappears on the next load.
    }
  });
}

const sidebarGuide = document.getElementById('sidebar-guide');
if (sidebarGuide && onboardingCard) {
  sidebarGuide.addEventListener('click', (event) => {
    event.preventDefault();
    try {
      localStorage.removeItem(onboardingKey);
    } catch (error) {
      // Nothing to clear if storage is blocked.
    }
    if (currentModule !== 'tab-ask') {
      moduleHistory.push(currentModule);
      currentModule = 'tab-ask';
      activateModule('tab-ask');
    }
    onboardingCard.hidden = false;
    onboardingCard.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
}

const onboardingAskTry = document.getElementById('onboarding-ask-try');
if (onboardingAskTry) {
  onboardingAskTry.addEventListener('click', () => {
    const input = document.getElementById('ask-input');
    const chip = document.querySelector('.chip-btn');
    if (input) {
      input.value = chip ? chip.getAttribute('data-query') : '';
      input.focus();
    }
  });
}

// Architecture Tab: Sub-view switcher & interactive node inspection
document.querySelectorAll('.arch-pill-btn').forEach((btn) => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.arch-pill-btn').forEach((b) => b.classList.remove('active'));
    document.querySelectorAll('.arch-view-pane').forEach((p) => p.classList.add('hidden'));

    btn.classList.add('active');
    const targetView = btn.getAttribute('data-arch-view');
    const pane = document.getElementById(targetView);
    if (pane) {
      pane.classList.remove('hidden');
    }
  });
});

document.addEventListener('click', (e) => {
  const card = e.target.closest('.flow-stage-card, .stage-box');
  if (card && card.dataset.drawerTitle) {
    const title = card.dataset.drawerTitle;
    const content = card.dataset.drawerContent || '';
    const bodyHtml = `
      <div style="font-size: 0.9rem; line-height: 1.6; color: var(--text-main);">
        <p style="margin-bottom: 16px;">${escapeHtml(content)}</p>
        <div style="margin-top: 16px; padding: 12px; background: var(--bg-hover); border-radius: 8px; border: 1px solid var(--border);">
          <strong style="display: block; font-size: 0.75rem; text-transform: uppercase; color: var(--primary); margin-bottom: 4px;">Verification Status &mdash; Not Production Certified</strong>
          <span style="font-size: 0.8rem; color: var(--text-muted);">Unit and API tests pass and the Table 4 row mapping follows CBIC Circular 170/02/2022-GST. This blueprint also shows capabilities that are not implemented. GSTIN validation checks shape, check character and the official state/UT code list, but the check-character algorithm provenance is unconfirmed and there is no portal registration check. Citation semantic relevance is not implemented, and the citation validity/completeness audit is reported rather than enforced as a blocking gate. Confidence-score routing, human approval/sign-off, OpenTelemetry tracing and any server-side intent classifier or dual-engine orchestration are not implemented: each module calls its own endpoint. Retrieval defaults to vector-only with bge-small-en-v1.5 (384-dim) and the ms-marco-MiniLM-L-6-v2 reranker; ts_rank_cd and RRF run only in opt-in hybrid mode. Statutory annotations now reach the engine through validated optional CSV columns; section 16(4) is left not evaluated when the claim date or annual-return position is missing. Reconciliation stores no invoice rows, but Ask Law persists every question and answer to ask_logs by default (ASK_LOG_ENABLED=true). A passing validation is not statutory correctness, and nothing here files a return.</span>
        </div>
      </div>
    `;
    openDrawer(title, 'ARCHITECTURE DEEP DIVE', bodyHtml);
  }
});

async function checkSystemStatus() {
  const dot = document.getElementById('status-dot');
  const label = document.getElementById('status-label');
  const corpusMeta = document.getElementById('corpus-metadata');

  try {
    const res = await fetch('/ready');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (data.status === 'ready') {
      dot.className = 'status-dot status-ready';
      label.textContent = 'System Ready';
    } else {
      dot.className = 'status-dot status-degraded';
      label.textContent = 'Degraded / Warming Up';
    }
    if (data.corpus_date) {
      corpusMeta.textContent = `Corpus Date: ${data.corpus_date} • CGST Act (as of 30-09-2020) • CGST Rules (as of 24-09-2021)`;
    }
  } catch (err) {
    dot.className = 'status-dot status-error';
    label.textContent = 'Service Disconnected';
  }
}

// Initial status check & repeat every 30s
checkSystemStatus();
setInterval(checkSystemStatus, 30000);

// ==========================================
// 4. Tab 1: Ask Law (RAG & SSE Streaming)
// ==========================================

// Suggestion chips
document.querySelectorAll('.prompt-suggestions .chip-btn').forEach((btn) => {
  btn.addEventListener('click', () => {
    const query = btn.getAttribute('data-query');
    const textarea = document.getElementById('ask-input');
    textarea.value = query;
    textarea.focus();
  });
});

// Markdown formatter with interactive citation chips
function renderAnswerMarkdown(text, citedRefs = []) {
  if (!text) return '';
  const citedSet = new Set(citedRefs);

  // Split into lines for basic block formatting
  const lines = text.split('\n');
  const rendered = [];
  let inList = false;

  for (let line of lines) {
    const trimmed = line.trim();
    if (!trimmed) {
      if (inList) {
        rendered.push('</ul>');
        inList = false;
      }
      continue;
    }

    // Numbered or bullet list
    const isBullet = /^[*-]\s+/.test(trimmed);
    const isNumbered = /^\d+\.\s+/.test(trimmed);

    let content = trimmed;
    if (isBullet) content = trimmed.replace(/^[*-]\s+/, '');
    if (isNumbered) content = trimmed.replace(/^\d+\.\s+/, '');

    // Format bold, code, and escape
    content = escapeHtml(content)
      .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
      .replace(/`([^`]+)`/g, '<code>$1</code>');

    // Replace citations like [CGST-ACT-2017#81] with clickable chips
    content = content.replace(/\[([A-Za-z0-9._\/\-]+#\d+)\]/g, (match, ref) => {
      const isCited = citedSet.has(ref) || citedSet.size === 0;
      return `<button type="button" class="citation-chip ${isCited ? 'chip-active' : ''}" data-ref="${escapeHtml(ref)}" title="Click to view statutory passage">[${escapeHtml(ref)}]</button>`;
    });

    if (isBullet || isNumbered) {
      if (!inList) {
        rendered.push('<ul class="answer-list">');
        inList = true;
      }
      rendered.push(`<li>${content}</li>`);
    } else {
      if (inList) {
        rendered.push('</ul>');
        inList = false;
      }
      rendered.push(`<p class="answer-paragraph">${content}</p>`);
    }
  }

  if (inList) rendered.push('</ul>');
  return rendered.join('');
}

function showPassageModal(ref) {
  const passage = state.passagesMap.get(ref);
  if (!passage) {
    openDrawer(
      ref,
      'STATUTE',
      `<p class="passage-empty">No full text loaded for reference <code>${escapeHtml(ref)}</code>.</p>`
    );
    return;
  }

  const scoreInfo = [];
  if (passage.rerank_score !== null && passage.rerank_score !== undefined) {
    scoreInfo.push(`Rerank Score: <strong>${passage.rerank_score.toFixed(3)}</strong>`);
  }
  if (passage.vector_rank !== null && passage.vector_rank !== undefined) {
    scoreInfo.push(`Vector Rank: #${passage.vector_rank}`);
  }
  if (passage.keyword_rank !== null && passage.keyword_rank !== undefined) {
    scoreInfo.push(`Keyword Rank: #${passage.keyword_rank}`);
  }

  const html = `
    <div class="drawer-statute">
      <div class="drawer-statute-header">
        <div>
          <h4 class="statute-title">${escapeHtml(passage.title || passage.doc_id)}</h4>
          <span class="statute-sec">${escapeHtml(passage.section || passage.ref)}</span>
        </div>
        ${
          passage.source_url
            ? `<a href="${escapeHtml(passage.source_url)}" target="_blank" rel="noopener noreferrer" class="statute-link">Official Text ${ICONS.external}</a>`
            : ''
        }
      </div>
      <div class="drawer-statute-ranks">
        ${scoreInfo.map((s) => `<span class="badge badge-gray">${s}</span>`).join(' ')}
      </div>
      <div class="statute-quote-box">
        <pre class="statute-body">${escapeHtml(passage.text)}</pre>
      </div>
    </div>
  `;
  openDrawer(passage.ref, 'STATUTORY PASSAGE', html);
}

// Global click handler for citation chips
document.addEventListener('click', (e) => {
  const chip = e.target.closest('.citation-chip');
  if (chip) {
    const ref = chip.getAttribute('data-ref');
    if (ref) showPassageModal(ref);
  }
});

function renderSourcesList(passages, citedRefs = []) {
  const listEl = document.getElementById('sources-list');
  if (!passages || passages.length === 0) {
    listEl.innerHTML = '<p class="text-muted">No relevant statutory chunks retrieved.</p>';
    return;
  }

  const citedSet = new Set(citedRefs);
  listEl.innerHTML = passages
    .map((p, idx) => {
      const isCited = citedSet.has(p.ref);
      return `
        <div class="source-card ${isCited ? 'source-cited' : ''}" data-ref="${escapeHtml(p.ref)}">
          <div class="source-card-top">
            <span class="source-ref">${escapeHtml(p.ref)}</span>
            <span class="badge ${isCited ? 'badge-success' : 'badge-gray'}">
              ${isCited ? 'Cited in Answer' : 'Retrieved Context'}
            </span>
          </div>
          <div class="source-title">${escapeHtml(p.title || p.doc_id)} ${p.section ? '• ' + escapeHtml(p.section) : ''}</div>
          <div class="source-snippet">${escapeHtml(p.text.slice(0, 150))}...</div>
          <button type="button" class="btn btn-secondary btn-sm source-inspect-btn" data-ref="${escapeHtml(p.ref)}">
            Inspect Full Section
          </button>
        </div>
      `;
    })
    .join('');

  listEl.querySelectorAll('.source-inspect-btn').forEach((btn) => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const ref = btn.getAttribute('data-ref');
      showPassageModal(ref);
    });
  });
}

function renderTimings(timings) {
  const container = document.getElementById('ask-timings');
  if (!timings || Object.keys(timings).length === 0) {
    container.classList.add('hidden');
    return;
  }
  const rows = Object.entries(timings)
    .map(
      ([k, v]) => `
      <tr>
        <td><code>${escapeHtml(k)}</code></td>
        <td class="font-mono text-right">${typeof v === 'number' ? v.toFixed(1) : v} ms</td>
      </tr>
    `
    )
    .join('');

  container.innerHTML = `
    <table class="timings-table">
      <thead><tr><th>Pipeline Stage</th><th class="text-right">Latency</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

document.getElementById('toggle-timings-btn').addEventListener('click', () => {
  const timingsEl = document.getElementById('ask-timings');
  timingsEl.classList.toggle('hidden');
});

// Submit Ask Query
const askForm = document.getElementById('ask-form');
const askInput = document.getElementById('ask-input');
const askAsOf = document.getElementById('ask-as-of');
const askSubmitBtn = document.getElementById('ask-submit');
const askResultContainer = document.getElementById('ask-result-container');
const askErrorEl = document.getElementById('ask-error');
const askAnswerEl = document.getElementById('ask-answer-text');
const askCursor = document.getElementById('ask-stream-cursor');
const askRefusalAlert = document.getElementById('ask-refusal-alert');
const askDisclaimer = document.getElementById('ask-disclaimer');
const askModelMeta = document.getElementById('ask-model-meta');
const feedbackStatus = document.getElementById('feedback-status');

askForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  const question = askInput.value.trim();
  if (!question || question.length < 3) return;

  const asOf = askAsOf.value || null;

  // Reset UI
  askErrorEl.classList.add('hidden');
  askErrorEl.textContent = '';
  askResultContainer.classList.remove('hidden');
  askRefusalAlert.classList.add('hidden');
  askAnswerEl.innerHTML = '';
  askCursor.classList.remove('hidden');
  askDisclaimer.textContent = '';
  askModelMeta.textContent = '';
  feedbackStatus.textContent = '';
  document.getElementById('ask-timings').classList.add('hidden');
  const subqueriesContainer = document.getElementById('ask-subqueries-container');
  const subqueriesList = document.getElementById('ask-subqueries-list');
  if (subqueriesContainer) {
    subqueriesContainer.classList.add('hidden');
    if (subqueriesList) subqueriesList.innerHTML = '';
  }
  askSubmitBtn.disabled = true;

  state.currentAskId = null;
  state.currentPassages = [];
  state.passagesMap.clear();

  let accumulatedText = '';
  let citedList = [];

  try {
    const response = await fetch('/ask/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, as_of: asOf }),
    });

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: Failed to connect to retrieval pipeline.`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      // SSE lines split
      const parts = buffer.split('\n\n');
      buffer = parts.pop(); // incomplete message

      for (const part of parts) {
        if (!part.trim()) continue;
        const lines = part.split('\n');
        let eventType = 'message';
        let dataStr = '';

        for (const line of lines) {
          if (line.startsWith('event: ')) eventType = line.slice(7).trim();
          else if (line.startsWith('data: ')) dataStr = line.slice(6).trim();
        }

        if (!dataStr) continue;

        try {
          const data = JSON.parse(dataStr);

          if (eventType === 'passages') {
            state.currentPassages = data.passages || [];
            state.passagesMap.clear();
            for (const p of state.currentPassages) {
              state.passagesMap.set(p.ref, p);
            }
            renderSourcesList(state.currentPassages, []);

            if (subqueriesContainer && data.sub_queries && data.sub_queries.length > 1) {
              subqueriesContainer.classList.remove('hidden');
              subqueriesList.innerHTML = data.sub_queries
                .map(
                  (sq, i) => `
                <span class="subquery-pill">
                  <span class="subquery-num">${i + 1}</span>
                  <span>${escapeHtml(sq)}</span>
                </span>
              `
                )
                .join('');
            }
          } else if (eventType === 'token') {
            accumulatedText += data.text || '';
            askAnswerEl.innerHTML = renderAnswerMarkdown(accumulatedText, citedList);
          } else if (eventType === 'done') {
            state.currentAskId = data.ask_id;
            citedList = data.cited || [];
            accumulatedText = data.answer || accumulatedText;
            askAnswerEl.innerHTML = renderAnswerMarkdown(accumulatedText, citedList);
            renderSourcesList(state.currentPassages, citedList);

            if (data.refused) {
              askRefusalAlert.classList.remove('hidden');
            }

            if (data.model || data.prompt_version) {
              askModelMeta.textContent = `${data.model || 'Local Model'} • Prompt: ${data.prompt_version || 'standard'}`;
            }

            renderTimings(data.timings_ms);
            askDisclaimer.textContent = data.disclaimer || 'Information, not tax advice.';
          } else if (eventType === 'error') {
            throw new Error(data.detail || 'Language model inference error.');
          }
        } catch (jsonErr) {
          console.warn('SSE parse error:', jsonErr, dataStr);
        }
      }
    }
  } catch (err) {
    // Fallback to non-streaming POST /ask if stream fails
    console.warn('Streaming encountered error, attempting non-streaming /ask fallback:', err);
    try {
      const fallbackRes = await fetch('/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question, as_of: asOf }),
      });
      if (!fallbackRes.ok) throw new Error(`HTTP ${fallbackRes.status}`);
      const data = await fallbackRes.json();

      state.currentAskId = data.ask_id;
      state.currentPassages = data.passages || [];
      state.passagesMap.clear();
      for (const p of state.currentPassages) {
        state.passagesMap.set(p.ref, p);
      }

      accumulatedText = data.answer || '';
      citedList = (data.passages || []).filter((p) => p.cited).map((p) => p.ref);

      askAnswerEl.innerHTML = renderAnswerMarkdown(accumulatedText, citedList);
      renderSourcesList(state.currentPassages, citedList);

      if (data.refused) askRefusalAlert.classList.remove('hidden');
      if (data.model || data.prompt_version) {
        askModelMeta.textContent = `${data.model || 'Local Model'} • Prompt: ${data.prompt_version || 'standard'}`;
      }
      renderTimings(data.timings_ms);
      askDisclaimer.textContent = data.disclaimer || 'Information, not tax advice.';
    } catch (fbErr) {
      askErrorEl.textContent = `Error: ${err.message || 'Unable to process question'}`;
      askErrorEl.classList.remove('hidden');
    }
  } finally {
    askCursor.classList.add('hidden');
    askSubmitBtn.disabled = false;
  }
});

// Feedback handlers
async function sendFeedback(rating) {
  if (!state.currentAskId) {
    feedbackStatus.textContent = 'Feedback requires a stored ask_id.';
    return;
  }
  try {
    const res = await fetch('/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ask_id: state.currentAskId, rating }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    feedbackStatus.textContent = 'Thank you for your feedback.';
  } catch (err) {
    feedbackStatus.textContent = 'Failed to submit feedback.';
  }
}

document.getElementById('feedback-up').addEventListener('click', () => sendFeedback(1));
document.getElementById('feedback-down').addEventListener('click', () => sendFeedback(-1));

// Copy Answer button
const btnCopy = document.getElementById('btn-copy-answer');
if (btnCopy) {
  btnCopy.addEventListener('click', () => {
    const text = askAnswerEl.innerText || askAnswerEl.textContent;
    if (!text || !text.trim()) {
      showToast('No answer available to copy.');
      return;
    }
    navigator.clipboard
      .writeText(text.trim())
      .then(() => {
        showToast('Answer and citations copied to clipboard!');
      })
      .catch(() => {
        showToast('Answer copied!');
      });
  });
}

// ==========================================
// 5. Tab 2: Reconcile ITC
// ==========================================

const dzBooks = document.getElementById('dz-books');
const dzTwob = document.getElementById('dz-twob');
const inputBooks = document.getElementById('input-books');
const inputTwob = document.getElementById('input-twob');
const fileLabelBooks = document.getElementById('file-label-books');
const fileLabelTwob = document.getElementById('file-label-twob');
const reconForm = document.getElementById('reconcile-form');
const reconErrorEl = document.getElementById('recon-error');
const reconResultsContainer = document.getElementById('recon-results-container');
const btnDownloadCsv = document.getElementById('download-recon-csv');
const btnDownloadExcel = document.getElementById('download-recon-excel');
const btnVendorNotices = document.getElementById('btn-vendor-notices');
const btnCheckTds = document.getElementById('btn-check-tds-194q');

// Wire dropzone click
dzBooks.addEventListener('click', () => inputBooks.click());
dzTwob.addEventListener('click', () => inputTwob.click());

// Drag and drop events
[dzBooks, dzTwob].forEach((zone) => {
  ['dragenter', 'dragover'].forEach((evt) => {
    zone.addEventListener(evt, (e) => {
      e.preventDefault();
      zone.classList.add('dragover');
    });
  });
  ['dragleave', 'drop'].forEach((evt) => {
    zone.addEventListener(evt, (e) => {
      e.preventDefault();
      zone.classList.remove('dragover');
    });
  });
});

dzBooks.addEventListener('drop', (e) => {
  if (e.dataTransfer.files.length) {
    handleFileSelection(e.dataTransfer.files[0], 'books');
  }
});

dzTwob.addEventListener('drop', (e) => {
  if (e.dataTransfer.files.length) {
    handleFileSelection(e.dataTransfer.files[0], 'twob');
  }
});

inputBooks.addEventListener('change', () => {
  if (inputBooks.files.length) handleFileSelection(inputBooks.files[0], 'books');
});

inputTwob.addEventListener('change', () => {
  if (inputTwob.files.length) handleFileSelection(inputTwob.files[0], 'twob');
});

function handleFileSelection(file, target) {
  const sizeKb = (file.size / 1024).toFixed(1);
  if (target === 'books') {
    state.booksFile = file;
    fileLabelBooks.textContent = `${file.name} (${sizeKb} KB)`;
    dzBooks.classList.add('file-selected');
  } else {
    state.twobFile = file;
    fileLabelTwob.textContent = `${file.name} (${sizeKb} KB)`;
    dzTwob.classList.add('file-selected');
  }
}

// Built-in synthetic sample CSVs for one-click demo
const DEMO_BOOKS_CSV = `row_id,supplier_gstin,supplier_name,invoice_no,invoice_date,taxable_value,igst,cgst,sgst,books_period
R0001,29WFQCA3362Q6ZT,Kaveri Industries,E20/26-27/0001,2026-04-30,57893.87,0.00,1447.35,1447.34,2026-04
R0002,29RYQCK3654T4ZE,Nilgiri Agencies,Z22/26-27/0002,2026-04-29,134760.98,0.00,18866.54,18866.53,2026-04
R0003,29VRNCY5146O8ZK,Nilgiri Industries,L05/26-27/0003,2026-04-03,292202.18,0.00,26298.20,26298.19,2026-04
R0004,29ZHGCQ8073L1ZL,Coral Distributors,A23/26-27/0004,2026-04-13,266642.71,0.00,37329.98,37329.98,2026-04
R0005,29ZHGCQ8073L1ZL,Coral Distributors,A23/26-27/0005,2026-04-06,57988.34,0.00,3479.30,3479.30,2026-04
R0006,33SUGCL1596R2Z6,Lotus Agencies,S04/26-27/0006,2026-04-19,19487.72,2338.53,0.00,0.00,2026-04
R0007,29WFQCA3362Q6ZT,Kaveri Industries,E20/26-27/0007,2026-04-22,99095.91,0.00,13873.43,13873.42,2026-04
R0008,33SUGCL1596R2Z6,Lotus Agencies,S04/26-27/0008,2026-04-01,369199.52,44303.94,0.00,0.00,2026-04
R0009,29ZHGCQ8073L1ZL,Coral Distributors,A23/26-27/0009,2026-04-17,436989.29,0.00,10924.73,10924.73,2026-04
R0010,33SUGCL1596R2Z6,Lotus Agencies,S04/26-27/0010,2026-04-27,292124.58,35054.95,0.00,0.00,2026-04
R0011,29PUMCB3122C4ZD,Coral Traders,O16/26-27/0012,2026-04-09,162423.25,0.00,14618.10,14618.09,2026-04`;

const DEMO_TWOB_CSV = `row_id,supplier_gstin,trade_name,invoice_no,invoice_date,taxable_value,igst,cgst,sgst,return_period,itc_available
B0001,29WFQCA3362Q6ZT,Kaveri Industries,E20/26-27/0001,2026-04-30,57893.87,0.00,1447.35,1447.34,2026-04,Y
B0002,29VRNCY5146O8ZK,Nilgiri Industries,L05/26-27/0003,2026-04-03,292202.18,0.00,26298.20,26298.19,2026-04,Y
B0003,29ZHGCQ8073L1ZL,Coral Distributors,A23/26-27/0004,2026-04-13,239978.44,0.00,33596.98,33596.98,2026-04,Y
B0004,29ZHGCQ8073L1ZL,Coral Distributors,A23/26-27/0005,2026-04-06,57988.34,0.00,3479.30,3479.30,2026-05,Y
B0005,33SUGCL1596R2Z6,Lotus Agencies,S04/26-27/0006,2026-04-19,19487.72,2338.53,0.00,0.00,2026-04,Y
B0006,29WFQCA3362Q6ZT,Kaveri Industries,E20/26-27/0007,2026-04-22,99095.91,0.00,13873.43,13873.42,2026-04,Y
B0007,33SUGCL1596R2Z6,Lotus Agencies,S04/26-27/0008,2026-04-01,369199.92,44303.94,0.00,0.00,2026-04,Y
B0008,29ZHGCQ8073L1ZL,Coral Distributors,A23/26-27/0009,2026-04-17,436989.29,0.00,10924.73,10924.73,2026-04,Y
B0009,33SUGCL1596R2Z6,Lotus Agencies,S04/26-27/0010,2026-04-27,292124.58,35054.95,0.00,0.00,2026-04,Y
B0010,29UBCCR1542L1ZL,Indus Industries,Q00/26-27/0011,2026-04-10,170003.48,0.00,10200.21,10200.21,2026-04,Y
B0011,29PUMCB3122C4ZD,Coral Traders,O16 26-27 000012,2026-04-09,162423.25,0.00,14618.10,14618.09,2026-04,Y`;

document.getElementById('load-sample-recon').addEventListener('click', () => {
  const blobBooks = new Blob([DEMO_BOOKS_CSV], { type: 'text/csv' });
  const blobTwob = new Blob([DEMO_TWOB_CSV], { type: 'text/csv' });

  const fileB = new File([blobBooks], 'sample_purchase_register.csv', { type: 'text/csv' });
  const fileG = new File([blobTwob], 'sample_gstr2b.csv', { type: 'text/csv' });

  handleFileSelection(fileB, 'books');
  handleFileSelection(fileG, 'twob');
  showToast('Loaded demo Purchase Register & GSTR-2B CSVs');
});

// Run reconciliation
reconForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!state.booksFile || !state.twobFile) {
    reconErrorEl.textContent = 'Please select both Purchase Register and GSTR-2B CSV files.';
    reconErrorEl.classList.remove('hidden');
    return;
  }

  reconErrorEl.classList.add('hidden');
  const tolerance = document.getElementById('recon-tolerance').value || '1.00';
  const submitBtn = document.getElementById('recon-submit');
  submitBtn.disabled = true;

  const formData = new FormData();
  formData.append('purchase_register', state.booksFile);
  formData.append('gstr2b', state.twobFile);

  try {
    const res = await fetch(`/reconcile?format=json&tolerance=${encodeURIComponent(tolerance)}`, {
      method: 'POST',
      body: formData,
    });

    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Server returned HTTP ${res.status}`);
    }

    const data = await res.json();
    state.reconcileData = data;
    renderReconciliation(data);
    btnDownloadCsv.classList.remove('hidden');
    if (btnDownloadExcel) btnDownloadExcel.classList.remove('hidden');
    if (btnVendorNotices) btnVendorNotices.classList.remove('hidden');
    if (btnCheckTds) btnCheckTds.classList.remove('hidden');
    reconResultsContainer.classList.remove('hidden');
  } catch (err) {
    reconErrorEl.textContent = `Reconciliation error: ${err.message}`;
    reconErrorEl.classList.remove('hidden');
  } finally {
    submitBtn.disabled = false;
  }
});

// Download CSV results
btnDownloadCsv.addEventListener('click', async () => {
  if (!state.booksFile || !state.twobFile) return;
  const tolerance = document.getElementById('recon-tolerance').value || '1.00';
  const formData = new FormData();
  formData.append('purchase_register', state.booksFile);
  formData.append('gstr2b', state.twobFile);

  try {
    const res = await fetch(`/reconcile?format=csv&tolerance=${encodeURIComponent(tolerance)}`, {
      method: 'POST',
      body: formData,
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const blob = await res.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'reconciliation.csv';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    window.URL.revokeObjectURL(url);
    showToast('Downloaded reconciliation CSV');
  } catch (err) {
    alert('Failed to download reconciliation CSV.');
  }
});

// Download Excel Reconciliation Pack (.xlsx)
if (btnDownloadExcel) {
  btnDownloadExcel.addEventListener('click', async () => {
    if (!state.booksFile || !state.twobFile) return;
    const tolerance = document.getElementById('recon-tolerance').value || '1.00';
    const formData = new FormData();
    formData.append('purchase_register', state.booksFile);
    formData.append('gstr2b', state.twobFile);

    try {
      showToast('Generating 4-Tab Excel Reconciliation Pack...');
      const res = await fetch(`/reconcile/export-excel?tolerance=${encodeURIComponent(tolerance)}`, {
        method: 'POST',
        body: formData,
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'gst_reconciliation_pack.xlsx';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(url);
      showToast('Downloaded 4-Tab Reconciliation Excel Pack (.xlsx)');
    } catch (err) {
      alert('Failed to download reconciliation Excel pack.');
    }
  });
}

// Vendor Notices Generator
if (btnVendorNotices) {
  btnVendorNotices.addEventListener('click', async () => {
    if (!state.booksFile || !state.twobFile) return;
    const tolerance = document.getElementById('recon-tolerance').value || '1.00';
    const formData = new FormData();
    formData.append('purchase_register', state.booksFile);
    formData.append('gstr2b', state.twobFile);

    try {
      showToast('Generating statutory vendor demand notices...');
      const res = await fetch(`/api/v1/compliance/vendor-notices?tolerance=${encodeURIComponent(tolerance)}`, {
        method: 'POST',
        body: formData,
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();

      if (!data.notices || data.notices.length === 0) {
        showToast('All invoices matched! Zero vendor notices required.');
        return;
      }

      const curSig = localStorage.getItem('gst_signatory_signature') || '';
      const curSeal = localStorage.getItem('gst_company_seal') || '';
      const curName = localStorage.getItem('gst_signatory_name') || '';
      const curTitle = localStorage.getItem('gst_signatory_title') || '';
      const curCompany = localStorage.getItem('gst_company_name') || '';

      const noticesHtml = `
        <div class="vendor-notices-container" style="display: flex; flex-direction: column; gap: 16px;">
          <!-- Statutory Summary -->
          <div style="background: var(--bg-muted); padding: 12px 14px; border-radius: 8px; border: 1px solid var(--border);">
            <strong>Statutory Summary:</strong> Generated <strong>${data.total_notices_generated}</strong> notices
            covering <strong>${data.total_invoices_at_risk}</strong> invoices with
            <strong style="color: #dc2626;">&#8377; ${formatRupees(data.total_tax_at_risk)}</strong> ITC at risk.
          </div>

          <!-- Document Letterhead, Signature & Seal Configuration -->
          <div class="letterhead-settings-card" style="background: var(--bg-card); border: 1px solid var(--border); border-radius: 8px; padding: 14px; box-shadow: var(--shadow-sm);">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px;">
              <div style="display: flex; align-items: center; gap: 8px;">
                <span class="badge badge-success">Document Authentication</span>
                <strong style="font-size: 0.825rem; color: var(--text-main);">Signature &amp; Official Seal Settings</strong>
              </div>
              <span style="font-size: 0.725rem; color: var(--text-dim);">Auto-embeds on PDF/Print</span>
            </div>

            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 12px;">
              <!-- Signature Upload Box -->
              <div style="border: 1px dashed var(--border); border-radius: 6px; padding: 10px; text-align: center; background: var(--bg-muted);">
                <span style="display: block; font-size: 0.75rem; font-weight: 600; color: var(--text-muted); margin-bottom: 6px;">Authorized Signature</span>
                <div id="sig-preview-slot" style="min-height: 44px; display: flex; align-items: center; justify-content: center; margin-bottom: 6px;">
                  ${curSig ? `<img src="${curSig}" style="max-height: 42px; max-width: 140px; object-fit: contain;">` : `<span style="font-size: 0.725rem; color: var(--text-dim);">No signature uploaded</span>`}
                </div>
                <input type="file" id="input-upload-sig" accept="image/png,image/jpeg,image/webp" style="display: none;">
                <div style="display: flex; gap: 6px;">
                  <button type="button" class="btn btn-secondary btn-sm" id="btn-pick-sig" style="flex: 1; font-size: 0.725rem; padding: 4px 6px;">
                    Upload Signature
                  </button>
                  ${curSig ? `<button type="button" class="btn btn-secondary btn-sm" id="btn-clear-sig" style="color: #dc2626; font-size: 0.725rem; padding: 4px 6px;">Clear</button>` : ''}
                </div>
              </div>

              <!-- Seal Upload Box -->
              <div style="border: 1px dashed var(--border); border-radius: 6px; padding: 10px; text-align: center; background: var(--bg-muted);">
                <span style="display: block; font-size: 0.75rem; font-weight: 600; color: var(--text-muted); margin-bottom: 6px;">Company Stamp / Seal</span>
                <div id="seal-preview-slot" style="min-height: 44px; display: flex; align-items: center; justify-content: center; margin-bottom: 6px;">
                  ${curSeal ? `<img src="${curSeal}" style="max-height: 42px; max-width: 140px; object-fit: contain;">` : `<span style="font-size: 0.725rem; color: var(--text-dim);">No stamp uploaded</span>`}
                </div>
                <input type="file" id="input-upload-seal" accept="image/png,image/jpeg,image/webp" style="display: none;">
                <div style="display: flex; gap: 6px;">
                  <button type="button" class="btn btn-secondary btn-sm" id="btn-pick-seal" style="flex: 1; font-size: 0.725rem; padding: 4px 6px;">
                    Upload Stamp
                  </button>
                  ${curSeal ? `<button type="button" class="btn btn-secondary btn-sm" id="btn-clear-seal" style="color: #dc2626; font-size: 0.725rem; padding: 4px 6px;">Clear</button>` : ''}
                </div>
              </div>
            </div>

            <!-- Signatory details -->
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px;">
              <div>
                <label style="display: block; font-size: 0.7rem; font-weight: 600; color: var(--text-muted); margin-bottom: 2px;">Signatory Name</label>
                <input type="text" id="cfg-signatory-name" value="${escapeHtml(curName)}" placeholder="e.g. Authorized Signatory" style="width: 100%; padding: 5px 8px; font-size: 0.775rem; border: 1px solid var(--border); border-radius: 4px; background: var(--bg-card); color: var(--text-main);">
              </div>
              <div>
                <label style="display: block; font-size: 0.7rem; font-weight: 600; color: var(--text-muted); margin-bottom: 2px;">Designation</label>
                <input type="text" id="cfg-signatory-title" value="${escapeHtml(curTitle)}" placeholder="e.g. Head of Tax & Accounts" style="width: 100%; padding: 5px 8px; font-size: 0.775rem; border: 1px solid var(--border); border-radius: 4px; background: var(--bg-card); color: var(--text-main);">
              </div>
            </div>
          </div>
          <div class="notices-list" style="display: flex; flex-direction: column; gap: 12px;">
            ${data.notices
              .map(
                (n) => `
              <div class="notice-card" style="border: 1px solid var(--border); border-radius: 6px; padding: 12px; background: var(--bg-main);">
                <div style="display: flex; justify-content: space-between; align-items: flex-start;">
                  <div>
                    <h5 style="margin: 0; font-size: 14px;">${escapeHtml(n.supplier_name)}</h5>
                    <span class="font-mono text-sm text-muted">${escapeHtml(n.supplier_gstin)}</span>
                  </div>
                  <span class="badge ${n.urgency_level.includes('CRITICAL') || n.urgency_level.includes('EXPIRED') ? 'badge-danger' : 'badge-warning'}">
                    ${escapeHtml(n.urgency_level.replace(/_/g, ' '))}
                  </span>
                </div>
                <div style="display: flex; justify-content: space-between; margin-top: 8px; font-size: 13px;">
                  <span>Invoices: <strong>${n.total_invoices_affected}</strong></span>
                  <span>Tax at Risk: <strong style="color: #dc2626;">&#8377; ${formatRupees(n.total_tax_at_risk)}</strong></span>
                  <span>Cutoff: <strong>${escapeHtml(n.nearest_cutoff_date)}</strong></span>
                </div>
                <div style="margin-top: 10px; display: flex; gap: 8px; flex-wrap: wrap;">
                  <button type="button" class="btn btn-primary btn-sm view-notice-btn" data-gstin="${escapeHtml(n.supplier_gstin)}">
                    Formal Legal Letterhead (PDF / Print)
                  </button>
                  <button type="button" class="btn btn-secondary btn-sm copy-notice-btn" data-gstin="${escapeHtml(n.supplier_gstin)}">
                    Copy Notice Text
                  </button>
                </div>
              </div>
            `
              )
              .join('')}
          </div>
        </div>
      `;

      openDrawer('STATUTORY VENDOR NOTICES', 'SECTION 16(4) ENFORCEMENT', noticesHtml);

      // Wire Letterhead & Signature Settings Handlers
      const btnPickSig = document.getElementById('btn-pick-sig');
      const inputUploadSig = document.getElementById('input-upload-sig');
      const btnClearSig = document.getElementById('btn-clear-sig');
      const btnPickSeal = document.getElementById('btn-pick-seal');
      const inputUploadSeal = document.getElementById('input-upload-seal');
      const btnClearSeal = document.getElementById('btn-clear-seal');
      const cfgSigName = document.getElementById('cfg-signatory-name');
      const cfgSigTitle = document.getElementById('cfg-signatory-title');

      if (btnPickSig && inputUploadSig) {
        btnPickSig.addEventListener('click', () => inputUploadSig.click());
        inputUploadSig.addEventListener('change', (e) => {
          const file = e.target.files && e.target.files[0];
          if (file) {
            const reader = new FileReader();
            reader.onload = (evt) => {
              localStorage.setItem('gst_signatory_signature', evt.target.result);
              showToast('Authorized signature uploaded and saved.');
              const slot = document.getElementById('sig-preview-slot');
              if (slot) slot.innerHTML = `<img src="${evt.target.result}" style="max-height: 42px; max-width: 140px; object-fit: contain;">`;
            };
            reader.readAsDataURL(file);
          }
        });
      }

      if (btnClearSig) {
        btnClearSig.addEventListener('click', () => {
          localStorage.removeItem('gst_signatory_signature');
          showToast('Signature removed.');
          const slot = document.getElementById('sig-preview-slot');
          if (slot) slot.innerHTML = `<span style="font-size: 0.725rem; color: var(--text-dim);">No signature uploaded</span>`;
        });
      }

      if (btnPickSeal && inputUploadSeal) {
        btnPickSeal.addEventListener('click', () => inputUploadSeal.click());
        inputUploadSeal.addEventListener('change', (e) => {
          const file = e.target.files && e.target.files[0];
          if (file) {
            const reader = new FileReader();
            reader.onload = (evt) => {
              localStorage.setItem('gst_company_seal', evt.target.result);
              showToast('Company stamp / seal uploaded and saved.');
              const slot = document.getElementById('seal-preview-slot');
              if (slot) slot.innerHTML = `<img src="${evt.target.result}" style="max-height: 42px; max-width: 140px; object-fit: contain;">`;
            };
            reader.readAsDataURL(file);
          }
        });
      }

      if (btnClearSeal) {
        btnClearSeal.addEventListener('click', () => {
          localStorage.removeItem('gst_company_seal');
          showToast('Company seal removed.');
          const slot = document.getElementById('seal-preview-slot');
          if (slot) slot.innerHTML = `<span style="font-size: 0.725rem; color: var(--text-dim);">No stamp uploaded</span>`;
        });
      }

      if (cfgSigName) {
        cfgSigName.addEventListener('input', () => {
          localStorage.setItem('gst_signatory_name', cfgSigName.value.trim());
        });
      }

      if (cfgSigTitle) {
        cfgSigTitle.addEventListener('input', () => {
          localStorage.setItem('gst_signatory_title', cfgSigTitle.value.trim());
        });
      }


      document.querySelectorAll('.view-notice-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          const gstin = btn.getAttribute('data-gstin');
          const noticeObj = data.notices.find((x) => x.supplier_gstin === gstin);
          if (noticeObj) {
            const htmlContent = formatNoticeAsProfessionalLetterhead(noticeObj);
            const title = `Statutory Notice - ${noticeObj.supplier_name} (${noticeObj.notice_reference})`;
            openDocPreviewModal(title, htmlContent);
          }
        });
      });

      document.querySelectorAll('.copy-notice-btn').forEach((btn) => {
        btn.addEventListener('click', async () => {
          const gstin = btn.getAttribute('data-gstin');
          const noticeObj = data.notices.find((x) => x.supplier_gstin === gstin);
          if (noticeObj && noticeObj.notice_text) {
            await navigator.clipboard.writeText(noticeObj.notice_text);
            showToast(`Copied formal statutory notice for ${noticeObj.supplier_name} to clipboard`);
          }
        });
      });
    } catch (err) {
      alert(`Failed to generate vendor notices: ${err.message}`);
    }
  });
}

// Section 194Q TDS Audit
if (btnCheckTds) {
  btnCheckTds.addEventListener('click', async () => {
    if (!state.booksFile) return;
    const formData = new FormData();
    formData.append('purchase_register', state.booksFile);

    try {
      showToast('Auditing Section 194Q purchase thresholds...');
      const res = await fetch('/api/v1/compliance/tds-194q?buyer_turnover_exceeds_10cr=true', {
        method: 'POST',
        body: formData,
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();

      const tdsHtml = `
        <div class="tds-audit-container" style="display: flex; flex-direction: column; gap: 14px;">
          <div style="background: var(--bg-hover); padding: 12px; border-radius: 6px; border: 1px solid var(--border); font-size: 13px;">
            <strong>FY ${escapeHtml(data.financial_year)} Summary:</strong> Analyzed <strong>${data.total_suppliers_analyzed}</strong> suppliers.
            <strong>${data.suppliers_breaching_threshold}</strong> crossed the &#8377; 50 Lakhs threshold.
            Mandatory TDS Liability: <strong style="color: #dc2626;">&#8377; ${formatRupees(data.total_mandatory_tds_liability)}</strong>.
          </div>
          <table class="data-table" style="font-size: 12px; width: 100%;">
            <thead>
              <tr>
                <th>Supplier PAN</th>
                <th>Supplier Name</th>
                <th style="text-align: right;">Turnover (&#8377;)</th>
                <th style="text-align: right;">TDS (0.1%)</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              ${data.supplier_summaries
                .map(
                  (s) => `
                <tr>
                  <td class="font-mono"><strong>${escapeHtml(s.supplier_pan)}</strong></td>
                  <td>${escapeHtml(s.supplier_name)}</td>
                  <td class="font-mono" style="text-align: right;">&#8377; ${formatRupees(s.total_taxable_value)}</td>
                  <td class="font-mono" style="text-align: right; font-weight: bold; color: ${s.threshold_breached ? '#dc2626' : 'inherit'};">
                    &#8377; ${formatRupees(s.mandatory_tds_amount)}
                  </td>
                  <td>
                    <span class="badge ${s.threshold_breached ? 'badge-danger' : 'badge-success'}">
                      ${s.threshold_breached ? 'TDS MANDATORY' : 'EXEMPT'}
                    </span>
                  </td>
                </tr>
              `
                )
                .join('')}
            </tbody>
          </table>
        </div>
      `;

      openDrawer(`SECTION 194Q TDS AUDIT (FY ${data.financial_year})`, 'INCOME TAX COMPLIANCE', tdsHtml);
    } catch (err) {
      alert(`Failed to perform Section 194Q audit: ${err.message}`);
    }
  });
}

function renderReconciliation(data) {
  // Visual ratio portfolio distribution bar
  renderReconRatioBar(data.summary || {});

  // 1. Summary Cards (10 labels)
  const summaryEl = document.getElementById('summary-cards');
  const filterSelect = document.getElementById('recon-filter-label');

  // Reset dropdown
  filterSelect.innerHTML = '<option value="">All Categories</option>';

  const labels = Object.keys(data.summary || {});
  summaryEl.innerHTML = labels
    .map((label) => {
      const count = data.summary[label] || 0;
      const taxAmount = data.tax_by_label[label] || '0.00';
      const exp = (data.explanations && data.explanations[label]) || {};
      const title = exp.title || label.replace(/_/g, ' ').toUpperCase();

      // Populate filter dropdown
      const opt = document.createElement('option');
      opt.value = label;
      opt.textContent = `${title} (${count})`;
      filterSelect.appendChild(opt);

      return `
        <div class="summary-card" data-label="${escapeHtml(label)}">
          <div class="summary-card-top">
            <span class="summary-label">${escapeHtml(title)}</span>
            <span class="badge ${label === 'matched' ? 'badge-success' : 'badge-warning'}">${count}</span>
          </div>
          <div class="summary-tax">&#8377; ${formatRupees(taxAmount)}</div>
          <div class="summary-sub">${escapeHtml(exp.action || 'Deterministic match')}</div>
        </div>
      `;
    })
    .join('');

  // 2. Draft GSTR-3B Table 4
  renderTable4(data.draft_3b);

  // 3. Detailed Invoices Table
  renderInvoicesTable(data.results || [], data.explanations || {});
}

function renderReconRatioBar(summary) {
  const container = document.getElementById('recon-ratio-bar');
  const legend = document.getElementById('recon-ratio-legend');
  const badge = document.getElementById('recon-match-percentage');
  if (!container || !legend || !badge) return;

  const total = Object.values(summary).reduce((a, b) => a + b, 0);
  if (total === 0) {
    container.innerHTML = '';
    legend.innerHTML = '';
    badge.textContent = '0% Match Rate';
    return;
  }

  const matched = (summary['matched'] || 0) + (summary['invoice_no_format'] || 0);
  const matchPct = Math.round((matched / total) * 100);
  badge.textContent = `${matchPct}% Match Rate`;

  const groups = [
    { label: 'Eligible Matched', count: matched, color: '#059669' },
    {
      label: 'Variances / Reversible',
      count:
        (summary['amount_diff'] || 0) +
        (summary['missing_in_books'] || 0) +
        (summary['tax_type'] || 0),
      color: '#d97706',
    },
    { label: 'Missing in GSTR-2B', count: summary['missing_in_2b'] || 0, color: '#dc2626' },
    { label: 'Ineligible / Blocked', count: summary['itc_unavailable'] || 0, color: '#7c3aed' },
  ].filter((g) => g.count > 0);

  container.innerHTML = groups
    .map((g) => {
      const pct = ((g.count / total) * 100).toFixed(1);
      return `<div class="ratio-bar-segment" style="width:${pct}%;background:${g.color};" title="${escapeHtml(g.label)}: ${g.count} (${pct}%)"></div>`;
    })
    .join('');

  legend.innerHTML = groups
    .map((g) => {
      const pct = Math.round((g.count / total) * 100);
      return `
      <div class="legend-item">
        <span class="legend-color" style="background:${g.color};"></span>
        <span class="legend-text">${escapeHtml(g.label)}: <strong>${g.count} (${pct}%)</strong></span>
      </div>
    `;
    })
    .join('');
}

function renderTable4(draft3b) {
  const tbody = document.getElementById('table4-body');
  if (!draft3b) {
    tbody.innerHTML = '<tr><td colspan="6" class="text-center text-muted">No draft generated</td></tr>';
    return;
  }

  const rows = [
    { key: 'a5_all_other_itc', data: draft3b.a5_all_other_itc },
    { key: 'b1_permanent_reversals', data: draft3b.b1_permanent_reversals },
    { key: 'b2_temporary_reversals', data: draft3b.b2_temporary_reversals },
    { key: 'c_net_itc', data: draft3b.c_net_itc, highlight: true },
    { key: 'd1_reclaimed', data: draft3b.d1_reclaimed },
    { key: 'd2_ineligible', data: draft3b.d2_ineligible },
  ];

  tbody.innerHTML = rows
    .map(({ data, highlight }) => {
      if (!data) return '';
      const tax = data.tax || {};
      const refsId = `refs-${data.row_key.replace(/[^a-zA-Z0-9]/g, '_')}`;
      const refsList = (data.invoice_refs || []).map((r) => escapeHtml(r)).join(', ');

      return `
        <tr class="${highlight ? 'table4-net-row' : ''}">
          <td>
            <strong>${escapeHtml(data.row_key)}</strong> - ${escapeHtml(data.description)}
            ${
              data.invoice_refs && data.invoice_refs.length > 0
                ? `<br><button type="button" class="text-link refs-toggle" data-target="${refsId}">View ${data.invoice_count} invoice refs ${ICONS.chevronDown}</button>
                   <div id="${refsId}" class="invoice-refs-collapsible hidden font-mono">${refsList}</div>`
                : ''
            }
          </td>
          <td class="font-mono text-right">&#8377; ${formatRupees(tax.igst)}</td>
          <td class="font-mono text-right">&#8377; ${formatRupees(tax.cgst)}</td>
          <td class="font-mono text-right">&#8377; ${formatRupees(tax.sgst)}</td>
          <td class="font-mono text-right font-bold">&#8377; ${formatRupees(tax.total)}</td>
          <td class="text-center">${data.invoice_count}</td>
        </tr>
      `;
    })
    .join('');

  tbody.querySelectorAll('.refs-toggle').forEach((btn) => {
    btn.addEventListener('click', () => {
      const targetId = btn.getAttribute('data-target');
      const targetEl = document.getElementById(targetId);
      if (targetEl) targetEl.classList.toggle('hidden');
    });
  });
}

function renderInvoicesTable(results, explanations) {
  const tbody = document.getElementById('invoices-table-body');
  const searchInput = document.getElementById('recon-search');
  const filterSelect = document.getElementById('recon-filter-label');

  function filterAndDisplay() {
    const q = searchInput.value.toLowerCase().trim();
    const selectedLabel = filterSelect.value;

    const filtered = results.filter((inv) => {
      const matchSearch =
        !q ||
        inv.supplier_gstin.toLowerCase().includes(q) ||
        inv.invoice_no.toLowerCase().includes(q);
      const matchLabel = !selectedLabel || inv.label === selectedLabel;
      return matchSearch && matchLabel;
    });

    if (filtered.length === 0) {
      tbody.innerHTML = '<tr><td colspan="6" class="text-center text-muted">No invoices found matching criteria</td></tr>';
      return;
    }

    tbody.innerHTML = filtered
      .slice(0, 100) // render top 100 for responsive responsiveness
      .map((inv, idx) => {
        const exp = explanations[inv.label] || {};
        const diffsStr = Object.entries(inv.details || {})
          .map(([k, v]) => `${k}: ${v}`)
          .join(', ');

        return `
          <tr>
            <td>
              <span class="badge ${inv.label === 'matched' ? 'badge-success' : 'badge-warning'}">
                ${escapeHtml(exp.title || inv.label)}
              </span>
            </td>
            <td class="font-mono">${escapeHtml(inv.supplier_gstin)}</td>
            <td class="font-mono">${escapeHtml(inv.invoice_no)}</td>
            <td class="font-mono text-right">&#8377; ${formatRupees(inv.total_tax)}</td>
            <td class="text-muted text-sm">${escapeHtml(diffsStr || 'No variance')}</td>
            <td>
              <button type="button" class="btn btn-secondary btn-sm inspect-inv-btn" data-index="${idx}">
                Inspect
              </button>
            </td>
          </tr>
        `;
      })
      .join('');

    tbody.querySelectorAll('.inspect-inv-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const idx = parseInt(btn.getAttribute('data-index'), 10);
        showInvoiceExplanation(filtered[idx], explanations);
      });
    });
  }

  searchInput.addEventListener('input', filterAndDisplay);
  filterSelect.addEventListener('change', filterAndDisplay);
  filterAndDisplay();
}

function showInvoiceExplanation(inv, explanations) {
  const exp = explanations[inv.label] || {};
  const diffsHtml = Object.entries(inv.details || {})
    .map(
      ([k, v]) => `
      <div class="diff-row">
        <span class="diff-key">${escapeHtml(k)}:</span>
        <span class="diff-val">${escapeHtml(v)}</span>
      </div>
    `
    )
    .join('');

  const html = `
    <div class="drawer-explanation">
      <div class="explanation-hero">
        <span class="badge ${inv.label === 'matched' ? 'badge-success' : 'badge-warning'}">${escapeHtml(exp.title || inv.label)}</span>
        <h4 class="hero-title">Invoice ${escapeHtml(inv.invoice_no)}</h4>
        <span class="hero-subtitle">Supplier: ${escapeHtml(inv.supplier_gstin)}</span>
      </div>

      <div class="exp-block">
        <h5 class="exp-heading">Compliance Explanation</h5>
        <p class="exp-text">${escapeHtml(exp.explanation || 'No rule details available.')}</p>
      </div>

      <div class="exp-block">
        <h5 class="exp-heading">Required Taxpayer Action</h5>
        <div class="action-box">${escapeHtml(exp.action || 'Claim credit in current period.')}</div>
      </div>

      <div class="exp-block">
        <h5 class="exp-heading">Auditor Review Decision</h5>
        <div style="display: flex; flex-direction: column; gap: 8px; margin-top: 8px;">
          <select id="review-action-select" class="dropdown-input" style="padding: 6px 10px; border-radius: 4px; border: 1px solid var(--border); background: var(--bg-main); color: var(--text-main); font-size: 0.85rem;">
            <option value="APPROVE_CLAIM">Approve ITC Claim (Table 4(A)(5))</option>
            <option value="REVERSE_4B2">Temporary Reversal (Table 4(B)(2) - Pending Delivery)</option>
            <option value="HOLD_DELIVERY">Hold Payment (Disputed / Variance)</option>
            <option value="DISPUTE_VENDOR">Raise Discrepancy Notice to Vendor</option>
            <option value="CONFIRM_SECTION_17_5">Confirm Ineligible (Section 17(5))</option>
          </select>
          <input type="text" id="review-action-reason" placeholder="Auditor rationale / justification..." style="padding: 6px 10px; border-radius: 4px; border: 1px solid var(--border); background: var(--bg-main); color: var(--text-main); font-size: 0.85rem;">
          <div style="display: flex; align-items: center; gap: 10px;">
            <button type="button" id="btn-submit-review-action" class="btn btn-primary btn-sm">Record Action</button>
            <span id="review-action-status" style="font-size: 0.75rem; color: var(--text-muted);"></span>
          </div>
        </div>
      </div>

      <div class="exp-grid-meta">
        <div>
          <span class="meta-label">GSTR-3B Table 4 Row</span>
          <span class="meta-value font-mono">${escapeHtml(exp.gstr3b_row || '4(A)(5)')}</span>
        </div>
        <div>
          <span class="meta-label">Statutory Citation</span>
          <span class="meta-value">${escapeHtml(exp.citation || 'Section 16(2)')}</span>
        </div>
      </div>

      ${
        diffsHtml
          ? `
        <div class="exp-block">
          <h5 class="exp-heading">Calculated Variances</h5>
          <div class="diffs-container">${diffsHtml}</div>
        </div>
      `
          : ''
      }
    </div>
  `;

  openDrawer(inv.invoice_no, 'RECONCILIATION AUDIT', html);

  const btnReview = document.getElementById('btn-submit-review-action');
  if (btnReview) {
    btnReview.addEventListener('click', async () => {
      const action = document.getElementById('review-action-select').value;
      const rationale =
        document.getElementById('review-action-reason').value.trim() ||
        'Auditor decision recorded in workspace';
      const statusEl = document.getElementById('review-action-status');
      btnReview.disabled = true;
      if (statusEl) statusEl.textContent = 'Saving decision...';

      try {
        const payload = {
          recipient_gstin: inv.recipient_gstin || '29TESTG1234F1Z5',
          return_period: inv.return_period || '2026-04',
          supplier_gstin: inv.supplier_gstin,
          invoice_number: inv.invoice_no,
          action: action,
          rationale: rationale,
          taxable_value: String(inv.taxable_value || '0.00'),
          tax_amount: String(inv.total_tax || '0.00'),
        };

        const res = await fetch('/api/v1/reconcile/review-actions', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-User-Role': 'auditor',
            'X-User-Name': 'auditor@enterprise.local',
          },
          body: JSON.stringify(payload),
        });

        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || `HTTP ${res.status}`);
        }
        showToast(`Review action [${action}] recorded.`);
        if (statusEl) statusEl.textContent = `Action saved: ${action}`;
      } catch (err) {
        if (statusEl) statusEl.textContent = `Error: ${err.message}`;
        alert(`Failed to save review action: ${err.message}`);
      } finally {
        btnReview.disabled = false;
      }
    });
  }
}

// ==========================================
// 6. Tab 3: Check Invoice
// ==========================================

const invForm = document.getElementById('check-invoice-form');
const invSupplierGstin = document.getElementById('inv-supplier-gstin');
const invInvoiceNo = document.getElementById('inv-invoice-no');
const invInvoiceDate = document.getElementById('inv-invoice-date');
const invPos = document.getElementById('inv-pos');
const invTaxableVal = document.getElementById('inv-taxable-val');
const invCgst = document.getElementById('inv-cgst');
const invSgst = document.getElementById('inv-sgst');
const invIgst = document.getElementById('inv-igst');
const invTotal = document.getElementById('inv-total');

const checkResultsContainer = document.getElementById('check-invoice-results');
const checkStatusBanner = document.getElementById('check-status-banner');
const checkRulesList = document.getElementById('check-rules-list');
const checkDisclaimer = document.getElementById('check-disclaimer');
const checkErrorEl = document.getElementById('check-invoice-error');

// PDF Invoice Dropzone & Auto-Extraction
const dzPdf = document.getElementById('dz-pdf-invoice');
const inputPdf = document.getElementById('input-pdf-invoice');
const fileLabelPdf = document.getElementById('file-label-pdf');

if (dzPdf && inputPdf) {
  dzPdf.addEventListener('click', () => inputPdf.click());
  dzPdf.addEventListener('dragover', (e) => {
    e.preventDefault();
    dzPdf.classList.add('dragover');
  });
  dzPdf.addEventListener('dragleave', () => dzPdf.classList.remove('dragover'));
  dzPdf.addEventListener('drop', (e) => {
    e.preventDefault();
    dzPdf.classList.remove('dragover');
    if (e.dataTransfer.files.length) {
      handlePdfUpload(e.dataTransfer.files[0]);
    }
  });
  inputPdf.addEventListener('change', () => {
    if (inputPdf.files.length) {
      handlePdfUpload(inputPdf.files[0]);
    }
  });
}

async function handlePdfUpload(file) {
  if (!file.name.toLowerCase().endsWith('.pdf')) {
    checkErrorEl.textContent = 'Please select a valid PDF file.';
    checkErrorEl.classList.remove('hidden');
    return;
  }
  if (fileLabelPdf) fileLabelPdf.textContent = `Analyzing ${file.name}...`;
  checkErrorEl.classList.add('hidden');

  const formData = new FormData();
  formData.append('invoice_file', file);

  try {
    const res = await fetch('/check-invoice/upload', {
      method: 'POST',
      body: formData,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    const data = await res.json();
    if (fileLabelPdf) fileLabelPdf.textContent = `Extracted: ${file.name}`;

    // Auto-fill form fields with extracted statutory invoice data
    if (data.extracted_invoice) {
      const ext = data.extracted_invoice;
      if (ext.supplier_gstin) invSupplierGstin.value = ext.supplier_gstin;
      if (ext.invoice_no) invInvoiceNo.value = ext.invoice_no;
      if (ext.invoice_date) invInvoiceDate.value = ext.invoice_date;
      if (ext.place_of_supply) invPos.value = ext.place_of_supply;
      if (ext.taxable_value) invTaxableVal.value = ext.taxable_value;
      if (ext.cgst) invCgst.value = ext.cgst;
      if (ext.sgst) invSgst.value = ext.sgst;
      if (ext.igst) invIgst.value = ext.igst;
      if (ext.invoice_total) invTotal.value = ext.invoice_total;
    }

    renderInvoiceChecks(data);
    checkResultsContainer.classList.remove('hidden');
  } catch (err) {
    if (fileLabelPdf) {
      fileLabelPdf.textContent = 'Drop PDF here to auto-extract statutory fields & validate';
    }
    checkErrorEl.textContent = `PDF Upload & Extraction error: ${err.message}`;
    checkErrorEl.classList.remove('hidden');
  }
}

// Valid Sample button
document.getElementById('btn-load-valid-inv').addEventListener('click', () => {
  invSupplierGstin.value = '27AAPFU0939F1ZV';
  invInvoiceNo.value = 'INV-2024-001';
  invInvoiceDate.value = '2024-10-15';
  invPos.value = '27';
  invTaxableVal.value = '100000.00';
  invCgst.value = '9000.00';
  invSgst.value = '9000.00';
  invIgst.value = '0.00';
  invTotal.value = '118000.00';
  showToast('Loaded valid invoice sample');
});

// Invalid Sample button (Wrong check character + arithmetic mismatch)
document.getElementById('btn-load-invalid-inv').addEventListener('click', () => {
  invSupplierGstin.value = '27AAPFU0939F1ZA'; // Invalid check digit
  invInvoiceNo.value = 'INV-2024-002';
  invInvoiceDate.value = '2024-10-15';
  invPos.value = '27';
  invTaxableVal.value = '100000.00';
  invCgst.value = '9000.00';
  invSgst.value = '9000.00';
  invIgst.value = '0.00';
  invTotal.value = '115000.00'; // Arithmetic mismatch: 100k + 18k != 115k
  showToast('Loaded invalid invoice sample');
});

invForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  checkErrorEl.classList.add('hidden');
  const submitBtn = document.getElementById('inv-submit');
  submitBtn.disabled = true;

  const payload = {
    supplier_gstin: invSupplierGstin.value.trim(),
    invoice_no: invInvoiceNo.value.trim(),
    invoice_date: invInvoiceDate.value,
    place_of_supply: invPos.value.trim(),
    taxable_value: parseFloat(invTaxableVal.value || 0),
    cgst: parseFloat(invCgst.value || 0),
    sgst: parseFloat(invSgst.value || 0),
    igst: parseFloat(invIgst.value || 0),
    invoice_total: parseFloat(invTotal.value || 0),
  };

  try {
    const res = await fetch('/check-invoice', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(
        (err.detail && (typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail))) ||
          `HTTP ${res.status}`
      );
    }

    const data = await res.json();
    renderInvoiceChecks(data);
    checkResultsContainer.classList.remove('hidden');
  } catch (err) {
    checkErrorEl.textContent = `Validation call error: ${err.message}`;
    checkErrorEl.classList.remove('hidden');
  } finally {
    submitBtn.disabled = false;
  }
});

function renderInvoiceChecks(data) {
  // 1. Status banner (SVG icons, no emojis)
  if (data.ok) {
    checkStatusBanner.className = 'status-banner banner-success';
    checkStatusBanner.innerHTML = `
      <div class="banner-title-group">
        ${ICONS.check}
        <h4 class="banner-heading">All Invoice Validations Passed</h4>
      </div>
      <p class="banner-desc">Invoice passes the implemented GSTIN format, check-character and arithmetic checks. Not a statutory certification; tax rates are not checked.</p>
    `;
  } else {
    checkStatusBanner.className = 'status-banner banner-error';
    checkStatusBanner.innerHTML = `
      <div class="banner-title-group">
        ${ICONS.cross}
        <h4 class="banner-heading">Invoice Validation Discrepancies</h4>
      </div>
      <p class="banner-desc">One or more statutory invoice rules failed verification. Review details below.</p>
    `;
  }

  // 2. Rules list
  checkRulesList.innerHTML = (data.checks || [])
    .map((c) => {
      const icon = c.ok ? ICONS.check : ICONS.cross;
      const statusClass = c.ok ? 'rule-passed' : 'rule-failed';

      return `
        <div class="rule-item ${statusClass}">
          <div class="rule-icon-box">${icon}</div>
          <div class="rule-details">
            <div class="rule-header">
              <span class="rule-name">${escapeHtml(c.rule.replace(/_/g, ' ').toUpperCase())}</span>
              ${
                !c.verified
                  ? `<span class="badge badge-warning" title="Rule logic marked unverified against CBIC law">Unverified Rule</span>`
                  : ''
              }
            </div>
            <div class="rule-msg">${escapeHtml(c.message)}</div>
          </div>
        </div>
      `;
    })
    .join('');

  // 3. Disclaimer
  checkDisclaimer.textContent = data.disclaimer || 'Format and arithmetic checks only, not tax advice.';
}

// ==========================================
// 7. Tab 5: AIS & Form 26AS Cross-Reconciliation
// ==========================================

const dzSales = document.getElementById('dz-sales');
const dzAis = document.getElementById('dz-ais');
const inputSales = document.getElementById('input-sales');
const inputAis = document.getElementById('input-ais');
const fileLabelSales = document.getElementById('file-label-sales');
const fileLabelAis = document.getElementById('file-label-ais');
const aisForm = document.getElementById('ais-recon-form');
const aisErrorEl = document.getElementById('ais-error');
const aisResultsContainer = document.getElementById('ais-results-container');
const btnLoadDemoAis = document.getElementById('load-sample-ais');

if (dzSales && inputSales) {
  dzSales.addEventListener('click', () => inputSales.click());
  inputSales.addEventListener('change', () => {
    if (inputSales.files.length) handleAisFileSelection(inputSales.files[0], 'sales');
  });
}

if (dzAis && inputAis) {
  dzAis.addEventListener('click', () => inputAis.click());
  inputAis.addEventListener('change', () => {
    if (inputAis.files.length) handleAisFileSelection(inputAis.files[0], 'ais');
  });
}

[dzSales, dzAis].forEach((zone) => {
  if (!zone) return;
  ['dragenter', 'dragover'].forEach((evt) => {
    zone.addEventListener(evt, (e) => {
      e.preventDefault();
      zone.classList.add('dragover');
    });
  });
  ['dragleave', 'drop'].forEach((evt) => {
    zone.addEventListener(evt, (e) => {
      e.preventDefault();
      zone.classList.remove('dragover');
    });
  });
});

if (dzSales) {
  dzSales.addEventListener('drop', (e) => {
    if (e.dataTransfer.files.length) handleAisFileSelection(e.dataTransfer.files[0], 'sales');
  });
}

if (dzAis) {
  dzAis.addEventListener('drop', (e) => {
    if (e.dataTransfer.files.length) handleAisFileSelection(e.dataTransfer.files[0], 'ais');
  });
}

function handleAisFileSelection(file, target) {
  const sizeKb = (file.size / 1024).toFixed(1);
  if (target === 'sales') {
    state.salesFile = file;
    if (fileLabelSales) fileLabelSales.textContent = `${file.name} (${sizeKb} KB)`;
    if (dzSales) dzSales.classList.add('file-selected');
  } else {
    state.aisFile = file;
    if (fileLabelAis) fileLabelAis.textContent = `${file.name} (${sizeKb} KB)`;
    if (dzAis) dzAis.classList.add('file-selected');
  }
}

const DEMO_SALES_CSV = `row_id,supplier_gstin,supplier_name,invoice_no,invoice_date,taxable_value,igst,cgst,sgst,books_period
S0001,29AAACB1234F1Z5,Mega Corporation Ltd,INV/S/01,2026-05-10,5000000.00,900000.00,0.00,0.00,2026-05
S0002,27AABCT9988C1Z2,Apex Trading Co,INV/S/02,2026-05-15,3000000.00,540000.00,0.00,0.00,2026-05
S0003,33AAACD5544R1Z8,Zenith Tech Systems,INV/S/03,2026-05-20,1500000.00,270000.00,0.00,0.00,2026-05`;

const DEMO_AIS_JSON = JSON.stringify([
  {
    deductorPan: 'AAACB1234F',
    deductorName: 'Mega Corporation Ltd',
    section: '194Q',
    date: '2026-05-10',
    grossAmount: '5000000.00',
    tdsDeposited: '5000.00',
    period: 'Q1',
  },
  {
    deductorPan: 'AABCT9988C',
    deductorName: 'Apex Trading Co',
    section: '194Q',
    date: '2026-05-15',
    grossAmount: '4500000.00',
    tdsDeposited: '4500.00',
    period: 'Q1',
  },
  {
    deductorPan: 'AAACX9999K',
    deductorName: 'Unreported Buyer Pvt Ltd',
    section: '194C',
    date: '2026-05-25',
    grossAmount: '1200000.00',
    tdsDeposited: '24000.00',
    period: 'Q1',
  },
]);

if (btnLoadDemoAis) {
  btnLoadDemoAis.addEventListener('click', () => {
    const blobSales = new Blob([DEMO_SALES_CSV], { type: 'text/csv' });
    const blobAis = new Blob([DEMO_AIS_JSON], { type: 'application/json' });

    const fileS = new File([blobSales], 'sample_sales_register.csv', { type: 'text/csv' });
    const fileA = new File([blobAis], 'sample_ais_portal_export.json', {
      type: 'application/json',
    });

    handleAisFileSelection(fileS, 'sales');
    handleAisFileSelection(fileA, 'ais');
    showToast('Loaded demo GST Sales Register and AIS JSON');
  });
}

if (aisForm) {
  aisForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!state.salesFile || !state.aisFile) {
      if (aisErrorEl) {
        aisErrorEl.textContent = 'Please select both GST Sales Register and AIS files.';
        aisErrorEl.classList.remove('hidden');
      }
      return;
    }

    if (aisErrorEl) aisErrorEl.classList.add('hidden');
    const tol = document.getElementById('ais-tolerance').value || '100.00';
    const submitBtn = document.getElementById('ais-submit');
    if (submitBtn) submitBtn.disabled = true;

    const formData = new FormData();
    formData.append('gst_sales_register', state.salesFile);
    formData.append('ais_statement', state.aisFile);

    try {
      showToast('Running Form 26AS / AIS Cross-Reconciliation...');
      const res = await fetch(`/api/v1/compliance/ais-cross-recon?tolerance=${encodeURIComponent(tol)}`, {
        method: 'POST',
        body: formData,
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Server returned HTTP ${res.status}`);
      }

      const data = await res.json();
      renderAisReconciliation(data);
      if (aisResultsContainer) aisResultsContainer.classList.remove('hidden');
    } catch (err) {
      if (aisErrorEl) {
        aisErrorEl.textContent = `AIS Reconciliation Error: ${err.message}`;
        aisErrorEl.classList.remove('hidden');
      }
    } finally {
      if (submitBtn) submitBtn.disabled = false;
    }
  });
}

function renderAisReconciliation(data) {
  const cardsEl = document.getElementById('ais-metric-cards');
  const tbody = document.getElementById('ais-schedule-body');

  if (cardsEl) {
    cardsEl.innerHTML = `
      <div class="summary-card">
        <div class="summary-card-top">
          <span class="summary-label">Total GST Sales</span>
          <span class="badge badge-success">${data.total_customers_analyzed} Customers</span>
        </div>
        <div class="summary-tax">&#8377; ${formatRupees(data.total_gst_turnover)}</div>
        <div class="summary-sub">Reported Outward Supplies</div>
      </div>

      <div class="summary-card">
        <div class="summary-card-top">
          <span class="summary-label">Total AIS Turnover</span>
          <span class="badge badge-indigo">Form 26AS / AIS</span>
        </div>
        <div class="summary-tax">&#8377; ${formatRupees(data.total_ais_turnover)}</div>
        <div class="summary-sub">Captured by Income Tax Dept</div>
      </div>

      <div class="summary-card">
        <div class="summary-card-top">
          <span class="summary-label">Net Variance</span>
          <span class="badge ${parseFloat(data.net_variance) >= 0 ? 'badge-success' : 'badge-warning'}">
            ${parseFloat(data.net_variance) >= 0 ? 'Surplus' : 'Deficit'}
          </span>
        </div>
        <div class="summary-tax">&#8377; ${formatRupees(data.net_variance)}</div>
        <div class="summary-sub">GST vs Income Tax Difference</div>
      </div>

      <div class="summary-card" style="border-left: 4px solid #dc2626;">
        <div class="summary-card-top">
          <span class="summary-label" style="color: #dc2626;">High-Risk Exposure</span>
          <span class="badge badge-danger">Notice Risk</span>
        </div>
        <div class="summary-tax" style="color: #dc2626;">&#8377; ${formatRupees(data.high_risk_unreported_gst_exposure)}</div>
        <div class="summary-sub">Potential DRC-01B Scrutiny Trigger</div>
      </div>
    `;
  }

  if (tbody) {
    if (!data.schedules || data.schedules.length === 0) {
      tbody.innerHTML = '<tr><td colspan="7" class="text-center text-muted">No customer schedules generated</td></tr>';
      return;
    }

    tbody.innerHTML = data.schedules
      .map((s) => {
        const riskBadge =
          s.audit_risk_level === 'HIGH_NOTICE_RISK'
            ? 'badge-danger'
            : s.audit_risk_level === 'SAFE'
              ? 'badge-success'
              : 'badge-warning';

        return `
          <tr>
            <td class="font-mono"><strong>${escapeHtml(s.customer_pan)}</strong></td>
            <td>${escapeHtml(s.customer_name)}</td>
            <td class="font-mono" style="text-align: right;">&#8377; ${formatRupees(s.gst_taxable_turnover)}</td>
            <td class="font-mono" style="text-align: right;">&#8377; ${formatRupees(s.ais_reported_turnover)}</td>
            <td class="font-mono" style="text-align: right; font-weight: bold; color: ${parseFloat(s.variance_amount) < 0 ? '#dc2626' : 'inherit'};">
              &#8377; ${formatRupees(s.variance_amount)}
            </td>
            <td>
              <span class="badge ${riskBadge}">${escapeHtml(s.audit_risk_level.replace(/_/g, ' '))}</span>
            </td>
            <td class="text-sm">
              <div>${escapeHtml(s.statutory_explanation)}</div>
              <div class="text-muted" style="margin-top: 4px;"><em>Action: ${escapeHtml(s.recommended_action)}</em></div>
            </td>
          </tr>
        `;
      })
      .join('');
  }
}
