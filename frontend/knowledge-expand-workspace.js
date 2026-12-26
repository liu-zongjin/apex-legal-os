let homeSummary = { latest_digest: null, recent_history: [] };
let homeHistoryItems = [];
let unreadRevision = 0;

function setExploreView(view) {
  if (view !== 'search') historyRequest += 1;
  document.body.dataset.exploreView = view;
  document.querySelectorAll('[data-workspace-view]').forEach(panel => {
    panel.hidden = panel.dataset.workspaceView !== view;
  });
  document.querySelectorAll('[data-explore-tab]').forEach(button => {
    if (button.dataset.exploreTab === view) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  updateBatchBar();
  window.scrollTo(0, 0);
}

function updateExploreUnread(count) {
  if (!Number.isFinite(Number(count)) || count == null) return;
  unreadRevision += 1;
  const unread = Number(count);
  const badge = document.getElementById('radarUnreadBadge');
  badge.hidden = unread === 0;
  badge.textContent = unread > 99 ? '99+' : String(unread);
  badge.setAttribute('aria-label', unread + ' 条未读');
  document.getElementById('homeUpdateMeta').textContent = unread ? unread + ' 条待查看' : '暂无未读动态';
}

async function loadHomeSummary() {
  const unreadAtStart = unreadRevision;
  try {
    const summary = await exploreRequest('/api/knowledge-expand/workspace');
    const recent = [...homeSummary.recent_history, ...(summary.recent_history || [])];
    homeSummary = { ...summary, recent_history: [...new Map(recent.map(item => [item.id, item])).values()] };
    if (unreadAtStart === unreadRevision) updateExploreUnread(homeSummary.unread);
    const latest = homeSummary.latest_digest;
    document.getElementById('homeDigestShortcutTitle').textContent = latest?.title || '每日简报';
    document.getElementById('homeDigestShortcutMeta').textContent = latest
      ? [formatHistoryDate(latest.created_at), Number(latest.result_count || 0) + ' 条动态'].filter(Boolean).join(' · ')
      : '暂无简报';
  } catch (error) {
    document.getElementById('homeDigestShortcutMeta').textContent = '打开简报查看';
  }
  renderHomeSummary();
}

function renderHomeSummary() {
  homeHistoryItems = mergeExploreHistory(homeSummary.recent_history).slice(0, 4);
  document.getElementById('homeRecentHistory').innerHTML = homeHistoryItems.length
    ? homeHistoryItems.map((item, index) => '<button type="button" class="explore-list-link" onclick="openHomeHistoryDetail(' + index + ')">'
      + '<span><strong>' + escHtml(historyTitle(item)) + '</strong><small>' + escHtml(formatHistoryDate(item.searched_at) + ' ' + formatHistoryTime(item.searched_at)) + '</small></span>'
      + '<span>' + Number(item.result_count || 0) + ' 条 <span aria-hidden="true">›</span></span></button>').join('')
    : '<p class="explore-muted">检索完成后，可在这里继续查看结果。</p>';
}

function openHomeHistoryDetail(index) {
  const item = homeHistoryItems[index];
  if (item) openHistoryDetail(item.id, Boolean(item.local_only));
}

async function exploreRequest(url, options) {
  const response = await fetch(url, options);
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    throw new Error(typeof data?.detail === 'string' ? data.detail : '请求未完成，请稍后重试');
  }
  return data;
}

// ── 工具函数 ───────────────────────────────────────
function escHtml(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

function escAttr(s) {
  return String(s).replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

let toastTimer;

function showToast(msg, type) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.className = 'toast ' + (type || '');
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 3000);
}

const exploreDialogFocus = new Map();
let exploreConfirmResolver = null;

function trapExploreFocus(event, dialog) {
  const nodes = [...dialog.querySelectorAll('button:not([disabled]),a[href],input:not([disabled]),summary')]
    .filter(el => el.tabIndex >= 0 && el.getClientRects().length && !el.closest('[inert]'));
  const first = nodes[0], last = nodes.at(-1);
  if (!first) return;
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
}

function syncExploreDialogs() {
  const active = [...exploreDialogFocus.keys()].at(-1);
  document.querySelector('.workspace-shell').inert = Boolean(active);
  for (const id of exploreDialogFocus.keys()) {
    const dialog = document.getElementById(id);
    dialog.inert = id !== active;
    dialog.setAttribute('aria-hidden', String(id !== active));
  }
}

function showExploreDialog(id) {
  const dialog = document.getElementById(id);
  if (exploreDialogFocus.has(id)) return null;
  const session = { focus: document.activeElement };
  exploreDialogFocus.set(id, session);
  dialog.classList.add('show');
  syncExploreDialogs();
  dialog.querySelector('.modal-close').focus();
  return session;
}

function closeExploreDialog(id, restoreFocus = true) {
  const dialog = document.getElementById(id);
  dialog.classList.remove('show');
  dialog.setAttribute('aria-hidden', 'true');
  dialog.inert = true;
  const session = exploreDialogFocus.get(id);
  exploreDialogFocus.delete(id);
  syncExploreDialogs();
  if (restoreFocus) session?.focus?.focus();
}

function confirmExploreAction(title, label) {
  if (exploreConfirmResolver) return Promise.resolve(false);
  document.getElementById('exploreConfirmTitle').textContent = title;
  document.getElementById('exploreConfirmAction').textContent = label;
  showExploreDialog('exploreConfirmModal');
  return new Promise(resolve => { exploreConfirmResolver = resolve; });
}

function finishExploreConfirm(confirmed) {
  closeExploreDialog('exploreConfirmModal');
  const resolve = exploreConfirmResolver;
  exploreConfirmResolver = null;
  resolve?.(confirmed);
}

document.addEventListener('keydown', event => {
  const dialog = [...exploreDialogFocus.keys()].at(-1);
  if (dialog) {
    if (event.key === 'Escape') {
      event.preventDefault();
      if (dialog === 'exploreConfirmModal') finishExploreConfirm(false);
      else if (dialog === 'historyModal') closeHistoryModal();
      else if (dialog === 'aiModal') closeAIKeywordsModal();
      else closeExploreDialog(dialog);
    } else if (event.key === 'Tab') trapExploreFocus(event, document.getElementById(dialog));
    return;
  }
  const preview = document.getElementById('previewDrawer');
  const filters = document.getElementById('filterDrawer');
  const openDrawer = preview.classList.contains('show') ? preview : filters.classList.contains('show') ? filters : null;
  if (event.key === 'Escape') {
    if (preview.classList.contains('show')) closeResultPreview();
    else if (filters.classList.contains('show')) closeFilterDrawer();
    else if (closeExploreResultMenus(true)) event.preventDefault();
    else if (document.getElementById('searchInsights').classList.contains('panel-open')) toggleDiagnostics(false, true);
    return;
  }
  if (event.key === 'Tab' && openDrawer) trapExploreFocus(event, openDrawer);
});

// ── 启动 ───────────────────────────────────────────
async function bootstrap() {
  renderQuickSearchPresets();
  renderHomeSummary();
  void loadHomeSummary();
  await Promise.all([loadSources(), loadCustomDomains()]);
  // 加载数据库中已保存的关键词（持久化存储）
  await loadSavedKeywords();
  updateKeywordsBrief();
  restoreWorkspaceFilters();
  updateSelectAllSourcesState();
  updateSelectAllDomainsState();
  updateConditionSummary();
  exploreReady = true;
  document.getElementById('searchBtn').disabled = false;
  document.getElementById('browseBtn').disabled = false;
}
bootstrap();

// 暗黑模式同步（监听来自主页面的 postMessage）
if (window.apexCurrentDarkMode?.()) {
  document.body.classList.add('dark-mode');
}
window.addEventListener('message', e => {
  if (e.data && e.data.type === 'theme') {
    document.body.classList.toggle('dark-mode', e.data.dark);
  }
});
