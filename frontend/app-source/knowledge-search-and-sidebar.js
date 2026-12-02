


/* ─────────────────────────────────────────────
   视图切换 & 领域筛选
───────────────────────────────────────────── */
function switchView(view, el) {
  view = ['all', 'url', 'file', 'notes'].includes(view) ? view : 'all';
  clearActiveSavedView();
  state.view = view;
  state.domain = null;
  state.subcategoryId = null;
  state.author = null;
  state.customTag = null;
  state.currentTagGroupId = null;
  state.customCategory = null;
  state.customCategoryTags = null;
  state.page = 1;

  // 更新导航高亮
  document.querySelectorAll('.nav-item').forEach(e => e.classList.remove('active'));
  if (el) el.classList.add('active');

  // 清除领域、作者和自定义标签选中
  document.querySelectorAll('#domain-list .domain-item').forEach(e => e.classList.remove('active'));
  document.querySelectorAll('#author-list .domain-item').forEach(e => e.classList.remove('active'));
  document.querySelectorAll('#tag-groups-container .tag-group-item').forEach(e => e.classList.remove('active'));

  // 恢复该视图对应的排序模式偏好（切换视图后键已变，需重新加载）
  state.sortMode = loadSortModePreference();

  // 更新标题
  const titles = { all: '全部知识', url: '网页来源', file: '本地文档' };
  $('page-title').textContent = titles[view] || '全部知识';

  loadArticles();
}

function selectDomain(domain) {
  clearActiveSavedView();
  state.subcategoryId = null;
  if (state.domain === domain) {
    state.domain = null;
    state.subcategoryId = null;
    $('page-title').textContent = '全部知识';
  } else {
    state.domain = domain;
    state.author = null;  // 清除作者筛选
    state.customTag = null;  // 清除自定义标签筛选
    state.customCategory = null;
    state.customCategoryTags = null;
    $('page-title').textContent = domain;
  }
  state.view = 'all';
  state.page = 1;

  // 更新导航高亮
  document.querySelectorAll('.nav-item').forEach(e => e.classList.remove('active'));

  // 清除所有domain-item的active状态，然后根据state.domain设置
  const domainItems = document.querySelectorAll('#domain-list .domain-item');
  domainItems.forEach(e => e.classList.remove('active'));

  if (state.domain) {
    for (let i = 0; i < domainItems.length; i++) {
      const text = domainItems[i].textContent.trim();
      if (text === state.domain || text.includes(state.domain)) {
        domainItems[i].classList.add('active');
        break;
      }
    }
  }

  // 清除作者和自定义标签列表的高亮
  document.querySelectorAll('#author-list .domain-item').forEach(e => e.classList.remove('active'));
  document.querySelectorAll('#tag-groups-container .tag-item').forEach(e => e.classList.remove('active'));
  document.querySelectorAll('#tag-groups-container .tag-category').forEach(e => e.classList.remove('active'));

  // 恢复该筛选对应的排序模式偏好
  state.sortMode = loadSortModePreference();

  // 重新加载文章列表
  loadArticles();
}

function selectAuthor(author) {
  clearActiveSavedView();
  if (state.author === author) {
    state.author = null;
    state.domain = null;  // 清除领域筛选
    state.customTag = null;  // 清除自定义标签筛选
    state.currentTagGroupId = null;
    $('page-title').textContent = '全部知识';
  } else {
    state.author = author;
    state.domain = null;  // 清除领域筛选
    state.customTag = null;  // 清除自定义标签筛选
    state.currentTagGroupId = null;
    state.customCategory = null;
    state.customCategoryTags = null;
    $('page-title').textContent = author;
  }
  state.view = 'all';
  state.page = 1;

  // 更新导航高亮
  document.querySelectorAll('.nav-item').forEach(e => e.classList.remove('active'));

  // 清除所有domain-item的active状态
  document.querySelectorAll('#domain-list .domain-item').forEach(e => e.classList.remove('active'));
  document.querySelectorAll('#tag-groups-container .tag-item').forEach(e => e.classList.remove('active'));
  document.querySelectorAll('#tag-groups-container .tag-category').forEach(e => e.classList.remove('active'));

  // 更新author-list的active状态
  const authorItems = document.querySelectorAll('#author-list .domain-item');
  authorItems.forEach(e => e.classList.remove('active'));
  if (state.author) {
    for (let i = 0; i < authorItems.length; i++) {
      const text = authorItems[i].textContent.trim();
      if (text.includes(state.author)) {
        authorItems[i].classList.add('active');
        break;
      }
    }
  }

  // 恢复该筛选对应的排序模式偏好
  state.sortMode = loadSortModePreference();

  // 重新加载文章列表
  loadArticles();
}

