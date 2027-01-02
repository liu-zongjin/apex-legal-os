
/* ─────────────────────────────────────────────
   初始化
───────────────────────────────────────────── */

function toggleSection(sectionName) {
  if (isSidebarSectionLocked(sectionName)) return;
  const header = document.querySelector(`[onclick="toggleSection('${sectionName}')"]`);
  const content = document.getElementById(`section-${sectionName}`);

  if (!header || !content) return;

  const collapsed = content.classList.toggle('collapsed');
  header.classList.toggle('collapsed', collapsed);
  header.setAttribute('aria-expanded', String(!collapsed));
  content.inert = collapsed;
}

/* ─────────────────────────────────────────────
   侧边栏折叠状态
───────────────────────────────────────────── */
function restoreSidebarLayout(layout) {
  const sidebar = $('sidebar');
  if (!sidebar) return;
  const mobile = window.innerWidth <= 768;
  const collapsed = !mobile && layout.collapsed === true;
  const mobileOpen = mobile && layout.mobileOpen === true;
  sidebar.classList.toggle('collapsed', collapsed);
  sidebar.classList.toggle('mobile-open', mobileOpen);
  document.body.classList.toggle('sidebar-collapsed', collapsed);
  document.body.classList.toggle('mobile-sidebar-open', mobileOpen);
}

/* ─────────────────────────────────────────────
   侧边栏分组拖拽排序
───────────────────────────────────────────── */

const SIDEBAR_ORDER_KEY = 'legal_kb_sidebar_order';
const SORTABLE_SIDEBAR_SECTIONS = Object.freeze(['domain', 'author', 'customLib']);

function getSortableSidebarSections(nav = document.getElementById('sidebar-nav')) {
  if (!nav) return [];
  return Array.from(nav.querySelectorAll('.nav-section[data-section]'))
    .filter(section => SORTABLE_SIDEBAR_SECTIONS.includes(section.dataset.section));
}

function saveSidebarOrder() {
  const order = getSortableSidebarSections().map(section => section.dataset.section);
  try {
    localStorage.setItem(SIDEBAR_ORDER_KEY, JSON.stringify(order));
  } catch (e) {
    console.warn('保存侧边栏分组顺序失败:', e);
  }
}

function restoreSidebarOrder() {
  let detachedSections = [];
  let nav = null;
  let insertionPoint = null;
  try {
    nav = document.getElementById('sidebar-nav');
    if (!nav) return;
    const currentSections = getSortableSidebarSections(nav);
    if (!currentSections.length) return;
    // 必须在把节点移入 DocumentFragment 之前记录其后的锚点。
    // 旧实现使用 currentSections[0] 作为 insertBefore 的锚点，但该节点
    // 已经被 appendChild(fragment) 移出 nav，会抛出 NotFoundError 并使三个分组消失。
    insertionPoint = currentSections[currentSections.length - 1].nextSibling;

    const saved = localStorage.getItem(SIDEBAR_ORDER_KEY);
    const savedOrder = saved ? JSON.parse(saved) : [];
    const validSavedOrder = Array.isArray(savedOrder)
      ? savedOrder.filter((name, index) => SORTABLE_SIDEBAR_SECTIONS.includes(name) && savedOrder.indexOf(name) === index)
      : [];
    const order = [
      ...validSavedOrder,
      ...currentSections.map(section => section.dataset.section)
        .filter(name => !validSavedOrder.includes(name))
    ];
    const sectionsByName = new Map(currentSections.map(section => [section.dataset.section, section]));
    const fragment = document.createDocumentFragment();
    order.forEach(name => {
      const section = sectionsByName.get(name);
      if (section) {
        fragment.appendChild(section);
        detachedSections.push(section);
      }
    });
    nav.insertBefore(fragment, insertionPoint);
    detachedSections = [];
  } catch (e) {
    console.warn('恢复侧边栏分组顺序失败:', e);
    // 即使浏览器遇到异常，也要把已移出的分组放回侧边栏，避免整个标签区消失。
    if (nav && detachedSections.length) {
      const recoveryFragment = document.createDocumentFragment();
      detachedSections.forEach(section => recoveryFragment.appendChild(section));
      nav.insertBefore(recoveryFragment, insertionPoint && insertionPoint.parentNode === nav ? insertionPoint : null);
    }
  }
}

function initSidebarDrag() {
  const nav = document.getElementById('sidebar-nav');
  if (!nav) return;

  let dragSrc = null;
  let sidebarDropCommitted = false;
  const isTagTreeTarget = target => !!(target && target.closest('.tag-category, .tag-item, .tag-drop-zone'));

  // ── 关键修复：默认所有 section 不可拖拽，只有从手柄 mousedown 时才临时开启 ──
  // 这样 dragstart 时 e.target 必然是当前被授权拖拽的 section，无需再判断来源
  getSortableSidebarSections(nav).forEach(sec => {
    sec.removeAttribute('draggable');
    const handle = sec.querySelector('.nav-section-drag-handle');
    if (!handle) return;

    handle.addEventListener('mousedown', () => {
      sec.setAttribute('draggable', 'true');
    });
    // 防止 mouseup 时没有触发 dragend（e.g. 用户点击但不拖拽），也要重置
    handle.addEventListener('mouseup', () => {
      if (!dragSrc) sec.removeAttribute('draggable');
    });
  });

  nav.addEventListener('dragstart', e => {
    // 如果拖拽的是内部标签树，不触发 section 级别的拖拽
    if (isTagTreeTarget(e.target)) return;
    const section = e.target.closest('.nav-section[data-section]');
    // 必须是被手柄 mousedown 授权过 draggable 的 section
    if (!section || !SORTABLE_SIDEBAR_SECTIONS.includes(section.dataset.section) || section.getAttribute('draggable') !== 'true') return;
    dragSrc = section;
    sidebarDropCommitted = false;
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', section.dataset.section);
    setTimeout(() => section.classList.add('dragging'), 0);
  });

  nav.addEventListener('dragend', e => {
    const section = e.target.closest('.nav-section[data-section]');
    if (section) {
      section.classList.remove('dragging');
      section.removeAttribute('draggable');
      if (sidebarDropCommitted) markApexReorderCommitted(section);
    }
    nav.querySelectorAll('.nav-section').forEach(s => s.classList.remove('drag-over'));
    dragSrc = null;
    sidebarDropCommitted = false;
  });

  nav.addEventListener('dragover', e => {
    // 内部标签树拖拽不干扰 section 级别排序
    if (isTagTreeTarget(e.target)) return;
    if (!dragSrc) return;
    e.preventDefault();
    const section = e.target.closest('.nav-section[data-section]');
    nav.querySelectorAll('.nav-section').forEach(s => s.classList.remove('drag-over'));
    if (section && SORTABLE_SIDEBAR_SECTIONS.includes(section.dataset.section) && section !== dragSrc) {
      section.classList.add('drag-over');
    }
    e.dataTransfer.dropEffect = 'move';
  });

  nav.addEventListener('dragleave', e => {
    const section = e.target.closest('.nav-section[data-section]');
    if (section) section.classList.remove('drag-over');
  });

  nav.addEventListener('drop', e => {
    // 内部标签树拖拽不干扰 section 级别排序
    if (isTagTreeTarget(e.target)) return;
    if (!dragSrc) return;
    e.preventDefault();
    const target = e.target.closest('.nav-section[data-section]');
    nav.querySelectorAll('.nav-section').forEach(s => s.classList.remove('drag-over'));
    if (!target || !SORTABLE_SIDEBAR_SECTIONS.includes(target.dataset.section) || target === dragSrc) return;

    // 判断拖拽方向：插到目标前或后
    const targetRect = target.getBoundingClientRect();
    const midY = targetRect.top + targetRect.height / 2;
    const beforeRects = captureApexReorderRects(nav, ':scope > .nav-section');
    if (e.clientY < midY) {
      nav.insertBefore(dragSrc, target);
    } else {
      nav.insertBefore(dragSrc, target.nextSibling);
    }
    sidebarDropCommitted = true;
    animateApexReorder(nav, beforeRects, { skip: dragSrc });
    saveSidebarOrder();
  });
}

