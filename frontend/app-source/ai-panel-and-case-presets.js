
// ── 打开 / 关闭面板 ───────────────────────────

function updateAskPanelAccessibility() {
  const panel = document.getElementById('ask-panel');
  if (!panel) return;
  const tabbed = panel.classList.contains('ask-tabbed');
  const open = panel.classList.contains('open');
  syncAskAccountBalance();
  panel.setAttribute('role', tabbed ? 'region' : 'dialog');
  if (tabbed) panel.removeAttribute('aria-modal');
  else panel.setAttribute('aria-modal', 'true');
  if (open) panel.removeAttribute('aria-hidden');
  else panel.setAttribute('aria-hidden', 'true');
}

/**
 * 更新面板顶部的上下文提示条（文章模式/标签模式/全库模式）
 */
function _updateAskContextBar() {
  const bar = document.getElementById('ask-article-context-bar');
  const prefixEl = document.getElementById('ask-article-context-prefix');
  const titleEl  = document.getElementById('ask-article-context-title');
  const suffixEl = document.getElementById('ask-article-context-suffix');
  if (!bar) return;

  bar.dataset.active = 'true';
  if (askContext?.type === 'combined') {
    bar.style.display = 'flex';
    if (prefixEl) prefixEl.textContent = askContext.kinds?.length > 1 ? '同时基于' : '基于';
    if (titleEl) titleEl.textContent = askCombinedSummary(askContext);
    if (suffixEl) suffixEl.textContent = '回答';
  } else if (askContext?.type === 'fada') {
    bar.style.display = 'flex';
    if (prefixEl) prefixEl.textContent = '仅基于法答网「';
    if (titleEl) titleEl.textContent = askContext.title || '全部答问';
    if (suffixEl) suffixEl.textContent = '」回答';
  } else if (askContext && askContext.type === 'article') {
    bar.style.display = 'flex';
    if (prefixEl) prefixEl.textContent = '仅基于文章《';
    if (titleEl)  titleEl.textContent  = askContext.title;
    if (suffixEl) suffixEl.textContent = '》回答';
  } else if (askContext && askContext.type === 'tag') {
    bar.style.display = 'flex';
    if (prefixEl) prefixEl.textContent = '仅基于标签「';
    if (titleEl)  titleEl.textContent  = askContext.tag;
    if (suffixEl) suffixEl.textContent = '」下的文章回答';
  } else if (askContext && askContext.type === 'category') {
    bar.style.display = 'flex';
    if (prefixEl) prefixEl.textContent = '仅基于目录「';
    if (titleEl)  titleEl.textContent  = askContext.catName;
    if (suffixEl) suffixEl.textContent = '」下的文章回答';
  } else if (askContext && askContext.type === 'domain') {
    bar.style.display = 'flex';
    if (prefixEl) prefixEl.textContent = '仅基于领域「';
    if (titleEl)  titleEl.textContent  = askContext.domain;
    if (suffixEl) suffixEl.textContent = '」下的文章回答';
  } else if (askContext && askContext.type === 'author') {
    bar.style.display = 'flex';
    if (prefixEl) prefixEl.textContent = '仅基于作者「';
    if (titleEl)  titleEl.textContent  = askContext.author;
    if (suffixEl) suffixEl.textContent = '」的文章回答';
  } else if (askContext && askContext.type === 'section') {
    bar.style.display = 'flex';
    if (prefixEl) prefixEl.textContent = '基于';
    if (titleEl)  titleEl.textContent  = '知识库（全库）';
    if (suffixEl) suffixEl.textContent = '回答';
  } else if (askContext && askContext.type === 'results') {
    bar.style.display = 'flex';
    if (prefixEl) prefixEl.textContent = '仅基于「';
    if (titleEl)  titleEl.textContent  = askContext.title || '当前结果';
    if (suffixEl) suffixEl.textContent = `」中的 ${askContext.ids?.length || 0} 篇文章回答`;
  } else if (askContext && askContext.type === 'case_files') {
    bar.style.display = 'flex';
    if (prefixEl) prefixEl.textContent = '基于案件文件「';
    if (titleEl) titleEl.textContent = `${askContext.caseTitle || '当前案件'} · ${askCaseScopeLabel(askContext) || `${Number(askContext.files?.length || 0)} 个文件`}`;
    if (suffixEl) suffixEl.textContent = `」回答${askContext.includeAuthoritative ? ' + 权威法律来源' : ''}${askContext.includePublicWeb ? ' + 一般互联网' : ''}`;
  } else if (askContext && askContext.type === 'local_attachments') {
    bar.style.display = 'flex';
    if (prefixEl) prefixEl.textContent = '以所选本地文件为基础「';
    if (titleEl) titleEl.textContent = `${Number(askContext.files?.length || 0)} 个文件`;
    if (suffixEl) suffixEl.textContent = '」回答';
  } else {
    bar.dataset.active = 'false';
    bar.style.display = 'none';
  }
}

