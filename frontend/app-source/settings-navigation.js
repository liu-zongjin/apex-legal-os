
function searchSettings(value) {
  const results = document.getElementById('settings-search-results');
  if (!results) return;
  const query = value.trim().toLowerCase().replace(/\s+/g, '');
  const wasHidden = results.hidden;
  results.replaceChildren();
  results.hidden = !query;
  document.querySelector('.settings-modal-body')?.classList.toggle('is-searching', !!query);
  if (query && wasHidden) document.querySelector('.settings-modal-body')?.scrollTo({ top: 0, behavior: 'auto' });
  if (!query) return;
  const fuzzy = (text) => {
    text = text.toLowerCase().replace(/\s+/g, '');
    if (text.includes(query)) return true;
    let i = 0;
    for (const char of text) if (char === query[i]) i++;
    return i === query.length;
  };
  const heading = document.createElement('strong');
  heading.textContent = '搜索结果';
  results.appendChild(heading);
  const matches = [];
  document.querySelectorAll('.settings-section[data-settings-group]').forEach(section => {
    const group = section.dataset.settingsGroup;
    const category = document.querySelector(`.settings-nav-item[data-settings-section="${group}"] strong`)?.textContent || '';
    const candidates = section.querySelectorAll('.settings-section-head, .settings-list-item, .settings-brand-about, .pc-security-row, .settings-launch-row, .settings-command-side-row, .backup-field, label, [data-settings-search]');
    candidates.forEach(item => {
      const title = (item.dataset.settingsSearch || item.querySelector('h3, h4, strong')?.textContent || item.textContent || '').trim().replace(/\s+/g, ' ');
      const description = (item.textContent || '').trim().replace(/\s+/g, ' ');
      if (title && fuzzy(`${category} ${item.dataset.settingsSearch || ''} ${description}`) && !matches.some(m => m.item === item)) matches.push({item, section, group, title, category});
    });
  });
  if (!matches.length) { results.textContent = '没有找到相关设置，试试其他关键词。'; return; }
  matches.slice(0, 40).forEach(({item, section, group, title, category}) => {
    const button = document.createElement('button');
    button.type = 'button';
    const name = document.createElement('span'); name.textContent = title.slice(0, 100);
    const context = document.createElement('small'); context.textContent = category + '  ›';
    button.append(name, context);
    button.addEventListener('click', () => {
      document.getElementById('settings-search').value = '';
      searchSettings('');
      selectSettingsSection(group, false);
      if (item.dataset.taskSection) return window.StellaTaskSettings.open(item.dataset.taskSection);
      if (item.id === 'workbuddy-card') return item.click();
      window.SettingsAccordion?.open(section);
      requestAnimationFrame(() => { const target = item.isConnected ? item : section; target.scrollIntoView({block: 'center', behavior: 'auto'}); if (target.matches('button, input, select, textarea, [tabindex]')) target.focus({preventScroll: true}); });
    });
    results.appendChild(button);
  });
}

function openSettingsModal(sectionId = '') {
  const overlay = document.getElementById('settings-modal-overlay');
  if (!overlay) return;
  const search = document.getElementById('settings-search');
  if (search) { search.value = ''; searchSettings(''); }
  closeBrandLogoHistory();
  renderKnowledgeThemeOptions();
  renderBrandLogo();
  applySidebarGreetingVisibility();
  renderLaunchDurationSetting();
  renderToolsHoverDelaySetting();
  renderToolsMenuMotionSettings();
  renderOpenPagesHoldDurationSetting();
  renderOpenPagesCommandSideSetting();
  renderSearchScopeSetting();
  syncSmartHibernationSetting();
  renderShortcutKeyboard();
  // 常规打开设置从首个分类开始；直达入口保留其目标页。
  const currentSection = sectionId || 'ai-extensions';
  selectSettingsSection(currentSection, false);
  overlay.classList.add('open');
  if (!window.SettingsAccordion && sectionId === 'storage') openStorageModal(true);
  if (!window.SettingsAccordion && sectionId === 'offline-cache') openOfflineCacheManager(true);
  saveSettingsReloadState();
}

