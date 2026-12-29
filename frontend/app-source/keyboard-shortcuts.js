
/* ─────────────────────────────────────────────
   键盘快捷键初始化
───────────────────────────────────────────── */
const SHORTCUT_BINDINGS_KEY = window.ApexSearchShortcut?.bindingKey || 'legal_kb_shortcut_bindings_v1';
const SHORTCUT_WINDOWS = /Win/i.test(navigator.userAgentData?.platform || navigator.platform || navigator.userAgent);
const SHORTCUT_KEY_ROWS = [
  ['1', '2', '3', '4', '5', '6', '7', '8', '9', '0', '-', '='],
  ['q', 'w', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p'],
  ['a', 's', 'd', 'f', 'g', 'h', 'j', 'k', 'l'],
  ['z', 'x', 'c', 'v', 'b', 'n', 'm'],
  ['ArrowLeft', 'ArrowUp', 'ArrowDown', 'ArrowRight'],
];
const DEFAULT_SHORTCUT_BINDINGS = Object.freeze({
  '1': { actionId: 'all_knowledge', modifiers: ['alt'] },
  '2': { actionId: 'add_knowledge', modifiers: ['alt'] },
  '3': { actionId: 'ai_ask', modifiers: ['alt'] },
  '4': { actionId: 'case_manager', modifiers: ['alt'] },
  '5': { actionId: 'case_home_lookup', modifiers: ['alt'] },
  '6': { actionId: 'legal_knowledge', modifiers: ['alt'] },
  '7': { actionId: 'fada', modifiers: ['alt'] },
  '8': { actionId: 'interest', modifiers: ['alt'] },
  '9': { actionId: 'suohan', modifiers: ['alt'] },
  '0': { actionId: 'power_attorney', modifiers: ['alt'] },
  q: { actionId: 'focus_search', modifiers: ['alt'] },
  w: { actionId: 'ask_results', modifiers: ['alt'] },
  e: { actionId: 'knowledge_expand', modifiers: ['alt'] },
  r: { actionId: 'recommendations', modifiers: ['alt'] },
  t: { actionId: 'notes', modifiers: ['alt'] },
  y: { actionId: 'rep_identity', modifiers: ['alt'] },
  u: { actionId: 'kb_stats', modifiers: ['alt'] },
  i: { actionId: 'page_overview', modifiers: ['alt'] },
  o: { actionId: 'settings', modifiers: ['alt'] },
  p: { actionId: 'tools', modifiers: ['alt'] },
});
let shortcutKeyFilter = 'all';
let selectedShortcutKey = '';
let shortcutBulkFrom = 'alt', shortcutBulkTo = SHORTCUT_WINDOWS ? 'ctrl' : 'meta';

// 快捷键功能目录以页面类型为唯一来源。新增加一个可独立打开的 TAB_TYPES
// 页面后，会自动出现在这里；只有必须依附某篇文章、某个案件或外部链接的
// 上下文页面才不提供全局快捷键入口。
const SHORTCUT_CONTEXTUAL_TAB_TYPES = new Set([
  TAB_TYPES.MAIN,
  TAB_TYPES.ARTICLE,
  TAB_TYPES.DOCUMENT_EDITOR,
  TAB_TYPES.CASE_FILES,
  TAB_TYPES.RESEARCH_PROJECTS, // retired page; legacy shortcuts must not reopen it
  TAB_TYPES.EXTERNAL,
]);

// 已有功能使用用户可读名称和稳定动作 ID，确保旧版快捷键绑定继续有效。
// 未登记的新页面仍会自动以其页面类型加入“其他功能”分类。
const SHORTCUT_TAB_ACTION_META = Object.freeze({
  [TAB_TYPES.FADA_WANG]: { id: 'fada', label: '法答网', category: '法律工具' },
  [TAB_TYPES.INTEREST_CALC]: { id: 'interest', label: '计算工具', category: '法律工具' },
  [TAB_TYPES.SUOHAN]: { id: 'suohan', label: '所函生成', category: '法律工具' },
  [TAB_TYPES.POWER_ATTORNEY]: { id: 'power_attorney', label: '授权委托书', category: '法律工具' },
  [TAB_TYPES.REP_IDENTITY_CERT]: { id: 'rep_identity', label: '法定代表人证明', category: '法律工具' },
  [TAB_TYPES.DOCUMENT_BUNDLE]: { id: 'document_bundle', label: '文书合集', category: '法律工具' },
  [TAB_TYPES.BUSINESS_APPROVAL]: { id: 'business_approval', label: '业务审批表', category: '法律工具' },
  [TAB_TYPES.KNOWLEDGE_EXPAND]: { id: 'knowledge_expand', label: '探索', category: '检索与问答' },
  [TAB_TYPES.MY_NOTES]: { id: 'notes', label: '我的笔记', category: '知识库' },
  [TAB_TYPES.LEGAL_KNOWLEDGE]: { id: 'legal_knowledge', label: '知识中心', category: '知识库' },
  [TAB_TYPES.RECOMMENDATIONS]: { id: 'recommendations', label: '今日推荐', category: '知识库' },
  [TAB_TYPES.AI_ASK]: { id: 'ai_ask', label: 'AI增强', category: '检索与问答', run: () => { askContext = null; openAskPanel(); } },
  [TAB_TYPES.CASE_AI]: { id: 'case_ai', label: '案件 AI 管理', category: '检索与问答', run: () => { openCaseAiPanel(); } },
  [TAB_TYPES.CASE_MANAGER]: { id: 'case_manager', label: '案件管理', category: '案件工作' },
  [TAB_TYPES.COURT_DIRECTORY]: { id: 'court_directory', label: '法院通讯录', category: '案件工作' },
  [TAB_TYPES.COURT_ONLINE]: { id: 'court_online', label: '一张网', category: '案件工作' },
  [TAB_TYPES.AUTOMATED_FILING]: { id: 'automated_filing', label: '自动化立案', category: '案件工作' },
  [TAB_TYPES.EMAIL]: { id: 'email', label: '电子邮箱', category: '工作工具' },
  [TAB_TYPES.QQ_MAIL]: { id: 'qq_mail', label: 'QQ 邮箱', category: '工作工具' },
  [TAB_TYPES.QQ_EXMAIL]: { id: 'qq_exmail', label: '腾讯企业邮箱', category: '工作工具' },
  [TAB_TYPES.NETEASE_EXMAIL]: { id: 'netease_exmail', label: '网易企业邮箱', category: '工作工具' },
  [TAB_TYPES.INVOICE_CENTER]: { id: 'invoice_center', label: '发票中心', category: '工作工具' },
  [TAB_TYPES.RECORDING]: { id: 'recording', label: '会议录音', category: '工作工具' },
  [TAB_TYPES.MINGSI_MEETING]: { id: 'mingsi_meeting', label: '会议室预定', category: '工作工具' },
  [TAB_TYPES.COURT_DOWNLOADS]: { id: 'court_downloads', label: '卷宗下载进度', category: '案件工作' },
  [TAB_TYPES.DOWNLOAD_CENTER]: { id: 'download_center', label: '下载中心', category: '工作工具' },
  [TAB_TYPES.SCANNER_INBOX]: { id: 'scanner_inbox', label: '扫描件收件箱', category: '工作工具' },
  [TAB_TYPES.TEAM_EXPENSES]: { id: 'team_expenses', label: '团队费用', category: '工作工具' },
  [TAB_TYPES.KB_STATS]: { id: 'kb_stats', label: '可视化统计', category: '界面与管理' },
  [TAB_TYPES.AI_API_MANAGER]: { id: 'ai_api', label: 'AI API 管理', category: '界面与管理' },
  [TAB_TYPES.SEARCH_API_MANAGER]: { id: 'search_api', label: '搜索引擎 API', category: '界面与管理' },
  [TAB_TYPES.OCR_SETTINGS]: { id: 'ocr_settings', label: 'OCR 配置与测试', category: '界面与管理' },
  [TAB_TYPES.MCP_MANAGER]: { id: 'mcp_manager', label: 'MCP 服务管理', category: '界面与管理' },
  [TAB_TYPES.SKILL_MANAGER]: { id: 'skill_manager', label: 'Skill 管理', category: '界面与管理' },
  [TAB_TYPES.WORKBUDDY_MANAGER]: { id: 'workbuddy_manager', get label() { return window.StellaTaskCenter?.name || 'AI扩展任务中心'; }, category: '界面与管理', run: () => openWorkbuddyTaskCenter() },
  [TAB_TYPES.USER_MANUAL]: { id: 'user_manual', label: '使用说明书', category: '界面与管理' },
  [TAB_TYPES.PERSONAL_CENTER]: { id: 'personal_center', label: '个人中心', category: '界面与管理' },
});

function shortcutFallbackTabLabel(type) {
  return String(type || '新功能').split(/[_-]+/).map(word => word.toUpperCase() === 'AI' ? 'AI' : word).join(' ');
}

function getShortcutTabActions() {
  return Object.values(TAB_TYPES)
    .filter(type => !SHORTCUT_CONTEXTUAL_TAB_TYPES.has(type))
    .map(type => {
      const meta = SHORTCUT_TAB_ACTION_META[type] || {};
      const label = meta.label || shortcutFallbackTabLabel(type);
      return {
        id: meta.id || `tab_${type}`,
        label,
        category: meta.category || '其他功能',
        run: meta.run || (() => openTab(type, label)),
      };
    });
}

function getShortcutActions() {
  const caseHome = getLaunchWorkspace() === 'case';
  return [
    // 保留已绑定的按键和动作 ID。“全部知识”与“案件管理”仍是独立动作。
    { id: 'return_home', label: caseHome ? '案件首页' : '返回首页', category: '界面与管理', run: caseHome ? activateCaseHome : goToMainView },
    { id: 'all_knowledge', label: '全部知识', category: '知识库', run: () => { goToMainView(); switchView('all', document.querySelector('[data-view="all"]')); } },
    { id: 'focus_search', label: '聚焦当前搜索', category: '知识库', run: focusCurrentKnowledgeSearch },
    { id: 'case_home_lookup', label: '案件速查', category: '案件工作', run: openCaseHomeLookup },
    { id: 'add_knowledge', label: '添加知识', category: '知识库', run: openSubmitModal },
    { id: 'ask_results', label: '基于当前结果问答', category: '检索与问答', run: openCurrentResultsAskPanel },
    { id: 'prepaid_expense', label: '新增垫付费用', category: '案件工作', run: openPrepaidExpenseEntryShortcut },
    { id: 'toggle_sidebar', label: '折叠/展开侧边栏', category: '界面与管理', run: () => toggleSidebar() },
    { id: 'page_back', label: '返回到上一页面', category: '界面与管理', run: () => navigateWorkspacePage(false) },
    { id: 'page_forward', label: '撤销返回上一页面', category: '界面与管理', run: () => navigateWorkspacePage(true) },
    { id: 'page_overview', label: '页面总览', category: '界面与管理', run: toggleOpenPagesOverview },
    { id: 'tools', label: '打开效率中心', category: '界面与管理', run: () => window.toolsMenuOpen ? window.closeToolsMenu?.() : window.openToolsMenu?.() },
    { id: 'toggle_theme', label: '切换深浅模式', category: '界面与管理', run: toggleTheme },
    { id: 'recent_workspace', label: '最近阅读', category: '界面与管理', run: showRecentWorkspace },
    { id: 'save_view', label: '保存当前视图', category: '界面与管理', run: saveCurrentView },
    { id: 'settings', label: '打开设置', category: '界面与管理', run: () => openSettingsModal() },
    { id: 'storage', label: '储存管理', category: '界面与管理', run: openStorageModal },
    { id: 'close_tab', label: '关闭当前页面', category: '界面与管理', run: () => tabState.activeTabId === 'main' ? showToast('主页无法关闭') : closeTab(tabState.activeTabId) },
    ...getShortcutTabActions(),
  ];
}

function cloneDefaultShortcutBindings() {
  return Object.fromEntries(Object.entries(DEFAULT_SHORTCUT_BINDINGS).map(([key, value]) => [key, { actionId: value.actionId, modifiers: [...value.modifiers] }]));
}

function loadShortcutBindings() {
  const validKeys = new Set(SHORTCUT_KEY_ROWS.flat());
  const validActions = new Set(getShortcutActions().map(action => action.id));
  try {
    const saved = JSON.parse(readWorkspaceValue(SHORTCUT_BINDINGS_KEY) || 'null');
    if (!saved || typeof saved !== 'object' || Array.isArray(saved)) return cloneDefaultShortcutBindings();
    const clean = {};
    Object.entries(saved).forEach(([key, binding]) => {
      const modifiers = Array.isArray(binding?.modifiers)
        ? [...new Set(binding.modifiers.filter(item => ['meta', 'alt', 'ctrl', 'shift'].includes(item)))]
        : [];
      if (validKeys.has(key) && validActions.has(binding?.actionId) && modifiers.length) {
        clean[key] = { actionId: binding.actionId, modifiers };
      }
    });
    return clean;
  } catch (_) {
    return cloneDefaultShortcutBindings();
  }
}

async function saveShortcutBindings(bindings) {
  try {
    await writeWorkspaceValue(SHORTCUT_BINDINGS_KEY, JSON.stringify(bindings));
    return true;
  } catch (error) {
    showToast(error?.name === 'QuotaExceededError' ? '本机存储空间不足，快捷键未保存' : '快捷键未保存，请检查本机存储权限后重试', 'warning');
    return false;
  }
}

function shortcutModifierLabel(modifier) {
  return (SHORTCUT_WINDOWS ? { meta: 'Win', alt: 'Alt', ctrl: 'Ctrl', shift: 'Shift' } : { meta: '⌘', alt: '⌥', ctrl: '⌃', shift: '⇧' })[modifier] || modifier;
}

function shortcutKeyLabel(key) {
  return ({ArrowLeft:'←', ArrowUp:'↑', ArrowDown:'↓', ArrowRight:'→'})[key] || key.toUpperCase();
}

function formatShortcut(binding, key, words = false) {
  if (!binding) return '未绑定';
  const labels = SHORTCUT_WINDOWS ? { meta: 'Win', alt: 'Alt', ctrl: 'Ctrl', shift: 'Shift' } : words
    ? { meta: 'Command', alt: 'Option', ctrl: 'Control', shift: 'Shift' }
    : { meta: '⌘', alt: '⌥', ctrl: '⌃', shift: '⇧' };
  const modifiers = ['ctrl', 'alt', 'shift', 'meta'].filter(item => binding.modifiers.includes(item)).map(item => labels[item]);
  return words || SHORTCUT_WINDOWS ? `${modifiers.join(' + ')} + ${shortcutKeyLabel(key)}` : `${modifiers.join('')}${shortcutKeyLabel(key)}`;
}

function shortcutActionLabel(actionId) {
  const entry = Object.entries(loadShortcutBindings()).find(([, binding]) => binding.actionId === actionId);
  return entry ? formatShortcut(entry[1], entry[0]) : '';
}

function shortcutKeyFromEvent(event) {
  const arrow = event.code || event.key;
  if (/^Arrow(Left|Up|Down|Right)$/.test(arrow)) return arrow;
  if (window.ApexSearchShortcut) return window.ApexSearchShortcut.keyFromEvent(event);
  if (/^Key[A-Z]$/.test(event.code || '')) return event.code.slice(3).toLowerCase();
  if (/^Digit[0-9]$/.test(event.code || '')) return event.code.slice(5);
  if (event.code === 'Minus') return '-';
  if (event.code === 'Equal') return '=';
  return '';
}

function isShortcutEditableTarget(target) {
  return Boolean(target?.isContentEditable || target?.closest?.('input, textarea, select, [contenteditable="true"], [role="textbox"]'));
}

// AI增强页面打开后提问输入框自动聚焦：若仍按“可编辑元素一律拦截”，
// 该页面内所有已配置快捷键都会失效。这里放行 AI增强面板内部的可编辑元素。
function isInsideAskPanelEditableTarget(target) {
  return Boolean(target?.closest?.('#ask-panel input, #ask-panel textarea'));
}

function focusCurrentKnowledgeSearch() {
  const search = window.ApexSearchShortcut;
  if (!search) return false;
  const layer = search.foreground(document);
  if (layer) {
    if (layer.matches('#ask-panel:not(.history-open)')) toggleAskHistorySidebar(true);
    return search.toggle(layer);
  }

  const sidebar = $('sidebar');
  if (sidebar?.classList.contains('mobile-open') && !sidebar.inert) return search.toggle(sidebar);

  const page = $(tabState.activeTabId === 'main' ? 'tab-page-main' : tabState.activeTabId);
  if (!page) return false;
  if (page.notesWorkspace && !document.activeElement?.matches('input, textarea')) {
    // 在窄屏详情和专注阅读中先回到笔记列表，重复快捷键仍走共享的失焦行为。
    page.notesWorkspace.focusSearch();
    return true;
  }
  const focusedFrame = document.activeElement;
  const frame = focusedFrame?.matches('iframe') && page.contains(focusedFrame)
    ? focusedFrame : page.querySelector('iframe.tab-iframe');
  if (frame) {
    const child = search.frameDocument(frame);
    return child ? search.toggleDocument(child) : false;
  }

  const ask = page.querySelector('#ask-panel.open');
  if (ask && !ask.classList.contains('history-open')) toggleAskHistorySidebar(true);
  const readerFind = page.querySelector('.mobile-reader-bar .mobile-reader-find');
  if (readerFind && !ask) {
    readerFind.click();
    return true;
  }
  return search.toggle(page);
}

function handleCustomShortcutEvent(event) {
  if (event.defaultPrevented || event.repeat || event.isComposing) return false;
  const key = shortcutKeyFromEvent(event);
  if (!key) return false;
  if (key.startsWith('Arrow') && (isShortcutEditableTarget(event.target) ||
      !(event.altKey || event.ctrlKey || event.metaKey || event.shiftKey))) return false;
  const binding = loadShortcutBindings()[key];
  if (!binding) return false;
  const matches = event.metaKey === binding.modifiers.includes('meta')
    && event.altKey === binding.modifiers.includes('alt')
    && event.ctrlKey === binding.modifiers.includes('ctrl')
    && event.shiftKey === binding.modifiers.includes('shift');
  if (!matches) return false;
  if (binding.actionId === 'focus_search') {
    if (!focusCurrentKnowledgeSearch()) return false;
    event.preventDefault();
    event.stopPropagation();
    return true;
  }
  const fromCaseSearch = binding.actionId === 'case_home_lookup'
    && event.target?.matches?.('[data-apex-page-search]')
    && getCaseManagerTabForMessageSource(event.target.ownerDocument.defaultView);
  if (binding.actionId !== 'page_overview' && !fromCaseSearch
      && isShortcutEditableTarget(event.target)
      && !isInsideAskPanelEditableTarget(event.target)) return false;
  const action = getShortcutActions().find(item => item.id === binding.actionId);
  if (!action) return false;
  event.preventDefault();
  event.stopPropagation();
  if (binding.actionId !== 'settings') closeSettingsModal();
  window.setTimeout(() => action.run(), 0);
  return true;
}

// The macOS menu receives Command+R before WKWebView. The shell asks the
// page to dispatch it when it is bound; an unbound key still reloads normally.
window.stellaHandleNativeReloadShortcut = function () {
  let target = document.activeElement;
  try {
    while (target?.tagName === 'IFRAME' && target.contentDocument?.activeElement) {
      // macOS dispatches ⌘R to the application before WebKit sees keydown.
      if (target.hasAttribute('data-stella-editor') && target.stellaDocument?.alignRight?.()) return true;
      target = target.contentDocument.activeElement;
    }
  } catch (_) { /* An inaccessible frame is not an editable target we can inspect. */ }
  return handleCustomShortcutEvent({
    code: 'KeyR', key: 'r', metaKey: true, ctrlKey: false, altKey: false, shiftKey: false,
    repeat: false, defaultPrevented: false, target,
    preventDefault() {}, stopPropagation() {},
  });
};

function renderShortcutKeyboard() {
  const keyboard = document.getElementById('shortcut-keyboard');
  if (!keyboard) return;
  if (SHORTCUT_WINDOWS) {
    document.querySelectorAll('[data-bulk-from], [data-bulk-to]').forEach(button => {
      const modifier = button.dataset.bulkFrom || button.dataset.bulkTo;
      button.textContent = shortcutModifierLabel(modifier);
      button.hidden = modifier === 'meta';
      if (modifier === 'meta') button.style.display = 'none';
      button.setAttribute('aria-pressed', String(modifier === (button.dataset.bulkFrom ? shortcutBulkFrom : shortcutBulkTo)));
    });
    const notes = document.querySelectorAll('.shortcut-system-notes kbd');
    if (notes[0]) notes[0].textContent = 'Ctrl + F';
    const overview = Object.entries(loadShortcutBindings()).find(([, binding]) => binding.actionId === 'page_overview');
    if (notes[2]) notes[2].textContent = overview ? formatShortcut(overview[1], overview[0]) : '未绑定';
    const holdSettings = document.getElementById('settings-section-open-pages');
    if (holdSettings) { holdSettings.hidden = true; holdSettings.style.display = 'none'; }
    renderOpenPagesCommandSideSetting();
  }
  const bindings = loadShortcutBindings();
  const actionMap = new Map(getShortcutActions().map(action => [action.id, action]));
  // 用户可能在编辑快捷键时切换了首页，只同步名称，保留未保存的按键和动作。
  const homeOption = document.querySelector('#shortcut-action-select option[value="return_home"]');
  if (homeOption) homeOption.textContent = actionMap.get('return_home').label;
  const total = SHORTCUT_KEY_ROWS.flat().length;
  const boundCount = Object.keys(bindings).length;
  const count = document.getElementById('shortcut-bound-count');
  const totalLabel = document.getElementById('shortcut-total-count');
  if (count) count.textContent = String(boundCount);
  if (totalLabel) totalLabel.textContent = `共 ${total} 个键位`;
  keyboard.innerHTML = SHORTCUT_KEY_ROWS.map((row, rowIndex) => {
    const keys = row.filter(key => shortcutKeyFilter === 'all' || (shortcutKeyFilter === 'bound') === Boolean(bindings[key]));
    if (!keys.length) return '';
    return `<div class="shortcut-key-row shortcut-key-row-${rowIndex + 1}">${keys.map(key => {
      const binding = bindings[key];
      const action = binding ? actionMap.get(binding.actionId) : null;
      return `<button type="button" class="shortcut-key ${binding ? 'bound' : 'unbound'} ${selectedShortcutKey === key ? 'selected' : ''}" onclick="openShortcutEditor('${key}')" aria-label="${shortcutKeyLabel(key)}，${binding ? `${formatShortcut(binding, key, true)}，${action?.label || ''}` : '未绑定'}">
        <span class="shortcut-key-letter">${escapeHtml(shortcutKeyLabel(key))}</span>
        <span class="shortcut-key-combo">${binding && key.startsWith('Arrow') ? '已绑定 · ' : ''}${escapeHtml(formatShortcut(binding, key))}</span>
        <strong>${action ? escapeHtml(action.label) : '点击设置'}</strong>
      </button>`;
    }).join('')}</div>`;
  }).join('') || '<div class="shortcut-filter-empty">没有符合条件的按键</div>';
}

function renderShortcutEditor() {
  const editor = document.getElementById('shortcut-editor');
  if (!editor) return;
  if (!selectedShortcutKey) { editor.hidden = true; editor.innerHTML = ''; return; }
  const binding = loadShortcutBindings()[selectedShortcutKey];
  const selectedModifiers = binding?.modifiers || ['alt'];
  const grouped = getShortcutActions().reduce((result, action) => {
    (result[action.category] ||= []).push(action);
    return result;
  }, {});
  const options = Object.entries(grouped).map(([category, actions]) => `<optgroup label="${escapeHtml(category)}">${actions.map(action => `<option value="${action.id}" ${binding?.actionId === action.id ? 'selected' : ''}>${escapeHtml(action.label)}</option>`).join('')}</optgroup>`).join('');
  editor.hidden = false;
  editor.innerHTML = `
    <div class="shortcut-editor-key" aria-hidden="true">${escapeHtml(shortcutKeyLabel(selectedShortcutKey))}</div>
    <div class="shortcut-editor-fields">
      <label><span>执行动作</span><select id="shortcut-action-select"><option value="">选择执行动作…</option>${options}</select></label>
      <fieldset><legend>组合键</legend>${(SHORTCUT_WINDOWS ? ['alt', 'ctrl', 'shift', ...(selectedModifiers.includes('meta') ? ['meta'] : [])] : ['meta', 'alt', 'ctrl', 'shift']).map(modifier => `<label class="shortcut-modifier"><input type="checkbox" value="${modifier}" ${selectedModifiers.includes(modifier) ? 'checked' : ''}><span>${shortcutModifierLabel(modifier)}</span><small>${SHORTCUT_WINDOWS ? shortcutModifierLabel(modifier) : ({ meta: 'Command', alt: 'Option', ctrl: 'Control', shift: 'Shift' })[modifier]}</small></label>`).join('')}</fieldset>
    </div>
    <div class="shortcut-editor-actions">
      <button type="button" class="shortcut-save-button" onclick="saveShortcutEditor()">保存</button>
      <button type="button" class="shortcut-unbind-button" onclick="unbindShortcutKey()" ${binding ? '' : 'disabled'}>取消绑定</button>
      <button type="button" class="shortcut-cancel-button" onclick="closeShortcutEditor()" aria-label="关闭编辑器"><i class="apex-close-icon" aria-hidden="true"></i></button>
    </div>`;
}

function openShortcutEditor(key) {
  selectedShortcutKey = SHORTCUT_KEY_ROWS.flat().includes(key) ? key : '';
  renderShortcutEditor();
  renderShortcutKeyboard();
  document.getElementById('shortcut-action-select')?.focus({ preventScroll: true });
}

function closeShortcutEditor() {
  selectedShortcutKey = '';
  renderShortcutEditor();
  renderShortcutKeyboard();
}

function isReservedShortcut(key, modifiers) {
  return (key === 'f' && modifiers.length === 1 && (modifiers[0] === 'meta' || modifiers[0] === 'ctrl'))
    || (key === 'r' && modifiers.includes('alt') && (modifiers.includes('meta') || modifiers.includes('ctrl')));
}

function selectBulkShortcutModifier(side, modifier) {
  if (!['meta', 'alt', 'ctrl', 'shift'].includes(modifier)) return;
  if (side === 'from') shortcutBulkFrom = modifier;
  else if (side === 'to') shortcutBulkTo = modifier;
  else return;
  document.querySelectorAll(`[data-bulk-${side}]`).forEach(button => button.setAttribute('aria-pressed', String(button.dataset[side === 'from' ? 'bulkFrom' : 'bulkTo'] === modifier)));
}

async function replaceShortcutModifiers() {
  const status = document.getElementById('shortcut-bulk-status');
  if (shortcutBulkFrom === shortcutBulkTo) { if (status) status.textContent = '请选择不同的功能键'; return; }
  const bindings = loadShortcutBindings();
  const skipped = [];
  let count = 0;
  for (const [key, binding] of Object.entries(bindings)) {
    if (!binding.modifiers.includes(shortcutBulkFrom)) continue;
    const modifiers = [...new Set(binding.modifiers.map(item => item === shortcutBulkFrom ? shortcutBulkTo : item))];
    if (isReservedShortcut(key, modifiers)) { skipped.push(shortcutKeyLabel(key)); continue; }
    bindings[key] = {...binding, modifiers}; count++;
  }
  if (count) {
    if (!await saveShortcutBindings(bindings)) {
      if (status) status.textContent = '快捷键未保存，原组合键保持不变';
      return;
    }
    renderShortcutKeyboard(); renderShortcutEditor();
  }
  if (status) status.textContent = count || skipped.length
    ? `已替换 ${count} 个快捷键${skipped.length ? `；${skipped.join('、')} 为系统保留组合，未更改` : ''}`
    : '没有使用所选原功能键的快捷键';
}

async function saveShortcutEditor() {
  const key = selectedShortcutKey;
  if (!key) return;
  const actionId = document.getElementById('shortcut-action-select')?.value || '';
  const modifiers = Array.from(document.querySelectorAll('#shortcut-editor .shortcut-modifier input:checked')).map(input => input.value);
  if (!actionId) return showToast('请先选择要执行的动作');
  if (!modifiers.length) return showToast('请至少选择一个组合键');
  const reserved = isReservedShortcut(key, modifiers);
  if (reserved) return showToast('该组合键由系统功能保留，请换一个组合');
  const bindings = loadShortcutBindings();
  bindings[key] = { actionId, modifiers };
  if (!await saveShortcutBindings(bindings)) return;
  const action = getShortcutActions().find(item => item.id === actionId);
  showToast(`${formatShortcut(bindings[key], key, true)} 已绑定“${action?.label || '动作'}”`);
  if (selectedShortcutKey === key) closeShortcutEditor();
  else renderShortcutKeyboard();
}

async function unbindShortcutKey() {
  const key = selectedShortcutKey;
  if (!key) return;
  const bindings = loadShortcutBindings();
  delete bindings[key];
  if (!await saveShortcutBindings(bindings)) return;
  showToast(`${shortcutKeyLabel(key)} 已取消绑定`);
  if (selectedShortcutKey === key) closeShortcutEditor();
  else renderShortcutKeyboard();
}

function setShortcutKeyFilter(filter) {
  shortcutKeyFilter = ['all', 'bound', 'unbound'].includes(filter) ? filter : 'all';
  renderShortcutKeyboard();
}

async function resetShortcutBindings() {
  // 保存空值标记，避免备用存储在下次启动时恢复旧绑定。
  if (!await saveShortcutBindings(null)) return;
  selectedShortcutKey = '';
  const filter = document.getElementById('shortcut-key-filter');
  if (filter) filter.value = 'all';
  shortcutKeyFilter = 'all';
  renderShortcutEditor();
  renderShortcutKeyboard();
  showToast('快捷键已恢复默认');
}

function initKeyboardShortcuts() {
  if (SHORTCUT_WINDOWS) {
    const windowsKeys = text => text.replace(/⌥/g, 'Alt + ').replace(/⇧/g, 'Shift + ')
      .replace(/⌘/g, 'Ctrl + ').replace(/⌃/g, 'Ctrl + ');
    document.querySelectorAll('#edit-body-modal [title], #body-editor-shortcuts kbd, .body-editor-save-shortcut, .editor-keyboard-glyph').forEach(element => {
      if (element.hasAttribute('title')) element.title = windowsKeys(element.title);
      else element.textContent = element.classList.contains('editor-keyboard-glyph') ? 'Ctrl' : windowsKeys(element.textContent);
    });
  }
  document.addEventListener('keydown', event => {
    if (window.ApexSearchShortcut?.handle(event, focusCurrentKnowledgeSearch)) cancelPendingOpenPagesCommand();
  }, true);
  document.addEventListener('apex:search-dismiss', event => {
    if (!event.target.matches('.detail-search-input')) return;
    const dropdown = event.target.closest('.detail-search-bar')?.parentElement
      ?.querySelector('.detail-search-dropdown');
    if (dropdown) dropdown.style.display = 'none';
  });
  document.addEventListener('keydown', handleKeydown);
  // 点击搜索框外部时关闭下拉列表
  document.addEventListener('click', (e) => {
    const dropdown = $('detail-search-dropdown');
    if (dropdown && dropdown.style.display !== 'none') {
      const searchBar = $('detail-search-bar');
      if (searchBar && !searchBar.contains(e.target) && !dropdown.contains(e.target)) {
        dropdown.style.display = 'none';
      }
    }
    // 标签页搜索下拉同理
    if (tabState && tabState.tabs) {
      for (const tab of tabState.tabs) {
        const tabDropdown = document.getElementById(`tab-detail-search-dropdown-${tab.id}`);
        if (tabDropdown && tabDropdown.style.display !== 'none') {
          const tabSearchBar = document.querySelector(`#${tab.id} .detail-search-bar`);
          if (tabSearchBar && !tabSearchBar.contains(e.target) && !tabDropdown.contains(e.target)) {
            tabDropdown.style.display = 'none';
          }
        }
      }
    }
  });
}

/* ─────────────────────────────────────────────
   全局键盘事件处理
───────────────────────────────────────────── */
function handleKeydown(e) {
  // 已自定义的 Command+R 优先执行绑定，未绑定时保留浏览器刷新。
  if (e.code === 'KeyR' && e.metaKey && !e.ctrlKey && !e.altKey && !e.shiftKey && handleCustomShortcutEvent(e)) return;

  // A forced reload refreshes the document, not the workspace.
  if (e.code === 'KeyR' && (e.metaKey || e.ctrlKey) && e.altKey) {
    e.preventDefault();
    e.stopPropagation();
    if (window.stellaPrepareEditorReload?.() === false) return;
    saveTabsState();
    flushAllArticleReadPositions();
    const url = new URL(location.href);
    url.searchParams.set('reload', String(Date.now()));
    location.replace(url.href);
    return;
  }

  if (handleCustomShortcutEvent(e)) return;

  // Esc 键处理 - 按优先级关闭最顶层的窗口
  // 先 preventDefault，防止浏览器原生"退出全屏"行为触发
  if (e.key === 'Escape') {
    if (e.defaultPrevented || e.target.closest('#apexDatePicker, .article-trash-confirm-overlay')) return;
    if (closeAskWorkspacePopupOnEscape()) { e.preventDefault(); return; }
    e.preventDefault();
    const bulkTagsModal = $('bulk-tags-modal');
    if (bulkTagsModal && bulkTagsModal.classList.contains('open')) {
      closeBulkTagsModal();
      return;
    }
    // 优先级1: 图片预览
    const previewModal = $('image-preview-modal');
    if (previewModal && previewModal.classList.contains('open')) {
      closeImagePreview();
      return;
    }

    // 优先级1.5: AI增强面板（浮于所有内容之上）
    const askPanel = $('ask-panel');
    if (askPanel && askPanel.classList.contains('open')) {
      closeAskPanel();
      return;
    }

    // 优先级2: 添加作者modal
    const editAuthorModal = $('edit-author-modal');
    if (editAuthorModal && editAuthorModal.classList.contains('open')) {
      closeEditAuthorModal();
      return;
    }

    // 优先级3: 编辑标题modal
    const editTitleModal = $('edit-title-modal');
    if (editTitleModal && editTitleModal.classList.contains('open')) {
      closeEditTitleModal();
      return;
    }

    // 优先级4: 编辑摘要modal
    const editSummaryModal = $('edit-summary-modal');
    if (editSummaryModal && editSummaryModal.classList.contains('open')) {
      // 检查是否有未保存的内容
      const summaryInput = $('edit-summary-input');
      if (summaryInput && summaryInput.value.trim() !== '') {
        if (!confirm('摘要内容尚未保存，确定要退出吗？')) {
          return;
        }
      }
      closeEditSummaryModal();
      return;
    }

    // 优先级5: 编辑标签modal
    const editTagsModal = $('edit-tags-modal');
    if (editTagsModal && editTagsModal.classList.contains('open')) {
      closeEditTagsModal();
      return;
    }

    // 优先级6: 笔记输入（在文章详情中）
    const noteInput = $('note-input');
    const detailModalOpen = $('detail-modal').classList.contains('open');
    if (detailModalOpen && noteInput && noteInput.value.trim() !== '' && document.activeElement === noteInput) {
      if (!confirm('笔记内容尚未保存，确定要退出吗？')) {
        return;
      }
      noteInput.value = '';
      return;
    }

    // 优先级7: 文章详情全屏
    const modalContent = $('detail-modal-content');
    if (modalContent && modalContent.classList.contains('fullscreen')) {
      modalContent.classList.remove('fullscreen');
      const summaryEl = $('detail-summary');
      if (summaryEl) summaryEl.style.display = 'flex';
      return;
    }

    // 优先级8: 文章详情modal
    if (detailModalOpen) {
      closeDetailModal();
      return;
    }

    // 优先级9: 提交modal
    if ($('submit-modal').classList.contains('open')) {
      closeSubmitModal();
      return;
    }
  }

  // / 聚焦当前页的搜索框。
  if (e.key === '/' && !e.defaultPrevented && !['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName)) {
    e.preventDefault();
    const notes = $(tabState.activeTabId)?.notesWorkspace;
    if (notes) notes.focusSearch();
    else $('search-input').focus();
  }
}
