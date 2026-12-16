
/* ─────────────────────────────────────────────
   主题切换
───────────────────────────────────────────── */
function showToast(message, type = 'success') {
  // 创建或获取toast容器
  let toastContainer = document.getElementById('toast-container');
  if (!toastContainer) {
    toastContainer = document.createElement('div');
    toastContainer.id = 'toast-container';
    toastContainer.style.cssText = 'position:fixed;top:20px;right:20px;z-index:10000;display:flex;flex-direction:column;gap:10px';
    document.body.appendChild(toastContainer);
  }

  // 创建toast元素
  const toast = document.createElement('div');
  const bgColor = type === 'error' ? '#dc2626' : type === 'warning' ? '#d97706' : '#16a34a';
  toast.style.cssText = `
    background:${bgColor};
    color:white;
    padding:12px 20px;
    border-radius:8px;
    box-shadow:0 4px 12px rgba(0,0,0,0.15);
    font-size:14px;
    animation:slideIn 0.3s ease-out;
    max-width:300px
  `;
  toast.textContent = message;

  // 添加动画样式
  if (!document.getElementById('toast-style')) {
    const style = document.createElement('style');
    style.id = 'toast-style';
    style.textContent = `
      @keyframes slideIn {
        from {
          transform:translateX(100%);
          opacity:0;
        }
        to {
          transform:translateX(0);
          opacity:1;
        }
      }
      @keyframes fadeOut {
        from {
          opacity:1;
        }
        to {
          opacity:0;
        }
      }
    `;
    document.head.appendChild(style);
  }

  toastContainer.appendChild(toast);

  // 3秒后移除
  setTimeout(() => {
    toast.style.animation = 'fadeOut 0.3s ease-out forwards';
    setTimeout(() => {
      toast.remove();
    }, 300);
  }, 3000);
}
const APEX_SYSTEM_THEME_QUERY = '(prefers-color-scheme: dark)';

function getSystemDarkMode() {
  try {
    return !!(window.matchMedia && window.matchMedia(APEX_SYSTEM_THEME_QUERY).matches);
  } catch (e) {
    return false;
  }
}

function getPreferredDarkMode() {
  try {
    const saved = localStorage.getItem('theme');
    if (saved === 'dark' || saved === 'light') return saved === 'dark';
  } catch (e) {}
  return getSystemDarkMode();
}

function getThemeMode() {
  try {
    const mode = localStorage.getItem('theme');
    return mode === 'light' || mode === 'dark' ? mode : 'system';
  } catch (e) {
    return 'system';
  }
}

function renderThemeModeOptions() {
  const mode = getThemeMode();
  document.querySelectorAll('[data-theme-mode]').forEach(button => {
    const selected = button.dataset.themeMode === mode;
    button.classList.toggle('active', selected);
    button.setAttribute('aria-pressed', String(selected));
  });
}

function setThemeMode(mode) {
  if (!['system', 'light', 'dark'].includes(mode)) return;
  localStorage.setItem('theme', mode);
  state.darkMode = mode === 'system' ? getSystemDarkMode() : mode === 'dark';
  applyTheme();
  saveTheme(false);
}

function toggleTheme() {
  state.darkMode = !state.darkMode;
  applyTheme();
  saveTheme();
}

const KNOWLEDGE_COLOR_THEME_KEY = 'legal_kb_color_theme';
const KNOWLEDGE_COLOR_THEMES = new Set(window.apexColorThemes);
const KNOWLEDGE_BRAND_LOGO_KEY_PREFIX = 'legal_kb_brand_logo_';
const KNOWLEDGE_BRAND_LOGO_KEY = 'legal_kb_brand_logo';
const KNOWLEDGE_BRAND_HISTORY_MIGRATED_KEY = 'legal_kb_brand_history_migrated';
const KNOWLEDGE_BRAND_LOGO_DEFAULT = '/static/stella-brand.png?v=2026100701';
const KNOWLEDGE_LAUNCH_LOGO_DEFAULT = '/static/stella-brand.png?v=2026100701';
const SIDEBAR_GREETING_VISIBLE_KEY = 'legal_kb_sidebar_greeting_visible';