function selectCustomTag(tag, tagGroupId) {
  clearActiveSavedView();
  if (state.customTag === tag) {
    state.customTag = null;
    state.currentTagGroupId = null;
    state.domain = null;
    state.subcategoryId = null;
    state.author = null;
    state.customCategory = null;
    state.customCategoryTags = null;
    $('page-title').textContent = '全部知识';
  } else {
    state.customTag = tag;
    state.currentTagGroupId = tagGroupId ? parseInt(tagGroupId) : null;
    state.domain = null;
    state.subcategoryId = null;
    state.author = null;
    state.customCategory = null;
    state.customCategoryTags = null;
    $('page-title').textContent = tag;
  }
  state.view = 'all';
  state.page = 1;

  // 更新导航高亮
  document.querySelectorAll('.nav-item').forEach(e => e.classList.remove('active'));

  // 清除领域/作者高亮
  document.querySelectorAll('#domain-list .domain-item').forEach(e => e.classList.remove('active'));
  document.querySelectorAll('#author-list .domain-item').forEach(e => e.classList.remove('active'));

  // 更新三级标签 active 状态，清除二级目录 active 状态
  document.querySelectorAll('#tag-groups-container .tag-category').forEach(el => el.classList.remove('active'));
  document.querySelectorAll('#tag-groups-container .tag-item').forEach(el => {
    el.classList.toggle('active', el.dataset.tagName === state.customTag);
  });

  // 恢复该筛选对应的排序模式偏好
  state.sortMode = loadSortModePreference();

  loadArticles();
}

/* ─────────────────────────────────────────────
   搜索
───────────────────────────────────────────── */
function onSearchInput() {
  const val = $('search-input').value.trim();
  clearActiveSavedView();
  state.q = val;
  state.fuzzy = $('fuzzy-toggle').checked;
  state.searchScope = $('search-scope') ? $('search-scope').value : 'all';
  $('search-clear').style.display = val ? 'flex' : 'none';

  // Local relevance review runs only after typing pauses; literal search stays fast.
  clearTimeout(state.searchTimer);
  state.searchTimer = setTimeout(() => {
    state.page = 1;
    if (state.view === 'notes') {
      if (val) {
        searchNotes();
      } else {
        loadAllNotes();
      }
    } else {
      loadArticles();
    }
  }, state.fuzzy && val.length >= 3 ? 700 : 400);
  scheduleKnowledgeNodeSuggestions(val);
}

function onSearchScopeChanged() {
  const scope = $('search-scope') ? $('search-scope').value : 'all';
  if (SEARCH_SCOPE_OPTIONS.has(scope) && state.searchScope !== scope) {
    state.searchScope = scope;
    saveSearchScopePreference(scope);
  }
  onSearchInput();
}

function initSmartSearchTooltip() {
  const control = $('fuzzy-toggle-container');
  const tooltip = $('smart-search-tooltip');
  const restore = () => control.removeAttribute('data-tooltip-dismissed');
  control.addEventListener('pointerenter', restore);
  control.addEventListener('focusin', restore);
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && getComputedStyle(tooltip).visibility === 'visible') {
      control.setAttribute('data-tooltip-dismissed', '');
    }
  });
}

function clearSearch() {
  clearActiveSavedView();
  $('search-input').value = '';
  state.q = '';
  $('search-clear').style.display = 'none';
  hideSearchSuggestions();
  state.page = 1;
  if (state.view === 'notes') {
    loadAllNotes();
  } else {
    loadArticles();
  }
}

