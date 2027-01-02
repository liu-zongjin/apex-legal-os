
/**
 * 打开计算工具
 */
function calculatorFrameSrc(tab) {
  const id = Number(tab.data?.memoId);
  return Number.isSafeInteger(id) && id > 0 ? `/interest-calculator?memo=${id}` : '/interest-calculator';
}

function openInterestCalcTab() {
  openTab(TAB_TYPES.INTEREST_CALC, '计算工具');
}

/**
 * 打开所函生成器
 */
function openSuohanTab(caseId = null) {
  openTab(TAB_TYPES.SUOHAN, '所函生成器', caseId ? {caseId:Number(caseId)} : {});
}

/**
 * 打开授权委托书生成器
 */
function openPowerAttorneyTab(caseId = null) {
  openTab(TAB_TYPES.POWER_ATTORNEY, '授权委托书生成器', caseId ? {caseId:Number(caseId)} : {});
}

/**
 * 打开法定代表人证明书生成器
 */
function openRepIdentityCertTab(caseId = null) {
  openTab(TAB_TYPES.REP_IDENTITY_CERT, '法定代表人证明书', caseId ? {caseId:Number(caseId)} : {});
}

/**
 * 打开文书合集生成器
 */
function openDocumentBundleTab(caseId = null) {
  openTab(TAB_TYPES.DOCUMENT_BUNDLE, '文书合集生成器', caseId ? {caseId:Number(caseId)} : {});
}

/**
 * 打开业务审批表生成器
 */
function openBusinessApprovalTab(caseId = null) {
  openTab(TAB_TYPES.BUSINESS_APPROVAL, '业务审批表', caseId ? {caseId:Number(caseId)} : {});
}

/**
 * 打开快速报批
 */
function openQuickApprovalTab() {
  openTab(TAB_TYPES.QUICK_APPROVAL, '快速报批');
}

function openEmailTab() {
  openTab(TAB_TYPES.EMAIL, '电子邮箱');
}

/**
 * 打开 QQ 邮箱邮件管理
 */
function openQqMailTab() {
  openTab(TAB_TYPES.QQ_MAIL, 'QQ邮箱 · 邮件管理');
}

/**
 * 打开腾讯企业邮箱邮件管理
 */
function openQqExmailTab() {
  openTab(TAB_TYPES.QQ_EXMAIL, '腾讯企业邮箱 · 邮件管理');
}

/**
 * 打开网易企业邮箱邮件管理
 */
function openNeteaseExmailTab() {
  openTab(TAB_TYPES.NETEASE_EXMAIL, '网易企业邮箱 · 邮件管理');
}

/**
 * 打开发票中心
 */
function openInvoiceCenterTab(account) {
  if (!account) {
    try {
      account = sessionStorage.getItem('stella_mail_active_account') || localStorage.getItem('stella_mail_default_account');
    } catch (_) { /* Storage may be unavailable. */ }
  }
  if (!['qq_mail', 'qq_exmail', 'netease_exmail'].includes(account)) account = 'qq_mail';
  openTab(TAB_TYPES.INVOICE_CENTER, '发票中心', { account });
}

/**
 * 打开明思会议室预定
 */
function openMingsiMeetingTab() {
  openTab(TAB_TYPES.MINGSI_MEETING, '会议室预定');
}

function openDownloadCenterTab() {
  openTab(TAB_TYPES.DOWNLOAD_CENTER, '下载中心');
}

function openScannerInboxTab() {
  openTab(TAB_TYPES.SCANNER_INBOX, '打印机扫描盘');
}

function openTeamExpensesTab() {
  openTab(TAB_TYPES.TEAM_EXPENSES, '团队费用管理');
}

/**
 * 打开探索
 */
function openKnowledgeExpandTab() {
  openTab(TAB_TYPES.KNOWLEDGE_EXPAND, '探索');
}

function legalKnowledgeTabForClaim(claimId = null) {
  const targetClaimId = Number(claimId || 0) || 0;
  return tabState.tabs.find(tab =>
    tab.type === TAB_TYPES.LEGAL_KNOWLEDGE
    && Number(tab.data?.claimId || 0) === targetClaimId
  ) || null;
}

function updateLegalKnowledgeTabTitle(tabId, claimId) {
  const targetClaimId = Number(claimId || 0) || 0;
  if (!targetClaimId) return;
  apiFetch(`/api/legal-knowledge/claims/${targetClaimId}`)
    .then(detail => {
      const issueTitle = String(detail?.issues?.[0]?.title || '').trim();
      if (!issueTitle) return;
      const tab = tabState.tabs.find(item => item.id === tabId);
      if (!tab || tab.type !== TAB_TYPES.LEGAL_KNOWLEDGE
          || Number(tab.data?.claimId || 0) !== targetClaimId) return;
      const nextTitle = issueTitle.length > 80 ? `${issueTitle.slice(0, 79)}…` : issueTitle;
      if (tab.title === nextTitle) return;
      tab.title = nextTitle;
      renderTabs();
      if ($('open-pages-overview')?.classList.contains('open')) {
        renderOpenPagesOverview(activeOpenPagesCategoryId);
      }
      saveTabsState();
    })
    .catch(() => {
      // 标签已经可以正常打开；标题读取失败时保留“法律知识中心”兜底名称。
    });
}

function openLegalKnowledgeTab(claimId = null, sourceArticleTabId = null) {
  const targetClaimId = Number(claimId || 0) || null;
  const sourceArticleTab = tabState.tabs.find(tab =>
    tab.id === sourceArticleTabId && tab.type === TAB_TYPES.ARTICLE);
  openTab(
    TAB_TYPES.LEGAL_KNOWLEDGE,
    '法律知识中心',
    targetClaimId ? { claimId: targetClaimId, sourceArticleTabId: sourceArticleTab?.id } : {},
  );
  const tab = legalKnowledgeTabForClaim(targetClaimId);
  if (tab && targetClaimId) updateLegalKnowledgeTabTitle(tab.id, targetClaimId);
}

function openRecommendationsTab() {
  openTab(TAB_TYPES.RECOMMENDATIONS, '今日推荐');
}

function openResearchProjectsTab() {
  openCaseWorkflowsTab(0, '', 'research');
}

async function openCaseResearchForCase(caseId, section = 'ledger') {
  const id = Number(caseId || 0);
  if (!id) return;
  const targetSection = ['memo', 'qa'].includes(section) ? section : 'ledger';
  // 台账和备忘录已迁入案件详情；从任意旧入口都直接打开对应案件的详情工作区。
  if (targetSection !== 'qa') {
    if (globalThis.StellaOfflineView?.openOfflineCase(id, targetSection)) return;
    let caseTab = tabState.tabs.find(tab => tab.id === tabState.activeTabId && tab.type === TAB_TYPES.CASE_MANAGER)
      || tabState.tabs.find(tab => tab.type === TAB_TYPES.CASE_MANAGER);
    if (!caseTab) {
      openCaseManagerTab();
      caseTab = tabState.tabs.find(tab => tab.id === tabState.activeTabId && tab.type === TAB_TYPES.CASE_MANAGER);
    } else {
      switchTab(caseTab.id);
    }
    const frame = caseTab ? document.getElementById(caseTab.id)?.querySelector('iframe') : null;
    if (!frame) return;
    const openWorkspace = () => frame.contentWindow?.postMessage({ type: 'openCaseResearchWorkspace', caseId: id, section: targetSection }, location.origin);
    openWorkspace();
    frame.addEventListener('load', openWorkspace, { once: true });
    return;
  }
  openCaseWorkflowsTab(id, '', 'research');
}

