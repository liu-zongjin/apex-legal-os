
/* ─────────────────────────────────────────────
   自定义库（三层架构：一级=自定义库 → 二级=标签组 → 三级=标签）
───────────────────────────────────────────── */

// 缓存
let _tagCategoriesCache = [];  // 二级目录列表
let _tagGroupsCache = [];       // 三级标签列表（兼容旧代码）
const TAG_CATEGORIES_OFFLINE_CACHE_KEY = 'legal_kb_tag_categories_cache_v1';

// 二级目录折叠状态（catId → true=折叠）
let _catCollapsed = readJsonStore('legal_kb_cat_collapsed', {});
if (!_catCollapsed || Array.isArray(_catCollapsed) || typeof _catCollapsed !== 'object') _catCollapsed = {};

// 当前弹窗操作上下文
// mode: 'create-cat'|'rename-cat'|'create-tag'|'rename-tag'
let _tagGroupOp = null;

// 三级标签拖拽中的源 item
let _tgDragSrc = null;
// 三级标签拖拽中的源所属二级目录 id
let _tgDragSrcCatId = null;

// 二级目录拖排序状态
let _catDragSrcId = null;
let _catDragSrcEl = null;

/* ════════════════════════════════════════════
   加载 & 渲染
════════════════════════════════════════════ */
let tagGroupsDirectoryRequestVersion = 0;
async function loadTagGroups(offlineOnly = false) {
  const version = ++tagGroupsDirectoryRequestVersion;
  try {
    if (offlineOnly) throw new Error('offline');
    const cats = await apiFetch('/api/tag-categories');
    if (version !== tagGroupsDirectoryRequestVersion) return;
    _tagCategoriesCache = cats;
    // 兼容旧代码：合并所有三级标签到 _tagGroupsCache
    _tagGroupsCache = cats.flatMap(c => c.tags);
    try {
      localStorage.setItem(TAG_CATEGORIES_OFFLINE_CACHE_KEY, JSON.stringify(cats));
    } catch (cacheError) {
      console.warn('Failed to cache tag categories:', cacheError);
    }
    renderTagGroups(cats);
  } catch (e) {
    if (version !== tagGroupsDirectoryRequestVersion) return;
    console.error('Failed to load tag categories:', e);
    let cachedCats = [];
    try {
      const cached = JSON.parse(localStorage.getItem(TAG_CATEGORIES_OFFLINE_CACHE_KEY) || '[]');
      if (Array.isArray(cached)) cachedCats = cached;
    } catch (cacheError) {
      console.warn('Failed to restore cached tag categories:', cacheError);
    }

    _tagCategoriesCache = cachedCats;
    _tagGroupsCache = cachedCats.flatMap(c => Array.isArray(c.tags) ? c.tags : []);
    renderTagGroups(cachedCats);
  }
}


function renderTagGroups(cats) {
  const container = $('tag-groups-container');
  if (!container) return;

  if (!cats || cats.length === 0) {
    container.innerHTML = `
      <div class="tag-group-empty">
        <span>暂无标签组，请使用上方的“编辑标签与分类”进行管理</span>
      </div>`;
    return;
  }

  // ── 图标定义 ──
  // AI增强：对话气泡图标
  const aiSvg = `<svg width="12" height="12" viewBox="0 0 16 16" fill="none">
    <path d="M13 1H3a1 1 0 00-1 1v8a1 1 0 001 1h2v3l3-3h5a1 1 0 001-1V2a1 1 0 00-1-1z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>
    <path d="M5 6h6M5 9h4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
  </svg>`;
  // 二级目录图标：扁平文件夹（open）
  const folderSvg = `<svg width="13" height="13" viewBox="0 0 16 16" fill="none">
    <path d="M1 3.5A1.5 1.5 0 012.5 2h3.379a1.5 1.5 0 011.06.44L8 3.5H13.5A1.5 1.5 0 0115 5v7a1.5 1.5 0 01-1.5 1.5h-11A1.5 1.5 0 011 11.5V3.5z" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/>
  </svg>`;
  // 统一使用右向箭头，通过 CSS 旋转表现展开状态，便于悬停展开时保持连续动画。
  const arrowChevron = `<svg class="cat-arrow" width="9" height="9" viewBox="0 0 10 10" fill="none">
    <path d="M3 2l4 3-4 3" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`;
  container.innerHTML = cats.map(cat => {
    const isCatActive = state.customCategory === cat.id;
    const isCollapsed = _catCollapsed[cat.id] !== false;
    const catNameAttr = escapeAttr(cat.name);
    const tagsHtml = (cat.tags || []).map(tag => {
      const isTagActive = state.customTag === tag.name;
      const tagNameAttr = escapeAttr(tag.name);
      return `
      <div class="tag-item ${isTagActive ? 'active' : ''}"
           data-tag-id="${tag.id}"
           data-tag-name="${tagNameAttr}"
           data-cat-id="${cat.id}"
           draggable="false">
        <div class="tag-item-row"
             onclick="selectCustomTag(this.closest('.tag-item').dataset.tagName, this.closest('.tag-item').dataset.tagId)">
          <span class="tag-item-name" title="${tagNameAttr}">${SIDEBAR_ICONS.tag} ${escapeHtml(tag.name)}</span>
          <span class="tag-item-count">${tag.count}</span>
          <div class="tag-item-actions" onclick="event.stopPropagation()">
            <button class="tag-group-btn" title="AI增强"
                    onclick="openTagAskPanel(this.closest('.tag-item').dataset.tagName)">${aiSvg}</button>
          </div>
        </div>
      </div>`;
    }).join('');

    return `
    <div class="tag-category hover-expand-tag-category ${isCatActive ? 'active' : ''} ${isCollapsed ? 'collapsed' : ''}"
         data-cat-id="${cat.id}"
         data-cat-name="${catNameAttr}"
         draggable="false">
      <div class="tag-category-header">
        <span class="cat-collapse-btn" title="${isCollapsed ? '展开' : '折叠'}"
              onclick="toggleCatCollapse(parseInt(this.closest('.tag-category').dataset.catId), event)">
          ${arrowChevron}
        </span>
        <span class="cat-folder-icon">${folderSvg}</span>
        <span class="tag-category-name"
              onclick="selectCustomCategory(parseInt(this.closest('.tag-category').dataset.catId), this.closest('.tag-category').dataset.catName)"
              title="${catNameAttr}">${escapeHtml(cat.name)}</span>
        <span class="tag-category-count">${cat.count}</span>
        <div class="tag-category-actions" onclick="event.stopPropagation()">
          <button class="tag-group-btn" title="AI增强"
                  onclick="openCategoryAskPanel(parseInt(this.closest('.tag-category').dataset.catId), this.closest('.tag-category').dataset.catName)">${aiSvg}</button>
        </div>
      </div>
      <div class="tag-items-list" data-cat-id="${cat.id}">
        ${tagsHtml}
      </div>
    </div>`;
  }).join('');

  initTagCategoryHoverIntent(container);
}

/* ── 主页侧栏悬停意图 ──────────────────────────────────────────────
   一级区块立即展开，但离开后保留短暂宽限；二级标签组只有在标题上
   稳定停留后才展开，避免鼠标向下经过第一项时被意外“截获”。 */
const _sidebarHoverCloseTimers = new WeakMap();
const _tagCategoryHoverTimers = new WeakMap();
const SIDEBAR_SECTION_LOCK_KEY = 'legal_kb_sidebar_section_locks_v1';
const LOCKABLE_SIDEBAR_SECTIONS = Object.freeze(['customLib', 'domain', 'author']);
const SIDEBAR_SECTION_LABELS = Object.freeze({
  customLib: '自定义库',
  domain: '专业领域',
  author: '作者',
});
let sidebarSectionLocks = Object.create(null);

