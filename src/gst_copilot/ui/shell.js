/* App shell (workspace redesign): collapse the sidebar to icons (remembered per
   browser, Ctrl+B), slide it in on phones, shadow the top bar once the page scrolls,
   replay the banner's entrance when the section changes, and ripple buttons. */
(function () {
  'use strict';
  const KEY = 'gstc.sidebar';
  const shell = document.querySelector('.app-layout.shell');
  if (!shell) return;
  const sidebar = document.getElementById('app-sidebar');
  const scrim = document.getElementById('sidebar-scrim');
  const toggle = document.getElementById('sidebar-toggle');
  const openBtn = document.getElementById('sidebar-open');
  const closeBtn = document.getElementById('sidebar-close');
  const phone = window.matchMedia('(max-width: 1023px)');
  const calm = window.matchMedia('(prefers-reduced-motion: reduce)');

  function setMini(mini, remember) {
    shell.classList.toggle('sb-mini', mini);
    toggle.setAttribute('aria-expanded', String(!mini));
    toggle.setAttribute('aria-label', mini ? 'Expand sidebar' : 'Collapse sidebar');
    toggle.title = `${mini ? 'Expand' : 'Collapse'} sidebar (Ctrl+B)`;
    toggle.querySelector('span').textContent = mini ? 'Expand' : 'Collapse';
    if (remember) {
      try { localStorage.setItem(KEY, mini ? 'mini' : 'full'); } catch (_) { /* private mode */ }
    }
  }
  let saved = null;
  try { saved = localStorage.getItem(KEY); } catch (_) { saved = null; }
  setMini(saved === 'mini', false);
  toggle.addEventListener('click', () => setMini(!shell.classList.contains('sb-mini'), true));

  // Phones and tablets: the sidebar is a drawer over the page.
  function openMobile() {
    shell.classList.add('sb-open-m');
    scrim.hidden = false;
    requestAnimationFrame(() => scrim.classList.add('show'));
    openBtn.setAttribute('aria-expanded', 'true');
    const first = sidebar.querySelector('.nav-tab.active') || sidebar.querySelector('.nav-tab:not(.hidden)');
    if (first) first.focus({ preventScroll: true });
  }
  function closeMobile() {
    if (!shell.classList.contains('sb-open-m')) return;
    shell.classList.remove('sb-open-m');
    scrim.classList.remove('show');
    openBtn.setAttribute('aria-expanded', 'false');
    setTimeout(() => { scrim.hidden = true; }, 280);
  }
  openBtn.addEventListener('click', openMobile);
  closeBtn.addEventListener('click', closeMobile);
  scrim.addEventListener('click', closeMobile);
  sidebar.addEventListener('click', (e) => {
    if (phone.matches && e.target.closest('.nav-tab')) closeMobile();
  });
  phone.addEventListener('change', () => { if (!phone.matches) closeMobile(); });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeMobile();
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'b') {
      const tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || e.target.isContentEditable) return;
      e.preventDefault();
      if (phone.matches) {
        if (shell.classList.contains('sb-open-m')) closeMobile(); else openMobile();
      } else setMini(!shell.classList.contains('sb-mini'), true);
    }
  });

  // The top bar gets a hairline and shadow once the page has scrolled.
  const header = document.querySelector('.app-header');
  const onScroll = () => header && header.classList.toggle('scrolled', window.scrollY > 4);
  window.addEventListener('scroll', onScroll, { passive: true });
  onScroll();

  // Replay the banner's entrance when the section changes.
  const banner = document.getElementById('page-banner');
  if (banner) {
    const replay = () => {
      banner.classList.remove('pb-enter');
      void banner.offsetWidth; // restart the animation
      banner.classList.add('pb-enter');
    };
    new MutationObserver(replay).observe(banner, { attributes: true, attributeFilter: ['data-page'] });
    replay();
  }

  // A ripple from where the button was pressed.
  document.addEventListener('pointerdown', (e) => {
    if (calm.matches || e.button !== 0) return;
    const btn = e.target.closest('.btn');
    if (!btn || btn.disabled) return;
    const box = btn.getBoundingClientRect();
    const dot = document.createElement('span');
    dot.className = 'ripple';
    dot.style.left = `${e.clientX - box.left}px`;
    dot.style.top = `${e.clientY - box.top}px`;
    btn.appendChild(dot);
    dot.addEventListener('animationend', () => dot.parentNode && dot.parentNode.removeChild(dot));
  });
}());
