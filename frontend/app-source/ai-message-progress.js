
// ── 追加消息到聊天区（实时，同时存储） ──────────────

async function appendAskMessage(role, content, sources, ctx, citedSources, reasoning, isReasoningModel, model = '', requestId = '', strategyMeta = null, historyKeyOverride = '') {
  const chatArea = document.getElementById('ask-chat-area');
  const targetContext = ctx || null;
  const targetHistoryKey = historyKeyOverride || getAskHistoryKey(targetContext);

  const record = {
    id: genAskId(),
    role,
    content,
    sources: sources || null,
    citedSources: citedSources || null,
    reasoning: reasoning || null,
    isReasoningModel: isReasoningModel || false,
    model: model || '',
    requestId: requestId || '',
    strategyVersionId: strategyMeta?.strategy_version_id || null,
    strategyVersion: strategyMeta?.strategy_version || '',
    strategyDecision: strategyMeta?.strategy_decision || null,
    artifacts: strategyMeta?.artifacts || [],
    contextUsage: strategyMeta?.context_usage || null,
    contextEligible: strategyMeta?.error !== true,
    noMemory: role === 'user' ? (strategyMeta?.noMemory ?? !!document.getElementById('memory-temporary')?.checked) : strategyMeta?.context_usage?.enabled === false || !!strategyMeta?.context_usage?.private_context,
    askContext: targetContext,
    ts: Date.now(),
  };

  // 先显示消息；发送问题前必须确认它已写入数据库。
  const persistence = pushAskRecord(record, targetHistoryKey, targetContext);
  // 请求返回时如果用户已经离开原会话，只保存到原会话，不污染当前聊天区。
  if (getAskHistoryKey(askContext) === targetHistoryKey) {
    const welcome = chatArea?.querySelector('.ask-welcome');
    if (welcome) welcome.remove();
    if (chatArea) {
      _renderOneMessage(chatArea, record);
      updateCaseAiShortcutToolbar();
      chatArea.scrollTop = chatArea.scrollHeight;
    }
  }
  persistence.catch(() => {});
  return record;
}

function showAskLoading(extraText) {
  const chatArea = document.getElementById('ask-chat-area');
  const loadingEl = document.createElement('div');
  loadingEl.className = 'ask-msg ask-msg-ai';
  loadingEl.id = 'ask-loading-msg';
  const startedAt = askConversationTasks.get(getAskHistoryKey(askContext))?.startedAt || Date.now();
  loadingEl.innerHTML = `
    <div class="ask-research-progress" aria-label="AI 处理进度">
      <div class="ask-research-progress-title"><span class="ask-progress-heading"><span class="ask-progress-glyph" aria-hidden="true">✦</span><span>处理进度<small>根据实际步骤实时更新</small></span></span><small id="ask-research-elapsed">已用时 0 秒</small></div>
      <div class="ask-research-steps" role="status" aria-live="polite"><div class="ask-research-step active">正在建立问答任务…</div></div>
      ${extraText ? `<div class="ask-loading-extra">${escapeHtml(extraText)}</div>` : ''}
      <div class="ask-loading-actions">
        <button type="button" class="btn ask-stop-btn" onclick="stopAskTask()">停止生成</button>
      </div>
    </div>`;
  chatArea.appendChild(loadingEl);
  chatArea.scrollTop = chatArea.scrollHeight;
  clearInterval(askResearchProgressTimer);
  askResearchProgressTimer = setInterval(() => {
    const current = document.getElementById('ask-loading-msg');
    if (!current) return clearInterval(askResearchProgressTimer);
    if (document.hidden || !document.getElementById('ask-panel')?.getClientRects().length) return;
    const elapsed = current.querySelector('#ask-research-elapsed');
    if (elapsed) elapsed.textContent = `已用时 ${Math.floor((Date.now() - startedAt) / 1000)} 秒`;
  }, 1000);
}

