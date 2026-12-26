// Only navigation targets belong here. Never resolve an arbitrary function or shortcut from a URL.
const links = new Map([
  ['home', app => app.goToMainView()],
  ['guide', app => app.StellaWelcome.open()],
  ['tools', app => app.openToolsMenu()],
  ['pages', app => app.openPagesOverview()],
  ['settings', app => app.openSettingsModal()],
  ['reminders', app => { app.goToMainView(); app.toggleHomeReminderPopup(); }],
  ['search', app => { app.goToMainView(); app.focusCurrentKnowledgeSearch(); }],
  ['laws', app => { app.goToMainView(); app.selectLawBranch(); }],
  ['trash', app => app.openArticleTrash()],
  ['notes', app => app.openMyNotesTab()],
  ['center', app => app.openLegalKnowledgeTab()],
  ['explore', app => app.openKnowledgeExpandTab()],
  ['case-stats', app => app.openCaseStatsTab()],
  ['ai-api', app => app.openAiApiManagerFromSettings()],
  ['search-api', app => app.openSearchApiManagerFromSettings()],
  ['ocr', app => app.openOcrSettingsFromSettings()],
  ['mcp', app => app.openMcpManagerFromSettings()],
  ['skills', app => app.openSkillManagerFromSettings()],
  ['workbuddy', app => app.openWorkbuddyTaskCenter()],
  ['court-settings', app => {
    app.openCourtOnlineService();
    return inPage(app, '/case-manager', page => page.openCourtLoginSetup());
  }],
]);

// A single click can open a new page or return to an existing one. Do not act on
// a different page if the reader has already switched away while it was loading.
async function inPage(app, path, navigate) {
  const frame = app.document.querySelector('.tab-page.active > iframe.tab-iframe');
  if (!frame) throw new Error('Missing workspace frame');
  if (frame.contentDocument?.location.pathname !== path || frame.contentDocument.readyState !== 'complete') {
    await new Promise(resolve => frame.addEventListener('load', resolve, { once: true }));
  }
  if (!frame.isConnected || !frame.closest('.tab-page.active')) return;
  if (frame.contentDocument?.location.pathname !== path) throw new Error('Unexpected workspace page');
  return navigate(frame.contentWindow);
}

function group(prefix, names, open) {
  for (const name of names) links.set(prefix + name, app => open(app, name));
}

group('', [
  'case_manager', 'court_directory', 'court_online_service', 'automated_filing', 'case_workflows',
  'case_archive', 'team_expenses', 'fada', 'suohan', 'rep_identity', 'power_attorney', 'document_bundle',
  'business_approval', 'quick_approval', 'case_ai', 'interest', 'qq_mail', 'invoice_center',
  'mingsi_meeting', 'scanner_inbox', 'personal_center',
], (app, id) => {
  if (!app.getLegalAssistantTool(id)) return app.showToast('当前版本未提供此功能。', 'warning');
  app.openRegisteredLegalTool(id);
});
group('', [
  'all_knowledge', 'add_knowledge', 'recent_workspace', 'ask_results', 'recommendations',
  'kb_stats', 'recording', 'court_downloads', 'download_center',
], (app, id) => app.getShortcutActions().find(action => action.id === id).run());

links.set('group.phone-sync', app => {
  if (!app.document.getElementById('settings-section-phone-sync')) return app.showToast('请在电脑本机打开手机同步设置。', 'warning');
  app.openSettingsModal('phone-sync');
});
group('group.', ['ai-extensions', 'workspace', 'productivity', 'appearance', 'security', 'system', 'backup'],
  (app, name) => app.openSettingsModal(name));
group('setting.', [
  'work-sidebar', 'offline-cache', 'storage', 'case-folder-names', 'judicial-delivery', 'automated-filing',
  'shortcuts', 'directory', 'open-pages', 'search', 'home-workbench', 'color', 'launch', 'brand',
  'contract-template', 'personal-center', 'login-user', 'support', 'performance', 'backup', 'backup-files',
], (app, name) => {
  const id = name === 'home-workbench' ? 'settings-home-workbench' : 'settings-section-' + name;
  const section = app.document.getElementById(id);
  if (!section) return app.showToast('当前版本未提供此设置。', 'warning');
  app.openSettingsModal(section.dataset.settingsGroup);
  app.SettingsAccordion.open(section);
  const head = section.querySelector('.settings-section-head');
  head.scrollIntoView({ block: 'start' });
  head.focus({ preventScroll: true });
});
group('mail.', ['qq_mail', 'qq_exmail', 'netease_exmail'], (app, account) => {
  // Switching accounts inside this page changes its URL without updating iframe.src.
  // Use the account switcher so a return visit also keeps the other form's draft.
  const frame = app.document.querySelector('.mcp-manager-frame');
  if (frame?.contentDocument?.querySelector('.mail-mode #drawerBackdrop.open')) {
    app.switchTab(frame.closest('.tab-page').id);
    return frame.contentWindow.switchMailAccount(account);
  }
  app.openMailConfigFromSettings(account);
});