const CASE_HUB_QUESTIONS = {
  'kb-views': {
    group: 'views', title: '知识库观点', sources: '知识库 · 案件文件', kinds: ['knowledge', 'files'],
    requiredKinds: ['knowledge'],
    question: '检索与本案争议焦点相关的知识库文章，归纳正反双方观点并形成报告。',
  },
  'fada-views': {
    group: 'views', title: '法答网观点', sources: '法答网 · 案件文件', kinds: ['fada', 'files'],
    requiredKinds: ['fada'],
    question: '检索与本案争议焦点相关的法答网精选问答，归纳正反双方观点并形成报告。',
  },
  'compare-views': {
    group: 'views', title: '对照两库观点', sources: '知识库 · 法答网 · 案件文件', kinds: ['knowledge', 'fada', 'files'],
    requiredKinds: ['knowledge', 'fada'],
    question: '检索与本案争议焦点相关的知识库文章及法答网精选问答，归纳正反双方观点，列明分歧及其依据。',
  },
  'public-cases': {
    group: 'cases', title: '检索支持类案', sources: '公开案例 · 知识库 · 法答网 · 案件文件',
    kinds: ['knowledge', 'fada', 'files', 'publicweb'], requiredKinds: ['publicweb'], caseSide: true,
    question: '基于互联网检索支持原告观点的类案，并形成案例检索报告。注明能够核验的案号、争点和裁判理由。',
  },
  'database-cases': {
    group: 'cases', title: '联合检索类案', sources: '公开案例 · 专业案例库（需勾选） · 知识库 · 法答网 · 案件文件',
    kinds: ['knowledge', 'fada', 'files', 'publicweb'], requiredKinds: ['publicweb'], caseSide: true, keepMcp: true,
    question: '基于互联网及已勾选的专业法律数据库，检索支持原告观点的类案，按争点对照案例，并注明各条结论的出处。',
  },
  'adverse-cases': {
    group: 'cases', title: '排查不利类案', sources: '公开案例 · 知识库 · 法答网 · 案件文件',
    kinds: ['knowledge', 'fada', 'files', 'publicweb'], requiredKinds: ['publicweb'], caseSide: true,
    question: '检索不利于原告观点的公开类案，说明不利理由、与本案的事实差异以及可补强的证据。',
  },
  'issue-evidence': {
    group: 'preparation', title: '列出争点与证据缺口', sources: '案件文件', kinds: ['files'],
    question: '仅依据本案材料列出争议焦点、双方主张、现有证据与对应出处，并标注仍待核实或补充的材料。',
  },
  'research-brief': {
    group: 'preparation', title: '生成争点研究提纲', sources: '知识库 · 法答网 · 公开案例 · 案件文件',
    kinds: ['knowledge', 'fada', 'files', 'publicweb'], requiredKinds: ['knowledge', 'fada', 'publicweb'], caseSide: true,
    question: '结合案件材料、知识库及法答网梳理核心争点，并检索支持原告观点的公开类案。按争点列明现有证据、法律依据、裁判要点及待核实事项。',
  },
  'knowledge-pack': {
    group: 'preparation', title: '导出研究知识包', sources: '知识库 · 法答网 · 案件文件',
    kinds: ['knowledge', 'fada', 'files'], exportPack: true,
    question: '从所选来源检索与本案争议相关的内容，将文章或问答原文导出为知识包。',
  },
};
const CASE_HUB_QUESTION_GROUPS = {views: '观点梳理', cases: '类案检索', preparation: '研究与导出'};
const CASE_HUB_SIDE_PATTERN = /(支持|不利于)(原告|被告)观点/;
let askCaseHubVisionCheck = null;

