// Keep the card shells stable while mail, court and calendar data refresh.
function caseHomeCard(key, title, html) {
  return `<section class="panelx ${key}" data-home-card="${key}">
    <div class="home-card-body">${html}</div>
    <button type="button" class="home-move" aria-label="移动${title}，方向键调整顺序" title="拖动或用方向键移动${title}"></button>
  </section>`;
}

function caseHomeDivider() {
  return `<div class="home-divider">
    <div class="home-split" role="separator" tabindex="0" aria-orientation="horizontal"
         aria-controls="homeCases dataView homeFeeds" aria-label="调整上下区域高度，回车编辑布局"
         title="上下拖动调整高度，点击编辑布局">
      <span class="home-grip"><span></span><output></output></span>
    </div>
    <span class="home-layout-hint">拖动下方卡片排序，松手自动保存</span>
    <div class="home-layout-actions">
      <button type="button" data-layout="reset">恢复默认</button>
      <button type="button" data-layout="cancel">取消</button>
      <button type="button" data-layout="save">完成</button>
    </div>
  </div>`;
}

let standaloneLayoutReady;
function bindCaseHomeLayout(home) {
  const key = CASE_HOME_LAYOUT_KEY;
  // Embedded tabs share the host's already loaded preferences and any in-flight writes.
  const storage = window.parent.readWorkspaceValue ? window.parent : window;
  if (storage === window) standaloneLayoutReady ||= loadWorkspaceFallback([key]);
  const top = home.querySelector('.group'), feeds = $('homeFeeds');
  const split = home.querySelector('.home-split'), output = split.querySelector('output');
  const cards = new Map(Array.from(feeds.children, card => [card.dataset.homeCard, card]));
  const stacked = matchMedia('(max-width: 900px)');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const listeners = new AbortController();
  const options = { signal: listeners.signal };
  const defaults = { order: [...cards.keys()], ratio: 61, stack: null };
  let layout = defaults, editing = false, gesture = null, beforeEdit, writing;

  function read() {
    let value;
    try { value = JSON.parse(storage.readWorkspaceValue(key)); }
    catch (_) { return defaults; } // Invalid previous preference.
    const order = new Set(Array.isArray(value?.order) ? value.order.filter(id => cards.has(id)) : []);
    return {
      order: [...new Set([...order, ...cards.keys()])],
      ratio: Number.isFinite(value?.ratio) ? Math.max(0, Math.min(100, value.ratio)) : defaults.ratio,
      stack: Number.isFinite(value?.stack) ? Math.max(0, Math.min(100, value.stack)) : null
    };
  }
  function save() {
    const value = JSON.stringify(layout);
    if (writing?.value === value) return writing.done;
    writing = {value};
    writing.done = writeLayout(writing);
    return writing.done;
  }
  async function writeLayout(current) {
    try {
      if (standaloneLayoutReady) await standaloneLayoutReady;
      await storage.writeWorkspaceValue(key, current.value);
      return true;
    } catch (_) {
      if (writing === current && home.isConnected) toast('首页布局未保存，请检查本机存储空间或权限后重试');
      return false;
    } finally {
      if (writing === current) writing = null;
    }
  }
  function measure() {
    const height = top.offsetHeight + feeds.offsetHeight;
    if (!height) return;
    const percent = Math.round(100 * top.offsetHeight / height);
    split.setAttribute('aria-valuemin', Math.round(100 * parseFloat(getComputedStyle(top).minHeight) / height));
    split.setAttribute('aria-valuemax', Math.round(100 - 100 * parseFloat(getComputedStyle(feeds).minHeight) / height));
    if (split.getAttribute('aria-valuenow') === String(percent)) return;
    split.setAttribute('aria-valuenow', percent);
    split.setAttribute('aria-valuetext', `上方 ${percent}%，下方 ${100-percent}%`);
    output.textContent = `${percent}% / ${100-percent}%`;
  }
  function size() {
    home.style.setProperty('--home-share', layout.ratio);
    home.classList.toggle('stack-sized', layout.stack !== null);
    if (layout.stack !== null) home.style.setProperty('--home-stack-share', layout.stack);
  }
  function place(order, moving = null, dropping = null) {
    const before = new Map();
    if (editing && !reduced.matches) {
      for (const card of cards.values()) {
        if (card !== moving) before.set(card, card.getBoundingClientRect());
      }
    }
    dropping?.style.removeProperty('transform');
    order.forEach((id, i) => {
      const card = cards.get(id);
      if (card !== feeds.children[i]) feeds.insertBefore(card, feeds.children[i]);
    });
    layout = {...layout, order};
    for (const [card, start] of before) {
      card.getAnimations().forEach(animation => animation.cancel());
      const end = card.getBoundingClientRect();
      const dx = start.left - end.left, dy = start.top - end.top;
      if (dx || dy) card.animate([{transform:`translate(${dx}px,${dy}px)`}, {transform:'none'}],
        {duration:210, easing:'cubic-bezier(.2,.8,.2,1)'});
    }
  }
  function apply(value) {
    layout = value;
    size();
    place(value.order);
    measure();
  }
  function sync() {
    if (!editing && !gesture && !writing && home.isConnected) {
      const next = read();
      if (layout.order.join() !== next.order.join() || layout.ratio !== next.ratio || layout.stack !== next.stack) apply(next);
    }
  }
  function edit(active) {
    if (active) beforeEdit = layout;
    editing = active;
    caseHomeCloseStages();
    home.classList.toggle('layout-editing', active);
    top.inert = active;
    feeds.querySelectorAll('.home-card-body').forEach(el => { el.inert = active; });
    split.focus({preventScroll:true});
    if (active && stacked.matches) split.scrollIntoView({block:'start'});
    measure();
  }
  async function closeEditor(cancel) {
    if (cancel) apply(beforeEdit);
    const target = layout;
    const unchanged = !writing && JSON.stringify(target) === JSON.stringify(read());
    const saved = unchanged || await save();
    if (layout !== target || gesture || !home.isConnected) return;
    if (!saved && !cancel) return;
    if (!saved) apply(read());
    edit(false);
  }
  function adjust(percent, total) {
    if (stacked.matches && layout.stack === null) home.style.setProperty('--home-stack-total', total + 'px');
    const min = parseFloat(getComputedStyle(top).minHeight);
    const max = total - parseFloat(getComputedStyle(feeds).minHeight);
    const next = Math.max(min * 100 / total, Math.min(max * 100 / total, percent));
    layout = {...layout, [stacked.matches ? 'stack' : 'ratio']: Math.round(next * 100) / 100};
    size();
  }
  function move(card, index) {
    const order = layout.order.slice();
    const id = card.dataset.homeCard;
    if (order[index] === id || !order[index]) return;
    order.splice(order.indexOf(id), 1);
    order.splice(index, 0, id);
    place(order, card);
  }
  function startDrag(g) {
    g.mode = 'sort';
    g.axis = stacked.matches ? 'top' : 'left';
    g.slots = Array.from(feeds.children, card => {
      const rect = card.getBoundingClientRect();
      return rect[g.axis] + (stacked.matches ? rect.height : rect.width) / 2;
    });
    g.center = g.slots[layout.order.indexOf(g.card.dataset.homeCard)];
    g.origin = stacked.matches ? g.card.offsetTop : g.card.offsetLeft;
    g.scroll = home.scrollTop;
    if (stacked.matches) {
      const bounds = home.getBoundingClientRect();
      g.upperEdge = bounds.top + split.offsetHeight + 36;
      g.lowerEdge = bounds.bottom - 48;
      g.minScroll = Math.max(0, g.scroll + feeds.getBoundingClientRect().top - split.offsetHeight - bounds.top);
    }
    g.card.getAnimations().forEach(animation => animation.cancel());
    g.card.classList.add('is-lifted');
  }
  function update(g) {
    g.frame = 0;
    if (g.mode === 'size') {
      adjust(100 * (g.height + g.dy) / g.total, g.total);
      return;
    }
    const vertical = g.axis === 'top';
    // A stacked feed may be taller than the screen. Scroll only during a live drag.
    if (vertical && gesture === g) {
      const y = g.y + g.dy;
      const old = home.scrollTop;
      if (y > g.lowerEdge) home.scrollTop += 10;
      else if (y < g.upperEdge) home.scrollTop = Math.max(g.minScroll, old - 10);
      if (old !== home.scrollTop) g.frame = requestAnimationFrame(() => update(g));
    }
    const delta = vertical ? g.dy + home.scrollTop - g.scroll : g.dx;
    const distance = slot => Math.abs(slot - g.center - delta);
    const target = g.slots.reduce((best, slot, i) => distance(slot) < distance(g.slots[best]) ? i : best, 0);
    move(g.card, target);
    const shift = delta + g.origin - (vertical ? g.card.offsetTop : g.card.offsetLeft);
    g.card.style.transform = vertical ? `translateY(${shift}px)` : `translateX(${shift}px)`;
  }
  function finish(cancelled) {
    const g = gesture;
    if (!g) return;
    gesture = null;
    clearTimeout(g.timer);
    if (g.frame) {
      cancelAnimationFrame(g.frame);
      if (!cancelled) update(g);
    }
    if (home.hasPointerCapture(g.id)) home.releasePointerCapture(g.id);
    if (!g.mode) return;
    home.classList.remove('is-sizing');
    if (g.mode === 'sort') {
      g.card.classList.remove('is-lifted');
      // Animate from the pointer's last position to the newly occupied slot.
      place(cancelled ? g.before.order : layout.order, null, g.card);
      g.card.querySelector('.home-move').focus({preventScroll:true});
    } else if (cancelled) apply(g.before);
    else if (!editing && !g.moved) edit(true);
    // Persist completed gestures, never intermediate frames. Cancel restores the edit baseline.
    if (!cancelled && g.moved) void save();
  }
  const cancelGesture = () => finish(true);
  home.addEventListener('pointerdown', e => {
    if (!e.isPrimary || e.button !== 0 || gesture || e.target.closest('dialog,.home-layout-actions')) return;
    const divider = e.target.closest('.home-split');
    const card = e.target.closest('[data-home-card]');
    if (!divider && (editing ? !card : !e.target.closest('.panelx,.group') ||
        e.target.closest('button,a,input,textarea,select,label,[role="button"],[contenteditable],.val,.phone,.des,h2,b,small'))) return;
    const g = gesture = {id:e.pointerId, x:e.clientX, y:e.clientY, card, before:layout, dx:0, dy:0};
    home.setPointerCapture(g.id);
    if (divider) {
      e.preventDefault();
      g.mode = 'size';
      g.height = top.offsetHeight;
      g.total = g.height + feeds.offsetHeight;
      home.classList.add('is-sizing');
      split.focus({preventScroll:true});
    } else if (editing) startDrag(g);
    else g.timer = setTimeout(() => {
      edit(true);
      if (card && !stacked.matches) startDrag(g);
    }, 460);
  }, options);
  home.addEventListener('pointermove', e => {
    const g = gesture;
    if (g?.id !== e.pointerId) return;
    g.dx = e.clientX - g.x;
    g.dy = e.clientY - g.y;
    if (!g.mode) {
      if (Math.hypot(g.dx,g.dy) > 6) cancelGesture();
      return;
    }
    if (!g.moved && Math.abs(g.mode === 'size' || g.axis === 'top' ? g.dy : g.dx) < 3) return;
    g.moved = true;
    if (!g.frame) g.frame = requestAnimationFrame(() => update(g));
  }, options);
  for (const type of ['pointerup','pointercancel','lostpointercapture']) {
    home.addEventListener(type, e => { if (gesture?.id === e.pointerId) finish(type !== 'pointerup'); }, options);
  }
  window.addEventListener('blur', cancelGesture, options);
  window.addEventListener('resize', cancelGesture, options);
  window.addEventListener('storage', e => { if (e.key === key) sync(); }, options);
  home.addEventListener('contextmenu', e => { if (editing || gesture) e.preventDefault(); }, options);
  home.querySelector('.home-layout-actions').addEventListener('click', e => {
    const action = e.target.dataset.layout;
    if (!action) return;
    if (action === 'reset') {
      apply(defaults);
      void save();
    } else void closeEditor(action === 'cancel');
  }, options);
  home.addEventListener('keydown', e => {
    const card = e.target.closest('[data-home-card]');
    if (e.key === 'Escape' && (editing || gesture)) {
      if (gesture) cancelGesture();
      else void closeEditor(true);
    } else if (e.target === split && ['Enter',' '].includes(e.key)) {
      if (editing) void closeEditor(false);
      else edit(true);
    } else if (e.target === split && ['ArrowUp','ArrowDown','Home','End'].includes(e.key)) {
      const total = top.offsetHeight + feeds.offsetHeight;
      const target = e.key === 'Home' ? 0 : e.key === 'End' ? 100 :
        100 * top.offsetHeight / total + (e.key === 'ArrowUp' ? -2 : 2);
      adjust(target,total);
      void save();
    } else if (editing && card && ['ArrowUp','ArrowDown','ArrowLeft','ArrowRight'].includes(e.key)) {
      move(card, layout.order.indexOf(card.dataset.homeCard) + (['ArrowUp','ArrowLeft'].includes(e.key) ? -1 : 1));
      void save();
      e.target.focus();
    } else return;
    e.preventDefault();
    e.stopImmediatePropagation();
  }, {...options, capture:true});
  const observer = new ResizeObserver(measure);
  observer.observe(top);
  observer.observe(feeds);
  sync();
  standaloneLayoutReady?.then(sync);
  return {sync, cancelGesture, destroy() { cancelGesture(); observer.disconnect(); listeners.abort(); }};
}
