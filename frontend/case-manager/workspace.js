try {
  if (window.parent !== window) {
    document.documentElement.classList.add('embedded-host');
    document.body.classList.add('embedded-host');
  }
} catch (e) {}

function applyCaseManagerTheme(dark) {
  document.documentElement.classList.toggle('dark-mode', !!dark);
  if (document.body) document.body.classList.toggle('dark-mode', !!dark);
}
try {
  applyCaseManagerTheme(window.apexCurrentDarkMode?.() === true);
  window.addEventListener('storage', function(event) {
    if (event.key === 'theme') applyCaseManagerTheme(event.newValue === 'dark');
  });
  window.addEventListener('message', function(event) {
    if (event.data && event.data.type === 'theme') applyCaseManagerTheme(!!event.data.dark);
  });
  if (typeof BroadcastChannel !== 'undefined') {
    const themeChannel = new BroadcastChannel('legal-kb-theme');
    themeChannel.onmessage = function(event) {
      applyCaseManagerTheme(event.data === 'dark');
    };
  }
} catch (e) {}

const state = {
  dashboard: null, items: {}, q: '', searchField: 'all', due: '', editing: null,
  calendarsLoaded: false,
  calendarOptions: [], calendarSettings: null, calendarDetails: [], calendarLastResult: null, calendarWarning: '', calendarIcloudVerified: false,
  caseStages: [], partyRoles: [],
  caseNumberTypes: [], preservationTypes: [], courts: [], courtQuery: '',
  selectedCaseIds: new Set(), caseCollectionsReady: false, archivedCases: [], trashCases: [], caseListEditing: false, archivedQ: '',
  clients: [], selectedClient: null, clientEditing: false, clientQ: '',
  opponents: [], selectedOpponent: null, opponentEditing: false, opponentQ: '',
  offlineSnapshot: null, offlineMode: false, offlineReady: false, offlineToastShown: false, offlineReadyToastShown: false,
  lastOnlineProbeAt: 0, serverOnline: null, lastServerSuccessAt: 0, failedServerProbes: 0,
  caseCalendarDate: new Date(), caseCalendarTypes: { todo: true, hearing: true, preservation: true, appeal: true }, caseCalendarEvents: [],
  hideOverdue: (() => { try { return localStorage.getItem('cm_hide_overdue') === '1'; } catch (e) { return false; } })(),
  completingTodo: null,
  caseResearch: { caseId: 0, section: '', projectId: 0, data: null, loading: false, query: '', sideExpanded: true },
  judicialMessages: { items: [], total: 0, page: 1, pageSize: 50, q: '', status: '', category: '', dateFrom: '', dateTo: '', newOnly: false, statusData: null, settings: null, selected: null, selectedIds: [], cases: [] },
  courtOnline: { items: [], total: 0, page: 1, pageSize: 50, kind: '', caseAjlb: 'sp', layyAjlb: 'sp', q: '', unread: false, status: null, sync: { phase: 'idle', message: '' }, focusRecordId: 0, linkingRecordId: 0, linkCaseQuery: '', advSearch: { case_no: '', court: '', party: '' } },
  filing: { items: [], current: null, validation: null, loading: false },
  managedOptionKind: '', managedOptions: [], managedOptionQuery: '',
  seriesWorkspace: null, seriesSelectedChildIds: new Set(), seriesChildQuery: '', seriesImportPreview: null, seriesImportHistory: null, seriesHistoryPendingId: 0, seriesMobileCardLayout: null, seriesShowHiddenRows: false,
  seriesColumnFilters: {}, seriesSortKey: '', seriesSortRules: [], seriesSortDirection: 'asc', seriesFilterDraft: null, seriesFilterComposing: false,
  seriesDraggingColumnKey: '', seriesDeletedColumnKeys: [], seriesTableEditMode: false, seriesTableFocusMode: false,
  seriesWorkspaceTab: 'children', seriesPublicEditMode: false, seriesPublicInlineEditKey: '', seriesPublicFieldOrderDraft: [], seriesCellSelection: null, seriesSelectionDragging: false, seriesTableContext: null, seriesCellMultiSelection: new Set(),
  seriesDetailMappingDraft: { sourceKey: '', targetKey: '' },
  seriesPendingDeleteIds: [], pendingCaseDelete: null, seriesUndoStack: [], seriesRedoStack: [], seriesHistoryBusy: false,
  seriesDraggingRowId: 0,
  prepaidExpenses: {
    items: [], summary: { balance: 0, advance: 0, expense: 0, record_count: 0 },
    categories: ['交通出行','快递邮寄/跑腿','打印复印/装订','餐饮/业务招待','差旅住宿','培训/书刊资料','调查取证/查档','诉讼仲裁/公证/保全','办公用品/耗材','其他'],
    presets: { expense: [], advance: [] }, presetDraft: { expense: [], advance: [] },
    sync: {}, filters: { dateFrom: '', dateTo: '', entryType: '', project: '', category: '', q: '' },
    editing: null, caseSuggestions: [], categoryDraft: [], syncing: false, settings: null
  }
};
const apexReorderAnimationCleanups = new WeakMap();
const apexReorderCommitTimers = new WeakMap();
function captureApexReorderRects(container, selector = ':scope > *') {
  if (!container) return new Map();
  return new Map(Array.from(container.querySelectorAll(selector)).map(element => [element, element.getBoundingClientRect()]));
}
function animateApexReorder(container, beforeRects, { skip = null, duration = 180 } = {}) {
  if (!container || !beforeRects?.size) return;
  apexReorderAnimationCleanups.get(container)?.();
  const moved = [];
  beforeRects.forEach((before, element) => {
    if (element === skip || !element.isConnected || !container.contains(element)) return;
    const after = element.getBoundingClientRect();
    const dx = before.left - after.left;
    const dy = before.top - after.top;
    if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) return;
    element.style.setProperty('--apex-reorder-dx', `${dx}px`);
    element.style.setProperty('--apex-reorder-dy', `${dy}px`);
    element.classList.add('apex-reorder-flip');
    moved.push(element);
  });
  if (!moved.length) return;
  let frameId = 0;
  let cleanupTimer = 0;
  const cleanup = () => {
    if (frameId) cancelAnimationFrame(frameId);
    if (cleanupTimer) clearTimeout(cleanupTimer);
    moved.forEach(element => {
      element.classList.remove('apex-reorder-flip');
      element.style.removeProperty('--apex-reorder-dx');
      element.style.removeProperty('--apex-reorder-dy');
    });
    if (apexReorderAnimationCleanups.get(container) === cleanup) apexReorderAnimationCleanups.delete(container);
  };
  apexReorderAnimationCleanups.set(container, cleanup);
  frameId = requestAnimationFrame(() => {
    moved.forEach(element => {
      element.style.setProperty('--apex-reorder-dx', '0px');
      element.style.setProperty('--apex-reorder-dy', '0px');
    });
    cleanupTimer = window.setTimeout(cleanup, duration + 40);
  });
}
function markApexReorderCommitted(element) {
  if (!element) return;
  const previousTimer = apexReorderCommitTimers.get(element);
  if (previousTimer) clearTimeout(previousTimer);
  element.classList.add('apex-reorder-committed');
  const timer = window.setTimeout(() => {
    element.classList.remove('apex-reorder-committed');
    apexReorderCommitTimers.delete(element);
  }, 260);
  apexReorderCommitTimers.set(element, timer);
}
const initialPageParams = new URLSearchParams(location.search);
function courtSetLocation(kind, query) {
  const co = state.courtOnline;
  co.kind = kind;
  co.q = String(query || '').trim();
  co.page = 1;
  co.unread = false;
  co.readingStatus = '';
  co.focusRecordId = 0;
  co.advSearch = { case_no: '', court: '', party: '' };
  // A case number can belong to enforcement or bankruptcy, not only trial.
  if (co.q && kind === 'cases') co.caseAjlb = '';
  if (co.q && kind === 'layy') co.layyAjlb = '';
}
const courtLocateKind = String(initialPageParams.get('court_kind') || '');
if (courtLocateKind) courtSetLocation(courtLocateKind, initialPageParams.get('court_q'));
state.courtOnline.focusRecordId = Number(initialPageParams.get('court_record') || 0);
const isTeamExpensesMode = initialPageParams.get('mode') === 'team-expenses';
const isCourtOnlineMode = initialPageParams.get('mode') === 'court-online';
// 案件管理、一张网和团队费用共用同一页面文件；每个外层标签都传入独立
// workspace_id，避免同源 iframe 共享 sessionStorage 时互相恢复抽屉或子页面。
const PAGE_WORKSPACE_ID = String(initialPageParams.get('workspace_id') || 'standalone')
  .replace(/[^A-Za-z0-9_-]/g, '').slice(0, 80) || 'standalone';
const workspaceSessionKey = name => `case-manager:${PAGE_WORKSPACE_ID}:${name}`;
const ACTIVE_TAB_SESSION_KEY = workspaceSessionKey(isCourtOnlineMode
  ? 'active-tab-court-online-v2'
  : (isTeamExpensesMode ? 'active-tab-team-expenses-v2' : 'active-tab-manager-v2'));
const RESTORABLE_TABS = new Set(['home', 'cases', 'todos', 'hearings', 'preservations', 'appeals', 'judicialMessages', 'caseCalendar', 'calendar', 'courtOnline', 'prepaidExpenses']);
function rememberedActiveTab() {
  try {
    const tab = String(sessionStorage.getItem(ACTIVE_TAB_SESSION_KEY) || '');
    // 普通案件管理页不应因历史状态恢复成嵌套的一张网页面。
    if (!isCourtOnlineMode && tab === 'courtOnline') return '';
    return RESTORABLE_TABS.has(tab) ? tab : '';
  } catch (_) { return ''; }
}
function rememberActiveTab(tab) {
  if (!RESTORABLE_TABS.has(tab)) return;
  // 一张网在普通案件管理页中可以临时查看，但不把它作为普通入口的恢复页。
  if (!isCourtOnlineMode && tab === 'courtOnline') return;
  try { sessionStorage.setItem(ACTIVE_TAB_SESSION_KEY, tab); } catch (_) {}
}
const explicitTab = String(initialPageParams.get('tab') || '');
let activeTab = isTeamExpensesMode && explicitTab === 'prepaidExpenses'
  ? 'prepaidExpenses'
  : (isCourtOnlineMode ? 'courtOnline' : (rememberedActiveTab() || 'cases'));
if (RESTORABLE_TABS.has(explicitTab) && explicitTab !== 'courtOnline' && explicitTab !== 'prepaidExpenses' && !isCourtOnlineMode && !isTeamExpensesMode) activeTab = explicitTab;
if (!isCourtOnlineMode && !isTeamExpensesMode && (Number(initialPageParams.get('case_id')) > 0 || location.hash.startsWith('#series'))) activeTab = 'cases';
if (!isCourtOnlineMode && !isTeamExpensesMode) document.documentElement.classList.add('case-workspace');
if (isTeamExpensesMode) {
  document.body.classList.add('team-expenses-mode');
  document.title = '团队费用管理';
}
if (isCourtOnlineMode) {
  document.body.classList.add('court-online-mode');
  document.title = '一张网';
}
const OPEN_CASE_DETAIL_SESSION_KEY = workspaceSessionKey('open-case-detail');
const OPEN_CASE_DETAIL_STATE_SESSION_KEY = workspaceSessionKey('open-case-detail-state-v2');

function rememberOpenCaseDetail(itemOrId, seriesId = 0) {
  const item = itemOrId && typeof itemOrId === 'object' ? itemOrId : null;
  const id = Number(item?.id || itemOrId || 0);
  if (!id) return;
  try {
    sessionStorage.setItem(OPEN_CASE_DETAIL_SESSION_KEY, String(id));
    // 只在当前浏览器会话内保存已打开的详情数据。刷新时先用该快照绘制
    // 原页面，随后再请求最新数据，避免总览/列表加载挡住详情数秒。
    if (item) {
      sessionStorage.setItem(OPEN_CASE_DETAIL_STATE_SESSION_KEY, JSON.stringify({
        id,
        seriesId: Number(seriesId || 0),
        item,
      }));
    }
  } catch (_) {}
}

function rememberedOpenCaseDetailId() {
  try { return Number(sessionStorage.getItem(OPEN_CASE_DETAIL_SESSION_KEY) || 0); } catch (_) { return 0; }
}

function rememberedOpenCaseDetailState() {
  try {
    const data = JSON.parse(sessionStorage.getItem(OPEN_CASE_DETAIL_STATE_SESSION_KEY) || 'null');
    if (!data || !Number(data.id) || !data.item || typeof data.item !== 'object') return null;
    return { id: Number(data.id), seriesId: Number(data.seriesId || 0), item: data.item };
  } catch (_) { return null; }
}

function forgetOpenCaseDetail() {
  try {
    sessionStorage.removeItem(OPEN_CASE_DETAIL_SESSION_KEY);
    sessionStorage.removeItem(OPEN_CASE_DETAIL_STATE_SESSION_KEY);
  } catch (_) {}
}

const OPEN_MANAGER_SESSION_KEY = workspaceSessionKey('open-manager');

function rememberOpenManager(kind, patch = {}) {
  const kindKey = kind === 'opponent' ? 'opponent' : 'client';
  const prev = rememberedOpenManager();
  const base = prev && prev.kind === kindKey
    ? prev
    : { kind: kindKey, selectedId: 0, listScrollTop: 0, detailScrollTop: 0, bodyScrollTop: 0 };
  const next = Object.assign({}, base, patch);
  try { sessionStorage.setItem(OPEN_MANAGER_SESSION_KEY, JSON.stringify(next)); } catch (_) {}
}

function rememberedOpenManager() {
  try {
    const raw = sessionStorage.getItem(OPEN_MANAGER_SESSION_KEY);
    if (!raw) return null;
    const data = JSON.parse(raw);
    if (data.kind !== 'client' && data.kind !== 'opponent') return null;
    return {
      kind: data.kind,
      selectedId: Number(data.selectedId || 0),
      listScrollTop: Number(data.listScrollTop || 0),
      detailScrollTop: Number(data.detailScrollTop || 0),
      bodyScrollTop: Number(data.bodyScrollTop || 0),
    };
  } catch (_) { return null; }
}

function forgetOpenManager() {
  try { sessionStorage.removeItem(OPEN_MANAGER_SESSION_KEY); } catch (_) {}
}

function managerElementsFor(kind) {
  const isOpponent = kind === 'opponent';
  return {
    list: document.getElementById(isOpponent ? 'opponentList' : 'clientList'),
    detail: document.getElementById(isOpponent ? 'opponentDetail' : 'clientDetail'),
  };
}

function bindManagerScrollRemember(kind) {
  const { list, detail } = managerElementsFor(kind);
  if (list && !list.dataset.scrollRememberBound) {
    list.dataset.scrollRememberBound = '1';
    list.addEventListener('scroll', () => rememberOpenManager(kind, { listScrollTop: list.scrollTop }));
  }
  if (detail && !detail.dataset.scrollRememberBound) {
    detail.dataset.scrollRememberBound = '1';
    detail.addEventListener('scroll', () => rememberOpenManager(kind, { detailScrollTop: detail.scrollTop }));
  }
  const body = document.querySelector(`#${kind === 'opponent' ? 'opponentManager' : 'clientManager'} .client-manager-body`);
  if (body && !body.dataset.scrollRememberBound) {
    body.dataset.scrollRememberBound = '1';
    body.addEventListener('scroll', () => rememberOpenManager(kind, { bodyScrollTop: body.scrollTop }));
  }
}