// WKWebView can navigate without delivering beforeunload. Save as the user
// works; the native fallback survives a fresh document in the same app window.
const SETTINGS_RELOAD_STATE_KEY = 'stella.settings.reload.v1';
function settingsReloadStores() {
  const stores = [sessionStorage];
  if (new URL(location.href).searchParams.get('native-shell') === '1') stores.push(localStorage);
  return stores;
}
function saveSettingsReloadState() {
  try {
    const overlay = document.getElementById('settings-modal-overlay');
    if (!overlay?.classList.contains('open')) { settingsReloadStores().forEach(store => store.removeItem(SETTINGS_RELOAD_STATE_KEY)); return; }
    const group = overlay.querySelector('.settings-nav-item.active')?.dataset.settingsSection;
    const expanded = overlay.querySelector('.settings-section.active.settings-accordion-open')?.id || '';
    const body = overlay.querySelector('.settings-modal-body');
    const snapshot = JSON.stringify({
      group, expanded, scrollTop: body?.scrollTop || 0,
      search: document.getElementById('settings-search')?.value || '',
      reload: new URL(location.href).searchParams.get('reload'), savedAt: Date.now()
    });
    settingsReloadStores().forEach(store => store.setItem(SETTINGS_RELOAD_STATE_KEY, snapshot));
  } catch (_) { /* Unavailable session storage must not block navigation. */ }
}

function restoreSettingsReloadState(forceReset = false) {
  let saved;
  try {
    const stores = settingsReloadStores();
    saved = JSON.parse(stores.map(store => store.getItem(SETTINGS_RELOAD_STATE_KEY)).find(Boolean) || 'null');
    stores.forEach(store => store.removeItem(SETTINGS_RELOAD_STATE_KEY));
  } catch (_) { return; }
  if (forceReset || !saved) return;
  const navigation = performance.getEntriesByType?.('navigation')?.[0];
  const nativeReload = new URL(location.href).searchParams.get('reload');
  if (navigation?.type !== 'reload' && (!nativeReload || nativeReload === saved.reload)) return;
  const overlay = document.getElementById('settings-modal-overlay');
  const validGroup = Array.from(overlay?.querySelectorAll('.settings-nav-item[data-settings-section]') || [])
    .some(button => button.dataset.settingsSection === saved.group);
  if (!validGroup) return;
  openSettingsModal(saved.group);
  const section = document.getElementById(saved.expanded);
  if (section?.dataset.settingsGroup === saved.group) window.SettingsAccordion?.open(section);
  const search = document.getElementById('settings-search');
  if (search && typeof saved.search === 'string' && saved.search) { search.value = saved.search; searchSettings(saved.search); }
  const body = overlay.querySelector('.settings-modal-body');
  if (!body || !Number.isFinite(saved.scrollTop)) { saveSettingsReloadState(); return; }
  requestAnimationFrame(() => {
    body.scrollTop = Math.max(0, saved.scrollTop);
    const initial = body.scrollTop;
    saveSettingsReloadState();
    if (section?.id === 'settings-section-storage' && initial < saved.scrollTop) {
      settingsStorageLoad?.then(() => {
        if (body.scrollTop !== initial || !overlay.classList.contains('open')
            || !section.classList.contains('settings-accordion-open')) return;
        body.scrollTop = saved.scrollTop;
        saveSettingsReloadState();
      });
    }
  });
}

let settingsStorageLoad;
document.getElementById('settings-section-storage')?.addEventListener('settings:opened', () => {
  settingsStorageLoad = openStorageModal(true);
});
document.getElementById('settings-section-storage')?.addEventListener('settings:closed', () => { storageRequestGeneration += 1; });
document.getElementById('settings-section-offline-cache')?.addEventListener('settings:opened', () => openOfflineCacheManager(true));
document.getElementById('settings-section-performance')?.addEventListener('settings:opened', loadPerformanceDiagnostics);
document.getElementById('settings-section-automated-filing')?.addEventListener('settings:opened', renderCauseDictSettings);

