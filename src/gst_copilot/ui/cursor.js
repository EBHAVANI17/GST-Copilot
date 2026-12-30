/* Curved arc cursor trail: a dotted "flight path" that follows the mouse in a smooth
   curve, with a small paper plane at its tip pointing the way it moves. Decorative
   only: the real cursor stays, clicks pass through, and it is off on touch screens and
   for visitors who ask for reduced motion. */
(function () {
  'use strict';
  const fine = window.matchMedia('(hover: hover) and (pointer: fine)');
  const calm = window.matchMedia('(prefers-reduced-motion: reduce)');
  if (!fine.matches || calm.matches) return;

  const canvas = document.createElement('canvas');
  canvas.className = 'arc-cursor';
  canvas.setAttribute('aria-hidden', 'true');
  document.body.appendChild(canvas);
  const ctx = canvas.getContext('2d');
  if (!ctx) return;

  const MAX_POINTS = 40;    // trail length
  const LIFE_MS = 900;      // how long a point lingers once the mouse rests
  const points = [];        // {x, y, t}
  let dpr = 1;
  let running = false;
  let angle = 0;

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(window.innerWidth * dpr);
    canvas.height = Math.round(window.innerHeight * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  resize();
  window.addEventListener('resize', resize, { passive: true });

  window.addEventListener('pointermove', (e) => {
    if (e.pointerType !== 'mouse') return;
    const last = points[points.length - 1];
    if (last && Math.hypot(e.clientX - last.x, e.clientY - last.y) < 3) return;
    points.push({ x: e.clientX, y: e.clientY, t: performance.now() });
    if (points.length > MAX_POINTS) points.shift();
    if (!running) { running = true; requestAnimationFrame(draw); }
  }, { passive: true });
  document.addEventListener('mouseleave', () => { points.length = 0; });

  function plane(x, y, a, alpha) {
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(a);
    ctx.globalAlpha = alpha;
    ctx.fillStyle = '#3F7A36';
    ctx.beginPath();          // a simple paper plane, nose at +x
    ctx.moveTo(9, 0);
    ctx.lineTo(-7, -6);
    ctx.lineTo(-3, 0);
    ctx.lineTo(-7, 6);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }

  function draw(now) {
    while (points.length && now - points[0].t > LIFE_MS) points.shift();
    ctx.clearRect(0, 0, window.innerWidth, window.innerHeight);
    if (points.length < 2) { running = false; return; }

    // A smooth curve: quadratic segments through the midpoints of the recorded points.
    const n = points.length;
    for (let i = 1; i < n - 1; i++) {
      const p0 = points[i - 1];
      const p1 = points[i];
      const p2 = points[i + 1];
      const age = (now - p1.t) / LIFE_MS;
      const along = i / (n - 1);     // 0 at the tail, 1 at the tip
      ctx.globalAlpha = Math.max(0, (1 - age * age) * (0.25 + 0.75 * along));
      ctx.lineWidth = 2 + along * 2;
      ctx.strokeStyle = '#3F7A36';
      ctx.setLineDash([0.1, 8]);   // round caps turn this into dots
      ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.moveTo((p0.x + p1.x) / 2, (p0.y + p1.y) / 2);
      ctx.quadraticCurveTo(p1.x, p1.y, (p1.x + p2.x) / 2, (p1.y + p2.y) / 2);
      ctx.stroke();
    }
    ctx.setLineDash([]);

    const tip = points[n - 1];
    const prev = points[Math.max(0, n - 4)];
    if (Math.hypot(tip.x - prev.x, tip.y - prev.y) > 1) {
      const target = Math.atan2(tip.y - prev.y, tip.x - prev.x);
      let d = target - angle;          // turn smoothly, the short way round
      d = Math.atan2(Math.sin(d), Math.cos(d));
      angle += d * 0.35;
    }
    const fade = Math.max(0, 1 - (now - tip.t) / LIFE_MS);
    // The plane sits just behind the pointer, so it never covers what is under it.
    plane(tip.x - Math.cos(angle) * 16, tip.y - Math.sin(angle) * 16, angle, fade);
    ctx.globalAlpha = 1;
    requestAnimationFrame(draw);
  }
})();