/* ── 搜索历史建议 ── */
let _searchSuggestIndex = -1;
let _searchSuggestItems = [];
let _searchSuggestTimer = null;

const SEARCH_HISTORY_KEY = 'legal_kb_search_history';
const MAX_HISTORY = 20;
const MAX_SUGGESTIONS = 5;
let _knowledgeNodeSuggestTimer = null;

function scheduleKnowledgeNodeSuggestions(query) {
  clearTimeout(_knowledgeNodeSuggestTimer);
  if (!query || query.length < 2) return;
  _knowledgeNodeSuggestTimer = setTimeout(() => loadKnowledgeNodeSuggestions(query), 220);
}

async function loadKnowledgeNodeSuggestions(query) {
  try {
    const data = await apiFetch(`/api/knowledge-nodes/search?q=${encodeURIComponent(query)}&limit=6`);
    if ($('search-input').value.trim() !== query) return;
    const nodes = data.items || [];
    if (!nodes.length) return;
    const history = getSearchHistory()
      .filter(h => h.toLowerCase().includes(query.toLowerCase()))
      .slice(0, 3);
    const dropdown = $('search-suggestions');
    dropdown.innerHTML =
      `<div class="search-suggestions-header">关联知识</div>` +
      nodes.map(node => `
        <button class="search-suggest-item knowledge-node-suggestion" data-node-id="${Number(node.id)}" onclick="hideSearchSuggestions();openKnowledgeNode(${Number(node.id)})">
          <span class="knowledge-node-suggest-type">${escapeHtml(node.node_type === 'statute_provision' ? '法条' : node.node_type === 'issue' ? '问题' : '案例')}</span>
          ${escapeHtml(node.title)}
        </button>`).join('') +
      (history.length ? `<div class="search-suggestions-header">历史记录</div>` +
        history.map((h, i) => `<button class="search-suggest-item" data-history-query="${escapeAttr(h)}" onclick="selectSearchSuggestion(this, '${escapeAttr(h)}')">${escapeHtml(h)}</button>`).join('') : '');
    _searchSuggestIndex = -1;
    dropdown.classList.add('show');
  } catch (_) { /* 节点建议不影响原全文搜索 */ }
}

function getSearchHistory() {
  try {
    return JSON.parse(localStorage.getItem(SEARCH_HISTORY_KEY) || '[]');
  } catch { return []; }
}

function saveSearchQuery(query) {
  if (!query.trim()) return;
  const history = getSearchHistory().filter(h => h !== query);
  history.unshift(query);
  if (history.length > MAX_HISTORY) history.length = MAX_HISTORY;
  localStorage.setItem(SEARCH_HISTORY_KEY, JSON.stringify(history));
}

function showSearchSuggestions() {
  clearTimeout(_searchSuggestTimer);
  const history = getSearchHistory();
  if (history.length === 0) return;

  const inputVal = $('search-input').value.trim().toLowerCase();
  const suggestions = history
    .filter(h => !inputVal || h.toLowerCase().includes(inputVal))
    .slice(0, MAX_SUGGESTIONS);

  if (suggestions.length === 0) {
    hideSearchSuggestions();
    return;
  }

  _searchSuggestItems = suggestions;
  _searchSuggestIndex = -1;

  const dropdown = $('search-suggestions');
  dropdown.innerHTML =
    `<div class="search-suggestions-header">历史记录</div>` +
    suggestions.map((h, i) =>
      `<button class="search-suggest-item" data-idx="${i}" onclick="selectSearchSuggestion(this, '${escapeAttr(h)}')">` +
        `<svg width="13" height="13" viewBox="0 0 16 16"><circle cx="6.5" cy="6.5" r="5" stroke="currentColor" stroke-width="1.5" fill="none"/><path d="M10.5 10.5L14 14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>` +
        escapeHtml(h) +
      `</button>`
    ).join('');

  dropdown.classList.add('show');
}

function hideSearchSuggestions() {
  $('search-suggestions').classList.remove('show');
  _searchSuggestItems = [];
  _searchSuggestIndex = -1;
}