function launchWorkspaceForNavigation(url) {
  // 普通刷新、原生壳强制刷新及功能直达继续恢复原工作区。
  const navigation = performance.getEntriesByType?.('navigation')?.[0];
  if (navigation && navigation.type !== 'navigate') return '';
  for (const key of url.searchParams.keys()) {
    if (key.startsWith('open_') || ['reload', 'workspace', 'manual', 'settings'].includes(key)) return '';
  }
  return getLaunchWorkspace();
}

let appStartupComplete = false;
async function initApp() {
  // 最优先恢复主题，防止黑夜模式下页面闪白
  loadKnowledgeColorTheme();
  loadTheme();
  initThemeSync();
  loadBrandLogo();
  applySidebarGreetingVisibility();
  initMobileZoomLock();
  initOpenPagesOverview();

  try { localStorage.removeItem('legal_kb_force_reset'); } catch (_) {}
  // Preserve native-shell and launch parameters when removing a legacy nonce.
  const startupUrl = new URL(location.href);
  if (startupUrl.searchParams.has('_')) {
    startupUrl.searchParams.delete('_');
    history.replaceState(null, '', startupUrl.href);
  }
  state.bodyCache.clear();
  await loadWorkspaceFallback([
    LAUNCH_WORKSPACE_KEY, LAUNCH_WHEN_READY_KEY, LAUNCH_DURATION_KEY,
    WORKSPACE_RELOAD_KEY, SHORTCUT_BINDINGS_KEY, CASE_HOME_LAYOUT_KEY,
  ]);
  window.configureStellaLaunch?.(getLaunchDurationMs(), launchWhenReadyEnabled());
  const launchWorkspace = launchWorkspaceForNavigation(startupUrl);
  const restoredWorkspace = restoreTabsState(launchWorkspace);
  if (!restoredWorkspace) resetTabsToDefault();
  if (launchWorkspace === 'case' && tabState.activeTabId === 'main') {
    openCaseManagerTab({ initialTab: 'home' });
  }
  restoreSettingsReloadState();

  // 恢复侧边栏分组顺序
  restoreSidebarOrder();
  // 初始化侧边栏拖拽排序
  initKnowledgeDirectory();

  // 初始化标签栏点击事件（事件委托）
  initTabBarEvents();
  renderLegalAssistantTools();
  loadLegalAssistantToolOrder();
  initMainPageWheelScroll();
  const settingsOverlay = document.getElementById('settings-modal-overlay');
  settingsOverlay?.addEventListener('click', saveSettingsReloadState);
  settingsOverlay?.addEventListener('input', saveSettingsReloadState);
  settingsOverlay?.querySelector('.settings-modal-body')?.addEventListener('scroll', saveSettingsReloadState, { passive: true });
  window.addEventListener('pagehide', () => {
    saveEditorReloadState();
    saveTabsState();
    flushAllArticleReadPositions();
  });

  // 监听子 iframe 发送的消息（如法答网页面点击标题跳转）
  window.addEventListener('message', (e) => {
    if (e.data && e.data.type === 'openExternalTab') {
      const { url, title } = e.data;
      if (url) {
        openTab(TAB_TYPES.EXTERNAL, title || '外部链接', { url, title });
      }
    } else if (e.origin === location.origin && e.data?.type === 'openCaseResearch') {
      openCaseResearchForCase(e.data.caseId, e.data.section);
    } else if (e.origin === location.origin && e.data?.type === 'openCaseFiles') {
      const sourceCaseTab = getCaseManagerTabForMessageSource(e.source);
      openCaseFilesTab(e.data.caseId, e.data.caseTitle || '案件', sourceCaseTab?.id || '');
    } else if (e.origin === location.origin && e.data?.type === 'apex:open-download-source' && e.data.version === 1) {
      const sourceTab = tabState.tabs.find(item => item.type === TAB_TYPES.DOWNLOAD_CENTER && document.getElementById(item.id)?.querySelector('iframe')?.contentWindow === e.source);
      if (!sourceTab) return;
      const label = String(e.data.source || '');
      const numericId = Number(e.data.caseId || 0);
      const caseId = Number.isSafeInteger(numericId) && numericId > 0 ? numericId : null;
      if (e.data.category === 'mail') {
        if (label.includes('网易')) openNeteaseExmailTab(); else if (label.includes('腾讯企业')) openQqExmailTab(); else openQqMailTab();
      } else if (e.data.category === 'invoice') openInvoiceCenterTab(label.includes('网易') ? 'netease_exmail' : label.includes('腾讯企业') ? 'qq_exmail' : 'qq_mail');
      else if (e.data.category === 'court') openCourtOnlineService();
      else if (e.data.category === 'judicial') sendToCaseManagerReminder({type:'judicialMessages',target:{view:'judicialMessages',item_id:0}});
      else if (e.data.category === 'ai') openAskPanel({noFresh:true});
      else if (e.data.category === 'case') openCaseManagerTab();
      else if (e.data.category === 'archive') openCaseArchiveTab(caseId || 0);
      else if (e.data.category === 'knowledge') { if (label.includes('探索')) openKnowledgeExpandTab(); else switchTab('main'); }
      else if (e.data.category === 'calculator') openInterestCalcTab();
      else if (e.data.category === 'recording') openRecordingTab();
      else if (e.data.category === 'scanner') openScannerInboxTab();
      else if (e.data.category === 'expenses') openTeamExpensesTab();
      else if (e.data.category === 'filing') openAutomatedFilingTab();
      else if (e.data.category === 'settings') openSettingsModal();
      else if (e.data.category === 'document') {
        if (label.includes('所函')) openSuohanTab(caseId); else if (label.includes('授权委托书')) openPowerAttorneyTab(caseId);
        else if (label.includes('法定代表人')) openRepIdentityCertTab(caseId); else if (label.includes('业务审批')) openBusinessApprovalTab(caseId); else openDocumentBundleTab(caseId);
      }
    } else if (e.origin === location.origin && e.data?.type === 'apex:open-download-center' && e.data.version === 1) {
      const sourceTab = tabState.tabs.find(item => document.getElementById(item.id)?.querySelector('iframe')?.contentWindow === e.source);
      if (sourceTab) openDownloadCenterTab();
    } else if (e.origin === location.origin && e.data?.type === 'apex:open-court-downloads' && e.data.version === 1) {
      const sourceTab = tabState.tabs.find(item => document.getElementById(item.id)?.querySelector('iframe')?.contentWindow === e.source);
      if (sourceTab && [TAB_TYPES.COURT_ONLINE, TAB_TYPES.DOWNLOAD_CENTER].includes(sourceTab.type)) {
        openTab(TAB_TYPES.COURT_DOWNLOADS, '卷宗下载进度', {jobId: String(e.data.jobId || '')});
      }
    } else if (e.origin === location.origin && e.data?.type === 'apex:open-calculator-memo' && e.data.version === 1) {
      if (!getCaseManagerTabForMessageSource(e.source)) return;
      const memoId = Number(e.data.memoId);
      if (Number.isSafeInteger(memoId) && memoId > 0) openTab(TAB_TYPES.INTEREST_CALC, '计算工具', {memoId});
    } else if (e.origin === location.origin && e.data?.type === 'apex:calculator-memo-saved' && e.data.version === 1) {
      if (!tabState.tabs.some(tab => tab.type === TAB_TYPES.INTEREST_CALC &&
        document.getElementById(tab.id)?.querySelector('iframe')?.contentWindow === e.source)) return;
      for (const tab of tabState.tabs.filter(tab => tab.type === TAB_TYPES.CASE_MANAGER)) {
        document.getElementById(tab.id)?.querySelector('iframe')?.contentWindow?.postMessage(e.data, location.origin);
      }
    } else if (e.origin === location.origin && e.data?.type === 'apex:open-case-workflows' && e.data.version === 1) {
      if (!getCaseManagerTabForMessageSource(e.source)) return;
      openCaseWorkflowsTab(e.data.caseId, e.data.caseTitle || '');
    } else if (e.origin === location.origin && e.data?.type === 'apex:organizer-updated' && e.data.version === 1) {
      const source = getCaseFilesTabForMessageSource(e.source);
      const id = e.data.caseId;
      if (!source?.data?.organizer || !Number.isSafeInteger(id) || id !== source.data.caseId) return;
      for (const tab of tabState.tabs) {
        if (tab.type !== TAB_TYPES.CASE_FILES || tab.data?.organizer || tab.data?.caseId !== id) continue;
        document.getElementById(tab.id)?.querySelector('iframe.case-files-frame')?.contentWindow?.postMessage(
          {type:'apex:organizer-updated', version:1, caseId:id}, location.origin);
      }
    } else if (e.origin === location.origin && e.data?.type === 'apex:check-case-document' && e.data.version === 1) {
      const source = getCaseFilesTabForMessageSource(e.source);
      const {caseId, path} = e.data;
      if (!source || source.id !== tabState.activeTabId || source.data.caseId !== caseId ||
          !Number.isSafeInteger(caseId) || caseId <= 0 || !['localhost','127.0.0.1','[::1]'].includes(location.hostname) ||
          typeof path !== 'string' || !path || path !== e.source.selectedFactDocument?.()) return;
      // Keep the path on this new frame only. Reusing a workbench could overwrite an unfinished draft.
      openTab(TAB_TYPES.CASE_WORKFLOWS, '核对文书事实', {
        caseId, mode:'fact', returnTabId:source.id, liveTask:{kind:'fact_draft', caseId, path}
      });
    } else if (e.origin === location.origin && e.data?.type === 'apex:case-inbox-back' && e.data.version === 1) {
      const mail = document.getElementById(tabState.activeTabId)?.querySelector('iframe.qq-mail-frame');
      if (!mail?.caseInboxTabId || mail.contentWindow !== e.source) return;
      const target = tabState.tabs.find(tab => tab.id === mail.caseInboxTabId && tab.type === TAB_TYPES.CASE_MANAGER);
      if (target) switchTab(target.id);
      else activateCaseHome();
    } else if (e.origin === location.origin && e.data?.type === 'apex:case-hub-back' && e.data.version === 1) {
      const hub = tabState.tabs.find(tab => tab.id === tabState.activeTabId && tab.type === TAB_TYPES.CASE_WORKFLOWS);
      if (!hub || !e.source || document.getElementById(hub.id)?.querySelector('iframe')?.contentWindow !== e.source) return;
      const target = hub.data?.returnTabId;
      if (target === 'main' || (target !== hub.id && tabState.tabs.some(tab => tab.id === target))) switchTab(target);
      else activateCaseHome();
    } else if (e.origin === location.origin && ['apex:case-hub-knowledge', 'apex:case-hub-research-history'].includes(e.data?.type) && e.data.version === 1) {
      const tab = tabState.tabs.find(item => item.type === TAB_TYPES.CASE_WORKFLOWS && document.getElementById(item.id)?.querySelector('iframe')?.contentWindow === e.source);
      const caseId = Number(e.data.caseId);
      if (!tab || !Number.isSafeInteger(caseId) || caseId <= 0 || Number(tab.data?.caseId) !== caseId) return;
      if (e.data.type === 'apex:case-hub-knowledge') openCaseHubKnowledge(caseId, String(e.data.caseTitle || '当前案件'), e.data.scope, e.data.timelinePaths);
    } else if (e.origin === location.origin && e.data?.type === 'apex:workflow-open-article' && e.data.version === 1) {
      const tab = tabState.tabs.find(item => item.type === TAB_TYPES.CASE_WORKFLOWS && document.getElementById(item.id)?.querySelector('iframe')?.contentWindow === e.source);
      const articleId = Number(e.data.articleId);
      if (tab && Number.isSafeInteger(articleId) && articleId > 0) openTab(TAB_TYPES.ARTICLE, '知识库文章', {articleId});
    } else if (e.origin === location.origin && e.data?.type === 'apex:case-workflow-case-selected' && e.data.version === 1) {
      const tab = tabState.tabs.find(item => item.type === TAB_TYPES.CASE_WORKFLOWS && document.getElementById(item.id)?.querySelector('iframe')?.contentWindow === e.source);
      if (tab) { tab.data = {...(tab.data || {}), caseId:Number(e.data.caseId)}; tab.title = `${e.data.caseTitle || '案件'} · 案件中台`; saveTabsState(); renderTabs(); }
    } else if (e.origin === location.origin && e.data?.type === 'apex:case-workflow-mode-changed' && e.data.version === 1) {
      const tab = tabState.tabs.find(item => item.type === TAB_TYPES.CASE_WORKFLOWS && document.getElementById(item.id)?.querySelector('iframe')?.contentWindow === e.source);
      const mode = e.data.mode;
      if (tab && Number(tab.data?.caseId || 0) === Number(e.data.caseId) &&
          ['', 'tasks', 'research', 'visualization', 'fact', 'evidence', 'knowledge'].includes(mode)) {
        tab.data = {...(tab.data || {}), activeMode:mode};
        saveTabsState();
      }
    } else if (e.origin === location.origin && e.data?.type === 'apex:open-automated-filing') {
      const caseId = Number(e.data.caseId);
      if (Number.isSafeInteger(caseId) && caseId > 0) openAutomatedFilingTab(caseId);
    } else if (e.origin === location.origin && e.data?.type === 'apex:open-case-archive') {
      openCaseArchiveTab(e.data.caseId, e.data.caseTitle || '');
    } else if (e.origin === location.origin && e.data?.type === 'apex:return-home') {
      switchTab('main');
    } else if (e.origin === location.origin && e.data?.type === 'apex:open-case-manager') {
      const caseId = Number(e.data.caseId);
      openCaseManagerTab(Number.isSafeInteger(caseId) && caseId > 0 ? {caseId} : {});
    } else if (e.origin === location.origin && e.data?.type === 'apex:case-archive-case-selected') {
      const tab = tabState.tabs.find(item => item.type === TAB_TYPES.CASE_ARCHIVE &&
        document.getElementById(item.id)?.querySelector('iframe')?.contentWindow === e.source);
      if (tab) {
        tab.data = { ...(tab.data || {}), caseId: Number(e.data.caseId || 0) };
        tab.title = `${e.data.caseTitle || '案件'} · 案卷归档`;
        saveTabsState();
        renderTabs();
      }
    } else if (e.origin === location.origin && e.data?.type === 'openCaseFilesAsk') {
      const context = e.data.context || null;
      if (!context?.caseId || !Array.isArray(context.paths) || !context.paths.length) {
        showToast('没有可用于问答的案件文件', 'warning');
        return;
      }
      askContext = context;
      askSourceMode = sourceModeForAskContext(context);
      openAskPanel();
    } else if (e.origin === location.origin && e.data?.type === 'openCaseAuthorizationTool') {
      const caseId = Number(e.data.caseId || 0);
      if (e.data.tool === 'power-attorney') openPowerAttorneyTab(caseId);
      else if (e.data.tool === 'suohan') openSuohanTab(caseId);
      else if (e.data.tool === 'rep-identity-cert') openRepIdentityCertTab(caseId);
      else if (e.data.tool === 'document-bundle') openDocumentBundleTab(caseId);
    } else if (e.origin === location.origin && e.data?.type === 'openInvoiceCenter') {
      openInvoiceCenterTab(e.data.account || 'qq_mail');
    } else if (e.origin === location.origin && e.data?.type === 'openPagesCommandKey') {
      if (!getCaseManagerTabForMessageSource(e.source) && !getCaseFilesTabForMessageSource(e.source)) return;
      handleCaseManagerCommandMessage(e.data);
    } else if (e.origin === location.origin && e.data?.type === 'caseManagerContext') {
      const caseTab = getCaseManagerTabForMessageSource(e.source);
      if (!caseTab) return;
      const caseId = Number(e.data.caseId || 0);
      const caseTitle = String(e.data.caseTitle || '').trim();
      const nextData = {
        ...(caseTab.data || {}),
        pageKey: String(e.data.pageKey || ''),
        contextLabel: String(e.data.contextLabel || e.data.pageLabel || '案件列表'),
        pageLabel: String(e.data.pageLabel || '案件管理'),
        detailLabel: String(e.data.detailLabel || '')
      };
      document.getElementById(caseTab.id)?.classList.toggle('case-home-page', nextData.pageKey === 'home');
      // 只有明确打开案件详情时才保留案件名称；返回列表或其他功能页时要清除，
      // 否则旧案件名称会错误地留在新的页面上。
      if (caseId > 0 && caseTitle) {
        nextData.caseId = caseId;
        nextData.caseTitle = caseTitle;
        // 直达参数只用于首次打开。之后按当前抽屉恢复，用户关闭后不再重开。
        if (nextData.viewState?.caseId) {
          nextData.viewState = { ...nextData.viewState };
          delete nextData.viewState.caseId;
        }
      } else {
        delete nextData.caseId;
        delete nextData.caseTitle;
      }
      // Repeated dashboard updates often report the same selection.
      if (['pageKey', 'contextLabel', 'pageLabel', 'detailLabel', 'caseId', 'caseTitle', 'viewState']
          .every(key => nextData[key] === caseTab.data?.[key])) return;
      caseTab.data = nextData;
      renderTabs();
      saveTabsState();
    } else if (e.origin === location.origin && e.data?.type === 'caseManagerViewState') {
      const caseTab = getCaseManagerTabForMessageSource(e.source);
      if (!caseTab) return;
      const seriesId = Number(e.data.seriesId || 0);
      caseTab.data = {
        ...(caseTab.data || {}),
        viewState: Number.isSafeInteger(seriesId) && seriesId > 0 ? {
          seriesId,
          seriesTab: ['overview', 'public'].includes(e.data.seriesTab) ? e.data.seriesTab : 'children',
          bodyScrollTop: Math.max(0, Number(e.data.bodyScrollTop || 0)),
          tableScrollTop: Math.max(0, Number(e.data.tableScrollTop || 0)),
          tableScrollLeft: Math.max(0, Number(e.data.tableScrollLeft || 0)),
        } : null,
      };
      saveTabsState();
    } else if (e.origin === location.origin && e.data?.type === 'apex:knowledge-close-article-claim' && e.data.version === 1) {
      const claimTab = tabState.tabs.find(tab => tab.id === tabState.activeTabId
        && tab.type === TAB_TYPES.LEGAL_KNOWLEDGE && tab.data?.sourceArticleTabId);
      if (claimTab && document.getElementById(claimTab.id)?.querySelector('.legal-knowledge-frame')?.contentWindow === e.source) {
        closeTab(claimTab.id);
      }
    } else if (e.origin === location.origin && e.data?.type === 'apex:knowledge-prefill-ask') {
      const sourceTab = tabState.tabs.find(tab =>
        tab.type === TAB_TYPES.LEGAL_KNOWLEDGE &&
        document.getElementById(tab.id)?.querySelector('iframe')?.contentWindow === e.source);
      if (!sourceTab || e.data.version !== 1 || typeof e.data.question !== 'string') return;
      const question = e.data.question.trim().slice(0, 6000);
      if (!question) return;
      openAskPanel({ noFresh: true });
      const input = document.getElementById('ask-input');
      if (input) {
        input.value = input.value ? `${input.value}\n\n${question}` : question;
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.focus();
      }
    } else if (e.origin === location.origin && e.data?.type === 'apex:open-case-reading-note' && e.data.version === 1) {
      const sourceTab = getCaseManagerTabForMessageSource(e.source);
      if (!sourceTab) return;
      const articleId = Number(e.data.articleId), noteId = Number(e.data.noteId), caseId = Number(e.data.caseId);
      if (![articleId, noteId, caseId].every(id => Number.isSafeInteger(id) && id > 0)) return;
      openArticleAndHighlightNote(articleId, noteId);
      const articleTab = tabState.tabs.find(tab => tab.type === TAB_TYPES.ARTICLE && Number(tab.data?.articleId) === articleId);
      if (articleTab) { articleTab.data.caseReadingReturn = {tabId: sourceTab.id, caseId}; saveTabsState(); }
    } else if (e.origin === location.origin && e.data?.type === 'openKnowledgeSource') {
      const articleId = Number(e.data.articleId || 0);
      if (!articleId) return;
      state.pendingScrollOffset = Number.isFinite(Number(e.data.charStart)) ? Number(e.data.charStart) : null;
      state.pendingCitationQuote = e.data.quote || null;
      state.pendingHighlight = state.pendingScrollOffset === null ? (e.data.quote || null) : null;
      openArticleInTab(articleId, e.data.title || '文章详情');
    } else if (e.origin === location.origin && e.data?.type === 'setTheme') {
      state.darkMode = !!e.data.dark;
      applyTheme();
      saveTheme();
    }
  });

  const launchParams = new URLSearchParams(location.search);
  if (launchParams.has('open_fada_ai')) {
    try {
      const launch = JSON.parse(launchParams.get('open_fada_ai'));
      window.setTimeout(() => openFadaAiWorkspace(launch.context, launch.question), 0);
    } catch (_) { /* Ignore malformed launch context. */ }
    launchParams.delete('open_fada_ai');
    const query = launchParams.toString();
    history.replaceState(null, '', `${location.pathname}${query ? `?${query}` : ''}${location.hash}`);
  }
  if (launchParams.get('open_ai') === '1') {
    launchParams.delete('open_ai');
    history.replaceState(null, '', `${location.pathname}${launchParams.toString() ? '?' + launchParams.toString() : ''}${location.hash}`);
    window.setTimeout(() => openAskPanel({ noFresh: true }), 0);
  }
  const launchReadingArticle = Number(launchParams.get('open_reading_article') || 0);
  const launchReadingNote = Number(launchParams.get('open_reading_note') || 0);
  if (Number.isSafeInteger(launchReadingArticle) && launchReadingArticle > 0) {
    const askArticle = launchParams.get('ask_article') === '1';
    launchParams.delete('open_reading_article'); launchParams.delete('open_reading_note'); launchParams.delete('ask_article');
    const query = launchParams.toString();
    history.replaceState(null, '', `${location.pathname}${query ? `?${query}` : ''}${location.hash}`);
    window.setTimeout(() => {
      if (Number.isSafeInteger(launchReadingNote) && launchReadingNote > 0) {
        openArticleAndHighlightNote(launchReadingArticle, launchReadingNote);
      } else if (askArticle) {
        openArticleAskPanel(launchReadingArticle);
      } else {
        openArticleInTab(launchReadingArticle, '文章详情');
      }
    }, 0);
  }
  const launchResearchCaseId = Number(launchParams.get('open_case_research') || 0);
  if (launchResearchCaseId) {
    const launchResearchSection = launchParams.get('section') === 'memo' ? 'memo' : 'ledger';
    launchParams.delete('open_case_research');
    launchParams.delete('section');
    const cleanQuery = launchParams.toString();
    history.replaceState(null, '', `${location.pathname}${cleanQuery ? `?${cleanQuery}` : ''}${location.hash}`);
    window.setTimeout(() => openCaseResearchForCase(launchResearchCaseId, launchResearchSection), 0);
  }
  const launchCaseFilesId = Number(launchParams.get('open_case_files') || 0);
  if (launchCaseFilesId) {
    const launchCaseFilesTitle = launchParams.get('title') || '案件';
    launchParams.delete('open_case_files');
    launchParams.delete('title');
    const cleanQuery = launchParams.toString();
    history.replaceState(null, '', `${location.pathname}${cleanQuery ? `?${cleanQuery}` : ''}${location.hash}`);
    window.setTimeout(() => openCaseFilesTab(launchCaseFilesId, launchCaseFilesTitle), 0);
  }
  const launchCaseArchiveId = Number(launchParams.get('open_case_archive') || 0);
  if (launchCaseArchiveId) {
    launchParams.delete('open_case_archive');
    const cleanQuery = launchParams.toString();
    history.replaceState(null, '', `${location.pathname}${cleanQuery ? `?${cleanQuery}` : ''}${location.hash}`);
    window.setTimeout(() => openCaseArchiveTab(launchCaseArchiveId), 0);
  }

  // 恢复排序模式偏好
  state.sortMode = loadSortModePreference();
  // 恢复文章列表密度偏好
  state.articleDensity = loadArticleDensityPreference();
  // 恢复默认搜索范围偏好
  initSearchScopeMenu();
  initSmartSearchTooltip();
  applySearchScopePreference();
  // 恢复每页文章数量偏好
  state.pageSize = loadArticlePageSizePreference();
  applyArticleDensity();
  const initialServerProbe = isServerReachable(5000);
  const [, , hasOfflineCases, quickProbe] = await Promise.all([
    initArticleOfflineSupport(), initCaseResearchOfflineSupport(), hasCaseManagerOfflineSnapshot(),
    Promise.race([
      initialServerProbe.then(online => ({ settled: true, online })),
      new Promise(resolve => setTimeout(() => resolve({ settled: false, online: false }), 250)),
    ]),
  ]);
  const serverReachable = quickProbe.settled ? quickProbe.online : null;
  if (quickProbe.settled) applyServerConnectionState(serverReachable, !serverReachable);
  if (!quickProbe.settled) {
    initialServerProbe.then(online => handleServerProbeResult(online, false)).catch(() => {});
  }
  startConnectivityMonitor();
  startSmartHibernationMonitor();
  if (serverReachable) {
    syncPendingKnowledgeLinks(true);
    scheduleOfflineSnapshotRefresh({ delay: 30000 });
  }
  renderPendingKnowledgeQueue();
  try {
    state.healthFilter = sessionStorage.getItem(HEALTH_FILTER_KEY) || null;
  } catch (e) {
    state.healthFilter = null;
  }
  initKeyboardShortcuts();
  // Give the list and reminders a connection before requesting sidebar counts.
  const initialArticles = loadArticles().catch(error => console.warn('文章列表加载失败:', error));
  initHomeReminderCenter();
  void syncSavedViewsFromServer().catch(() => {});
  syncSearchScopeFromServer();
  const startupMetadata = serverReachable !== false
    ? Promise.allSettled([loadStats(), loadDomains(), loadAuthors(), loadCustomTags()])
    : Promise.allSettled([loadDomains(true), loadAuthors(true), loadTagGroups(true), loadLawDirectory(true)]);
  // 设置文本选中功能
  setupTextSelection();
  // 渲染视图切换按钮
  renderListViewToggle();
  // 渲染排序模式按钮
  renderSortModeToggle();
  // 渲染文章列表密度控件
  renderArticleDensityControl();
  // 今日推荐首页模块
  applyHomeRecommendationVisibility();

  if (launchParams.get('workspace') === 'cases') {
    launchParams.delete('workspace');
    const cleanQuery = launchParams.toString();
    history.replaceState(null, '', `${location.pathname}${cleanQuery ? `?${cleanQuery}` : ''}${location.hash}`);
    const existingCaseTab = tabState.tabs.find(tab => tab.type === TAB_TYPES.CASE_MANAGER);
    if (existingCaseTab) switchTab(existingCaseTab.id);
    else openCaseManagerTab();
  }
  // Restored tabs and direct links can open independently of the home list.
  if (tabState.activeTabId === 'main' && !launchParams.has('open_article')) await initialArticles;
  appStartupComplete = true;
  openRequestedExtensionSettings();
  window.dispatchEvent(new CustomEvent('apex:app-ready'));
  const startupOffline = (await startupMetadata).some(result => result.status === 'rejected');
  if (!restoredWorkspace && hasOfflineCases && (serverReachable === false || startupOffline) && tabState.activeTabId === 'main') {
    openCaseManagerTab();
  }
}