function restoreManagerScroll(kind, remembered) {
  if (!remembered) return;
  requestAnimationFrame(() => {
    const { list, detail } = managerElementsFor(kind);
    if (list && remembered.listScrollTop) list.scrollTop = remembered.listScrollTop;
    if (detail && remembered.detailScrollTop) detail.scrollTop = remembered.detailScrollTop;
    const body = document.querySelector(`#${kind === 'opponent' ? 'opponentManager' : 'clientManager'} .client-manager-body`);
    if (body && remembered.bodyScrollTop) body.scrollTop = remembered.bodyScrollTop;
  });
}

const tabMeta = {
  cases: { label: '案件', endpoint: '/api/case-manager/cases' },
  todos: { label: '待办', endpoint: '/api/case-manager/todos' },
  hearings: { label: '开庭', endpoint: '/api/case-manager/hearings' },
  preservations: { label: '财产保全', endpoint: '/api/case-manager/preservations' },
  appeals: { label: '上诉/异议期', endpoint: '/api/case-manager/appeals' },
};
const REMINDER_ICONS = {todos: 'todo', hearings: 'hearings', preservations: 'archive', appeals: 'history'};
const TODO_RECURRENCE_LABELS = {
  weekly: '每星期', semimonthly: '每半个月', monthly: '每月',
  bimonthly: '每两个月', quarterly: '每三个月', semiannual: '每半年',
};
const CASE_MANAGER_PAGE_LABELS = {
  home: '案件首页',
  cases: '案件列表',
  todos: '待办事项',
  hearings: '开庭提醒',
  preservations: '财产保全',
  appeals: '上诉/异议期',
  judicialMessages: '司法短信',
  courtOnline: '一张网',
  filing: '智能立案',
  caseCalendar: '案件日历',
  prepaidExpenses: '团队费用管理',
  calendar: '日历同步'
};

function currentCaseManagerPageLabel() {
  return CASE_MANAGER_PAGE_LABELS[activeTab] || tabMeta[activeTab]?.label || '案件管理';
}

function notifyCaseManagerContext(contextLabel = '', detailLabel = '', caseContext = null) {
  if (!window.parent || window.parent === window) return;
  const caseId = Number(caseContext?.id || 0);
  const caseTitle = String(caseContext?.title || '').trim();
  window.parent.postMessage({
    type: 'caseManagerContext',
    contextLabel: contextLabel || currentCaseManagerPageLabel(),
    pageKey: activeTab,
    pageLabel: currentCaseManagerPageLabel(),
    detailLabel: detailLabel || '',
    caseId: caseId > 0 ? caseId : 0,
    caseTitle: caseId > 0 ? caseTitle : ''
  }, location.origin);
}

function forwardOpenPagesCommandKey(eventType, repeat = false, code = '', location = 0) {
  if (!window.parent || window.parent === window) return;
  window.parent.postMessage({
    type: 'openPagesCommandKey',
    eventType,
    repeat: !!repeat,
    code,
    location
  }, location.origin);
}

window.addEventListener('keydown', event => {
  if (event.key === 'Meta') {
    forwardOpenPagesCommandKey('down', event.repeat, event.code, event.location);
  } else if (event.metaKey) {
    forwardOpenPagesCommandKey('cancel');
  }
}, true);
window.addEventListener('keyup', event => {
  if (event.key === 'Meta') forwardOpenPagesCommandKey('up', false, event.code, event.location);
}, true);
window.addEventListener('blur', () => forwardOpenPagesCommandKey('blur'));

function seriesPreferredTabKey(seriesId) {
  const id = Number(seriesId);
  return Number.isSafeInteger(id) && id > 0 ? `case-manager-series-opening-tab:${id}` : '';
}

function isSeriesWorkspaceTab(tab) {
  return tab === 'overview' || tab === 'children' || tab === 'public';
}

function seriesPreferredTab(seriesId) {
  const key = seriesPreferredTabKey(seriesId);
  if (!key) return 'overview';
  try {
    const tab = localStorage.getItem(key);
    return isSeriesWorkspaceTab(tab) ? tab : 'overview';
  } catch {
    return 'overview';
  }
}

function setSeriesPreferredTab(seriesId, tab) {
  const key = seriesPreferredTabKey(seriesId);
  if (!key || !isSeriesWorkspaceTab(tab)) return false;
  try {
    localStorage.setItem(key, tab);
    return true;
  } catch {
    return false;
  }
}

function currentSeriesWorkspaceDetailLabel() {
  if (state.seriesWorkspace?.creating) return '新增系列案件';
  if (state.seriesWorkspaceTab === 'overview') return '系列案中台';
  return state.seriesWorkspaceTab === 'public' ? '系列案公共信息' : '系列案子案主表';
}

function notifySeriesWorkspaceContext() {
  const title = state.seriesWorkspace?.creating
    ? '新增系列案件'
    : (state.seriesWorkspace?.title || '系列案件');
  notifyCaseManagerContext(title, currentSeriesWorkspaceDetailLabel());
}
const HEARING_TYPE_OPTIONS = ['一审开庭', '二审庭询', '二审开庭', '再审审查开庭', '再审开庭', '执行异议听证', '开庭', '听证', '询问', '谈话'];

const OFFLINE_DB_NAME = 'legal-kb-case-manager';
const OFFLINE_DB_VERSION = 1;
const OFFLINE_STORE = 'snapshots';
const OFFLINE_KEY = 'latest';
const LOCAL_PIN_KEY = 'case-manager-local-pinned-case-ids';
const PENDING_CASE_OPS_KEY = 'case-manager-pending-case-ops';
const OFFLINE_SYNCED_AT_KEY = 'case-manager-offline-synced-at';
// LAN devices use the top-level phone outbox and its scoped case details.
// Never submit the legacy full-record edit queue on that connection.
const phoneLan = document.documentElement?.dataset?.phoneSync === 'lan';
const OFFLINE_REFRESH_AGE = 60 * 60 * 1000;
const OFFLINE_DB_STARTUP_TIMEOUT_MS = 800;
const PWA_SESSION_STATUS_URL = '/api/pwa/session-status';
let offlineRefreshTimer = null;
let offlineRefreshForced = false;
let lastOfflineCacheUserActivityAt = Date.now();

['pointerdown', 'touchstart', 'keydown', 'scroll'].forEach(eventName => {
  document.addEventListener(eventName, () => { lastOfflineCacheUserActivityAt = Date.now(); }, { passive: true, capture: true });
});

// This timestamp only throttles refreshes. IndexedDB is authoritative even
// if the origin has used up its separate localStorage quota.
function lastCaseOfflineSync() {
  try { return Number(localStorage.getItem(OFFLINE_SYNCED_AT_KEY) || 0); }
  catch (_) { return 0; }
}
function rememberCaseOfflineSync(time) {
  try { localStorage.setItem(OFFLINE_SYNCED_AT_KEY, String(time)); }
  catch (_) { /* A missing throttle hint must not invalidate a committed snapshot. */ }
}
function scheduleCaseOfflineSnapshot(force = false, delay = 10000) {
  offlineRefreshForced ||= force;
  const lastSync = lastCaseOfflineSync();
  if (!force && lastSync && Date.now() - lastSync < OFFLINE_REFRESH_AGE) return;
  if (force && offlineRefreshTimer) {
    clearTimeout(offlineRefreshTimer);
    offlineRefreshTimer = null;
  }
  if (offlineRefreshTimer) return;
  offlineRefreshTimer = window.setTimeout(async () => {
    offlineRefreshTimer = null;
    const userIsActive = Date.now() - lastOfflineCacheUserActivityAt < 15000;
    if (document.hidden || state.serverOnline !== true || userIsActive) {
      scheduleCaseOfflineSnapshot(offlineRefreshForced, 15000);
      return;
    }
    const shouldForce = offlineRefreshForced;
    offlineRefreshForced = false;
    await syncOfflineSnapshot(true);
    if (shouldForce && offlineRefreshForced) scheduleCaseOfflineSnapshot(true, 5000);
  }, Math.max(0, delay));
}

