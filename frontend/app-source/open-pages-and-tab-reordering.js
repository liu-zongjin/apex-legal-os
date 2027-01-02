
/* ─────────────────────────────────────────────
   已打开页面总览（全局快捷键或点击标签组）
───────────────────────────────────────────── */
const openPagesOverviewKeyState = {
  timer: null,
  commandDown: false,
  commandCode: '',
  cancelled: false,
  triggered: false,
};

function getOpenPageTypeLabel(type) {
  const labels = {
    [TAB_TYPES.MAIN]: '知识库主页',
    [TAB_TYPES.ARTICLE]: '文章',
    [TAB_TYPES.FADA_WANG]: '法答网',
    [TAB_TYPES.INTEREST_CALC]: '法律工具',
    [TAB_TYPES.SUOHAN]: '文书工具',
    [TAB_TYPES.POWER_ATTORNEY]: '文书工具',
    [TAB_TYPES.REP_IDENTITY_CERT]: '文书工具',
    [TAB_TYPES.BUSINESS_APPROVAL]: '文书工具',
    [TAB_TYPES.QUICK_APPROVAL]: '文书工具',
    [TAB_TYPES.CASE_STATS]: '案件可视化',
    [TAB_TYPES.KB_STATS]: '数据统计',
    [TAB_TYPES.KNOWLEDGE_EXPAND]: '探索',
    [TAB_TYPES.LEGAL_KNOWLEDGE]: '知识中心',
    [TAB_TYPES.MY_NOTES]: '阅读笔记',
    [TAB_TYPES.RECOMMENDATIONS]: '今日推荐',
    [TAB_TYPES.RESEARCH_PROJECTS]: '案件研究',
    [TAB_TYPES.CASE_MANAGER]: '案件管理',
    [TAB_TYPES.COURT_ONLINE]: '一张网',
    [TAB_TYPES.AUTOMATED_FILING]: '自动化立案',
    [TAB_TYPES.MINGSI_MEETING]: '会议室预定',
    [TAB_TYPES.CASE_FILES]: '文件管理系统',
    [TAB_TYPES.CASE_WORKFLOWS]: '案件中台',
    [TAB_TYPES.CASE_ARCHIVE]: '案卷归档工作台',
    [TAB_TYPES.AI_ASK]: 'AI增强',
    [TAB_TYPES.CASE_AI]: '案件 AI 管理',
    [TAB_TYPES.AI_API_MANAGER]: 'AI API 管理',
    [TAB_TYPES.SEARCH_API_MANAGER]: '搜索引擎 API',
    [TAB_TYPES.OCR_SETTINGS]: 'OCR 配置与测试',
    [TAB_TYPES.MCP_MANAGER]: 'MCP 服务管理',
    [TAB_TYPES.SKILL_MANAGER]: 'Skill 管理',
    [TAB_TYPES.WORKBUDDY_MANAGER]: window.StellaTaskCenter?.name || 'AI扩展任务中心',
    [TAB_TYPES.DOCUMENT_EDITOR]: '文书编辑',
    [TAB_TYPES.RECORDING]: '会议录音',
    [TAB_TYPES.SCANNER_INBOX]: '打印机扫描盘',
    [TAB_TYPES.TEAM_EXPENSES]: '团队费用管理',
    [TAB_TYPES.USER_MANUAL]: '使用说明书',
    [TAB_TYPES.PERSONAL_CENTER]: '个人中心',
    [TAB_TYPES.EXTERNAL]: '外部页面',
  };
  return labels[type] || '已打开页面';
}

const OPEN_PAGE_CATEGORIES = [
  { id: 'case-manager', label: CASE_SYSTEM_LABEL, icon: TAB_ICONS[TAB_TYPES.CASE_MANAGER] },
  { id: 'court-online', label: '一张网', icon: TAB_ICONS[TAB_TYPES.COURT_ONLINE] },
  { id: 'case-files', label: '文件管理系统', icon: TAB_ICONS[TAB_TYPES.CASE_FILES] },
  { id: 'research', label: '案件研究', icon: TAB_ICONS[TAB_TYPES.RESEARCH_PROJECTS] },
  { id: 'article', label: '阅读文章', icon: TAB_ICONS[TAB_TYPES.ARTICLE] },
  { id: 'knowledge-center', label: '知识中心', icon: TAB_ICONS[TAB_TYPES.LEGAL_KNOWLEDGE] },
  { id: 'tools', label: '效率中心', icon: TOOLS_GROUP_ICON },
  { id: 'settings', label: '设置页面', icon: TAB_ICONS[TAB_TYPES.MCP_MANAGER] },
];

let activeOpenPagesCategoryId = 'tools';

function getOpenPageCategory(tab) {
  if (tab.type === TAB_TYPES.MAIN) return activeOpenPagesCategoryId;
  if (CASE_SYSTEM_TAB_TYPES.has(tab.type)) return 'case-manager';
  if (COURT_ONLINE_TAB_TYPES.has(tab.type)) return 'court-online';
  if (tab.type === TAB_TYPES.RESEARCH_PROJECTS) return 'research';
  if (tab.type === TAB_TYPES.CASE_FILES) return 'case-files';
  if (tab.type === TAB_TYPES.ARTICLE) return 'article';
  if (KNOWLEDGE_CENTER_TAB_TYPES.has(tab.type)) return 'knowledge-center';
  if (SETTINGS_TAB_TYPES.has(tab.type)) return 'settings';
  return 'tools';
}

function getCaseManagerOpenPageTitle(tab) {
  return getCaseManagerTabDisplayName(tab);
}

