/* One directory state model for browsing, search and management. Legacy entries
 * below are adapters so existing article and settings consumers keep working. */
const directoryRoots = ['laws', 'domain', 'customLib', 'author'];
const directoryState = (() => {
  const saved = readJsonStore('legal_kb_directory_state_v1', {});
  return {
    mode: saved?.mode === 'click' ? 'click' : 'hover',
    expanded: new Set(
      Array.isArray(saved?.expanded)
        ? saved.expanded.filter((x) => typeof x === 'string' &&
            !(saved?.mode !== 'click' && /^(laws|domain|customLib):/.test(x)))
        : []
    ),
    hoverOpen: new Set(),
    query: '',
    searchCollapsed: new Set(),
    timers: new Map(),
    managerTab: 'domain',
    folded: new Set(),
    lawExpansionOverrides: new Set(),
    lawQuery: '',
    busy: false,
    editor: null,
    drag: null
  };
})();
function persistDirectoryState() {
  writeJsonStore('legal_kb_directory_state_v1', {
    mode: directoryState.mode,
    expanded: [...directoryState.expanded]
  });
}
function clearDirectoryTimers() {
  directoryState.timers.forEach(clearTimeout);
  directoryState.timers.clear();
}
function directoryPathOpen(key, hit = false) {
  return directoryState.query
    ? hit && !directoryState.searchCollapsed.has(key)
    : directoryState.expanded.has(key) || directoryState.hoverOpen.has(key);
}
function setDirectoryExpansionMode(mode) {
  clearDirectoryTimers();
  directoryState.hoverOpen.clear();
  directoryState.mode = mode === 'click' ? 'click' : 'hover';
  if (directoryState.mode === 'click') {
    const roots = directoryRoots.filter((key) =>
      directoryState.expanded.has(key)
    );
    roots.slice(1).forEach((key) => directoryState.expanded.delete(key));
  }
  persistDirectoryState();
  refreshKnowledgeDirectory();
}
function toggleDirectoryPath(key, force) {
  // A rail shortcut must be able to reveal a root excluded by the last search.
  if (force && directoryState.query && directoryRoots.includes(key) && $('nav-sec-' + key).hidden) {
    $('directory-search').value = '';
    directoryState.query = '';
    directoryState.searchCollapsed.clear();
  }
  setDirectoryPathOpen(key, force ?? !directoryPathOpen(key, true));
  refreshKnowledgeDirectory();
}
function setDirectoryPathOpen(key, open) {
  clearDirectoryTimers();
  directoryState.hoverOpen.delete(key);
  if (directoryState.query) {
    if (open) directoryState.searchCollapsed.delete(key);
    else directoryState.searchCollapsed.add(key);
    return;
  }
  if (open && directoryState.mode === 'click' && directoryRoots.includes(key))
    directoryRoots
      .filter((x) => x !== key)
      .forEach((x) => directoryState.expanded.delete(x));
  if (open) directoryState.expanded.add(key);
  else directoryState.expanded.delete(key);
  persistDirectoryState();
}
function bindDirectoryHover(element, key) {
  element.addEventListener('pointerenter', (event) => {
    if (directoryState.mode !== 'hover' || event.pointerType !== 'mouse' || directoryState.query)
      return;
    clearTimeout(directoryState.timers.get(key));
    directoryState.timers.set(
      key,
      setTimeout(() => {
        directoryState.timers.delete(key);
        if (directoryPathOpen(key) || !element.getClientRects().length) return;
        directoryState.expanded.add(key);
        persistDirectoryState();
        refreshKnowledgeDirectory();
      }, 240)
    );
  });
  element.addEventListener('pointerleave', (event) => {
    if (directoryState.mode !== 'hover' || event.pointerType !== 'mouse' || directoryState.query)
      return;
    clearTimeout(directoryState.timers.get(key));
    directoryState.timers.set(
      key,
      setTimeout(() => {
        directoryState.timers.delete(key);
        if (directoryState.keyboardFocus && element.contains(document.activeElement)) return;
        directoryState.expanded.delete(key);
        [...directoryState.hoverOpen]
          .filter((childKey) => childKey.startsWith(`${key}:`))
          .forEach((childKey) => directoryState.hoverOpen.delete(childKey));
        persistDirectoryState();
        refreshKnowledgeDirectory();
      }, 280)
    );
  });
}
function bindDirectoryChild(group, row, content, arrow, key) {
  let openTimer = null;
  let closeTimer = null;
  let latestPoint = null;
  const eligible = (event) => directoryState.mode === 'hover' &&
    !directoryState.query && event.pointerType === 'mouse';
  const render = (open) => {
    content.hidden = !open;
    arrow.setAttribute('aria-expanded', String(open));
  };
  const show = (open) => {
    directoryState.hoverOpen[open ? 'add' : 'delete'](key);
    render(directoryPathOpen(key));
  };
  arrow.onclick = () => {
    // Replacing the row under a stationary pointer would trigger hover again.
    clearTimeout(openTimer);
    clearTimeout(closeTimer);
    const open = content.hidden;
    setDirectoryPathOpen(key, open);
    render(open);
  };
  row.addEventListener('pointerenter', (event) => {
    if (!eligible(event)) return;
    clearTimeout(closeTimer);
    if (!content.hidden) return;
    latestPoint = { x: event.clientX, y: event.clientY };
    const sample = () => {
      const previous = latestPoint;
      openTimer = setTimeout(() => {
        // A click can rebuild the tree while the hover delay is pending.
        if (!row.isConnected || !row.getClientRects().length) return;
        const distance = Math.hypot(latestPoint.x - previous.x, latestPoint.y - previous.y);
        if (distance > 6) return sample();
        // Only one sibling submenu follows the pointer at a time.
        group.parentElement.querySelectorAll(':scope > .directory-node').forEach((sibling) => {
          if (sibling === group) return;
          const siblingKey = sibling.dataset.directoryKey;
          if (!siblingKey || !directoryState.hoverOpen.has(siblingKey)) return;
          directoryState.hoverOpen.delete(siblingKey);
          sibling.querySelector(':scope > .directory-children').hidden = true;
          sibling.querySelector(':scope > .directory-row .directory-arrow').setAttribute('aria-expanded', 'false');
        });
        show(true);
        openTimer = null;
      }, 90);
    };
    sample();
  });
  row.addEventListener('pointermove', (event) => {
    if (eligible(event)) latestPoint = { x: event.clientX, y: event.clientY };
  });
  row.addEventListener('pointerleave', () => {
    clearTimeout(openTimer);
    openTimer = null;
  });
  group.addEventListener('pointerenter', () => clearTimeout(closeTimer));
  group.addEventListener('pointerleave', (event) => {
    if (!eligible(event)) return;
    clearTimeout(openTimer);
    closeTimer = setTimeout(() => {
      if (group.isConnected) show(false);
    }, 180);
  });
}
// A single overlay escapes the scroll area and the compact sidebar's clipping.
let hideDirectoryNameTip = () => {};
function initDirectoryNameTip(nav) {
  const tip = document.createElement('div');
  tip.id = 'directory-name-tooltip';
  tip.setAttribute('role', 'tooltip');
  // The full text is already the accessible name of the unabridged button.
  tip.setAttribute('aria-hidden', 'true');
  tip.hidden = true;
  document.body.append(tip);
  let owner = null, placement = null;
  function hide() {
    if (!owner) return;
    owner = null;
    tip.hidden = true;
    tip.textContent = '';
  }
  hideDirectoryNameTip = host => {
    if (owner && (!host || host.contains(owner))) hide();
  };
  function clipped(text) {
    if (text.scrollWidth > text.clientWidth + 1 || text.scrollHeight > text.clientHeight + 1) return true;
    // Some WebKit versions expose only the visible height for clamped lines.
    const style = getComputedStyle(text);
    const lines = parseInt(style.webkitLineClamp, 10);
    if (!lines || text.clientHeight < parseFloat(style.lineHeight) * lines - 1) return false;
    const probe = text.cloneNode(true);
    probe.style.cssText = `position:absolute;visibility:hidden;pointer-events:none;display:block;-webkit-line-clamp:unset;width:${text.getBoundingClientRect().width}px`;
    text.after(probe);
    const overflow = probe.offsetHeight > text.clientHeight + 1;
    probe.remove();
    return overflow;
  }
  function show(event) {
    if (event.pointerType === 'touch' || event.buttons) return;
    const label = event.target.closest('.directory-label,.directory-section-heading');
    if (label === owner) return;
    hide();
    const text = label?.querySelector('span');
    if (!text?.clientWidth || !clipped(text)) return;
    owner = label;
    tip.textContent = text.textContent;
    tip.hidden = false;
    const rect = placement = label.getBoundingClientRect();
    const gap = 8, width = tip.offsetWidth, height = tip.offsetHeight;
    let x = rect.right + gap, y = rect.top + (rect.height - height) / 2;
    if (x + width > innerWidth - gap) {
      x = rect.left - width - gap;
      if (x < gap) {
        x = Math.max(gap, Math.min(rect.left, innerWidth - gap - width));
        y = rect.bottom + height + 2 * gap <= innerHeight ? rect.bottom + gap : rect.top - height - gap;
      }
    }
    tip.style.left = `${Math.round(x)}px`;
    tip.style.top = `${Math.round(Math.max(gap, Math.min(y, innerHeight - gap - height)))}px`;
  }
  nav.addEventListener('pointerover', show);
  nav.addEventListener('pointerout', event => {
    if (owner && !owner.contains(event.relatedTarget)) hide();
  });
  nav.addEventListener('focusin', event => {
    if (event.target.matches(':focus-visible')) show(event);
  });
  nav.addEventListener('focusout', hide);
  document.addEventListener('pointerdown', hide, true);
  document.addEventListener('scroll', () => {
    if (!owner) return;
    // Chromium can deliver an already-applied scroll after pointerover.
    // Dismiss only if the row moved since positioning this tooltip.
    const rect = owner.getBoundingClientRect();
    if (rect.top !== placement.top || rect.left !== placement.left) hide();
  }, true);
  window.addEventListener('resize', hide);
  window.addEventListener('blur', hide);
  window.addEventListener('keydown', event => {
    if (owner && event.key === 'Escape') {
      hide();
      event.preventDefault();
      event.stopPropagation();
    }
  }, true);
}