function openOfflineDb(timeoutMs = OFFLINE_DB_STARTUP_TIMEOUT_MS) {
  return new Promise((resolve, reject) => {
    if (!('indexedDB' in window)) return reject(new Error('当前浏览器不支持离线数据存储'));
    const req = indexedDB.open(OFFLINE_DB_NAME, OFFLINE_DB_VERSION);
    let settled = false;
    const finish = (callback, value) => {
      if (settled) {
        if (callback === resolve) {
          try { value?.close?.(); } catch (_) {}
        }
        return;
      }
      settled = true;
      clearTimeout(timer);
      callback(value);
    };
    const timer = window.setTimeout(() => {
      finish(reject, Object.assign(new Error('读取本机案件缓存超时'), { kind: 'timeout' }));
    }, Math.max(100, Number(timeoutMs) || OFFLINE_DB_STARTUP_TIMEOUT_MS));
    req.onupgradeneeded = () => req.result.createObjectStore(OFFLINE_STORE);
    req.onsuccess = () => finish(resolve, req.result);
    req.onerror = () => finish(reject, req.error || new Error('本机案件缓存无法打开'));
    req.onblocked = () => finish(reject, Object.assign(new Error('本机案件缓存正被其他页面占用'), { kind: 'blocked' }));
  });
}
async function readOfflineSnapshot() {
  const db = await openOfflineDb(OFFLINE_DB_STARTUP_TIMEOUT_MS);
  return new Promise((resolve, reject) => {
    let settled = false;
    const finish = (callback, value) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      try { db.close(); } catch (_) {}
      callback(value);
    };
    const timer = window.setTimeout(() => {
      finish(reject, Object.assign(new Error('读取本机案件快照超时'), { kind: 'timeout' }));
    }, OFFLINE_DB_STARTUP_TIMEOUT_MS);
    const tx = db.transaction(OFFLINE_STORE, 'readonly');
    const req = tx.objectStore(OFFLINE_STORE).get(OFFLINE_KEY);
    req.onsuccess = () => finish(resolve, req.result || null);
    req.onerror = () => finish(reject, req.error || new Error('本机案件快照读取失败'));
    tx.onabort = () => finish(reject, tx.error || new Error('本机案件快照读取中断'));
  });
}
async function writeOfflineSnapshot(snapshot) {
  if (phoneLan) return;
  const db = await openOfflineDb(3000);
  return new Promise((resolve, reject) => {
    const tx = db.transaction(OFFLINE_STORE, 'readwrite');
    tx.objectStore(OFFLINE_STORE).put(snapshot, OFFLINE_KEY);
    tx.oncomplete = () => { db.close(); resolve(); };
    tx.onerror = () => { db.close(); reject(tx.error); };
  });
}
function pendingCaseOps() {
  if (phoneLan) return [];
  try {
    return JSON.parse(localStorage.getItem(PENDING_CASE_OPS_KEY) || '[]');
  } catch (e) {
    return [];
  }
}
function savePendingCaseOps(ops) {
  localStorage.setItem(PENDING_CASE_OPS_KEY, JSON.stringify(ops || []));
}
function makeTempCaseId() {
  return -Math.floor(Date.now() + Math.random() * 1000000);
}
function caseBodyToOfflineItem(body, id, existing = {}) {
  const now = new Date().toISOString();
  const item = {
    ...existing,
    ...body,
    id,
    parties: body.parties || existing.parties || [],
    case_numbers: body.case_numbers || existing.case_numbers || [],
    todos: body.todos || existing.todos || [],
    hearings: body.hearings || existing.hearings || [],
    preservations: body.preservations || existing.preservations || [],
    appeals: body.appeals || existing.appeals || [],
    todo_count: (body.todos || existing.todos || []).length,
    hearing_count: (body.hearings || existing.hearings || []).length,
    preservation_count: (body.preservations || existing.preservations || []).length,
    appeal_count: (body.appeals || existing.appeals || []).length,
    created_at: existing.created_at || now,
    updated_at: now,
    offline_pending: true,
  };
  return item;
}
function applyOfflineCaseMutation(op) {
  if (!state.offlineSnapshot) return;
  delete state.offlineSnapshot.serverEtag;
  const cases = state.offlineSnapshot.cases || (state.offlineSnapshot.cases = {});
  cases.active = cases.active || [];
  cases.trash = cases.trash || [];
  const id = Number(op.id);
  if (op.action === 'delete') {
    const idx = cases.active.findIndex(item => Number(item.id) === id);
    if (idx >= 0) {
      const [removed] = cases.active.splice(idx, 1);
      cases.trash.unshift({ ...removed, deleted_at: new Date().toISOString(), offline_pending: true });
    }
  } else if (op.action === 'upsert') {
    const existing = allOfflineCases().find(item => Number(item.id) === id) || {};
    const item = caseBodyToOfflineItem(op.payload, id, existing);
    const idx = cases.active.findIndex(x => Number(x.id) === id);
    if (idx >= 0) cases.active[idx] = item;
    else cases.active.unshift(item);
  }
  state.offlineSnapshot.dashboard = state.offlineSnapshot.dashboard || { counts: {} };
  state.offlineSnapshot.dashboard.counts = state.offlineSnapshot.dashboard.counts || {};
  state.offlineSnapshot.dashboard.counts.cases = (cases.active || []).length;
  writeOfflineSnapshot(state.offlineSnapshot).catch(() => {});
}
function enqueueCaseOp(op) {
  const ops = pendingCaseOps();
  ops.push({ ...op, queued_at: new Date().toISOString() });
  savePendingCaseOps(ops);
  applyOfflineCaseMutation(op);
}
async function submitPendingCaseOp(op, idMap) {
  const originalId = Number(op.id || 0);
  const mappedId = idMap.get(originalId) || originalId;
  if (op.action === 'delete') {
    if (mappedId < 0) return null;
    const res = await fetchWithTimeout(`/api/case-manager/cases/${mappedId}`, { method: 'DELETE' }, 30000);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || data.message || '离线删除同步失败');
    return data;
  }
  const isExisting = mappedId > 0;
  const res = await fetchWithTimeout(
    isExisting ? `/api/case-manager/cases/${mappedId}` : '/api/case-manager/cases',
    {
      method: isExisting ? 'PUT' : 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify(op.payload || {}),
    },
    30000
  );
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || data.message || '离线保存同步失败');
  if (originalId < 0 && data && data.id) idMap.set(originalId, Number(data.id));
  return data;
}
async function syncPendingCaseOps() {
  const ops = pendingCaseOps();
  if (!ops.length) return false;
  if (!(await localServerReachable(3000))) return false;
  const remaining = [];
  const idMap = new Map();
  let failed = false;
  for (const op of ops) {
    if (failed) {
      const mappedId = idMap.get(Number(op.id || 0));
      remaining.push(mappedId ? { ...op, id: mappedId } : op);
      continue;
    }
    try {
      await submitPendingCaseOp(op, idMap);
    } catch (e) {
      const mappedId = idMap.get(Number(op.id || 0));
      remaining.push(mappedId ? { ...op, id: mappedId } : op);
      failed = true;
    }
  }
  savePendingCaseOps(remaining);
  scheduleCaseOfflineSnapshot(true, 3000);
  if (!remaining.length) {
    toast('案件离线修改已同步');
    await refreshAll(false);
    return true;
  }
  updateOfflineStatus();
  toast('部分离线修改暂未同步，稍后会继续尝试');
  return false;
}
function canOfflineEditCase() {
  return !phoneLan && state.offlineMode && state.offlineReady;
}
async function initOfflineSupport() {
  if (phoneLan) return;
  if ('serviceWorker' in navigator && window.isSecureContext &&
      !/LegalKB-NativeShell/.test(navigator.userAgent || '')) {
    navigator.serviceWorker.register('/case-manager-sw.js?v=669', { updateViaCache: 'none' })
      .then(reg => { if (reg && reg.update) return reg.update(); })
      .catch(() => {});
  }
  try {
    const snapshot = await readOfflineSnapshot();
    if (snapshot) {
      state.offlineSnapshot = snapshot;
      state.offlineReady = true;
      if (!lastCaseOfflineSync()) {
        const generatedAt = Date.parse(snapshot.generated_at || '');
        if (Number.isFinite(generatedAt)) rememberCaseOfflineSync(generatedAt);
      }
    }
    window.apexRecordStartup?.('indexeddb-ready', snapshot ? 'snapshot' : 'empty');
  } catch (e) {
    console.warn('读取离线缓存失败', e);
    window.apexRecordStartup?.('indexeddb-failed', e?.kind || e?.name || 'error');
  }
  updateOfflineStatus();
}
function snapshotTime(snapshot = state.offlineSnapshot) {
  return snapshot?.generated_at ? fmt(snapshot.generated_at) : '';
}
function offlineStatusText() {
  if (phoneLan) return state.offlineMode ? '电脑已断开，可在离线工作台查案和新增记录' : '已连接电脑';
  if (state.offlineMode) {
    return state.offlineReady ? `离线缓存 ${snapshotTime()}` : '离线无缓存';
  }
  return state.offlineReady ? `已缓存 ${snapshotTime()}` : '准备离线缓存';
}
function showOfflineStatusDetail() {
  toast(offlineStatusText());
}
function updateOfflineStatus() {
  const el = $('offlineStatus');
  if (!el) return;
  const text = offlineStatusText();
  if (el.title === text && el.classList.contains('offline') === state.offlineMode &&
      el.classList.contains('ready') === state.offlineReady) return;
  if (el.classList.contains('offline') !== state.offlineMode) state.caseCollectionsReady = false;
  el.classList.toggle('offline', state.offlineMode);
  el.classList.toggle('ready', state.offlineReady);
  el.title = text;
  el.setAttribute('aria-label', text);
  const statusLabel = el.querySelector('.home-status-text');
  if (statusLabel) statusLabel.textContent = state.offlineMode
    ? (state.offlineReady ? '离线缓存' : '离线无缓存') : (state.offlineReady ? '离线可用' : '准备缓存');
  const sr = el.querySelector('.sr-only');
  if (sr) sr.textContent = text;
  updateListHeroMeta();
  updateTopAdd();
}
let offlineSnapshotRequest = null;
async function syncOfflineSnapshot(silent = true) {
  if (offlineSnapshotRequest) return offlineSnapshotRequest;
  offlineSnapshotRequest = syncOfflineSnapshotOnce(silent);
  try { return await offlineSnapshotRequest; } finally { offlineSnapshotRequest = null; }
}
async function syncOfflineSnapshotOnce(silent = true) {
  try {
    // A cached edit may also have been queued by a different case tab.
    if (pendingCaseOps().length) return false;
    const validator = state.offlineReady ? state.offlineSnapshot?.serverEtag : null;
    const headers = { 'X-Stella-Snapshot-Validation': '1' };
    if (validator) headers['If-None-Match'] = validator;
    const res = await fetchWithTimeout(
      '/api/case-manager/offline-snapshot',
      { cache: 'no-store', headers },
      state.offlineReady ? 15000 : 30000
    );
    if (res.status === 304) {
      if (pendingCaseOps().length) return false;
      if (!validator || state.offlineSnapshot?.serverEtag !== validator) {
        throw new Error('本机快照已变化');
      }
    } else {
      if (!res.ok) throw new Error('离线快照更新失败');
      const snapshot = await res.json();
      snapshot.generated_at = res.headers.get('X-Stella-Snapshot-Time') || snapshot.generated_at;
      const etag = res.headers.get('ETag');
      if (etag && res.headers.has('X-Stella-Snapshot-Time')) snapshot.serverEtag = etag;
      if (pendingCaseOps().length) return false;
      try {
        await writeOfflineSnapshot(snapshot);
      } catch (_) {
        if (pendingCaseOps().length) return false;
        caseHomeReceiveSnapshot(snapshot, { cached: false });
        if (!silent) toast('在线资料已读取，离线缓存未更新');
        return false;
      }
      if (pendingCaseOps().length) return false;
      state.offlineSnapshot = snapshot;
    }
    state.offlineReady = true;
    state.offlineMode = false;
    if (!phoneLan) rememberCaseOfflineSync(Date.now());
    caseHomeReceiveSnapshot(state.offlineSnapshot);
    updateOfflineStatus();
    if (phoneLan) {
      if (!silent) toast('已从电脑更新案件');
      return true;
    }
    if (!silent) {
      toast('离线缓存已更新');
    } else if (!state.offlineReadyToastShown && activeTab !== 'home') {
      toast(`案件离线缓存已更新 ${snapshotTime()}`);
      state.offlineReadyToastShown = true;
    }
    return true;
  } catch (e) {
    updateOfflineStatus();
    if (activeTab === 'home') caseHomeSnapshotFailed();
    if (!silent && state.offlineReady) toast('当前使用上次离线缓存');
    return false;
  }
}
function requireOnlineAction() {
  if (isOfflineReadonly()) {
    if (phoneLan) window.top.StellaOfflineView?.open('cases');
    else toast('离线模式下仅支持检索和查看，联网后可新增、编辑或删除');
    return false;
  }
  return true;
}
function isOfflineReadonly() {
  return state.offlineMode;
}
function canWriteCurrentTabOffline(tab = activeTab) {
  return (tab === 'cases' || tab === 'home') && canOfflineEditCase();
}
function offlineText(value) {
  return String(value ?? '').toLowerCase();
}
function caseSearchText(item, field = 'all') {
  const parties = item.parties || [];
  const nums = item.case_numbers || [];
  const clients = parties.filter(p => p.party_group === 'client');
  const opponents = parties.filter(p => p.party_group !== 'client');
  const groups = {
    client: clients.flatMap(p => [p.role, p.name, p.credit_code]),
    opponent: opponents.flatMap(p => [p.role, p.name, p.credit_code]),
    title: [item.title],
    case_type: [item.case_type],
    current_stage: [item.current_stage],
    all: [
      item.title, item.case_type, item.current_stage, item.court_contact, item.party_contact, item.memo,
      ...parties.flatMap(p => [p.role, p.name, p.credit_code]),
      ...nums.flatMap(n => [n.number_type, n.case_no, n.court, n.handler_contact]),
      ...(item.hearings || []).flatMap(h => Object.values(h)),
      ...(item.preservations || []).flatMap(p => Object.values(p)),
      ...(item.appeals || []).flatMap(a => Object.values(a)),
    ],
  };
  return offlineText((groups[field] || groups.all).join(' '));
}
function itemSearchText(item, field = 'all') {
  if (field === 'title' || field === 'client' || field === 'opponent') return offlineText(item.title);
  if (field === 'case_type') return offlineText(item.case_type);
  if (field === 'current_stage') return offlineText(item.current_stage);
  return offlineText(Object.values(item || {}).join(' '));
}
function filterItems(items, q, field, searcher) {
  const query = offlineText(q).trim();
  if (!query) return [...items];
  return items.filter(item => searcher(item, field).includes(query));
}
function caseUpdatedValue(item) {
  const time = Date.parse(String(item?.updated_at || '').replace(' ', 'T'));
  return Number.isFinite(time) ? time : 0;
}
function sortCasesForList(items) {
  return [...items].sort((a, b) => {
    const pinDiff = Number(!!b.pinned) - Number(!!a.pinned);
    if (pinDiff) return pinDiff;
    const updatedDiff = caseUpdatedValue(b) - caseUpdatedValue(a);
    if (updatedDiff) return updatedDiff;
    return Number(b.id || 0) - Number(a.id || 0);
  });
}
function localPinnedCaseIds() {
  try {
    return new Set(JSON.parse(localStorage.getItem(LOCAL_PIN_KEY) || '[]').map(String));
  } catch (e) {
    return new Set();
  }
}
function setLocalCasePinned(id, pinned) {
  const ids = localPinnedCaseIds();
  const key = String(id);
  if (pinned) ids.add(key);
  else ids.delete(key);
  localStorage.setItem(LOCAL_PIN_KEY, JSON.stringify([...ids]));
}
function applyLocalCasePins(items) {
  const ids = localPinnedCaseIds();
  if (!ids.size) return [...items];
  return items.map(item => ids.has(String(item.id)) ? { ...item, pinned: true } : item);
}
function filterDue(items, due) {
  if (!due) return items;
  const today = new Date(); today.setHours(0,0,0,0);
  const max = due === '7d' ? 7 : due === '30d' ? 30 : null;
  return items.filter(item => {
    const date = parseDateLoose(item.remind_at || item.hearing_at || item.deadline_at);
    if (!date) return false;
    date.setHours(0,0,0,0);
    const days = Math.round((date - today) / 86400000);
    if (due === 'overdue') return days < 0;
    return days >= 0 && days <= max;
  });
}
function offlineCasesByStatus(status) {
  const key = status === 'trash' ? 'trash' : status === 'archived' ? 'archived' : 'active';
  return state.offlineSnapshot?.cases?.[key] || [];
}
function allOfflineCases() {
  const cases = state.offlineSnapshot?.cases || {};
  return [...(cases.active || []), ...(cases.archived || []), ...(cases.trash || [])];
}
function offlineCaseById(id) {
  const cases = allOfflineCases();
  return cases.find(item => Number(item.id) === Number(id))
    || cases.flatMap(item => item.series_children || []).find(child => Number(child.id) === Number(id));
}
function offlineOption(items, url) {
  const parsed = new URL(url, location.origin);
  const q = offlineText(parsed.searchParams.get('q') || '').trim();
  const limit = Number(parsed.searchParams.get('limit') || 200);
  const filtered = q ? items.filter(item => offlineText(item).includes(q)) : items;
  return { items: filtered.slice(0, limit) };
}
function offlineEvents(url) {
  const parsed = new URL(url, location.origin);
  const types = new Set((parsed.searchParams.get('types') ?? 'todo,hearing,preservation,appeal').split(',').filter(Boolean));
  const start = parseDateLoose(parsed.searchParams.get('start') || '1970-01-01');
  const end = parseDateLoose(parsed.searchParams.get('end') || '2100-12-31');
  const limit = Number(parsed.searchParams.get('limit') || 1000);
  const items = (state.offlineSnapshot?.events || []).filter(item => {
    if (!types.has(item.item_type || item.event_type)) return false;
    const due = parseDateLoose(dateOnly(item.due_at));
    return due && (!start || due >= start) && (!end || due <= end);
  });
  return { items: items.slice(0, limit) };
}
function offlineApi(url) {
  if (!state.offlineSnapshot) throw new Error('没有可用的离线缓存，请在联网时打开案件管理并完成缓存');
  const parsed = new URL(url, location.origin);
  const path = parsed.pathname;
  if (path === '/api/case-manager/dashboard') return state.offlineSnapshot.dashboard || { counts: {} };
  if (path === '/api/case-manager/cases') {
    const caseId = Number(parsed.searchParams.get('case_id') || 0);
    if (caseId) {
      const item = offlineCaseById(caseId);
      if (!item) throw new Error('离线缓存中未找到该案件');
      return item;
    }
    const status = parsed.searchParams.get('status') || 'active';
    const limit = Number(parsed.searchParams.get('limit') || 300);
    const items = sortCasesForList(applyLocalCasePins(filterItems(
      offlineCasesByStatus(status),
      parsed.searchParams.get('q') || '',
      parsed.searchParams.get('search_field') || 'all',
      caseSearchText
    )));
    return { items: items.slice(0, limit) };
  }
  if (path === '/api/case-manager/todos' || path === '/api/case-manager/hearings' || path === '/api/case-manager/preservations' || path === '/api/case-manager/appeals') {
    const key = path.split('/').pop();
    const limit = Number(parsed.searchParams.get('limit') || 300);
    const items = filterDue(filterItems(
      state.offlineSnapshot[key] || [],
      parsed.searchParams.get('q') || '',
      parsed.searchParams.get('search_field') || 'all',
      itemSearchText
    ), parsed.searchParams.get('due') || '');
    return { items: items.slice(0, limit) };
  }
  if (path === '/api/case-manager/prepaid-expenses') {
    const source = state.offlineSnapshot.prepaid_expenses || { items: [], summary: {}, categories: [], sync: {} };
    const dateFrom = parsed.searchParams.get('date_from') || '';
    const dateTo = parsed.searchParams.get('date_to') || '';
    const entryType = parsed.searchParams.get('entry_type') || '';
    const project = offlineText(parsed.searchParams.get('project') || '').trim();
    const category = parsed.searchParams.get('category') || '';
    const q = offlineText(parsed.searchParams.get('q') || '').trim();
    const items = (source.items || []).filter(item => {
      if (dateFrom && String(item.occurred_on || '') < dateFrom) return false;
      if (dateTo && String(item.occurred_on || '') > dateTo) return false;
      if (entryType && item.entry_type !== entryType) return false;
      if (project && !offlineText(item.project_name).includes(project)) return false;
      if (category && item.category !== category) return false;
      if (q && !offlineText([item.project_name,item.category,item.description].join(' ')).includes(q)) return false;
      return true;
    });
    return { ...source, items };
  }
  if (path === '/api/case-manager/events') return offlineEvents(url);
  if (path === '/api/case-manager/court-online/status') {
    const co = state.offlineSnapshot.court_online || {};
    const st = co.status || {};
    const layy = co.layy || [];
    const counts = { sp: 0, zx: 0, pc: 0 };
    layy.forEach(l => { const c = l.category === 'zx' ? 'zx' : l.category === 'pc' ? 'pc' : 'sp'; counts[c] += 1; });
    const num = v => Number(v) || 0;
    return {
      unread_count: num(st.unread_count),
      record_count: num(st.record_count) || (co.records || []).length,
      todo_count: num(st.todo_count) || (co.records || []).filter(r => r.kind === 'todo').length,
      message_count: num(st.message_count) || (co.records || []).filter(r => r.kind === 'message').length,
      delivery_count: num(st.delivery_count) || (co.records || []).filter(r => r.kind === 'delivery').length,
      case_count: num(st.case_count),
      case_trial_count: num(st.case_trial_count), execute_case_count: num(st.execute_case_count),
      bankruptcy_case_count: num(st.bankruptcy_case_count),
      layy_count: num(st.layy_count) || layy.length,
      layy_trial_count: num(st.layy_trial_count) || counts.sp,
      layy_execute_count: num(st.layy_execute_count) || counts.zx,
      layy_bankruptcy_count: num(st.layy_bankruptcy_count) || counts.pc,
      hearing_count: num(st.hearing_count),
    };
  }
  if (path === '/api/case-manager/court-online/records'
      || path === '/api/case-manager/court-online/cases'
      || path === '/api/case-manager/court-online/layy'
      || path === '/api/case-manager/court-online/hearings') {
    const kind = path.split('/').pop();
    const co = state.offlineSnapshot.court_online || {};
    const source = kind === 'records' ? (co.records || []) : (co[kind] || []);
    const q = offlineText(parsed.searchParams.get('q') || '').trim();
    const kindFilter = parsed.searchParams.get('kind') || '';
    const unreadOnly = parsed.searchParams.get('unread') === 'true';
    const ajlbFilter = parsed.searchParams.get('ajlb') || '';
    const items = source.filter(item => {
      if (kind === 'records' && kindFilter && item.kind !== kindFilter) return false;
      if (kind === 'records' && unreadOnly && !item.unread) return false;
      if (kind === 'cases' && ajlbFilter && item.ajlb !== ajlbFilter) return false;
      if (!q) return true;
      const hay = offlineText(Object.values(item).filter(v => typeof v === 'string' && v).join(' '));
      return hay.includes(q);
    });
    const page = Number(parsed.searchParams.get('page') || 1);
    const pageSize = Number(parsed.searchParams.get('page_size') || 50);
    const kindCounts = {};
    if (kind === 'records') {
      (co.records || []).forEach(item => { kindCounts[item.kind] = (kindCounts[item.kind] || 0) + 1; });
      kindCounts.total = (co.records || []).length;
    }
    return {
      items: items.slice((page - 1) * pageSize, page * pageSize),
      total: items.length,
      page, page_size: pageSize,
      kind_counts: kindCounts,
    };
  }
  if (path === '/api/case-manager/case-types') return offlineOption(state.offlineSnapshot.options?.case_types || [], url);
  if (path === '/api/case-manager/case-stages') return offlineOption(state.offlineSnapshot.options?.case_stages || [], url);
  if (path === '/api/case-manager/party-roles') return offlineOption(state.offlineSnapshot.options?.party_roles || [], url);
  if (path === '/api/case-manager/case-number-types') return offlineOption(state.offlineSnapshot.options?.case_number_types || [], url);
  if (path === '/api/case-manager/preservation-types') return offlineOption(state.offlineSnapshot.options?.preservation_types || [], url);
  if (path === '/api/case-manager/court-options') return offlineOption(state.offlineSnapshot.options?.courts || [], url);
  if (path === '/api/case-manager/series-options') {
    const kind = parsed.searchParams.get('kind') || '';
    const q = offlineText(parsed.searchParams.get('q') || '').trim();
    const limit = Math.max(10, Number(parsed.searchParams.get('limit') || 80));
    let items = [];
    if (kind === 'clients' || kind === 'opponents' || kind === 'parties') {
      const group = kind === 'clients' ? 'client' : kind === 'opponents' ? 'other' : '';
      const seen = new Map();
      allOfflineCases().forEach(c => (c.parties || []).forEach(p => {
        if (!p || !p.name) return;
        if (group && p.party_group !== group) return;
        if (!seen.has(p.name)) seen.set(p.name, { id: p.id ?? seen.size, value: p.name, label: p.name, identity_code: p.credit_code || '', meta: p.credit_code || '' });
      }));
      items = [...seen.values()];
    } else {
      const map = { case_types:'case_types', stages:'case_stages', party_roles:'party_roles', courts:'courts', number_types:'case_number_types' };
      items = (state.offlineSnapshot.options?.[map[kind]] || []).filter(Boolean).map(v => ({ value: v, label: v, meta: '' }));
    }
    if (q) items = items.filter(i => offlineText(i.value || i.label).includes(q) || offlineText(i.meta || '').includes(q));
    return { items: items.slice(0, limit) };
  }
  if (path === '/api/case-manager/case-lookup') {
    const q = parsed.searchParams.get('q') || '';
    const limit = Math.max(1, Math.min(200, Number(parsed.searchParams.get('limit') || 20)));
    const offset = Math.max(0, Number(parsed.searchParams.get('offset') || 0));
    const adapt = item => ({ ...item,
      clients: (item.parties || []).filter(party => party.party_group === 'client'),
      opponents: (item.parties || []).filter(party => party.party_group !== 'client'),
      children: (item.series_children || []).filter(child => child.source_status === 'active').map(child => adapt(child)) });
    const pool = offlineCasesByStatus('active').filter(item => !q ||
      caseSearchText(item).includes(offlineText(q)) || (item.series_children || []).some(child => child.source_status === 'active' && caseSearchText(child).includes(offlineText(q))))
      .sort((a, b) => String(b.updated_at || '').localeCompare(String(a.updated_at || '')) || Number(b.id) - Number(a.id));
    return { items: pool.slice(offset, offset + limit).map(adapt), has_more: offset + limit < pool.length, next_offset: offset + Math.min(limit, Math.max(0, pool.length - offset)) };
  }
  throw new Error('离线模式下暂不支持该功能');
}

