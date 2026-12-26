
function appendAskFileAccess(form, files) {
  const mode = askCaseReadMode(files);
  if (mode) form.set('case_read_mode', mode);
  form.set('allow_cloud_ocr', !mode && Number(files.ocrConsentUntil || 0) > Date.now() ? 'true' : 'false');
}

async function fetchAskWithCaseConsent(url, options, isCurrent, task = null) {
  const response = await fetch(url, options);
  if (response.status !== 409 || !options.body.has('case_read_mode')) return response;
  const {detail} = await response.clone().json().catch(() => ({}));
  if (detail?.code !== 'CASE_OCR_CONSENT_REQUIRED') return response;
  if (typeof detail.grant !== 'string' || !detail.grant || !Array.isArray(detail.files) || !detail.files.length ||
      detail.files.some(file => typeof file?.name !== 'string' || !file.name || !Array.isArray(file.pages) ||
        !file.pages.length || file.pages.some(page => !Number.isSafeInteger(page) || page < 1))) return response;

  const checkCurrent = () => {
    options.signal?.throwIfAborted();
    if (!isCurrent() || !document.getElementById('ask-panel')?.getClientRects().length) {
      throw Object.assign(new Error('对话或阅读范围已切换，未发送扫描页。请回到原对话重新提问。'), {askTerminal:true});
    }
  };
  checkCurrent();
  const pages = detail.files.map(file => `${file.name}（第 ${file.pages.join('、')} 页）`).join('\n');
  const full = options.body.get('case_read_mode') === 'full';
  const action = full ? '拒绝授权将无法完成全卷审阅。' : '跳过后仅使用可读取的材料。';
  if (task) task.awaitingCaseConsent = true;
  let allow;
  try {
    allow = await confirmArticleTrashAction('是否允许本次云端 OCR？',
      `仅将以下页面发送到已配置的云端 OCR 服务，授权仅限本次请求。${action}\n\n${pages}`,
      '仅本次允许', false, {cancelLabel: full ? '不允许' : '跳过这些页', signal:options.signal, multiline:true});
  } finally {
    if (task) task.awaitingCaseConsent = false;
  }
  checkCurrent();
  // Never write the grant to a history record or the resumable task. Retry this same turn once.
  options.body.set('case_ocr_grant', allow ? detail.grant : 'declined');
  return fetch(url, options);
}