function getCaseManagerTabDisplayName(tab) {
  const caseTitle = String(tab.data?.caseTitle || '').trim();
  const contextLabel = String(tab.data?.contextLabel || '').trim();
  const pageLabel = String(tab.data?.pageLabel || '').trim();
  if (caseTitle) return caseTitle;
  if (contextLabel && contextLabel !== '案件管理') return contextLabel;
  if (pageLabel && pageLabel !== '案件管理') return pageLabel;
  return '案件列表';
}

function getCaseManagerOpenPageSubtitle(tab) {
  const detailLabel = String(tab.data?.detailLabel || '').trim();
  const pageLabel = String(tab.data?.pageLabel || '').trim();
  const caseManagerIndex = tabState.tabs
    .filter(item => item.type === TAB_TYPES.CASE_MANAGER)
    .findIndex(item => item.id === tab.id);
  const contextType = detailLabel && detailLabel !== pageLabel
    ? detailLabel
    : (pageLabel && pageLabel !== '案件管理' ? pageLabel : '案件管理');
  return `${contextType} · 窗口 ${Math.max(0, caseManagerIndex) + 1}`;
}

function renderOpenPageCard(tab, index) {
  const active = tab.id === tabState.activeTabId;
  const icon = TAB_ICONS[tab.type] || TAB_ICONS[TAB_TYPES.MAIN];
  const title = tab.type === TAB_TYPES.CASE_MANAGER
    ? getCaseManagerOpenPageTitle(tab)
    : (tab.title || '未命名页面');
  const subtitle = tab.type === TAB_TYPES.CASE_MANAGER
    ? getCaseManagerOpenPageSubtitle(tab)
    : getOpenPageTypeLabel(tab.type);
  const titleLength = Array.from(title).length;
  // 按字数平缓缩放：标题越长越紧凑，但不降到难以阅读的字号。
  const titleSize = titleLength > 72 ? ' ultra-compact' : titleLength > 44 ? ' compact' : titleLength > 22 ? ' medium' : '';
  const closable = tab.id !== 'main';
  return `
    <button class="open-page-card${active ? ' active' : ''}" type="button"
            data-overview-tab-id="${escapeHtml(tab.id)}"
            aria-label="前往${escapeHtml(title)}"
            ${active ? 'aria-current="page"' : ''}>
      <span class="open-page-preview">
        <span class="open-page-preview-chrome">
          ${closable ? `<span class="open-page-card-close" role="button" tabindex="0"
              data-overview-close="${escapeHtml(tab.id)}"
              aria-label="关闭${escapeHtml(title)}"><i class="apex-close-icon-sm" aria-hidden="true"></i></span>`
            : '<i class="chrome-light-red"></i>'}
          <i></i><i></i>
        </span>
        <span class="open-page-title-preview${titleSize}">
          <span class="open-page-title-icon" aria-hidden="true">${icon}</span>
          <strong class="${titleSize.trim()}">${escapeHtml(title)}</strong>
          <small>${escapeHtml(subtitle)}</small>
          <span class="open-page-title-number">${index + 1}</span>
        </span>
        ${active ? '<span class="open-page-current-badge">当前页面</span>' : ''}
      </span>
    </button>`;
}

function renderOpenPagesCategories(categoryNav, pages, categoryId) {
  // 没有已打开页面的标签组暂不显示；有页面的分类保持固定顺序。
  const visibleCategories = OPEN_PAGE_CATEGORIES.filter(category =>
    pages.some(tab => getOpenPageCategory(tab) === category.id)
  );
  const requestedCategory = OPEN_PAGE_CATEGORIES.some(category => category.id === categoryId)
    ? categoryId
    : activeOpenPagesCategoryId;
  // 选中分类已无页面时回退到第一个可见分类；全部无页面时回退到默认分类。
  activeOpenPagesCategoryId = visibleCategories.some(category => category.id === requestedCategory)
    ? requestedCategory
    : (visibleCategories[0]?.id || 'tools');
  categoryNav.innerHTML = visibleCategories.map(category => {
    const count = pages.filter(tab => getOpenPageCategory(tab) === category.id).length;
    const active = category.id === activeOpenPagesCategoryId;
    return `<button class="open-pages-category-tab${active ? ' active' : ''}" type="button"
      role="tab" aria-selected="${active}" data-overview-category="${category.id}">
      <span>${category.label}</span><small>${count}</small>
    </button>`;
  }).join('');
}

function renderOpenPagesOverview(categoryId = '') {
  const overview = document.getElementById('open-pages-overview');
  const grid = document.getElementById('open-pages-overview-grid');
  const categoryNav = document.getElementById('open-pages-overview-categories');
  if (!overview || !grid || !categoryNav) return;
  const pages = tabState.tabs;
  // 标签入口限定在本组，关闭卡片或异步更新标题时也不切到其他分类。
  const groupId = overview.dataset.group;
  if (!groupId) renderOpenPagesCategories(categoryNav, pages, categoryId);
  const selected = groupId || activeOpenPagesCategoryId;
  const categoryPages = sortTabsByRecentView(pages.filter(tab => getOpenPageCategory(tab) === selected));
  if (groupId && !categoryPages.length) {
    closeOpenPagesOverview();
    return;
  }
  const activeCategory = OPEN_PAGE_CATEGORIES.find(category => category.id === selected);
  grid.innerHTML = categoryPages.length
    ? `<section class="open-pages-category-panel" role="${groupId ? 'group' : 'tabpanel'}" aria-label="${activeCategory?.label || '已打开页面'}">
        <div class="open-pages-category-grid">${categoryPages.map((tab, index) => renderOpenPageCard(tab, index)).join('')}</div>
      </section>`
    : !pages.length && document.getElementById('mobile-navigation')
      ? '<div class="open-pages-category-empty">还没有打开的页面</div>'
      : `<div class="open-pages-category-empty">${activeCategory?.label || '该分类'}暂无已打开页面</div>`;
  const summary = document.getElementById('open-pages-overview-summary');
  if (summary) summary.textContent = groupId
    ? `共 ${categoryPages.length} ${groupId === 'article' ? '篇文章' : '个页面'}，按最近查看时间排列`
    : `共 ${pages.length} 个页面，已按类型整理`;
}

