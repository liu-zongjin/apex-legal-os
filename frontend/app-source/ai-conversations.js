
// ── 持久化：统一数据库会话标识 ──────────
let askActiveHistoryKey = '';
let askActiveHistoryBaseKey = '';

/**
 * 为可能很长的本地文件路径集合生成稳定、固定长度的会话标识。
 * 使用两组独立的 32 位散列，避免把用户的完整本地路径写进 history_key。
 */
function getStableAskHistoryHash(value) {
  const text = String(value || '');
  let first = 0x811c9dc5;
  let second = 0x9e3779b9;
  for (let index = 0; index < text.length; index += 1) {
    const code = text.charCodeAt(index);
    first = Math.imul(first ^ code, 0x01000193);
    second = Math.imul(second ^ code, 0x85ebca6b);
  }
  return `${(first >>> 0).toString(36)}${(second >>> 0).toString(36)}`;
}

function getAskBaseHistoryKey(ctx) {
  if (!ctx) return 'ask_history_global';
  if (ctx.type === 'public_web_cases') return 'ask_history_public_web_cases';
  // Keep existing file and root history keys. New directory scopes are order-independent.
  const directoryKey = files => files.type === 'case_files' && files.paths?.some(path => String(path).endsWith('/'))
    ? JSON.stringify([files.caseReadMode === 'full' ? 'full' : 'smart', [...new Set(files.paths)].sort()]) : '';
  if (ctx.type === 'combined') {
    const kinds = [...new Set(ctx.kinds || [])].sort();
    const parts = [kinds.join('+')];
    if (kinds.includes('knowledge')) parts.push(JSON.stringify(askCombinedKbScope(ctx.kb)));
    if (kinds.includes('fada')) parts.push(JSON.stringify(ctx.fada?.ids ?? null));
    if (kinds.includes('files')) {
      const files = ctx.files || {};
      parts.push(String(files.type || ''), String(files.caseId || ''), String(files.sessionId || ''),
        getStableAskHistoryHash(directoryKey(files) || JSON.stringify(files.paths || files.files || [])));
    }
    return `ask_history_combined_${getStableAskHistoryHash(parts.join('|'))}`;
  }
  if (ctx.type === 'fada') return `ask_history_fada_${ctx.ids === null ? 'all' : getStableAskHistoryHash(JSON.stringify([...new Set(ctx.ids || [])].sort()))}`;
  if (ctx.type === 'case_database' && Number(ctx.caseId) > 0) return `ask_history_case_database_case_${Number(ctx.caseId)}`;
  if (ctx.type === 'case_database') return 'ask_history_case_database';
  if (ctx.type === 'direct_ai') return 'ask_history_direct_ai';
  if (ctx.type === 'article') return `ask_history_article_${ctx.id}`;
  if (ctx.type === 'tag') return `ask_history_tag_${encodeURIComponent(ctx.tag)}`;
  if (ctx.type === 'category') return `ask_history_category_${ctx.catId}`;
  if (ctx.type === 'domain') return `ask_history_domain_${encodeURIComponent(ctx.domain)}`;
  if (ctx.type === 'author') return `ask_history_author_${encodeURIComponent(ctx.author)}`;
  if (ctx.type === 'section') return `ask_history_section_${ctx.section}`;
  if (ctx.type === 'results') return `ask_history_results_${(ctx.ids || []).map(Number).filter(Boolean).join('_')}`;
  if (ctx.type === 'case_files') {
    const paths = [...new Set((ctx.paths || []).map(value => String(value)))].sort((left, right) => left.localeCompare(right, 'zh-CN'));
    return `ask_history_case_files_${Number(ctx.caseId || 0)}_${getStableAskHistoryHash(directoryKey(ctx) || paths.join('\n'))}`;
  }
  if (ctx.type === 'local_attachments') return `ask_history_local_files_${ctx.sessionId || getStableAskHistoryHash(JSON.stringify(ctx.files || []))}`;
  return 'ask_history_global';
}

function getAskHistoryKey(ctx) {
  const baseKey = getAskBaseHistoryKey(ctx);
  return askActiveHistoryKey && askActiveHistoryBaseKey === baseKey
    ? askActiveHistoryKey
    : baseKey;
}

function activateAskHistoryKey(key, ctx) {
  if (askActiveHistoryKey !== key) askCaseChoice = null;
  askActiveHistoryKey = key || '';
  askActiveHistoryBaseKey = getAskBaseHistoryKey(ctx);
}

const askHistoryCache = new Map();
const askHistoryFiledCases = new Map();
const askHistoryVersions = new Map();
const askEmptyConversationCreatedAt = new Map();
let askHistoryLoadPromise = null;
const askHistorySaveQueues = new Map();
let askHistorySaveWarningAt = 0;
const ASK_PENDING_TASK_KEY = 'legal_kb_ai_ask_pending_task';
const ASK_FOLLOW_UP_CONTEXT_MAX_MESSAGES = 8;
const ASK_FOLLOW_UP_CONTEXT_MAX_CHARS = 12000;

/**
 * 将当前会话最近的问答一并交给后端，用于识别“什么时候改名”“它的股东”等续问。
 * 历史仍只存于本机；这里不传文件内容、推理过程或无关元数据。
 */