function renderAskProgressEvents(events) {
  const current = document.getElementById('ask-loading-msg');
  const container = current?.querySelector('.ask-research-steps');
  if (!container || !Array.isArray(events) || !events.length) return;
  const visibleEvents = [];
  for (const event of events) {
    const isPageReading = event.status === 'running' && /^正在用所选模型阅读原页 \d+\/\d+$/.test(event.message || '');
    const previous = visibleEvents[visibleEvents.length - 1];
    if (isPageReading && previous?.status === 'running' && /^正在用所选模型阅读原页 \d+\/\d+$/.test(previous.message || '')) {
      visibleEvents[visibleEvents.length - 1] = event;
    } else {
      visibleEvents.push(event);
    }
  }
  container.innerHTML = visibleEvents.map((event, index) => {
    const isLast = index === visibleEvents.length - 1;
    const activeStage = /^(正在|已接收|回答已生成)/.test(event.message || '');
    const stateClass = event.status === 'error' || event.status === 'cancelled' ? 'problem' : (isLast && event.status !== 'complete' && activeStage ? 'active' : 'done');
    const formattedData = formatAskProgressData(event.stage, event.data);
    const detail = formattedData ? `<small>${escapeHtml(formattedData)}</small>` : '';
    return `<div class="ask-research-step ${stateClass}">${escapeHtml(event.message || event.stage || '处理中')}${detail}</div>`;
  }).join('');
}

function formatAskProgressData(stage, data) {
  if (!data || typeof data !== 'object') return '';
  if (stage === 'intent_plan') {
    const tasks = Array.isArray(data.tasks) ? data.tasks : [];
    const uncertain = Array.isArray(data.uncertainties) ? data.uncertainties : [];
    return [tasks.length ? `原话要点：${tasks.join('；')}` : '', uncertain.length ? `需留意：${uncertain.join('、')}` : ''].filter(Boolean).join('；');
  }
  if (stage === 'decompose') {
    const types = [];
    if (data.case_research) types.push('类案检索');
    if (data.law_research) types.push('法规检索');
    if (!types.length) types.push('一般问题');
    const reportMode = data.case_report_mode ? '；输出：案例检索报告' : '';
    return `任务：${types.join('、')}；知识范围：${data.knowledge_scope || '默认范围'}${reportMode}`;
  }
  if (stage === 'subquestion_retrieval' && Array.isArray(data.candidate_counts)) return `各要点候选数：${data.candidate_counts.join('、')}；候选不等于充分依据`;
  if (stage === 'exact_provision') {
    return data.law_title ? `法规：${data.law_title}` : '';
  }
  if (stage === 'local_retrieval') return `召回文章：${Number(data.article_count || 0)} 篇`;
  if (stage === 'aluris_cases') return `可用检索材料：${Number(data.result_chars || 0).toLocaleString()} 字`;
  if (stage === 'national_law') return `核验法规来源：${Number(data.source_count || 0)} 个`;
  if (stage === 'yuandian_cases') {
    const plan = data.query_plan || {};
    const issues = Array.isArray(plan.essential_terms) ? plan.essential_terms : [];
    const routes = Array.isArray(plan.keyword_queries) ? plan.keyword_queries : [];
    const parts = [
      `入选 ${Number(data.selected_count || 0)} 件`,
      `详情核验 ${Number(data.detail_verified_count || 0)} 件`,
    ];
    if (issues.length) parts.push(`核心争点：${issues.join('、')}`);
    if (routes.length) parts.push(`检索式：${routes.slice(0, 3).join('；')}`);
    return parts.join('；');
  }
  if (stage === 'pkulaw_cases') return `入选案例：${Number(data.selected_count || 0)} 件（语义与关键词检索）`;
  if (stage === 'pkulaw_law') return `入选法规：${Number(data.selected_count || 0)} 条（语义与关键词检索）`;
  if (stage === 'qcc_cases') return `企查查案例检索完成`;
  if (stage === 'qcc_law') return `企查查法律法规检索完成`;
  if (stage === 'finchina') return `财汇风险扫描完成`;
  if (stage === 'model_input') {
    return [
      data.model ? `模型：${data.model}` : '',
      data.local_context_chars != null ? `本地资料 ${Number(data.local_context_chars).toLocaleString()} 字` : '',
      data.case_context_chars != null ? `案例材料 ${Number(data.case_context_chars).toLocaleString()} 字` : '',
      data.law_context_chars != null ? `法规材料 ${Number(data.law_context_chars).toLocaleString()} 字` : '',
      data.web_source_count != null ? `网页来源 ${Number(data.web_source_count)} 个` : '',
    ].filter(Boolean).join('；');
  }
  if (stage === 'validation') {
    const count = Number(data.external_case_citation_count || 0);
    const audit = count ? `；案例编号一致性检查：${data.external_case_citation_audit_passed === false ? '未通过' : '通过'}` : '';
    return `已定位本地引文 ${Number(data.verified_local_citation_count || 0)} 处；案例引用 ${count} 个${audit}；不代表结论正确性已核验`;
  }
  return '';
}