function openPagesOverview(group = null) {
  const overview = document.getElementById('open-pages-overview');
  if (!overview || overview.classList.contains('open')) return;
  if (group) {
    overview.dataset.group = group.dataset.workspaceGroup;
    document.getElementById('open-pages-overview-categories').replaceChildren();
  } else {
    delete overview.dataset.group;
  }
  document.getElementById('open-pages-overview-title').textContent = group
    ? group.querySelector('.tab-title').textContent : '总览';
  overview.inert = false;
  overview.classList.add('open');
  overview.setAttribute('aria-hidden', 'false');
  document.body.classList.add('open-pages-overview-active');
  hideAllTabGroupMenus();
  const activeTab = tabState.tabs.find(tab => tab.id === tabState.activeTabId)
    || { type: TAB_TYPES.MAIN };
  try {
    renderOpenPagesOverview(getOpenPageCategory(activeTab));
    document.getElementById('open-pages-overview-grid').scrollTop = 0;
  } catch (error) {
    console.error('页面总览渲染失败', error);
    const grid = document.getElementById('open-pages-overview-grid');
    if (grid) grid.innerHTML = '<div class="open-pages-category-empty">页面预览加载失败，请关闭后重试</div>';
  }
  requestAnimationFrame(() => {
    if (!overview.inert) overview.querySelector('.open-page-card.active, .open-page-card')?.focus({ preventScroll: true });
  });
}

function previewOpenPagesFromSettings() {
  closeSettingsModal();
  window.setTimeout(openPagesOverview, 120);
}

function closeOpenPagesOverview(restoreFocus = true) {
  const overview = document.getElementById('open-pages-overview');
  if (!overview?.classList.contains('open')) return;
  overview.inert = true;
  if (restoreFocus && document.getElementById('mobile-navigation')) {
    document.getElementById(overview.dataset.group === 'case-manager' ? 'mobile-bar-cases' : 'mobile-bar-pages').focus({ preventScroll: true });
  } else if (restoreFocus && overview.dataset.group) {
    const trigger = document.querySelector(`#tab-bar-tabs [data-workspace-group="${overview.dataset.group}"]`);
    trigger?.focus({ preventScroll: true });
  }
  overview.classList.remove('open');
  overview.setAttribute('aria-hidden', 'true');
  document.body.classList.remove('open-pages-overview-active');
  // 总览关闭后释放卡片 DOM，下次按当前标签状态重新生成。
  window.setTimeout(() => {
    if (!overview.classList.contains('open')) {
      document.getElementById('open-pages-overview-grid')?.replaceChildren();
    }
  }, 220);
}

// 页面总览既可通过长按 Command 调出，也可作为可配置快捷键动作使用。
// 配置快捷键时采用切换语义，便于用同一组合键关闭已打开的总览。
function toggleOpenPagesOverview() {
  const overview = document.getElementById('open-pages-overview');
  if (overview?.classList.contains('open')) {
    closeOpenPagesOverview();
    return;
  }
  openPagesOverview();
}

function chooseOpenPageFromOverview(tabId) {
  const targetId = tabId === 'main' || tabState.tabs.some(tab => tab.id === tabId) ? tabId : 'main';
  closeOpenPagesOverview(false);
  requestAnimationFrame(() => switchTab(targetId));
}

function closeOpenPageFromOverview(tabId) {
  if (!tabId || tabId === 'main' || !tabState.tabs.some(tab => tab.id === tabId)) return;
  const overview = document.getElementById('open-pages-overview');
  closeTab(tabId);
  if (!overview?.classList.contains('open')) return;
  if (!tabState.tabs.length) {
    closeOpenPagesOverview();
    return;
  }
  requestAnimationFrame(() => {
    if (!overview.inert) overview.querySelector('.open-page-card.active, .open-page-card')?.focus({ preventScroll: true });
  });
}

function clearOpenPagesCommandTimer() {
  if (!openPagesOverviewKeyState.timer) return;
  window.clearTimeout(openPagesOverviewKeyState.timer);
  openPagesOverviewKeyState.timer = null;
}

function resetOpenPagesCommandState() {
  clearOpenPagesCommandTimer();
  openPagesOverviewKeyState.commandDown = false;
  openPagesOverviewKeyState.commandCode = '';
  openPagesOverviewKeyState.cancelled = false;
  openPagesOverviewKeyState.triggered = false;
}

function handleOpenPagesCommandDown({ repeat = false, suppress = null, code = '', location = 0 } = {}) {
  const overview = document.getElementById('open-pages-overview');
  if (!overview || repeat) return;
  if (!isConfiguredOpenPagesCommand(code, location)) {
    cancelPendingOpenPagesCommand();
    return;
  }
  if (openPagesOverviewKeyState.commandDown) return;
  if (overview.classList.contains('open')) {
    suppress?.();
    clearOpenPagesCommandTimer();
    openPagesOverviewKeyState.commandDown = true;
    openPagesOverviewKeyState.commandCode = normalizeOpenPagesCommandCode(code, location);
    openPagesOverviewKeyState.triggered = true;
    closeOpenPagesOverview();
    return;
  }
  if (document.querySelector('.modal-overlay.open, .ask-panel.open, .case-timeline-modal-overlay.open')) return;
  openPagesOverviewKeyState.commandDown = true;
  openPagesOverviewKeyState.commandCode = normalizeOpenPagesCommandCode(code, location);
  openPagesOverviewKeyState.cancelled = false;
  openPagesOverviewKeyState.triggered = false;
  clearOpenPagesCommandTimer();
  openPagesOverviewKeyState.timer = window.setTimeout(() => {
    openPagesOverviewKeyState.timer = null;
    if (!openPagesOverviewKeyState.commandDown || openPagesOverviewKeyState.cancelled) return;
    openPagesOverviewKeyState.triggered = true;
    openPagesOverview();
  }, getOpenPagesHoldDurationMs());
}

