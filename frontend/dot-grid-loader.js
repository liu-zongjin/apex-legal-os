/* Adapted from the user-provided Dot Grid Loader: two moving focal points in a 20 × 20 grid. */
(function () {
  'use strict';

  function mount(host, options = {}) {
    const canvas = document.createElement('canvas');
    canvas.className = 'stella-dot-grid';
    canvas.width = 720;
    canvas.height = 720;
    canvas.setAttribute('aria-hidden', 'true');
    host.appendChild(canvas);
    const context = canvas.getContext('2d');
    if (context) context.scale(2, 2);
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const orbs = [
      { rx: 90, ry: 70, sx: 0.7, sy: 1.1, px: 0, py: 0, pulseSpeed: 0 },
      { rx: 70, ry: 95, sx: -1.2, sy: 0.8, px: 2, py: 1.5, pulseSpeed: 0.35 }
    ];
    let frame = 0;
    let lastPaint = 0;
    let destroyed = false;
    const visibilityRoot = options.visibilityRoot;
    const isInactive = () => document.hidden || visibilityRoot?.hidden || (window.ApexLifecycle && !window.ApexLifecycle.active);

    function paint(timestamp) {
      if (!context) return;
      const time = timestamp * 0.0012;
      const focus = orbs.map(orb => ({
        x: Math.sin(time * orb.sx + orb.px) * orb.rx,
        y: Math.cos(time * orb.sy + orb.py) * orb.ry,
        weight: orb.pulseSpeed ? (Math.sin(time * orb.pulseSpeed) + 1) / 2 : 1
      }));
      context.clearRect(0, 0, 360, 360);
      for (let row = 0; row < 20; row++) {
        for (let col = 0; col < 20; col++) {
          const x = (col - 10) * 18;
          const y = (row - 10) * 18;
          let intensity = 0;
          focus.forEach(point => {
            const distance = Math.hypot(point.x - x, point.y - y);
            if (distance < 110) intensity += Math.pow(1 - distance / 110, 1.4) * point.weight;
          });
          intensity = Math.min(1, intensity);
          const shade = Math.round(228 + (152 - 228) * intensity);
          context.fillStyle = `rgb(${shade}, ${shade}, ${shade})`;
          context.beginPath();
          context.arc(9 + col * 18, 9 + row * 18, 6 * (0.333 + (0.65 - 0.333) * intensity), 0, Math.PI * 2);
          context.fill();
        }
      }
    }

    function tick(timestamp) {
      frame = 0;
      if (destroyed || isInactive() || motion.matches) return;
      if (timestamp - lastPaint >= 33) {
        paint(timestamp);
        lastPaint = timestamp;
      }
      frame = window.requestAnimationFrame(tick);
    }
    function sync() {
      if (frame) window.cancelAnimationFrame(frame);
      frame = 0;
      if (destroyed || isInactive()) return;
      if (motion.matches) paint(0);
      else frame = window.requestAnimationFrame(tick);
    }
    const unsubscribe = window.ApexLifecycle?.onChange(sync);
    const observer = visibilityRoot ? new MutationObserver(sync) : null;
    observer?.observe(visibilityRoot, {attributes:true, attributeFilter:['hidden']});
    document.addEventListener('visibilitychange', sync);
    motion.addEventListener('change', sync);
    paint(0);
    sync();
    return { destroy() {
      if (destroyed) return;
      destroyed = true;
      if (frame) window.cancelAnimationFrame(frame);
      if (unsubscribe) unsubscribe();
      observer?.disconnect();
      document.removeEventListener('visibilitychange', sync);
      motion.removeEventListener('change', sync);
      canvas.remove();
    } };
  }

  function fadeOut(overlay) {
    if (!overlay || !overlay.isConnected || document.hidden || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return Promise.resolve();
    overlay.style.setProperty('--stella-loader-opacity', getComputedStyle(overlay).opacity);
    overlay.classList.add('stella-loader-exit');
    return new Promise(resolve => window.setTimeout(resolve, 220));
  }

  window.StellaDotGridLoader = { mount, fadeOut };
}());