function initKnowledgeDirectory() {
  const nav = $('sidebar-nav');
  if (!nav || nav.dataset.directoryReady) return;
  nav.dataset.directoryReady = 'true';
  initDirectoryNameTip(nav);
  directoryRoots.forEach((key) => bindDirectoryHover($(`nav-sec-${key}`), key));
  $('directory-search').addEventListener('input', (event) => {
    clearDirectoryTimers();
    directoryState.query = event.target.value.trim().toLocaleLowerCase();
    directoryState.searchCollapsed.clear();
    refreshKnowledgeDirectory();
  });
  nav.addEventListener('keydown', () => {
    directoryState.keyboardFocus = true;
  });
  nav.addEventListener('pointerdown', () => {
    directoryState.keyboardFocus = false;
  });
  const empty = document.createElement('p');
  empty.id = 'directory-no-results';
  empty.className = 'directory-empty';
  empty.setAttribute('role', 'status');
  empty.textContent = '未找到匹配目录';
  empty.hidden = true;
  nav.querySelector('.directory-tools').after(empty);
  initDirectoryManager();
  refreshKnowledgeDirectory();
}
function directoryNode(
  name,
  count,
  active,
  select,
  children = [],
  key = '',
  path = '',
  dropId = null
) {
  const query = directoryState.query;
  const selfHit = !query || name.toLocaleLowerCase().includes(query) ||
    (key.startsWith('laws:') && lawDirectoryTitleMatches());
  const matchedChildren = children.filter(
    (child) => !query || selfHit || child.name.toLocaleLowerCase().includes(query)
  );
  if (!selfHit && !matchedChildren.length) return null;
  const group = document.createElement('div');
  group.className = 'directory-node';
  if (key) group.dataset.directoryKey = key;
  const row = document.createElement('div');
  row.className = 'directory-row';
  row.classList.toggle('is-current', active);
  const arrow = document.createElement('button');
  arrow.type = 'button';
  arrow.className = 'directory-arrow';
  arrow.disabled = !children.length;
  const open = directoryPathOpen(key, !!query && matchedChildren.length > 0);
  if (arrow.disabled) {
    arrow.setAttribute('aria-hidden', 'true');
  } else {
    arrow.dataset.directoryFocus = `arrow:${path}/${name}`;
    arrow.setAttribute('aria-expanded', String(open));
    arrow.setAttribute('aria-label', `${name}子目录`);
  }
  row.append(arrow);
  const label = document.createElement('button');
  label.type = 'button';
  label.className = 'directory-label';
  label.classList.toggle('active', active);
  label.setAttribute('aria-current', active ? 'true' : 'false');
  label.dataset.directoryFocus = `label:${path}/${name}`;
  const text = document.createElement('span');
  text.textContent = name;
  label.append(text);
  if (count !== null) {
    const badge = document.createElement('small');
    badge.textContent = Number(count) || 0;
    label.append(badge);
  }
  label.onclick = select;
  row.append(label);
  group.append(row);
  if (dropId) {
    label.ondragover = (event) => {
      onTagItemDragOver(event, dropId, null);
      if (window._articleDragId) label.classList.add('drop-target');
    };
    label.ondragleave = () => label.classList.remove('drop-target');
    label.ondrop = (event) => {
      label.classList.remove('drop-target');
      onTagItemDrop(event, dropId);
    };
  }
  if (children.length) {
    const content = document.createElement('div');
    content.className = 'directory-children';
    content.id = `directory-branch-${key.replace(':', '-')}`;
    arrow.setAttribute('aria-controls', content.id);
    content.hidden = !open;
    const visible = key.startsWith('laws:') ? matchedChildren.slice(0, 12) : matchedChildren;
    visible.forEach((child) => {
      const node = directoryNode(
        child.name,
        child.count,
        child.active,
        child.select,
        [],
        '',
        name,
        child.dropId
      );
      // A parent name hit includes all descendants.
      if (node) content.append(node);
      else if (selfHit) {
        const previous = directoryState.query;
        directoryState.query = '';
        const all = directoryNode(
          child.name,
          child.count,
          child.active,
          child.select,
          [],
          '',
          name,
          child.dropId
        );
        directoryState.query = previous;
        content.append(all);
      }
    });
    if (visible.length < matchedChildren.length) {
      const more = document.createElement('button');
      more.type = 'button';
      more.className = 'directory-label law-directory-more';
      more.textContent = `查看本类全部 ${count} 部`;
      more.onclick = select;
      content.append(more);
    }
    group.append(content);
    if (key) bindDirectoryChild(group, row, content, arrow, key);
  }
  return group;
}
function paintDirectory(host, nodes, emptyMessage = '') {
  if (!host) return;
  const focus = document.activeElement;
  hideDirectoryNameTip(host);
  const focusedLabel = host.contains(focus) ? focus?.dataset.directoryFocus : null;
  host.replaceChildren(...nodes.filter(Boolean));
  if (!host.children.length) {
    const empty = document.createElement('p');
    empty.className = 'directory-empty';
    empty.textContent = emptyMessage || (directoryState.query ? '无匹配目录' : '暂无目录');
    host.append(empty);
  }
  if (focusedLabel)
    [...host.querySelectorAll('button')]
      .find((button) => button.dataset.directoryFocus === focusedLabel)
      ?.focus({ preventScroll: true });
}
renderDomains = function (domains) {
  $('domain-directory-count').textContent = domains?.length ?? 0;
  const nodes = _sortedFacetItems(domains || [], 'domain', 'domainOrder').map((root) =>
    directoryNode(
      root.domain,
      root.count,
      state.domain === root.domain && !state.subcategoryId,
      () => selectDomain(root.domain),
      (root.children || []).map((child) => ({
        name: child.name,
        count: child.count,
        active: Number(state.subcategoryId) === child.id,
        select: () => selectSubcategory(child.id, root.domain, child.name)
      })),
      `domain:${root.id}`
    )
  );
  if (_domainPendingCount)
    nodes.unshift(
      directoryNode(
        '待分类',
        _domainPendingCount,
        state.view === 'pending-domains',
        selectPendingDomains
      )
    );
  paintDirectory($('domain-list'), nodes);
  applyDirectorySections();
};
renderAuthors = function (authors) {
  $('author-directory-count').textContent = authors?.length ?? 0;
  paintDirectory(
    $('author-list'),
    _sortedFacetItems(authors || [], 'author', 'authorOrder').map((author) =>
      directoryNode(author.author, author.count, state.author === author.author, () =>
        selectAuthor(author.author)
      )
    )
  );
  applyDirectorySections();
};
renderTagGroups = function (categories) {
  $('customLib-directory-count').textContent = categories?.length ?? 0;
  paintDirectory(
    $('tag-groups-container'),
    (categories || []).map((cat) =>
      directoryNode(
        cat.name,
        cat.count ?? (cat.tags || []).reduce((sum, tag) => sum + (Number(tag.count) || 0), 0),
        state.customCategory === cat.id,
        () => selectCustomCategory(cat.id, cat.name),
        (cat.tags || []).map((tag) => ({
          name: tag.name,
          count: tag.count,
          active: state.currentTagGroupId === tag.id,
          select: () => selectCustomTag(tag.name, tag.id),
          dropId: tag.id
        })),
        `customLib:${cat.id}`
      )
    )
  );
  applyDirectorySections();
};
let lawDirectoryItems = [];
let lawDirectoryVersion = 0;
let lawDirectoryNotice = '';
const LAW_ORDER_CACHE_KEY = 'legal_kb_law_order_v1';
let lawBranchOrder = [];
let lawDefaultOrder = [];
let lawOrderSaving = false;

function acceptLawOrder(data) {
  const order = data?.branch_order, defaults = data?.default_order;
  if (!Array.isArray(order) || !Array.isArray(defaults) || !order.length ||
      order.length !== defaults.length || new Set(order).size !== order.length ||
      !order.every(name => typeof name === 'string' && defaults.includes(name))) return false;
  lawBranchOrder = order;
  lawDefaultOrder = defaults;
  writeJsonStore(LAW_ORDER_CACHE_KEY, order);
  return true;
}

