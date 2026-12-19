
/* ─────────────────────────────────────────────
   首页工作流增强：状态、视图、批量、健康提示
───────────────────────────────────────────── */
const ARTICLE_STATUS_KEY = 'legal_kb_article_status';
const SAVED_VIEWS_KEY = 'legal_kb_saved_views';
const SAVED_VIEWS_BACKUP_KEY = 'legal_kb_saved_views_backup';
const SAVED_VIEWS_DIRTY_KEY = 'legal_kb_saved_views_dirty';
const SAVED_VIEWS_API = '/api/preferences/saved-views';
const RECENT_WORKSPACE_KEY = 'legal_kb_recent_workspace';
const HEALTH_FILTER_KEY = 'legal_kb_health_filter';
let savedViewsExpanded = false;
let savedViewsEditMode = false;
let savedViewSearchQuery = '';
let pendingSavedViewDeleteId = null;
let draggedSavedViewId = null;
let savedViewsSyncReady = false;
let savedViewsSyncTimer = null;

function readJsonStore(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch (e) {
    return fallback;
  }
}

function writeJsonStore(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch (e) { /* ignore */ }
}

function readSavedViewsStore() {
  let views = readJsonStore(SAVED_VIEWS_KEY, null);
  if (!Array.isArray(views)) {
    views = readJsonStore(SAVED_VIEWS_BACKUP_KEY, []);
    if (Array.isArray(views) && views.length) writeSavedViewsStore(views);
  }
  return Array.isArray(views) ? views : [];
}

function writeSavedViewsStore(views, { sync = true } = {}) {
  writeJsonStore(SAVED_VIEWS_KEY, views);
  writeJsonStore(SAVED_VIEWS_BACKUP_KEY, views);
  if (sync) {
    localStorage.setItem(SAVED_VIEWS_DIRTY_KEY, '1');
    if (savedViewsSyncReady) scheduleSavedViewsSync();
  }
}

function scheduleSavedViewsSync() {
  clearTimeout(savedViewsSyncTimer);
  savedViewsSyncTimer = setTimeout(() => pushSavedViewsToServer(), 150);
}

async function pushSavedViewsToServer() {
  const views = readSavedViewsStore();
  const serializedViews = JSON.stringify(views);
  try {
    const response = await fetchWithTimeout(SAVED_VIEWS_API, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ views })
    }, 10000);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    if (JSON.stringify(readSavedViewsStore()) === serializedViews) {
      localStorage.removeItem(SAVED_VIEWS_DIRTY_KEY);
    } else {
      scheduleSavedViewsSync();
    }
  } catch (error) {
    // 本地副本已经保存；网络恢复或下次启动时会再次同步。
    console.warn('保存视图同步失败，将保留本地副本:', error);
  }
}

async function syncSavedViewsFromServer() {
  const localViews = readSavedViewsStore();
  const hasPendingLocalChanges = localStorage.getItem(SAVED_VIEWS_DIRTY_KEY) === '1';
  try {
    const response = await fetchWithTimeout(`${SAVED_VIEWS_API}?_=${Date.now()}`, {
      cache: 'no-store'
    }, 10000);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    const serverViews = Array.isArray(data.views) ? data.views : [];
    if (hasPendingLocalChanges) {
      await pushSavedViewsToServer();
    } else if (data.updated_at) {
      // 服务端已有数据时以服务端为准，保证各设备一致。
      writeSavedViewsStore(serverViews, { sync: false });
    } else if (localViews.length) {
      // 升级后的首次启动：把原来仅存在桌面浏览器里的视图迁移到服务端。
      await fetchWithTimeout(SAVED_VIEWS_API, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ views: localViews })
      }, 10000).then(response => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        localStorage.removeItem(SAVED_VIEWS_DIRTY_KEY);
      });
    }
  } catch (error) {
    console.warn('读取共享保存视图失败，继续使用本地副本:', error);
  } finally {
    savedViewsSyncReady = true;
    renderSavedViews();
  }
}

function clearActiveSavedView() {
  if (!state.activeSavedViewId && !state.activeSavedViewName) return;
  state.activeSavedViewId = null;
  state.activeSavedViewName = null;
  renderSavedViews();
}

function getArticleStatus(articleId) {
  return readJsonStore(ARTICLE_STATUS_KEY, {})[articleId] || 'new';
}

