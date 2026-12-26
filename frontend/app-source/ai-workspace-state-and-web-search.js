
/* ─────────────────────────────────────────────
   AI增强面板
───────────────────────────────────────────── */

// Request ownership lives with conversations; these legacy variables only describe the visible one.
const askConversationTasks = new Map();
const ASK_DRAFT_STORAGE_KEY = 'stella-ai-ask-draft-v1';
const ASK_DRAFT_MAX_AGE_MS = 30 * 24 * 60 * 60 * 1000;
let askDraftInitialized = false;
let askDraftStorageWarningShown = false;
let askIsLoading = false;
let askAbortController = null;
let askActiveRequestId = null;
let askActiveRequestContext = null;
let askActiveRequestHistoryKey = '';

/**
 * AI增强上下文（决定提问范围和历史记录分区）
 *
 * null                              → 全库模式（侧边栏直接打开）
 * { type:'article', id, title }    → 文章模式（针对某篇文章）
 * { type:'tag', tag }              → 标签模式（针对某个标签下全部知识）
 */
let askContext = null;
let askSourceMode = 'local_only';
let askSkillId = localStorage.getItem('ask-skill-id') || '';
let askSkillList = null;
let askSkillListLoaded = false;
const ASK_SKILL_EXCLUDED_IDS = new Set(['personal---book-law-firm-meeting-room']);
const ASK_SKILL_QUARK_DRIVE_ID = 'personal---quarkclouddrive';
let askYuandianBalanceLoadedAt = 0;
// Never let a remembered Skill enable private cloud access in a new chat.
if (askSkillId === ASK_SKILL_QUARK_DRIVE_ID) askSkillId = '';
let askResearchProgressTimer = null;
let askResearchProgressPollTimer = null;
let askPendingLocalFiles = [];

function askCaseReadMode(files) {
  if (files?.type !== 'case_files' || !Array.isArray(files.paths)) return '';
  const whole = files.paths.length === 1 && files.paths[0] === '__CASE_ROOT__';
  if (!whole && !files.paths.some(path => typeof path === 'string' && path.endsWith('/'))) return '';
  return files.caseReadMode === 'full' ? 'full' : 'smart';
}

function askCaseScopeLabel(files) {
  const mode = askCaseReadMode(files);
  if (!mode) return '';
  const folders = files.paths.filter(path => path.endsWith('/')).length;
  const singles = files.paths.length - folders;
  const scope = folders ? `${folders} 个文件夹${singles ? `、${singles} 个文件` : ''}` : '整个案件文件夹';
  return `${scope} · ${mode === 'full' ? '全卷审阅' : '智能检索'}`;
}

function cloneAskContext(context) {
  if (!context) return null;
  const copy = JSON.parse(JSON.stringify(context));
  const files = copy.type === 'combined' ? copy.files : copy;
  // Earlier conversations could carry an hour-long OCR permission for the entire folder.
  const mode = askCaseReadMode(files);
  if (mode) {
    const wholeCase = files.paths.length === 1 && files.paths[0] === '__CASE_ROOT__';
    // A directory is one dynamic scope, never a snapshot of its children.
    const entries = wholeCase ? [] : files.paths.map(path => ({
      path, name:path.replace(/\/$/, '').split('/').pop(), is_directory:path.endsWith('/'),
    }));
    Object.assign(files, {wholeCase, caseReadMode:mode, files:entries, allowCloudOcr:false, ocrConsentUntil:0});
  }
  return copy;
}

function saveAskDraft(input) {
  if (!input) return;
  askDraftInitialized = true;
  if (!input.value.trim() || (input.dataset.caseHubPreset === 'knowledge-pack' && !input.value.includes('导出为知识包'))) {
    delete input.dataset.caseHubPreset;
    delete input.dataset.caseHubCaseId;
  }
  if (askContext?.caseHub) updateCaseHubDraftControls();
  try {
    if (input.value) sessionStorage.setItem(ASK_DRAFT_STORAGE_KEY, JSON.stringify({
      text: input.value, updatedAt: Date.now(),
      caseHubPreset: input.dataset.caseHubPreset, caseHubCaseId: input.dataset.caseHubCaseId,
    }));
    else sessionStorage.removeItem(ASK_DRAFT_STORAGE_KEY);
  } catch (_) {
    if (!askDraftStorageWarningShown) {
      askDraftStorageWarningShown = true;
      showToast('当前窗口无法保存草稿，刷新前请先复制输入内容。', 'warning');
    }
  }
}