function lawBranchGroups() {
  const groups = new Map(lawBranchOrder.map(name => [name, []]));
  for (const article of lawDirectoryItems) {
    if (!groups.has(article.branch)) groups.set(article.branch, []);
    groups.get(article.branch).push(article);
  }
  return groups;
}

function lawDirectoryTitleMatches() {
  return directoryState.query && '法律法规'.includes(directoryState.query);
}

async function loadLawDirectory(offlineOnly = false) {
  const request = ++lawDirectoryVersion;
  const originalOrder = lawBranchOrder;
  try {
    const data = offlineOnly ? null : await apiFetch('/api/national-laws/directory');
    if (request !== lawDirectoryVersion) return;
    if (Array.isArray(data?.items)) {
      lawDirectoryItems = data.items;
      if (!lawOrderSaving && !acceptLawOrder(data)) {
        // Older servers can still be browsed, but cannot save an order.
        lawDefaultOrder = [];
        lawBranchOrder = [];
      }
      lawDirectoryNotice = '';
    } else {
      useOfflineLawDirectory();
    }
  } catch (error) {
    if (request !== lawDirectoryVersion) return;
    if (articleOfflineSnapshot) useOfflineLawDirectory();
    else lawDirectoryNotice = '法规目录暂时无法刷新';
  }
  renderLawDirectory();
  applyDirectorySections();
  if (directoryState.managerTab === 'laws' && $('domain-classification-modal')?.classList.contains('open')) {
    // A background refresh with the same order must not interrupt a drag.
    if (directoryState.drag?.kind === 'law' && !lawDirectoryNotice &&
        originalOrder.join() === lawBranchOrder.join()) return;
    renderDirectoryManagerExtra();
  }
}

function useOfflineLawDirectory() {
  if (!lawBranchOrder.length) {
    const cached = readJsonStore(LAW_ORDER_CACHE_KEY, []);
    if (Array.isArray(cached)) lawBranchOrder = cached.filter(name => typeof name === 'string');
  }
  lawDirectoryItems = (articleOfflineSnapshot?.articles || [])
    .filter(item => item.law_branch)
    .map(item => ({ id: item.id, title: item.title, branch: item.law_branch }));
  lawDirectoryNotice = '仅显示离线缓存中的法规';
}

function renderLawDirectory() {
  const host = $('law-list');
  const active = state.view === 'laws';
  $('law-directory-count').textContent = lawDirectoryNotice && !lawDirectoryItems.length ? '—' : lawDirectoryItems.length;
  const allSelected = active && state.lawBranch === 'all';
  $('nav-sec-laws').classList.toggle('is-selected', allSelected);
  $('nav-sec-laws').querySelector('.directory-section-heading').setAttribute('aria-current', String(allSelected));
  const nodes = [];
  for (const [branch, articles] of lawBranchGroups()) {
    if (!articles.length) continue;
    const children = articles.map(item => ({
      name: item.title, count: null, active: false,
      select: () => openArticleInTab(item.id, item.title)
    }));
    nodes.push(directoryNode(branch, children.length, active && state.lawBranch === branch,
      () => selectLawBranch(branch), children, `laws:${branch}`));
  }
  paintDirectory(host, nodes, nodes.length ? '' : lawDirectoryNotice || '暂无已收录法规');
  if (nodes.length && lawDirectoryNotice && !directoryState.query) {
    const notice = document.createElement('p');
    notice.className = 'directory-empty';
    notice.textContent = lawDirectoryNotice;
    host.append(notice);
  }
}

function selectLawBranch(branch = 'all') {
  // A saved view can have a temporary scope of its own.
  applySearchScopePreference();
  if (state.view !== 'laws') {
    if (!looksLikeLawQuery(state.q) || !['all', 'title', 'content'].includes(state.searchScope)) {
      clearDirectoryArticleSearch();
      $('search-clear').style.display = 'none';
    }
  }
  hideSearchSuggestions();
  if (!directoryState.query && !directoryPathOpen('laws')) toggleDirectoryPath('laws', true);
  chooseDirectoryFilter({ view: 'laws', lawBranch: branch }, branch === 'all' ? '法律法规' : branch);
  $('tab-content-area').scrollTop = 0;
}

function applyDirectorySections() {
  for (const key of directoryRoots) {
    const section = $(`nav-sec-${key}`),
      host = $(`section-${key}`),
      heading = section?.querySelector(`[aria-controls="section-${key}"]`);
    if (!host || !heading) continue;
    const hits = !!host.querySelector('.directory-node') ||
      (key === 'laws' && lawDirectoryTitleMatches());
    const open = directoryPathOpen(key, hits);
    host.classList.toggle('collapsed', !open);
    host.hidden = !open;
    heading.setAttribute('aria-expanded', String(open));
    section.classList.toggle('is-open', open);
    section.hidden = !!directoryState.query && !hits;
  }
  const empty = $('directory-no-results');
  if (empty)
    empty.hidden =
      !directoryState.query ||
      directoryRoots.some((key) => !$(`nav-sec-${key}`).hidden);
  document
    .querySelectorAll('[data-directory-mode]')
    .forEach((button) =>
      button.setAttribute(
        'aria-pressed',
        String(button.dataset.directoryMode === directoryState.mode)
      )
    );
}
function refreshKnowledgeDirectory() {
  renderLawDirectory();
  renderDomains(_domainsEditorCache || []);
  renderAuthors(_authorsEditorCache || []);
  renderTagGroups(_tagCategoriesCache || []);
  const active = !!(
    state.domain ||
    state.author ||
    state.customTag ||
    state.customCategory ||
    state.view === 'pending-domains'
  );
  document
    .querySelectorAll('#sidebar-nav .nav-item[data-view]')
    .forEach((el) => el.classList.toggle('active', !active && el.dataset.view === state.view));
  window.StellaWorkSidebar?.syncCurrent();
}
function directoryFilterTitle() {
  if (state.view === 'laws') return state.lawBranch === 'all' ? '法律法规' : state.lawBranch;
  const child = (_domainsEditorCache || [])
    .flatMap((root) => root.children || [])
    .find((row) => row.id === state.subcategoryId);
  return state.domain
    ? child
      ? `${state.domain} · ${child.name}`
      : state.domain
    : state.author ||
        state.customTag ||
        _tagCategoriesCache.find((cat) => cat.id === state.customCategory)?.name ||
        {
          all: '全部知识',
          url: '网页来源',
          file: '本地文档',
          'pending-domains': '待分类'
        }[state.view] ||
        '全部知识';
}
function chooseDirectoryFilter(fields, title) {
  clearActiveSavedView();
  clearTimeout(state.searchTimer);
  if (state.view === 'laws' && fields.view !== 'laws') applySearchScopePreference();
  Object.assign(
    state,
    {
      domain: null,
      subcategoryId: null,
      author: null,
      customTag: null,
      currentTagGroupId: null,
      customCategory: null,
      customCategoryTags: null,
      lawBranch: null,
      view: 'all',
      page: 1
    },
    fields
  );
  $('page-title').textContent = title;
  state.sortMode = loadSortModePreference();
  refreshKnowledgeDirectory();
  loadArticles();
}
selectDomain = (domain) => chooseDirectoryFilter({ domain }, domain);
selectAuthor = (author) => chooseDirectoryFilter({ author }, author);
selectSubcategory = (id, domain, name) =>
  chooseDirectoryFilter({ domain, subcategoryId: Number(id) }, `${domain} · ${name}`);
selectCustomTag = (customTag, id) =>
  chooseDirectoryFilter({ customTag, currentTagGroupId: Number(id) || null }, customTag);
selectCustomCategory = (id, name) => {
  const cat = _tagCategoriesCache.find((x) => x.id === Number(id));
  if (!cat) return;
  chooseDirectoryFilter(
    { customCategory: cat.id, customCategoryTags: (cat.tags || []).map((x) => x.name) },
    name
  );
};
selectPendingDomains = () => chooseDirectoryFilter({ view: 'pending-domains' }, '待分类');
switchView = (view, el) => {
  if (view === 'notes') return openMyNotesTab();
  chooseDirectoryFilter(
    { view: ['all', 'url', 'file'].includes(view) ? view : 'all' },
    { all: '全部知识', url: '网页来源', file: '本地文档' }[view] || '全部知识'
  );
};