function setArticleStatus(articleId, status) {
  const store = readJsonStore(ARTICLE_STATUS_KEY, {});
  if (status === 'new') delete store[articleId];
  else store[articleId] = status;
  writeJsonStore(ARTICLE_STATUS_KEY, store);
  renderArticles(state.articles || []);
}

function getStatusLabel(status) {
  return ({ new: '未读', reading: '待读', todo: '待整理', done: '已整理' })[status] || '未读';
}

function recordRecentArticle(article) {
  if (!article || !article.id) return;
  const list = readJsonStore(RECENT_WORKSPACE_KEY, []);
  const next = [
    {
      id: article.id,
      title: article.title || '未命名文章',
      source: article.source_url || article.source_filename || article.source_localpath || '',
      summary: article.summary || '',
      status: getArticleStatus(article.id),
      ts: Date.now()
    },
    ...list.filter(item => item.id !== article.id)
  ].slice(0, 30);
  writeJsonStore(RECENT_WORKSPACE_KEY, next);
}

function getCurrentViewPayload() {
  return {
    name: $('page-title')?.textContent || '当前视图',
    view: state.view,
    lawBranch: state.view === 'laws' ? state.lawBranch : null,
    q: state.q,
    searchScope: state.searchScope,
    fuzzy: state.fuzzy,
    domain: state.domain,
    subcategoryId: state.subcategoryId || null,
    author: state.author,
    customTag: state.customTag,
    currentTagGroupId: state.currentTagGroupId,
    customCategory: state.customCategory,
    customCategoryTags: state.customCategoryTags,
    sortMode: state.sortMode,
    articleDensity: state.articleDensity,
    savedAt: Date.now()
  };
}

function saveCurrentView() {
  const payload = getCurrentViewPayload();
  const suffix = state.q ? ` · ${state.q}` : '';
  const name = prompt('保存当前视图为：', `${payload.name}${suffix}`);
  if (!name) return;
  const list = readSavedViewsStore();
  const next = [{ ...payload, name, id: `view_${Date.now()}`, pinned: false }, ...list];
  writeSavedViewsStore(next);
  renderSavedViews();
  showToast('当前视图已保存');
}

// Saved views and the directory arrive independently during startup.
let pendingSavedDomainView = null;
function resumeSavedDomainView() {
  const pending = pendingSavedDomainView;
  pendingSavedDomainView = null;
  if (!pending || pending.listVersion !== articleListRequestVersion) return;
  if (!_domainsEditorCache?.length) {
    showToast('暂时无法读取分类目录，请稍后重试', 'warning');
    return;
  }
  restoreSavedView(pending.id);
}

function restoreSavedView(id) {
  const view = readSavedViewsStore().find(item => item.id === id);
  if (!view) return;
  pendingSavedDomainView = null;
  closeSavedViewsDropdown();
  if (view.view === 'notes') return openMyNotesTab({ query: view.q || '' });
  clearTimeout(state.searchTimer);
  if (view.subcategoryId && !_domainsEditorCache?.length) {
    pendingSavedDomainView = {id, listVersion:articleListRequestVersion};
    if (_domainsEditorCache === null && domainDirectoryRequestVersion) return;
    return loadDomains();
  }
  const restoredView = ['all', 'url', 'file', 'laws', 'pending-domains'].includes(view.view) ? view.view : 'all';
  const matchesChild = child => child.id === Number(view.subcategoryId) || child.merged_ids?.includes(Number(view.subcategoryId));
  const childRoot = (_domainsEditorCache || []).find(root => (root.children || []).some(matchesChild));
  Object.assign(state, {
    view: restoredView,
    lawBranch: restoredView === 'laws' ? view.lawBranch || 'all' : null,
    q: view.q || '',
    searchScope: view.searchScope || 'all',
    fuzzy: view.fuzzy !== false,
    domain: childRoot?.domain || view.domain || null,
    subcategoryId: childRoot?.children.find(matchesChild)?.id ?? null,
    author: view.author || null,
    customTag: view.customTag || null,
    currentTagGroupId: view.currentTagGroupId || null,
    customCategory: view.customCategory || null,
    customCategoryTags: view.customCategoryTags || null,
    sortMode: view.sortMode || 'time',
    articleDensity: view.articleDensity || 'standard',
    activeSavedViewId: view.id,
    activeSavedViewName: view.name || '',
    page: 1
  });
  const searchInput = $('search-input');
  if (searchInput) searchInput.value = state.q;
  const fuzzyToggle = $('fuzzy-toggle');
  if (fuzzyToggle) fuzzyToggle.checked = state.fuzzy;
  renderSearchScopeControl(state.searchScope);
  if (window.refreshKnowledgeDirectory) { normalizeDirectoryFilterState(); refreshKnowledgeDirectory(); $('page-title').textContent = directoryFilterTitle(); }
  applyArticleDensity();
  renderSortModeToggle();
  renderSavedViews();
  loadArticles();
  showToast(`已恢复视图：${view.name}`);
}