function buildAskFollowUpContext(historyKey, currentQuestionId) {
  const records = askHistoryCache.get(historyKey) || [];
  const selected = records
    .filter(item => item && item.id !== currentQuestionId && ['user', 'ai'].includes(item.role) && String(item.content || '').trim())
    .slice(-ASK_FOLLOW_UP_CONTEXT_MAX_MESSAGES)
    .map(item => ({
      role: item.role,
      content: String(item.content || '').trim().slice(0, 4000),
    }));
  let remaining = ASK_FOLLOW_UP_CONTEXT_MAX_CHARS;
  return selected.map(item => {
    const content = item.content.slice(0, Math.max(0, remaining));
    remaining -= content.length;
    return {...item, content};
  }).filter(item => item.content);
}

function loadPendingAskTasks() {
  try {
    const raw = JSON.parse(localStorage.getItem(ASK_PENDING_TASK_KEY) || 'null');
    return (Array.isArray(raw) ? raw : raw ? [raw] : []).filter(t => t?.requestId && t.historyKey).slice(-8);
  } catch (_) { return []; }
}
function savePendingAskTask(task) {
  const pending = loadPendingAskTasks().filter(t => t.requestId !== task.requestId);
  try { localStorage.setItem(ASK_PENDING_TASK_KEY,JSON.stringify([...pending,task].slice(-8))); } catch (_) {}
}
function clearPendingAskTask(requestId) {
  const pending = requestId ? loadPendingAskTasks().filter(t => t.requestId !== requestId) : [];
  try { pending.length ? localStorage.setItem(ASK_PENDING_TASK_KEY,JSON.stringify(pending)) : localStorage.removeItem(ASK_PENDING_TASK_KEY); } catch (_) {}
}
function loadPendingAskTask() { return loadPendingAskTasks()[0] || null; }

function syncAskConversationView(showLoading = true) {
  const key = getAskHistoryKey(askContext);
  restoreAskDraft();
  const task = askConversationTasks.get(key);
  askIsLoading = !!task;
  askActiveRequestId = task?.requestId || null;
  askActiveRequestContext = task?.context || null;
  askActiveRequestHistoryKey = task ? key : '';
  askAbortController = task?.controller || null;
  if (task && document.getElementById('ask-case-hub-library')) closeCaseHubPresetPicker();
  if (askContext?.caseHub) updateCaseHubDraftControls();
  const send = document.getElementById('ask-send-btn');
  if (send) send.disabled = !!task;
  if (document.getElementById('ask-task-cost')) {
    const latest = task ? null : askHistoryCache.get(key)?.at(-1);
    renderAskTaskCost(task ? task.taskCost : latest?.taskCost, !!task, task?.requestId || latest?.requestId || latest?.id);
  }
  removeAskLoading();
  if (showLoading && task) {
    showAskLoading(task.loadingExtra || '（正在后台生成，可自由切换对话）');
    renderAskProgressEvents(task.events || []);
  }
}
function finishAskConversationTask(task) {
  if (askConversationTasks.get(task.historyKey) !== task) return;
  clearTimeout(task.pollTimer);
  askConversationTasks.delete(task.historyKey);
  clearPendingAskTask(task.requestId);
  if (getAskHistoryKey(askContext) === task.historyKey) syncAskConversationView();
  renderAskHistoryIndex(document.getElementById('ask-history-search-input')?.value || '');
}

async function ensureAskHistoryLoaded() {
  if (askHistoryLoadPromise) return askHistoryLoadPromise;
  askHistoryLoadPromise = (async () => {
    const data = await apiFetch('/api/ai-ask/history');
    askHistoryCache.clear();
    askHistoryFiledCases.clear();
    (data.conversations || []).forEach(item => {
      restoreAskQuarkScope(item.history_key, item.context?.quarkScope);
      askHistoryCache.set(item.history_key, Array.isArray(item.records) ? item.records : []);
      askHistoryVersions.set(item.history_key, Number(item.version || 0));
      if (item.filed_case?.caseId) askHistoryFiledCases.set(item.history_key, item.filed_case);
    });

    const fadaLegacy = localStorage.getItem('fada_ai_ask_history');
    if (fadaLegacy) {
      try {
        const raw = JSON.parse(fadaLegacy);
        if (!Array.isArray(raw)) throw new Error('法答网历史格式无效');
        const key = 'ask_history_fada_legacy';
        if (!askHistoryCache.has(key) && raw.length) {
          const context = {type: 'fada', ids: null, title: '旧版对话'};
          const records = raw.map((item, index) => ({...item,
            id: `fada_legacy_${String(item.id || index)}`, askContext: context,
            citedSources: (item.citedSources || []).map(source => ({...source, source_type: 'fada'}))}));
          const saved = await apiFetch('/api/ai-ask/history/save', {method: 'POST',
            headers: {'Content-Type': 'application/json'}, body: JSON.stringify({history_key: key, context, records})});
          askHistoryCache.set(key, records);
          askHistoryVersions.set(key, Number(saved.version || 0));
        }
        localStorage.removeItem('fada_ai_ask_history');
      } catch (error) { console.warn('法答网旧历史迁移失败，保留原记录供下次重试', error); }
    }

    // 仅用于旧版本升级：成功写入统一数据库后立即清除浏览器旧缓存。
    const legacyKeys = [];
    for (let i = 0; i < localStorage.length; i += 1) {
      const key = localStorage.key(i);
      if (key?.startsWith('ask_history_')) legacyKeys.push(key);
    }
    for (const key of legacyKeys) {
      try {
        const records = JSON.parse(localStorage.getItem(key) || '[]');
        if (!askHistoryCache.has(key) && Array.isArray(records) && records.length) {
          const context = records.find(item => item.askContext)?.askContext || null;
          const saved = await apiFetch('/api/ai-ask/history/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ history_key: key, context, records }),
          });
          askHistoryCache.set(key, records);
          askHistoryVersions.set(key,Number(saved.version || 0));
        }
        localStorage.removeItem(key);
      } catch (error) {
        console.warn('旧版 AI增强历史迁移失败，将在下次打开时重试', error);
      }
    }
  })().catch(error => {
    askHistoryLoadPromise = null;
    throw error;
  });
  return askHistoryLoadPromise;
}

