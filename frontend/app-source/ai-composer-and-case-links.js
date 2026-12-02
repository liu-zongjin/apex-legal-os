
// ── 文章内问答模式 ──────────────────────────────

/**
 * 从文章详情弹窗触发，进入"仅针对该文章"的问答模式
 * 支持普通模式和全屏模式
 */
function openArticleAskPanel() {
  // 优先用 state.currentArticle，若为空则尝试用 currentArticleId + DOM标题兜底
  let articleId = null;
  let articleTitle = '';

  if (state.currentArticle) {
    articleId = state.currentArticle.id;
    articleTitle = state.currentArticle.title;
  } else if (currentArticleId) {
    articleId = currentArticleId;
    // 从 DOM 读取标题作为兜底
    const titleEl = document.getElementById('detail-title');
    articleTitle = titleEl ? titleEl.textContent : '当前文章';
  }

  if (!articleId) {
    console.warn('[openArticleAskPanel] 无法获取文章信息，currentArticleId=', currentArticleId, 'state.currentArticle=', state.currentArticle);
    showToast('无法获取文章信息，请重试', 'error');
    return;
  }

  askContext = { type: 'article', id: articleId, title: articleTitle };

  // 打开面板（会自动更新提示条和历史记录）
  openAskPanel();
}

// ── 标签模式问答 ──────────────────────────────

/**
 * 从侧边栏标签区触发，进入"仅针对该标签"的问答模式
 */
function openTagAskPanel(tag) {
  if (!tag) return;
  askContext = { type: 'tag', tag: tag };
  openAskPanel();
}

/** 退出文章/标签模式，恢复全库问答 */
function exitArticleAskMode() {
  askContext = null;
  openAskPanel();  // 重新打开即切换为全库问答
}

// ── 清空全部 ───────────────────────────────────

async function clearAllAskHistory() {
  if (askIsLoading) {
    showToast('当前回答仍在生成，请完成后再清空历史', 'warning');
    return;
  }
  let scope = '全库';
  if (askContext?.type === 'combined') scope = `组合来源（${askCombinedSummary(askContext)}）`;
  if (askContext?.type === 'fada') scope = `法答网「${askContext.title || '全部答问'}」`;
  if (askContext && askContext.type === 'article') scope = `文章《${askContext.title}》`;
  if (askContext && askContext.type === 'tag') scope = `标签「${askContext.tag}」`;
  if (askContext && askContext.type === 'category') scope = `目录「${askContext.catName}」`;
  if (askContext && askContext.type === 'domain') scope = `领域「${askContext.domain}」`;
  if (askContext && askContext.type === 'author') scope = `作者「${askContext.author}」`;
  if (askContext && askContext.type === 'section') {
    const sectionLabels = { allDomain: '全部专业领域', allAuthor: '全部作者', allCustomLib: '自定义库' };
    scope = `「${sectionLabels[askContext.section] || askContext.section}」范围`;
  }
  if (askContext && askContext.type === 'results') scope = `当前结果「${askContext.title || '当前结果'}」`;
  if (askContext && askContext.type === 'case_files') scope = `案件“${askContext.caseTitle || '当前案件'}”的所选文件`;
  if (askContext && askContext.type === 'local_attachments') scope = `所选本地文件（${Number(askContext.files?.length || 0)} 个）`;
  if (!confirm(`确定要清空「${scope}」下的所有AI增强记录吗？此操作不可撤销。`)) return;
  try {
    await clearAskHistory();
    renderAskHistory();
    renderAskHistoryIndex(document.getElementById('ask-history-search-input')?.value || '');
    showToast('当前范围的 AI 增强记录已清空', 'success');
  } catch (error) {
    showToast(error.message || '清空历史失败，请稍后重试', 'error');
  }
}

// ── 键盘 ───────────────────────────────────────

let askInputComposing = false;
let askInputCompositionEndedAt = -Infinity;

function onAskInputCompositionStart() {
  askInputComposing = true;
}

