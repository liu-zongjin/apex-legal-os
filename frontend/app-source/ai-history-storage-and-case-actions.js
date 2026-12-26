
/** 从页面内存缓存读取当前上下文；权威数据始终来自统一数据库。 */
function loadAskHistory(ctx = askContext, historyKeyOverride = '') {
  const key = historyKeyOverride || getAskHistoryKey(ctx);
  return askHistoryCache.get(key) || [];
}

/** 保存当前上下文的历史记录到统一数据库；浏览器只保留页面生命周期内的内存副本。 */
function saveAskHistory(history, historyKeyOverride = '', contextOverride) {
  temporaryTaskAnswers.delete(history);
  const context = contextOverride === undefined ? askContext : contextOverride;
  const key = historyKeyOverride || getAskHistoryKey(context);
  askHistoryCache.set(key, history);
  if (history.length && askEmptyConversationCreatedAt.delete(key) && key === getAskHistoryKey(askContext)) {
    syncAskContextToActiveTab();
  }
  const scope = askQuarkChats.get(key);
  const contextSnapshot = scope ? {...cloneAskContext(context), quarkScope:scope} : cloneAskContext(context);
  const historySnapshot = JSON.parse(JSON.stringify(history));
  const last = historySnapshot.at(-1);
  const answering = last?.role === 'ai' && last.requestId && askConversationTasks.get(key)?.requestId === last.requestId;
  const previousSave = askHistorySaveQueues.get(key) || Promise.resolve();
  const pendingSave = previousSave.catch(() => {}).then(async () => {
    try {
      const version = askHistoryVersions.get(key) ?? 0;
      const options = {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ history_key: key, context: contextSnapshot, records: historySnapshot, version }),
      };
      let saved;
      for (let attempt = 0; ; attempt++) {
        try {
          saved = await apiFetch('/api/ai-ask/history/save', options);
          break;
        } catch (error) {
          // A connection can drop after the server committed. Check before retrying;
          // never replace a different version from another window.
          if ((!error.status || [409, 502, 503, 504].includes(error.status)) && (last?.role === 'user' || answering)) {
            try {
              const latest = await apiFetch('/api/ai-ask/history');
              const remote = (latest.conversations || []).find(item => item.history_key === key);
              const records = remote?.records || [];
              if (remote?.version === version + 1 && JSON.stringify(remote.context ?? null) === JSON.stringify(contextSnapshot ?? null)
                  && records.length === historySnapshot.length && records.every((item, index) => {
                const local = historySnapshot[index];
                return item.id === local.id && item.role === local.role && item.content === local.content
                  && (!item.requestId || item.requestId === local.requestId)
                  && item.caseLink?.caseId === local.caseLink?.caseId
                  && (item.researchQuestionId || null) === (local.researchQuestionId || null)
                  && !!item.noMemory === !!local.noMemory;
              })) {
                saved = {version: remote.version};
                break;
              }
            } catch (_) { /* The original error remains the useful cause. */ }
          }
          if (attempt >= 2 || (error.status && ![502, 503, 504].includes(error.status))) throw error;
          await new Promise(resolve => setTimeout(resolve, 400 * (attempt + 1)));
        }
      }
      askHistoryVersions.set(key, saved.version ?? 0);
      if (last?.role === 'ai') {
        const latestUser = [...historySnapshot].reverse().find(item => item.role === 'user');
        if (latestUser?.contextEligible && !latestUser.noMemory) window.watchAiContextJob?.(key,latestUser.id);
      }
      renderAskHistoryIndex(document.getElementById('ask-history-search-input')?.value || '');
    } catch (e) {
      console.warn('AI增强记录保存失败', e);
      const now = Date.now();
      if (answering && e.status === 409) {
        showToast('对话已在其他窗口更新或删除。本次回答未保存，请先复制回答，再刷新页面。', 'warning');
      } else if (last?.role !== 'user' && now - askHistorySaveWarningAt > 10000) {
        askHistorySaveWarningAt = now;
        showToast('问答记录保存失败，请检查连接或重新登录后重试。', 'warning');
      }
      throw e;
    }
  });
  askHistorySaveQueues.set(key, pendingSave);
  pendingSave.then(
    () => { if (askHistorySaveQueues.get(key) === pendingSave) askHistorySaveQueues.delete(key); },
    () => { if (askHistorySaveQueues.get(key) === pendingSave) askHistorySaveQueues.delete(key); },
  );
  return pendingSave;
}

