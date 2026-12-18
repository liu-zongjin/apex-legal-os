
/**
 * 渲染标签栏
 */
function renderTabs() {
  const tabsContainer = $('tab-bar-tabs');
  if (!tabsContainer) return;
  document.body.classList.toggle('main-tab-active', tabState.activeTabId === 'main');
  document.body.classList.toggle('no-open-tabs', tabState.tabs.length === 0);
  const brandHomeButton = $('tab-bar-brand-home');
  if (brandHomeButton) {
    brandHomeButton.classList.toggle('active', tabState.activeTabId === 'main');
    if (tabState.activeTabId === 'main') brandHomeButton.setAttribute('aria-current', 'page');
    else brandHomeButton.removeAttribute('aria-current');
  }
  const closeAllBtn = $('tab-bar-close-all-btn');
  if (closeAllBtn) closeAllBtn.disabled = tabState.tabs.length === 0;
  
  // 构建标签 HTML（使用 data 属性而非 onclick）
  let tabsHtml = '';
  
  // 主标签（始终显示）
  const mainTabActive = tabState.activeTabId === 'main' ? 'active' : '';
  tabsHtml += `
    <div class="tab-item ${mainTabActive}" data-tab-id="main">
      <span class="tab-icon">${TAB_ICONS[TAB_TYPES.MAIN]}</span>
      <span class="tab-title">全部知识</span>
    </div>
  `;
  
  const articleTabs = sortTabsByRecentView(tabState.tabs.filter(tab => tab.type === TAB_TYPES.ARTICLE));
  const caseSystemTabs = sortTabsByRecentView(tabState.tabs.filter(tab => CASE_SYSTEM_TAB_TYPES.has(tab.type)));
  const courtOnlineTabs = sortTabsByRecentView(tabState.tabs.filter(tab => COURT_ONLINE_TAB_TYPES.has(tab.type)));
  const researchTabs = sortTabsByRecentView(tabState.tabs.filter(tab => tab.type === TAB_TYPES.RESEARCH_PROJECTS));
  const caseFileTabs = sortTabsByRecentView(tabState.tabs.filter(tab => tab.type === TAB_TYPES.CASE_FILES));
  const settingsTabs = sortTabsByRecentView(tabState.tabs.filter(tab => SETTINGS_TAB_TYPES.has(tab.type)));
  const knowledgeCenterTabs = sortTabsByRecentView(tabState.tabs.filter(tab => KNOWLEDGE_CENTER_TAB_TYPES.has(tab.type)));
  const toolTabs = sortTabsByRecentView(tabState.tabs.filter(tab => TOOL_TAB_TYPES.has(tab.type)));

  // 标签组顺序与“已打开页面总览”分类顺序保持一致：
  tabsHtml += renderWorkspaceTabGroupMarkup('case-manager', caseSystemTabs, {
    label: CASE_SYSTEM_LABEL,
    icon: TAB_ICONS[TAB_TYPES.CASE_MANAGER],
    unit: '个页面'
  });

  tabsHtml += renderWorkspaceTabGroupMarkup('court-online', courtOnlineTabs, {
    label: '一张网',
    icon: TAB_ICONS[TAB_TYPES.COURT_ONLINE],
    unit: '个页面'
  });

  tabsHtml += renderWorkspaceTabGroupMarkup('case-files', caseFileTabs, {
    label: '案件文件',
    icon: TAB_ICONS[TAB_TYPES.CASE_FILES],
    unit: '个案件'
  });

  tabsHtml += renderWorkspaceTabGroupMarkup('research', researchTabs, {
    label: '案件研究',
    icon: TAB_ICONS[TAB_TYPES.RESEARCH_PROJECTS],
    unit: '个页面'
  });

  if (articleTabs.length) {
    const activeArticleTab = articleTabs.find(tab => tab.id === tabState.activeTabId) || null;
    const groupActive = activeArticleTab ? 'active' : '';

    tabsHtml += `
      <div class="tab-item article-tab-group ${groupActive}" role="button" aria-haspopup="menu" aria-expanded="false" aria-label="已打开文章，共 ${articleTabs.length} 篇" tabindex="0">
        <span class="tab-icon">${TAB_ICONS[TAB_TYPES.ARTICLE]}</span>
        <span class="tab-title" title="已打开文章">已打开文章</span>
        <span class="article-tab-count" aria-hidden="true">${articleTabs.length}</span>
        <svg class="article-tab-chevron" width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M2 3.5l3 3 3-3" stroke="currentColor" stroke-width="1.3" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>
      </div>
    `;
  }

  const notesOnly = knowledgeCenterTabs.length === 1 && knowledgeCenterTabs[0].type === TAB_TYPES.MY_NOTES;
  tabsHtml += renderWorkspaceTabGroupMarkup('knowledge-center', knowledgeCenterTabs, {
    label: notesOnly ? '我的笔记' : '知识中心',
    icon: TAB_ICONS[notesOnly ? TAB_TYPES.MY_NOTES : TAB_TYPES.LEGAL_KNOWLEDGE],
    directTabId: notesOnly ? knowledgeCenterTabs[0].id : null,
    unit: '个页面'
  });

  tabsHtml += renderWorkspaceTabGroupMarkup('tools', toolTabs, {
    label: '效率中心',
    icon: TOOLS_GROUP_ICON,
    unit: '个页面'
  });

  /* 设置标签组保持独立。 */
  tabsHtml += renderWorkspaceTabGroupMarkup('settings', settingsTabs, {
    label: '设置',
    icon: TAB_ICONS[TAB_TYPES.MCP_MANAGER],
    unit: '个页面'
  });

  tabsContainer.innerHTML = tabsHtml;
  syncWorkspaceTabFloatingMenu('case-manager', caseSystemTabs, {
    label: CASE_SYSTEM_LABEL,
    itemLabel: tab => tab.type === TAB_TYPES.CASE_MANAGER
      ? getCaseManagerTabDisplayName(tab)
      : (tab.title || getOpenPageTypeLabel(tab.type)),
    itemMeta: tab => tab.type === TAB_TYPES.CASE_MANAGER
      ? `案件管理 ${getCaseManagerTabNumber(tab)}`
      : getOpenPageTypeLabel(tab.type)
  });
  syncWorkspaceTabFloatingMenu('court-online', courtOnlineTabs, {
    label: '一张网',
    itemLabel: tab => tab.type === TAB_TYPES.COURT_DOWNLOADS ? '卷宗下载进度' : '一张网',
    itemMeta: tab => tab.type === TAB_TYPES.COURT_DOWNLOADS ? '在线阅卷文件传输与打包' : '官网待办、消息与电子送达',
    addable: false
  });
  syncWorkspaceTabFloatingMenu('research', researchTabs, {
    label: '案件研究',
    itemLabel: tab => tab.data?.contextLabel || '未选择具体案件',
    itemMeta: () => '案件研究'
  });
  syncWorkspaceTabFloatingMenu('case-files', caseFileTabs, {
    label: '案件文件',
    itemLabel: tab => tab.data?.caseTitle || tab.title || '案件文件',
    itemMeta: () => '文件管理系统',
    addable: false
  });
  syncWorkspaceTabFloatingMenu('tools', toolTabs, {
    label: '效率中心',
    itemLabel: tab => tab.title || getOpenPageTypeLabel(tab.type),
    itemMeta: tab => getOpenPageTypeLabel(tab.type),
    addable: false
  });
  syncWorkspaceTabFloatingMenu('knowledge-center', knowledgeCenterTabs, {
    label: '知识中心',
    itemLabel: tab => tab.title || getOpenPageTypeLabel(tab.type),
    itemMeta: tab => getOpenPageTypeLabel(tab.type),
    addable: false
  });
  syncWorkspaceTabFloatingMenu('settings', settingsTabs, {
    label: '设置',
    itemLabel: tab => tab.title || getOpenPageTypeLabel(tab.type),
    itemMeta: tab => getOpenPageTypeLabel(tab.type),
    addable: false
  });
  syncArticleTabFloatingMenu(articleTabs);
  bindWorkspaceTabGroupHover('case-manager');
  bindWorkspaceTabGroupHover('court-online');
  bindWorkspaceTabGroupHover('research');
  bindWorkspaceTabGroupHover('case-files');
  bindWorkspaceTabGroupHover('knowledge-center');
  bindWorkspaceTabGroupHover('tools');
  bindWorkspaceTabGroupHover('settings');
  bindArticleTabGroupHover();
}