function isSidebarSectionLocked(sectionName) {
  return LOCKABLE_SIDEBAR_SECTIONS.includes(sectionName) && sidebarSectionLocks[sectionName] === true;
}

function saveSidebarSectionLocks() {
  try {
    localStorage.setItem(SIDEBAR_SECTION_LOCK_KEY, JSON.stringify(sidebarSectionLocks));
  } catch (error) {
    console.warn('保存一级菜单固定状态失败:', error);
  }
}

function syncSidebarSectionLocks() {
  LOCKABLE_SIDEBAR_SECTIONS.forEach(sectionName => {
    const section = document.getElementById(`nav-sec-${sectionName}`);
    const button = document.querySelector(`[data-section-lock="${sectionName}"]`);
    const locked = isSidebarSectionLocked(sectionName);

    if (section) {
      section.classList.toggle('is-locked-open', locked);
      if (locked) {
        const closeTimer = _sidebarHoverCloseTimers.get(section);
        if (closeTimer) window.clearTimeout(closeTimer);
        _sidebarHoverCloseTimers.delete(section);
        section.classList.add('hover-intent-open');
        section.querySelector(':scope > .nav-section-header')?.classList.remove('collapsed');
        section.querySelector(':scope > .nav-section-content')?.classList.remove('collapsed');
      } else if (!section.matches(':hover')) {
        section.classList.remove('hover-intent-open');
        section.querySelector(':scope > .nav-section-header')?.classList.add('collapsed');
        section.querySelector(':scope > .nav-section-content')?.classList.add('collapsed');
      }
    }

    if (button) {
      const label = SIDEBAR_SECTION_LABELS[sectionName] || '菜单';
      button.setAttribute('aria-pressed', locked ? 'true' : 'false');
      button.setAttribute('aria-label', locked ? `取消固定${label}` : `固定展开${label}`);
      button.title = locked ? '取消固定展开' : '固定展开';
    }
  });

  const allLocked = LOCKABLE_SIDEBAR_SECTIONS.every(isSidebarSectionLocked);
  const lockAllButton = document.getElementById('sidebar-lock-all-btn');
  if (lockAllButton) {
    lockAllButton.setAttribute('aria-pressed', allLocked ? 'true' : 'false');
    lockAllButton.setAttribute('aria-label', allLocked ? '全部解除固定' : '全部固定展开');
    lockAllButton.title = allLocked ? '全部解除固定' : '全部固定展开';
  }
}

function initSidebarSectionLocks() {
  try {
    const saved = JSON.parse(localStorage.getItem(SIDEBAR_SECTION_LOCK_KEY) || '{}');
    sidebarSectionLocks = Object.create(null);
    LOCKABLE_SIDEBAR_SECTIONS.forEach(sectionName => {
      sidebarSectionLocks[sectionName] = saved?.[sectionName] === true;
    });
  } catch (error) {
    sidebarSectionLocks = Object.create(null);
    console.warn('读取一级菜单固定状态失败:', error);
  }
  syncSidebarSectionLocks();
}

function toggleSidebarSectionLock(sectionName) {
  if (!LOCKABLE_SIDEBAR_SECTIONS.includes(sectionName)) return;
  sidebarSectionLocks[sectionName] = !isSidebarSectionLocked(sectionName);
  saveSidebarSectionLocks();
  syncSidebarSectionLocks();
}

function toggleAllSidebarSectionLocks() {
  const shouldLockAll = !LOCKABLE_SIDEBAR_SECTIONS.every(isSidebarSectionLocked);
  LOCKABLE_SIDEBAR_SECTIONS.forEach(sectionName => {
    sidebarSectionLocks[sectionName] = shouldLockAll;
  });
  saveSidebarSectionLocks();
  syncSidebarSectionLocks();
}

function initSidebarHoverIntent() {
  if (!window.matchMedia('(hover: hover) and (pointer: fine)').matches) return;

  document.querySelectorAll('.sidebar .hover-expand-section').forEach(section => {
    if (section.dataset.hoverIntentBound === '1') return;
    section.dataset.hoverIntentBound = '1';

    section.addEventListener('pointerenter', () => {
      const closeTimer = _sidebarHoverCloseTimers.get(section);
      if (closeTimer) window.clearTimeout(closeTimer);
      section.classList.add('hover-intent-open');
    });

    section.addEventListener('pointerleave', () => {
      if (section.classList.contains('is-locked-open')) return;
      const closeTimer = window.setTimeout(() => {
        if (section.classList.contains('is-locked-open')) return;
        section.classList.remove('hover-intent-open');
        _sidebarHoverCloseTimers.delete(section);
      }, 280);
      _sidebarHoverCloseTimers.set(section, closeTimer);
    });
  });
}

function initTagCategoryHoverIntent(container) {
  if (!container || !window.matchMedia('(hover: hover) and (pointer: fine)').matches) return;

  container.querySelectorAll('.hover-expand-tag-category').forEach(category => {
    const header = category.querySelector('.tag-category-header');
    if (!header || category.dataset.hoverIntentBound === '1') return;
    category.dataset.hoverIntentBound = '1';

    const getTimers = () => _tagCategoryHoverTimers.get(category) || {};
    const saveTimers = timers => _tagCategoryHoverTimers.set(category, timers);

    header.addEventListener('pointerenter', () => {
      const timers = getTimers();
      if (timers.close) window.clearTimeout(timers.close);
      if (category.classList.contains('hover-intent-open')) return;
      if (timers.open) window.clearTimeout(timers.open);

      // 经过不触发；在标题上稍作停留，才视为用户确实想打开该组。
      timers.open = window.setTimeout(() => {
        container.querySelectorAll('.hover-expand-tag-category.hover-intent-open').forEach(other => {
          if (other !== category) other.classList.remove('hover-intent-open');
        });
        category.classList.add('hover-intent-open');
        timers.open = null;
      }, 240);
      saveTimers(timers);
    });

    category.addEventListener('pointerenter', () => {
      const timers = getTimers();
      if (timers.close) {
        window.clearTimeout(timers.close);
        timers.close = null;
        saveTimers(timers);
      }
    });

    category.addEventListener('pointerleave', () => {
      const timers = getTimers();
      if (timers.open) {
        window.clearTimeout(timers.open);
        timers.open = null;
      }
      timers.close = window.setTimeout(() => {
        category.classList.remove('hover-intent-open');
        _tagCategoryHoverTimers.delete(category);
      }, 180);
      saveTimers(timers);
    });
  });
}

let _tagListEditorDrag = null;

let _tagEditorTab = 'customLib';
let _domainsEditorCache = null;
let _authorsEditorCache = null;
let _pendingFacetDeletes = [];
let _tleDragRow = null;
let _tleDragMoved = false;
let _facetDeleteOp = null;
let _tagListEditorDirty = false;
let _tagListEditorSaving = false;
let _tagListEditorFetchToken = 0;

function _readFacetOrder(orderKey) {
  try {
    const value = JSON.parse(localStorage.getItem(orderKey) || '[]');
    return Array.isArray(value) ? value.filter(item => typeof item === 'string') : [];
  } catch (e) {
    return [];
  }
}

function markTagListEditorDirty() {
  _tagListEditorDirty = true;
}

function _editorFacetCache(kind) {
  const cache = kind === 'domain' ? _domainsEditorCache : _authorsEditorCache;
  if (Array.isArray(cache)) return cache;
  return readNavDirectoryCache(kind === 'domain' ? DOMAINS_OFFLINE_CACHE_KEY : AUTHORS_OFFLINE_CACHE_KEY);
}