/** 追加一条记录并保存 */
async function pushAskRecord(record, historyKeyOverride = '', contextOverride) {
  // record: { id, role, content, sources, askContext, ts }
  const context = contextOverride === undefined ? askContext : contextOverride;
  const key = historyKeyOverride || getAskHistoryKey(context);
  const history = loadAskHistory(context, key);
  history.push(record);
  await saveAskHistory(history, key, context);
}

/** 删除指定 id 的记录 */
async function deleteAskRecord(id) {
  if (askConversationTasks.has(getAskHistoryKey(askContext))) {
    showToast('请先停止当前对话的生成，再删除消息','warning');return false;
  }
  const history = loadAskHistory().filter(r => r.id !== id);
  await saveAskHistory(history);
  return true;
}

/** 清空当前上下文的全部记录 */
async function clearAskHistory() {
  const key = getAskHistoryKey(askContext);
  await apiFetch(`/api/ai-ask/history?history_key=${encodeURIComponent(key)}`, { method: 'DELETE' });
  askHistoryCache.delete(key);
  askQuarkChats.delete(key);
  askEmptyConversationCreatedAt.delete(key);
  if (key === askActiveHistoryKey) {
    askActiveHistoryKey = '';
    askActiveHistoryBaseKey = '';
  }
  startFreshAskConversation();
}

/** 生成唯一 ID */
function genAskId() {
  return Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
}

// 聚焦和待办草稿共用现有案件选择器；保存仅由草稿中的确认按钮触发。
function buildCaseAiFocusedQuestion(question, context) {
  if (context?.type !== 'case_database' || !(Number(context.caseId) > 0)) return question;
  return `本次聚焦案件：${context.caseTitle || '所选案件'}（案件ID：${Number(context.caseId)}）。仅围绕该案件及其关联资料查询；若是系列母案，可包含其子案并区分列示。一张网仅列明确关联或可核对匹配的记录，未确认匹配须说明。历史中的其他案件与本次范围无关；问题中的“全部”指此聚焦范围。\n用户问题：${question}`;
}

function updateCaseAiFocusBar() {
  let bar = document.getElementById('case-ai-focus-bar');
  if (askContext?.type !== 'case_database') { bar?.remove(); return; }
  if (!bar) {
    bar = document.createElement('div'); bar.id = 'case-ai-focus-bar'; bar.className = 'case-ai-focus-bar';
    document.getElementById('ask-panel-hint')?.after(bar);
  }
  const focused = Number(askContext.caseId) > 0;
  bar.innerHTML = `<span class="case-ai-focus-label">${focused ? `聚焦：${escapeHtml(askContext.caseTitle || '所选案件')}` : '当前：全部案件'}</span>
    <button type="button" onclick="openCaseAiWorkModal('focus')">${focused ? '切换案件' : '聚焦案件'}</button>
    ${focused ? `<button type="button" onclick="setCaseAiFocus(null)">返回全部</button><button type="button" onclick="openCaseDatabaseCitationCase(${Number(askContext.caseId)})">查看案件</button><button type="button" onclick="useAskSuggestion('核对本案件与一张网已同步资料在案号、法院、阶段和开庭日期上的差异，列出依据与同步时间；不确定的匹配单列待核对。')">核对一张网</button>` : ''}`;
}

async function setCaseAiFocus(item) {
  if (askIsLoading) { showToast('请等待当前回答完成后再切换案件', 'warning'); return; }
  const previousContext = askContext;
  try { await ensureAskHistoryLoaded(); }
  catch (error) { showToast(error.message || '历史加载失败，请重试', 'error'); return; }
  // 等待期间用户可能已切换页面或发起问答，不能覆盖新的范围。
  if (askContext !== previousContext || askContext?.type !== 'case_database' || askIsLoading) return;
  askContext = item ? {type: 'case_database', caseId: Number(item.id), caseTitle: item.title || '未命名案件'} : {type: 'case_database'};
  askSourceMode = 'case_database';
  askActiveHistoryKey = ''; askActiveHistoryBaseKey = '';
  syncAskContextToActiveTab();
  saveTabsState();
  updateAskSourceModeUI();
  renderAskHistory(); renderAskHistoryIndex();
}

function closeCaseAiWorkModal() {
  const overlay = document.getElementById('case-ai-work-overlay');
  if (!overlay || overlay.dataset.saving === 'true') return;
  ApexCasePicker.get(document.getElementById('case-ai-work-search'))?.destroy();
  overlay?.remove();
  document.querySelector('#case-ai-focus-bar button')?.focus();
}

