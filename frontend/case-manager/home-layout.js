const CASE_HOME_CARDS = {
  inbox: {title:'收件与送达', icon:'inbox', description:'核对短信、邮件和送达'},
  sched: {title:'近期安排', icon:'cal', description:'总览未来 7 至 30 天日程'},
  net: {title:'一张网', icon:'folder', description:'直达立案、阅卷和待办'},
  ...CASE_HOME_WIDGETS,
};
const CASE_HOME_VIEWS = {
  classic: ['经典概览', 'rows', '依次查看案号、当事人和联系人'],
  columns: ['双栏名片', 'columns', '并排查看当事人和联系人'],
  agenda: ['办案日程', 'cal', '查看本案未来 30 天的安排'],
};
const CASE_HOME_RANGES = [7, 14, 30];

function caseHomeCard(key) {
  const {title} = CASE_HOME_CARDS[key], btn = caseHomeBtn, ic = caseHomeIcon;
  const html = key === 'inbox' ? caseHomeDeliveryHtml() : key === 'net' ? caseHomeOnlineHtml()
    : key === 'sched' ? `<div class="head"><h2>${btn('近期安排'+ic('right',14),'plan','','nm','查看近期全部安排')}</h2>
        <div id="ranges" role="group" aria-label="安排时间范围">${CASE_HOME_RANGES.map(d=>btn(d+' 天','range',d,'','未来 '+d+' 天')).join('')}</div>
      </div><div class="aglist" id="nextDates"></div>` : caseHomeWidgetHtml(key);
  return `<section class="panelx ${CASE_HOME_WIDGETS[key] ? 'home-widget' : key}" data-home-card="${key}">
    <div class="home-card-body">${html}</div>
    <button type="button" class="home-move" aria-label="移动${title}，方向键调整顺序" title="拖动或用方向键移动${title}"></button>
    <button type="button" class="home-replace" aria-haspopup="dialog" aria-label="替换${title}">${ic('swap',15)}替换</button>
  </section>`;
}