async function openTagListEditorModal() {
  const modal = $('tag-list-editor-modal');
  if (!modal) return;
  _tagListEditorDirty = false;
  _tagListEditorFetchToken += 1;
  const fetchToken = _tagListEditorFetchToken;
  if (!Array.isArray(_domainsEditorCache)) _domainsEditorCache = _editorFacetCache('domain');
  if (!Array.isArray(_authorsEditorCache)) _authorsEditorCache = _editorFacetCache('author');
  modal.style.display = 'flex';
  setTagEditorTab(_tagEditorTab);
  renderTagListEditor();
  try {
    const [domains, authors] = await Promise.all([
      apiFetch('/api/domains').catch(() => null),
      apiFetch('/api/authors').catch(() => null),
    ]);
    if (Array.isArray(domains)) _domainsEditorCache = domains;
    if (Array.isArray(authors)) _authorsEditorCache = authors;
  } catch (e) { /* 保留已有缓存 */ }
  if (modal.style.display === 'flex' && fetchToken === _tagListEditorFetchToken && !_tagListEditorDirty) {
    renderTagListEditor();
  }
}

function closeTagListEditorModal() {
  const modal = $('tag-list-editor-modal');
  if (modal) modal.style.display = 'none';
  _tagListEditorDrag = null;
  _tleDragRow = null;
  _pendingFacetDeletes = [];
  _tagListEditorDirty = false;
  _tagListEditorFetchToken += 1;
}

function setTagEditorTab(tab) {
  _tagEditorTab = ['customLib', 'domain', 'author'].includes(tab) ? tab : 'customLib';
  const modal = $('tag-list-editor-modal');
  if (!modal) return;
  modal.querySelectorAll('.tle-tab').forEach(btn => {
    const active = btn.dataset.tleTab === _tagEditorTab;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-selected', String(active));
    btn.tabIndex = active ? 0 : -1;
  });
  modal.querySelectorAll('.tle-pane').forEach(pane => {
    const active = pane.dataset.tlePane === _tagEditorTab;
    pane.hidden = !active;
    pane.setAttribute('aria-hidden', String(!active));
  });
}

function _sortedFacetItems(items, key, orderKey) {
  const saved = _readFacetOrder(orderKey);
  const list = [...(items || [])];
  if (!saved.length) return list;
  list.sort((a, b) => {
    const ia = saved.indexOf(a[key]);
    const ib = saved.indexOf(b[key]);
    if (ia !== -1 && ib !== -1) return ia - ib;
    if (ia !== -1) return -1;
    if (ib !== -1) return 1;
    return 0;
  });
  return list;
}

function renderTagListEditor() {
  const list = $('tag-list-editor-list');
  const cats = _tagCategoriesCache || [];
  const handleSvg = '<span class="tag-editor-handle" title="拖动排序">' + SIDEBAR_ICONS.dragHandle + '</span>';
  const delSvg = '<svg width="14" height="14" viewBox="0 0 16 16" fill="none"><path d="M3 4h10M5 4V2h6v2M6 7v5M10 7v5M4 4l1 9h6l1-9" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const addSvg = '<svg width="14" height="14" viewBox="0 0 12 12"><path d="M6 1v10M1 6h10" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>';
  const catCount = $('tle-count-customLib');
  if (catCount) catCount.textContent = cats.length ? String(cats.length) : '';
  if (list) {
    list.innerHTML = cats.length ? cats.map(cat => {
      const catName = escapeAttr(cat.name || '');
      const tags = (cat.tags || []).map(tag => `
        <div class="tag-editor-tag-row"
             data-tag-id="${tag.id}"
             data-cat-id="${cat.id}"
             draggable="true"
             ondragstart="onTagListEditorDragStart(event, 'tag')"
             ondragover="onTagListEditorDragOver(event, 'tag')"
             ondragend="onTagListEditorDragEnd(event)">
          ${handleSvg}
          <input class="tag-editor-input tag-editor-tag-input" value="${escapeAttr(tag.name || '')}" maxlength="30" data-original="${escapeAttr(tag.name || '')}" oninput="markTagListEditorDirty()">
          <span class="tag-editor-count">${tag.count || 0}</span>
          <button class="tag-editor-icon-btn danger" title="删除标签" onclick="openDeleteTagModal(${tag.id}, this.closest('.tag-editor-tag-row').querySelector('.tag-editor-tag-input').value, ${tag.count || 0})">${delSvg}</button>
        </div>
      `).join('');
      return `
        <section class="tag-editor-category"
                 data-cat-id="${cat.id}"
                 draggable="true"
                 ondragstart="onTagListEditorDragStart(event, 'category')"
                 ondragover="onTagListEditorDragOver(event, 'category')"
                 ondragend="onTagListEditorDragEnd(event)">
          <div class="tag-editor-category-head">
            ${handleSvg}
            <input class="tag-editor-input tag-editor-cat-input" value="${catName}" maxlength="30" data-original="${catName}" oninput="markTagListEditorDirty()">
            <span class="tag-editor-count">${cat.count || 0}</span>
            <button class="tag-editor-icon-btn" title="新建标签" onclick="openCreateTagModal(${cat.id})">${addSvg}</button>
            <button class="tag-editor-icon-btn danger" title="删除标签组" onclick="openDeleteCategoryModal(${cat.id}, this.closest('.tag-editor-category').querySelector('.tag-editor-cat-input').value, ${cat.count || 0})">${delSvg}</button>
          </div>
          <div class="tag-editor-tags" data-cat-id="${cat.id}">
            ${tags || '<div class="tag-editor-empty small">暂无标签</div>'}
          </div>
        </section>
      `;
    }).join('') : '<div class="tag-editor-empty">暂无标签组，请先新建标签组。</div>';
  }
  renderFacetList('domain', _editorFacetCache('domain'), 'domain');
  renderFacetList('author', _editorFacetCache('author'), 'author');
}

function renderFacetList(kind, items, key) {
  const host = $(kind + '-editor-list');
  const label = kind === 'domain' ? '专业领域' : '作者';
  const rowsData = _sortedFacetItems(kind === 'domain' ? items.filter(item => Number(item.count) > 0) : items, key, kind === 'domain' ? 'domainOrder' : 'authorOrder');
  const countEl = $('tle-count-' + kind);
  if (countEl) countEl.textContent = rowsData.length ? String(rowsData.length) : '';
  if (!host) return;
  if (!rowsData.length) { host.innerHTML = `<div class="tle-empty">暂无${label}</div>`; return; }
  const trash = '<svg width="14" height="14" viewBox="0 0 16 16" fill="none"><path d="M3 4h10M5 4V2h6v2M6 7v5M10 7v5M4 4l1 9h6l1-9" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  host.innerHTML = rowsData.map(item => {
    const name = item[key] || '';
    return `<div class="tle-row" draggable="true" data-name="${escapeAttr(name)}"
        ondragstart="onFacetDragStart(event)" ondragover="onFacetDragOver(event)" ondragend="onFacetDragEnd(event)">
      <span class="tle-handle" title="拖动排序">${SIDEBAR_ICONS.dragHandle}</span>
      <input class="tle-input" type="text" value="${escapeAttr(name)}" data-original="${escapeAttr(name)}" maxlength="60" spellcheck="false" oninput="markTagListEditorDirty()">
      <span class="tle-count">${Number(item.count || 0)}</span>
      <button class="tle-del" type="button" title="删除${label}" onclick="openDeleteFacetModal('${kind}', this)">${trash}</button>
    </div>`;
  }).join('');
}

function onFacetDragStart(event) {
  const row = event.target.closest('.tle-row');
  if (!row || (event.target.closest && event.target.closest('input, button'))) { event.preventDefault(); return; }
  _tleDragRow = row;
  _tleDragMoved = false;
  markTagListEditorDirty();
  row.classList.add('dragging');
  event.dataTransfer.effectAllowed = 'move';
}