async function loadPerformanceDiagnostics() {
  const status = document.getElementById('diag-status');
  if (status) status.textContent = '正在采集…';
  await window.ApexPerformance?.report();
  try {
    const response = await fetch('/api/diagnostics/performance', { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const report = await response.json();
    const local = window.ApexPerformance?.sample() || report.frontend || {};
    const set = (id, value) => { const node = document.getElementById(id); if (node) node.textContent = value; };
    set('diag-api-p95', `${Number(report.backend?.categories?.local?.p95Ms ?? report.backend?.p95Ms ?? 0).toFixed(0)} 毫秒`);
    const currentMemory = report.backend?.currentRssMb;
    const childMemory = Number(report.backend?.childRssMb || 0);
    const memoryLabel = currentMemory == null
      ? `${Number(report.backend?.rssMb || 0).toFixed(1)} MB 峰值`
      : `${Number(currentMemory).toFixed(1)} MB${childMemory > 0 ? ` + ${childMemory.toFixed(1)} MB 辅助` : ''}`;
    set('diag-backend-memory', memoryLabel);
    set('diag-pages', `${local.openTabs || 0} / ${local.mountedPages || 0}${local.hibernatedPages ? ` · 休眠 ${local.hibernatedPages}` : ''}`);
    set('diag-long-tasks', local.longTaskSupported === false ? '当前 WebKit 不支持统计' : `${local.longTasks || 0} 次`);
    set('diag-status', `事件循环 P95：${Number(report.backend?.eventLoopLagP95Ms || 0)} ms；内存为后端及其子进程`);
    const slow = document.getElementById('diag-slow-requests');
    const items = report.backend?.recentSlowRequests || [];
    if (slow) slow.innerHTML = items.length
      ? `<div class="apex-slow-requests-head"><div><h4>最近慢接口</h4><p>仅列出耗时超过 500 毫秒的本地请求。</p></div><span>${items.length} 条</span></div><div class="apex-slow-requests-list">${items.slice().reverse().map(item => `<div class="apex-slow-request-row"><code>${escapeHtmlSafe(item.method)} ${escapeHtmlSafe(item.path)}</code><span>${Number(item.durationMs).toFixed(0)} 毫秒</span></div>`).join('')}</div>`
      : '<div class="apex-slow-requests-empty">最近没有超过 500 毫秒的本地接口。</div>';
    if (status) status.textContent = `统计窗口：最近 ${report.backend?.sampleSize || 0} 次请求 · 本地轻接口 P95 · 内存仅统计后端及其子进程 · 事件循环 P95 ${report.backend?.eventLoopLagP95Ms || 0} ms`;
  } catch (error) {
    if (status) status.textContent = '暂时无法读取诊断数据';
  }
}

function renderToolsHoverDelaySetting() {
  const raw = localStorage.getItem('toolsHoverDelay');
  const saved = raw === null ? NaN : Number(raw);
  const milliseconds = Number.isFinite(saved) ? Math.max(0, Math.min(1200, saved)) : 300;
  const range = document.getElementById('tools-hover-delay-range');
  const output = document.getElementById('tools-hover-delay-value');
  if (range) range.value = String(milliseconds / 1000);
  if (output) output.textContent = milliseconds === 0 ? '立即' : `${(milliseconds / 1000).toFixed(1)} 秒`;
}

function setToolsHoverDelay(value) {
  const seconds = Math.max(0, Math.min(1.2, Number(value) || 0));
  localStorage.setItem('toolsHoverDelay', String(Math.round(seconds * 1000)));
  renderToolsHoverDelaySetting();
}

function getToolsMenuDurationMs(storageKey) {
  try {
    const saved = Number(localStorage.getItem(storageKey));
    if (Number.isFinite(saved)) return Math.max(200, Math.min(1200, saved));
  } catch (e) { /* ignore */ }
  return DEFAULT_TOOLS_MENU_DURATION_MS;
}

function getToolsMenuOpenDurationMs() {
  return getToolsMenuDurationMs(TOOLS_MENU_OPEN_DURATION_KEY);
}

function getToolsMenuCloseDurationMs() {
  return getToolsMenuDurationMs(TOOLS_MENU_CLOSE_DURATION_KEY);
}

function applyToolsMenuMotionSettings() {
  const root = document.documentElement;
  root.style.setProperty('--tools-menu-open-duration', `${getToolsMenuOpenDurationMs()}ms`);
  root.style.setProperty('--tools-menu-close-duration', `${getToolsMenuCloseDurationMs()}ms`);
}

function renderToolsMenuMotionSettings() {
  const openMs = getToolsMenuOpenDurationMs();
  const closeMs = getToolsMenuCloseDurationMs();
  const openRange = document.getElementById('tools-menu-open-duration-range');
  const closeRange = document.getElementById('tools-menu-close-duration-range');
  const openOutput = document.getElementById('tools-menu-open-duration-value');
  const closeOutput = document.getElementById('tools-menu-close-duration-value');
  if (openRange) openRange.value = String(openMs / 1000);
  if (closeRange) closeRange.value = String(closeMs / 1000);
  if (openOutput) openOutput.textContent = `${(openMs / 1000).toFixed(1)} 秒`;
  if (closeOutput) closeOutput.textContent = `${(closeMs / 1000).toFixed(1)} 秒`;
  applyToolsMenuMotionSettings();
}

function setToolsMenuOpenDuration(seconds) {
  const value = Math.max(.2, Math.min(1.2, Number(seconds) || .6));
  localStorage.setItem(TOOLS_MENU_OPEN_DURATION_KEY, String(Math.round(value * 1000)));
  renderToolsMenuMotionSettings();
}

function setToolsMenuCloseDuration(seconds) {
  const value = Math.max(.2, Math.min(1.2, Number(seconds) || .6));
  localStorage.setItem(TOOLS_MENU_CLOSE_DURATION_KEY, String(Math.round(value * 1000)));
  renderToolsMenuMotionSettings();
}

applyToolsMenuMotionSettings();

function selectSettingsSection(sectionId, focusPanel = true) {
  window.StellaTaskSettings?.close();
  const search = document.getElementById('settings-search');
  if (search?.value) { search.value = ''; searchSettings(''); }
  // 兼容既有直达入口：小项现在归入成熟设置页常见的一级分类中。
  const groupBySection = {
    appearance: 'appearance', color: 'appearance', brand: 'appearance', launch: 'appearance', search: 'productivity', directory: 'productivity',
    productivity: 'productivity', shortcuts: 'productivity', 'open-pages': 'productivity',
    workspace: 'workspace', 'work-sidebar': 'workspace', manage: 'ai-extensions', 'ai-extensions': 'ai-extensions', 'offline-cache': 'workspace', storage: 'workspace', 'automated-filing': 'workspace',
    security: 'security', 'personal-center': 'security', 'login-user': 'security',
    system: 'system', performance: 'system', backup: 'backup', 'backup-files': 'backup'
  };
  const groupId = groupBySection[sectionId] || sectionId;
  const intro = document.querySelector(`.settings-group-intro[data-settings-group-intro="${groupId}"]`);
  const sections = Array.from(document.querySelectorAll(`.settings-section[data-settings-group="${groupId}"]`));
  if (!intro || !sections.length) return;

  document.querySelectorAll('.settings-section').forEach(section => {
    const active = section.dataset.settingsGroup === groupId;
    section.classList.toggle('active', active);
    section.hidden = !active;
  });
  document.querySelectorAll('.settings-group-intro').forEach(item => {
    const active = item === intro;
    item.classList.toggle('active', active);
    item.hidden = !active;
  });
  document.querySelectorAll('.settings-nav-item[data-settings-section]').forEach(button => {
    const active = button.dataset.settingsSection === groupId;
    button.classList.toggle('active', active);
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  window.SettingsAccordion?.select(groupId, sectionId);
  document.querySelector('.settings-modal-body')?.scrollTo({ top: 0, behavior: 'instant' });
  // Direct links may select a category outside the phone's horizontal strip.
  // Wait until the dialog is displayed, and ignore callbacks for older selections.
  requestAnimationFrame(() => {
    const overlay = document.getElementById('settings-modal-overlay');
    const active = overlay?.querySelector('.settings-nav-item.active');
    const nav = active?.closest('.settings-sidebar');
    if (!overlay?.classList.contains('open') || active?.dataset.settingsSection !== groupId || !nav) return;
    const itemRect = active.getBoundingClientRect(), navRect = nav.getBoundingClientRect();
    // Modal entrance scales the painted rectangles, but scrollLeft uses layout pixels.
    const scale = navRect.width ? nav.offsetWidth / navRect.width : 1;
    if (itemRect.left < navRect.left) nav.scrollLeft += (itemRect.left - navRect.left) * scale;
    else if (itemRect.right > navRect.right) nav.scrollLeft += (itemRect.right - navRect.right) * scale;
  });
  if (groupId === 'productivity') renderShortcutKeyboard();
  if (groupId === 'backup') loadBackupManagement();
  if (groupId === 'security') { renderAccessUserSettings(); renderPersonalCenterSecurity(); }
  if (focusPanel) intro.querySelector('h2, h3')?.focus({ preventScroll: true });
  if (document.getElementById('settings-modal-overlay')?.classList.contains('open')) saveSettingsReloadState();
}

function toggleSettingsSection(sectionId) {
  selectSettingsSection(sectionId);
}