function openSelectionReminderRecognition(kind, selectedText) {
  if (selectedText.length > 24000) { showToast('选中文本过长，请选取与本次事项有关的内容（最多 24000 字）'); return; }
  // A fresh case workspace preserves drafts in already-open drawers. Do not put
  // selected private text in serializable tab data or a query string.
  openCaseManagerTab();
  const frame = document.getElementById(tabState.activeTabId)?.querySelector('iframe');
  if (!frame) { showToast('案件管理页面未能打开，请重试'); return; }
  let timer;
  const run = () => {
    const recognize = frame.contentWindow?.openSelectedTextRecognition;
    if (typeof recognize !== 'function') return;
    clearTimeout(timer);
    frame.removeEventListener('load', run);
    recognize(kind, selectedText).catch(error => showToast(error.message || '无法打开识别表单，请重试'));
    selectedText = '';
  };
  frame.addEventListener('load', run);
  timer = setTimeout(() => {
    frame.removeEventListener('load', run);
    selectedText = '';
    showToast('案件管理页面加载超时，请重试');
  }, 30000);
  run();
}

function openCaseManagerTab(viewState = {}) {
  if (globalThis.StellaOffline?.offline) {
    if (!window.StellaOfflineView.openOfflineCase(viewState.caseId || viewState.seriesId)) {
      window.StellaOfflineView.open('cases');
    }
    return;
  }
  openTab(TAB_TYPES.CASE_MANAGER, '案件管理', { viewState });
}

function isAvailableCaseHome(tab) {
  const data = tab?.data;
  if (tab?.type !== TAB_TYPES.CASE_MANAGER || data?.caseId || data?.detailLabel ||
      data?.viewState?.caseId || data?.viewState?.seriesId) return false;
  const frame = document.getElementById(tab.id)?.querySelector('iframe');
  // 尚未加载或休眠的页面沿用目标页签，连续点击也只开一次。
  return frame?.contentWindow?.isCaseHomeAvailable?.()
    ?? ((data?.pageKey ?? data?.viewState?.initialTab) === 'home');
}

function activateCaseHome() {
  const active = tabState.tabs.find(tab => tab.id === tabState.activeTabId);
  if (isAvailableCaseHome(active)) return;
  const home = sortTabsByRecentView(tabState.tabs).find(isAvailableCaseHome);
  if (home) switchTab(home.id);
  else openCaseManagerTab({ initialTab: 'home' });
}

function openCaseHomeLookup() {
  const active = tabState.tabs.find(tab => tab.id === tabState.activeTabId);
  if (active?.type !== TAB_TYPES.CASE_MANAGER) activateCaseHome();
  const frame = document.getElementById(tabState.activeTabId)?.querySelector('iframe');
  if (!frame) return;
  const focus = () => {
    if (frame.closest('.tab-page.active')) frame.contentWindow?.focusCaseHomeLookup?.();
  };
  if (typeof frame.contentWindow?.focusCaseHomeLookup === 'function') focus();
  else frame.addEventListener('load', focus, { once: true });
}

function openCourtDirectoryTab() {
  openTab(TAB_TYPES.COURT_DIRECTORY, '法院通讯录');
}

function openCourtOnlineService(recordId = 0, options = {}) {
  const targetRecordId = Number(recordId || 0);
  const kind = String(options.kind || '');
  const query = String(options.query || '').trim();
  const existing = tabState.tabs.find(tab => tab.type === TAB_TYPES.COURT_ONLINE);
  if (existing) {
    switchTab(existing.id);
    const frame = document.getElementById(existing.id)?.querySelector('iframe');
    const locate = () => frame?.contentWindow?.postMessage({ type: 'courtOnlineLocate', kind, query }, location.origin);
    if (kind) { locate(); frame?.addEventListener('load', locate, { once: true }); }
    const open = () => frame?.contentWindow?.postMessage({ type: 'openCourtRecord', recordId: targetRecordId }, location.origin);
    if (targetRecordId) { open(); frame?.addEventListener('load', open, { once: true }); }
    return;
  }
  openTab(TAB_TYPES.COURT_ONLINE, '一张网', { recordId: targetRecordId, courtKind: kind, courtQuery: query });
}

function openAutomatedFilingTab(caseId = 0, jobId = 0) {
  const id = Number(caseId) || 0;
  const data = {caseId: id};
  if (Number.isSafeInteger(jobId) && jobId > 0) data.jobId = jobId;
  openTab(TAB_TYPES.AUTOMATED_FILING, '自动化立案', data);
}

function openCaseWorkflowsTab(caseId = 0, caseTitle = '', mode = '') {
  const id = Number(caseId || 0);
  const existing = tabState.tabs.find(tab => tab.type === TAB_TYPES.CASE_WORKFLOWS && Number(tab.data?.caseId || 0) === id && (tab.data?.activeMode ?? tab.data?.mode ?? '') === mode);
  const returnTabId = tabState.activeTabId;
  if (existing) {
    if (existing.id !== returnTabId) existing.data.returnTabId = returnTabId;
    switchTab(existing.id);
    return;
  }
  openTab(TAB_TYPES.CASE_WORKFLOWS, caseTitle ? `${caseTitle} · 案件中台` : (mode==='tasks'?'材料分析任务':'案件中台'), {caseId:id,mode,returnTabId});
}

function openCaseArchiveTab(caseId = 0, caseTitle = '') {
  const id = Number(caseId || 0);
  const existing = tabState.tabs.find(tab => tab.type === TAB_TYPES.CASE_ARCHIVE && Number(tab.data?.caseId || 0) === id);
  if (existing) { switchTab(existing.id); return; }
  openTab(TAB_TYPES.CASE_ARCHIVE, caseTitle ? `${caseTitle} · 案卷归档` : '案卷归档工作台', { caseId: id });
}

function openPersonalCenterTab() {
  const existing = tabState.tabs.find(tab => tab.type === TAB_TYPES.PERSONAL_CENTER);
  openTab(TAB_TYPES.PERSONAL_CENTER, '个人中心');
  if (existing) document.getElementById(existing.id)?.querySelector('iframe')?.contentWindow?.postMessage({ type: 'apex:personal-center-open' }, location.origin);
}