async function openCaseAiWorkModal(mode, answerId = '') {
  if (askContext?.type !== 'case_database') return;
  closeCaseAiWorkModal();
  if (document.getElementById('case-ai-work-overlay')) return;
  const record = mode === 'todo' ? loadAskHistory().find(item => item.id === answerId && item.role === 'ai') : null;
  if (mode === 'todo' && !record) return;
  const selection = window.getSelection();
  const selectedText = record && selection?.anchorNode?.parentElement?.closest('.ask-msg')?.dataset.msgId === answerId
    && selection?.focusNode?.parentElement?.closest('.ask-msg')?.dataset.msgId === answerId ? selection.toString().trim() : '';
  const initialCase = mode === 'todo' ? (record.caseLink?.caseId ? {id:record.caseLink.caseId, title:record.caseLink.caseTitle} : record.askContext?.caseId ? {id:record.askContext.caseId,title:record.askContext.caseTitle} : null) : null;
  const overlay = document.createElement('div');
  overlay.id = 'case-ai-work-overlay'; overlay.className = 'case-timeline-modal-overlay article-case-link-overlay open';
  overlay.dataset.mode = mode;
  if (mode === 'focus' && askIsLoading) { showToast('请等待当前回答完成后再切换案件', 'warning'); return; }
  overlay.dataset.caseId = String(initialCase?.id || ''); overlay.dataset.caseTitle = initialCase?.title || '';
  overlay.innerHTML = `<section class="case-timeline-modal article-case-link-modal" role="dialog" aria-modal="true" aria-labelledby="case-ai-work-title">
    <header class="case-timeline-modal-header"><div><h2 id="case-ai-work-title">${mode === 'todo' ? '整理为待办草稿' : '选择聚焦案件'}</h2><p>${mode === 'todo' ? '核对关联案件，填写事项和提醒时间后保存。回答文字仅作为核对材料。' : '后续提问将围绕所选案件，各案件的对话分别保存。'}</p></div><button type="button" class="case-timeline-icon-btn" onclick="closeCaseAiWorkModal()" aria-label="关闭"><i class="apex-close-icon" aria-hidden="true"></i></button></header>
    <div class="article-case-link-toolbar"><div class="article-case-link-searchbox"><svg width="15" height="15" viewBox="0 0 16 16" stroke="currentColor" stroke-width="1.5" fill="none" aria-hidden="true"><circle cx="6.5" cy="6.5" r="5"/><path d="M10.5 10.5L14 14" stroke-linecap="round"/></svg><input id="case-ai-work-search" type="search" placeholder="搜索在办案件名称、当事人或案号" aria-label="搜索在办案件"></div></div>
    <div class="article-case-link-status" id="case-ai-work-status" role="status">${initialCase ? `已选：${escapeHtml(initialCase.title || '所选案件')}` : '请选择关联案件'}</div><div class="article-case-link-list" id="case-ai-work-list"></div>
    ${mode === 'todo' ? `<div class="case-ai-draft-fields"><label>待办事项<input id="case-ai-draft-title" type="text" maxlength="200" placeholder="填写一项具体工作"></label><label>提醒时间（可留空）<input id="case-ai-draft-date" type="datetime-local"></label><label>核对材料／备注<textarea id="case-ai-draft-notes" rows="5"></textarea></label></div>` : ''}
    <footer class="case-timeline-modal-footer"><button type="button" class="case-timeline-btn" onclick="closeCaseAiWorkModal()">取消</button><button type="button" id="case-ai-work-save" class="case-timeline-btn primary" onclick="confirmCaseAiWork()" ${initialCase ? '' : 'disabled'}>${mode === 'todo' ? '确认保存待办' : '开始聚焦'}</button></footer></section>`;
  overlay.onclick = event => { if (event.target === overlay) closeCaseAiWorkModal(); };
  overlay.addEventListener('keydown', event => handleCaseLinkDialogKey(event, closeCaseAiWorkModal));
  document.body.appendChild(overlay);
  if (record) document.getElementById('case-ai-draft-notes').value = `待核对的 AI 回答摘录：\n${selectedText || cleanCaseAiContent(record.content || '')}`;
  const input = document.getElementById('case-ai-work-search');
  const picker = ApexCasePicker.attach({input, menu:document.getElementById('case-ai-work-list'), inline:true, onInput:() => {
    picker.setValue(null);
    overlay.dataset.caseId = ''; overlay.dataset.caseTitle = '';
    document.getElementById('case-ai-work-status').textContent = '请选择关联案件';
    document.getElementById('case-ai-work-save').disabled = true;
  }, onSelect:item => {
    if (overlay.dataset.saving === 'true') return;
    overlay.dataset.caseId = String(item.id); overlay.dataset.caseTitle = item.title || '未命名案件';
    document.getElementById('case-ai-work-status').textContent = `已选：${item.title || '未命名案件'}`;
    document.getElementById('case-ai-work-save').disabled = false;
    if (mode === 'todo') { picker.close(); document.getElementById('case-ai-draft-title').focus(); }
  }});
  picker.setValue(initialCase?.id || null);
  if (mode === 'todo' && initialCase) { picker.close(); document.getElementById('case-ai-draft-title').focus(); }
  else { input.focus(); await picker.open(true); }
}