function initMobileZoomLock() {
  // A frame's events do not bubble to its parent. Cover existing and future
  // same-origin documents without polling or observing document mutations.
  // Cancel only the browser default after the local canvas has handled it.
  function preventBrowserZoom(e) {
    if (e.defaultPrevented || !e.cancelable) return;
    if (e.type === 'wheel' && !e.ctrlKey && !e.metaKey) return;
    if (e.type === 'keydown' && ((!e.ctrlKey && !e.metaKey) || e.altKey || e.isComposing ||
        !['+', '=', '-', '0'].includes(e.key))) return;
    if (e.type === 'touchmove' && !(e.touches?.length > 1)) return;
    e.preventDefault();
  }
  function bindFrame(frame) {
    // WebKit logs a security violation even when reading contentDocument
    // merely returns null. Never probe an opaque or external workspace.
    if (frame.hasAttribute('sandbox') && !frame.sandbox.contains('allow-same-origin')) return;
    const src = frame.src;
    if (!frame.hasAttribute('srcdoc') && src && !src.startsWith('about:blank')) {
      try { if (new URL(src, frame.baseURI).origin !== location.origin) return; }
      catch (_) { return; }
    }
    // A same-origin URL may have redirected or started another navigation.
    try {
      const child = frame.contentDocument;
      if (child) bind(child);
    } catch (error) {
      if (error.name !== 'SecurityError') throw error;
    }
  }
  function onLoad(e) {
    if (e.target.localName === 'iframe') bindFrame(e.target);
  }
  function bind(doc) {
    if (doc.__legalKbMobileZoomLocked) return;
    doc.__legalKbMobileZoomLocked = true;
    for (const type of ['wheel', 'keydown', 'gesturestart', 'gesturechange', 'gestureend', 'touchmove']) {
      doc.addEventListener(type, preventBrowserZoom, { passive: false });
    }
    doc.addEventListener('load', onLoad, true);
    doc.querySelectorAll('iframe').forEach(bindFrame);
  }
  bind(document);
}