function onAskInputCompositionEnd() {
  askInputComposing = false;
  askInputCompositionEndedAt = performance.now();
}

function onAskInputKeydown(event) {
  if (event.key !== 'Enter' || event.shiftKey) return;
  // WebKit may emit the confirmation key after compositionend, with no
  // isComposing flag. 229 is the legacy IME keyCode used by some input methods.
  if (askInputComposing || event.isComposing || event.keyCode === 229 ||
      performance.now() - askInputCompositionEndedAt < 80) return;
  event.preventDefault();
  sendAskQuestion();
}

function autoResizeAskInput(input) {
  if (!input) return;
  input.style.height = 'auto';
  input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
}

function useAskSuggestion(text) {
  const input = document.getElementById('ask-input');
  if (!input) return;
  input.value = input.value ? `${input.value}\n\n${text}` : text;
  saveAskDraft(input);
  autoResizeAskInput(input);
  input.focus();
}

async function copyAskAnswer(id, button) {
  const record = loadAskHistory().find(item => item.id === id);
  if (!record) return;
  try {
    await navigator.clipboard.writeText(record.askContext?.type === 'case_database' || askContext?.type === 'case_database'
      ? cleanCaseAiContent(record.content) : (record.content || ''));
    const original = button.textContent;
    button.textContent = '已复制';
    setTimeout(() => { button.textContent = original; }, 1200);
  } catch (e) {
    showToast('复制失败，请手动选择内容', 'error');
  }
}

function regenerateAskAnswer(id) {
  if (askConversationTasks.has(getAskHistoryKey(askContext))) {
    showToast('当前对话仍在生成，请完成或停止后再重新生成','warning');return;
  }
  const history = loadAskHistory();
  const answerIndex = history.findIndex(item => item.id === id);
  if (answerIndex < 0) return;
  let question = '';
  for (let i = answerIndex - 1; i >= 0; i -= 1) {
    if (history[i].role === 'user') { question = history[i].content; break; }
  }
  if (!question) return;
  const input = document.getElementById('ask-input');
  if (input.value) {
    showToast('请先发送或删除输入框中的草稿，再重新生成。', 'warning');
    return;
  }
  input.value = question;
  saveAskDraft(input);
  autoResizeAskInput(input);
  sendAskQuestion();
}

async function openAskCaseLinkModal(answerId) {
  const history = loadAskHistory();
  const answerIndex = history.findIndex(item => item.id === answerId && item.role === 'ai');
  if (answerIndex < 0 || !history.slice(0, answerIndex).some(item => item.role === 'user')) {
    showToast('未找到这条回答对应的问题', 'warning');
    return;
  }
  await showAskCaseLinkPicker({ answerId });
}

async function openAskHistoryCasePicker(encodedKey, opener) {
  const historyKey = decodeURIComponent(encodedKey);
  if (askConversationTasks.has(historyKey)) {
    showToast('请先停止该对话的生成，再归入案件', 'warning');
    return;
  }
  await showAskCaseLinkPicker({ historyKey, opener });
}

let askCaseLinkOpener = null;

async function showAskCaseLinkPicker({ answerId = '', historyKey = '', opener = document.activeElement }) {
  const overlay = ensureAskCaseLinkModal();
  if (overlay.classList.contains('open')) return;
  askCaseLinkOpener = opener;
  overlay.dataset.answerId = answerId;
  overlay.dataset.historyKey = historyKey;
  overlay.dataset.workspace = getAskHistoryWorkspace();
  overlay.dataset.selectedCaseId = '';
  overlay.dataset.selectedCaseTitle = '';
  overlay.querySelector('#ask-case-link-title').textContent = historyKey ? '归入案件' : '关联到具体案件';
  overlay.querySelector('#ask-case-link-description').textContent = historyKey
    ? '选择案件后，可在「已归入案件」中继续查看这段对话。'
    : '关联后，这条问答会写入对应案件研究的“案件资料问答”。';
  overlay.querySelector('#ask-case-link-status').textContent = '请选择一个案件';
  const save = overlay.querySelector('#ask-case-link-save-btn');
  save.disabled = true;
  save.textContent = historyKey ? '确认归入' : '确认关联';
  const search = overlay.querySelector('#ask-case-link-search');
  search.value = '';
  overlay.querySelector('#ask-case-link-list').innerHTML = '<div class="article-case-link-empty">正在加载案件...</div>';
  overlay.classList.add('open');
  search.focus();
  await loadAskCaseLinkCases();
}

