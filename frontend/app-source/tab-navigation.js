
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
  document.body.classList.toggle('article-tab-active', articleTabs.some(tab => tab.id === tabState.activeTabId));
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
    unit: '个页面'
  });

  tabsHtml += renderWorkspaceTabGroupMarkup('research', researchTabs, {
    label: '案件研究',
    icon: TAB_ICONS[TAB_TYPES.RESEARCH_PROJECTS],
    unit: '个页面'
  });

  tabsHtml += renderWorkspaceTabGroupMarkup('article', articleTabs, {
    label: '已打开文章',
    icon: TAB_ICONS[TAB_TYPES.ARTICLE],
    unit: '篇'
  });

  const notesOnly = knowledgeCenterTabs.length === 1 && knowledgeCenterTabs[0].type === TAB_TYPES.MY_NOTES;
  tabsHtml += renderWorkspaceTabGroupMarkup('knowledge-center', knowledgeCenterTabs, {
    label: notesOnly ? '我的笔记' : '知识中心',
    icon: TAB_ICONS[notesOnly ? TAB_TYPES.MY_NOTES : TAB_TYPES.LEGAL_KNOWLEDGE],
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

  if (!tabState.tabs.length) {
    tabsHtml += `
      <button type="button" class="tab-case-home-entry" aria-label="案件管理系统" title="进入案件管理系统首页">
        <svg width="16" height="16" viewBox="0 0 18 18" fill="none" stroke="currentColor"
             stroke-width="1.45" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true">
          <path d="M1.75 6.75V4.5a1.6 1.6 0 0 1 1.6-1.6H7L9 5h5.6a1.65 1.65 0 0 1 1.65 1.65v6.75A1.6 1.6 0 0 1 14.65 15H3.35a1.6 1.6 0 0 1-1.6-1.6zM2 7.5h14M5 11h3.5"/>
        </svg>
        <span>案件管理系统</span>
      </button>`;
  }
  const stripChanged = tabsContainer.tabMarkup !== tabsHtml;
  if (stripChanged) {
    tabsContainer.innerHTML = tabsHtml;
    tabsContainer.tabMarkup = tabsHtml;
  }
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
    itemMeta: tab => {
      if (!tab.data?.organizer) return '文件管理与多视图';
      const agent = {workbuddy:'WorkBuddy',codex:'Codex',harness:'DeepSeek Harness',kimi:'Kimi'}[tab.data.agent];
      return agent ? '文件整理 · ' + agent : '文件整理';
    },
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
  if (!stripChanged) return;
  bindWorkspaceTabGroupHover('case-manager');
  bindWorkspaceTabGroupHover('court-online');
  bindWorkspaceTabGroupHover('research');
  bindWorkspaceTabGroupHover('case-files');
  bindWorkspaceTabGroupHover('knowledge-center');
  bindWorkspaceTabGroupHover('tools');
  bindWorkspaceTabGroupHover('settings');
  bindWorkspaceTabGroupHover('article');
}

function renderWorkspaceTabGroupMarkup(kind, tabs, config) {
  if (!tabs.length) return '';
  const active = tabs.some(tab => tab.id === tabState.activeTabId) ? 'active' : '';
  const groupClass = kind === 'article' ? 'article-tab-group' : `workspace-tab-group ${kind}-tab-group`;
  const singleTab = tabs.length === 1 ? tabs[0] : null;
  const action = singleTab ? `打开${escapeHtml(singleTab.title || config.label)}` : '查看本组页面总览';
  return `
    <div class="tab-item ${groupClass} ${active}" role="button" aria-haspopup="menu" aria-expanded="false"
         aria-label="${config.label}，共 ${tabs.length} ${config.unit}" aria-description="${action}，按向下键展开列表"
         tabindex="0" data-workspace-group="${kind}"${singleTab ? ` data-direct-tab-id="${escapeHtml(singleTab.id)}"` : ''}>
      <span class="tab-icon">${config.icon}</span>
      <span class="tab-title" title="${action}">${config.label}</span>
      <span class="article-tab-count workspace-tab-count" aria-hidden="true">${tabs.length}</span>
      <svg class="article-tab-chevron workspace-tab-chevron" width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M2 3.5l3 3 3-3" stroke="currentColor" stroke-width="1.3" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>
    </div>
  `;
}

const workspaceTabMenusHeldOpen = new Set();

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
    hideWorkspaceTabMenu(kind);
  }, { once: true });
  document.body.appendChild(guard);
}