function openCaseHubKnowledge(caseId, caseTitle, scope, timelinePaths) {
  const returnTabId = tabState.activeTabId;
  if (scope === 'case_articles' || scope === 'knowledge_only') {
    askLocalSourceMemory = null;
    askContext = {type: 'combined', kinds: ['knowledge'], kb: scope === 'case_articles' ? {type: 'case_articles', caseId} : null};
  } else {
    const paths = Array.isArray(timelinePaths) ? [...new Set(timelinePaths.filter(path => typeof path === 'string' && path && path !== '__CASE_ROOT__'))] : [];
    askContext = {type:'combined', kinds:['knowledge','files'], caseHub:true, mcpSources:[],
      kb:null, fada:{ids:null,title:'全部答问'},
      files:{type:'case_files',caseId,caseTitle,wholeCase:!paths.length,...(paths.length ? {} : {caseReadMode:'smart'}),paths:paths.length ? paths : ['__CASE_ROOT__'],
        files:paths.map(path => ({path,name:path.replace(/\/$/, '').split(/[\\/]/).pop()}))}};
  }
  askSourceMode = 'local_only';
  openAskPanel();
  if (scope === 'knowledge_only') showToast('本次只检索知识库，未带入案件材料。可从「案件文件」手动添加。');
  const tab = currentAskWorkspaceTab();
  if (tab && tab.id !== returnTabId && tab.data?.returnTabId !== returnTabId) {
    tab.data = {...tab.data, returnTabId};
    saveTabsState();
  }
}
function renderCaseHubQuestions() {
  const box = document.getElementById('ask-case-hub-prompts');
  if (!box) return;
  box.hidden = !askContext?.caseHub;
  if (box.hidden) {
    closeCaseHubPresetPicker();
    return;
  }
  if (!box.firstElementChild) {
    box.innerHTML = `
      <button class="ask-research-trigger" type="button" data-case-hub-toggle aria-expanded="false"
              aria-controls="ask-case-hub-library" onclick="toggleCaseHubPresetPicker()" onkeydown="onCaseHubPresetKeydown(event)">
        <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3 3.5h10M3 8h10M3 12.5h6" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>
        预置问题
        <svg class="ask-research-chevron" width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="m3 7.5 3-3 3 3" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>
      </button>
      <div id="ask-case-hub-side" class="ask-research-side" role="group" aria-label="案例检索立场" hidden>
        <span aria-hidden="true">案例检索立场</span>
        <button type="button" aria-pressed="false" onclick="setCaseHubSide('原告')">原告</button>
        <button type="button" aria-pressed="false" onclick="setCaseHubSide('被告')">被告</button>
      </div>
      <div class="ask-research-current" id="ask-case-hub-current" hidden>
        <span id="ask-case-hub-current-label"></span>
        <button type="button" aria-label="取消使用此预置问题" onclick="clearCaseHubDraftPreset()"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>
      </div>
      <span id="ask-case-hub-provider-hint" class="ask-research-hint" role="status" hidden></span>`;
  }
  updateCaseHubDraftControls();
  updateCaseHubOcrControl();
}

function resetCaseHubVisionCheck() {
  askCaseHubVisionCheck?.controller?.abort();
  askCaseHubVisionCheck = null;
}

function updateCaseHubOcrControl() {
  const option = document.getElementById('ask-case-hub-ocr-option');
  const input = document.getElementById('ask-case-hub-ocr');
  if (!option || !input) return;
  const model = document.getElementById('ask-model-select')?.value || DEFAULT_AI_ASK_MODEL;
  const hasFiles = Boolean(askContext?.caseHub && askContext.files?.paths?.length && !askCaseReadMode(askContext.files));
  if (!hasFiles) {
    if (askCaseHubVisionCheck?.controller) resetCaseHubVisionCheck();
    option.hidden = input.disabled = true;
    input.checked = false;
    return;
  }
  const previous = askCaseHubVisionCheck;
  if (previous?.model !== model || (!previous.controller && Date.now() - previous.checkedAt >= ASK_MODEL_CATALOG_TTL)) {
    resetCaseHubVisionCheck();
    const check = {model, vision:null, checkedAt:0, controller:new AbortController()};
    askCaseHubVisionCheck = check;
    fetch(`/api/case-workflows/timeline-model-capability?model=${encodeURIComponent(model)}`, {
      cache:'no-store', signal:check.controller.signal,
    }).then(response => response.ok ? response.json() : null)
      .catch(() => null).then(result => {
        if (askCaseHubVisionCheck !== check) return;
        check.controller = null;
        check.checkedAt = Date.now();
        check.vision = typeof result?.vision === 'boolean' ? result.vision : null;
        updateCaseHubOcrControl();
      });
  }
  const fallback = askCaseHubVisionCheck.vision === false;
  option.hidden = input.disabled = !fallback;
  input.checked = fallback && Number(askContext.files.ocrConsentUntil || 0) > Date.now();
}