function onFacetDragOver(event) {
  if (!_tleDragRow) return;
  const row = event.target.closest('.tle-row');
  if (!row || row === _tleDragRow) return;
  event.preventDefault();
  const rect = row.getBoundingClientRect();
  const after = event.clientY > rect.top + rect.height / 2;
  const container = row.parentNode;
  const reference = after ? row.nextSibling : row;
  if (reference === _tleDragRow || _tleDragRow.nextElementSibling === reference) return;
  const beforeRects = captureApexReorderRects(container, ':scope > .tle-row');
  container.insertBefore(_tleDragRow, reference);
  _tleDragMoved = true;
  animateApexReorder(container, beforeRects, { skip: _tleDragRow });
}

function onFacetDragEnd() {
  if (_tleDragRow) {
    _tleDragRow.classList.remove('dragging');
    if (_tleDragMoved) markApexReorderCommitted(_tleDragRow);
  }
  _tleDragRow = null;
  _tleDragMoved = false;
}

function openDeleteFacetModal(kind, btn) {
  const row = btn.closest('.tle-row');
  if (!row) return;
  const label = kind === 'domain' ? '专业领域' : '作者';
  const input = row.querySelector('.tle-input');
  const name = (input?.value || row.dataset.name || '').trim();
  const original = (input?.dataset.original || row.dataset.name || '').trim();
  _facetDeleteOp = { kind, name, original, row };
  const title = $('facet-delete-title');
  const warn = $('facet-delete-warning');
  if (title) title.textContent = `删除${label}`;
  if (warn) warn.textContent = `确定删除${label}「${name}」？点击保存后会从所有文章中移除，操作不可撤销。`;
  const modal = $('facet-delete-modal');
  if (modal) modal.style.display = 'flex';
}

function closeFacetDeleteModal() {
  const modal = $('facet-delete-modal');
  if (modal) modal.style.display = 'none';
  _facetDeleteOp = null;
}

function confirmFacetDelete() {
  const op = _facetDeleteOp;
  closeFacetDeleteModal();
  if (op?.kind === 'subcategory') {
    deleteDomainChild(op.id);
    return;
  }
  if (!op || !op.row) return;
  op.row.remove();
  _pendingFacetDeletes.push({ kind: op.kind, name: op.original || op.name });
  markTagListEditorDirty();
  ['domain', 'author'].forEach(kind => {
    const host = $(kind + '-editor-list');
    const countEl = $('tle-count-' + kind);
    if (host && countEl) countEl.textContent = host.querySelectorAll('.tle-row').length ? String(host.querySelectorAll('.tle-row').length) : '';
  });
}

function buildTagEditorSavePayload(modal) {
  const categories = Array.from(modal.querySelectorAll('.tag-editor-category')).map(category => ({
    id: Number(category.dataset.catId),
    name: category.querySelector('.tag-editor-cat-input')?.value.trim() || '',
    tags: Array.from(category.querySelectorAll('.tag-editor-tag-row')).map(row => ({
      id: Number(row.dataset.tagId),
      name: row.querySelector('.tag-editor-tag-input')?.value.trim() || '',
    })),
  }));
  const facets = Object.fromEntries(['domain', 'author'].map(kind => {
    const host = $(`${kind}-editor-list`);
    const rows = Array.from(host?.querySelectorAll('.tle-row') || []).map(row => {
      const input = row.querySelector('.tle-input');
      return {
        original: input?.dataset.original || row.dataset.name || '',
        name: input?.value.trim() || '',
      };
    });
    return [kind, {
      rows,
      deletes: _pendingFacetDeletes
        .filter(op => op.kind === kind)
        .map(op => op.original || op.name),
      order: rows.map(row => row.name),
    }];
  }));
  return { categories, facets };
}

function applyTagEditorFacetChanges(payload) {
  const changes = [];
  for (const kind of ['domain', 'author']) {
    const section = payload.facets?.[kind] || {};
    for (const row of section.rows || []) {
      if (row.original !== row.name) changes.push({ kind, old: row.original, next: row.name });
    }
    for (const old of section.deletes || []) {
      changes.push({ kind, old, deleted: true });
    }
  }
  for (const change of changes) {
    const matches = change.kind === 'domain' ? state.domain === change.old : state.author === change.old;
    if (!matches) continue;
    if (change.deleted) {
      if (change.kind === 'domain') state.domain = null;
      else state.author = null;
      $('page-title').textContent = '全部知识';
    } else if (change.kind === 'domain') {
      state.domain = change.next;
      $('page-title').textContent = change.next;
    } else {
      state.author = change.next;
      $('page-title').textContent = `作者：${change.next}`;
    }
    state.page = 1;
    loadArticles();
  }
  _pendingFacetDeletes = [];
}

function onTagListEditorDragStart(event, type) {
  const row = event.target.closest(type === 'category' ? '.tag-editor-category' : '.tag-editor-tag-row');
  if (!row || (event.target.closest && event.target.closest('input, button'))) {
    event.preventDefault();
    return;
  }
  event.stopPropagation();
  _tagListEditorDrag = {
    type,
    row,
    catId: row.dataset.catId,
    moved: false
  };
  markTagListEditorDirty();
  row.classList.add('dragging');
  event.dataTransfer.effectAllowed = 'move';
}

function onTagListEditorDragOver(event, type) {
  if (!_tagListEditorDrag || _tagListEditorDrag.type !== type) return;
  const target = event.target.closest(type === 'category' ? '.tag-editor-category' : '.tag-editor-tag-row');
  if (!target || target === _tagListEditorDrag.row) return;
  if (type === 'tag' && target.dataset.catId !== _tagListEditorDrag.catId) return;
  event.preventDefault();
  event.stopPropagation();
  const rect = target.getBoundingClientRect();
  const after = event.clientY > rect.top + rect.height / 2;
  const container = target.parentNode;
  const reference = after ? target.nextSibling : target;
  if (reference === _tagListEditorDrag.row || _tagListEditorDrag.row.nextElementSibling === reference) return;
  const beforeRects = captureApexReorderRects(container, type === 'category'
    ? ':scope > .tag-editor-category'
    : ':scope > .tag-editor-tag-row');
  container.insertBefore(_tagListEditorDrag.row, reference);
  _tagListEditorDrag.moved = true;
  animateApexReorder(container, beforeRects, { skip: _tagListEditorDrag.row });
}

function onTagListEditorDragEnd() {
  if (_tagListEditorDrag && _tagListEditorDrag.row) {
    _tagListEditorDrag.row.classList.remove('dragging');
    if (_tagListEditorDrag.moved) markApexReorderCommitted(_tagListEditorDrag.row);
  }
  _tagListEditorDrag = null;
}

function validateTagListEditor(modal) {
  const categories = Array.from(modal.querySelectorAll('.tag-editor-category'));
  const categoryNames = new Set();
  const tagNames = new Set();
  for (const category of categories) {
    const input = category.querySelector('.tag-editor-cat-input');
    const name = (input?.value || '').trim();
    if (!name) return { input, message: '标签组名称不能为空' };
    if (categoryNames.has(name)) return { input, message: '标签组名称不能重复' };
    categoryNames.add(name);

    for (const row of category.querySelectorAll('.tag-editor-tag-row')) {
      const tagInput = row.querySelector('.tag-editor-tag-input');
      const tagName = (tagInput?.value || '').trim();
      if (!tagName) return { input: tagInput, message: '标签名称不能为空' };
      if (tagNames.has(tagName)) return { input: tagInput, message: '标签名称不能重复' };
      tagNames.add(tagName);
    }
  }

  for (const kind of ['domain', 'author']) {
    const host = $(kind + '-editor-list');
    const names = new Set();
    const originals = new Set();
    const rows = Array.from(host?.querySelectorAll('.tle-row') || []);
    for (const row of rows) {
      const input = row.querySelector('.tle-input');
      const name = (input?.value || '').trim();
      const original = (input?.dataset.original || row.dataset.name || '').trim();
      if (!name) return { input, message: '名称不能为空' };
      if (names.has(name)) return { input, message: `${kind === 'domain' ? '专业领域' : '作者'}名称不能重复` };
      names.add(name);
      originals.add(original);
    }
    for (const row of rows) {
      const input = row.querySelector('.tle-input');
      const name = (input?.value || '').trim();
      const original = (input?.dataset.original || row.dataset.name || '').trim();
      if (name !== original && originals.has(name)) {
        return { input, message: '不能直接改为其他现有名称，请先分步修改' };
      }
    }
  }
  return null;
}