function renderWorkspaceTabGroupMarkup(kind, tabs, config) {
  if (!tabs.length) return '';
  const active = tabs.some(tab => tab.id === tabState.activeTabId) ? 'active' : '';
  const title = kind === 'case-manager'
    ? `<span class="tab-title"><span class="case-tab-label">${config.label}</span><span class="case-home-hint">点击进入案管系统首页</span></span>`
    : `<span class="tab-title" title="${config.label}">${config.label}</span>`;
  return `
    <div class="tab-item workspace-tab-group ${kind}-tab-group ${active}" role="button" aria-haspopup="menu" aria-expanded="false" aria-label="${config.label}，共 ${tabs.length} ${config.unit}" tabindex="0" data-workspace-group="${kind}"${config.directTabId ? ` data-direct-tab-id="${escapeHtml(config.directTabId)}"` : ''}>
      <span class="tab-icon">${config.icon}</span>
      ${title}
      <span class="article-tab-count workspace-tab-count" aria-hidden="true">${tabs.length}</span>
      <svg class="article-tab-chevron workspace-tab-chevron" width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M2 3.5l3 3 3-3" stroke="currentColor" stroke-width="1.3" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>
    </div>
  `;
}

const workspaceTabMenuHideTimers = new Map();
const workspaceTabMenusHeldOpen = new Set();
let caseGroupHoverPaused = false;

function removeWorkspaceTabMenuHoverGuard(kind) {
  document.getElementById(`${kind}-tab-menu-hover-guard`)?.remove();
}

function ensureWorkspaceTabMenuHoverGuard(kind) {
  removeWorkspaceTabMenuHoverGuard(kind);
  const guard = document.createElement('div');
  guard.id = `${kind}-tab-menu-hover-guard`;
  guard.className = 'workspace-tab-menu-hover-guard';
  guard.setAttribute('aria-hidden', 'true');
  // 只响应用户真实移动；守卫创建时即使出现在静止指针下方，也不能自动收起菜单。
  guard.addEventListener('pointermove', () => {
    workspaceTabMenusHeldOpen.delete(kind);
    removeWorkspaceTabMenuHoverGuard(kind);
    scheduleWorkspaceTabMenuHide(kind);
  }, { once: true });
  document.body.appendChild(guard);
}