function toggleCaseHubPresetPicker() {
  if (document.getElementById('ask-case-hub-library')) return closeCaseHubPresetPicker();
  if (!askContext?.caseHub || askIsLoading) return;
  const chatArea = document.getElementById('ask-chat-area');
  if (!chatArea) return;
  const picker = document.createElement('section');
  picker.id = 'ask-case-hub-library';
  picker.className = 'ask-research-library';
  picker.setAttribute('aria-labelledby', 'ask-case-hub-library-title');
  picker.addEventListener('keydown', onCaseHubPresetKeydown);
  picker.dataset.previousScroll = String(chatArea.scrollTop);
  picker.innerHTML = `
    <header class="ask-research-head">
      <div><h3 id="ask-case-hub-library-title" tabindex="-1">本案研究 · 预置问题</h3><p>选一个问题填入输入框，发送前可以修改。</p></div>
      <button type="button" class="ask-research-close" aria-label="收起预置问题" onclick="closeCaseHubPresetPicker()"><i class="apex-close-icon" aria-hidden="true"></i></button>
    </header>
    <div class="ask-research-categories" role="group" aria-label="问题分类">
      ${Object.entries(CASE_HUB_QUESTION_GROUPS).map(([key, title]) => `
        <button type="button" data-case-hub-category="${key}" aria-pressed="false"
                onclick="showCaseHubPresetCategory('${key}')">${title}</button>`).join('')}
    </div>
    <div class="ask-research-grid" id="ask-case-hub-options" aria-label="待选问题"></div>
    <div id="ask-case-hub-ocr-option" hidden>
      <label class="ask-research-ocr">
        <input type="checkbox" id="ask-case-hub-ocr" disabled onchange="setCaseHubOcrConsent(this.checked)">
        <span>允许在 1 小时内将需要识别的扫描件发送至已配置的云端 OCR 服务</span>
      </label>
    </div>`;
  chatArea.appendChild(picker);
  updateCaseHubOcrControl();
  document.querySelector('[data-case-hub-toggle]')?.setAttribute('aria-expanded', 'true');
  showCaseHubPresetCategory(getActiveCaseHubQuestion()?.group || 'views');
  picker.scrollIntoView({block: 'nearest'});
  picker.querySelector('h3').focus({preventScroll: true});
}

function showCaseHubPresetCategory(group) {
  const picker = document.getElementById('ask-case-hub-library');
  if (!picker || !CASE_HUB_QUESTION_GROUPS[group]) return;
  picker.querySelectorAll('[data-case-hub-category]').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.caseHubCategory === group));
  });
  picker.querySelector('#ask-case-hub-options').innerHTML = Object.entries(CASE_HUB_QUESTIONS)
    .filter(([, preset]) => preset.group === group)
    .map(([id, preset]) => `
      <button class="ask-research-question" type="button" data-case-hub-preset="${id}" onclick="selectCaseHubQuestion('${id}')" title="${escapeHtml(preset.question)}">
        <strong>${preset.title}</strong><small>${preset.sources}</small>
      </button>`).join('');
}

function closeCaseHubPresetPicker() {
  const picker = document.getElementById('ask-case-hub-library');
  if (!picker) return;
  if (askCaseHubVisionCheck?.controller) resetCaseHubVisionCheck();
  const button = document.querySelector('[data-case-hub-toggle]');
  if (picker.contains(document.activeElement) && button?.getClientRects().length) button.focus({preventScroll: true});
  button?.setAttribute('aria-expanded', 'false');
  const chatArea = picker.parentElement;
  const previousScroll = Number(picker.dataset.previousScroll);
  picker.remove();
  chatArea.scrollTop = previousScroll;
}

function onCaseHubPresetKeydown(event) {
  if (event.key !== 'Escape' || !document.getElementById('ask-case-hub-library')) return;
  event.preventDefault();
  event.stopPropagation();
  closeCaseHubPresetPicker();
}

function getCaseHubDraftPreset(input) {
  if (!askContext?.caseHub || !input?.value.trim()) return null;
  if (input.dataset.caseHubCaseId !== String(askContext.files?.caseId)) return null;
  const id = input.dataset.caseHubPreset;
  return Object.hasOwn(CASE_HUB_QUESTIONS, id) ? CASE_HUB_QUESTIONS[id] : null;
}

function getActiveCaseHubQuestion(input = document.getElementById('ask-input')) {
  const preset = getCaseHubDraftPreset(input);
  if (!preset) return null;
  if (preset.exportPack) {
    const negated = /(?:不要|不用|无需|不必|不再|禁止|取消)[^。！？；，,\n]{0,16}导出为知识包/.test(input.value);
    return input.value.includes('导出为知识包') && !negated ? preset : null;
  }

  // Treat substantive changes as free text. The selected search sources stay in place.
  const normalize = text => text.replace(/[\s，。！？、；：,.!?;:]/g, '')
    .replace(CASE_HUB_SIDE_PATTERN, '$1原告观点');
  return normalize(input.value) === normalize(preset.question) ? preset : null;
}