async function stopAskTask() {
  const task = askConversationTasks.get(getAskHistoryKey(askContext));
  if (!task || task.stopping) return;
  task.stopping=true;task.cancelled=true;
  task.controller?.abort();
  clearTimeout(task.pollTimer);
  let acknowledged=false;
  try { const response=await fetch(`/api/ask-cancel/${encodeURIComponent(task.requestId)}`,{method:'POST'});const data=await response.json();acknowledged=response.ok && data.success === true; } catch (_) {}
  if (!acknowledged) {
    task.stopping=false;task.cancelled=false;task.recovered=true;
    task.loadingExtra='（停止请求未送达，正在确认任务状态；可以切换其他对话）';
    if (getAskHistoryKey(askContext)===task.historyKey) syncAskConversationView();
    startAskProgressPolling(task.requestId);
    showToast('停止请求尚未确认，正在继续核对原任务状态。','warning');return;
  }
  try {
    await appendAskMessage('ai','⏹ 任务已停止，未生成回答',null,task.context,null,null,false,'',task.requestId,{error:true},task.historyKey);
    const saved=askHistorySaveQueues.get(task.historyKey);if(saved) await saved;
  } finally {
    task.stopping=false;finishAskConversationTask(task);syncAskAccountBalance(true);
  }
}

function startAskProgressPolling(requestId) {
  const task=[...askConversationTasks.values()].find(t=>t.requestId===requestId);
  if (!task) return;
  clearTimeout(task.pollTimer);
  const poll=async () => {
    if (askConversationTasks.get(task.historyKey)!==task || task.stopping) return;
    const visible = !document.hidden && document.getElementById('ask-panel')?.getClientRects().length;
    const active = getAskHistoryKey(askContext)===task.historyKey;
    try {
      if (visible && (active || task.recovered)) {
        const response=await fetch(`/api/ask-progress/${encodeURIComponent(requestId)}`,{cache:'no-store'});
        if (response.ok && askConversationTasks.get(task.historyKey)===task && !task.stopping) {
          const data=await response.json();task.events=data.events || [];
          if (task.recovered && data.status==='pending' && Date.now()-task.startedAt>60000) {
            await appendRecoveredAskAnswer(task,{success:false,answer:'⚠️ 原问答任务状态已失效，请重新生成。'});finishAskConversationTask(task);return;
          }
          if (active) renderAskProgressEvents(task.events);
          if (task.recovered && ['complete','error','cancelled'].includes(data.status)) {
            if (data.status==='complete' && data.result) await appendRecoveredAskAnswer(task,data.result);
            else if (data.status!=='complete') {
              const errorEvent=[...(data.events || [])].reverse().find(event=>event.status==='error');
              await appendRecoveredAskAnswer(task,{success:false,answer:data.status==='cancelled' ? '⏹ 任务已停止，未生成回答' : `⚠️ ${errorEvent?.message || '原问答任务未能完成，请重新生成。'}`});
            }
            else throw new Error('等待原回答保存');
            finishAskConversationTask(task);return;
          }
        }
      }
    } catch (_) {}
    if (askConversationTasks.get(task.historyKey)===task) task.pollTimer=setTimeout(poll,document.hidden ? 10000 : task.recovered ? 1500 : 1000);
  };
  poll();
}