function deleteSavedView(id, event) {
  if (event) event.stopPropagation();
  if (!savedViewsEditMode) return;
  if (pendingSavedViewDeleteId !== id) {
    pendingSavedViewDeleteId = id;
    renderSavedViewDropdownList();
    return;
  }
  const next = readSavedViewsStore().filter(item => item.id !== id);
  writeSavedViewsStore(next);
  pendingSavedViewDeleteId = null;
  if (state.activeSavedViewId === id) {
    state.activeSavedViewId = null;
    state.activeSavedViewName = null;
  }
  renderSavedViews();
  showToast('已删除保存视图');
}

function cancelDeleteSavedView(event) {
  if (event) event.stopPropagation();
  pendingSavedViewDeleteId = null;
  renderSavedViewDropdownList();
}

function toggleSavedViewsExpanded() {
  if (savedViewsExpanded) closeSavedViewsDropdown();
  else openSavedViewsDropdown();
}

function openSavedViewsDropdown() {
  savedViewsExpanded = true;
  const shell = $('saved-view-shell');
  const dropdown = $('saved-view-dropdown');
  if (dropdown && dropdown.parentElement !== document.body) {
    document.body.appendChild(dropdown);
    dropdown.classList.add('saved-view-dropdown-portal');
  }
  if (shell) {
    shell.classList.add('open');
  }
  updateSavedViewsToggle();
  positionSavedViewsDropdown();
  requestAnimationFrame(() => dropdown?.classList.add('open'));
  setTimeout(() => $('saved-view-search')?.focus(), 120);
}

function closeSavedViewsDropdown(resetSearch = true) {
  savedViewsExpanded = false;
  savedViewsEditMode = false;
  pendingSavedViewDeleteId = null;
  if (resetSearch) savedViewSearchQuery = '';
  const shell = $('saved-view-shell');
  const dropdown = $('saved-view-dropdown');
  if (shell) {
    shell.classList.remove('open', 'editing');
  }
  dropdown?.classList.remove('open');
  const search = $('saved-view-search');
  if (search && resetSearch) search.value = '';
  updateSavedViewsToggle();
  renderSavedViewDropdownList();
}

function positionSavedViewsDropdown() {
  if (!savedViewsExpanded) return;
  const anchor = $('saved-view-toggle');
  const dropdown = $('saved-view-dropdown');
  if (!anchor || !dropdown) return;
  const rect = anchor.getBoundingClientRect();
  const visualViewport = window.visualViewport;
  const viewportLeft = visualViewport?.offsetLeft || 0;
  const viewportTop = visualViewport?.offsetTop || 0;
  const viewportWidth = visualViewport?.width || window.innerWidth;
  const viewportHeight = visualViewport?.height || window.innerHeight;
  const viewportPad = 12;
  const gap = 8;
  const width = Math.min(540, viewportWidth - viewportPad * 2);
  const left = Math.max(viewportLeft + viewportPad, Math.min(rect.right - width, viewportLeft + viewportWidth - width - viewportPad));
  const spaceBelow = viewportTop + viewportHeight - rect.bottom - gap - viewportPad;
  const spaceAbove = rect.top - viewportTop - gap - viewportPad;
  const desiredHeight = Math.min(560, Math.max(280, dropdown.scrollHeight || 0));
  const openUpward = spaceBelow < Math.min(300, desiredHeight) && spaceAbove > spaceBelow;
  const availableHeight = Math.max(220, openUpward ? spaceAbove : spaceBelow);
  dropdown.classList.toggle('opens-up', openUpward);
  dropdown.style.width = `${width}px`;
  dropdown.style.left = `${left}px`;
  dropdown.style.maxHeight = `${Math.min(560, availableHeight)}px`;
  dropdown.style.top = openUpward
    ? `${Math.max(viewportTop + viewportPad, rect.top - Math.min(desiredHeight, availableHeight) - gap)}px`
    : `${rect.bottom + gap}px`;
}