function syncWorkspaceTabFloatingMenu(kind, tabs, config) {
  const menuId = `${kind}-tab-floating-menu`;
  let menu = document.getElementById(menuId);
  const wasOpen = menu?.classList.contains('open') || false;
  if (!tabs.length) {
    removeWorkspaceTabMenuHoverGuard(kind);
    menu?.remove();
    return;
  }
  if (!menu) {
    menu = document.createElement('div');
    menu.id = menuId;
    menu.className = 'article-tab-menu workspace-tab-menu';
    menu.dataset.workspaceMenu = kind;
    menu.setAttribute('role', 'menu');
    menu.setAttribute('aria-label', config.label);
    document.body.appendChild(menu);
  }

  const items = tabs.map(tab => {
    const active = tab.id === tabState.activeTabId ? 'active' : '';
    const label = config.itemLabel(tab);
    const meta = config.itemMeta(tab);
    return `
      <div class="article-tab-menu-item workspace-tab-menu-item ${active}" role="menuitem" data-workspace-tab-id="${tab.id}" tabindex="-1">
        <span class="article-tab-menu-icon">${TAB_ICONS[tab.type] || TAB_ICONS[TAB_TYPES.MAIN]}</span>
        <span class="workspace-tab-menu-copy">
          <span class="article-tab-menu-title" title="${escapeHtml(label)}">${escapeHtml(label)}</span>
          <span class="workspace-tab-menu-meta">${escapeHtml(meta)}</span>
        </span>
        <button class="article-tab-menu-close" type="button" data-close-tab="${tab.id}" aria-label="关闭页面：${escapeHtml(label)}" title="关闭页面">
          <svg width="10" height="10" viewBox="0 0 10 10"><path d="M2 2l6 6M8 2l-6 6" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>
        </button>
      </div>
    `;
  }).join('');

  menu.innerHTML = `
    <div class="article-tab-menu-header workspace-tab-menu-header">
      <span class="workspace-tab-menu-heading">${config.label} <span>${tabs.length}</span></span>
      <span class="workspace-tab-menu-actions">
        ${['case-manager', 'court-online', 'research', 'case-files', 'knowledge-center', 'tools', 'settings'].includes(kind) ? `
          <button class="workspace-tab-close-all-btn" type="button" data-workspace-close-all="${kind}" aria-label="关闭所有已打开的${config.label}页面" title="关闭所有${config.label}页面">
            全部关闭
          </button>
        ` : ''}
        ${config.addable === false ? '' : `<button class="workspace-tab-add-btn" type="button" data-workspace-add="${kind}" aria-label="新建${config.label}页面" title="新建${config.label}页面">+</button>`}
      </span>
    </div>
    <div class="article-tab-menu-list">${items}</div>
  `;
  if (wasOpen) {
    showWorkspaceTabMenu(kind);
  } else {
    hideWorkspaceTabMenu(kind);
  }
}

function positionWorkspaceTabMenu(kind) {
  const group = document.querySelector(`#tab-bar-tabs .${kind}-tab-group`);
  const menu = document.getElementById(`${kind}-tab-floating-menu`);
  if (!group || !menu) return;
  const rect = group.getBoundingClientRect();
  const mobile = window.matchMedia('(max-width: 760px)').matches;
  const menuWidth = mobile
    ? Math.max(0, window.innerWidth - 16)
    : Math.min(480, Math.max(300, window.innerWidth - 16));
  const left = Math.min(Math.max(8, rect.left), Math.max(8, window.innerWidth - menuWidth - 8));
  menu.style.width = `${menuWidth}px`;
  menu.style.left = `${mobile ? 8 : left}px`;
  if (mobile) {
    const tabBarTop = document.querySelector('.tab-bar')?.getBoundingClientRect().top ?? rect.top;
    menu.style.top = 'auto';
    menu.style.bottom = `${Math.max(0, window.innerHeight - tabBarTop + 4)}px`;
  } else {
    menu.style.top = `${Math.max(0, rect.bottom - 1)}px`;
    menu.style.bottom = 'auto';
  }
}

function showWorkspaceTabMenu(kind, focusFirst = false) {
  const group = document.querySelector(`#tab-bar-tabs .${kind}-tab-group`);
  const menu = document.getElementById(`${kind}-tab-floating-menu`);
  if (!group || !menu) return;
  hideAllTabGroupMenus(kind);
  const timer = workspaceTabMenuHideTimers.get(kind);
  if (timer) clearTimeout(timer);
  workspaceTabMenuHideTimers.delete(kind);
  positionWorkspaceTabMenu(kind);
  menu.classList.add('open');
  group.classList.add('menu-open');
  group.setAttribute('aria-expanded', 'true');
  if (focusFirst) menu.querySelector('.workspace-tab-menu-item')?.focus();
}

function hideWorkspaceTabMenu(kind) {
  const timer = workspaceTabMenuHideTimers.get(kind);
  if (timer) clearTimeout(timer);
  workspaceTabMenuHideTimers.delete(kind);
  workspaceTabMenusHeldOpen.delete(kind);
  removeWorkspaceTabMenuHoverGuard(kind);
  const group = document.querySelector(`#tab-bar-tabs .${kind}-tab-group`);
  const menu = document.getElementById(`${kind}-tab-floating-menu`);
  menu?.classList.remove('open');
  group?.classList.remove('menu-open');
  group?.setAttribute('aria-expanded', 'false');
}

function scheduleWorkspaceTabMenuHide(kind) {
  if (workspaceTabMenusHeldOpen.has(kind)) return;
  const timer = workspaceTabMenuHideTimers.get(kind);
  if (timer) clearTimeout(timer);
  workspaceTabMenuHideTimers.set(kind, setTimeout(() => hideWorkspaceTabMenu(kind), 140));
}

function bindWorkspaceTabGroupHover(kind) {
  const group = document.querySelector(`#tab-bar-tabs .${kind}-tab-group`);
  const menu = document.getElementById(`${kind}-tab-floating-menu`);
  if (!group || !menu) return;
  const canHover = window.matchMedia('(hover: hover) and (pointer: fine)').matches;
  if (canHover) {
    group.addEventListener('pointerenter', () => {
      if (kind !== 'case-manager' || !caseGroupHoverPaused) showWorkspaceTabMenu(kind);
    });
    group.addEventListener('pointerleave', () => {
      if (kind === 'case-manager') caseGroupHoverPaused = false;
      scheduleWorkspaceTabMenuHide(kind);
    });
  }
  group.addEventListener('focusin', () => showWorkspaceTabMenu(kind));
  group.addEventListener('focusout', () => scheduleWorkspaceTabMenuHide(kind));
  menu.onpointerenter = canHover ? () => {
    const timer = workspaceTabMenuHideTimers.get(kind);
    if (timer) clearTimeout(timer);
  } : null;
  menu.onpointerleave = canHover ? () => {
    workspaceTabMenusHeldOpen.delete(kind);
    scheduleWorkspaceTabMenuHide(kind);
  } : null;
  menu.onfocusin = () => showWorkspaceTabMenu(kind);
  menu.onfocusout = () => scheduleWorkspaceTabMenuHide(kind);
}