// Organizer pages share the file-management tab group. Keep the opened
// directory and the source workbench mounted, including unsent edits.
function openCaseOrganizerTab(source, {caseId, title, agent, draftId, audit = false}) {
  const from = tabState.tabs.find(tab => tab.id === tabState.activeTabId);
  if (!from || !source || document.getElementById(from.id)?.querySelector('iframe')?.contentWindow !== source ||
      ![TAB_TYPES.CASE_FILES, TAB_TYPES.CASE_WORKFLOWS, TAB_TYPES.WORKBUDDY_MANAGER].includes(from.type) ||
      from.data?.organizer || !Number.isSafeInteger(caseId) || caseId <= 0 ||
      (from.type !== TAB_TYPES.WORKBUDDY_MANAGER && Number(from.data?.caseId) !== caseId) ||
      !['native','workbuddy','codex','kimi','harness'].includes(agent) ||
      typeof draftId !== 'string' || draftId.length > 128) return;
  const existing = tabState.tabs.find(tab => tab.type === TAB_TYPES.CASE_FILES &&
    tab.data?.organizer && tab.data.caseId === caseId && tab.data.agent === agent && tab.data.draftId === draftId &&
    !!tab.data.audit === !!audit);
  if (existing) {
    existing.data.returnTabId = from.id;
    switchTab(existing.id);
    document.getElementById(existing.id)?.querySelector('iframe')?.contentWindow.StellaOrganizer?.resume?.();
    saveTabsState();
    return;
  }
  const caseTitle = typeof title === 'string' && title.trim() ? title : '案件';
  openTab(TAB_TYPES.CASE_FILES, caseTitle + ' · 文件整理', {
    organizer:true, caseId, caseTitle, agent, draftId, audit:!!audit, returnTabId:from.id
  });
}

function returnFromCaseOrganizer(source) {
  const tab = getCaseFilesTabForMessageSource(source);
  if (!tab?.data?.organizer || tab.id !== tabState.activeTabId) return;
  const original = tabState.tabs.find(other => other.id === tab.data.returnTabId && other !== tab);
  if (original) switchTab(original.id);
  else openCaseFilesTab(tab.data.caseId,tab.data.caseTitle);
}

function openCaseOrganizerView(source, view, target, {caseId,title,automatic=false}={}) {
  const tab = tabState.tabs.find(t => t.id === tabState.activeTabId);
  if (!tab || !source || document.getElementById(tab.id)?.querySelector('iframe')?.contentWindow !== source) return;
  const hub = tab.type === TAB_TYPES.CASE_WORKFLOWS && caseId > 0 && Number(tab.data?.caseId) === caseId;
  if ((!hub && !(tab.type === TAB_TYPES.CASE_FILES && tab.data?.organizer)) ||
      !['events','stages','parties','kinds','specials'].includes(view) ||
      !(hub && target === '') && !/^(original|copy-[a-f0-9]{24})$/.test(target)) return;
  const returnId = !hub && automatic ? tab.data.returnTabId : tab.id;
  const prior = tabState.tabs.find(t => t.id === returnId);
  openCaseFilesTab(tab.data.caseId, hub ? title : tab.data.caseTitle,
    prior?.type === TAB_TYPES.CASE_FILES && !prior.data?.organizer ? '' : returnId);
  const frame = document.getElementById(tabState.activeTabId)?.querySelector('iframe.case-files-frame');
  if (!frame) return;
  const request = {caseId:Number(tab.data.caseId), view, target, automatic};
  // One-shot handoff, also when the files frame is still loading. Do not
  // reload a mounted directory or persist this selection in workspace tabs.
  if (frame.contentWindow.StellaFileViews?.openResult) frame.contentWindow.StellaFileViews.openResult(request);
  else frame.stellaOrganizerView = request;
  if (automatic && !hub && tabState.activeTabId !== tab.id) closeTab(tab.id);
  return true;
}

function openCaseFilesTab(caseId, caseTitle = '案件', returnTabId = '') {
  const id = Number(caseId || 0);
  if (!id) return showToast('无法识别案件信息', 'error');
  const existing = tabState.tabs.find(tab => tab.type === TAB_TYPES.CASE_FILES && !tab.data?.organizer && Number(tab.data?.caseId || 0) === id);
  if (existing) {
    existing.data = { ...(existing.data || {}), caseId: id, caseTitle, returnTabId: returnTabId || existing.data?.returnTabId || '' };
    existing.title = `${caseTitle} · 案件文件`;
    switchTab(existing.id);
    saveTabsState();
    return;
  }
  openTab(TAB_TYPES.CASE_FILES, `${caseTitle} · 案件文件`, { caseId: id, caseTitle, returnTabId });
}

function openPrepaidExpenseEntryShortcut() {
  openCaseManagerTab();
  const activeTab = tabState.tabs.find(tab => tab.id === tabState.activeTabId);
  const frame = activeTab?.type === TAB_TYPES.CASE_MANAGER
    ? document.getElementById(activeTab.id)?.querySelector('iframe')
    : null;
  if (!frame) return false;
  const openEditor = () => {
    try {
      const child = frame.contentWindow;
      if (typeof child?.switchTab !== 'function' || typeof child?.openPrepaidEditor !== 'function') return false;
      child.switchTab('prepaidExpenses');
      child.openPrepaidEditor();
      return true;
    } catch (_) {
      return false;
    }
  };
  if (!openEditor()) frame.addEventListener('load', openEditor, { once: true });
  return true;
}

/**
 * 打开知识库可视化统计
 */
function openCaseStatsTab() {
  openTab(TAB_TYPES.CASE_STATS, '案件可视化');
}

function openKbStatsTab() {
  openTab(TAB_TYPES.KB_STATS, '知识库统计');
}

function openAiApiManagerTab() {
  openTab(TAB_TYPES.AI_API_MANAGER, 'AI API 管理');
}

function openMcpManagerTab(mailAccount = '') {
  openTab(TAB_TYPES.MCP_MANAGER, 'MCP 服务管理');
  const frame = document.querySelector('.mcp-manager-frame');
  const account = ['qq_exmail', 'netease_exmail', 'qq_mail'].includes(mailAccount) ? mailAccount : '';
  const target = '/mcp-manager' + (mailAccount === 'quark_drive' ? '?setup=quark_drive' : account ? '?mail=' + account : '');
  if (frame) {
    frame.title = account ? ({qq_exmail:'企业微信／腾讯企业邮箱',netease_exmail:'网易企业邮箱',qq_mail:'QQ邮箱'}[account] + '配置') : 'MCP 服务管理';
    if (frame.getAttribute('src') !== target) frame.setAttribute('src', target);
    else if (mailAccount === 'quark_drive') frame.contentWindow?.openQuarkSetup?.();
  }
}

function openSkillManagerTab() {
  openTab(TAB_TYPES.SKILL_MANAGER, 'Skill 管理');
}

function openRecordingTab() {
  openTab(TAB_TYPES.RECORDING, '会议录音');
}