function hasCaseHubCaseMcp() {
  return (askContext?.mcpSources || []).some(source => ['aluris', 'yuandian_case', 'pkulaw_case', 'qcc_case'].includes(source));
}

function getCaseHubPresetSourceIssue(input) {
  const preset = getActiveCaseHubQuestion(input);
  if (!preset) return '';
  const kinds = askContext.kinds || [];
  if (preset.exportPack && !kinds.includes('knowledge') && !kinds.includes('fada')) {
    return '导出知识包前，请在检索来源中勾选知识库或法答网';
  }
  const missing = (preset.requiredKinds || []).filter(kind => !kinds.includes(kind));
  if (missing.length) return `请在检索来源中勾选${missing.map(kind => ASK_COMBINED_LABELS[kind]).join('、')}`;
  if (preset.keepMcp && !hasCaseHubCaseMcp()) return '联合检索前，请在检索来源中勾选至少一个专业案例库';
  return '';
}

function caseHubPresetSide(input = document.getElementById('ask-input')) {
  if (!getCaseHubDraftPreset(input)?.caseSide) return null;
  const matches = [...input.value.matchAll(new RegExp(CASE_HUB_SIDE_PATTERN, 'g'))];
  return matches.length === 1 ? matches[0][2] : null;
}

function caseHubPresetStance(question) {
  const phrase = question.match(CASE_HUB_SIDE_PATTERN);
  if (!phrase) return '';
  const direction = phrase[1] === '支持' ? 'support' : 'adverse';
  const side = phrase[2] === '原告' ? 'plaintiff' : 'defendant';
  return `${direction}_${side}`;
}

function updateCaseHubDraftControls() {
  const box = document.getElementById('ask-case-hub-prompts');
  if (!box || box.hidden || !box.firstElementChild) return;
  const preset = getActiveCaseHubQuestion();
  const side = caseHubPresetSide();
  const trigger = box.querySelector('[data-case-hub-toggle]');
  const sideGroup = box.querySelector('#ask-case-hub-side');
  const current = box.querySelector('#ask-case-hub-current');
  const hint = box.querySelector('#ask-case-hub-provider-hint');
  trigger.disabled = askIsLoading;
  sideGroup.hidden = !side || (!askContext.kinds?.includes('publicweb') && !hasCaseHubCaseMcp());
  for (const button of sideGroup.querySelectorAll('button')) {
    button.setAttribute('aria-pressed', String(button.textContent === side));
  }
  current.hidden = !preset;
  const label = box.querySelector('#ask-case-hub-current-label');
  const labelText = preset?.exportPack ? '发送后下载知识包' : preset?.title || '';
  if (label.textContent !== labelText) label.textContent = labelText;
  const sourceIssue = getCaseHubPresetSourceIssue();
  hint.hidden = !sourceIssue;
  if (hint.textContent !== sourceIssue) hint.textContent = sourceIssue;
}

function clearCaseHubDraftPreset() {
  const input = document.getElementById('ask-input');
  if (!input) return;
  delete input.dataset.caseHubPreset;
  delete input.dataset.caseHubCaseId;
  saveAskDraft(input);
  input.focus({preventScroll: true});
}

function setCaseHubOcrConsent(enabled) {
  if (!askContext?.caseHub || !askContext.files?.paths?.length || askCaseReadMode(askContext.files) ||
      document.getElementById('ask-case-hub-ocr')?.disabled !== false) return;
  askContext.files.ocrConsentUntil = enabled ? Date.now() + 3600000 : 0;
  syncAskContextToActiveTab();
}

function setCaseHubSide(side) {
  const input = document.getElementById('ask-input');
  const currentSide = caseHubPresetSide(input);
  if (!currentSide || currentSide === side || !['原告', '被告'].includes(side)) return;
  input.value = input.value.replace(CASE_HUB_SIDE_PATTERN, phrase => phrase.replace(currentSide, side));
  autoResizeAskInput(input);
  saveAskDraft(input);
}