function caseAiTodoPayload(overlay) {
  const caseId = Number(overlay.dataset.caseId);
  const title = document.getElementById('case-ai-draft-title').value.trim();
  if (!(caseId > 0) || !overlay.dataset.caseTitle) throw new Error('请选择关联案件');
  if (!title) throw new Error('请填写待办事项');
  return {case_id:caseId, title:overlay.dataset.caseTitle, todo_title:title,
    remind_at:document.getElementById('case-ai-draft-date').value,
    notes:document.getElementById('case-ai-draft-notes').value.trim()};
}

async function confirmCaseAiWork() {
  const overlay = document.getElementById('case-ai-work-overlay');
  if (!overlay || overlay.dataset.saving === 'true') return;
  if (overlay.dataset.mode === 'focus') {
    const item = {id:Number(overlay.dataset.caseId),title:overlay.dataset.caseTitle};
    if (!(item.id > 0)) return;
    closeCaseAiWorkModal(); await setCaseAiFocus(item); return;
  }
  let payload;
  try { payload = caseAiTodoPayload(overlay); } catch (error) { showToast(error.message, 'warning'); return; }
  overlay.dataset.saving = 'true';
  ApexCasePicker.get(document.getElementById('case-ai-work-search'))?.close();
  const controls = [...overlay.querySelectorAll('button, input, textarea')].map(control => ({control, disabled:control.disabled}));
  controls.forEach(({control}) => { control.disabled = true; });
  const button = document.getElementById('case-ai-work-save'); button.textContent = '正在保存…';
  try {
    await apiFetch('/api/case-manager/todos', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
    overlay.dataset.saving = 'false'; closeCaseAiWorkModal(); showToast('待办已保存到案件管理', 'success');
  } catch (error) {
    showToast(error.message || '保存失败，请重试', 'error');
    overlay.dataset.saving = 'false';
    controls.forEach(({control, disabled}) => { control.disabled = disabled; });
    button.textContent = '确认保存待办';
  }
}

// 案件工作快捷入口：只生成可编辑问题，沿用现有只读问答与证据链。
let caseAiShortcutDays = 30;
let caseAiIncludeArchived = false;
const CASE_AI_SHORTCUT_GROUPS = [
  {title: '日程与期限', items: [
    {id: 'today', title: '今日工作清单', hint: '今天的开庭、待办与逾期事项', question: '列出今天的开庭、今天到期的未完成待办以及此前已逾期的未完成待办，按紧急程度和负责人整理。'},
    {id: 'hearings', title: '近期开庭准备', hint: '开庭安排、冲突与准备事项', question: '列出未来{days}天的开庭安排，包含时间、法院、地点、负责人和已登记的相关准备待办；检查同一负责人开庭时间重叠及准备待办逾期情况。'},
    {id: 'todos', title: '待办与期限检查', hint: '逾期优先，列出待确认期限', question: '列出已逾期和未来{days}天到期的未完成待办，按日期排序，包含负责人和完成状态；另列没有日期或负责人的未完成待办。仅依据已登记期限，不自行推算法定期限。'}
  ]},
  {title: '一张网跟进', items: [
    {id: 'filing', title: '立案与补正', hint: '审核意见、补正要求与进度', question: '核对一张网已同步的立案申请和审核记录，优先列出退回、补正、审核未通过和待审核事项，提取审核意见、已记录的期限、最近进展和下一步需核对的事项。'},
    {id: 'delivery', title: '送达与法院消息', hint: '文书、消息与待处理记录', question: '整理最近{days}天一张网已同步的送达、法院消息和待处理记录，以及更早仍明确未处理的记录；列明文书或事项、状态、已记录的处理期限与负责人。状态不明列为待核对，不能将未记录等同于未处理。'},
    {id: 'matching', title: '案件关联核对', hint: '未关联记录、案号与状态差异', question: '核对一张网已同步记录与本地案件的关联：列出未关联记录，以及已关联案件在案号、法院、阶段或开庭日期上有明确证据的差异；可能匹配仅列为候选，不自动确认或修改关联。'}
  ]},
  {title: '案件管理', items: [
    {id: 'overview', title: '案件与分工概览', hint: '案件数量、阶段和负责人', question: '统计所选范围的案件，按案件类型、阶段和负责人分组，区分普通案件、系列母案与子案并说明统计口径；列出未登记负责人、阶段或案号的案件。'},
    {id: 'fees', title: '费用与回款核对', hint: '已登记的应收、实收与支出', question: '根据已登记合同和费用记录汇总应收、实收、尚未收取金额及支出；仅对口径、单位和币种明确且可核实的记录计算差额，列出金额、收付日期、负责人及缺失信息，不将空值视为零。'},
    {id: 'report', title: '生成工作周报', hint: '最近七天进展与后续安排', question: '根据最近7天已登记的案件进展、已完成待办及一张网同步记录生成工作周报，按负责人整理已完成工作、未完成事项、风险和未来{days}天安排；没有可验证进展的案件明确说明，不将同步时间当作事件发生时间。'}
  ]}
];

function renderCaseAiShortcuts() {
  return `<div class="case-ai-shortcuts">
    <div class="case-ai-shortcut-options"><span>查询范围</span>
      <div role="group" aria-label="案件范围">${[false, true].map(include => `<button type="button" data-case-ai-archived="${include}" aria-pressed="${caseAiIncludeArchived === include}" onclick="setCaseAiShortcutScope('archived', ${include})">${include ? '含已归档' : '在办案件'}</button>`).join('')}</div>
      <div role="group" aria-label="快捷查询时间范围">${[7, 30, 90].map(days => `<button type="button" data-case-ai-days="${days}" aria-pressed="${caseAiShortcutDays === days}" onclick="setCaseAiShortcutScope('days', ${days})">${days}天</button>`).join('')}</div>
    </div>
    <div class="case-ai-shortcut-groups">${CASE_AI_SHORTCUT_GROUPS.map(group => `<section><h3>${group.title}</h3><div class="case-ai-shortcut-grid">${group.items.map(item => `<button type="button" onclick="useCaseAiShortcut('${item.id}')"><strong>${item.title}</strong><span>${item.hint}</span></button>`).join('')}</div></section>`).join('')}</div>
    <p class="case-ai-shortcut-note">点击填入问题，可补充案件或负责人后发送。天数用于近期或后续安排；一张网以已同步记录为准，未关联记录单列。</p>
  </div>`;
}

function setCaseAiShortcutScope(kind, value) {
  if (kind === 'days' && [7, 30, 90].includes(value)) caseAiShortcutDays = value;
  if (kind === 'archived' && typeof value === 'boolean') caseAiIncludeArchived = value;
  document.querySelectorAll('[data-case-ai-days]').forEach(button => button.setAttribute('aria-pressed', String(Number(button.dataset.caseAiDays) === caseAiShortcutDays)));
  document.querySelectorAll('[data-case-ai-archived]').forEach(button => button.setAttribute('aria-pressed', String((button.dataset.caseAiArchived === 'true') === caseAiIncludeArchived)));
}

function useCaseAiShortcut(id) {
  if (askContext?.type !== 'case_database') return;
  const item = CASE_AI_SHORTCUT_GROUPS.flatMap(group => group.items).find(item => item.id === id);
  if (!item) return;
  const scope = caseAiIncludeArchived ? '范围：全部在办及已归档案件，排除已删除案件。' : '范围：仅在办案件，排除已归档和已删除案件。';
  const courtScope = ['filing', 'delivery', 'matching'].includes(id) ? '一张网未关联的记录另行列示，不因无法关联本地案件而遗漏；已关联记录按上述案件范围筛选，区分法院账号并标注同步时间。' : '';
  useAskSuggestion(`${scope}${courtScope}\n${item.question.replaceAll('{days}', String(caseAiShortcutDays))}\n请用清单或表格给出案件名称、案号和相关日期，附可核对的资料依据；未记录的信息明确标注。`);
  const shortcuts = document.getElementById('case-ai-shortcut-drawer');
  if (shortcuts) shortcuts.open = false;
}

function updateCaseAiShortcutToolbar() {
  const existing = document.getElementById('case-ai-shortcut-drawer');
  const hasMessages = !!document.querySelector('#ask-chat-area .ask-msg');
  if (askContext?.type !== 'case_database' || !hasMessages) { existing?.remove(); return; }
  if (existing) return;
  const area = document.querySelector('#ask-panel .ask-input-area');
  if (!area) return;
  const drawer = document.createElement('details');
  drawer.id = 'case-ai-shortcut-drawer';
  drawer.className = 'case-ai-shortcut-drawer';
  drawer.innerHTML = `<summary>常用工作 <span>日程 · 一张网 · 费用 · 周报</span></summary>${renderCaseAiShortcuts()}`;
  area.before(drawer);
}