const LEGAL_TOOL_ICONS = {
  fada: '<svg width="18" height="18" viewBox="0 0 16 16" fill="none"><path d="M9 3.5c0 1.5-1.5 2-2 2.5v.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><path d="M8 6.5c3 0 5 1.5 5 3.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><circle cx="8" cy="12" r="1" fill="currentColor"/></svg>',
  calculator: '<svg width="18" height="18" viewBox="0 0 16 16" fill="none"><rect x="2" y="2" width="12" height="12" rx="2" stroke="currentColor" stroke-width="1.4"/><path d="M5 8h6M8 5v6" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>',
  document: '<svg width="18" height="18" viewBox="0 0 16 16" fill="none"><path d="M3 2h7l3 3v9a1 1 0 01-1 1H3a1 1 0 01-1-1V3a1 1 0 011-1z" stroke="currentColor" stroke-width="1.4"/><path d="M10 2v3h3M5 7h6M5 10h5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>',
  badge: '<svg width="18" height="18" viewBox="0 0 16 16" fill="none"><circle cx="8" cy="6" r="3" stroke="currentColor" stroke-width="1.4"/><path d="M3 14c0-2.5 2-4 5-4s5 1.5 5 4" stroke="currentColor" stroke-width="1.4"/></svg>',
  universe: '<svg width="18" height="18" viewBox="0 0 18 18" fill="none"><circle cx="9" cy="9" r="6.5" stroke="currentColor" stroke-width="1.4"/><path d="M2.5 9 Q9 6 15.5 9M2.5 9 Q9 12 15.5 9" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/><ellipse cx="9" cy="9" rx="3" ry="6.5" stroke="currentColor" stroke-width="1.2"/></svg>',
  caseManager: '<svg width="18" height="18" viewBox="0 0 18 18" fill="none"><path d="M3 4h12v11H3z" stroke="currentColor" stroke-width="1.4"/><path d="M6 2.5h6V5H6zM6 8h6M6 11h4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>',
  courtOnline: '<svg width="18" height="18" viewBox="0 0 18 18" fill="none"><path d="M3 3.5h12v11H3zM6 3.5V2h6v1.5M5.5 8h7M5.5 11h4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M13 12.5l1.8 1.8" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>',
  automatedFiling: '<svg width="18" height="18" viewBox="0 0 18 18" fill="none"><path d="M3 4h12v10H3zM6 2.5h6V4H6zM5.5 8h7M5.5 11h4.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M13.6 12.4l1.5 1.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>',
  caseResearch: '<svg width="18" height="18" viewBox="0 0 18 18" fill="none"><path d="M2.8 4.2h4l1.3 1.5h7.1v8.1H2.8z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M6 9h4.2M6 11.6h2.7" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><circle cx="12.3" cy="10.3" r="1.9" stroke="currentColor" stroke-width="1.25"/><path d="M13.7 11.7l1.5 1.5" stroke="currentColor" stroke-width="1.25" stroke-linecap="round"/></svg>',
  mail: '<svg width="18" height="18" viewBox="0 0 16 16" fill="none"><rect x="1.5" y="3" width="13" height="10" rx="1.6" stroke="currentColor" stroke-width="1.4"/><path d="M2 4.2L8 8.6 14 4.2" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  scanner: '<svg width="18" height="18" viewBox="0 0 16 16" fill="none"><rect x="4" y="1.5" width="8" height="4" rx="1" stroke="currentColor" stroke-width="1.4"/><path d="M2 5.5h12v7.2H2zM5 10h6M5 12h3.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  exmail: '<svg width="18" height="18" viewBox="0 0 16 16" fill="none"><path d="M1.5 4.5h7.4M1.5 8h5M1.5 11.5h3.2" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><path d="M9 2.5h5.5v11H9z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M10.5 6h2.6M10.5 8.5h2.6" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>',
  invoice: '<svg width="18" height="18" viewBox="0 0 16 16" fill="none"><path d="M3 1.5h10v13H3z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M5.5 5h5M5.5 8h5M5.5 11h3" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/><path d="M6.5 4.5h1.6M7.3 3.8v1.4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  meeting: '<svg width="18" height="18" viewBox="0 0 18 18" fill="none"><rect x="3" y="4" width="12" height="11" rx="1.6" stroke="currentColor" stroke-width="1.4"/><path d="M6 2.5v3M12 2.5v3M3 7.5h12M6.2 10.5h2.2M6.2 12.8h5.5" stroke="currentColor" stroke-width="1.35" stroke-linecap="round"/></svg>',
  teamExpenses: '<svg width="18" height="18" viewBox="0 0 16 16" fill="none"><path d="M2.5 4.4h11v9.1h-11z" stroke="currentColor" stroke-width="1.4"/><path d="M5.3 2.4h5.4v2h-5.4zM5.1 8h5.8M5.1 10.9h3.8" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>',
  personalCenter: '<svg width="18" height="18" viewBox="0 0 18 18" fill="none"><circle cx="9" cy="6" r="2.9" stroke="currentColor" stroke-width="1.4"/><path d="M3.2 15.6c0-3.1 2.6-5.1 5.8-5.1s5.8 2 5.8 5.1" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>',
  ai: '<span class="ai-wordmark" aria-hidden="true">AI</span>',
};

const LEGAL_ASSISTANT_GROUPS = [
  { id: 'case', title: CASE_SYSTEM_LABEL },
  { id: 'document', title: '文书' },
  { id: 'ai', title: 'AI' },
  { id: 'tool', title: '工具' },
  { id: 'mail', title: '邮件' },
];