let articleTabMenuHideTimer = null;
let articleTabMenuEventsInitialized = false;

function syncArticleTabFloatingMenu(articleTabs) {
  let menu = document.getElementById('article-tab-floating-menu');
  const wasOpen = menu?.classList.contains('open') || false;
  if (!articleTabs.length) {
    if (menu) menu.remove();
    return;
  }

  if (!menu) {
    menu = document.createElement('div');
    menu.id = 'article-tab-floating-menu';
    menu.className = 'article-tab-menu article-tab-floating-menu';
    menu.setAttribute('role', 'menu');
    menu.setAttribute('aria-label', '已打开文章');
    document.body.appendChild(menu);
  }

  const menuItems = articleTabs.map(tab => {
    const itemActive = tab.id === tabState.activeTabId ? 'active' : '';
    return `
      <div class="article-tab-menu-item ${itemActive}" role="menuitem" data-article-tab-id="${tab.id}" tabindex="-1">
        <span class="article-tab-menu-icon">${TAB_ICONS[TAB_TYPES.ARTICLE]}</span>
        <span class="article-tab-menu-title" title="${escapeHtml(tab.title)}">${escapeHtml(tab.title)}</span>
        <button class="article-tab-menu-close" type="button" data-close-tab="${tab.id}" aria-label="关闭文章：${escapeHtml(tab.title)}" title="关闭文章">
          <svg width="10" height="10" viewBox="0 0 10 10"><path d="M2 2l6 6M8 2l-6 6" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>
        </button>
      </div>
    `;
  }).join('');

  menu.innerHTML = `
    <div class="article-tab-menu-header workspace-tab-menu-header">
      <span class="workspace-tab-menu-heading">已打开文章 <span>${articleTabs.length}</span></span>
      <span class="workspace-tab-menu-actions">
        <button class="workspace-tab-close-all-btn" type="button" data-article-close-all aria-label="关闭所有已打开的文章" title="关闭所有已打开的文章">
          全部关闭
        </button>
      </span>
    </div>
    <div class="article-tab-menu-list">${menuItems}</div>
  `;
  if (wasOpen) {
    showArticleTabMenu();
  } else {
    hideArticleTabMenu();
  }
}

function positionArticleTabMenu() {
  const group = document.querySelector('#tab-bar-tabs .article-tab-group');
  const menu = document.getElementById('article-tab-floating-menu');
  if (!group || !menu) return;

  const groupRect = group.getBoundingClientRect();
  const mobile = window.matchMedia('(max-width: 760px)').matches;
  const menuWidth = mobile
    ? Math.max(0, window.innerWidth - 16)
    : Math.min(480, Math.max(280, window.innerWidth - 16));
  const left = Math.min(
    Math.max(8, groupRect.left),
    Math.max(8, window.innerWidth - menuWidth - 8)
  );
  menu.style.width = `${menuWidth}px`;
  menu.style.left = `${mobile ? 8 : left}px`;
  if (mobile) {
    const tabBarTop = document.querySelector('.tab-bar')?.getBoundingClientRect().top ?? groupRect.top;
    menu.style.top = 'auto';
    menu.style.bottom = `${Math.max(0, window.innerHeight - tabBarTop + 4)}px`;
  } else {
    menu.style.top = `${Math.max(0, groupRect.bottom - 1)}px`;
    menu.style.bottom = 'auto';
  }
}

function showArticleTabMenu(focusFirst = false) {
  const group = document.querySelector('#tab-bar-tabs .article-tab-group');
  const menu = document.getElementById('article-tab-floating-menu');
  if (!group || !menu) return;
  hideAllTabGroupMenus('article');
  if (articleTabMenuHideTimer) {
    clearTimeout(articleTabMenuHideTimer);
    articleTabMenuHideTimer = null;
  }
  positionArticleTabMenu();
  menu.classList.add('open');
  group.classList.add('menu-open');
  group.setAttribute('aria-expanded', 'true');
  if (focusFirst) menu.querySelector('.article-tab-menu-item')?.focus();
}

function hideArticleTabMenu() {
  if (articleTabMenuHideTimer) {
    clearTimeout(articleTabMenuHideTimer);
    articleTabMenuHideTimer = null;
  }
  const group = document.querySelector('#tab-bar-tabs .article-tab-group');
  const menu = document.getElementById('article-tab-floating-menu');
  if (menu) menu.classList.remove('open');
  if (group) {
    group.classList.remove('menu-open');
    group.setAttribute('aria-expanded', 'false');
  }
}

function scheduleArticleTabMenuHide() {
  if (articleTabMenuHideTimer) clearTimeout(articleTabMenuHideTimer);
  articleTabMenuHideTimer = setTimeout(hideArticleTabMenu, 140);
}

function bindArticleTabGroupHover() {
  const group = document.querySelector('#tab-bar-tabs .article-tab-group');
  const menu = document.getElementById('article-tab-floating-menu');
  if (!group || !menu) return;

  const canHover = window.matchMedia('(hover: hover) and (pointer: fine)').matches;
  if (canHover) {
    group.addEventListener('pointerenter', () => showArticleTabMenu());
    group.addEventListener('pointerleave', scheduleArticleTabMenuHide);
  }
  group.addEventListener('focusin', () => showArticleTabMenu());
  group.addEventListener('focusout', scheduleArticleTabMenuHide);
  menu.onpointerenter = canHover ? () => {
    if (articleTabMenuHideTimer) clearTimeout(articleTabMenuHideTimer);
  } : null;
  menu.onpointerleave = canHover ? scheduleArticleTabMenuHide : null;
  menu.onfocusin = () => showArticleTabMenu();
  menu.onfocusout = scheduleArticleTabMenuHide;
}