const WORKSPACE_RELOAD_KEY = 'legal_kb_tabs';
const EDITOR_RELOAD_KEY = 'stella.editor.reload.v1';

// Only the foreground editor resumes on reload in this window. Never put
// Word content, names or file paths in the cross-window workspace snapshot.
function saveEditorReloadState() {
  try {
    sessionStorage.removeItem(EDITOR_RELOAD_KEY);
    const active = tabState.tabs.find(t => t.id === tabState.activeTabId);
    const taskTab = active?.type === TAB_TYPES.DOCUMENT_EDITOR;
    const scope = taskTab ? $(active.id) : $('edit-body-modal');
    if (!taskTab && !scope?.classList.contains('open')) return;
    const frame = scope?.querySelector('iframe[data-stella-editor]:not([hidden])');
    const editor = frame?.stellaDocument?.reloadState?.();
    if (!editor || !(taskTab ? editor.task : editor.articleId)) return;
    const tabId = taskTab ? active.data.returnTabId : tabState.activeTabId;
    sessionStorage.setItem(EDITOR_RELOAD_KEY, JSON.stringify({
      ...editor, detail: !taskTab && _bodyEditorReturnContext?.type === 'detail',
      tabId: tabState.tabs.some(t => t.id === tabId) ? tabId : 'main',
      reload: new URL(location.href).searchParams.get('reload')
    }));
  } catch (error) { console.warn('无法保存编辑位置', error.name); }
}