// The existing intelligent classification panels remain the shared implementation.
function initDirectoryManager() {
  const overlay = $('domain-classification-modal'),
    modal = overlay.querySelector('.modal');
  // The sidebar stays visible on other workspace tabs, whose hidden main page
  // must not hide this shared manager.
  if (overlay.parentElement !== document.body) document.body.append(overlay);
  if (modal.dataset.directoryReady) return;
  modal.dataset.directoryReady = 'true';
  modal.classList.add('directory-manager');
  const tabs = modal.querySelector('.directory-manager-tabs');
  const narrow = matchMedia('(max-width: 760px)');
  const orient = () => tabs.setAttribute('aria-orientation', narrow.matches ? 'horizontal' : 'vertical');
  narrow.addEventListener('change', orient);
  orient();
  const headings = { laws: '法律法规', domain: '专业领域', customLib: '自定义库', author: '作者' };
  directoryRoots.forEach(key => {
    const button = document.createElement('button');
    button.type = 'button';
    const icon = $(`nav-sec-${key}`).querySelector('.directory-section-icon');
    button.append(icon.cloneNode(true), headings[key]);
    button.dataset.managerTab = key;
    button.id = `directory-manager-tab-${key}`;
    button.setAttribute('aria-controls', key === 'domain' ? 'directory-manager-domain' : 'directory-manager-extra');
    button.setAttribute('role', 'tab');
    button.onclick = () => setDirectoryManagerTab(key);
    tabs.append(button);
  });
  $('directory-create-library').onclick = () => openDirectoryAction('create', 'category', {});
  document.addEventListener('visibilitychange', () => {
    if (!overlay.classList.contains('open') || $('directory-manager-domain').hidden) return;
    if (document.hidden) {
      if (domainScan) {
        if (!domainScan.suggestions) renderDomainReclassStart();
        domainScan = null;
      }
      clearTimeout(domainDiscoveryTimer);
      clearTimeout(domainSuggestionSearchTimer);
    } else if (!$('domain-pane-suggestions').hidden && !domainArticlePreview && !document.querySelector('.domain-support-badge[aria-expanded="true"]')) loadDomainSuggestions(domainSuggestionOffset, true);
    else loadDomainDiscoveryStatus();
  });
  const search = $('law-manager-search');
  search.oninput = () => {
    directoryState.lawQuery = search.value.trim().toLocaleLowerCase();
    directoryState.lawExpansionOverrides.clear();
    $('directory-manager-extra').scrollTop = 0;
    renderDirectoryManagerExtra();
  };
  $('law-manager-reset').onclick = () => saveLawOrder([]);
  const refresh = $('law-manager-refresh');
  refresh.innerHTML = SIDEBAR_ICONS.refresh;
  refresh.onclick = async () => {
    if (directoryState.busy) return;
    refresh.disabled = true;
    try { await loadLawDirectory(); }
    finally { refresh.disabled = false; }
  };
  tabs.addEventListener('keydown', (event) => {
    const buttons = [...tabs.querySelectorAll('button')],
      index = buttons.indexOf(document.activeElement);
    if (index < 0 || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const next =
      event.key === 'Home'
        ? 0
        : event.key === 'End'
          ? buttons.length - 1
          : (index + (['ArrowRight', 'ArrowDown'].includes(event.key) ? 1 : -1) + buttons.length) % buttons.length;
    buttons[next].click();
    buttons[next].focus();
  });
  overlay.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      if (directoryState.drag) { clearDirectoryDrag(); return; }
      if (domainArticlePreview) return closeDomainArticlePreview();
      if (event.target === search && search.value) {
        search.value = '';
        search.oninput();
        return;
      }
      if (event.target === $('domain-suggestion-search') && event.target.value) {
        event.target.value = '';
        loadDomainSuggestions();
        return;
      }
      closeDomainClassificationModal();
      return;
    }
    if (event.key !== 'Tab') return;
    const focusable = [
      ...modal.querySelectorAll('button:not(:disabled):not([tabindex="-1"]),input:not(:disabled),summary,[tabindex="0"]')
    ].filter((el) => el.getClientRects().length);
    const first = focusable[0],
      last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last?.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first?.focus();
    }
  });
  const rename = document.createElement('div');
  rename.className = 'modal-overlay';
  rename.id = 'directory-action-modal';
  rename.innerHTML =
    '<div class="modal directory-action-dialog" role="dialog" aria-modal="true" aria-labelledby="directory-action-title"><div class="modal-header"><h2 id="directory-action-title"></h2><button type="button" class="btn-icon" aria-label="关闭" onclick="closeDirectoryAction()"><i class="apex-close-icon" aria-hidden="true"></i></button></div><div class="modal-body"><p id="directory-action-impact"></p><input id="directory-action-name" class="form-input" maxlength="80" aria-label="目录名称"><label id="directory-preserve-option" hidden><input id="directory-preserve-tags" type="checkbox">仅移除目录，保留文章标签</label><p id="directory-action-error" role="alert"></p></div><div class="modal-footer"><button class="btn-secondary" type="button" onclick="closeDirectoryAction()">取消</button><button class="btn-primary" id="directory-action-submit" type="button" onclick="submitDirectoryAction()">确认</button></div></div>';
  rename.addEventListener('keydown', (event) => {
    if (event.key !== 'Tab') return;
    const buttons = [
      ...rename.querySelectorAll('button:not(:disabled),input:not(:disabled)')
    ].filter((el) => el.getClientRects().length);
    const first = buttons[0],
      last = buttons[buttons.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });
  rename.onclick = (event) => {
    if (event.target === rename) closeDirectoryAction();
  };
  document.body.append(rename);
  $('directory-action-name').onkeydown = (event) => {
    if (event.key === 'Enter' && !event.isComposing) submitDirectoryAction();
  };
  document.addEventListener(
    'keydown',
    (event) => {
      if (event.key === 'Tab' && event.target.closest?.('.article-trash-confirm') && overlay.classList.contains('open')) {
        event.preventDefault();
        const target = event.target.dataset.confirm === 'cancel' ? 'accept' : 'cancel';
        event.target.closest('.article-trash-confirm').querySelector(`[data-confirm="${target}"]`).focus();
        return;
      }
      if (event.key === 'Escape' && rename.classList.contains('open')) {
        event.stopImmediatePropagation();
        closeDirectoryAction();
      }
    },
    true
  );
}
function setDirectoryManagerTab(tab) {
  if (!directoryRoots.includes(tab)) return;
  clearDirectoryDrag();
  directoryState.managerTab = tab;
  const modal = $('domain-classification-modal');
  const domain = tab === 'domain', laws = tab === 'laws';
  modal.querySelectorAll('[data-manager-tab]').forEach((button) => {
    const selected = button.dataset.managerTab === tab;
    button.setAttribute('aria-selected', String(selected));
    button.tabIndex = selected ? 0 : -1;
    if (selected) $('directory-manager-heading').textContent = button.textContent;
  });
  modal.querySelector('.domain-modal-overview').hidden = !domain;
  modal.querySelector('.domain-modal-tabs').hidden = !domain;
  $('directory-manager-domain').hidden = !domain;
  $('directory-create-library').hidden = tab !== 'customLib';
  $('law-manager-controls').hidden = !laws;
  directorySortStatus('');
  $('directory-manager-summary').hidden = domain;
  const extra = $('directory-manager-extra');
  extra.hidden = domain;
  extra.setAttribute('aria-labelledby', `directory-manager-tab-${tab}`);
  extra.scrollTop = 0;
  if (domain) {
    renderDomainChildOrder();
    if (!$('domain-pane-suggestions').hidden) setDomainModalTab('suggestions');
    else if (!$('domain-pane-history').hidden) setDomainModalTab('history');
    else loadDomainDiscoveryStatus();
  } else {
    suspendDomainReview();
    renderDirectoryManagerExtra();
    if (laws && !lawOrderSaving) void loadLawDirectory();
  }
}
async function openKnowledgeDirectoryManager(tab = $('sidebar')?.dataset.workDirectory ||
  (state.view === 'laws' || $('nav-sec-laws')?.classList.contains('is-open') ? 'laws' : 'domain')) {
  hideDirectoryNameTip();
  initDirectoryManager();
  directoryState.returnFocus = document.activeElement;
  directoryState.lawQuery = $('law-manager-search').value = '';
  directoryState.lawExpansionOverrides.clear();
  directoryState.folded.clear();
  $('domain-classification-modal').classList.add('open');
  setDomainModalTab('catalog', false);
  setDirectoryManagerTab(tab);
  $('domain-classification-modal')
    .querySelector('[data-manager-tab][aria-selected="true"]')
    ?.focus();
  await Promise.allSettled([loadDomains(), loadAuthors(), loadTagGroups()]);
  if (!$('domain-classification-modal').classList.contains('open')) return;
  renderDomainModalParents();
  if (!directoryState.drag && directoryState.managerTab !== 'laws') {
    renderDomainChildOrder();
    renderDirectoryManagerExtra();
  }
}
openDomainClassificationModal = () => openKnowledgeDirectoryManager('domain');
openTagListEditorModal = () => openKnowledgeDirectoryManager('customLib');
const directoryOriginalClose = closeDomainClassificationModal;
closeDomainClassificationModal = () => {
  clearDirectoryDrag();
  directoryOriginalClose();
  const target = directoryState.returnFocus;
  if (!target?.closest('#tab-bar')) return target?.focus();
  // On narrow layouts the overlay hides the whole tab bar. WebKit may
  // ignore focus until the opener is visible again.
  const overlay = $('domain-classification-modal');
  requestAnimationFrame(() => {
    const active = document.activeElement;
    if (target.isConnected && !overlay.classList.contains('open') &&
        (active === document.body || overlay.contains(active))) target.focus({preventScroll: true});
  });
};
function directoryCollection(kind, parent) {
  if (kind === 'law') {
    const query = directoryState.lawQuery;
    const rows = [];
    for (const [name, articles] of lawBranchGroups()) {
      const match = name.toLocaleLowerCase().includes(query);
      const results = match ? articles : articles.filter(item => item.title.toLocaleLowerCase().includes(query));
      if (match || results.length)
        rows.push({ name, id: name, articles: results, count: results.length });
    }
    return rows;
  }
  if (kind === 'child')
    return ((_domainsEditorCache || []).find((root) => root.id === parent)?.children || []).map(
      (x) => ({ ...x, name: x.name })
    );
  if (kind === 'domain')
    return _sortedFacetItems(_domainsEditorCache, 'domain', 'domainOrder').map((x) => ({
      ...x,
      name: x.domain
    }));
  if (kind === 'author')
    return _sortedFacetItems(_authorsEditorCache, 'author', 'authorOrder').map((x) => ({
      ...x,
      name: x.author
    }));
  if (kind === 'category') return _tagCategoriesCache;
  return _tagCategoriesCache.find((x) => x.id === parent)?.tags || [];
}
// A drop describes an insertion boundary, not a swap with the hovered row.
function directoryDropIndex(from, target, after) {
  const boundary = target + (after ? 1 : 0);
  return boundary > from ? boundary - 1 : boundary;
}
function directoryPointerTarget(clientX, clientY) {
  const source = directoryState.drag;
  if (!source?.slots || source.row.isConnected === false) return null;
  const hit = document.elementFromPoint(clientX, clientY)?.closest('.directory-manager-row, .directory-manager-rows');
  if (!hit) return null;
  const { kind, parent, index, host, slots } = source;
  if (hit.dataset.sortKind === 'category' && kind === 'tag' && Number(hit.dataset.sortId) !== parent)
    return {row: hit, categoryId: Number(hit.dataset.sortId), sameGroup: false};
  // The open gap hits the container. Use the original midpoints even while
  // siblings are moving, so a stationary pointer cannot toggle the insertion.
  if (hit !== host && (hit.dataset.sortKind !== kind || hit.dataset.sortParent !== String(parent)))
    return null;
  const y = clientY - host.getBoundingClientRect().top;
  let start = 0, end = slots.length;
  while (start < end) {
    const mid = (start + end) >> 1;
    if (y < slots[mid].center) end = mid;
    else start = mid + 1;
  }
  return {sameGroup: true, to: directoryDropIndex(index, start, false)};
}
function previewDirectoryDrop(source, target) {
  const category = target?.row;
  if (source.category !== category) {
    source.category?.classList.remove('directory-drop-inside');
    category?.classList.add('directory-drop-inside');
    source.category = category;
  }
  const {index, slots, to: previous} = source;
  const to = target?.sameGroup ? target.to : index;
  if (to === previous) return;
  slots[previous].row.classList.remove('directory-drop-before', 'directory-drop-after');
  // Only the rows crossed since the last frame need a different offset.
  for (let i = Math.min(previous, to); i <= Math.max(previous, to); i++) {
    if (i === index) continue;
    slots[i].row.classList.toggle('directory-shift-down', i < index && i >= to);
    slots[i].row.classList.toggle('directory-shift-up', i > index && i <= to);
  }
  if (to !== index)
    slots[to].row.classList.add(to < index ? 'directory-drop-before' : 'directory-drop-after');
  source.to = to;
}
function scheduleDirectoryDrag() {
  const source = directoryState.drag;
  if (!source?.scrollHost || source.frame != null) return;
  source.frame = requestAnimationFrame((time) => {
    source.frame = null;
    const {scrollHost, host, row, x, y} = source;
    if (!row.isConnected || document.hidden) return clearDirectoryDrag();
    const bounds = scrollHost.getBoundingClientRect();
    const edge = Math.min(48, bounds.height / 4);
    const distance = Math.max(0, y - bounds.bottom + edge) - Math.max(0, bounds.top + edge - y);
    const previous = scrollHost.scrollTop;
    if (distance && x >= bounds.left && x <= bounds.right) {
      const elapsed = Math.min(32, time - (source.time ?? time - 16));
      scrollHost.scrollTop += Math.sign(distance) * Math.max(1, elapsed * .6 * Math.min(1, Math.abs(distance) / edge));
    }
    source.time = time;
    const target = directoryPointerTarget(x, y);
    const top = Math.max(bounds.top, Math.min(y - source.grabY, bounds.bottom - source.height));
    const offset = top - host.getBoundingClientRect().top - source.slots[source.index].top;
    row.style.transform = `translate3d(0, ${offset}px, 0)`;
    previewDirectoryDrop(source, target);
    if (previous !== scrollHost.scrollTop) scheduleDirectoryDrag();
  });
}
function beginDirectoryDrag(source) {
  const {kind, row, host} = source;
  const top = row.getBoundingClientRect().top;
  source.grabY = source.y - top;
  const scrollHost = source.scrollHost = row.closest('.domain-modal-content');
  if (scrollHost) {
    source.originalScrollTop = scrollHost.scrollTop;
    scrollHost.classList.add('directory-drag-scroll');
  }
  if (kind === 'domain' || kind === 'category' || kind === 'law') {
    host.classList.add('directory-sorting-roots');
    if (scrollHost) scrollHost.scrollTop += row.getBoundingClientRect().top - top;
  }
  const origin = host.getBoundingClientRect().top;
  source.slots = [...host.children].filter((item) => item.dataset.sortKind === kind).map((item) => {
    const top = item.getBoundingClientRect().top - origin;
    return {row: item, top, center: top + item.offsetHeight / 2};
  });
  source.height = row.offsetHeight;
  source.to = source.index;
  row.classList.add('directory-dragging');
  if (scrollHost) {
    host.style.setProperty('--directory-step', `${source.height}px`);
    host.classList.add('directory-sorting');
    scrollHost.addEventListener('scroll', scheduleDirectoryDrag);
    window.addEventListener('blur', clearDirectoryDrag);
    window.addEventListener('resize', clearDirectoryDrag);
  }
}
function clearDirectoryDrag() {
  const source = directoryState.drag;
  if (!source) return;
  directoryState.drag = null;
  const {host, row, handle, id, scrollHost} = source;
  if (source.frame != null) cancelAnimationFrame(source.frame);
  if (source.slots) previewDirectoryDrop(source, null);
  row.classList.remove('directory-dragging');
  host.classList.remove('directory-sorting-roots');
  if (scrollHost) {
    window.removeEventListener('blur', clearDirectoryDrag);
    window.removeEventListener('resize', clearDirectoryDrag);
    scrollHost.removeEventListener('scroll', scheduleDirectoryDrag);
    host.classList.remove('directory-sorting');
    host.style.removeProperty('--directory-step');
    row.style.removeProperty('transform');
    scrollHost.scrollTop = source.originalScrollTop;
    scrollHost.classList.remove('directory-drag-scroll');
  }
  if (handle.hasPointerCapture(id)) handle.releasePointerCapture(id);
}
function directoryManagerRows(kind, parent = null, rows = directoryCollection(kind, parent)) {
  const host = document.createElement('div');
  host.className = 'directory-manager-rows';
  rows.forEach((item, index) => {
    const row = document.createElement('div');
    row.className = 'directory-manager-row';
    row.dataset.directoryRowKey = `${kind}:${item.id ?? item.name}`;
    row.dataset.sortKind = kind;
    row.dataset.sortParent = String(parent);
    row.dataset.sortIndex = index;
    row.dataset.sortId = item.id;
    const handle = document.createElement('button');
    handle.type = 'button';
    handle.className = 'directory-drag-handle';
    handle.draggable = false;
    handle.disabled = directoryState.busy || rows.length < 2;
    handle.setAttribute('aria-label', `调整${item.name}顺序`);
    handle.setAttribute('aria-keyshortcuts', 'Alt+ArrowUp Alt+ArrowDown Alt+Home Alt+End');
    handle.title = '拖动调整顺序，Esc 取消。按住 Option / Alt，方向键移动，Home / End 移到首尾';
    handle.onkeydown = (event) => {
      if (directoryState.drag) {
        if (event.key === 'Escape') {
          event.preventDefault();
          event.stopPropagation();
          clearDirectoryDrag();
        }
        return;
      }
      if (handle.disabled || !event.altKey || !['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const to = event.key === 'Home' ? 0 : event.key === 'End' ? rows.length - 1
        : index + (event.key === 'ArrowUp' ? -1 : 1);
      reorderDirectory(kind, parent, index, to);
    };
    // Pointer capture works consistently in WKWebView, including touch input.
    handle.onpointerdown = (event) => {
      if (directoryState.busy || handle.disabled || event.button !== 0 || event.isPrimary === false) return;
      event.preventDefault();
      clearDirectoryDrag();
      handle.focus({ preventScroll: true });
      handle.setPointerCapture(event.pointerId);
      directoryState.drag = {kind, parent, index, row, host, handle, id: event.pointerId, x: event.clientX, y: event.clientY};
    };
    handle.onpointermove = (event) => {
      const source = directoryState.drag;
      if (source?.handle !== handle || source.id !== event.pointerId) return;
      if (!source.slots) {
        if (Math.hypot(event.clientX - source.x, event.clientY - source.y) < 4) return;
        beginDirectoryDrag(source);
      }
      source.x = event.clientX;
      source.y = event.clientY;
      scheduleDirectoryDrag();
    };
    handle.onpointerup = (event) => {
      const source = directoryState.drag;
      if (source?.handle !== handle || source.id !== event.pointerId) return;
      // Resolve the final pointer even if it arrived before the next frame.
      const target = directoryPointerTarget(event.clientX, event.clientY);
      clearDirectoryDrag();
      if (!target) return;
      if (target.sameGroup) {
        if (target.to !== index) reorderDirectory(kind, parent, index, target.to);
      } else moveDirectoryTag(parent, index, target.categoryId);
    };
    handle.onpointercancel = handle.onlostpointercapture = () => {
      if (directoryState.drag?.handle === handle) clearDirectoryDrag();
    };
    row.append(handle);
    if (kind === 'law') {
      handle.disabled = rows.length < 2 || !lawOrderEditable();
      appendLawManagerRow(host, row, item, index);
      return;
    }
    const nested = kind === 'domain' ? 'child' : kind === 'category' ? 'tag' : null;
    const children = nested && directoryManagerRows(nested, item.id);
    const expandable = Boolean(children?.children.length);
    const label = document.createElement(expandable ? 'button' : 'span');
    label.textContent = item.name;
    label.className = 'directory-row-name';
    row.append(label);
    if (expandable) {
      const key = row.dataset.directoryRowKey;
      label.type = 'button';
      children.id = `directory-children-${kind}-${item.id}`;
      children.hidden = directoryState.folded.has(key);
      label.setAttribute('aria-controls', children.id);
      label.setAttribute('aria-expanded', String(!children.hidden));
      label.onclick = () => {
        children.hidden = !children.hidden;
        if (children.hidden) directoryState.folded.add(key);
        else directoryState.folded.delete(key);
        label.setAttribute('aria-expanded', String(!children.hidden));
      };
    }
    const count = document.createElement('small');
    count.textContent = `${Number(item.count) || 0} 篇`;
    row.append(count);
    const actions = document.createElement('div');
    actions.className = 'directory-row-actions';
    const addAction = (mode, title, path, action) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.action = mode;
      button.innerHTML = `<svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="${path}"/></svg>`;
      button.title = title;
      button.setAttribute('aria-label', `${item.name}${title}`);
      button.disabled = directoryState.busy;
      button.onclick = action;
      actions.append(button);
    };
    if (kind === 'category')
      addAction('create', '新增标签', 'M3 8h10M8 3v10', () => openDirectoryAction('create', 'tag', {}, item.id));
    addAction('rename', '改名', 'M3 10.5 11.5 2a1.8 1.8 0 0 1 2.5 2.5L5.5 13l-3.4.9zM10 3.5 12.5 6',
      () => openDirectoryAction('rename', kind, item, parent));
    addAction('delete', '删除', 'M2 4h12M6 4V2h4v2M3.5 4 4 13a1 1 0 0 0 1 1h6a1 1 0 0 0 1-1l.5-9M6.5 7v4M9.5 7v4',
      () => openDirectoryAction('delete', kind, item, parent));
    row.append(actions);
    host.append(row);
    if (expandable) host.append(children);
  });
  return host;
}

function lawOrderEditable() {
  return !directoryState.lawQuery && !lawDirectoryNotice && lawDefaultOrder.length > 0;
}

function appendLawManagerRow(host, row, item, index) {
  const { name, count, articles } = item;
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'law-branch-toggle';
  const label = document.createElement('span');
  label.textContent = name;
  const total = document.createElement('small');
  total.textContent = `${count} 篇`;
  toggle.append(label, total);
  row.append(toggle);
  host.append(row);
  toggle.disabled = !count;
  if (!count) return;
  const panel = document.createElement('div');
  panel.className = 'directory-manager-rows law-branch-articles';
  panel.id = `law-branch-articles-${index}`;
  toggle.setAttribute('aria-controls', panel.id);
  const searched = Boolean(directoryState.lawQuery);
  const expand = (open) => {
    toggle.setAttribute('aria-expanded', String(open));
    panel.hidden = !open;
    if (!open || panel.childElementCount) return;
    const browse = document.createElement('button');
    browse.type = 'button';
    browse.className = 'law-manager-browse';
    browse.textContent = `在知识库查看「${name}」 ↗`;
    browse.onclick = () => {
      closeDomainClassificationModal();
      if (tabState.activeTabId !== 'main') switchTab('main');
      clearDirectoryArticleSearch();
      $('search-clear').style.display = 'none';
      selectLawBranch(name);
    };
    panel.append(browse);
    // Create only the requested portion of a large branch.
    let shown = 0;
    const more = document.createElement('button');
    more.className = 'law-manager-more';
    more.type = 'button';
    more.textContent = '显示更多';
    const showNext = () => {
      const slice = articles.slice(shown, shown + 30);
      const buttons = slice.map(article => {
        const link = document.createElement('button');
        link.className = 'law-manager-article';
        link.type = 'button';
        link.textContent = article.title;
        link.onclick = () => {
          closeDomainClassificationModal();
          openArticleInTab(article.id, article.title);
        };
        return link;
      });
      shown += slice.length;
      panel.append(...buttons);
      if (shown < articles.length) panel.append(more);
      else more.remove();
      if (shown > 30) buttons[0]?.focus({preventScroll: true});
    };
    more.onclick = showNext;
    showNext();
  };
  // A filtered list starts expanded. Remember exceptions to the current default.
  expand(searched !== directoryState.lawExpansionOverrides.has(name));
  toggle.onclick = () => {
    const open = panel.hidden;
    if (open === searched) directoryState.lawExpansionOverrides.delete(name);
    else directoryState.lawExpansionOverrides.add(name);
    expand(open);
  };
  host.append(panel);
}
function preserveDirectoryManagerFocus(host, paint) {
  const focused = document.activeElement,
    row = host.contains(focused) ? focused.closest('[data-directory-row-key]') : null;
  const key = row?.dataset.directoryRowKey;
  const action = focused?.dataset?.action;
  if (directoryState.drag && host.contains(directoryState.drag.row)) clearDirectoryDrag();
  paint();
  if (!key) return;
  const replacement = [...host.querySelectorAll('[data-directory-row-key]')].find(
    (item) => item.dataset.directoryRowKey === key
  );
  const buttons = [...(replacement?.querySelectorAll('button:not(:disabled)') || [])];
  const target = buttons.find(button => button.className === focused.className && button.dataset.action === action) || buttons[0];
  target?.focus({ preventScroll: true });
  if (target?.classList.contains('directory-drag-handle')) target.scrollIntoView({ block: 'nearest' });
}
function renderDomainChildOrder() {
  if (!$('domain-child-order')) return;
  const roots = _domainsEditorCache || [];
  renderDomainRules(roots);
  $('domain-approved-count').textContent =
    `${roots.length} 个领域 · ${roots.reduce((sum, root) => sum + (root.children || []).length, 0)} 个子分类`;
  preserveDirectoryManagerFocus($('domain-child-order'), () => {
    $('domain-child-order').replaceChildren(directoryManagerRows('domain'));
  });
}
function renderDirectoryManagerExtra() {
  const host = $('directory-manager-extra');
  const tab = directoryState.managerTab;
  if (!host || tab === 'domain') return;
  const laws = tab === 'laws', custom = tab === 'customLib';
  const kind = laws ? 'law' : custom ? 'category' : 'author';
  const rows = directoryCollection(kind);
  const summary = $('directory-manager-summary');
  if (laws) {
    summary.textContent = `${rows.length} 个分类 · ${rows.reduce((n, row) => n + row.count, 0)} 篇`;
    const reset = $('law-manager-reset');
    reset.disabled = directoryState.busy || !lawOrderEditable() ||
      lawDefaultOrder.every((name, index) => lawBranchOrder[index] === name);
    $('law-manager-refresh').disabled = lawOrderSaving;
    host.setAttribute('aria-busy', String(lawOrderSaving));
    const hint = lawDirectoryNotice || (directoryState.lawQuery ? '清空搜索后可调整顺序' :
      lawOrderSaving ? '正在保存顺序…' :
      !lawDefaultOrder.length && rows.length ? '当前服务不支持保存排序，请更新服务后刷新' :
        '按标题或文件名自动归类，侧栏只显示已有内容的分类');
    directorySortStatus(hint);
  } else {
    summary.textContent = custom ? `${rows.length} 个库 · ${rows.reduce((n, row) => n + (row.tags?.length || 0), 0)} 个标签`
      : `${rows.length} 位作者`;
  }
  preserveDirectoryManagerFocus(host, () => {
    if (rows.length) host.replaceChildren(directoryManagerRows(kind, null, rows));
    else {
      const empty = document.createElement('p');
      empty.className = 'directory-manager-empty';
      empty.textContent = laws ? (directoryState.lawQuery ? '没有匹配的分类或法规' :
        lawDirectoryNotice ? '暂无可用的法规目录' : '正在读取法规目录…') : custom ? '新建自定义库，整理常用标签' : '暂无作者';
      host.replaceChildren(empty);
    }
  });
}

function directorySortStatus(message, tone = '') {
  const status = $('law-manager-status');
  if (!status || !$('domain-classification-modal')?.classList.contains('open')) {
    if (tone === 'error') showToast(message, 'error');
    return;
  }
  status.dataset.tone = tone;
  status.hidden = !message;
  status.textContent = message;
}

async function saveLawOrder(order, to) {
  if (directoryState.busy || !lawOrderEditable()) return;
  if (!navigator.onLine) return directorySortStatus('联网后才能调整目录顺序', 'error');
  const previous = lawBranchOrder;
  ++lawDirectoryVersion;
  lawOrderSaving = directoryState.busy = true;
  lawBranchOrder = order.length ? order : lawDefaultOrder;
  let conflict = false, failure = '';
  try {
    renderDirectoryManagerExtra();
    const result = await apiFetch('/api/national-laws/directory/order', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ order, previous_order: previous })
    });
    if (!acceptLawOrder(result)) throw new Error('服务未返回有效顺序');
  } catch (error) {
    lawBranchOrder = previous;
    conflict = error.status === 409;
    failure = conflict ? '已同步其他页面的最新顺序，请重新调整' : `排序未保存，${error.message || '请重试'}`;
  } finally {
    ++lawDirectoryVersion;
    lawOrderSaving = directoryState.busy = false;
    renderLawDirectory();
    applyDirectorySections();
    if (directoryState.managerTab === 'domain') renderDomainChildOrder();
    else renderDirectoryManagerExtra();
  }
  if (conflict) await loadLawDirectory();
  if (directoryState.managerTab === 'laws' && !lawDirectoryNotice && !directoryState.lawQuery) {
    const success = order.length ? `「${order[to]}」已移至第 ${to + 1} 位，顺序已保存` : '已恢复默认顺序';
    directorySortStatus(failure || success, failure ? 'error' : 'saved');
  } else if (failure) showToast(failure, 'error');
}

