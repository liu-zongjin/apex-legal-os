// One local settings sheet for every task editor. Secrets never enter task drafts.
(() => {
  const wb=window.StellaWorkBuddy;
  if(!wb || !document.getElementById('wb-ima')) return;
  const book='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 6Q8 3 2 5v14q5-2 10 1 5-3 10-1V5q-6-2-10 1v14"/></svg>';
  const sheet=document.createElement('dialog');
  sheet.id='ima-settings';
  sheet.setAttribute('aria-labelledby','imas-title');
  sheet.innerHTML=`
    <header><span class="imas-logo">${book}</span>
      <div><h2 id="imas-title">腾讯 ima 知识库</h2><p>四个任务中心共用</p></div>
      <button id="imas-close" aria-label="关闭 ima 设置" autofocus><i class="apex-close-icon" aria-hidden="true"></i></button>
    </header>
    <div class="imas-segments" id="imas-tabs" role="group" aria-label="ima 设置">
      <button id="imas-connect-tab" aria-pressed="true">连接与授权</button>
      <button id="imas-pref-tab" aria-pressed="false">检索偏好</button>
    </div>
    <div class="imas-scroll">
      <div id="imas-connection">
        <section class="imas-card">
          <div class="imas-row imas-primary">
            <div><strong>ima 官方接口</strong><span class="imas-badge" id="imas-status">检测中</span><p id="imas-source">正在识别本机授权…</p></div>
            <button class="btn-secondary" id="imas-check">检查连接</button>
          </div>
          <div id="imas-controls" class="imas-actions" hidden>
            <a id="imas-authorize" target="_blank" rel="noopener noreferrer" href="https://ima.qq.com/agent-interface">管理授权 ↗</a>
            <button id="imas-auto">复用本机授权</button>
            <button id="imas-edit">填写凭证</button>
            <button id="imas-disconnect">断开直连</button>
          </div>
          <form id="imas-editor" autocomplete="off" hidden>
            <p>从 <a href="https://ima.qq.com/agent-interface" target="_blank" rel="noopener noreferrer">ima 官方授权页 ↗</a> 获取配对凭证。验证通过后仅保存在本机，供 Stella 使用。</p>
            <label>Client ID<input id="imas-client" type="text" autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="4096" placeholder="粘贴 Client ID"></label>
            <label>API Key<input id="imas-key" type="password" autocomplete="new-password" autocapitalize="off" spellcheck="false" maxlength="4096" placeholder="粘贴 API Key"></label>
            <p id="imas-replace-note"></p>
            <div class="imas-actions"><button type="button" id="imas-cancel">取消</button><button class="btn-primary" id="imas-save">验证并保存</button></div>
          </form>
          <section id="imas-ask" hidden><p id="imas-confirm-note"></p><div class="imas-actions">
            <button id="imas-back">取消</button><button class="btn-primary" id="imas-confirm">确认断开</button>
          </div></section>
        </section>
        <h3>可用服务</h3>
        <section class="imas-card imas-services">
          <div class="imas-row">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v12H9l-5 4ZM8 10h8m-8 3h5"/></svg>
            <div><strong>WorkBuddy 协助提问</strong><p id="imas-wb-note"></p></div><span id="imas-wb" class="imas-badge"></span>
          </div>
          <div class="imas-row">
            <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/></svg>
            <div><strong>Mac 阅读器辅助</strong><p id="imas-native-note"></p></div><span class="imas-badge" id="imas-native"></span>
          </div>
          <div class="imas-row">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m10 5 2 6 6 2-6 2-2 6-2-6-6-2 6-2Zm9-3v6m-3-3h6"/></svg>
            <div><strong>本机语义检索</strong><p id="imas-vector-note"></p></div><span id="imas-vector" class="imas-badge"></span>
          </div>
          <div class="imas-row">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4h4v16H4zm7 0h3v16h-3zm6 1 3-1 3 15-3 1z"/></svg>
            <div><strong>订阅知识库</strong><p id="imas-sub-note"></p></div><span id="imas-sub" class="imas-badge"></span>
          </div>
        </section>
        <p class="imas-footnote">检查连接仅读取知识库目录。不会发送问题、案件材料或检索订阅库内容。</p>
      </div>
      <div id="imas-prefs" hidden>
        <p id="imas-repair" hidden>本机偏好无法读取，已暂用默认选项。重新保存将替换原偏好和常用库列表。</p>
        <section class="imas-card">
          <div id="imas-options"></div>
          <div class="imas-row"><div><strong>语义检索</strong><p>用本机模型匹配库名和候选书名。</p></div>
            <button id="imas-semantic" class="settings-switch" role="switch" aria-checked="true" aria-label="默认使用语义检索"><span class="settings-switch-thumb"></span></button></div>
          <div class="imas-row"><div><strong>复用检索结果</strong><p>仅在本机内存短时保留。检索结果 15 分钟，原文页 5 分钟，可随时清除。</p></div>
            <button id="imas-cache" class="settings-switch" role="switch" aria-checked="true" aria-label="复用检索结果"><span class="settings-switch-thumb"></span></button></div>
        </section>
        <div class="imas-actions imas-footer"><button id="imas-clear">清除检索缓存</button><button class="btn-primary" id="imas-save-prefs">保存偏好</button></div>
      </div>
    </div>
    <div id="imas-message" role="status" aria-live="polite"></div>`;
  document.body.append(sheet);
  const get=id=>sheet.querySelector('#imas-'+id);
  for(const [key,label,choices] of [
    ['scope','默认查找范围',{all:'个人与共享',personal:'个人',shared:'共享',favorites:'常用'}],
    ['mode','默认提问方式',{ask:'问 ima',quick:'快速检索',precise:'精准检索',study:'深度研究'}],
    ['zoom','原文打开方式',{fit:'适应宽度',actual:'原图大小'}]
  ]) {
    const box=wb.node('div','','imas-option');
    const group=wb.node('div','','imas-segments');
    group.dataset.pref=key;
    group.setAttribute('role','group');
    group.setAttribute('aria-label',label);
    for(const [value,title] of Object.entries(choices)) {
      const option=wb.node('button',title);
      option.dataset.value=value;
      option.onclick=()=>{draft[key]=value;drawChoices();};
      group.append(option);
    }
    box.append(wb.node('strong',label),group);
    if(key==='scope') box.append(wb.node('p','在库名旁点星标设为常用。订阅库始终需要单独勾选。'));
    get('options').append(box);
  }
  for(const key of ['semantic','cache']) get(key).onclick=()=>{draft[key]=!draft[key];drawChoices();};
  let context, data, draft, change, pendingAction;
  function note(text='',error=false) {
    get('message').textContent=text;
    get('message').classList.toggle('imas-error',error);
  }
  function badge(id,text,on=false) {
    get(id).textContent=text;
    get(id).classList.toggle('imas-on',on);
  }
  function drawChoices(){
    for(const group of get('options').querySelectorAll('[data-pref]'))
      for(const item of group.children) item.setAttribute('aria-pressed',String(item.dataset.value===draft[group.dataset.pref]));
    for(const key of ['semantic','cache']) get(key).setAttribute('aria-checked',String(draft[key]));
    get('repair').hidden=!data.preferencesUnreadable;
    get('save-prefs').disabled=!data.preferencesUnreadable && !Object.keys(draft).some(k=>data.preferences[k]!==draft[k]);
  }
  function tab(prefs) {
    get('connect-tab').setAttribute('aria-pressed',String(!prefs));
    get('pref-tab').setAttribute('aria-pressed',String(prefs));
    get('connection').hidden=prefs; get('prefs').hidden=!prefs;
    sheet.querySelector('.imas-scroll').scrollTop=0;
    editor('');note();
  }
  function editor(name) {
    pendingAction=name;
    get('check').hidden=!!name;
    get('editor').hidden=name!=='save';
    get('ask').hidden=!['disconnect','auto'].includes(name);
    get('controls').hidden=!!name || !data;
    get('client').value=get('key').value='';
    if(name==='save') {
      get('replace-note').textContent=data.configured?'保存后，四个中心的原选材和临时原文关联将失效。':'';
      get('client').focus();
    }
    if(!get('ask').hidden) {
      const auto=name==='auto';
      get('confirm-note').textContent=(auto?'切回复用本机授权？':'断开四个任务中心与 ima 官方接口的连接？')+
        (['stella','incomplete'].includes(data.source)?'将移除已保存的 Stella 专用凭证。':'')+'原选材和临时原文关联将失效。保留本机原配置和 WorkBuddy 授权。';
      get('confirm').textContent=auto?'确认切换':'确认断开';
      get('back').focus();
    }
  }
  function render() {
    sheet.dataset.ready="";
    const {source,verified,configured,nativeState,workbuddy,semanticAvailable,subscriptionPaused,preferences}=data;
    const info={local:'已复用本机 ima 配置',environment:'已复用本机环境变量',stella:'正在使用 Stella 专用凭证',
      incomplete:'凭证不完整或无法读取，可复用本机授权或重新填写。',missing:'首次使用，请前往 ima 授权并填写凭证。',disabled:'已停止直连。可重新使用本机已有授权。'};
    badge('status',verified?'已连接':configured?'待验证':source==='disabled'?'已断开':'待配置',verified);
    get('source').textContent=info[source]||'请检查本机授权。';
    get('check').textContent=configured?'重新检查':'重新检测';
    get('disconnect').hidden=!configured && source!=='incomplete';
    get('auto').hidden=!['stella','disabled','incomplete'].includes(source);
    get('edit').textContent=configured?'更换凭证':'填写凭证';
    get('authorize').textContent=configured?'管理授权 ↗':'前往 ima 授权 ↗';
    get('authorize').classList.toggle('btn-primary',!configured && source!=='disabled');
    get('auto').classList.toggle('btn-primary',source==='disabled');
    for(const id of ['disconnect','edit','auto']) get(id).disabled=context.locked;
    badge('wb',workbuddy?'已配置':'未连接',workbuddy);
    get('wb-note').textContent=workbuddy?'已连接 Stella。ima 授权由 WorkBuddy 在提问时确认。':'连接 WorkBuddy 后，可在选定资料中提问。';
    badge('native',({ready:'可使用',permission:'待授权',missing:'未安装',unsupported:'仅 Mac'})[nativeState]||'未启用',nativeState==='ready');
    get('native-note').textContent=({ready:'预填问题、回读回答。',permission:'请在 macOS 辅助功能中检查 Stella 的权限。',missing:'安装 ima 客户端后可预填和回读。',unsupported:'不影响官方接口和 WorkBuddy 检索。'})[nativeState]||'仅在使用阅读器时需要。';
    badge('vector',!preferences.semantic?'已关闭':semanticAvailable?'已启用':'关键词模式',preferences.semantic&&semanticAvailable);
    get('vector-note').textContent=semanticAvailable?'复用 Stella 首页的中文向量模型。':'本机模型未就绪，查书时使用关键词。';
    badge('sub',subscriptionPaused?'今日暂停':'按需检索');
    get('sub-note').textContent=subscriptionPaused?'次数已达上限，明天可再试。个人和共享库不受影响。':'只查勾选的订阅库，达到上限后当天暂停。';
    get('controls').hidden=false;
    get('pref-tab').disabled=false;
    draft={...preferences};drawChoices();
  }
  async function request(op,body={}) {
    const ctx=context;
    const response=await fetch('/api/ima/'+op,{method:'POST',cache:'no-store',signal:ctx.controller.signal,
      headers:{'Content-Type':'application/json','X-Stella-Tasks':'1','X-Stella-Agent':ctx.agent},
      body:JSON.stringify({...body,session:ctx.session})});
    const result=await response.json().catch(()=>null);
    if(ctx!==context || ctx.controller.signal.aborted) throw new Error('已关闭 ima 设置。');
    if(!response.ok || !result) throw Object.assign(new Error(result?.detail||'请检查本机服务连接。'),{code:result?.code,status:response.status});
    return result;
  }
  async function run(label,fn,write=false) {
    const ctx=context;
    if(!ctx || ctx.busy) return;
    ctx.busy=true;ctx.saving=write;
    sheet.setAttribute('aria-busy','true');
    get('close').disabled=write;
    sheet.querySelector('.imas-scroll').inert=get('tabs').inert=true;
    note(label);
    try {await fn();}
    catch(e) {
      if(ctx!==context) return;
      if(get('status').textContent==='验证中') badge('status','待验证');
      if(!data) {badge('status','暂不可用');get('source').textContent='请先确认当前任务中心已连接。';}
      if(e.code==='auth' && pendingAction!=='save' && pendingAction!=='auto') {
        badge('status','授权失效');get('source').textContent='请更新凭证或重新授权。';
      }
      note(e.status===403 && !e.code?'请先在连接管理中启用当前任务中心。':e.message||'请检查本机服务。',true);
    } finally {
      if(ctx===context) {
        ctx.busy=ctx.saving=false;
        get('close').disabled=false;
        sheet.querySelector('.imas-scroll').inert=get('tabs').inert=false;
        sheet.removeAttribute('aria-busy');
      }
    }
  }
  async function inspect(force=false) {
    const start=await request('status');
    context.session=start.session;
    data=await request('settings');
    if(context.original && data.session!==context.original) change.auth=true;
    render();
    if(data.configured && (force || !data.verified)) {
      note('正在验证知识库访问权限…');
      data.verified=false;
      badge('status','验证中');
      data=await request('check');
      render();
    }
    note(context.locked?'检索任务进行中，结束后可更换或断开授权。':data.preferencesUnreadable?'本机偏好无法读取，请在「检索偏好」中重新保存。':'');
  }
  function configure(action) {
    if(context.locked) return;
    run(action==='disconnect'?'正在断开…':'正在验证授权…',async()=>{
      const fields={action};
      if(action==='save') {
        fields.client_id=get('client').value.trim();
        fields.api_key=get('key').value.trim();
        if(!fields.client_id || !fields.api_key) throw Error('请填写完整的 Client ID 和 API Key。');
      }
      data=await request('configure',fields);
      context.session=data.session;
      change.auth=true;editor('');render();
      if(action!=='disconnect' && !data.verified) {
        note('已验证凭证，但无法从系统读取。请检查本机凭据存储，或复用本机授权。',true);
        return;
      }
      note(action==='disconnect'?'已断开官方接口，WorkBuddy 授权保持不变。':'验证通过，四个任务中心均可使用。');
    },true);
  }
  function close() {
    if(!context || context.saving) return;
    const ctx=context;
    context=null;
    ctx.controller.abort();
    editor('');sheet.close();
    if(data) ctx.onChange?.(data,change);
    data=draft=change=null;
    ctx.from?.focus({preventScroll:true});
  }
  function open({agent,session,locked=false,onChange}){
    if(context) return;
    context={agent,original:session,locked,onChange,controller:new AbortController(),from:document.activeElement};
    change={};delete sheet.dataset.ready;
    sheet.removeAttribute('aria-busy');
    tab(false);get('pref-tab').disabled=true;
    get('close').disabled=false;get('check').textContent='检查连接';
    badge('status','检测中');get('source').textContent='正在识别本机授权…';
    sheet.showModal();
    run('正在检查本机连接…',()=>inspect());
  }
  get('connect-tab').onclick=()=>tab(false);
  get('pref-tab').onclick=()=>tab(true);
  get('check').onclick=()=>run('正在检查连接…',()=>inspect(true));
  get('edit').onclick=()=>{note();editor('save');};
  get('cancel').onclick=get('back').onclick=()=>{editor('');note();};
  get('disconnect').onclick=()=>editor('disconnect');
  get('auto').onclick=()=>data.source==='disabled'?configure('auto'):editor('auto');
  get('confirm').onclick=()=>configure(pendingAction);
  get('editor').onsubmit=e=>{e.preventDefault();configure('save');};
  get('clear').onclick=()=>run('正在清除…',async()=>{
    await request('clear-cache');change.clear=true;note('已清除检索缓存，当前回答和选材保留。');
  },true);
  get('save-prefs').onclick=()=>run('正在保存…',async()=>{
    const updated=await request('preferences',{preferences:draft});
    data.preferences=updated.preferences;
    data.preferencesUnreadable=false;
    if(!draft.cache) change.clear=true;
    change.preferences=true;render();note('已保存，四个任务中心共用。');
  },true);
  get('close').onclick=close;
  sheet.oncancel=e=>{e.preventDefault();close();};
  sheet.addEventListener('keydown',e=>e.stopPropagation());
  wb.imaSettings={open};
  for(const section of document.querySelectorAll('.wb-connection')) {
    const button=wb.node('button','','ima-settings-card');
    button.type='button';
    button.setAttribute('aria-haspopup','dialog');
    button.innerHTML='<span class="imas-logo">'+book+'</span><span><strong>腾讯 ima 知识库</strong><small>四个任务中心共用授权和检索偏好</small></span><span>管理连接 <i></i></span>';
    button.onclick=()=>open({agent:document.body.dataset.agent,onChange:(_,changes)=>wb.ima.settingsChanged(changes)});
    section.querySelector(':scope > .workbuddy-actions').after(button);
  }
})();