function cancelPendingOpenPagesCommand() {
  if (!openPagesOverviewKeyState.commandDown || openPagesOverviewKeyState.triggered) return;
  openPagesOverviewKeyState.cancelled = true;
  clearOpenPagesCommandTimer();
}

function initOpenPagesOverview() {
  if (window.__legalKbOpenPagesOverviewReady) return;
  window.__legalKbOpenPagesOverviewReady = true;
  const overview = document.getElementById('open-pages-overview');
  if (!overview) return;
  renderOpenPagesCommandSideSetting();

  overview.addEventListener('click', event => {
    const closeTarget = event.target.closest('[data-overview-close]');
    if (closeTarget) {
      event.preventDefault();
      event.stopPropagation();
      closeOpenPageFromOverview(closeTarget.dataset.overviewClose);
      return;
    }
    const card = event.target.closest('[data-overview-tab-id]');
    if (card) {
      chooseOpenPageFromOverview(card.dataset.overviewTabId);
    } else if (!event.target.closest('[data-overview-category]')) {
      closeOpenPagesOverview();
    }
  });

  overview.addEventListener('keydown', event => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    const closeTarget = event.target.closest?.('[data-overview-close]');
    if (!closeTarget) return;
    event.preventDefault();
    event.stopPropagation();
    closeOpenPageFromOverview(closeTarget.dataset.overviewClose);
  });

  const categoryNav = document.getElementById('open-pages-overview-categories');
  const activateHoveredCategory = event => {
    const category = event.target.closest('[data-overview-category]');
    if (category && category.dataset.overviewCategory !== activeOpenPagesCategoryId) {
      renderOpenPagesOverview(category.dataset.overviewCategory);
    }
  };
  categoryNav?.addEventListener('pointerover', activateHoveredCategory);
  categoryNav?.addEventListener('focusin', activateHoveredCategory);
  categoryNav?.addEventListener('click', activateHoveredCategory);

  window.addEventListener('keydown', event => {
    if (event.key === 'Escape' && overview.classList.contains('open')) {
      event.preventDefault();
      event.stopImmediatePropagation();
      closeOpenPagesOverview();
      return;
    }
    if (!SHORTCUT_WINDOWS && event.key === 'Meta') {
      handleOpenPagesCommandDown({
        repeat: event.repeat,
        code: event.code,
        location: event.location,
        suppress: () => {
          event.preventDefault();
          event.stopImmediatePropagation();
        },
      });
      return;
    }
    cancelPendingOpenPagesCommand();
  }, true);

  window.addEventListener('keyup', event => {
    if (SHORTCUT_WINDOWS || event.key !== 'Meta') return;
    if (openPagesOverviewKeyState.commandCode
        && normalizeOpenPagesCommandCode(event.code, event.location) !== openPagesOverviewKeyState.commandCode) return;
    resetOpenPagesCommandState();
  }, true);

  window.addEventListener('blur', resetOpenPagesCommandState);

  // 各业务页菜单复用该页已有的按钮及其状态，避免右键入口绕过禁用条件。
  const pageContextButtons = {
    [TAB_TYPES.MAIN]: ['添加知识', '探索', '保存视图', '可视化统计'],
    [TAB_TYPES.ARTICLE]: ['编辑正文', '针对本文AI增强', '关联案件', '导出 Word'],
    [TAB_TYPES.RESEARCH_PROJECTS]: ['案件管理', '编辑', '加入当前文章', '发送问题'],
    [TAB_TYPES.AI_ASK]: ['展开历史问答', '发送问题', '案件文件'],
    [TAB_TYPES.CASE_AI]: ['展开历史问答', '发送问题'],
    [TAB_TYPES.FADA_WANG]: ['AI增强', '检测更新', '清空筛选'],
    [TAB_TYPES.INTEREST_CALC]: ['开始计算', '添加利率区间', '下载 Excel 明细表（含公式）'],
    [TAB_TYPES.SUOHAN]: ['下载 Word', '保存到案件文件夹', '保存到历史记录'],
    [TAB_TYPES.POWER_ATTORNEY]: ['生成Word文档', '保存到案件文件夹', '保存到历史记录'],
    [TAB_TYPES.REP_IDENTITY_CERT]: ['生成Word文档', '保存到案件文件夹', '保存到历史记录'],
    [TAB_TYPES.DOCUMENT_BUNDLE]: ['一键生成文书合集', '保存到案件文件夹', '一键上传所函并自动审批'],
    [TAB_TYPES.BUSINESS_APPROVAL]: ['生成Word文档', '保存到案件文件夹'],
    [TAB_TYPES.QUICK_APPROVAL]: ['选择文件', '提交并自动审批', '连接明思'],
    [TAB_TYPES.KB_STATS]: ['近7天', '近30天', '近90天', '知识库整理工作台 ↗'],
    [TAB_TYPES.KNOWLEDGE_EXPAND]: ['开始法律检索', '调整检索范围', '查看监测中心', '全部历史'],
    [TAB_TYPES.LEGAL_KNOWLEDGE]: ['查知识', '5分钟复习', '结论审核', '刷新'],
    [TAB_TYPES.MY_NOTES]: ['新建笔记', '刷新笔记', '导出笔记'],
    [TAB_TYPES.RECOMMENDATIONS]: ['换一批', '打开第一篇'],
    [TAB_TYPES.CASE_MANAGER]: ['新增', '新增系列案件', '案件日历', '刷新'],
    [TAB_TYPES.COURT_DIRECTORY]: ['同步案件资料', '导入公开链接', '上传通讯录照片'],
    [TAB_TYPES.COURT_ONLINE]: ['刷新', '新增'],
    [TAB_TYPES.AUTOMATED_FILING]: ['新建立案任务', '绑定本地文件夹', '刷新材料分类'],
    [TAB_TYPES.MINGSI_MEETING]: ['今天', '检查可用性', '刷新时段'],
    [TAB_TYPES.CASE_FILES]: ['在资源管理器中打开', '在访达中打开', '打开', 'AI增强'],
    [TAB_TYPES.CASE_ARCHIVE]: ['重新扫描', '保存归档清单', '生成电子案卷'],
    [TAB_TYPES.AI_API_MANAGER]: ['刷新状态', '保存默认设置', '保存各功能设置'],
    [TAB_TYPES.OCR_SETTINGS]: ['保存配置', '打开 AI API 管理'],
    [TAB_TYPES.MCP_MANAGER]: ['刷新状态', '查找'],
    [TAB_TYPES.SKILL_MANAGER]: ['添加本地 Skill', '重新扫描'],
    [TAB_TYPES.RECORDING]: ['开始录音', '上传音频', '历史录音'],
    [TAB_TYPES.EMAIL]: ['写信', '查收', '刷新'],
    [TAB_TYPES.QQ_MAIL]: ['写信', '查收', '刷新'],
    [TAB_TYPES.QQ_EXMAIL]: ['写信', '查收', '刷新'],
    [TAB_TYPES.NETEASE_EXMAIL]: ['写信', '查收', '刷新'],
    [TAB_TYPES.INVOICE_CENTER]: ['扫描发票', '新建任务', '导出历史'],
    [TAB_TYPES.DOWNLOAD_CENTER]: ['全部', '生成的文书', '发票中心'],
    [TAB_TYPES.SCANNER_INBOX]: ['刷新', '绑定本地文件夹', '归入案件'],
    [TAB_TYPES.TEAM_EXPENSES]: ['刷新', '新增'],
    [TAB_TYPES.USER_MANUAL]: ['展开目录', '返回顶部'],
    [TAB_TYPES.PERSONAL_CENTER]: ['家庭存款', '家庭收入'],
  };
  const pageContextButton = (scope, text) => [...scope.querySelectorAll('button')].find(button => {
    const labels = [button.textContent, button.getAttribute('aria-label'), button.title]
      .map(value => String(value || '').replace(/\s+/g, ' ').trim());
    return labels.includes(text) && !button.disabled && button.getClientRects().length
      && button.ownerDocument.defaultView.getComputedStyle(button).visibility !== 'hidden';
  });

  let activePageContextMenu = null;
  const showPageContextMenu = (frameWindow, frameDocument, scope, tab, event, selectedText = '') => {
    activePageContextMenu?.__stellaHide?.();
    const styleId = 'stella-page-context-menu-style';
    if (!frameDocument.getElementById(styleId)) {
      const style = frameDocument.createElement('style');
      style.id = styleId;
      style.textContent = `.stella-page-context-menu{position:fixed;z-index:2147483647;min-width:190px;padding:6px;border:1px solid rgba(128,128,135,.22);border-radius:12px;background:var(--panel,#fff);color:var(--text,#1d1d1f);box-shadow:0 16px 45px rgba(30,30,35,.18);font:13px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif}.stella-page-context-menu button{display:block;width:100%;min-height:34px;padding:7px 10px;border:0;border-radius:7px;background:transparent;color:inherit;text-align:left;font:inherit;cursor:pointer}.stella-page-context-menu button:hover,.stella-page-context-menu button:focus-visible{background:var(--kb-theme-soft, rgba(0,0,0,.07));outline:none}html.dark-mode .stella-page-context-menu{background:#29292d;color:#f5f5f7}`;
      frameDocument.head.appendChild(style);
    }
    const menu = frameDocument.createElement('div');
    menu.className = 'stella-page-context-menu';
    menu.setAttribute('role', 'menu');
    // A host-owned hit surface also receives clicks over scriptless mail frames.
    // Iframe pointer events do not bubble into the document hosting this menu.
    const dismissSurface = frameDocument.createElement('div');
    dismissSurface.className = 'stella-page-context-dismiss';
    dismissSurface.style.cssText = 'position:fixed;inset:0;z-index:2147483646;background:transparent;';
    dismissSurface.addEventListener('pointerdown', pointer => {
      pointer.preventDefault();
      hideMenu();
    });
    let onOutside, onEscape;
    const hideMenu = () => {
      dismissSurface.remove();
      menu.remove();
      if (activePageContextMenu === menu) activePageContextMenu = null;
      frameDocument.removeEventListener('pointerdown', onOutside, true);
      frameDocument.removeEventListener('keydown', onEscape, true);
    };
    menu.__stellaHide = hideMenu;
    activePageContextMenu = menu;
    const addAction = (text, action) => {
      const button = frameDocument.createElement('button');
      button.type = 'button';
      button.setAttribute('role', 'menuitem');
      button.textContent = text;
      button.addEventListener('click', () => { hideMenu(); action(); });
      menu.appendChild(button);
    };
    menu.addEventListener('pointerdown', pointer => pointer.preventDefault());
    if (selectedText) {
      addAction('复制', () => {
        navigator.clipboard.writeText(selectedText).catch(() => showToast('复制失败，请使用复制快捷键'));
      });
      if (frameDocument === document && typeof articleSelectionAction === 'function') {
        const ask = articleSelectionAction(event.target?.closest?.('.tab-article-body-text'));
        if (ask) addAction('问 AI', ask);
      }
      [['hearings','开庭提醒'],['preservations','财产保全'],['todos','待办事项'],['appeals','上诉/异议期']].forEach(([kind,label]) => {
        addAction(`AI 智能识别新增${label}`, () => openSelectionReminderRecognition(kind, selectedText));
      });
    }
    const caseRow = !selectedText && tab.type === TAB_TYPES.CASE_MANAGER
      ? event.target.closest('[data-stella-case-id]') : null;
    if (caseRow) {
      const caseId = Number(caseRow.dataset.stellaCaseId);
      const caseTitle = caseRow.dataset.stellaCaseTitle || '案件';
      addAction('查看案件详情', () => frameWindow.openDetail('cases', caseId));
      addAction('打开案件文件', () => frameWindow.openCaseFiles(caseId, caseTitle));
    } else if (!selectedText) {
      (pageContextButtons[tab.type] || []).forEach(text => {
        if (pageContextButton(scope, text)) {
          addAction(text, () => pageContextButton(scope, text)?.click());
        }
      });
      if (!menu.childElementCount) {
        addAction(`刷新「${tab.title || getOpenPageTypeLabel(tab.type)}」`, () => frameWindow.location.reload());
      }
    }
    frameDocument.body.append(dismissSurface, menu);
    const bounds = menu.getBoundingClientRect();
    menu.style.left = `${Math.max(8, Math.min(event.clientX, frameWindow.innerWidth - bounds.width - 8))}px`;
    menu.style.top = `${Math.max(8, Math.min(event.clientY, frameWindow.innerHeight - bounds.height - 8))}px`;
    menu.addEventListener('contextmenu', rightClick => rightClick.preventDefault());
    onOutside = outside => {
      if (!menu.contains(outside.target)) hideMenu();
    };
    onEscape = key => {
      if (key.key === 'Escape') { hideMenu(); event.target?.focus?.(); }
      if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(key.key)) {
        key.preventDefault();
        const buttons = [...menu.querySelectorAll('button')];
        const current = buttons.indexOf(frameDocument.activeElement);
        const index = key.key === 'Home' ? 0 : key.key === 'End' ? buttons.length - 1
          : (current + (key.key === 'ArrowUp' ? -1 : 1) + buttons.length) % buttons.length;
        buttons[index]?.focus();
      }
    };
    frameDocument.addEventListener('pointerdown', onOutside, true);
    frameDocument.addEventListener('keydown', onEscape, true);
  };

  const installSelectionMenu = (frameWindow, frameDocument) => {
    frameDocument.addEventListener('pointerdown', event => {
      if (activePageContextMenu && !activePageContextMenu.contains(event.target)) {
        activePageContextMenu.__stellaHide?.();
      }
    }, true);
    frameDocument.addEventListener('contextmenu', event => {
      // The Word surface handles the live document selection, including
      // formatted clipboard actions which cannot be inferred from window.getSelection().
      if (frameWindow.frameElement?.matches('iframe[data-stella-editor]')) return;
      const target = event.target?.nodeType === 1 ? event.target : event.target?.parentElement;
      if (!target || target.closest('.stella-page-context-menu, input[type="password"], .series-table-wrap[data-series-edit-mode="true"]')) return;
      let selected = frameWindow.getSelection()?.toString() || '';
      if (target.matches('input, textarea') && typeof target.selectionStart === 'number') {
        selected = target.value.slice(target.selectionStart, target.selectionEnd);
      }
      if (!selected.trim()) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      showPageContextMenu(frameWindow, frameDocument, frameDocument, {}, event, selected);
    }, true);
  };
  installSelectionMenu(window, document);
  // WebKit disables document event callbacks inside scriptless mail iframes.
  // The native shell invokes this trusted host function before forwarding its
  // context click. Keep the mail sandbox unchanged and render the menu here.
  window.apexOpenSelectionMenuAtPoint = (xFraction, yFraction) => {
    const x = Math.max(0, Math.min(1, Number(xFraction))) * window.innerWidth;
    const y = Math.max(0, Math.min(1, Number(yFraction))) * window.innerHeight;
    if (!Number.isFinite(x) || !Number.isFinite(y)) return false;
    activePageContextMenu?.__stellaHide?.();
    let sourceWindow = window, sourceDocument = document, localX = x, localY = y;
    let target;
    for (let depth = 0; depth < 12; depth++) {
      target = sourceDocument.elementFromPoint(localX, localY);
      if (target?.tagName !== 'IFRAME') break;
      // Ask the native shell to replay right/control-click into the editor.
      if (target.matches('iframe[data-stella-editor]')) return false;
      try {
        const childDocument = target.contentDocument;
        if (!childDocument?.body) return false;
        const bounds = target.getBoundingClientRect();
        const childWindow = target.contentWindow;
        localX = (localX - bounds.left - target.clientLeft) * childWindow.innerWidth / target.clientWidth;
        localY = (localY - bounds.top - target.clientTop) * childWindow.innerHeight / target.clientHeight;
        sourceWindow = childWindow;
        sourceDocument = childDocument;
      } catch (_) { return false; }
    }
    if (!target || target.tagName === 'IFRAME' || target.closest('input[type="password"], .stella-page-context-menu, .series-table-wrap[data-series-edit-mode="true"]')) return false;
    let selected = sourceWindow.getSelection()?.toString() || '';
    if (target.matches('input, textarea') && typeof target.selectionStart === 'number') {
      selected = target.value.slice(target.selectionStart, target.selectionEnd);
    }
    if (!selected.trim()) return false;
    showPageContextMenu(window, document, document, {}, {clientX:x, clientY:y, target}, selected);
    // Keep focus in the source document so WebKit keeps its selection painted.
    // Arrow keys can still move focus into the menu when requested.
    return true;
  };


  // 键盘事件不会从 iframe 冒泡到主页；为所有同源内嵌界面统一安装桥接，
  // 并持续观察后续新开的页面，避免每个工具页面分别维护一套逻辑。
  const installFrameBridge = iframe => {
    if (iframe?.tagName !== 'IFRAME') return;
    if (iframe.hasAttribute('sandbox') && !iframe.sandbox.contains('allow-same-origin')) return;
    const attach = () => {
      try {
        const frameWindow = iframe.contentWindow;
        const frameDocument = iframe.contentDocument;
        if (!frameWindow || !frameDocument || frameDocument.__legalKbOpenPagesParentBridgeReady) return;
        frameDocument.__legalKbOpenPagesParentBridgeReady = true;
        installSelectionMenu(frameWindow, frameDocument);
        frameWindow.addEventListener('keydown', event => {
          // The editor handles Find and formatting chords in its own document.
          if (iframe.hasAttribute('data-stella-editor') && event.target?.closest?.('.docx-pages')
              && (event.metaKey || event.ctrlKey) && event.key !== 'Meta') {
            cancelPendingOpenPagesCommand();
            return;
          }
          if (window.ApexSearchShortcut?.handle(event, focusCurrentKnowledgeSearch) ||
              handleCustomShortcutEvent(event)) {
            cancelPendingOpenPagesCommand();
            return;
          }
          if (!SHORTCUT_WINDOWS && event.key === 'Meta') {
            handleOpenPagesCommandDown({ repeat: event.repeat, code: event.code, location: event.location });
          } else {
            cancelPendingOpenPagesCommand();
          }
        }, true);
        frameWindow.addEventListener('keyup', event => {
          if (SHORTCUT_WINDOWS || event.key !== 'Meta') return;
          if (openPagesOverviewKeyState.commandCode
              && normalizeOpenPagesCommandCode(event.code, event.location) !== openPagesOverviewKeyState.commandCode) return;
          resetOpenPagesCommandState();
        }, true);
        frameWindow.addEventListener('blur', resetOpenPagesCommandState);
        // WebKit 给 iframe 空白处显示“在新窗口中打开帧框”。业务页自己的
        // contextmenu 优先；未处理的位置提供当前 Stella 页面的操作。
        if (iframe.ownerDocument === document && iframe.closest('.tab-page') && !iframe.hasAttribute('data-stella-editor')) {
          frameDocument.addEventListener('contextmenu', event => {
            if (event.defaultPrevented || event.target?.nodeType !== 1) return;
            if (event.target.closest('input, textarea, select, [contenteditable], a, iframe, .stella-page-context-menu')) return;
            if (frameWindow.getSelection()?.toString()) return;
            const page = iframe.closest('.tab-page');
            const tab = tabState.tabs.find(item => item.id === page?.dataset.tabId);
            if (!tab || tab.type === TAB_TYPES.EXTERNAL) return;
            event.preventDefault();
            showPageContextMenu(frameWindow, frameDocument, frameDocument, tab, event);
          });
        }
        frameDocument.querySelectorAll('iframe').forEach(installFrameBridge);
        new MutationObserver(mutations => {
          mutations.forEach(mutation => mutation.addedNodes.forEach(node => {
            if (node.nodeType !== 1) return;
            if (node.matches('iframe')) installFrameBridge(node);
            node.querySelectorAll?.('iframe').forEach(installFrameBridge);
          }));
        }).observe(frameDocument.body, {childList: true, subtree: true});
      } catch (e) { /* cross-origin frame: its keyboard events are not readable */ }
    };
    iframe.addEventListener('load', attach);
    attach();
  };
  document.querySelectorAll('iframe').forEach(installFrameBridge);
  new MutationObserver(mutations => {
    mutations.forEach(mutation => mutation.addedNodes.forEach(node => {
      if (!(node instanceof Element)) return;
      if (node.matches('iframe')) installFrameBridge(node);
      node.querySelectorAll?.('iframe').forEach(installFrameBridge);
    }));
  }).observe(document.body, { childList: true, subtree: true });
  document.addEventListener('contextmenu', event => {
    if (event.defaultPrevented || event.target?.nodeType !== 1) return;
    if (event.target.closest('input, textarea, select, [contenteditable], a, iframe, .stella-page-context-menu')) return;
    if (window.getSelection()?.toString()) return;
    const page = event.target.closest('.tab-page.active');
    if (!page || page.querySelector('.tab-iframe')) return;
    const tab = tabState.tabs.find(item => item.id === page.dataset.tabId)
      || (page.dataset.tabId === 'main' ? { type: TAB_TYPES.MAIN, title: '首页' } : null);
    if (!tab) return;
    event.preventDefault();
    showPageContextMenu(window, document, tab.type === TAB_TYPES.MAIN ? document : page, tab, event);
  });
}