function closeDirectoryAction() {
  if (directoryState.busy) return;
  $('directory-action-modal').classList.remove('open');
  directoryState.actionFocus?.focus?.();
}
function openDirectoryAction(mode, kind, item, parent = null) {
  if (directoryState.busy) return;
  directoryState.editor = { mode, kind, item: { ...item }, parent };
  directoryState.actionFocus = document.activeElement;
  $('directory-action-title').textContent = {
    rename: '修改名称',
    delete: '删除目录',
    create: '新增目录'
  }[mode];
  $('directory-action-impact').textContent =
    mode === 'delete'
      ? `确定删除「${item.name}」？涉及 ${Number(item.count) || 0} 篇文章。文章保留，分类或标签关联将移除。${kind === 'child' ? '此名称不会被再次自动建议。' : ''}`
      : '确认后即时保存，原有文章关联保留。';
  const input = $('directory-action-name');
  input.hidden = mode === 'delete';
  input.value = mode === 'rename' ? item.name : '';
  $('directory-preserve-option').hidden = mode !== 'delete' || kind !== 'tag';
  $('directory-preserve-tags').checked = false;
  $('directory-action-error').textContent = '';
  $('directory-action-modal').classList.add('open');
  (mode === 'delete' ? $('directory-action-submit') : input).focus();
  if (mode !== 'delete') input.select();
}
async function submitDirectoryAction() {
  if (directoryState.busy || !directoryState.editor) return;
  const { mode, kind, item, parent } = directoryState.editor,
    name = $('directory-action-name').value.trim();
  if (mode !== 'delete' && !name) {
    $('directory-action-error').textContent = '请输入名称';
    return;
  }
  if (!navigator.onLine) {
    $('directory-action-error').textContent = '联网后才能管理目录';
    return;
  }
  const base =
    kind === 'child'
      ? '/api/domains/categories'
      : kind === 'domain'
        ? '/api/domains'
        : kind === 'author'
          ? '/api/authors'
          : kind === 'category'
            ? '/api/tag-categories'
            : '/api/tag-groups';
  let url = base,
    method = 'POST',
    body = { name };
  if (mode === 'rename') {
    method = 'PUT';
    url = kind === 'domain' || kind === 'author' ? `${base}/rename` : `${base}/${item.id}/rename`;
    body = kind === 'domain' || kind === 'author' ? { old: item.name, new: name } : { name };
  }
  if (mode === 'delete') {
    method = 'DELETE';
    url = `${base}/${kind === 'domain' || kind === 'author' ? encodeURIComponent(item.name) : item.id}`;
    body = undefined;
    if (kind === 'tag' && $('directory-preserve-tags').checked) url += '/purge';
  }
  if (mode === 'create' && kind === 'tag') body.category_id = parent;
  directoryState.busy = true;
  $('directory-action-submit').disabled = true;
  try {
    const result = await apiFetch(url, {
      method,
      headers: { 'Content-Type': 'application/json' },
      ...(body ? { body: JSON.stringify(body) } : {})
    });
    applyDirectoryMutation(mode, kind, item, parent, name, result);
    $('directory-action-modal').classList.remove('open');
    renderDomainChildOrder();
    renderDirectoryManagerExtra();
    await Promise.allSettled([loadDomains(), loadAuthors(), loadTagGroups()]);
    renderDomainChildOrder();
    renderDirectoryManagerExtra();
    refreshKnowledgeDirectory();
    loadArticles();
    showToast('目录已保存');
  } catch (error) {
    $('directory-action-error').textContent = error.message || '保存失败，请重试';
  } finally {
    directoryState.busy = false;
    $('directory-action-submit').disabled = false;
    renderDomainChildOrder();
    renderDirectoryManagerExtra();
    if (!$('directory-action-modal').classList.contains('open'))
      $('domain-classification-modal')
        .querySelector('[data-manager-tab][aria-selected="true"]')
        ?.focus({ preventScroll: true });
  }
}
function applyDirectoryMutation(mode, kind, item, parent, name, result = {}) {
  ++domainDirectoryRequestVersion;
  ++authorsDirectoryRequestVersion;
  ++tagGroupsDirectoryRequestVersion;
  if (articleOfflineSnapshot && mode !== 'create') {
    articleOfflineSnapshot = {
      ...articleOfflineSnapshot,
      articles: articleOfflineSnapshot.articles.map((article) => {
        const next = { ...article };
        if (kind === 'child' && mode === 'delete')
          next.subcategory_ids = (next.subcategory_ids || []).filter((id) => id !== item.id);
        if (kind === 'domain') {
          next.domains = (next.domains || []).flatMap((value) =>
            value === item.name ? (mode === 'delete' ? [] : [name]) : [value]
          );
          if (mode === 'delete')
            next.subcategory_ids = (next.subcategory_ids || []).filter(
              (id) => !(item.children || []).some((child) => child.id === id)
            );
        }
        if (kind === 'author' || kind === 'tag' || kind === 'category') {
          const names =
            kind === 'category'
              ? (item.tags || []).map((tag) => tag.name)
              : [kind === 'author' ? `作者:${item.name}` : item.name];
          if (!(kind === 'tag' && mode === 'delete' && $('directory-preserve-tags').checked))
            next.tags = (next.tags || []).flatMap((value) =>
              names.includes(value)
                ? mode === 'delete'
                  ? []
                  : [kind === 'author' ? `作者:${name}` : name]
                : [value]
            );
        }
        return next;
      })
    };
    writeArticleOfflineSnapshot(articleOfflineSnapshot).catch(() => {});
  }
  if (mode === 'create') {
    if (kind === 'category') _tagCategoriesCache.push({ id: result.id, name, count: 0, tags: [] });
    if (kind === 'tag')
      _tagCategoriesCache
        .find((cat) => cat.id === parent)
        ?.tags.push({ id: result.id, name, count: 0 });
  }
  const change = (list) =>
    mode === 'delete'
      ? list.filter((row) => row.id !== item.id)
      : list.map((row) => (row.id === item.id ? { ...row, name } : row));
  if (kind === 'child')
    _domainsEditorCache = _domainsEditorCache.map((root) => ({
      ...root,
      children: root.id === parent ? change(root.children || []) : root.children
    }));
  if (kind === 'domain')
    _domainsEditorCache =
      mode === 'delete'
        ? _domainsEditorCache.filter((row) => row.domain !== item.name)
        : _domainsEditorCache.map((row) =>
            row.domain === item.name ? { ...row, domain: name } : row
          );
  if (kind === 'author')
    _authorsEditorCache =
      mode === 'delete'
        ? _authorsEditorCache.filter((row) => row.author !== item.name)
        : _authorsEditorCache.map((row) =>
            row.author === item.name ? { ...row, author: name } : row
          );
  if (kind === 'category' && mode !== 'create') _tagCategoriesCache = change(_tagCategoriesCache);
  if (kind === 'tag' && mode !== 'create')
    _tagCategoriesCache = _tagCategoriesCache.map((cat) => ({
      ...cat,
      tags: cat.id === parent ? change(cat.tags || []) : cat.tags
    }));
  _tagGroupsCache = _tagCategoriesCache.flatMap((cat) => cat.tags || []);
  writeNavDirectoryCache(DOMAINS_OFFLINE_CACHE_KEY, _domainsEditorCache);
  writeNavDirectoryCache(AUTHORS_OFFLINE_CACHE_KEY, _authorsEditorCache);
  writeJsonStore(TAG_CATEGORIES_OFFLINE_CACHE_KEY, _tagCategoriesCache);
  if (kind === 'child' && state.subcategoryId === item.id) {
    if (mode === 'delete') state.subcategoryId = null;
  }
  if (kind === 'domain' && state.domain === item.name) {
    state.domain = mode === 'delete' ? null : name;
    state.subcategoryId = null;
  }
  if (kind === 'author' && state.author === item.name)
    state.author = mode === 'delete' ? null : name;
  if (kind === 'category' && state.customCategory === item.id) {
    state.customCategory = mode === 'delete' ? null : item.id;
    state.customCategoryTags = mode === 'delete' ? null : state.customCategoryTags;
  }
  if (kind === 'tag' && state.currentTagGroupId === item.id) {
    state.customTag = mode === 'delete' ? null : name;
    state.currentTagGroupId = mode === 'delete' ? null : item.id;
  }
  if (state.customCategory)
    state.customCategoryTags = (
      _tagCategoriesCache.find((cat) => cat.id === state.customCategory)?.tags || []
    ).map((tag) => tag.name);
  if (kind === 'domain' || kind === 'author') {
    const key = kind === 'domain' ? 'domainOrder' : 'authorOrder';
    writeJsonStore(
      key,
      _readFacetOrder(key).flatMap((value) =>
        value === item.name ? (mode === 'delete' ? [] : [name]) : [value]
      )
    );
  }
  $('page-title').textContent = directoryFilterTitle();
  refreshKnowledgeDirectory();
}
async function reorderDirectory(kind, parent, from, to) {
  if (directoryState.busy) return;
  if (!navigator.onLine) {
    directorySortStatus('联网后才能调整目录顺序', 'error');
    return;
  }
  const rows = directoryCollection(kind, parent);
  if (to < 0 || to >= rows.length || from === to) return;
  const next = [...rows];
  next.splice(to, 0, next.splice(from, 1)[0]);
  if (kind === 'law') return saveLawOrder(next.map(item => item.name), to);
  directoryState.busy = true;
  try {
    if (kind === 'domain' || kind === 'author') {
      const key = kind === 'domain' ? 'domainOrder' : 'authorOrder';
      writeJsonStore(
        key,
        next.map((x) => x.name)
      );
      if (JSON.stringify(_readFacetOrder(key)) !== JSON.stringify(next.map((x) => x.name)))
        throw new Error('无法保存本机排序偏好');
    } else {
      const url =
        kind === 'child'
          ? '/api/domains/categories/reorder'
          : kind === 'category'
            ? '/api/tag-categories/reorder'
            : '/api/tag-groups/reorder';
      await apiFetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ids: next.map((x) => x.id),
          ...(kind === 'child'
            ? { parent_id: parent }
            : kind === 'tag'
              ? { category_id: parent }
              : {})
        })
      });
      if (kind === 'child') _domainsEditorCache.find((root) => root.id === parent).children = next;
      if (kind === 'category') _tagCategoriesCache = next;
      if (kind === 'tag') _tagCategoriesCache.find((cat) => cat.id === parent).tags = next;
    }
    _tagGroupsCache = _tagCategoriesCache.flatMap((cat) => cat.tags || []);
    writeNavDirectoryCache(DOMAINS_OFFLINE_CACHE_KEY, _domainsEditorCache);
    writeJsonStore(TAG_CATEGORIES_OFFLINE_CACHE_KEY, _tagCategoriesCache);
    directorySortStatus('顺序已保存', 'saved');
  } catch (error) {
    directorySortStatus(`排序未保存，${error.message || '请重试'}`, 'error');
  } finally {
    directoryState.busy = false;
    renderDomainChildOrder();
    renderDirectoryManagerExtra();
    refreshKnowledgeDirectory();
  }
}