async function selectCaseHubQuestion(id) {
  const preset = CASE_HUB_QUESTIONS[id];
  const input = document.getElementById('ask-input');
  if (!askContext?.caseHub || !preset || !input || askIsLoading) return;

  const previousContext = askContext;
  const currentText = input.value;
  const currentPreset = getActiveCaseHubQuestion(input);
  const previousSide = caseHubPresetSide(input);
  const original = currentPreset && previousSide === '被告'
    ? currentPreset.question.replace(CASE_HUB_SIDE_PATTERN, phrase => phrase.replace('原告', '被告'))
    : currentPreset?.question;
  if (currentText.trim() && currentText !== original) {
    const accepted = await confirmArticleTrashAction('替换当前草稿？', '选中的预置问题将替换输入框里的文字。', '替换草稿');
    if (!accepted || askContext !== previousContext || input.value !== currentText || askIsLoading) return;
  }

  const kinds = [...preset.kinds];
  askContext = {...askContext, kinds, mcpSources: preset.keepMcp ? (askContext.mcpSources || []) : []};
  askSourceMode = kinds.includes('publicweb') ? 'public_web_cases' : 'local_only';
  input.dataset.caseHubPreset = id;
  input.dataset.caseHubCaseId = String(askContext.files?.caseId);
  input.value = preset.caseSide && previousSide === '被告'
    ? preset.question.replace(CASE_HUB_SIDE_PATTERN, phrase => phrase.replace('原告', '被告')) : preset.question;
  autoResizeAskInput(input);
  saveAskDraft(input);
  closeCaseHubPresetPicker();
  syncAskContextToActiveTab();
  _updateAskContextBar();
  updateAskSourceModeUI();
  renderAskSelectedFiles();
  renderAskHistory();
  input.focus({preventScroll: true});
}

// Keep the return target out of the public search request, history and saved presets.
let askPublicCasesReturn = null;

async function toggleAskPublicCases() {
  if (askContext?.type === 'case_database') return;
  if (askIsLoading) return showToast('请等待当前回答完成后再切换检索模式', 'warning');
  const before = askContext;
  const key = getAskHistoryKey(before);
  try { await ensureAskHistoryLoaded(); }
  catch (_) { return showToast('问答历史加载失败，请稍后再试。', 'warning'); }
  if (before !== askContext || key !== getAskHistoryKey(askContext) || askIsLoading) return;
  const input = document.getElementById('ask-input');
  closeCaseHubPresetPicker();
  if (askSourceMode === 'public_web_cases' && before?.type !== 'combined') {
    askCaseChoice = null;
    const previous = askPublicCasesReturn?.publicKey === key ? askPublicCasesReturn : null;
    askPublicCasesReturn = null;
    askContext = previous?.context || null;
    askSourceMode = previous?.mode || 'local_only';
    askLocalSourceMemory = previous?.local || null;
    askHistorySelections.enhance = previous?.section || 'temporary';
    if (previous && (askHistoryCache.has(previous.key) || previous.emptyAt)) {
      if (!askHistoryCache.get(key)?.length) {
        askHistoryCache.delete(key);
        askEmptyConversationCreatedAt.delete(key);
      }
      if (!askHistoryCache.has(previous.key)) {
        askHistoryCache.set(previous.key, []);
        askEmptyConversationCreatedAt.set(previous.key, previous.emptyAt);
      }
      activateAskHistoryKey(previous.key, askContext);
    } else {
      startFreshAskConversation();
    }
    if (previous?.draft && !input.value.trim()) {
      input.value = previous.draft.text;
      input.dataset.caseHubPreset = previous.draft.preset;
      input.dataset.caseHubCaseId = previous.draft.caseId;
    }
  } else {
    const choice = await chooseAskCaseSources();
    if (!choice || before !== askContext || key !== getAskHistoryKey(askContext) || askIsLoading) return;
    const preset = getCaseHubDraftPreset(input);
    const generated = preset && caseHubPresetSide(input) === '被告'
      ? preset.question.replace(CASE_HUB_SIDE_PATTERN, phrase => phrase.replace('原告', '被告'))
      : preset?.question;
    const draft = input.value === generated
      ? {text:input.value, preset:input.dataset.caseHubPreset, caseId:input.dataset.caseHubCaseId} : null;
    askPublicCasesReturn = {
      context:cloneAskContext(before), mode:askSourceMode, local:askLocalSourceMemory,
      key, emptyAt:askEmptyConversationCreatedAt.get(key), section:askHistorySelections.enhance, draft,
    };
    if (draft) input.value = '';
    delete input.dataset.caseHubPreset;
    delete input.dataset.caseHubCaseId;
    askLocalSourceMemory = null;
    askContext = {type:'public_web_cases'};
    askSourceMode = 'public_web_cases';
    askHistorySelections.enhance = 'temporary';
    startFreshAskConversation();
    askPublicCasesReturn.publicKey = getAskHistoryKey(askContext);
    askCaseChoice = {...choice, key:askPublicCasesReturn.publicKey, ready:true};
  }
  saveAskDraft(input);
  refreshAskSourceScope();
  autoResizeAskInput(input);
  input.focus({preventScroll:true});
}