function getAskContextCaseLink(context) {
  const scope = context?.type === 'combined' && (context.kinds || []).includes('files')
    ? context.files : context;
  if (!['case_files', 'case_database'].includes(scope?.type) || !(Number(scope.caseId) > 0)) return null;
  return { caseId: Number(scope.caseId), caseTitle: scope.caseTitle || '当前案件' };
}

function getAskHistoryIndexes(filterText = '') {
  const result = [];
  const filter = String(filterText || '').trim().toLowerCase();
  const currentKey = getAskHistoryKey(askContext);
  for (const [key, records] of askHistoryCache.entries()) {
    try {
      if (temporaryTaskAnswers.has(records)) continue;
      const isCurrentEmpty = key === currentKey && Array.isArray(records) && !records.length;
      if (!Array.isArray(records) || (!records.length && !isCurrentEmpty)) continue;
      const firstQuestion = records.find(item => item.role === 'user')?.content || (isCurrentEmpty ? '新建对话' : '未命名问答');
      const context = records.find(item => item.askContext)?.askContext || (isCurrentEmpty ? cloneAskContext(askContext) : null);
      if ((askContext?.type === 'case_database') !== (context?.type === 'case_database')) continue;
      const caseLinks = Array.from(new Map(
        records.filter(item => item.caseLink?.caseId).map(item => [Number(item.caseLink.caseId), item.caseLink])
      ).values());
      const filedCase = askHistoryFiledCases.get(key);
      if (filedCase && !caseLinks.some(link => Number(link.caseId) === Number(filedCase.caseId))) {
        caseLinks.push(filedCase);
      }
      const contextCase = getAskContextCaseLink(context);
      if (contextCase && !caseLinks.some(link => Number(link.caseId) === contextCase.caseId)) {
        caseLinks.push(contextCase);
      }
      if (filter) {
        const linkedCases = caseLinks.map(link => [link.caseTitle, link.caseNo, link.caseNumber].filter(Boolean).join(' '));
        const searchable = [...records.map(item => item.content || ''), ...linkedCases, getAskScopeLabel(context)].join(' ').toLowerCase();
        if (!searchable.includes(filter)) continue;
      }
      const lastTs = Math.max(...records.map(item => Number(item.ts) || 0), askEmptyConversationCreatedAt.get(key) || 0);
      result.push({ key, records, firstQuestion, context, caseLinks, lastTs });
    } catch (e) {
      // 忽略损坏的旧缓存，不影响其他会话
    }
  }
  return result.sort((a, b) => b.lastTs - a.lastTs);
}

function getAskScopeLabel(ctx) {
  if (!ctx) return '全部知识';
  if (ctx.type === 'public_web_cases') return '类案检索';
  if (ctx.type === 'fada') return `法答网 · ${ctx.title || '全部答问'}`;
  if (ctx.type === 'case_database') return ctx.caseId ? `案件 AI 管理 · ${ctx.caseTitle || '聚焦案件'}` : '案件 AI 管理';
  if (ctx.type === 'direct_ai') return '直接问 AI';
  if (ctx.type === 'article') return `文章 · ${ctx.title || '当前文章'}`;
  if (ctx.type === 'tag') return `标签 · ${ctx.tag}`;
  if (ctx.type === 'category') return `目录 · ${ctx.catName}`;
  if (ctx.type === 'domain') return `领域 · ${ctx.domain}`;
  if (ctx.type === 'author') return `作者 · ${ctx.author}`;
  if (ctx.type === 'results') return '当前检索结果';
  if (ctx.type === 'combined' && ctx.kinds?.includes('files') && ctx.files?.type === 'case_files') {
    return askCaseScopeLabel(ctx.files) || `案件文件 · ${ctx.files.paths?.length || 0} 个文件`;
  }
  if (ctx.type === 'case_files') return `案件文件 · ${ctx.caseTitle || '当前案件'}`;
  if (ctx.type === 'local_attachments') return `本地文件 · ${Number(ctx.files?.length || 0)} 个文件`;
  return '知识库范围';
}

const askHistoryTabs = ['temporary', 'cases'];
const askHistorySelections = { enhance: 'temporary', caseAI: 'temporary' };
const askHistoryCaseOpen = { enhance: new Map(), caseAI: new Map() };

function getAskHistoryWorkspace() {
  return askContext?.type === 'case_database' ? 'caseAI' : 'enhance';
}

function updateAskHistoryToolbar(event) {
  if (event.pointerType === 'touch') return;
  // Watch pointer movement inside the fixed row. Moving control edges must not
  // trigger state changes, and the gap retains the last hovered control.
  const control = event.target.closest('.ask-history-search, .ask-history-new-chat');
  if (control) {
    const hover = control.classList.contains('ask-history-search') ? 'search' : 'new';
    if (event.currentTarget.dataset.hover !== hover) event.currentTarget.dataset.hover = hover;
  }
}

