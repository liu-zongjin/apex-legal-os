// Keep the editor's real zoom for layout, hit testing, and keyboard navigation.
// During a continuous gesture, composite the current pages instead of asking
// the Word renderer to recreate every visible line at the input event rate.
export function attachArticleZoom(editor, mount, controls) {
  const viewport = mount.querySelector('.docx-editor__scroll-container');
  const value = controls.querySelector('#zoom-value');
  const fit = controls.querySelector('#zoom-fit');
  const smaller = controls.querySelector('#zoom-out');
  const larger = controls.querySelector('#zoom-in');
  const events = new AbortController();
  const {signal} = events;
  const min = .25, max = 4;
  const initialMode = editor.getZoomMode();
  const clamp = n => Math.max(min, Math.min(max, n));
  let gesture, paintFrame, settleFrame, wheelEnd;
  const blocked = () => controls.inert || mount.closest('[inert]');

  controls.hidden = false;
  const modifier = /Mac/.test(navigator.platform) ? '⌘' : 'Ctrl';
  controls.title = '双指捏合或按住 ' + modifier + ' 滚动鼠标滚轮';
  value.title = '恢复 100%（' + modifier + ' 0）';
  function display(scale, auto) {
    const percent = Math.round(scale * 100) + '%';
    if (value.textContent !== percent) value.textContent = percent;
    smaller.disabled = scale <= min;
    larger.disabled = scale >= max;
    fit.setAttribute('aria-pressed', String(auto));
  }
  function sync() {
    if (!gesture) display(editor.getZoom(), editor.getZoomMode().type === 'fit');
  }
  const off = editor.on('selectionChange', sync);
  sync();

  function begin(event, kind) {
    const surface = viewport.querySelector('.docx-paginated-surface');
    if (!surface || blocked()) return;
    cancelAnimationFrame(settleFrame);
    const rect = surface.getBoundingClientRect();
    const bounds = viewport.getBoundingClientRect();
    const panel = mount.querySelector('.docx-nav--open:not(.docx-nav--overlay) .docx-nav__panel-shell');
    const scale = editor.getZoom();
    const x = event.clientX || bounds.left + bounds.width / 2;
    const y = event.clientY || bounds.top + bounds.height / 2;
    // Pin one point for the entire gesture. A moving mouse, replacement
    // pages and rounded scroll offsets must not change the next scale.
    gesture = {
      kind, surface, rect, scale, base:scale, x, y,
      left:bounds.left + viewport.clientLeft, width:viewport.clientWidth,
      gutter:panel ? panel.getBoundingClientRect().right - bounds.left + 16 : 0,
      top:rect.top + viewport.scrollTop, height:viewport.clientHeight,
      ruler:mount.querySelector('.docx-horizontal-ruler'), scrollX:viewport.scrollLeft,
    };
    // Chromium otherwise clamps scrollLeft mid-pinch as the transformed
    // page shrinks, applying part of the horizontal pan a second time.
    if (gesture.scrollX) viewport.style.setProperty('--zoom-scroll-x', gesture.scrollX+'px');
    mount.dataset.zooming = '';
    surface.style.transformOrigin = '0 0';
    if (gesture.ruler) gesture.ruler.style.transformOrigin = 'left center';
  }

  function position(g) {
    const ratio = g.scale / g.base;
    const room = g.width - g.rect.width * ratio;
    // While the sheet fits, it stays centered or beside the outline. Once
    // scrolling is possible, keep the original word under the pointer. The
    // bounds meet at the fit threshold, so crossing it stays continuous.
    const anchoredLeft = g.x - (g.x - g.rect.left) * ratio;
    const x = room >= g.gutter ? g.left + Math.max(g.gutter, room / 2) :
      Math.max(g.left + room, Math.min(g.left + g.gutter, anchoredLeft));
    const y = Math.min(g.top, Math.max(g.top + g.height - g.rect.height * ratio,
      g.y - (g.y - g.rect.top) * ratio));
    return {ratio, x, y};
  }
  function paint() {
    paintFrame = 0;
    const g = gesture;
    const {ratio,x,y} = position(g);
    const dx = x - g.rect.left;
    g.surface.style.transform = 'translate3d('+dx+'px,'+(y-g.rect.top)+'px,0) scale('+ratio+')';
    if (g.ruler) {
      g.ruler.style.translate = (dx+g.scrollX*(ratio-1))+'px';
      g.ruler.style.scale = ratio+' 1';
    }
    display(g.scale, false);
  }
  function preview(scale) {
    if (!gesture || !Number.isFinite(scale) || scale <= 0) return;
    gesture.scale = clamp(scale);
    if (!paintFrame) paintFrame = requestAnimationFrame(paint);
  }
  function finish(commit = true) {
    if (!gesture) return;
    clearTimeout(wheelEnd);
    cancelAnimationFrame(paintFrame);
    paintFrame = 0;
    const g = gesture;
    gesture = null;
    delete mount.dataset.zooming;
    if (g.scrollX) viewport.style.removeProperty('--zoom-scroll-x');
    g.surface.style.transform = g.surface.style.transformOrigin = '';
    if (g.ruler) g.ruler.style.translate = g.ruler.style.scale = g.ruler.style.transformOrigin = '';
    if (!commit || g.scale === g.base || blocked()) return sync();
    const {x,y} = position(g);
    editor.setZoom(g.scale);
    const align = () => {
      if (!g.surface.isConnected || !viewport.clientHeight) return;
      const r = g.surface.getBoundingClientRect();
      // WebKit truncates fractional offsets. Round once at commit so
      // returning through several zoom factors does not bias the anchor.
      viewport.scrollTop = Math.round(viewport.scrollTop + r.top - y);
      viewport.scrollLeft = Math.round(viewport.scrollLeft + r.left - x);
    };
    align();
    // React publishes the new outline reservation after the engine scales.
    if (g.gutter) settleFrame = requestAnimationFrame(align);
    sync();
  }

  const options = {signal, passive:false, capture:true};
  viewport.addEventListener('wheel', event => {
    if (!event.ctrlKey && !event.metaKey) {
      if (gesture?.kind === 'wheel') finish();
      return;
    }
    if (event.cancelable) event.preventDefault();
    if (gesture?.kind === 'pinch' || !event.deltaY) return;
    if (!gesture) begin(event, 'wheel');
    if (!gesture) return;
    const factor = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? gesture.height : 1;
    const delta = Math.max(-16, Math.min(16, event.deltaY * factor));
    preview(gesture.scale * Math.exp(-delta / 150));
    clearTimeout(wheelEnd);
    wheelEnd = setTimeout(finish, 110);
  }, options);
  // WKWebView reports a cumulative scale, Chromium sends incremental wheel
  // deltas. Never apply both streams to a single pinch.
  viewport.addEventListener('gesturestart', event => {
    event.preventDefault();
    if (gesture?.kind === 'wheel') finish(false);
    if (!gesture) begin(event, 'pinch');
  }, options);
  viewport.addEventListener('gesturechange', event => {
    if (gesture?.kind !== 'pinch') return;
    event.preventDefault();
    preview(gesture.base * event.scale);
  }, options);
  viewport.addEventListener('gestureend', event => {
    if (gesture?.kind !== 'pinch') return;
    event.preventDefault();
    finish();
  }, options);
  for (const name of ['blur','resize','pointerdown','gesturecancel']) {
    window.addEventListener(name, () => finish(), {signal,capture:true});
  }

  function command(action) {
    finish();
    cancelAnimationFrame(settleFrame);
    if (blocked()) return;
    if (action === 'fit') editor.setZoomMode(initialMode.type === 'fit' ? initialMode : 'auto');
    else editor.setZoom(action ? clamp(editor.getZoom() + action) : 1);
    sync();
  }
  controls.addEventListener('mousedown', event => event.preventDefault(), {signal});
  smaller.addEventListener('click', () => command(-.1), {signal});
  larger.addEventListener('click', () => command(.1), {signal});
  fit.addEventListener('click', () => command('fit'), {signal});
  value.addEventListener('click', () => command(0), {signal});
  // Capture before the editor's own stepped zoom shortcut on the React root.
  document.addEventListener('keydown', event => {
    finish();
    if (!mount.contains(event.target) || event.defaultPrevented || (!event.ctrlKey && !event.metaKey) ||
        event.altKey || event.isComposing || event.target.closest('input,textarea,select,[role=dialog]') ||
        !['+', '=', '-', '0'].includes(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    command(event.key === '0' ? 0 : event.key === '-' ? -.1 : .1);
  }, options);
  return () => {
    finish(false);
    cancelAnimationFrame(settleFrame);
    events.abort();
    off();
    controls.hidden = true;
  };
}
