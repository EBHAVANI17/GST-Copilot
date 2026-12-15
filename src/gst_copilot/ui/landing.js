/* Landing page: mobile menu, header shadow on scroll, and "Open workspace" for people
   already signed in (the app keeps a flag in localStorage; the session is a cookie). */
(function () {
  'use strict';
  const signedIn = (() => { try { return localStorage.getItem('gstc_token') === '1'; } catch (_) { return false; } })();
  document.querySelectorAll('[data-signed-in]').forEach((el) => el.classList.toggle('hidden', !signedIn));
  document.querySelectorAll('[data-signed-out]').forEach((el) => el.classList.toggle('hidden', signedIn));

  const nav = document.querySelector('.nav');
  const onScroll = () => nav.classList.toggle('scrolled', window.scrollY > 8);
  window.addEventListener('scroll', onScroll, { passive: true });
  onScroll();

  const toggle = document.querySelector('.nav-toggle');
  const menu = document.getElementById('mobile-menu');
  toggle.addEventListener('click', () => {
    const open = menu.classList.toggle('hidden') === false;
    toggle.setAttribute('aria-expanded', String(open));
  });
  menu.querySelectorAll('a').forEach((a) => a.addEventListener('click', () => {
    menu.classList.add('hidden');
    toggle.setAttribute('aria-expanded', 'false');
  }));
})();