function restoreAskDraft() {
  if (askDraftInitialized) return;
  const input = document.getElementById('ask-input');
  if (!input) return;
  askDraftInitialized = true;
  if (input.value) { saveAskDraft(input); return; }
  try {
    const draft = JSON.parse(sessionStorage.getItem(ASK_DRAFT_STORAGE_KEY) || 'null');
    if (draft && typeof draft.text === 'string' && Number.isFinite(draft.updatedAt)
        && Date.now() - draft.updatedAt <= ASK_DRAFT_MAX_AGE_MS && draft.updatedAt <= Date.now()) {
      input.value = draft.text;
      if (typeof draft.caseHubPreset === 'string' && typeof draft.caseHubCaseId === 'string') {
        input.dataset.caseHubPreset = draft.caseHubPreset;
        input.dataset.caseHubCaseId = draft.caseHubCaseId;
      }
      autoResizeAskInput(input);
    } else if (draft) sessionStorage.removeItem(ASK_DRAFT_STORAGE_KEY);
  } catch (_) { /* Keep the editor usable if window storage is unavailable. */ }
}

function isAskWorkspaceTab(tab) {
  return [TAB_TYPES.AI_ASK, TAB_TYPES.CASE_AI].includes(tab?.type);
}
function currentAskWorkspaceTab() {
  return tabState.tabs.find(tab => tab.id === tabState.activeTabId && isAskWorkspaceTab(tab));
}
function normaliseFadaAskContext(raw) {
  if (!raw || raw.type !== 'fada') return null;
  if (raw.ids !== null && !Array.isArray(raw.ids)) return null;
  const ids = raw.ids === null ? null : [...new Set(raw.ids.map(String))].sort();
  if (ids && (ids.length > 1000 || ids.some(id => !/^fada-[a-f0-9]{8}$/.test(id)))) return null;
  return {type: 'fada', ids, title: String(raw.title || '全部答问').slice(0, 300)};
}

function openFadaAiWorkspace(raw, question = '') {
  const context = normaliseFadaAskContext(raw);
  if (!context) return;
  const returnTabId = tabState.activeTabId;
  askContext = context;
  openAskPanel({noFresh: true});
  const tab = currentAskWorkspaceTab();
  if (tab && tab.id !== returnTabId) tab.data = {...tab.data, returnTabId};
  if (typeof question === 'string' && question.trim()) {
    const input = document.getElementById('ask-input');
    if (input) {
      const suggestion = question.trim().slice(0, 6000);
      input.value = input.value ? `${input.value}\n\n${suggestion}` : suggestion;
      input.dispatchEvent(new Event('input', {bubbles: true}));
      input.focus();
    }
  }
  saveTabsState();
}

function handleFadaAiMessage(event) {
  if (event.origin !== location.origin || event.data?.type !== 'apex:open-fada-ai' || event.data.version !== 1) return;
  const source = tabState.tabs.find(tab => tab.type === TAB_TYPES.FADA_WANG
    && document.getElementById(tab.id)?.querySelector('iframe')?.contentWindow === event.source);
  if (source) openFadaAiWorkspace(event.data.context, event.data.question);
}
window.addEventListener('message', handleFadaAiMessage);

function sourceModeForAskContext(context) {
  if (context?.type === 'public_web_cases') return 'public_web_cases';
  if (context?.type === 'fada') return 'fada';
  if (context?.type === 'case_database') return 'case_database';
  if (context?.type === 'combined') return (context.kinds || []).includes('publicweb') ? 'public_web_cases' : 'local_only';
  // 未勾选任何 MCP 时只看本地知识库，不再默认补检 MCP。
  return context?.type === 'direct_ai' ? (context.webSearch ? 'direct_ai_web' : 'direct_ai') : 'local_only';
}

