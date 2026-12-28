// Each iframe owns its search, selection and events. Only the agenda range is a saved preference.
const caseHome = {
  records: [], found: [], query: '', f: {}, index: 0, proc: 0, confirmed: false, confirmedNumber: false,
  ready: false, error: '', events: [], day: '', agendaError: '', request: 0, firstRow: 0,
  lookup: null, direct: null, focusOnRender: false, refreshAt: 0,
};
const CASE_HOME_ICONS = {
  grid:'M5 3h4a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a2 2 0 0 1 2-2ZM15 3h4a2 2 0 0 1 2 2v4a1 1 0 0 1-1 1h-5a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1ZM4 14h5a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H5a2 2 0 0 1-2-2v-4a1 1 0 0 1 1-1ZM17.5 14v7M14 17.5h7',
  swap:'M3 8h17l-4-4M21 16H4l4 4',
  rows:'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM3 10h18M7 15h10',
  columns:'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM3 10h18M12 10v10',
  mail:'M4 5h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM3 6l9 7 9-7',
  inbox:'M2 13 6 4h12l4 9v5a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2ZM2 13h6l1.5 3h5l1.5-3h6',
  chat:'M7 19 3 21l1-5a9 9 0 1 1 3 3ZM8 10h8M8 14h5',
  find:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0ZM15 15l6 6',copy:'M9 7V4.5A1.5 1.5 0 0 1 10.5 3h9A1.5 1.5 0 0 1 21 4.5v9a1.5 1.5 0 0 1-1.5 1.5h-2 M5 9h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2Z',right:'M9 5l7 7-7 7',jump:'M5 19 19 5M6 5h13v13',phone:'M4.5 3h4l1.8 5-2.4 2.2a16 16 0 0 0 6 6l2.1-2.4 5 1.7v4q0 2-2.2 1.7A18.5 18.5 0 0 1 2.8 5q-.3-2 1.7-2Z',check:'M4 13l5 5L20 6',doc:'M4 4a2 2 0 0 1 2-2h8l6 6v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2ZM13 2v7h7M8 13h8M8 17h6',clip:'M20 11.5 11 20.4A5.7 5.7 0 0 1 3 12.3L13 2.5a4 4 0 0 1 5.6 5.7l-9.7 9.5a2.25 2.25 0 0 1-3.2-3.2l9.1-8.8',cal:'M5 5h14a2 2 0 0 1 2 2v13a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V7a2 2 0 0 1 2-2ZM7.5 2v6m9-6v6M3 11h18M8 15h1m4 0h3',file:'M13 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-8 M10 14l1-4 8-8 3 3-8 8z',book:'M12 6q-5-3-10-1v14q5-2 10 1 5-3 10-1V5Q17 3 12 6v14',folder:'M3 19V5a1.5 1.5 0 0 1 1.5-1.5h5l2.7 3H20A1.5 1.5 0 0 1 21.5 8v11A1.5 1.5 0 0 1 20 20.5H4.5A1.5 1.5 0 0 1 3 19Z',bell:'M18 9a6 6 0 0 0-12 0c0 6-3 6-3 8h18c0-2-3-2-3-8M10 21h4',dot:'M6 12h.1M12 12h.1M18 12h.1',page:'M5 3h14v18H5z M9 8h6M9 12h5M9 16h3',plus:'M4 12h16M12 4v16'};
function caseHomeIcon(name, size = 16) {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${CASE_HOME_ICONS[name]}"/></svg>`;
}
function caseHomeBtn(html, act, ref = '', cls = '', label = '') {
  const hint = label ? ` title="${esc(label)}" aria-label="${esc(label)}"` : '';
  return `<button type="button" data-act="${esc(act)}" data-ref="${esc(ref)}" class="${esc(cls)}"${hint}>${html}</button>`;
}
function caseHomeCopyBtn(value, label) {
  return value ? caseHomeBtn(caseHomeIcon('copy', 15), 'copy', value, 'copy', '复制' + label) : '';
}
function caseHomeSelected() {
  const h = caseHome;
  return h.found[h.index]?.c.raw || null;
}
function caseHomePanel(title, html, options = {}) {
  const dlg = $('caseHomePanel');
  if (!dlg || activeTab !== 'home') return;
  caseHomeCloseStages();
  const {layout = 'note', icon = 'doc', subtitle = '', search = '', back = null} = options;
  dlg.inboxReturn = back;
  const btn = caseHomeBtn, ic = caseHomeIcon;
  const close = '<i class="apex-close-icon" aria-hidden="true"></i>';
  dlg.className = 'hp-' + layout;
  dlg.innerHTML = `<header class="hp-head">
    ${back ? btn(ic('right',19),'inboxBack','','hp-back','返回收件列表') : ''}
    <span class="hp-emblem">${ic(icon,21)}</span>
    <div class="hp-heading"><h2 id="homePanelTitle" tabindex="-1" autofocus>${esc(title)}</h2>
      ${subtitle ? `<small>${esc(subtitle)}</small>` : ''}</div>
    ${search ? `<label class="hp-search">${ic('find',17)}<input autocomplete="off" spellcheck="false" aria-label="${esc(search)}" placeholder="${esc(search)}"></label>` : ''}
    ${btn(close,'close','','hp-close','关闭')}</header>
    <div class="hp-body">${html}</div>`;
  if (!dlg.open) dlg.showModal();
  dlg.querySelector?.('h2')?.focus({ preventScroll: true });
  dlg.scrollTop = 0;
  return dlg;
}
function caseHomeClosePanel() {
  $('caseHomePanel')?.close();
}
function caseHomeDismissPanel() {
  const back = $('caseHomePanel')?.inboxReturn;
  if (back) return caseHomeAllDeliveries(back);
  caseHomeClosePanel();
}
function caseHomeSelection() {
  const c = caseHome.found[caseHome.index]?.c;
  if (!c) return null;
  const {no, label, court} = c.numbers[caseHome.proc];
  return {id:c.id, no, label, court};
}
function leaveCaseHome() {
  caseHome.bucketObserver?.disconnect();
  caseHome.bucketObserver = null;
  caseHome.layout?.destroy();
  caseHome.layout = null;
  caseHome.request++;
  caseHomeCloseStages();
  caseHomeClosePanel();
  caseHome.mailReturn = null;
  caseHome.lookup = null;
  caseHome.focusOnRender = false;
  // Retain the lookup and exact procedure, without pinning every old case
  // (or the old snapshot) in a tab that now displays a different view.
  caseHome.restoreSelection = caseHomeSelection();
  caseHome.records = [];
  caseHome.found = [];
  caseHome.widgetSnapshot = null;
  caseHome.ready = false;
  caseHome.copy = '';
}
function renderCaseHome() {
  if (!$('caseHome')) {
    const btn = caseHomeBtn, ic = caseHomeIcon;
    const searchKey = window.parent.shortcutActionLabel?.('focus_search') || (/Mac/.test(navigator.platform) ? '⌘ F' : 'Ctrl + F');
    $('content').innerHTML = `<div id="caseHome" class="case-home">
      <div class="group">
        <section class="panelx" id="homeCases">
          <div class="finder"><div class="quick">${ic('find',18)}
            <input data-apex-page-search id="searchQ" autocomplete="off" spellcheck="false" placeholder="速查案件、案号、当事人或经办人" aria-label="案件速查" value="${esc(caseHome.query)}">
            ${btn('<i class="apex-close-icon-sm" aria-hidden="true"></i>','clear','','tiny','清空搜索')}<kbd>${esc(searchKey)}</kbd>
          </div><div class="tips"><span><kbd>↑ ↓</kbd>切换案件</span><span id="instruction" aria-live="polite"></span></div></div>
          <div class="head"><div class="fl" id="leftTitle"></div><div class="fl">
            <button class="home-customize" type="button" title="编辑首页布局" aria-label="编辑首页布局">${ic('grid',16)}<span>布局</span></button>
            <div class="fl" id="allnav"></div></div></div>
          <div class="casebucket" id="bucket" role="region" aria-labelledby="leftTitle"></div>
        </section>
        <section id="dataView" class="panelx details" aria-live="polite"></section>
      </div>
      ${caseHomeDivider()}
      <div class="bottom" id="homeFeeds"></div>
      <dialog id="caseHomePanel" aria-labelledby="homePanelTitle"></dialog>
    </div>`;
    caseHome.layout = bindCaseHomeLayout($('caseHome'));
    const search = $('searchQ');
    search.addEventListener('input', e => { if (!e.isComposing) caseHomeSearchInput(); });
    search.addEventListener('compositionend', caseHomeSearchInput);
    search.addEventListener('keydown', caseHomeKeys);
    const bucket = $('bucket');
    bucket.addEventListener('scroll', caseHomeScrollRows, {passive:true});
    // Only vary the number of whole rows. The virtual spacers use the same height as the rows.
    let rowHeight = 0, rows = 0;
    caseHome.bucketObserver = new ResizeObserver(([entry]) => {
      const available = entry.contentRect.height;
      if (!available || caseHome.query.trim()) return;
      const count = Math.max(1, Math.min(Math.floor(available / 58), Math.round(available / 66)));
      const first = rowHeight ? Math.round(bucket.scrollTop / rowHeight) : 0;
      const selected = caseHome.index;
      const inView = selected >= first && selected < first + rows;
      if (count !== rows) bucket.style.setProperty('--rows',count);
      rows = count;
      const height = bucket.querySelector('.liner')?.getBoundingClientRect().height;
      if (!height) return;
      // Keep a visible selection on screen without pulling a manually scrolled list back to it.
      const next = inView ? Math.max(first, selected - count + 1) : first;
      if (rowHeight && (rowHeight !== height || next !== first)) bucket.scrollTop = next * height;
      rowHeight = height;
      caseHomeScrollRows();
    });
    caseHome.bucketObserver.observe(bucket);
    $('caseHome').addEventListener('keydown', e => {
      if (e.key === 'ArrowDown' && e.target.matches('.hp-switch')) {
        e.preventDefault();
        return caseHomeProcedures(e.target, true);
      }
      if (e.key === 'Escape' && caseHome.lookup && e.target !== search && !$('caseHomePanel').open) caseHomeKeys(e);
    });
    $('caseHome').addEventListener('click', caseHomeAction);
    $('caseHomePanel').addEventListener('close', e => { if (!e.currentTarget.open) {
        e.currentTarget.agendaEvents = null;
        e.currentTarget.inboxReturn = null;
        e.currentTarget.replaceChildren();
      } });
    $('caseHomePanel').addEventListener('click', e => {
      if (e.target === e.currentTarget) caseHomeDismissPanel();
    });
    $('caseHomePanel').addEventListener('cancel', e => {
      if (!e.currentTarget.inboxReturn) return;
      e.preventDefault();
      caseHomeDismissPanel();
    });
    if (caseHome.focusOnRender) {
      caseHome.focusOnRender = false;
      search.focus();
      search.select();
    }
  }
  caseHomeRenderRecords();
  caseHomeAgenda();
}
function caseHomeRenderRecords(snapshot = state.offlineSnapshot) {
  if (activeTab !== 'home' || !$('caseHome')) return;
  const h = caseHome;
  // Mail/visibility updates re-rank the same records. Never silently roll back
  // to an older cached phone number after a failed IndexedDB write.
  if (h.onlineSnapshot && !state.offlineMode && !pendingCaseOps().length) {
    snapshot = h.onlineSnapshot;
  }
  h.ready = !!snapshot?.cases?.active;
  // A fresh response replaces the snapshot. Local writes clear the validator.
  const same = h.widgetSnapshot === snapshot && (snapshot?.serverEtag || snapshot === h.onlineSnapshot);
  const previous = same ? h.records : null;
  h.records = h.ready ? caseHomeRecords(snapshot, previous) : [];
  h.total = snapshot?.cases?.active?.length;
  h.widgetSnapshot = snapshot;
  // A scrolled list can have its own ordering. Reconcile it when returning to
  // the top even if the latest ranking itself has not changed.
  const unchanged = previous && !h.keptOrder && $('bucket').homeWindow?.error === h.error &&
    previous.length === h.records.length && previous.every((old, i) => {
      const c = h.records[i];
      return c.numbers === old.numbers && c.reason === old.reason && c.last === old.last;
    });
  if (unchanged) caseHomeCaseAgenda();
  else caseHomeRows(true);
  h.layout?.refreshWidgets();
}
function caseHomeReceiveSnapshot(snapshot, { cached = true } = {}) {
  caseHome.onlineSnapshot = cached ? null : snapshot;
  caseHome.error = cached ? '' : '离线缓存未更新，请检查本机存储';
  caseHomeRenderRecords(cached ? snapshot : state.offlineSnapshot);
}
function caseHomeSnapshotFailed() {
  caseHome.error = caseHome.ready ? '刷新未完成，请核对缓存时间' : '案件读取失败，请刷新重试';
  if (!$('caseHome')) return;
  caseHomeRows(true);
  caseHome.layout?.refreshWidgets();
}
function caseHomeRefreshFeeds() {
  const root = $('homeFeeds');
  if (!root || activeTab !== 'home') return;
  const inbox = root.querySelector('.inbox .home-card-body'), net = root.querySelector('.net .home-card-body');
  for (const [body, render] of [[inbox, caseHomeDeliveryHtml], [net, caseHomeOnlineHtml]]) {
    if (!body) continue;
    const html = render();
    if (body.feedHtml === html && !body.querySelector('[data-act="retryFeeds"]:disabled')) continue;
    body.innerHTML = html;
    body.feedHtml = html;
  }
  caseHomeRenderRecords();
  caseHomeAgenda();
}
async function loadCaseHome(refresh) {
  const h = caseHome, seq = ++h.request;
  h.day = formatDateInput(new Date());
  h.refreshAt = Date.now();
  const end = formatDateInput(addDays(new Date(), 29));
  // Initial boot already starts snapshot validation after the pending edits have been flushed.
  const tasks = [
    api(`/api/case-manager/events?start=${h.day}&end=${end}&limit=3000`).then(data => {
      if (seq !== h.request) return;
      h.events = data.items || [];
      h.agendaLoaded = true;
      h.agendaError = '';
      caseHomeAgenda();
      caseHomeCaseAgenda();
    }, () => {
      if (seq !== h.request) return;
      h.events = [];
      h.agendaError = '近期安排读取失败，请刷新重试';
      caseHomeAgenda();
      caseHomeCaseAgenda();
    }),
    caseHomeLoadDeliveries(refresh),
  ];
  if (refresh && !state.offlineMode && !pendingCaseOps().length) tasks.push(syncOfflineSnapshot(true));
  await Promise.all(tasks);
}
async function refreshCaseManagerPage(button) {
  if (button.hasAttribute('aria-busy')) return;
  button.setAttribute('aria-busy', 'true');
  button.classList.add('busyq');
  try {
    if (activeTab === 'home' && window.frameElement && !state.offlineMode) void window.parent.loadHomeReminderCenter?.();
    await refreshAll();
  } catch (error) {
    toast(error.message || '刷新失败，请重试');
  } finally {
    button.classList.remove('busyq');
    button.removeAttribute('aria-busy');
  }
}
function caseHomeVisible() {
  return activeTab === 'home' && $('caseHome') && window.ApexLifecycle?.active !== false && !document.hidden;
}
let caseHomeResumeTimer;
function caseHomeResume(event) {
  clearTimeout(caseHomeResumeTimer);
  if (!caseHomeVisible() || event.detail?.active === false) {
    caseHome.layout?.cancelGesture();
    return caseHomeCloseStages();
  }
  caseHome.layout?.sync();
  if (caseHome.mailReturn) {
    const restore = caseHome.mailReturn;
    caseHome.mailReturn = null;
    if (!caseHomeHasOverlay()) caseHomeAllDeliveries(restore);
  }
  // Another case tab may have saved changes seconds ago. Validate via ETag
  // only once the user has settled on this tab, not on every focus/click.
  const request = caseHome.request;
  caseHomeResumeTimer = setTimeout(() => {
    if (request === caseHome.request && caseHomeVisible() && window.__apexCaseManagerInteractive) {
      void loadCaseHome(true);
    }
  }, 180);
}
window.addEventListener('apex:page-visibility', caseHomeResume);
window.addEventListener('focus', event => {
  if (caseHome.refreshAt && Date.now() - caseHome.refreshAt > 60000) caseHomeResume(event);
});
(window.ApexLifecycle?.interval || window.setInterval)(() => {
  if (!caseHomeVisible() || !caseHome.day) return;
  const newDay = caseHome.day !== formatDateInput(new Date());
  if (newDay || (!state.offlineMode && Date.now() - caseHome.refreshAt >= 30000)) {
    return loadCaseHome(newDay);
  }
}, 60000);

function caseHomeSearchInput() {
  const h = caseHome;
  h.direct = null;
  h.query = $('searchQ').value;
  h.confirmed = h.confirmedNumber = false;
  caseHomeRows(false);
}
function caseHomeRows(keep) {
  const h = caseHome, bucket = $('bucket'), typed = !!h.query.trim();
  const previous = keep && (h.restoreSelection || caseHomeSelection());
  h.restoreSelection = null;
  const top = keep ? bucket.scrollTop : 0;
  // 从收件直达的案名可能含“执行”等阶段词。输入新查询前始终按原案件 ID 定位。
  const {f, found} = h.direct
    ? caseHomeSearch(h.records.filter(c => c.id === h.direct.id), h.direct.field)
    : caseHomeSearch(h.records, h.query);
  if (h.direct?.number && found.length) {
    const row = found[0];
    row.inds = row.inds.filter(i => caseHomeCourtNumber(row.c.numbers[i].no) === h.direct.number);
    if (row.inds.length !== 1) found.length = 0;
  }
  // 用户正在向下浏览时，送达刷新或刚记下的访问不应把手边的案件调到顶部。
  h.keptOrder = top > 0;
  if (h.keptOrder) {
    const positions = new Map(h.found.map(({c}, i) => [c.id, i]));
    found.sort((a, b) => (positions.get(a.c.id) ?? positions.size) - (positions.get(b.c.id) ?? positions.size));
  }
  h.f = f;
  h.found = found;
  const index = previous ? found.findIndex(({c}) => c.id === previous.id) : -1;
  h.index = Math.max(0, index);
  const match = found[h.index];
  const proc = index < 0 ? -1 : match.c.numbers.findIndex((n, i) =>
    match.inds.includes(i) && n.no === previous.no && n.label === previous.label && n.court === previous.court);
  if (index < 0) h.confirmed = false;
  if (proc < 0) h.confirmedNumber = false;
  h.proc = proc < 0 ? match?.inds[0] || 0 : proc;
  $('homeCases').classList.toggle('isSearching', typed);
  bucket.classList.toggle('isquery', typed);
  $('caseHome').querySelector('[data-act="clear"]').hidden = !typed;
  $('leftTitle').innerHTML = typed ? `<h2>匹配案件</h2><small>共 ${found.length} 件</small>`
    : `<h2>${caseHomeBtn('手头案件','all','','handhead','查看全部案件')}</h2>`;
  const count = h.total ?? state.dashboard?.counts?.cases;
  $('allnav').innerHTML = caseHomeBtn('全部案件 ' + esc(count ?? '') + caseHomeIcon('right',13),'all','','ghost','进入案件列表');
  caseHomeDrawRows(top > 0 ? Math.min(h.firstRow, Math.max(0, found.length - CASE_HOME_WINDOW)) : 0);
  caseHomeShow(index >= 0 && proc >= 0);
  bucket.scrollTop = top;
}

// Keep one screenful of cases and a generous buffer on either side. The spacer
// heights follow the same container sizing as the rows, including divider drags.
const CASE_HOME_WINDOW = 60;
function caseHomeScrollRows() {
  const h = caseHome, bucket = $('bucket');
  if (h.found.length <= CASE_HOME_WINDOW || !bucket?.clientHeight) return;
  const top = bucket.scrollTop;
  const at = Math.floor(h.found.length * top / bucket.scrollHeight);
  const first = caseHomeWindowStart(at);
  if (first === h.firstRow) return;
  caseHomeDrawRows(first);
  caseHomeMarkRows();
  // WebKit resets scrollTop while replacing the previous window of rows.
  bucket.scrollTop = top;
}
function caseHomeWindowStart(index) {
  const step = CASE_HOME_WINDOW / 3;
  return Math.max(0, Math.min((Math.floor(index / step) - 1) * step, caseHome.found.length - CASE_HOME_WINDOW));
}
function caseHomeDrawRows(first) {
  const h = caseHome, {found} = h, bucket = $('bucket'), typed = !!h.query.trim();
  h.firstRow = first;
  const visible = found.slice(first, first + CASE_HOME_WINDOW);
  const prior = bucket.homeWindow;
  // Consecutive searches and background refreshes often keep all 60 rows.
  // Keep the nodes, including keyboard focus, when their inputs match.
  if (visible.length && prior?.first === first && prior.total === found.length &&
      prior.typed === typed && prior.error === h.error && visible.every(({c,inds}, i) => {
        const old = prior.visible[i];
        return c.numbers === old.c.numbers && inds[0] === old.inds[0] &&
          (typed || (c.reason === old.c.reason && c.last === old.c.last));
      })) return;
  bucket.homeWindow = {first, total:found.length, typed, error:h.error, visible};
  const rows = visible.map(({c,inds},offset) => {
    const i = first + offset;
    const n = c.numbers[inds[0]], series = c.raw.case_kind === 'series';
    const reason = typed ? esc(c.seriesSummary ? `${c.seriesSummary.total} 个子案` : n.no || n.court || '')
      : esc(c.reason) + (c.last ? `<span>·</span>${esc(c.last)}` : '');
    const stage = series ? '系列案' : n.stage;
    const tone = n.arbitration ? 2 : /执行/.test(stage) ? 3 : /二审/.test(stage) ? 1 : 0;
    const icon = `<span class="miniFolder ink${i%5}" aria-hidden="true"><span></span></span>`;
    const desc = `<div class="descr"><b>${esc(c.name)}</b><small><span class="stage s${tone}">${esc(stage)}</span>${reason}</small></div>`;
    const hub = series ? '系列案中台' : '案件中台';
    return `<div class="liner" data-stella-case-id="${esc(c.id)}" data-stella-case-title="${esc(c.name)}">
      ${caseHomeBtn(icon + desc,'choose',i,'cardrow',c.name)}
      ${caseHomeBtn(caseHomeIcon('jump',16),'hub',c.id,'hub','打开'+hub+' · '+c.name)}</div>`;
  });
  const gap = count => `<div class="home-case-gap" aria-hidden="true" style="--skipped:${count}"></div>`;
  const remaining = found.length - first - rows.length;
  if (first) rows.unshift(gap(first));
  if (remaining) rows.push(gap(remaining));
  const message = !h.ready ? '正在读取案件…' : h.direct ? '无法唯一定位案件或程序，请核对关联信息'
    : typed ? '未找到案件' : '暂无在办案件';
  const button = document.activeElement?.closest('#bucket .liner button');
  const focusedId = button?.closest('.liner').dataset.stellaCaseId;
  bucket.innerHTML = (h.error ? `<p class="home-error" role="status">${esc(h.error)}</p>` : '') +
    (rows.join('') || `<div class="empty">${esc(h.error ? '' : message)}${typed ? caseHomeBtn('返回手头案件','clear','','ghost') : ''}</div>`);
  if (focusedId) {
    const target = Array.from(bucket.querySelectorAll('.liner')).find(row => row.dataset.stellaCaseId === focusedId);
    target?.querySelector(button.matches('.hub') ? '.hub' : '.cardrow').focus({preventScroll:true});
  }
}
function caseHomeAnswer(n, f) {
  const value = caseHomeValue(n, f);
  const byRole = f.key === 'jphone' ? [n.judgeLabel, n.judge] : f.key === 'cphone' ? [n.clerkLabel, n.clerk] : null;
  const label = byRole ? byRole.filter(Boolean).join('　') : f.word || '案号';
  const missing = n.unassigned || (byRole && n.contacts.filter(c => c.key === (f.key === 'jphone' ? 'judge' : 'clerk')).length > 1);
  return `<div class="answer"><div class="ansname"><span class="pill">${esc(n.label)}</span><span>${esc(label)}</span></div>
    <div class="ansrow"><b>${esc(value || (missing ? '需核对案件详情' : '未登记'))}</b>
    ${value ? caseHomeBtn(caseHomeIcon('copy',15)+'复制','copy',value,'major','复制'+label) : ''}</div></div>`;
}
function caseHomeContact(person, f) {
  const {key,label,name,phone,email,pinned} = person;
  const phoneKey = key === 'judge' ? 'jphone' : key === 'clerk' ? 'cphone' : '';
  const match = (f.key === 'phones' && key != null && phone) || (key && (f.key === phoneKey || f.key === key));
  const avatar = Array.from(name || label || '—')[0];
  const pin = pinned ? `<span class="contact-pin-mark" role="img" aria-label="已置顶" title="已置顶">${contactPinIcon()}</span>` : '';
  const value = phone || email;
  const copy = caseHomeCopyBtn(value, (pinned && name ? name : label) + (phone ? '电话' : '邮箱'));
  const address = value ? caseHomeIcon(phone ? 'phone' : 'mail', 13) +
    `<span title="${esc(value)}" class="${match && f.key === phoneKey ? 'hit':''}">${esc(value)}</span>` : '暂无电话';
  return `<div class="info contactBlock ${key || ''}${match ? ' rowhit' : ''}">
    <span class="portrait" aria-hidden="true">${esc(avatar)}</span>
    <div class="pers"><div class="whoRow"><span class="val" title="${esc(name || '')}">${esc(name || (pinned ? '未命名' : '未登记'))}</span>
      <label title="${esc(label)}">${pin}${esc(label)}</label></div>
    <div class="phone">${address}${copy}</div></div></div>`;
}
function caseHomeStageSelector(c, n, proc) {
  const list = c.numbers;
  if (list.length === 1) return `<span class="stage" title="${esc(n.stage)}">${esc(n.stage)}</span>`;
  if (list.length <= 3 && list.map(x => x.label).join('').length <= 10) {
    return `<div class="chooser" role="group" aria-label="办理程序">${list.map((x,i) =>
      caseHomeBtn(esc(x.label),'stage',i,i===proc?'active':'',x.label+' '+x.no)).join('')}</div>`;
  }
  return `<button type="button" class="hp-switch" data-act="procedures" aria-expanded="false"
    aria-label="切换办理程序，当前${esc(n.label)}，共 ${list.length} 项">
    <span>${esc(n.label)}</span><small>共 ${list.length} 项</small>${caseHomeIcon('right',12)}</button>`;
}

// 仅在当前面板或菜单内筛选已加载的记录。保留原行和源记录标识，避免刷新后按位置打开别的记录。
function caseHomeFilterPanel(dialog, restore) {
  const input = dialog?.querySelector?.('.hp-search input');
  if (!input) return;
  const rows = Array.from(dialog.querySelectorAll('.hp-row'));
  const filters = dialog.querySelectorAll('[data-filter]');
  const status = dialog.querySelector('.hp-count');
  const list = dialog.querySelector('.hp-list');
  const empty = dialog.querySelector('.hp-empty');
  let filter = restore?.filter || 'all';
  const apply = () => {
    const words = input.value.trim().split(/\s+/).map(caseHomeNorm).filter(Boolean);
    let count = 0;
    for (const row of rows) {
      const inGroup = filter === 'all' || row.dataset.group === filter || (filter === 'pending' && row.dataset.pending);
      const text = caseHomeNorm(row.textContent + (row.dataset.search || ''));
      row.hidden = !inGroup || !words.every(word => text.includes(word));
      if (!row.hidden) count++;
    }
    filters.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.filter === filter)));
    if (status) status.textContent = `${count} 条`;
    if (rows.length) empty.hidden = count > 0;
    list.scrollTop = 0;
  };
  input.value = restore?.query || '';
  input.addEventListener('input', apply);
  input.addEventListener('keydown', e => {
    if (e.isComposing || e.keyCode === 229) return;
    const visible = rows.filter(row => !row.hidden);
    if (e.key === 'Enter' && visible.length === 1) {
      e.preventDefault();
      e.stopPropagation();
      visible[0].click();
    }
    if (e.key === 'ArrowDown' && visible.length) {
      e.preventDefault();
      visible[0].focus();
    }
  });
  filters.forEach(b => b.addEventListener('click', () => { filter = b.dataset.filter; apply(); }));
  apply();
  if (restore) {
    list.scrollTop = restore.top;
    dialog.querySelector('.hp-body').scrollTop = restore.bodyTop;
    rows.find(row => !row.hidden && row.dataset.ref === restore.ref)?.focus({preventScroll:true});
  }
}
let homeStageMenu, homeStageTimer;
function caseHomeCloseStages() {
  if (!homeStageTimer && !homeStageMenu) return;
  clearTimeout(homeStageTimer);
  homeStageTimer = null;
  if (!homeStageMenu) return;
  const {trigger, menu, controller} = homeStageMenu;
  homeStageMenu = null;
  controller.abort();
  trigger.setAttribute('aria-expanded', 'false');
  trigger.removeAttribute('aria-controls');
  menu.remove();
}
function caseHomePositionStages(event) {
  if (!homeStageMenu) return;
  const {menu,trigger} = homeStageMenu;
  const box = trigger.getBoundingClientRect();
  const bottom = innerHeight - parseFloat(getComputedStyle(menu).getPropertyValue('--hp-bottom'));
  if (event?.type === 'scroll') {
    const bounds = $('dataView').getBoundingClientRect();
    if (box.top >= Math.min(bounds.bottom, bottom) ||
        box.bottom <= Math.max(bounds.top, $('caseHome').getBoundingClientRect().top)) {
      return caseHomeCloseStages();
    }
  }
  const above = box.top - 18, below = bottom - box.bottom - 8;
  const flip = below < 270 && above > below;
  const x = box.left + (box.width - menu.offsetWidth) / 2;
  menu.classList.toggle('hp-above', flip);
  menu.style.left = Math.max(12, Math.min(x, innerWidth - menu.offsetWidth - 12)) + 'px';
  menu.style.top = flip ? 'auto' : (box.bottom + 8) + 'px';
  menu.style.bottom = flip ? (innerHeight - box.top + 8) + 'px' : 'auto';
  menu.style.maxHeight = Math.min(398, flip ? above : below) + 'px';
}
function caseHomeStageLeave(e) {
  if (e.pointerType !== 'mouse') return;
  clearTimeout(homeStageTimer);
  // 悬停预览随鼠标收起。开始输入或用键盘选项后，窗口缩放和移开指针都不应丢失查询。
  homeStageTimer = homeStageMenu ? setTimeout(() => {
    if (!homeStageMenu.menu.contains(document.activeElement)) caseHomeCloseStages();
  }, 210) : null;
}
function caseHomeStageKey(c) {
  return JSON.stringify([c.id, caseHome.proc, c.numbers.map(n => [n.label, n.no, n.court])]);
}
function caseHomeBindStages(trigger, c, keep) {
  if (!homeStageMenu) {
    clearTimeout(homeStageTimer);
    homeStageTimer = null;
  } else {
    // 收件刷新也会重绘详情。程序未变时保留正在输入的查询、焦点和滚动位置。
    if (!keep || !trigger || homeStageMenu.key !== caseHomeStageKey(c)) caseHomeCloseStages();
    else {
      homeStageMenu.trigger = trigger;
      trigger.setAttribute('aria-expanded','true');
      trigger.setAttribute('aria-controls',homeStageMenu.menu.id);
      caseHomePositionStages();
    }
  }
  if (!trigger?.addEventListener) return;
  trigger.addEventListener('pointermove', e => {
    if (e.pointerType !== 'mouse' || e.buttons) return;
    if (homeStageMenu) {
      clearTimeout(homeStageTimer);
      homeStageTimer = null;
    } else if (!homeStageTimer) {
      homeStageTimer = setTimeout(() => caseHomeProcedures(trigger), 90);
    }
  });
  trigger.addEventListener('pointerleave', caseHomeStageLeave);
}
function caseHomeProcedures(trigger, focus = false) {
  clearTimeout(homeStageTimer);
  homeStageTimer = null;
  const c = caseHome.found[caseHome.index]?.c;
  if (!trigger.isConnected || !caseHomeVisible() || !c || caseHomeHasOverlay()) return;
  if (homeStageMenu) {
    if (focus) homeStageMenu.menu.querySelector('input').focus({preventScroll:true});
    return;
  }
  const menu = document.createElement('div');
  menu.id = 'caseHomeStages';
  menu.setAttribute('role','group');
  menu.setAttribute('aria-label','切换办理程序');
  const rows = c.numbers.map((n,i) => {
    const selected = i === caseHome.proc;
    const ref = JSON.stringify([c.id, i, n.label, n.no, n.court]);
    return `<button type="button" class="hp-row${selected?' hp-current':''}" aria-pressed="${selected}"
        data-act="procedure" data-ref="${esc(ref)}">
      <span>${esc(n.stage)}</span>
      <span><b>${esc(n.no || '案号未登记')}</b><small>${esc(n.court || '机构未登记')}</small></span>
      ${selected ? caseHomeIcon('check',17) : ''}</button>`;
  }).join('');
  menu.innerHTML = `<label class="hp-search">${caseHomeIcon('find',16)}
      <input autocomplete="off" spellcheck="false" aria-label="查找办理程序" placeholder="查找阶段、案号或机构">
      <small class="hp-count" aria-live="polite"></small></label>
    <div class="hp-list">${rows}<div class="hp-empty" hidden>没有匹配的办理程序</div></div>`;
  $('caseHome').append(menu);
  const controller = new AbortController();
  const options = {capture:true, signal:controller.signal};
  homeStageMenu = {trigger, menu, controller, key:caseHomeStageKey(c)};
  trigger.setAttribute('aria-expanded','true');
  trigger.setAttribute('aria-controls',menu.id);
  caseHomeFilterPanel(menu);
  caseHomePositionStages();
  const input = menu.querySelector('input');
  menu.querySelector('.hp-current')?.scrollIntoView({block:'nearest'});
  if (focus) input.focus({preventScroll:true});
  menu.addEventListener('pointerenter', () => clearTimeout(homeStageTimer));
  menu.addEventListener('pointerleave', caseHomeStageLeave);
  const outside = e => {
    if (!menu.contains(e.target) && !homeStageMenu.trigger.contains(e.target)) caseHomeCloseStages();
  };
  document.addEventListener('pointerdown', outside, options);
  document.addEventListener('focusin', outside, options);
  const dismiss = () => {
    if (menu.contains(document.activeElement)) homeStageMenu.trigger.focus({preventScroll:true});
    caseHomeCloseStages();
  };
  input.addEventListener('apex:search-dismiss', dismiss);
  document.addEventListener('keydown', e => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      dismiss();
    } else if (menu.contains(e.target) && e.target !== input && ['ArrowUp','ArrowDown'].includes(e.key)) {
      e.preventDefault();
      const rows = Array.from(menu.querySelectorAll('.hp-row:not([hidden])'));
      const next = rows.indexOf(e.target) + (e.key === 'ArrowUp' ? -1 : 1);
      (rows[next] || input).focus();
    }
  }, options);
  window.addEventListener('resize', caseHomePositionStages, options);
  // 只处理窗口失焦。菜单内从搜索框移到选项也会触发元素的 blur。
  window.addEventListener('blur', caseHomeCloseStages, {signal:controller.signal});
  document.addEventListener('scroll', e => {
    if (e.target.contains(homeStageMenu.trigger)) caseHomePositionStages(e);
  }, options);
}
function caseHomeMarkRows() {
  const h = caseHome;
  $('bucket').querySelectorAll('.liner').forEach((r, offset) => {
    const i = h.firstRow + offset;
    const row = r.querySelector('.cardrow');
    if (i !== h.index && row.getAttribute('aria-pressed') === 'false') return;
    r.classList.toggle('chosen', i === h.index);
    row.classList.toggle('act', i === h.index);
    row.setAttribute('aria-pressed', String(i === h.index));
    const { c, inds } = h.found[i];
    if (c.numbers.length > 1 && c.raw.case_kind !== 'series') {
      const n = c.numbers[i === h.index ? h.proc : inds[0]];
      const badge = row.querySelector('.stage');
      badge.textContent = n.stage;
      if (h.query.trim()) badge.parentElement.replaceChildren(badge, n.no || n.court || '');
    }
  });
}
// The compact section choice belongs to this case tab, independent of its saved layout.
function caseHomeSection(section) {
  const details = $('dataView');
  if (!section) {
    const key = caseHome.f.key;
    if (['phones','judge','clerk','jphone','cphone'].includes(key)) section = 'contacts';
    else if (key === 'party' || key === 'parties') section = 'parties';
    else section = $('caseHome').dataset.summary === 'agenda' ? 'dates' : 'parties';
  }
  details.dataset.section = section;
  for (const button of details.querySelectorAll('.summary-sections button')) {
    button.setAttribute('aria-pressed', String(button.dataset.ref === section));
  }
}
function caseHomeSeriesFacts(c) {
  const {total, active} = c.seriesSummary;
  const cause = c.raw.case_type || '系列案';
  const progress = c.raw.current_stage?.trim();
  return `<div class="facts home-series-facts">
    <div class="home-series-info">
      <strong title="${esc(cause)}">${esc(cause)}</strong>
      ${progress ? `<span title="${esc(progress)}">系列阶段 · ${esc(progress)}</span>` : ''}
    </div>
    <div class="home-series-counts">
      <span>子案 <b>${total}</b></span><span>在办 <b>${active}</b></span>
    </div>
  </div>`;
}
// One set of filled symbols for the selected case. The list keeps its lightweight jump glyphs.
const CASE_HOME_ACTION_ART = {
  hub: `<rect x="3" y="3" width="11.5" height="15.5" rx="3.4"/>
    <rect x="17.5" y="3" width="11.5" height="9" rx="3.4" opacity=".76"/>
    <rect x="3" y="21.5" width="11.5" height="7.5" rx="3.2" opacity=".76"/>
    <rect x="17.5" y="15" width="11.5" height="14" rx="3.4"/>`,
  detail: `<rect x="5" y="3" width="20" height="25" rx="4.5" transform="rotate(-11 15 16)" opacity=".45"/>
    <path d="M12 3h8l7 7v15q0 5-5 5H12q-5 0-5-5V8q0-5 5-5Z"/>
    <path d="M20 3v4q0 3 3 3h4Z" fill="white" opacity=".78"/>
    <path d="M12 14h10m-10 5h10m-10 5h6" fill="none" stroke="white" stroke-width="1.8" stroke-linecap="round"/>`,
  folder: `<path d="M2 9q0-5 5-5h4q2 0 3 1l2 2h9q5 0 5 5v10q0 5-5 5H7q-5 0-5-5Z" fill="currentColor"/>
    <rect x="4" y="9" width="24" height="13" rx="2" fill="white" transform="rotate(-3 16 16)"/>
    <rect x="1.5" y="11" width="29" height="17" rx="4" stroke="white" stroke-opacity=".45" stroke-width=".65"/>`,
  onlineCase: `<path d="M14 3q2-1 4 0l11 6q2 1.2.3 3H2.7Q1 10.2 3 9Z"/>
    <circle cx="16" cy="8" r="1.6" fill="white" opacity=".88"/>
    <rect x="5" y="13.5" width="3.5" height="11" rx="1.3"/><rect x="14.25" y="13.5" width="3.5" height="11" rx="1.3"/>
    <rect x="23.5" y="13.5" width="3.5" height="11" rx="1.3"/><rect x="2" y="26" width="28" height="3.5" rx="1.75"/>`,
  seriesTable: `<rect x="2" y="4" width="28" height="24" rx="5"/>
    <path d="M3 11h26M3 19h26M11 11v16" fill="none" stroke="white" stroke-width="1.6"/>`,
};
function caseHomeActions(c, n) {
  const series = c.raw.case_kind === 'series';
  const action = (act, title, short, note, hint) => {
    const icon = `<svg viewBox="0 0 32 32" fill="url(#case-art-${act})" aria-hidden="true">
      <defs><linearGradient id="case-art-${act}" x2=".25" y2="1">
        <stop stop-color="var(--art-light)"/><stop offset="1" stop-color="currentColor"/>
      </linearGradient></defs>${CASE_HOME_ACTION_ART[act]}</svg>`;
    const text = `<span><span class="action-title">${title}</span><span class="action-short">${short}</span><small>${note}</small></span>`;
    return caseHomeBtn(icon + text, act, c.id, 'case-action', hint || title + ' · ' + note);
  };
  const hub = series ? action('hub','系列案中台','中台','查看子案进度')
    : action('hub','案件中台','中台','整理时间轴与证据');
  const detail = series ? action('detail','系列案详情','详情','打开默认页面')
    : action('detail','案件详情','详情','查看与编辑资料','查看案件详情');
  const folder = Number(c.id) > 0 ? action('folder','案件文件夹','文件夹','打开本地材料','打开本地案件文件夹') : '';
  const records = series ? action('seriesTable','子案主表','子案表','查看子案信息','查看子案信息主表')
    : !n.arbitration && n.no ? action('onlineCase','一张网记录','一张网','查看送达与阅卷') : '';
  return `<div class="case-actions" role="group" aria-label="本案快捷操作">${hub}${detail}${folder}${records}</div>`;
}
function caseHomeShow(keep = false, section = null) {
  const h = caseHome, match = h.found[h.index], f = h.f, details = $('dataView');
  const hint = $('instruction');
  const partyTop = keep ? details.querySelector('.people')?.scrollTop : 0;
  const contactTop = keep ? details.querySelector('.contacts')?.scrollTop : 0;
  const agendaTop = keep ? details.querySelector('.case-dates')?.scrollTop : 0;
  caseHomeMarkRows();
  $('echo')?.remove();
  h.copy = '';
  if (!match) {
    caseHomeCloseStages();
    hint.textContent = '';
    details.innerHTML = `<div class="empty">${h.ready ? '选择案件查看资料' : ''}</div>`;
    return;
  }
  const {c, inds} = match, n = c.numbers[h.proc];
  const choose = !h.confirmed && h.found.length > 1;
  const stage = !h.confirmedNumber && inds.length > 1;
  if (!choose && !stage) h.copy = caseHomeValue(n, f);
  hint.innerHTML = choose ? '请选择案件' : stage ? '请选择办理程序' : h.copy ? `<kbd>↵</kbd>复制${esc(f.word || '案号')}` : c.seriesSummary ? '可在子案主表查看案号' : '请核对案件详情';
  const field = (label, key, action = '') => `<div class="info">
    <div class="fact-label"><label>${esc(label)}</label>${action}</div>
    <div class="field"><span title="${esc(n[key])}" class="val${key==='no'?' case-number':''}${f.key===key?' hit':''}${key==='no' && n.no.startsWith('（')?' full-width-number':''}">${esc(n[key] || '未登记')}</span>
      ${caseHomeCopyBtn(n[key],label)}</div></div>`;
  const people = caseHomeValue(n,{key:'parties',word:''});
  const partyRows = n.parties.map(p => {
    const hit = f.key === 'parties' || (f.key === 'party' && (f.word === '委托人' ? p.client : f.word === p.role));
    return `<div class="info"><label title="${esc(p.role)}">${esc(p.role)}</label><span title="${esc(p.name)}" class="val${hit?' hit':''}">${esc(p.name)}</span>
      ${p.client && p.role !== '委托人' ? '<span class="client">委托人</span>' : ''}${caseHomeCopyBtn(p.name,p.role)}</div>`;
  });
  const contacts = caseHomeDisplayContacts(c, n);
  const registered = contacts.filter(p => p.name || p.phone || p.email).length;
  details.innerHTML = `<div class="head"><h2 title="${esc(c.name)}">${esc(c.name)}</h2>
      ${caseHomeActions(c,n)}</div>
    <div class="vdetails">
      ${c.seriesSummary ? caseHomeSeriesFacts(c) : `<div class="facts">${field('案号','no',caseHomeStageSelector(c,n,h.proc))}${field(n.courtLabel,'court')}</div>`}
      <div class="summary-sections" role="group" aria-label="本案资料">
        ${caseHomeBtn('日程','section','dates','','本案日程 · 未来 30 天 · 全部程序')}
        ${caseHomeBtn('当事人 <small>'+partyRows.length+'</small>','section','parties')}
        ${caseHomeBtn('联系人 <small>'+registered+'</small>','section','contacts')}
      </div>
      <section id="caseDates" aria-label="本案日程"></section>
      <section class="party-section">
        <div class="participants"><h3>当事人 <small>${partyRows.length}</small></h3>
          ${people ? caseHomeBtn(caseHomeIcon('copy',14)+'复制全部','copy',people,'backnote','复制全部当事人') : ''}</div>
        <div class="party-space"><div class="people">${partyRows.join('') || '<small>暂无登记的当事人</small>'}</div></div>
      </section>
      <section class="contact-section">
        <div class="participants"><h3>联系人${registered ? ` <small>${registered}</small>` : ''}</h3>
          ${n.unassigned ? caseHomeBtn('另有联系方式待核对'+caseHomeIcon('jump',13),'reviewContacts',c.id,'backnote unassigned','另有联系方式待核对，展开联系与备忘') : ''}</div>
        <div class="contacts">${contacts.map(p=>caseHomeContact(p,f)).join('') || '<small class="home-series-empty">暂无公共联系人</small>'}</div>
      </section>
    </div>`;
  caseHomeSection(keep ? details.dataset.section : section);
  caseHomeCaseAgenda(agendaTop);
  if (partyTop) details.querySelector('.people').scrollTop = partyTop;
  if (contactTop) details.querySelector('.contacts').scrollTop = contactTop;
  caseHomeBindStages(details.querySelector('.hp-switch'), c, keep);
  if (h.query.trim() && h.found.length === 1) {
    if (c.seriesSummary && !h.copy) return;
    const opts = ['案号', n.arbitration?'仲裁机构':'法院', '当事人', n.arbitration?'仲裁员电话':'法官电话', n.arbitration?'秘书电话':'书记员电话'];
    const extra = document.createElement('div');
    extra.id = 'echo';
    extra.innerHTML = c.seriesSummary ? caseHomeAnswer({...n,label:'系列案'},f)
      : (h.confirmedNumber ? [h.proc] : inds).map(i => caseHomeAnswer(c.numbers[i],f)).join('') +
        `<div class="try">${opts.map(t=>caseHomeBtn(t,'shortcut',t,t===f.word?'on':'')).join('')}</div>`;
    $('bucket').append(extra);
  }
}
function caseHomeCaseAgenda(scroll) {
  const panel = $('caseDates');
  if (!panel || $('caseHome').dataset?.summary !== 'agenda') return;
  const item = caseHomeSelected();
  if (!item) return;
  const top = scroll ?? panel.querySelector('.case-dates')?.scrollTop;
  const {html, count} = caseHomeAgendaRows(30, false, item);
  const add = Number(item.id) > 0 && !state.offlineMode
    ? caseHomeBtn(caseHomeIcon('plus',14)+'待办','caseTodo',item.id,'backnote','为本案新建待办') : '';
  panel.innerHTML = `<div class="participants"><h3>${caseHomeBtn('本案日程'+caseHomeIcon('right',13),'casePlan',item.id,'','查看本案未来 30 天日程')}</h3>${add}</div>
    <small>未来 30 天 · 全部程序${count ? ' · '+count+' 项' : ''}</small>
    <div class="case-dates">${html}</div>`;
  if (top) panel.querySelector('.case-dates').scrollTop = top;
}
function caseHomeAgendaRows(range, expanded, item) {
  const h = caseHome, today = parseDateLoose(h.day) || new Date();
  const end = addDays(today, range - 1);
  const todayKey = formatDateInput(today), tomorrow = formatDateInput(addDays(today,1));
  const last = formatDateInput(end);
  const dayText = d => `${d.getMonth()+1}月${d.getDate()}日`;
  const rows = [];
  let count = 0;
  for (const [i, event] of h.events.entries()) {
    if (item && String(event.case_id) !== String(item.id) &&
        !(item.case_kind === 'series' && String(event.series_id) === String(item.id))) continue;
    const date = dateOnly(event.due_at);
    if (date < todayKey || date > last) continue;
    const d = parseDateLoose(date);
    if (!d) continue;
    count++;
    if (!expanded && rows.length >= 60) continue;
    const name = date === todayKey ? '今天' : date === tomorrow ? '明天' : '周' + '日一二三四五六'[d.getDay()];
    const time = fmt(event.due_at).slice(11,16);
    const hearing = event.item_type === 'hearing';
    const changed = hearing && caseHomeReschedule(event);
    const kind = changed ? 2 : hearing ? 1 : event.item_type === 'todo' && !/截止|届满/.test(event.event_type) ? 0 : 3;
    const label = changed ? '原定开庭' : event.reminder_status || event.event_type || event.label;
    const title = (item ? item.case_kind === 'series' && event.child_display_name : event.title) ||
      event.case_no || calendarEventDetailText(event) || event.label;
    if (item && !expanded) {
      const sub = [name, time || '全天', title === label ? '' : title].filter(Boolean).join(' · ');
      rows.push(caseHomeBtn(`<span class="case-day"><small>${d.getMonth()+1}月</small><b>${d.getDate()}</b></span>
        <span><strong>${changed ? '待核对 · ' : ''}${esc(label)}</strong><small>${esc(sub)}</small></span>${caseHomeIcon('right',13)}`,
        'event',i,'case-date', [date,label,sub,changed?'待核对':''].join(' ')));
      continue;
    }
    const html = `<span class="when"><b>${name}</b><small>${dayText(d)}</small></span><span class="sepmark"></span>
      <span class="whenbody"><strong>${esc(label)}${changed ? '<em>待核对</em>' : ''}</strong><small>${esc(title)}</small></span>
      <time>${esc(time || '全天')}</time>${expanded ? caseHomeIcon('right',13) : ''}`;
    rows.push(caseHomeBtn(html, 'event', i, `dated type${kind} ${date===todayKey?'isToday':''}`, [date,time,label,title,changed?'待核对':''].join(' ')));
  }
  if (!expanded && count > rows.length) rows.push(caseHomeBtn('查看全部 '+count+' 项',item?'casePlan':'plan',item?.id || '','ghost'));
  const message = h.agendaError || (!h.agendaLoaded ? '正在读取安排…' : item ? '未来 30 天暂无安排' : '近期暂无安排');
  const html = rows.join('') || `<div class="home-blank">${esc(message)}</div>`;
  return {html, count, dates:`${dayText(today)} — ${dayText(end)}`};
}
function caseHomeAgenda(expanded = false, item = null) {
  if (!expanded && !$('nextDates')) return;
  const h = caseHome;
  const range = item ? 30 : h.layout.range;
  const {html, count, dates} = caseHomeAgendaRows(range, expanded, item);
  if (expanded) {
    // A background refresh can change the indices while the dialog is open.
    $('caseHomePanel').agendaEvents = h.events;
    caseHomePanel(item ? '本案日程' : '近期安排', `<div class="aglist">${html}</div>`, {
      layout: 'agenda', icon: 'cal', subtitle: `${dates} · ${count} 项${item ? ' · '+item.title : ''}`
    });
    return;
  }
  const host = $('nextDates');
  if (host.agendaHtml === html && host.agendaRange === range) return;
  const scroll = host.scrollTop;
  host.innerHTML = html;
  host.agendaHtml = html;
  host.agendaRange = range;
  host.scrollTop = scroll;
  const heading = $('caseHome').querySelector('[data-act="plan"]');
  heading.innerHTML = '近期安排'+(count>4 ? `<span class="rangeCount">${count}</span>` : '') + caseHomeIcon('right',14);
  for (const b of $('ranges').children) b.setAttribute('aria-pressed',String(Number(b.dataset.ref) === range));
}
function caseHomePick(index) {
  const h = caseHome;
  if (!h.found[index]) return;
  h.index = index;
  h.confirmed = true;
  h.confirmedNumber = false;
  h.proc = h.found[index].inds[0];
  caseHomeTrack(h.found[index].c.id);
  if (index < h.firstRow || index >= h.firstRow + CASE_HOME_WINDOW) caseHomeDrawRows(caseHomeWindowStart(index));
  caseHomeShow();
  $('bucket').querySelectorAll('.liner')[index - h.firstRow]?.scrollIntoView({block:'nearest'});
}
function caseHomeSelectById(id, caseNo) {
  const h = caseHome;
  const item = h.records.find(c => c.id === String(id));
  if (!item) return toast('该案件不在当前在办案件中');
  const number = caseHomeCourtNumber(caseNo);
  h.direct = {id:item.id, number, field:''};
  h.query = $('searchQ').value = item.name;
  caseHomeRows(false);
  if (!h.found.length) return toast('无法唯一匹配办理程序，请核对关联案号');
  caseHomePick(0);
}
async function caseHomeCopy(text) {
  if (!text) return toast($('instruction').textContent || '请选择需要复制的内容');
  toast(await copyPlainText(text) ? '已复制' : '复制失败，请检查剪贴板权限');
}
function caseHomeChangeStage(i) {
  const h = caseHome, match = h.found[h.index];
  if (!match?.c.numbers[i]) return;
  const section = $('dataView').dataset.section;
  const n = match.c.numbers[i];
  if (h.direct && !match.inds.includes(i)) {
    // 手动切换后解除送达案号的限定，仍然保留关联案件。
    h.direct.number = '';
    caseHomeRows(false);
  } else if (!match.inds.includes(i)) {
    // A procedure-specific query must never continue to describe another number.
    const id = match.c.id;
    const q = [n.no || match.c.raw.title, h.f.word].filter(Boolean).join(' ');
    $('searchQ').value = h.f.stage && n.stage ? h.query.replace(h.f.stage, n.stage) : q;
    caseHomeSearchInput();
    let idx = h.found.findIndex(row => row.c.id === id && row.inds.includes(i));
    if (idx < 0) {
      $('searchQ').value = q;
      caseHomeSearchInput();
      idx = h.found.findIndex(row => row.c.id === id && row.inds.includes(i));
    }
    if (idx < 0) caseHomeSelectById(id);
    else h.index = idx;
  }
  h.proc = i;
  h.confirmed = h.confirmedNumber = true;
  caseHomeShow(false, section);
  $('dataView').querySelector('.chooser .active, .hp-switch')?.focus({preventScroll:true});
}
async function caseHomeReviewContacts(id, series) {
  let section;
  if (series) {
    await openSeriesWorkspace(id, 'public');
    if (Number(state.seriesWorkspace?.id) !== id) return;
    section = $('seriesWorkspaceBody').querySelector('.series-public-contact');
  } else {
    await openDetail('cases', id);
    if (state.editing?.tab !== 'cases' || Number(state.editing.item?.id) !== id) return;
    section = $('case-detail-contacts');
  }
  if (!section) return;
  const expand = section.querySelector('[data-contact-expand][aria-expanded="false"]');
  if (expand) toggleContactTable(expand);
  // Use the section's own navigation after layout so late folder loads keep the heading in place.
  const nav = series ? $('seriesWorkspaceBody').querySelector('.series-public-index') : $('caseDetailNav');
  const target = nav?.querySelector(`[aria-controls="${section.id}"]`);
  const jump = () => {
    if (target?.offsetWidth && $(series ? 'seriesWorkspace' : 'drawer').classList.contains('show')) target.click();
  };
  // The series workspace restores its saved scroll position on the second frame.
  if (series) requestAnimationFrame(() => requestAnimationFrame(jump));
  else requestAnimationFrame(jump);
}
async function caseHomeAction(event) {
  const button = event.target.closest('button[data-act]');
  if (!button) return;
  const {act,ref} = button.dataset, k = Number(ref), h = caseHome;
  const selected = h.found[h.index]?.c;
  try {
    if (act.startsWith('widget')) return await caseHomeWidgetAction(act,ref,button);
    switch (act) {
      case 'all': return switchTab('cases');
      case 'clear': $('searchQ').value = ''; caseHomeSearchInput(); $('searchQ').focus(); return;
      case 'choose': return caseHomePick(k);
      case 'stage': return caseHomeChangeStage(k);
      case 'section': return caseHomeSection(ref);
      case 'procedures': return caseHomeProcedures(button, true);
      case 'procedure': {
        const [id, i, label, no, court] = JSON.parse(ref);
        const n = selected?.numbers[i];
        caseHomeCloseStages();
        if (selected?.id !== id || !n || n.no !== no || n.label !== label || n.court !== court) {
          return toast('案件资料已更新，请重新选择办理程序');
        }
        return caseHomeChangeStage(i);
      }
      case 'copy': {
        if (!button.closest('#caseHomePanel')) return await caseHomeCopy(ref);
        const ok = await copyPlainText(ref);
        const target = button.parentElement.querySelector('[role="status"]');
        if (target) {
          target.textContent = ok ? '已复制' : '复制失败';
          setTimeout(() => { target.textContent = ''; }, 1600);
        }
        return;
      }
      case 'detail': return await openDetail('cases', k);
      case 'reviewContacts':
        if (selected?.id === ref) return await caseHomeReviewContacts(k, selected.raw.case_kind === 'series');
        return;
      case 'seriesTable': return await openSeriesWorkspace(k,'children');
      case 'folder':
        if (state.offlineMode) return toast('连接本地服务后可打开案件文件夹');
        return await openCaseFolder(k);
      case 'hub': {
        const row = h.records.find(c => c.id === ref);
        if (!row) return;
        if (row.raw.case_kind === 'series') return await openSeriesWorkspace(k,'overview');
        return openCaseWorkflows(k,row.raw.title);
      }
      case 'shortcut': {
        const query = h.query.normalize('NFKC').trim();
        const prior = h.f.word;
        const key = prior ? query.replace(new RegExp(prior.split('').join('[的\\s]*')+'$'), '').trim() : query;
        $('searchQ').value = key + ' ' + ref;
        if (h.direct) {
          h.direct.field = ref;
          h.query = $('searchQ').value;
          caseHomeRows(true);
        } else caseHomeSearchInput();
        $('searchQ').focus();
        return;
      }
      case 'onlineCase': return await caseHomeOpenCourt(selected.raw, selected.numbers[h.proc].no);
      case 'range': h.layout.setRange(k); $('nextDates').scrollTop = 0; return caseHomeAgenda();
      case 'plan': return caseHomeAgenda(true);
      case 'casePlan': if (selected?.id === ref) caseHomeAgenda(true,selected.raw); return;
      case 'caseTodo': {
        if (selected?.id !== ref || !requireOnlineAction()) return;
        const editor = await openEditor('todos');
        if (!editor || state.editing !== editor) return;
        const picker = $('drawerBody').querySelector('.case-picker [name="title"]');
        ApexCasePicker.get(picker).setValue(k);
        setNamedValue('case_id',k);
        setNamedValue('title',selected.raw.title);
        $('drawerBody').querySelector('[name="todo_title"]').focus();
        return;
      }
      case 'event': {
        const entry = (button.closest('#caseHomePanel')?.agendaEvents || h.events)[k];
        if (!entry) return;
        const change = entry.item_type === 'hearing' && caseHomeReschedule(entry);
        caseHomeClosePanel();
        if (change) return await caseHomeDeliveryAction(change.action, String(change.ref), button);
        return openCalendarEvent(entry);
      }
      case 'inboxBack':
      case 'close': return caseHomeDismissPanel();
      default: return await caseHomeDeliveryAction(act,ref,button);
    }
  } catch (error) { toast(error.message || '暂时无法打开，请重试'); }
}
function caseHomeHasOverlay() {
  return !!document.querySelector('.drawer.show, .series-workspace.show, .client-manager.show, dialog[open], .modal-overlay.show');
}
// 宿主收到页面上下文消息前，抽屉可能已经打开，直接检查当前页面。
function isCaseHomeAvailable() {
  return activeTab === 'home' && !caseHomeHasOverlay();
}
function focusCaseHomeLookup() {
  if (isCourtOnlineMode || isTeamExpensesMode) return;
  if ($('caseHome')?.classList.contains('layout-editing')) return toast('请先完成首页布局编辑');
  if (caseHomeHasOverlay()) {
    toast('请先返回案件页面');
    return;
  }
  const h = caseHome;
  if (activeTab !== 'home') {
    if (state.caseListEditing) return toast('请先结束列表编辑');
    h.lookup = {tab:activeTab, q:state.q, field:state.searchField, due:state.due, top:document.querySelector('.table-wrap')?.scrollTop || 0};
    switchTab('home');
  }
  const search = $('searchQ');
  if (!search) { h.focusOnRender = true; return; }
  search.focus();
  search.select();
}
function caseHomeKeys(e) {
  if (e.isComposing || e.keyCode === 229) return;
  const h = caseHome;
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault();
    caseHomePick(Math.max(0, Math.min(h.found.length-1,h.index + (e.key === 'ArrowDown'?1:-1))));
  } else if (e.key === 'Enter') {
    e.preventDefault();
    void caseHomeCopy(h.copy);
  } else if (e.key === 'Escape') {
    e.preventDefault();
    e.stopPropagation();
    if (h.lookup) {
      const previous = h.lookup;
      switchTab(previous.tab, previous);
    } else if (e.target.value) {
      e.target.value = '';
      caseHomeSearchInput();
    } else e.target.blur();
  }
}