function hideSearchSuggestionsDelayed() {
  clearTimeout(_searchSuggestTimer);
  _searchSuggestTimer = setTimeout(hideSearchSuggestions, 200);
}

function selectSearchSuggestion(el, query) {
  $('search-input').value = query;
  hideSearchSuggestions();
  saveSearchQuery(query);
  onSearchInput();
}

/* 键盘导航：上下选择建议，回车确认 */
$('search-input').addEventListener('keydown', function(e) {
  const dropdown = $('search-suggestions');
  if (!dropdown.classList.contains('show')) return;
  const items = dropdown.querySelectorAll('.search-suggest-item');
  if (items.length === 0) return;

  if (e.key === 'ArrowDown') {
    e.preventDefault();
    clearHighlight(items);
    _searchSuggestIndex = (_searchSuggestIndex + 1) % items.length;
    items[_searchSuggestIndex].classList.add('highlighted');
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    clearHighlight(items);
    _searchSuggestIndex = (_searchSuggestIndex - 1 + items.length) % items.length;
    items[_searchSuggestIndex].classList.add('highlighted');
  } else if (e.key === 'Enter' && _searchSuggestIndex >= 0) {
    e.preventDefault();
    const item = items[_searchSuggestIndex];
    if (item.dataset.nodeId) {
      hideSearchSuggestions();
      openKnowledgeNode(Number(item.dataset.nodeId));
      return;
    }
    const query = item.dataset.idx !== undefined
      ? _searchSuggestItems[parseInt(item.dataset.idx)]
      : (item.dataset.historyQuery || item.textContent.trim());
    selectSearchSuggestion(item, query);
  } else if (e.key === 'Escape') {
    hideSearchSuggestions();
  }
});

function clearHighlight(items) {
  items.forEach(i => i.classList.remove('highlighted'));
}

/* 搜索成功时保存历史（输入框失焦且未聚焦到建议项时保存）*/
$('search-input').addEventListener('focusout', function() {
  const q = this.value.trim();
  if (q) saveSearchQuery(q);
});

async function searchNotes() {
  const version = articleListRequestVersion;
  const query = state.q;
  const grid = $('article-grid');

  // 显示骨架屏
  grid.innerHTML = `
    <div class="loading-grid" style="display:contents">
      ${Array(4).fill('<div class="article-card skeleton"></div>').join('')}
    </div>`;

  requestAnimationFrame(async () => {
    try {
      const data = await apiFetch(`/api/notes/search?q=${encodeURIComponent(query)}`);
      if (version !== articleListRequestVersion || state.view !== 'notes') return;
      renderNoteSearchResults(data.notes, query);
    } catch (e) {
      if (version !== articleListRequestVersion || state.view !== 'notes') return;
      console.error('搜索笔记失败:', e);
      renderNoteSearchResults([], query);
    }
  });
}

function highlightText(text, keyword, fuzzyOnly = false) {
  if (fuzzyOnly && !state.fuzzy) return escapeHtml(text || '');
  if (!keyword || !text) return escapeHtml(text || '');
  const escaped = escapeHtml(text);
  const escapedKeyword = escapeHtml(keyword).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return escaped.replace(new RegExp(escapedKeyword, 'gi'), m => `<mark class="search-highlight">${m}</mark>`);
}