function isSidebarGreetingVisible() {
  try {
    return localStorage.getItem(SIDEBAR_GREETING_VISIBLE_KEY) === 'true';
  } catch (e) {
    return false;
  }
}

function applySidebarGreetingVisibility(visible = isSidebarGreetingVisible()) {
  document.documentElement.classList.toggle('hide-sidebar-greeting', !visible);
  const control = document.getElementById('sidebar-greeting-switch');
  if (control) {
    control.setAttribute('aria-checked', String(visible));
    control.setAttribute('aria-label', visible ? '隐藏首页侧边栏问候语' : '显示首页侧边栏问候语');
  }
}

function toggleSidebarGreetingVisibility() {
  const visible = !isSidebarGreetingVisible();
  try {
    localStorage.setItem(SIDEBAR_GREETING_VISIBLE_KEY, String(visible));
  } catch (e) { /* ignore */ }
  applySidebarGreetingVisibility(visible);
  showToast(visible ? '首页侧边栏问候语已显示' : '首页侧边栏问候语已隐藏');
}
const KNOWLEDGE_BRAND_LOGO_MAX_BYTES = Math.floor(1.5 * 1024 * 1024);
const LAUNCH_DURATION_KEY = 'legal_kb_launch_duration_ms';
const LAUNCH_WORKSPACE_KEY = 'legal_kb_launch_workspace';
const LAUNCH_WHEN_READY_KEY = 'legal_kb_launch_when_ready';
const DEFAULT_LAUNCH_DURATION_MS = 1500;
const TOOLS_MENU_OPEN_DURATION_KEY = 'legal_kb_tools_menu_open_duration_ms';
const TOOLS_MENU_CLOSE_DURATION_KEY = 'legal_kb_tools_menu_close_duration_ms';
const DEFAULT_TOOLS_MENU_DURATION_MS = 580;
const OPEN_PAGES_HOLD_DURATION_KEY = 'legal_kb_open_pages_hold_duration_ms';
const DEFAULT_OPEN_PAGES_HOLD_DURATION_MS = 800;
const OPEN_PAGES_COMMAND_SIDE_KEY = 'legal_kb_open_pages_command_side';
const DEFAULT_OPEN_PAGES_COMMAND_SIDE = 'left';

// 启动偏好和标签共用同一台设备的存储。某个键写满后一直使用独立的
// IndexedDB 记录，避免空间恢复时旧 localStorage 值再次覆盖新选择。
const workspaceFallback = new Map();
const workspacePending = new Map();
let workspaceDB = null;
function loadWorkspaceFallback() {
  let timeout, expired = false;
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('stella-local-workspace', 1);
    timeout = setTimeout(() => reject(new Error('工作区设置读取超时')), 1500);
    request.onupgradeneeded = () => request.result.createObjectStore('workspace');
    request.onerror = () => reject(request.error);
    request.onblocked = () => reject(new Error('工作区设置暂不可用'));
    request.onsuccess = () => {
      const db = request.result;
      if (expired) return db.close();
      db.onversionchange = () => db.close();
      const tx = db.transaction('workspace');
      const values = new Map();
      for (const key of [LAUNCH_WORKSPACE_KEY, LAUNCH_WHEN_READY_KEY, LAUNCH_DURATION_KEY, WORKSPACE_RELOAD_KEY]) {
        const read = tx.objectStore('workspace').get(key);
        read.onsuccess = () => { if (typeof read.result === 'string') values.set(key, read.result); };
      }
      tx.onabort = () => { db.close(); reject(tx.error); };
      tx.oncomplete = () => {
        if (expired) return db.close();
        resolve({db, values});
      };
    };
  }).then(({db, values}) => {
    workspaceDB = db;
    values.forEach((value, key) => workspaceFallback.set(key, value));
  }, error => {
    expired = true;
    console.warn('工作区备用存储不可用，继续使用本机设置', error?.name);
  }).finally(() => clearTimeout(timeout));
}

function readWorkspaceValue(key) {
  if (workspacePending.has(key)) return workspacePending.get(key).value;
  if (workspaceFallback.has(key)) return workspaceFallback.get(key);
  try { return localStorage.getItem(key); } catch (_) { return null; }
}