function openAskPanel(opts) {
  restoreAskDraft();
  const isFreshOpen = !(opts && opts.noFresh);
  // 全库状态重开面板时保留用户显式选过的模式；换了具体范围则按范围重算。
  const keepExplicitMode = !askContext && ['hybrid', 'public_web_cases'].includes(askSourceMode);
  askSourceMode = keepExplicitMode ? askSourceMode : sourceModeForAskContext(askContext);
  const targetType = askContext?.type === 'case_database' ? TAB_TYPES.CASE_AI : TAB_TYPES.AI_ASK;
  const existingAskTab = tabState.tabs.find(tab => tab.type === targetType);
  if (existingAskTab) {
    existingAskTab.data = {
      ...(existingAskTab.data || {}),
      context: askContext ? JSON.parse(JSON.stringify(askContext)) : null,
      sourceMode: askSourceMode,
      autoMcp: askSourceMode === 'hybrid',
      freshStart: isFreshOpen ? true : (existingAskTab.data?.freshStart || false),
    };
    switchTab(existingAskTab.id);
    mountAskPanelInTab(existingAskTab, document.getElementById(existingAskTab.id));
  } else {
    // 默认以全屏（标签页）模式打开
    const returnTabId = tabState.activeTabId;
    document.getElementById('ask-panel-overlay')?.classList.remove('open');
    openTab(targetType, targetType === TAB_TYPES.CASE_AI ? '案件 AI 管理' : 'AI增强', {
      returnTabId,
      context: askContext ? JSON.parse(JSON.stringify(askContext)) : null,
      sourceMode: askSourceMode,
      autoMcp: askSourceMode === 'hybrid',
      freshStart: isFreshOpen ? true : undefined,
    });
  }
  updateAskPanelAccessibility();
  initAskModelSelect();
  void loadAskSearchProviders().catch(() => {});
  _updateAskContextBar();
  updateAskSourceModeUI();
  updateAskSkillUI();
  applyAskSkillMcpLinkage(false);
  renderAskSelectedFiles();
  ensureAskHistoryLoaded().then(() => {
    renderAskHistory();
    renderAskHistoryIndex(document.getElementById('ask-history-search-input')?.value || '');
    recoverPendingAskTask();
  }).catch(error => {
    console.warn('统一数据库问答历史加载失败', error);
    showToast('AI增强历史加载失败，请稍后重试', 'error');
  });
  // Only the wide layout reserves a history column. On narrow tablets history
  // overlays the composer, so start closed and let the user open it explicitly.
  toggleAskHistorySidebar(currentAskWorkspaceTab()?.data?.historyOpen ?? (window.innerWidth > 1100));
  setTimeout(() => {
    const panel = document.getElementById('ask-panel');
    if (panel?.classList.contains('open') && !panel.contains(document.activeElement)) {
      document.getElementById('ask-input')?.focus();
    }
  }, 300);
}

function closeAskPanel() {
  askCaseChoice = null;
  closeAskReasoningMenu();
  ASK_WORKSPACE_MENUS.forEach(name => closeAskWorkspaceMenu(name));
  const panel = document.getElementById('ask-panel');
  if (panel?.classList.contains('ask-tabbed')) {
    panel.setAttribute('aria-hidden', 'true');
    const askTab = currentAskWorkspaceTab();
    if (askTab) closeTab(askTab.id);
    return;
  }
  panel.classList.remove('open');
  document.getElementById('ask-panel-overlay').classList.remove('open');
  // 退出全屏模式
  panel.classList.remove('fullscreen');
  panel.classList.remove('history-open');
  const fsBtn = document.getElementById('askFsBtn');
  if (fsBtn) {
    fsBtn.classList.remove('active');
    fsBtn.title = '全屏显示';
  }
  updateAskPanelAccessibility();
}