function selectAskHistoryTab(key) {
  askHistorySelections[getAskHistoryWorkspace()] = key;
  syncAskContextToActiveTab();
  renderAskHistoryIndex();
}

function handleAskHistoryTabKey(event) {
  const index = askHistoryTabs.indexOf(askHistorySelections[getAskHistoryWorkspace()]);
  const next = { ArrowLeft: 1 - index, ArrowRight: 1 - index, Home: 0, End: 1 }[event.key];
  if (next === undefined) return;
  event.preventDefault();
  const key = askHistoryTabs[next];
  selectAskHistoryTab(key);
  document.getElementById(`ask-history-tab-${key}`).focus();
}

const askHistoryFilters = {
  enhance: { time: '', type: '', from: '', to: '', order: 'newest' },
  caseAI: { time: '', type: '', from: '', to: '', order: 'newest' },
};
const askHistoryTimeOptions = { '': '全部时间', today: '今天', week: '近 7 天', month: '近 30 天', custom: '自定义时段' };
const askHistoryTypeOptions = {
  enhance: { '': '全部类型', global: '知识库问答', article: '文章问答', direct_ai: '直接问 AI',
    case_files: '案件文件', local_attachments: '本地文件', fada: '法答网', public_web_cases: '类案检索' },
  caseAI: { '': '全部类型', case_database: '全部案件问答', focused: '聚焦案件问答' },
};

function getAskHistoryType(context) {
  if (context?.type === 'combined' && context.kinds?.includes('files') && context.files?.type === 'case_files') return 'case_files';
  if (context?.type === 'case_database' && Number(context.caseId) > 0) return 'focused';
  return Object.prototype.hasOwnProperty.call(askHistoryTypeOptions.enhance, context?.type) || context?.type === 'case_database'
    ? context.type : 'global';
}

function closeAskHistoryFilters(except) {
  document.querySelectorAll('.ask-history-filter[open]').forEach(menu => {
    if (menu !== except) menu.open = false;
  });
}

let askHistoryDateOpener = null;

document.addEventListener('pointerdown', event => {
  if (!event.target.closest('#apexDatePicker')) askHistoryDateOpener = null;
  if (!event.target.closest('.ask-history-filter, #apexDatePicker')) closeAskHistoryFilters();
});

document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && event.target.closest('#apexDatePicker') && askHistoryDateOpener) {
    askHistoryDateOpener.focus();
    askHistoryDateOpener = null;
  }
});

function handleAskHistoryFilterKey(event) {
  if ((event.key === 'Enter' || event.key === ' ') && event.target.matches('input[type="date"]')) {
    const picker = document.querySelector('#apexDatePicker.show');
    if (picker) {
      askHistoryDateOpener = event.target;
      (picker.querySelector('.adp-day.selected') || picker.querySelector('.adp-day.today'))?.focus();
    }
    return;
  }
  const menu = event.target.closest('.ask-history-filter[open]');
  if (event.key !== 'Escape' || !menu) return;
  if (document.querySelector('#apexDatePicker.show')) {
    event.preventDefault();
    return;
  }
  event.stopPropagation();
  menu.open = false;
  menu.querySelector('summary').focus();
}

function setAskHistoryFilter(button, value) {
  const menu = button.closest('.ask-history-filter');
  const filters = askHistoryFilters[getAskHistoryWorkspace()];
  if (value === 'custom') {
    const advanced = document.querySelector('.ask-history-advanced');
    prepareAskHistoryAdvanced(advanced);
    advanced.open = true;
    advanced.querySelector('[name="from"]').focus();
    return;
  }
  filters[menu.dataset.filter] = value;
  if (menu.dataset.filter === 'time') {
    filters.from = '';
    filters.to = '';
  }
  menu.open = false;
  menu.querySelector('summary').focus();
  renderAskHistoryIndex();
}

function prepareAskHistoryAdvanced(menu) {
  closeAskHistoryFilters(menu);
  const filters = askHistoryFilters[getAskHistoryWorkspace()];
  const form = menu.querySelector('form');
  form.elements.from.value = filters.from;
  form.elements.to.value = filters.to;
  form.querySelector('.ask-history-filter-error').hidden = true;
  selectAskHistoryOrder(form.querySelector(`[data-order="${filters.order}"]`));
}

function selectAskHistoryOrder(button) {
  button.parentElement.querySelectorAll('button').forEach(option => {
    option.setAttribute('aria-pressed', String(option === button));
  });
}

function applyAskHistoryAdvanced(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const from = form.elements.from.value;
  const to = form.elements.to.value;
  if (from && to && from > to) {
    const error = form.querySelector('.ask-history-filter-error');
    error.textContent = '结束日期不能早于开始日期';
    error.hidden = false;
    form.elements.to.focus();
    return;
  }
  const filters = askHistoryFilters[getAskHistoryWorkspace()];
  Object.assign(filters, { from, to, order: form.querySelector('[data-order][aria-pressed="true"]').dataset.order });
  if (from || to) filters.time = 'custom';
  else if (filters.time === 'custom') filters.time = '';
  closeAskHistoryFilters();
  document.querySelector('.ask-history-filter-trigger').focus();
  renderAskHistoryIndex();
}

function resetAskHistoryFilters() {
  Object.assign(askHistoryFilters[getAskHistoryWorkspace()], { time: '', type: '', from: '', to: '', order: 'newest' });
  closeAskHistoryFilters();
  document.querySelector('.ask-history-filter-trigger').focus();
  renderAskHistoryIndex();
}