function $(id) { return document.getElementById(id); }
function esc(v) {
  return String(v ?? '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
}
function fmt(v) {
  if (!v) return '';
  return String(v).replace('T', ' ').slice(0, 16);
}
function dateOnly(v) {
  if (!v) return '';
  return String(v).slice(0, 10);
}
function parseDateLoose(v) {
  if (!v) return null;
  const text = String(v).trim().replace(/\//g, '-').replace(' ', 'T');
  const date = new Date(text.length === 10 ? `${text}T00:00:00` : text);
  return Number.isNaN(date.getTime()) ? null : date;
}
async function fetchWithTimeout(url, options = {}, timeoutMs = 0, read = null) {
  // Fetch resolves at the headers. Keep the same deadline through body reads.
  const request = async init => {
    const response = await fetch(url, init);
    return read ? read(response) : response;
  };
  if (!timeoutMs || typeof AbortController === 'undefined') return request(options);
  const controller = new AbortController();
  const abort = () => controller.abort();
  if (options.signal?.aborted) abort();
  else options.signal?.addEventListener('abort', abort, {once: true});
  const timer = setTimeout(abort, timeoutMs);
  try {
    return await request({ ...options, signal: controller.signal });
  } catch (error) {
    if (options.signal?.aborted || error?.kind) throw error;
    if (controller.signal.aborted || error?.name === 'AbortError' || /aborted/i.test(String(error?.message || ''))) {
      throw Object.assign(new Error('请求等待超时'), { kind: 'timeout', cause: error });
    }
    throw Object.assign(new Error(error?.message || '当前无法连接服务器'), { kind: 'offline', cause: error });
  } finally {
    clearTimeout(timer);
    options.signal?.removeEventListener('abort', abort);
  }
}
function caseManagerApiTimeout(method, isCaseManagerRead, url = '', body = null) {
  const path = String(url);
  if (method === 'POST' && /\/series\/\d+\/ai-review$/.test(path)) return 65000;
  if (path.includes('/api/case-manager/contacts/ai-split')) return 3 * 60 * 1000;
  if (path.includes('/api/case-manager/intake/folder')) return 125000;
  if (path.includes('/api/case-manager/intake/recognize')) return 15 * 60 * 1000;
  if (/\/api\/case-manager\/series\/\d+\/intake-upload$/.test(path)) return 3 * 60 * 1000;
  if (path.includes('/api/case-manager/court-online/browser/reveal')) return 120000;
  if (path.includes('/api/case-research/') && path.includes('/resources/select')) return 125000;
  if (path.includes('/with-resources')) return 120000;
  if (/\/matters\/[^/]+\/\d+\/local-links\/select/.test(path) || path.includes('/preservations/renewal-materials/select')) return 125000;
  if (path.includes('/api/case-manager/calendar/sync')) return 10 * 60 * 1000;
  if (method === 'POST' && path === '/api/case-manager/judicial-messages/scan') return 10 * 60 * 1000;
  if (path.includes('/api/case-manager/calendar/')) return 120000;
  // The batch commits before the optional calendar bridge finishes syncing all groups.
  if (method === 'POST' && path === '/api/case-manager/preservations/batch') return 0;
  if (/\/api\/case-manager\/(hearings|preservations|todos|appeals)\/recognize/.test(path)) {
    if (body?.has('files')) return 3 * 60 * 1000;
    return String(body?.get('text') || '').length > 1000 ? 75000 : 30000;
  }
  if (path.includes('/api/case-manager/opponents/recognize')) return 3 * 60 * 1000;
  if (path.includes('/documents/') && path.includes('/browser-download')) return 6 * 60 * 1000;
  // These requests are monitored by live byte progress; large bundles can exceed 30 seconds.
  if (method === 'POST' && /\/judicial-messages\/\d+\/preservation-scan$/.test(path)) return 180000;
  if (method === 'POST' && /\/judicial-messages\/\d+\/documents\/\d+\/download$/.test(path)) return 0;
  if (method === 'POST' && /\/court-online\/records\/\d+\/archive-all$/.test(path)) return 0;
  if (method !== 'GET') return 30000;
  if (!isCaseManagerRead) return 15000;
  if (state.offlineMode && state.offlineReady) return 0;
  return state.offlineReady ? 6000 : 10000;
}
async function parseApiResponse(res) {
  const text = await res.text();
  let data = {};
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (e) {
      data = {};
    }
  }
  const contentType = String(res.headers.get('content-type') || '').toLowerCase();
  const looksLikeLoginPage = contentType.includes('text/html')
    && /<title>\s*登录法律操作系统\s*<\/title>|<form[^>]+action=["']\/login["']/i.test(text);
  // Only the local access gate can expire the Stella session. Court and other
  // integrations also return 401, which must remain a visible feature error.
  const localAuthRequired = res.status === 401 && (
    res.headers.get('x-apex-auth-required') === 'local'
    || (!contentType.includes('json') && text.trim() === 'Authentication required')
  );
  if (localAuthRequired || looksLikeLoginPage) {
    throw Object.assign(new Error('登录状态已失效'), { kind: 'unauthenticated', status: res.status });
  }
  if (!res.ok) {
    const message = data.detail || data.message || (text ? text.slice(0, 500) : '') || `请求失败（HTTP ${res.status}）`;
    throw Object.assign(new Error(message), { kind: 'server', status: res.status });
  }
  if (text && !contentType.includes('json')) {
    throw Object.assign(new Error('服务器返回了无法识别的内容'), { kind: 'server', status: res.status });
  }
  return data;
}

let loginRedirectScheduled = false;
function redirectToCaseManagerLogin() {
  if (loginRedirectScheduled) return;
  loginRedirectScheduled = true;
  window.apexRecordStartup?.('authentication-required');
  const target = '/login?next=' + encodeURIComponent('/?workspace=cases');
  // A login inside the case iframe cannot renew the main app's startup path.
  try {
    if (window.parent !== window && window.parent.location.origin === location.origin) {
      window.parent.location.assign(target);
      return;
    }
  } catch (_) {}
  window.location.assign(target);
}
async function api(url, options = {}) {
  const method = String(options.method || 'GET').toUpperCase();
  const urlText = String(url);
  const bypassOffline = !!options.bypassOffline;
  const isCaseManagerRead = method === 'GET'
    && urlText.startsWith('/api/case-manager/')
    && !urlText.includes('/offline-snapshot');
  if (method !== 'GET' && !requireOnlineAction()) throw new Error('离线模式下仅支持检索和查看，联网后可新增、编辑或删除');
  if (isCaseManagerRead && state.offlineMode && state.offlineReady && !bypassOffline) {
    return offlineApi(url);
  }
  try {
    const timeoutMs = options.headers?.['X-Stella-Recognition-Agent'] ? 5 * 60 * 1000
      : caseManagerApiTimeout(method, isCaseManagerRead, urlText, options.body);
    const data = await fetchWithTimeout(url, options, timeoutMs, parseApiResponse);
    noteCaseServerSuccess();
    return data;
  } catch (e) {
    if (e?.kind === 'unauthenticated') {
      redirectToCaseManagerLogin();
      throw e;
    }
    // A rejected request is an online response, not a connectivity failure.
    if (e?.kind === 'server' && e.status >= 400 && e.status < 500) {
      noteCaseServerSuccess();
      throw e;
    }
    if (isCaseManagerRead && !bypassOffline) {
      if (phoneLan && (e.kind === 'offline' || e.kind === 'timeout')) {
        window.top.StellaOffline?.disconnected();
        // The full online workspace snapshot is optional on a paired phone.
        // Let the initiating view reopen its own case on the phone instead.
        if (!state.offlineSnapshot) throw e;
      }
      const data = offlineApi(url);
      const confirmedOffline = noteCaseServerFailure();
      if (confirmedOffline) {
        state.offlineMode = true;
        updateOfflineStatus();
      }
      if (confirmedOffline && !state.offlineToastShown) {
        toast('已切换到离线缓存，可继续检索和查看案件');
        state.offlineToastShown = true;
      }
      return data;
    }
    if (e?.kind === 'timeout' || e?.name === 'AbortError' || /aborted/i.test(String(e?.message || ''))) {
      if (urlText.includes('/api/case-manager/calendar/sync')) {
        throw new Error('请求等待超时：日历同步耗时较长，请稍后查看结果或减少本次同步数量后重试。');
      }
      throw new Error('请求等待超时，请稍后重试。');
    }
    throw e;
  }
}
let recoveringOnline = false;
function noteCaseServerSuccess() {
  state.serverOnline = true;
  state.lastServerSuccessAt = Date.now();
  state.failedServerProbes = 0;
  state.offlineMode = false;
  state.offlineToastShown = false;
  updateOfflineStatus();
}
function noteCaseServerFailure(force = false) {
  state.failedServerProbes += 1;
  const recentlySucceeded = state.lastServerSuccessAt && Date.now() - state.lastServerSuccessAt < 15000;
  if (!force && (recentlySucceeded || (state.serverOnline === true && state.failedServerProbes < 2))) return false;
  state.serverOnline = false;
  return true;
}
async function applyCaseServerConnection(online) {
  const wasOnline = state.serverOnline;
  if (!online) {
    if (noteCaseServerFailure()) enterOfflineMode();
    return state.serverOnline === true;
  }
  noteCaseServerSuccess();
  if (wasOnline === true && !state.offlineMode) return true;
  await syncPendingCaseOps();
  await refreshAll(false);
  if (activeTab === 'home' && window.__apexCaseManagerInteractive) return true;
  // 网络恢复时立即写入完整快照，避免手机下次离线仍只看到旧记录。
  await syncOfflineSnapshot(true);
  return true;
}
async function recoverOnlineIfPossible() {
  if (recoveringOnline || !window.__apexCaseManagerInteractive) return;
  recoveringOnline = true;
  state.lastOnlineProbeAt = 0;
  try {
    const timeout = state.serverOnline === false ? 10000 : 5000;
    await applyCaseServerConnection(await localServerReachable(timeout));
  } catch (e) {
    updateOfflineStatus();
  } finally {
    recoveringOnline = false;
  }
}
async function localServerReachable(timeoutMs = 5000) {
  try {
    const status = await readPwaSessionStatus(timeoutMs);
    if (status.server_reachable && !status.authenticated) redirectToCaseManagerLogin();
    return !!status.authenticated;
  } catch (e) {
    return false;
  }
}

async function readPwaSessionStatus(timeoutMs = 1500) {
  const response = await fetchWithTimeout(`${PWA_SESSION_STATUS_URL}?_=${Date.now()}`, { cache: 'no-store' }, timeoutMs);
  const contentType = String(response.headers.get('content-type') || '').toLowerCase();
  if (!response.ok || !contentType.includes('json')) {
    throw Object.assign(new Error('服务器状态不可用'), { kind: response.status === 401 ? 'unauthenticated' : 'server' });
  }
  const status = await response.json();
  return {
    server_reachable: status?.server_reachable === true,
    authenticated: status?.authenticated === true,
    shell_version: String(status?.shell_version || ''),
  };
}
function enterOfflineMode() {
  if (phoneLan) window.top.StellaOffline?.disconnected();
  if (!state.offlineReady) return;
  const alreadyOffline = state.offlineMode;
  state.offlineMode = true;
  updateOfflineStatus();
  if (alreadyOffline) return;
  render();
  if (['cases','todos','hearings','preservations','appeals'].includes(activeTab)) loadList();
  if (activeTab === 'home') void loadCaseHome(false);
  if (activeTab === 'caseCalendar') loadCaseCalendar();
}
function toast(message) {
  const el = $('toast');
  el.textContent = message;
  el.classList.add('show');
  setTimeout(() => el.classList.remove('show'), 2200);
}

async function refreshAll(updateOfflineCache = true) {
  await loadDashboard();
  render();
  if (['cases','todos','hearings','preservations','appeals'].includes(activeTab)) await loadList();
  if (activeTab === 'home') await loadCaseHome(!!window.__apexCaseManagerInteractive);
  if (activeTab === 'caseCalendar') await loadCaseCalendar();
  if (activeTab === 'calendar') await loadCalendar();
  if (activeTab === 'judicialMessages') await loadJudicialMessages();
  if (activeTab === 'courtOnline') await loadCourtOnline();
  if (activeTab === 'prepaidExpenses') await loadPrepaidExpenses();
  if (activeTab !== 'home' && updateOfflineCache && !state.offlineMode) scheduleCaseOfflineSnapshot(true, 5000);
}
async function loadDashboard() {
  state.dashboard = await api('/api/case-manager/dashboard');
  renderStats();
}
function renderStats() {
  const c = state.dashboard?.counts || {};
  const badges = {
    caseCountBadge: c.cases || 0,
    todoCountBadge: c.todos || 0,
    hearingCountBadge: c.hearings || 0,
    preservationCountBadge: c.preservations || 0,
    appealCountBadge: c.appeals || 0,
    judicialMessageBadge: c.judicial_messages_pending || 0,
  };
  let changed = false;
  Object.entries(badges).forEach(([id, value]) => {
    const badge = $(id);
    if (badge && badge.textContent !== String(value)) {
      badge.textContent = value;
      changed = true;
    }
  });
  if (changed) updateCaseNavGlass();
  updateMobileTabLabel();
}

function updateMobileTabLabel() {
  const visibleTab = activeTab === 'calendar' ? 'caseCalendar' : activeTab;
  const active = document.querySelector(`.tab[data-tab="${visibleTab}"]`);
  const label = $('mobileTabLabel');
  if (!active || !label) return;
  const text = [...active.childNodes].find(node => node.nodeType === Node.TEXT_NODE)?.textContent?.trim();
  label.textContent = text || tabMeta[activeTab]?.label || '案件管理';
}
function toggleMobileTabs(event) {
  event?.stopPropagation();
  const tabs = $('tabs');
  const toggle = $('mobileTabToggle');
  const open = !tabs?.classList.contains('mobile-open');
  tabs?.classList.toggle('mobile-open', open);
  toggle?.setAttribute('aria-expanded', open ? 'true' : 'false');
}
function closeMobileTabs() {
  $('tabs')?.classList.remove('mobile-open');
  $('mobileTabToggle')?.setAttribute('aria-expanded', 'false');
}
function renderMobileFilters() {
  const host = $('mobileFilters');
  if (!host) return;
  if (!['cases','todos','hearings','preservations','appeals'].includes(activeTab)) {
    host.innerHTML = '';
    host.style.display = 'none';
    return;
  }
  host.style.display = '';
  const mobileFieldLabels = {
    all: '全部字段', client: '委托人名称', title: '案件名称', opponent: '对方当事人',
    case_type: '案件类型（案由）', current_stage: '当前阶段'
  };
  const mobileFieldLabel = mobileFieldLabels[state.searchField] || '全部字段';
  host.innerHTML = `
    <label class="mobile-filter-field-shell ${state.searchField !== 'all' ? 'active' : ''}" title="筛选字段：${esc(mobileFieldLabel)}">
      <svg viewBox="0 0 18 18" fill="none" aria-hidden="true"><path d="M3 4h12l-4.7 5.2v3.6l-2.6 1.3V9.2L3 4z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>
      <select class="mobile-filter-field" aria-label="筛选字段：${esc(mobileFieldLabel)}" onchange="state.searchField=this.value; renderMobileFilters(); searchList()">
        ${option('all', '全部字段', state.searchField)}
        ${option('client', '委托人名称', state.searchField)}
        ${option('title', '案件名称', state.searchField)}
        ${option('opponent', '对方当事人', state.searchField)}
        ${option('case_type', '案件类型（案由）', state.searchField)}
        ${option('current_stage', '当前阶段', state.searchField)}
      </select>
    </label>
    <input class="input mobile-filter-search" aria-label="搜索" placeholder="搜索" value="${esc(state.q)}" oninput="updateListSearch(this,event)" onkeydown="listSearchKey(this,event)">
    ${activeTab === 'cases' ? '' : `<select class="mobile-filter-due" aria-label="期限筛选" onchange="setListDue(this.value)">
      ${option('', '期限', state.due)}
      ${option('overdue', '逾期', state.due)}
      ${option('7d', '7日', state.due)}
      ${option('30d', '30日', state.due)}
    </select>`}
    ${activeTab === 'cases' ? '' : hideOverdueToggle('mobile')}
    ${activeTab === 'cases' && !isOfflineReadonly() ? `
      <button class="btn mobile-filter-edit mobile-client-btn" onclick="openClientManager()" type="button" aria-label="委托人管理">委托</button>
      <button class="btn mobile-filter-edit mobile-client-btn" onclick="openOpponentManager()" type="button" aria-label="对方管理">对方</button>
      <button class="btn mobile-filter-edit mobile-edit-btn ${state.caseListEditing ? 'active' : ''}" onclick="toggleCaseListEditing()" type="button">${state.caseListEditing ? '完成' : '编辑'}</button>
    ` : ''}
  `;
}
function switchTab(tab, restore = null) {
  clearTimeout(loadTimer);
  clearTimeout(archivedLoadTimer);
  archivedSearchSequence++;
  if (tab !== 'cases') {
    guideContactsPending = false;
    $('contactSyncGuideHint')?.remove();
  }
  if (activeTab === 'home' && tab !== 'home') leaveCaseHome();
  caseDetailLoadSequence += 1;
  activeTab = tab;
  rememberActiveTab(tab);
  state.q = restore?.q || '';
  state.searchField = restore?.field || 'all';
  state.due = restore?.due || '';
  state.caseListEditing = false;
  state.selectedCaseIds.clear();
  syncActiveTabNav();
  closeMobileTabs();
  updateMobileTabLabel();
  updateTopAdd();
  render();
  if (['cases','todos','hearings','preservations','appeals'].includes(tab)) {
    const list = loadList();
    if (restore?.top) list.then(() => {
      const wrap = document.querySelector('.table-wrap');
      if (activeTab === tab && wrap) wrap.scrollTop = restore.top;
    });
  }
  if (tab === 'home') void loadCaseHome(true);
  if (tab === 'caseCalendar') loadCaseCalendar();
  if (tab === 'calendar') loadCalendar();
  if (tab === 'judicialMessages') loadJudicialMessages();
  if (tab === 'courtOnline') loadCourtOnline();
  if (tab === 'prepaidExpenses') {
    loadPrepaidExpenses();
    if (!isOfflineReadonly()) syncPrepaidExpenses(false);
  }
  notifyCaseManagerContext(currentCaseManagerPageLabel());
}

window.addEventListener('resize', updateCaseNavGlass);
function updateCaseNavGlass() {
  const nav = $('tabs');
  window.updateApexGlassTabs?.(nav);
  // 等右侧操作按钮和筛选栏就位后，只滚动标签条，保留列表的阅读位置。
  requestAnimationFrame(() => {
    if (!nav.clientWidth || nav.scrollWidth <= nav.clientWidth) return;
    const current = nav.querySelector('.tab.active');
    if (!current) return;
    const bar = nav.getBoundingClientRect();
    const tab = current.getBoundingClientRect();
    if (tab.left < bar.left + 4) nav.scrollLeft += tab.left - bar.left - 4;
    else if (tab.right > bar.right - 18) nav.scrollLeft += tab.right - bar.right + 18;
  });
}

function syncActiveTabNav() {
  document.documentElement.classList.toggle('case-home-active', activeTab === 'home');
  const selectedTab = activeTab === 'calendar' ? 'caseCalendar' : activeTab;
  document.querySelectorAll('.tab').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.tab === selectedTab);
  });
  updateCaseNavGlass();
}