function takeEditorReloadState() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(EDITOR_RELOAD_KEY) || 'null');
    sessionStorage.removeItem(EDITOR_RELOAD_KEY);
    if (!saved) return;
    const nav = performance.getEntriesByType?.('navigation')?.[0];
    const reload = new URL(location.href).searchParams.get('reload');
    if (!nav || nav.type === 'reload' || (reload && saved.reload !== reload)) return saved;
  } catch (_) { /* Session storage can be unavailable. Restore the reader instead. */ }
}

// WKWebView's menu and automatic refresh can bypass beforeunload. A local
// file has no reopenable handle. Never silently discard it or a background edit.
window.stellaPrepareEditorReload = function () {
  for (const frame of document.querySelectorAll('iframe[data-stella-editor]')) {
    const host = frame.stellaDocument;
    if (!host) continue;
    if (!host.article && !host.taskDraft) {
      showToast('外部文稿仅在当前窗口保留，请先导出并关闭文稿再刷新。', 'warning');
      return false;
    }
    if (host.canReload?.() === false) {
      showToast('编辑器有未保存的更改或操作尚未完成，请先保存或处理后再刷新。', 'warning');
      return false;
    }
  }
  saveEditorReloadState();
  return true;
};

// The reader reloads by ID through the online/offline article adapter. Keep
// the full object on the live tab only, including when reading older snapshots.
function workspaceTabSnapshot(tab) {
  if (tab.type !== TAB_TYPES.ARTICLE || !tab.data?.article) return tab;
  const {article, ...data} = tab.data;
  return {...tab, data};
}

