(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const names = {queued:'排队中',running:'分析中',succeeded:'已交付 · 待复核',failed:'未完成',paused:'已暂停',cancelled:'已停止',interrupted:'已中断'};
  const kinds = {statement:'材料陈述',issue:'待研究争点',conflict:'矛盾候选',gap:'补证建议'};
  const viewLabels = {focus:'关键事项与缺口',statement:'材料要点',timeline:'时间线'};
  const focusTypes = ['issue','conflict','gap'];
  const listPageSize = 12;
  const state = {caseId:0,active:false,visible:true,sequence:0,job:null,selectedId:null,selectionPending:false,checkingHistory:false,models:[],model:'',projects:[],project:null,timer:null,busy:false,offset:0,view:'focus',filter:'',query:'',entry:0,reference:0,limit:listPageSize,renderedJob:null,openDetails:new Set(),screen:'auto'};
  const drafts = new Map();
  const base = () => `/api/agent-tasks/cases/${state.caseId}/tasks`;
  const time = value => new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
  async function api(url, options={}) {
    const response = await fetch(url, options);
    const data = await response.json().catch(()=>({}));
    if (!response.ok) {const error=new Error(typeof data.detail==='string'?data.detail:`操作失败（${response.status}）`);error.status=response.status;throw error;}
    return data;
  }
  const send = (url, body) => api(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  function notice(message) { $('agentMessage').textContent=message; }
  function syncControls() {
    const disabled=state.busy||state.selectionPending;
    $('agentDetail').querySelectorAll('[data-agent-copy], [data-agent-action]').forEach(button=>button.disabled=disabled);
    $('agentDetail').querySelector('[data-agent-open-source]')?.setAttribute('aria-disabled',String(disabled));
  }
  function syncScreen() {
    if(!state.active)return;
    const composing=state.screen==='compose'||(state.screen==='auto'&&!state.job&&!state.checkingHistory);
    // Keep submission feedback next to the action, including on a scrolled form.
    if(composing)$('analysisActions').insertBefore($('agentMessage'),$('submit'));
    else $('agentToolbar').appendChild($('agentMessage'));
    $('inputStage').hidden=!composing;
    $('inputStage').open=composing;
    $('agentPanel').hidden=composing;
    $('agentBack').hidden=!composing||!state.job;
    $('agentNew').hidden=composing;
    $('agentWorkspaceTitle').textContent=composing?'新建材料分析':'材料分析';
    document.body.classList.toggle('material-composing',composing);
    document.body.classList.toggle('reviewing-result',!composing&&state.job?.status==='succeeded');
  }
  function resetReview() {
    state.view='focus';state.filter='';state.query='';state.entry=0;state.reference=0;state.limit=listPageSize;
    state.viewChosen=false;
  }
  function remember(id) { try { localStorage.setItem(`stella-agent-selected-${state.caseId}`,id); } catch (_) {} }
  function recalled() { try { return localStorage.getItem(`stella-agent-selected-${state.caseId}`); } catch (_) { return null; } }
  function pending(config) {
    const key=`stella-agent-request-${state.caseId}`,signature=JSON.stringify(config);
    try { const saved=JSON.parse(sessionStorage.getItem(key)||'null'); if(saved?.signature===signature)return saved.id; } catch (_) {}
    const id=crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    try { sessionStorage.setItem(key,JSON.stringify({signature,id})); } catch (_) {}
    return id;
  }
  function clearPending() { try { sessionStorage.removeItem(`stella-agent-request-${state.caseId}`); } catch (_) {} }
  let announcedModel;
  function menus() {
    $('agentModelLabel').textContent=state.models.find(item=>item.value===state.model)?.label || '暂无已配置模型';
    $('agentModels').innerHTML=state.models.map(item=>`<button class="button" role="menuitemradio" aria-checked="${item.value===state.model}" type="button" data-agent-model="${esc(item.value)}">${esc(item.label)}</button>`).join('');
    $('agentProjectLabel').textContent=state.projects.find(item=>item.id===state.project)?.name || '本案材料分析';
    $('agentProjects').innerHTML=[{id:0,name:'本案材料分析'},...state.projects].map(item=>`<button class="button" role="menuitemradio" aria-checked="${(state.project||0)===item.id}" type="button" data-agent-project="${item.id}">${esc(item.name)}</button>`).join('');
    if (announcedModel !== state.model) {
      announcedModel = state.model;
      document.dispatchEvent(new Event('stella-agent-model-change'));
    }
  }
  async function models() {
    if(state.models.length)return;
    if(!state.modelRequest)state.modelRequest=api('/api/agent-tasks/models').then(data=>{
      state.models=data.items;state.defaultModel=data.default_model;state.model=state.model||state.defaultModel;menus();
    }).finally(()=>{state.modelRequest=null;});
    return state.modelRequest;
  }
  async function loadProjects(id,sequence) {
    const data=await api(`/api/agent-tasks/cases/${id}/projects`);
    if(id!==state.caseId||sequence!==state.sequence)return;
    state.projects=data.items;
    if(!state.projects.some(item=>item.id===state.project))state.project=null;
    menus();
  }
  function schedule(items=[]) {
    clearTimeout(state.timer);state.timer=null;
    if(state.active&&state.visible&&!state.busy&&items.some(item=>['queued','running'].includes(item.status)))
      state.timer=setTimeout(refresh,3000);
  }
  async function refresh() {
    if(!state.caseId||!state.active||!state.visible||state.busy)return;
    const id=state.caseId,sequence=++state.sequence;
    let availabilityError='';
    try {
      // The saved result is available independently of the model catalogue.
      const modelRequest = models().catch(error=>{availabilityError=error.message;});
      const records=window.StellaCaseTaskResults;
      const [data,rows]=await Promise.all([api(`${base()}?offset=${state.offset}`).catch(error=>({error})),
        state.offset ? [] : records?.list(id,'material_analysis')]);
      if (data.error && !rows?.length) throw data.error;
      if (rows?.length) data.items=records.merge(data.items||[],rows.map(row=>({...row,status:'succeeded'})));
      if(id!==state.caseId||sequence!==state.sequence)return;
      const requested=data.items.find(row=>row.requested);
      const recent=data.items[0];
      const selected=requested?.id || state.selectedId || state.job?.id || (recent?.delivery ? recent.id : recalled()) || recent?.id;
      if(requested)state.screen='result';
      const read=async key=>{
        const row=data.items.find(item=>item.id===key);
        if(!row?.delivery)return api(`${base()}/${key}`);
        const child=await records.read(row);
        if(!child)return null;
        return {...row,child,child_id:child.id,updated_at:child.updated_at,steps:[],
          sources:child.sources,config:{goal:child.analysis_goal,model:state.model,max_calls:40,draft:''}};
      };
      const historyRows=data.items.map(item=>`<div class="task-row"><div><strong>${esc(item.goal||'材料分析')}</strong><small>${esc(time(item.created_at))} · ${esc(names[item.status]||item.status)}${item.generated_by?' · 由 '+esc(item.generated_by)+' 生成':''}</small></div><button class="button small" type="button" data-agent-task="${esc(item.id)}"${item.id===selected?' aria-current="true"':''}>${['queued','running'].includes(item.status)?'查看进度':'打开记录'}</button></div>`).join('')||'<p class="note">暂无分析记录。</p>';
      $('agentHistoryCount').textContent=data.items.length?(state.offset?`第 ${state.offset+1}—${state.offset+data.items.length} 条`:`${data.items.length}${data.has_more?'+':''} 条`):'暂无';
      const historyHtml=`${historyRows}<div class="entry-controls">${state.offset?'<button class="button" type="button" data-agent-page="previous">较新记录</button>':''}${data.has_more?'<button class="button" type="button" data-agent-page="next">更早记录</button>':''}</div>`;
      if(state.historyHtml!==historyHtml){$('agentHistory').innerHTML=historyHtml;state.historyHtml=historyHtml;}
      if(selected) {
        let job;
        try {job=await read(selected);}
        catch(error){
          if(error.status!==404)throw error;
          const fallback=data.items[0]?.id;
          job=fallback&&fallback!==selected?await read(fallback):null;
        }
        if(id!==state.caseId||sequence!==state.sequence)return;
        if(job?.id!==state.job?.id)resetReview();
        state.job=job;state.selectedId=job?.id||null;state.selectionPending=false;if(job)remember(job.id);
        $('agentHistory').querySelectorAll('[data-agent-task]').forEach(button=>{
          if(button.dataset.agentTask===state.selectedId)button.setAttribute('aria-current','true');
          else button.removeAttribute('aria-current');
        });
      }
      state.checkingHistory=false;render();
      await Promise.all([modelRequest,loadProjects(id,sequence).catch(error=>{availabilityError=error.message;})]);
      if(id!==state.caseId||sequence!==state.sequence)return false;
      if(availabilityError){state.refreshError=availabilityError;notice(availabilityError);}
      else {if($('agentMessage').textContent===state.refreshError)notice('');state.refreshError='';}
      schedule([...data.items,...(state.job?[state.job]:[])]);
      return true;
    } catch(error) {
      if(id===state.caseId&&sequence===state.sequence){
        state.checkingHistory=false;state.selectionPending=false;state.selectedId=state.job?.id||null;render();state.refreshError=error.message;notice(error.message);
        schedule(state.job?[state.job]:[]);
      }
      return false;
    }
  }
  const filename = path => String(path||'').split('/').pop();
  const icon = name => `<svg class="workflow-icon" aria-hidden="true"><use href="#wf-${name}"/></svg>`;
  const emptyViews = {focus:'本次分析没有列出待研究争点、矛盾候选或补证建议。',statement:'本次分析没有列出材料要点。',timeline:'本次分析没有提取到可定位的时间线事件。'};
  function groups(job) {
    const items=job.child?.analysis_items||[];
    return {focus:items.filter(item=>item.type!=='statement'),statement:items.filter(item=>item.type==='statement'),timeline:job.child?.timeline_events||[]};
  }
  function rowTitle(item) {
    return state.view==='timeline'?(item.date_text||'日期不明'):item.title;
  }
  function entries(data) {
    const query=state.query.trim().toLocaleLowerCase();
    return data[state.view].filter(item=>{
      if(state.view==='focus'&&state.filter&&item.type!==state.filter)return false;
      if(!query)return true;
      const fields=[rowTitle(item),item.actors,item.description,item.analysis,item.follow_up,...(item.evidence||[]).map(ref=>`${ref.path} ${ref.quote}`)];
      return fields.some(value=>String(value||'').toLocaleLowerCase().includes(query));
    });
  }
  function references(item) {
    return [...new Map((item.evidence||[]).map(ref=>[JSON.stringify([ref.path,ref.locator,ref.quote]),ref])).values()];
  }
  function sourceReading(refs,job) {
    const ref=refs[state.reference];
    if(!ref)return '<aside class="agent-reading"><h3>材料原文</h3><p class="note">此项没有关联引文。</p></aside>';
    const prefix=`/api/case-workflows/cases/${state.caseId}/tasks/${job.child_id}`;
    const page=String(ref.locator||'').match(/第\s*(\d+)\s*页/)?.[1];
    const url=`${prefix}/source?source_id=${encodeURIComponent(ref.id)}${page?'#page='+page:''}`;
    return `<aside class="agent-reading" aria-labelledby="agentReadingTitle">
      <h3 id="agentReadingTitle">材料原文 <span class="analysis-count">${refs.length} 处</span></h3>
      ${refs.length>1?`<div class="agent-reference-list" role="group" aria-label="选择关联原文">${refs.map((source,index)=>`<button class="button small" type="button" data-agent-reference="${index}" aria-pressed="${index===state.reference}" title="${esc(source.path)}">${esc(filename(source.path))} · ${esc(source.locator)}</button>`).join('')}</div>`:''}
      <div class="agent-reference">
        <div class="agent-source-title">${icon('document')}<div><strong title="${esc(ref.path)}">${esc(filename(ref.path))}</strong><p class="note">${esc(ref.locator)}</p></div></div>
        <blockquote class="quote">${esc(ref.quote)}</blockquote>
        ${ref.verified===false && !ref.bound ? '' : `<a class="button workflow-tool" href="${url}" target="_blank" rel="noopener" data-agent-open-source>${icon('external')}核对关联原文</a>`}
      </div>
    </aside>`;
  }
  function refreshReading(job=state.job) {
    const rail=$('agentReviewResults');if(!rail)return;
    const previousScroll=rail.querySelector('.agent-index-list')?.scrollTop||0;
    const found=entries(groups(job));
    if(!found[state.entry]){state.entry=0;state.reference=0;}
    const item=found[state.entry];
    $('agentReviewCount').textContent=`${found.length} 项`;
    if(!item) {
      rail.innerHTML=`<div class="agent-review-empty"><h3>${state.query.trim()?'没有匹配的事项':viewLabels[state.view]}</h3><p class="note">${state.query.trim()?'可改用人名、金额、材料名称或其他关键词。':state.filter?`本次分析没有列出${kinds[state.filter]}。`:emptyViews[state.view]}</p>${state.query.trim()?'<button class="button small" type="button" data-agent-clear-search>清除搜索</button>':''}</div>`;
      return;
    }
    const refs=references(item);
    if(!refs[state.reference])state.reference=0;
    const shown=Math.min(found.length,Math.max(state.limit,state.entry+1));
    rail.innerHTML=`<div class="agent-review-grid">
      <nav class="agent-index" aria-label="${viewLabels[state.view]}目录">
        <div class="agent-index-list">${found.slice(0,shown).map((entry,index)=>`<button class="agent-index-button" type="button" data-agent-entry="${index}" ${index===state.entry?'aria-current="true"':''}><span title="${esc(rowTitle(entry))}">${esc(rowTitle(entry))}</span><small>${esc(state.view==='timeline'?entry.actors||entry.description:kinds[entry.type]||'待复核')}</small></button>`).join('')}</div>
        ${found.length>shown?`<button class="button small agent-list-more" type="button" data-agent-more>显示更多 · 还有 ${found.length-shown} 项</button>`:''}
      </nav>
      <div class="agent-review-pair">
        <section class="agent-findings" aria-labelledby="agentFindingTitle">
          <h3 id="agentFindingTitle">${viewLabels[state.view]}</h3>
          <article class="agent-item">
            <div class="agent-item-heading"><h4>${esc(rowTitle(item))}</h4>${item.type?`<span class="agent-badge">${esc(kinds[item.type])}</span>`:''}</div>
            ${item.actors?`<p class="agent-actors">${esc(item.actors)}</p>`:''}
            <p>${esc(state.view==='timeline'?item.description:item.analysis)}</p>
            ${item.follow_up?`<div class="agent-next"><strong>建议核对</strong><p>${esc(item.follow_up)}</p></div>`:''}
          </article>
          ${found.length>1?`<div class="agent-review-paging" aria-label="依次阅读事项"><button class="button small" type="button" data-agent-step="-1" ${state.entry===0?'disabled':''}>上一项</button><span class="note">${state.entry+1} / ${found.length}</span><button class="button small" type="button" data-agent-step="1" ${state.entry===found.length-1?'disabled':''}>下一项</button></div>`:''}
        </section>
        ${sourceReading(refs,job)}
      </div>
    </div>`;
    const list=rail.querySelector('.agent-index-list');
    list.scrollTop=previousScroll;
    const selected=list.querySelector('[aria-current]');
    if(selected.offsetTop<list.scrollTop)list.scrollTop=selected.offsetTop;
    if(selected.offsetTop+selected.offsetHeight>list.scrollTop+list.clientHeight)list.scrollTop=selected.offsetTop+selected.offsetHeight-list.clientHeight;
    syncControls();
  }
  function review(job) {
    const data=groups(job);
    if(!Object.values(data).some(items=>items.length))return job.status==='succeeded'?'<div class="agent-review-empty"><h3>本次没有可复核的事项</h3><p class="note">可沿用材料调整范围，或填写具体问题后再分析。</p></div>':'';
    if(!state.viewChosen)state.view=Object.keys(data).find(key=>data[key].length);
    return `<section class="agent-result-workspace" aria-label="复核材料分析">
      <div class="agent-result-tools">
        <nav class="agent-views" aria-label="分析结果分类">${Object.entries(viewLabels).map(([value,label])=>`<button class="button" type="button" data-agent-view="${value}" aria-pressed="${state.view===value}">${label}<span>${data[value].length}</span></button>`).join('')}</nav>
        <label class="agent-result-search">${icon('search')}<span class="workflow-sr-only">搜索当前分类</span><input id="agentReviewSearch" type="search" autocomplete="off" placeholder="搜索事项或材料" value="${esc(state.query)}"></label>
      </div>
      <div class="agent-refine">
        <div class="agent-filters" role="group" aria-label="按问题类型筛选" ${state.view==='focus'?'':'hidden'}>
          ${['',...focusTypes].map(type=>`<button class="button small" type="button" data-agent-filter="${type}" aria-pressed="${state.filter===type}">${kinds[type]||'全部'} <span>${type?data.focus.filter(item=>item.type===type).length:data.focus.length}</span></button>`).join('')}
        </div>
        <span id="agentReviewCount" role="status" class="note"></span>
      </div>
      <div id="agentReviewResults"></div>
    </section>`;
  }
  function jobProgress(job) {
    const completed=job.steps.filter(step=>step.status==='completed').length;
    const step=job.steps.find(item=>item.status==='running');
    const running=['queued','running'].includes(job.status);
    if(!running&&!['failed','paused','interrupted','cancelled'].includes(job.status))return '';
    return `<section class="agent-progress" aria-label="材料分析进度">
      <div><strong role="status">${esc(step?.label||names[job.status])}</strong><span class="note">已完成 ${completed} / ${job.steps.length} 步</span></div>
      <progress value="${completed}" max="${job.steps.length||1}" aria-label="已完成步骤"></progress>
      <p class="note">${esc(running?job.message:'继续办理将复用已完成的步骤。')}</p>
      <div class="entry-controls">${running?'<button class="button" type="button" data-agent-action="pause">暂停</button><button class="button" type="button" data-agent-action="cancel">停止</button>':'<button class="button primary" type="button" data-agent-action="resume">继续分析</button>'}</div>
    </section>`;
  }
  function resultDownloads(job) {
    const artifacts=job.source_warning||job.status!=='succeeded'?[]:job.child?.artifacts||[];
    if(!artifacts.length)return '';
    const priority=['材料分析草稿.docx','事实时间轴.pdf','事实经过表.xlsx'];
    const order=name=>priority.includes(name)?priority.indexOf(name):priority.length;
    const sorted=artifacts.map((item,index)=>({name:item.name,index})).sort((a,b)=>order(a.name)-order(b.name));
    return `<details class="agent-exports" data-agent-disclosure="exports">
      <summary class="button workflow-tool">${icon('download')}导出成果</summary>
      <div class="downloads" aria-label="下载分析成果">${sorted.map(item=>`<a href="/api/case-workflows/cases/${state.caseId}/tasks/${job.child_id}/artifacts/${item.index}">${esc(item.name)}</a>`).join('')}</div>
    </details>`;
  }
  function jobAudit(job,hasText) {
    const child=job.child;
    if(job.delivery)return `<details class="agent-audit" data-agent-disclosure="audit"><summary>分析范围与运行记录</summary>
      <div class="agent-audit-body"><section><h3>本次材料</h3><ul>${job.sources.map(source=>`<li>${esc(filename(source.path))}</li>`).join('')}</ul></section>
      <section><h3>办理步骤</h3><p class="note">${esc(child.coverage.method)}</p></section></div></details>`;
    return `<details class="agent-audit" data-agent-disclosure="audit"><summary>分析范围与运行记录</summary>
      <div class="agent-audit-body">
        <section><h3>本次材料</h3><ul>${job.sources.map(source=>`<li title="${esc(source.path)}">${esc(filename(source.path))}</li>`).join('')}${hasText?`<li>补充文字 · ${job.config.draft.length} 字</li>`:''}</ul>
        ${child?.coverage?`<p class="note">已解析 ${child.coverage.chunks} 个片段${child.coverage.layout_exclusions===undefined?'':`，排除 ${child.coverage.layout_exclusions} 行可识别的页眉页脚`}。</p>`:'<p class="note">尚未完成解析。</p>'}</section>
        <section><h3>办理步骤</h3><p class="note">${esc(state.models.find(item=>item.value===job.config.model)?.label||job.config.model)} · 请求 ${job.calls_used}/${job.config.max_calls} 次（含重试）</p>
        <ol class="agent-steps">${job.steps.map(step=>`<li data-step-status="${esc(step.status)}">${esc(step.label)} · ${step.status==='completed'?'已完成':step.status==='running'?'办理中':'待办理'}</li>`).join('')}</ol>
        ${child?.analysis_diagnostics?.length?'<p class="note">曾校正模型输出格式或引用，纠正记录已保留。</p>':''}</section>
      </div>
    </details>`;
  }
  function render() {
    const job=state.job,detail=$('agentDetail');
    if(!job){
      state.renderKey='';
      detail.innerHTML=state.checkingHistory?'<p class="note agent-loading" role="status">正在读取材料分析记录…</p>':'';
      syncScreen();return;
    }
    const renderKey=JSON.stringify([job.id,job.status,job.updated_at,job.generation,job.message,job.error,job.source_warning,job.child?.updated_at]);
    if(renderKey===state.renderKey){syncControls();syncScreen();return;}
    state.renderKey=renderKey;
    const sameJob=state.renderedJob===job.id;
    const activeElement=sameJob&&detail.contains(document.activeElement)?document.activeElement:null;
    if(sameJob){
      detail.querySelectorAll('[data-agent-disclosure]').forEach(disclosure=>{if(disclosure.open)state.openDetails.add(disclosure.dataset.agentDisclosure);else state.openDetails.delete(disclosure.dataset.agentDisclosure);});
    } else state.openDetails.clear();
    state.renderedJob=job.id;
    const hasText=job.config.material_input_version===1&&!!job.config.draft;
    detail.innerHTML=`<header class="agent-result-header">
      <div><h2 tabindex="-1">${job.status==='succeeded'?'本次分析':'分析进度'} <span class="agent-status" data-status="${esc(job.status)}">${esc(names[job.status]||job.status)}</span></h2>
      <p class="note">${esc(time(job.created_at))}${job.generated_by?' · 由 '+esc(job.generated_by)+' 生成':''} · ${job.child?.source_count ?? job.sources.length} 份文件${hasText?' · 含补充文字':''}</p>
      ${job.config.goal?`<p class="agent-goal">${esc(job.config.goal)}</p>`:''}</div>
      <div class="agent-result-actions"><button class="button workflow-tool" type="button" data-agent-copy>${icon('refresh')}沿用材料再分析</button>${resultDownloads(job)}</div>
    </header>
    ${job.source_warning?`<p class="warning">${esc(job.source_warning)}</p>`:''}${job.error?`<p class="warning">${esc(job.error)}</p>`:''}
    ${jobProgress(job)}
    ${review(job)}
    ${jobAudit(job,hasText)}`;
    detail.querySelectorAll('[data-agent-disclosure]').forEach(disclosure=>{disclosure.open=state.openDetails.has(disclosure.dataset.agentDisclosure);});
    refreshReading(job);
    syncControls();
    syncScreen();
    if(activeElement?.id)$(activeElement.id)?.focus({preventScroll:true});
    else if(activeElement?.matches('h2'))detail.querySelector('h2')?.focus({preventScroll:true});
    else if(activeElement?.matches('summary')){
      const key=activeElement.parentElement?.dataset.agentDisclosure;
      if(key)detail.querySelector(`[data-agent-disclosure="${key}"] > summary`)?.focus({preventScroll:true});
    }
  }
  async function submit(input) {
    if(state.busy)return;
    const id=state.caseId;
    state.busy=true;clearTimeout(state.timer);notice('正在交办材料分析任务…');
    try {
      const paths=[...new Set([...input.paths,...(input.draftPath?[input.draftPath]:[])])];
      const config={paths,goal:$('agentGoal').value,model:state.model,max_calls:Number($('agentMaxCalls').value),allow_cloud_ocr:input.ocr,draft:input.draft,project_id:state.project};
      const job=await send(base(),{...config,request_key:pending(config)});
      if(id!==state.caseId)return;
      clearPending();state.job=job;state.selectedId=job.id;state.screen='result';state.composerHasSubmitted=true;resetReview();state.offset=0;remember(job.id);render();showResult();notice('');
    } catch(error) { if(id===state.caseId)notice(error.message); }
    finally { state.busy=false;syncControls();await refresh(); }
  }
  $('agentModels').onclick=event=>{const button=event.target.closest('[data-agent-model]');if(button){state.model=button.dataset.agentModel;menus();$('agentModelMenu').open=false;$('agentModelMenu').querySelector('summary').focus();}};
  $('agentProjects').onclick=event=>{const button=event.target.closest('[data-agent-project]');if(button){state.project=Number(button.dataset.agentProject)||null;menus();$('agentProjectMenu').open=false;$('agentProjectMenu').querySelector('summary').focus();}};
  document.querySelectorAll('.agent-menu').forEach(menu=>menu.addEventListener('keydown',event=>{const buttons=[...menu.querySelectorAll('button')];if(event.key==='Escape'){menu.open=false;menu.querySelector('summary').focus();}else if(['ArrowDown','ArrowUp'].includes(event.key)&&buttons.length){event.preventDefault();const i=buttons.indexOf(document.activeElement);buttons[(i+(event.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length].focus();}}));
  function showResult() {
    $('agentPanel').scrollIntoView({block:'start'});
    $('agentDetail').querySelector('h2')?.focus({preventScroll:true});
  }
  function showComposer() {
    state.screen='compose';syncScreen();$('agentRecords').open=false;
    $('inputStage').scrollIntoView({block:'start'});$('chooseSources').focus({preventScroll:true});
  }
  $('agentHistory').onclick=async event=>{
    if(state.busy)return;
    const page=event.target.closest('[data-agent-page]');
    if(page){state.offset=Math.max(0,state.offset+(page.dataset.agentPage==='next'?60:-60));await refresh();$('agentHistory').querySelector('button')?.focus();return;}
    const button=event.target.closest('[data-agent-task]');if(!button)return;
    state.selectedId=button.dataset.agentTask;state.selectionPending=true;state.screen='result';syncControls();syncScreen();
    if(await refresh()){$('agentRecords').open=false;showResult();}
  };
  $('agentNew').onclick=()=>{
    if(state.selectionPending){state.sequence++;state.selectionPending=false;state.selectedId=state.job?.id||null;syncControls();}
    if(state.composerHasSubmitted){
      state.composerHasSubmitted=false;state.project=null;state.model=state.defaultModel||state.model;
      $('agentGoal').value='';$('agentMaxCalls').value=40;$('ocrConsent').checked=false;clearPending();menus();
      document.dispatchEvent(new CustomEvent('stella-agent-copy',{detail:{caseId:state.caseId,paths:[],draft:''}}));
      $('draftOptions').open=false;
    }
    notice('');showComposer();
  };
  $('agentBack').onclick=()=>{notice('');state.screen='result';syncScreen();showResult();};
  $('agentGoalPresets').onclick=event=>{
    const option=event.target.closest('[data-agent-goal]');if(!option)return;
    const goal=$('agentGoal'),value=option.dataset.agentGoal,current=goal.value.trim();
    const wasPreset=[...$('agentGoalPresets').querySelectorAll('[data-agent-goal]')].some(item=>item.dataset.agentGoal===current);
    if(!current||wasPreset)goal.value=value;
    else if(!current.includes(value)&&current.length+value.length+1<=goal.maxLength)goal.value=`${current}\n${value}`;
    goal.focus();goal.setSelectionRange(goal.value.length,goal.value.length);
  };
  $('agentDetail').oninput=event=>{
    if(event.target.id!=='agentReviewSearch')return;
    state.viewChosen=true;state.query=event.target.value;state.entry=0;state.reference=0;state.limit=listPageSize;refreshReading();
  };
  $('agentDetail').onclick=async event=>{
    const download=event.target.closest('.agent-exports a');
    if(download && state.job?.child?.delivery){
      event.preventDefault();
      event.stopPropagation();
      try { await window.StellaCaseTaskResults.download(state.job.child,download.textContent); }
      catch(error){ notice(error.message); }
      return;
    }
    const source=event.target.closest('[data-agent-open-source]');
    if(state.busy||state.selectionPending||!state.job){if(source)event.preventDefault();return;}
    if(source&&window.StellaAgentSource&&!event.metaKey&&!event.ctrlKey&&!event.shiftKey&&!event.altKey){
      const ref=references(entries(groups(state.job))[state.entry])[state.reference];
      event.preventDefault();window.StellaAgentSource(ref,source,state.job.child_id,state.job.child.delivery);return;
    }
    const option=event.target.closest('[data-agent-view], [data-agent-filter]');
    if(option){
      state.viewChosen=true;
      if(option.hasAttribute('data-agent-view')){state.view=option.dataset.agentView;state.filter='';state.query='';$('agentReviewSearch').value='';}
      else state.filter=option.dataset.agentFilter;
      $('agentDetail').querySelectorAll('[data-agent-view], [data-agent-filter]').forEach(button=>button.setAttribute('aria-pressed',String(button.hasAttribute('data-agent-view')?button.dataset.agentView===state.view:button.dataset.agentFilter===state.filter)));
      $('agentDetail').querySelector('.agent-filters').hidden=state.view!=='focus';
      state.entry=0;state.reference=0;state.limit=listPageSize;refreshReading();return;
    }
    const choice=event.target.closest('[data-agent-entry], [data-agent-step], [data-agent-reference]');
    if(choice){
      state.viewChosen=true;
      if(choice.hasAttribute('data-agent-reference'))state.reference=Number(choice.dataset.agentReference);
      else {state.entry=choice.hasAttribute('data-agent-entry')?Number(choice.dataset.agentEntry):state.entry+Number(choice.dataset.agentStep);state.reference=0;}
      refreshReading();
      const selector=choice.hasAttribute('data-agent-reference')?`[data-agent-reference="${state.reference}"]`:choice.hasAttribute('data-agent-step')?`[data-agent-step="${choice.dataset.agentStep}"]:not(:disabled)`:`[data-agent-entry="${state.entry}"]`;
      ($('agentReviewResults').querySelector(selector)||$('agentReviewResults').querySelector('[aria-current]'))?.focus({preventScroll:true});return;
    }
    if(event.target.closest('[data-agent-clear-search]')){
      const search=$('agentReviewSearch');search.value='';search.dispatchEvent(new Event('input',{bubbles:true}));search.focus();return;
    }
    if(event.target.closest('[data-agent-more]')){
      const previous=state.limit;state.limit+=listPageSize;refreshReading();
      $('agentReviewResults').querySelector(`[data-agent-entry="${previous}"]`)?.focus();return;
    }
    if(event.target.closest('[data-agent-copy]')){
      const job=state.job;state.project=job.project_id;if(!state.models.length||state.models.some(item=>item.value===job.config.model))state.model=job.config.model;
      $('agentGoal').value=job.config.goal;$('agentMaxCalls').value=job.config.max_calls;$('ocrConsent').checked=false;
      state.composerHasSubmitted=false;clearPending();menus();
      document.dispatchEvent(new CustomEvent('stella-agent-copy',{detail:{caseId:state.caseId,paths:job.sources.filter(row=>!job.delivery||row.bound).map(row=>row.path),draft:job.config.draft}}));
      $('draftOptions').open=Boolean(job.config.draft);notice('');showComposer();return;
    }
    const button=event.target.closest('[data-agent-action]');if(!button||state.busy||!state.job)return;
    const id=state.caseId,selected=state.job;state.busy=true;state.sequence++;render();
    try { const job=await send(`${base()}/${selected.id}/${button.dataset.agentAction}`,{generation:selected.generation});if(id===state.caseId&&state.job?.id===selected.id){state.job=job;notice('');} }
    catch(error){if(id===state.caseId)notice(error.message);}
    finally{state.busy=false;syncControls();if(id===state.caseId)render();await refresh();}
  };
  window.StellaAgentTasks={submit,refresh,currentModel:()=>state.model,
    showDelivery(child) {
      resetReview();
      state.screen='result';
      state.job={...child,child,child_id:child.id,status:'succeeded',steps:[],
        config:{goal:child.analysis_goal,model:state.model,max_calls:40,draft:''}};
      render();
    },
    setCase(id){
      if(id===state.caseId)return;
      if(state.caseId)drafts.set(state.caseId,{goal:$('agentGoal').value,project:state.project,calls:$('agentMaxCalls').value,submitted:state.composerHasSubmitted});
      const saved=drafts.get(id)||{};state.sequence++;clearTimeout(state.timer);state.caseId=id;state.job=null;state.selectedId=null;state.selectionPending=false;state.checkingHistory=Boolean(id);state.renderedJob=null;state.openDetails.clear();state.screen='auto';state.projects=[];state.project=saved.project||null;state.composerHasSubmitted=Boolean(saved.submitted);state.offset=0;resetReview();
      $('agentHistory').textContent='';$('agentHistoryCount').textContent='';$('agentRecords').open=false;state.historyHtml='';
      $('agentGoal').value=saved.goal||'';$('agentMaxCalls').value=saved.calls||40;notice('');menus();render();refresh();
    },
    setActive(active){state.sequence++;state.active=active;$('agentOptions').hidden=!active;$('agentPanel').hidden=!active;$('agentToolbar').hidden=!active;clearTimeout(state.timer);if(active){syncScreen();refresh();}else{$('agentToolbar').appendChild($('agentMessage'));$('inputStage').hidden=false;document.body.classList.remove('material-composing');}}
  };
  state.visible=window.ApexLifecycle?.active!==false;
  window.ApexLifecycle?.onChange(active=>{state.visible=active;clearTimeout(state.timer);if(active)refresh();});
  window.addEventListener('online',refresh);
})();