/* ── 数据源：知识库 / 法答网 / 公开案例 / 联网搜索 / 文件，可自由组合 ─────────
   单一本地来源仍走原有接口；公开案例和联网搜索可单独或组合使用 /api/ask-combined。
   勾选任何 MCP 时按 MCP 数据隔离承诺独占，本地来源临时收起。 */

const ASK_COMBINED_LABELS = {knowledge: '知识库', fada: '法答网', publicweb: '公开案例', web: '联网搜索', files: '文件'};
let askSearchProviderState = null;
let askSearchProviderLoad = null;
let askSearchSelectionPending = false;
let askSearchSelectionRevision = 0;
const askSearchUsage = new Map();
const askSearchUsageLoads = new Map();

function askWebEnabled() {
  return askContext?.type === 'combined' && (askContext.kinds || []).includes('web');
}

function askSearchUsageText(providerId) {
  if (providerId === 'builtin') return '无需配置 API';
  const usage = askSearchUsage.get(providerId);
  if (!usage) return '正在读取额度…';
  if (usage.status === 'console') return '额度请到控制台查看';
  if (usage.status !== 'ok') return '额度暂不可用，到控制台查看';
  if (usage.kind === 'balance_cny') return `余额 ¥${Number(usage.remaining).toFixed(2)}`;
  if (usage.kind === 'credits') {
    const plan = Number(usage.remaining), key = usage.key_remaining;
    return key != null && Number(key) < plan
      ? `密钥约余 ${Number(key).toLocaleString('zh-CN')} 次`
      : `套餐约余 ${plan.toLocaleString('zh-CN')} 次`;
  }
  return '额度请到控制台查看';
}

function updateAskSearchButton() {
  const button = document.getElementById('ask-web-search-btn');
  const label = document.getElementById('ask-web-search-label');
  const quota = document.getElementById('ask-web-search-quota');
  if (!button || !label || !quota) return;
  const enabled = askWebEnabled();
  const selected = askSearchProviderState?.selected || 'builtin';
  const provider = askSearchProviderState?.providers?.find(item => item.id === selected);
  const shortName = {yuanbao:'元宝', bocha:'博查', tavily:'Tavily'}[selected] || provider?.name || '原有';
  label.textContent = enabled && askSearchProviderState ? `联网搜索 · ${shortName}` : '联网搜索';
  const usage = askSearchUsage.get(selected);
  const canShow = enabled && usage && usage.status !== 'not_configured';
  quota.hidden = !canShow;
  const credits = usage?.kind === 'credits' ? Math.min(Number(usage.remaining), usage.key_remaining == null ? Infinity : Number(usage.key_remaining)) : null;
  quota.textContent = !canShow ? '' : usage.status !== 'ok' ? '额度待查' : credits != null
    ? `约 ${credits.toLocaleString('zh-CN')} 次` : `¥${Number(usage.remaining).toFixed(2)}`;
  if (!button.disabled) button.title = enabled ? '选择搜索引擎或关闭联网搜索；搜索词会发送给所选服务商' : '选择搜索引擎并开启联网搜索';
  if (usage?.status === 'ok' && enabled) button.title += `；${askSearchUsageText(selected)}，最近查询于 ${new Date(usage.checked_at).toLocaleString('zh-CN')}，可能因其他调用变化`;
}

async function loadAskSearchUsage(providerId) {
  if (!providerId || providerId === 'builtin') return;
  if (askSearchUsageLoads.has(providerId)) return askSearchUsageLoads.get(providerId);
  const request = (async () => {
    try {
      const response = await fetch(`/api/search-providers/${encodeURIComponent(providerId)}/usage`, {cache:'no-store'});
      const data = await response.json();
      if (!response.ok) throw new Error('usage unavailable');
      askSearchUsage.set(providerId, data);
    } catch (_) {
      askSearchUsage.set(providerId, {status:'unavailable'});
    }
    updateAskSearchButton();
    if (!document.getElementById('ask-search-menu')?.hidden) renderAskSearchMenu();
  })();
  askSearchUsageLoads.set(providerId, request);
  try { await request; } finally { askSearchUsageLoads.delete(providerId); }
}