function captureTagEditorDraft() {
  const modal = $('tag-list-editor-modal');
  if (!modal || modal.style.display !== 'flex') return null;
  return {
    categories: Array.from(modal.querySelectorAll('.tag-editor-category')).map(category => ({
      id: Number(category.dataset.catId),
      name: category.querySelector('.tag-editor-cat-input')?.value || '',
      tags: Array.from(category.querySelectorAll('.tag-editor-tag-row')).map(row => ({
        id: Number(row.dataset.tagId),
        name: row.querySelector('.tag-editor-tag-input')?.value || '',
      })),
    })),
    facets: Object.fromEntries(['domain', 'author'].map(kind => [kind,
      Array.from(modal.querySelectorAll(`#${kind}-editor-list .tle-row`)).map(row => ({
        original: row.querySelector('.tle-input')?.dataset.original || row.dataset.name || '',
        name: row.querySelector('.tle-input')?.value || '',
      }))
    ])),
  };
}

function restoreTagEditorDraft(draft) {
  if (!draft) return;
  const categoryHost = $('tag-list-editor-list');
  if (categoryHost) {
    const currentCategories = Array.from(categoryHost.querySelectorAll('.tag-editor-category'));
    const categoryById = new Map(currentCategories.map(category => [Number(category.dataset.catId), category]));
    for (const savedCategory of draft.categories) {
      const category = categoryById.get(savedCategory.id);
      if (!category) continue;
      const categoryInput = category.querySelector('.tag-editor-cat-input');
      if (categoryInput) categoryInput.value = savedCategory.name;
      const tagHost = category.querySelector('.tag-editor-tags');
      if (!tagHost) continue;
      const currentTags = Array.from(tagHost.querySelectorAll('.tag-editor-tag-row'));
      const tagById = new Map(currentTags.map(row => [Number(row.dataset.tagId), row]));
      for (const savedTag of savedCategory.tags) {
        const row = tagById.get(savedTag.id);
        if (!row) continue;
        const input = row.querySelector('.tag-editor-tag-input');
        if (input) input.value = savedTag.name;
        tagHost.appendChild(row);
      }
      currentTags.filter(row => !savedCategory.tags.some(tag => tag.id === Number(row.dataset.tagId)))
        .forEach(row => tagHost.appendChild(row));
      categoryHost.appendChild(category);
    }
    currentCategories.filter(category => !draft.categories.some(item => item.id === Number(category.dataset.catId)))
      .forEach(category => categoryHost.appendChild(category));
  }

  for (const kind of ['domain', 'author']) {
    const host = $(`${kind}-editor-list`);
    if (!host) continue;
    const pending = new Set(_pendingFacetDeletes
      .filter(op => op.kind === kind)
      .map(op => op.original || op.name));
    const currentRows = Array.from(host.querySelectorAll('.tle-row'));
    const rowByOriginal = new Map(currentRows.map(row => [
      row.querySelector('.tle-input')?.dataset.original || row.dataset.name || '', row
    ]));
    for (const savedRow of draft.facets?.[kind] || []) {
      const row = rowByOriginal.get(savedRow.original);
      if (!row || pending.has(savedRow.original)) continue;
      const input = row.querySelector('.tle-input');
      if (input) input.value = savedRow.name;
      host.appendChild(row);
    }
    currentRows.filter(row => {
      const original = row.querySelector('.tle-input')?.dataset.original || row.dataset.name || '';
      return !draft.facets?.[kind]?.some(item => item.original === original) && !pending.has(original);
    }).forEach(row => host.appendChild(row));
    currentRows.filter(row => pending.has(row.querySelector('.tle-input')?.dataset.original || row.dataset.name || ''))
      .forEach(row => row.remove());
  }
}

async function saveTagListEditor() {
  const modal = $('tag-list-editor-modal');
  if (!modal) return;
  if (_tagListEditorSaving) return;
  const validation = validateTagListEditor(modal);
  if (validation) {
    if (validation.input) validation.input.focus();
    showToast(validation.message, 'warning');
    return;
  }
  _tagListEditorSaving = true;
  const saveButton = modal.querySelector('.tle-foot-actions .btn-primary');
  if (saveButton) saveButton.disabled = true;
  try {
    const payload = buildTagEditorSavePayload(modal);
    await apiFetch('/api/tag-editor/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    for (const kind of ['domain', 'author']) {
      localStorage.setItem(kind === 'domain' ? 'domainOrder' : 'authorOrder',
        JSON.stringify(payload.facets[kind].order));
    }
    applyTagEditorFacetChanges(payload);
    for (const category of payload.categories) {
      const currentCategory = _tagCategoriesCache.find(item => item.id === category.id);
      if (currentCategory && state.customCategory === category.id && !state.customTag) {
        currentCategory.name = category.name;
        $('page-title').textContent = category.name;
      }
      for (const tag of category.tags) {
        const currentTag = _tagGroupsCache.find(item => item.id === tag.id);
        if (currentTag && state.customTag === currentTag.name) {
          state.customTag = tag.name;
          $('page-title').textContent = tag.name;
        }
      }
    }
    await loadTagGroups();
    await loadDomains();
    await loadAuthors();
    renderTagListEditor();
    showToast('标签与分类已保存');
    closeTagListEditorModal();
  } catch (e) {
    showToast(e.message || '保存失败', 'error');
  } finally {
    _tagListEditorSaving = false;
    if (saveButton) saveButton.disabled = false;
  }
}

/* ── 从 data-* 属性读取参数，再调用实际业务函数 ── */
function _renameTagBtn(btn) {
  const item = btn.closest('.tag-item');
  openRenameTagModal(parseInt(btn.dataset.tagId), item.dataset.tagName, parseInt(btn.dataset.catId));
}
function _deleteTagBtn(btn) {
  const item = btn.closest('.tag-item');
  openDeleteTagModal(parseInt(btn.dataset.tagId), item.dataset.tagName, parseInt(btn.dataset.tagCount));
}
function _deleteCategoryBtn(btn) {
  const cat = btn.closest('.tag-category');
  openDeleteCategoryModal(parseInt(cat.dataset.catId), cat.dataset.catName, parseInt(btn.dataset.catCount));
}

/* ════════════════════════════════════════════
   二级目录：折叠 / 展开
════════════════════════════════════════════ */
function toggleCatCollapse(catId, e) {
  if (e) e.stopPropagation();
  // 默认收起；仅显式写入 false 时保持展开，方便触屏设备点击使用。
  _catCollapsed[catId] = _catCollapsed[catId] !== false ? false : true;
  localStorage.setItem('legal_kb_cat_collapsed', JSON.stringify(_catCollapsed));
  // 只更新 DOM，不重新请求数据
  const catEl = document.querySelector(`.tag-category[data-cat-id="${catId}"]`);
  if (!catEl) return;
  const isNowCollapsed = !!_catCollapsed[catId];
  catEl.classList.toggle('collapsed', isNowCollapsed);
  const btn = catEl.querySelector('.cat-collapse-btn');
  if (btn) {
    btn.title = isNowCollapsed ? '展开' : '折叠';
  }
}