function hideAllTabGroupMenus(except = '') {
  if (except !== 'article') hideArticleTabMenu();
  ['case-manager', 'court-online', 'research', 'case-files', 'knowledge-center', 'tools', 'settings'].forEach(kind => {
    if (kind !== except) hideWorkspaceTabMenu(kind);
  });
}

function hideArticleTabMenuUntilPointerLeaves() {
  hideArticleTabMenu();
}

// 从详情弹窗返回时也要恢复标签对应的文章，避免下一次编辑沿用弹窗的 ID。
function syncArticleContextFromTab(tab) {
  const data = tab?.type === TAB_TYPES.ARTICLE ? tab.data : null;
  currentArticleId = Number(data?.articleId || 0) || null;
  state.currentArticle = currentArticleId && Number(data?.article?.id) === currentArticleId
    ? data.article : null;
}

// Use open workspace pages only. Browser history can leave the app or navigate an iframe.
const previousPages = [], nextPages = [];
function navigateWorkspacePage(forward) {
  const history = forward ? nextPages : previousPages;
  while (history.length) {
    const id = history.pop();
    if (id === tabState.activeTabId || (id !== 'main' && !tabState.tabs.some(tab => tab.id === id))) continue;
    (forward ? previousPages : nextPages).push(tabState.activeTabId);
    switchTab(id, { fromHistory: true });
    return;
  }
  showToast(forward ? '没有可前进的页面' : '没有上一页面');
}

function switchTab(tabId, { sidebarState = null, notesOptions = {}, articleSearchMatch = null, fromHistory = false } = {}) {
  requestAnimationFrame(() => syncAskAccountBalance());
  _suspendBodyEditorForTabSwitch(tabId);
  const contentArea = $('tab-content-area');
  const previousActiveTabId = tabState.activeTabId;
  if (tabState.activeTabId === 'main' && tabId !== 'main' && contentArea) {
    if (mainTabScrollRestoreFrame !== null) {
      // 若用户在恢复动画帧执行前又离开主页，沿用尚未恢复的原位置。
      cancelAnimationFrame(mainTabScrollRestoreFrame);
      mainTabScrollRestoreFrame = null;
    } else {
      mainTabScrollTop = contentArea.scrollTop;
    }
    if (mainTabScrollRestoreTimer !== null) {
      clearTimeout(mainTabScrollRestoreTimer);
      mainTabScrollRestoreTimer = null;
    }
  }
  // 离开文章阅读页前落盘阅读位置（display:none 会把 scrollTop 压回 0）
  if (previousActiveTabId !== tabId) {
    const leavingPage = document.getElementById(previousActiveTabId);
    if (leavingPage?.dataset?.articleId) {
      flushArticleReadPositionForTab(previousActiveTabId);
    }
  }

  const switchingTab = tabState.tabs.find(tab => tab.id === tabId);
  if (previousActiveTabId !== tabId && isAskWorkspaceTab(switchingTab)) {
    void loadAskSearchProviders().catch(() => {});
  }
  if (switchingTab?.type === TAB_TYPES.RESEARCH_PROJECTS) {
    activateResearchStateForTab(tabId);
  }
  if (tabId !== 'main' && hibernatedTabState.has(tabId)) {
    restoreHibernatedTab(tabId);
  } else if (tabId !== 'main' && !$(tabId)) {
    const tab = tabState.tabs.find(t => t.id === tabId);
    if (tab) createTabPage(tab, articleSearchMatch);
  }

  if (!fromHistory && previousActiveTabId !== tabId) {
    nextPages.length = 0;
    if (previousActiveTabId === 'main' || tabState.tabs.some(tab => tab.id === previousActiveTabId)) {
      previousPages.push(previousActiveTabId);
      if (previousPages.length > 100) previousPages.shift();
    }
  }
  // 更新激活状态
  tabState.activeTabId = tabId;
  // 最近查看的文章优先显示在“已打开页面”的阅读文章总览中。
  // 此字段会随标签状态保存，刷新后仍可保留用户最后的阅读顺序。
  markTabAsRecentlyViewed(switchingTab);
  window.setTimeout(enforceSmartHibernation, 0);
  document.body.classList.toggle('main-tab-active', tabId === 'main');
  window.StellaWorkSidebar?.sync(switchingTab?.type);

  // “当前文章”始终跟随当前文章标签。异步加载尚未完成时保留准确的 ID，
  // 但不沿用另一标签的文章对象。
  if (tabId !== 'main') syncArticleContextFromTab(switchingTab);
  
  // 隐藏所有标签页，移除 active 类
  const allPages = document.querySelectorAll('.tab-page');
  allPages.forEach(page => {
    page.classList.remove('active');
    page.style.display = 'none';
  });
  
  // 特殊处理 'main' 标签，映射到 'tab-page-main'
  const targetId = tabId === 'main' ? 'tab-page-main' : tabId;
  
  // 显示目标标签页，添加 active 类
  const targetPage = $(targetId);
  if (targetPage) {
    targetPage.classList.add('active');
    targetPage.style.display = 'flex';
    targetPage.style.flexDirection = 'column';
    targetPage.style.flex = '1';
    targetPage.style.minHeight = '0';
    targetPage.style.overflow = 'hidden';
  }
  if (isAskWorkspaceTab(switchingTab)) mountAskPanelInTab(switchingTab, targetPage);
  if (switchingTab?.type === TAB_TYPES.MY_NOTES) targetPage.notesWorkspace.activate(notesOptions);
  window.ApexPerformance?.publishPageActivity(tabId);
  
  // 切回已加载的文章阅读页时恢复上次阅读位置（display 切换会把 scrollTop 压回 0）
  if (switchingTab?.type === TAB_TYPES.ARTICLE && previousActiveTabId !== tabId) {
    const articleId = Number(switchingTab.data?.articleId || 0);
    if (articleId) {
      resumeArticleKnowledgePolling();
      if (!articleSearchMatch) requestAnimationFrame(() => {
        if (tabState.activeTabId !== tabId) return;
        const scroller = document.getElementById(tabId)?.querySelector('.tab-article-body');
        if (!scroller) return;
        const max = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
        const saved = getSavedArticleReadPosition(articleId);
        if (saved && max) scroller.scrollTop = Math.min(saved, max);
      });
    }
  }

  // 恢复阅读页后重绘正文-笔记连线并同步笔记栏位置。
  if (switchingTab?.type === TAB_TYPES.ARTICLE) {
    requestAnimationFrame(() => {
      if (tabState.activeTabId !== tabId) return;
      syncReaderPanelButtons(tabId);
      scheduleTabNoteSync(tabId);
    });
  }
  
  if (sidebarState) restoreSidebarLayout(sidebarState);

  // 如果切换到主标签，恢复主内容区
  if (tabId === 'main') {
    // 主内容区显示
    if (!sidebarState) expandSidebar();
    if (typeof loadHomeReminderCenter === 'function') loadHomeReminderCenter();
    // 恢复浮动分页按钮的显示状态
    const fpEl = document.getElementById('floating-pagination');
    if (fpEl && fpEl.dataset.fpOriginalDisplay) {
      fpEl.style.display = fpEl.dataset.fpOriginalDisplay;
    }

    // 等主页恢复布局和可滚动高度后再还原位置，避免浏览器在 display 切换时重置。
    if (mainTabScrollRestoreFrame !== null) {
      cancelAnimationFrame(mainTabScrollRestoreFrame);
    }
    mainTabScrollRestoreFrame = requestAnimationFrame(() => {
      mainTabScrollRestoreFrame = null;
      if (tabState.activeTabId === 'main' && contentArea) {
        contentArea.scrollTop = mainTabScrollTop;
      }
    });
    // 侧边栏展开会让内容区执行 0.25 秒的 left 动画，并在宽度变化时触发滚动锚定；
    // 动画结束后再校正一次，确保文章仍处在打开前的视口位置。
    if (mainTabScrollRestoreTimer !== null) {
      clearTimeout(mainTabScrollRestoreTimer);
    }
    mainTabScrollRestoreTimer = setTimeout(() => {
      mainTabScrollRestoreTimer = null;
      if (tabState.activeTabId === 'main' && contentArea) {
        contentArea.scrollTop = mainTabScrollTop;
      }
    }, 300);
  } else {
    // 折叠侧边栏
    if (!sidebarState) collapseSidebar();
    // 隐藏浮动分页按钮
    const fpEl = document.getElementById('floating-pagination');
    if (fpEl) {
      fpEl.dataset.fpOriginalDisplay = fpEl.style.display || 'none';
      fpEl.style.display = 'none';
    }
  }
  
  // 更新标签栏状态
  renderTabs();
  
  // 更新主页按钮状态
  const homeBtn = $('tab-bar-home-btn');
  if (homeBtn) {
    homeBtn.classList.toggle('active', tabId !== 'main');
  }

  saveTabsState();
  _resumeBodyEditorForActiveTab();
}

