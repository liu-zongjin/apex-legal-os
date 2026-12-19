
/* ─────────────────────────────────────────────
   案件研究工作台
───────────────────────────────────────────── */
function createResearchState(tabId = null) {
  return {
  tabId,
  cases: [],
  activeCaseId: null,
  activeCase: null,
  projects: [],
  activeProjectId: null,
  activeProject: null,
  articles: [],
  questions: [],
  memos: [],
  ledgers: [],
  memoEntries: [],
  ledgerQuery: '',
  memoEntryQuery: '',
  qaQuery: '',
  qaLoading: false,
  qaLoadingStartedAt: 0,
  qaLoadingModel: '',
  expandedQuestionIds: new Set(),
  watchTasks: [],
  watchResults: [],
  caseListScrollTop: 0,
  pendingCaseId: null,
  pendingSection: 'ledger',
  };
}

const researchStatesByTabId = new Map();
let researchState = createResearchState();

function activateResearchStateForTab(tabId) {
  if (!tabId) return researchState;
  let tabResearchState = researchStatesByTabId.get(tabId);
  if (!tabResearchState) {
    const tab = tabState.tabs.find(item => item.id === tabId);
    tabResearchState = createResearchState(tabId);
    tabResearchState.pendingCaseId = Number(tab?.data?.caseId || 0) || null;
    tabResearchState.pendingSection = ['memo', 'qa'].includes(tab?.data?.section) ? tab.data.section : 'ledger';
    researchStatesByTabId.set(tabId, tabResearchState);
  }
  researchState = tabResearchState;
  return tabResearchState;
}

function updateResearchTabContext(tabId = researchState.tabId) {
  const tab = tabState.tabs.find(item => item.id === tabId && item.type === TAB_TYPES.RESEARCH_PROJECTS);
  if (!tab) return;
  const tabResearchState = researchStatesByTabId.get(tabId) || researchState;
  const activeCase = tabResearchState.activeCase;
  const fallbackCase = tabResearchState.cases?.find(item => Number(item.id) === Number(tabResearchState.activeCaseId));
  const contextLabel = activeCase?.title || fallbackCase?.title || '未选择具体案件';
  tab.data = {
    ...(tab.data || {}),
    caseId: Number(activeCase?.id || fallbackCase?.id || tabResearchState.activeCaseId || 0) || null,
    contextLabel
  };
  renderTabs();
  saveTabsState();
}

const CASE_RESEARCH_PIN_KEY = 'legal_kb_case_research_pinned_case_ids';
const CASE_RESEARCH_QA_MODEL_KEY = 'case-research-qa-model';
const DEFAULT_AI_ASK_MODEL = 'opencode:deepseek-flash';
const LEGACY_AI_ASK_MODEL_MAP = {
  'scnet:MiniMax-M2.5': 'opencode:deepseek-flash',
  'deepseek-chat': 'opencode:deepseek-flash',
  'deepseek-v4-flash': 'opencode:deepseek-flash',
  'opencode:deepseek-v4-flash': 'opencode:deepseek-flash',
  'DeepSeek-V4-Flash': 'opencode:deepseek-flash',
  'DeepSeek-V4.1-Flash': 'opencode:deepseek-flash',
  'DeepSeek-V4-Pro': 'opencode:deepseek-v4-pro',
};
const CASE_RESEARCH_QA_MODELS = [
  ['opencode:deepseek-flash', 'OpenCode Go·DeepSeek V4.1 Flash【默认】'],
  ['opencode:deepseek-v4-pro', 'OpenCode Go·DeepSeek V4 Pro'],
  ['scnet:MiniMax-M2.5', '超算·MiniMax M2.5'],
  ['deepseek-ai/DeepSeek-V3', '硅基·DeepSeek V3'],
  ['deepseek-ai/DeepSeek-V3.2', '硅基·DeepSeek V3.2'],
  ['deepseek-ai/DeepSeek-R1', '硅基·DeepSeek R1'],
  ['Qwen/Qwen2.5-72B-Instruct', '通义千问 2.5（72B）'],
  ['Qwen/Qwen2.5-7B-Instruct', '通义千问 2.5（7B 快速）'],
  ['THUDM/glm-4-9b-chat', '智谱 GLM-4（9B）'],
  ['meta-llama/Meta-Llama-3.1-8B-Instruct', 'Llama 3.1（8B）'],
  ['Pro/MiniMaxAI/MiniMax-M2.5', 'MiniMax M2.5'],
  ['doubao:doubao-seed-2-1-pro-260915', '豆包·Seed 2.1 Pro（需开通）'],
  ['doubao:doubao-seed-2-1-lite-260915', '豆包·Seed 2.1 Lite（需开通）'],
  ['doubao:Doubao-Seed-2.0-pro', '豆包·Seed 2.0 Pro（深度推理）'],
  ['doubao:Doubao-Seed-2.0-lite', '豆包·Seed 2.0 Lite（均衡）'],
  ['doubao:Doubao-Seed-2.0-mini', '豆包·Seed 2.0 Mini（快速）'],
  ['opencode:kimi-k3', 'OpenCode Go·Kimi K3'],
  ['opencode:kimi-k2.7-code', 'OpenCode Go·Kimi K2.7 Code'],
  ['opencode:kimi-k2.6', 'OpenCode Go·Kimi K2.6'],
  ['opencode:kimi-k2.5', 'OpenCode Go·Kimi K2.5'],
  ['opencode:glm-5.2', 'OpenCode Go·GLM 5.2'],
  ['opencode:glm-5.1', 'OpenCode Go·GLM 5.1'],
  ['opencode:glm-5', 'OpenCode Go·GLM 5'],
  ['opencode:qwen3.8-max', 'OpenCode Go·Qwen3.8 Max'],
  ['opencode:qwen3.7-max', 'OpenCode Go·Qwen3.7 Max'],
  ['opencode:qwen3.7-plus', 'OpenCode Go·Qwen3.7 Plus'],
  ['opencode:qwen3.6-plus', 'OpenCode Go·Qwen3.6 Plus'],
  ['opencode:qwen3.5-plus', 'OpenCode Go·Qwen3.5 Plus'],
  ['opencode:minimax-m3', 'OpenCode Go·MiniMax M3'],
  ['opencode:minimax-m2.7', 'OpenCode Go·MiniMax M2.7'],
  ['opencode:minimax-m2.5', 'OpenCode Go·MiniMax M2.5'],
  ['opencode:mimo-v2.5-pro', 'OpenCode Go·MiMo V2.5 Pro'],
  ['opencode:mimo-v2.5', 'OpenCode Go·MiMo V2.5'],
  ['opencode:mimo-v2-pro', 'OpenCode Go·MiMo V2 Pro（暂不可用）'],
  ['opencode:mimo-v2-omni', 'OpenCode Go·MiMo V2 Omni（暂不可用）'],
  ['opencode:hy3', 'OpenCode Go·Hy3'],
  ['opencode:hy3-preview', 'OpenCode Go·Hy3 Preview（暂不可用）'],
  ['opencode:gpt-5.6-luna', 'OpenCode Go·GPT-5.6 Luna（暂不可用）'],
  ['opencode:grok-4.5', 'OpenCode Go·Grok 4.5（暂不可用）'],
  ['opencode:grok-4.7', 'OpenCode Go·Grok 4.7'],
];

function getPinnedCaseResearchIds() {
  try {
    return new Set(JSON.parse(localStorage.getItem(CASE_RESEARCH_PIN_KEY) || '[]').map(Number).filter(Boolean));
  } catch (e) {
    return new Set();
  }
}

function savePinnedCaseResearchIds(ids) {
  localStorage.setItem(CASE_RESEARCH_PIN_KEY, JSON.stringify(Array.from(ids).filter(Boolean)));
}

function isCaseResearchPinned(caseId) {
  return getPinnedCaseResearchIds().has(Number(caseId));
}

function sortCaseResearchCases(cases) {
  const pinned = getPinnedCaseResearchIds();
  return (cases || []).slice().sort((a, b) => {
    const aPinned = pinned.has(Number(a.id));
    const bPinned = pinned.has(Number(b.id));
    if (aPinned !== bPinned) return aPinned ? -1 : 1;
    return 0;
  });
}