function renderAskHistoryFilters(workspace) {
  const filters = askHistoryFilters[workspace];
  const options = { time: askHistoryTimeOptions, type: askHistoryTypeOptions[workspace] };
  document.querySelectorAll('.ask-history-filter[data-filter]').forEach(menu => {
    const key = menu.dataset.filter;
    const value = filters[key];
    const label = options[key][value];
    const summary = menu.querySelector('summary');
    summary.title = key === 'time' && value === 'custom'
      ? `${filters.from || '不限起始日期'} 至 ${filters.to || '不限结束日期'}` : label;
    if (menu.dataset.rendered === `${workspace}:${value}`) return;
    menu.dataset.rendered = `${workspace}:${value}`;
    summary.querySelector('span').textContent = label;
    menu.querySelector('.ask-history-filter-options').innerHTML = Object.entries(options[key]).map(([id, text]) =>
      `<button type="button" aria-pressed="${id === value}" onclick="setAskHistoryFilter(this, '${id}')">${text}</button>`).join('');
  });
  const active = !!(filters.time || filters.type || filters.order !== 'newest');
  const trigger = document.querySelector('.ask-history-filter-trigger');
  trigger.classList.toggle('has-filters', active);
  trigger.setAttribute('aria-label', active ? '更多筛选（已应用）' : '更多筛选');

  let start = -Infinity;
  let end = Infinity;
  if (filters.time === 'custom') {
    if (filters.from) start = new Date(`${filters.from}T00:00:00`).getTime();
    if (filters.to) {
      const lastDay = new Date(`${filters.to}T00:00:00`);
      lastDay.setDate(lastDay.getDate() + 1);
      end = lastDay.getTime();
    }
  } else if (filters.time) {
    const cutoff = new Date();
    cutoff.setHours(0, 0, 0, 0);
    cutoff.setDate(cutoff.getDate() - ({ today: 0, week: 6, month: 29 }[filters.time] || 0));
    start = cutoff.getTime();
  }
  return item => (!filters.time || (item.lastTs && item.lastTs >= start && item.lastTs < end))
    && (!filters.type || getAskHistoryType(item.context) === filters.type);
}

const ASK_HISTORY_VISIBLE_ROWS = '#ask-history-temporary .ask-history-entry, .ask-history-case-group[open] .ask-history-entry, .ask-history-case-group > summary';

function captureAskHistoryRows(panel, list) {
  if (!panel || panel.hidden || !list.closest('.ask-panel.history-open')) return null;
  const viewport = list.getBoundingClientRect();
  if (!viewport.height) return null;
  const rows = new Map();
  for (const entry of panel.querySelectorAll(ASK_HISTORY_VISIBLE_ROWS)) {
    const row = entry.matches('summary') ? entry : entry.parentElement;
    const rect = row.getBoundingClientRect();
    if (!rect.height || rect.bottom <= viewport.top) continue;
    if (rect.top >= viewport.bottom) break;
    rows.set(entry.dataset.historyFocus, rect.top);
  }
  return { rows, scrollTop: list.scrollTop, viewport };
}

function settleAskHistoryMotion(panel, list, before, motion) {
  if (!before) return;
  const activeEntry = motion === 'insert' ? panel.querySelector('.ask-history-entry[aria-current="true"]') : null;
  const inserted = activeEntry?.matches(ASK_HISTORY_VISIBLE_ROWS) ? activeEntry.parentElement : null;
  const rows = new Map();
  for (const entry of panel.querySelectorAll(ASK_HISTORY_VISIBLE_ROWS)) {
    if (before.rows.has(entry.dataset.historyFocus)) {
      const row = entry.matches('summary') ? entry : entry.parentElement;
      if (row.getClientRects().length) rows.set(row, before.rows.get(entry.dataset.historyFocus));
    }
  }
  // Keep the first retained row in place when the reader is already scrolled.
  if (before.scrollTop <= 1) {
    list.scrollTop = before.scrollTop;
  } else if (rows.size) {
    const [anchor, oldTop] = rows.entries().next().value;
    list.scrollTop += anchor.getBoundingClientRect().top - oldTop;
  }
  if (!panel.animate || document.hidden || matchMedia('(prefers-reduced-motion: reduce)').matches) return;

  // Read all final positions before starting any animation. Only rows that
  // were on screen can move; transforms and opacity leave layout alone.
  const shifts = Array.from(rows, ([row, oldTop]) => [row, oldTop - row.getBoundingClientRect().top]);
  const entryRect = inserted?.getBoundingClientRect();
  const duration = 440;
  const easing = 'cubic-bezier(.38, 0, .24, 1)';
  for (const [row, offset] of shifts) {
    if (Math.abs(offset) >= 0.5 && Math.abs(offset) <= before.viewport.height) {
      row.animate([{ transform: `translateY(${offset}px)` }, { transform: 'translateY(0)' }], { duration, easing });
    }
  }
  if (!rows.has(inserted) && entryRect?.height && entryRect.bottom > before.viewport.top && entryRect.top < before.viewport.bottom) {
    // A second click while the draft is empty replaces the same slot. Give
    // that row a visible entrance even when the other rows have no offset.
    inserted.animate([
      { opacity: 0, transform: 'translateY(-10px) scale(.98)' },
      { opacity: 1, transform: 'translateY(0) scale(1)' },
    ], { duration, easing, fill: 'backwards' });
  }
}