async function loadAskSearchProviders() {
  if (askSearchSelectionPending && askSearchProviderState) return askSearchProviderState;
  if (askSearchProviderLoad) return askSearchProviderLoad;
  const revision = askSearchSelectionRevision;
  askSearchProviderLoad = (async () => {
    const response = await fetch('/api/search-providers', {cache:'no-store'});
    const data = await response.json();
    if (!response.ok || !Array.isArray(data.providers)) throw new Error('无法读取搜索引擎配置');
    if (revision !== askSearchSelectionRevision && askSearchProviderState) return askSearchProviderState;
    for (const item of data.providers) {
      const previous = askSearchProviderState?.providers?.find(provider => provider.id === item.id);
      if (previous && (previous.configured !== item.configured || previous.key_masked !== item.key_masked)) askSearchUsage.delete(item.id);
    }
    askSearchProviderState = data;
    updateAskSearchButton();
    if (askWebEnabled()) void loadAskSearchUsage(data.selected);
    return data;
  })();
  try { return await askSearchProviderLoad; }
  finally { askSearchProviderLoad = null; }
}

function renderAskSearchMenu() {
  const list = document.getElementById('ask-search-menu-list');
  if (!list) return;
  const focused = list.contains(document.activeElement) ? document.activeElement.dataset.searchProvider : null;
  if (!askSearchProviderState) { list.innerHTML = '<div class="ask-search-empty">正在读取搜索引擎…</div>'; return; }
  const enabled = askWebEnabled(), selected = askSearchProviderState.selected;
  const providers = [{id:'builtin',name:'原有搜索',configured:true}, ...askSearchProviderState.providers.filter(provider => provider.configured && provider.show_in_ai !== false)];
  const yuanbaoConsole = document.querySelector('#ask-search-menu .ask-search-console');
  if (yuanbaoConsole) yuanbaoConsole.hidden = !providers.some(provider => provider.id === 'yuanbao');
  list.innerHTML = providers.map(provider => {
    const active = enabled && selected === provider.id;
    const description = askSearchUsageText(provider.id) + (askSearchUsage.get(provider.id)?.kind === 'credits' ? '（基础搜索 1 次／积分）' : '');
    return `<button type="button" class="ask-skill-menu-item${active ? ' selected' : ''}" role="menuitemradio" aria-checked="${active}" data-search-provider="${escapeHtml(provider.id)}" onclick="selectAskSearchProvider(this.dataset.searchProvider)"><span class="ask-skill-menu-check" aria-hidden="true">✓</span><span><strong>${escapeHtml(provider.name)}</strong><small>${escapeHtml(description)}</small></span></button>`;
  }).join('') + (enabled ? '<button type="button" class="ask-skill-menu-item ask-skill-menu-reset" role="menuitem" onclick="disableAskWebSearch()"><span class="ask-skill-menu-check" aria-hidden="true"><i class="apex-close-icon-sm" aria-hidden="true"></i></span><span><strong>关闭联网搜索</strong><small>本次回答不检索互联网网页</small></span></button>' : '');
  if (focused) list.querySelector(`[data-search-provider="${CSS.escape(focused)}"]`)?.focus({preventScroll:true});
}

function closeAskSearchMenu() {
  const menu = document.getElementById('ask-search-menu');
  if (menu) menu.hidden = true;
  document.getElementById('ask-web-search-btn')?.setAttribute('aria-expanded', 'false');
}

async function toggleAskSearchMenu(event) {
  event?.stopPropagation();
  const menu = document.getElementById('ask-search-menu'), button = document.getElementById('ask-web-search-btn');
  if (!menu || !button) return;
  if (!menu.hidden) return closeAskSearchMenu();
  closeAskMcpMenu(); closeAskModelMenu(); closeAskSkillMenu(); closeAskPresetMenu(); closeAskReasoningMenu();
  menu.hidden = false; button.setAttribute('aria-expanded', 'true');
  renderAskSearchMenu(); positionAskPopupMenu(button, menu, {above:true, align:'left'});
  try {
    const state = await loadAskSearchProviders();
    if (menu.hidden) return;
    renderAskSearchMenu(); positionAskPopupMenu(button, menu, {above:true, align:'left'});
    const focused = menu.querySelector('[aria-checked="true"]') || menu.querySelector('button');
    setTimeout(() => { if (!menu.hidden) focused?.focus({preventScroll:true}); }, 0);
    for (const provider of state.providers) if (provider.configured && provider.show_in_ai !== false) void loadAskSearchUsage(provider.id);
  } catch (_) {
    const list = document.getElementById('ask-search-menu-list');
    if (list) list.innerHTML = '<div class="ask-search-empty">无法读取配置，请到搜索引擎 API 管理中检查。</div>';
  }
}