function toggleCaseResearchPinned(caseId) {
  const id = Number(caseId);
  if (!id) return;
  const pinned = getPinnedCaseResearchIds();
  if (pinned.has(id)) {
    pinned.delete(id);
    showToast('已取消置顶案件');
  } else {
    pinned.add(id);
    showToast('已置顶案件');
  }
  savePinnedCaseResearchIds(pinned);
  researchState.cases = sortCaseResearchCases(researchState.cases);
  renderResearchProjectsPage();
}

function getResearchQaModel() {
  const saved = localStorage.getItem(CASE_RESEARCH_QA_MODEL_KEY) || localStorage.getItem('ask-default-model') || DEFAULT_AI_ASK_MODEL;
  const model = LEGACY_AI_ASK_MODEL_MAP[saved] || saved;
  return CASE_RESEARCH_QA_MODELS.some(([value]) => value === model) ? model : DEFAULT_AI_ASK_MODEL;
}

function setResearchQaModel(value) {
  const model = CASE_RESEARCH_QA_MODELS.some(([item]) => item === value) ? value : DEFAULT_AI_ASK_MODEL;
  localStorage.setItem(CASE_RESEARCH_QA_MODEL_KEY, model);
}

function getAskModelLabel(model) {
  const fromCaseModels = CASE_RESEARCH_QA_MODELS.find(([value]) => value === model);
  return (typeof ASK_MODEL_LABELS !== 'undefined' && ASK_MODEL_LABELS[model]) || fromCaseModels?.[1] || model || '';
}

async function initResearchProjectsPage(tabId) {
  activateResearchStateForTab(tabId);
  try {
    if (researchState.pendingCaseId) researchState.activeCaseId = researchState.pendingCaseId;
    await loadCaseResearchCases();
    renderResearchProjectsPage();
    if (researchState.pendingCaseId) {
      focusCaseResearchSection(researchState.pendingSection);
      researchState.pendingCaseId = null;
      researchState.pendingSection = 'ledger';
    }
  } catch (e) {
    renderResearchProjectsError(e);
  }
}