async function writeWorkspaceValue(key, value) {
  if (readWorkspaceValue(key) === value) return;
  if (!workspaceFallback.has(key) && !workspacePending.has(key)) {
    try {
      localStorage.setItem(key, value);
      if (localStorage.getItem(key) === value) return;
    } catch (error) {
      if (!workspaceDB) throw error;
    }
  }
  // 同一个对象仓库的读写事务按创建顺序提交。界面只反映最后一次点击。
  const pending = { value };
  workspacePending.set(key, pending);
  try {
    await new Promise((resolve, reject) => {
      const tx = workspaceDB.transaction('workspace', 'readwrite');
      tx.objectStore('workspace').put(value, key);
      tx.oncomplete = resolve;
      tx.onabort = () => reject(tx.error);
    });
    workspaceFallback.set(key, value);
  } catch (error) {
    if (workspacePending.get(key) === pending) throw error;
  } finally {
    if (workspacePending.get(key) === pending) workspacePending.delete(key);
  }
}

async function saveLaunchSetting(key, value) {
  const write = writeWorkspaceValue(key, String(value));
  const refresh = () => {
    renderLaunchDurationSetting();
    if (key === LAUNCH_WORKSPACE_KEY) renderShortcutKeyboard();
  };
  refresh();
  try {
    await write;
  } catch (error) {
    refresh();
    showToast(error?.name === 'QuotaExceededError' ? '本机存储空间不足，启动设置未保存' : '无法保存启动设置，请检查本机存储权限', 'warning');
  }
}

function getLaunchWorkspace() {
  return readWorkspaceValue(LAUNCH_WORKSPACE_KEY) === 'case' ? 'case' : 'knowledge';
}

function setLaunchWorkspace(workspace) {
  if (!['knowledge', 'case'].includes(workspace)) return;
  return saveLaunchSetting(LAUNCH_WORKSPACE_KEY, workspace);
}

function launchWhenReadyEnabled() {
  const value = readWorkspaceValue(LAUNCH_WHEN_READY_KEY);
  return value === 'true' || (value === null && readWorkspaceValue(LAUNCH_DURATION_KEY) === null);
}
function toggleLaunchWhenReady() {
  return saveLaunchSetting(LAUNCH_WHEN_READY_KEY, !launchWhenReadyEnabled());
}

function getLaunchDurationMs() {
  const raw = readWorkspaceValue(LAUNCH_DURATION_KEY);
  const saved = raw === null ? NaN : Number(raw);
  if (Number.isFinite(saved)) return Math.min(5000, Math.max(500, saved));
  return DEFAULT_LAUNCH_DURATION_MS;
}

function renderLaunchDurationSetting() {
  const workspace = getLaunchWorkspace();
  document.querySelectorAll('[data-launch-workspace]').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.launchWorkspace === workspace));
  });
  document.getElementById('launch-ready-switch')?.setAttribute('aria-checked', String(launchWhenReadyEnabled()));
  const durationMs = getLaunchDurationMs();
  const range = document.getElementById('launch-duration-range');
  const output = document.getElementById('launch-duration-value');
  if (range) range.value = String(durationMs / 1000);
  if (output) output.textContent = `${(durationMs / 1000).toFixed(1)} 秒`;
}

function setLaunchDuration(seconds) {
  const value = Math.min(5, Math.max(.5, Number(seconds) || 1.5));
  return saveLaunchSetting(LAUNCH_DURATION_KEY, Math.round(value * 1000));
}

function getOpenPagesHoldDurationMs() {
  try {
    const raw = localStorage.getItem(OPEN_PAGES_HOLD_DURATION_KEY);
    const saved = raw === null ? NaN : Number(raw);
    if (Number.isFinite(saved)) return Math.min(2000, Math.max(300, saved));
  } catch (e) { /* ignore */ }
  return DEFAULT_OPEN_PAGES_HOLD_DURATION_MS;
}

function renderOpenPagesHoldDurationSetting() {
  const durationMs = getOpenPagesHoldDurationMs();
  const range = document.getElementById('open-pages-hold-duration-range');
  const output = document.getElementById('open-pages-hold-duration-value');
  if (range) range.value = String(durationMs / 1000);
  if (output) output.textContent = `${(durationMs / 1000).toFixed(1)} 秒`;
}