function updateSavedViewsToggle() {
  const shell = $('saved-view-shell');
  const toggle = $('saved-view-toggle');
  const dropdown = $('saved-view-dropdown');
  if (!shell || !toggle || !dropdown) return;
  shell.classList.toggle('open', savedViewsExpanded);
  toggle.textContent = savedViewsExpanded ? '收起视图' : `全部 ${readSavedViewsStore().length}`;
  toggle.setAttribute('aria-expanded', String(savedViewsExpanded));
  toggle.setAttribute('aria-label', savedViewsExpanded ? '收起已保存视图菜单' : '展开全部已保存视图');
  dropdown.setAttribute('aria-hidden', String(!savedViewsExpanded));
}

function toggleSavedViewEditMode() {
  savedViewsEditMode = !savedViewsEditMode;
  pendingSavedViewDeleteId = null;
  $('saved-view-shell')?.classList.toggle('editing', savedViewsEditMode);
  renderSavedViewDropdownList();
}

function setSavedViewSearch(value) {
  savedViewSearchQuery = String(value || '').trim().toLowerCase();
  pendingSavedViewDeleteId = null;
  renderSavedViewDropdownList();
}

function getOrderedSavedViews() {
  return readSavedViewsStore()
    .map((view, index) => ({ ...view, _savedIndex: index }))
    .sort((a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)) || a._savedIndex - b._savedIndex);
}

function togglePinSavedView(id, event) {
  if (event) event.stopPropagation();
  if (!savedViewsEditMode) return;
  const views = readSavedViewsStore();
  const target = views.find(item => item.id === id);
  if (!target) return;
  target.pinned = !target.pinned;
  const normalized = views
    .map((view, index) => ({ view, index }))
    .sort((a, b) => Number(Boolean(b.view.pinned)) - Number(Boolean(a.view.pinned)) || a.index - b.index)
    .map(item => item.view);
  writeSavedViewsStore(normalized);
  renderSavedViews();
  showToast(target.pinned ? '视图已置顶' : '已取消置顶');
}

function reorderSavedViews(sourceId, targetId, sourceElement = null, targetElement = null) {
  if (!sourceId || !targetId || sourceId === targetId) return;
  const views = readSavedViewsStore();
  const sourceIndex = views.findIndex(item => item.id === sourceId);
  const targetIndex = views.findIndex(item => item.id === targetId);
  if (sourceIndex < 0 || targetIndex < 0) return;
  if (Boolean(views[sourceIndex].pinned) !== Boolean(views[targetIndex].pinned)) {
    showToast('置顶视图与普通视图请分别排序');
    renderSavedViewDropdownList();
    return;
  }
  const listEl = targetElement?.parentElement;
  const beforeRects = listEl ? captureApexReorderRects(listEl, ':scope > .saved-view-dropdown-item') : null;
  const [moved] = views.splice(sourceIndex, 1);
  views.splice(targetIndex, 0, moved);
  if (sourceElement && targetElement && listEl) {
    const reference = sourceIndex < targetIndex ? targetElement.nextElementSibling : targetElement;
    if (reference !== sourceElement && sourceElement.nextElementSibling !== reference) {
      listEl.insertBefore(sourceElement, reference);
      animateApexReorder(listEl, beforeRects, { skip: sourceElement });
      markApexReorderCommitted(sourceElement);
    }
  }
  writeSavedViewsStore(views);
  renderSavedViewPreviewStrip();
  showToast('视图顺序已更新');
}