function saveTabsState() {
  let snapshot;
  try {
    // Task versions are reopened separately in the same window only.
    const active = tabState.tabs.find(tab => tab.id === tabState.activeTabId);
    snapshot = JSON.stringify({
      tabs: tabState.tabs.filter(tab => tab.type !== TAB_TYPES.DOCUMENT_EDITOR).map(workspaceTabSnapshot),
      activeTabId: active && active.type === TAB_TYPES.DOCUMENT_EDITOR ? active.data.returnTabId : tabState.activeTabId,
      tabCounter: tabState.tabCounter,
      sidebarState: {
        collapsed: $('sidebar')?.classList.contains('collapsed') || false,
        mobileOpen: $('sidebar')?.classList.contains('mobile-open') || false,
      },
    });
  } catch (_) { return; }
  // The current window wins on reload. A new WebView reads the persisted copy.
  let stale;
  try {
    sessionStorage.setItem(WORKSPACE_RELOAD_KEY, snapshot);
  } catch (_) {
    try { stale = sessionStorage.getItem(WORKSPACE_RELOAD_KEY); } catch (_) { /* 存储不可访问 */ }
  }
  void writeWorkspaceValue(WORKSPACE_RELOAD_KEY, snapshot).then(() => {
    // 持久副本写成功后，避免刷新时旧窗口快照覆盖新标签。异步期间的新快照要保留。
    if (stale && sessionStorage.getItem(WORKSPACE_RELOAD_KEY) === stale) {
      sessionStorage.removeItem(WORKSPACE_RELOAD_KEY);
    }
  }).catch(error => console.warn('无法保存跨窗口标签状态', error?.name));
}

function readSavedTabsState() {
  for (const get of [() => sessionStorage.getItem(WORKSPACE_RELOAD_KEY), () => readWorkspaceValue(WORKSPACE_RELOAD_KEY)]) {
    try {
      const saved = JSON.parse(get() || 'null');
      if (Array.isArray(saved?.tabs)) return saved;
    } catch (_) { /* Fall through to the next store. */ }
  }
  return null;
}

function restoreTabsState(launchWorkspace = '') {
  try {
    const editor = takeEditorReloadState();
    const state = readSavedTabsState();
    if (!state) return false;
    const activeLegacyResearch = state.tabs.find(tab => tab?.id === state.activeTabId && tab.type === TAB_TYPES.RESEARCH_PROJECTS);
    let restoredTabs = state.tabs.filter(tab => tab && tab.type !== 'oa_system' && tab.type !== TAB_TYPES.RESEARCH_PROJECTS)
      .map(workspaceTabSnapshot);

    // 合并旧会话中的案件计算记录与普通计算工具标签。
    const calculatorTabs = restoredTabs.filter(tab => tab.type === TAB_TYPES.INTEREST_CALC);
    const keptCalculator = calculatorTabs.find(tab => tab.id === state.activeTabId) || calculatorTabs[0];
    restoredTabs = restoredTabs.filter(tab => tab.type !== TAB_TYPES.INTEREST_CALC || tab === keptCalculator);

    // 旧会话可能保留了重复打开的法院通讯录。
    const courtDirectoryTabs = restoredTabs.filter(tab => tab.type === TAB_TYPES.COURT_DIRECTORY);
    if (courtDirectoryTabs.length > 1) {
      const keptCourtDirectoryTab = courtDirectoryTabs.find(tab => tab.id === state.activeTabId)
        || courtDirectoryTabs[0];
      restoredTabs = restoredTabs.filter(tab =>
        tab.type !== TAB_TYPES.COURT_DIRECTORY || tab.id === keptCourtDirectoryTab.id
      );
    }

    // 工具已扩展为利息、诉讼仲裁费及风险代理律师费计算；同步迁移旧会话中保存的标签标题。
    // 法院在线服务更名为“一张网”，同步迁移旧会话中已打开标签的标题。
    restoredTabs.forEach(tab => {
      if (tab.type === TAB_TYPES.WORKBUDDY_MANAGER) tab.title = window.StellaTaskCenter?.name || 'AI扩展任务中心';
      if (tab.type === TAB_TYPES.INTEREST_CALC) tab.title = '计算工具';
      if (tab.type === TAB_TYPES.COURT_ONLINE) tab.title = '一张网';
      if (tab.type === TAB_TYPES.QQ_EXMAIL) tab.title = '腾讯企业邮箱 · 邮件管理';
    });
    
    // 恢复标签状态
    tabState.tabs = restoredTabs;
    tabState.activeTabId = state.activeTabId || 'main';
    if (launchWorkspace) {
      // 冷启动只切换前台标签，保留每个独立工作区。没有空闲首页时另开一页。
      const home = launchWorkspace === 'case' && restoredTabs.find(isAvailableCaseHome);
      tabState.activeTabId = home?.id || 'main';
    }
    if (tabState.activeTabId !== 'main' && !restoredTabs.some(tab => tab.id === tabState.activeTabId)) {
      tabState.activeTabId = 'main';
    }
    tabState.tabCounter = state.tabCounter || 0;
    normalizeCaseManagerTabs();
    
    restoredTabs
      .filter(tab => tab.type === TAB_TYPES.LEGAL_KNOWLEDGE && Number(tab.data?.claimId || 0) > 0)
      .forEach(tab => updateLegalKnowledgeTabTitle(tab.id, tab.data.claimId));
    
    const editorReload = !launchWorkspace && editor?.tabId === tabState.activeTabId ? editor : null;
    if (tabState.activeTabId !== 'main') {
      const activeTab = restoredTabs.find(tab => tab.id === tabState.activeTabId);
      if (activeTab) createTabPage(activeTab, null, { restored: true, editorReload });
    } else {
      const mainPage = $('tab-page-main');
      if (mainPage) mainPage.classList.add('active');
    }
    
    // 切换到活动标签页
    const restoreSidebar = !launchWorkspace || tabState.activeTabId === state.activeTabId;
    switchTab(tabState.activeTabId, { sidebarState: restoreSidebar ? state.sidebarState : undefined });
    if (editorReload?.task) restoreDocumentEditorTab(editorReload);
    else if (editorReload?.detail && !shouldUseTabbedArticleReader()) restoreDetailEditor(editorReload);
    if (activeLegacyResearch && !launchWorkspace) {
      const caseId = Number(activeLegacyResearch.data?.caseId || 0);
      setTimeout(() => openCaseWorkflowsTab(caseId, '', 'research'), 0);
    }
    return true;
  } catch (e) {
    console.warn('恢复标签页状态失败:', e);
    return false;
  }
}

/**
 * 重置标签页到默认状态（主页）
 */