function focusCaseResearchSection(section = 'ledger') {
  if (section !== 'qa') return;
  const id = section === 'memo'
    ? 'case-research-memo-panel'
    : (section === 'qa' ? 'case-research-qa-panel' : 'case-research-ledger-panel');
  window.setTimeout(() => {
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, 60);
}

function researchRoot() {
  return document.getElementById(`research-shell-${researchState.tabId}`);
}

async function loadResearchProjects() {
  return loadCaseResearchCases();
}

async function loadCaseResearchCases(query = '') {
  const qs = query ? `?q=${encodeURIComponent(query)}` : '';
  const data = await apiFetch(`/api/case-research/cases${qs}`);
  researchState.cases = sortCaseResearchCases(data.cases || []);
  researchState.projects = researchState.cases.map(c => ({
    id: c.project_id,
    case_id: c.id,
    name: c.title,
    client: c.client_names || '',
    article_count: c.article_count || 0,
  }));
  if (!researchState.cases.length) {
    researchState.activeCaseId = null;
    researchState.activeCase = null;
    researchState.activeProjectId = null;
    researchState.activeProject = null;
    researchState.articles = [];
    researchState.questions = [];
    researchState.memos = [];
    researchState.ledgers = [];
    researchState.memoEntries = [];
    researchState.ledgerQuery = '';
    researchState.memoEntryQuery = '';
    researchState.qaQuery = '';
    researchState.expandedQuestionIds.clear();
    return;
  }
  if (!researchState.activeCaseId && researchState.cases.length) {
    researchState.activeCaseId = researchState.cases[0].id;
  }
  if (researchState.activeCaseId) {
    const stillExists = researchState.cases.some(c => c.id === researchState.activeCaseId);
    let loadedDirectly = false;
    if (!stillExists) {
      const childMatch = researchState.cases
        .flatMap(c => (c.series_children || []))
        .find(c => Number(c.id) === Number(researchState.activeCaseId));
      if (childMatch) {
        researchState.cases.push(childMatch);
      } else {
        try {
          await loadCaseResearchDetail(researchState.activeCaseId);
          loadedDirectly = true;
        } catch (e) {
          if (researchState.cases.length) researchState.activeCaseId = researchState.cases[0].id;
        }
      }
    }
    if (!loadedDirectly && researchState.activeCaseId) await loadCaseResearchDetail(researchState.activeCaseId);
  }
}

async function loadResearchProjectDetail(projectId) {
  const match = researchState.cases.find(c => c.project_id === projectId);
  if (match) return loadCaseResearchDetail(match.id);
  const data = await apiFetch(`/api/research-projects/${projectId}`);
  researchState.activeProject = data.project;
  researchState.activeProjectId = data.project?.id || projectId;
  researchState.articles = data.articles || [];
  researchState.memos = data.memos || [];
  researchState.ledgers = data.ledgers || [];
  researchState.memoEntries = data.memo_entries || [];
  const q = await apiFetch(`/api/research-projects/${projectId}/questions`);
  researchState.questions = q.questions || [];
}

async function loadCaseResearchDetail(caseId) {
  const data = await apiFetch(`/api/case-research/cases/${caseId}`);
  researchState.activeCaseId = caseId;
  researchState.activeCase = data.case;
  researchState.activeProject = data.project;
  researchState.activeProjectId = data.project?.id || data.case?.project_id || null;
  researchState.articles = data.articles || [];
  researchState.memos = data.memos || [];
  researchState.ledgers = data.ledgers || [];
  researchState.memoEntries = data.memo_entries || [];
  if (!researchState.cases.some(c => Number(c.id) === Number(caseId)) && data.case) {
    researchState.cases.push(data.case);
  }
  if (researchState.activeProjectId) {
    const q = await apiFetch(`/api/research-projects/${researchState.activeProjectId}/questions`);
    researchState.questions = q.questions || [];
  } else {
    researchState.questions = [];
  }
  updateResearchTabContext(researchState.tabId);
}

async function loadAuthorityWatch() {
  const [tasks, results] = await Promise.all([
    apiFetch('/api/authority-watch/tasks'),
    apiFetch('/api/authority-watch/results?status=importable')
  ]);
  researchState.watchTasks = tasks.tasks || [];
  researchState.watchResults = results.results || [];
}

function renderResearchProjectsPage() {
  const root = researchRoot();
  if (!root) return;
  const project = researchState.activeProject;
  const activeCase = researchState.activeCase;
  root.innerHTML = `
    <div class="research-page">
      <aside class="research-sidebar">
        <div class="research-side-head">
          <div class="research-side-title">
            <span>案件工作区</span>
            <strong>案件研究</strong>
            <small>${researchState.cases.length} 个案件</small>
          </div>
          <button class="research-manage-btn" onclick="openCaseManagerTab()" title="打开案件管理">
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M2.5 4.5h11v8h-11z" stroke="currentColor" stroke-width="1.25"/><path d="M5 4.5V3.2h6v1.3M5.5 8h5" stroke="currentColor" stroke-width="1.25" stroke-linecap="round"/></svg>
            <span>案件管理</span>
          </button>
        </div>
        <label class="research-case-searchbox">
          <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="6.7" cy="6.7" r="4.7" stroke="currentColor" stroke-width="1.35"/><path d="M10.3 10.3L14 14" stroke="currentColor" stroke-width="1.35" stroke-linecap="round"/></svg>
          <input class="research-case-search" type="search" placeholder="搜索案件、当事人、案号" onkeydown="if(event.key==='Enter')searchCaseResearchCases(this.value)" />
        </label>
        <div class="research-project-list">
          ${researchState.cases.map(c => {
            const pinned = isCaseResearchPinned(c.id);
            return `
              <div class="research-project-item ${c.id === researchState.activeCaseId ? 'active' : ''}" onclick="selectResearchCase(${c.id})" role="button" tabindex="0" onkeydown="if(event.key==='Enter')selectResearchCase(${c.id})">
                <div class="research-case-row-main">
                  <span>${c.case_kind==='series'?`<b class="research-series-label">系列案件 · ${(c.series_children||[]).length}案</b>`:''}${c.case_kind==='series_child'?`<b class="research-series-label">系列子案</b>`:''}${escapeHtml(c.title)}</span>
                  <small>${escapeHtml(c.client_names || c.case_type || '未填写当事人')}</small>
                  <em>${c.article_count || 0} 篇文章${pinned ? ' · 已置顶' : ''}</em>
                </div>
                <button class="research-case-pin ${pinned ? 'active' : ''}" type="button" onclick="event.stopPropagation();toggleCaseResearchPinned(${c.id})" title="${pinned ? '取消置顶' : '置顶案件'}" aria-label="${pinned ? '取消置顶' : '置顶案件'}">
                  <svg width="14" height="14" viewBox="0 0 16 16" fill="none"><path d="M5.2 2.5h5.6l-.7 4 2.4 2.4v1H8.8L8 14l-.8-4.1H3.5v-1l2.4-2.4z" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round"/></svg>
                </button>
              </div>`;
          }).join('') || '<div class="research-empty">暂无案件，请先在案件管理中新增案件。</div>'}
        </div>
      </aside>
      <main class="research-main">
        <div class="research-detail">
          ${project && activeCase ? renderResearchProjectDetail(project, activeCase) : renderResearchEmptyState()}
        </div>
      </main>
    </div>`;
  const caseList = root.querySelector('.research-project-list');
  if (caseList && researchState.caseListScrollTop > 0) {
    requestAnimationFrame(() => {
      caseList.scrollTop = researchState.caseListScrollTop;
    });
  }
}

function renderResearchProjectsError(error) {
  const root = researchRoot();
  if (!root) return;
  const message = error && error.message ? error.message : '加载失败';
  root.innerHTML = `
    <div class="research-page research-page-error">
      <main class="research-main">
        <div class="research-panel research-error-panel">
          <h2>案件研究暂未加载成功</h2>
          <p>当前页面已经是新版，但后台服务还没有加载新增的案件研究接口。</p>
          <p class="research-error-detail">${escapeHtml(message)}</p>
          <div class="research-header-actions">
            <button onclick="initResearchProjectsPage('${researchState.tabId}')">重试</button>
          </div>
        </div>
      </main>
    </div>`;
}

function renderResearchEmptyState() {
  return `
    <div class="research-empty-main">
      <h2>选择一个案件开始研究</h2>
      <p>案件研究会汇总关联文章，并保存案件台账、案件备忘录和检索记录。</p>
      <button onclick="openCaseManagerTab()">打开案件管理</button>
    </div>`;
}

function renderResearchProjectDetail(project, activeCase) {
  const projectId = project.id;
  const exportHref = activeCase ? `/api/case-research/cases/${activeCase.id}/articles/export` : '#';
  return `
    <div class="research-header">
      <div class="research-header-copy">
        <span class="research-header-kicker">当前案件</span>
        <h2>${escapeHtml(activeCase.title || project.name)}</h2>
        <div class="research-case-meta">
          <span>${escapeHtml(activeCase.client_names || project.client || '未填写客户/当事人')}</span>
          <span>${escapeHtml(activeCase.case_type || '未填写案由')}</span>
          <span>${researchState.articles.length} 篇关联文章</span>
        </div>
      </div>
      <div class="research-header-actions">
        <a class="research-action-link" href="${exportHref}" target="_blank">
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M8 2v7m0 0l-2.5-2.5M8 9l2.5-2.5M3 11.5v2h10v-2" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/></svg>
          导出文章
        </a>
      </div>
    </div>
    <section class="research-panel research-issues-panel">
      <div class="research-panel-head research-panel-head-simple">
        <div><span class="research-panel-eyebrow">CASE BRIEF</span><h3>案件要点</h3></div>
      </div>
      <div class="research-issues" id="research-issues-content">${escapeHtml(project.issues || project.case_info || activeCase.memo || '暂无案件要点。')}</div>
      <button class="research-issues-edit" type="button" onclick="editResearchIssues()">编辑</button>
    </section>
    <section class="research-grid">
      <div class="research-panel research-work-panel research-articles-panel">
        <div class="research-panel-head">
          <div><span class="research-panel-eyebrow">KNOWLEDGE</span><h3>关联文章</h3></div>
          <button onclick="addCurrentArticleToResearchProject()">加入当前文章</button>
        </div>
        <div class="research-article-list">
          ${researchState.articles.map(a => `
            <div class="research-article-row">
              <div onclick="openArticleInTab(${a.id}, '${escapeHtml(a.title)}')">
                <strong>${escapeHtml(a.title)}</strong>
                <small>${a.series_case_labels?.length?`[${escapeHtml(a.series_case_labels.join('、'))}] `:''}${escapeHtml(truncate(a.summary || '', 80))}</small>
              </div>
              <button onclick="removeResearchArticleLinks(${a.id}, ${JSON.stringify(a.linked_project_ids||[project.id])})">移除</button>
            </div>
          `).join('') || '<div class="research-empty">暂无关联文章，可从文章列表或文章详情页关联到本案。</div>'}
        </div>
      </div>
      <div class="research-panel research-qa-panel" id="case-research-qa-panel">
        ${renderResearchQaModule(project)}
      </div>
    </section>
    `;
}

async function selectResearchProject(projectId) {
  await loadResearchProjectDetail(projectId);
  renderResearchProjectsPage();
}

async function selectResearchCase(caseId) {
  const caseList = researchRoot()?.querySelector('.research-project-list');
  if (caseList) researchState.caseListScrollTop = caseList.scrollTop;
  await loadCaseResearchDetail(caseId);
  renderResearchProjectsPage();
}

function editResearchIssues() {
  const content = document.getElementById('research-issues-content');
  const panel = content?.closest('.research-issues-panel');
  if (!content || !panel || panel.classList.contains('editing')) return;
  const project = researchState.activeProject || {};
  const current = project.issues || project.case_info || researchState.activeCase?.memo || '';
  panel.classList.add('editing');
  content.innerHTML = `<textarea id="research-issues-input" aria-label="案件要点">${escapeHtml(current)}</textarea>`;
  const editButton = panel.querySelector('.research-issues-edit');
  if (editButton) {
    editButton.className = 'research-issues-cancel';
    editButton.textContent = '取消';
    editButton.onclick = () => renderResearchProjectsPage();
  }
  const saveButton = document.createElement('button');
  saveButton.type = 'button';
  saveButton.className = 'research-issues-save';
  saveButton.textContent = '保存';
  saveButton.onclick = saveResearchIssues;
  panel.appendChild(saveButton);
  const input = document.getElementById('research-issues-input');
  input?.focus();
}

async function saveResearchIssues() {
  const project = researchState.activeProject;
  const activeCase = researchState.activeCase;
  const input = document.getElementById('research-issues-input');
  if (!project || !activeCase || !input) return;
  const saveButton = document.querySelector('.research-issues-save');
  if (saveButton) {
    saveButton.disabled = true;
    saveButton.textContent = '保存中…';
  }
  try {
    await apiFetch(`/api/research-projects/${project.id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        case_id: project.case_id || activeCase.id,
        name: project.name || activeCase.title || '未命名案件研究',
        client: project.client || activeCase.client_names || '',
        case_info: project.case_info || '',
        issues: input.value.trim(),
        status: project.status || 'active',
        notes: project.notes || '',
      }),
    });
    await loadCaseResearchDetail(activeCase.id);
    renderResearchProjectsPage();
    showToast('案件要点已保存', 'success');
  } catch (error) {
    showToast(`保存失败：${error.message || '请稍后重试'}`, 'error');
    if (saveButton) {
      saveButton.disabled = false;
      saveButton.textContent = '保存';
    }
  }
}

async function searchCaseResearchCases(value) {
  await loadCaseResearchCases(value || '');
  renderResearchProjectsPage();
}

async function addArticleToResearchProject(articleId) {
  openArticleCaseLinkModal(articleId);
}

let articleCaseLinkOpener = null;

function openArticleCaseLinkModal(articleId) {
  return showArticleCaseLinkModal({ articleId });
}

async function openNoteCaseLinkModal(noteId) {
  try {
    const ids = await apiFetch(`/api/reading-note-links/${noteId}`);
    await showArticleCaseLinkModal({ noteId, ids });
  } catch (e) { showToast(e.message || '加载关联案件失败', 'warning'); }
}

function showArticleCaseLinkModal({ articleId = '', noteId = '', ids = [] }) {
  const overlay = ensureArticleCaseLinkModal();
  articleCaseLinkOpener = document.activeElement;
  overlay.dataset.articleId = String(articleId);
  overlay.dataset.noteId = String(noteId);
  setArticleCaseLinkSelectedIds(ids);
  overlay.querySelector('#article-case-link-title').textContent = noteId ? '选择笔记关联案件' : '选择关联案件';
  overlay.querySelector('.case-timeline-modal-header p').textContent = noteId
    ? '可多选。取消勾选即可解除笔记与案件的关联。'
    : '文章将同步到所选案件的「案件研究」，可多选。';
  const input = overlay.querySelector('#article-case-link-search');
  input.value = '';
  overlay.classList.add('open');
  const loading = loadArticleCaseLinkCases();
  input.focus();
  return loading;
}

function handleCaseLinkDialogKey(event, close) {
  if (event.isComposing || event.defaultPrevented) return;
  if (event.key === 'Escape') {
    event.stopPropagation();
    event.preventDefault();
    close();
  } else if (event.key === 'Tab') {
    const controls = [...event.currentTarget.querySelectorAll('button, input, textarea')]
      .filter(el => el.tabIndex >= 0 && !el.disabled && el.getClientRects().length);
    const first = controls[0], last = controls.at(-1);
    if (document.activeElement === (event.shiftKey ? first : last)) {
      event.preventDefault();
      (event.shiftKey ? last : first)?.focus();
    }
  }
}

function ensureArticleCaseLinkModal() {
  let overlay = document.getElementById('article-case-link-modal-overlay');
  if (overlay) return overlay;
  overlay = document.createElement('div');
  overlay.id = 'article-case-link-modal-overlay';
  overlay.className = 'case-timeline-modal-overlay article-case-link-overlay';
  overlay.addEventListener('keydown', event => handleCaseLinkDialogKey(event, closeArticleCaseLinkModal));
  overlay.onclick = (event) => {
    if (event.target === overlay) closeArticleCaseLinkModal();
  };
  overlay.innerHTML = `
    <section class="case-timeline-modal article-case-link-modal" role="dialog" aria-modal="true" aria-labelledby="article-case-link-title">
      <header class="case-timeline-modal-header">
        <div>
          <h2 id="article-case-link-title">选择关联案件</h2>
          <p></p>
        </div>
        <button class="case-timeline-icon-btn" type="button" onclick="closeArticleCaseLinkModal()" aria-label="关闭"><i class="apex-close-icon" aria-hidden="true"></i></button>
      </header>
      <div class="article-case-link-toolbar">
        <div class="article-case-link-searchbox">
          <svg width="15" height="15" viewBox="0 0 16 16"><circle cx="6.5" cy="6.5" r="5" stroke="currentColor" stroke-width="1.5" fill="none"/><path d="M10.5 10.5L14 14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>
          <input id="article-case-link-search" type="search" aria-label="搜索在办案件" placeholder="案名、案号、当事人或案由">
          <button type="button" onclick="loadArticleCaseLinkCases()">搜索</button>
        </div>
      </div>
      <div class="article-case-link-list" id="article-case-link-list"></div>
      <footer class="case-timeline-modal-footer">
        <div class="article-case-link-status" id="article-case-link-status" role="status"></div>
        <button class="case-timeline-btn" type="button" onclick="closeArticleCaseLinkModal()">取消</button>
        <button class="case-timeline-btn primary" type="button" id="article-case-link-save-btn" onclick="saveArticleCaseLinks()">确认关联</button>
      </footer>
    </section>`;
  document.body.appendChild(overlay);
  return overlay;
}

function closeArticleCaseLinkModal() {
  const overlay = document.getElementById('article-case-link-modal-overlay');
  if (overlay) overlay.classList.remove('open');
  ApexCasePicker.get(document.getElementById('article-case-link-search'))?.close();
  articleCaseLinkOpener?.focus({ preventScroll: true });
  articleCaseLinkOpener = null;
}

function articleCaseLinkSelectedIds() {
  const overlay = document.getElementById('article-case-link-modal-overlay');
  try {
    return new Set(JSON.parse(overlay?.dataset.selectedIds || '[]').map(Number));
  } catch (e) {
    return new Set();
  }
}

function setArticleCaseLinkSelectedIds(ids) {
  const overlay = document.getElementById('article-case-link-modal-overlay');
  if (!overlay) return;
  overlay.dataset.selectedIds = JSON.stringify(Array.from(ids));
  updateArticleCaseLinkStatus();
}

function updateArticleCaseLinkStatus() {
  const selected = articleCaseLinkSelectedIds();
  const status = document.getElementById('article-case-link-status');
  const saveBtn = document.getElementById('article-case-link-save-btn');
  if (status) status.textContent = selected.size ? `已选择 ${selected.size} 个案件` : '未选择案件';
  if (saveBtn) saveBtn.disabled = selected.size === 0 && !document.getElementById('article-case-link-modal-overlay')?.dataset.noteId;
}

async function loadArticleCaseLinkCases() {
  const input = document.getElementById('article-case-link-search');
  if (!input) return;
  const picker = ApexCasePicker.attach({ input, menu: document.getElementById('article-case-link-list'), inline: true, mode: 'multiple',
    selected: () => articleCaseLinkSelectedIds(),
    onSelect: (item, checked) => toggleArticleCaseLinkSelection(Number(item.id), checked) });
  picker.setValue([...articleCaseLinkSelectedIds()]);
  picker.close();
  await picker.open(true);
}

function toggleArticleCaseLinkSelection(caseId, checked) {
  const selected = articleCaseLinkSelectedIds();
  if (checked) selected.add(Number(caseId));
  else selected.delete(Number(caseId));
  setArticleCaseLinkSelectedIds(selected);
}

async function saveArticleCaseLinks() {
  const overlay = document.getElementById('article-case-link-modal-overlay');
  const articleId = Number(overlay?.dataset.articleId || 0);
  const selected = Array.from(articleCaseLinkSelectedIds());
  const noteId = Number(overlay?.dataset.noteId || 0);
  if (noteId) {
    const button = document.getElementById('article-case-link-save-btn');
    button.disabled = true;
    try {
      await apiFetch(`/api/reading-note-links/${noteId}`, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({case_ids: selected})});
      closeArticleCaseLinkModal();
      showToast('笔记关联已保存');
    } catch (e) { showToast(e.message || '保存关联失败', 'warning'); }
    finally { button.disabled = false; }
    return;
  }
  if (!articleId || !selected.length) {
    showToast('请选择至少一个案件', 'warning');
    return;
  }
  const saveBtn = document.getElementById('article-case-link-save-btn');
  if (saveBtn) {
    saveBtn.disabled = true;
    saveBtn.textContent = '关联中...';
  }
  try {
    for (const caseId of selected) {
      const form = new FormData();
      form.append('added_from', 'manual');
      await apiFetch(`/api/case-research/cases/${caseId}/articles/${articleId}`, { method: 'POST', body: form });
    }
    closeArticleCaseLinkModal();
    showToast(`已关联到 ${selected.length} 个案件`);
    if (researchState.activeCaseId && selected.includes(Number(researchState.activeCaseId))) {
      await loadCaseResearchDetail(researchState.activeCaseId);
      renderResearchProjectsPage();
    }
  } finally {
    if (saveBtn) {
      saveBtn.disabled = false;
      saveBtn.textContent = '确认关联';
    }
  }
}

async function addCurrentArticleToResearchProject() {
  if (!researchState.activeCaseId || !researchState.activeProjectId) return;
  const articleId = state.currentArticle?.id || currentArticleId;
  if (!articleId) {
    showToast('请先打开或选中一篇文章', 'warning');
    return;
  }
  const form = new FormData();
  form.append('added_from', 'manual');
  await apiFetch(`/api/case-research/cases/${researchState.activeCaseId}/articles/${articleId}`, { method: 'POST', body: form });
  await loadCaseResearchDetail(researchState.activeCaseId);
  renderResearchProjectsPage();
}

async function removeResearchArticle(projectId, articleId) {
  await apiFetch(`/api/research-projects/${projectId}/articles/${articleId}`, { method: 'DELETE' });
  if (researchState.activeCaseId) await loadCaseResearchDetail(researchState.activeCaseId);
  else await loadResearchProjectDetail(projectId);
  renderResearchProjectsPage();
}

async function removeResearchArticleLinks(articleId, projectIds) {
  const ids=Array.isArray(projectIds)&&projectIds.length?projectIds:[researchState.activeProjectId];
  for(const projectId of ids)await apiFetch(`/api/research-projects/${Number(projectId)}/articles/${Number(articleId)}`, { method: 'DELETE' });
  if(researchState.activeCaseId)await loadCaseResearchDetail(researchState.activeCaseId);
  renderResearchProjectsPage();
}

async function sendResearchQuestion(projectId) {
  if (researchState.qaLoading) return;
  const input = document.getElementById('research-question-input');
  const question = input?.value.trim();
  if (!question) return;
  const main = researchRoot()?.querySelector('.research-main');
  const previousScrollTop = main?.scrollTop || 0;
  input.value = '';
  const form = new FormData();
  form.append('question', question);
  const selectedModel = document.getElementById('research-qa-model-select')?.value || getResearchQaModel();
  setResearchQaModel(selectedModel);
  form.append('model', selectedModel);
  researchState.qaLoading = true;
  researchState.qaLoadingStartedAt = Date.now();
  researchState.qaLoadingModel = selectedModel;
  updateResearchQaProgress();
  startResearchQaProgressTimer();
  try {
    const data = await apiFetch(`/api/research-projects/${projectId}/ask`, { method: 'POST', body: form });
    researchState.expandedQuestionIds.add(String(data.id || ''));
    if (researchState.activeCaseId) await loadCaseResearchDetail(researchState.activeCaseId);
    else await loadResearchProjectDetail(projectId);
    renderResearchProjectsPage();
    requestAnimationFrame(() => {
      const refreshedMain = researchRoot()?.querySelector('.research-main');
      if (refreshedMain) refreshedMain.scrollTop = previousScrollTop;
    });
  } catch (error) {
    if (input) input.value = question;
    showToast(error?.message || '案件资料问答生成失败', 'error');
  } finally {
    stopResearchQaProgressTimer();
    researchState.qaLoading = false;
    researchState.qaLoadingStartedAt = 0;
    researchState.qaLoadingModel = '';
    updateResearchQaProgress();
  }
}

let researchQaProgressTimer = null;

function startResearchQaProgressTimer() {
  stopResearchQaProgressTimer();
  researchQaProgressTimer = window.setInterval(updateResearchQaProgress, 1000);
}

function stopResearchQaProgressTimer() {
  if (researchQaProgressTimer) window.clearInterval(researchQaProgressTimer);
  researchQaProgressTimer = null;
}

function updateResearchQaProgress() {
  const progress = document.getElementById('research-qa-progress');
  const sendButton = document.getElementById('research-qa-send-btn');
  if (sendButton) {
    sendButton.disabled = researchState.qaLoading || !researchState.articles.length;
    sendButton.textContent = researchState.qaLoading ? '生成中…' : '发送问题';
    sendButton.title = researchState.qaLoading ? '正在生成回答' : (researchState.articles.length ? '' : '请先关联案件文章');
  }
  if (!progress) return;
  progress.hidden = !researchState.qaLoading;
  if (!researchState.qaLoading) return;
  const elapsed = Math.max(0, Math.floor((Date.now() - researchState.qaLoadingStartedAt) / 1000));
  const phase = elapsed < 4 ? '正在检索案件关联文章' : elapsed < 12 ? '正在核对相关原文与引用' : '正在组织并生成回答';
  const label = getAskModelLabel(researchState.qaLoadingModel);
  progress.innerHTML = `<span class="research-qa-progress-spinner" aria-hidden="true"></span><div><strong>${escapeHtml(phase)}</strong><small>${escapeHtml(label)} · 已用时 ${elapsed} 秒，请保持当前页面打开</small></div>`;
}

async function generateResearchMemo(projectId) {
  const question = prompt('备忘录检索问题', researchState.activeProject?.issues || researchState.activeProject?.name || '');
  if (question === null) return;
  const data = await apiFetch(`/api/research-projects/${projectId}/memo/generate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question })
  });
  if (researchState.activeCaseId) await loadCaseResearchDetail(researchState.activeCaseId);
  else await loadResearchProjectDetail(projectId);
  renderResearchProjectsPage();
  renderResearchMemoPreview(data);
}