/* ════════════════════════════════════════════
   二级目录：拖动排序
════════════════════════════════════════════ */
function onCatDragHandleDown(event) {
  // 仅标记是从句柄发起的拖动
  const catEl = event.target.closest('.tag-category');
  if (catEl) catEl.setAttribute('data-drag-handle', '1');
}

function onCatDragStart(event) {
  const catEl = event.currentTarget;

  // 如果拖拽源头来自三级标签（.tag-item 或其内部），不干涉，让 initTagItemDrag 处理
  if (event.target.closest && event.target.closest('.tag-item')) {
    return;
  }

  // 只允许从拖动句柄触发目录排序
  if (!catEl.getAttribute('data-drag-handle') && event.target.className !== 'cat-drag-handle') {
    // 非句柄拖拽（如拖住目录名），阻止浏览器默认拖拽行为，但不阻止冒泡
    event.preventDefault();
    return;
  }
  catEl.removeAttribute('data-drag-handle');
  _catDragSrcId = parseInt(catEl.dataset.catId);
  _catDragSrcEl = catEl;
  catEl.classList.add('cat-dragging');
  event.dataTransfer.effectAllowed = 'move';
  event.dataTransfer.setData('text/plain', _catDragSrcId);
  // 延迟设置半透明，避免拖影也半透明
  setTimeout(() => catEl.classList.add('cat-dragging-active'), 0);
}

function onCatDragOver(event) {
  // 三级标签拖拽中：允许 drop 到二级目录（折叠时也支持）
  if (_tgDragSrc && !window._articleDragId) {
    event.preventDefault();
    // 不 stopPropagation，让事件继续传播到子元素的 drop-zone
    event.dataTransfer.dropEffect = 'move';
    const target = event.currentTarget;
    // 高亮目标目录头部，给用户视觉反馈
    document.querySelectorAll('.tag-category').forEach(el => el.classList.remove('cat-tg-drag-over'));
    target.classList.add('cat-tg-drag-over');
    return;
  }
  if (!_catDragSrcId || window._articleDragId) return;
  event.preventDefault();
  event.stopPropagation();
  event.dataTransfer.dropEffect = 'move';
  const target = event.currentTarget;
  if (target === _catDragSrcEl) return;
  // 清除其他高亮
  document.querySelectorAll('.tag-category').forEach(el => el.classList.remove('cat-drag-over'));
  target.classList.add('cat-drag-over');
}

function onCatDragLeave(event) {
  // 三级标签拖拽：清除目录高亮
  if (_tgDragSrc) {
    const target = event.currentTarget;
    if (!target.contains(event.relatedTarget)) {
      target.classList.remove('cat-tg-drag-over');
    }
    return;
  }
  if (!_catDragSrcId) return;
  const target = event.currentTarget;
  if (!target.contains(event.relatedTarget)) {
    target.classList.remove('cat-drag-over');
  }
}

function onCatDrop(event) {
  // 三级标签拖拽：将标签移入该二级目录
  if (_tgDragSrc && !window._articleDragId) {
    event.preventDefault();
    event.stopPropagation();
    document.querySelectorAll('.tag-category').forEach(el => el.classList.remove('cat-tg-drag-over'));
    const target = event.currentTarget;
    const targetCatId = parseInt(target.dataset.catId);
    const srcCatId = _tgDragSrcCatId;
    if (srcCatId === targetCatId) return;  // 同目录无需移动
    const tagId = parseInt(_tgDragSrc.dataset.tagId);
    const dragSrc = _tgDragSrc;
    _tgDragSrc = null;
    _tgDragSrcCatId = null;
    apiFetch(`/api/tag-groups/${tagId}/move`, {
      method: 'PUT',
      body: JSON.stringify({ category_id: targetCatId }),
      headers: { 'Content-Type': 'application/json' }
    }).then(() => loadTagGroups()).catch(e => alert(e.message || '移动标签失败'));
    return;
  }

  event.preventDefault();
  event.stopPropagation();
  document.querySelectorAll('.tag-category').forEach(el => el.classList.remove('cat-drag-over'));
  if (!_catDragSrcId) return;
  const target = event.currentTarget;
  const targetId = parseInt(target.dataset.catId);
  if (targetId === _catDragSrcId) return;
  // 在 DOM 中重排
  const container = $('tag-groups-container');
  const allCats = Array.from(container.querySelectorAll(':scope > .tag-category'));
  const srcEl = allCats.find(el => parseInt(el.dataset.catId) === _catDragSrcId);
  const tgtEl = allCats.find(el => parseInt(el.dataset.catId) === targetId);
  if (!srcEl || !tgtEl) return;
  // 插入到目标之前或之后
  const srcIdx = allCats.indexOf(srcEl);
  const tgtIdx = allCats.indexOf(tgtEl);
  if (srcIdx < tgtIdx) {
    container.insertBefore(srcEl, tgtEl.nextSibling);
  } else {
    container.insertBefore(srcEl, tgtEl);
  }
  // 持久化新顺序到后端
  _saveCatOrder();
}

function onCatDragEnd(event) {
  document.querySelectorAll('.tag-category').forEach(el => {
    el.classList.remove('cat-dragging', 'cat-dragging-active', 'cat-drag-over');
  });
  _catDragSrcId = null;
  _catDragSrcEl = null;
}

async function _saveCatOrder() {
  const container = $('tag-groups-container');
  const ids = Array.from(container.querySelectorAll(':scope > .tag-category'))
    .map(el => parseInt(el.dataset.catId));
  try {
    await apiFetch('/api/tag-categories/reorder', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ids })
    });
    // 同步缓存顺序
    _tagCategoriesCache.sort((a, b) => ids.indexOf(a.id) - ids.indexOf(b.id));
  } catch (e) {
    renderTagGroups(_tagCategoriesCache);
    showToast(e.message || '排序未保存，已恢复原顺序', 'error');
  }
}


/* ════════════════════════════════════════════
   selectCustomCategory：点击二级目录，筛选该目录下所有标签的文章
════════════════════════════════════════════ */
function selectCustomCategory(catId, catName) {
  clearActiveSavedView();
  // 找到该二级目录下所有标签名
  const cat = _tagCategoriesCache.find(c => c.id === catId);
  if (!cat) return;
  const tagNames = (cat.tags || []).map(t => t.name);
  if (tagNames.length === 0) return;

  // 使用 customCategory 状态
  if (state.customCategory === catId) {
    state.customCategory = null;
    state.customCategoryTags = null;
    state.customTag = null;
    state.currentTagGroupId = null;
    state.domain = null;
    state.subcategoryId = null;
    state.author = null;
    $('page-title').textContent = '全部知识';
  } else {
    state.customCategory = catId;
    state.customCategoryTags = tagNames;  // 该目录下所有标签名
    state.customTag = null;
    state.currentTagGroupId = null;
    state.domain = null;
    state.subcategoryId = null;
    state.author = null;
    $('page-title').textContent = catName;
  }
  state.view = 'all';
  state.page = 1;
  document.querySelectorAll('.nav-item').forEach(e => e.classList.remove('active'));
  document.querySelectorAll('#domain-list .domain-item').forEach(e => e.classList.remove('active'));
  document.querySelectorAll('#author-list .domain-item').forEach(e => e.classList.remove('active'));
  document.querySelectorAll('.tag-category').forEach(el => {
    el.classList.toggle('active', parseInt(el.dataset.catId) === state.customCategory);
  });
  document.querySelectorAll('.tag-item').forEach(el => el.classList.remove('active'));
  state.sortMode = loadSortModePreference();
  loadArticles();
}

/* ════════════════════════════════════════════
   二级目录 CRUD 弹窗
════════════════════════════════════════════ */
function openCreateCategoryModal() {
  _tagGroupOp = { mode: 'create-cat' };
  $('tag-group-name-modal-title').textContent = '新建标签组';
  $('tag-group-name-input').value = '';
  $('tag-group-name-modal').style.display = 'flex';
  setTimeout(() => $('tag-group-name-input').focus(), 100);
}

