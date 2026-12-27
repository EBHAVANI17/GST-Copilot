/* Page banner: shows a title, a line of help and a picture for whichever tab is open.
   Watches the tab panes, so it follows tab clicks, links that jump between tabs and the
   workspace opening after sign-in. */
(function () {
  'use strict';

  const PAGES = {
    'tab-dashboard': { eyebrow: '', title: '', sub: 'Your practice at a glance: open work, upcoming due dates and notices awaiting reply.', img: 'photo-team-desk.jpg' },
    'tab-tasks': { eyebrow: 'Practice management', title: 'Compliance tasks', sub: 'Every return, reply and reconciliation, with a named owner, a status and a statutory due date.', img: 'photo-tasks.jpg' },
    'tab-clients': { eyebrow: 'Client portfolio', title: 'Clients', sub: 'GSTIN, registration type, filing frequency, assigned team and open engagements for each client.', img: 'photo-professional.jpg' },
    'tab-notices': { eyebrow: 'Notice management', title: 'Department notices', sub: 'Record each notice, extract the reply deadline, provisions invoked and amount, and prepare a reply for review.', img: 'photo-notices.jpg' },
    'tab-ask': { eyebrow: 'Legal research', title: 'GST law research', sub: 'Answers drawn from the CGST Act, Rules, notifications and circulars, with the source provision cited.', img: 'photo-law.jpg' },
    'tab-reconcile': { eyebrow: 'Input tax credit', title: 'ITC reconciliation', sub: 'Match the purchase register with GSTR-2B and review each mismatch with its reason and credit at risk.', img: 'photo-reconcile.jpg' },
    'tab-returns': { eyebrow: 'Return preparation', title: 'GSTR-1 and GSTR-3B', sub: 'Prepare GSTR-1 tables and the GSTR-3B summary from the sales register, ready for partner review.', img: 'photo-returns.jpg' },
    'tab-invoice': { eyebrow: 'Pre-booking review', title: 'Invoice validation', sub: 'Verify GSTIN, tax computation, place of supply and applicable rate before the invoice is booked.', img: 'photo-invoice.jpg' },
    'tab-team': { eyebrow: 'Firm administration', title: 'Team and access', sub: 'Manage users, assign roles and control which clients each staff member can access.', img: 'photo-signin.jpg' },
    'tab-activity': { eyebrow: 'Governance', title: 'Audit trail', sub: 'A complete, time-stamped record of actions taken across the firm.', img: 'photo-team-quote.jpg' },
    'tab-support': { eyebrow: 'Help and support', title: 'Support', sub: 'Ask the GST Copilot team for help and follow every conversation in one place.', img: 'photo-team-quote.jpg' },
    'tab-platform': { eyebrow: 'Platform administration', title: 'Platform', sub: 'Firms, subscription plans and seat usage across this installation.', img: 'photo-platform.jpg' },
  };

  const el = (id) => document.getElementById(id);
  const banner = el('page-banner');
  if (!banner) return;

  function greeting() {
    const hour = new Date().getHours();
    const part = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
    const me = window.gstcWs && window.gstcWs.ws && window.gstcWs.ws.me;
    const first = me && me.user && me.user.full_name ? me.user.full_name.split(' ')[0] : '';
    return first ? `${part}, ${first}` : part;
  }

  function render() {
    const pane = document.querySelector('.tab-pane.active');
    const page = pane && PAGES[pane.id];
    banner.classList.toggle('hidden', !page);
    if (!page) return;
    const isDash = pane.id === 'tab-dashboard';
    const me = window.gstcWs && window.gstcWs.ws && window.gstcWs.ws.me;
    el('pb-eyebrow').textContent = isDash
      ? new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long' })
      : page.eyebrow;
    el('pb-title').textContent = isDash ? greeting() : page.title;
    el('pb-sub').textContent = isDash && me && me.org ? `${me.org.name}: open work, upcoming due dates and notices awaiting reply.` : page.sub;
    const src = `/ui/img/${page.img}`;
    const img = el('pb-img');
    if (img.getAttribute('src') !== src) img.setAttribute('src', src);
    banner.dataset.page = pane.id;
  }

  const content = document.querySelector('.app-content');
  if (content) {
    new MutationObserver(render).observe(content, { subtree: true, attributes: true, attributeFilter: ['class'] });
  }
  render();
})();