async function openResearchMemo(memoId) {
  const data = await apiFetch(`/api/research-memos/${memoId}`);
  renderResearchMemoPreview(data);
}

function renderResearchMemoPreview(memo) {
  const el = document.getElementById('research-memo-preview');
  if (!el) return;
  el.innerHTML = `
    <div class="research-memo-preview-head">
      <strong>${escapeHtml(memo.title)}</strong>
      <div>
        <button onclick="copyTextToClipboard(decodeURIComponent('${encodeURIComponent(memo.markdown || '')}'))">复制</button>
        <a href="/api/research-memos/${memo.id}/download.md" target="_blank">Markdown</a>
        <a href="/api/research-memos/${memo.id}/download.docx" target="_blank">Word</a>
      </div>
    </div>
    <pre>${escapeHtml(memo.markdown || '')}</pre>`;
}

async function copyTextToClipboard(text) {
  await navigator.clipboard.writeText(text || '');
  showToast('已复制');
}

function renderResearchQaModule(project) {
  const filtered = filterResearchQuestions(researchState.questions, researchState.qaQuery).slice().reverse();
  const hasArticles = researchState.articles.length > 0;
  return `
    <div class="research-panel-head research-qa-head">
      <div>
        <span class="research-panel-eyebrow">AI RESEARCH</span>
        <h3>案件资料问答</h3>
        <small>${researchState.questions.length} 条记录${researchState.qaQuery ? ` · 匹配 ${filtered.length} 条` : ''}</small>
      </div>
      <div class="research-qa-export-actions">
        <button type="button" onclick="exportAllResearchQuestions(${project.id}, 'md', this)" ${researchState.questions.length ? '' : 'disabled'}>全部导出 MD</button>
        <button type="button" onclick="openResearchWordExportModal('all', ${project.id}, this)" ${researchState.questions.length ? '' : 'disabled'}>全部导出 Word</button>
      </div>
    </div>
    <div class="research-ask-box research-ask-box-upgraded">
      <textarea id="research-question-input" placeholder="围绕本案资料提问，例如：本案建设工程价款优先受偿权的风险点是什么？"></textarea>
      <div class="research-ask-actions">
        <div class="research-ask-meta">
          <span>${hasArticles ? `调用知识库 AI增强 · 基于全部 ${researchState.articles.length} 篇关联文章` : '请先关联文章后再提问'}</span>
          ${renderResearchQaModelSelect()}
        </div>
        <button id="research-qa-send-btn" onclick="sendResearchQuestion(${project.id})" ${(hasArticles && !researchState.qaLoading) ? '' : `disabled title="${hasArticles ? '正在生成回答' : '请先关联案件文章'}"`}>${researchState.qaLoading ? '生成中…' : '发送问题'}</button>
      </div>
    </div>
    <div id="research-qa-progress" class="research-qa-progress" ${researchState.qaLoading ? '' : 'hidden'}></div>
    <div class="research-qa-records-head">
      <strong>问答记录</strong>
      ${renderQaSearch()}
    </div>
    <div class="research-question-list research-question-list-upgraded">
      ${filtered.map(q => renderResearchQuestionItem(q)).join('') || `<div class="research-empty">${researchState.qaQuery ? '未找到匹配的问答记录' : '暂无案件问答记录'}</div>`}
    </div>`;
}