const LEGAL_ASSISTANT_TOOLS = [
  { id: 'case_manager', title: '案件管理', desc: '案件与提醒', group: 'case', icon: LEGAL_TOOL_ICONS.caseManager, highFrequency: true, action: () => openCaseManagerTab({ initialTab: 'home' }) },
  { id: 'court_directory', title: '法院通讯录', desc: '法院、部门与承办人', group: 'case', icon: LEGAL_TOOL_ICONS.courtOnline, highFrequency: true, action: openCourtDirectoryTab },
  { id: 'court_online_service', title: '一张网', desc: '官网消息与电子送达', group: 'case', icon: LEGAL_TOOL_ICONS.courtOnline, highFrequency: true, action: openCourtOnlineService },
  { id: 'automated_filing', title: '自动化立案', desc: '扫描材料并可视化填报', group: 'case', icon: LEGAL_TOOL_ICONS.automatedFiling, highFrequency: true, action: openAutomatedFilingTab },
  { id: 'case_workflows', title: '案件中台', desc: '诉讼可视化', group: 'case', icon: LEGAL_TOOL_ICONS.caseManager, highFrequency: true, action: openCaseWorkflowsTab },
  { id: 'case_archive', title: '案卷归档工作台', desc: '整理材料、核对目录并生成电子案卷', group: 'case', icon: LEGAL_TOOL_ICONS.caseManager, highFrequency: true, action: openCaseArchiveTab },
  { id: 'team_expenses', title: '团队费用管理', desc: '团队收支与备用金', group: 'case', icon: LEGAL_TOOL_ICONS.teamExpenses, highFrequency: true, action: openTeamExpensesTab },
  { id: 'fada', title: '法答网', desc: '精选答问', group: 'case', icon: LEGAL_TOOL_ICONS.fada, highFrequency: true, action: openFadaWangTab },
  { id: 'suohan', title: '所函', desc: '常用函件', group: 'document', icon: LEGAL_TOOL_ICONS.document, highFrequency: true, action: openSuohanTab },
  { id: 'rep_identity', title: '法定代表人的证明书', desc: '主体材料', group: 'document', icon: LEGAL_TOOL_ICONS.badge, highFrequency: true, action: openRepIdentityCertTab },
  { id: 'power_attorney', title: '授权委托书', desc: '文书生成', group: 'document', icon: LEGAL_TOOL_ICONS.document, highFrequency: true, action: openPowerAttorneyTab },
  { id: 'document_bundle', title: '文书合集', desc: '一键生成全套文书', group: 'document', icon: LEGAL_TOOL_ICONS.document, highFrequency: true, action: openDocumentBundleTab },
  { id: 'business_approval', title: '业务审批表', desc: '立项审批文书', group: 'document', icon: LEGAL_TOOL_ICONS.document, highFrequency: true, action: openBusinessApprovalTab },
  { id: 'quick_approval', title: '快速报批', desc: '上传文书并自动审批', group: 'document', icon: LEGAL_TOOL_ICONS.document, highFrequency: true, action: openQuickApprovalTab },
  { id: 'ai_ask', title: 'AI增强', desc: '全库检索', group: 'ai', icon: LEGAL_TOOL_ICONS.ai, highFrequency: true, action: () => { askContext = null; openAskPanel(); } },
  { id: 'case_ai', title: '案件 AI 管理', desc: '全部案件与一张网资料', group: 'ai', icon: LEGAL_TOOL_ICONS.ai, highFrequency: true, action: () => { openCaseAiPanel(); } },
  { id: 'interest', title: '计算工具', desc: '利息及费用计算', group: 'tool', icon: LEGAL_TOOL_ICONS.calculator, highFrequency: true, action: openInterestCalcTab },
  { id: 'qq_mail', title: '电子邮箱', desc: '查收邮件与发票', group: 'mail', icon: LEGAL_TOOL_ICONS.mail, highFrequency: true, action: openEmailTab },
  { id: 'invoice_center', title: '发票中心', desc: '发票识别与预览', group: 'mail', icon: LEGAL_TOOL_ICONS.invoice, highFrequency: true, action: openInvoiceCenterTab },
  { id: 'mingsi_meeting', title: '会议室预定', desc: '明思会议室申请', group: 'tool', icon: LEGAL_TOOL_ICONS.meeting, highFrequency: true, action: openMingsiMeetingTab },
  { id: 'scanner_inbox', title: '打印机扫描盘', desc: '局域网扫描件取件', group: 'tool', icon: LEGAL_TOOL_ICONS.scanner, highFrequency: true, action: openScannerInboxTab },
  { id: 'personal_center', title: '个人中心', desc: '更多内容与服务', group: 'tool', icon: LEGAL_TOOL_ICONS.personalCenter, highFrequency: true, action: openPersonalCenterTab },
];

let legalAssistantToolOrder = [];
let legalAssistantToolGroups = {};
let legalAssistantToolSubtitles = {};
let legalAssistantHiddenTools = new Set();
let legalAssistantToolsEditing = false;
let legalAssistantToolsBeforeEdit = null;
let legalAssistantDraggedToolId = '';

function normalizedLegalAssistantToolOrder(order) {
  const knownIds = new Set(LEGAL_ASSISTANT_TOOLS.map(tool => tool.id));
  const normalized = [];
  (Array.isArray(order) ? order : []).forEach(id => {
    if (id === 'qq_exmail' || id === 'netease_exmail') id = 'qq_mail';
    if (typeof id === 'string' && knownIds.has(id) && !normalized.includes(id)) normalized.push(id);
  });
  if (!normalized.includes('case_workflows') && normalized.includes('case_archive')) normalized.splice(normalized.indexOf('case_archive'), 0, 'case_workflows');
  if (!normalized.includes('case_ai') && normalized.includes('ai_ask')) normalized.splice(normalized.indexOf('ai_ask') + 1, 0, 'case_ai');
  LEGAL_ASSISTANT_TOOLS.forEach(tool => {
    if (!normalized.includes(tool.id)) normalized.push(tool.id);
  });
  return normalized;
}

function orderedLegalAssistantTools() {
  const order = normalizedLegalAssistantToolOrder(legalAssistantToolOrder);
  const positions = new Map(order.map((id, index) => [id, index]));
  return [...LEGAL_ASSISTANT_TOOLS].sort((left, right) => positions.get(left.id) - positions.get(right.id));
}

function legalAssistantToolGroup(tool) {
  return legalAssistantToolGroups[tool.id] || tool.group;
}

function legalAssistantToolSubtitle(tool) {
  return Object.prototype.hasOwnProperty.call(legalAssistantToolSubtitles, tool.id)
    ? legalAssistantToolSubtitles[tool.id] : (tool.desc || '');
}

function applyLegalAssistantToolPreferences(data) {
  const knownIds = new Set(LEGAL_ASSISTANT_TOOLS.map(tool => tool.id));
  const groupIds = new Set(LEGAL_ASSISTANT_GROUPS.map(group => group.id));
  const groups = {};
  const subtitles = {};
  Object.entries(data?.groups || {}).forEach(([id, group]) => {
    if (knownIds.has(id) && groupIds.has(group)) groups[id] = group;
  });
  Object.entries(data?.subtitles || {}).forEach(([id, subtitle]) => {
    if (knownIds.has(id) && typeof subtitle === 'string') subtitles[id] = subtitle.slice(0, 80);
  });
  legalAssistantToolOrder = normalizedLegalAssistantToolOrder(data.order);
  legalAssistantToolGroups = groups;
  legalAssistantToolSubtitles = subtitles;
  legalAssistantHiddenTools = new Set((Array.isArray(data.hidden) ? data.hidden : []).filter(id => knownIds.has(id)));
}

async function loadLegalAssistantToolOrder() {
  try {
    const response = await fetch('/api/preferences/legal-assistant-tool-order');
    if (!response.ok) throw new Error('加载失败');
    const data = await response.json();
    if (legalAssistantToolsEditing) return;
    applyLegalAssistantToolPreferences(data);
    renderLegalAssistantTools();
  } catch (_) {
    legalAssistantToolOrder = normalizedLegalAssistantToolOrder(legalAssistantToolOrder);
  }
}

