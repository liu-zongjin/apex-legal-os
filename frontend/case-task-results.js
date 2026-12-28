// A task supplies records to the existing workbench. This module has no result UI.
(() => {
  'use strict';
  if (!['localhost','127.0.0.1','[::1]'].includes(location.hostname)) return;
  const names = {workbuddy:'WorkBuddy', codex:'Codex', kimi:'Kimi', harness:'DeepSeek Harness'};
  const modes = {timeline:'',case_visualization:'visualization',material_analysis:'tasks',
    knowledge_match:'knowledge',fact_check:'fact',evidence_book:'evidence',case_research:'research'};
  const active = () => window.ApexLifecycle?.active !== false && document.visibilityState === 'visible';
  const key = (caseId,workflow) => caseId + '/' + workflow;
  const time = row => Date.parse(row.created_at || row.updated_at) || 0;
  const order = (a,b) => time(b)-time(a);
  let scope, timer, pending, currentRequest;
  function navigate(task,agent) {
    const id = Number(task.case?.case_id || 0);
    const mode = modes[task.workflow];
    const target = {key:key(id,task.workflow),agent,id:task.id,archived:!!task.archived};
    if (window.frameElement && parent.openCaseWorkflowsTab) {
      parent.StellaPendingCaseRecord = target;
      parent.openCaseWorkflowsTab(id,task.case?.title || '',mode);
      parent.dispatchEvent(new CustomEvent('apex:open-case-record'));
    } else {
      sessionStorage.setItem('stella-open-record',JSON.stringify(target));
      location.assign('/case-workflows?'+new URLSearchParams({case_id:id,mode}));
    }
  }
  async function request(ref,op,body,signal) {
    const response = await fetch('/api/'+ref.agent+'/tasks/'+op,{
      method:'POST',signal,cache:'no-store',headers:{'X-Stella-Tasks':'1','Content-Type':'application/json'},
      body:JSON.stringify(body)
    });
    if (!response.ok) throw Error((await response.json()).detail || '请刷新办理记录。');
    return response;
  }
  async function queryRows(caseId,workflow,signal) {
    const results = await Promise.allSettled(Object.keys(names).map(async agent => {
      if (!caseId) return [];
      const response = await request({agent},'case-results',{case_id:caseId,workflow},signal);
      return (await response.json()).items.map(row=>({...row,agent}));
    }));
    return results.flatMap(r=>r.status==='fulfilled'?r.value:[]).sort(order);
  }
  const completed = row => row.state==='done' && !row.running;
  function asRecord(r,caseId,workflow,focus) {
    return {
      id:r.record_id,kind:workflow==='evidence_book'?'evidence_plan':workflow,
      generated_by:names[r.agent],created_at:r.created_at,sources:[],status:'completed',
      requested:!!focus && r.agent===focus.agent && (r.id===focus.id || r.saved_id===focus.id),
      delivery:{agent:r.agent,id:r.id,archived:!!r.archived,case_id:caseId,workflow}
    };
  }
  // Hovering over another mode must not consume deep links or replace its polling scope.
  async function peek(caseId,workflow,signal) {
    const rows = await queryRows(caseId,workflow,signal);
    return rows.filter(completed).map(row=>asRecord(row,caseId,workflow));
  }
  async function list(caseId,workflow) {
    const token = key(caseId,workflow);
    if (scope !== token) return [];
    if (pending) return pending;
    clearTimeout(timer);
    const controller = new AbortController();
    currentRequest = controller;
    const timeout = setTimeout(()=>controller.abort(),10000);
    pending = queryRows(caseId,workflow,controller.signal).then(rows=>{
      if (scope !== token || currentRequest!==controller) return [];
      const waiting = rows.some(r=>r.running || ['waiting','reading','review'].includes(r.state));
      const ttl = rows.map(r=>r.archived ? r.expires && r.expires*1000-Date.now() : (r.remaining+1)*1000)
        .filter(v=>Number.isFinite(v) && v>0);
      const delay = Math.min(waiting ? 4000 : Infinity,...ttl);
      if (Number.isFinite(delay)) timer=setTimeout(refresh,Math.min(delay,2147483647));
      const target = parent.StellaPendingCaseRecord;
      const focus = target?.key===token && Object.hasOwn(names,target.agent) && typeof target.id==='string' ? target : null;
      if (focus) delete parent.StellaPendingCaseRecord;
      const done = rows.filter(completed);
      if (focus && !done.some(r=>r.agent===focus.agent && (r.id===focus.id || r.saved_id===focus.id))) {
        done.unshift({...focus,record_id:focus.id});
      }
      return done.map(r=>asRecord(r,caseId,workflow,focus));
    }).finally(()=>{clearTimeout(timeout);if(currentRequest===controller) pending=null;});
    return pending;
  }
  async function read(row) {
    const ref = row.delivery;
    if (!ref || row.revision) return row;
    const response = await request(ref,'case-record',ref);
    const {record,revision} = await response.json();
    if (!record?.id && !record?.diagrams) return null;
    return {...record,requested:row.requested,delivery:{...ref,revision}};
  }
  function merge(items,rows) {
    const known = new Map(items.map(item=>[item.id,item]));
    for (const row of rows) {
      if (!known.has(row.id)) known.set(row.id,row);
      else if (row.requested) known.get(row.id).requested = true;
    }
    return [...known.values()].sort(order);
  }
  async function commit(job) {
    if (!job?.delivery) return;
    const ref = job.delivery;
    if (!ref.case_id) throw Error('保存到案件前，请先关联案件。');
    const response = await request(ref,'case-record',{...ref,commit:true,diagram_id:job.template_id?job.id:undefined});
    const {record} = await response.json();
    if (!job.template_id && (record.id!==job.id || record.revision!==job.revision)) throw Error('办理记录已更新，请刷新重试。');
    if (!job.template_id) job.artifacts=record.artifacts;
    delete job.delivery;
  }
  async function generate(ref,format,case_options) {
    const body = {id:ref.id,revision:ref.revision,format,case_options};
    return request(ref,ref.archived?'saved-export':'export',body);
  }
  async function download(job,name,options) {
    const response=await generate(job.delivery,name.split('.').pop(),options);
    const a=document.createElement('a');
    a.download=name;
    a.href=URL.createObjectURL(await response.blob());
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),60000);
  }
  function select(caseId,workflow) {
    const token = key(caseId,workflow);
    if(scope===token) return;
    clearTimeout(timer);
    currentRequest?.abort();
    currentRequest = null;
    pending = null;
    scope=token;
  }
  function refresh() {
    if (scope && active()) document.dispatchEvent(new CustomEvent('stella-case-records'));
  }
  // The same original-material viewer works before and after a record is saved.
  // Keep task references out of frame URLs, HTML and the browser history.
  const viewers = new WeakMap();
  let template;
  async function materialInfo(ref,material,signal) {
    const response=await request(ref,'case-record',{...ref,material},signal);
    template ||= fetch('/static/case-workflow-preview.html').then(async result=>{
      if (!result.ok) throw Error('原件预览暂不可用。');
      const html=await result.text();
      if (!html.includes('__PAGE_CONFIG__')) throw Error('原件预览暂不可用。');
      return html.replace(/__TEXT_(SUMMARY|LOCATION|SECTIONS)__/g,'');
    }).catch(error=>{template=null;throw error;});
    return {...await response.json(),viewer:await template};
  }
  function showMaterial(frame,ref,material,info,page,quote_id) {
    const config={selected:true,count:info.pages,page:Number(page)||1,citation:!!quote_id};
    const previous=viewers.get(frame);
    if (frame.srcdoc && previous?.ref===ref && previous.material===material && previous.page===config.page && previous.quote_id===quote_id) return;
    viewers.set(frame,{ref,material,quote_id,page:config.page});
    frame.srcdoc=info.viewer.replace('__PAGE_CONFIG__',JSON.stringify(config));
  }
  function materialPage(frame,page,locate,signal) {
    const {ref,material,quote_id}=viewers.get(frame);
    return request(ref,'case-record',{...ref,material,quote_id,page,locate},signal);
  }
  window.StellaCaseTaskResults = {select,list,peek,read,merge,commit,generate,download,navigate,refresh,order,materialInfo,showMaterial,materialPage};
  if (!document.getElementById('work')) return;
  if (parent===window && sessionStorage.getItem('stella-open-record')) {
    try { window.StellaPendingCaseRecord=JSON.parse(sessionStorage.getItem('stella-open-record')); }
    catch { /* Ignore invalid navigation state from a previous session. */ }
    sessionStorage.removeItem('stella-open-record');
  }
  const activate = ()=>{if (parent.StellaPendingCaseRecord?.key===scope) refresh();};
  parent.addEventListener('apex:open-case-record',activate);
  window.ApexLifecycle?.onChange(visible=>visible ? refresh() : clearTimeout(timer));
  window.addEventListener('pagehide',()=>{
    clearTimeout(timer);
    parent.removeEventListener('apex:open-case-record',activate);
  });
  if (window.BroadcastChannel) {
    const channel = new BroadcastChannel('apex:case-task-refresh');
    channel.onmessage = refresh;
  }
})();