function renderNoteSearchResults(notes, keyword) {
  const grid = $('article-grid');
  grid.classList.add('list-view');

  if (notes.length === 0) {
    grid.innerHTML = `<div style="grid-column:1/-1;text-align:center;padding:60px;color:#64748b">
      <svg width="48" height="48" viewBox="0 0 64 64" fill="none" stroke="#94a3b8" stroke-width="2">
        <circle cx="28" cy="28" r="20"/><path d="M43 43l14 14"/>
      </svg>
      <p style="margin-top:16px;font-size:16px">未找到匹配的笔记</p>
      <p style="font-size:13px;color:#94a3b8;margin-top:4px">尝试更换搜索词</p>
    </div>`;
    return;
  }

  grid.innerHTML = notes.map(note => `
    <div class="note-card" onclick="${note.source_type === 'fada'
      ? `openFadaNoteInTab('${escapeAttr(note.fada_id)}')`
      : `openArticleAndHighlightNote(${note.article_id}, ${note.id})`}">
      <div class="note-header">
        <div class="note-article-title">
          <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" style="margin-right:6px">
            <path d="M2 2a1 1 0 011-1h10a1 1 0 011 1v12a1 1 0 01-1 1H3a1 1 0 01-1-1V2z"/>
            <path d="M4 5h8M4 8h8M4 11h5"/>
          </svg>
          ${highlightText(note.article_title, keyword)}
          ${note.source_type === 'fada' ? '<span class="note-source-badge">法答网</span>' : ''}
        </div>
        <span class="note-date">${formatDate(note.created_at)}</span>
      </div>
      <div class="note-content">
        ${note.source_type === 'fada' && note.source_title ? `<div class="note-source-title">${highlightText(note.source_title, keyword)}</div>` : ''}
        <p class="note-text">${highlightText(note.content, keyword)}</p>
        ${note.selected_text ? `
          <div class="note-selected-block">
            <span class="note-selected-text">${highlightText(note.selected_text, keyword)}</span>
          </div>
        ` : ''}
      </div>
    </div>
  `).join('');
}

function openArticleAndHighlightNote(articleId, noteId) {
  // 保存笔记ID以便在文章打开时定位
  state.pendingNoteId = noteId;
  // “我的笔记”统一复用文章标签页，保留顶部导航及当前工作区。
  // 若文章已打开，openArticleInTab 会直接切回原标签并定位笔记。
  openArticleInTab(articleId, '文章详情');
}

function openDetailAtOffset(articleId, charOffset, citationQuote = '', title = '', searchTerm = '') {
  const offset = Number(charOffset);
  openArticleInTab(articleId, title, { offset: Number.isFinite(offset) ? Math.max(0, offset) : 0,
    quote: citationQuote, term: searchTerm });
}

function openDetailWithHighlight(articleId, excerpt) {
  // 保存摘要关键词，openDetail 完成后自动高亮定位到对应段落
  if (excerpt && excerpt.trim()) {
    state.pendingHighlight = excerpt.trim();
  }
  if (shouldUseTabbedArticleReader()) {
    openArticleInTab(articleId, '文章详情');
    return;
  }
  openDetail(articleId);
}

/* ─────────────────────────────────────────────
   法答网页面打开
───────────────────────────────────────────── */
function openFadaWangPage() {
  // 通过后端代理加载法答网页面，确保每次都是最新版本
  window.location.href = API_BASE + '/fada-wang';
}

/* ─────────────────────────────────────────────
   侧边栏
───────────────────────────────────────────── */
function toggleSidebar() {
  const sidebar = $('sidebar');
  if (!sidebar) return;
  if (window.innerWidth <= 768) {
    const isOpen = sidebar.classList.toggle('mobile-open');
    document.body.classList.toggle('mobile-sidebar-open', isOpen);
  } else {
    const collapsed = sidebar.classList.toggle('collapsed');
    document.body.classList.toggle('sidebar-collapsed', collapsed);
  }
  saveTabsState();
}

function closeMobileSidebar() {
  const sidebar = $('sidebar');
  const wasOpen = sidebar?.classList.contains('mobile-open');
  sidebar?.classList.remove('mobile-open');
  document.body.classList.remove('mobile-sidebar-open');
  if (wasOpen) saveTabsState();
}

function initMobileSidebarAutoClose() {
  const sidebar = $('sidebar');
  if (!sidebar || sidebar.dataset.mobileAutoCloseReady === '1') return;
  sidebar.dataset.mobileAutoCloseReady = '1';

  sidebar.addEventListener('click', event => {
    if (window.innerWidth > 768 || !sidebar.classList.contains('mobile-open')) return;

    // 分组标题、目录折叠箭头只改变侧栏自身状态，不应收起侧栏。
    // 下列元素会切换主界面内容或打开功能面板，操作完成后自动回到主界面。
    const action = event.target.closest([
      '.nav-item',
      '.directory-label',
      '.directory-tools button',
      '#domain-list .domain-item',
      '#author-list .domain-item',
      '#tag-groups-container .tag-item-row',
      '#tag-groups-container .tag-category-name',
      '.nav-section-ask-btn',
      '.nav-section-add-btn',
      '.tag-group-btn',
      '.sidebar-footer .btn-add',
      '.sidebar-footer .btn-stats'
    ].join(','));

    if (action) closeMobileSidebar();
  });
}