function hasPendingNoteWrite(tabs) {
  if (!tabs.some(tab => tab.type === TAB_TYPES.MY_NOTES && $(tab.id)?.notesWorkspace?.busy)) return false;
  showToast('正在保存笔记更改，请稍后再关闭。');
  return true;
}

// 单个关闭、整组关闭和全部关闭都释放同一份阅读状态。
function removeClosedTabPage(tab) {
  if (tab.type === TAB_TYPES.ARTICLE) {
    state.noteSelectedTextsByTab.delete(tab.id);
    state.noteSelectionAnchorsByTab.delete(tab.id);
    state.pendingPdfPageNoteByTab?.delete(tab.id);
    if (_readerSelectionContext?.tabId === tab.id) _hideReaderSelectionMenu();
  }
  const page = $(tab.id);
  page?.notesWorkspace?.destroy?.();
  page?.remove();
}

function closeTab(tabId, editorDecisionResolved = false, preserveGroupMenu = false) {
  const workbookFrame = document.getElementById(tabId)?.querySelector('iframe.article-workbook-frame');
  if (workbookFrame?.contentWindow?.ApexWorkbook?.hasChanges()) {
    showToast('电子表格有未保存修改，请先保存或在表格内放弃草稿'); return;
  }
  const tabIndex = tabState.tabs.findIndex(t => t.id === tabId);
  if (tabIndex === -1) return;
  const closingTab = tabState.tabs[tabIndex];
  if (hasPendingNoteWrite([closingTab])) return;
  const wasActiveForCitationReturn = tabState.activeTabId === tabId;
  if (closingTab.type === TAB_TYPES.ARTICLE && tabState.activeTabId === tabId
      && $('edit-body-modal')?.classList.contains('open')) _persistActiveBodyEditorSession();
  const editorSession = closingTab.type === TAB_TYPES.ARTICLE
    ? _bodyEditorSessions.get(Number(closingTab.data?.articleId || 0))
    : null;
  if (!editorDecisionResolved && editorSession?.dirty) {
    if (tabState.activeTabId === tabId) _persistActiveBodyEditorSession();
    if (confirm('这篇文章有未保存的编辑内容。是否先保存再关闭标签？')) {
      if (tabState.activeTabId !== tabId) switchTab(tabId);
      saveBody({ closeAfter: false }).then(saved => { if (saved) closeTab(tabId, true); });
      return;
    }
    if (!confirm('不保存更改并关闭该文章标签？')) return;
    _bodyEditorSessions.delete(Number(closingTab.data?.articleId || 0));
    try { localStorage.removeItem(`legal_kb_body_draft_${closingTab.data?.articleId}`); } catch (_) { /* ignore */ }
    if (tabState.activeTabId === tabId) $('edit-body-modal')?.classList.remove('open');
  }
  if (closingTab.type === TAB_TYPES.RESEARCH_PROJECTS) {
    researchStatesByTabId.delete(tabId);
  }
  const fallbackCaseManagerTab = closingTab.type === TAB_TYPES.CASE_FILES
    ? [...tabState.tabs].reverse().find(tab => tab.type === TAB_TYPES.CASE_MANAGER)?.id
    : null;
  const readingNoteReturn = closingTab.type === TAB_TYPES.ARTICLE ? closingTab.data?.caseReadingReturn : null;
  const claimArticleReturn = closingTab.type === TAB_TYPES.LEGAL_KNOWLEDGE && tabState.tabs.find(tab =>
    tab.id === closingTab.data?.sourceArticleTabId && tab.type === TAB_TYPES.ARTICLE);
  const notesReturn = closingTab.data?.notesReturnTabId && tabState.tabs.find(tab =>
    tab.id === closingTab.data.notesReturnTabId && tab.type === TAB_TYPES.MY_NOTES);
  const returnTabId = notesReturn?.id || readingNoteReturn?.tabId || claimArticleReturn?.id || ([TAB_TYPES.AI_ASK, TAB_TYPES.CASE_AI, TAB_TYPES.CASE_FILES].includes(closingTab.type)
    ? (closingTab.data?.returnTabId || fallbackCaseManagerTab)
    : null);
  if (isAskWorkspaceTab(closingTab) && document.getElementById(closingTab.id)?.contains(document.getElementById('ask-panel'))) detachAskPanelFromTab();
  const askReturnState = askCitationReturnByTabId.get(tabId) || null;
  askCitationReturnByTabId.delete(tabId);
  
  // 关闭前落盘阅读位置，再次打开该文章时恢复
  if (closingTab.type === TAB_TYPES.ARTICLE) {
    flushArticleReadPositionForTab(tabId);
  }
  
  // 移除标签
  tabState.tabs.splice(tabIndex, 1);
  hibernatedTabState.delete(tabId);
  
  removeClosedTabPage(closingTab);

  // 从设置页进入的 AI API / MCP 管理页被关闭时，回到设置页的管理分类
  const openedFromSettings = settingsReturnTabType === closingTab.type && !preserveGroupMenu;
  if (settingsReturnTabType === closingTab.type) settingsReturnTabType = null;

  // 如果关闭的是当前激活的标签，切换到主标签或其他标签
  if (tabState.activeTabId === tabId) {
    if (openedFromSettings) {
      const nextTab = tabState.tabs[tabState.tabs.length - 1];
      switchTab(nextTab ? nextTab.id : 'main');
      openSettingsModal('manage');
    } else if (returnTabId === 'main' || tabState.tabs.some(tab => tab.id === returnTabId)) {
      switchTab(returnTabId);
      if (readingNoteReturn && tabState.tabs.some(tab => tab.id === returnTabId && tab.type === TAB_TYPES.CASE_MANAGER)) {
        const frame = document.getElementById(returnTabId)?.querySelector('iframe');
        const restore = () => frame?.contentWindow?.postMessage({type:'apex:return-case-reading-notes', version:1, caseId:readingNoteReturn.caseId}, location.origin);
        if (frame?.contentDocument?.readyState === 'complete') restore();
        else frame?.addEventListener('load', restore, {once:true});
      }
    } else if (tabState.tabs.length > 0) {
      // 切换到最后一个标签
      const lastTab = tabState.tabs[tabState.tabs.length - 1];
      switchTab(lastTab.id);
    } else {
      // 没有其他标签，切换到主标签
      switchTab('main');
    }
  } else {
    renderTabs();
  }

  saveTabsState();

  if ($('open-pages-overview')?.classList.contains('open')) {
    renderOpenPagesOverview(activeOpenPagesCategoryId);
    requestAnimationFrame(() => {
      document.querySelector('#open-pages-overview .open-page-card.active, #open-pages-overview .open-page-card')?.focus({ preventScroll: true });
    });
  }

  if (!notesReturn && askReturnState && wasActiveForCitationReturn) restoreAskCitationReturn(askReturnState);
}