function setOpenPagesHoldDuration(seconds) {
  const value = Math.min(2, Math.max(.3, Number(seconds) || .8));
  try {
    localStorage.setItem(OPEN_PAGES_HOLD_DURATION_KEY, String(Math.round(value * 1000)));
  } catch (e) { /* ignore */ }
  renderOpenPagesHoldDurationSetting();
}

function getOpenPagesCommandSide() {
  try {
    const saved = localStorage.getItem(OPEN_PAGES_COMMAND_SIDE_KEY);
    if (saved === 'left' || saved === 'right') return saved;
  } catch (e) { /* ignore */ }
  return DEFAULT_OPEN_PAGES_COMMAND_SIDE;
}

function normalizeOpenPagesCommandCode(code, location = 0) {
  if (code === 'MetaRight') return 'MetaRight';
  if (code === 'MetaLeft') return 'MetaLeft';
  if (Number(location) === 2) return 'MetaRight';
  if (Number(location) === 1) return 'MetaLeft';
  return '';
}

function isConfiguredOpenPagesCommand(code, location = 0) {
  const normalized = normalizeOpenPagesCommandCode(code, location);
  if (!normalized) return getOpenPagesCommandSide() === 'left';
  return normalized === (getOpenPagesCommandSide() === 'right' ? 'MetaRight' : 'MetaLeft');
}

function renderOpenPagesCommandSideSetting() {
  if (SHORTCUT_WINDOWS) {
    const overview = Object.entries(loadShortcutBindings()).find(([, binding]) => binding.actionId === 'page_overview');
    const label = overview ? formatShortcut(overview[1], overview[0]) : '未绑定';
    const hint = document.querySelector('#open-pages-overview-open-key + span');
    if (hint) hint.textContent = '呼出';
    for (const id of ['open-pages-overview-open-key', 'open-pages-overview-close-key']) {
      const key = document.getElementById(id);
      if (key) key.textContent = label;
    }
    return;
  }
  const side = getOpenPagesCommandSide();
  document.querySelectorAll('[data-open-pages-command-side]').forEach(button => {
    const active = button.dataset.openPagesCommandSide === side;
    button.classList.toggle('active', active);
    button.setAttribute('aria-checked', String(active));
  });
  const note = document.getElementById('open-pages-command-side-note');
  const label = side === 'right' ? '右' : '左';
  if (note) note.textContent = `单独长按${label} Command 呼出，再次按下${label} Command 退出；与其他按键组合时不会误触。`;
  const keyLabel = `${label}⌘`;
  const openKey = document.getElementById('open-pages-overview-open-key');
  const closeKey = document.getElementById('open-pages-overview-close-key');
  if (openKey) openKey.textContent = keyLabel;
  if (closeKey) closeKey.textContent = keyLabel;
}

function setOpenPagesCommandSide(side) {
  if (side !== 'left' && side !== 'right') return;
  try { localStorage.setItem(OPEN_PAGES_COMMAND_SIDE_KEY, side); } catch (e) { /* ignore */ }
  resetOpenPagesCommandState();
  renderOpenPagesCommandSideSetting();
}

function loadKnowledgeColorTheme() {
  renderKnowledgeThemeOptions();
  return getCurrentKnowledgeColorTheme();
}

function setKnowledgeColorTheme(theme) {
  if (!KNOWLEDGE_COLOR_THEMES.has(theme)) return;
  window.applyKnowledgeColorTheme(theme);
  try {
    localStorage.setItem(KNOWLEDGE_COLOR_THEME_KEY, theme);
  } catch (e) { /* ignore */ }
  renderBrandLogo();
  broadcastKnowledgeColorTheme(theme);
  showToast('主题色已更新');
}

// Only application pages listen for appearance changes. Document previews
// may have an opaque origin and must keep their own formatting.
function postWorkspaceAppearance(message) {
  for (const frame of document.querySelectorAll('iframe[src]')) {
    if (!frame.src.startsWith(location.origin + '/')) continue;
    if (frame.hasAttribute('sandbox') && !frame.sandbox.contains('allow-same-origin')) continue;
    frame.contentWindow?.postMessage(message, location.origin);
  }
}