initMobileSidebarAutoClose();

let sidebarWaveCleanupTimer = null;

/**
 * 侧边栏弹出时的逐行淡入上浮动画。
 * 点击顶部“全部知识”标签返回主页、侧栏由收起转为展开时触发：
 * 问候区、分组标题、导航项与底部按钮自下而上依次浮现，
 * 节奏快速克制（整体错峰约 0.34s），结束后自动清理，不影响后续交互。
 */
function playSidebarWaveIn(sidebar) {
  if (!sidebar) return;
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

  const cleanupWave = () => {
    sidebar.classList.remove('sidebar-wave-in');
    sidebar.querySelectorAll('.sidebar-wave-row').forEach(el => {
      el.classList.remove('sidebar-wave-row');
      el.style.removeProperty('--wave-delay');
    });
  };
  // 若上一次动画尚未结束，先复位，保证本次可完整重播
  if (sidebarWaveCleanupTimer) {
    clearTimeout(sidebarWaveCleanupTimer);
    sidebarWaveCleanupTimer = null;
  }
  cleanupWave();

  const rows = Array.from(sidebar.querySelectorAll([
    '.sidebar-header',
    '.sidebar-greeting-bar',
    '.nav-section-header',
    '#section-view > .nav-item',
    '.hover-expand-section.is-locked-open > .nav-section-content .domain-item',
    '.hover-expand-section.is-locked-open > .nav-section-content .tag-category-header',
    '.sidebar-footer .btn-add',
    '.sidebar-footer .btn-stats-group'
  ].join(', '))).filter(el => {
    // 分组内容仅在真正展开时参与波浪（知识库区看 collapsed，悬停展开区看锁定/悬停态）
    const content = el.closest('.nav-section-content');
    if (!content) return true;
    if (content.id === 'section-view') return !content.classList.contains('collapsed');
    const section = content.closest('.hover-expand-section');
    return !section || section.classList.contains('is-locked-open') || section.classList.contains('hover-intent-open');
  }).filter(el => typeof el.checkVisibility !== 'function' || el.checkVisibility());
  if (!rows.length) return;

  const baseDelay = 70;    // 让面板先开始展开，再逐行浮现
  const maxStagger = 340;  // 整体错峰上限，行数多时自动压缩步长，保持干脆
  const step = rows.length > 1 ? Math.min(26, maxStagger / (rows.length - 1)) : 0;
  rows.forEach((el, i) => {
    el.style.setProperty('--wave-delay', `${Math.round(baseDelay + i * step)}ms`);
    el.classList.add('sidebar-wave-row');
  });

  // 强制回流后再挂载动画类，确保连续触发时动画也能重新播放
  void sidebar.offsetWidth;
  sidebar.classList.add('sidebar-wave-in');

  const total = baseDelay + step * (rows.length - 1) + 420 + 60;
  sidebarWaveCleanupTimer = setTimeout(() => {
    sidebarWaveCleanupTimer = null;
    cleanupWave();
  }, total);
}

/**
 * 展开侧边栏
 */
function expandSidebar() {
  const sidebar = $('sidebar');
  if (window.innerWidth <= 768) {
    closeMobileSidebar();
    return;
  }
  if (sidebar && sidebar.classList.contains('collapsed')) {
    sidebar.classList.remove('collapsed');
    document.body.classList.remove('sidebar-collapsed');
    playSidebarWaveIn(sidebar);
  }
}

/**
 * 折叠侧边栏
 */
function collapseSidebar() {
  const sidebar = $('sidebar');
  if (window.innerWidth <= 768) {
    closeMobileSidebar();
    return;
  }
  if (sidebar && !sidebar.classList.contains('collapsed')) {
    sidebar.classList.add('collapsed');
    document.body.classList.add('sidebar-collapsed');
  }
}