async function selectAskSearchProvider(providerId) {
  if (askIsLoading) return showToast('当前回答仍在生成，请完成后再切换搜索引擎', 'warning');
  if (askSearchSelectionPending) return;
  const item = askSearchProviderState?.providers?.find(provider => provider.id === providerId);
  if (providerId !== 'builtin' && (!item?.configured || item.show_in_ai === false)) return openAskSearchSettings();
  const historyKey = getAskHistoryKey(askContext);
  askSearchSelectionPending = true;
  askSearchSelectionRevision++;
  try {
    const response = await fetch('/api/search-providers/selection', {method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({provider:providerId})});
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || '切换失败');
    askSearchProviderState = data;
    if (getAskHistoryKey(askContext) === historyKey && !askWebEnabled()) toggleAskCombinedSource('web');
    updateAskSearchButton(); closeAskSearchMenu();
    void loadAskSearchUsage(providerId);
  } catch (error) { showToast(error.message || '切换搜索引擎失败', 'warning'); }
  finally { askSearchSelectionPending = false; }
}

function disableAskWebSearch() {
  if (askIsLoading) return showToast('当前回答仍在生成，请完成后再关闭联网搜索', 'warning');
  if (askSearchSelectionPending) return;
  if (askWebEnabled()) toggleAskCombinedSource('web');
  closeAskSearchMenu();
}

function openAskSearchSettings() {
  closeAskSearchMenu();
  openTab(TAB_TYPES.SEARCH_API_MANAGER, '搜索引擎 API');
}
const ASK_KB_SCOPE_TYPES = new Set(['article', 'tag', 'category', 'domain', 'author', 'section', 'results']);
const ASK_KB_SCOPE_LABELS = {
  article: '指定文章', tag: '指定标签', category: '指定目录', domain: '指定领域',
  author: '指定作者', results: '检索结果', section: '全库', case_articles: '本案已绑定文章',
};

/** 把当前范围读成「哪些来源在用」的统一视图。 */
function askEffectiveSources() {
  if (askContext?.type === 'combined') {
    const kinds = new Set((askContext.kinds || []).filter(kind => ASK_COMBINED_LABELS[kind]));
    return {kinds, kb: askContext.kb || null, fada: askContext.fada || null, files: askContext.files || null};
  }
  const state = {kinds: new Set(), kb: null, fada: null, files: null};
  const type = askContext?.type;
  if (type === 'public_web_cases' || (!type && askSourceMode === 'public_web_cases')) {
    state.kinds.add('publicweb');
  } else if (!type || ASK_KB_SCOPE_TYPES.has(type)) {
    state.kinds.add('knowledge');
    state.kb = askContext || null;
  } else if (type === 'fada') {
    state.kinds.add('fada');
    state.fada = {ids: askContext.ids ?? null, title: askContext.title || '全部答问'};
  } else if (type === 'case_files' || type === 'local_attachments') {
    state.kinds.add('files');
    state.files = askContext;
  }
  return state;
}

/** 底部数据源按钮的真实状态：知识库/法答网/文件来自范围，公开案例由模式承载。 */
function askChipSources() {
  const chips = new Set();
  if (getSelectedAskMcpSources().length && askContext?.type !== 'combined') return chips;   // 手动勾选 MCP 时不显示本地来源
  askEffectiveSources().kinds.forEach(kind => chips.add(kind));
  if (askSourceMode === 'hybrid') chips.add('automcp');
  return chips;
}

/** 没有勾选 MCP 时模式一律回到「仅本地」，不再自动补检 MCP。 */
function askSourceModeFromSources() {
  if (askContext?.type === 'combined') return sourceModeForAskContext(askContext);
  if (getSelectedAskMcpSources().length) return askSourceMode;
  if (askSourceMode === 'public_web_cases' || askSourceMode === 'hybrid') return askSourceMode;
  return sourceModeForAskContext(askContext);
}