function bindSavedViewInteractions(el) {
  el.querySelectorAll('.saved-view-dropdown-item[draggable="true"]').forEach(chip => {
    chip.addEventListener('dragstart', event => {
      draggedSavedViewId = chip.dataset.viewId;
      chip.classList.add('dragging');
      event.dataTransfer.effectAllowed = 'move';
      event.dataTransfer.setData('text/plain', draggedSavedViewId);
    });
    chip.addEventListener('dragover', event => {
      event.preventDefault();
      if (draggedSavedViewId && draggedSavedViewId !== chip.dataset.viewId) {
        chip.classList.add('drag-over');
      }
    });
    chip.addEventListener('dragleave', () => chip.classList.remove('drag-over'));
    chip.addEventListener('drop', event => {
      event.preventDefault();
      const sourceId = draggedSavedViewId || event.dataTransfer.getData('text/plain');
      chip.classList.remove('drag-over');
      const sourceElement = sourceId
        ? el.querySelector(`.saved-view-dropdown-item[data-view-id="${CSS.escape(sourceId)}"]`)
        : null;
      reorderSavedViews(sourceId, chip.dataset.viewId, sourceElement, chip);
    });
    chip.addEventListener('dragend', () => {
      draggedSavedViewId = null;
      el.querySelectorAll('.saved-view-dropdown-item').forEach(item => item.classList.remove('dragging', 'drag-over'));
    });
  });
}

function renderSavedViewDropdownList() {
  const listEl = $('saved-view-dropdown-list');
  if (!listEl) return;
  const allViews = getOrderedSavedViews();
  const views = savedViewSearchQuery
    ? allViews.filter(view => String(view.name || '').toLowerCase().includes(savedViewSearchQuery))
    : allViews;
  const count = $('saved-view-count');
  const editToggle = $('saved-view-edit-toggle');
  if (count) count.textContent = savedViewSearchQuery ? `${views.length} / ${allViews.length} 个视图` : `${allViews.length} 个视图`;
  if (editToggle) {
    editToggle.textContent = savedViewsEditMode ? '完成' : '编辑';
    editToggle.classList.toggle('active', savedViewsEditMode);
  }
  if (!views.length) {
    listEl.innerHTML = `<div class="saved-view-search-empty">${allViews.length ? '未找到匹配的视图' : '暂无保存视图'}</div>`;
    return;
  }
  listEl.innerHTML = views.map(v => {
    const isPendingDelete = pendingSavedViewDeleteId === v.id;
    return `
      <div class="saved-view-dropdown-item ${v.pinned ? 'pinned' : ''} ${state.activeSavedViewId === v.id ? 'active' : ''} ${isPendingDelete ? 'confirming-delete' : ''}"
           data-view-id="${v.id}" role="listitem" draggable="${savedViewsEditMode && !isPendingDelete}">
        ${savedViewsEditMode ? `<span class="saved-view-drag-handle" title="拖动调整顺序" aria-label="拖动调整顺序">${SIDEBAR_ICONS.dragHandle}</span>` : ''}
        <button type="button" class="saved-view-item-main" onclick="restoreSavedView('${v.id}')" title="${escapeHtml(v.name)}">
          <span class="saved-view-pin-mark" aria-hidden="true">${v.pinned ? '◆' : ''}</span>
          <span class="saved-view-item-name">${escapeHtml(v.name)}</span>
          ${v.pinned ? '<small>置顶</small>' : ''}
        </button>
        ${savedViewsEditMode ? (isPendingDelete ? `
          <div class="saved-view-item-actions delete-confirm-actions">
            <span>确认删除？</span>
            <button type="button" class="saved-view-confirm-btn" onclick="deleteSavedView('${v.id}', event)">删除</button>
            <button type="button" class="saved-view-cancel-btn" onclick="cancelDeleteSavedView(event)">取消</button>
          </div>` : `
          <div class="saved-view-item-actions">
            <button type="button" class="saved-view-pin-btn" onclick="togglePinSavedView('${v.id}', event)">${v.pinned ? '取消置顶' : '置顶'}</button>
            <button type="button" class="saved-view-delete" onclick="deleteSavedView('${v.id}', event)" aria-label="删除视图 ${escapeHtml(v.name)}" title="删除"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>
          </div>`) : ''}
      </div>`;
  }).join('');
  if (savedViewsEditMode) bindSavedViewInteractions(listEl);
}

function renderSavedViewPreviewStrip() {
  const el = $('saved-view-strip');
  const toggle = $('saved-view-toggle');
  if (!el || !toggle) return;
  const views = getOrderedSavedViews();
  if (!views.length) {
    el.innerHTML = '<span class="saved-view-empty">暂无保存视图</span>';
    toggle.hidden = true;
    closeSavedViewsDropdown();
    return;
  }
  toggle.hidden = false;
  el.innerHTML = views.map(v => `
    <button type="button" class="saved-view-chip saved-view-preview-chip ${v.pinned ? 'pinned' : ''} ${state.activeSavedViewId === v.id ? 'active' : ''}"
            onclick="restoreSavedView('${v.id}')" title="${escapeHtml(v.name)}">
      ${v.pinned ? '<span class="saved-view-preview-pin" aria-hidden="true">◆</span>' : ''}${escapeHtml(v.name)}
    </button>`).join('');
}

