(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const records = window.StellaCaseTaskResults;
  const byline = job => job?.generated_by ? '由 ' + job.generated_by + ' 生成' : '';
  const icon = name => `<svg class="workflow-icon" aria-hidden="true"><use href="#wf-${name}"/></svg>`;
  const scrollBehavior = () => matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const state = {caseId: Number(new URLSearchParams(location.search).get('case_id') || 0), kind: 'timeline', caseTitle:'', sources: [], draftPath: '', tasks: [], job: null, busy: false, sequence: 0, timelineSequence:0, recordSelection:0, timer: null, drafts: new Map(), reviewDirty: false, factReference:null};
  const displayTime=value=>{const date=new Date(value);return Number.isNaN(date.getTime())?String(value||''):date.toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});};
  const statusNames = {queued:'排队中',running:'办理中',completed:'已交付',failed:'失败',cancelled:'已停止',interrupted:'已中断'};
  const resultNames = {supported:'AI初核支持',contradicted:'AI初核矛盾',not_found:'未找到出处',inference:'推断／待核'};
  const reviewNames = {pending:'待复核',confirmed:'确认初核',rejected:'否定初核',amended:'需修改'};
  let timelineGlow = null, timelineGlowHost = null, timelineGlowGeneration = 0;
  let timelineGlowStopped = Promise.resolve(), timelineCompletionTransition = null;
  async function api(url, options = {}) {
    const response = await fetch(url, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = new Error(typeof data.detail === 'string' ? data.detail : `操作失败（${response.status}）`);
      error.status = response.status;
      throw error;
    }
    return data;
  }
  const send = async (url, method, body) => {
    const job = state.job;
    if (job?.delivery && (url.startsWith(base()+'/'+job.id+'/') && !url.endsWith('/timeline-open') ||
        body?.plan_id===job.id || body?.parent_timeline_id===job.id || body?.reselect_timeline_id===job.id)) {
      await records.commit(job);
    }
    return api(url, {method, headers:{'Content-Type':'application/json'},body:JSON.stringify(body || {})});
  };
  const base = (id = state.caseId) => `/api/case-workflows/cases/${id}/tasks`;
  function toast(text) { $('toast').textContent = text; $('toast').classList.add('visible'); clearTimeout(toast.timer); toast.timer = setTimeout(() => $('toast').classList.remove('visible'), 4000); }
  function busy(value) {
    state.busy = value;
    for (const id of ['visualizationMode', 'agentMode', 'researchMode', 'caseSearch', 'caseTitleSwitch',
      'factMode', 'bookMode', 'timelineMode', 'knowledgeMode', 'pleadingsMode', 'organizeCase', 'caseMultiView', 'knowledgePosition', 'knowledgeFocus',
      'draft', 'ocrConsent', 'chooseSources', 'closeMaterials', 'clearDraftFile', 'workflowBack', 'workflowNew']) {
      $(id).disabled = value;
    }
    syncSubmitAvailability();
    $('detail').querySelectorAll('input, textarea, button').forEach(element => {
      if (value) {
        element.dataset.busyDisabled = String(element.disabled);
        element.disabled = true;
      } else if (element.dataset.busyDisabled !== undefined) {
        element.disabled = element.dataset.busyDisabled === 'true';
        delete element.dataset.busyDisabled;
      }
    });
    evidencePlan.setBusy(value);
    updateSourceCount();
    syncTimelineToolbar();
  }
  const picker = ApexCasePicker.attach({input:$('caseSearch'),menu:$('caseResults'),value:state.caseId,onSelect:item => selectCase(item)});
  function closeCasePicker(restoreFocus = false) {
    const open = !$('casePickerPopover').hidden;
    $('casePickerPopover').hidden = true;
    $('caseTitleSwitch').setAttribute('aria-expanded', 'false');
    picker.close();
    $('caseSearch').value = state.caseTitle;
    picker.setValue(state.caseId);
    if (open && restoreFocus) $('caseTitleSwitch').focus({preventScroll:true});
  }
  $('caseMultiView').addEventListener('click', () => {
    if (!state.caseId || !state.caseTitle) return $('caseTitleSwitch').click();
    window.StellaOrganizerEntry.openView(state.caseId, 'kinds', '', {title:state.caseTitle});
  });
  $('organizeCase').addEventListener('click', () => {
    if (!state.caseId || !state.caseTitle) return $('caseTitleSwitch').click();
    window.StellaOrganizerEntry.open({caseId:state.caseId, title:state.caseTitle});
  });
  $('caseTitleSwitch').addEventListener('click', () => {
    if (!$('casePickerPopover').hidden) return closeCasePicker();
    $('casePickerPopover').hidden = false;
    $('caseTitleSwitch').setAttribute('aria-expanded', 'true');
    $('caseSearch').focus();
  });
  $('caseSearch').addEventListener('focus', () => { if (state.caseId) $('caseSearch').select(); });
  $('caseSearch').addEventListener('keydown', event => {
    if (event.key === 'Escape' && !event.defaultPrevented) {
      closeCasePicker(true);
      event.preventDefault();
    }
  });
  for (const type of ['pointerdown', 'focusin']) {
    document.addEventListener(type, event => {
      if (event.target.closest('#caseTitleSwitch,#casePickerPopover,#caseResults')) return;
      if (!$('casePickerPopover').hidden) closeCasePicker();
    });
  }
  function openCaseHubKnowledge(scope) {
    if (!state.caseId) return toast('请先选择案件');
    if (parent === window) return toast('请在 Stella 主窗口中使用知识库+');
    let timelinePaths;
    if (!scope && state.kind === 'timeline') {
      timelinePaths = [...new Set((state.job?.kind === 'timeline' && state.job.status === 'completed' ? state.job.sources || [] : [])
        .map(source => source.path).filter(path => typeof path === 'string' && path))];
      // Without a finished timeline use the same smart case scope as the other workspaces.
      if (timelinePaths.length > 100 || (!timelinePaths.length && $('timelineDiscovery').dataset.state === 'folder')) {
        scope = 'knowledge_only';
      }
      if (!timelinePaths.length || scope) timelinePaths = undefined;
    }
    parent.postMessage({type:'apex:case-hub-knowledge',version:1,caseId:state.caseId,caseTitle:state.caseTitle,scope,timelinePaths}, location.origin);
  }
  const research = StellaCaseResearchWorkbench.attach({ $, api, send, esc, icon, toast, openAsk: openCaseHubKnowledge });
  // Capture only the active form at the moment of handoff. No model, OCR,
  // ranking, earlier reviews or native task settings travel with this draft.
  function caseTask({paths = [], text = '', content = '', name = '补充材料.txt', diagramTemplates}) {
    if (!state.caseId || state.busy) return;
    const selected = [...new Set(paths)];
    if (selected.length > 200 || selected.includes('__CASE_ROOT__')) return toast('请重新选择具体材料');
    return {kind:'case_workflow', workflow:state.kind, caseId:state.caseId, caseTitle:state.caseTitle,
      paths:selected, text, diagramTemplates, attachment:content.trim() ? {name,text:content} : null};
  }
  function knowledgeTask(paths, content, question, position) {
    return caseTask({paths, content, text:[question, position && '我方立场：' + position].filter(Boolean).join('\n')});
  }
  window.StellaCaseTaskEntry?.($('caseResearchGenerateAI'), () => caseTask({
    text:$('caseResearchInstruction').value.trim(), content:$('caseResearchIssues').value, name:'案件要点草稿.txt'
  }));
  window.StellaCaseTaskEntry?.($('submit'), () => {
    const {kind, sources, draftPath} = state;
    if (kind === 'timeline') {
      const adding = !state.timelineRegenerate && completedTimeline();
      const paths = adding ? sources.filter(path=>!state.job.sources.some(row=>row.path===path)) : sources;
      const parties = paths.filter(path=>state.sourceParties?.[path]).map(path=>path+'（'+state.sourceParties[path]+'）');
      return caseTask({paths, text:[adding && '请提取本次新增材料中的事件。',
        parties.length && '材料来源：' + parties.join('、')].filter(Boolean).join('\n')});
    }
    const content = draftPath ? '' : $('draft').value;
    if (kind === 'knowledge_match') return knowledgeTask(sources,content,$('knowledgeFocus').value,$('knowledgePosition').value);
    const paths = draftPath ? [draftPath,...sources] : sources;
    if (kind === 'material_analysis') return caseTask({paths, content:$('draft').value, text:$('agentGoal').value.trim()});
    if (kind === 'fact_check' || kind === 'evidence_book') {
      const name = kind === 'fact_check' ? '待核对文书' : '拟提交文书';
      return caseTask({paths, content, name:name+'.txt', text:draftPath ? name+'：'+draftPath : ''});
    }
  });
  let visualization;
  const separateMode = () => ['case_research', 'case_visualization'].includes(state.kind);
  function syncVisualization() {
    const root = $('caseVisualization');
    root.hidden = state.kind !== 'case_visualization' || !state.caseTitle;
    $('visualizationActions').hidden = root.hidden;
    if (root.hidden) return;
    const caseContext = {caseId:state.caseId, caseTitle:state.caseTitle};
    if (visualization) {
      visualization.activate(caseContext);
    } else {
      visualization = window.CaseVisualization.mount(root, {...caseContext, toast, actions:$('visualizationActions'),
        chooseFolder:chooseVisualizationFolder, chooseFiles:chooseVisualizationFiles, caseTask});
    }
  }
  let visualizationFileSelection;
  const visualizationFileDialog = $('visualizationFiles');
  const visualizationFileFrame = $('visualizationFilePicker');
  function chooseVisualizationFiles({paths,limit}) {
    if (!state.caseId || visualizationFileSelection) return Promise.resolve(null);
    const id = state.caseId;
    const opener = document.activeElement;
    $('visualizationFilesScope').textContent = `可勾选不同文件夹里的材料，再一起添加。${paths.length ? `已指定 ${paths.length} 份，` : ''}一次最多使用 ${limit} 份材料。`;
    $('visualizationFilesError').hidden = true;
    visualizationFileDialog.showModal();
    const result = new Promise(resolve => {
      visualizationFileSelection = {id, paths, limit, resolve, opener};
    });
    visualizationFileFrame.src = `/case-files?case_id=${id}&workflow_picker=1&title=${encodeURIComponent(state.caseTitle)}`;
    return result;
  }
  function syncVisualizationFileVisibility() {
    const selection = visualizationFileSelection;
    if (selection) visualizationFileFrame.contentWindow?.postMessage({type:'apex:workflow-visibility',version:1,
      caseId:selection.id, active:visualizationFileDialog.open && window.ApexLifecycle?.active !== false}, location.origin);
  }
  $('visualizationFilesClose').onclick = () => visualizationFileDialog.close();
  visualizationFileDialog.addEventListener('close', () => {
    const selection = visualizationFileSelection;
    if (!selection) return;
    visualizationFileSelection = null;
    visualizationFileFrame.removeAttribute('src');
    selection.resolve(selection.finalPaths || null);
    if (selection.opener?.isConnected) selection.opener.focus({preventScroll:true});
  });
  addEventListener('message', event => {
    const selection = visualizationFileSelection, data = event.data;
    if (!selection || !visualizationFileDialog.open || event.origin !== location.origin ||
        event.source !== visualizationFileFrame.contentWindow || data?.version !== 1 ||
        Number(data.caseId) !== selection.id || selection.id !== state.caseId) return;
    if (data.type === 'apex:workflow-picker-ready') {
      visualizationFileFrame.contentWindow.postMessage({type:'apex:workflow-status',version:1,caseId:selection.id,
        statuses:{},categories:[{code:'source',name:'添加到本次图稿'}],allowFolders:false,aiOnly:true,allowMultiple:true},location.origin);
      syncFileTheme();
      syncVisualizationFileVisibility();
      return;
    }
    if (data.type !== 'apex:workflow-assign' || data.itemCode !== 'source' || !Array.isArray(data.paths)) return;
    const added = data.paths.filter(path => typeof path === 'string');
    if (!added.length) return;
    const finalPaths = [...new Set([...selection.paths,...added])];
    if (finalPaths.length > selection.limit) {
      $('visualizationFilesError').textContent = `一次最多使用 ${selection.limit} 份材料，请缩小所选范围。`;
      $('visualizationFilesError').hidden = false;
      return;
    }
    selection.finalPaths = finalPaths;
    visualizationFileDialog.close();
  });
  function chooseVisualizationFolder() {
    const id = state.caseId;
    const dialog = $('visualizationFolder');
    const form = $('visualizationFolderForm');
    const input = $('visualizationFolderPath');
    const error = $('visualizationFolderError');
    const controls = [...form.querySelectorAll('input,button')];
    const endpoint = `/api/case-manager/cases/${id}/folder-binding`;
    let saved = false;
    error.hidden = true;
    input.value = '';
    async function bind(pick) {
      controls.forEach(element => element.disabled = true);
      error.hidden = true;
      try {
        const selected = pick ? await send(`${endpoint}/select`, 'POST') : {folder_path:input.value.trim()};
        if (selected.cancelled || id !== state.caseId || !dialog.open) return;
        if (!selected.folder_path) throw new Error('请输入案件文件夹路径');
        await send(endpoint, 'PUT', {folder_path:selected.folder_path});
        saved = true;
        delete $('filePicker').dataset.caseId;
        dialog.close();
      } catch (failure) {
        error.textContent = failure.status === 501 && pick ? '当前系统无法打开文件夹选择器，请填写完整路径。' : failure.message;
        error.hidden = false;
      } finally {
        controls.forEach(element => element.disabled = false);
        if (dialog.open && !error.hidden) input.focus();
      }
    }
    $('visualizationFolderCancel').onclick = () => dialog.close();
    $('visualizationFolderPicker').onclick = () => bind(true);
    form.onsubmit = event => { event.preventDefault(); bind(false); };
    dialog.oncancel = event => { if (input.disabled) event.preventDefault(); };
    const result = new Promise(resolve => dialog.addEventListener('close', () => resolve(saved), {once:true}));
    dialog.showModal();
    return result;
  }
  $('caseHubBack').addEventListener('click', () => {
    if (parent !== window) parent.postMessage({type: 'apex:case-hub-back', version: 1}, location.origin);
    else if (document.referrer.startsWith(location.origin + '/') && history.length > 1) history.back();
    else location.assign('/case-manager?tab=home');
  });
  $('knowledgePlus').addEventListener('click', () => openCaseHubKnowledge());
  function syncModeUrl() {
    records?.select(state.caseId,state.kind);
    const params = new URLSearchParams(location.search);
    if (state.caseId) params.set('case_id', state.caseId);
    if (state.kind === 'material_analysis') params.set('mode', 'tasks');
    else if (state.kind === 'case_research') params.set('mode', 'research');
    else if (state.kind === 'case_visualization') params.set('mode', 'visualization');
    else if (state.kind !== 'timeline') params.set('mode', {fact_check:'fact',evidence_book:'evidence',knowledge_match:'knowledge'}[state.kind]);
    else params.delete('mode');
    const query = params.toString();
    history.replaceState(null, '', query ? `?${query}` : location.pathname);
    if (parent !== window) parent.postMessage({
      type:'apex:case-workflow-mode-changed', version:1,
      caseId:state.caseId, mode:params.get('mode') || ''
    }, location.origin);
  }
  function syncFilePickerCase() {
    const frame = $('filePicker');
    if (separateMode() || !state.caseTitle || frame.dataset.caseId === String(state.caseId)) return;
    frame.dataset.caseId = state.caseId;
    frame.classList.add('picker-loading');
    frame.src = `/case-files?case_id=${state.caseId}&workflow_picker=1&title=${encodeURIComponent(state.caseTitle)}`;
  }
  function syncFilePickerVisibility() {
    const frame = $('filePicker');
    const caseId = Number(frame.dataset.caseId);
    if (!caseId) return;
    const active = caseId === state.caseId && !separateMode() && window.ApexLifecycle?.active !== false
      && (state.kind !== 'timeline' || $('inputStage').open);
    frame.contentWindow?.postMessage({type:'apex:workflow-visibility',version:1,caseId,active},location.origin);
  }
  const contextBar=document.querySelector('.case-bar');
  let titleCause = '';
  let titleFrame = 0;
  function updateCaseTitle() {
    const field = $('caseTitleName');
    if (!state.caseTitle || !field.isConnected || !field.clientWidth) return;
    field.textContent = state.caseTitle;
    if (field.scrollWidth <= field.clientWidth + 1) return;

    let parties = state.caseTitle;
    let cause = '';
    const between = parties.match(/\s*(?:之间的|间的)\s*(.+)$/);
    if (between) {
      cause = between[1].trim();
      parties = parties.slice(0, between.index);
    } else if (titleCause && parties.endsWith(titleCause)) {
      cause = titleCause;
      parties = parties.slice(0, -titleCause.length).replace(/[、，,\s]+$/, '');
    }
    const pieces = parties.split(/(\s*(?:诉|、|，|,)\s*)/);
    const count = Math.ceil(pieces.length / 2);
    if (count < 2) return;
    const space = /\s/.test(pieces[1]) ? ' ' : '';
    for (let omitted = 1; omitted <= Math.min(3, count - 1); omitted++) {
      const retained = pieces.slice(0, (count - omitted) * 2 - 1).join('').trimEnd();
      field.textContent = retained + space + '等' + cause;
      if (field.scrollWidth <= field.clientWidth + 1) return;
    }
  }
  function scheduleCaseTitle() {
    cancelAnimationFrame(titleFrame);
    titleFrame = requestAnimationFrame(updateCaseTitle);
  }
  new ResizeObserver(scheduleCaseTitle).observe(document.querySelector('.case-bar-title'));
  document.fonts?.ready.then(scheduleCaseTitle);
  function updateContextOffset(){
    const style=getComputedStyle(contextBar);
    const offset=style.position==='sticky'?Math.ceil(contextBar.getBoundingClientRect().height+(parseFloat(style.top)||0)+16):16;
    document.documentElement.style.setProperty('--workflow-context-offset',`${offset}px`);
    requestAnimationFrame(syncTimelinePosition);
  }
  function syncTimelinePosition() {
    const active = state.kind === 'timeline' && !$('detailPanel').hidden;
    const bar = contextBar.getBoundingClientRect();
    const railHeight = active && $('detail').querySelector('.timeline-rail')?.offsetHeight;
    const legendHeight = active && $('detail').querySelector('.timeline-legend')?.offsetHeight;
    const bounds = active && $('detail').querySelector('.timeline-list')?.getBoundingClientRect();
    const style = document.documentElement.style;
    style.setProperty('--timeline-editor-offset', `${Math.max(8, Math.ceil(bar.bottom + 8))}px`);
    if (railHeight) style.setProperty('--timeline-index-height', `${railHeight}px`);
    if (legendHeight) style.setProperty('--timeline-legend-height', `${legendHeight}px`);
    if (bounds) {
      style.setProperty('--timeline-editor-left', `${Math.max(12, Math.round(bounds.left))}px`);
      style.setProperty('--timeline-editor-right', `${Math.max(12, Math.round(innerWidth - bounds.right))}px`);
      style.setProperty('--timeline-editor-lane', `${Math.max(220, Math.floor(bounds.width / 2 - 12))}px`);
    }
  }
  new ResizeObserver(updateContextOffset).observe(contextBar);
  addEventListener('resize',syncTimelinePosition,{passive:true});
  let positionFrame=0;addEventListener('scroll',()=>{if(positionFrame)return;positionFrame=requestAnimationFrame(()=>{positionFrame=0;syncTimelinePosition();});},{passive:true});
  const workspaceModes = {
    fact_check: {
      action:'核对新文书', submit:'开始核对', setup:'提交前，查一查文书里的错漏', document:'1　要检查的内容',
      choose:'选择本案文书', sources:'2　用来核对的证据', add:'选择对照材料',
      intro:'可以查整份文书，也可以只贴一句话。AI 会标出与材料有出入、找不到依据的地方，供你对照原文。',
    },
    evidence_book: {
      action:'新建证据目录', submit:'生成目录草稿', setup:'给这份文书配一套证据', document:'拟提交的文书',
      choose:'选择拟提交的文书', sources:'准备编入证据册的文件', add:'加入证据文件',
      intro:'先拟出编号和证明内容，再调整顺序、确认页码。',
    },
    knowledge_match: {
      action:'新建检索', submit:'查找关联文章', setup:'这次要研究什么问题？',
      sources:'本案材料', add:'添加文书或材料',
    },
  };
  const workspaceKey = () => `${state.caseId}:${state.kind}`;
  const workspaceRecords = new Map();
  let timelineIntake = null;
  let materialsRole = '';
  let materialsTrigger = null;
  function syncSubmitAvailability() {
    $('submit').disabled = state.busy || !state.caseId ||
      (state.kind === 'timeline' && (!timelineIntake || timelineIntake.pending.size > 0 || !state.sources.length));
    if (state.kind === 'timeline') {
      $('workspaceInputs').inert = state.busy;
      $('filePicker').inert = state.busy;
      $('timelineIntakeClose').disabled = state.busy;
    }
  }
  function workspaceInput() {
    return {
      sources:[...state.sources], draftPath:state.draftPath, draft:$('draft').value,
      position:$('knowledgePosition').value, focus:$('knowledgeFocus').value,
      ocr:$('ocrConsent').checked, reference:state.factReference,
      timelineMaterials:state.timelineMaterials,
      parties:{...state.sourceParties},
    };
  }
  function saveWorkspaceInput() {
    if (!state.caseTitle || separateMode()) return;
    state.drafts.set(workspaceKey(), {...workspaceInput(), previousEvidenceIntake:state.previousEvidenceIntake});
  }
  function restoreWorkspaceInput(saved = state.drafts.get(workspaceKey()) || {}) {
    state.sources = saved.sources || [];
    state.draftPath = saved.draftPath || '';
    state.factReference = saved.reference || null;
    state.timelineMaterials = saved.timelineMaterials || null;
    state.previousEvidenceIntake = saved.previousEvidenceIntake || null;
    state.sourceParties = saved.parties || {};
    $('draft').value = saved.draft || '';
    $('knowledgePosition').value = saved.position || '';
    $('knowledgeFocus').value = saved.focus || '';
    $('ocrConsent').checked = Boolean(saved.ocr);
  }
  function clearPickerSelection() {
    $('filePicker').contentWindow?.postMessage({type:'apex:workflow-clear-selection',version:1,caseId:state.caseId}, location.origin);
  }
  function setMaterialsPicker(role, trigger = null) {
    if (materialsRole && materialsRole !== role) clearPickerSelection();
    materialsRole = role;
    const legacy = state.kind === 'timeline';
    $('materialsPicker').hidden = !legacy && !role;
    $('timelineDuplicateNotice').hidden = true;
    $('closeMaterials').hidden = legacy;
    $('workspaceInputs').closest('.work-grid').classList.toggle('with-picker', Boolean(role));
    for (const [id, value] of [['chooseDraft','draft'],['chooseSources','source']]) {
      $(id).setAttribute('aria-expanded', String(role === value));
    }
    $('materialsTitle').textContent = legacy ? '选择材料' : role === 'draft' ?
      (state.kind === 'evidence_book' ? '选择拟提交的文书' : '选择要检查的文书') : '从案件文件夹选材料';
    $('materialsHint').textContent = legacy ? '勾选后自动加入已选材料，可随时调整来源。' :
      role === 'draft' ? ($('draft').value.trim() ? '选定文件后，本次将使用该文件。' : '一次选择一份文书。') : '可跨文件夹勾选多份材料，再一起添加。';
    sendPickerRoles();
    if (trigger) {
      materialsTrigger = trigger;
      $('closeMaterials').focus({preventScroll:true});
      $('materialsPicker').scrollIntoView({block:'nearest',behavior:scrollBehavior()});
    } else if (!role) {
      materialsTrigger = null;
    }
  }
  function closeMaterialsPicker() {
    const trigger = materialsTrigger;
    setMaterialsPicker('');
    trigger?.focus({preventScroll:true});
  }
  $('chooseDraft').onclick = () => {
    $('draftOptions').open = false;
    setMaterialsPicker('draft', $('chooseDraft'));
  };
  $('chooseSources').onclick = () => setMaterialsPicker('source', $('chooseSources'));
  $('closeMaterials').onclick = closeMaterialsPicker;
  $('draftOptions').addEventListener('toggle', () => {
    if ($('draftOptions').open && materialsRole === 'draft') setMaterialsPicker('');
    if (state.kind==='fact_check' && $('draftOptions').open && !$('draft').value && $('draftOptions').contains(document.activeElement)) $('draft').focus();
  });
  function workspaceJobs() {
    return state.tasks.filter(row => belongsToWorkspace(row)).sort((a,b) =>
      String(b.created_at || '').localeCompare(String(a.created_at || '')));
  }
  function belongsToWorkspace(job) {
    return job && (job.kind === state.kind || (state.kind === 'evidence_book' && job.kind === 'evidence_plan'));
  }
  function showWorkspaceComposer() {
    state.workspaceView = 'compose';
    $('workspaceHistory').open = false;
    $('detailPanel').hidden = true;
    evidencePlan.hide();
    $('inputStage').hidden = false;
    $('inputStage').open = true;
    document.body.classList.remove('reviewing-result');
    setMaterialsPicker('');
    renderTasks();
  }
  function openWorkspaceJob(job) {
    if (!belongsToWorkspace(job)) return;
    if (state.kind === 'knowledge_match') window.StellaCaseKnowledge.cancelBriefLoad();
    state.workspaceView = 'record';
    workspaceRecords.set(workspaceKey(), job.id);
    state.job = job.kind === 'fact_check' ? structuredClone(job) : job;
    $('inputStage').open = false;
    $('inputStage').hidden = true;
    $('workspaceHistory').open = false;
    setMaterialsPicker('');
    if (job.kind === 'evidence_plan' && job.status === 'completed') {
      $('detailPanel').hidden = true;
      evidencePlan.load(job);
    } else {
      evidencePlan.hide();
      renderDetail();
    }
    renderTasks();
  }
  // Reuse the file selection only. Each submission checks the active originals again.
  function previousCheckFiles() {
    if (state.kind !== 'fact_check' || state.sources.length) return null;
    const job = state.tasks.find(item => ['fact_check','timeline'].includes(item.kind)
      && item.status==='completed' && item.case_id === state.caseId);
    if (job?.delivery || !job?.sources?.length || job.sources.length>40 ||
        job.sources.some(file=>!file.path || file.source_kind==='external_file' || file.path===state.draftPath)) return null;
    return job;
  }
  function updateCheckFiles() {
    const previous = previousCheckFiles(), button = $('reuseCheckFiles');
    button.hidden = !previous;
    button.disabled = state.busy;
    if (!previous) return;
    button.textContent = '沿用'+(previous.kind==='timeline'?'时间轴':'上次核对')+'的 '+previous.sources.length+' 份材料';
    button.title = previous.sources.map(file=>file.path).join('\n');
  }
  $('reuseCheckFiles').onclick = () => {
    const previous = previousCheckFiles();
    if (!previous || state.busy) return;
    const paths = previous.sources.map(file=>file.path);
    state.sources = paths;
    state.timelineMaterials = previous.kind==='timeline'
      ? {id:previous.id, revision:previous.revision, paths:[...paths]} : null;
    clearPickerSelection();
    closeMaterialsPicker();
    renderInputs();
    $('chooseSources').focus({preventScroll:true});
    toast('已列出上次所用的材料，可移出不需要的文件。');
  };
  function latestCompletedFact() {
    return state.tasks.filter(row => row.kind === 'fact_check' && row.status === 'completed' && row.draft?.trim())
      .sort((a,b) => String(b.created_at || '').localeCompare(String(a.created_at || '')))[0];
  }
  function matchesFactReview(reference) {
    return Boolean(reference && !state.draftPath && reference.draft.trim() === $('draft').value.trim() &&
      state.sources.length === reference.sources.length &&
      reference.sources.every(row => state.sources.includes(row.path)));
  }
  function updateEvidenceReuse() {
    if (state.kind !== 'evidence_book') return;
    const latest = latestCompletedFact();
    const reference = state.factReference;
    const offer = latest && !reference && !state.draftPath && !$('draft').value.trim() && !state.sources.length;
    $('reuseFactForEvidence').hidden = !offer;
    $('evidencePreviousFact').textContent = latest ? [
      latest.draft_source?.path?.split('/').pop() || '已核对的文书',
      displayTime(latest.created_at),
      `${latest.sources.length} 份材料`,
    ].join(' · ') : '';
    $('evidenceReuseState').hidden = !reference;
    $('evidenceReuseState').textContent = !reference ? '' : matchesFactReview(reference) ?
      '已载入核对用的文书和材料。提交前可更新为拟提交版本。' : '文书或材料已修改，将按当前内容重新核对。';
    $('discardEvidenceReview').hidden = !matchesFactReview(reference);
    $('restoreEvidenceIntake').hidden = !state.previousEvidenceIntake;
    $('discardEvidenceReview').disabled = $('restoreEvidenceIntake').disabled = state.busy;
  }
  $('discardEvidenceReview').onclick = () => {
    if (state.busy) return;
    state.factReference = null;
    updateEvidenceReuse();
    $('submit').focus({preventScroll:true});
  };
  $('restoreEvidenceIntake').onclick = () => {
    if (!state.previousEvidenceIntake || state.busy) return;
    restoreWorkspaceInput(state.previousEvidenceIntake);
    $('draftOptions').open = !state.draftPath && Boolean($('draft').value.trim());
    renderInputs();
    $('formTitle').focus({preventScroll:true});
  };
  function useFactForEvidence(job) {
    if (state.kind !== 'evidence_book') setMode('evidence_book');
    const paths = job.sources.map(row => row.path);
    const sameInput = matchesFactReview(job) && paths.every((path, index) => path === state.sources[index]);
    if (!sameInput && !state.previousEvidenceIntake && (state.draftPath || $('draft').value.trim() || state.sources.length)) {
      state.previousEvidenceIntake = workspaceInput();
    }
    state.factReference = job;
    state.sources = paths;
    state.draftPath = '';
    $('draft').value = job.draft;
    if (!sameInput) $('ocrConsent').checked = false;
    $('draftOptions').open = false;
    renderInputs();
    showWorkspaceComposer();
    $('formTitle').focus({preventScroll:true});
    window.scrollTo(0, 0);
  }
  $('reuseFactForEvidence').onclick = () => {
    const job = latestCompletedFact();
    if (job && !state.busy && !state.reviewDirty && !evidencePlan.hasUnsavedChanges()) useFactForEvidence(job);
  };
  $('workflowNew').onclick = () => {
    if (state.busy || state.reviewDirty || evidencePlan.hasUnsavedChanges()) return toast('请先保存当前修改');
    showWorkspaceComposer();
    $(state.kind === 'knowledge_match' ? 'knowledgeFocus' : 'formTitle').focus({preventScroll:true});
  };
  $('workflowBack').onclick = () => {
    const records = workspaceJobs();
    openWorkspaceJob(records.find(row => row.id === workspaceRecords.get(workspaceKey())) || records[0]);
  };
  function selectCase(item, {restored=false} = {}) {
    if(state.reviewDirty||evidencePlan.hasUnsavedChanges()){closeCasePicker(true);return toast('请先保存复核意见或编排草稿，再切换案件');}
    if (Number(item.id) !== state.caseId && research.hasDraft()) {
      closeCasePicker(true);
      return toast('请先保存或取消案件要点修改');
    }
    stopTimelineGlow();
    timelineIntake = null;
    document.body.classList.remove('timeline-progress-active');
    evidencePlan.captureEntries();
    saveWorkspaceInput();
    state.factReference = null;
    closeTimelineHistory();
    if ($('timelineRename').open) $('timelineRename').close();
    state.caseId = Number(item.id);
    state.sequence++;
    state.job = null;
    state.reviewDirty = false;
    evidencePlan.hide();
    restoreWorkspaceInput();
    evidencePlan.reset();
    state.tasks = [];
    state.workspaceView = null;
    $('workspaceHistory').open = false;
    state.timelineRegenerate=false;
    state.selectedHistory=false;
    state.timelineSides={};
    state.timelinePartySubjects={};
    state.timelineLocations={};
    state.locationsJob=null;
    state.caseTitle = ApexCasePicker.caseName(item);
    titleCause = String(item.case_type || '').trim();
    const titleSuffix = state.caseTitle.endsWith('案件') ? '中台' : '案件中台';
    $('caseTitleName').textContent = state.caseTitle;
    $('caseTitleSuffix').textContent = titleSuffix;
    $('caseTitleSwitch').title = `${state.caseTitle}${titleSuffix} · 切换案件`;
    $('caseTitleSwitch').setAttribute('aria-label', `${state.caseTitle}${titleSuffix}，切换案件`);
    scheduleCaseTitle();
    closeCasePicker();
    closeTimelinePopovers();
    syncModeUrl();
    $('empty').hidden = true; $('work').hidden = separateMode(); $('detailPanel').hidden = true;document.body.classList.remove('reviewing-result');
    syncFilePickerCase();
    closePreview();
    configureWorkspace();
    window.StellaAgentTasks.setCase(state.caseId);
    renderInputs();
    research.setCase(state.caseId);
    if (state.kind === 'timeline') activateTimeline({restored});
    else if (!separateMode()) refresh();
    busy(false);
    if (parent !== window) parent.postMessage({type:'apex:case-workflow-case-selected',version:1,caseId:state.caseId,caseTitle:item.title || ''}, location.origin);
  }
  function setMode(kind) {
    closeTimelineHistory();
    if (kind !== 'timeline') {
      stopTimelineGlow();
      document.body.classList.remove('timeline-progress-active');
    }
    if (kind !== state.kind) {
      if (kind === 'timeline') state.tasks = [];
      clearPickerSelection();
      timelineIntake = null;
      state.timelineRegenerate = false;
      if (state.kind === 'knowledge_match') window.StellaCaseKnowledge.invalidate();
      saveWorkspaceInput();
      state.kind = kind;
      state.selectedHistory=false;
      restoreWorkspaceInput();
      state.job = null;
      evidencePlan.reset();
      state.workspaceView = null;
    }
    state.sequence++;
    closeTimelinePopovers();
    closePreview();
    requestAnimationFrame(updateContextOffset);
    $('timelineDiscovery').hidden = true;
    syncConfirmationPickerVisibility();
    $('detailPanel').hidden = true;
    evidencePlan.hide();
    document.body.classList.remove('reviewing-result');
    clearTimeout(state.timer);
    syncModeUrl();
    research.setActive(kind === 'case_research');
    const modes = {researchMode:'case_research',visualizationMode:'case_visualization',agentMode:'material_analysis',timelineMode:'timeline',knowledgeMode:'knowledge_match',factMode:'fact_check',bookMode:'evidence_book'};
    for (const [id, mode] of Object.entries(modes)) $(id).setAttribute('aria-pressed', String(kind === mode));
    configureWorkspace();
    window.StellaAgentTasks.setActive(kind === 'material_analysis');
    syncFilePickerCase();
    renderInputs();
    syncTimelineToolbar();
  }
  function configureWorkspace() {
    const kind = state.kind;
    const workspace = workspaceModes[kind];
    const material = kind === 'material_analysis';
    const timeline = kind === 'timeline';
    const researchMode = kind === 'case_research';
    const knowledge = kind === 'knowledge_match';
    const fact = kind === 'fact_check';
    const evidence = kind === 'evidence_book';
    const needsDraft = kind === 'fact_check' || kind === 'evidence_book';
    const caseReady = Boolean(state.caseTitle);
    for (const [name, active] of Object.entries({'workspace-mode':!!workspace,'fact-mode':fact,'evidence-intake-mode':evidence,'knowledge-intake-mode':knowledge,'timeline-mode':timeline,'material-mode':material,'case-research-mode':researchMode,'case-visualization-mode':kind === 'case_visualization'})) {
      document.body.classList.toggle(name, active);
    }
    $('work').hidden = separateMode() || !caseReady;
    $('empty').hidden = caseReady;
    $('empty').textContent = '先选择案件。';
    $('workflowToolbar').hidden = !workspace;
    $('workspaceHistory').open = false;
    $('inputStage').hidden = Boolean(workspace);
    $('inputStage').open = !workspace;
    $('agentOptions').hidden = !material;
    $('knowledgeOptions').hidden = !knowledge;
    $('knowledgeEntry').hidden = !knowledge;
    if (!knowledge) document.querySelector('.form').append($('analysisActions'));
    $('factIntake').hidden = !fact;
    $('evidenceIntake').hidden = !evidence;
    $('analysisIntake').hidden = !material;
    $('workspaceInputs').hidden = fact || evidence || material || knowledge;
    $(fact ? 'factDraftMount' : evidence ? 'evidenceDraftMount' : 'workspaceInputs').append($('documentSection'));
    $(fact ? 'factSourceMount' : evidence ? 'evidenceSourceMount' : material ? 'analysisSourceMount' : 'workspaceInputs').append($('sourceSection'));
    $('analysisFocusMount').append($('agentOptions'));
    $('documentSection').hidden = !needsDraft;
    $('chooseSources').hidden = timeline;
    if (caseReady || separateMode()) updateMaterialVision();
    else $('ocrConsent').closest('label').hidden = true;
    const draftOptions = $('draftOptions');
    if (needsDraft) $('documentSection').append(draftOptions);
    else $('sourceSection').append(draftOptions);
    draftOptions.hidden = timeline;
    draftOptions.open = Boolean($('draft').value.trim());
    draftOptions.querySelector('summary').textContent = needsDraft ? '粘贴文书' : material ? '粘贴材料文字' : '粘贴文书或材料摘录';
    $('draftLabel').textContent = needsDraft ? '文书正文' : '材料文字';
    $('draft').placeholder = fact ? '粘贴要查的一句话、一段或整份文书' : needsDraft ? '粘贴需要处理的文书正文，保留原有分段。' : '粘贴本次要处理的文字。';
    $('documentTitle').textContent = workspace?.document || '';
    $('formTitle').textContent = workspace?.setup || (material ? '这批材料里，先找什么？' : '确认材料来源');
    $('formIntro').textContent = workspace?.intro || '';
    $('sourceTitle').textContent = workspace?.sources || (material ? '本次要读的材料' : '用于提取事件的材料');
    $('chooseSourcesLabel').textContent = workspace?.add || '从案件文件选材料';
    $('sourceCount').hidden = false;
    $('inputStageTitle').textContent = timeline ? '时间轴材料' : '本次办理材料';
    $('submit').textContent = workspace?.submit || (material ? '开始分析这批材料' : '启动 AI 识别并生成时间轴');
    const disclosure = kind === 'knowledge_match' ?
      '研究问题、所选材料与候选知识库文章片段将发送至当前配置的 AI 模型。' :
      material ? '所选文件和粘贴的文字将发送至所选模型。' : '所选文书与材料内容将发送至当前配置的 AI 模型。';
    $('analysisDisclosure').textContent = window.StellaCaseTaskEntry ? '直接提交时，'+disclosure+' 展开箭头可改用任务中心。' : disclosure;
    if (knowledge) window.StellaCaseKnowledge.mountIntake({mount:$('knowledgeEntry'), api, currentCase:()=>state.caseId, hasSources:()=>state.sources.length > 0,
      currentComposer:()=>state.kind==='knowledge_match' && state.workspaceView==='compose'});
    if (workspace) {
      $('workspaceTitle').textContent = $({fact_check:'factMode',evidence_book:'bookMode',knowledge_match:'knowledgeMode'}[kind]).textContent;
      $('workflowNewLabel').textContent = workspace.action;
      renderTasks();
    }
    setMaterialsPicker('');
    syncSubmitAvailability();
    syncVisualization();
    syncFilePickerVisibility();
  }
  function switchMode(kind) {
    if (state.kind === kind) return;
    if (state.reviewDirty || evidencePlan.hasUnsavedChanges()) return toast('请先保存或撤销当前修改');
    setMode(kind);
    window.scrollTo(0, 0);
    if (kind === 'timeline') activateTimeline();
    else if (!separateMode()) refresh();
  }
  $('agentMode').onclick = () => switchMode('material_analysis');
  document.addEventListener('stella-agent-copy',event=>{
    if(state.kind!=='material_analysis'||event.detail.caseId!==state.caseId||state.busy)return;
    state.sources=event.detail.paths;state.draftPath='';$('draft').value=event.detail.draft;
    renderInputs();$('inputStage').open=true;$('agentGoal').focus();
  });
  $('knowledgeMode').onclick = () => switchMode('knowledge_match');
  function openPleadings() {
    const draft = state.caseId
      ? caseTask({paths:state.sources.filter(path => path !== '__CASE_ROOT__')})
      : {kind:'case_workflow', caseId:0, paths:[]};
    if (!draft) return;
    draft.workflow='pleadings';
    if (window.parent!==window) {
      parent.postMessage({type:'apex:workbuddy-draft',version:1,draft}, location.origin);
    } else {
      const child=window.open('/workbuddy-manager','stella-drafting');
      if (!child) return toast('请允许打开本机任务中心。');
      const relay=e=>{
        if(e.source!==child||e.origin!==location.origin||e.data?.type!=='apex:pleading-ready') return;
        window.removeEventListener('message',relay);
        child.postMessage({type:'apex:pleading-compose',draft},location.origin);
      };
      window.addEventListener('message',relay);
      window.setTimeout(()=>window.removeEventListener('message',relay),30000);
    }
  }
  $('pleadingsMode').onclick = openPleadings;
  $('factMode').onclick = () => switchMode('fact_check');
  $('bookMode').onclick = () => switchMode('evidence_book');
  $('researchMode').onclick = () => switchMode('case_research');
  $('visualizationMode').onclick = () => switchMode('case_visualization');
  document.addEventListener('stella-agent-model-change', () => {
    if (state.kind === 'material_analysis' && state.caseId) updateMaterialVision();
  });
  function syncFileTheme() {
    const dark = document.documentElement.classList.contains('dark-mode') || document.documentElement.dataset.theme === 'dark';
    for (const id of ['inlinePreview', 'filePicker', 'sourcePreview', 'visualizationFilePicker']) $(id).contentWindow?.postMessage({type:'theme',dark},location.origin);
  }
  $('inlinePreview').addEventListener('load',syncFileTheme);
  $('filePicker').addEventListener('load',()=>{syncFileTheme();sendPickerRoles();syncFilePickerVisibility();});
  new MutationObserver(syncFileTheme).observe(document.documentElement,{attributes:true,attributeFilter:['class','data-theme']});
  function sendPickerRoles() {
    if (separateMode()) return;
    const roles = state.kind==='material_analysis' ? [{code:'source',name:'分析这些材料',description:'固定本次分析范围 · 可多选'}] : state.kind === 'knowledge_match' ? [{code:'source',name:'分析这些材料的关联知识',description:'法律文书或证据 · 可多选，不要求另选文书'}] : state.kind === 'timeline'
      ? [{code:'source',name:'添加材料',description:'选择后可确认来源方'}]
      : state.kind === 'fact_check'
      ? [{code:'draft',name:'核对这份文书的事实',description:'起诉状、申请书、答辩状等 · 选一份'}, {code:'source',name:'用这些材料核对文书',description:'合同、付款凭证、往来记录等 · 可多选'}]
      : [{code:'draft',name:'按这份定稿文书编排',description:'定稿起诉状、申请书、答辩状等 · 选一份'}, {code:'source',name:'把这些材料列为候选证据',description:'审阅后决定编册内容与选页 · 可多选'}];
    const categories = materialsRole ? roles.filter(role => role.code === materialsRole) : roles;
    $('filePicker').contentWindow?.postMessage({type:'apex:workflow-status',version:1,caseId:state.caseId,statuses:{},
      categories,allowFolders:state.kind==='timeline',allowMultiple:categories.length===1&&categories[0].code==='source',
      timelineSelection:timelineIntake && timelinePickerSelection(),
      analyzedPaths:timelineIntake ? [...timelineIntake.inherited] : []}, location.origin);
  }
  addEventListener('message', event => {
    if (event.origin !== location.origin || event.source !== $('filePicker').contentWindow || event.data?.version !== 1 || Number(event.data.caseId) !== state.caseId) return;
    if (event.data.type === 'apex:workflow-picker-ready') {$('filePicker').classList.remove('picker-loading');return sendPickerRoles();}
    if (event.data.type === 'apex:workflow-selection') {
      if (event.data.changes && timelineIntake && $('inputStage').open) changeTimelineSelection(timelineIntake, event.data.changes);
      return;
    }
    if (event.data.type !== 'apex:workflow-assign' || state.busy || separateMode() || !Array.isArray(event.data.paths)) return;
    const role = materialsRole;
    const intake = $('inputStage');
    if (!role || role !== event.data.itemCode || intake.hidden || !intake.open) return;
    const paths = [...new Set(event.data.paths.filter(path => typeof path === 'string'))];
    if(!paths.length)return;
    evidencePlan.captureEntries();
    if (event.data.itemCode === 'draft') {
      if (paths.length !== 1) return toast('请选择一份法律文书');
      if (state.kind==='fact_check' && state.sources.includes(paths[0]))
        return toast('这份文件已用作证据。请先从对照材料中移出，再选为待查文书。');
      state.draftPath = paths[0];
      if (materialsRole === 'draft') closeMaterialsPicker();
    } else if (event.data.itemCode === 'source') {
      if (state.kind==='fact_check' && paths.includes(state.draftPath))
        return toast('不能用文书本身证明自己的内容。请取消勾选这份文书，再添加证据。');
      const selected = [...new Set([...state.sources,...paths])];
      if (selected.length > 40) return toast('一次最多40份材料，本次未加入');
      state.sources = selected;
    }
    else return;
    clearPickerSelection();
    renderInputs();

  });
  let materialVisionSequence = 0;
  async function updateMaterialVision() {
    const sequence = ++materialVisionSequence;
    const checkbox = $('ocrConsent');
    const label = checkbox.closest('label');
    label.hidden = true;
    if (!state.caseId || separateMode()) return;
    const model = state.kind === 'material_analysis' ? window.StellaAgentTasks.currentModel() : '';
    try {
      const result = await api(`/api/case-workflows/timeline-model-capability?model=${encodeURIComponent(model)}`,{cache:'no-store'});
      if (sequence !== materialVisionSequence) return;
      label.hidden = result.vision !== false;
      if (label.hidden) checkbox.checked = false;
    } catch (_) { /* Consent stays hidden until the active model is known. */ }
  }
  const cloudOcrAuthorized = () => !$('ocrConsent').closest('label').hidden && $('ocrConsent').checked;
  function timelinePickerSelection(scope = timelineIntake) {
    return {paths:scope.selected ? [...scope.selected] : state.sources, folders:[...scope.folders]};
  }
  function syncTimelineChecks(scope = timelineIntake) {
    if (!scope || scope.pending.size) return;
    const frame = $(scope.selected ? 'timelineConfirmPicker' : 'filePicker');
    frame.contentWindow?.postMessage({type:'apex:workflow-selection', version:1,
      caseId:state.caseId, ...timelinePickerSelection(scope)}, location.origin);
  }
  function timelineNotice(message, scope = timelineIntake) {
    const notice = $(scope?.selected ? 'timelineConfirmNotice' : 'timelineDuplicateNotice');
    notice.hidden = !message;
    notice.textContent = message;
  }
  function rememberTimelineSelection() {
    timelineIntake.undo = {paths:[...state.sources], parties:{...state.sourceParties}, folders:new Set(timelineIntake.folders)};
  }
  function removeTimelineSources(paths, scope = timelineIntake) {
    const matches = file => paths.some(path => file === path || file.startsWith(path + '/'));
    if (!scope.selected && state.sources.some(matches)) rememberTimelineSelection();
    for (const path of scope.pending.keys()) if (matches(path)) scope.pending.delete(path);
    for (const folder of scope.folders) {
      if (matches(folder) || paths.some(path => path.startsWith(folder + '/'))) scope.folders.delete(folder);
    }
    if (scope.selected) {
      for (const path of scope.selected) if (matches(path)) scope.selected.delete(path);
      scope.renderList();
    } else {
      state.sources = state.sources.filter(path => !matches(path));
      renderInputs();
    }
    syncTimelineChecks(scope);
  }
  // Only one local classifier runs per picker. Unchecking cancels a path
  // even while a folder walk or document header read is still in flight.
  async function changeTimelineSelection(scope, {added, removed, folders}) {
    if (state.busy || scope.busy) return;
    const current = () => scope === timelineIntake || (scope === state.timelineConfirmation && currentTimeline(scope.id,scope.sequence));
    const report = message => timelineNotice(message,scope);
    const update = scope.selected ? scope.renderList : renderInputs;
    report('');
    if (removed.length) removeTimelineSources(removed,scope);
    for (const path of added) {
      if (!scope.inherited.has(path)) scope.pending.set(path, folders.includes(path));
    }
    if (!scope.pending.size || scope.running) return;
    scope.running = true;
    $(scope.selected ? 'timelineConfirmStart' : 'submit').disabled = true;
    while (scope.pending.size) {
      const paths = [...scope.pending.keys()];
      report('正在核对文件和来源…');
      try {
        const result = await send(`/api/case-workflows/cases/${state.caseId}/timeline-classify`, 'POST', {paths});
        if (!current()) return;
        const requested = paths.filter(path => scope.pending.has(path));
        const items = result.items.filter(row => requested.some(path => row.path === path || row.path.startsWith(path+'/')));
        const selected = scope.selected || new Set(state.sources);
        const fresh = items.filter(row => !scope.inherited.has(row.path) && !selected.has(row.path));
        const left = Math.max(0, 40 - scope.inherited.size - selected.size);
        if (fresh.length > left) {
          report(`本次新增 ${fresh.length} 份，超出上限，未加入。还可选 ${left} 份，请缩小范围。`);
        } else {
          if (fresh.length && scope.selected) {
            const known = new Set(scope.items.map(item => item.path));
            for (const row of fresh) {
              scope.selected.add(row.path);
              if (!known.has(row.path)) scope.items.push(row);
            }
          } else if (fresh.length) {
            rememberTimelineSelection();
            for (const row of fresh) {
              state.sources.push(row.path);
              state.sourceParties[row.path] ??= row.party === '待确认' ? '' : row.party;
            }
            resetTimelineFilters();
          }
          for (const path of requested) {
            if (scope.pending.get(path) && items.some(row => row.path.startsWith(path+'/') && !scope.inherited.has(row.path))) scope.folders.add(path);
          }
          const skipped = items.length - fresh.length;
          report(skipped ? `已跳过 ${skipped} 份已分析或已选材料。` :
            requested.length && !items.length ? '没有可加入的文件，请选择可识别的材料。' : '');
        }
      } catch (error) {
        if (!current()) return;
        report(error.message);
      }
      for (const path of paths) scope.pending.delete(path);
      update();
    }
    scope.running = false;
    syncTimelineChecks(scope);
  }
  function resetTimelineFilters() {
    $('timelineSourceSearch').value = '';
    $('timelineUnassigned').setAttribute('aria-pressed','false');
    $('sources').scrollTop = 0;
  }
  function timelineSourceParty(path) {
    return state.sourceParties[path] || '待确认';
  }
  function filteredTimelineSources() {
    const query = $('timelineSourceSearch').value.trim().toLowerCase();
    const pending = $('timelineUnassigned').getAttribute('aria-pressed') === 'true';
    return state.sources.filter(path => (!pending || timelineSourceParty(path) === '待确认') && path.toLowerCase().includes(query));
  }
  function sourcePartyMenu(path, count) {
    const party = path && timelineSourceParty(path);
    const label = path ? `${path}，来源为${party}，更改来源` : `批量设置所列 ${count} 份材料的来源`;
    return `<summary class="button small ${path ? '' : 'text-button'}" aria-label="${esc(label)}" title="${esc(label)}" data-pending="${party==='待确认'}">${esc(party || '批量设置')}${icon('chevron')}</summary>
      <div class="timeline-source-menu timeline-party-options">
        ${path ? '' : `<strong>将所列 ${count} 份材料的来源改为</strong>`}
        ${['我方','对方','待确认','原告方','被告方','申请人','被申请人','上诉人','被上诉人'].map(choice =>
          `<button type="button" class="button small" data-source-party="${choice}" aria-pressed="${choice===party}">${choice}</button>`).join('')}
      </div>`;
  }
  function renderTimelineSources() {
    const scope = timelineIntake;
    const count = state.sources.length;
    const unassigned = state.sources.filter(path => timelineSourceParty(path) === '待确认').length;
    if (!unassigned) $('timelineUnassigned').setAttribute('aria-pressed','false');
    const filtered = filteredTimelineSources();
    const shown = filtered.length;
    $('timelineReviewFiles').textContent = `已选材料 ${count}`;
    $('sourceCount').textContent = `${count} / ${scope.limit}`;
    $('timelineUnassigned').textContent = `来源待确认 ${unassigned}`;
    $('timelineUnassigned').disabled = !unassigned;
    $('timelineClearSources').disabled = !shown;
    $('timelineClearSources').textContent = shown === count ? '清空' : `移出 ${shown} 份`;
    $('timelineUndoSources').hidden = !scope.undo;
    $('timelineBatchParty').hidden = shown < 2;
    $('timelineBatchParty').open = false;
    $('timelineBatchParty').innerHTML = shown >= 2 ? sourcePartyMenu('', shown) : '';
    $('sources').innerHTML = filtered.map(path => {
      const slash = path.lastIndexOf('/');
      const name = path.slice(slash + 1);
      const parent = slash < 0 ? '案件根目录' : path.slice(0, slash);
      return `<div class="timeline-source-choice" data-source-path="${esc(path)}">
        <button type="button" class="timeline-confirm-file" title="预览 ${esc(path)}" aria-label="预览 ${esc(path)}"><strong>${esc(name)}</strong><small>${esc(parent)}</small></button>
        <details>${sourcePartyMenu(path)}</details>
        <button class="button small text-button icon-button" type="button" data-remove-path="${esc(path)}" aria-label="移出 ${esc(path)}" title="移出本次选择"><i class="apex-close-icon apex-close-icon-sm" aria-hidden="true"></i></button>
      </div>`;
    }).join('') || (count
      ? '<div class="timeline-sources-empty">没有匹配的已选材料<button class="button small" type="button" data-reset-search>显示全部</button></div>'
      : `<div class="timeline-sources-empty">${icon('document')}<strong>还没有选择材料</strong><span>在案件文件中勾选，材料会出现在这里。</span></div>`);
    syncSubmitAvailability();
  }
  function setTimelinePane(review) {
    $('inputStage').classList.toggle('review-sources',review);
    $('timelineBrowseFiles').setAttribute('aria-pressed',String(!review));
    $('timelineReviewFiles').setAttribute('aria-pressed',String(review));
  }
  $('timelineBrowseFiles').onclick = () => setTimelinePane(false);
  $('timelineReviewFiles').onclick = () => setTimelinePane(true);
  $('timelineSourceSearch').oninput = () => { $('sources').scrollTop = 0; renderTimelineSources(); };
  $('timelineUnassigned').onclick = event => {
    const filter = event.currentTarget;
    filter.setAttribute('aria-pressed',String(filter.getAttribute('aria-pressed') !== 'true'));
    $('sources').scrollTop = 0;
    renderTimelineSources();
  };
  $('timelineClearSources').onclick = () => removeTimelineSources(filteredTimelineSources());
  $('timelineUndoSources').onclick = () => {
    const {paths,parties,folders} = timelineIntake.undo;
    timelineIntake.undo = null;
    timelineIntake.folders = folders;
    state.sources = paths;
    state.sourceParties = parties;
    timelineNotice('');
    resetTimelineFilters();
    renderInputs();
    syncTimelineChecks();
  };
  function closeSourceMenu() {
    if (!timelineIntake) return;
    const menu = $('sourceSection').querySelector('details[open]:not(#draftOptions)');
    if (menu) menu.open = false;
  }
  function placeSourceMenu() {
    if (!timelineIntake) return;
    const menu = $('sourceSection').querySelector('details[open]:not(#draftOptions)');
    if (!menu) return;
    const choices = menu.querySelector('.timeline-source-menu');
    const anchor = menu.querySelector('summary').getBoundingClientRect();
    const list = $('sources').getBoundingClientRect();
    if (menu !== $('timelineBatchParty') && (anchor.bottom <= list.top || anchor.top >= list.bottom)) return closeSourceMenu();
    choices.style.left = `${Math.max(8, Math.min(anchor.right - choices.offsetWidth, innerWidth - choices.offsetWidth - 8))}px`;
    choices.style.top = `${anchor.bottom + choices.offsetHeight + 12 < innerHeight ? anchor.bottom + 4 : anchor.top - choices.offsetHeight - 4}px`;
  }
  $('sourceSection').addEventListener('toggle', placeSourceMenu, true);
  for (const type of ['pointerdown','focusin']) {
    document.addEventListener(type, event => {
      if (timelineIntake && !event.target.closest('#sourceSection details[open]')) closeSourceMenu();
    });
  }
  $('sources').addEventListener('scroll',placeSourceMenu);
  window.addEventListener('resize',closeSourceMenu);
  window.addEventListener('scroll',placeSourceMenu);
  window.addEventListener('blur',closeSourceMenu);
  $('sourceSection').addEventListener('click', event => {
    if (!timelineIntake || state.busy) return;
    const row = event.target.closest('.timeline-source-choice');
    const party = event.target.closest('[data-source-party]');
    if (row && event.target.closest('.timeline-confirm-file')) {
      previewIntakeFile(row.dataset.sourcePath, row.querySelector('.timeline-confirm-file'));
    } else if (party) {
      rememberTimelineSelection();
      const paths = row ? [row.dataset.sourcePath] : filteredTimelineSources();
      for (const path of paths) state.sourceParties[path] = party.dataset.sourceParty;
      renderInputs();
      const next = row && [...$('sources').children].find(item => item.dataset.sourcePath === paths[0]);
      (next?.querySelector('summary') || $('timelineSourceSearch')).focus({preventScroll:true});
    } else if (event.target.closest('[data-remove-path]')) {
      const index = [...$('sources').children].indexOf(row);
      removeTimelineSources([row.dataset.sourcePath]);
      const next = $('sources').children[index] || $('sources').lastElementChild;
      (next.querySelector('[data-remove-path]') || $('timelineUndoSources')).focus({preventScroll:true});
    } else if (event.target.closest('[data-reset-search]')) {
      resetTimelineFilters();
      renderTimelineSources();
      $('timelineSourceSearch').focus();
    }
  });
  function renderInputs() {
    if (state.kind === 'timeline') {
      if (timelineIntake) renderTimelineSources();
      else $('sources').replaceChildren();
    } else $('sources').innerHTML = state.sources.map((path,index) => `<div class="source-row"><span title="${esc(path)}">${esc(path.split('/').pop())}</span><button class="button small" type="button" data-remove-source="${index}">移出</button></div>`).join('') || `<p class="note">${state.kind==='material_analysis'?'尚未添加文件':state.kind==='knowledge_match'?'尚未添加文件':state.kind==='evidence_book'?'可选合同、付款记录、往来邮件等原件。':'合同、回单、聊天记录等，最多 40 份。'}</p>`;
    $('draftFile').textContent = state.draftPath.split('/').pop();
    $('draftFile').title = state.draftPath;
    $('draftFileRow').hidden = !state.draftPath;
    $('draftOptions').hidden = state.kind === 'timeline' || Boolean(state.draftPath);
    updateSourceCount();
    evidencePlan.updateLayout();
  }
  function updateSourceCount(){
    const pasted = Boolean($('draft').value.trim());
    const textAsSource = pasted && ['material_analysis','knowledge_match'].includes(state.kind);
    if (state.timelineMaterials) {
      const paths = state.timelineMaterials.paths.filter(path => state.sources.includes(path));
      state.timelineMaterials = paths.length ? { ...state.timelineMaterials, paths } : null;
    }
    const fromTimeline = state.timelineMaterials?.paths.length || 0;
    if (state.kind !== 'timeline') $('sourceCount').textContent = `${state.sources.length} 份${textAsSource ? ' · 已粘贴文字' : ''}${fromTimeline ? ` · ${fromTimeline} 份来自时间轴` : ''}`;
    $('factExample').hidden = state.kind!=='fact_check' || Boolean(state.draftPath || pasted || state.sources.length);
    updateCheckFiles();
    $('documentState').textContent = state.draftPath ? '已选文书' : pasted ? '已粘贴正文' : '';
    if (state.kind === 'fact_check' || state.kind === 'evidence_book') {
      $('draftOptions').querySelector('summary').textContent = pasted ? '查看或编辑文书正文' : state.kind==='fact_check' ? '粘贴一句或整段' : '粘贴文书';
    }
    updateEvidenceReuse();
    if (state.kind==='fact_check') {
      $('chooseSourcesLabel').textContent=state.sources.length?'再加材料':'选择对照材料';
      $('draftLabel').textContent='粘贴要检查的内容';
    }
    $('chooseDraft').disabled = state.busy;
    $('chooseDraftLabel').textContent = state.draftPath ? '更换文书' : pasted ? '改用文书文件' :
      workspaceModes[state.kind]?.choose || '从案件文件选择';
  }
  $('draft').addEventListener('input',()=>{updateSourceCount();evidencePlan.updateLayout();});
  $('sources').onclick=event=>{const button=event.target.closest('[data-remove-source]');if(button&&!state.busy){evidencePlan.captureEntries();state.sources.splice(Number(button.dataset.removeSource),1);renderInputs();}};
  $('clearDraftFile').onclick = () => {
    state.draftPath = '';
    renderInputs();
    $('draftOptions').open = Boolean($('draft').value.trim());
    ($('draftOptions').open ? $('draft') : $('chooseDraft')).focus({preventScroll:true});
  };
  function closeTimelineFilter() {
    $('timelineTopFilters').hidden = true;
    if ($('refresh').hasAttribute('aria-expanded')) $('refresh').setAttribute('aria-expanded', 'false');
  }
  $('inputStage').addEventListener('toggle',()=>{
    if ($('inputStage').open) closeTimelineFilter();
    if (state.kind === 'timeline') syncFilePickerVisibility();
  });
  addEventListener('blur',()=>{if(document.activeElement===$('filePicker'))closeTimelineFilter();});
  $('submit').onclick = async () => {
    if (state.busy || !state.caseId) return;
    if(state.reviewDirty||evidencePlan.hasUnsavedChanges())return toast('请先保存复核意见或编排草稿，再交办新任务');
    if(state.kind==='material_analysis'){
      if(!state.sources.length&&!state.draftPath&&!$('draft').value.trim())return toast('请添加文件或粘贴材料文字');
      const calls=Number($('agentMaxCalls').value);
      if(!Number.isInteger(calls)||calls<1||calls>120){$('agentAdvanced').open=true;$('agentMaxCalls').focus();return toast('请求上限请填写1至120之间的整数');}
      busy(true);
      try{await window.StellaAgentTasks.submit({paths:state.sources,draftPath:state.draftPath,draft:$('draft').value,ocr:cloudOcrAuthorized()});}
      finally{busy(false);}
      return;
    }
    const draft = state.draftPath ? '' : $('draft').value;
    const hasText = Boolean(draft.trim());
    const questionOnly = state.kind === 'knowledge_match' && !state.sources.length && !hasText && !state.draftPath
      && Boolean($('knowledgeFocus').value.trim());
    if (workspaceModes[state.kind]) {
      if (state.kind !== 'knowledge_match' && !state.draftPath && !hasText) {
        $('chooseDraft').focus();
        return toast('请选择一份文书，或粘贴文书正文');
      }
      if (!state.sources.length && !hasText && state.kind === 'knowledge_match' && !questionOnly) {
        $('knowledgeFocus').focus();
        return toast('请输入想研究的问题，或附上本案材料');
      }
      if (!state.sources.length && state.kind !== 'knowledge_match') {
        $('chooseSources').focus();
        return toast(state.kind === 'fact_check' ? '请选择至少一份能和文书对照的材料' : '请加入至少一份要编排的证据文件');
      }
    }
    evidencePlan.captureEntries(); const id = state.caseId;
    const reference=state.factReference;
    const referenceId = matchesFactReview(reference) ? reference.id : '';
    const payload = {reference_task_id:referenceId,knowledge_position:$('knowledgePosition').value,knowledge_focus:$('knowledgeFocus').value,kind:state.kind==='knowledge_match'?'knowledge_match':state.kind==='timeline'?'timeline':state.kind==='fact_check'?'fact_check':'evidence_plan',paths:state.sources,draft,draft_path:state.draftPath,allow_cloud_ocr:cloudOcrAuthorized()};
    if (referenceId) payload.reference_revision = reference.revision;
    if (state.kind === 'fact_check' && state.timelineMaterials) payload.timeline_materials = state.timelineMaterials;
    if (questionOnly) payload.knowledge_question_only = true;
    if (state.kind === 'timeline') {
      if (!timelineIntake || timelineIntake.pending.size || !state.sources.length) return;
      payload.draft = payload.draft_path = '';
      payload.source_parties = Object.fromEntries(state.sources.filter(path => state.sourceParties[path])
        .map(path => [path,state.sourceParties[path]]));
      if (state.timelineRegenerate) payload.regenerate_from_timeline_id = state.job.id;
      else if (completedTimeline()) {
        payload.parent_timeline_id = state.job.id;
        payload.parent_revision = state.job.revision;
      }
    }
    busy(true);
    try {
      const job = await send(base(id),'POST',payload);
      if (state.caseId !== id) return;
      state.reviewDirty = false;
      state.timelineRegenerate = false;
      if (job.kind === 'timeline') {
        timelineIntake = null;
        state.job = job;
        $('timelineDiscovery').hidden = true;
        $('inputStage').open = false;
        renderDetail();
      } else {
        if (state.previousEvidenceIntake) state.drafts.set(workspaceKey(), state.previousEvidenceIntake);
        else state.drafts.delete(workspaceKey());
        restoreWorkspaceInput();
        renderInputs();
        openWorkspaceJob(job);
      }
      await refresh();
      schedule();
    }
    catch(error){toast(error.message);}finally{busy(false);}
  };
  async function activateTimeline({restored=false} = {}){
    timelineAnimationPending=true;
    if(!state.caseId || state.kind!=='timeline') return;
    const id=state.caseId, sequence=++state.timelineSequence;
    state.timelineConfirmation=null;
    $('timelineDiscovery').onchange=null;
    delete $('timelineDiscovery').dataset.state;
    $('timelineDiscovery').hidden=false;
    $('timelineDiscovery').innerHTML=restored ? '<p class="note">正在读取本案时间轴…</p>' : '<p class="note">正在查找本案诉讼文书与时间轴…</p>';
    $('inputStage').open=false;
    try {
      const endpoint=`/api/case-workflows/cases/${id}`;
      // Look for a completed delivery before invoking automatic source discovery.
      const delivered = await records?.list(id,'timeline') || [];
      if (!currentTimeline(id,sequence)) return;
      let result = restored || delivered.length ? await api(endpoint+'/timeline-context').catch(error=>{
        if (!delivered.length) throw error;
        return {};
      }) : {};
      const requested = delivered.find(row=>row.requested);
      const current = requested || delivered[0];
      if (current && current.id!==result.job?.id &&
          (requested || !result.job || records.order(current,result.job)<0)) {
        const selected = await records.read(current);
        if (!currentTimeline(id,sequence)) return;
        if (selected) result = {...result,job:selected,confirmation_required:false};
      }
      if (!restored && !result.job) result = await send(endpoint+'/timeline-auto','POST',{});
      if(id!==state.caseId||sequence!==state.timelineSequence||state.kind!=='timeline')return;
      applyTimelineContext(result, result.job);
      if (result.job?.status === 'completed') state.locationsJob = result.job.id;
      if(result.confirmation_required){
        showTimelineConfirmation(result, id, sequence);
      } else if(result.job){
        state.job=result.job;
        if (result.job.timeline_dismissed && result.job.status === 'cancelled') {
          await refresh();
          if (currentTimeline(id, sequence) && state.job?.id === result.job.id && state.job.timeline_dismissed) {
            leaveCancelledTimeline(state.job);
          }
          return;
        }
        const scan=result.scan||{}, count=Number(scan.unadded_count||0);
        const notice=scan.scan_incomplete?'文件数量较多，自动扫描未完成；请手动选择其他诉讼文书或证据。':count&&!result.created?`还有 ${count} 份诉讼文书未加入；时间轴一次最多包含 40 份材料。`:'';
        $('timelineDiscovery').hidden=!notice;
        if(notice){$('timelineDiscovery').innerHTML=`<p class="note">${esc(notice)}</p>`;}
        renderDetail();await refresh();
      }
      else if(restored){
        $('timelineDiscovery').innerHTML='<h2>本案暂无时间轴</h2><button class="button" type="button" id="findTimelineSources">查找本案诉讼文书</button>';
        $('findTimelineSources').onclick=()=>activateTimeline();
        await refresh();
      } else {
        const scan=result.scan||{}, count=(scan.candidates||[]).length;
        const message=scan.scan_incomplete?'文件数量较多，自动扫描未完成。请手动选择诉讼文书或证据材料。':count>40?'找到的诉讼文书超过40份，请手动选择需要分析的文件。':'未发现可识别的诉讼文书。可以选择证据材料，按需要生成时间轴。';
        $('timelineDiscovery').innerHTML=`<h2>选择本案材料</h2><p>${esc(message)}</p><button class="button" type="button" id="chooseTimelineEvidence">选择材料</button>`;
        $('chooseTimelineEvidence').onclick = () => openTimelineIntake(false);
      }
    } catch(error){
      if(id!==state.caseId||sequence!==state.timelineSequence)return;
      await showTimelineDiscoveryError(error, id, sequence, {restored});
    }
  }

  const currentTimeline = (id, sequence) => state.caseId === id && state.timelineSequence === sequence && state.kind === 'timeline';

  function syncConfirmationPickerVisibility() {
    const confirmation=state.timelineConfirmation, frame=$('timelineConfirmPicker');
    if(!confirmation||!frame)return;
    const active=currentTimeline(confirmation.id,confirmation.sequence)&&!$('timelineDiscovery').hidden
      &&!!$('timelineConfirmPickerArea')?.open&&window.ApexLifecycle?.active!==false&&document.visibilityState==='visible';
    frame.contentWindow?.postMessage({type:'apex:workflow-visibility',version:1,caseId:confirmation.id,active},location.origin);
  }

  async function showTimelineDiscoveryError(error, id, sequence, {restored=false} = {}) {
    let binding;
    try { binding = await api(`/api/case-manager/cases/${id}/folder-binding`); } catch (_) { /* Show the original error. */ }
    if (!currentTimeline(id, sequence)) return;
    const panel = $('timelineDiscovery');
    if (!binding || (binding.bound && binding.available)) {
      panel.innerHTML=`<h2>${restored ? '暂时无法读取时间轴' : '暂时无法生成时间轴'}</h2><p>${esc(error.message)}</p><button class="button" type="button" id="retryTimelineDiscovery">重试</button>`;
      $('retryTimelineDiscovery').onclick=()=>activateTimeline({restored});
      return;
    }
    const recovery = binding.recovery || {}, candidates = recovery.candidates || [];
    const message = !binding.bound ? '尚未绑定案件文件夹，请选择本案材料所在的文件夹。'
      : recovery.parent_available === false ? '原位置暂时无法访问，请检查磁盘连接，或重新选择文件夹。'
      : candidates.length ? '原文件夹无法访问。以下文件夹可能是原来的案件文件夹，请核对后确认。'
      : binding.status === 'replaced' ? '原路径的文件夹标识已变化，无法自动确认。请核对文件内容后，重新选择本案文件夹。'
      : '原文件夹无法访问，请检查磁盘连接或重新选择文件夹。';
    panel.dataset.state='folder';
    panel.innerHTML=`<div class="timeline-folder-layout"><div class="timeline-folder-heading"><span class="workflow-icon-tile timeline-folder-icon">${icon('folder')}</span><div><h2>绑定案件文件夹</h2><p>${esc(message)}</p></div></div>
      <div class="timeline-folder-body">${binding.real_path ? `<p class="timeline-folder-path"><span>原绑定路径</span><code>${esc(binding.real_path)}</code></p>` : ''}
      ${candidates.length ? `<ul class="timeline-folder-candidates">${candidates.map((candidate,index)=>`<li><div><strong>${esc(candidate.name)}</strong><small>${esc(candidate.path)} · ${esc(candidate.reason)}</small></div><button class="button" type="button" data-folder-candidate="${index}">确认绑定</button></li>`).join('')}</ul>` : ''}
      ${recovery.truncated ? '<p class="note">原目录项目较多，仅检查了前 2000 项；可手动选择。</p>' : ''}
      <div class="timeline-folder-actions"><button class="button primary" type="button" id="chooseTimelineFolder">${binding.bound?'重新选择文件夹':'绑定案件文件夹'}</button><button class="button" type="button" id="retryTimelineDiscovery">重试</button></div>
      <details class="timeline-folder-manual"><summary><span>手动输入文件夹路径</span>${icon('chevron')}</summary><label for="timelineFolderPath">案件文件夹路径</label><div><input id="timelineFolderPath" type="text" autocomplete="off"><button class="button" type="button" id="bindTimelineFolderPath">绑定路径</button></div></details>
      <p class="warning" id="timelineFolderError" role="alert" hidden></p></div></div>`;
    const folderError = message => { $('timelineFolderError').textContent=message; $('timelineFolderError').hidden=false; };
    const runBinding = async action => {
      if (!currentTimeline(id, sequence)) return;
      panel.querySelectorAll('button,input').forEach(element=>element.disabled=true);
      try {
        const result=await action();
        if (!currentTimeline(id, sequence) || result === false) return;
        $('filePicker').src=$('filePicker').src;
        await activateTimeline();
      } catch (failure) {
        if (currentTimeline(id, sequence)) {
          folderError(failure.message || '绑定失败，请重试');
          if (failure.status===501) {
            panel.querySelector('.timeline-folder-manual').open=true;
            requestAnimationFrame(()=>$('timelineFolderPath')?.focus());
          }
        }
      } finally {
        if (currentTimeline(id, sequence)) panel.querySelectorAll('button,input').forEach(element=>element.disabled=false);
      }
    };
    $('chooseTimelineFolder').onclick=()=>runBinding(async()=>{
      const selected=await send(`/api/case-manager/cases/${id}/folder-binding/select`,'POST',{});
      if (selected.cancelled || !currentTimeline(id, sequence)) return false;
      return send(`/api/case-manager/cases/${id}/folder-binding`,'PUT',{folder_path:selected.folder_path});
    });
    $('bindTimelineFolderPath').onclick=()=>runBinding(()=>send(`/api/case-manager/cases/${id}/folder-binding`,'PUT',{folder_path:$('timelineFolderPath').value.trim()}));
    panel.querySelectorAll('[data-folder-candidate]').forEach(button=>button.onclick=()=>runBinding(()=>{
      const candidate=candidates[Number(button.dataset.folderCandidate)];
      return send(`/api/case-manager/cases/${id}/folder-binding/recover`,'POST',{old_path:binding.real_path,path:candidate.path,device_id:candidate.device_id,inode:candidate.inode});
    }));
    $('retryTimelineDiscovery').onclick=()=>activateTimeline({restored});
  }

  function revisionFile(job) {
    // Older records only identify the input in the step before the Word error.
    if (!String(job?.error || job?.message).includes('未确认修订')) return '';
    const steps = job.steps || [];
    const failure = steps.map(step => step.message).lastIndexOf(job.error || job.message);
    const path = steps[failure - 1]?.message.match(/^读取材料\s+\d+\s*\/\s*\d+[：:]\s*([\s\S]+)$/)?.[1];
    return job.sources.some(row => row.path === path) ? path : '';
  }
  function reselectTimeline(job) {
    const inherited = new Set(job.inherited_paths || []);
    const candidates = job.sources.filter(row => !inherited.has(row.path));
    state.job = null;
    stopTimelineGlow();
    document.body.classList.remove('timeline-progress-active');
    $('detailPanel').hidden = true;
    $('detail').replaceChildren();
    $('timelineDiscovery').hidden = false;
    showTimelineConfirmation({scan:{candidates}}, state.caseId, ++state.timelineSequence, job);
    window.scrollTo(0, 0);
    $('timelineConfirmSearch').focus({preventScroll:true});
  }
  function previousTimeline(job) {
    const completed = state.tasks.filter(row => row.kind === 'timeline' && row.status === 'completed');
    return completed.find(row => row.id === job.parent_timeline_id)
      || completed.sort((a,b) => (b.timeline_created_at || b.created_at).localeCompare(a.timeline_created_at || a.created_at))[0];
  }
  function leaveCancelledTimeline(job) {
    const previous = previousTimeline(job);
    if (!previous) return reselectTimeline(job);
    $('timelineDiscovery').hidden = true;
    state.job = previous;
    renderDetail();
    window.scrollTo(0, 0);
    refresh();
  }
  function showTimelineConfirmation(result, id, sequence, previous = null) {
    const scan=result.scan || {}, candidates=scan.candidates || [];
    const revisionPath = revisionFile(previous);
    const inherited = new Set(previous?.inherited_paths || []);
    const limit = 40 - inherited.size;
    const items=[...candidates.map(item=>({...item,automatic:true})),...(scan.evidence || []).map(item=>({...item,automatic:false}))];
    const confirmation=state.timelineConfirmation={id,sequence,token:result.confirmation_token,items,inherited,pending:new Map(),folders:new Set(),selected:new Set(candidates.map(item=>item.path)),limit:100,search:''};
    const panel=$('timelineDiscovery');
    panel.dataset.state='confirmation';
    panel.innerHTML=`<div class="timeline-confirm-head"><div class="timeline-confirm-heading"><span class="workflow-icon-tile timeline-confirm-icon">${icon('document')}</span><div><h2>确认生成时间轴的材料</h2><p>已自动勾选识别出的诉讼文书。可调整勾选范围，确认后才开始生成。</p></div></div><span id="timelineConfirmCount" class="timeline-confirm-count" role="status" aria-live="polite"></span></div>
      ${scan.scan_incomplete?'<p class="note">文件数量较多，自动扫描未完成；请浏览文件夹补选所需材料。</p>':''}
      <div class="timeline-confirm-tools"><label class="workflow-sr-only" for="timelineConfirmSearch">搜索材料</label><div class="timeline-confirm-search">${icon('search')}<input type="search" id="timelineConfirmSearch" placeholder="搜索文件名或路径"></div><div class="timeline-confirm-bulk"><button class="button small" id="timelineConfirmSelected" type="button" aria-pressed="false">只看已选</button><button class="button small" id="timelineConfirmClear" type="button">清空选择</button><button class="button small" id="timelineConfirmReset" type="button">恢复自动选择</button></div></div>
      <div id="timelineConfirmList" class="timeline-confirm-list" aria-label="时间轴材料"></div><button class="button small" id="timelineConfirmMore" type="button" hidden>显示更多</button>
      <details class="timeline-confirm-picker" id="timelineConfirmPickerArea"><summary>${icon('folder')}<span>浏览其他案件材料</span>${icon('chevron')}</summary><p id="timelineConfirmNotice" class="timeline-duplicate-notice" role="status" hidden></p><iframe id="timelineConfirmPicker" title="浏览其他案件材料"></iframe></details>
      <div class="timeline-confirm-footer"><p class="note">所选材料内容将发送至当前配置的 AI 模型。一次最多选择 40 份。</p><div class="timeline-confirm-actions"><span id="timelineConfirmError" class="warning" role="alert" hidden></span><button class="button primary" id="timelineConfirmStart" type="button">确认并生成时间轴</button></div></div>`;
    if (window.StellaCaseTaskEntry) panel.querySelector('.timeline-confirm-footer .note').textContent =
      '直接提交会把所选材料发送至当前配置的 AI 模型，展开箭头可改用任务中心。一次最多选择 40 份。';
    if (previous) {
      panel.querySelector('h2').textContent = inherited.size ? '重新选择追加材料' : '重新选择时间轴材料';
      panel.querySelector('.timeline-confirm-heading p').textContent =
        (inherited.size ? `上一版的 ${inherited.size} 份材料和复核结果会保留。` : '已勾选上次使用的材料。') +
        (revisionPath ? '请取消勾选标有“未确认修订”的文件，或换用核对后的清洁稿。' : '确认后将新建任务，原记录保留。');
      $('timelineConfirmReset').textContent = '恢复上次选择';
      $('timelineConfirmStart').textContent = inherited.size ? '确认并追加材料' : '确认并生成时间轴';
    }
    window.StellaCaseTaskEntry?.($('timelineConfirmStart'), () =>
      currentTimeline(id,sequence) && caseTask({paths:[...confirmation.selected]}));
    function updateCount() {
      const count=confirmation.selected.size;
      $('timelineConfirmCount').textContent=`已选择 ${count} 份材料`;
      $('timelineConfirmStart').disabled=count<1||count>limit||!!confirmation.busy||confirmation.pending.size>0;
      $('timelineConfirmError').hidden=count<=limit;
      if(count>limit)$('timelineConfirmError').textContent=`本次最多选择 ${limit} 份材料，请缩小范围。`;
    }
    function renderList() {
      const filtered=confirmation.items.filter(item=>(!confirmation.onlySelected || confirmation.selected.has(item.path)) &&
        item.path.toLowerCase().includes(confirmation.search));
      $('timelineConfirmList').innerHTML=filtered.slice(0,confirmation.limit).map(item=>{
        const slash=item.path.lastIndexOf('/'), name=item.path.slice(slash+1), folder=slash<0?'案件文件夹':item.path.slice(0,slash);
        const badge = item.path === revisionPath ? '<span class="warning">未确认修订</span>'
          : item.automatic ? `<span class="timeline-confirm-auto">${previous?'上次选择':'自动识别'}</span>` : '';
        return `<label class="timeline-confirm-row"><input type="checkbox" data-confirm-path="${esc(item.path)}" ${confirmation.selected.has(item.path)?'checked':''}><span class="timeline-confirm-file-icon">${icon('document')}</span><span class="timeline-confirm-file"><strong title="${esc(name)}">${esc(name)}</strong><small title="${esc(item.path)}">${esc(folder)}</small></span>${badge}</label>`;
      }).join('') || '<p class="note">没有匹配的材料。</p>';
      $('timelineConfirmMore').hidden=filtered.length<=confirmation.limit;
      updateCount();
    }
    confirmation.renderList=renderList;
    panel.onchange=event=>{
      const input=event.target.closest('[data-confirm-path]'); if(!input)return;
      const path = input.dataset.confirmPath;
      if (input.checked) confirmation.selected.add(path);
      else {
        confirmation.selected.delete(path);
        for (const folder of confirmation.folders) if (path.startsWith(folder+'/')) confirmation.folders.delete(folder);
      }
      if (confirmation.onlySelected) renderList();
      else updateCount();
      syncTimelineChecks(confirmation);
    };
    $('timelineConfirmSelected').onclick=()=>{
      confirmation.onlySelected=!confirmation.onlySelected;
      $('timelineConfirmSelected').setAttribute('aria-pressed',String(confirmation.onlySelected));
      renderList();
    };
    $('timelineConfirmSearch').oninput=event=>{confirmation.search=event.target.value.trim().toLowerCase();confirmation.limit=100;renderList();};
    $('timelineConfirmMore').onclick=()=>{confirmation.limit+=100;renderList();};
    for (const id of ['timelineConfirmClear','timelineConfirmReset']) {
      $(id).onclick = () => {
        confirmation.selected = new Set(id === 'timelineConfirmReset' ? candidates.map(item=>item.path) : []);
        confirmation.folders.clear();
        confirmation.pending.clear();
        confirmation.onlySelected = false;
        $('timelineConfirmSelected').setAttribute('aria-pressed','false');
        renderList();
        syncTimelineChecks(confirmation);
      };
    }
    $('timelineConfirmPickerArea').addEventListener('toggle',event=>{
      event.target.querySelector('summary span').textContent = event.target.open ? '返回材料清单' : '浏览其他案件材料';
      const frame=$('timelineConfirmPicker');
      if(event.target.open&&!frame.getAttribute('src'))frame.src=`/case-files?case_id=${id}&workflow_picker=1&title=${encodeURIComponent(state.caseTitle)}`;
      syncConfirmationPickerVisibility();
    });
    $('timelineConfirmStart').onclick=async()=>{
      if(!currentTimeline(id,sequence)||confirmation.busy||confirmation.pending.size||confirmation.selected.size<1||confirmation.selected.size>limit)return;
      confirmation.busy=true;updateCount();
      try{
        const paths = [...confirmation.selected];
        const response = previous
          ? {job:await send(base(id),'POST',{kind:'timeline',reselect_timeline_id:previous.id,paths})}
          : await send(`/api/case-workflows/cases/${id}/timeline-auto`,'POST',{confirm_selection:true,confirmation_token:confirmation.token,paths});
        if(!currentTimeline(id,sequence))return;
        if (!previous) applyTimelineContext(response,response.job);
        state.timelineConfirmation=null;
        state.job=response.job;$('timelineDiscovery').hidden=true;$('inputStage').open=false;
        panel.replaceChildren();
        renderDetail();await refresh();schedule();
      }catch(error){
        if(!currentTimeline(id,sequence))return;
        if(!previous&&error.status===409){toast(error.message);await activateTimeline();return;}
        $('timelineConfirmError').textContent=error.message;$('timelineConfirmError').hidden=false;
      }finally{if(currentTimeline(id,sequence)&&state.timelineConfirmation===confirmation){confirmation.busy=false;$('timelineConfirmStart').disabled=confirmation.selected.size<1||confirmation.selected.size>limit;}}
    };
    renderList();
  }

  addEventListener('message',async event=>{
    const confirmation=state.timelineConfirmation, frame=$('timelineConfirmPicker');
    if(!confirmation||!frame||event.origin!==location.origin||event.source!==frame.contentWindow||event.data?.version!==1||Number(event.data.caseId)!==confirmation.id||!currentTimeline(confirmation.id,confirmation.sequence))return;
    if(event.data.type==='apex:workflow-picker-ready'){
      frame.contentWindow.postMessage({type:'apex:workflow-status',version:1,caseId:confirmation.id,statuses:{},
        categories:[{code:'source',name:'添加材料'}],allowFolders:true,allowMultiple:true,
        analyzedPaths:[...confirmation.inherited],timelineSelection:timelinePickerSelection(confirmation)},location.origin);
      syncConfirmationPickerVisibility();
      return;
    }
    if (event.data.type === 'apex:workflow-selection' && event.data.changes && $('timelineConfirmPickerArea').open) {
      changeTimelineSelection(confirmation,event.data.changes);
    }
  });
  function applyTimelineContext(result, job) {
    const sides = result.party_sides || {};
    const subjects = result.party_subjects || {};
    const locations = result.job?.id === job?.id ? result.word_locations || {} : {};
    const changed = JSON.stringify([sides,subjects,locations]) !== JSON.stringify([state.timelineSides,state.timelinePartySubjects,state.timelineLocations]);
    Object.assign(state, {timelineSides:sides,timelinePartySubjects:subjects,timelineLocations:locations});
    return changed;
  }
  async function refresh() {
    if (state.kind === 'case_research') return research.refresh();
    if (state.kind === 'case_visualization') return visualization?.refresh();
    if(state.kind==='material_analysis'){clearTimeout(state.timer);return window.StellaAgentTasks.refresh();}
    if (!state.caseId) return;
    const id=state.caseId,sequence=++state.sequence;
    try {
      const kind = state.kind;
      const [native, incoming] = await Promise.all([api(base(id)).catch(error=>({error})),records?.list(id,kind)]);
      if (sequence !== state.sequence || id !== state.caseId || kind!==state.kind) return;
      if (native.error && !incoming?.length) throw native.error;
      const data = {items:incoming?.length ? records.merge(native.items || [],incoming) : native.items};
      state.tasks = data.items;
      const requested = data.items.find(row=>row.requested);
      const latestIncoming = incoming?.[0];
      const justFinished = latestIncoming && (!state.job || records.order(latestIncoming,state.job)<0)
        && !state.busy && !['running','queued'].includes(state.job?.status)
        && state.workspaceView!=='compose' && !state.timelineConfirmation && !timelineIntake;
      const showIncoming = requested && (state.job || state.workspaceView || kind==='timeline')
        || justFinished && (state.job || kind==='timeline' && !state.sources?.length);
      if (showIncoming && !state.reviewDirty && !evidencePlan.hasUnsavedChanges()) {
        const row = requested || data.items.find(item=>item.id===latestIncoming.id);
        if (row && row.id!==state.job?.id && (requested || !state.job?.id || !state.selectedHistory)) {
          await openTaskFromHistory(row,sequence);
        }
      }
      if (sequence!==state.sequence) return;
      if (workspaceModes[state.kind]) {
        if (!state.workspaceView) {
          const jobs = workspaceJobs();
          const selected = jobs.find(row => row.requested) || jobs.find(row => row.id === workspaceRecords.get(workspaceKey())) || jobs[0];
          if (selected) await openTaskFromHistory(selected,sequence);
          else showWorkspaceComposer();
        } else if (state.workspaceView === 'record' && !state.reviewDirty) {
          const latest = data.items.find(row => row.id === state.job?.id);
          if (latest && !latest.delivery && ['status','progress','revision','message','updated_at'].some(key => latest[key] !== state.job[key])) {
            if (latest.kind === 'evidence_plan' && latest.status === 'completed') {
              evidencePlan.refresh(latest);
            } else {
              state.job = latest.kind === 'fact_check' ? structuredClone(latest) : latest;
              if (!(latest.kind === 'evidence_plan' && latest.status === 'completed')) renderDetail();
            }
          }
        }
      } else if (state.kind === 'timeline' && state.job && !state.reviewDirty) {
        const latest = data.items.find(row => row.id === state.job.id);
        if (latest && !latest.delivery) {
          // Reopening historical material can change the read-time grouping
          // while the user's saved revision and review records stay intact.
          const changed = latest.status !== 'completed' || latest.status !== state.job.status || latest.revision !== state.job.revision
            || JSON.stringify(latest.timeline_duplicate_groups || []) !== JSON.stringify(state.job.timeline_duplicate_groups || []);
          state.job = latest;
          if (changed) renderDetail();
          if (latest.kind === 'timeline' && latest.status === 'completed' && state.locationsJob !== latest.id) {
            state.locationsJob = latest.id;
            api(`/api/case-workflows/cases/${id}/timeline-context?job_id=${encodeURIComponent(latest.id)}`).then(result => {
              if (state.caseId !== id || state.job?.id !== latest.id || state.kind !== 'timeline') return;
              if (applyTimelineContext(result,latest) && !state.reviewDirty) renderDetail();
            }).catch(() => {});
          }
        }
      }
      renderTasks();
    } catch (error) {
      if (id !== state.caseId || sequence !== state.sequence) return;
      if (workspaceModes[state.kind] && !state.workspaceView) showWorkspaceComposer();
      toast(error.message);
    }
    schedule();
  }
  function completedTimeline() {
    return state.kind === 'timeline' && state.job?.kind === 'timeline' && state.job.status === 'completed';
  }
  function closeTimelinePopovers() {
    $('timelineTopMenu').hidden = true;
    $('timelineMore').setAttribute('aria-expanded', 'false');
    $('timelineTopFilters').hidden = true;
    if ($('refresh').hasAttribute('aria-expanded')) $('refresh').setAttribute('aria-expanded', 'false');
  }
  function syncTimelineToolbar() {
    const active = state.kind === 'timeline';
    const complete = completedTimeline();
    const count = complete ? Number(timelineFilter !== 'all') + Number(!!timelineParty) + Number(!!timelineCategory) : 0;
    const refresh = $('refresh');
    refresh.hidden = state.kind === 'case_visualization';
    $('refreshGlyph').querySelector('use').setAttribute('href', complete ? '#wf-filter' : '#wf-refresh');
    $('refreshLabel').textContent = complete ? '筛选' : state.kind === 'case_research' ? '刷新研究' : '刷新记录';
    $('timelineFilterCount').textContent = count;
    $('timelineFilterCount').hidden = !count;
    if (complete) {
      refresh.setAttribute('aria-controls', 'timelineTopFilters');
      refresh.setAttribute('aria-expanded', String(!$('timelineTopFilters').hidden));
      refresh.setAttribute('aria-label', count ? `筛选，已启用 ${count} 项` : '筛选');
    } else {
      refresh.removeAttribute('aria-controls');
      refresh.removeAttribute('aria-expanded');
      refresh.removeAttribute('aria-label');
    }
    $('topTimelineExport').hidden = $('timelineMore').hidden = !active;
    $('timelineCompact').hidden = !complete;
    $('timelineCompact').disabled = state.busy;
    $('timelineCompact').setAttribute('aria-pressed', String(timelineCompact));
    $('topTimelineExport').disabled = $('timelineMore').disabled = !complete || state.busy;
    $('topTimelineFactCheck').hidden = !complete || !state.job?.sources?.length;
    refresh.disabled = (!state.caseId && !complete) || state.busy;
    updateTimelineLabel();
    if (!complete) closeTimelinePopovers();
  }
  $('timelineCompact').onclick = () => {
    const nodes = [...$('detail').querySelectorAll('[data-timeline-node]')];
    const top = contextBar.getBoundingClientRect().bottom;
    const reading = nodes.find(node => node.getBoundingClientRect().bottom > top);
    const keepPlace = reading && nodes[0].getBoundingClientRect().top < top && reading.getBoundingClientRect().top < innerHeight;
    dismissTimelineReview();
    closeTimelinePopovers();
    timelineCompact = !timelineCompact;
    try { localStorage.setItem(timelineCompactKey, String(timelineCompact)); }
    catch { /* The view still works when storage is unavailable. */ }
    renderDetail();
    if (keepPlace) timelineNode(reading.dataset.timelineNode)?.scrollIntoView({block:'start', behavior:'instant'});
  };
  $('refresh').onclick = event => {
    if (completedTimeline()) {
      const panel = $('timelineTopFilters');
      const opening = panel.hidden;
      closeTimelinePopovers();
      panel.hidden = !opening;
      $('refresh').setAttribute('aria-expanded', String(opening));
      if (opening && event.detail === 0) panel.querySelector('[data-time-filter][aria-pressed=true]')?.focus();
      return;
    }
    const knowledge = window.StellaCaseKnowledge;
    if (state.kind === 'knowledge_match') knowledge.invalidate();
    refresh().then(() => {
      const ctx = knowledgeContext();
      if (ctx.current() && ctx.job?.status === 'completed') knowledge.hydrate(ctx);
    });
  };
  $('timelineMore').onclick = event => {
    const menu = $('timelineTopMenu');
    const opening = menu.hidden;
    closeTimelinePopovers();
    menu.hidden = !opening;
    $('timelineMore').setAttribute('aria-expanded', String(opening));
    if (opening && event.detail === 0) $('topTimelineAdd').focus();
  };
  $('timelineTopMenu').addEventListener('keydown', event => {
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
    const buttons = [...$('timelineTopMenu').querySelectorAll('button:not(:disabled)')];
    const current = buttons.indexOf(document.activeElement);
    const step = event.key === 'ArrowDown' ? 1 : -1;
    const index = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1 : (current + step + buttons.length) % buttons.length;
    event.preventDefault();
    buttons[index]?.focus();
  });
  for (const type of ['pointerdown','focusin']) {
    document.addEventListener(type, event => {
      if (!event.target.closest('.case-actions')) closeTimelinePopovers();
      if (!event.target.closest('#timelineMode, #timelineHistory')) closeTimelineHistory();
    });
  }
  $('topTimelineExport').onclick = () => {
    closeTimelinePopovers();
    timelineDelivery.open();
  };
  function openTimelineIntake(regenerate) {
    closeTimelinePopovers();
    if (state.reviewDirty) return toast('请先保存或撤销当前时间轴修改');
    const existing = completedTimeline() ? state.job.sources : [];
    const inherited = new Set(regenerate ? [] : existing.map(row => row.path));
    const limit = 40 - inherited.size;
    if (!limit) return toast('时间轴已有 40 份材料。可通过“重新生成时间轴”调整范围。');
    if (!timelineIntake || regenerate !== state.timelineRegenerate) {
      timelineIntake = {inherited, limit, pending:new Map(), folders:new Set(),
        discoveryHidden:timelineIntake?.discoveryHidden ?? $('timelineDiscovery').hidden};
      state.timelineRegenerate = regenerate;
      state.sources = regenerate ? existing.map(row => row.path) : [];
      state.sourceParties = Object.fromEntries(existing.map(row => [row.path, row.party || '待确认']));
      $('ocrConsent').checked = false;
      updateMaterialVision();
      resetTimelineFilters();
      timelineNotice('');
    }
    $('formTitle').textContent = regenerate ? '重新生成时间轴' : inherited.size ? '追加时间轴材料' : '生成案件时间轴';
    $('formIntro').textContent = regenerate ? '已勾选原有材料。原时间轴保留在「案件时间轴」下拉菜单中，新版不继承人工修改。' :
      inherited.size ? `保留已有的 ${inherited.size} 份材料和复核结果，还可追加 ${limit} 份。` : '勾选要提取事件的文件，可在已选材料中调整来源。';
    $('materialsTitle').textContent = '案件文件';
    $('sourceTitle').textContent = inherited.size ? '本次新增' : '已选材料';
    $('submit').textContent = regenerate ? '重新生成时间轴' : inherited.size ? '追加到时间轴' : '生成时间轴';
    $('analysisDisclosure').textContent = '提交后，所选材料将发送至当前配置的 AI 模型。' + (window.StellaCaseTaskEntry ? '点箭头可改用任务中心。' : '');
    $('timelineDiscovery').hidden = true;
    $('inputStage').open = true;
    setTimelinePane(regenerate);
    renderInputs();
    sendPickerRoles();
    $('formTitle').focus({preventScroll:true});
    $('inputStage').scrollIntoView({block:'start',behavior:scrollBehavior()});
  }
  $('timelineIntakeClose').onclick = () => {
    $('timelineDiscovery').hidden = timelineIntake.discoveryHidden;
    timelineIntake = null;
    state.timelineRegenerate = false;
    state.sources = [];
    state.sourceParties = {};
    $('inputStage').open = false;
    timelineNotice('');
    sendPickerRoles();
    (completedTimeline() ? $('timelineMore') : $('chooseTimelineEvidence'))?.focus({preventScroll:true});
  };
  $('topTimelineAdd').onclick = () => openTimelineIntake(false);
  $('topTimelineRegenerate').onclick = () => openTimelineIntake(true);
  $('topTimelineFactCheck').onclick = () => {
    const timeline = state.job;
    if (state.busy || timeline?.kind !== 'timeline' || timeline.status !== 'completed') return;
    if (state.reviewDirty) return toast('请先保存或撤销当前时间轴修改');
    const check = state.drafts.get(`${state.caseId}:fact_check`);
    if (check?.draftPath && timeline.sources.some(file=>file.path===check.draftPath))
      return toast('时间轴中包含待查文书。请在「核对文书事实」中单独选择对照材料。');
    const original = check?.sources || [];
    const paths = timeline.sources.map(row => row.path);
    const selection = [...new Set([...original, ...paths])];
    if (selection.length > 40) return toast('核对文书一次最多使用 40 份材料，请先减少核对草稿中的材料');
    setMode('fact_check');
    state.sources = selection;
    state.timelineMaterials = { id: timeline.id, revision: timeline.revision, paths };
    renderInputs();
    showWorkspaceComposer();
    $('formTitle').focus({preventScroll:true});
    window.scrollTo(0, 0);
    void refresh();
  };
  $('topTimelineManual').onclick = () => {
    closeTimelinePopovers();
    if (state.reviewDirty) return toast('请先保存当前时间轴修改');
    $('manualEventForm').reset();
    $('manualEventPartyLabel').textContent = '待确认';
    $('manualEventPartyLabel').closest('details').open = false;
    $('manualEventQuoteOptions').open = false;
    setManualEventSource(null);
    $('manualEventPicker').src = `/case-files?case_id=${state.caseId}&workflow_picker=1&title=${encodeURIComponent('选择关联文件')}`;
    $('manualEventDialog').showModal();
  };
  $('topTimelineRefresh').onclick = () => {
    closeTimelinePopovers();
    $('timelineMore').focus();
    window.StellaCaseKnowledge.invalidate();
    refresh();
  };
  $('timelineTopFilters').addEventListener('click', event => handleTimeline(event));
  function schedule(){clearTimeout(state.timer);if(state.kind!=='material_analysis'&&!separateMode()&&window.ApexLifecycle?.active!==false&&document.visibilityState==='visible'&&state.tasks.some(row=>['running','queued'].includes(row.status)))state.timer=setTimeout(refresh,1500);}
  window.ApexLifecycle?.onChange(active=>{
    syncFilePickerVisibility();
    syncVisualizationFileVisibility();
    syncConfirmationPickerVisibility();
    if (active) {
      updateMaterialVision();
      syncTimelineGlow();
      const timeline = state.kind === 'timeline' && $('detail').querySelector('.timeline-workbench');
      if (timeline && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
        timeline.classList.remove('timeline-animate');
        void timeline.offsetWidth;
        timeline.classList.add('timeline-animate');
        timelineAnimationPending = false;
      }
      refresh();
    } else { closeTimelineHistory(); clearTimeout(state.timer); stopTimelineGlow(); }
  });
  addEventListener('beforeunload',()=>{clearTimeout(state.timer);stopTimelineGlow();timelineDelivery.releasePreview();});
  function jobName(row){return {fact_check:'文书事实核对',evidence_plan:'证据编排草案',evidence_book:'证据册',timeline:'案件事实时间轴',knowledge_match:'案件关联知识'}[row.kind]||row.kind;}
  function renderTasks() {
    const taskMarkup = (row, attribute, active) => {
      const draftName = (row.draft_source?.path || row.draft_path)?.split('/').pop();
      const label = draftName || jobName(row);
      const reminders = Object.values(row.review_reminders || {}).filter(item => item.enabled).length;
      return `<div class="task-row"><span><strong>${esc(label)}</strong><small class="note">${esc(displayTime(row.created_at))}${row.generated_by?' · '+esc(byline(row)):' · '+row.sources.length+' 份材料'} · ${esc(workspaceJobStatus(row))}${reminders ? ' · '+reminders+' 条提醒' : ''}</small></span><button class="button small" type="button" ${attribute}="${esc(row.id)}" ${active?'aria-current="true"':''}>${active?'当前':'打开'}</button></div>`;
    };
    if (state.kind === 'timeline') {
      if ($('previousTimeline')) $('previousTimeline').hidden = !state.job || !['failed','interrupted','cancelled'].includes(state.job.status) || !previousTimeline(state.job);
      renderTimelineHistory(state.tasks);
      updateTimelineLabel();
      return;
    }
    if (!workspaceModes[state.kind]) return;
    updateEvidenceReuse();
    updateCheckFiles();
    const jobs = workspaceJobs();
    const historyMarkup = jobs.map(row => taskMarkup(row,'data-workspace-job',state.workspaceView === 'record' && state.job?.id === row.id)).join('') ||
      '<p class="note">尚无办理记录。</p>';
    if (historyMarkup !== renderTasks.workspaceMarkup) {
      $('workspaceTasks').innerHTML = historyMarkup;
      renderTasks.workspaceMarkup = historyMarkup;
    }
    $('workspaceHistoryCount').textContent = jobs.length || '';
    $('workflowBack').hidden = state.workspaceView !== 'compose' || !jobs.length;
    $('workflowNew').hidden = state.workspaceView !== 'record';
    $('workspaceContext').textContent = state.workspaceView === 'record' ?
      workspaceJobContext(state.job) : state.workspaceView ? '' : '正在读取本案记录…';
    $('workspaceContext').hidden = !$('workspaceContext').textContent;
  }
  function workspaceJobStatus(job) {
    return job.kind === 'evidence_plan' && job.status === 'completed' ? '草稿已拟定' : statusNames[job.status];
  }
  function workspaceJobContext(job) {
    if (!job) return '';
    const name = (job.draft_source?.path || job.draft_path)?.split('/').pop();
    return [name, displayTime(job.created_at), workspaceJobStatus(job), byline(job)].filter(Boolean).join(' · ');
  }
  async function openTaskFromHistory(job, automatic) {
    if (!job || state.busy) return;
    if (state.reviewDirty || evidencePlan.hasUnsavedChanges()) return toast('请先保存或撤销当前修改');
    if (job.delivery && !job.revision) {
      const sequence=state.sequence, selection=++state.recordSelection;
      try { job=await records.read(job); }
      catch (error) { if (sequence===state.sequence) toast(error.message); return; }
      if (sequence!==state.sequence || selection!==state.recordSelection || state.reviewDirty || evidencePlan.hasUnsavedChanges()) return;
      if (!job) {
        if (workspaceModes[state.kind] && !state.workspaceView) showWorkspaceComposer();
        return;
      }
    }
    state.selectedHistory = !automatic || job.requested;
    if (job.kind === 'timeline') {
      state.timelineSequence++;
      state.timelineConfirmation = null;
      $('timelineDiscovery').hidden = true;
      $('timelineDiscovery').replaceChildren();
      timelineIntake = null;
      state.timelineRegenerate = false;
      if (state.kind !== 'timeline') setMode('timeline');
      syncSubmitAvailability();
      state.job = job;
      $('inputStage').open = false;
      renderDetail();
    } else {
      const mode = job.kind === 'evidence_plan' ? 'evidence_book' : job.kind;
      if (state.kind !== mode) setMode(mode);
      openWorkspaceJob(job);
    }
    window.scrollTo(0, 0);
    schedule();
  }
  const historyTrigger = $('timelineMode');
  const timelineHistory = $('timelineHistory');
  let historyTimer, historyRequest, historyRows = [], renameTarget;
  const timelineLabel = row => row.timeline_name || jobName(row);

  function updateTimelineLabel() {
    const job = completedTimeline() ? state.job : null;
    const label = [job?.timeline_name, byline(job)].filter(Boolean).join(' · ');
    $('timelineAuthor').textContent = $('timelineAuthor').title = label;
    $('timelineAuthor').hidden = !label;
  }
  function renderTimelineHistory(rows) {
    historyRows = rows.filter(row => row.kind === 'timeline')
      .sort((a,b) => Date.parse(b.timeline_created_at || b.created_at) - Date.parse(a.timeline_created_at || a.created_at));
    $('timelineHistoryCount').textContent = historyRows.length || '';
    const markup = historyRows.map(row => {
      const current = state.kind === 'timeline' && state.job?.id === row.id;
      const name = esc(timelineLabel(row));
      const detail = [displayTime(row.created_at), byline(row) || (row.sources || []).length+' 份材料', workspaceJobStatus(row)].join(' · ');
      return `<div class="timeline-history-row">
        <button type="button" class="button" data-job="${esc(row.id)}" ${current?'aria-current="true"':''} title="${name}">
          <span><strong>${name}</strong>${current?'<em>当前</em>':''}</span><small>${esc(detail)}</small>
        </button>
        ${row.status==='completed' && state.caseId ? `<button class="button small text-button" type="button" data-rename-timeline="${esc(row.id)}" aria-label="重命名 ${name}">重命名</button>` : ''}
      </div>`;
    }).join('') || '<p class="note">本案暂无时间轴记录</p>';
    if (markup !== renderTimelineHistory.previous) {
      $('tasks').innerHTML = markup;
      renderTimelineHistory.previous = markup;
    }
  }
  function closeTimelineHistory() {
    clearTimeout(historyTimer);
    historyRequest?.abort();
    historyRequest = null;
    timelineHistory.hidden = true;
    historyTrigger.setAttribute('aria-expanded','false');
  }
  async function showTimelineHistory(keyboard = false) {
    clearTimeout(historyTimer);
    if (state.busy || !state.caseTitle || $('timelineRename').open) return;
    const focusRow = () => ($('tasks').querySelector('[aria-current]') || $('tasks').querySelector('[data-job]'))?.focus();
    if (!timelineHistory.hidden) {
      if (keyboard) focusRow();
      return;
    }
    closeTimelinePopovers();
    timelineHistory.style.top = (historyTrigger.getBoundingClientRect().bottom - contextBar.getBoundingClientRect().top + 6)+'px';
    timelineHistory.hidden = false;
    historyTrigger.setAttribute('aria-expanded','true');
    const id = state.caseId;
    if (state.kind === 'timeline' && (state.tasks.some(row => row.kind === 'timeline') || !id)) {
      renderTimelineHistory(state.tasks);
    } else {
      const request = historyRequest = new AbortController();
      const signal = request.signal;
      historyRows = [];
      renderTimelineHistory.previous = null;
      $('timelineHistoryCount').textContent = '';
      $('tasks').innerHTML = '<p class="note">正在读取办理记录…</p>';
      try {
        const [native, incoming] = await Promise.all([
          api(base(id),{signal}).catch(error=>({error})), records?.peek(id,'timeline',signal)
        ]);
        if (signal.aborted || id !== state.caseId) return;
        if (native.error && !incoming?.length) throw native.error;
        renderTimelineHistory(incoming?.length ? records.merge(native.items || [],incoming) : native.items);
      } catch (error) {
        if (!signal.aborted) $('tasks').textContent = error.message;
        return;
      }
    }
    $('tasks').scrollTop = 0;
    const current = $('tasks').querySelector('[aria-current]');
    if (current) $('tasks').scrollTop = current.parentElement.offsetTop - $('tasks').clientHeight / 2;
    if (keyboard) focusRow();
  }
  historyTrigger.onpointerenter = event => {
    if (event.pointerType === 'touch') return;
    clearTimeout(historyTimer);
    historyTimer = setTimeout(()=>showTimelineHistory(),150);
  };
  timelineHistory.onpointerenter = () => clearTimeout(historyTimer);
  historyTrigger.onpointerleave = timelineHistory.onpointerleave = event => {
    if (event.pointerType === 'touch') return;
    clearTimeout(historyTimer);
    historyTimer = setTimeout(closeTimelineHistory,240);
  };
  historyTrigger.onclick = event => {
    if (state.kind !== 'timeline') return switchMode('timeline');
    if (timelineHistory.hidden || event.detail === 0 || event.pointerType === 'mouse') showTimelineHistory(!event.detail);
    else closeTimelineHistory();
  };
  historyTrigger.onkeydown = event => {
    if (event.key !== 'ArrowDown') return;
    event.preventDefault();
    showTimelineHistory(true);
  };
  timelineHistory.onkeydown = event => {
    if (!['ArrowUp','ArrowDown','Home','End'].includes(event.key)) return;
    event.preventDefault();
    const buttons = [...$('tasks').querySelectorAll('[data-job]')];
    const next = buttons.indexOf(event.target.closest('.timeline-history-row')?.firstElementChild) + (event.key==='ArrowUp' ? -1 : 1);
    buttons[event.key==='Home'?0:event.key==='End'?buttons.length-1:(next+buttons.length)%buttons.length]?.focus();
  };
  $('tasks').onclick = async event => {
    const button = event.target.closest('button');
    if (!button || state.busy) return;
    const job = historyRows.find(row => row.id === (button.dataset.job || button.dataset.renameTimeline));
    if (!job) return;
    closeTimelineHistory();
    historyTrigger.focus({preventScroll:true});
    if (button.dataset.renameTimeline) {
      renameTarget = {job,caseId:state.caseId};
      $('timelineName').value = timelineLabel(job);
      $('timelineRenameHint').textContent = job.delivery ? '保存名称时，会将这份时间轴和生成的文件一并保存到本案。' : '仅修改办理记录中的名称，已有导出文件保持原名。';
      $('timelineRenameError').hidden = true;
      $('timelineRenameSave').textContent = job.delivery ? '保存到本案' : '保存';
      $('timelineRename').showModal();
      $('timelineName').select();
      return;
    }
    if (state.kind === 'timeline' && job.id === state.job?.id && !$('detailPanel').hidden && !timelineIntake) return;
    await openTaskFromHistory(job);
    if (state.kind==='timeline' && state.job?.id===job.id) {
      state.selectedHistory = true;
      renderTimelineHistory(historyRows);
      await refresh();
    }
  };
  $('timelineRenameCancel').onclick = () => $('timelineRename').close();
  $('timelineRename').oncancel = event => { if ($('timelineRenameSave').disabled) event.preventDefault(); };
  $('timelineRename').onclose = () => { renameTarget = null; };
  $('timelineRenameForm').onsubmit = async event => {
    event.preventDefault();
    const {job,caseId} = renameTarget;
    const name = $('timelineName').value.trim();
    const error = $('timelineRenameError');
    const controls = [...event.currentTarget.elements];
    if (caseId !== state.caseId || $('timelineRenameSave').disabled) return;
    if (!name || [...name].length > 80) {
      error.textContent = '请输入 1 至 80 个字符的时间轴名称';
      error.hidden = false;
      $('timelineName').focus();
      return;
    }
    if (name === timelineLabel(job)) return $('timelineRename').close();
    controls.forEach(control=>control.disabled=true);
    try {
      if (job.delivery) {
        const record = await records.read(job);
        if (!record || record.id !== job.id) throw Error('记录已更新，请刷新后重试。');
        await records.commit(record);
      }
      const result = await api(base(caseId)+'/'+job.id+'/timeline-name',{
        method:'PUT',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({name,previous_name:job.timeline_name || ''})
      });
      if (state.caseId !== caseId) return;
      for (const row of [job,state.job,...state.tasks]) {
        if (row?.id === result.id) row.timeline_name = result.timeline_name;
      }
      $('timelineRename').close();
      updateTimelineLabel();
      toast('时间轴已重命名');
      if (state.kind === 'timeline') await refresh();
    } catch (reason) {
      error.textContent = reason.message;
      error.hidden = false;
    } finally {
      controls.forEach(control=>control.disabled=false);
    }
  };
  $('workspaceTasks').onclick = event => openTaskFromHistory(state.tasks.find(row=>row.id===event.target.closest('[data-workspace-job]')?.dataset.workspaceJob));
  function artifactLinks(job, revision, artifacts){return artifacts.map((row,index)=>`<a href="${base()}/${job.id}/artifacts/${index}?revision=${revision}" download ${row.name.endsWith('.json')?'':'data-save-work-product'}>${esc(row.name)}</a>`).join('');}
  function sourceLocation(ref){if(/^第\s*\d+\s*段$/.test(ref.locator))return '未取得原件页码或段落位置，请按引句查找';if(/\.docx?$/i.test(ref.path)&&/^第\s*\d+\s*页$/.test(ref.locator))return '页码依据尚未确认，请按引句查找';return ref.locator;}
  function timelineSourceLocation(ref, eventId) {
    return state.timelineLocations?.[eventId] || sourceLocation(ref);
  }
  function verificationLabel(ref) {
    if (ref?.verified === true) return '引句已逐字匹配';
    return ref?.verification_note || (ref?.verified === false ? '引句待核' : '');
  }
  function verificationNote(ref, reason = '') {
    const note = verificationLabel(ref);
    return note && note !== reason ? '<small class="note" data-citation-check>' + esc(note) + '</small>' : '';
  }
  function stopTimelineGlow() {
    timelineGlowGeneration++;
    if (timelineGlow) {
      const glow = timelineGlow;
      timelineGlow = null;
      timelineGlowHost = null;
      timelineGlowStopped = Promise.resolve(glow.finish()).catch(() => {});
    }
    return timelineGlowStopped;
  }
  function syncTimelineGlow() {
    const host = $('timelineProgressGlow');
    const job = state.job;
    const working = state.kind === 'timeline' && job?.kind === 'timeline'
      && ['running','queued'].includes(job.status) && !$('detailPanel').hidden
      && window.ApexLifecycle?.active !== false && document.visibilityState === 'visible';
    if (!working || !host || typeof startSummaryGenerationGlow !== 'function') {
      if (timelineGlow) stopTimelineGlow();
      return;
    }
    const label = job.status === 'queued' ? '等待任务开始…' : '正在提炼时间轴…';
    if (timelineGlow && timelineGlowHost === host) {
      timelineGlow.setStatus(label);
      return;
    }
    if (timelineGlow) stopTimelineGlow();
    const generation = ++timelineGlowGeneration;
    timelineGlowStopped.then(() => {
      if (generation !== timelineGlowGeneration || !host.isConnected || $('timelineProgressGlow') !== host
          || $('detailPanel').hidden || state.kind !== 'timeline' || state.job?.id !== job.id
          || !['running','queued'].includes(state.job?.status) || window.ApexLifecycle?.active === false
          || document.visibilityState !== 'visible') return;
      timelineGlow = startSummaryGenerationGlow(host, state.job.status === 'queued' ? '等待任务开始…' : '正在提炼时间轴…', null);
      timelineGlowHost = host;
    });
  }
  function renderTimelineProgress(job) {
    let card = $('detail').querySelector('.timeline-progress-card');
    if (!card || card.dataset.jobId !== String(job.id)) {
      stopTimelineGlow();
      $('detail').innerHTML = `<section class="timeline-progress-card" data-job-id="${esc(job.id)}" aria-labelledby="timelineProgressTitle">
        <header class="timeline-progress-header">
          <div class="timeline-progress-identity"><span class="workflow-icon-tile">${icon('document')}</span><div><p class="timeline-progress-eyebrow">案件时间轴</p><h2 id="timelineProgressTitle">案件事实时间轴</h2></div></div>
          <div class="timeline-progress-actions">
            <span id="timelineProgressStatus" class="timeline-progress-status"></span>
            <button id="cancelJob" class="button" type="button">停止任务</button>
            <button id="resumeJob" class="button" type="button">继续办理</button>
            <button id="previousTimeline" class="button" type="button">返回上一版</button>
            <button id="reselectTimeline" class="button primary" type="button">返回选材</button>
          </div>
        </header>
        <div class="timeline-progress-main">
          <div class="timeline-progress-content">
            <div class="timeline-progress-heading"><span>当前进度</span><strong id="timelineProgressPercent"></strong></div>
            <progress id="timelineProgressBar" max="100" aria-label="时间轴提取进度"></progress>
            <div class="timeline-progress-current" role="status" aria-live="polite"><span class="timeline-progress-current-icon">${icon('document')}</span><div><span class="timeline-progress-current-label">当前办理</span><p id="timelineProgressMessage"></p><p id="timelineProgressFile" hidden></p></div></div>
          </div>
          <div id="timelineProgressGlow" class="timeline-progress-glow" aria-hidden="true"></div>
        </div>
        <div class="timeline-progress-meta"><div><strong id="timelineProgressSources"></strong><span>材料</span></div><div><strong id="timelineProgressEvents"></strong><span>已保留事件检查点</span></div><div><strong id="timelineProgressRevision"></strong><span>成果版本</span></div></div>
        <p class="timeline-progress-note">材料版本已固定；原件变化时不会继续办理或打开旧引用。</p>
        <div id="timelineProgressDownloads" class="timeline-progress-downloads" hidden></div>
        <details class="timeline-progress-steps"><summary>${icon('chevron')}<span>办理步骤</span><span id="timelineProgressStepCount"></span></summary><ol id="timelineProgressSteps"></ol></details>
      </section>`;
      card = $('detail').querySelector('.timeline-progress-card');
    }
    updateTimelineProgress(job);
    syncTimelineGlow();
  }
  function updateTimelineProgress(job, keepGlow = false) {
    const card = $('detail').querySelector('.timeline-progress-card');
    if (!card || card.dataset.jobId !== String(job.id)) return;
    const working = ['running','queued'].includes(job.status);
    card.dataset.status = job.status;
    $('timelineProgressStatus').textContent = statusNames[job.status] || job.status;
    const stopped = ['failed','cancelled','interrupted'].includes(job.status);
    const revisionPath = stopped && revisionFile(job);
    $('cancelJob').hidden = !working && !['failed','interrupted'].includes(job.status);
    $('cancelJob').textContent = working ? '停止任务' : '取消任务';
    $('resumeJob').hidden = !stopped || !!revisionPath;
    $('previousTimeline').hidden = !stopped || !previousTimeline(job);
    $('reselectTimeline').hidden = !stopped;
    card.querySelector('.timeline-progress-note').textContent = revisionPath
      ? '本次任务已固定原文件版本。请返回选材，取消勾选该文件或换用清洁稿。'
      : '材料版本已固定；原件变化时不会继续办理或打开旧引用。';
    $('timelineProgressGlow').hidden = !working && !keepGlow;
    const rawProgress = job.progress;
    const progress = rawProgress === null || rawProgress === undefined || rawProgress === '' ? NaN : Number(rawProgress);
    const value = Number.isFinite(progress) ? Math.max(0, Math.min(100, progress)) : null;
    $('timelineProgressPercent').textContent = value === null ? '—' : `${value}%`;
    if (value === null) $('timelineProgressBar').removeAttribute('value');
    else $('timelineProgressBar').value = value;
    const message = String(job.message || (working ? '等待任务状态更新' : '暂无办理说明'));
    const reading = message.match(/^(读取材料\s+\d+\s*\/\s*\d+)[：:]\s*([\s\S]+)$/);
    const updateText = (node, text) => { if (node.textContent !== text) node.textContent = text; };
    updateText($('timelineProgressMessage'), reading ? reading[1] : message);
    const file = $('timelineProgressFile');
    const path = reading?.[2] || revisionPath || '';
    file.hidden = !path;
    updateText(file, path);
    file.title = path;
    $('timelineProgressSources').textContent = String((job.sources || []).length);
    $('timelineProgressEvents').textContent = String((job.timeline_events || []).length);
    $('timelineProgressRevision').textContent = String(job.versions?.length ?? (job.artifacts?.length ? 1 : 0));
    const steps = job.steps || [];
    $('timelineProgressStepCount').textContent = steps.length ? `${steps.length} 条` : '';
    const stepHtml = steps.map(step => `<li><time>${esc(displayTime(step.at))}</time><span>${esc(step.message)}</span></li>`).join('') || '<li class="note">暂无办理步骤</li>';
    if ($('timelineProgressSteps').innerHTML !== stepHtml) $('timelineProgressSteps').innerHTML = stepHtml;
    const links = artifactLinks(job, job.revision, job.artifacts || []);
    const versions = job.versions?.length > 1 ? `<details><summary>历史成果版本</summary>${job.versions.slice(0,-1).map(version=>`<p>第 ${esc(version.revision)} 版</p><div class="downloads">${artifactLinks(job,version.revision,version.artifacts || [])}</div>`).join('')}</details>` : '';
    const downloads = $('timelineProgressDownloads');
    const downloadHtml = links ? `<div class="downloads">${links}</div>${versions}` : versions;
    if (downloads._timelineProgressMarkup !== downloadHtml) {
      const wasOpen = downloads.querySelector('details')?.open;
      downloads.innerHTML = downloadHtml;
      if (wasOpen && downloads.querySelector('details')) downloads.querySelector('details').open = true;
      downloads._timelineProgressMarkup = downloadHtml;
    }
    downloads.hidden = !downloadHtml;
  }
  function renderDetail(){
    const job = state.job;
    if (!job) return;
    const existingReview = $('detail').querySelector('.timeline-editor:not([hidden])');
    const previousReviewScroll = existingReview?.querySelector('.timeline-review-body').scrollTop || 0;
    const completed = job.kind === 'timeline' && job.status === 'completed';
    if (completed && timelineCompletionTransition?.caseId === state.caseId && timelineCompletionTransition.jobId === job.id) return;
    const progressCard = $('detail').querySelector('.timeline-progress-card');
    if (completed && progressCard?.dataset.jobId === String(job.id) && timelineGlow && window.ApexLifecycle?.active !== false) {
      updateTimelineProgress(job, true);
      const transition = {caseId:state.caseId, jobId:job.id};
      timelineCompletionTransition = transition;
      stopTimelineGlow().then(() => {
        if (timelineCompletionTransition !== transition) return;
        timelineCompletionTransition = null;
        if (state.caseId === transition.caseId && state.job?.id === transition.jobId && state.job.status === 'completed' && state.kind === 'timeline') renderDetail();
      });
      return;
    }
    const newTimeline = completed && timelineJob !== job.id;
    timelineDelivery.beforeRender(newTimeline);
    if (newTimeline) closeTimelinePopovers();
    $('detailPanel').hidden=false;$('detailPanel').classList.toggle('is-delivered',job.status==='completed');document.body.classList.toggle('reviewing-result',job.status==='completed');document.body.classList.toggle('timeline-progress-active',job.kind==='timeline'&&!completed&&state.kind==='timeline');if(job.status==='completed'&&$('detailPanel').dataset.deliveredJob!==job.id){$('inputStage').open=false;$('detailPanel').dataset.deliveredJob=job.id;}
    if (completed) {
      stopTimelineGlow();
      const visible = visibleTimelineEvents(job.timeline_events || []);
      const cards = timelineDisplayEvents(job, visible);
      $('detail').innerHTML = renderTimeline(job, visible, cards) + timelineDelivery.render(job, timelineFilter === 'excluded' ? 0 : cards.length);
      if (visible.length && window.ApexLifecycle?.active !== false) timelineAnimationPending = false;
      const editor = $('detail').querySelector('.timeline-editor:not([hidden])');
      if (editor && editor.dataset.reviewId === existingReview?.dataset.reviewId) editor.querySelector('.timeline-review-body').scrollTop = previousReviewScroll;
      timelineDelivery.loadPreview();
      syncTimelinePosition();
      requestAnimationFrame(() => window.dispatchEvent(new Event('scroll')));
    } else if (job.kind === 'timeline') renderTimelineProgress(job);
    else { stopTimelineGlow(); renderOtherJob(job); }
    syncTimelineToolbar();
    if(state.busy)$('detail').querySelectorAll('input,textarea,button').forEach(el=>{if(el.dataset.busyDisabled===undefined)el.dataset.busyDisabled=String(el.disabled);el.disabled=true;});
  }
  const factFilters = {
    all:'全部', issues:'只看疑点', contradicted:'有矛盾', missing:'缺依据或待核', supported:'有依据', other:'观点与请求',
  };
  const factTypes = {fact:'待证事实',legal:'法律观点',request:'诉讼请求',opinion:'推测或意见'};
  const factLabels = {supported:'找到支持材料',contradicted:'材料存在矛盾',not_found:'未找到依据',inference:'依据待核'};
  const factReviewLabels = {confirmed:'同意判断',amended:'标记要改',rejected:'不同意 AI 判断',pending:'暂不判断'};
  function confirmFactLabel(row) {
    if (factGroup(row)==='other') return '同意分类';
    return {supported:'确认原文支持',contradicted:'确认有矛盾',not_found:'未找到依据',inference:'仍需核实'}[row.status] || '同意判断';
  }
  function decisionLabel(row) {
    return row.review_status==='confirmed' ? confirmFactLabel(row) : factReviewLabels[row.review_status] || '';
  }
  const needsReason = row => ['rejected','amended'].includes(row.review_status);
  const noteLabel = row => needsReason(row) ? '写明原因或建议改法（必填）' : '我的备注（选填）';
  const isIssue = row => ['contradicted','missing'].includes(factGroup(row));
  function issueList(rows) {
    return rows.filter(isIssue).map((row,index) => [
      (index+1)+'. '+[row.document_locator, row.claim].filter(Boolean).join('　'),
      'AI 提示　'+[factState(row),row.reason].filter(Boolean).join('　'),
      ...(row.evidence||[]).map(ref=>'对照材料　'+[ref.path,sourceLocation(ref),ref.quote].filter(Boolean).join('　')),
      '我的判断　'+(!row.review_status || row.review_status==='pending'?'尚未判断':decisionLabel(row))
    ].filter(Boolean).join('\n')).join('\n\n');
  }
  let factView = {id:null,filter:'all',selected:null};
  function factGroup(row) {
    if (row.statement_type && row.statement_type !== 'fact') return 'other';
    if (row.status === 'contradicted' || row.status === 'supported') return row.status;
    return 'missing';
  }
  function factState(row) {
    return factGroup(row) === 'other' ? (factTypes[row.statement_type] || '文书意见') :
      factLabels[row.status] || '依据待核';
  }
  function chooseFactRow(rows, filter) {
    return rows.find(row => row.id === factView.selected) ||
      (filter === 'all' && rows.find(row => factGroup(row) === 'contradicted' && (!row.review_status || row.review_status === 'pending'))) ||
      (filter === 'all' && rows.find(row => factGroup(row) === 'missing' && (!row.review_status || row.review_status === 'pending'))) ||
      rows[0];
  }
  function reminderOn(row) {
    return row._remind ?? (state.job.review_reminders?.[row.id]?.enabled === true);
  }
  function renderReminderChoice(row) {
    if (!['amended','rejected'].includes(row.review_status) || row.statement_type !== 'fact' || !row.evidence?.length) return '';
    if (state.job.results.filter(item => item.claim === row.claim).length !== 1)
      return '<p class="note">原句重复，无法单独开启提醒。</p>';
    const enabled = reminderOn(row);
    const saved = state.job.review_reminders?.[row.id]?.enabled === true;
    const hint = enabled ? (saved ? '在这里关闭并保存即可撤回。' : '保存复核后生效。')
      : saved ? '保存后停止提醒。' : '';
    return `<button class="button small" type="button" aria-pressed="${enabled}" aria-describedby="factReminderScope" data-remind>
      ${enabled ? '✓ ' : ''}本案再次核对时提醒我</button>
      <span class="note" id="factReminderScope">${hint}仅在原句、初核结论、所选材料版本和引文均相同时展示。</span>`;
  }
  function refreshReminderChoice(row) {
    const holder = $('factReminderChoice');
    holder.innerHTML = renderReminderChoice(row);
    $('detail').querySelector('[data-fact-select][aria-current="true"] [data-reminder-state]').textContent = reminderOn(row) ? '提醒已选' : '';
  }
  async function showPreviousCorrection(button) {
    const job = state.job, id = state.caseId, rowId = button.closest('[data-result]').dataset.result;
    const output = $('factPreviousNote');
    const open = button.getAttribute('aria-expanded') !== 'true';
    button.setAttribute('aria-expanded', String(open));
    output.hidden = !open;
    output.textContent = open ? '正在核对材料版本和引文…' : '';
    if (!open) return;
    const loading = output.firstChild;
    const current = () => state.job === job && state.caseId === id && loading.isConnected;
    try {
      const result = await api(`${base(id)}/${job.id}/review-reminder/${encodeURIComponent(rowId)}?revision=${job.revision}`, {cache:'no-store'});
      if (!current()) return;
      const previous = result.correction;
      if (!previous) { output.textContent = result.reason; return; }
      output.innerHTML = `<strong>${esc(factReviewLabels[previous.status])}</strong>
        <span class="note">${esc(displayTime(previous.at))} · 第 ${esc(previous.revision)} 版 · 事项 ${esc(previous.item_id)}</span>
        <p>${esc(previous.note)}</p><span class="note">原句、初核结论、材料版本和引文一致。仅供参考，请独立复核本次结果。</span>`;
    } catch (error) {
      if (current()) output.textContent = error.message;
    }
  }
  function renderFactReview(job) {
    const rows = job.results || [];
    // The history already held by this view is a discovery hint only. Request
    // the verified opinion only when the user opens the comparison.
    const prior = new Set();
    for (const task of state.tasks) {
      if (task.kind !== 'fact_check' || task.case_id !== job.case_id || task.created_at >= job.created_at || !task.review_reminders) continue;
      for (const old of task.results) if (task.review_reminders[old.id]?.enabled) prior.add(old.claim);
    }
    if (job.id !== factView.id) factView = {id:job.id,filter:'all',selected:null};
    const counts = {all:rows.length,contradicted:0,missing:0,supported:0,other:0};
    for (const row of rows) counts[factGroup(row)]++;
    const reviewed = rows.filter(row => row.review_status && row.review_status !== 'pending').length;
    counts.issues = counts.contradicted + counts.missing;
    const scope = factView.filter;
    const visible = rows.filter(row => scope === 'all' || (scope==='issues' ? isIssue(row) : factGroup(row) === scope));
    const active = chooseFactRow(visible, scope);
    factView.selected = active?.id || null;
    const position = visible.indexOf(active);
    const next = visible[position + 1];
    const previous = visible[position - 1];
    const source = job.draft_source?.path?.split('/').pop();
    return `<section class="fact-workbench" aria-label="文书事实复核">
      <header class="fact-review-header">
        <div><h3>${counts.issues ? '建议先看这 '+counts.issues+' 处疑点' : counts.supported ? 'AI 未标出明显疑点' : '请查看原句和材料'}</h3>
        <p class="note">${counts.issues ? [counts.contradicted && counts.contradicted+' 处有矛盾',counts.missing && counts.missing+' 处缺依据或需要核实'].filter(Boolean).join('，')+'。未找到依据不代表写错。' : '可逐项查看依据，自行判断。'}</p>
        <p class="note">${source ? esc(source)+' · ' : ''}<span id="factReviewCount">${reviewed} / ${rows.length} 项已复核</span></p></div>
        <div class="entry-controls">
          ${counts.issues?'<button type="button" class="button" id="copyFactIssues">复制疑点清单</button>':''}
          <button id="useForBook" class="button workflow-tool" type="button">${icon('folder')}编排证据</button>
          <details class="fact-exports"><summary class="button workflow-tool">${icon('download')}下载核对成果</summary>
            <div class="fact-export-links"><div class="downloads">${artifactLinks(job,job.revision,job.artifacts || [])}</div>
            ${(job.versions || []).slice(0,-1).reverse().map(version=>`<div><p class="note">第 ${version.revision} 版</p><div class="downloads">${artifactLinks(job,version.revision,version.artifacts)}</div></div>`).join('')}</div>
          </details>
        </div>
      </header>
      <div class="fact-grid">
        <aside class="fact-index" aria-label="文书事项索引">
          <div class="fact-filter" role="group" aria-label="筛选文书事项">${Object.entries(factFilters).map(([value,label])=>
            `<button class="button small" type="button" data-fact-filter="${value}" aria-pressed="${scope===value}">${label} <span>${counts[value]}</span></button>`).join('')}</div>
          <nav aria-label="文书事项" class="fact-rail">${visible.map(row=>`<button class="fact-rail-item" type="button" data-fact-select="${esc(row.id)}" aria-current="${row.id===active?.id?'true':'false'}">
            <span class="fact-item-meta">${esc(row.document_locator || '事项 '+row.id)}<span data-reminder-state>${reminderOn(row)?'提醒已选':''}</span></span>
            <strong title="${esc(row.claim)}">${esc(row.claim)}</strong>
            <span class="fact-item-meta"><span data-fact-tone="${factGroup(row)}">${esc(factState(row))}</span>${prior.has(row.claim)?'<span>曾有纠正</span>':''}<span data-fact-reviewed>${row.review_status && row.review_status!=='pending'?esc(decisionLabel(row)):''}</span></span>
          </button>`).join('') || '<p class="note fact-empty">这个范围没有文书事项。</p>'}</nav>
        </aside>
        <div class="fact-reader">${active ? renderFactItem(active, position, visible.length, previous, next, prior.has(active.claim)) : '<div class="fact-empty"><h3>没有匹配事项</h3><button class="button" type="button" data-fact-filter="all">查看全部事项</button></div>'}</div>
      </div>
      <footer class="fact-save-area">
        <span class="note" id="factSaveState" role="status">${state.reviewDirty?'可只保存你看过的几项，其余仍待判断。':'当前成果第 '+job.revision+' 版'}</span>
        <div class="entry-controls"><button id="restoreFactReview" class="button" type="button" ${state.reviewDirty?'':'hidden'}>撤销未保存修改</button>
        <button id="saveReview" class="button primary" type="button" ${state.reviewDirty?'':'disabled'}>保存我的判断</button></div>
      </footer>
    </section>`;
  }
  function renderFactItem(row, position, total, previous, next, hasPrevious) {
    const refs = row.evidence || [];
    const group = factGroup(row);
    const title = group === 'other' ? '事项说明' : '材料原文';
    return `<article data-result="${esc(row.id)}" class="fact-item">
      <div class="fact-comparison">
      <section class="fact-document-statement">
        <header><div><span class="note">${esc(row.document_locator || '事项 '+row.id)}</span><h3 id="factCurrentItem" tabindex="-1">文书原句</h3></div>
          <span class="fact-status" data-fact-tone="${group}">${esc(factState(row))}</span></header>
        <p>${esc(row.claim)}</p>
      </section>
      <section class="fact-material-review">
        <header><h3>${title}</h3>${group==='other'?'':'<span class="note">AI 初核</span>'}</header>
        ${row.reason?`<p class="fact-reason">${esc(row.reason)}</p>`:''}
        ${refs.map(ref=>`<div class="fact-quote">
          <div><strong title="${esc(ref.path)}">${esc(ref.path?.split('/').pop())}</strong><span class="note">${esc(sourceLocation(ref))}</span></div>
          <blockquote>${esc(ref.quote)}</blockquote>
          ${verificationNote(ref, row.verification_note || row.reason)}
          <button class="button small workflow-tool" type="button" data-source="${esc(ref.id)}" data-result-source="${esc(row.id)}">${icon('document')}核对关联原文</button>
        </div>`).join('') || (group==='other'?'':'<p class="fact-no-source note">所选材料中没有可引证的原句。</p>')}
      </section>
      </div>
      <section class="fact-human-review">
        <div class="fact-review-title"><h3>你的判断（可选）</h3>
          ${hasPrevious ? '<button class="button small" type="button" data-previous-correction aria-expanded="false" aria-controls="factPreviousNote">比对本案历史纠正</button>' : ''}
        </div>
        <div id="factPreviousNote" role="status" hidden></div>
        <div class="review-actions" role="group" aria-label="你的判断">${Object.entries(factReviewLabels).map(([value,label])=>
          `<button class="button small" type="button" data-review="${value}" aria-pressed="${(row.review_status || 'pending')===value}">${value==='confirmed'?confirmFactLabel(row):label}</button>`).join('')}</div>
        <label for="factNote">${noteLabel(row)}</label><textarea id="factNote" rows="2" maxlength="2000" data-note aria-required="${needsReason(row)}" placeholder="例如，去掉“已全部付清”，向客户补要剩余款项的回单。">${esc(row.review_note)}</textarea>
        <div id="factReminderChoice">${renderReminderChoice(row)}</div>
      </section>
      <nav class="fact-turn" aria-label="切换文书事项">
        <button class="button small" type="button" data-fact-select="${esc(previous?.id)}" ${previous?'':'disabled'}>上一项</button>
        <span class="note">${position+1} / ${total}</span>
        <button class="button small" type="button" data-fact-select="${esc(next?.id)}" ${next?'':'disabled'}>下一项</button>
      </nav>
    </article>`;
  }
  function keepFactSelectionVisible(rail) {
    const selected = rail.querySelector('[aria-current="true"]');
    if (!selected) return;
    const bounds = rail.getBoundingClientRect();
    const row = selected.getBoundingClientRect();
    if (row.bottom > bounds.bottom) rail.scrollTop += row.bottom - bounds.bottom;
    else if (row.top < bounds.top) rail.scrollTop -= bounds.top - row.top;
  }
  function showUnsavedFactReview() {
    $('factSaveState').textContent = '可只保存你看过的几项，其余仍待判断。';
    $('restoreFactReview').hidden = false;
    $('saveReview').disabled = state.busy;
    $('useForBook').disabled = true;
  }
  function renderOtherJob(job) {
    $('timelineTopFilters').replaceChildren();
    closeTimelinePopovers();
    if (job.kind === 'knowledge_match' && job.status === 'completed') {
      const knowledge = window.StellaCaseKnowledge;
      const workspace = $('detail').querySelector('[data-knowledge-workspace]');
      if (workspace?.dataset.knowledgeWorkspace !== knowledge.resultKey(job)) {
        knowledge.invalidate();
        $('detail').innerHTML = knowledge.render(job, {
          downloads:artifactLinks(job, job.revision, job.artifacts || []),
          sourceLocation:knowledgeSourceLocation
        });
        window.StellaCaseTaskEntry?.($('rerunKnowledge'), () => knowledgeTask(job.sources.map(row=>row.path),
          job.draft || '', $('knowledgeQuestions').value, job.knowledge_position));
      }
      if (job.case_id) knowledge.hydrate(knowledgeContext());
      return;
    }
    if (job.status === 'completed' && job.kind === 'fact_check') {
      $('detail').innerHTML = renderFactReview(job);
      keepFactSelectionVisible($('detail').querySelector('.fact-rail'));
      return;
    }
    if (job.status === 'completed' && job.kind === 'evidence_book') {
      $('detail').innerHTML = evidencePlan.renderDelivery(job);
      return;
    }
    const busyJob = ['running','queued'].includes(job.status);
    const resumable = ['failed','cancelled','interrupted'].includes(job.status);
    $('detail').innerHTML = `<section class="workspace-progress">
      <header><div><h3>${esc(jobName(job))}</h3><p class="note">${esc(statusNames[job.status])}</p></div>
      ${busyJob ? '<button id="cancelJob" class="button" type="button">停止任务</button>' : resumable ? '<button id="resumeJob" class="button primary" type="button">继续办理</button>' : ''}</header>
      <p ${job.status==='failed'?'class="warning"':''}>${esc(job.message)}</p>
      <progress value="${job.progress}" max="100" aria-label="办理进度"></progress>
      <details><summary>查看办理过程</summary>${(job.steps || []).map(step=>`<p class="note">${esc(displayTime(step.at))} · ${esc(step.message)}</p>`).join('')}</details>
    </section>`;
    if(job.kind==='timeline')$('detail').innerHTML+=renderTimeline(job,[]);
  }
  let timelineReviewOpen=false,timelineAnimationPending=false;
  const timelineCompactKey = 'stella.caseTimeline.compact';
  let timelineCompact = false;
  try { timelineCompact = localStorage.getItem(timelineCompactKey) === 'true'; }
  catch { /* Start in the detailed view when storage is unavailable. */ }
  let timelineSelection='',timelineFilter='all',timelineParty='',timelineCategory='',timelineJob='',timelineSelected=new Set();
  const timelineFilters = {all:'全部事件',unknown:'日期不确定',pending:'待复核',excluded:'已删除'};
  function visibleTimelineEvents(events) {
    if (timelineJob !== state.job.id) return events.filter(row => row.review_status !== 'excluded');
    return events.filter(row => {
      const active = row.review_status !== 'excluded';
      const status = timelineFilter === 'all' ? active : timelineFilter === 'unknown' ? active && row.date_precision === 'unknown' : row.review_status === timelineFilter;
      const party = row.party || row.evidence?.[0]?.party || '待确认';
      const match = ['我方','对方'].includes(timelineParty) ? materialSide(party) === materialSide(timelineParty) : party === timelineParty;
      return status && (!timelineParty || match)
        && (!timelineCategory || (row.category || '其他') === timelineCategory);
    });
  }
  function timelineDisplayEvents(job, visible) {
    const byId = new Map(visible.map(row => [row.id, row]));
    const members = new Map();
    for (const group of job.timeline_duplicate_groups || []) {
      const rows = group.map(id => byId.get(id)).filter(row => row &&
        ['pending','confirmed'].includes(row.review_status) &&
        ['date_text','description','actors'].every(key => (row[key] || '') === (row.original?.[key] || '')));
      if (rows.length > 1) rows.forEach(row => members.set(row.id, rows));
    }
    const used = new Set(), result = [];
    for (const row of visible) {
      if (used.has(row.id)) continue;
      const rows = members.get(row.id) || [row];
      rows.forEach(item => used.add(item.id));
      const primary = rows[0];
      result.push(rows.length === 1 ? primary : {...primary, _duplicateRows:rows,
        review_status:rows.some(item => item.review_status === 'pending') ? 'pending' : primary.review_status,
        requires_review:rows.some(item => item.requires_review)});
    }
    return result;
  }
  function timelineDateKey(row) {
    if (row._savedDateText !== undefined && row._savedDateText !== row.date_text) return `draft:${row.id}`;
    if (!row.sort_start) return 'unknown';
    if (row.date_precision === 'range') return `range:${row.date_text.normalize('NFKC').replace(/\s+/g, '')}`;
    return `${row.date_precision}:${row.sort_start}:${row.sort_end}`;
  }
  function timelineDateLabel(row) {
    if (row.sort_start && (row._savedDateText === undefined || row._savedDateText === row.date_text)) {
      const [year, month, day] = row.sort_start.split('-').map(Number);
      if (row.date_precision === 'day') return `${year}年${month}月${day}日`;
      if (row.date_precision === 'month') return `${year}年${month}月`;
      if (row.date_precision === 'year') return `${year}年`;
    }
    if (row._savedDateText !== undefined && row._savedDateText !== row.date_text) return row.date_text || '日期不明';
    return row.sort_start ? row.date_text : '日期不确定';
  }
  function timelineDateNodes(cards) {
    const nodes = new Map();
    for (const row of cards) {
      const key = timelineDateKey(row);
      if (!nodes.has(key)) nodes.set(key, {key, label:timelineDateLabel(row), rows:[]});
      nodes.get(key).rows.push(row);
    }
    return [...nodes.values()];
  }
  const timelinePaymentTablePrefix = /^(附表|付款情况表|付款明细表)(?:中)?(?:记载|载明|列明|显示)[，,:：\s]*/;
  const timelineTransferAccount = /(元(?:至|转入|汇入)[^，,。；;]{1,80}?)(?:账户|账号)[：:\s]*([A-Za-z0-9][A-Za-z0-9-]{5,})(?=。?$)/;
  function compactTimelineText(row) {
    let text = row.description.trim()
      .replace(timelinePaymentTablePrefix, (_, table) => table === '附表' ? '附表记载' : '付款表记载')
      .replace(/^(仲裁请求|诉讼请求)(?:载明|记载)[，,:：\s]*/, '$1')
      .replace(/之日起计算资金占用利息/g, '之日起计资金占用利息');
    if (row.date_precision === 'day' && (row._savedDateText === undefined || row._savedDateText === row.date_text)) {
      text = text.replace(/(^|于|自|截至|主张|约定|[，,：:；;。])(\d{4})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})(?:\s*[日号])?(?![\dA-Za-z_./-])/g,
        (match, prefix, year, month, day) => `${year}-${month.padStart(2, '0')}-${day.padStart(2, '0')}` === row.sort_start ? prefix + '当日' : match);
      text = text.replace(/^当日[，,]\s*/, '').replace(/于当日(?=支付|签订|签署|收到|发出|办理|前往)/g, '')
        .replace(/自当日支付之日起计资金占用利息/g, '自当日付款起计资金占用利息');
    }
    // Omit only the trailing transfer account number. The payee, amount,
    // currency, direction and any qualifications remain in the reading text.
    text = text.replace(timelineTransferAccount, '$1');
    return text.replace(/(?<![\d.,，])(\d{4,})(\.\d+)?(?=\s*[万亿]?元)/g,
      (_, integer, fraction = '') => integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + fraction);
  }
  function timelinePaymentDetail(row, brief) {
    // Only a literal transfer row has a shared payer/payee heading. Claims,
    // payment terms and interest bases retain their own complete wording.
    if (row.date_precision !== 'day' || row.category !== '履行付款') return null;
    const match = brief.match(/^(附表记载|付款表记载)([^，,。；;\s]{1,60}?)支付([^，,。；;\d]+?)(\d[\d,]*(?:\.\d+)?[万亿]?元)至([^，,。；;]+)。?$/);
    const account = row.description.match(timelineTransferAccount);
    if (!match || !account) return null;
    const [, attribution, payer, purpose, amount, payee] = match;
    if (payer !== row.actors && !/^(?:被?申请人|原告|被告|被?上诉人)$/.test(payer)) return null;
    return {heading:`${attribution} · ${payer}付至${payee}`, detail:`${purpose} ${amount}${timelineCompact ? '' : `（账户 ${account[2]}）`}`};
  }
  function renderTimeline(job, visible, cards = timelineDisplayEvents(job, visible)) {
    if (timelineJob !== job.id) {
      timelineJob = job.id;
      timelineDelivery.resetDraft();
      timelineReviewOpen = false;
      timelineSelection = '';
      timelineFilter = 'all';
      timelineParty = '';
      timelineCategory = '';
      timelineSelected.clear();
    }
    if (job.status !== 'completed') return `<p class="note">已保留${(job.timeline_events||[]).length}项事件检查点；提取完成后可复核和导出。</p>`;
    const events = job.timeline_events || [];
    if (!visible.some(row => row.id === timelineSelection)) {
      timelineSelection = visible[0]?.id || '';
      timelineReviewOpen = false;
    }
    const selected = visible.find(row => row.id === timelineSelection);
    const numberTokens=value=>new Set((String(value||'').replace(/(?<=\d)[,，](?=\d{3}(?:\D|$))/g,'').match(/\d+(?:\.\d+)?/g)||[]));
    const unsupportedNumbers=row=>{if(typeof row.numeric_supported==='boolean')return !row.numeric_supported;if(row.manual_unverified&&!row.evidence?.[0]?.quote)return false;const origin=numberTokens(row.evidence?.[0]?.quote);return [...numberTokens(row.description)].some(value=>!origin.has(value));};
    const reliableIds=new Set(events.filter(row=>row.review_status!=='excluded'&&!unsupportedNumbers(row)).map(row=>row.id));
    const safeIssues=(job.timeline_issues||[]).filter(issue=>issue.type!=='date_difference').map(issue=>({...issue,event_ids:(issue.event_ids||[]).filter(id=>reliableIds.has(id))})).filter(issue=>issue.event_ids.length>=2);
    const visibleIds = new Set(cards.map(row => row.id));
    for (const id of timelineSelected) if (!visibleIds.has(id)) timelineSelected.delete(id);
    const activeCount=timelineDisplayEvents(job,events.filter(row=>row.review_status!=='excluded')).length;
    const parties=[...new Set(events.map(row=>row.party||row.evidence?.[0]?.party||'待确认'))];
    const categories=[...new Set(events.map(row=>row.category||'其他'))];
    const eventSide = row => materialSide(row.party || row.evidence?.[0]?.party);
    const collapsedGroups=job.timeline_duplicate_groups || [];
    const duplicateGroups=safeIssues.filter(issue=>issue.type==='possible_duplicate' && !collapsedGroups.some(group=>issue.event_ids.every(id=>group.includes(id))));
    const duplicateControls=duplicateGroups.length?`<details class="timeline-duplicates"><summary>查看可能重复的记录 · ${duplicateGroups.length}组</summary><p class="note">系统按事项、主体及可用日期初步分组，可能是同一件事的不同材料，也可能是独立事件；不会自动合并。查看时显示全部来源。</p>${duplicateGroups.map((issue,index)=>`<section><strong>第 ${index+1} 组</strong>${issue.event_ids.map(id=>events.find(row=>row.id===id)).filter(Boolean).map(row=>`<button class="timeline-duplicate-item" type="button" data-duplicate-event="${esc(row.id)}"><b>${esc(row.date_text||'日期不明')}</b><span>${esc(row.description)}</span><small>${esc(row.evidence?.[0]?.path||'来源待确认')}</small><em>查看事件 ›</em></button>`).join('')}</section>`).join('')}</details>`:'';
    $('timelineTopFilters').innerHTML=`<div class="filter-heading"><strong id="timelineFiltersTitle">筛选事件</strong><button id="resetTimelineFilters" class="button small text-button" type="button" ${timelineFilter==='all'&&!timelineParty&&!timelineCategory?'disabled':''}>重置</button></div><div class="segmented timeline-filters" role="group" aria-label="事件状态">${Object.entries(timelineFilters).map(([key,label])=>`<button class="button small" type="button" data-time-filter="${key}" aria-pressed="${timelineFilter===key}">${label}</button>`).join('')}</div>
      <div class="timeline-facet" role="group" aria-label="按材料方筛选"><span>来源方</span><button class="button small" type="button" data-time-party="*" aria-pressed="${!timelineParty}">全部</button>${parties.map(party=>`<button class="button small" type="button" data-time-party="${esc(party)}" aria-pressed="${timelineParty===party}">${esc(party)}</button>`).join('')}</div>
      <div class="timeline-facet" role="group" aria-label="按事件类型筛选"><span>事件类型</span><button class="button small" type="button" data-time-category="*" aria-pressed="${!timelineCategory}">全部</button>${categories.map(category=>`<button class="button small" type="button" data-time-category="${esc(category)}" aria-pressed="${timelineCategory===category}">${esc(category)}</button>`).join('')}</div>
      ${timelineCompact ? '' : duplicateControls}`;
    const conflicts=new Set(safeIssues.filter(issue=>issue.type==='possible_conflict').flatMap(issue=>issue.event_ids));
    const conflictIssues=row=>safeIssues.filter(issue=>issue.type==='possible_conflict'&&issue.event_ids.includes(row.id));
    const conflictDetail=row=>{const items=conflictIssues(row);if(!items.length)return '';return `<details class="timeline-comparison"><summary>查看需要对照的记录</summary>${items.map(issue=>{const peers=(issue.event_ids||[]).filter(id=>id!==row.id).map(id=>events.find(event=>event.id===id)).filter(event=>event&&event.review_status!=='excluded');const explanation=issue.type==='date_difference'?'系统将下列记录归为相同事项和主体，但日期不同；也可能是不同时间发生的独立事件，请结合内容与原文判断。':(issue.label||'不同材料的记载可能不一致，请对照原文判断。');return `<div class="timeline-comparison-group"><p>${esc(explanation)}</p>${peers.map(peer=>`<div class="timeline-comparison-peer"><strong>${esc(peer.date_text||'日期不明')} · ${esc(peer.party||peer.evidence?.[0]?.party||'来源待确认')}</strong><span>${esc(peer.description)}</span><small>${esc(peer.evidence?.[0]?.path||'来源待确认')} · ${esc(state.timelineLocations?.[peer.id]||sourceLocation(peer.evidence?.[0]||{}))}</small>${peer.evidence?.length?`<button type="button" class="button small" data-time-source="${esc(peer.id)}">查看这条记录的原文</button>`:''}</div>`).join('')||'<p>关联记录当前不可用，请刷新记录后重试。</p>'}</div>`;}).join('')}<p class="timeline-comparison-note">这只是待核对的线索，不能单凭日期不同认定事实冲突。单条事件“已确认”与关联记录是否存在差异是两项独立状态。</p></details>`;};
    const eventBadges=row=>{const status=row.review_status==='pending'?(row.requires_review===true||conflicts.has(row.id)||unsupportedNumbers(row)||row.date_precision==='unknown'?'待复核':''):({confirmed:'已确认',amended:'人工修改',excluded:'已删除'}[row.review_status]||'');return status?`<span class="timeline-badge status-${esc(row.review_status)}">${status}</span>`:'';};
    const eventAlert=row=>unsupportedNumbers(row)?'数值与引文不一致':conflicts.has(row.id)?'有关联记录需对照':
      row.review_status==='pending' && row.verification_note ? '依据待核' : '';
    const nodes = timelineDateNodes(cards);
    const hasClient = cards.some(row => eventSide(row) === 'client');
    const hasOther = cards.some(row => eventSide(row) === 'other');
    const hasUnknown = cards.some(row => eventSide(row) === 'unknown');
    const linear = timelineCompact || !(hasClient && hasOther);
    const legend = linear && hasUnknown ? '<div class="timeline-lane lane-unknown"><strong>材料来源</strong></div>' :
      (hasClient ? '<div class="timeline-lane lane-client"><strong>我方材料</strong></div>' : '') +
      (hasOther ? '<div class="timeline-lane lane-other"><strong>对方材料</strong></div>' : '');
    const renderLane = (rows, side) => {
      if (!rows.length) return '';
      const sections = new Map();
      for (const row of rows) {
        const request = row.description.match(/^(仲裁请求|诉讼请求)/);
        const brief = compactTimelineText(row);
        const payment = rows.length > 1 && timelinePaymentDetail(row, brief);
        const label = payment ? payment.heading : row.date_precision === 'day' ? (request?.[1] || row.category || '其他') : '';
        if (!sections.has(label)) sections.set(label, []);
        sections.get(label).push({row, payment, description:payment ? payment.detail : timelineCompact ? brief : row.description});
      }
      const blocks = [...sections].map(([label, items]) => {
        const heading = sections.size > 1 || items[0].payment ? `<h4 class="timeline-fact-kind">${esc(label)}</h4>` : '';
        return heading + items.map(({row, description, payment}) => renderTimelineFact(row, description,
          eventSide(row), eventBadges(row), eventAlert(row), timelineCompact ? '' : conflictDetail(row), payment)).join('');
      });
      return `<article class="timeline-entry side-${side}">${blocks.join('')}</article>`;
    };
    const nodeMarkup = nodes.map(({key, label, rows}, index) => {
      const first = rows[0];
      const precision = {month:'精确到月', year:'精确到年', range:'时间范围'}[first.date_precision];
      const lanes = timelineCompact ? renderLane(rows, 'compact') :
        renderLane(rows.filter(row => eventSide(row) === 'client'), 'client') +
        renderLane(rows.filter(row => eventSide(row) === 'other'), 'other') +
        renderLane(rows.filter(row => eventSide(row) === 'unknown'), 'unknown');
      return `<section class="timeline-pair" data-timeline-node="${esc(key)}" aria-labelledby="timelineDate${index}" style="--entry-index:${Math.min(index,8)}">
        <h3 class="timeline-date-heading" id="timelineDate${index}"><span class="timeline-date">${esc(label)}</span>${precision && !timelineCompact && !key.startsWith('draft:') ? `<span class="timeline-badge precision">${precision}</span>` : ''}${rows.length > 1 ? `<small>${rows.length} 项</small>` : ''}</h3>
        ${lanes}</section>`;
    }).join('');
    const filterLabel = [timelineFilters[timelineFilter], timelineParty, timelineCategory].filter(Boolean).join(' · ');
    const filtered = timelineFilter !== 'all' || timelineParty || timelineCategory;
    const count = (timelineFilter === 'excluded' ? `${cards.length} 项已删除` : `显示 ${cards.length} / ${activeCount} 项事件`) + ` · ${nodes.length} 个时间节点`;
    const empty = filtered ? '当前筛选没有事件' : '暂无时间轴事件';
    return `<section class="timeline-workbench ${linear?'timeline-linear':''} ${timelineCompact?'timeline-compact':''} ${timelineAnimationPending && window.ApexLifecycle?.active !== false && visible.length?'timeline-animate':''}" aria-label="案件事实时间轴">
      ${filtered?`<p class="timeline-filter-note note">${count} · ${esc(filterLabel)}</p>`:''}
      ${job.timeline_coverage?.conflict_warning?`<p class="timeline-coverage note">${icon('warning')}${esc(job.timeline_coverage.conflict_warning)}</p>`:''}
      <aside class="timeline-rail" aria-label="时间轴索引" ${visible.length?'':'hidden'}>
        <nav class="timeline-mini" aria-label="按日期跳转">${nodes.map(({key,label},index)=>`<button type="button" data-mini-target="${esc(key)}" ${index===0?'aria-current="true"':''} aria-label="跳转至 ${esc(label)}"><i aria-hidden="true"></i><span>${esc(label)}</span></button>`).join('')}</nav>
      </aside>
      <div id="timelineSelectionBar" class="timeline-selection-bar" role="toolbar" aria-label="批量操作" ${timelineSelected.size?'':'hidden'}>
        <strong id="timelineSelectionCount">已选择 ${timelineSelected.size} 项</strong><button id="clearTimelineSelection" class="button small" type="button">取消选择</button>
        <button id="restoreTimelineSelected" class="button small" type="button" ${timelineFilter==='excluded'?'':'hidden'}>恢复所选</button>
        <button id="removeTimelineSelected" class="button small" type="button" ${timelineFilter==='excluded'?'hidden':''}>移至已删除</button>
        <button id="purgeTimelineSelected" class="button small danger" type="button" ${timelineFilter==='excluded'?'':'hidden'}>彻底删除所选</button>
      </div>
      <div class="timeline-reading">
        ${visible.length && !timelineCompact ? `<div class="timeline-legend">${legend}</div>` : ''}
        <div class="timeline-list ${visible.length?'':'is-empty'}">${nodeMarkup||`<div class="timeline-empty"><span class="workflow-icon-tile">${icon(filtered?'filter':'document')}</span><p>${empty}</p><button class="button small" id="emptyTimelineAction" type="button">${filtered?'清除筛选':'添加事件'}</button></div>`}</div>
        ${selected ? renderTimelineReview(selected,eventSide(selected),eventBadges(selected)) : ''}
        ${!timelineCompact && job.results?.length?`<details class="timeline-reference-review"><summary>${icon('chevron')}与参考法律文书对照 <span class="note">${job.results.length} 项</span></summary>${job.results.map(row=>`<article class="basis-item"><strong>${esc(row.document_locator)} · ${esc(resultNames[row.status])}</strong><p>${esc(row.claim)}</p><p>${esc(row.reason)}</p>${row.evidence.map(ref=>`<blockquote class="quote">${esc(ref.path)} · ${esc(sourceLocation(ref))}<br>${esc(ref.quote)}</blockquote>`).join('')}</article>`).join('')}</details>`:''}
      </div>
    </section>`;
  }
  function materialSide(party) {
    if (party === '我方') return 'client';
    if (party === '对方') return 'other';
    return state.timelineSides?.[party] || 'unknown';
  }
  function materialPartyButton(row) {
    const ref = row.evidence?.[0];
    if (!ref || ref.source_kind === 'external_file' || !state.job.sources.some(item => item.path === ref.path)) return '';
    const side = materialSide(row.party || ref.party);
    const label = side === 'client' ? '我方' : side === 'other' ? '对方' : '待确认';
    return `<button type="button" class="button small text-button timeline-material-party" data-material-event="${esc(row.id)}" data-side="${esc(side)}" aria-haspopup="dialog" aria-label="${esc(ref.path)}，${label}，更改整份材料归属" title="更改整份材料归属">${label}${icon('chevron')}</button>`;
  }
  const partyDialog = $('timelinePartyDialog');
  function chooseMaterialParty(id) {
    if (state.reviewDirty) return toast('请先保存或撤销当前时间轴修改');
    const job = state.job;
    const ref = job.timeline_events.find(row => row.id === id)?.evidence?.[0];
    const source = job.sources.find(item => item.path === ref?.path);
    if (!source) return;
    const count = job.timeline_events.filter(row => row.evidence.some(item => item.source_kind !== 'external_file' && item.path === source.path)).length;
    const basis = source.party_basis === 'manual' ? '手动指定' :
      source.party_basis === 'selection' ? `添加材料时选择了“${source.party}”` :
      source.party_basis === 'document' ? '文书中的当事人姓名与案件档案匹配' :
      source.party === '待确认' ? '未能可靠识别来源' : `来源角色为${source.party}`;
    $('timelinePartyPath').textContent = source.path;
    $('timelinePartyHint').textContent = `${basis}。更改将应用于这份材料的全部 ${count} 条事件，保留复核状态。`;
    for (const button of partyDialog.querySelectorAll('[data-material-party]')) {
      const party = button.dataset.materialParty;
      button.setAttribute('aria-pressed', String(materialSide(source.party) === materialSide(party)));
      button.onclick = async () => {
        if (state.busy) return;
        partyDialog.close();
        const caseId = state.caseId;
        if (state.job?.id !== job.id || state.job.revision !== job.revision) return toast('时间轴已变化，请重新选择材料');
        busy(true);
        try {
          const updated = await send(`${base()}/${job.id}/timeline`, 'PUT', {revision:job.revision, source_parties:{[source.path]:party}});
          if (state.caseId !== caseId || state.job?.id !== job.id) return;
          state.job = updated;
          timelineParty = '';
          if (state.timelineRegenerate) {
            state.sourceParties[source.path] = party;
            renderInputs();
          }
          timelineDelivery.clearExportRecord();
          renderDetail();
          const trigger = timelineCard(id)?.closest('.timeline-fact')?.querySelector('[data-material-event]');
          trigger?.focus({preventScroll:true});
          trigger?.scrollIntoView({block:'nearest'});
          toast(`已将这份材料的 ${count} 条事件标为“${party}”`);
          await refresh();
        } catch (error) { toast(error.message); }
        finally { busy(false); }
      };
    }
    partyDialog.showModal();
  }
  $('timelinePartyCancel').onclick = () => partyDialog.close();

  function renderTimelineFact(row, description, side, badges, alert, comparison, payment) {
    const ref = row.evidence?.[0];
    const id = esc(row.id);
    const path = ref?.path || '';
    const locator = ref ? timelineSourceLocation(ref, row.id) : '';
    const sources = row._duplicateRows || [row];
    const sourceParties = new Set(sources.map(item => materialSide(item.party || item.evidence?.[0]?.party)));
    const lane = sourceParties.size > 1 ? '多方材料' : side === 'client' ? '我方材料' : side === 'other' ? '对方材料' : '来源待确认';
    const reviewing = timelineReviewOpen && sources.some(item => item.id === timelineSelection);
    const deletionLabel = sources.length > 1 ? `将此事件的 ${sources.length} 条来源记录移至已删除` : '移至已删除';
    const showActor = row.actors && !payment?.heading?.includes(row.actors) && !description.includes(row.actors);
    const showRelativeDate = !row.sort_start && row.date_text && !description.startsWith(row.date_text);
    const longPreview = timelineCompact && description.length > 80;
    return `<div class="timeline-fact ${alert?'has-conflict':''}" data-fact-side="${esc(side)}">
<label class="timeline-select" title="选择此事件进行批量操作"><input type="checkbox" data-time-select="${id}" aria-label="选择此事件进行批量操作" ${timelineSelected.has(row.id)?'checked':''}></label>
      <button class="timeline-event" type="button" data-time-event="${id}" aria-expanded="${reviewing}" aria-controls="timelineEventReview" ${longPreview ? 'title="查看完整事件"' : ''}>
        ${!timelineCompact?`<span class="timeline-card-lane ${sourceParties.size > 1?'mixed':''}">${lane}</span>`:''}
        ${badges}
        ${alert?`<span class="timeline-card-alert">${icon('warning')}${esc(alert)}</span>`:''}
        ${showRelativeDate?`<span class="timeline-badge precision">${esc(row.date_text)}</span>`:''}
        ${showActor?`<strong class="timeline-actor">${esc(row.actors)}</strong>`:''}
        <span class="timeline-event-description${longPreview?' is-preview':''}">${esc(description)}</span>
      </button>
      ${timelineCompact ? '' : `<div class="timeline-card-actions">
        ${ref?`<button class="button small text-button timeline-source-link" type="button" data-time-source="${id}" title="${esc(path+' · '+locator)}"><span class="workflow-sr-only">${ref.source_kind==='case_folder'?'打开关联文件夹':'核对关联原文'}</span>${icon(ref.source_kind==='case_folder'?'folder':'document')}<span class="timeline-event-file">${esc(path.split(/[\\/]/).pop())}</span><span class="note">${esc(locator)}</span>${icon('chevron')}</button>`:''}
        <div class="timeline-card-management">${materialPartyButton(row)}${row.review_status==='excluded'
          ? `<button class="button small text-button" type="button" data-restore-event="${id}">恢复</button><button class="button small text-button danger" type="button" data-purge-event="${id}">彻底删除</button>`
          : `<button class="button small icon-button text-button timeline-delete" type="button" data-delete-event="${id}" aria-label="${esc(deletionLabel)}" title="${esc(deletionLabel)}">${icon('trash')}</button>`}</div>
      </div>`}
      ${!timelineCompact && sources.length > 1 ? `<details class="timeline-comparison"><summary>查看 ${sources.length} 条材料记载</summary>${sources.map(item=>`<div class="timeline-comparison-peer"><strong>${esc(item.party || item.evidence?.[0]?.party || '来源待确认')} · ${esc(item.evidence?.[0]?.path || '来源待确认')}</strong><span>${esc(item.description)}</span><small>${esc(item.date_text || '日期不明')} · ${esc(item.review_status === 'confirmed' ? '已确认' : '待复核')}</small><div>${materialPartyButton(item)}<button class="button small" type="button" data-time-source="${esc(item.id)}">查看原文</button><button class="button small" type="button" data-group-review="${esc(item.id)}">复核此记录</button></div></div>`).join('')}</details>` : ''}
      ${comparison}
    </div>`;
  }
  function renderTimelineReview(row, side, badges) {
    const ref = row.evidence?.[0];
    const path = ref?.path || '';
    const locator = ref ? timelineSourceLocation(ref, row.id) : '';
    const states = {pending:'待复核',confirmed:'确认',amended:'人工修改',excluded:'不纳入时间轴'};
    const original = row.original || row;
    const party = ref?.party || row.party;
    const subjects = state.timelinePartySubjects || {};
    const actorDefault = ref && ref.source_kind !== 'case_folder' && !row.actors && !original.actors && !row.actors_default && !row.actors_edited
      && Object.hasOwn(subjects,party) ? subjects[party] : '';
    return `<section id="timelineEventReview" class="timeline-editor ${side==='client'?'editor-opposite-right':'editor-opposite-left'}" aria-labelledby="timelineReviewTitle" data-review-id="${esc(row.id)}" ${timelineReviewOpen?'':'hidden'}>
      <header class="timeline-review-header">
        <span class="workflow-icon-tile">${icon('document')}</span>
        <div><h3 id="timelineReviewTitle">复核事件</h3><p class="note">${esc(row.date_text||'日期不明')} ${badges}</p></div>
        <button id="closeTimelineReview" class="button icon-button" type="button" aria-label="关闭复核" title="关闭"><i class="apex-close-icon" aria-hidden="true"></i></button>
      </header>
      <div class="timeline-review-body">
        ${row.review_status==='pending' && row.verification_note ? '<p class="note" data-event-check>'+esc(row.verification_note)+'</p>' : ''}
        ${timelineCompact ? verificationNote(ref, row.verification_note) : ''}
        <div class="timeline-review-fields">
          <div class="timeline-review-row"><label class="timeline-field-label" for="timelineReviewDate">日期原文</label><div class="timeline-field-control"><input id="timelineReviewDate" type="text" maxlength="100" data-time-field="date_text" value="${esc(row.date_text)}" placeholder="日期不明可留空" ${row.date_warning?'aria-describedby="timelineDateHint"':''}>${row.date_warning?`<small id="timelineDateHint" class="note">${esc(row.date_warning)}</small>`:''}</div></div>
          <div class="timeline-review-row"><label class="timeline-field-label" for="timelineReviewActors">主体</label><div class="timeline-field-control"><input id="timelineReviewActors" type="text" maxlength="300" data-time-field="actors" value="${esc(actorDefault || row.actors)}" placeholder="选填" ${actorDefault?'data-source-default aria-describedby="timelineActorHint"':''}>${actorDefault?'<small id="timelineActorHint" class="note">按来源方带入</small>':''}</div></div>
          <div class="timeline-review-row"><label class="timeline-field-label" for="timelineReviewDescription">事件内容</label><textarea id="timelineReviewDescription" rows="3" maxlength="1200" data-time-field="description">${esc(row.description)}</textarea></div>
          <div class="timeline-review-row"><span class="timeline-field-label" id="timelineReviewStatusLabel">复核状态</span><div class="review-actions" role="group" aria-labelledby="timelineReviewStatusLabel">${Object.entries(states).map(([key,label])=>`<button class="button small" type="button" data-time-status="${key}" aria-pressed="${row.review_status===key}">${label}</button>`).join('')}</div></div>
          <div class="timeline-review-row"><label class="timeline-field-label" for="timelineReviewNote">复核意见</label><textarea id="timelineReviewNote" rows="2" maxlength="2000" data-time-field="review_note" placeholder="修改或排除时必填">${esc(row.review_note)}</textarea></div>
        </div>
        ${timelineCompact ? '' : `<section class="timeline-review-row timeline-review-reference">
          <h4 class="timeline-field-label">材料与原文</h4>
          <div class="timeline-field-control">
            ${ref?`<button class="button review-document" type="button" data-time-source="${esc(row.id)}" title="${esc(path)}">${icon(ref.source_kind==='case_folder'?'folder':'document')}<span><strong>${esc(path.split(/[\\/]/).pop())}</strong><small>${esc(locator)}</small></span>${icon(ref.source_kind==='case_folder'?'external':'chevron')}</button>
            ${ref.quote?`<blockquote class="quote">${esc(ref.quote)}</blockquote>`:`<p class="note">${ref.source_kind==='case_folder'?'已关联文件夹，可打开核对。':'尚未附上原文引句。'}</p>`}`:'<p class="note">尚未关联材料。</p>'}
            ${verificationNote(ref, row.verification_note)}
          </div>
        </section>`}
        <details class="timeline-review-original"><summary>${icon('chevron')}${row.origin==='manual'?'添加时填写':'原始提取'}</summary><p>${esc(original.date_text||'日期不明')} · ${esc(original.description)}</p></details>
      </div>
      <footer class="timeline-review-footer">
        <span id="timelineUnsaved" role="status" class="note" ${state.reviewDirty?'':'hidden'}>有未保存的修改</span>
        <button id="restoreTimeline" class="button small text-button" type="button" ${state.reviewDirty?'':'hidden'}>撤销修改</button>
        <button id="saveTimelineReview" class="button primary" type="button">保存</button>
      </footer>
    </section>`;
  }
  function timelineCard(id) {
    const cards = [...$('detail').querySelectorAll('[data-time-event]')];
    const direct = cards.find(node => node.dataset.timeEvent === id);
    if (direct) return direct;
    const group = (state.job?.timeline_duplicate_groups || []).find(ids => ids.includes(id));
    return group && cards.find(node => group.includes(node.dataset.timeEvent));
  }
  function timelineNode(key) {
    return $('detail').querySelector(`[data-timeline-node="${CSS.escape(key)}"]`);
  }
  function highlightTimelineDate(rail, key) {
    const current = rail.querySelector('[aria-current=true]');
    if (current?.dataset.miniTarget === key) return;
    const marker = rail.querySelector(`[data-mini-target="${CSS.escape(key)}"]`);
    if (!marker) return;
    current?.removeAttribute('aria-current');
    marker.setAttribute('aria-current', 'true');
    const top = marker.offsetTop, bottom = top + marker.offsetHeight;
    if (top < rail.scrollTop) rail.scrollTop = top;
    else if (bottom > rail.scrollTop + rail.clientHeight) rail.scrollTop = bottom - rail.clientHeight;
    const left = marker.offsetLeft, right = left + marker.offsetWidth;
    if (left < rail.scrollLeft) rail.scrollLeft = left;
    else if (right > rail.scrollLeft + rail.clientWidth) rail.scrollLeft = right - rail.clientWidth;
  }
  let miniScrollFrame = 0;
  addEventListener('scroll', () => {
    if (state.kind !== 'timeline' || miniScrollFrame) return;
    miniScrollFrame = requestAnimationFrame(() => {
      miniScrollFrame = 0;
      const nodes = $('detail').querySelectorAll('[data-timeline-node]');
      if (!nodes.length) return;
      const rail = $('detail').querySelector('.timeline-mini');
      const anchor = parseFloat(getComputedStyle(nodes[0]).scrollMarginTop) + 2;
      let current = nodes[0];
      for (const node of nodes) {
        if (node.getBoundingClientRect().top > anchor) break;
        current = node;
      }
      if (scrollY > 0 && Math.ceil(scrollY + innerHeight) >= document.scrollingElement.scrollHeight) {
        const focused = rail.contains(document.activeElement) && timelineNode(document.activeElement.dataset.miniTarget);
        const bounds = focused && focused.getBoundingClientRect();
        current = bounds && bounds.bottom > anchor && bounds.top < innerHeight ? focused : nodes[nodes.length - 1];
      }
      highlightTimelineDate(rail, current.dataset.timelineNode);
    });
  }, {passive:true});
  function captureTimeline(){
    const job = state.job;
    if (job?.kind !== 'timeline') return;
    const row = job.timeline_events.find(row => row.id === timelineSelection);
    if (!row) return;
    for (const input of $('detail').querySelectorAll('[data-time-field]:not([data-source-default])')) {
      row[input.dataset.timeField] = input.value;
    }
  }
  function dismissTimelineReview(restoreFocus = false) {
    if (!timelineReviewOpen) return;
    captureTimeline();
    timelineReviewOpen = false;
    const editor = $('timelineEventReview');
    if (editor) editor.hidden = true;
    const card = timelineCard(timelineSelection);
    card?.setAttribute('aria-expanded','false');
    if (restoreFocus) card?.focus({preventScroll:true});
  }
  document.addEventListener('pointerdown', event => {
    if (!$('preview').open && !event.target.closest('.timeline-editor,.case-actions,dialog')) dismissTimelineReview();
  }, {capture:true});
  function timelineUpdates(saveSourceActor = false) {
    captureTimeline();
    const suggested = saveSourceActor && $('timelineEventReview')?.querySelector('[data-source-default]');
    return state.job.timeline_events.map(row => {
      const update = {id:row.id,date_text:row.date_text,actors:row.actors,description:row.description,status:row.review_status || 'pending',note:row.review_note || ''};
      if (row.actors_edited) update.actors_edited = true;
      if (suggested && row.id === timelineSelection) {
        update.actors = suggested.value;
        update.use_source_actor = true;
      }
      return update;
    });
  }
  function syncTimelineSelection() {
    const bar = $('timelineSelectionBar');
    if (!bar) return;
    bar.hidden = !timelineSelected.size;
    $('timelineSelectionCount').textContent = `已选择 ${timelineSelected.size} 项`;
  }
  function showTimelineDraftState(){const label=$('timelineUnsaved'),button=$('restoreTimeline');if(label)label.hidden=!state.reviewDirty;if(button)button.hidden=!state.reviewDirty;}
  let pendingTimelinePurge=null;
  function openTimelinePurge(ids){pendingTimelinePurge={caseId:state.caseId,jobId:state.job.id,revision:state.job.revision,ids};$('timelinePurgeMessage').textContent=`确定彻底删除所选 ${ids.length} 项事件吗？`;$('timelinePurgeDialog').showModal();}
  $('timelinePurgeCancel').onclick=()=>{$('timelinePurgeDialog').close();pendingTimelinePurge=null;};
  $('timelinePurgeDialog').addEventListener('close',()=>{pendingTimelinePurge=null;});
  $('timelinePurgeConfirm').onclick=async()=>{const pending=pendingTimelinePurge;if(!pending||state.busy)return;const button=$('timelinePurgeConfirm');button.disabled=true;busy(true);try{const updated=await send(`${base(pending.caseId)}/${pending.jobId}/timeline-purge`,'POST',{revision:pending.revision,event_ids:pending.ids});if(state.caseId!==pending.caseId||state.job?.id!==pending.jobId)return;state.job=updated;timelineDelivery.clearExportRecord();state.reviewDirty=false;timelineSelected.clear();$('timelinePurgeDialog').close();renderDetail();await refresh();toast('已彻底删除所选事件');}catch(error){toast(error.message);}finally{button.disabled=false;busy(false);}};
  async function handleTimeline(event){
    if(state.job?.kind!=='timeline'||state.busy)return false;
    if(event.target.matches('[data-time-select]')){if(event.target.checked)timelineSelected.add(event.target.dataset.timeSelect);else timelineSelected.delete(event.target.dataset.timeSelect);syncTimelineSelection();return true;}
    const material = event.target.closest('[data-material-event]');
    if (material) {
      chooseMaterialParty(material.dataset.materialEvent);
      return true;
    }
    const deliveryAction = timelineDelivery.findAction(event.target);
    if (deliveryAction) return timelineDelivery.handleClick(deliveryAction);
    const button = event.target.closest('[data-duplicate-event],[data-group-review],[data-mini-target],[data-time-event],[data-time-filter],[data-time-party],[data-time-category],[data-time-status],[data-time-source],[data-delete-event],[data-restore-event],[data-purge-event],#closeTimelineReview,#emptyTimelineAction,#resetTimelineFilters,#removeTimelineSelected,#clearTimelineSelection,#restoreTimelineSelected,#purgeTimelineSelected,#saveTimelineReview,#restoreTimeline');
    if (!button) return false;
    if (button.dataset.duplicateEvent) {
      captureTimeline();
      timelineSelected.clear();
      timelineFilter = 'all';
      timelineParty = timelineCategory = '';
      timelineSelection = button.dataset.duplicateEvent;
      timelineReviewOpen = true;
      closeTimelineFilter();
      renderDetail();
      timelineCard(timelineSelection)?.scrollIntoView({behavior:scrollBehavior(),block:'center'});
      $('closeTimelineReview')?.focus({preventScroll:true});
      return true;
    }
    if (button.dataset.miniTarget) {
      highlightTimelineDate(button.closest('.timeline-mini'), button.dataset.miniTarget);
      timelineNode(button.dataset.miniTarget)?.scrollIntoView({behavior:scrollBehavior(),block:'start'});
      return true;
    }
    if (button.dataset.groupReview) {
      captureTimeline();
      timelineSelection = button.dataset.groupReview;
      timelineReviewOpen = true;
      renderDetail();
      $('closeTimelineReview')?.focus({preventScroll:true});
      return true;
    }
    if (button.id === 'closeTimelineReview') { dismissTimelineReview(true); return true; }
    if (button.id === 'emptyTimelineAction' && timelineFilter === 'all' && !timelineParty && !timelineCategory) {
      $('topTimelineManual').click();
      return true;
    }
    const filter = ['timeFilter','timeParty','timeCategory'].find(key => button.dataset[key]);
    if (filter || ['resetTimelineFilters','emptyTimelineAction'].includes(button.id)) {
      captureTimeline();
      timelineDelivery.resetPage();
      timelineSelected.clear();
      if (!filter) { timelineFilter = 'all'; timelineParty = timelineCategory = ''; }
      if (filter === 'timeFilter') timelineFilter = button.dataset.timeFilter;
      if (filter === 'timeParty') timelineParty = button.dataset.timeParty === '*' ? '' : button.dataset.timeParty;
      if (filter === 'timeCategory') timelineCategory = button.dataset.timeCategory === '*' ? '' : button.dataset.timeCategory;
      const wasKeyboard = event.detail === 0;
      renderDetail();
      if (wasKeyboard) {
        const replacement = [...$('timelineTopFilters').querySelectorAll('button')].find(node => filter && node.dataset[filter] === button.dataset[filter]);
        (replacement || $('refresh')).focus({preventScroll:true});
      }
      return true;
    }
    if (button.dataset.timeEvent) {
      captureTimeline();
      timelineSelection = button.dataset.timeEvent;
      timelineReviewOpen = true;
      renderDetail();
      $('closeTimelineReview')?.focus({preventScroll:true});
      return true;
    }
    if (button.dataset.timeStatus) {
      captureTimeline();
      const row = state.job.timeline_events.find(row => row.id === timelineSelection);
      row.review_status = button.dataset.timeStatus;
      state.reviewDirty = true;
      renderDetail();
      $('detail').querySelector(`[data-time-status="${button.dataset.timeStatus}"]`)?.focus({preventScroll:true});
      return true;
    }
    if (button.dataset.timeSource) {
      const row = state.job.timeline_events.find(row => row.id === button.dataset.timeSource);
      if (!row?.evidence?.length) return true;
      if (row.evidence[0].source_kind === 'case_folder') {
        try { await send(`${base()}/${state.job.id}/timeline-open`, 'POST', {event_id:row.id}); }
        catch (error) { toast(error.message); }
      } else openSource(row.evidence[0], row, button);
      return true;
    }
    if(button.id==='clearTimelineSelection'){timelineSelected.clear();$('detail').querySelectorAll('[data-time-select]').forEach(input=>input.checked=false);syncTimelineSelection();return true;}
    if(button.dataset.purgeEvent||button.id==='purgeTimelineSelected'){
      if(state.reviewDirty){toast('请先保存或撤销未保存的修改');return true;}
      const ids=button.dataset.purgeEvent?[button.dataset.purgeEvent]:[...timelineSelected];
      if(ids.length)openTimelinePurge(ids);return true;
    }
    if(button.dataset.deleteEvent||button.id==='removeTimelineSelected'||button.dataset.restoreEvent||button.id==='restoreTimelineSelected'){
      if(state.reviewDirty){toast('请先保存或撤销未保存的修改');return true;}
      const restoring=!!button.dataset.restoreEvent||button.id==='restoreTimelineSelected';
      const chosen=button.dataset.deleteEvent?[button.dataset.deleteEvent]:button.dataset.restoreEvent?[button.dataset.restoreEvent]:[...timelineSelected];
      const visible=timelineDisplayEvents(state.job,visibleTimelineEvents(state.job.timeline_events));
      const ids=new Set(chosen.flatMap(id => (visible.find(row=>row.id===id)?._duplicateRows || [{id}]).map(row=>row.id)));
      if(!ids.size)return true;
      busy(true);
      try {
        const rows = new Map(state.job.timeline_events.map(row => [row.id,row]));
        const updates = timelineUpdates().map(update => {
          if (!ids.has(update.id)) return update;
          if (!restoring) return {...update, status:'excluded', note:update.note || '用户从时间轴移出'};
          const row = rows.get(update.id);
          const original = row.original || {};
          const changed = (update.date_text || '') !== (original.date_text || '') ||
            (update.description || '') !== (original.description || '') ||
            (update.actors || '') !== (row.actors_default || original.actors || '');
          let status = row.before_delete_status || (changed ? 'amended' : 'pending');
          if (status === 'excluded' || (changed && status !== 'amended')) status = changed ? 'amended' : 'pending';
          return {...update, status, note:row.before_delete_note || (status === 'amended' ? '恢复已修改事件' : '')};
        });
        state.job=await send(`${base()}/${state.job.id}/timeline`,'PUT',{revision:state.job.revision,events:updates,export_options:state.job.export_options});
        timelineSelected.clear();timelineDelivery.clearExportRecord();state.reviewDirty=false;renderDetail();await refresh();toast(restoring?'已恢复所选事件':'已移至“已删除”，可恢复或彻底删除');
      }catch(error){toast(error.message);}finally{busy(false);}
      return true;
    }
    busy(true);
    try {
      if (button.id === 'restoreTimeline') {
        state.job = state.job.delivery ? await records.read({...state.job,revision:null}) : await api(`${base()}/${state.job.id}`);
        state.reviewDirty = false;
        renderDetail();
        toast('已撤销未保存的修改');
      } else {
        state.job = await send(`${base()}/${state.job.id}/timeline`, 'PUT', {revision:state.job.revision,events:timelineUpdates(true),export_options:state.job.export_options});
        timelineDelivery.clearExportRecord();
        state.reviewDirty = false;
        renderDetail();
        toast('时间轴已保存，导出文件已更新');
        await refresh();
      }
    } catch(error) { toast(error.message); }
    finally {
      busy(false);
      ($(button.id) || $('saveTimelineReview'))?.focus({preventScroll:true});
    }
    return true;
  }


  function setManualEventSource(source){
    const field=$('manualEventFile');delete field.dataset.path;delete field.dataset.token;
    if(source?.token)field.dataset.token=source.token;else if(source?.path)field.dataset.path=source.path;
    field.textContent=source?`已关联${source.isFolder?'文件夹':'文件'}：${source.display||source.path}`:'尚未选择关联材料';
    $('manualEventQuote').disabled=!!source?.isFolder;
    $('manualEventQuoteOptions').classList.toggle('source-folder',!!source?.isFolder);
  }
  $('manualEventClose').onclick=()=>$('manualEventDialog').close();
  $('manualEventDialog').addEventListener('click',event=>{const choice=event.target.closest('[data-manual-party]');if(!choice)return;$('manualEventParty').value=choice.dataset.manualParty;$('manualEventPartyLabel').textContent=choice.dataset.manualParty;choice.closest('details').open=false;});
  $('manualEventNative').onclick=async()=>{const job=state.job,caseId=state.caseId;if(!job||state.busy)return;const button=$('manualEventNative');button.disabled=true;try{const result=await send(`${base(caseId)}/${job.id}/timeline-select-file`,'POST',{});if(state.caseId!==caseId||state.job?.id!==job.id||!$('manualEventDialog').open)return;if(!result.cancelled)setManualEventSource({token:result.token,display:result.path||result.name});}catch(error){toast(error.message);}finally{button.disabled=false;}};
  addEventListener('message',event=>{if(event.origin!==location.origin||event.source!==$('manualEventPicker').contentWindow||event.data?.version!==1||Number(event.data.caseId)!==state.caseId)return;if(event.data.type==='apex:workflow-picker-ready'){$('manualEventPicker').contentWindow.postMessage({type:'apex:workflow-status',version:1,caseId:state.caseId,statuses:{},categories:[{code:'source',name:'关联所选材料'}],allowFolders:true,eventSource:true},location.origin);}else if(event.data.type==='apex:workflow-assign'&&Array.isArray(event.data.paths)){if(event.data.paths.length!==1)return toast('请选择一个文件或文件夹');const path=event.data.paths[0],item=event.data.items?.find(row=>row.path===path);setManualEventSource({path,isFolder:!!item?.is_directory});}});
  $('manualEventForm').onsubmit=async event=>{event.preventDefault();const file=$('manualEventFile'),path=file.dataset.path,token=file.dataset.token;if(!path&&!token)return toast('请选择一个关联文件或文件夹');if(!state.job||state.busy)return;const job=state.job,caseId=state.caseId,save=$('manualEventSave');save.disabled=true;busy(true);try{const updated=await send(`${base(caseId)}/${job.id}/timeline`,'PUT',{revision:job.revision,events:timelineUpdates(),manual_events:[{...(token?{native_token:token}:{path}),date_text:$('manualEventDate').value,actors:$('manualEventActors').value,description:$('manualEventDescription').value,party:$('manualEventParty').value,quote:$('manualEventQuote').disabled?'':$('manualEventQuote').value}],export_options:job.export_options});if(state.caseId!==caseId||state.job?.id!==job.id)return;state.job=updated;state.reviewDirty=false;$('manualEventDialog').close();renderDetail();await refresh();toast('事件已添加到时间轴');}catch(error){toast(error.message);}finally{save.disabled=false;busy(false);}};

  function captureReviews(){if(!state.job)return;document.querySelectorAll('[data-result]').forEach(el=>{const row=state.job.results.find(item=>item.id===el.dataset.result);if(row)row.review_note=el.querySelector('[data-note]').value;});}
  $('detail').addEventListener('input', event => {
    if (timelineDelivery.handleInput(event)) return;
    if (event.target.matches('[data-time-field]')) {
      const row = state.job.timeline_events.find(row => row.id === timelineSelection);
      if (event.target.dataset.timeField === 'date_text') row._savedDateText ??= row.date_text;
      if (event.target.dataset.timeField === 'actors') {
        delete event.target.dataset.sourceDefault;
        event.target.removeAttribute('aria-describedby');
        $('timelineActorHint')?.remove();
        row.actors_edited = true;
      }
      captureTimeline();
      if (event.target.dataset.timeField !== 'review_note') {
        row.review_status = 'amended';
        $('detail').querySelectorAll('[data-time-status]').forEach(button => button.setAttribute('aria-pressed',String(button.dataset.timeStatus==='amended')));
      }
      state.reviewDirty = true;
      showTimelineDraftState();
    }
    if (event.target.matches('[data-note]')) {
      state.reviewDirty = true;
      captureReviews();
      const row = state.job.results.find(result => result.id === factView.selected);
      if (row._remind === undefined && reminderOn(row)) {
        row._remind = false;
        refreshReminderChoice(row);
      }
      showUnsavedFactReview();
    }
  });
  function knowledgeSourceLocation(ref) {
    return ref.path === '本次粘贴文书' ? ref.locator : sourceLocation(ref);
  }
  function knowledgeContext() {
    const job = state.job;
    const id = state.caseId;
    const current = () => state.caseId === id && state.kind === 'knowledge_match' &&
      state.workspaceView === 'record' && state.job?.id === job?.id;
    return {job, busy:state.busy, base:base(id), api, toast, openSource, sourceLocation:knowledgeSourceLocation, current,
      rerun:async questions => {
        busy(true);
        try {
          const next = await send(base(id), 'POST', {kind:'knowledge_match', paths:job.sources.map(row=>row.path),
            draft:job.draft, allow_cloud_ocr:job.allow_cloud_ocr, model:job.model,
            knowledge_position:job.knowledge_position, knowledge_focus:job.knowledge_question_only ? questions : job.knowledge_focus,
            knowledge_question_only:Boolean(job.knowledge_question_only), knowledge_topic_override:questions,
            knowledge_reference_task_id:job.delivery ? undefined : job.id});
          if (current()) {
            openWorkspaceJob(next);
            window.scrollTo(0, 0);
            await refresh();
            schedule();
          }
        } catch (error) {
          if (current()) toast(error.message);
        } finally { busy(false); }
      }};
  }
  $('detail').addEventListener('toggle', event => {
    if (event.target.matches('.timeline-delivery,.export-preview')) timelineDelivery.loadPreview();
    if (event.target.matches('[data-knowledge-details]') && state.job?.kind === 'knowledge_match') {
      window.StellaCaseKnowledge.showContext(event.target, knowledgeContext());
    }
  }, true);
  $('detail').onclick=async event=>{
    const file=event.target.closest('a[download]');
    const deliveryJob=state.job;
    if (deliveryJob?.delivery && file && file.getAttribute('href')?.startsWith(base()+'/'+deliveryJob.id+'/artifacts/')) {
      event.preventDefault();
      event.stopPropagation();
      try {
        const index = Number(new URL(file.href).pathname.split('/').pop());
        const name = deliveryJob.artifacts[index]?.name;
        if (!name) throw Error('请刷新后重新选择文件。');
        if (!file.hasAttribute('data-save-work-product') || !deliveryJob.case_id) return await records.download(deliveryJob,name);
        await records.commit(deliveryJob);
        if (deliveryJob.artifacts[index]?.name!==name) {
          renderDetail();
          throw Error('成果已更新，请重新选择文件。');
        }
      } catch(error) { return toast(error.message); }
    }
    const exportLink=event.target.closest('[data-save-work-product]');
    if(exportLink){
      event.preventDefault();
      if(exportLink.getAttribute('aria-busy')==='true')return;
      exportLink.setAttribute('aria-busy','true');
      const destination=new URL(exportLink.href);
      try {
        const result=await send(destination.pathname+'/export'+destination.search,'POST',{});
        toast(`已保存到 ${result.path}${result.warning ? '。' + result.warning : ''}`);
      } catch(error) { toast(error.message); }
      finally { exportLink.removeAttribute('aria-busy'); }
      return;
    }
    if(await window.StellaCaseKnowledge.handle(event,knowledgeContext()))return;
    if(await handleTimeline(event))return;
    if (event.target.closest('#restoreFactReview') && state.job?.kind === 'fact_check' && !state.busy) {
      const id = state.caseId, job = state.job;
      busy(true);
      try {
        const latest = job.delivery ? await records.read({...job,revision:null}) : await api(`${base(id)}/${job.id}`);
        if (state.caseId !== id || state.job?.id !== job.id) return;
        state.job = latest;
        state.reviewDirty = false;
        renderDetail();
        $('factCurrentItem')?.focus({preventScroll:true});
        await refresh();
      } catch (error) {
        toast(error.message);
      } finally {
        busy(false);
      }
      return;
    }
    if (event.target.closest('#copyFactIssues') && state.job?.kind==='fact_check') {
      try {
        await navigator.clipboard.writeText('文书核对疑点清单（请对照原件核实）\n\n'+issueList(state.job.results));
        toast('已复制疑点和出处，未复制私人备注。');
      } catch {
        toast('未能写入剪贴板，请点「下载核对成果」查看完整记录。');
      }
      return;
    }
    const factControl = event.target.closest('[data-fact-filter],[data-fact-select]');
    if (factControl && state.job?.kind === 'fact_check' && !state.busy) {
      const scroll = $('detail').querySelector('.fact-rail').scrollTop;
      if (factControl.dataset.factFilter) factView.filter = factControl.dataset.factFilter;
      else factView.selected = factControl.dataset.factSelect;
      renderDetail();
      const rail = $('detail').querySelector('.fact-rail');
      if (!factControl.dataset.factFilter) rail.scrollTop = scroll;
      keepFactSelectionVisible(rail);
      const focus = factControl.dataset.factFilter ? $('detail').querySelector(`[data-fact-filter="${factView.filter}"]`) : $('factCurrentItem');
      focus?.focus({preventScroll:true});
      if (factControl.closest('.fact-turn') || (factControl.dataset.factSelect && matchMedia('(max-width:790px)').matches)) {
        $('detail').querySelector('.fact-reader').scrollIntoView({block:'start',behavior:scrollBehavior()});
      }
      return;
    }
    const previous = event.target.closest('[data-previous-correction]');
    if (previous && !state.busy) return showPreviousCorrection(previous);
    if (event.target.closest('[data-remind]') && !state.busy) {
      const row = state.job.results.find(item => item.id === factView.selected);
      row._remind = !reminderOn(row);
      refreshReminderChoice(row);
      $('factReminderChoice').querySelector('button').focus({preventScroll:true});
      state.reviewDirty = true;
      showUnsavedFactReview();
      return;
    }
    const review = event.target.closest('[data-review]');
    if (review && state.job?.status === 'completed' && state.job.kind === 'fact_check') {
      const item = review.closest('[data-result]');
      const row = state.job.results.find(result => result.id === item.dataset.result);
      if (row.review_status === review.dataset.review) return;
      row.review_status = review.dataset.review;
      item.querySelector('label[for="factNote"]').textContent=noteLabel(row);
      $('factNote').setAttribute('aria-required',String(needsReason(row)));
      row._remind = false;
      refreshReminderChoice(row);
      item.querySelectorAll('[data-review]').forEach(button=>button.setAttribute('aria-pressed',String(button===review)));
      const count = state.job.results.filter(result=>result.review_status && result.review_status!=='pending').length;
      $('factReviewCount').textContent = `${count} / ${state.job.results.length} 项已复核`;
      $('detail').querySelector('[data-fact-select][aria-current="true"] [data-fact-reviewed]').textContent = row.review_status==='pending'?'':decisionLabel(row);
      state.reviewDirty = true;
      showUnsavedFactReview();
      return;
    }
    const source = event.target.closest('[data-source]');
    if (source) {
      const row = state.job?.results?.find(row=>row.id===source.dataset.resultSource);
      const ref = row?.evidence?.find(ref=>ref.id===source.dataset.source);
      if (ref) openSource(ref, null, source, state.job.id, row);
      return;
    }
    if (event.target.closest('#useForBook')) {
      if (state.reviewDirty || evidencePlan.hasUnsavedChanges()) return toast('请先保存复核意见或编排草稿');
      useFactForEvidence(state.job);
      refresh();
      return;
    }
    const action=event.target.closest('#cancelJob,#resumeJob,#saveReview,#reselectTimeline,#previousTimeline');if(!action||state.busy)return;
    const id=state.caseId,job=state.job;
    if (action.id === 'reselectTimeline') return reselectTimeline(job);
    if (action.id === 'previousTimeline') {
      openTaskFromHistory(previousTimeline(job));
      return refresh();
    }
    if (action.id === 'saveReview') {
      captureReviews();
      const incomplete = job.results.find(row=>needsReason(row) && !row.review_note?.trim());
      if (incomplete) {
        factView.filter = 'all';
        factView.selected = incomplete.id;
        renderDetail();
        $('factNote').focus();
        return toast('请写下不同意的原因或建议改法，再保存。');
      }
    }
    busy(true);action.disabled=true;
    try{let updated;
      if(action.id==='saveReview'){updated=await send(`${base(id)}/${job.id}/review`,'PUT',{revision:job.revision,reviews:job.results.map(row=>({id:row.id,status:row.review_status,note:row.review_note,remind:row._remind}))});}
      else updated=await send(`${base(id)}/${job.id}/${action.id==='cancelJob'?'cancel':'resume'}`,'POST');
      if(state.caseId===id&&state.job?.id===job.id){
        state.job=updated;state.reviewDirty=false;
        const dismissed = action.id === 'cancelJob' && updated.timeline_dismissed;
        if (!dismissed) renderDetail();
        await refresh();
        if (dismissed && state.job?.id === job.id && state.job.timeline_dismissed) {
          leaveCancelledTimeline(state.job);
          toast('已取消本次办理，记录已保留');
        }
        if(action.id==='saveReview')toast(updated.results.some(row=>row.review_status==='confirmed' && ['supported','contradicted'].includes(factGroup(row)))
          ? '已保存。下次在 AI 扩展任务中心选同一版原件，可查找你确认过的记录。' : '已保存你的判断，原文书未改动。');
      }
    } catch (error) {
      if (action.id === 'saveReview' && error.status === 409 && error.message === '核对表已更新，请刷新后重试') {
        toast('核对表已有新版。当前意见已保留，点「撤销未保存修改」可载入已保存的版本。');
      } else toast(error.message);
    } finally {
      busy(false);
      action.disabled = false;
    }
  };
  const timelineDelivery = window.StellaTimelineDelivery.create({
    $, esc, icon, base, send, toast, busy, renderDetail, scrollBehavior,
    getJob: () => state.job,
    getFilters: () => ({filter:timelineFilter, party:timelineParty, category:timelineCategory}),
    isReviewDirty: () => state.reviewDirty,
  });

  const evidencePlan = window.StellaWorkflowEvidence.create({
    $, icon, esc, api, send, base, toast, busy, sourceLocation, resultNames, reviewNames,
    openWorkspaceJob, refresh, schedule,
    previewReference: (ref, button) => openSource(ref, null, button),
    workspace: {
      get caseId() { return state.caseId; },
      get job() { return state.job; },
      set job(job) { state.job = job; },
      get tasks() { return state.tasks; },
      get busy() { return state.busy; },
      get isRecord() { return state.workspaceView === 'record'; },
    },
  });

  let previewFocus = null, previewSequence = 0;
  function previewIntakeFile(path, trigger) {
    resetSourceFrame();
    previewFocus = trigger;
    $('previewTitle').textContent = '预览已选材料';
    $('previewPath').textContent = $('previewPath').title = path;
    $('sourceLink').hidden = true;
    $('sourcePreview').hidden = true;
    $('sourcePreview').dataset.selectedSource = 'true';
    $('sourcePreviewEmpty').hidden = false;
    $('sourcePreviewEmpty').querySelector('p').textContent = '正在加载原件…';
    $('preview').classList.remove('source-dialog-text');
    $('preview').classList.add('intake-preview');
    $('preview').showModal();
    previewSelectedSource({path}, null, previewSequence, null, true);
  }
  async function previewSelectedSource(ref, page, sequence, delivery, intake = false) {
    const preview = $('preview'), frame = $('sourcePreview'), link = $('sourceLink');
    const current = () => sequence===previewSequence && preview.open;
    try {
      if (delivery && /\.(pdf|png|jpe?g)$/i.test(ref.path)) {
        const info=await records.materialInfo(delivery,ref.path);
        if (!current()) return;
        records.showMaterial(frame,delivery,ref.path,info,Number(page)<=info.pages?page:1,ref.id);
        frame.hidden=false;
        $('sourcePreviewEmpty').hidden=true;
        preview.classList.remove('source-dialog-text');
        delete link.dataset.timelineEvent;
        link.href=`/api/case-manager/cases/${state.caseId}/local-files/preview-content?path=${encodeURIComponent(ref.path)}`;
        $('sourceLinkLabel').textContent='在新窗口打开原件';
        link.hidden=false;
        return;
      }
      const info = await send(`/api/case-manager/cases/${state.caseId}/local-files/preview`, 'POST', {path:ref.path});
      if (!current()) return;
      if ((!intake && info.modified_ns!==ref.modified_ns) || info.path!==ref.path) throw Error('材料已变化，请重新核对原件。');
      if (info.url && ['pdf','image','html_url'].includes(info.preview_kind)) {
        const url = info.url + (info.preview_kind==='pdf' && page ? '#page='+page : '');
        frame.src = url;
        delete link.dataset.timelineEvent;
        link.href = url;
        $('sourceLinkLabel').textContent = '在新窗口打开原件';
        link.hidden = false;
      } else if (['text','html'].includes(info.preview_kind)) {
        frame.setAttribute('sandbox','');
        frame.srcdoc = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">` +
          (info.preview_kind==='text' ? '<pre style="white-space:pre-wrap">'+esc(info.content)+'</pre>' : info.content);
      } else if (intake) {
        $('sourcePreviewEmpty').querySelector('p').textContent = '暂不支持预览这种格式。';
        return;
      } else return;
      frame.hidden = false;
      $('sourcePreviewEmpty').hidden = true;
      preview.classList.remove('source-dialog-text');
    } catch (error) {
      if (current()) $('sourcePreviewEmpty').querySelector('p').textContent = error.message;
    }
  }
  function resetSourceFrame() {
    previewSequence++;
    const frame = $('sourcePreview');
    for (const attr of ['src','srcdoc','sandbox','data-selected-source']) frame.removeAttribute(attr);
  }
  function openSource(ref, timelineEvent = null, trigger = document.activeElement, jobId = state.job?.id, statement = null, delivery=state.job?.delivery) {
    if (!jobId) return;
    resetSourceFrame();
    const preview = $('preview'), frame = $('sourcePreview');
    previewFocus = trigger;
    const path = ref.path || '';
    const locationLabel = timelineEvent ? timelineSourceLocation(ref, timelineEvent.id) : sourceLocation(ref);
    $('previewPath').textContent = path;
    $('previewPath').title = path;
    $('previewLocator').textContent = [locationLabel || '尚未定位原文', verificationLabel(ref)].filter(Boolean).join(' · ');
    $('previewQuote').textContent = ref.quote || '尚未附上原文引句。';
    $('previewEvent').hidden = !timelineEvent && !statement;
    $('previewContextTitle').textContent = statement ? '文书事项' : '关联事件';
    $('previewEventDate').textContent = statement?.document_locator || timelineEvent?.date_text || '日期不明';
    $('previewEventText').textContent = statement?.claim || timelineEvent?.description || '';
    const page = ref.locator?.match(/第\s*(\d+)\s*页/)?.[1];
    const endpoint = `${base()}/${jobId}`;
    const link = $('sourceLink');
    if (timelineEvent) {
      link.dataset.timelineEvent = timelineEvent.id;
      link.href = '#';
      $('sourceLinkLabel').textContent = '用默认应用打开原件';
    } else {
      delete link.dataset.timelineEvent;
      link.href = `${endpoint}/source?source_id=${encodeURIComponent(ref.id)}${page?'#page='+page:''}`;
      $('sourceLinkLabel').textContent = '在新窗口打开原件';
    }
    // A literal match can still belong to a task preview with no saved case record.
    const unbound = !ref.sha256 && (ref.verified===false || !!ref.bound || !!delivery);
    link.hidden = unbound;
    const supported = !unbound && /\.(pdf|docx?|png|jpe?g)$/i.test(path);
    frame.hidden = !supported;
    $('sourcePreviewEmpty').hidden = supported;
    $('sourcePreviewEmpty').querySelector('p').textContent = unbound ? '引句待核，请对照原件。' : '此格式可在原件中查看';
    preview.classList.toggle('source-dialog-text', !supported);
    if (supported) {
      const event = timelineEvent ? `&event_id=${encodeURIComponent(timelineEvent.id)}` : '';
      frame.src = `${endpoint}/material-preview?path=${encodeURIComponent(path)}&page=${page||1}${event}`;
    } else frame.removeAttribute('src');
    if (!preview.open) preview.showModal();
    if (unbound && ref.bound && state.caseId) {
      frame.dataset.selectedSource = 'true';
      previewSelectedSource(ref, page, previewSequence,delivery);
    }
  }
  window.StellaAgentSource = (ref, trigger, childId, delivery) => openSource(ref, null, trigger, childId, null, delivery);
  function closePreview() { if ($('preview').open) $('preview').close(); }
  $('closePreview').onclick = closePreview;
  $('preview').addEventListener('click', event => { if (event.target === $('preview')) closePreview(); });
  $('preview').addEventListener('close', () => {
    resetSourceFrame();
    $('preview').classList.remove('intake-preview');
    $('previewTitle').textContent = '核对关联原文';
    if (previewFocus?.isConnected) previewFocus.focus({preventScroll:true});
    previewFocus = null;
  });
  $('sourcePreview').addEventListener('load', () => {
    const frame = $('sourcePreview');
    if (frame.dataset.selectedSource) return;
    const doc = frame.contentDocument;
    syncFileTheme();
    if ($('preview').open && !frame.hidden && doc?.URL !== 'about:blank' && !doc?.querySelector('#pageViewer,#textViewer')) {
      frame.hidden = true;
      $('sourcePreviewEmpty').hidden = false;
      $('sourcePreviewEmpty').querySelector('p').textContent = '预览读取失败，请检查材料后重试';
    }
    const wordLocation = doc?.getElementById('textSummary')?.dataset.location;
    if ($('preview').open && wordLocation && $('sourceLink').dataset.timelineEvent) {
      $('previewLocator').textContent = wordLocation;
    }
    doc?.addEventListener('keydown', event => {
      if (event.key === 'Escape' && $('preview').open) {
        event.preventDefault();
        closePreview();
      }
    });
  });
  $('sourceLink').onclick = async event => {
    const eventId = $('sourceLink').dataset.timelineEvent;
    if (!eventId) return;
    event.preventDefault();
    try { await send(`${base()}/${state.job.id}/timeline-open`,'POST',{event_id:eventId}); }
    catch(error) { toast(error.message); }
  };
  for (const type of ['pointerdown','focusin']) {
    document.addEventListener(type, event => {
      for (const menu of document.querySelectorAll('#workspaceHistory[open],.fact-exports[open]')) {
        if (!menu.contains(event.target)) menu.open = false;
      }
    });
  }
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || event.defaultPrevented || document.querySelector('dialog[open]')) return;
    if (!timelineHistory.hidden) {
      closeTimelineHistory();
      historyTrigger.focus({preventScroll:true});
      event.preventDefault();
      return;
    }
    const menu = event.target.closest('#workspaceHistory[open],.fact-exports[open],#sourceSection details[open]:not(#draftOptions)');
    if (menu) {
      menu.open = false;
      menu.querySelector('summary').focus();
      event.preventDefault();
      return;
    }
    if (materialsRole && !$('inputStage').hidden) {
      closeMaterialsPicker();
      event.preventDefault();
      return;
    }
    if (!$('timelineTopFilters').hidden || !$('timelineTopMenu').hidden) {
      const trigger = $('timelineTopFilters').hidden ? $('timelineMore') : $('refresh');
      closeTimelinePopovers();
      trigger.focus();
      event.preventDefault();
    } else if (timelineReviewOpen) {
      dismissTimelineReview(true);
      event.preventDefault();
    }
  });
  async function standaloneRecord() {
    const kind=state.kind;
    if (state.caseId || parent.StellaPendingCaseRecord?.key!=='0/'+kind) return;
    const [row]=await records.list(0,kind);
    if (!row) return;
    const job=await records.read(row);
    if (state.caseId || state.kind!==kind || !job) return;
    state.caseTitle='未关联案件';
    $('empty').hidden=true;
    $('work').hidden=separateMode();
    $('inputStage').hidden=true;
    state.tasks=[job];
    if (kind==='case_visualization') {
      syncVisualization();
      visualization.showDelivery(job);
    } else if (kind==='case_research') research.showDelivery(job);
    else if (kind==='material_analysis') window.StellaAgentTasks.showDelivery(job);
    else {
      await openTaskFromHistory(job);
      renderTasks();
    }
  }
  document.addEventListener('stella-case-records',()=>{
    if (!state.caseId) return standaloneRecord().catch(error=>toast(error.message));
    if(state.caseId && !state.busy && !state.reviewDirty && !evidencePlan.hasUnsavedChanges()) refresh();
  });
  const initialParams = new URLSearchParams(location.search);
  const initialMode = initialParams.get('mode');
  setMode({tasks:'material_analysis',research:'case_research',visualization:'case_visualization',fact:'fact_check',evidence:'evidence_book',knowledge:'knowledge_match'}[initialMode] || 'timeline');
  busy(false);
  const initialCaseId = state.caseId;
  const fileDraft = window.frameElement?.stellaTask;
  if (fileDraft?.kind === 'fact_draft') delete window.frameElement.stellaTask;
  if (!initialCaseId) standaloneRecord().catch(error=>toast(error.message));
  const initialCasePending = () => state.caseId === initialCaseId && !state.caseTitle;
  if (initialCaseId) {
    api(`/api/case-workflows/cases/${initialCaseId}`).then(item => {
      if (!initialCasePending()) return;
      selectCase(item, {restored: initialParams.get('restored') === '1'});
      if (fileDraft?.kind === 'fact_draft' && fileDraft.caseId === state.caseId && state.kind === 'fact_check' &&
          !state.draftPath && !$('draft').value && !state.sources.length) {
        state.draftPath = fileDraft.path;
        showWorkspaceComposer();
        renderInputs();
      }
    }).catch(error => {
      if (initialCasePending()) toast(error.message);
    });
  }
})();