async function openHomeReminderItem(view, itemId) {
  if (view === 'judicialMessages') {
    switchTab('judicialMessages');
    if (itemId) window.setTimeout(() => openJudicialMessage(itemId), 80);
    return;
  }
  if (!tabMeta[view]) return;
  switchTab(view);
  if (!itemId) return;
  try {
    const data = await api(tabMeta[view].endpoint);
    const item = (data.items || []).find(entry => Number(entry.id) === Number(itemId));
    if (!item) return;
    state.items[view] = groupSeriesReminderItems(data.items || [], view);
    openDetail(view, itemId, encodeURIComponent(JSON.stringify(item)));
  } catch (e) {
    toast(e.message || '提醒详情加载失败');
  }
}

window.addEventListener('message', event => {
  if (event.origin !== location.origin) return;
  if (event.data?.type === 'openCourtRecord') {
    state.courtOnline.focusRecordId = Number(event.data.recordId || 0);
    switchTab('courtOnline');
    return;
  }
  if (event.data?.type === 'courtOnlineLocate') {
    const kind = String(event.data.kind || '');
    if (kind) {
      courtSetLocation(kind, event.data.query);
      if ($('courtSearch')) $('courtSearch').value = state.courtOnline.q;
      for (const id of ['coAsCaseNo', 'coAsCourt', 'coAsParty']) if ($(id)) $(id).value = '';
    }
    if (activeTab !== 'courtOnline') switchTab('courtOnline');
    else loadCourtOnline();
    return;
  }
  if (event.source === window.parent && event.data?.type === 'apex:return-case-reading-notes' && event.data.version === 1) {
    const caseId = Number(event.data.caseId);
    if (!Number.isSafeInteger(caseId) || caseId <= 0) return;
    if (Number(state.caseResearch.caseId) === caseId && state.caseResearch.section === 'notes') return;
    openCaseResearchShortcut(caseId, 'notes');
    return;
  }
  if (event.data?.type === 'openCaseResearchWorkspace') {
    const caseId = Number(event.data.caseId || 0);
    const section = event.data.section === 'memo' ? 'memo' : 'ledger';
    if (!caseId) return;
    openDetail('cases', caseId).then(() => openCaseResearchWorkspace(caseId, section)).catch(e => toast(e.message || '案件详情加载失败'));
    return;
  }
  if (event.data?.type === 'openHomeReminderItem') openHomeReminderItem(String(event.data.view || ''), Number(event.data.itemId || 0));
});

function setTopAddButtonContent(btn, text, narrow) {
  // Replacing a button's child during a pointer press can discard the ensuing
  // click in WebKit (and on the compact SVG button in Chromium). Status/API
  // updates frequently call updateTopAdd, so leave identical content intact.
  if (narrow) {
    if (btn.childElementCount !== 1 || btn.firstElementChild?.localName !== 'svg' || btn.textContent) {
      btn.innerHTML = `<svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2v12M2 8h12" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>`;
    }
  } else if (activeTab === 'prepaidExpenses') {
    if (btn.childElementCount || btn.textContent !== text) btn.textContent = text;
  } else if (!btn.querySelector('.home-add-icon') || btn.textContent !== text) {
    btn.innerHTML = '<span class="home-add-icon" aria-hidden="true">' + caseHomeIcon('plus', 16) + '</span>' + esc(text);
  }
}

function updateTopAdd() {
  const btn = $('topAddBtn');
  const menu = $('topAddMenu');
  const caret = $('topAddCaret');
  if (!btn || !menu || !caret) return;
  const calendar = activeTab === 'caseCalendar';
  const visible = !!tabMeta[activeTab] || ['home', 'prepaidExpenses', 'judicialMessages', 'caseCalendar'].includes(activeTab);
  menu.style.display = visible ? 'inline-flex' : 'none';
  const narrow = window.matchMedia('(max-width: 900px)').matches;
  const series = (activeTab === 'home' || activeTab === 'cases') && !narrow;
  btn.disabled = isOfflineReadonly() && !canWriteCurrentTabOffline() &&
    !(phoneLan && ['cases', 'home', 'todos'].includes(activeTab) && window.top.StellaOfflineView);
  if (btn.disabled || (!series && !calendar) || menu.classList.contains('calendar-add') !== calendar) closeTopAddMenu();
  menu.classList.toggle('calendar-add', calendar);
  caret.style.display = series ? 'inline-flex' : 'none';
  caret.disabled = btn.disabled;
  btn.style.display = 'inline-flex';
  if (calendar) {
    if (!$('calendarAddDropdown')) {
      $('topAddDropdown').insertAdjacentHTML('beforeend', `<div id="calendarAddDropdown" role="menu" aria-label="选择日程类型">
        ${Object.entries(REMINDER_ICONS).map(([tab, icon]) => `<button type="button" role="menuitem" tabindex="-1" data-calendar-add="${tab}" onclick="chooseCalendarReminder('${tab}')">${courtIcon(icon)}${esc(tabMeta[tab].label)}</button>`).join('')}
      </div>`);
    }
    btn.setAttribute('aria-haspopup', 'menu');
    btn.setAttribute('aria-controls', 'calendarAddDropdown');
    btn.setAttribute('aria-expanded', String(menu.classList.contains('open')));
  } else {
    btn.removeAttribute('aria-haspopup');
    btn.removeAttribute('aria-controls');
    btn.removeAttribute('aria-expanded');
  }
  if (calendar || activeTab === 'judicialMessages') {
    const text = calendar ? '新增日程' : '新增司法短信';
    setTopAddButtonContent(btn, text, narrow);
    btn.setAttribute('aria-label', text);
  } else if (activeTab === 'prepaidExpenses') {
    setTopAddButtonContent(btn, '新增收支', narrow);
    btn.setAttribute('aria-label', '新增团队费用收支记录');
  } else if (tabMeta[activeTab] || activeTab === 'home') {
    const label = (tabMeta[activeTab] || tabMeta.cases).label;
    const text = label === '案件' ? '新建' : `新建${label}`;
    setTopAddButtonContent(btn, text, narrow);
    btn.setAttribute('aria-label', label === '案件' ? '新建案件' : text);
  }
}

function runTopAddAction() {
  if (phoneLan && (state.offlineMode || window.top.StellaOffline?.offline) && window.top.StellaOfflineView) {
    return window.top.StellaOfflineView.open(activeTab === 'todos' ? 'cases' : 'case');
  }
  if (activeTab === 'caseCalendar') return toggleTopAddMenu();
  if (activeTab === 'judicialMessages') return openManualJudicialImport();
  if (activeTab === 'prepaidExpenses') return openPrepaidEditor();
  if (activeTab === 'cases' || activeTab === 'home') return openNewCaseDetail();
  if (tabMeta[activeTab]) openEditor(activeTab);
}

// 日历的主按钮选择事项类型，其他页面保留原有的单击新建和系列案件箭头。
function toggleTopAddMenu(event) {
  event?.preventDefault();
  event?.stopPropagation();
  const menu = $('topAddMenu');
  const caret = $('topAddCaret');
  if (!menu || !caret || caret.disabled) return;
  const open = !menu.classList.contains('open');
  setTopAddMenuOpen(open);
  if (open) $(activeTab === 'caseCalendar' ? 'calendarAddDropdown' : 'topAddDropdown').querySelector('button').focus({ preventScroll: true });
}