function openRenameCategoryModal(id, name) {
  _tagGroupOp = { mode: 'rename-cat', id, oldName: name };
  $('tag-group-name-modal-title').textContent = '重命名标签组';
  $('tag-group-name-input').value = name;
  $('tag-group-name-modal').style.display = 'flex';
  setTimeout(() => { const inp = $('tag-group-name-input'); inp.focus(); inp.select(); }, 100);
}

// 兼容旧侧边栏"+"按钮调用
function openCreateTagGroupModal() {
  openCreateCategoryModal();
}

/* ════════════════════════════════════════════
   三级标签 CRUD 弹窗
════════════════════════════════════════════ */
function openCreateTagModal(catId) {
  _tagGroupOp = { mode: 'create-tag', catId };
  $('tag-group-name-modal-title').textContent = '新建标签';
  $('tag-group-name-input').value = '';
  $('tag-group-name-modal').style.display = 'flex';
  setTimeout(() => $('tag-group-name-input').focus(), 100);
}

function openRenameTagModal(id, name, catId) {
  _tagGroupOp = { mode: 'rename-tag', id, oldName: name, catId };
  $('tag-group-name-modal-title').textContent = '重命名标签';
  $('tag-group-name-input').value = name;
  $('tag-group-name-modal').style.display = 'flex';
  setTimeout(() => { const inp = $('tag-group-name-input'); inp.focus(); inp.select(); }, 100);
}

function closeTagGroupNameModal() {
  $('tag-group-name-modal').style.display = 'none';
  _tagGroupOp = null;
}

async function confirmTagGroupName() {
  const name = $('tag-group-name-input').value.trim();
  if (!name) { $('tag-group-name-input').focus(); return; }
  const op = _tagGroupOp;
  const editorDraft = captureTagEditorDraft();
  closeTagGroupNameModal();
  if (!op) return;
  try {
    if (op.mode === 'create-cat') {
      await apiFetch('/api/tag-categories', { method: 'POST', body: JSON.stringify({ name }), headers: { 'Content-Type': 'application/json' } });
    } else if (op.mode === 'rename-cat') {
      await apiFetch(`/api/tag-categories/${op.id}/rename`, { method: 'PUT', body: JSON.stringify({ name }), headers: { 'Content-Type': 'application/json' } });
    } else if (op.mode === 'create-tag') {
      await apiFetch('/api/tag-groups', { method: 'POST', body: JSON.stringify({ name, category_id: op.catId }), headers: { 'Content-Type': 'application/json' } });
    } else if (op.mode === 'rename-tag') {
      await apiFetch(`/api/tag-groups/${op.id}/rename`, { method: 'PUT', body: JSON.stringify({ name }), headers: { 'Content-Type': 'application/json' } });
      if (state.customTag === op.oldName) {
        state.customTag = name;
        $('page-title').textContent = name;
      }
    }
    await loadTagGroups();
    if ($('tag-list-editor-modal') && $('tag-list-editor-modal').style.display === 'flex') {
      renderTagListEditor();
      if (editorDraft) {
        if (op.mode === 'rename-cat') {
          const category = editorDraft.categories.find(item => item.id === Number(op.id));
          if (category) category.name = name;
        } else if (op.mode === 'rename-tag') {
          const category = editorDraft.categories.find(item => item.id === Number(op.catId));
          const tag = category?.tags.find(item => item.id === Number(op.id));
          if (tag) tag.name = name;
        }
        restoreTagEditorDraft(editorDraft);
      }
    }
  } catch (e) {
    alert(e.message || '操作失败');
  }
}

/* ════════════════════════════════════════════
   删除弹窗（二级目录 & 三级标签 共用一个 modal）
════════════════════════════════════════════ */
let _deleteTagGroupId = null;  // 兼容旧代码命名（实际是三级标签 id）
let _deleteCatId = null;
let _deleteTagName = null;
let _deleteTagCount = 0;

function openDeleteTagModal(id, name, count) {
  _deleteTagGroupId = id;
  _deleteCatId = null;
  _deleteTagName = name;
  _deleteTagCount = count;
  const warn = $('delete-tag-group-warning');
  const title = $('delete-tag-group-title');
  const optionsDiv = $('delete-tag-options');
  const hint = $('delete-tag-group-hint');
  
  title.textContent = '删除标签';
  warn.textContent = `您正在删除标签「${name}」，该标签下共有 ${count} 篇文章。`;
  optionsDiv.style.display = 'block';
  hint.style.display = 'none';
  
  // 默认选中"仅删除标签"
  const radios = document.querySelectorAll('input[name="deleteTagMode"]');
  radios.forEach(r => r.checked = (r.value === 'purge'));
  
  $('delete-tag-group-modal').style.display = 'flex';
}

function openDeleteCategoryModal(id, name, count) {
  _deleteCatId = id;
  _deleteTagGroupId = null;
  _deleteTagName = null;
  const warn = $('delete-tag-group-warning');
  const title = $('delete-tag-group-title');
  const optionsDiv = $('delete-tag-options');
  const hint = $('delete-tag-group-hint');
  
  title.textContent = '删除标签组';
  warn.textContent = `您正在删除标签组「${name}」及其下所有标签，共涉及 ${count} 篇文章。`;
  optionsDiv.style.display = 'none';
  hint.style.display = 'block';
  hint.textContent = '⚠️ 删除后，该标签组内所有文章将失去这些标签，操作不可撤销。';
  
  $('delete-tag-group-modal').style.display = 'flex';
}

// 兼容旧代码调用（三级标签删除）
function openDeleteTagGroupModal(id, name, count) {
  openDeleteTagModal(id, name, count);
}

function closeDeleteTagGroupModal() {
  $('delete-tag-group-modal').style.display = 'none';
  _deleteTagGroupId = null;
  _deleteCatId = null;
  _deleteTagName = null;
  _deleteTagCount = 0;
}

async function confirmDeleteTagGroup() {
  const tagId = _deleteTagGroupId;
  const catId = _deleteCatId;
  const editorDraft = captureTagEditorDraft();
  
  // 获取删除模式（仅对三级标签有效）
  let deleteMode = 'full';
  if (tagId) {
    const selectedRadio = document.querySelector('input[name="deleteTagMode"]:checked');
    deleteMode = selectedRadio ? selectedRadio.value : 'purge';
  }
  
  closeDeleteTagGroupModal();
  
  try {
    if (catId) {
      // 删除二级目录
      await apiFetch(`/api/tag-categories/${catId}`, { method: 'DELETE' });
      if (state.customCategory === catId) {
        state.customCategory = null;
        state.customCategoryTags = null;
        state.customTag = null;
        state.currentTagGroupId = null;
        $('page-title').textContent = '全部知识';
        loadArticles();
      }
    } else if (tagId) {
      // 删除三级标签
      const deleted = _tagGroupsCache.find(g => g.id === tagId);
      
      if (deleteMode === 'purge') {
        // 仅删除标签（不从文章中移除）
        await apiFetch(`/api/tag-groups/${tagId}/purge`, { method: 'DELETE' });
      } else {
        // 彻底删除（同时从文章中移除）
        await apiFetch(`/api/tag-groups/${tagId}`, { method: 'DELETE' });
      }
      
      if (deleted && state.customTag === deleted.name) {
        state.customTag = null;
        state.currentTagGroupId = null;
        $('page-title').textContent = '全部知识';
        loadArticles();
      }
    }
    await loadTagGroups();
    if ($('tag-list-editor-modal') && $('tag-list-editor-modal').style.display === 'flex') {
      renderTagListEditor();
      restoreTagEditorDraft(editorDraft);
    }
  } catch (e) {
    alert(e.message || '删除失败');
  }
}