group('add.', ['url', 'file', 'localpath', 'blank', 'national-law', 'check'], (app, name) => {
  app.openSubmitModal();
  if (name === 'check') app.switchSubmitModalTab('national-law', { skipResume: true });
  else if (name !== 'url') app.switchSubmitModalTab(name);
});
group('directory.', ['laws', 'domain', 'customLib', 'author', 'suggestions', 'history'], (app, name) => {
  const review = name === 'suggestions' || name === 'history';
  const opened = app.openKnowledgeDirectoryManager(review ? 'domain' : name);
  if (review) app.setDomainModalTab(name);
  return opened;
});
group('center.', ['today', 'search', 'review', 'governance'], (app, mode) => {
  app.openLegalKnowledgeTab();
  return inPage(app, '/legal-knowledge', page => page.document.querySelector('[data-mode="' + mode + '"]').click());
});
group('explore.', ['search', 'enterprise', 'monitor'], (app, name) => {
  app.openKnowledgeExpandTab();
  return inPage(app, '/knowledge-expand', page => page.document.querySelector('[data-explore-tab="' + name + '"]').click());
});
group('ai.', ['ask', 'history', 'sources', 'files', 'options', 'preset', 'skill'], (app, name) => {
  // Revisit an open conversation without clearing its context or starting a new one.
  const existing = app.document.querySelector('.tab-page[data-tab-type="ai_ask"]');
  if (existing) app.switchTab(existing.id);
  else app.openRegisteredLegalTool('ai_ask');
  if (name === 'ask') return;
  if (name === 'history') return app.toggleAskHistorySidebar(true);
  const button = app.document.getElementById('ask-' + name + '-btn');
  if (button.getAttribute('aria-expanded') !== 'true') button.click();
});

group('case.', ['new', 'series', 'clients', 'opponents', 'todos', 'hearings', 'preservations', 'appeals',
  'judicialMessages', 'sms-settings', 'caseCalendar'], (app, name) => {
  // Like the home workbench, leave any open case drawer or series edit intact.
  app.openCaseManagerTab();
  return inPage(app, '/case-manager', page => {
    if (name === 'new') return page.openNewCaseDetail();
    if (name === 'series') return page.chooseNewSeries();
    if (name === 'clients') return page.openClientManager();
    if (name === 'opponents') return page.openOpponentManager();
    if (name === 'sms-settings') {
      page.switchTab('judicialMessages');
      return page.openJudicialSettings();
    }
    page.switchTab(name);
  });
});
group('court.', ['todo', 'message', 'delivery', 'cases', 'layy', 'hearings', 'readings'],
  (app, kind) => app.openCourtOnlineService(0, { kind }));
const workflowButtons = {
  timeline: 'timelineMode', visualization: 'visualizationMode', tasks: 'agentMode',
  knowledge: 'knowledgeMode', fact: 'factMode', evidence: 'bookMode', research: 'researchMode',
};
group('flow.', Object.keys(workflowButtons), (app, mode) => {
  app.openCaseWorkflowsTab(0, '', mode === 'timeline' ? '' : mode);
  return inPage(app, '/case-workflows', page => {
    const button = page.document.getElementById(workflowButtons[mode]);
    if (button.getAttribute('aria-pressed') !== 'true') button.click();
  });
});
group('calc.', ['interest', 'fee', 'risk'], (app, name) => {
  app.openInterestCalcTab();
  return inPage(app, '/interest-calculator', page => page.switchToolTab(name));
});

export async function openManualTarget(app, target) {
  const open = links.get(target);
  if (!open) return app.showToast('未找到该功能，请重新打开使用说明书。', 'warning');
  try {
    await open(app);
  } catch (error) {
    console.warn('说明书跳转失败', target, error);
    app.showToast('未能打开指定位置，请在工作台重试。', 'warning');
  }
}