function renderSavedViews() {
  const el = $('saved-view-strip');
  const toggle = $('saved-view-toggle');
  if (!el || !toggle) return;
  renderSavedViewPreviewStrip();
  renderSavedViewDropdownList();
  requestAnimationFrame(updateSavedViewsToggle);
}

document.addEventListener('click', event => {
  const shell = $('saved-view-shell');
  const dropdown = $('saved-view-dropdown');
  if (savedViewsExpanded && shell && !shell.contains(event.target) && !dropdown?.contains(event.target)) {
    closeSavedViewsDropdown();
  }
});

document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && savedViewsExpanded) closeSavedViewsDropdown();
});

window.addEventListener('resize', positionSavedViewsDropdown);
document.addEventListener('scroll', positionSavedViewsDropdown, true);
window.visualViewport?.addEventListener('resize', positionSavedViewsDropdown);
window.visualViewport?.addEventListener('scroll', positionSavedViewsDropdown);

function getArticleQuality(article) {
  let score = 0;
  if (article.summary && article.summary.trim().length >= 20) score += 35;
  if (article.domains && article.domains.length) score += 25;
  if ((article.tags || []).filter(t => !String(t).startsWith('作者:')).length) score += 20;
  if (article.source_url || article.source_filename || article.source_localpath) score += 20;
  return Math.min(100, score);
}

function renderHealthStrip() {
  const el = $('kb-health-strip');
  if (!el) return;
  const articles = state.articles || [];
  const missingSummary = articles.filter(a => !a.summary).length;
  const uncategorized = articles.filter(a => !(a.domains || []).length).length;
  const todo = articles.filter(a => ['todo', 'reading'].includes(getArticleStatus(a.id))).length;
  const hints = [];
  if (missingSummary) hints.push({ type: 'missingSummary', label: `${missingSummary} 篇缺摘要` });
  if (uncategorized) hints.push({ type: 'uncategorized', label: `${uncategorized} 篇未分类` });
  if (todo) hints.push({ type: 'todo', label: `${todo} 篇待处理` });
  el.innerHTML = hints.length
    ? hints.map(h => `<button class="health-chip" onclick="applyHealthFilter('${h.type}')">${escapeHtml(h.label)}</button>`).join('')
    : '<span class="health-chip ok">当前页状态良好</span>';
}

function articleMatchesHealthFilter(article, type) {
  if (!type) return true;
  if (type === 'missingSummary') return !article.summary;
  if (type === 'uncategorized') return !(article.domains || []).length;
  if (type === 'todo') return ['todo', 'reading'].includes(getArticleStatus(article.id));
  return true;
}

function applyHealthFilter(type) {
  state.healthFilter = type;
  try { sessionStorage.setItem(HEALTH_FILTER_KEY, type || ''); } catch (e) {}
  renderArticles(state.articles || []);
  const labels = { missingSummary: '缺摘要文章', uncategorized: '未分类文章', todo: '待处理文章' };
  showToast(`已筛选：${labels[type] || '全部文章'}`);
}

function clearHealthFilter() {
  state.healthFilter = null;
  try { sessionStorage.removeItem(HEALTH_FILTER_KEY); } catch (e) {}
  renderArticles(state.articles || []);
}

function findSimilarArticles(article, articles) {
  const title = (article.title || '').replace(/[，。、《》（）()\s]/g, '');
  if (!title || title.length < 8) return [];
  return articles.filter(other => {
    if (other.id === article.id) return false;
    const otherTitle = (other.title || '').replace(/[，。、《》（）()\s]/g, '');
    if (!otherTitle) return false;
    const common = [...new Set(title)].filter(ch => otherTitle.includes(ch)).length;
    return common / Math.max(1, Math.min(title.length, otherTitle.length)) > 0.62;
  });
}