// Specialized analysis actions share the same pending/offline gate as the editor.
function directoryManagedAction(action) {
  return async (...args) => {
    if (directoryState.busy) return;
    if (!navigator.onLine) {
      showToast('联网后才能管理目录', 'error');
      return;
    }
    directoryState.busy = true;
    const workspace = $('directory-manager-domain');
    const previousFocus = document.activeElement;
    workspace.inert = true;
    workspace.setAttribute('aria-busy', 'true');
    try {
      await action(...args);
    } finally {
      directoryState.busy = false;
      workspace.inert = false;
      workspace.removeAttribute('aria-busy');
      renderDomainChildOrder();
      renderDirectoryManagerExtra();
      refreshKnowledgeDirectory();
      if (domainManagerVisible() && document.activeElement === document.body) {
        const target = previousFocus !== document.body && previousFocus.getClientRects().length
          ? previousFocus : workspace.querySelector('.domain-modal-pane:not([hidden]) h3[tabindex="-1"]')
            || document.querySelector('.domain-modal-tabs [aria-selected="true"]');
        target?.focus({preventScroll:true});
      }
    }
  };
}
createDomainCategoryFromModal = directoryManagedAction(createDomainCategoryFromModal);
reviewDomainSuggestion = directoryManagedAction(reviewDomainSuggestion);
applyDomainMerge = directoryManagedAction(applyDomainMerge);
restartDomainDiscovery = directoryManagedAction(restartDomainDiscovery);
applyDomainReclassification = directoryManagedAction(applyDomainReclassification);