// A collapsed sidebar only needs its scroll position and filter state.
const collapsedAskHistoryTop = { enhance: 0, caseAI: 0 };
function releaseAskHistoryRows() {
  const list = document.getElementById('ask-history-list');
  if (!list?.querySelector('[role="tabpanel"]:not(:empty)')) return;
  collapsedAskHistoryTop[list.historyWorkspace] = list.scrollTop;
  for (const panel of list.children) panel.replaceChildren();
}

// A new draft or a finished answer usually changes just one or two rows.
// Reuse the other buttons in their requested order and parse new rows in batches.
function updateTemporaryAskRows(panel, items, renderItem) {
  const previous = new Map(Array.from(panel.children, row => [row.firstElementChild?.dataset.historyFocus, row]));
  const rows = items.map(item => renderItem(item, null, previous));
  if (previous.size === panel.childElementCount) {
    panel.innerHTML = rows.join('');
    return;
  }
  for (const row of previous.values()) row.remove();
  let next = panel.firstElementChild, html = '';
  for (const row of rows) {
    if (typeof row === 'string') {
      html += row;
      continue;
    }
    if (row !== next) panel.insertBefore(row, next);
    if (html) {
      row.insertAdjacentHTML('beforebegin', html);
      html = '';
    }
    next = row.nextElementSibling;
  }
  if (html) panel.insertAdjacentHTML('beforeend', html);
}