function renderResearchQaModelSelect() {
  const selected = getResearchQaModel();
  return `
    <label class="research-model-select">
      <span>模型</span>
      <select id="research-qa-model-select" onchange="setResearchQaModel(this.value)">
        ${CASE_RESEARCH_QA_MODELS.map(([value, label]) => `<option value="${escapeAttr(value)}" ${value === selected ? 'selected' : ''}>${escapeHtml(label)}</option>`).join('')}
      </select>
    </label>`;
}

function renderQaSearch() {
  const value = researchState.qaQuery || '';
  return `
    <div class="research-qa-search">
      <svg width="14" height="14" viewBox="0 0 16 16"><circle cx="6.5" cy="6.5" r="5" stroke="currentColor" stroke-width="1.5" fill="none"/><path d="M10.5 10.5L14 14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>
      <input id="research-qa-search-input" type="search" value="${escapeAttr(value)}" placeholder="检索问题、答案或引用文章" oninput="setResearchQaSearch(this.value)">
      ${value ? `<button type="button" onclick="setResearchQaSearch('')">清除</button>` : ''}
    </div>`;
}

function setResearchQaSearch(value) {
  researchState.qaQuery = value || '';
  renderResearchProjectsPage();
  setTimeout(() => {
    const input = document.getElementById('research-qa-search-input');
    if (!input) return;
    input.focus();
    const pos = String(value || '').length;
    try { input.setSelectionRange(pos, pos); } catch (e) {}
  }, 0);
}