function syncAskSourceModeFromSources() {
  askSourceMode = askSourceModeFromSources();
}

/** 只剩一个来源时退回原来的单源范围，保持旧行为不变。 */
function askSourcesToContext(state) {
  const kinds = ['knowledge', 'fada', 'files', 'publicweb', 'web'].filter(kind => state.kinds.has(kind));
  if (!kinds.length) return null;
  if (kinds.length === 1 && !['publicweb', 'web'].includes(kinds[0]) && !askContext?.caseHub && state.kb?.type !== 'case_articles') {
    if (kinds[0] === 'knowledge') return state.kb || null;
    if (kinds[0] === 'fada') return {type: 'fada', ids: state.fada?.ids ?? null, title: state.fada?.title || '全部答问'};
    return state.files || null;
  }
  return {
    type: 'combined', kinds,
    caseHub: !!askContext?.caseHub,
    mcpSources: askContext?.caseHub ? (askContext.mcpSources || []) : [],
    kb: state.kb || null,
    fada: state.fada || {ids: null, title: '全部答问'},
    files: state.files || null,
  };
}

function setAskCombinedSources(state) {
  askContext = askSourcesToContext(state);
  askSourceMode = sourceModeForAskContext(askContext);
  syncAskContextToActiveTab();
  _updateAskContextBar();
  updateAskSourceModeUI();
  renderAskSelectedFiles();
  renderAskHistory();
}

function toggleAskCombinedSource(kind) {
  if (askIsLoading) { showToast('当前回答仍在生成，请完成后再调整数据源', 'warning'); return; }
  if (askContext?.type === 'case_database') { showToast('案件 AI 管理不支持组合来源', 'warning'); return; }
  if (askSourceMode.startsWith('direct_ai')) return;
  const currentChips = askChipSources();
  const selecting = !currentChips.has(kind);
  if (!selecting && [...currentChips].filter(source => source !== 'automcp').length === 1) {
    showToast('至少要保留一个数据源', 'warning');
    return;
  }
  if (getSelectedAskMcpSources().length && !askContext?.caseHub) {
    // 用户改选本地来源等于放弃 MCP 独占，直接退出并还原之前的本地范围。
    setSelectedAskMcpSources([]);
    showToast('已取消 MCP 来源，本次按所选数据源回答', 'info');
  }
  if (leaveAskAutoMcp()) showToast('已退出自动选择 MCP，本次按所选数据源回答', 'info');
  const state = askEffectiveSources();
  if (!selecting) {
    state.kinds.delete(kind);
    if (kind === 'fada') state.fada = null;
    if (kind === 'files') state.files = null;
  } else {
    if (kind === 'files' && !state.files) {
      showToast('请先用“本地文件”或“案件文件”选择要参与回答的文件', 'warning');
      return;
    }
    state.kinds.add(kind);
    if (kind === 'fada' && !state.fada) state.fada = {ids: null, title: '全部答问'};
  }
  setAskCombinedSources(state);
}

/** 公开案例与其他来源共用同一份选中状态。 */
function toggleAskPublicWebSource() {
  toggleAskCombinedSource('publicweb');
}

/** 知识库范围转成后端可理解的描述；空表示全库。 */
function askCombinedKbScope(context) {
  const ctx = context || {};
  if (ctx.type === 'article') return {type: 'article', id: Number(ctx.id || 0)};
  if (ctx.type === 'tag') return {type: 'tag', tag: String(ctx.tag || '')};
  if (ctx.type === 'category') return {type: 'category', catId: Number(ctx.catId || 0)};
  if (ctx.type === 'domain') return {type: 'domain', domain: String(ctx.domain || '')};
  if (ctx.type === 'author') return {type: 'author', author: String(ctx.author || '')};
  if (ctx.type === 'results') return {type: 'results', ids: (ctx.ids || []).map(Number).filter(Boolean)};
  if (ctx.type === 'case_articles') return {type: 'case_articles', caseId: Number(ctx.caseId || 0)};
  return {type: 'section'};
}