function getCaseManagerTabForMessageSource(source) {
  const casePage = Array.from(document.querySelectorAll('.tab-page[data-tab-type="case_manager"]'))
    .find(page => page.querySelector('iframe')?.contentWindow === source);
  return casePage
    ? tabState.tabs.find(tab => tab.id === casePage.dataset.tabId && tab.type === TAB_TYPES.CASE_MANAGER)
    : null;
}

function getCaseFilesTabForMessageSource(source) {
  const caseFilePage = Array.from(document.querySelectorAll('.tab-page[data-tab-type="case_files"]'))
    .find(page => page.querySelector('iframe')?.contentWindow === source);
  return caseFilePage
    ? tabState.tabs.find(tab => tab.id === caseFilePage.dataset.tabId && tab.type === TAB_TYPES.CASE_FILES)
    : null;
}

function handleCaseManagerCommandMessage(data) {
  if (SHORTCUT_WINDOWS) return;
  if (data.eventType === 'down') {
    handleOpenPagesCommandDown({ repeat: !!data.repeat, code: data.code || '', location: Number(data.location) || 0 });
  } else if (data.eventType === 'cancel') {
    cancelPendingOpenPagesCommand();
  } else if (data.eventType === 'up' || data.eventType === 'blur') {
    if (data.eventType === 'up' && openPagesOverviewKeyState.commandCode
        && normalizeOpenPagesCommandCode(data.code || '', Number(data.location) || 0)
          !== openPagesOverviewKeyState.commandCode) return;
    resetOpenPagesCommandState();
  }
}

