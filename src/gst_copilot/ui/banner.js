/* Page banner: shows a title, a line of help and a picture for whichever tab is open.
   Watches the tab panes, so it follows tab clicks, links that jump between tabs and the
   workspace opening after sign-in. */
(function () {
  'use strict';

  const PAGES = {
    'tab-dashboard': { eyebrow: '', title: '', sub: 'Here is what needs your firm\'s attention.', img: 'photo-team-desk.jpg' },
    'tab-tasks': { eyebrow: 'Your work', title: 'Compliance tasks', sub: 'Every return and reply, assigned to someone and tracked to its due date.', img: 'feat-calendar.svg' },
    'tab-clients': { eyebrow: 'Portfolio', title: 'Clients', sub: 'Each client\'s GSTIN, filing frequency, team and open work in one place.', img: 'photo-professional.jpg' },
    'tab-notices': { eyebrow: 'Notice Desk', title: 'Department notices', sub: 'Upload a notice: the reply date, provisions and amount are read, and a reply is drafted.', img: 'feat-notice.svg' },
    'tab-ask': { eyebrow: 'Research', title: 'Ask the law', sub: 'Plain-English answers from the CGST Act, Rules and circulars, with the section quoted.', img: 'feat-law.svg' },
    'tab-reconcile': { eyebrow: 'Input tax credit', title: 'Reconcile ITC', sub: 'Match the purchase register against GSTR-2B and see every mismatch with its reason.', img: 'feat-itc.svg' },
    'tab-returns': { eyebrow: 'Returns', title: 'Draft GSTR-1 and 3B', sub: 'Turn a sales register into GSTR-1 tables and the 3B summary, ready to review.', img: 'photo-tax-forms.jpg' },
    'tab-invoice': { eyebrow: 'Before you book it', title: 'Check an invoice', sub: 'GSTIN, tax arithmetic, place of supply and rate, checked against your rate list.', img: 'about-ledger.svg' },
    'tab-team': { eyebrow: 'People', title: 'Your team', sub: 'Add employees, set their roles and choose which clients staff can see.', img: 'photo-signin.jpg' },
    'tab-activity': { eyebrow: 'On the record', title: 'Activity trail', sub: 'Who did what, and when, across the firm.', img: 'photo-team-quote.jpg' },
    'tab-platform': { eyebrow: 'Operator', title: 'Platform', sub: 'Firms, plans and seats across this installation.', img: 'quote-band.svg' },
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
    el('pb-sub').textContent = isDash && me && me.org ? `Here is what needs ${me.org.name}'s attention.` : page.sub;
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