function askCombinedSummary(context) {
  const kinds = context?.kinds || [];
  const parts = [];
  if (kinds.includes('knowledge')) {
    const scope = context.kb?.type === 'results' ? `检索结果 · ${context.kb.ids?.length || 0} 篇`
      : ASK_KB_SCOPE_LABELS[context.kb?.type] || '全库';
    parts.push(`知识库（${scope}）`);
  }
  if (kinds.includes('fada')) {
    const ids = context.fada?.ids;
    parts.push(Array.isArray(ids) ? `法答网（所选 ${ids.length} 条）` : '法答网（全部答问）');
  }
  if (kinds.includes('publicweb')) parts.push('互联网公开案例');
  if (kinds.includes('web')) parts.push('联网搜索');
  if (kinds.includes('files')) {
    const files = context.files || {};
    const count = Number(files.files?.length || files.paths?.length || 0);
    parts.push(askCaseScopeLabel(files) || `${files.type === 'local_attachments' ? '本地文件' : '案件文件'}（${count} 个）`);
  }
  return parts.join(' + ') || '未选择来源';
}

/** 当前生效的文件范围，供文件选择入口与文件条展示共用。 */
function askCurrentFilesContext() {
  if (askContext?.type === 'combined') return askContext.files || null;
  return ['case_files', 'local_attachments'].includes(askContext?.type) ? askContext : null;
}

/** 选择文件属于明确的本地资料意图：先退出 MCP（手动或自动），再叠加文件。 */
function releaseAskMcpSourcesForLocalUse() {
  if (askContext?.caseHub) return false;
  if (getSelectedAskMcpSources().length) {
    restoreAskLocalScope();
    showToast('已取消 MCP 来源，本次改为使用本地知识库与文件', 'info');
    return true;
  }
  if (leaveAskAutoMcp()) {
    showToast('已退出自动选择 MCP，本次改为使用本地知识库与文件', 'info');
    return true;
  }
  return false;
}

/** 选择文件后：已有明确范围时叠加为组合，全库状态仍按原来的替换行为。 */
function applyAskFilesContext(filesContext) {
  releaseAskMcpSourcesForLocalUse();
  askLocalSourceMemory = null;
  if (askContext?.type === 'combined') {
    if (filesContext.type === 'case_files' && askContext.kb?.type === 'case_articles' &&
        Number(askContext.kb.caseId) !== Number(filesContext.caseId)) {
      throw new Error('当前知识库已限定其他案件的文章，请先退出原范围');
    }
    askContext = {...askContext, files: filesContext, kinds: [...new Set([...(askContext.kinds || []), 'files'])]};
    if (askSourceMode === 'hybrid') askSourceMode = 'local_only';
    return true;
  }
  if (askContext?.type === 'case_database') return false;
  // 没有范围时默认就是「全库知识库」，叠加文件后仍是组合，不能把知识库丢掉。
  const state = askEffectiveSources();
  state.kinds.add('files');
  state.files = filesContext;
  askContext = askSourcesToContext(state);
  if (askSourceMode === 'hybrid') askSourceMode = 'local_only';
  return true;
}
function openCaseAiPanel() {
  const existing = tabState.tabs.find(tab => tab.type === TAB_TYPES.CASE_AI);
  askContext = cloneAskContext(existing?.data?.context) || {type: 'case_database'};
  openAskPanel();
}
function syncAskContextToActiveTab() {
  const tab = currentAskWorkspaceTab();
  if (!tab) return;
  const historyKey = getAskHistoryKey(askContext);
  tab.data = {
    ...(tab.data || {}),
    context: cloneAskContext(askContext),
    sourceMode: askSourceMode,
    autoMcp: askSourceMode === 'hybrid',
    historyKey,
    historyBaseKey: getAskBaseHistoryKey(askContext),
    historySection: askHistorySelections[getAskHistoryWorkspace()],
    emptyCreatedAt: askEmptyConversationCreatedAt.get(historyKey) || 0,
    quarkScope: askEmptyConversationCreatedAt.has(historyKey) ? askQuarkChats.get(historyKey) : undefined,
  };
  saveTabsState();
}