function filterResearchQuestions(questions, query) {
  const needle = String(query || '').trim().toLowerCase();
  if (!needle) return questions || [];
  return (questions || []).filter(q => {
    const cited = (q.cited_sources || []).map(cs => `${cs.title || ''} ${cs.quote || ''} ${cs.excerpt || ''}`).join(' ');
    const haystack = [q.question || '', sanitizeResearchAnswer(q.answer || ''), q.created_at || '', getAskModelLabel(q.model), cited].join(' ').toLowerCase();
    return haystack.includes(needle);
  });
}

function sanitizeResearchAnswer(value) {
  return String(value || '')
    .replace(/\[REF:[^\]]+\]/g, '')
    .replace(/\[\/REF\]/g, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

function renderResearchQuestionItem(q) {
  const id = q.id || q.created_at || q.question;
  const expanded = researchState.expandedQuestionIds.has(String(id));
  const cited = q.cited_sources || [];
  const answerText = sanitizeResearchAnswer(q.answer || '');
  const modelLabel = getAskModelLabel(q.model);
  return `
    <article class="research-qa-card ${expanded ? 'expanded' : ''}">
      <button class="research-qa-card-head" onclick="toggleResearchQuestion('${escapeAttr(id)}')">
        <div>
          <strong>${escapeHtml(q.question || '未命名问题')}</strong>
          <small>${escapeHtml(formatDate(q.created_at || ''))}${modelLabel ? ` · ${escapeHtml(modelLabel)}` : ''}</small>
        </div>
        <span>${expanded ? '收起' : '展开'}</span>
      </button>
      <div class="research-qa-card-export-actions">
        <button type="button" onclick="event.stopPropagation();exportResearchQuestion(${Number(q.id) || 0}, 'md', this)" ${q.id ? '' : 'disabled'}>导出 MD</button>
        <button type="button" onclick="event.stopPropagation();openResearchWordExportModal('single', ${Number(q.id) || 0}, this)" ${q.id ? '' : 'disabled'}>导出 Word</button>
      </div>
      ${expanded ? `
        <div class="research-qa-card-body">
          <div class="research-a">${renderAskMarkdown(answerText)}</div>
          ${q.reasoning ? `
            <details class="research-qa-reasoning">
              <summary>查看生成思考过程</summary>
              <div>${escapeHtml(q.reasoning).replace(/\n/g, '<br>')}</div>
            </details>` : ''}
          ${cited.length ? `<div class="research-cites">${cited.map((cs, citationIndex) => `
            <button onclick="event.stopPropagation();openResearchCitation('${escapeAttr(id)}', ${citationIndex})">《${escapeHtml(cs.title)}》${cs.paragraph_index ? `第${cs.paragraph_index}段` : ''}</button>
          `).join('')}</div>` : ''}
        </div>
      ` : `
        <p class="research-qa-card-preview">${escapeHtml(truncate(stripHtml(answerText), 120) || '暂无回答内容')}</p>
      `}
    </article>`;
}

function openResearchCitation(questionId, citationIndex) {
  const question = (researchState.questions || []).find(item => String(item.id || item.created_at || item.question) === String(questionId));
  const citation = question?.cited_sources?.[Number(citationIndex)];
  const articleId = Number(citation?.article_id || citation?.id || 0);
  if (!articleId) {
    showToast('未找到引用文章', 'error');
    return;
  }
  state.pendingScrollOffset = null;
  state.pendingCitationQuote = null;
  state.pendingHighlight = null;
  const charStart = Number(citation?.char_start);
  const quote = citation?.quote || citation?.excerpt || '';
  if (citation?.char_start !== null && citation?.char_start !== undefined && Number.isFinite(charStart)) {
    state.pendingScrollOffset = charStart;
    state.pendingCitationQuote = quote || null;
  } else if (quote.trim()) {
    state.pendingHighlight = quote.trim();
  }
  openArticleInTab(articleId, citation?.title || '文章详情');
}

function stripHtml(value) {
  const tmp = document.createElement('div');
  tmp.innerHTML = value || '';
  return tmp.textContent || tmp.innerText || value || '';
}

function toggleResearchQuestion(id) {
  id = String(id || '');
  if (researchState.expandedQuestionIds.has(id)) researchState.expandedQuestionIds.delete(id);
  else researchState.expandedQuestionIds.add(id);
  renderResearchProjectsPage();
}

async function readExportBlob(response, format) {
  if (format !== 'md') return response.blob();
  // 按 UTF-8 解码后写入 BOM，并使用通用二进制 MIME；避免部分浏览器/编辑器把中文 Markdown 当作本地编码。
  const bytes = await response.arrayBuffer();
  const text = new TextDecoder('utf-8').decode(bytes).replace(/^\uFEFF/, '');
  return ApexDownloads.rememberBlob(response,new Blob(['\uFEFF', text], { type: 'application/octet-stream' }));
}

async function downloadResearchQaExport(url, format, buttonEl, fallbackName) {
  const originalText = buttonEl?.textContent || '';
  if (buttonEl) {
    buttonEl.disabled = true;
    buttonEl.textContent = '导出中…';
  }
  try {
    const response = await ApexDownloads.fetch(url, {}, {source:"AI增强 · 案件研究",category:"ai",case_id:Number(researchState.activeCaseId||0),purpose:"case"});
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.detail || `导出失败（${response.status}）`);
    }
    const blob = await readExportBlob(response, format);
    const disposition = response.headers.get('Content-Disposition') || '';
    const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
    const filename = utf8Match ? decodeURIComponent(utf8Match[1]) : `${fallbackName}.${format}`;
    const objectUrl = ApexDownloads.objectURL(blob);
    const link = document.createElement('a');
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(objectUrl);
    recordApexDownload(filename, 'ai', 'AI 增强 · 研究问答');
    showToast(`已导出${format === 'docx' ? ' Word' : ' Markdown'} 文件`, 'success');
  } catch (error) {
    showToast(error.message || '导出失败', 'error');
  } finally {
    if (buttonEl) {
      buttonEl.disabled = false;
      buttonEl.textContent = originalText;
    }
  }
}

function exportResearchQuestion(questionId, format, buttonEl, layout = 'legal_standard') {
  if (!questionId) {
    showToast('未找到该问答记录', 'error');
    return;
  }
  return downloadResearchQaExport(
    `/api/research-project-questions/${questionId}/export?format=${encodeURIComponent(format)}${format === 'docx' ? `&layout=${encodeURIComponent(layout)}` : ''}`,
    format,
    buttonEl,
    '案件资料问答'
  );
}

function exportAllResearchQuestions(projectId, format, buttonEl, layout = 'legal_standard') {
  if (!projectId) {
    showToast('请先选择案件', 'error');
    return;
  }
  return downloadResearchQaExport(
    `/api/research-projects/${projectId}/questions/export?format=${encodeURIComponent(format)}${format === 'docx' ? `&layout=${encodeURIComponent(layout)}` : ''}`,
    format,
    buttonEl,
    '全部案件资料问答'
  );
}

function timelineQueryByType(type) {
  return type === 'ledger' ? researchState.ledgerQuery : researchState.memoEntryQuery;
}