// Switching tabs usually changes only the selection and recent order. Keep
// existing buttons and icons when the labels, membership and metadata match.
function reuseTabMenuRows(menu, tabs, config) {
  const list = menu.querySelector('.article-tab-menu-list');
  if (!list || list.childElementCount !== tabs.length) return false;
  const rows = new Map(Array.from(list.children, row => [
    row.dataset.workspaceTabId || row.dataset.articleTabId, row
  ]));
  for (const tab of tabs) {
    const row = rows.get(tab.id);
    if (!row || row.querySelector('.article-tab-menu-title').title !== (config ? config.itemLabel(tab) : tab.title)
        || (config && row.querySelector('.workspace-tab-menu-meta').textContent !== config.itemMeta(tab))) return false;
  }
  let next = list.firstElementChild;
  for (const tab of tabs) {
    const row = rows.get(tab.id);
    if (tab.id === tabState.activeTabId) row.setAttribute('aria-current', 'page');
    else row.removeAttribute('aria-current');
    if (next !== row) list.insertBefore(row, next);
    next = row.nextElementSibling;
  }
  return true;
}

function syncWorkspaceTabFloatingMenu(kind, tabs, config) {
  const menuId = `${kind}-tab-floating-menu`;
  let menu = document.getElementById(menuId);
  const wasOpen = menu?.classList.contains('open') || false;
  if (!tabs.length) {
    if (!menu) return;
    hideWorkspaceTabMenu(kind);
    menu?.remove();
    return;
  }
  if (menu && reuseTabMenuRows(menu, tabs, config)) {
    if (wasOpen) showWorkspaceTabMenu(kind);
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
    const active = tab.id === tabState.activeTabId ? 'aria-current="page"' : '';
    const label = config.itemLabel(tab);
    const meta = config.itemMeta(tab);
    return `
      <div class="article-tab-menu-item workspace-tab-menu-item" ${active} role="menuitem" data-workspace-tab-id="${tab.id}" tabindex="-1">
        <span class="article-tab-menu-icon">${TAB_ICONS[tab.type] || TAB_ICONS[TAB_TYPES.MAIN]}</span>
        <span class="workspace-tab-menu-copy">
          <span class="article-tab-menu-title" title="${escapeHtml(label)}">${escapeHtml(label)}</span>
          <span class="workspace-tab-menu-meta">${escapeHtml(meta)}</span>
        </span>
        <button class="article-tab-menu-close" type="button" data-close-tab="${tab.id}" aria-label="关闭页面：${escapeHtml(label)}" title="关闭页面"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>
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

// 菜单挂在 body 下，避免被横向滚动的标签栏裁切。只在展开、滚动和尺寸变化时定位。
function positionWorkspaceTabMenu(group, menu) {
  if (window.matchMedia('(max-width: 760px)').matches) {
    const tabBarTop = group.closest('.tab-bar').getBoundingClientRect().top;
    menu.style.width = `${Math.max(0, window.innerWidth - 16)}px`;
    menu.style.left = '8px';
    menu.style.top = 'auto';
    menu.style.bottom = `${Math.max(0, window.innerHeight - tabBarTop + 4)}px`;
    return;
  }

  const rect = group.getBoundingClientRect();
  const strip = group.parentElement.getBoundingClientRect();
  const start = Math.max(8, strip.left, rect.left);
  const end = Math.min(strip.right, rect.right);
  if (end <= start) {
    hideWorkspaceTabMenu(menu.dataset.workspaceMenu || 'article');
    return;
  }
  const width = 480;
  // 默认左边对齐。靠近窗口右侧时，为左上圆角和连接处的内弧预留空间。
  const left = start + width <= window.innerWidth - 8
    ? start : Math.min(start - 24, window.innerWidth - width - 8);
  menu.style.width = `${width}px`;
  menu.style.left = `${left}px`;
  menu.style.top = `${rect.bottom}px`;
  menu.style.bottom = 'auto';
  menu.style.setProperty('--tab-start', `${start - left}px`);
  menu.style.setProperty('--tab-width', `${end - start}px`);
  menu.style.setProperty('--tab-origin', `${start === left ? 0 : (start + end) / 2 - left}px`);
}

function positionOpenTabMenu() {
  const group = document.querySelector('#tab-bar-tabs .menu-open');
  if (!group) return;
  const menu = document.querySelector('.article-tab-menu.open');
  if (menu) positionWorkspaceTabMenu(group, menu);
}

function showWorkspaceTabMenu(kind, focusFirst = false) {
  const group = document.querySelector(`#tab-bar-tabs .${kind}-tab-group`);
  const menu = document.getElementById(`${kind}-tab-floating-menu`);
  if (!group || !menu) return;
  if (!group.classList.contains('menu-open')) {
    hideAllTabGroupMenus(kind);
    menu.inert = false;
    menu.classList.add('open');
    group.classList.add('menu-open');
    group.setAttribute('aria-expanded', 'true');
    positionWorkspaceTabMenu(group, menu);
  }
  if (focusFirst) menu.querySelector('.article-tab-menu-item')?.focus();
}

function hideWorkspaceTabMenu(kind) {
  workspaceTabMenusHeldOpen.delete(kind);
  removeWorkspaceTabMenuHoverGuard(kind);
  const group = document.querySelector(`#tab-bar-tabs .${kind}-tab-group`);
  const menu = document.getElementById(`${kind}-tab-floating-menu`);
  if (menu) {
    menu.inert = true;
    menu.classList.remove('open');
  }
  group?.classList.remove('menu-open');
  group?.setAttribute('aria-expanded', 'false');
}

function bindWorkspaceTabGroupHover(kind) {
  const group = document.querySelector(`#tab-bar-tabs .${kind}-tab-group`);
  const menu = document.getElementById(`${kind}-tab-floating-menu`);
  if (!group || !menu) return;
  const canHover = window.matchMedia('(hover: hover) and (pointer: fine)').matches;
  // 标签和浮层共用一个交互区域，在两者之间移动指针或焦点无需延时收起。
  const leave = event => {
    const next = event.relatedTarget;
    if (workspaceTabMenusHeldOpen.has(kind)) return;
    if (next instanceof Node && (group.contains(next) || menu.contains(next))) return;
    // 在 WebKit 中点击菜单按钮可能先令标签失焦，按钮本身不接收焦点。
    if (event.type === 'focusout' && !next && (group.matches(':hover') || menu.matches(':hover'))) return;
    hideWorkspaceTabMenu(kind);
  };
  if (canHover) {
    // 总览退出时，静止指针下的标签也会收到 pointerenter。等鼠标真正移动再展开。
    group.addEventListener('pointermove', () => {
      if (!group.classList.contains('menu-open')) showWorkspaceTabMenu(kind);
    });
    group.addEventListener('pointerleave', leave);
  }
  group.addEventListener('focusin', () => {
    if (!document.body.classList.contains('open-pages-overview-active')) showWorkspaceTabMenu(kind);
  });
  group.addEventListener('focusout', leave);
  menu.onpointerleave = canHover ? leave : null;
  menu.onfocusout = leave;
}

let articleTabMenuEventsInitialized = false;

function syncArticleTabFloatingMenu(articleTabs) {
  let menu = document.getElementById('article-tab-floating-menu');
  const wasOpen = menu?.classList.contains('open') || false;
  if (!articleTabs.length) {
    if (menu) menu.remove();
    return;
  }

  if (menu && reuseTabMenuRows(menu, articleTabs)) {
    if (wasOpen) showArticleTabMenu();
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
    const itemActive = tab.id === tabState.activeTabId ? 'aria-current="page"' : '';
    return `
      <div class="article-tab-menu-item" ${itemActive} role="menuitem" data-article-tab-id="${tab.id}" tabindex="-1">
        <span class="article-tab-menu-icon">${TAB_ICONS[TAB_TYPES.ARTICLE]}</span>
        <span class="article-tab-menu-title" title="${escapeHtml(tab.title)}">${escapeHtml(tab.title)}</span>
        <button class="article-tab-menu-close" type="button" data-close-tab="${tab.id}" aria-label="关闭文章：${escapeHtml(tab.title)}" title="关闭文章"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>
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

function showArticleTabMenu(focusFirst = false) {
  showWorkspaceTabMenu('article', focusFirst);
}

function hideArticleTabMenu() {
  hideWorkspaceTabMenu('article');
}

function hideAllTabGroupMenus(except = '') {
  document.querySelectorAll('.article-tab-menu.open').forEach(menu => {
    const kind = menu.dataset.workspaceMenu || 'article';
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

function handleEditorTabSwitch(event) {
  const key = event.key.toLowerCase();
  if (!(event.ctrlKey && key === 'tab') && !(event.metaKey && event.shiftKey && ['[', ']'].includes(key))) return false;
  const ordered = ['main', ...tabState.tabs.map(tab => tab.id)];
  const current = Math.max(0, ordered.indexOf(tabState.activeTabId));
  const backwards = event.shiftKey && (key === 'tab' || key === '[');
  const next = (current + (backwards ? -1 : 1) + ordered.length) % ordered.length;
  event.preventDefault();
  event.stopImmediatePropagation();
  switchTab(ordered[next]);
  return true;
}

function switchTab(tabId, { sidebarState = null, notesOptions = {}, articleSearchMatch = null, fromHistory = false } = {}) {
  if (_suspendBodyEditorForTabSwitch(tabId) === false) return false;
  requestAnimationFrame(() => syncAskAccountBalance());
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
    const mailbox = leavingPage?.querySelector('iframe.qq-mail-frame');
    if (mailbox) mailbox.caseInboxTabId = null;
    if (leavingPage?.dataset?.articleId) {
      flushArticleReadPositionForTab(previousActiveTabId);
      rememberReaderLayout(previousActiveTabId);
    }
  }

  const switchingTab = tabState.tabs.find(tab => tab.id === tabId);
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
  
  // During restoration the main page can still be visible even though the
  // saved activeTabId already points at the destination.
  const targetPage = $(tabId === 'main' ? 'tab-page-main' : tabId);
  const visiblePage = contentArea?.querySelector(':scope > .tab-page.active');
  // All readers share one header. Keep the document-wide :has() rules for
  // embedded workspaces independent of the active class on individual readers.
  if (visiblePage && visiblePage !== targetPage) {
    visiblePage.removeAttribute('data-workspace-header');
    visiblePage.classList.remove('active');
    visiblePage.style.display = 'none';
  }
  if (targetPage && targetPage !== visiblePage) {
    if (switchingTab && switchingTab.type !== TAB_TYPES.ARTICLE) targetPage.setAttribute('data-workspace-header', '');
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
    // Verify the paper before reading scroll bounds or locating a note.
    checkReaderLayout($(`tab-detail-body-${tabId}`));
    const articleId = Number(switchingTab.data?.articleId || 0);
    if (articleId) {
      resumeArticleKnowledgePolling();
      if (!articleSearchMatch) requestAnimationFrame(() => {
        if (tabState.activeTabId !== tabId) return;
        const saved = getSavedArticleReadPosition(articleId);
        if (!saved) return;
        const scroller = document.getElementById(tabId)?.querySelector('.tab-article-body');
        if (!scroller) return;
        const max = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
        if (max) scroller.scrollTop = Math.min(saved, max);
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
  // Single, group and workspace closes all consult the live document.
  for (const tab of tabs) {
    const editor = tab.type === TAB_TYPES.DOCUMENT_EDITOR && $(tab.id)?.documentEditor;
    if (editor && editor.hasChanges()) {
      closeOpenPagesOverview(false);
      if (tabState.activeTabId !== tab.id) switchTab(tab.id);
      if (tabState.activeTabId === tab.id && !editor.requestClose()) {
        showToast('请先退出文稿预览，或等当前操作完成后再关闭。', 'warning');
      }
      return true;
    }
    if (tab.type !== TAB_TYPES.ARTICLE) continue;
    if (_articleWordContext(tab)?.word?.hasChanges()) {
      if (tabState.activeTabId !== tab.id) switchTab(tab.id);
      showToast('请先保存文章，或在 Word 编辑器中关闭并放弃修改。');
      return true;
    }
  }
  if (!tabs.some(tab => tab.type === TAB_TYPES.MY_NOTES && $(tab.id)?.notesWorkspace?.busy)) return false;
  showToast('正在保存笔记更改，请稍后再关闭。');
  return true;
}

// 单个关闭、整组关闭和全部关闭都释放同一份阅读状态。
function removeClosedTabPage(tab) {
  hibernatedTabState.delete(tab.id);
  askCitationReturnByTabId.delete(tab.id);
  if (tab.type === TAB_TYPES.ARTICLE) {
    forgetReaderLayout($(`tab-detail-body-${tab.id}`));
    const context = _articleWordContext(tab);
    if (context) {
      context.word?.dispose();
      _bodyEditorSessions.delete(context.articleId);
      if (_bodyEditorReturnContext === context && $('edit-body-modal')?.classList.contains('open')) {
        closeEditBodyModal(true);
      }
    }
    state.noteSelectedTextsByTab.delete(tab.id);
    state.noteSelectionAnchorsByTab.delete(tab.id);
    state.pendingPdfPageNoteByTab?.delete(tab.id);
    if (_readerSelectionContext?.tabId === tab.id) _hideReaderSelectionMenu();
  }
  const page = $(tab.id);
  page?.documentEditor?.dispose();
  page?.notesWorkspace?.destroy?.();
  page?.remove();
}

function closeTab(tabId, _legacyEditorDecision = false, preserveGroupMenu = false) {
  const workbookFrame = document.getElementById(tabId)?.querySelector('iframe.article-workbook-frame');
  if (workbookFrame?.contentWindow?.ApexWorkbook?.hasChanges()) {
    showToast('电子表格有未保存修改，请先保存或在表格内放弃草稿'); return;
  }
  const tabIndex = tabState.tabs.findIndex(t => t.id === tabId);
  if (tabIndex === -1) return;
  const closingTab = tabState.tabs[tabIndex];
  if (hasPendingNoteWrite([closingTab])) return;
  const wasActiveForCitationReturn = tabState.activeTabId === tabId;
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
  const inboxReturn = document.getElementById(tabId)?.querySelector('iframe.qq-mail-frame')?.caseInboxTabId;
  const returnTabId = inboxReturn || notesReturn?.id || readingNoteReturn?.tabId || claimArticleReturn?.id || ([TAB_TYPES.AI_ASK, TAB_TYPES.CASE_AI, TAB_TYPES.CASE_FILES, TAB_TYPES.DOCUMENT_EDITOR].includes(closingTab.type)
    ? (closingTab.data?.returnTabId || fallbackCaseManagerTab)
    : null);
  if (isAskWorkspaceTab(closingTab) && document.getElementById(closingTab.id)?.contains(document.getElementById('ask-panel'))) detachAskPanelFromTab();
  const askReturnState = askCitationReturnByTabId.get(tabId) || null;
  
  // 关闭前落盘阅读位置，再次打开该文章时恢复
  if (closingTab.type === TAB_TYPES.ARTICLE) {
    flushArticleReadPositionForTab(tabId);
  }
  
  // 移除标签
  tabState.tabs.splice(tabIndex, 1);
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
  const trigger = $('mobile-bar-more') || $('tab-bar-close-all-btn');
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
  if (restoreFocus) ($('mobile-bar-more') || $('tab-bar-close-all-btn'))?.focus();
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

  if (matchingTabs.some(isAskWorkspaceTab)) detachAskPanelFromTab();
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
  closeAllTabsByTypes(TOOL_TAB_TYPES, '已关闭所有效率中心页面');
}

function closeAllKnowledgeCenterTabs() {
  closeAllTabsByTypes(KNOWLEDGE_CENTER_TAB_TYPES, '已关闭所有知识中心页面');
}

function closeAllArticleTabs() {
  closeAllTabsByType(TAB_TYPES.ARTICLE, '已关闭所有文章');
}