const TAB_DRAG_THRESHOLD = 10;
let tabReorderState = {
  pointerId: null,
  tabId: null,
  startX: 0,
  startY: 0,
  dragging: false,
  moved: false,
  activatedOnPointerDown: false,
  suppressClick: false,
};

function getTabElementById(tabId) {
  return Array.from(document.querySelectorAll('#tab-bar-tabs .tab-item'))
    .find(el => el.dataset.tabId === tabId) || null;
}

function reorderOpenTabState(draggedTabId, targetTabId, placeAfterTarget) {
  if (!draggedTabId || !targetTabId || draggedTabId === targetTabId) return false;
  const fromIndex = tabState.tabs.findIndex(tab => tab.id === draggedTabId);
  const targetIndex = tabState.tabs.findIndex(tab => tab.id === targetTabId);
  if (fromIndex === -1 || targetIndex === -1) return false;

  const [draggedTab] = tabState.tabs.splice(fromIndex, 1);
  let insertIndex = tabState.tabs.findIndex(tab => tab.id === targetTabId);
  if (insertIndex === -1) {
    tabState.tabs.splice(fromIndex, 0, draggedTab);
    return false;
  }
  if (placeAfterTarget) insertIndex += 1;
  tabState.tabs.splice(insertIndex, 0, draggedTab);
  return true;
}