function renderLegalAssistantToolsEditActions() {
  const host = $('tools-popup-edit-actions');
  if (!host) return;
  const editActions = legalAssistantToolsEditing ? `
    <button class="tools-popup-edit-text-btn" type="button" onclick="cancelLegalAssistantToolsEdit(event)">取消</button>
    <button class="tools-popup-edit-save-btn" type="button" onclick="saveLegalAssistantToolsOrder(event)">保存</button>
  ` : `
    <button class="tools-popup-edit-btn" type="button" aria-label="编辑效率中心入口" title="编辑入口" onclick="toggleLegalAssistantToolsEdit(event)">
      <svg width="16" height="16" viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M4.2 14.9l.7-3.1L13.7 3a1.6 1.6 0 012.3 2.3l-8.8 8.8-3 .8z" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/><path d="M12.5 4.3l3.2 3.2" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>
    </button>
  `;
  host.innerHTML = `
    <button class="tools-popup-edit-btn" id="tools-popup-settings-btn" type="button" aria-label="打开设置" title="设置"
            onclick="closeToolsMenu({ lockHover: true }); openSettingsModal()">
      <svg aria-hidden="true" width="14" height="14" viewBox="0 0 16 16" fill="none"><circle cx="8" cy="8" r="2.2" stroke="currentColor" stroke-width="1.4"/><path d="M8 1.5v1.3M8 13.2v1.3M14.5 8h-1.3M2.8 8H1.5M12.6 3.4l-.9.9M4.3 11.7l-.9.9M12.6 12.6l-.9-.9M4.3 4.3l-.9-.9" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><circle cx="8" cy="8" r="5" stroke="currentColor" stroke-width="1.1" opacity=".55"/></svg>
    </button>${editActions}`;
}

function toggleLegalAssistantToolsEdit(event) {
  event?.preventDefault();
  event?.stopPropagation();
  legalAssistantToolOrder = normalizedLegalAssistantToolOrder(legalAssistantToolOrder);
  legalAssistantToolsBeforeEdit = {
    order: [...legalAssistantToolOrder],
    groups: { ...legalAssistantToolGroups },
    subtitles: { ...legalAssistantToolSubtitles },
    hidden: [...legalAssistantHiddenTools],
  };
  legalAssistantToolsEditing = true;
  window.cancelHideTimer?.();
  renderLegalAssistantTools();
  window.openToolsMenu?.();
  $('tools-popup-edit-actions').querySelector('.tools-popup-edit-text-btn').focus({ preventScroll: true });
}

function cancelLegalAssistantToolsEdit(event) {
  event?.preventDefault();
  event?.stopPropagation();
  if (!legalAssistantToolsEditing || $('tools-popup').hasAttribute('aria-busy')) return;
  applyLegalAssistantToolPreferences(legalAssistantToolsBeforeEdit);
  legalAssistantToolsEditing = false;
  legalAssistantDraggedToolId = '';
  renderLegalAssistantTools();
  if (event) $('tools-popup-edit-actions').lastElementChild.focus({ preventScroll: true });
}

async function saveLegalAssistantToolsOrder(event) {
  event?.preventDefault();
  event?.stopPropagation();
  const button = event?.currentTarget;
  const popup = $('tools-popup');
  popup.querySelector('.tools-popup-subtitle-input')?.blur();
  popup.setAttribute('aria-busy', 'true');
  $('tools-popup-list').inert = true;
  if (button) { button.disabled = true; button.textContent = '保存中'; }
  try {
    const order = normalizedLegalAssistantToolOrder(legalAssistantToolOrder);
    const groups = { ...legalAssistantToolGroups };
    const subtitles = { ...legalAssistantToolSubtitles };
    const hidden = [...legalAssistantHiddenTools];
    const response = await fetch('/api/preferences/legal-assistant-tool-order', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ order, groups, subtitles, hidden }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || '保存失败');
    if (hidden.length && !Array.isArray(data.hidden)) throw new Error('当前服务不支持隐藏入口，请更新本地服务后重试');
    applyLegalAssistantToolPreferences(data);
    legalAssistantToolsEditing = false;
    legalAssistantDraggedToolId = '';
    renderLegalAssistantTools();
    if (window.toolsMenuOpen) $('tools-popup-edit-actions').lastElementChild.focus({ preventScroll: true });
  } catch (error) {
    if (button) { button.disabled = false; button.textContent = '保存'; }
    showToast(error.message || '保存效率中心设置失败', 'error');
  } finally {
    popup.removeAttribute('aria-busy');
    $('tools-popup-list').inert = false;
  }
}

function beginLegalAssistantToolDrag(event, toolId) {
  if (!legalAssistantToolsEditing) return;
  legalAssistantDraggedToolId = toolId;
  event.dataTransfer.effectAllowed = 'move';
  event.dataTransfer.setData('text/plain', toolId);
  event.currentTarget.closest('.tools-popup-item')?.classList.add('is-dragging');
}