function setTopAddMenuOpen(open) {
  const menu = $('topAddMenu');
  const caret = $('topAddCaret');
  menu?.classList.toggle('open', !!open);
  const trigger = menu?.classList.contains('calendar-add') ? $('topAddBtn') : caret;
  trigger?.setAttribute('aria-expanded', String(open));
}

function closeTopAddMenu() {
  setTopAddMenuOpen(false);
}

function chooseNewSeries() {
  closeTopAddMenu();
  $('topAddCaret')?.focus({ preventScroll: true });
  openNewSeries();
}

async function chooseCalendarReminder(tab) {
  closeTopAddMenu();
  $('topAddBtn').focus({ preventScroll: true });
  if (activeTab !== 'caseCalendar') return;
  const editor = await openEditor(tab);
  if (editor && state.editing === editor) $('drawerCloseButton').focus({ preventScroll: true });
}

document.addEventListener('pointerdown', (event) => {
  const menu = $('topAddMenu');
  if (menu?.classList.contains('open') && !menu.contains(event.target)) closeTopAddMenu();
}, true);
document.addEventListener('keydown', (event) => {
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End', 'Escape', 'Tab'].includes(event.key)) return;
  const menu = $('topAddMenu');
  const calendar = menu?.classList.contains('calendar-add');
  if (calendar && menu.contains(event.target) && ['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
    event.preventDefault();
    const items = [...$('calendarAddDropdown').querySelectorAll('button')];
    const index = items.indexOf(event.target);
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
      : event.key === 'ArrowUp' ? (index <= 0 ? items.length - 1 : index - 1) : (index + 1) % items.length;
    setTopAddMenuOpen(true);
    items[next].focus();
    return;
  }
  if (!menu?.classList.contains('open')) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
  } else if (event.key !== 'Tab') return;
  closeTopAddMenu();
  $(calendar ? 'topAddBtn' : 'topAddCaret')?.focus({ preventScroll: true });
});

let caseListLoadSequence = 0;
async function loadList({ searchOnly = false } = {}) {
  const requestSequence = ++caseListLoadSequence;
  const tab = activeTab;
  const meta = tabMeta[tab];
  if (!meta) return;
  const params = new URLSearchParams();
  if (state.q) params.set('q', state.q);
  if (state.searchField && state.searchField !== 'all') params.set('search_field', state.searchField);
  if (state.due) params.set('due', state.due);
  if (tab === 'cases' && !searchOnly) state.caseCollectionsReady = false;
  const data = await api(`${meta.endpoint}?${params}`);
  if (requestSequence !== caseListLoadSequence || activeTab !== tab) return;
  if (tab === 'cases') {
    // Only the active list depends on its search field and keywords.
    if (!state.caseCollectionsReady) await loadCaseCollections(requestSequence);
    if (requestSequence !== caseListLoadSequence || activeTab !== tab) return;
    state.selectedCaseIds.clear();
    state.items.cases = sortCasesForList(applyLocalCasePins(data.items || []));
  } else {
    state.items[tab] = groupSeriesReminderItems(data.items || [], tab);
  }
  renderTable();
}

function groupSeriesReminderItems(items, tab) {
  const rows = [...items];
  return rows.sort((a, b) => compareReminderItems(a, b, tab));
}
function getReminderSortValue(item, tab) { return tab === 'todos' ? item.remind_at : tab === 'hearings' ? item.hearing_at : item.deadline_at; }
function compareReminderItems(a, b, tab) {
  const left = parseDateLoose(getReminderSortValue(a, tab));
  const right = parseDateLoose(getReminderSortValue(b, tab));
  if (!left || !right) {
    if (left) return -1;
    if (right) return 1;
  } else if (left.getTime() !== right.getTime()) {
    return left - right;
  }
  return String(b.id).localeCompare(String(a.id), undefined, { numeric: true });
}
function openSeriesReminderGroup(item) {
  const items = item.group_items || [];
  state.editing = { tab: activeTab, item, mode:'detail' };
  matterTitle(REMINDER_ICONS[activeTab], `${tabMeta[activeTab].label}汇总`);
  const group_items = items.map(entry => ({
    ...entry, child_display_name: entry.child_display_name || entry.title,
    item_type: activeTab === 'preservations' ? 'preservation' : entry.item_type,
    event_type: entry.todo_title || entry.reminder_type || entry.preservation_type || entry.appeal_type,
    due_at: getReminderSortValue(entry,activeTab),
    detail: entry.notes || entry.location || entry.asset_content || entry.case_no
  }));
  $('drawerBody').innerHTML = seriesAgendaHtml({...item, group_items});
  makeDetailFieldsCopyable($('drawerBody'));
  $('drawerFoot').innerHTML = `<button class="btn" onclick="closeEditor()">关闭</button><button class="btn primary" onclick="closeEditor(); openSeriesWorkspace(${Number(item.series_id)})">打开系列案件</button>`;
  $('drawerMask').classList.add('show'); $('drawer').classList.add('show','detail-mode');
}

const LIST_FIELD_OPTIONS = [
  ['all', '全部字段'],
  ['client', '客户名称'],
  ['title', '案件名称'],
  ['opponent', '对方当事人名称'],
  ['case_type', '案件类型'],
  ['current_stage', '当前阶段'],
];
const LIST_DUE_OPTIONS = [['', '全部期限'], ['overdue', '逾期'], ['7d', '7日内'], ['30d', '30日内']];
const listHeroIcons = {
  search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="6.4"/><path d="m20.3 20.3-3.9-3.9"/></svg>',
  users: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="9" cy="8" r="3.2"/><path d="M3.5 19c.6-3 2.8-4.6 5.5-4.6s4.9 1.6 5.5 4.6"/><circle cx="16.5" cy="9" r="2.6"/><path d="M16.8 14.6c2.2.2 3.5 1.6 3.9 3.9"/></svg>',
  opponent: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20h16"/><path d="M6 20V6.8L12 4l6 2.8V20"/><path d="M9.5 20v-4.4h5V20"/></svg>',
  edit: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20h4.2L19.4 8.8a2.1 2.1 0 0 0-3-3L5.2 17 4 20z"/><path d="M13.5 6.5l3 3"/></svg>',
  check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m4.5 12.5 5 5 10-11"/></svg>',
  trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h16M9.5 7V4.8h5V7M6.5 7l1 13h9l1-13"/><path d="M10 11v5.5M14 11v5.5"/></svg>',
  archive: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="4.5" width="17" height="4.6" rx="1.2"/><path d="M5.4 9.1V19a1 1 0 0 0 1 1h11.2a1 1 0 0 0 1-1V9.1"/><path d="M10 13h4"/></svg>',
};
function listStatusLabel(tab) {
  return { cases: '案件列表', todos: '待办事项', hearings: '开庭提醒', preservations: '财产保全', appeals: '上诉/异议期' }[tab] || '案件管理';
}
function listSearchPlaceholder(tab) {
  return tab === 'cases' ? '搜索案件名称、客户、对方当事人或案号' : '搜索案件名称、案号或事项内容';
}
function listStatusItem(label, value, tone = '', title = '') {
  return `<div class="jm-status-item ${tone}"${title ? ` title="${esc(title)}"` : ''}><i class="jm-dot"></i><span class="jm-status-label">${esc(label)}</span><strong>${esc(value)}</strong></div>`;
}
function listHeroStatusItems(tab, items) {
  const parts = [];
  if (tab === 'cases') {
    const pinned = items.filter(item => item.pinned).length;
    const series = items.filter(item => item.case_kind === 'series').length;
    parts.push(listStatusItem('置顶案件', pinned ? `${pinned} 个` : '未置顶', pinned ? 'ok' : '', '在列表中置顶显示的案件'));
    parts.push(listStatusItem('系列案件', `${series} 组`, 'ok'));
  } else {
    const overdue = items.filter(item => isItemOverdue(item, tab)).length;
    parts.push(listStatusItem('已过期记录', `${overdue} 条`, overdue ? 'warn' : 'ok', '仅表示记录日期早于今天，不代表事项尚未完成；记录会保留，供回查'));
  }
  const cache = listStatusItem('离线缓存', offlineStatusText(), state.offlineMode ? 'warn' : state.offlineReady ? 'ok' : '', '点击顶栏缓存图标可查看详情');
  return parts.join('<i class="jm-status-sep"></i>') + cache;
}
function listHeroActionsHtml(tab) {
  if (tab !== 'cases' || isOfflineReadonly()) return '';
  const editing = state.caseListEditing;
  return `<div class="jm-hero-actions">
    ${editing ? `
      <button class="jm-ghost-btn danger" title="删除所选案件（进入垃圾站）" onclick="bulkDeleteCases()">${listHeroIcons.trash}批量删除</button>
      <button class="jm-ghost-btn" title="确认所选案件已结案并归档" onclick="bulkArchiveCases()">${listHeroIcons.archive}确认已结案</button>` : `
      <button class="jm-ghost-btn" title="维护委托人档案" onclick="openClientManager()">${listHeroIcons.users}委托人管理</button>
      <button class="jm-ghost-btn" title="维护对方当事人档案" onclick="openOpponentManager()">${listHeroIcons.opponent}对方管理</button>`}
    <button class="jm-scan-btn" title="${editing ? '退出批量编辑模式' : '进入批量编辑模式'}" onclick="toggleCaseListEditing()">${editing ? listHeroIcons.check : listHeroIcons.edit}<span class="jm-scan-label">${editing ? '完成编辑' : '编辑列表'}</span></button>
  </div>`;
}
function listHeroHtml(tab) {
  const items = state.items[tab] || [];
  const isCases = tab === 'cases';
  const dueSegs = isCases ? '' : `<div class="jm-seg" role="tablist" aria-label="期限筛选">${LIST_DUE_OPTIONS.map(([value, label]) => `<button class="jm-seg-item ${state.due === value ? 'active' : ''}" role="tab" aria-selected="${state.due === value}" data-list-due="${value}" onclick="setListDue('${value}')">${label}</button>`).join('')}</div>`;
  const fieldLabel = (LIST_FIELD_OPTIONS.find(([value]) => value === state.searchField) || LIST_FIELD_OPTIONS[0])[1];
  const fieldDd = `<div class="jm-dd" id="listFieldDd"><button type="button" class="jm-field jm-dd-trigger" onclick="toggleListFieldDropdown(event)" aria-haspopup="listbox" aria-expanded="false"><span class="jm-dd-label">${esc(fieldLabel)}</span><i class="jm-dd-caret"></i></button><div class="jm-dd-menu" role="listbox" aria-label="筛选字段">${LIST_FIELD_OPTIONS.map(([value, label]) => `<button type="button" class="jm-dd-option${state.searchField === value ? ' active' : ''}" data-value="${value}">${esc(label)}</button>`).join('')}</div></div>`;
  const searchField = `<div class="jm-search-field" onclick="if(event.target===this)this.querySelector('input').focus()">${listHeroIcons.search}<input data-apex-page-search aria-label="${esc(listSearchPlaceholder(tab))}" placeholder="${esc(listSearchPlaceholder(tab))}" value="${esc(state.q)}" oninput="updateListSearch(this,event)" onkeydown="listSearchKey(this,event)"><button type="button" class="list-search-clear" aria-label="清空搜索" title="清空搜索 (Esc)" onclick="clearListSearch(this.previousElementSibling)"><i class="apex-close-icon-sm" aria-hidden="true"></i></button></div>`;
  const overdueToggle = isCases ? '' : hideOverdueToggle();
  return `<div class="jm-hero-wrap list-hero-wrap">
      <header class="jm-hero list-hero">
        <span class="jm-aurora" aria-hidden="true"></span>
        <div class="jm-hero-top">
          <div class="jm-hero-title"><h2>${esc(listStatusLabel(tab))}</h2><span class="jm-hero-total" id="listHeroTotal">共 ${items.length} 条</span></div>
          <div class="jm-status-strip" id="listHeroStatus">${listHeroStatusItems(tab, items)}</div>
        </div>
        <div class="jm-filter-row">${dueSegs}${fieldDd}${searchField}${overdueToggle}${listHeroActionsHtml(tab)}</div>
      </header>
    </div>`;
}
function updateListHeroMeta() {
  if (!['cases', 'todos', 'hearings', 'preservations', 'appeals'].includes(activeTab)) return;
  const items = state.items[activeTab] || [];
  document.querySelectorAll('[data-list-due]').forEach(button => {
    const selected = button.dataset.listDue === state.due;
    button.classList.toggle('active', selected);
    button.setAttribute('aria-selected', String(selected));
  });
  document.querySelectorAll('#content .jm-seg').forEach(group => updateSegmentGlass(group));
  document.querySelectorAll('.mobile-filter-due').forEach(select => { select.value = state.due; });
  document.querySelectorAll('[data-hide-overdue-toggle]').forEach(label => {
    label.classList.toggle('active', state.hideOverdue);
    label.title = state.hideOverdue ? '显示已过期事项' : '隐藏已过期事项';
    const input = label.querySelector('input');
    if (input) input.checked = state.hideOverdue;
  });
  const total = $('listHeroTotal');
  if (total) total.textContent = `共 ${items.length} 条`;
  const strip = $('listHeroStatus');
  if (strip) strip.innerHTML = listHeroStatusItems(activeTab, items);
}
function render() {
  renderMobileFilters();
  if (activeTab === 'home') return renderCaseHome();
  if (activeTab === 'caseCalendar') return renderCaseCalendar();
  if (activeTab === 'calendar') return renderCalendar();
  if (activeTab === 'judicialMessages') return renderJudicialMessages();
  if (activeTab === 'courtOnline') return renderCourtOnline();
  if (activeTab === 'prepaidExpenses') return renderPrepaidExpenses();
  $('content').innerHTML = `${listHeroHtml(activeTab)}
    <div class="table-wrap${activeTab === 'cases' ? ' case-list-table-wrap' : ''}"><div class="empty">加载中...</div></div>`;
  renderTable();
}

function prepaidMoney(value) {
  const number = Number(value || 0);
  return new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY', minimumFractionDigits: 2 }).format(number);
}

function prepaidFilterParams() {
  const f = state.prepaidExpenses.filters;
  const params = new URLSearchParams();
  if (f.dateFrom) params.set('date_from', f.dateFrom);
  if (f.dateTo) params.set('date_to', f.dateTo);
  if (f.entryType) params.set('entry_type', f.entryType);
  if (f.project) params.set('project', f.project);
  if (f.category) params.set('category', f.category);
  if (f.q) params.set('q', f.q);
  return params;
}

async function loadPrepaidExpenses() {
  try {
    const data = await api(`/api/case-manager/prepaid-expenses?${prepaidFilterParams()}`);
    state.prepaidExpenses.items = data.items || [];
    state.prepaidExpenses.summary = data.summary || { balance: 0, advance: 0, expense: 0, record_count: 0 };
    state.prepaidExpenses.categories = data.categories || state.prepaidExpenses.categories;
    state.prepaidExpenses.presets = data.presets || state.prepaidExpenses.presets;
    state.prepaidExpenses.sync = data.sync || {};
    if (activeTab === 'prepaidExpenses') renderPrepaidExpenses();
  } catch (error) {
    if (activeTab === 'prepaidExpenses') {
      $('content').innerHTML = `<div class="empty">${esc(error.message || '团队费用管理加载失败')}</div>`;
    }
  }
}