let closeAllTabsConfirmEventsBound = false;

function ensureCloseAllTabsConfirmPopover() {
  let popover = document.getElementById('tab-close-all-confirm-popover');
  if (!popover) {
    popover = document.createElement('section');
    popover.id = 'tab-close-all-confirm-popover';
    popover.className = 'tab-close-all-confirm-popover';
    popover.setAttribute('role', 'dialog');
    popover.setAttribute('aria-modal', 'false');
    popover.setAttribute('aria-labelledby', 'tab-close-all-confirm-title');
    popover.hidden = true;
    popover.innerHTML = `
      <div class="tab-close-all-confirm-title" id="tab-close-all-confirm-title">关闭所有页面？</div>
      <p>将关闭 <strong data-close-all-count>0</strong> 个已打开页面。未保存的内容可能会丢失。</p>
      <div class="tab-close-all-confirm-actions">
        <button type="button" data-close-all-cancel>取消</button>
        <button type="button" class="danger" data-close-all-confirm>确认关闭</button>
      </div>
    `;
    document.body.appendChild(popover);
    popover.querySelector('[data-close-all-cancel]')?.addEventListener('click', () => hideCloseAllTabsConfirmPopover(true));
    popover.querySelector('[data-close-all-confirm]')?.addEventListener('click', confirmCloseAllOpenTabs);
  }
  if (!closeAllTabsConfirmEventsBound) {
    closeAllTabsConfirmEventsBound = true;
    document.addEventListener('pointerdown', event => {
      const target = event.target instanceof Element ? event.target : null;
      const trigger = $('tab-bar-close-all-btn');
      if (!target || !popover.classList.contains('show') || popover.contains(target) || trigger?.contains(target)) return;
      hideCloseAllTabsConfirmPopover();
    });
    document.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || !popover.classList.contains('show')) return;
      event.preventDefault();
      hideCloseAllTabsConfirmPopover(true);
    });
    window.addEventListener('resize', () => {
      if (popover.classList.contains('show')) positionCloseAllTabsConfirmPopover();
    });
  }
  return popover;
}