function appendRecoveredAskAnswer(task, data) {
  const key = task?.historyKey;
  const history = askHistoryCache.get(key) || [];
  const questionIndex = history.findIndex(item => item.id === task.questionId);
  if (history.some(item => item.requestId === task.requestId || item.recoveredRequestId === task.requestId)
      || (questionIndex >= 0 && history.slice(questionIndex + 1).some(item => item.role === 'ai'))) {
    return saveAskHistory(history,key,task.context || null).then(()=>clearPendingAskTask(task.requestId));
  }
  const sources = (data.sources && data.sources.length ? data.sources : null)
    || (data.external_sources && data.external_sources.length ? data.external_sources : null)
    || (data.article_title ? [{ id: data.article_id, title: data.article_title }] : []);
  const trace = Array.isArray(data.research_trace)
    ? data.research_trace.map((step, index) => `（第 ${index + 1} 步）${step}`).join('\n') : '';
  const warningText = Array.isArray(data.warnings) && data.warnings.length
    ? `\n\n> 来源提示：${data.warnings.join('；')}` : '';
  const record = {
    id: genAskId(), role: 'ai', content: String(data.answer || '') + warningText,
    sources: sources || null, citedSources: data.cited_sources || null,
    reasoning: trace || null, isReasoningModel: !!data.is_reasoning_model,
    model: data.model_used || task.model || '', askContext: task.context || null,
    strategyVersionId: data.strategy_version_id || null,
    strategyVersion: data.strategy_version || '',
    strategyDecision: data.strategy_decision || null,
    artifacts: data.artifacts || [],
    contextUsage: data.context_usage || null, contextEligible: data.success !== false,
    noMemory: !!history[questionIndex]?.noMemory || !!data.context_usage?.private_context,
    recoveredRequestId: task.requestId, requestId: task.requestId, ts: Date.now(),
  };
  history.push(record);
  askHistoryCache.set(key, history);
  const saving = saveAskHistory(history, key, task.context || null);
  if (getAskHistoryKey(askContext) === key) {
    renderAskHistory();
    renderAskHistoryIndex(document.getElementById('ask-history-search-input')?.value || '');
  }
  return saving;
}

async function recoverPendingAskTask() {
  for (const pending of loadPendingAskTasks()) {
    if (Date.now()-Number(pending.startedAt || 0)>24*60*60*1000 || !(askHistoryCache.get(pending.historyKey)||[]).some(r=>r.id===pending.questionId)) {
      clearPendingAskTask(pending.requestId);continue;
    }
    if (askConversationTasks.has(pending.historyKey)) continue;
    const history=askHistoryCache.get(pending.historyKey)||[];
    if (history.some(r=>r.requestId===pending.requestId || r.recoveredRequestId===pending.requestId)) {clearPendingAskTask(pending.requestId);continue;}
    const task={...pending,recovered:true,events:[],controller:null};
    askConversationTasks.set(task.historyKey,task);
    startAskProgressPolling(task.requestId);
  }
  syncAskConversationView();
  renderAskHistoryIndex(document.getElementById('ask-history-search-input')?.value || '');
}

function removeAskLoading() {
  clearInterval(askResearchProgressTimer);
  askResearchProgressTimer = null;
  clearInterval(askResearchProgressPollTimer);
  askResearchProgressPollTimer = null;
  const loadingEl = document.getElementById('ask-loading-msg');
  if (loadingEl) loadingEl.remove();
}