function resetTabsToDefault() {
  if (tabState.tabs.some(isAskWorkspaceTab)) detachAskPanelFromTab();
  // 1. 隐藏所有标签页内容
  const allPages = document.querySelectorAll('.tab-page');
  allPages.forEach(page => {
    page.classList.remove('active');
    page.style.display = 'none';
  });
  
  // 2. 移除所有已打开的标签页内容元素
  tabState.tabs.forEach(removeClosedTabPage);
  
  // 3. 重置标签状态
  tabState.tabs = [];
  tabState.activeTabId = 'main';
  document.body.classList.add('main-tab-active');
  researchStatesByTabId.clear();
  
  // 5. 关闭工具弹窗
  const toolsPopup = document.getElementById('tools-popup');
  const toolsHeader = document.getElementById('tools-header');
  if (toolsPopup) {
    toolsPopup.classList.remove('show');
    toolsPopup.setAttribute('aria-hidden', 'true');
  }
  if (toolsHeader) {
    toolsHeader.classList.remove('active');
    toolsHeader.setAttribute('aria-expanded', 'false');
  }
  window.toolsMenuOpen = false;
  // 兜底：按移动端外壳移植规则把效率中心外壳送回锚点并复位定位。
  window.positionToolsPopup?.();
  if (window.toolsShowTimer) { clearTimeout(window.toolsShowTimer); window.toolsShowTimer = null; }
  if (window.toolsHideTimer) { clearTimeout(window.toolsHideTimer); window.toolsHideTimer = null; }
  
  // 6. 确保主页可见
  const mainPage = $('tab-page-main');
  if (mainPage) {
    mainPage.classList.add('active');
    mainPage.style.display = 'flex';
    mainPage.style.flexDirection = 'column';
    mainPage.style.flex = '1';
    mainPage.style.minHeight = '0';
    mainPage.style.overflow = 'hidden';
  }
  
  // 7. 展开侧边栏并保存重置后的工作区。
  expandSidebar();
  saveTabsState();
  
  // 8. 重置侧边栏导航状态 - 只保留"全部知识"为激活状态
  document.querySelectorAll('.nav-item').forEach(el => el.classList.remove('active'));
  const allNavItem = document.querySelector('[data-view="all"]');
  if (allNavItem) allNavItem.classList.add('active');
  
  // 9. 重置状态筛选条件
  state.view = 'all';
  state.lawBranch = null;
  state.domain = null;
  state.subcategoryId = null;
  state.author = null;
  state.customTag = null;
  state.currentTagGroupId = null;
  state.customCategory = null;
  state.customCategoryTags = null;
  state.q = '';
  state.page = 1;
  $('page-title').textContent = '全部知识';
  if(window.refreshKnowledgeDirectory)refreshKnowledgeDirectory();
  
  // 10. 渲染空标签栏（只显示主页按钮）
  renderTabs();
  
  // 11. 更新主页按钮状态
  const homeBtn = $('tab-bar-home-btn');
  if (homeBtn) {
    homeBtn.classList.remove('active');
  }
}

/**
 * 初始化标签栏点击事件（事件委托）
 */
function initTabBarEvents() {
  const tabsContainer = $('tab-bar-tabs');
  if (!tabsContainer) return;
  initArticleTabMenuEvents();
  
  tabsContainer.addEventListener('click', (e) => {
    if (tabReorderState.suppressClick) {
      e.preventDefault();
      e.stopPropagation();
      return;
    }

    // 处理关闭按钮点击
    const closeBtn = e.target.closest('.tab-close');
    if (closeBtn) {
      e.stopPropagation();
      const tabId = closeBtn.dataset.closeTab;
      if (tabId) {
        closeTab(tabId);
        hideArticleTabMenuUntilPointerLeaves();
      }
      return;
    }

    if (e.target.closest('.tab-case-home-entry')) {
      activateCaseHome();
      return;
    }

    // 处理标签项点击
    const tabItem = e.target.closest('.tab-item');
    if (tabItem) {
      const workspaceKind = tabItem.dataset.workspaceGroup || '';
      if (workspaceKind) {
        e.preventDefault();
        e.stopPropagation();
        const directTab = tabItem.dataset.directTabId;
        // 窄屏隐藏了箭头，保留数字作为触屏展开入口。
        const menuOnly = e.target.closest('.article-tab-chevron') ||
          (e.target.closest('.article-tab-count') && window.matchMedia('(max-width: 760px)').matches);
        if (menuOnly) {
          showWorkspaceTabMenu(workspaceKind);
        } else if (directTab) {
          hideWorkspaceTabMenu(workspaceKind);
          if (directTab !== tabState.activeTabId) switchTab(directTab);
        } else {
          openPagesOverview(tabItem);
        }
        return;
      }
      const tabId = tabItem.dataset.tabId;
      if (tabId) switchTab(tabId);
    }
  });

  tabsContainer.addEventListener('keydown', (e) => {
    const group = e.target.closest('[data-workspace-group]');
    if (!group) return;
    const workspaceKind = group.dataset.workspaceGroup;

    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      if (!e.repeat) group.click();
    } else if (e.key === 'ArrowDown' && e.target === group) {
      e.preventDefault();
      showWorkspaceTabMenu(workspaceKind, true);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      hideWorkspaceTabMenu(workspaceKind);
      group.blur();
    }
  });

  tabsContainer.addEventListener('pointerdown', (e) => {
    if (e.button !== undefined && e.button !== 0) return;
    if (e.target.closest('.tab-close')) return;

    const tabItem = e.target.closest('.tab-item');
    if (!tabItem) return;
    const tabId = tabItem.dataset.tabId;
    if (!tabId) return;

    // 桌面端采用浏览器原生标签的交互：按下即切换。外接屏缩放、全屏布局变化或
    // iframe 抢走 pointerup/click 时，也不会丢失本次切换。
    const activateImmediately = e.pointerType !== 'touch';
    if (activateImmediately && tabState.activeTabId !== tabId) {
      switchTab(tabId);
    }

    if (tabId === 'main' || tabItem.dataset.reorderableTab !== 'true') return;

    tabReorderState.pointerId = e.pointerId;
    tabReorderState.tabId = tabId;
    tabReorderState.startX = e.clientX;
    tabReorderState.startY = e.clientY;
    tabReorderState.dragging = false;
    tabReorderState.moved = false;
    tabReorderState.activatedOnPointerDown = activateImmediately;
  });

  window.addEventListener('pointermove', (e) => {
    if (tabReorderState.pointerId !== e.pointerId || !tabReorderState.tabId) return;

    const dx = e.clientX - tabReorderState.startX;
    const dy = e.clientY - tabReorderState.startY;
    if (!tabReorderState.dragging) {
      // 标签只做横向排序。单击时常见的轻微斜向/纵向抖动不应吞掉切换操作。
      if (Math.abs(dx) < TAB_DRAG_THRESHOLD || Math.abs(dx) <= Math.abs(dy)) return;
      const draggedEl = getTabElementById(tabReorderState.tabId);
      if (!draggedEl) {
        finishTabReorder();
        return;
      }
      tabReorderState.dragging = true;
      draggedEl.classList.add('tab-dragging');
      document.body.classList.add('tab-reordering');
    }

    e.preventDefault();
    const draggedEl = getTabElementById(tabReorderState.tabId);
    const targetEl = document.elementFromPoint(e.clientX, e.clientY)?.closest('.tab-item[data-reorderable-tab="true"]');
    if (!draggedEl || !targetEl || targetEl === draggedEl || targetEl.dataset.tabId === 'main') return;

    const targetRect = targetEl.getBoundingClientRect();
    const placeAfterTarget = e.clientX > targetRect.left + targetRect.width / 2;
    if (reorderOpenTabState(tabReorderState.tabId, targetEl.dataset.tabId, placeAfterTarget)) {
      const beforeRects = captureApexReorderRects(tabsContainer, ':scope > .tab-item');
      moveTabElement(draggedEl, targetEl, placeAfterTarget);
      tabReorderState.moved = true;
      animateApexReorder(tabsContainer, beforeRects, { skip: draggedEl });
    }
  }, { passive: false });

  window.addEventListener('pointerup', (e) => {
    if (tabReorderState.pointerId !== e.pointerId) return;
    const pressedTabId = tabReorderState.tabId;
    const wasDragging = tabReorderState.dragging;
    const activatedOnPointerDown = tabReorderState.activatedOnPointerDown;
    const releasedTab = e.target instanceof Element ? e.target.closest('.tab-item') : null;
    const shouldActivate = !activatedOnPointerDown &&
      !wasDragging &&
      releasedTab?.dataset.tabId === pressedTabId;
    finishTabReorder();
    if (activatedOnPointerDown || shouldActivate) {
      // 吞掉随后可能到达的 click，避免已在 pointerdown 完成的切换被重复执行。
      suppressNextTabClick();
      if (shouldActivate) switchTab(pressedTabId);
    }
  });

  window.addEventListener('pointercancel', (e) => {
    if (tabReorderState.pointerId !== e.pointerId) return;
    finishTabReorder();
  });
}