function renderTimelineSearch(type) {
  const label = type === 'ledger' ? '台账' : '备忘录';
  const value = timelineQueryByType(type);
  return `
    <div class="research-timeline-search">
      <svg width="14" height="14" viewBox="0 0 16 16"><circle cx="6.5" cy="6.5" r="5" stroke="currentColor" stroke-width="1.5" fill="none"/><path d="M10.5 10.5L14 14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>
      <input id="research-timeline-search-${type}" type="search" value="${escapeAttr(value)}" placeholder="检索${label}标题、内容或日期" oninput="setCaseTimelineSearch('${type}', this.value)">
      <button id="research-timeline-clear-${type}" type="button" onclick="setCaseTimelineSearch('${type}', '')"${value ? '' : ' hidden'}>清除</button>
    </div>`;
}

function setCaseTimelineSearch(type, value) {
  const query = String(value || '');
  const items = type === 'ledger' ? researchState.ledgers : researchState.memoEntries;
  if (type === 'ledger') researchState.ledgerQuery = query;
  else researchState.memoEntryQuery = query;

  // Keep the search input mounted while an IME is composing Chinese text. Re-rendering
  // the whole research page on every input event interrupts composition and leaves the
  // unfinished pinyin in the field.
  const results = document.getElementById(`research-timeline-results-${type}`);
  if (results) {
    results.innerHTML = renderCaseTimeline(filterCaseTimelineItems(items, query), type, items.length);
  }

  const clearButton = document.getElementById(`research-timeline-clear-${type}`);
  if (clearButton) clearButton.hidden = !query;

  const input = document.getElementById(`research-timeline-search-${type}`);
  if (input && input.value !== query) input.value = query;
  if (input && document.activeElement !== input) {
    input.focus();
    const pos = query.length;
    try { input.setSelectionRange(pos, pos); } catch (e) {}
  }
}

function exportCaseTimeline(type) {
  const caseId = researchState.activeCaseId;
  if (!caseId) {
    showToast('请先选择案件', 'error');
    return;
  }
  const endpoint = type === 'ledger' ? 'ledgers' : 'memo-entries';
  ApexDownloads.downloadURL(`/api/case-research/cases/${caseId}/${endpoint}/export`,'',{category:'ai',source:'案件研究'});
}

function filterCaseTimelineItems(items, query) {
  const needle = String(query || '').trim().toLowerCase();
  if (!needle) return items || [];
  return (items || []).filter(item => {
    const haystack = [
      item.title || '',
      item.content || '',
      item.happened_at || '',
      item.created_at || '',
      item.updated_at || '',
    ].join(' ').toLowerCase();
    return haystack.includes(needle);
  });
}

function renderCaseTimeline(items, type, totalCount = null) {
  const label = type === 'ledger' ? '台账' : '备忘录';
  const total = totalCount === null ? (items || []).length : totalCount;
  if (!items || !items.length) {
    return `<div class="research-empty">${total ? `未找到匹配的案件${label}` : `暂无案件${label}`}</div>`;
  }
  return `
    <div class="research-timeline">
      ${items.map(item => `
        <div class="research-timeline-item">
          <div class="research-timeline-dot"></div>
          <div class="research-timeline-body" onclick="openCaseTimelineView('${type}', ${item.id})">
            <div class="research-timeline-head">
              <strong>${item.series_case_label?`[${escapeHtml(item.series_case_label)}] `:''}${escapeHtml(item.title || `未命名${label}`)}</strong>
              <small>${escapeHtml(formatDate(item.happened_at || item.created_at))}</small>
            </div>
            <p>${escapeHtml(truncate(stripHtml(item.content || ''), 180))}</p>
            <div class="research-timeline-actions">
              <button onclick="event.stopPropagation();openCaseTimelineView('${type}', ${item.id})">查看</button>
              <button onclick="event.stopPropagation();syncResearchRecordTodo('${type}', ${item.id}, this)">同步到待办</button>
              <button onclick="event.stopPropagation();editCaseTimelineEntry('${type}', ${item.id})">修改</button>
              <button onclick="event.stopPropagation();openCaseTimelineDeleteConfirm('${type}', ${item.id})">删除</button>
            </div>
          </div>
        </div>
      `).join('')}
    </div>`;
}

async function syncResearchRecordTodo(type, id, button) {
  const caseId = Number(researchState.activeCaseId || 0);
  if (!caseId || button.disabled) return;
  button.disabled = true;
  const original = button.textContent;
  button.textContent = '正在同步…';
  try {
    const result = await apiFetch(`/api/case-manager/cases/${caseId}/records/${type}/${id}/todo`, {method:'POST'});
    showToast(result.completed ? '该记录对应的待办已完成' : result.existing ? '该记录已同步到待办' : result.fallback ? '已同步到待办，标题取自记录，请按需修改' : '已同步到待办');
  } catch (error) { showToast(error.message || '同步失败，请重试', 'warning'); }
  finally { button.disabled = false; button.textContent = original; }
}

function timelineItemsByType(type) {
  return type === 'ledger' ? researchState.ledgers : researchState.memoEntries;
}

function caseTimelineLabel(type) {
  return type === 'ledger' ? '案件台账' : '案件备忘录';
}

function ensureCaseTimelineModal() {
  let overlay = document.getElementById('case-timeline-modal-overlay');
  if (overlay) return overlay;
  overlay = document.createElement('div');
  overlay.id = 'case-timeline-modal-overlay';
  overlay.className = 'case-timeline-modal-overlay';
  overlay.onclick = (event) => {
    if (event.target === overlay) closeCaseTimelineModal();
  };
  overlay.innerHTML = `
    <section class="case-timeline-modal" role="dialog" aria-modal="true" aria-labelledby="case-timeline-modal-title">
      <header class="case-timeline-modal-header">
        <div>
          <span id="case-timeline-modal-kicker">案件记录</span>
          <h2 id="case-timeline-modal-title">案件记录</h2>
          <p id="case-timeline-modal-subtitle"></p>
        </div>
        <button class="case-timeline-icon-btn" type="button" onclick="closeCaseTimelineModal()" aria-label="关闭"><i class="apex-close-icon" aria-hidden="true"></i></button>
      </header>
      <div class="case-timeline-modal-body" id="case-timeline-modal-body"></div>
      <footer class="case-timeline-modal-footer" id="case-timeline-modal-footer"></footer>
    </section>`;
  document.body.appendChild(overlay);
  return overlay;
}

function closeCaseTimelineModal() {
  const overlay = document.getElementById('case-timeline-modal-overlay');
  if (overlay) overlay.classList.remove('open');
}

function fillCaseTimelineModal({ kicker, title, subtitle, body, footer, tone = '' }) {
  const overlay = ensureCaseTimelineModal();
  overlay.querySelector('#case-timeline-modal-kicker').textContent = kicker || '案件记录';
  overlay.querySelector('#case-timeline-modal-title').textContent = title || '案件记录';
  overlay.querySelector('#case-timeline-modal-subtitle').textContent = subtitle || '';
  overlay.querySelector('#case-timeline-modal-body').innerHTML = body || '';
  overlay.querySelector('#case-timeline-modal-footer').innerHTML = footer || '';
  window.ApexCaseRecordEditor?.mount(document.getElementById('case-timeline-content-input'), {titleInput:document.getElementById('case-timeline-title-input'), key:`research-${researchState.activeProjectId}`});
  overlay.querySelector('.case-timeline-modal').dataset.tone = tone;
  overlay.classList.add('open');
}

function caseTimelineFormHtml(type, item = null) {
  const label = caseTimelineLabel(type);
  const today = new Date().toISOString().slice(0, 10);
  const title = item?.title || '';
  const happenedAt = (item?.happened_at || today).slice(0, 10);
  const content = item?.content || '';
  return `
    <div class="case-timeline-form">
      <label>
        <span>${label}标题</span>
        <input id="case-timeline-title-input" type="text" value="${escapeAttr(title)}" placeholder="例如：立案材料核对、庭前沟通要点">
      </label>
      <label>
        <span>记录日期</span>
        <input id="case-timeline-date-input" type="date" value="${escapeAttr(happenedAt)}">
      </label>
      <div class="case-timeline-form-wide">
        <span>内容</span>
        <textarea id="case-timeline-content-input" placeholder="记录事实进展、沟通结论、待办事项、风险判断或下一步安排。">${escapeHtml(content)}</textarea>
      </div>
    </div>`;
}