function positionCloseAllTabsConfirmPopover() {
  const popover = $('tab-close-all-confirm-popover');
  const trigger = $('tab-bar-close-all-btn');
  if (!popover || !trigger) return;
  const rect = trigger.getBoundingClientRect();
  const edge = 10;
  const width = popover.offsetWidth;
  const height = popover.offsetHeight;
  const left = Math.max(edge, Math.min(rect.right - width, window.innerWidth - width - edge));
  let top = rect.bottom + 9;
  if (top + height > window.innerHeight - edge) top = Math.max(edge, rect.top - height - 9);
  popover.style.left = `${Math.round(left)}px`;
  popover.style.top = `${Math.round(top)}px`;
}

function showCloseAllTabsConfirmPopover() {
  const popover = ensureCloseAllTabsConfirmPopover();
  const trigger = $('tab-bar-close-all-btn');
  popover.querySelector('[data-close-all-count]').textContent = String(tabState.tabs.length);
  popover.hidden = false;
  requestAnimationFrame(() => {
    positionCloseAllTabsConfirmPopover();
    popover.classList.add('show');
    trigger?.setAttribute('aria-expanded', 'true');
    popover.querySelector('[data-close-all-cancel]')?.focus();
  });
}

function hideCloseAllTabsConfirmPopover(restoreFocus = false) {
  const popover = $('tab-close-all-confirm-popover');
  if (!popover) return;
  popover.classList.remove('show');
  $('tab-bar-close-all-btn')?.setAttribute('aria-expanded', 'false');
  window.setTimeout(() => {
    if (!popover.classList.contains('show')) popover.hidden = true;
  }, 160);
  if (restoreFocus) $('tab-bar-close-all-btn')?.focus();
}

function closeAllOpenTabs() {
  if (!tabState.tabs.length) {
    switchTab('main');
    return;
  }
  showCloseAllTabsConfirmPopover();
}

function confirmCloseAllOpenTabs() {
  hideCloseAllTabsConfirmPopover();
  if (!tabState.tabs.length || hasPendingNoteWrite(tabState.tabs)) return;

  if (tabState.tabs.some(isAskWorkspaceTab)) detachAskPanelFromTab();
  flushAllArticleReadPositions();
  tabState.tabs.forEach(removeClosedTabPage);

  tabState.tabs = [];
  researchStatesByTabId.clear();
  askCitationReturnByTabId.clear();
  settingsReturnTabType = null;
  settingsStorageReturnPending = false;
  settingsOfflineCacheReturnPending = false;
  previousPages.length = nextPages.length = 0;
  tabState.activeTabId = 'main';
  switchTab('main');
  saveTabsState();
  showToast('已关闭所有标签页');
}

function closeAllTabsByType(type, successMessage) {
  const matchingTabs = tabState.tabs.filter(tab => tab.type === type);
  if (!matchingTabs.length || hasPendingNoteWrite(matchingTabs)) return;

  const closingIds = new Set(matchingTabs.map(tab => tab.id));
  flushAllArticleReadPositions();
  matchingTabs.forEach(removeClosedTabPage);
  if (type === TAB_TYPES.RESEARCH_PROJECTS) {
    closingIds.forEach(tabId => researchStatesByTabId.delete(tabId));
  }
  tabState.tabs = tabState.tabs.filter(tab => !closingIds.has(tab.id));

  if (closingIds.has(tabState.activeTabId)) {
    const nextTab = tabState.tabs[tabState.tabs.length - 1];
    switchTab(nextTab?.id || 'main');
  } else {
    renderTabs();
  }

  saveTabsState();
  showToast(successMessage);
}

function closeAllTabsByTypes(types, successMessage) {
  const typeSet = new Set(types);
  const matchingTabs = tabState.tabs.filter(tab => typeSet.has(tab.type));
  if (!matchingTabs.length || hasPendingNoteWrite(matchingTabs)) return;

  const closingIds = new Set(matchingTabs.map(tab => tab.id));
  flushAllArticleReadPositions();
  matchingTabs.forEach(removeClosedTabPage);
  tabState.tabs = tabState.tabs.filter(tab => !closingIds.has(tab.id));
  if (settingsReturnTabType && typeSet.has(settingsReturnTabType)) settingsReturnTabType = null;

  if (closingIds.has(tabState.activeTabId)) {
    const nextTab = tabState.tabs[tabState.tabs.length - 1];
    switchTab(nextTab?.id || 'main');
  } else {
    renderTabs();
  }

  saveTabsState();
  showToast(successMessage);
}

function closeAllCaseSystemTabs() {
  closeAllTabsByTypes(CASE_SYSTEM_TAB_TYPES, '已关闭所有案件系统页面');
}

function closeAllResearchTabs() {
  closeAllTabsByType(TAB_TYPES.RESEARCH_PROJECTS, '已关闭所有案件研究页面');
}

function closeAllCaseFileTabs() {
  closeAllTabsByType(TAB_TYPES.CASE_FILES, '已关闭所有案件文件页面');
}

function closeAllSettingsTabs() {
  closeAllTabsByTypes(SETTINGS_TAB_TYPES, '已关闭所有设置页面');
}

function closeAllToolsTabs() {
  if (tabState.tabs.some(isAskWorkspaceTab)) detachAskPanelFromTab();
  closeAllTabsByTypes(TOOL_TAB_TYPES, '已关闭所有效率中心页面');
}

function closeAllKnowledgeCenterTabs() {
  closeAllTabsByTypes(KNOWLEDGE_CENTER_TAB_TYPES, '已关闭所有知识中心页面');
}

function closeAllArticleTabs() {
  closeAllTabsByType(TAB_TYPES.ARTICLE, '已关闭所有文章');
}
