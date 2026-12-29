// The ribbon, keyboard and status bar share a single viewport anchor.
const commands = new WeakMap();
export function autoColumns(editor) {
  return !!commands.get(editor)?.fitColumns();
}
export function zoomDocument(editor, target) {
  commands.get(editor)?.command(target);
}

// Keep the picker outside the status bar so it can open above the controls.
function zoomPicker(editor, controls, value, command, signal) {
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.id = 'zoom-options';
  toggle.title = '自定义显示比例';
  toggle.setAttribute('aria-label', toggle.title);
  toggle.setAttribute('aria-haspopup', 'dialog');
  toggle.setAttribute('aria-expanded', 'false');
  toggle.setAttribute('aria-controls', 'zoom-picker');
  toggle.innerHTML = '<svg width="12" height="12" viewBox="0 0 16 16" aria-hidden="true"><path d="m4 6 4 4 4-4"/></svg>';
  value.after(toggle);
  const panel = document.createElement('form');
  panel.id = 'zoom-picker';
  panel.hidden = true;
  panel.setAttribute('role', 'dialog');
  panel.setAttribute('aria-label', toggle.title);
  panel.innerHTML = `
    <label for="zoom-percent">显示比例</label>
    <div><input id="zoom-percent" inputmode="numeric" autocomplete="off" aria-describedby="zoom-hint"><span>%</span>
      <button type="submit">应用</button></div>
    <small id="zoom-hint" role="status">25% – 400%</small>
    <div><button type="button" data-fit="reset">100%</button><button type="button" data-fit="pageWidth">页宽</button>
      <button type="button" data-fit="page">单页</button></div>
    <div><button type="button" data-fit="multiple">双页并排</button>
      <button type="button" data-fit="three">三页并排</button></div>`;
  controls.closest('.work').append(panel);
  const input = panel.querySelector('input'), hint = panel.querySelector('small');
  let pin, origin;
  function close(restore) {
    if (panel.hidden) return;
    toggle.setAttribute('aria-expanded', 'false');
    panel.hidden = true;
    if (pin != null) editor.releaseSelection(pin);
    if (restore) {
      if (origin?.isConnected && origin.offsetWidth) origin.focus({preventScroll:true});
      else editor.focus();
    }
  }
  function open() {
    if (!panel.hidden) return close(true);
    origin = document.activeElement;
    pin = editor.retainSelection();
    toggle.setAttribute('aria-expanded', 'true');
    panel.hidden = false;
    input.value = Math.round(editor.getZoom() * 100);
    clearError();
    input.focus({preventScroll:true});
    input.select();
  }
  function clearError() {
    input.removeAttribute('aria-invalid');
    hint.textContent = '25% – 400%';
  }
  input.oninput = clearError;
  toggle.onclick = open;
  panel.onsubmit = e => {
    e.preventDefault();
    const raw = input.value.normalize('NFKC').trim().replace(/%$/, '').trim();
    if (!/^\d+$/.test(raw) || +raw < 25 || +raw > 400) {
      input.setAttribute('aria-invalid', 'true');
      hint.textContent = '请输入 25 到 400 的整数';
      input.focus();
      input.select();
      return;
    }
    close(true);
    command(+raw / 100);
  };
  panel.onclick = e => {
    const fit = e.target.dataset.fit;
    if (!fit) return;
    close(true);
    command(fit);
  };
  window.addEventListener('keydown', e => {
    if (!panel.hidden && e.key === 'Escape' && !e.isComposing) {
      e.preventDefault();
      e.stopPropagation();
      close(true);
    }
  }, {signal,capture:true});
  for (const type of ['pointerdown','focusin']) {
    document.addEventListener(type, e => {
      if (!panel.hidden && !toggle.contains(e.target) && !panel.contains(e.target)) close(false);
    }, {signal,capture:true});
  }
  signal.addEventListener('abort', () => {close(false); panel.remove(); toggle.remove()});
  return open;
}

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
  const slider = document.createElement('input');
  Object.assign(slider, {type:'range', id:'zoom-slider', min:min*100, max:max*100, step:1});
  slider.setAttribute('aria-label', '文档显示比例');
  smaller.after(slider);
  larger.after(value);
  const openPicker = zoomPicker(editor, controls, value, command, signal);
  const initialMode = editor.getZoomMode();
  const clamp = n => Math.max(min, Math.min(max, n));
  let gesture, paintFrame, settleFrame, wheelEnd;
  let fitAnchor, fitFrame, singlePage = false, fitColumns = 0;
  const blocked = () => controls.inert || mount.closest('[inert]');

  controls.hidden = false;
  const modifier = /Mac/.test(navigator.platform) ? '⌘' : 'Ctrl';
  controls.title = '双指捏合或按住 ' + modifier + ' 滚动鼠标滚轮';
  value.title = '恢复 100%（' + modifier + ' 0）';
  function display(scale, auto) {
    const percent = Math.round(scale * 100) + '%';
    if (value.textContent !== percent) value.textContent = percent;
    if (slider.valueAsNumber !== Math.round(scale * 100)) slider.value = Math.round(scale * 100);
    if (slider.getAttribute('aria-valuetext') !== percent) {
      slider.setAttribute('aria-valuetext', percent);
      slider.style.setProperty('--progress', (slider.valueAsNumber - slider.min) * 100 / (slider.max - slider.min) + '%');
    }
    if (smaller.disabled !== (scale <= min)) smaller.disabled = scale <= min;
    if (larger.disabled !== (scale >= max)) larger.disabled = scale >= max;
    if (fit.getAttribute('aria-pressed') !== String(auto)) fit.setAttribute('aria-pressed', String(auto));
  }
  function sync() {
    if (gesture) return;
    const scale = editor.getZoom(), auto = editor.getZoomMode().type === 'fit';
    if (fitAnchor && auto && fitAnchor.scale !== scale) {
      viewport.scrollTop = Math.round(fitAnchor.top * scale / fitAnchor.scale);
      fitAnchor = null;
    }
    display(scale, auto && !singlePage && editor.getZoomMode().maxZoom === 1);
  }
  const off = editor.on('selectionChange', sync);
  sync();
  // Auto-fit is applied by the engine on the next frame. Preserve the top
  // reading line: on a window resize the old and new viewport centres differ.
  const resize = new ResizeObserver(() => {
    if (gesture || !viewport.clientHeight) return;
    if (fitColumns) {
      cancelAnimationFrame(fitFrame);
      fitFrame=requestAnimationFrame(()=>{
        if (fitColumns && !gesture) fitSpread(measure(), editor.getCurrentPage('viewport'));
      });
      return;
    }
    if (editor.getZoomMode().type !== 'fit') return;
    cancelAnimationFrame(fitFrame);
    if (singlePage) {
      fitFrame = requestAnimationFrame(() => { if (singlePage && !gesture) command('page'); });
      return;
    }
    fitAnchor = {scale:editor.getZoom(), top:viewport.scrollTop};
    fitFrame = requestAnimationFrame(() => {
      fitFrame = requestAnimationFrame(() => { fitAnchor = null; });
    });
  });
  resize.observe(viewport);

  function measure(event) {
    const surface = viewport.querySelector('.docx-paginated-surface');
    if (!surface || !viewport.clientHeight || blocked()) return;
    const rect = surface.getBoundingClientRect();
    const bounds = viewport.getBoundingClientRect();
    const panel = mount.querySelector('.docx-nav--open:not(.docx-nav--overlay)');
    // The outline reserves its own width. Its left edge can sit outside
    // the scroll container when a fixed vertical ruler is present.
    const gutter = panel ? panel.getBoundingClientRect().width : 0;
    const scale = editor.getZoom();
    // Keep a visible insertion point on the same line of the screen. A user
    // reading a different page must not be pulled back to an off-screen caret.
    const caret = !event && editor.getCaretRect();
    const visible = caret && caret.left >= bounds.left + gutter && caret.right <= bounds.right &&
      caret.top >= bounds.top && caret.bottom <= bounds.bottom;
    const x = event?.clientX || (visible ? caret.left : bounds.left + bounds.width / 2);
    const top = rect.top + viewport.scrollTop;
    const inset = top - bounds.top;
    const bottom = bounds.top + viewport.clientHeight - inset;
    let y = event?.clientY || bounds.top + bounds.height / 2;
    if (visible) y = caret.top + caret.height / 2;
    else if (!event && !viewport.scrollTop) y = top;
    else if (!event && viewport.scrollTop + viewport.clientHeight >= viewport.scrollHeight - 1) y = bottom;
    // Pin one point for the entire gesture. A moving mouse, replacement
    // pages and rounded scroll offsets must not change the next scale.
    return {
      surface, rect, scale, base:scale, x, y, gutter, top, bottom,
      left:bounds.left + viewport.clientLeft, width:viewport.clientWidth-parseFloat(getComputedStyle(viewport).paddingRight),
      height:viewport.clientHeight,
      ruler:mount.querySelector('.docx-horizontal-ruler'), scrollX:viewport.scrollLeft,
      vertical:mount.querySelector('.wr-ruler-track:not([data-compact]) .docx-vertical-ruler'),
    };
  }

  function begin(event, kind) {
    fitAnchor = null;
    cancelAnimationFrame(settleFrame);
    gesture = measure(event);
    if (!gesture) return;
    gesture.kind = kind;
    // Chromium otherwise clamps scrollLeft mid-pinch as the transformed
    // page shrinks, applying part of the horizontal pan a second time.
    if (gesture.scrollX) viewport.style.setProperty('--zoom-scroll-x', gesture.scrollX+'px');
    mount.dataset.zooming = '';
    gesture.surface.style.transformOrigin = '0 0';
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
    const y = Math.min(g.top, Math.max(g.bottom - g.rect.height * ratio,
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
    if (g.vertical) g.vertical.style.scale = '1 '+ratio;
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
    if (g.vertical) g.vertical.style.scale = '';
    if (!commit || Math.abs(g.scale - g.base) < 1e-6 || blocked()) return sync();
    singlePage = false;
    fitColumns = 0;
    editor.setZoom(g.scale);
    restore(g);
  }

  function restore(g) {
    g.scale = editor.getZoom();
    if (g.scale === g.base) return sync();
    const {x,y} = position(g);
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
  // WebKit gestures and browser zoom defaults belong to the entire frame.
  // Only start a scale operation over paper. A captured pinch may then
  // continue over its edges without switching to browser magnification.
  const onPaper = e => {
    const page = e.target.closest?.('.docx-page');
    return !!page && viewport.contains(page);
  };
  document.addEventListener('wheel', event => {
    if (!event.ctrlKey && !event.metaKey) {
      if (gesture?.kind === 'wheel') finish();
      return;
    }
    if (event.cancelable) event.preventDefault();
    if ((gesture && gesture.kind !== 'wheel') || !event.deltaY) return;
    if (!onPaper(event)) return;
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
  document.addEventListener('gesturestart', event => {
    event.preventDefault();
    if (gesture?.kind === 'wheel') finish(false);
    if (!gesture && onPaper(event)) begin(event, 'pinch');
  }, options);
  document.addEventListener('gesturechange', event => {
    event.preventDefault();
    if (gesture?.kind !== 'pinch') return;
    preview(gesture.base * event.scale);
  }, options);
  document.addEventListener('gestureend', event => {
    event.preventDefault();
    if (gesture?.kind !== 'pinch') return;
    finish();
  }, options);
  for (const name of ['blur','resize','pointerdown','gesturecancel']) {
    window.addEventListener(name, () => finish(), {signal,capture:true});
  }

  function fitSpread(g, page) {
    const grid = editor.surface.publishedLayout().stellaGrid;
    if (!g || !grid) return;
    // Layout uses points and zoom uses CSS pixels. Leave room for shadows
    // and the scrollbar, including when the navigation pane is docked.
    const scale = clamp(.75*Math.min((g.width-g.gutter-48)/grid.width, (g.bottom-g.top)/grid.maxHeight));
    if (Math.abs(editor.getZoom()-scale)>1e-6) editor.setZoom(scale);
    viewport.scrollLeft=0;
    editor.scrollToPage(page);
    sync();
  }
  function command(target) {
    finish();
    if (target === 'custom') return openPicker();
    fitAnchor = null;
    cancelAnimationFrame(settleFrame);
    const g = measure();
    if (!g) return;
    const columns=target==='multiple'?2:target==='three'?3:1;
    const oldColumns=editor.surface.publishedLayout().stellaGrid?.columns||1;
    const change=columns!==oldColumns && typeof target!=='number';
    const anchor=(change||columns>1)?editor.getCurrentPage('viewport'):null;
    if (change) {
      editor.surface.setPageColumns(columns);
      mount.dataset.pageColumns=columns;
      mount.dispatchEvent(new Event('paper-columns'));
    }
    fitColumns=columns>1?columns:0;
    if (fitColumns) {
      singlePage=false;
      return fitSpread(g,anchor);
    }
    // Let the engine fit the available width, including the space occupied by
    // docked panes. For a single page also cap the scale by its actual height.
    singlePage = target === 'page';
    if (singlePage || target === 'pageWidth') {
      const page = anchor||editor.getCurrentPage('viewport');
      const height = singlePage && editor.getPageGeometry()[page - 1]?.box.height;
      const maxZoom = height ? clamp((g.bottom - g.top) / height) : max;
      editor.setZoomMode({type:'fit', fit:'pageWidth', minZoom:min, maxZoom});
      if (singlePage || change) {
        editor.scrollToPage(page);
        return sync();
      }
      return restore(g);
    }
    if (target==='reset') editor.setZoom(1);
    else if (typeof target === 'number') editor.setZoom(clamp(target));
    else editor.setZoomMode(target);
    if (change) {
      editor.scrollToPage(anchor);
      return sync();
    }
    restore(g);
  }
  commands.set(editor, {command,fitColumns:()=>fitColumns});
  function step(delta) {
    finish();
    command(Math.round((editor.getZoom() + delta) * 100) / 100);
  }
  controls.addEventListener('mousedown', event => {
    if (event.target !== slider) event.preventDefault();
  }, {signal});
  slider.addEventListener('input', () => {
    if (!gesture) begin(null, 'slider');
    preview(slider.valueAsNumber / 100);
  }, {signal});
  slider.addEventListener('change', () => finish(), {signal});
  // Returning the thumb to its start can suppress the final change event.
  window.addEventListener('pointerup', () => {
    if (gesture?.kind === 'slider') finish();
  }, {signal,capture:true});
  slider.addEventListener('pointercancel', () => finish(false), {signal});
  smaller.addEventListener('click', () => step(-.1), {signal});
  larger.addEventListener('click', () => step(.1), {signal});
  fit.addEventListener('click', () => command(initialMode.type === 'fit' ? initialMode : 'auto'), {signal});
  value.addEventListener('click', () => command('reset'), {signal});
  // Capture before the editor's own stepped zoom shortcut on the React root.
  document.addEventListener('keydown', event => {
    finish();
    if (event.defaultPrevented || (!event.ctrlKey && !event.metaKey) || event.altKey ||
        event.isComposing || !['+', '=', '-', '0'].includes(event.key)) return;
    event.preventDefault();
    if (!mount.contains(event.target) || event.target.closest('input,textarea,select,[role=dialog],.docx-nav,.docx-toolbar')) return;
    event.stopPropagation();
    if (event.key === '0') command('reset');
    else step(event.key === '-' ? -.1 : .1);
  }, options);
  return () => {
    finish(false);
    commands.delete(editor);
    delete mount.dataset.pageColumns;
    resize.disconnect();
    cancelAnimationFrame(fitFrame);
    cancelAnimationFrame(settleFrame);
    events.abort();
    slider.remove();
    off();
    controls.hidden = true;
  };
}