function broadcastKnowledgeColorTheme(theme) {
  postWorkspaceAppearance({ type: 'colorTheme', theme });
  try {
    const channel = new BroadcastChannel('legal-kb-color-theme');
    channel.postMessage(theme);
    channel.close();
  } catch (e) { /* ignore */ }
}

function renderKnowledgeThemeOptions() {
  const current = document.documentElement.dataset.colorTheme || 'red';
  document.querySelectorAll('.theme-option[data-color-theme]').forEach(button => {
    const active = button.dataset.colorTheme === current;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', active ? 'true' : 'false');
  });
}

function getCurrentKnowledgeColorTheme() {
  const theme = document.documentElement.dataset.colorTheme || 'red';
  return KNOWLEDGE_COLOR_THEMES.has(theme) ? theme : 'red';
}

function isSupportedBrandLogo(logo) {
  return /^data:image\/(png|jpeg|webp|gif);base64,/i.test(logo || '');
}

let brandIconSyncVersion = 0;
function syncNativeBrandIcon(logo) {
  const handler = window.webkit?.messageHandlers?.brandIcon;
  if (!handler) return;
  const version = ++brandIconSyncVersion;
  if (!logo || logo.startsWith('data:image/png;')) {
    handler.postMessage({ logo });
    return;
  }
  const image = new Image();
  image.onload = () => {
    if (version !== brandIconSyncVersion) return;
    const scale = Math.min(1, 512 / Math.max(image.naturalWidth, image.naturalHeight));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
    canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
    handler.postMessage({ logo: canvas.toDataURL('image/png') });
  };
  image.src = logo;
}

function getSavedBrandLogo() {
  try {
    const logo = localStorage.getItem(KNOWLEDGE_BRAND_LOGO_KEY) || '';
    if (isSupportedBrandLogo(logo)) return logo;
    // 旧版按配色主题保存；保留当前配色下的标识，统一为全局标识。
    const oldLogo = localStorage.getItem(`${KNOWLEDGE_BRAND_LOGO_KEY_PREFIX}${getCurrentKnowledgeColorTheme()}`) || '';
    if (isSupportedBrandLogo(oldLogo)) {
      localStorage.setItem(KNOWLEDGE_BRAND_LOGO_KEY, oldLogo);
      return oldLogo;
    }
    return '';
  } catch (e) {
    return '';
  }
}

let brandLogoInitialized = false;
let brandLogoDisplayVersion = 0;
const brandHistoryLogoSources = new WeakMap();

function renderHistoryBrandLogo(image, source) {
  brandHistoryLogoSources.set(image, source);
  if (!state.darkMode) {
    image.src = source;
    return;
  }
  window.StellaBrandLogo.forDark(source, { glow: true }).then(rendered => {
    if (state.darkMode && brandHistoryLogoSources.get(image) === source && image.isConnected) {
      image.src = rendered;
    }
  });
}

function syncBrandLogoAppearance(logo = getSavedBrandLogo()) {
  const version = ++brandLogoDisplayVersion;
  const custom = Boolean(logo);
  const darkCustom = custom && state.darkMode;
  const targets = [
    'custom-brand-logo', 'ask-welcome-brand-logo', 'tab-bar-brand-logo',
    'kb-launch-brand-logo', 'settings-brand-logo-preview'
  ].map(id => document.getElementById(id)).filter(Boolean);

  if (!custom) {
    document.getElementById('custom-brand-logo')?.removeAttribute('src');
    document.getElementById('ask-welcome-brand-logo')?.removeAttribute('src');
    for (const image of targets) {
      if (image.id === 'tab-bar-brand-logo' || image.id === 'settings-brand-logo-preview') {
        image.src = KNOWLEDGE_BRAND_LOGO_DEFAULT;
      } else if (image.id === 'kb-launch-brand-logo') {
        image.src = KNOWLEDGE_LAUNCH_LOGO_DEFAULT;
      }
    }
  } else if (darkCustom) {
    window.StellaBrandLogo.forDark(logo, { glow: true }).then(rendered => {
      if (version !== brandLogoDisplayVersion || !state.darkMode) return;
      for (const image of targets) image.src = rendered;
    });
  } else {
    for (const image of targets) image.src = logo;
  }

  const overview = document.getElementById('open-pages-overview-brand-logo');
  if (overview) {
    if (!custom) overview.src = KNOWLEDGE_BRAND_LOGO_DEFAULT;
    else window.StellaBrandLogo.forDark(logo, { crop: true }).then(rendered => {
      if (version === brandLogoDisplayVersion) overview.src = rendered;
    });
  }
  document.querySelectorAll('.brand-history-preview img').forEach(image => {
    const source = brandHistoryLogoSources.get(image);
    if (source) renderHistoryBrandLogo(image, source);
  });
}