function prepaidSyncDescription(sync) {
  if (!sync?.configured) return '尚未配置飞书表单同步，本地记账功能可正常使用';
  if (sync.last_error) return `最近同步异常：${sync.last_error}`;
  if (sync.project_options_error) return `案件选项同步异常：${sync.project_options_error}`;
  if (sync.last_success_at) {
    const result = sync.last_result || {};
    return `最近同步 ${fmt(sync.last_success_at)} · 新增 ${Number(result.imported || 0)} 条 · 待修正 ${Number(sync.issue_count || 0)} 条`;
  }
  return '飞书已配置，等待首次同步';
}

function prepaidTableRows(items) {
  if (!items.length) return `<tr><td colspan="8"><div class="empty">当前筛选条件下暂无收支记录</div></td></tr>`;
  return items.map(item => {
    const amountClass = item.entry_type === 'advance' ? 'advance' : 'expense';
    const signed = item.entry_type === 'advance' ? `+${prepaidMoney(item.amount)}` : `−${prepaidMoney(item.amount)}`;
    const running = Number(item.running_balance || 0);
    return `<tr>
      <td>${esc(dateOnly(item.occurred_on))}</td>
      <td><span class="tag">${esc(item.entry_type_label || '')}</span>${item.source_type === 'feishu' ? '<span class="prepaid-source-badge">来自飞书</span>' : ''}</td>
      <td><div class="truncate" title="${esc(item.project_name || '')}">${esc(item.project_name || '—')}</div></td>
      <td>${item.category ? `<span class="tag">${esc(item.category)}</span>` : '—'}</td>
      <td><div class="prepaid-content-main">${esc(item.description || (item.entry_type === 'advance' ? '团队备用金' : '—'))}</div></td>
      <td class="prepaid-amount ${amountClass}">${signed}</td>
      <td class="prepaid-running-balance ${running < 0 ? 'negative' : ''}">${prepaidMoney(running)}</td>
      <td class="action-cell"><div class="actions">
        <button class="btn" type="button" onclick="openPrepaidEditorById(${Number(item.id)})">编辑</button>
        <button class="btn danger" type="button" onclick="deletePrepaidExpense(${Number(item.id)})">删除</button>
      </div></td>
    </tr>`;
  }).join('');
}

function prepaidMobileCards(items) {
  if (!items.length) return '<div class="empty">当前筛选条件下暂无收支记录</div>';
  return items.map(item => {
    const amountClass = item.entry_type === 'advance' ? 'advance' : 'expense';
    const signed = item.entry_type === 'advance' ? `+${prepaidMoney(item.amount)}` : `−${prepaidMoney(item.amount)}`;
    return `<article class="prepaid-mobile-card">
      <div class="prepaid-mobile-head"><strong>${esc(item.description || item.entry_type_label || '收支记录')}</strong><span class="prepaid-amount ${amountClass}">${signed}</span></div>
      <p>${esc(item.project_name || '未关联项目')}${item.category ? ` · ${esc(item.category)}` : ''}${item.source_type === 'feishu' ? '<span class="prepaid-source-badge">来自飞书</span>' : ''}</p>
      <div class="prepaid-mobile-foot"><span>${esc(dateOnly(item.occurred_on))} · 余额 ${esc(prepaidMoney(item.running_balance))}</span><span class="prepaid-mobile-actions"><button class="btn" type="button" onclick="openPrepaidEditorById(${Number(item.id)})">编辑</button><button class="btn danger" type="button" onclick="deletePrepaidExpense(${Number(item.id)})">删除</button></span></div>
    </article>`;
  }).join('');
}

function renderPrepaidExpenses() {
  const data = state.prepaidExpenses;
  const summary = data.summary || {};
  const filters = data.filters;
  const sync = data.sync || {};
  const syncClass = sync.last_error ? 'error' : sync.configured && sync.last_success_at ? 'ready' : '';
  $('content').innerHTML = `<section class="prepaid-page">
    <div class="prepaid-summary">
      <article class="prepaid-summary-card balance"><span>团队备用金剩余金额</span><strong class="${Number(summary.balance || 0) < 0 ? 'negative' : ''}">${prepaidMoney(summary.balance)}</strong></article>
      <article class="prepaid-summary-card advance"><span>累计团队备用金</span><strong>${prepaidMoney(summary.advance)}</strong></article>
      <article class="prepaid-summary-card expense"><span>累计团队支出</span><strong>${prepaidMoney(summary.expense)}</strong></article>
    </div>
    <div class="prepaid-sync-strip">
      <div class="prepaid-sync-copy"><span class="prepaid-sync-dot ${syncClass}"></span><strong>飞书表单同步</strong><span>${esc(prepaidSyncDescription(sync))}</span></div>
      <div class="prepaid-sync-actions">
        ${state.prepaidExpenses.settings?.form_url || state.prepaidExpenses.settings?.base_url ? `<button class="btn" type="button" onclick="openPrepaidFeishuForm()">打开表单</button>` : ''}
        <button class="btn" type="button" onclick="openPrepaidFeishuSettings()"><span>同步设置</span>⚙</button>
        <button class="btn" type="button" onclick="syncPrepaidExpenses(true)" ${state.prepaidExpenses.syncing || isOfflineReadonly() ? 'disabled' : ''}><span>${state.prepaidExpenses.syncing ? '同步中' : '立即同步'}</span>↻</button>
      </div>
    </div>
    <div class="prepaid-toolbar">
      <div class="prepaid-filters">
        <input class="input prepaid-date" type="date" aria-label="开始日期" value="${esc(filters.dateFrom)}" onchange="state.prepaidExpenses.filters.dateFrom=this.value;loadPrepaidExpenses()">
        <input class="input prepaid-date" type="date" aria-label="结束日期" value="${esc(filters.dateTo)}" onchange="state.prepaidExpenses.filters.dateTo=this.value;loadPrepaidExpenses()">
        <select aria-label="流水类型" onchange="state.prepaidExpenses.filters.entryType=this.value;loadPrepaidExpenses()">
          ${option('', '全部类型', filters.entryType)}${option('expense', '团队支出', filters.entryType)}${option('advance', '团队备用金', filters.entryType)}
        </select>
        <select aria-label="支出分类" onchange="state.prepaidExpenses.filters.category=this.value;loadPrepaidExpenses()">
          ${option('', '全部分类', filters.category)}${data.categories.map(value => option(value, value, filters.category)).join('')}
        </select>
        <input class="input prepaid-search" placeholder="筛选对应项目" value="${esc(filters.project)}" oninput="state.prepaidExpenses.filters.project=this.value;debouncePrepaidLoad()">
        <input class="input prepaid-search" placeholder="搜索支出内容" value="${esc(filters.q)}" oninput="state.prepaidExpenses.filters.q=this.value;debouncePrepaidLoad()">
        <button class="btn" type="button" onclick="resetPrepaidFilters()">重置</button>
      </div>
      <button class="btn" type="button" onclick="exportPrepaidExpenses()" ${isOfflineReadonly() ? 'disabled' : ''}>导出 Excel</button>
    </div>
    <div class="prepaid-list">
      <div class="table-x-scroll"><table class="data-table prepaid-table"><colgroup><col style="width:11%"><col style="width:14%"><col style="width:17%"><col style="width:14%"><col style="width:20%"><col style="width:10%"><col style="width:10%"><col style="width:12%"></colgroup>
        <thead><tr><th>收支时间</th><th>收支类型</th><th>对应项目</th><th>支出分类</th><th>支出内容</th><th style="text-align:right">金额</th><th style="text-align:right">当时余额</th><th>操作</th></tr></thead>
        <tbody>${prepaidTableRows(data.items || [])}</tbody></table></div>
      <div class="prepaid-mobile-list">${prepaidMobileCards(data.items || [])}</div>
    </div>
  </section>`;
  if (!data.settings && !isOfflineReadonly()) loadPrepaidSettings(true);
}

let prepaidLoadTimer = null;
function debouncePrepaidLoad() {
  clearTimeout(prepaidLoadTimer);
  prepaidLoadTimer = setTimeout(loadPrepaidExpenses, 240);
}

function resetPrepaidFilters() {
  state.prepaidExpenses.filters = { dateFrom: '', dateTo: '', entryType: '', project: '', category: '', q: '' };
  loadPrepaidExpenses();
}

function localTodayValue() {
  const now = new Date();
  const adjusted = new Date(now.getTime() - now.getTimezoneOffset() * 60000);
  return adjusted.toISOString().slice(0, 10);
}

function openPrepaidEditorById(id) {
  const item = (state.prepaidExpenses.items || []).find(entry => Number(entry.id) === Number(id));
  if (item) openPrepaidEditor(item);
}

function openPrepaidEditor(item = null) {
  if (!requireOnlineAction()) return;
  state.prepaidExpenses.editing = item ? { ...item } : null;
  state.prepaidExpenses.categoryDraft = [...state.prepaidExpenses.categories];
  state.prepaidExpenses.presetDraft = {
    expense: [...(state.prepaidExpenses.presets.expense || [])],
    advance: [...(state.prepaidExpenses.presets.advance || [])]
  };
  const entryType = item?.entry_type || 'expense';
  const categoryValues = [...state.prepaidExpenses.categories];
  if (item?.category && !categoryValues.includes(item.category)) categoryValues.unshift(item.category);
  $('drawerTitle').textContent = item ? '编辑收支记录' : '新增收支记录';
  $('drawerHeadActions').innerHTML = '';
  $('drawerBody').innerHTML = `<div class="prepaid-editor">
    <div class="prepaid-type-switch">
      <label class="prepaid-type-option"><input type="radio" name="prepaid_entry_type" value="expense" ${entryType === 'expense' ? 'checked' : ''} onchange="prepaidEditorTypeChanged()"><span>团队支出</span></label>
      <label class="prepaid-type-option"><input type="radio" name="prepaid_entry_type" value="advance" ${entryType === 'advance' ? 'checked' : ''} onchange="prepaidEditorTypeChanged()"><span>团队备用金</span></label>
    </div>
    <div class="prepaid-form-grid">
      <div class="field"><label>收支时间</label><input class="input" id="prepaidOccurredOn" type="date" value="${esc(item?.occurred_on || localTodayValue())}" oninput="updatePrepaidBalancePreview()"></div>
      <div class="field" id="prepaidCategoryField"><label class="prepaid-category-label"><span>支出分类（可选）</span><button type="button" class="prepaid-category-manage-link" onclick="togglePrepaidCategoryManager()">管理分类</button></label><select id="prepaidCategory">${option('', '不分类', item?.category || '')}${categoryValues.map(value => option(value, value, item?.category || '')).join('')}</select><div class="prepaid-category-manager" id="prepaidCategoryManager"></div></div>
      <div class="field full prepaid-project-field" id="prepaidProjectField"><label>对应项目（可选）</label><input class="input" id="prepaidProjectName" value="${esc(item?.project_name || '')}" placeholder="可搜索案件，也可直接填写项目名称" autocomplete="off" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="prepaidProjectSuggestions"><div class="prepaid-project-suggestions" id="prepaidProjectSuggestions" role="listbox"></div></div>
      <div class="field full"><label class="prepaid-category-label"><span id="prepaidDescriptionLabel">支出内容</span><span><button type="button" class="prepaid-category-manage-link" onclick="saveCurrentPrepaidDescriptionPreset()">保存为常用项</button><button type="button" class="prepaid-category-manage-link" onclick="togglePrepaidDescriptionPresetManager()">管理常用项</button></span></label><select id="prepaidDescriptionPreset" onchange="applyPrepaidDescriptionPreset(this.value)"></select><textarea id="prepaidDescription" placeholder="例如：文件快递费（顺丰、EMS）">${esc(item?.description || '')}</textarea><div class="prepaid-category-manager" id="prepaidDescriptionPresetManager"></div></div>
      <div class="field full"><label>具体金额</label><input class="input" id="prepaidAmount" type="number" min="0.01" step="0.01" inputmode="decimal" value="${item?.amount != null ? esc(Number(item.amount).toFixed(2)) : ''}" placeholder="0.00" oninput="updatePrepaidBalancePreview()"></div>
    </div>
    <div class="prepaid-balance-preview"><span>保存后预计剩余金额</span><strong id="prepaidBalancePreview">${prepaidMoney(state.prepaidExpenses.summary.balance)}</strong></div>
  </div>`;
  $('drawerFoot').innerHTML = `<button class="btn" onclick="closeEditor();state.prepaidExpenses.editing=null">取消</button><button class="btn primary" id="savePrepaidExpenseButton" onclick="savePrepaidExpense()">保存</button>`;
  $('drawerMask').classList.add('show');
  $('drawer').classList.add('show');
  $('drawer').classList.remove('detail-mode');
  prepaidEditorTypeChanged();
  ApexCasePicker.attach({ input: $('prepaidProjectName'), menu: $('prepaidProjectSuggestions'), request: api,
    onSelect: item => { $('prepaidProjectName').value = item.title || ''; } });
  setTimeout(() => (item ? $('prepaidDescription') : $('prepaidAmount'))?.focus(), 0);
}

function prepaidEditorType() {
  return document.querySelector('[name="prepaid_entry_type"]:checked')?.value || 'expense';
}

function prepaidEditorTypeChanged() {
  const expense = prepaidEditorType() === 'expense';
  if ($('prepaidCategoryField')) $('prepaidCategoryField').style.display = expense ? '' : 'none';
  if ($('prepaidProjectField')) $('prepaidProjectField').style.display = expense ? '' : 'none';
  if ($('prepaidDescriptionLabel')) $('prepaidDescriptionLabel').textContent = expense ? '支出内容' : '备用金说明（可选）';
  if ($('prepaidDescription')) $('prepaidDescription').placeholder = expense ? '例如：文件快递费（顺丰、EMS）' : '例如：团队转入备用金';
  renderPrepaidDescriptionPresetSelect();
  if ($('prepaidDescriptionPresetManager')?.classList.contains('show')) renderPrepaidDescriptionPresetManager();
  updatePrepaidBalancePreview();
}

function togglePrepaidCategoryManager() {
  const host = $('prepaidCategoryManager');
  if (!host) return;
  const show = !host.classList.contains('show');
  host.classList.toggle('show', show);
  if (show) renderPrepaidCategoryManager();
}

function renderPrepaidCategoryManager() {
  const host = $('prepaidCategoryManager');
  if (!host) return;
  host.innerHTML = `${state.prepaidExpenses.categoryDraft.map((value, index) => `<div class="prepaid-category-row"><input class="input" value="${esc(value)}" maxlength="60" aria-label="支出分类 ${index + 1}" oninput="state.prepaidExpenses.categoryDraft[${index}]=this.value"><button type="button" class="btn danger" onclick="removePrepaidCategory(${index})">删除</button></div>`).join('')}<div class="prepaid-category-add"><input class="input" id="newPrepaidCategory" maxlength="60" placeholder="新增分类名称" onkeydown="if(event.key==='Enter'){event.preventDefault();addPrepaidCategory()}"><button type="button" class="btn" onclick="addPrepaidCategory()">增加</button></div><div class="prepaid-category-actions"><button type="button" class="btn primary" id="savePrepaidCategoriesButton" onclick="savePrepaidCategories()">保存分类</button></div>`;
}

function removePrepaidCategory(index) {
  state.prepaidExpenses.categoryDraft.splice(index, 1);
  renderPrepaidCategoryManager();
}

function addPrepaidCategory() {
  const input = $('newPrepaidCategory');
  const value = (input?.value || '').trim();
  if (!value) return;
  if (state.prepaidExpenses.categoryDraft.some(item => item.trim() === value)) {
    toast('该分类已存在');
    return;
  }
  state.prepaidExpenses.categoryDraft.push(value);
  renderPrepaidCategoryManager();
}