/* ════════════════════════════════════════════
   三级标签拖拽（含跨二级目录移动）
════════════════════════════════════════════ */
function onTagItemDragHandleDown(event, tagId, catId) {
  event.stopPropagation();
  const item = event.target.closest('.tag-item');
  if (item) {
    item.setAttribute('draggable', 'true');
    _tgDragSrc = item;
    _tgDragSrcCatId = catId;
  }
}

function initTagItemDrag(container) {
  if (container.dataset.tagDragBound === '1') return;
  container.dataset.tagDragBound = '1';

  container.addEventListener('dragstart', e => {
    // 只处理 tag-item 的拖拽
    const item = e.target.closest('.tag-item');
    if (!item || item.getAttribute('draggable') !== 'true') return;
    _tgDragSrc = item;
    _tgDragSrcCatId = parseInt(item.dataset.catId);
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', `tag:${item.dataset.tagId}`);
    setTimeout(() => {
      item.classList.add('tg-dragging');
      document.body.classList.add('tag-dragging');  // 展示所有放置区
    }, 0);
  });

  container.addEventListener('dragend', e => {
    const item = e.target.closest('.tag-item');
    if (item) {
      item.classList.remove('tg-dragging');
      item.removeAttribute('draggable');
    }
    document.body.classList.remove('tag-dragging');
    container.querySelectorAll('.tag-item').forEach(el => el.classList.remove('tg-drag-over'));
    container.querySelectorAll('.tag-drop-zone').forEach(el => el.classList.remove('tg-drop-zone-active'));
    document.querySelectorAll('.tag-category').forEach(el => el.classList.remove('cat-tg-drag-over'));
    _tgDragSrc = null;
    _tgDragSrcCatId = null;
  });
}

function onTagItemDragOver(event, tagId, catId) {
  if (window._articleDragId) {
    event.preventDefault();
    event.stopPropagation();
    event.dataTransfer.dropEffect = 'copy';
    return;
  }
  if (!_tgDragSrc || window._articleDragId) return;
  event.preventDefault();
  event.stopPropagation();
  // 清除其他高亮
  document.querySelectorAll('.tag-item').forEach(el => el.classList.remove('tg-drag-over'));
  const item = event.target.closest('.tag-item');
  if (item && item !== _tgDragSrc) item.classList.add('tg-drag-over');
}

async function onTagItemDrop(event, targetTagId, targetCatId) {
  event.preventDefault();
  event.stopPropagation();

  if (window._articleDragId) {
    onTagGroupDrop(event, targetTagId);
    return;
  }

  if (!_tgDragSrc || window._articleDragId) return;

  const sourceItem = _tgDragSrc;
  const sourceTagId = parseInt(sourceItem.dataset.tagId);
  const sourceCatId = _tgDragSrcCatId || parseInt(sourceItem.dataset.catId);
  const targetItem = event.target.closest('.tag-item');
  const targetList = targetItem ? targetItem.closest('.tag-items-list') : null;

  document.querySelectorAll('.tag-item').forEach(el => el.classList.remove('tg-drag-over'));

  if (!targetItem || !targetList || sourceTagId === targetTagId) return;

  const targetRect = targetItem.getBoundingClientRect();
  const insertAfter = event.clientY >= targetRect.top + targetRect.height / 2;
  if (insertAfter) {
    targetList.insertBefore(sourceItem, targetItem.nextSibling);
  } else {
    targetList.insertBefore(sourceItem, targetItem);
  }
  sourceItem.dataset.catId = String(targetCatId);

  try {
    if (sourceCatId !== targetCatId) {
      await apiFetch(`/api/tag-groups/${sourceTagId}/move`, {
        method: 'PUT',
        body: JSON.stringify({ category_id: targetCatId }),
        headers: { 'Content-Type': 'application/json' }
      });
      await _saveTagOrderForCategory(sourceCatId);
    }
    await _saveTagOrderForCategory(targetCatId);
    await loadTagGroups();
  } catch (e) {
    alert(e.message || '保存标签顺序失败');
    await loadTagGroups();
  } finally {
    _tgDragSrc = null;
    _tgDragSrcCatId = null;
  }
}

async function _saveTagOrderForCategory(catId) {
  const list = document.querySelector(`.tag-items-list[data-cat-id="${catId}"]`);
  if (!list) return;
  const ids = Array.from(list.querySelectorAll(':scope > .tag-item'))
    .map(el => parseInt(el.dataset.tagId))
    .filter(Number.isFinite);
  if (!ids.length) return;
  await apiFetch('/api/tag-groups/reorder', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ids })
  });
}

function onTagDropZoneDragOver(event, catId) {
  if (!_tgDragSrc || window._articleDragId) return;
  event.preventDefault();
  event.stopPropagation();
  document.querySelectorAll('.tag-drop-zone').forEach(el => el.classList.remove('tg-drop-zone-active'));
  event.currentTarget.classList.add('tg-drop-zone-active');
}

async function onTagDropZoneDrop(event, targetCatId) {
  event.preventDefault();
  event.stopPropagation();
  document.querySelectorAll('.tag-drop-zone').forEach(el => el.classList.remove('tg-drop-zone-active'));
  if (!_tgDragSrc) return;
  const tagId = parseInt(_tgDragSrc.dataset.tagId);
  const srcCatId = _tgDragSrcCatId;
  if (srcCatId === targetCatId) return;  // 同目录无需移动
  try {
    await apiFetch(`/api/tag-groups/${tagId}/move`, {
      method: 'PUT',
      body: JSON.stringify({ category_id: targetCatId }),
      headers: { 'Content-Type': 'application/json' }
    });
    await loadTagGroups();
  } catch (e) {
    alert(e.message || '移动标签失败');
  }
  _tgDragSrc = null;
  _tgDragSrcCatId = null;
}

// ── 将文章拖入三级标签（文章卡片拖拽到侧边栏标签） ──
function onTagGroupDragOver(event, groupId) {
  if (window._articleDragId) event.preventDefault();
}

function onTagGroupDrop(event, groupId) {
  event.preventDefault();
  event.stopPropagation();
  const articleId = window._articleDragId;
  if (!articleId) return;
  apiFetch(`/api/tag-groups/${groupId}/add-article/${articleId}`, { method: 'POST' }).then(() => {
    loadTagGroups();
    loadArticles();
    window._articleDragId = null;
  }).catch(error => { window._articleDragId = null; showToast(error.message || '添加标签失败', 'error'); });
}

// 已有 loadCustomTags 的引用需要重定向到 loadTagGroups
async function loadCustomTags() {
  return loadTagGroups();
}

/* ════════════════════════════════════════════
   AI增强 — 二级目录范围
════════════════════════════════════════════ */
function openCategoryAskPanel(catId, catName) {
  if (!catId) return;
  askContext = { type: 'category', catId, catName };
  openAskPanel();
}

/* ════════════════════════════════════════════
   AI增强 — 专业领域范围
════════════════════════════════════════════ */
function openDomainAskPanel(domain) {
  if (!domain) return;
  askContext = { type: 'domain', domain };
  openAskPanel();
}

/* ════════════════════════════════════════════
   AI增强 — 作者范围
════════════════════════════════════════════ */
function openAuthorAskPanel(author) {
  if (!author) return;
  askContext = { type: 'author', author };
  openAskPanel();
}

/* ════════════════════════════════════════════
   AI增强 — 一级目录（全库某分类）范围
════════════════════════════════════════════ */
function openSectionAskPanel(sectionType) {
  // sectionType: 'allDomain'（全部专业领域）| 'allAuthor' | 'allCustomLib'
  askContext = { type: 'section', section: sectionType };
  openAskPanel();
}