function renderBrandLogo(logo = getSavedBrandLogo()) {
  const hasCustomLogo = Boolean(logo);
  document.documentElement.classList.toggle('has-custom-brand-logo', hasCustomLogo);
  brandLogoInitialized = true;
  syncBrandLogoAppearance(logo);
  const browserIcon = document.querySelector('link[rel="icon"]');
  if (browserIcon) {
    browserIcon.href = hasCustomLogo ? logo : '/app-icon-192.png?v=stella-20261007';
    browserIcon.type = hasCustomLogo && logo.startsWith('data:image/webp') ? 'image/webp' : 'image/png';
  }
  try { syncNativeBrandIcon(hasCustomLogo ? logo : ''); } catch (e) { /* 浏览器环境无需同步 Dock 图标 */ }

  const resetButton = document.getElementById('brand-logo-reset');
  if (resetButton) resetButton.disabled = !hasCustomLogo;
}

function loadBrandLogo() {
  renderBrandLogo();
  window.StellaMobileBrand?.bootstrap(getSavedBrandLogo());
  migrateBrandLogoHistory().catch(() => {});
}

function openBrandLogoHistoryDatabase() {
  return new Promise((resolve, reject) => {
    if (!window.indexedDB) return reject(new Error('IndexedDB unavailable'));
    const request = indexedDB.open('legal-kb-brand-history', 2);
    request.onupgradeneeded = () => {
      const database = request.result;
      const store = database.objectStoreNames.contains('logos')
        ? request.transaction.objectStore('logos')
        : database.createObjectStore('logos', { keyPath: 'id' });
      if (!store.indexNames.contains('order')) store.createIndex('order', ['createdAt', 'id']);
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function brandLogoHistoryOperation(mode, action) {
  const database = await openBrandLogoHistoryDatabase();
  return new Promise((resolve, reject) => {
    const transaction = database.transaction('logos', mode);
    const store = transaction.objectStore('logos');
    let result;
    const request = action(store);
    if (request) {
      request.onsuccess = () => { result = request.result; };
      request.onerror = () => reject(request.error);
    }
    transaction.oncomplete = () => { database.close(); resolve(result); };
    transaction.onerror = () => { database.close(); reject(transaction.error); };
    transaction.onabort = () => { database.close(); reject(transaction.error); };
  });
}

async function listBrandLogoHistory() {
  const items = await brandLogoHistoryOperation('readonly', store => store.getAll());
  return items.sort((a, b) => b.createdAt - a.createdAt);
}

async function listBrandLogoHistoryPage(afterKey = null, limit = 24) {
  const database = await openBrandLogoHistoryDatabase();
  return new Promise((resolve, reject) => {
    const transaction = database.transaction('logos', 'readonly');
    const range = afterKey ? IDBKeyRange.upperBound(afterKey, true) : null;
    const request = transaction.objectStore('logos').index('order').openCursor(range, 'prev');
    const items = [];
    let nextKey = null;
    let hasMore = false;
    request.onsuccess = () => {
      const cursor = request.result;
      if (!cursor) return;
      if (items.length === limit) { hasMore = true; return; }
      items.push(cursor.value);
      nextKey = cursor.key;
      cursor.continue();
    };
    transaction.oncomplete = () => { database.close(); resolve({ items, nextKey, hasMore }); };
    transaction.onerror = () => { database.close(); reject(transaction.error); };
    transaction.onabort = () => { database.close(); reject(transaction.error); };
  });
}

let brandLogoMigrationPromise = null;
function migrateBrandLogoHistory() {
  if (!brandLogoMigrationPromise) {
    brandLogoMigrationPromise = performBrandLogoHistoryMigration().catch(error => {
      brandLogoMigrationPromise = null;
      throw error;
    });
  }
  return brandLogoMigrationPromise;
}

async function performBrandLogoHistoryMigration() {
  try {
    if (localStorage.getItem(KNOWLEDGE_BRAND_HISTORY_MIGRATED_KEY) === '1') return;
  } catch (e) { return; }
  const previous = await listBrandLogoHistory();
  const known = new Set(previous.map(item => item.logo));
  const candidates = [];
  try {
    for (const theme of KNOWLEDGE_COLOR_THEMES) {
      const logo = localStorage.getItem(`${KNOWLEDGE_BRAND_LOGO_KEY_PREFIX}${theme}`);
      if (isSupportedBrandLogo(logo) && !known.has(logo)) {
        candidates.push(logo);
        known.add(logo);
      }
    }
    const active = getSavedBrandLogo();
    if (active && !known.has(active)) candidates.push(active);
  } catch (e) { return; }
  for (const logo of candidates) {
    await brandLogoHistoryOperation('readwrite', store => store.put({
      id: `${Date.now()}-${Math.random().toString(36).slice(2)}`,
      createdAt: Date.now(), logo
    }));
  }
  try {
    localStorage.setItem(KNOWLEDGE_BRAND_HISTORY_MIGRATED_KEY, '1');
    for (const theme of KNOWLEDGE_COLOR_THEMES) {
      localStorage.removeItem(`${KNOWLEDGE_BRAND_LOGO_KEY_PREFIX}${theme}`);
    }
  } catch (e) { /* 历史记录已保存；下次可重试清理旧键 */ }
}

function validateTransparentBrandLogo(logo) {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onerror = () => reject(new Error('图片无法打开'));
    image.onload = () => {
      try {
        const canvas = document.createElement('canvas');
        canvas.width = image.naturalWidth;
        canvas.height = image.naturalHeight;
        const context = canvas.getContext('2d');
        context.drawImage(image, 0, 0);
        const points = [[0, 0], [canvas.width - 1, 0], [0, canvas.height - 1], [canvas.width - 1, canvas.height - 1],
          [Math.floor(canvas.width / 2), 0], [Math.floor(canvas.width / 2), canvas.height - 1],
          [0, Math.floor(canvas.height / 2)], [canvas.width - 1, Math.floor(canvas.height / 2)]];
        resolve(points.filter(([x, y]) => context.getImageData(x, y, 1, 1).data[3] <= 16).length >= 4);
      } catch (e) { reject(e); }
    };
    image.src = logo;
  });
}

async function handleBrandLogoUpload(input) {
  const file = input?.files?.[0];
  if (input) input.value = '';
  if (!file) return;

  const allowedTypes = new Set(['image/png', 'image/webp']);
  if (!allowedTypes.has(file.type)) {
    showToast('请选择透明背景的 PNG 或 WebP 图片');
    return;
  }
  if (file.size > KNOWLEDGE_BRAND_LOGO_MAX_BYTES) {
    showToast('图片请控制在 1.5 MB 以内');
    return;
  }

  try {
    const logo = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(reader.error);
      reader.onload = () => resolve(reader.result);
      reader.readAsDataURL(file);
    });
    if (!isSupportedBrandLogo(logo) || !(await validateTransparentBrandLogo(logo))) {
      showToast('请上传透明背景的 Logo 图片');
      return;
    }
    await brandLogoHistoryOperation('readwrite', store => store.put({
      id: `${Date.now()}-${Math.random().toString(36).slice(2)}`,
      createdAt: Date.now(), logo
    }));
    localStorage.setItem(KNOWLEDGE_BRAND_LOGO_KEY, logo);
    renderBrandLogo(logo);
    window.StellaMobileBrand?.publish(logo).catch(() => showToast('本机品牌已更新，手机同步失败，请联网后重试'));
    showToast('品牌标识已在各页面更新');
  } catch (e) {
    showToast('品牌标识保存失败，请检查设备存储空间后重试');
  }
}