function cacheCreatedDomainNode(node) {
  ++domainDirectoryRequestVersion;
  _domainsEditorCache = _domainsEditorCache || [];
  if (node.parent_id !== null && node.parent_id !== undefined) {
    const root = _domainsEditorCache.find((item) => item.id === node.parent_id);
    if (root && !(root.children || []).some((child) => child.id === node.id))
      root.children = [...(root.children || []), { ...node, count: 0 }];
  } else if (!_domainsEditorCache.some((root) => root.id === node.id))
    _domainsEditorCache.push({ id: node.id, domain: node.name, count: 0, children: [] });
  writeNavDirectoryCache(DOMAINS_OFFLINE_CACHE_KEY, _domainsEditorCache);
  refreshKnowledgeDirectory();
}

async function moveDirectoryTag(parent, index, target) {
  if (directoryState.busy || parent === target) return;
  if (!navigator.onLine) {
    showToast('联网后才能移动标签', 'error');
    return;
  }
  const source = _tagCategoriesCache.find((cat) => cat.id === parent),
    destination = _tagCategoriesCache.find((cat) => cat.id === target),
    tag = source?.tags[index];
  if (!tag || !destination) return;
  directoryState.busy = true;
  try {
    await apiFetch(`/api/tag-groups/${tag.id}/move`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ category_id: target })
    });
    ++tagGroupsDirectoryRequestVersion;
    source.tags = source.tags.filter((item) => item.id !== tag.id);
    destination.tags.push(tag);
    if (state.customCategory)
      state.customCategoryTags = (
        _tagCategoriesCache.find((cat) => cat.id === state.customCategory)?.tags || []
      ).map((item) => item.name);
    _tagGroupsCache = _tagCategoriesCache.flatMap((cat) => cat.tags || []);
    writeJsonStore(TAG_CATEGORIES_OFFLINE_CACHE_KEY, _tagCategoriesCache);
    showToast('标签已移动');
    loadArticles();
  } catch (error) {
    showToast(error.message || '移动失败', 'error');
  } finally {
    directoryState.busy = false;
    renderDirectoryManagerExtra();
    refreshKnowledgeDirectory();
  }
}

