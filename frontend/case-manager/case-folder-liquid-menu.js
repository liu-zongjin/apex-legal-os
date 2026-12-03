// Adapted from the supplied Liquid Pull-out Menu — Vanilla, design reference @imharshin.
// Uses its reversible easing, rounded-trapezoid droplet and 3D unfold with subtler motion for the case drawer.
function createCaseFolderLiquidMotion(host, onInteractive) {
  const surface = host.querySelector('.case-folder-liquid-surface');
  const content = host.querySelector('.case-folder-liquid-content');
  const bridge = host.querySelector('.case-folder-liquid-bridge');
  const origin = bridge.querySelector('.case-folder-liquid-origin');
  const goo = bridge.querySelector('.case-folder-liquid-goo');
  const blur = bridge.querySelector('feGaussianBlur');
  const drop = goo.querySelector('path');
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const OPEN_DURATION = 260;
  const CLOSE_DURATION = 150;
  let direction = -1;
  let pullDirection = 1;
  let progress = 0;
  let elapsed = 0;
  let frame = 0;
  let lastTime = null;

  const clamp = value => Math.min(1, Math.max(0, value));
  const lerp = (a, b, t) => a + (b - a) * t;
  const easeOutCubic = t => 1 - (1 - t) ** 3;
  const easeInOutCubic = t => t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2;
  function smoothstep(start, end, value) {
    const t = clamp((value - start) / (end - start));
    return t * t * (3 - 2 * t);
  }

  function cubicBezier(x1, y1, x2, y2, time) {
    const cx = 3 * x1;
    const bx = 3 * (x2 - x1) - cx;
    const ax = 1 - cx - bx;
    const cy = 3 * y1;
    const by = 3 * (y2 - y1) - cy;
    const ay = 1 - cy - by;
    let x = time;
    for (let i = 0; i < 6; i++) {
      const slope = (3 * ax * x + 2 * bx) * x + cx;
      if (Math.abs(slope) < 1e-6) break;
      x -= (((ax * x + bx) * x + cx) * x - time) / slope;
    }
    x = clamp(x);
    return ((ay * x + by) * x + cy) * x;
  }

  function progressAt(time) {
    return direction > 0
      ? cubicBezier(0.22, 0.16, 0.30, 1, time)
      : 1 - cubicBezier(0.36, 0, 0.45, 1, time);
  }

  // Find the corresponding elapsed time when reversing the animation mid-flight.
  function invertCurve(target) {
    let low = 0;
    let high = 1;
    for (let i = 0; i < 14; i++) {
      const midpoint = (low + high) / 2;
      const value = progressAt(midpoint);
      if (direction > 0 ? value < target : value > target) low = midpoint;
      else high = midpoint;
    }
    return (low + high) / 2;
  }

  function roundedTrapezoid(topLeft, topRight, top, bottomLeft, bottomRight, bottom, radius) {
    const height = bottom - top;
    const r = Math.min(radius, (topRight - topLeft) * 0.48, (bottomRight - bottomLeft) * 0.48, height * 0.48);
    const left = bottomLeft - topLeft;
    const right = bottomRight - topRight;
    const leftLength = Math.hypot(left, height);
    const rightLength = Math.hypot(right, height);
    const lx = r * left / leftLength;
    const ly = r * height / leftLength;
    const rx = r * right / rightLength;
    const ry = r * height / rightLength;
    return [
      `M ${topLeft + r} ${top}`,
      `L ${topRight - r} ${top}`,
      `Q ${topRight} ${top} ${topRight + rx} ${top + ry}`,
      `L ${bottomRight - rx} ${bottom - ry}`,
      `Q ${bottomRight} ${bottom} ${bottomRight - r} ${bottom}`,
      `L ${bottomLeft + r} ${bottom}`,
      `Q ${bottomLeft} ${bottom} ${bottomLeft - lx} ${bottom - ly}`,
      `L ${topLeft + lx} ${top + ly}`,
      `Q ${topLeft} ${top} ${topLeft + r} ${top}`,
      'Z',
    ].join(' ');
  }

  function renderDroplet(value) {
    const visible = value > 0.03 && value < 0.40;
    bridge.style.visibility = visible ? 'visible' : 'hidden';
    if (!visible) return;
    const phase = clamp(value / 0.38);
    const pull = easeInOutCubic(phase);
    const top = lerp(-2, 12, smoothstep(0.18, 1, phase));
    const bottom = lerp(14, 46, pull);
    drop.setAttribute('d', roundedTrapezoid(
      lerp(-13, -21, smoothstep(0.15, 1, phase)), lerp(13, 15, pull), top,
      lerp(-15, -27, pull), lerp(15, 17, pull), bottom, lerp(12, 15, pull)
    ));
    const gooEnvelope = phase < 0.88 ? Math.sin(clamp(phase / 0.88) * Math.PI) : 0;
    const blurSize = gooEnvelope * 3.6;
    if (blurSize > 0.2) {
      blur.setAttribute('stdDeviation', blurSize.toFixed(2));
      goo.setAttribute('filter', 'url(#case-folder-liquid-goo)');
    } else {
      goo.removeAttribute('filter');
    }
    bridge.style.opacity = String(0.62 * smoothstep(0.03, 0.14, value) * (1 - smoothstep(0.24, 0.40, value)));
  }

  function renderCard(value) {
    if (value <= 0.10 || value === 1) {
      surface.style.opacity = value === 1 ? '1' : '0';
      surface.style.transform = '';
      content.style.opacity = surface.style.opacity;
      return;
    }
    const unfold = easeOutCubic((value - 0.10) / 0.90);
    const scale = lerp(0.94, 1, unfold);
    const tilt = pullDirection * lerp(10, 0, unfold);
    const y = pullDirection * lerp(-8, 0, unfold);
    const z = lerp(-14, 0, unfold);
    surface.style.opacity = String(smoothstep(0.10, 0.51, value));
    surface.style.transform = `translate3d(0, ${y}px, ${z}px) rotateX(${tilt}deg) scale(${scale})`;
    content.style.opacity = String(smoothstep(0.19, 0.58, value));
  }

  function render() {
    renderDroplet(progress);
    renderCard(progress);
    const interactive = progress > 0.68 && direction > 0;
    if (interactive === surface.inert) {
      surface.inert = !interactive;
      host.classList.toggle('is-interactive', interactive);
      if (interactive) onInteractive();
    }
  }

  function finish() {
    cancelAnimationFrame(frame);
    frame = 0;
    lastTime = null;
    progress = direction > 0 ? 1 : 0;
    render();
    host.hidden = direction < 0;
  }

  function tick(time) {
    if (lastTime !== null) {
      const duration = direction > 0 ? OPEN_DURATION : CLOSE_DURATION;
      elapsed = clamp(elapsed + Math.min(time - lastTime, 50) / duration);
    }
    if (elapsed === 1) {
      finish();
      return;
    }
    lastTime = time;
    progress = progressAt(elapsed);
    render();
    frame = requestAnimationFrame(tick);
  }

  reducedMotion.addEventListener('change', event => {
    if (event.matches && frame) finish();
  });
  return {
    position(x, y, radius, opensAbove) {
      pullDirection = opensAbove ? -1 : 1;
      origin.setAttribute('transform', `translate(${x} ${y}) scale(1 ${pullDirection})`);
      goo.querySelector('circle').setAttribute('r', radius - 1);
      bridge.querySelector('mask circle').setAttribute('r', radius - 1.5);
      surface.style.transformOrigin = `${x}px ${y}px`;
      host.style.perspectiveOrigin = surface.style.transformOrigin;
    },
    setOpen(open, immediate = false) {
      direction = open ? 1 : -1;
      if (immediate || reducedMotion.matches || (!open && progress === 0)) {
        finish();
        return;
      }
      elapsed = invertCurve(progress);
      render();
      if (!frame) frame = requestAnimationFrame(tick);
    },
  };
}