function ensureAskCaseLinkModal() {
  let overlay = document.getElementById('ask-case-link-modal-overlay');
  if (overlay) return overlay;
  overlay = document.createElement('div');
  overlay.id = 'ask-case-link-modal-overlay';
  overlay.className = 'case-timeline-modal-overlay article-case-link-overlay';
  overlay.onclick = event => { if (event.target === overlay) closeAskCaseLinkModal(); };
  overlay.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !event.defaultPrevented) {
      event.stopPropagation();
      closeAskCaseLinkModal();
    }
  });
  overlay.innerHTML = `
    <section class="case-timeline-modal article-case-link-modal" role="dialog" aria-modal="true" aria-labelledby="ask-case-link-title">
      <header class="case-timeline-modal-header">
        <div><span>AI增强</span><h2 id="ask-case-link-title">关联到具体案件</h2><p id="ask-case-link-description"></p></div>
        <button class="case-timeline-icon-btn" type="button" onclick="closeAskCaseLinkModal()" aria-label="关闭">×</button>
      </header>
      <div class="article-case-link-toolbar">
        <div class="article-case-link-searchbox">
          <svg width="15" height="15" viewBox="0 0 16 16"><circle cx="6.5" cy="6.5" r="5" stroke="currentColor" stroke-width="1.5" fill="none"/><path d="M10.5 10.5L14 14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>
          <input id="ask-case-link-search" type="search" placeholder="搜索案件名称、当事人、案由、案号">
        </div>
      </div>
      <div class="article-case-link-status" id="ask-case-link-status">请选择一个案件</div>
      <div class="article-case-link-list" id="ask-case-link-list"></div>
      <footer class="case-timeline-modal-footer">
        <button class="case-timeline-btn" type="button" onclick="closeAskCaseLinkModal()">取消</button>
        <button class="case-timeline-btn primary" type="button" id="ask-case-link-save-btn" onclick="saveAskCaseLink()" disabled>确认关联</button>
      </footer>
    </section>`;
  document.body.appendChild(overlay);
  return overlay;
}

function closeAskCaseLinkModal() {
  const overlay = document.getElementById('ask-case-link-modal-overlay');
  if (!overlay || overlay.dataset.saving) return;
  overlay.classList.remove('open');
  ApexCasePicker.get(document.getElementById('ask-case-link-search'))?.close();
  askCaseLinkOpener?.focus({ preventScroll: true });
  askCaseLinkOpener = null;
}

async function loadAskCaseLinkCases() {
  const input = document.getElementById('ask-case-link-search');
  if (!input) return;
  const picker = ApexCasePicker.attach({ input, menu: document.getElementById('ask-case-link-list'), inline: true,
    onSelect: item => selectAskCaseLink(Number(item.id), item.title) });
  picker.setValue(Number(document.getElementById('ask-case-link-modal-overlay')?.dataset.selectedCaseId || 0));
  picker.close();
  await picker.open(true);
}

function selectAskCaseLink(caseId, caseTitle) {
  const overlay = document.getElementById('ask-case-link-modal-overlay');
  if (!overlay || overlay.dataset.saving) return;
  overlay.dataset.selectedCaseId = String(caseId);
  overlay.dataset.selectedCaseTitle = caseTitle || '未命名案件';
  overlay.querySelectorAll('.article-case-link-item').forEach(item => item.classList.toggle('selected', Number(item.dataset.caseId) === Number(caseId)));
  const status = document.getElementById('ask-case-link-status');
  if (status) status.textContent = `${overlay.dataset.historyKey ? '将归入' : '将关联到'}：${caseTitle || '未命名案件'}`;
  const saveButton = document.getElementById('ask-case-link-save-btn');
  if (saveButton) saveButton.disabled = false;
}