async function savePrepaidCategories() {
  const categories = state.prepaidExpenses.categoryDraft.map(value => value.trim()).filter((value, index, all) => value && all.indexOf(value) === index);
  const button = $('savePrepaidCategoriesButton');
  if (button) { button.disabled = true; button.textContent = '保存中…'; }
  try {
    const data = await api('/api/case-manager/prepaid-expenses/categories', {
      method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ categories })
    });
    state.prepaidExpenses.categories = data.categories || categories;
    state.prepaidExpenses.categoryDraft = [...state.prepaidExpenses.categories];
    const select = $('prepaidCategory');
    if (select) {
      const selected = select.value;
      select.innerHTML = `${option('', '不分类', selected)}${state.prepaidExpenses.categories.map(value => option(value, value, selected)).join('')}`;
    }
    renderPrepaidCategoryManager();
    toast('支出分类已保存');
    await loadPrepaidExpenses();
    scheduleCaseOfflineSnapshot(true, 3000);
  } catch (error) {
    toast(error.message || '分类保存失败');
    if (button) { button.disabled = false; button.textContent = '保存分类'; }
  }
}

function prepaidPresetKind() {
  return prepaidEditorType() === 'advance' ? 'advance' : 'expense';
}

function renderPrepaidDescriptionPresetSelect() {
  const select = $('prepaidDescriptionPreset');
  if (!select) return;
  const values = state.prepaidExpenses.presets[prepaidPresetKind()] || [];
  select.innerHTML = `${option('', '选择常用内容', '')}${values.map(value => option(value, value, '')).join('')}`;
}

function applyPrepaidDescriptionPreset(value) {
  if (!value || !$('prepaidDescription')) return;
  $('prepaidDescription').value = value;
  $('prepaidDescription').focus();
}

function togglePrepaidDescriptionPresetManager() {
  const host = $('prepaidDescriptionPresetManager');
  if (!host) return;
  const show = !host.classList.contains('show');
  host.classList.toggle('show', show);
  if (show) renderPrepaidDescriptionPresetManager();
}

function renderPrepaidDescriptionPresetManager() {
  const host = $('prepaidDescriptionPresetManager');
  if (!host) return;
  const kind = prepaidPresetKind();
  const values = state.prepaidExpenses.presetDraft[kind] || [];
  host.innerHTML = `${values.map((value, index) => `<div class="prepaid-category-row"><input class="input" value="${esc(value)}" maxlength="200" aria-label="常用内容 ${index + 1}" oninput="state.prepaidExpenses.presetDraft['${kind}'][${index}]=this.value"><button type="button" class="btn danger" onclick="removePrepaidDescriptionPreset(${index})">删除</button></div>`).join('')}<div class="prepaid-category-add"><input class="input" id="newPrepaidDescriptionPreset" maxlength="200" placeholder="新增常用内容" onkeydown="if(event.key==='Enter'){event.preventDefault();addPrepaidDescriptionPreset()}"><button type="button" class="btn" onclick="addPrepaidDescriptionPreset()">增加</button></div><div class="prepaid-category-actions"><button type="button" class="btn primary" id="savePrepaidDescriptionPresetsButton" onclick="savePrepaidDescriptionPresets()">保存常用项</button></div>`;
}

function removePrepaidDescriptionPreset(index) {
  state.prepaidExpenses.presetDraft[prepaidPresetKind()].splice(index, 1);
  renderPrepaidDescriptionPresetManager();
}

function addPrepaidDescriptionPreset(value = '') {
  const input = $('newPrepaidDescriptionPreset');
  const content = (value || input?.value || '').trim();
  if (!content) return false;
  const values = state.prepaidExpenses.presetDraft[prepaidPresetKind()];
  if (values.some(item => item.trim() === content)) {
    toast('该常用内容已存在');
    return false;
  }
  values.push(content);
  renderPrepaidDescriptionPresetManager();
  return true;
}

async function persistPrepaidDescriptionPresets(showSuccess = true) {
  const payload = {};
  for (const kind of ['expense', 'advance']) {
    payload[kind] = (state.prepaidExpenses.presetDraft[kind] || [])
      .map(value => value.trim())
      .filter((value, index, all) => value && all.indexOf(value) === index);
  }
  const data = await api('/api/case-manager/prepaid-expenses/presets', {
    method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify(payload)
  });
  state.prepaidExpenses.presets = data.presets || payload;
  state.prepaidExpenses.presetDraft = {
    expense: [...(state.prepaidExpenses.presets.expense || [])],
    advance: [...(state.prepaidExpenses.presets.advance || [])]
  };
  renderPrepaidDescriptionPresetSelect();
  renderPrepaidDescriptionPresetManager();
  if (showSuccess) toast('常用内容已保存');
  scheduleCaseOfflineSnapshot(true, 3000);
}

async function savePrepaidDescriptionPresets() {
  const button = $('savePrepaidDescriptionPresetsButton');
  if (button) { button.disabled = true; button.textContent = '保存中…'; }
  try {
    await persistPrepaidDescriptionPresets(true);
  } catch (error) {
    toast(error.message || '常用内容保存失败');
    if (button) { button.disabled = false; button.textContent = '保存常用项'; }
  }
}

async function saveCurrentPrepaidDescriptionPreset() {
  const value = ($('prepaidDescription')?.value || '').trim();
  if (!value) return toast('请先填写内容');
  if (!addPrepaidDescriptionPreset(value)) return;
  try {
    await persistPrepaidDescriptionPresets(false);
    toast('已保存为常用项');
  } catch (error) {
    toast(error.message || '常用内容保存失败');
  }
}

function updatePrepaidBalancePreview() {
  const current = Number(state.prepaidExpenses.summary.balance || 0);
  const old = state.prepaidExpenses.editing;
  const oldImpact = old ? (old.entry_type === 'advance' ? Number(old.amount || 0) : -Number(old.amount || 0)) : 0;
  const amount = Math.max(0, Number($('prepaidAmount')?.value || 0));
  const newImpact = prepaidEditorType() === 'advance' ? amount : -amount;
  const expected = current - oldImpact + newImpact;
  const host = $('prepaidBalancePreview');
  if (host) {
    host.textContent = prepaidMoney(expected);
    host.classList.toggle('negative', expected < 0);
  }
}

async function savePrepaidExpense() {
  const editing = state.prepaidExpenses.editing;
  const body = {
    occurred_on: $('prepaidOccurredOn')?.value || '',
    entry_type: prepaidEditorType(),
    project_name: prepaidEditorType() === 'expense' ? ($('prepaidProjectName')?.value || '') : '',
    category: prepaidEditorType() === 'expense' ? ($('prepaidCategory')?.value || '') : '',
    description: $('prepaidDescription')?.value || '',
    amount: $('prepaidAmount')?.value || '',
  };
  const button = $('savePrepaidExpenseButton');
  if (button) { button.disabled = true; button.textContent = '保存中…'; }
  try {
    await api(editing?.id ? `/api/case-manager/prepaid-expenses/${editing.id}` : '/api/case-manager/prepaid-expenses', {
      method: editing?.id ? 'PUT' : 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body)
    });
    state.prepaidExpenses.editing = null;
    closeEditor();
    toast(editing?.id ? '收支记录已更新' : '收支记录已保存');
    await loadPrepaidExpenses();
    scheduleCaseOfflineSnapshot(true, 3000);
  } catch (error) {
    toast(error.message || '保存失败');
    if (button) { button.disabled = false; button.textContent = '保存'; }
  }
}

async function deletePrepaidExpense(id) {
  if (!requireOnlineAction()) return;
  if (!confirm('确定删除这条收支记录吗？删除后团队备用金余额会立即重新计算。')) return;
  try {
    await api(`/api/case-manager/prepaid-expenses/${id}`, { method: 'DELETE' });
    toast('收支记录已删除');
    await loadPrepaidExpenses();
    scheduleCaseOfflineSnapshot(true, 3000);
  } catch (error) { toast(error.message || '删除失败'); }
}

function exportPrepaidExpenses() {
  if (!requireOnlineAction()) return;
  ApexDownloads.downloadURL(`/api/case-manager/prepaid-expenses/export?${prepaidFilterParams()}`,'',{category:'expenses',source:'团队费用'});
}

async function syncPrepaidExpenses(showToast = true) {
  if (state.prepaidExpenses.syncing || isOfflineReadonly()) return;
  state.prepaidExpenses.syncing = true;
  if (activeTab === 'prepaidExpenses') renderPrepaidExpenses();
  try {
    const result = await api('/api/case-manager/prepaid-expenses/feishu-sync', { method: 'POST' });
    if (showToast) toast(result.ok ? `飞书同步完成：新增 ${Number(result.imported || 0)} 条` : (result.message || '飞书同步未完成'));
  } catch (error) {
    if (showToast) toast(error.message || '飞书同步失败');
  } finally {
    state.prepaidExpenses.syncing = false;
    await loadPrepaidExpenses();
    scheduleCaseOfflineSnapshot(true, 3000);
  }
}

async function loadPrepaidSettings(rerender = true) {
  try {
    state.prepaidExpenses.settings = await api('/api/case-manager/prepaid-expenses/feishu-settings');
    if (rerender && activeTab === 'prepaidExpenses') renderPrepaidExpenses();
  } catch (e) {}
}

function openPrepaidFeishuForm() {
  const settings = state.prepaidExpenses.settings || {};
  const url = settings.form_url || settings.base_url;
  if (!url) return openPrepaidFeishuSettings();
  window.open(url, '_blank', 'noopener,noreferrer');
}

async function openPrepaidFeishuSettings() {
  if (!requireOnlineAction()) return;
  await loadPrepaidSettings(false);
  const settings = state.prepaidExpenses.settings || {};
  $('drawerTitle').textContent = '飞书团队费用同步设置';
  $('drawerHeadActions').innerHTML = '';
  $('drawerBody').innerHTML = `<div class="prepaid-editor">
    <div class="feishu-settings-guide"><strong>一次配置，手机可长期使用</strong>电脑关闭时，飞书表单仍会保存提交内容；案件管理系统下次启动后自动同步。App Secret 只保存在当前电脑。</div>
    <div class="feishu-setup-steps">
      <div class="feishu-setup-step"><strong>① 创建企业自建应用并取得密钥</strong>打开 <a href="https://open.feishu.cn/app" target="_blank" rel="noopener">飞书开发者后台</a>，选择“创建企业自建应用”。进入“凭证与基础信息”，复制 App ID 与 App Secret 到下方。</div>
      <div class="feishu-setup-step"><strong>② 开通并发布权限</strong>在“权限管理”搜索并开通“查看、评论、编辑和管理多维表格（bitable:app）”；如页面提供更细权限，还应开通“根据条件搜索记录”和“更新记录”。创建版本并发布；企业开启审核时需管理员通过。</div>
      <div class="feishu-setup-step"><strong>③ 创建多维表格和数据表字段</strong>新建多维表格“预支费用快捷提交”，将第一张数据表改为“费用流水”，按下表创建字段。团队备用金时“对应项目”和“支出分类”留空即可。
        <div class="feishu-field-table"><span class="head">字段</span><span class="head">类型</span><span class="head">设置</span><span>支出内容/说明</span><span>文本</span><span>主字段；团队支出时必填</span><span>流水类型</span><span>单选</span><span>团队支出、团队备用金</span><span>发生日期</span><span>日期</span><span>可选</span><span>对应项目</span><span>单选</span><span>由案件管理系统自动更新</span><span>支出分类</span><span>单选</span><span>选项与本地分类一致</span><span>金额</span><span>数字</span><span>必填、大于 0</span><span>同步状态</span><span>单选</span><span>已同步、需修正</span><span>本地记录编号</span><span>文本</span><span>管理字段</span><span>同步时间</span><span>日期</span><span>管理字段</span><span>同步说明</span><span>文本</span><span>管理字段</span></div>
      </div>
      <div class="feishu-setup-step"><strong>④ 授予文档权限并创建手机表单</strong>在多维表格右上角“…”→“更多”→“添加文档应用”，加入刚创建的应用并授予可管理权限。新增“表单”视图，只展示前六个业务字段，把流水类型和金额设为必填，并仅分享给本人。</div>
      <div class="feishu-setup-step"><strong>⑤ 粘贴链接并验证</strong>打开“费用流水”数据表，复制浏览器地址栏中同时包含 <code>/base/</code> 和 <code>table=tbl…</code> 的完整链接；再复制表单分享链接。填写下方内容并点击“保存并验证”。</div>
    </div>
    <div class="field"><label>飞书自建应用 App ID</label><input class="input" id="prepaidFeishuAppId" value="${esc(settings.app_id || '')}" placeholder="cli_xxxxxxxxxxxxxxxx"></div>
    <div class="field"><label>App Secret</label><input class="input" id="prepaidFeishuAppSecret" type="password" value="" placeholder="${esc(settings.app_secret_masked || '请输入 App Secret')}"><div class="muted" style="margin-top:5px;font-size:11px">密钥仅保存在本机私有文件中；留空表示保留现有密钥。</div></div>
    <div class="field"><label>多维表格编辑页面链接（不能填分享链接）</label><input class="input" id="prepaidFeishuBaseUrl" value="${esc(settings.base_url || '')}" placeholder="必须同时包含 /base/ 和 table=tbl…"><div class="muted" style="margin-top:5px;font-size:11px">正确示例：https://xxx.feishu.cn/base/appToken?table=tblTableId&amp;view=vew…</div></div>
    <div class="field"><label>手机表单分享链接（可选）</label><input class="input" id="prepaidFeishuFormUrl" value="${esc(settings.form_url || '')}" placeholder="从“表单”视图复制分享表单链接"></div>
    <div id="prepaidFeishuVerifyResult" class="muted">${settings.configured ? '已有配置；保存时会重新检查连接与字段。' : '尚未配置。'}</div>
  </div>`;
  $('drawerFoot').innerHTML = `<button class="btn" onclick="closeEditor()">取消</button><button class="btn primary" id="savePrepaidFeishuButton" onclick="savePrepaidFeishuSettings()">保存并验证</button>`;
  $('drawerMask').classList.add('show'); $('drawer').classList.add('show'); $('drawer').classList.remove('detail-mode');
}

async function savePrepaidFeishuSettings() {
  const button = $('savePrepaidFeishuButton');
  const resultHost = $('prepaidFeishuVerifyResult');
  if (button) { button.disabled = true; button.textContent = '正在验证…'; }
  if (resultHost) resultHost.textContent = '正在连接飞书并检查字段，请稍候…';
  try {
    const settings = await api('/api/case-manager/prepaid-expenses/feishu-settings', {
      method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify({
        app_id: $('prepaidFeishuAppId')?.value || '',
        app_secret: $('prepaidFeishuAppSecret')?.value || '',
        base_url: $('prepaidFeishuBaseUrl')?.value || '',
        form_url: $('prepaidFeishuFormUrl')?.value || '',
        verify: true,
      })
    });
    state.prepaidExpenses.settings = settings;
    if (resultHost) resultHost.textContent = settings.verification?.message || '连接验证通过';
    toast('飞书同步设置已保存');
    if (button) { button.disabled = false; button.textContent = '验证通过'; }
    await loadPrepaidExpenses();
  } catch (error) {
    if (resultHost) resultHost.textContent = error.message || '验证失败';
    if (button) { button.disabled = false; button.textContent = '保存并验证'; }
  }
}