function resetBrandLogo() {
  try {
    localStorage.removeItem(KNOWLEDGE_BRAND_LOGO_KEY);
    for (const theme of KNOWLEDGE_COLOR_THEMES) {
      localStorage.removeItem(`${KNOWLEDGE_BRAND_LOGO_KEY_PREFIX}${theme}`);
    }
  } catch (e) { /* ignore */ }
  renderBrandLogo('');
  window.StellaMobileBrand?.publish('').catch(() => showToast('本机品牌已更新，手机同步失败，请联网后重试'));
  showToast('已恢复默认品牌标识');
}

async function openBrandLogoHistory() {
  document.getElementById('settings-brand-main').hidden = true;
  document.getElementById('brand-logo-history-page').hidden = false;
  const list = document.getElementById('brand-logo-history-list');
  list.textContent = '正在加载…';
  try {
    await migrateBrandLogoHistory();
    list.replaceChildren();
    await appendBrandLogoHistoryPage();
  } catch (e) { list.textContent = '历史记录读取失败，请重试'; }
}

async function appendBrandLogoHistoryPage(afterKey = null) {
  const list = document.getElementById('brand-logo-history-list');
  const { items, nextKey, hasMore } = await listBrandLogoHistoryPage(afterKey);
  if (!items.length && !list.querySelector('.brand-history-item')) {
    list.textContent = '暂无历史品牌标识';
    return;
  }
    for (const item of items) {
      const row = document.createElement('div');
      row.className = 'brand-history-item';
      const preview = document.createElement('div');
      preview.className = 'brand-history-preview';
      const image = document.createElement('img');
      image.alt = '历史品牌标识预览';
      preview.appendChild(image);
      const details = document.createElement('div');
      details.className = 'brand-history-details';
      const label = document.createElement('strong');
      label.textContent = new Date(item.createdAt).toLocaleString('zh-CN');
      details.appendChild(label);
      const actions = document.createElement('div');
      actions.className = 'brand-history-actions';
      const apply = document.createElement('button');
      apply.type = 'button';
      apply.textContent = '应用';
      apply.onclick = () => {
        try {
          localStorage.setItem(KNOWLEDGE_BRAND_LOGO_KEY, item.logo);
          renderBrandLogo(item.logo);
          window.StellaMobileBrand?.publish(item.logo).catch(() => showToast('本机品牌已更新，手机同步失败，请联网后重试'));
          showToast('品牌标识已在各页面更新');
        } catch (e) { showToast('无法应用，设备存储空间不足'); }
      };
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.textContent = '删除';
      remove.className = 'brand-history-delete';
      remove.onclick = async () => {
        if (remove.dataset.confirm !== 'true') {
          remove.dataset.confirm = 'true';
          remove.textContent = '确认删除';
          window.setTimeout(() => {
            if (remove.isConnected) {
              remove.dataset.confirm = 'false';
              remove.textContent = '删除';
            }
          }, 5000);
          return;
        }
        try {
          await brandLogoHistoryOperation('readwrite', store => store.delete(item.id));
          row.remove();
          if (!list.querySelector('.brand-history-item') && !list.querySelector('.brand-history-more')) list.textContent = '暂无历史品牌标识';
          showToast('历史品牌标识已删除');
        } catch (e) { showToast('删除失败，请重试'); }
      };
      actions.append(apply, remove);
      row.append(preview, details, actions);
      list.appendChild(row);
      renderHistoryBrandLogo(image, item.logo);
    }
  if (hasMore) {
    const more = document.createElement('button');
    more.type = 'button';
    more.className = 'settings-logo-reset-button brand-history-more';
    more.textContent = '加载更多';
    more.onclick = async () => {
      more.disabled = true;
      try {
        await appendBrandLogoHistoryPage(nextKey);
        more.remove();
      } catch (e) {
        more.disabled = false;
        showToast('加载失败，请重试');
      }
    };
    list.appendChild(more);
  }
}

function closeBrandLogoHistory() {
  document.getElementById('brand-logo-history-page').hidden = true;
  document.getElementById('settings-brand-main').hidden = false;
}