// ── 全屏切换 ──────────────────────────────
function mountAskPanelInTab(tab, pageEl) {
  restoreAskDraft();
  const panel = document.getElementById('ask-panel');
  const mount = pageEl?.querySelector('.ask-tab-mount');
  if (!panel || !mount) return;
  askContext = cloneAskContext(tab.data?.context);
  if (tab.type === TAB_TYPES.CASE_AI && askContext?.type !== 'case_database') askContext = {type: 'case_database'};
  const storedMode = tab.data?.sourceMode || '';
  const storedAuto = tab.data?.autoMcp === true;
  askSourceMode = askContext?.type === 'case_database' ? 'case_database'
    : storedAuto ? 'hybrid'
    : (storedMode && storedMode !== 'hybrid') ? storedMode : sourceModeForAskContext(askContext);
  const context = askContext;
  if (askHistoryTabs.includes(tab.data?.historySection)) {
    askHistorySelections[getAskHistoryWorkspace()] = tab.data.historySection;
  }
  const savedHistoryKey = !tab.data?.freshStart && tab.data?.historyBaseKey === getAskBaseHistoryKey(context)
    ? tab.data.historyKey : '';
  const savedEmptyCreatedAt = tab.data?.emptyCreatedAt;
  activateAskHistoryKey(savedHistoryKey, context);
  mount.appendChild(panel);
  panel.classList.add('open', 'fullscreen', 'ask-tabbed');
  updateAskPanelAccessibility();
  document.getElementById('ask-panel-overlay')?.classList.remove('open');
  const btn = document.getElementById('askFsBtn');
  if (btn) {
    btn.classList.add('active');
    btn.title = '退出标签页全屏';
  }
  initAskModelSelect();
  void loadAskSearchProviders().catch(() => {});
  _updateAskContextBar();
  updateAskSourceModeUI();
  updateAskSkillUI();
  applyAskSkillMcpLinkage(false);
  renderAskSelectedFiles();
  ensureAskHistoryLoaded().then(() => {
    if (currentAskWorkspaceTab() !== tab || askContext !== context) return;
    if (tab.data?.freshStart) {
      tab.data.freshStart = false;
      startFreshAskConversation();
    } else if (savedHistoryKey && getAskHistoryKey(context) === savedHistoryKey && !askHistoryCache.has(savedHistoryKey)) {
      if (Number.isFinite(savedEmptyCreatedAt) && savedEmptyCreatedAt > 0) {
        askHistoryCache.set(savedHistoryKey, []);
        askEmptyConversationCreatedAt.set(savedHistoryKey, savedEmptyCreatedAt);
      } else {
        activateAskHistoryKey('', context);
        syncAskContextToActiveTab();
      }
    }
    renderAskHistory();
    renderAskHistoryIndex();
    recoverPendingAskTask();
  }).catch(error => console.warn('统一数据库问答历史加载失败', error));
  toggleAskHistorySidebar(tab.data?.historyOpen ?? (window.innerWidth > 1100));
}

function detachAskPanelFromTab() {
  const panel = document.getElementById('ask-panel');
  if (!panel?.classList.contains('ask-tabbed')) return;
  closeAskSkillMenu();
  document.body.appendChild(panel);
  panel.classList.remove('open', 'fullscreen', 'ask-tabbed', 'history-open');
  document.getElementById('ask-panel-overlay')?.classList.remove('open');
  const historyButton = document.getElementById('ask-history-btn');
  historyButton?.classList.remove('active');
  historyButton?.setAttribute('aria-expanded', 'false');
  historyButton?.setAttribute('aria-label', '展开历史问答');
  historyButton?.setAttribute('title', '展开历史问答');
  const btn = document.getElementById('askFsBtn');
  if (btn) {
    btn.classList.remove('active');
    btn.title = '全屏显示';
  }
}

function toggleAskFullscreen() {
  const panel = document.getElementById('ask-panel');
  const btn = document.getElementById('askFsBtn');
  if (!panel || !btn) return;
  closeAskSkillMenu();
  const currentAskTab = currentAskWorkspaceTab();
  if (panel.classList.contains('ask-tabbed') && currentAskTab) {
    if (currentAskTab.type === TAB_TYPES.CASE_AI) { closeTab(currentAskTab.id); return; }
    closeTab(currentAskTab.id);
    panel.classList.add('open');
    document.getElementById('ask-panel-overlay')?.classList.add('open');
    return;
  }

  const returnTabId = tabState.activeTabId;
  document.getElementById('ask-panel-overlay')?.classList.remove('open');
  const targetType = askContext?.type === 'case_database' ? TAB_TYPES.CASE_AI : TAB_TYPES.AI_ASK;
  openTab(targetType, targetType === TAB_TYPES.CASE_AI ? '案件 AI 管理' : 'AI增强', {
    returnTabId,
    context: askContext ? JSON.parse(JSON.stringify(askContext)) : null,
  });
}

// ── 思考过程折叠/展开 ──────────────────────────────
function toggleReasoning(toggleEl) {
  const contentEl = toggleEl.nextElementSibling;
  if (!contentEl) return;
  const isExpanded = window.getComputedStyle(contentEl).display !== 'none';
  contentEl.style.display = isExpanded ? 'none' : 'block';
  toggleEl.classList.toggle('expanded', !isExpanded);
}