// Article badges and statistics reuse the same filter transitions.
function clearDirectoryArticleSearch() {
  state.q = '';
  if ($('search-input')) $('search-input').value = '';
}
filterByDomain = (domain) => {
  clearDirectoryArticleSearch();
  selectDomain(domain);
};
filterByAuthor = (author) => {
  clearDirectoryArticleSearch();
  selectAuthor(author || null);
};
filterBySource = (view) => {
  clearDirectoryArticleSearch();
  switchView(view === 'url' || view === 'file' ? view : 'all');
};

function normalizeDirectoryFilterState() {
  if (state.domain) {
    state.author = null;
    state.customTag = null;
    state.currentTagGroupId = null;
    state.customCategory = null;
    state.customCategoryTags = null;
    return;
  }
  state.subcategoryId = null;
  if (state.author) {
    state.customTag = null;
    state.currentTagGroupId = null;
    state.customCategory = null;
    state.customCategoryTags = null;
    return;
  }
  if (state.currentTagGroupId) {
    const tag = _tagCategoriesCache
      .flatMap((cat) => cat.tags || [])
      .find((item) => item.id === Number(state.currentTagGroupId));
    state.customTag = tag?.name || null;
    state.currentTagGroupId = tag?.id || null;
    state.customCategory = null;
    state.customCategoryTags = null;
  } else if (state.customCategory) {
    const cat = _tagCategoriesCache.find((item) => item.id === Number(state.customCategory));
    state.customCategory = cat?.id || null;
    state.customCategoryTags = cat ? (cat.tags || []).map((tag) => tag.name) : null;
    state.customTag = null;
  }
}