async function saveAskHistoryCase(overlay, historyKey, caseId) {
  if (askConversationTasks.has(historyKey)) {
    showToast('请先停止该对话的生成，再归入案件', 'warning');
    return;
  }
  const button = overlay.querySelector('#ask-case-link-save-btn');
  const workspace = overlay.dataset.workspace;
  overlay.dataset.saving = 'true';
  button.disabled = true;
  button.textContent = '归入中…';
  try {
    await askHistorySaveQueues.get(historyKey);
    const data = await apiFetch('/api/ai-ask/history/case', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ history_key: historyKey, case_id: caseId }),
    });
    if (askHistoryCache.has(historyKey)) askHistoryFiledCases.set(historyKey, data.filed_case);
    askHistorySelections[workspace] = 'cases';
    if (getAskHistoryWorkspace() === workspace) syncAskContextToActiveTab();
    askHistoryCaseOpen[workspace].set(Number(data.filed_case.caseId), true);
    delete overlay.dataset.saving;
    closeAskCaseLinkModal();
    renderAskHistoryIndex();
    showToast(`已归入「${data.filed_case.caseTitle}」`, 'success');
  } catch (error) {
    showToast(error.message || '归入案件失败，请稍后重试', 'error');
  } finally {
    delete overlay.dataset.saving;
    button.disabled = false;
    button.textContent = '确认归入';
  }
}

async function saveAskCaseLink() {
  const overlay = document.getElementById('ask-case-link-modal-overlay');
  if (!overlay?.classList.contains('open') || overlay.dataset.saving) return;
  const caseId = Number(overlay.dataset.selectedCaseId || 0);
  if (overlay.dataset.historyKey && caseId) return saveAskHistoryCase(overlay, overlay.dataset.historyKey, caseId);
  const answerId = overlay.dataset.answerId;
  const caseTitle = overlay?.dataset.selectedCaseTitle || '未命名案件';
  const history = loadAskHistory().slice();
  const answerIndex = history.findIndex(item => item.id === answerId && item.role === 'ai');
  let questionIndex = -1;
  for (let i = answerIndex - 1; i >= 0; i -= 1) {
    if (history[i].role === 'user') { questionIndex = i; break; }
  }
  if (!caseId || answerIndex < 0 || questionIndex < 0) return;
  const saveButton = document.getElementById('ask-case-link-save-btn');
  if (saveButton) { saveButton.disabled = true; saveButton.textContent = '关联中...'; }
  try {
    const answer = history[answerIndex];
    const question = history[questionIndex];
    const data = await apiFetch(`/api/case-research/cases/${caseId}/questions/import`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        question: question.content,
        answer: answer.content,
        model: answer.model || '',
        sources: answer.sources || [],
        cited_sources: answer.citedSources || [],
        reasoning: answer.reasoning || '',
        is_reasoning_model: !!answer.isReasoningModel,
        created_at: new Date(answer.ts || Date.now()).toISOString(),
        source_ref: `ai-ask:${getAskHistoryKey(askContext)}:${answer.id}`,
      }),
    });
    const caseLink = { caseId, caseTitle, projectId: data.project_id };
    history[questionIndex] = { ...question, caseLink, researchQuestionId: data.question_id };
    history[answerIndex] = { ...answer, caseLink, researchQuestionId: data.question_id };
    await saveAskHistory(history);
    closeAskCaseLinkModal();
    renderAskHistory();
    renderAskHistoryIndex(document.getElementById('ask-history-search-input')?.value || '');
    showToast(`已关联到“${caseTitle}”的案件资料问答`, 'success');
  } catch (error) {
    showToast(error.message || '关联案件失败', 'error');
  } finally {
    if (saveButton) { saveButton.disabled = false; saveButton.textContent = '确认关联'; }
  }
}