function editLegalAssistantToolSubtitle(button, toolId) {
  const tool = getLegalAssistantTool(toolId);
  const input = document.createElement('input');
  input.className = 'tools-popup-subtitle-input';
  input.maxLength = 80;
  input.setAttribute('aria-label', tool.title + '的副标题');
  input.placeholder = '添加副标题';
  input.value = legalAssistantToolSubtitle(tool);
  input.onkeydown = event => {
    if (event.isComposing || !['Escape', 'Enter'].includes(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.key === 'Escape') input.value = legalAssistantToolSubtitle(tool);
    input.blur();
    button.focus({ preventScroll: true });
  };
  input.onblur = () => {
    if (input.value === tool.desc) delete legalAssistantToolSubtitles[toolId];
    else legalAssistantToolSubtitles[toolId] = input.value;
    button.textContent = button.title = input.value || input.placeholder;
    input.replaceWith(button);
  };
  button.replaceWith(input);
  input.focus();
  input.select();
}

function toggleLegalAssistantToolVisibility(button, toolId) {
  const hide = !legalAssistantHiddenTools.has(toolId);
  if (hide) legalAssistantHiddenTools.add(toolId);
  else legalAssistantHiddenTools.delete(toolId);
  button.closest('.tools-popup-item').classList.toggle('is-concealed', hide);
  button.title = (hide ? '显示' : '隐藏') + getLegalAssistantTool(toolId).title;
  button.setAttribute('aria-label', button.title);
}

function moveLegalAssistantToolWithKeyboard(event, toolId) {
  if (!legalAssistantToolsEditing || !['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(event.key)) return;
  event.preventDefault();
  const tool = getLegalAssistantTool(toolId);
  if (!tool) return;
  const order = normalizedLegalAssistantToolOrder(legalAssistantToolOrder);
  const groupId = legalAssistantToolGroup(tool);
  const groupTools = order.filter(id => legalAssistantToolGroup(getLegalAssistantTool(id)) === groupId);
  const groupIndex = LEGAL_ASSISTANT_GROUPS.findIndex(group => group.id === groupId);
  let targetId;
  let destinationGroup = groupId;
  if (event.key === 'ArrowUp') targetId = groupTools[groupTools.indexOf(toolId) - 1];
  if (event.key === 'ArrowDown') targetId = groupTools[groupTools.indexOf(toolId) + 1];
  if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
    destinationGroup = LEGAL_ASSISTANT_GROUPS[groupIndex + (event.key === 'ArrowLeft' ? -1 : 1)]?.id;
    if (!destinationGroup) return;
    targetId = order.find(id => legalAssistantToolGroup(getLegalAssistantTool(id)) === destinationGroup);
  }
  if (!targetId && destinationGroup === groupId) return;
  order.splice(order.indexOf(toolId), 1);
  order.splice(targetId ? order.indexOf(targetId) + (event.key === 'ArrowDown' ? 1 : 0) : order.length, 0, toolId);
  legalAssistantToolOrder = order;
  if (destinationGroup === tool.group) delete legalAssistantToolGroups[toolId];
  else legalAssistantToolGroups[toolId] = destinationGroup;
  renderLegalAssistantTools();
  document.querySelector(`.tools-popup-item[data-tool-id="${CSS.escape(toolId)}"] .tools-popup-drag-handle`)?.focus();
}

function overLegalAssistantToolDrag(event, toolId) {
  if (!legalAssistantToolsEditing || !legalAssistantDraggedToolId || legalAssistantDraggedToolId === toolId) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = 'move';
  event.currentTarget.closest('.tools-popup-item')?.classList.add('is-drag-over');
}

function leaveLegalAssistantToolDrag(event) {
  event.currentTarget.closest('.tools-popup-item')?.classList.remove('is-drag-over');
}

function endLegalAssistantToolDrag() {
  legalAssistantDraggedToolId = '';
  document.querySelectorAll('.tools-popup-item.is-dragging, .tools-popup-item.is-drag-over').forEach(item => item.classList.remove('is-dragging', 'is-drag-over'));
}

function dropLegalAssistantTool(event, targetId) {
  event.preventDefault();
  const sourceId = legalAssistantDraggedToolId || event.dataTransfer.getData('text/plain');
  const source = getLegalAssistantTool(sourceId);
  const target = getLegalAssistantTool(targetId);
  endLegalAssistantToolDrag();
  if (!legalAssistantToolsEditing || !source || !target || source.id === target.id) return;
  const order = normalizedLegalAssistantToolOrder(legalAssistantToolOrder);
  const targetGroup = legalAssistantToolGroup(target);
  const targetEl = event.currentTarget.closest('.tools-popup-item');
  const placeAfter = event.clientY > targetEl.getBoundingClientRect().top + targetEl.getBoundingClientRect().height / 2;
  order.splice(order.indexOf(source.id), 1);
  order.splice(order.indexOf(target.id) + (placeAfter ? 1 : 0), 0, source.id);
  legalAssistantToolOrder = order;
  if (targetGroup === source.group) delete legalAssistantToolGroups[source.id];
  else legalAssistantToolGroups[source.id] = targetGroup;
  renderLegalAssistantTools();
}

function dropLegalAssistantToolInGroup(event, groupId) {
  if (event.target.closest('.tools-popup-item')) return;
  event.preventDefault();
  const sourceId = legalAssistantDraggedToolId || event.dataTransfer.getData('text/plain');
  const source = getLegalAssistantTool(sourceId);
  endLegalAssistantToolDrag();
  if (!legalAssistantToolsEditing || !source || !LEGAL_ASSISTANT_GROUPS.some(group => group.id === groupId)) return;
  const order = normalizedLegalAssistantToolOrder(legalAssistantToolOrder);
  order.splice(order.indexOf(sourceId), 1);
  const groupIds = order.filter(id => legalAssistantToolGroup(getLegalAssistantTool(id)) === groupId);
  const lastId = groupIds[groupIds.length - 1];
  order.splice(lastId ? order.indexOf(lastId) + 1 : order.length, 0, sourceId);
  legalAssistantToolOrder = order;
  if (groupId === source.group) delete legalAssistantToolGroups[source.id];
  else legalAssistantToolGroups[source.id] = groupId;
  renderLegalAssistantTools();
}

function getLegalAssistantTool(toolId) {
  return LEGAL_ASSISTANT_TOOLS.find(tool => tool.id === toolId);
}

function openRegisteredLegalTool(toolId, closeMenu = false) {
  const tool = getLegalAssistantTool(toolId);
  if (!tool || typeof tool.action !== 'function') return;
  const launchTool = () => {
    tool.action();
    if (window.innerWidth <= 768 && document.body.classList.contains('mobile-sidebar-open')) {
      closeMobileSidebar();
    }
  };
  if (!closeMenu) {
    launchTool();
    return;
  }
  // 先使同体菜单进入收缩态，再打开目标页面，避免加载期间留下空白面板。
  window.closeToolsMenu?.();
  window.requestAnimationFrame(launchTool);
}

function installHorizontalGestureLock(el) {
  if (!el || el.dataset.horizontalGestureLockReady === '1') return;
  el.dataset.horizontalGestureLockReady = '1';
  let startX = 0;
  let startY = 0;
  let startLeft = 0;
  let axis = '';
  const threshold = 7;

  el.addEventListener('touchstart', event => {
    if (event.touches.length !== 1) return;
    const touch = event.touches[0];
    startX = touch.clientX;
    startY = touch.clientY;
    startLeft = el.scrollLeft;
    axis = '';
  }, { passive: true });

  el.addEventListener('touchmove', event => {
    if (event.touches.length !== 1) return;
    const touch = event.touches[0];
    const dx = touch.clientX - startX;
    const dy = touch.clientY - startY;
    const ax = Math.abs(dx);
    const ay = Math.abs(dy);
    if (!axis && Math.max(ax, ay) >= threshold) {
      axis = ax > ay ? 'x' : 'y';
    }
    if (axis !== 'x') return;
    event.preventDefault();
    el.scrollLeft = startLeft - dx;
  }, { passive: false });

  el.addEventListener('touchend', () => { axis = ''; }, { passive: true });
  el.addEventListener('touchcancel', () => { axis = ''; }, { passive: true });

  el.addEventListener('wheel', event => {
    if (el.scrollWidth <= el.clientWidth + 1) return;
    event.preventDefault();
    const dx = Math.abs(event.deltaX);
    const dy = Math.abs(event.deltaY);
    el.scrollLeft += event.shiftKey || dx >= dy ? event.deltaX : event.deltaY;
  }, { passive: false });
}

function legalAssistantMenuEntry(tool) {
  const {id, icon} = tool;
  const title = escapeHtml(tool.title);
  const subtitle = escapeHtml(legalAssistantToolSubtitle(tool));
  if (!legalAssistantToolsEditing) return `
    <button class="tools-popup-item" data-tool-id="${id}" type="button" role="menuitem"
            onclick="openRegisteredLegalTool('${id}', true)" title="${subtitle || title}">
      <span class="tools-popup-item-icon">${icon}</span>
      <span class="tools-popup-item-body"><strong>${title}</strong><small>${subtitle}</small></span>
    </button>`;

  const hidden = legalAssistantHiddenTools.has(id);
  const visibility = (hidden ? '显示' : '隐藏') + title;
  return `
    <div class="tools-popup-item is-editing${hidden ? ' is-concealed' : ''}" data-tool-id="${id}"
         ondragover="overLegalAssistantToolDrag(event, '${id}')" ondragleave="leaveLegalAssistantToolDrag(event)"
         ondrop="dropLegalAssistantTool(event, '${id}')">
      <span class="tools-popup-drag-handle" draggable="true" role="button" tabindex="0"
            aria-label="移动${title}，方向键可调整位置与分类" title="拖动或用方向键移动${title}"
            onkeydown="moveLegalAssistantToolWithKeyboard(event, '${id}')"
            ondragstart="beginLegalAssistantToolDrag(event, '${id}')" ondragend="endLegalAssistantToolDrag()">
        <span class="tools-popup-item-icon">${icon}</span><strong>${title}</strong>
      </span>
      <button type="button" class="tools-popup-visibility" aria-label="${visibility}" title="${visibility}"
              onclick="toggleLegalAssistantToolVisibility(this, '${id}')">
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <g><path d="M2 12Q12 -2 22 12Q12 26 2 12Z"/><circle cx="12" cy="12" r="3"/></g>
          <path d="M3 3l18 18M9 5.7C14 4 19 7 22 12l-3 3.5M6 7.5 2 12q6 9 14 6M10 10a3 3 0 0 0 4 4"/>
        </svg>
      </button>
      <button type="button" class="tools-popup-subtitle" aria-label="编辑${title}的副标题"
              title="${subtitle || '添加副标题'}" onclick="editLegalAssistantToolSubtitle(this, '${id}')">${subtitle || '添加副标题'}</button>
    </div>`;
}

function renderLegalAssistantTools() {
  const tools = orderedLegalAssistantTools().filter(tool => tool.id !== 'knowledge_expand');
  const visibleTools = tools.filter(tool => !legalAssistantHiddenTools.has(tool.id));
  const quickList = $('quick-tools-list');
  if (quickList) {
    const query = (($('quick-tool-search-input') && $('quick-tool-search-input').value) || '').trim().toLowerCase();
    const quickTools = tools
      .filter(tool => tool.highFrequency !== false)
      .filter(tool => {
        if (!query) return true;
        return `${tool.title || ''} ${legalAssistantToolSubtitle(tool)}`.toLowerCase().includes(query);
      });
    quickList.innerHTML = quickTools.length ? quickTools.map(tool => `
      <button class="quick-tool-card" data-tool-id="${tool.id}" type="button" onclick="openRegisteredLegalTool('${tool.id}')" title="${escapeHtml(tool.title)}">
        <span class="quick-tool-icon">${tool.icon}</span>
        <span class="quick-tool-text">
          <strong>${escapeHtml(tool.title)}</strong>
          <small>${escapeHtml(legalAssistantToolSubtitle(tool))}</small>
        </span>
      </button>
    `).join('') : '<div class="quick-tool-empty">未找到工具</div>';
    installHorizontalGestureLock(quickList);
  }

  const popupList = $('tools-popup-list');
  if (popupList) {
    const editing = legalAssistantToolsEditing;
    const items = editing ? tools : visibleTools;
    const groups = LEGAL_ASSISTANT_GROUPS.map(group => ({
      ...group, entries: items.filter(tool => legalAssistantToolGroup(tool) === group.id)
    })).filter(group => editing || group.entries.length);
    $('tools-popup').classList.toggle('is-editing', editing);
    document.querySelector('.tools-popup-heading > small').textContent = editing
      ? '拖动名称排序，点副标题修改，点眼睛显示或隐藏'
      : groups.map(group => group.title).join('、');
    const sections = groups.map(({id, title, entries}) => `
      <section class="tools-popup-group${editing ? ' is-editing' : ''}" data-tools-group="${id}"
               ${editing ? `ondragover="event.preventDefault()" ondrop="dropLegalAssistantToolInGroup(event, '${id}')"` : ''}>
        <div class="tools-popup-col-title">${escapeHtml(title)}</div>
        <div class="tools-popup-group-list">${entries.map(legalAssistantMenuEntry).join('')}</div>
      </section>`).join('');
    popupList.innerHTML = groups.length
      ? `<div class="tools-popup-groups" style="--tools-columns:${groups.length}">${sections}</div>`
      : '<div class="tools-popup-empty">已隐藏所有入口，点击右上角的编辑按钮即可恢复。</div>';
    const categories = $('tools-popup-categories');
    if (categories) categories.innerHTML = groups.map(group =>
      `<button type="button" onclick="scrollToolsGroup('${group.id}')">${escapeHtml(group.title)}</button>`
    ).join('');
    renderLegalAssistantToolsEditActions();
    window.positionToolsPopup?.();
  }
}

function toggleQuickToolSearch() {
  const wrap = $('quick-tool-search-wrap');
  const input = $('quick-tool-search-input');
  if (!wrap || !input) return;
  const open = !wrap.classList.contains('open');
  wrap.classList.toggle('open', open);
  if (open) {
    setTimeout(() => input.focus(), 0);
  } else if (input.value) {
    input.value = '';
    renderLegalAssistantTools();
  }
}

function clearQuickToolSearch() {
  const input = $('quick-tool-search-input');
  const wrap = $('quick-tool-search-wrap');
  if (!input) return;
  input.value = '';
  renderLegalAssistantTools();
  if (wrap) wrap.classList.remove('open');
}

function handleQuickToolSearchKeydown(event) {
  if (event.key === 'Escape') {
    event.preventDefault();
    clearQuickToolSearch();
  } else if (event.key === 'Enter') {
    const firstTool = document.querySelector('#quick-tools-list .quick-tool-card');
    if (firstTool) {
      event.preventDefault();
      firstTool.click();
    }
  }
}

function initMainPageWheelScroll() {
  const area = $('tab-content-area');
  if (!area || area.dataset.mainWheelScrollReady === '1') return;
  area.dataset.mainWheelScrollReady = '1';
  area.addEventListener('wheel', (e) => {
    const mainPage = $('tab-page-main');
    if (!mainPage || !mainPage.classList.contains('active')) return;
    if (document.querySelector('.modal-overlay.show, .modal.open, .ask-panel.open, .filter-drawer.show, .preview-drawer.show')) return;
    if (e.target && e.target.closest('input, textarea, select, .sidebar, .tab-iframe, .search-suggestions, .density-dropdown, .tools-popup')) return;

    const maxScroll = area.scrollHeight - area.clientHeight;
    if (maxScroll <= 0) return;
    const next = Math.max(0, Math.min(maxScroll, area.scrollTop + e.deltaY));
    if (next === area.scrollTop) return;
    e.preventDefault();
    area.scrollTop = next;
  }, { passive: false });
}