function renderAskHistoryIndex(filterText = document.getElementById('ask-history-search-input')?.value || '', motion = '') {
  const list = document.getElementById('ask-history-list');
  if (!list) return;
  const workspace = getAskHistoryWorkspace();
  const selected = askHistorySelections[workspace];
  for (const key of askHistoryTabs) {
    const tab = document.getElementById(`ask-history-tab-${key}`);
    tab.setAttribute('aria-selected', String(key === selected));
    tab.tabIndex = key === selected ? 0 : -1;
    document.getElementById(`ask-history-${key}`).hidden = key !== selected;
  }
  if (!list.closest('.ask-panel.history-open') || list.closest('.tab-page:not(.active)')) return;
  const items = getAskHistoryIndexes(filterText).filter(renderAskHistoryFilters(workspace));
  const searching = !!filterText.trim();
  const filters = askHistoryFilters[workspace];
  if (filters.order === 'oldest') items.sort((a, b) => a.lastTs - b.lastTs);
  const filtering = searching || !!(filters.time || filters.type);
  const currentKey = getAskHistoryKey(askContext);
  const focused = document.activeElement;
  const focusKey = list.contains(focused) ? focused.dataset.historyFocus : null;

  const today = new Date().toDateString();
  const time = new Intl.DateTimeFormat('zh-CN', {hour:'2-digit', minute:'2-digit'});
  const day = new Intl.DateTimeFormat('zh-CN', {month:'2-digit', day:'2-digit'});
  const formatAskHistoryTime = ts => {
    if (!ts) return '';
    const date = new Date(ts);
    if (!Number.isFinite(date.getTime())) return '';
    return date.toDateString() === today ? time.format(date) : day.format(date);
  };
  const renderItem = (item, caseId, previous) => {
    const encodedKey = encodeURIComponent(item.key).replace(/'/g, '%27');
    const active = item.key === currentKey;
    const count = item.records.filter(record => record.role === 'user').length;
    const focusId = `${caseId || 'temporary'}:${encodedKey}`;
    const canFile = !caseId && item.records.length > 0;
    const when = formatAskHistoryTime(item.lastTs);
    const label = getAskScopeLabel(item.context);
    const meta = `${label} · ${count} 问${askConversationTasks.has(item.key) ? ' · 生成中' : ''}`;
    const row = previous?.get(`${focusId}:open`);
    if (row && row.firstElementChild.title === item.firstQuestion &&
        row.classList.contains('active') === active && row.classList.contains('can-file') === canFile &&
        row.querySelector('time').textContent === when && row.querySelector('.ask-history-item-meta').textContent === meta) {
      previous.delete(`${focusId}:open`);
      return row;
    }
    const title = escapeHtml(item.firstQuestion);
    return `<article class="ask-history-item ${caseId ? 'ask-history-case-child' : ''} ${active ? 'active' : ''}${canFile ? ' can-file' : ''}">
      <button type="button" class="ask-history-entry" data-history-focus="${focusId}:open" ${active ? 'aria-current="true"' : ''} title="${title}" onclick="openAskHistoryEntry('${encodedKey}')">
        <svg class="ask-history-chat-icon" width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M13 2.5H3a1.5 1.5 0 0 0-1.5 1.5v6A1.5 1.5 0 0 0 3 11.5h1v2l3-2h6a1.5 1.5 0 0 0 1.5-1.5V4A1.5 1.5 0 0 0 13 2.5ZM5 7h.01M8 7h.01M11 7h.01" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/></svg>
        <strong>${title}</strong>
        <time>${when}</time>
        <span class="ask-history-item-meta" title="${escapeHtml(label)}">${escapeHtml(meta)}</span>
      </button>
      ${canFile ? `<button type="button" class="ask-history-file" data-history-focus="${focusId}:file" title="归入案件" aria-label="归入案件：${title}" onclick="openAskHistoryCasePicker('${encodedKey}', this)"><svg viewBox="0 0 16 16" width="14" height="14" fill="none" aria-hidden="true"><path d="M2.5 5V4a1 1 0 0 1 1-1h3l1.5 2h4.5a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1h-9a1 1 0 0 1-1-1V5Zm5.5 2v4m-2-2h4" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round"/></svg></button>` : ''}
      <button type="button" class="ask-history-delete" data-history-focus="${focusId}:delete" title="删除对话" aria-label="删除对话：${title}" onclick="deleteAskHistoryEntry(event,'${encodedKey}')">
        <svg viewBox="0 0 16 16" width="14" height="14" fill="none" aria-hidden="true"><path d="M3 4.5h10M6 4.5V3h4v1.5m2 0-.6 8a1 1 0 0 1-1 .9H5.6a1 1 0 0 1-1-.9l-.6-8M7 7v4m2-4v4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/></svg>
      </button>
    </article>`;
  };

  const caseItems = items.filter(item => item.caseLinks.length);
  const temporaryItems = items.filter(item => !item.caseLinks.length);
  const cases = new Map();
  caseItems.forEach(item => item.caseLinks.forEach(link => {
    const id = Number(link.caseId);
    if (!cases.has(id)) cases.set(id, { link, items: [] });
    cases.get(id).items.push(item);
  }));

  for (const key of askHistoryTabs) {
    const tab = document.getElementById(`ask-history-tab-${key}`);
    const panel = document.getElementById(`ask-history-${key}`);
    const isSelected = key === selected;
    tab.querySelector('span').textContent = key === 'cases' ? caseItems.length : temporaryItems.length;
    const before = motion && isSelected ? captureAskHistoryRows(panel, list) : null;
    if (!isSelected) {
      panel.replaceChildren();
      continue;
    }

    if (key === 'temporary' && temporaryItems.length) {
      updateTemporaryAskRows(panel, temporaryItems, renderItem);
    } else if (key === 'cases' && cases.size) {
      panel.innerHTML = Array.from(cases, ([id, group]) => {
        const title = escapeHtml(group.link.caseTitle || '未命名案件');
        const open = searching || (askHistoryCaseOpen[workspace].get(id) ??
          group.items.some(item => item.key === currentKey));
        return `<details class="ask-history-case-group" ${open ? 'open' : ''}>
          <summary data-history-focus="case:${id}" title="${title}" onclick="rememberAskHistoryCase(${id}, this.parentElement)">
            <span>${title}</span><small>${group.items.length} 个对话</small>
          </summary>
          <div class="ask-history-case-conversations">${group.items.map(item => renderItem(item, id)).join('')}</div>
        </details>`;
      }).join('');
    } else {
      panel.innerHTML = `<div class="ask-history-group-empty" role="status">${filtering ? '此分类暂无匹配对话' : key === 'cases' ? '暂无已归入案件的对话' : '暂无临时对话'}</div>`;
    }
    if (list.historyWorkspace !== workspace || collapsedAskHistoryTop[workspace]) {
      list.historyWorkspace = workspace;
      list.scrollTop = collapsedAskHistoryTop[workspace];
      collapsedAskHistoryTop[workspace] = 0;
    }
    settleAskHistoryMotion(panel, list, before, motion);
    if (focusKey) {
      const target = panel.querySelector(`[data-history-focus="${CSS.escape(focusKey)}"]`);
      (target || tab).focus({ preventScroll: true });
    }
  }
}

function rememberAskHistoryCase(id, details) {
  if (!document.getElementById('ask-history-search-input')?.value.trim()) {
    askHistoryCaseOpen[getAskHistoryWorkspace()].set(id, !details.open);
  }
}

function toggleAskHistorySidebar(force, {render = true} = {}) {
  const panel = document.getElementById('ask-panel');
  if (!panel) return;
  closeAskSkillMenu();
  const shouldOpen = typeof force === 'boolean' ? force : !panel.classList.contains('history-open');
  panel.classList.toggle('history-open', shouldOpen);
  const tab = currentAskWorkspaceTab();
  if (tab && tab.data?.historyOpen !== shouldOpen) {
    tab.data = { ...(tab.data || {}), historyOpen: shouldOpen };
    saveTabsState();
  }
  const historyButton = document.getElementById('ask-history-btn');
  historyButton?.classList.toggle('active', shouldOpen);
  historyButton?.setAttribute('aria-expanded', shouldOpen ? 'true' : 'false');
  historyButton?.setAttribute('aria-label', shouldOpen ? '折叠历史问答' : '展开历史问答');
  historyButton?.setAttribute('title', shouldOpen ? '折叠历史问答' : '展开历史问答');
  if (!shouldOpen) {
    closeAskHistoryFilters();
    if (document.getElementById('ask-history-sidebar')?.contains(document.activeElement)) historyButton?.focus();
    releaseAskHistoryRows();
  }
  if (shouldOpen && render) renderAskHistoryIndex();
}

// Reuse the normal conversation, answer controls and artifact renderer. Opening a
// delivery must not save a second copy in AI history or modify the current thread.
const temporaryTaskAnswers = new WeakSet();
window.addEventListener('apex:app-ready', async ()=>{
  try {
    const ref = sessionStorage.getItem('apex:open-task-answer');
    if (!ref) return;
    sessionStorage.removeItem('apex:open-task-answer');
    const {agent,id,archived} = JSON.parse(ref);
    if (typeof agent!=='string' || !Object.hasOwn(window.StellaTaskCenter?.agents || {},agent) || typeof id!=='string') return;
    const result = await apiFetch(`/api/${agent}/tasks/${archived?'saved':'details'}`, {
      method:'POST',headers:{'Content-Type':'application/json','X-Stella-Tasks':'1'},body:JSON.stringify({id})
    });
    if (!result.result || result.workflow || result.state!=='done') return;
    await openTaskAnswer({agent,question:result.request || result.title,answer:result.result,
      artifacts:result.artifacts,createdAt:result.created_at,layout:result.layout});
  } catch { showToast('请在任务中心重新打开回答。','error'); }
},{once:true});
async function openTaskAnswer({question,answer,agent,artifacts,createdAt,layout}) {
  await ensureAskHistoryLoaded();
  const model = window.StellaTaskCenter?.agents?.[agent]?.name;
  if (!model) return;
  const ts = Date.parse(createdAt) || Date.now();
  let key = '';
  for (const [candidate, messages] of askHistoryCache) {
    if (!temporaryTaskAnswers.has(messages) || askConversationTasks.has(candidate)) continue;
    if (messages[0]?.content===question && messages[1]?.content===answer && messages[1].generatedBy===model) {
      key = candidate;
    } else askHistoryCache.delete(candidate);
  }
  if (!key) key = 'ask_history_global__chat_' + genAskId();
  const records = [
    {id:genAskId(),role:'user',content:question,ts,noMemory:true},
    {id:genAskId(),role:'ai',content:answer,model,generatedBy:model,artifacts:artifacts||[],ts,noMemory:true,wordLayout:layout},
  ];
  temporaryTaskAnswers.add(records);
  askHistoryCache.set(key,records);
  askContext = null;
  openAskPanel({noFresh:true});
  await ensureAskHistoryLoaded();
  openAskHistoryEntry(encodeURIComponent(key));
  document.getElementById('ask-chat-area').scrollTop=0;
}

function openAskHistoryEntry(encodedKey) {
  const key = decodeURIComponent(encodedKey);
  try {
    const records = askHistoryCache.get(key) || [];
    const previousKey = getAskHistoryKey(askContext);
    const leavesEmptyDraft = key !== previousKey && askEmptyConversationCreatedAt.has(previousKey)
      && !askHistoryCache.get(previousKey)?.length;
    const emptyContext = !records.length && key === previousKey ? askContext : null;
    askContext = cloneAskContext(records.find(item => item.askContext)?.askContext || emptyContext);
    askSourceMode = sourceModeForAskContext(askContext);
    activateAskHistoryKey(key, askContext);
    if (leavesEmptyDraft) askQuarkChats.delete(previousKey);
    activateAskQuarkChat(key);
    updateAskSourceModeUI();
    syncAskContextToActiveTab();
    _updateAskContextBar();
    renderAskSelectedFiles();
    renderAskHistory();
    renderAskHistoryIndex(undefined, leavesEmptyDraft ? 'discard' : '');
    if (!document.getElementById('ask-panel')?.classList.contains('fullscreen')) toggleAskHistorySidebar(false);
  } catch (e) {
    console.warn('历史问答加载失败', e);
  }
}

async function deleteAskHistoryEntry(event, encodedKey) {
  event.stopPropagation();
  event.currentTarget.focus();
  const key = decodeURIComponent(encodedKey);
  if (!await confirmArticleTrashAction('删除对话？', '该对话及其问答记录将被删除。', '删除', true)) return;
  if (askConversationTasks.has(key)) {
    showToast('请先停止该对话的生成，再删除历史', 'warning');
    return;
  }
  try {
    await apiFetch(`/api/ai-ask/history?history_key=${encodeURIComponent(key)}`, { method: 'DELETE' });
  } catch (error) {
    showToast(error.message || '删除历史失败，请稍后重试', 'error');
    return;
  }
  askHistoryCache.delete(key);
  askQuarkChats.delete(key);
  askHistoryFiledCases.delete(key);
  askEmptyConversationCreatedAt.delete(key);
  if (key === getAskHistoryKey(askContext)) {
    startFreshAskConversation();
    renderAskSelectedFiles();
    renderAskHistory();
  }
  renderAskHistoryIndex(document.getElementById('ask-history-search-input')?.value || '');
}

/** 在当前问答范围内启动一段全新的对话（新的独立历史会话，不影响原会话）。 */
function startFreshAskConversation() {
  if (askActiveHistoryKey && !(askHistoryCache.get(askActiveHistoryKey) || []).length) {
    askHistoryCache.delete(askActiveHistoryKey);
    askQuarkChats.delete(askActiveHistoryKey);
    askEmptyConversationCreatedAt.delete(askActiveHistoryKey);
  }
  restoreAskDraft();
  const baseKey = getAskBaseHistoryKey(askContext);
  const newKey = `${baseKey}__chat_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
  askActiveHistoryKey = newKey;
  askActiveHistoryBaseKey = baseKey;
  askHistoryCache.set(newKey, []);
  askEmptyConversationCreatedAt.set(newKey, Date.now());
  activateAskQuarkChat(newKey);
  syncAskContextToActiveTab();
}

async function createNewAskConversation() {
  await ensureAskHistoryLoaded();
  askHistorySelections[getAskHistoryWorkspace()] = getAskContextCaseLink(askContext) ? 'cases' : 'temporary';
  startFreshAskConversation();
  renderAskSelectedFiles();
  const input = document.getElementById('ask-input');
  input?.focus({ preventScroll: true });
  renderAskHistory();
  renderAskHistoryIndex(undefined, 'insert');
  if (!document.getElementById('ask-panel')?.classList.contains('fullscreen')) toggleAskHistorySidebar(false);
  showToast('已新建独立问答对话', 'success');
}