function caseHomeDivider() {
  return `<div class="home-divider">
    <div class="home-split" role="separator" tabindex="0" aria-orientation="horizontal"
         aria-controls="homeCases dataView homeFeeds" aria-label="调整上下区域高度，回车编辑布局"
         title="上下拖动调整高度，点击编辑布局">
      <span class="home-grip"><span></span><output></output></span>
    </div>
    <div class="home-views" role="group" aria-label="案件卡片右侧样式">
      ${Object.entries(CASE_HOME_VIEWS).map(([id,[title,icon,hint]]) =>
        `<button type="button" data-home-view="${id}" title="${hint}" aria-controls="dataView">${caseHomeIcon(icon)}${title}</button>`).join('')}
    </div>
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
  const top = home.querySelector('.group'), feeds = $('homeFeeds'), summary = $('dataView');
  const split = home.querySelector('.home-split'), divider = split.parentElement, output = split.querySelector('output');
  const cards = new Map();
  const stacked = matchMedia('(max-width: 900px)');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const listeners = new AbortController();
  const options = { signal: listeners.signal };
  const defaults = { order: ['inbox','sched','net'], view: 'classic', ratio: 61, stack: null, range: 7 };
  let layout = defaults, editing = false, gesture = null, beforeEdit, writing;

  function read() {
    let value;
    try { value = JSON.parse(storage.readWorkspaceValue(key)); }
    catch (_) { return defaults; } // Invalid previous preference.
    const order = Array.isArray(value?.order)
      ? value.order.filter(id => typeof id === 'string' && Object.hasOwn(CASE_HOME_CARDS,id)) : [];
    return {
      order: [...new Set([...order, ...defaults.order])].slice(0, defaults.order.length),
      view: typeof value?.view === 'string' && Object.hasOwn(CASE_HOME_VIEWS,value.view) ? value.view : defaults.view,
      ratio: Number.isFinite(value?.ratio) ? Math.max(0, Math.min(100, value.ratio)) : defaults.ratio,
      stack: Number.isFinite(value?.stack) ? Math.max(0, Math.min(100, value.stack)) : null,
      range: CASE_HOME_RANGES.includes(value?.range) ? value.range : defaults.range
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
    reflowSummary();
    const percent = Math.round(100 * top.offsetHeight / height);
    split.setAttribute('aria-valuemin', Math.round(100 * parseFloat(getComputedStyle(top).minHeight) / height));
    split.setAttribute('aria-valuemax', Math.round(100 - 100 * parseFloat(getComputedStyle(feeds).minHeight) / height));
    if (split.getAttribute('aria-valuenow') === String(percent)) return;
    split.setAttribute('aria-valuenow', percent);
    split.setAttribute('aria-valuetext', `上方 ${percent}%，下方 ${100-percent}%`);
    output.textContent = `${percent}% / ${100-percent}%`;
  }
  // Only the bounded summary needs a condensed layout. An unsized phone card grows with its content.
  function reflowSummary() {
    const height = summary.clientHeight;
    const bounded = !stacked.matches || home.classList.contains('stack-sized');
    const focus = bounded && (height < 276 || (home.dataset.summary === 'agenda' && height < 430) || summary.clientWidth < 530);
    summary.classList.toggle('summary-focus', focus);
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
        if (card !== moving && order.includes(card.dataset.homeCard)) before.set(card, card.getBoundingClientRect());
      }
    }
    for (const [id, card] of cards) {
      if (order.includes(id)) continue;
      card.remove();
      cards.delete(id);
    }
    dropping?.style.removeProperty('transform');
    order.forEach((id, i) => {
      if (!cards.has(id)) {
        feeds.insertAdjacentHTML('beforeend',caseHomeCard(id));
        const added = feeds.lastElementChild;
        added.querySelector('.home-card-body').inert = editing;
        cards.set(id,added);
        // The first render runs after the layout controller is attached.
        if (id === 'sched' && caseHome.layout) caseHomeAgenda();
      }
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
  function refreshWidgets() {
    for (const card of feeds.querySelectorAll('.home-widget')) {
      const body = card.querySelector('.home-card-body');
      const search = body.querySelector('.widget-search input');
      // Keep the actual input mounted while a Chinese IME is composing a query.
      const list = body.querySelector('.widget-list'), scroll = list.scrollTop;
      if (search) list.innerHTML = caseHomePinnedRows(search.value);
      else body.innerHTML = caseHomeWidgetHtml(card.dataset.homeCard);
      if (scroll) body.querySelector('.widget-list').scrollTop = scroll;
    }
  }
  function showView(view) {
    layout = {...layout,view};
    const changed = home.dataset.summary !== view;
    home.dataset.summary = view;
    if (changed) caseHomeSection();
    reflowSummary();
    for (const b of home.querySelectorAll('[data-home-view]')) b.setAttribute('aria-pressed',String(b.dataset.homeView === view));
    caseHomeCaseAgenda();
  }
  function apply(value) {
    const rangeChanged = value.range !== layout.range;
    layout = value;
    if (rangeChanged && cards.has('sched')) caseHomeAgenda();
    size();
    place(value.order);
    showView(value.view);
    measure();
  }
  function sync() {
    if (!editing && !gesture && !writing && home.isConnected) {
      const next = read();
      if (JSON.stringify(layout) !== JSON.stringify(next)) apply(next);
    }
  }
  function edit(active) {
    if (active) beforeEdit = layout;
    const keyboard = document.activeElement?.matches(':focus-visible');
    editing = active;
    caseHomeCloseStages();
    home.classList.toggle('layout-editing', active);
    top.inert = active;
    feeds.querySelectorAll('.home-card-body').forEach(el => { el.inert = active; });
    if (active || keyboard) split.focus({preventScroll:true});
    else split.blur();
    if (active && stacked.matches) divider.scrollIntoView({block:'start'});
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
      g.upperEdge = bounds.top + divider.offsetHeight + 36;
      g.lowerEdge = bounds.bottom - 48;
      g.minScroll = Math.max(0, g.scroll + feeds.getBoundingClientRect().top - divider.offsetHeight - bounds.top);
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
    // Keep Escape available during pointer drags, then release any WebKit focus ring.
    if (g.mode === 'size' && !editing) split.blur();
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
    if (!e.isPrimary || e.button !== 0 || gesture || e.target.closest('dialog,.home-layout-actions,.home-views,.home-replace')) return;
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
  home.querySelector('.home-customize').addEventListener('click', () => edit(true), options);
  home.querySelector('.home-views').addEventListener('click', e => {
    const view = e.target.closest('[data-home-view]')?.dataset.homeView;
    if (!view || view === layout.view) return;
    showView(view);
    if (stacked.matches) {
      // Keep the controls just below the live preview, even when the toolbar was sticky.
      home.scrollTop += feeds.getBoundingClientRect().top - home.getBoundingClientRect().bottom;
    }
    void save();
  }, options);
  feeds.addEventListener('input', e => {
    if (e.target.matches('.widget-search input')) caseHomeFilterContacts(e.target);
  }, options);
  feeds.addEventListener('click', e => {
    const trigger = e.target.closest('.home-replace');
    if (!editing || !trigger) return;
    const id = trigger.closest('[data-home-card]').dataset.homeCard;
    const available = Object.entries(CASE_HOME_CARDS).filter(([key]) => !cards.has(key));
    const choices = available.map(([key,{title,icon,description}]) =>
      `<button type="button" data-widget-choice="${key}"><span class="symbol">${caseHomeIcon(icon,21)}</span>
        <span><b>${title}</b><small>${description}</small></span>${caseHomeIcon('right',13)}</button>`).join('');
    const swaps = layout.order.filter(key => key !== id).map(key =>
      `<button type="button" data-widget-choice="${key}">${caseHomeIcon('swap')}${CASE_HOME_CARDS[key].title}</button>`).join('');
    caseHomePanel('替换「'+CASE_HOME_CARDS[id].title+'」',
      `<div class="home-library" data-slot="${id}"><div class="home-options">${choices}</div>
        <div class="home-swaps"><small>与其他卡片交换位置</small>${swaps}</div></div>`,
      {layout:'library',icon:'grid',subtitle:'选择一张卡片放在这里'});
  }, options);
  $('caseHomePanel').addEventListener('click', e => {
    const choice = e.target.closest('[data-widget-choice]');
    if (!choice) return;
    const id = choice.closest('[data-slot]').dataset.slot, next = choice.dataset.widgetChoice;
    caseHomeClosePanel();
    place(layout.order.map(key => key === id ? next : key === next ? id : key));
    cards.get(next).querySelector('.home-replace').focus({preventScroll:true});
    void save();
  }, options);
  home.querySelector('.home-layout-actions').addEventListener('click', e => {
    const action = e.target.dataset.layout;
    if (!action) return;
    if (action === 'reset') {
      apply({...defaults, range:layout.range});
      void save();
    } else void closeEditor(action === 'cancel');
  }, options);
  home.addEventListener('keydown', e => {
    if (e.target.closest('dialog')) return;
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
    } else if (editing && e.target.matches('.home-move') && ['ArrowUp','ArrowDown','ArrowLeft','ArrowRight'].includes(e.key)) {
      move(card, layout.order.indexOf(card.dataset.homeCard) + (['ArrowUp','ArrowLeft'].includes(e.key) ? -1 : 1));
      void save();
      e.target.focus();
    } else return;
    e.preventDefault();
    e.stopImmediatePropagation();
  }, {...options, capture:true});
  const observer = new ResizeObserver(measure);
  observer.observe(top);
  observer.observe(summary);
  observer.observe(feeds);
  apply(read());
  standaloneLayoutReady?.then(sync);
  return {
    sync, cancelGesture, refreshWidgets,
    get range() { return layout.range; },
    setRange(range) {
      layout = {...layout, range};
      void save();
    },
    destroy() { cancelGesture(); observer.disconnect(); listeners.abort(); }
  };
}