function buildMatchBadges(article) {
  if (!state.q) return '';
  const q = state.q.toLowerCase();
  const badges = [];
  if (article.search_match?.channels?.includes('semantic')) badges.push('语义相关');
  if ((article.title || '').toLowerCase().includes(q)) badges.push('标题命中');
  if ((article.summary || '').toLowerCase().includes(q)) badges.push('摘要命中');
  if ((article.tags || []).some(t => String(t).toLowerCase().includes(q))) badges.push('标签命中');
  if ((article.content_snippets || []).length) badges.push('正文命中');
  return badges.map(b => `<span class="card-insight-chip match">${b}</span>`).join('');
}

function buildArticleInsightBadges(article, allArticles) {
  const quality = getArticleQuality(article);
  const status = getArticleStatus(article.id);
  const similarCount = findSimilarArticles(article, allArticles).length;
  const badges = [
    `<span class="card-insight-chip status-${status}">${getStatusLabel(status)}</span>`,
    `<span class="card-insight-chip quality-${quality >= 80 ? 'good' : quality >= 55 ? 'mid' : 'low'}">质量 ${quality}</span>`
  ];
  if (similarCount) badges.push(`<span class="card-insight-chip warning">相似 ${similarCount}</span>`);
  return badges.join('') + buildMatchBadges(article);
}

function toggleArticleSelection(articleId, checked) {
  if (checked) state.selectedArticleIds.add(articleId);
  else state.selectedArticleIds.delete(articleId);
  renderBulkActionBar();
}

function clearArticleSelection() {
  state.selectedArticleIds.clear();
  renderArticles(state.articles || []);
}

function renderBulkActionBar() {
  const bar = $('bulk-action-bar');
  const countEl = $('bulk-selected-count');
  if (!bar || !countEl) return;
  const count = state.selectedArticleIds.size;
  bar.style.display = count ? 'flex' : 'none';
  document.body.classList.toggle('has-bulk-selection', !!count);
  countEl.textContent = `已选择 ${count} 篇`;
}

function bulkSetStatus(status) {
  [...state.selectedArticleIds].forEach(id => {
    const store = readJsonStore(ARTICLE_STATUS_KEY, {});
    if (status === 'new') delete store[id];
    else store[id] = status;
    writeJsonStore(ARTICLE_STATUS_KEY, store);
  });
  renderArticles(state.articles || []);
  showToast('已更新处理状态');
}

let bulkEditingTags = [];

async function openBulkTagsModal() {
  const count = state.selectedArticleIds.size;
  if (!count) {
    showToast('请先选择文章', 'warning');
    return;
  }

  bulkEditingTags = [];
  $('bulk-tags-description').textContent = `将标签添加到已选择的 ${count} 篇文章，文章原有标签会保留。`;
  $('bulk-new-tag-input').value = '';
  renderBulkSelectedTags();
  renderBulkCommonTags();
  $('bulk-tags-modal').classList.add('open');

  // 标签目录尚未加载时，主动获取一次，保证候选项完整。
  if (!_tagGroupsCache.length) {
    try {
      const cats = await apiFetch('/api/tag-categories');
      _tagCategoriesCache = cats;
      _tagGroupsCache = cats.flatMap(cat => cat.tags || []);
      renderBulkCommonTags();
    } catch (error) {
      console.warn('Failed to load tags for bulk editor:', error);
    }
  }
}

function closeBulkTagsModal() {
  $('bulk-tags-modal').classList.remove('open');
  bulkEditingTags = [];
}

function renderBulkSelectedTags() {
  const container = $('bulk-selected-tags');
  if (!bulkEditingTags.length) {
    container.innerHTML = '<div class="tags-empty">尚未选择标签</div>';
    return;
  }
  container.innerHTML = bulkEditingTags.map((tag, index) => `
    <span class="tag-item custom">
      ${SIDEBAR_ICONS.tag} ${escapeHtml(tag)}
      <button class="tag-remove" type="button" data-bulk-tag-index="${index}" aria-label="移除 ${escapeHtml(tag)}"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>
    </span>
  `).join('');
  container.querySelectorAll('[data-bulk-tag-index]').forEach(button => {
    button.addEventListener('click', () => removeBulkTag(Number(button.dataset.bulkTagIndex)));
  });
}

