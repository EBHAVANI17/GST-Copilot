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

/* Motion: scroll reveals, count-ups, the hero's live network graphic and a gentle tilt
   on the hero photo. All of it is skipped when the visitor asks for reduced motion. */
(function () {
  'use strict';
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // Scroll cue under the hero
  const hero = document.querySelector('.hero');
  if (hero && !reduce) {
    const cue = document.createElement('span');
    cue.className = 'scroll-cue';
    cue.setAttribute('aria-hidden', 'true');
    hero.appendChild(cue);
  }

  // Count-ups (figures keep their real value in the markup)
  const fmt = new Intl.NumberFormat('en-IN');
  function countUp(el) {
    const end = Number(el.dataset.count);
    if (!end || reduce) return;
    const start = performance.now();
    const dur = 1600;
    const step = (now) => {
      const t = Math.min(1, (now - start) / dur);
      el.textContent = fmt.format(Math.round(end * (1 - Math.pow(1 - t, 3))));
      if (t < 1) requestAnimationFrame(step);
    };
    el.textContent = '0';
    setTimeout(() => requestAnimationFrame(step), 1200);
  }
  document.querySelectorAll('.hero [data-count]').forEach(countUp);

  // Scroll reveals, staggered within each group
  if (!reduce && 'IntersectionObserver' in window) {
    const groups = [
      ['.strip > div', ''], ['.about-media', 'from-left'], ['.about-copy', 'from-right'],
      ['.rule-head', ''], ['.tool', ''], ['.section-head', ''], ['.feature', ''],
      ['.spotlight-copy', 'from-left'], ['.notice-card', 'from-right'], ['.quote blockquote', 'from-left'],
      ['.steps li', ''], ['.security > div', ''], ['.faq details', ''], ['.cta-band', 'zoom'],
    ];
    const io = new IntersectionObserver((entries) => {
      entries.forEach((e) => {
        if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); }
      });
    }, { threshold: 0.12, rootMargin: '0px 0px -40px 0px' });
    groups.forEach(([sel, kind]) => {
      document.querySelectorAll(sel).forEach((el, i) => {
        el.classList.add('reveal');
        if (kind) el.classList.add(kind);
        el.style.setProperty('--d', `${(i % 4) * 0.1}s`);
        io.observe(el);
      });
    });
  }

  if (reduce) return;

  // Tilt the hero photo toward the pointer
  const media = document.querySelector('.hero-media');
  if (media && window.matchMedia('(hover: hover)').matches) {
    media.addEventListener('mousemove', (ev) => {
      const r = media.getBoundingClientRect();
      const x = (ev.clientX - r.left) / r.width - 0.5;
      const y = (ev.clientY - r.top) / r.height - 0.5;
      media.style.transform = `perspective(1200px) rotateY(${x * 6}deg) rotateX(${-y * 6}deg)`;
    });
    media.addEventListener('mouseleave', () => { media.style.transform = ''; });
  }

  // Slow parallax on the quote photo
  const qimg = document.querySelector('.quote img');
  if (qimg) {
    const onScroll = () => {
      const r = qimg.parentElement.getBoundingClientRect();
      if (r.bottom < 0 || r.top > innerHeight) return;
      const p = (r.top + r.height / 2 - innerHeight / 2) / innerHeight;
      qimg.style.transform = `scale(1.12) translateY(${p * -30}px)`;
    };
    addEventListener('scroll', onScroll, { passive: true });
    onScroll();
  }

  // Live network of connected points behind the hero, drifting and reaching for the pointer
  const canvas = document.querySelector('.hero-net');
  if (!canvas || !hero) return;
  const ctx = canvas.getContext('2d');
  let w = 0, h = 0, pts = [], running = true;
  const mouse = { x: -1e4, y: -1e4 };
  function size() {
    const dpr = Math.min(2, devicePixelRatio || 1);
    w = canvas.clientWidth; h = canvas.clientHeight;
    canvas.width = w * dpr; canvas.height = h * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const n = Math.round(Math.min(70, (w * h) / 22000));
    pts = Array.from({ length: n }, () => ({
      x: Math.random() * w, y: Math.random() * h,
      vx: (Math.random() - 0.5) * 0.3, vy: (Math.random() - 0.5) * 0.3,
      r: 1.5 + Math.random() * 2,
    }));
  }
  function frame() {
    if (!running) return;
    ctx.clearRect(0, 0, w, h);
    const link = 140;
    for (const p of pts) {
      p.x += p.vx; p.y += p.vy;
      if (p.x < 0 || p.x > w) p.vx *= -1;
      if (p.y < 0 || p.y > h) p.vy *= -1;
    }
    for (let i = 0; i < pts.length; i++) {
      const a = pts[i];
      for (let j = i + 1; j < pts.length; j++) {
        const b = pts[j];
        const d = Math.hypot(a.x - b.x, a.y - b.y);
        if (d < link) {
          ctx.strokeStyle = `rgba(63,122,54,${0.18 * (1 - d / link)})`;
          ctx.lineWidth = 1;
          ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
        }
      }
      const dm = Math.hypot(a.x - mouse.x, a.y - mouse.y);
      if (dm < 180) {
        ctx.strokeStyle = `rgba(181,122,78,${0.35 * (1 - dm / 180)})`;
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(mouse.x, mouse.y); ctx.stroke();
      }
      ctx.fillStyle = 'rgba(63,122,54,.45)';
      ctx.beginPath(); ctx.arc(a.x, a.y, a.r, 0, Math.PI * 2); ctx.fill();
    }
    requestAnimationFrame(frame);
  }
  hero.addEventListener('mousemove', (ev) => {
    const r = canvas.getBoundingClientRect();
    mouse.x = ev.clientX - r.left; mouse.y = ev.clientY - r.top;
  });
  hero.addEventListener('mouseleave', () => { mouse.x = mouse.y = -1e4; });
  new IntersectionObserver(([e]) => {
    const was = running;
    running = e.isIntersecting && !document.hidden;
    if (running && !was) requestAnimationFrame(frame);
  }).observe(hero);
  addEventListener('resize', size);
  size();
  requestAnimationFrame(frame);
})();