function moveTabElement(draggedEl, targetEl, placeAfterTarget) {
  if (!draggedEl || !targetEl || draggedEl === targetEl) return;
  if (placeAfterTarget) {
    targetEl.insertAdjacentElement('afterend', draggedEl);
  } else {
    targetEl.insertAdjacentElement('beforebegin', draggedEl);
  }
}

function finishTabReorder() {
  const draggedEl = tabReorderState.tabId ? getTabElementById(tabReorderState.tabId) : null;
  const didMove = tabReorderState.moved;
  if (draggedEl) draggedEl.classList.remove('tab-dragging');
  document.body.classList.remove('tab-reordering');

  const shouldSave = tabReorderState.dragging;
  tabReorderState.pointerId = null;
  tabReorderState.tabId = null;
  tabReorderState.startX = 0;
  tabReorderState.startY = 0;
  tabReorderState.dragging = false;
  tabReorderState.moved = false;
  tabReorderState.activatedOnPointerDown = false;

  if (shouldSave) {
    tabReorderState.suppressClick = true;
    saveTabsState();
    if (didMove) markApexReorderCommitted(draggedEl);
    setTimeout(() => { tabReorderState.suppressClick = false; }, 120);
  }
}

function suppressNextTabClick() {
  tabReorderState.suppressClick = true;
  setTimeout(() => { tabReorderState.suppressClick = false; }, 0);
}