function renderBulkCommonTags() {
  const container = $('bulk-common-tags');
  const names = [...new Set((_tagGroupsCache || [])
    .map(tag => String(tag.name || '').trim())
    .filter(name => name && !name.startsWith('作者:')))]
    .filter(name => !bulkEditingTags.includes(name));
  if (!names.length) {
    container.innerHTML = '<div class="tags-empty">暂无其他已有标签</div>';
    return;
  }
  container.innerHTML = names.map((tag, index) => `
    <button class="tag-item common" type="button" data-bulk-common-index="${index}">${SIDEBAR_ICONS.tag} ${escapeHtml(tag)}</button>
  `).join('');
  container.querySelectorAll('[data-bulk-common-index]').forEach(button => {
    button.addEventListener('click', () => addBulkTag(names[Number(button.dataset.bulkCommonIndex)]));
  });
}

function addBulkTag(tagName) {
  const tag = String(tagName || '').trim();
  if (!tag || bulkEditingTags.includes(tag)) return;
  if (tag.startsWith('作者:')) {
    showToast('作者标签由系统自动生成，不能手动添加', 'warning');
    return;
  }
  bulkEditingTags.push(tag);
  renderBulkSelectedTags();
  renderBulkCommonTags();
}

function addBulkTagsFromInput() {
  const input = $('bulk-new-tag-input');
  const tags = input.value.split(/[,，]/).map(tag => tag.trim()).filter(Boolean);
  if (!tags.length) return;
  tags.forEach(addBulkTag);
  input.value = '';
  input.focus();
}

function removeBulkTag(index) {
  bulkEditingTags.splice(index, 1);
  renderBulkSelectedTags();
  renderBulkCommonTags();
}

async function saveBulkTags() {
  const articleIds = [...state.selectedArticleIds];
  if (!articleIds.length) {
    closeBulkTagsModal();
    showToast('所选文章已取消', 'warning');
    return;
  }
  if (!bulkEditingTags.length) {
    showToast('请至少添加一个标签', 'warning');
    return;
  }

  const button = $('confirm-bulk-tags-btn');
  button.disabled = true;
  button.textContent = '正在添加…';
  try {
    const result = await apiFetch('/api/articles/bulk/tags', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ article_ids: articleIds, tags: bulkEditingTags })
    });
    closeBulkTagsModal();
    state.selectedArticleIds.clear();
    await Promise.all([loadArticles(), loadCustomTags(), loadStats()]);
    const message = result.updated_articles
      ? `已为 ${result.updated_articles} 篇文章添加标签`
      : '所选文章已包含这些标签';
    showToast(message);
  } catch (error) {
    console.error('Bulk add tags error:', error);
    showToast(error.message || '批量添加标签失败', 'error');
  } finally {
    button.disabled = false;
    button.textContent = '添加到所选文章';
  }
}

function bulkExportSelected() {
  const selected = (state.articles || []).filter(a => state.selectedArticleIds.has(a.id));
  const lines = ['标题,来源,日期,状态,摘要'].concat(selected.map(a =>
    [a.title, a.source_url || a.source_filename || '', formatDate(a.created_at), getStatusLabel(getArticleStatus(a.id)), a.summary || '']
      .map(v => `"${String(v).replace(/"/g, '""')}"`).join(',')
  ));
  const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' });
  const url = ApexDownloads.objectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `知识库文章清单_${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  recordApexDownload(a.download, 'export', '知识库');
  URL.revokeObjectURL(url);
}

async function bulkDeleteSelected() {
  const articleIds = [...state.selectedArticleIds];
  const count = articleIds.length;
  if (!count) {
    showToast('请先选择文章', 'warning');
    return;
  }
  if (!await confirmArticleTrashAction('移入回收站？', `所选 ${count} 篇文章及其笔记将保留30天，期间可恢复。`, '移入回收站')) return;

  try {
    const result = await apiFetch('/api/articles/bulk', {
      method: 'DELETE',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ article_ids: articleIds })
    });
    state.selectedArticleIds.clear();
    // 删除当前页最后几篇时，回退到仍有内容的上一页，避免停留在空页。
    if (state.page > 1 && (state.articles || []).length <= count) state.page -= 1;
    await Promise.all([loadArticles(), loadStats(), loadDomains(), loadAuthors(), loadCustomTags()]);
    showToast(`已将 ${result.deleted_count} 篇文章移入回收站`);
  } catch (error) {
    console.error('Bulk delete articles error:', error);
    showToast(error.message || '批量删除失败', 'error');
  }
}