function initArticleTabMenuEvents() {
  if (articleTabMenuEventsInitialized) return;
  articleTabMenuEventsInitialized = true;

  document.addEventListener('pointermove', event => {
    workspaceTabMenusHeldOpen.forEach(kind => {
      const menu = document.getElementById(`${kind}-tab-floating-menu`);
      const group = document.querySelector(`#tab-bar-tabs .${kind}-tab-group`);
      if (menu?.contains(event.target) || group?.contains(event.target)) return;
      hideWorkspaceTabMenu(kind);
    });
  }, { passive: true });

  document.addEventListener('click', (e) => {
    if (e.target.closest('.article-tab-group, .workspace-tab-group')) return;

    const workspaceMenu = e.target.closest('.workspace-tab-menu');
    if (workspaceMenu) {
      const kind = workspaceMenu.dataset.workspaceMenu;
      const closeAllBtn = e.target.closest('.workspace-tab-close-all-btn');
      if (closeAllBtn) {
        e.preventDefault();
        e.stopPropagation();
        if (kind === 'case-manager') closeAllCaseSystemTabs();
        if (kind === 'court-online') closeAllTabsByTypes(COURT_ONLINE_TAB_TYPES, '已关闭所有一张网页面');
        if (kind === 'research') closeAllResearchTabs();
        if (kind === 'case-files') closeAllCaseFileTabs();
        if (kind === 'knowledge-center') closeAllKnowledgeCenterTabs();
        if (kind === 'tools') closeAllToolsTabs();
        if (kind === 'settings') closeAllSettingsTabs();
        return;
      }
      const addBtn = e.target.closest('.workspace-tab-add-btn');
      if (addBtn) {
        e.preventDefault();
        e.stopPropagation();
        hideWorkspaceTabMenu(kind);
        if (kind === 'case-manager') openCaseManagerTab();
        if (kind === 'research') openResearchProjectsTab();
        return;
      }
      const closeBtn = e.target.closest('.article-tab-menu-close');
      if (closeBtn) {
        e.preventDefault();
        e.stopPropagation();
        const tabId = closeBtn.dataset.closeTab;
        // 设置、知识中心和效率中心菜单内关闭单页时保持菜单展开；只有指针离开整个菜单范围才收起。
        if (tabId) {
          const keepOpen = kind === 'settings' || kind === 'tools' || kind === 'knowledge-center';
          const groupStillHasTabs = () => {
            if (kind === 'settings') return tabState.tabs.some(tab => SETTINGS_TAB_TYPES.has(tab.type));
            if (kind === 'knowledge-center') return tabState.tabs.some(tab => KNOWLEDGE_CENTER_TAB_TYPES.has(tab.type));
            return tabState.tabs.some(tab => TOOL_TAB_TYPES.has(tab.type));
          };
          if (keepOpen) workspaceTabMenusHeldOpen.add(kind);
          closeTab(tabId, false, kind === 'settings');
          if (keepOpen && groupStillHasTabs()) {
            // 关闭当前页会重绘整条标签栏；重绘完成后重新锁定并展开新菜单实例。
            workspaceTabMenusHeldOpen.add(kind);
            showWorkspaceTabMenu(kind);
            // 首次移动就可能进入 iframe，不能等到下一帧再接收指针事件。
            ensureWorkspaceTabMenuHoverGuard(kind);
          }
        }
        return;
      }
      const item = e.target.closest('.workspace-tab-menu-item');
      if (item) {
        e.preventDefault();
        e.stopPropagation();
        const tabId = item.dataset.workspaceTabId;
        if (tabId) switchTab(tabId);
        hideWorkspaceTabMenu(kind);
        return;
      }
    }

    const menu = e.target.closest('#article-tab-floating-menu');
    if (!menu) {
      hideAllTabGroupMenus();
      return;
    }

    const closeAllBtn = e.target.closest('[data-article-close-all]');
    if (closeAllBtn) {
      e.preventDefault();
      e.stopPropagation();
      closeAllArticleTabs();
      return;
    }

    const closeBtn = e.target.closest('.article-tab-menu-close');
    if (closeBtn) {
      e.preventDefault();
      e.stopPropagation();
      const tabId = closeBtn.dataset.closeTab;
      if (tabId) closeTab(tabId);
      return;
    }

    const item = e.target.closest('.article-tab-menu-item');
    if (item) {
      e.preventDefault();
      e.stopPropagation();
      const tabId = item.dataset.articleTabId;
      if (tabId) switchTab(tabId);
      hideArticleTabMenu();
    }
  });

  document.addEventListener('keydown', (e) => {
    const workspaceItem = e.target.closest?.('.workspace-tab-menu .workspace-tab-menu-item');
    if (workspaceItem) {
      const menu = workspaceItem.closest('.workspace-tab-menu');
      const kind = menu?.dataset.workspaceMenu || '';
      const items = Array.from(menu?.querySelectorAll('.workspace-tab-menu-item') || []);
      const index = items.indexOf(workspaceItem);
      if (e.key === 'Escape') {
        e.preventDefault();
        // 聚焦标签会触发 focusin 展开菜单，需在焦点归还后再收起。
        document.querySelector(`#tab-bar-tabs .${kind}-tab-group`)?.focus();
        hideWorkspaceTabMenu(kind);
      } else if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        const tabId = workspaceItem.dataset.workspaceTabId;
        if (tabId) switchTab(tabId);
        hideWorkspaceTabMenu(kind);
      } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        const delta = e.key === 'ArrowDown' ? 1 : -1;
        items[(index + delta + items.length) % items.length]?.focus();
      }
      return;
    }

    const item = e.target.closest?.('#article-tab-floating-menu .article-tab-menu-item');
    if (!item) return;
    const items = Array.from(document.querySelectorAll('#article-tab-floating-menu .article-tab-menu-item'));
    const index = items.indexOf(item);

    if (e.key === 'Escape') {
      e.preventDefault();
      document.querySelector('#tab-bar-tabs .article-tab-group')?.focus();
      hideArticleTabMenu();
    } else if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      const tabId = item.dataset.articleTabId;
      if (tabId) switchTab(tabId);
      hideArticleTabMenu();
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const delta = e.key === 'ArrowDown' ? 1 : -1;
      items[(index + delta + items.length) % items.length]?.focus();
    }
  });

  const strip = document.getElementById('tab-bar-tabs');
  strip.addEventListener('scroll', positionOpenTabMenu, { passive: true });
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(positionOpenTabMenu).observe(strip);
  window.addEventListener('resize', () => {
    positionOpenTabMenu();
    if (document.getElementById('ask-skill-menu') && !document.getElementById('ask-skill-menu').hidden) {
      closeAskSkillMenu();
    }
  });
}

// 等待DOM完全加载后执行初始化
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initApp);
} else {
  // DOM已经加载完毕，立即执行
  initApp();
}