/**
 * 返回主视图（首页标签）
 */
function goToMainView() {
  switchTab('main');
}

function openMyNotesTab(options = {}) {
  openTab(TAB_TYPES.MY_NOTES, '我的笔记', options);
}

/**
 * 打开文章详情（作为新标签页）
 */
function openArticleInTab(articleId, title, searchMatch = null) {
  openTab(TAB_TYPES.ARTICLE, title || '文章详情', { articleId }, searchMatch);
}

/**
 * 打开法答网页面
 */
function openFadaWangTab() {
  openTab(TAB_TYPES.FADA_WANG, '法答网精选答问');
}

function navigateFadaTabToItem(tabId, itemId) {
  const page = $(tabId);
  const iframe = page?.querySelector('.tab-iframe');
  if (!iframe || !itemId) return false;
  const doc = iframe.contentDocument;
  const target = `/fada-wang?item=${encodeURIComponent(itemId)}`;
  if (doc?.querySelector(`[data-fada-id="${CSS.escape(itemId)}"]`)) {
    const win = iframe.contentWindow;
    win.history.replaceState(win.history.state, '', target);
    win.jumpToRequestedFadaItem();
    return true;
  }
  // 例如目标被答问筛选条件隐藏时，仅在没有笔记草稿的情况下重载。
  const draft = Array.from(doc?.querySelectorAll('.qa-notes-textarea') || [])
    .find(input => input.value !== input.defaultValue);
  if (draft) {
    showToast('法答网有未保存的笔记，请先处理后再跳转', 'warning');
    draft.focus();
    return false;
  }
  iframe.src = target;
  return true;
}

function openFadaNoteInTab(itemId) {
  if (!itemId) return;
  openTab(TAB_TYPES.FADA_WANG, '法答网精选答问', { itemId });
}