function readCaseTimelineForm() {
  const title = document.getElementById('case-timeline-title-input')?.value.trim() || '';
  const happened_at = document.getElementById('case-timeline-date-input')?.value.trim() || '';
  const content = document.getElementById('case-timeline-content-input')?.value.trim() || '';
  if (!content || (!(window.ApexCaseRecordEditor?.text?.(content) ?? content).trim() && !/<img\b/i.test(content))) {
    showToast('请填写记录内容', 'warning');
    document.getElementById('case-timeline-content-input')?.focus();
    return null;
  }
  return { title, happened_at, content };
}

function createCaseTimelineEntry(type) {
  const projectId = researchState.activeProjectId;
  if (!projectId) return;
  const label = caseTimelineLabel(type);
  fillCaseTimelineModal({
    kicker: '新增记录',
    title: `新增${label}`,
    subtitle: researchState.activeCase?.title || '',
    body: caseTimelineFormHtml(type),
    footer: `
      <button class="case-timeline-btn" type="button" onclick="closeCaseTimelineModal()">取消</button>
      <button class="case-timeline-btn primary" type="button" onclick="saveCaseTimelineEntry('${type}')">保存</button>
    `
  });
  setTimeout(() => document.getElementById('case-timeline-title-input')?.focus(), 0);
}

async function saveCaseTimelineEntry(type, id = null) {
  const projectId = researchState.activeProjectId;
  if (!projectId) return;
  const label = caseTimelineLabel(type);
  const payload = readCaseTimelineForm();
  if (!payload) return;
  const endpoint = type === 'ledger' ? 'ledgers' : 'memo-entries';
  if (!(await isServerReachable(2000)) && caseResearchOfflineReady) {
    const localId = id || makeTempId();
    enqueueCaseResearchTimelineOp({
      action: 'upsert',
      type,
      id: localId,
      project_id: projectId,
      payload,
      created_at: new Date().toISOString(),
    });
    renderResearchProjectsPage();
    closeCaseTimelineModal();
    showToast(`${label}已离线保存，联网后自动同步`);
    return;
  }
  const url = id
    ? `/api/case-research/${endpoint}/${id}`
    : `/api/case-research/projects/${projectId}/${endpoint}`;
  await apiFetch(url, {
    method: id ? 'PUT' : 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  });
  await loadCaseResearchDetail(researchState.activeCaseId);
  renderResearchProjectsPage();
  closeCaseTimelineModal();
  showToast(id ? `${label}已修改` : `${label}已保存`);
}

function editCaseTimelineEntry(type, id) {
  const items = timelineItemsByType(type);
  const item = items.find(x => x.id === id);
  if (!item) return;
  const label = caseTimelineLabel(type);
  fillCaseTimelineModal({
    kicker: '修改记录',
    title: `修改${label}`,
    subtitle: researchState.activeCase?.title || '',
    body: caseTimelineFormHtml(type, item),
    footer: `
      <button class="case-timeline-btn" type="button" onclick="closeCaseTimelineModal()">取消</button>
      <button class="case-timeline-btn primary" type="button" onclick="saveCaseTimelineEntry('${type}', ${id})">保存修改</button>
    `
  });
  setTimeout(() => document.getElementById('case-timeline-content-input')?.focus(), 0);
}

function openCaseTimelineView(type, id) {
  const items = timelineItemsByType(type);
  const item = items.find(x => x.id === id);
  if (!item) return;
  const label = caseTimelineLabel(type);
  fillCaseTimelineModal({
    kicker: label,
    title: item.title || `未命名${label.replace('案件', '')}`,
    subtitle: `${formatDate(item.happened_at || item.created_at)} · ${researchState.activeCase?.title || ''}`,
    body: `
      <article class="case-timeline-view">
        <div class="case-timeline-view-meta">
          <span>记录日期</span>
          <strong>${escapeHtml(formatDate(item.happened_at || item.created_at))}</strong>
        </div>
        <div class="case-timeline-view-content">${renderCaseRecordContent(item.content || '')}</div>
      </article>
    `,
    footer: `
      <button class="case-timeline-btn" type="button" onclick="closeCaseTimelineModal()">关闭</button>
      <button class="case-timeline-btn" type="button" onclick="editCaseTimelineEntry('${type}', ${id})">修改</button>
      <button class="case-timeline-btn danger" type="button" onclick="openCaseTimelineDeleteConfirm('${type}', ${id})">删除</button>
    `
  });
}

function openCaseTimelineDeleteConfirm(type, id) {
  const item = timelineItemsByType(type).find(x => x.id === id);
  if (!item) return;
  const label = caseTimelineLabel(type);
  fillCaseTimelineModal({
    kicker: '删除确认',
    title: `删除${label}`,
    subtitle: '删除后无法在页面中恢复。',
    tone: 'danger',
    body: `
      <div class="case-timeline-delete-box">
        <strong>${escapeHtml(item.title || `未命名${label.replace('案件', '')}`)}</strong>
        <p>${escapeHtml(truncate(stripHtml(item.content || ''), 160))}</p>
      </div>
    `,
    footer: `
      <button class="case-timeline-btn" type="button" onclick="closeCaseTimelineModal()">取消</button>
      <button class="case-timeline-btn danger" type="button" onclick="deleteCaseTimelineEntry('${type}', ${id})">确认删除</button>
    `
  });
}

async function deleteCaseTimelineEntry(type, id) {
  const label = caseTimelineLabel(type);
  const endpoint = type === 'ledger' ? `ledgers/${id}` : `memo-entries/${id}`;
  if (!(await isServerReachable(2000)) && caseResearchOfflineReady) {
    enqueueCaseResearchTimelineOp({
      action: 'delete',
      type,
      id,
      project_id: researchState.activeProjectId,
      payload: {},
    });
    renderResearchProjectsPage();
    closeCaseTimelineModal();
    showToast(`${label}已离线删除，联网后自动同步`);
    return;
  }
  await apiFetch(`/api/case-research/${endpoint}`, { method: 'DELETE' });
  await loadCaseResearchDetail(researchState.activeCaseId);
  renderResearchProjectsPage();
  closeCaseTimelineModal();
  showToast(`${label}已删除`);
}

async function runAuthorityWatch(taskId) {
  showToast('正在检查权威来源...');
  await apiFetch(`/api/authority-watch/tasks/${taskId}/run`, { method: 'POST' });
  await loadAuthorityWatch();
  renderResearchProjectsPage();
}

async function runAllAuthorityWatch() {
  for (const t of researchState.watchTasks) {
    await apiFetch(`/api/authority-watch/tasks/${t.id}/run`, { method: 'POST' });
  }
  await loadAuthorityWatch();
  renderResearchProjectsPage();
  showToast('权威来源检查完成');
}

async function importWatchResult(resultId) {
  await apiFetch(`/api/authority-watch/results/${resultId}/import`, { method: 'POST' });
  await loadAuthorityWatch();
  renderResearchProjectsPage();
  showToast('已入库');
}

async function addWatchResultToProject(resultId, projectId) {
  const form = new FormData();
  form.append('project_id', projectId);
  await apiFetch(`/api/authority-watch/results/${resultId}/add-to-project`, { method: 'POST', body: form });
  if (researchState.activeCaseId) await loadCaseResearchDetail(researchState.activeCaseId);
  else await loadResearchProjectDetail(projectId);
  await loadAuthorityWatch();
  renderResearchProjectsPage();
  showToast('已入库并关联案件');
}

async function addWatchResultToCase(resultId, caseId) {
  await loadCaseResearchDetail(caseId);
  if (!researchState.activeProjectId) return;
  const form = new FormData();
  form.append('project_id', researchState.activeProjectId);
  await apiFetch(`/api/authority-watch/results/${resultId}/add-to-project`, { method: 'POST', body: form });
  await loadCaseResearchDetail(caseId);
  await loadAuthorityWatch();
  renderResearchProjectsPage();
  showToast('已入库并关联案件');
}