async function sendAskQuestion(supplement = null) {
  const input = document.getElementById('ask-input');
  const originalInput = input?.value || '';
  const question = supplement?.question || originalInput.trim();
  if (!question) return;
  if (!supplement && !askContext && askSourceMode !== 'public_web_cases') {
    const key = getAskHistoryKey(askContext);
    if (askConversationTasks.has(key)) return;
    const marker = question.search(/[@＠]夸克/);
    if (marker >= 0 && isAskQuarkMention(question, marker) && (marker > 0 || askQuarkMention(input))) {
      if (!askQuarkLookup?.current()) suggestAskQuarkItems(input);
      showToast('请先在候选列表中选择夸克网盘材料，再发送问题。', 'info');
      return;
    }
    const inDrive = getSelectedAskMcpSources().includes('quark_drive');
    if (inDrive && /^(?:(?:这次|本次|本轮|请)\s*){0,2}(?:不要|别|不再|禁止|不用|无需)[^，。！？\n]{0,12}夸克/.test(question)) {
      showToast('本对话仍启用了夸克网盘。请先移除材料或取消该来源。', 'warning');
      return;
    }
    const intent = parseAskQuarkIntent(question, inDrive);
    if (intent && !await prepareAskQuarkQuestion(input, intent)) return;
    if (input.value !== originalInput || getAskHistoryKey(askContext) !== key) return;
  }
  const originalContext = askContext;
  const requestContext = cloneAskContext(askContext);
  const requestKinds = requestContext?.type === 'combined' ? requestContext.kinds || [] : [];
  const requestHistoryKey = getAskHistoryKey(requestContext);
  const standalone = askSourceMode === 'public_web_cases' && requestContext?.type !== 'combined';
  if (supplement && (!standalone || supplement.key !== requestHistoryKey)) return;
  if (askConversationTasks.has(requestHistoryKey)) return;
  const preparingFiles = () => askCaseFilePickerState.preparation?.historyKey === requestHistoryKey ||
    askPendingLocalFiles.some(file => file.historyKey === requestHistoryKey);
  if (preparingFiles()) return showToast('正在准备所选材料，请稍候再发送。', 'warning');
  if (askSearchSelectionPending) return showToast('正在切换搜索引擎，请稍候再发送。', 'warning');
  const requestKbScope = requestKinds.includes('knowledge')
    ? askCombinedKbScope(requestContext.kb)
    : requestContext?.type === 'results' ? askCombinedKbScope(requestContext) : null;
  if (requestKbScope?.type === 'results' && !requestKbScope.ids.length) {
    return showToast('当前检索结果没有可用文章，请重新选择范围。', 'warning');
  }

  const requestQuarkScope = askQuarkChats.get(requestHistoryKey);
  const requestSourceMode = requestContext?.type === 'case_database' ? 'case_database' : askSourceMode;
  const requestMcpSources = getSelectedAskMcpSources();
  const driveOnly = requestSourceMode === 'mcp:quark_drive';
  const modelSelect = document.getElementById('ask-model-select');
  if (!driveOnly && modelSelect?.catalogReady) await modelSelect.catalogReady;
  // Only the official-law lookup endpoint can decide whether an unmodeled query is exact.
  const nationalOnly = !requestContext && !askSkillId && ['mcp:national_law', 'national_law_only'].includes(requestSourceMode);
  if (nationalOnly && !modelSelect?.value && modelSelect?.catalogSync) await modelSelect.catalogSync;
  const nationalLookupOnly = nationalOnly && modelSelect && !modelSelect.value &&
    !Array.from(modelSelect.options).some(option => option.value);
  if (!driveOnly && !nationalLookupOnly && modelSelect && !modelSelect.value) {
    return showToast('暂无可选模型，请先在 AI API 管理中启用模型。', 'warning');
  }
  const selectedModel = nationalLookupOnly ? '' : modelSelect?.value || DEFAULT_AI_ASK_MODEL;
  const reasoningEffort = driveOnly || nationalLookupOnly ? '' : askReasoningForModel(selectedModel);
  const noMemory = nationalLookupOnly || requestMcpSources.includes('quark_drive') || !!document.getElementById('memory-temporary')?.checked;
  const requestSkillId = driveOnly || requestContext?.type === 'public_web_cases' || askSkillId === ASK_SKILL_QUARK_DRIVE_ID ? '' : askSkillId;
  const unavailableMcpSources = getUnavailableSelectedAskMcpSources();
  if (unavailableMcpSources.length) {
    return showToast(`请取消当前不可用的 MCP 来源：${unavailableMcpSources.map(source => ASK_MCP_SOURCE_LABELS[source]).join('、')}`, 'warning');
  }

  if (requestContext?.caseHub && (!requestKinds.includes('files') ||
      requestContext.files?.type !== 'case_files' || !(Number(requestContext.files.caseId) > 0) ||
      !requestContext.files.paths?.length)) {
    showToast('请先选择本案文件，再进行案件研究', 'warning');
    return;
  }
  if (requestContext?.caseHub) requestContext.mcpSources = requestMcpSources;
  const presetIssue = getCaseHubPresetSourceIssue(input);
  if (presetIssue) return showToast(presetIssue, 'warning');
  const requestPreset = requestContext?.caseHub ? getActiveCaseHubQuestion(input) : null;
  const requestPresetId = requestPreset ? input.dataset.caseHubPreset : '';
  const requestStance = requestPreset?.caseSide ? caseHubPresetStance(question) : '';
  const sameDraft = () => getAskHistoryKey(askContext) === requestHistoryKey && input.value === originalInput && !preparingFiles()
    && requestQuarkScope === askQuarkChats.get(requestHistoryKey) && requestSourceMode === askSourceMode;
  const requestFiles = requestContext?.type === 'combined' ? requestContext.files : requestContext;
  const folderMode = askCaseReadMode(requestFiles);
  const sameFolder = () => {
    const current = askCurrentFilesContext();
    return askContext === originalContext && getAskHistoryKey(askContext) === requestHistoryKey &&
      askCaseReadMode(current) === folderMode && (!modelSelect || modelSelect.value === selectedModel) &&
      (!folderMode || (current.caseId === requestFiles.caseId && JSON.stringify(current.paths) === JSON.stringify(requestFiles.paths)));
  };

  if (!driveOnly && modelSelect?.selectedOptions[0]?.dataset.provider) {
    const sync = syncAskModelCatalog();
    if (sync) {
      const hint = setTimeout(() => {
        if (sameDraft()) showToast('正在核对模型版本，请稍候', 'info');
      }, 600);
      try { await sync; } finally { clearTimeout(hint); }
    }
    if (!sameDraft() || askConversationTasks.has(requestHistoryKey)) return;
    if (modelSelect.value !== selectedModel) return showToast('模型已更改，请核对后重新发送。', 'warning');
    if (!await confirmAskModelUse(modelSelect) || !sameDraft()) return;
    if (reasoningEffort && !askReasoningOptions(selectedModel).includes(reasoningEffort)) {
      return showToast('模型支持的思考档位已更改，请核对后重新发送。', 'warning');
    }
  }

  if (requestPreset?.exportPack) {
    const caseId = Number(requestContext.files.caseId);
    const button = document.getElementById('ask-send-btn');
    if (!sameDraft() || (folderMode && !sameFolder()) || button?.disabled || button?.dataset.exportPending) return;
    if (button) { button.disabled = true; button.dataset.exportPending = 'true'; }
    showToast('正在读取案件材料并生成知识包，请稍候', 'info');
    try {
      const form = new FormData();
      form.append('question', question); form.append('focus_case_id', String(caseId));
      form.append('model', selectedModel);
      appendAskFileAccess(form, requestContext.files);
      form.append('paths', JSON.stringify(requestContext.files.paths));
      form.append('sources', requestKinds.filter(kind => ['knowledge', 'fada'].includes(kind)).join(','));
      const response = await ApexDownloads.fetch('/api/case-hub/knowledge-pack', {method:'POST',body:form},
        {source:'案件中台 · 知识包',category:'ai',case_id:caseId,purpose:'case'},
        (url, options) => fetchAskWithCaseConsent(url, options, () => sameDraft() && sameFolder()));
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(typeof data.detail === 'string' ? data.detail
          : data.detail?.code === 'CASE_OCR_CONSENT_REQUIRED' ? '需重新确认扫描页，请重新导出知识包。'
          : '案件文件需要 OCR 授权，请先在案件文件中选择并授权后重试');
      }
      const blob = await response.blob(), url = ApexDownloads.objectURL(blob), link = document.createElement('a');
      link.href = url; link.download = '案件知识包.zip'; document.body.appendChild(link); link.click(); link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      recordApexDownload(link.download, 'ai', '案件中台 · 知识包');
      if (sameDraft()) { input.value = ''; autoResizeAskInput(input); saveAskDraft(input); }
      showToast('知识包已生成，请查看压缩包内的检索说明', 'success');
    } catch (error) { showToast(error.message || '知识包生成失败', 'error'); }
    finally {
      if (button) {
        delete button.dataset.exportPending;
        button.disabled = askConversationTasks.has(getAskHistoryKey(askContext));
      }
    }
    return;
  }

  let requestSearchProvider = askSearchProviderState?.selected || null;
  if (requestKinds.includes('web') && !requestSearchProvider) {
    try { requestSearchProvider = (await loadAskSearchProviders()).selected; }
    catch (_) { return showToast('暂时无法核对所选搜索引擎，请稍后重试。', 'warning'); }
  }
  if (requestSkillId && !askSkillListLoaded) {
    try { await loadAskSkillList(); }
    catch (_) { return showToast('暂时无法核对所选 Skill，请稍后重试。', 'warning'); }
  }
  if (!sameDraft()) return;
  if (requestSkillId && !askSkillList?.some(item => item.id === requestSkillId)) {
    return showToast('所选 Skill 已不可用，请重新选择。', 'warning');
  }
  await ensureAskHistoryLoaded();
  if (!sameDraft() || (folderMode && !sameFolder()) || askConversationTasks.has(requestHistoryKey)) return;
  let caseChoice = null;
  if (standalone) {
    const prior = currentAskCaseChoice();
    caseChoice = supplement?.choice || prior;
    if (!supplement && (!prior || (prior.channel !== 'public' && !prior.ready))) {
      caseChoice = await chooseAskCaseSources({prior, question});
    }
    if (!caseChoice || !sameDraft() || askConversationTasks.has(requestHistoryKey)
        || askSourceMode !== 'public_web_cases' || originalContext !== askContext) return;
    if (!supplement) {
      askCaseChoice = {...caseChoice, key:requestHistoryKey, ready:false};
      updateAskSourceModeUI();
    }
  }
  if (askConversationTasks.size>=4) return showToast('最多同时生成 4 个回答，请稍候再发送。','warning');
  const progressRequestId = `ask_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;

  // 输入在保存确认前仍是草稿；期间用户可以继续修改。
  const task={requestId:progressRequestId,historyKey:requestHistoryKey,context:requestContext,
    model:selectedModel,startedAt:Date.now(),controller:new AbortController(),events:[],cancelled:false};
  askConversationTasks.set(requestHistoryKey,task);
  syncAskConversationView(false);
  const selectedMcpLabels = requestMcpSources.map(source => ASK_MCP_SOURCE_LABELS[source]);
  let questionRecord;
  try {

    // 显示用户问题（存储时带当前上下文）
    questionRecord = await appendAskMessage('user', question, null, requestContext, null, null, false, '', '', {noMemory}, requestHistoryKey);
    // The recovery marker must never point at a question that has not reached the database yet.
    // Otherwise a refresh in this tiny window could incorrectly treat the task as abandoned.
    const questionSave = askHistorySaveQueues.get(requestHistoryKey);
    if (questionSave) await questionSave;
    task.questionId=questionRecord.id;
    if (getAskContextCaseLink(requestContext) && getAskHistoryKey(askContext) === requestHistoryKey) {
      askHistorySelections[getAskHistoryWorkspace()] = 'cases';
      syncAskContextToActiveTab();
      renderAskHistoryIndex();
    }
    if (task.cancelled) return;
    savePendingAskTask({
      requestId: progressRequestId,
      historyKey: requestHistoryKey,
      questionId: questionRecord.id,
      context: requestContext,
      model: selectedModel,
      startedAt: task.startedAt,
    });

    // Loading chrome belongs only to the currently visible conversation.
    const loadingExtra = requestContext?.type === 'combined'
      ? `（正在检索 ${[askCombinedSummary(requestContext), ...selectedMcpLabels].join(' + ')}，随后统一归纳…）`
      : ['case_files', 'local_attachments'].includes(requestContext?.type) ? '（正在读取所选文件…）'
      : requestContext?.type === 'fada' ? '（正在检索所选法答网答问并核对原文…）' : requestSourceMode === 'case_database' ? (Number(requestContext?.caseId) > 0 ? '（正在查询所选案件与已关联的一张网资料…）' : '（正在查询全部案件与一张网资料…）') : requestSourceMode.startsWith('direct_ai') ? '（AI 正在回答…）' : requestSourceMode === 'local_only'
      ? '（正在仅基于本地知识库检索…）'
      : requestSourceMode === 'public_web_cases'
      ? '（正在检索' + (caseChoice?.providers.length ? askCaseChannelLabel(caseChoice) : '网络公开裁判文书') + '并核对案号…）'
      : selectedMcpLabels.length
      ? `（正在从 ${selectedMcpLabels.join('、')} MCP 检索…）`
      : requestSourceMode === 'aluris_only'
      ? '（正在拆解争点、检索正反案例并核验权威原文…）'
      : (requestSourceMode === 'national_law_only'
        ? '（正在仅从国家法规库 MCP 检索现行法条…）'
        : (requestSourceMode === 'mcp_both'
          ? '（正在同时检索法随案例库与国家法规库 MCP…）'
          : (ASK_SLOW_MODELS.has(selectedModel) ? '（深度推理中，约需 15–30 秒…）' : '')));
    task.loadingExtra=loadingExtra;
    if (getAskHistoryKey(askContext)===requestHistoryKey) syncAskConversationView();
    const formData = new FormData();
    formData.append('question', requestSourceMode === 'case_database' ? buildCaseAiFocusedQuestion(question, requestContext) : question);
    formData.append('model', selectedModel);
    if (nationalLookupOnly) formData.append('national_lookup_only', 'true');
    if (reasoningEffort) formData.append('reasoning_effort', reasoningEffort);
    formData.append('source_mode', requestContext?.type === 'combined' ? 'combined' : requestSourceMode);
    if (requestMcpSources.includes('quark_drive')) formData.append('quark_items', JSON.stringify(requestQuarkScope?.items || []));
    if (caseChoice?.providers.length) {
      formData.append('case_channel', caseChoice.channel);
      formData.append('case_mcp_sources', caseChoice.providers.join(','));
      formData.append('case_mcp_consent', 'true');
    }
    formData.append('memory_enabled', questionRecord.noMemory ? 'false' : 'true');
    if (requestSourceMode === 'case_database' && Number(requestContext?.caseId) > 0) {
      formData.append('focus_case_id', String(Number(requestContext.caseId)));
    }
    formData.append('history_key', requestHistoryKey);
    formData.append('current_message_id', questionRecord.id);
    if (requestSkillId && requestSourceMode !== 'case_database') formData.append('skill_id', requestSkillId);

    let apiUrl = '/api/ask';

    if (requestContext?.type === 'combined') {
      // 组合问答：一次请求同时取证三个来源，回答内统一引用。
      apiUrl = '/api/ask-combined';
      formData.append('sources', requestKinds.join(','));
      if (requestKinds.includes('web') && requestSearchProvider) formData.append('search_provider', requestSearchProvider);
      if (requestContext.caseHub) formData.append('case_hub', 'true');
    if (requestPresetId) formData.append('case_preset_id', requestPresetId);
    if (requestStance) formData.append('case_stance', requestStance);
      if (requestContext.caseHub && requestContext.mcpSources?.length) formData.append('case_mcp_sources', requestContext.mcpSources.join(','));
      if (requestKinds.includes('knowledge')) {
        formData.append('kb_scope', JSON.stringify(requestKbScope));
      }
      if (requestKinds.includes('fada') && Array.isArray(requestContext.fada?.ids)) {
        formData.append('fada_ids', requestContext.fada.ids.join(',') || '__empty__');
      }
      if (requestKinds.includes('files')) {
        const files = requestContext.files || {};
        const isLocalUpload = files.type === 'local_attachments';
        formData.append('files_kind', isLocalUpload ? 'local' : 'case');
        if (isLocalUpload) {
          formData.append('session_id', files.sessionId || '');
          formData.append('file_ids', JSON.stringify((files.files || []).map(file => String(file.id))));
        } else {
          formData.append('focus_case_id', String(Number(files.caseId || 0)));
          formData.append('paths', JSON.stringify(files.paths || []));
        }
        appendAskFileAccess(formData, files);
      }
    } else if (requestContext?.type === 'fada') {
      apiUrl = '/api/fada-ask';
      // A sentinel preserves an explicitly empty selection on the legacy form API.
      if (requestContext.ids !== null) formData.append('scope_ids', requestContext.ids?.join(',') || '__empty__');
    } else if (requestSourceMode.startsWith('mcp:') || ['aluris_only', 'national_law_only', 'mcp_both', 'direct_ai', 'direct_ai_web', 'public_web_cases'].includes(requestSourceMode)) {
      apiUrl = '/api/ask';
    } else if (requestContext && requestContext.type === 'article') {
      // 文章内问答模式
      apiUrl = '/api/ask-article';
      formData.append('article_id', requestContext.id);
    } else if (requestContext && requestContext.type === 'tag') {
      // 标签模式
      apiUrl = '/api/ask-tag';
      formData.append('tag', requestContext.tag);
    } else if (requestContext && requestContext.type === 'category') {
      // 二级目录模式
      apiUrl = '/api/ask-category';
      formData.append('category_id', requestContext.catId);
    } else if (requestContext && requestContext.type === 'domain') {
      // 专业领域模式
      apiUrl = '/api/ask-domain';
      formData.append('domain', requestContext.domain);
    } else if (requestContext && requestContext.type === 'author') {
      // 作者模式
      apiUrl = '/api/ask-author';
      formData.append('author', requestContext.author);
    } else if (requestContext && requestContext.type === 'section') {
      // 一级目录模式：走全库 /api/ask（范围太广，用全库接口）
      apiUrl = '/api/ask';
    } else if (requestContext && requestContext.type === 'results') {
      // 当前检索结果模式：后端按文章 ID 白名单严格限制检索和引用范围
      apiUrl = '/api/ask';
      formData.append('article_ids', requestKbScope.ids.join(','));
    } else if (requestContext && requestContext.type === 'case_files') {
      apiUrl = `/api/case-manager/cases/${Number(requestContext.caseId || 0)}/local-files/ask`;
      formData.append('paths', JSON.stringify(requestContext.paths || []));
      formData.append('include_authoritative', requestContext.includeAuthoritative ? 'true' : 'false');
      formData.append('include_public_web', requestContext.includePublicWeb ? 'true' : 'false');
      appendAskFileAccess(formData, requestContext);
    } else if (requestContext && requestContext.type === 'local_attachments') {
      apiUrl = '/api/ai-ask/local-files/ask';
      formData.append('session_id', requestContext.sessionId || '');
      formData.append('file_ids', JSON.stringify((requestContext.files || []).map(file => String(file.id))));
    }
    // 否则走全库 /api/ask

    // 无论哪种范围模式都携带 request_id，以便“停止生成”时通知后端中断任务
    formData.append('request_id', progressRequestId);
    startAskProgressPolling(progressRequestId);

    const streamed = apiUrl === '/api/ask' && requestSourceMode === 'direct_ai'
      && typeof ReadableStream !== 'undefined' && typeof Response !== 'undefined' && 'body' in Response.prototype;
    const options = {method:'POST', body:formData, signal:task.controller.signal};
    const responsePromise = formData.has('case_read_mode')
      ? fetchAskWithCaseConsent(apiUrl, options, () => sameFolder() && askConversationTasks.get(requestHistoryKey) === task, task)
      : fetch(streamed ? '/api/ask-stream' : apiUrl, options);
    task.dispatched=true;
    if (!supplement && sameDraft()) {
      input.value = '';
      autoResizeAskInput(input);
      saveAskDraft(input);
    }
    const response = await responsePromise;

    if (task.cancelled) return;
    if (!streamed && getAskHistoryKey(askContext)===requestHistoryKey) removeAskLoading();

    if (response.status === 499) {
      await appendAskMessage('ai', '⏹ 任务已停止，未生成回答', null, requestContext, null, null, false, '', progressRequestId, {error:true}, requestHistoryKey);
      const saved = askHistorySaveQueues.get(requestHistoryKey);
      if (saved) await saved;
      clearPendingAskTask(progressRequestId);
      return;
    }

    if (!response.ok) {
      const errData = await response.json().catch(() => ({}));
      const detail = errData.detail;
      const errMsg = typeof detail === 'string' ? detail : Array.isArray(detail)
        ? detail.map(item => item?.msg || '输入参数无效').join('；')
        : detail?.code === 'CASE_OCR_CONSENT_REQUIRED' ? '需重新确认扫描页，请重新提问。'
        : detail?.code === 'OCR_CONSENT_REQUIRED' ? '所选文件需要先授权文字识别，请重新选择文件并确认。'
        : `请求失败（${response.status}）`;
      await appendAskMessage('ai', `⚠️ ${errMsg}`, null, requestContext, null, null, false, selectedModel, progressRequestId, {error:true}, requestHistoryKey);
      const saved = askHistorySaveQueues.get(requestHistoryKey);
      if (saved) await saved;
      clearPendingAskTask(progressRequestId);
      return;
    }

    const data = streamed ? await readAskStream(response, task) : await response.json();
    if (streamed && getAskHistoryKey(askContext)===requestHistoryKey) removeAskLoading();
    if (task.cancelled) return;
    // 来源标签：文章模式 = 该文章，标签模式 = 检索到的文章列表，全库模式 = 相关文章
    const sources = (data.sources && data.sources.length ? data.sources : null)
      || (data.external_sources && data.external_sources.length ? data.external_sources : null)
      || (data.article_title ? [{ id: data.article_id, title: data.article_title }] : []);
    const citedSources = data.cited_sources || null;
    const trace = Array.isArray(data.research_trace)
      ? data.research_trace.map((step, index) => `（第 ${index + 1} 步）${step}`).join('\n') : '';
    // 只保存后端返回的客观检索步骤；reasoning_content 属模型内部草稿，不能展示或导出。
    const reasoning = trace || null;
    const isReasoningModel = data.is_reasoning_model || false;
    if (data.memory_saved?.length) showToast('已更新长期记忆，可在“长期记忆”面板查看', 'success');
    const savedAnswer = await appendAskMessage('ai', askAnswerWithCoverage(data), sources, requestContext, citedSources, reasoning, isReasoningModel, data.model_used || selectedModel, progressRequestId, data, requestHistoryKey);
    if (data.quark_drive_error && driveOnly && getAskHistoryKey(askContext) === requestHistoryKey && !input.value &&
        /授权|登录|安装|组件|准备夸克网盘|Node\.js|Skill/.test(data.quark_drive_error)) {
      input.value = originalInput;
      autoResizeAskInput(input);
      saveAskDraft(input);
      showAskQuarkChoices(beginAskQuarkLookup(input), '请先检查夸克网盘连接，再重新发送。', [], true);
    }
    const finalSave = askHistorySaveQueues.get(requestHistoryKey);
    if (finalSave) await finalSave;
    clearPendingAskTask(progressRequestId);
    if (caseChoice?.channel === 'public' && savedAnswer && data.case_search_offer && !task.cancelled) {
      setTimeout(() => offerAskCaseSupplement(savedAnswer.id, data.case_search_offer, requestHistoryKey), 0);
    }
    if (requestSourceMode.includes('yuandian') || selectedMcpLabels.length || caseChoice?.providers.includes('yuandian_case')) {
      refreshAskYuandianBalance(true);
    }

    // 如果后端触发了备用模型，提示用户
    if (data.model_used && data.model_used !== selectedModel && data.model_used !== '夸克网盘 AI 助手') {
      const fallbackLabel = ASK_MODEL_LABELS[data.model_used] || data.model_used;
      showToast(`⚡ 当前模型暂不可用，已自动切换为 ${fallbackLabel} 完成回答`, 'warning');
    }

  } catch (e) {
    if (getAskHistoryKey(askContext)===requestHistoryKey) removeAskLoading();
    // Only a local stop owns cancellation. The server may finish a disconnected stream.
    if (e?.name === 'AbortError' && task.controller.signal.aborted) return;
    if (!task.questionId) {
      if (questionRecord) {
        const remaining = (askHistoryCache.get(requestHistoryKey) || []).filter(item => item.id !== questionRecord.id);
        askHistoryCache.set(requestHistoryKey, remaining);
        if (getAskHistoryKey(askContext) === requestHistoryKey) {
          document.querySelectorAll('#ask-chat-area [data-msg-id]').forEach(node => {
            if (node.dataset.msgId === questionRecord.id) node.remove();
          });
          renderAskHistoryIndex(document.getElementById('ask-history-search-input')?.value || '');
        }
      }
      const reason = e?.status === 409 ? '对话已在其他窗口更新，请先复制草稿，再重新打开对话。'
        : e?.status === 401 || e?.status === 403 ? '登录状态已失效，请先复制草稿，再重新登录。'
        : e?.status ? `保存失败（${e.status}），请稍后重试。` : '连接暂不可用，请稍后重试。';
      showToast(`问题尚未发送，输入已保留。${reason}`, 'error'); return;
    }
    if (e?.askTerminal) {
      await appendAskMessage('ai', `⚠️ ${e.message}`, null, requestContext, null, null, false, selectedModel, progressRequestId, {error:true}, requestHistoryKey);
      const saved=askHistorySaveQueues.get(requestHistoryKey);
      try { if (saved) await saved; return; }
      catch (saveError) { e = saveError; }
    }
    // A conflicting save needs a reload. Polling cannot repair a stale revision.
    if (e?.status === 409) return;
    task.recovered=true;
    task.loadingExtra='（连接已中断，正在确认原任务状态；可以切换其他对话）';
    if (getAskHistoryKey(askContext)===requestHistoryKey) syncAskConversationView();
    startAskProgressPolling(task.requestId);
  } finally {
    if (!task.stopping && !task.recovered) finishAskConversationTask(task);
    syncAskAccountBalance(true);
    if (getAskHistoryKey(askContext)===requestHistoryKey) input.focus();
  }
}
