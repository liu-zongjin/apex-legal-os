// Local task preferences live in the same store as the composer. Grants and samples
// are read from their own agent's local service, never copied into these preferences.
(() => {
  const center = window.StellaTaskCenter;
  const root = document.getElementById('task-center-settings');
  if (!root || !center) return;
  const card = document.getElementById('workbuddy-card');
  const scroller = root.closest('.settings-modal-body');
  const sections = {
    display:['入口与连接','显示图标 顶栏 默认智能体 WorkBuddy Codex Kimi DeepSeek Harness 权限'],
    pins:['工作区','左侧快捷入口 排序 常用卡片'],
    tasks:['任务偏好','会话保存期限 执行模式 隔离 原生 推荐 提示 起草方式'],
    models:['默认模型','思考强度 快捷操作模型'],
    commands:['常用指令','我的指令 编辑 排序'],
    documents:['文书范本','所有 AI 共用一套范本 共享 写作技能 Word 范本 统一版式 起诉状 答辩状 仲裁申请书 证据清单']
  };
  // Index the controls, never a user's saved text or filenames.
  for (const [id,[name,keywords]] of Object.entries(sections)) {
    const item = document.createElement('span');
    item.hidden = true;
    item.dataset.taskSection = id;
    item.dataset.settingsSearch = 'AI 扩展任务中心 · '+name;
    item.textContent = keywords;
    card.after(item);
  }
  const node = (tag, text='', cls='') => {
    const el = document.createElement(tag);
    if (text) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  function box(cls,...children) {
    const el=node('div','',cls);
    el.append(...children);
    return el;
  }
  const row = (...children) => box('tcp-row',...children);
  const note = text => node('p',text,'tcp-note');
  const copy = (title,hint) => box('tcp-copy',node('strong',title),...(hint?[node('small',hint)]:[]));
  function button(label,fn,cls='tcp-button') {
    const b=node('button',label,cls);
    b.type='button';
    b.onclick=fn;
    return b;
  }
  function toggle(label,checked,change) {
    const b=button('',()=>{
      const value=b.getAttribute('aria-checked')!=='true';
      if(change(value)!==false) b.setAttribute('aria-checked',String(value));
    },'settings-switch');
    b.setAttribute('aria-label',label);
    b.setAttribute('role','switch');
    b.setAttribute('aria-checked',String(checked));
    b.append(node('span','','settings-switch-thumb'));
    return b;
  }
  function select(label,choices,value,change) {
    const el=node('select','','tcp-select');
    el.setAttribute('aria-label',label);
    for (const [id,name] of choices) el.add(new Option(name,id));
    el.value=value;
    el.onchange=()=>{
      if(change(el.value)===false) el.value=value;
      else value=el.value;
    };
    return el;
  }
  function mark(id) {
    const image=node('img');
    image.src=center.agents[id].icon;
    image.alt='';
    image.dataset.logo=id;
    return box('ai-marks',image);
  }
  // A single stroke weight keeps navigation and settings rows legible at small sizes.
  const paths={
    back:'M14.5 5 7.5 12l7 7',
    launch:'M8 16 18 6M8 6h10v10',
    display:'M5 4h4a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1Zm10 0h4a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1h-4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1ZM5 14h4a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-4a1 1 0 0 1 1-1Zm9 3h6m-3-3v6',
    pins:'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Zm4 0v16M5.8 8h.4m-.4 4h.4',
    tasks:'M3 7h3m5 0h10M3 17h10m5 0h3M11 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Zm7 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Z',
    models:'m12 2 9 5-9 5-9-5 9-5ZM3 12l9 5 9-5M3 17l9 5 9-5',
    commands:'M9 9H6a3 3 0 1 1 3-3v12a3 3 0 1 1-3-3h12a3 3 0 1 1-3 3V6a3 3 0 1 1 3 3H9Z',
    documents:'M7 2.5h7l5 5v12a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-15a2 2 0 0 1 2-2ZM14 3v5h5M9 12h6m-6 4h4',
    share:'M8 9h5a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h3Zm1-3V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-1M6.5 15h5M9 12.5v5',
    add:'M5 12h14M12 5v14',
    edit:'M14 6l4 4M4 20l4.7-1L20 7.7a2.2 2.2 0 0 0 0-3.1l-.6-.6a2.2 2.2 0 0 0-3.1 0L5 15.3 4 20Z',
    start:'m5 4 15 7.5-7.2 1.3L11 20 5 4Z',
    bar:'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM3 10h18M6 7h.3m2.7 0h.3',
    time:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v5l3.5 2',
    mode:'M12 2.5 20 6v5c0 4-2.8 8.2-8 10.5C6.8 19.2 4 15 4 11V6l8-3.5Zm-3.5 9.2 2.5 2.5 4.8-5',
    hint:'M12 17v-5m0-4v-.2M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0Z',
    suggest:'M10 4q0 9-8 9 8 0 8 9 0-9 8-9-8 0-8-9ZM18 2v6m-3-3h6',
    restore:'M4 10a8.5 8.5 0 1 1 .5 6M4 4v6h6',
    upload:'M12 15V3m-5 5 5-5 5 5M4 14v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4'
  };
  function icon(id) {
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 24 24');
    svg.setAttribute('aria-hidden','true');
    svg.classList.add('tcp-icon');
    const path=document.createElementNS(svg.namespaceURI,'path');
    path.setAttribute('d',paths[id]);
    svg.append(path);
    return svg;
  }
  const badge=id=>box('tcp-badge',icon(id));
  const ui={node,box,row,note,copy,button,toggle,select,icon,badge};
  const agentOptions = () => center.display.visible.map(id=>[id,center.agents[id].name]);
  const status=node('p','','tcp-note');
  status.setAttribute('role','status');
  let agent, section, cleanup, content, toolbar, nav;
  function inform(text,error=false) {
    status.textContent=text;
    status.classList.toggle('tcp-error',error);
  }
  function persist(write) {
    try { write(); }
    catch { inform('保存失败，请检查本机存储空间和浏览器权限。',true); return false; }
    inform('已保存');
    return true;
  }
  function read(field,fallback) {
    try { return JSON.parse(localStorage.getItem('stella.tasks.'+agent+'.'+field)) ?? fallback; }
    catch { return fallback; }
  }
  const save = (field,value)=>persist(()=>localStorage.setItem('stella.tasks.'+agent+'.'+field,JSON.stringify(value)));
  function connect(id, quick = false) {
    const tasks=document.querySelector('iframe.workbuddy-frame')?.contentWindow.StellaWorkBuddy?.tasks;
    if (tasks?.hasDraft() || tasks?.busy()) {
      inform('任务中心有未完成的操作，请先在原窗口处理，再管理连接。',true);
      return;
    }
    openWorkbuddyFromSettings();
    const frame=document.querySelector('iframe.workbuddy-frame');
    if (!frame) return;
    frame.dataset.configureAgent=id;
    frame.connectCodex=quick;
    frame.contentWindow.dispatchEvent(new Event('apex:configure-agent'));
  }
  function display() {
    const {visible,start,custom,toolbar:show}=center.display;
    const change = data=>persist(()=>center.setDisplay(data));
    function choose(ids) {
      if (!ids.length) { inform('至少保留一个智能体。也可以单独隐藏顶栏按钮。',true); return false; }
      return change({custom:true,visible:ids,start:ids.includes(start)?start:''});
    }
    const group=box('tcp-card tcp-connections');
    for (const [id,{name}] of Object.entries(center.agents)) {
      const shown=visible.includes(id);
      const only=button('只显示此项',()=>choose([id]),'tcp-link');
      only.setAttribute('aria-label','只显示 '+name);
      only.hidden=shown&&visible.length===1;
      const enabled=toggle('显示 '+name,shown,on=>choose(Object.keys(center.agents).filter(k=>k===id?on:visible.includes(k))));
      enabled.dataset.showAgent=id;
      const quick=id==='codex' && !center[id] && center.codexQuickConnect;
      const setup=button(center[id]?'管理权限':quick?'一键连接':'去连接',()=>connect(id,quick));
      setup.hidden=!shown;
      setup.setAttribute('aria-label',name+' · '+setup.textContent);
      const info=copy(name,!center.checked?'待检查':center[id]?'已连接':quick?'首次连接不开放资料':'未连接');
      info.classList.toggle('tcp-connected',!!center[id]);
      const item=row(mark(id),info,box('tcp-agent-actions',only,setup),enabled);
      item.classList.toggle('tcp-inactive',!shown);
      group.append(item);
    }
    const automatic=button('恢复自动显示',()=>change({custom:false}),'tcp-link');
    automatic.prepend(icon('restore'));
    automatic.disabled=!custom;
    const head=row(copy('显示在任务中心','隐藏入口会保留授权、进行中的任务和历史记录。'),automatic);
    const first=select('默认打开',[['','上次使用的 AI'],...agentOptions()],start,id=>change({start:id}));
    const controls=box('tcp-card',
      row(badge('start'),copy('默认打开','下次打开新任务中心时生效。'),first),
      row(badge('bar'),copy('在顶部标签栏显示按钮',custom?'图标按上方选择显示。':'图标跟随已连接的 AI，未连接时显示全部。'),
        toggle('在顶部标签栏显示按钮',show,toolbar=>change({toolbar}))));
    content.replaceChildren(box('tcp-section',head,group),controls);
  }
  function tasks() {
    const periods=[['always','长期保留'],['30','本机 30 天'],['7','本机 7 天'],['','临时使用']];
    const keep=read('keep','always');
    const group=box('tcp-card',
      row(badge('time'),copy('新任务保存期限','只影响之后发送的任务。材料调阅最长 '+(agent==='workbuddy'?'30 分钟':'2 小时')+'，不会随会话延长。'),
        select('新任务保存期限',periods,periods.some(([id])=>id===keep)?keep:'always',v=>save('keep',v))));
    if (['codex','harness'].includes(agent)) group.append(row(badge('mode'),copy('默认执行模式','隔离模式只用本次授权的工具。原生模式可读取任务目录外的文件。完全访问仍需逐次确认。'),
      select('默认执行模式',[['native','原生模式'],['isolated','隔离模式']],read('mode','native'),v=>save('mode',v))));
    group.append(row(badge('edit'),copy('文书起草方式','打开新的起草任务时采用，起草前仍可调整。'),
      select('文书起草方式',[['draft','直接起草'],['plan','先审阅方案']],read('draftMode','draft'),v=>save('draftMode',v))));
    const tips=box('tcp-card',
      row(badge('suggest'),copy('快捷操作建议','根据输入和附件名称在本机推荐操作或建议切换智能体。'),
        toggle('快捷操作建议',read('suggest',true),v=>save('suggest',v))),
      row(badge('hint'),copy('显示入门提示','在任务输入区显示连接与保存提示。'),
        toggle('显示入门提示',!read('introduced',false),v=>save('introduced',!v))));
    content.append(group,tips,row(copy('已保存的 AI 会话','在储存管理中查看占用空间、预览并按条件清理。'),
      button('储存管理',()=>selectSettingsSection('storage'),'tcp-link')));
  }
  function commands() {
    const saved=read('templates',[]);
    const list=box('tcp-card tcp-instructions');
    list.dataset.reorderList='';
    const edit=box('tcp-card tcp-command');
    edit.hidden=true;
    const feedback=note('');
    feedback.setAttribute('role','status');
    function commit(next,focus) {
      if (JSON.stringify(read('templates',[]))!==JSON.stringify(saved)) {
        inform('指令已在其他窗口更新，请重新打开后再编辑。',true);
        return;
      }
      if (!save('templates',next)) return;
      commands();
      if (focus!==undefined) content.querySelectorAll('.apex-reorder-grip')[focus]?.focus();
    }
    function form(trigger,item) {
      inform('');
      function cancel() {
        edit.hidden=true;
        header.hidden=list.hidden=false;
        trigger.focus();
      }
      const name=node('input','','form-input'), text=node('textarea','','form-input');
      name.placeholder='指令名称';
      name.setAttribute('aria-label',name.placeholder);
      name.maxLength=36;
      name.value=item?.name||'';
      text.rows=4;
      text.placeholder='填写可重复使用的任务要求';
      text.setAttribute('aria-label','指令内容');
      text.value=item?.draft.text||'';
      const submit=button('保存指令',()=>{
        const title=name.value.trim(), value=text.value.trim();
        if (!title||!value) return feedback.textContent='请填写名称和任务要求。';
        if (saved.some(v=>v!==item&&v.name===title)) return feedback.textContent='已有同名指令，请更换名称。';
        const update={name:title,draft:{...(item?.draft||{kind:'custom',layout:'auto'}),text:value}};
        commit(item?saved.map(v=>v===item?update:v):[update,...saved]);
      },'tcp-primary');
      feedback.textContent='';
      edit.replaceChildren(node('strong',item?'编辑指令':'新增指令'),name,text,
        note(item?'保留原指令的任务类型、模型和版式等设置。':'保存为自定义任务。请勿填写案件隐私或密钥。'),
        row(feedback,button('取消',cancel),submit));
      header.hidden=list.hidden=true;
      edit.hidden=false;
      name.focus();
    }
    for (const item of saved) {
      const grip=button('',null,'apex-reorder-grip');
      grip.setAttribute('aria-label','移动'+item.name+'，可用上下方向键排序');
      const line=row(grip,copy(item.name,item.draft.text.slice(0,70)),button('编辑',event=>form(event.currentTarget,item)),
        button('移除',()=>{
          inform('');
          line.replaceChildren(copy('移除「'+item.name+'」？','只删除本机指令，已发出的任务不受影响。'),
            button('取消',commands),button('确认移除',()=>commit(saved.filter(v=>v!==item)),'tcp-button tcp-error'));
        },'tcp-link'));
      list.append(line);
    }
    list.addEventListener('apex:reorder',({detail:{from,to}})=>{
      const next=saved.slice();
      next.splice(to,0,next.splice(from,1)[0]);
      commit(next,to);
    });
    const add=button('新增指令',()=>form(add),'tcp-primary');
    add.prepend(icon('add'));
    add.disabled=saved.length>=30;
    if (!saved.length) list.append(box('tcp-empty',badge('commands'),copy('还没有常用指令','在这里新增，或在任务中心用「我的指令」保存当前任务的设置。')));
    const header=row(copy('我的指令 · '+saved.length+' / 30','拖动排序。选用指令只会预填任务，由你确认发送。'),add);
    content.replaceChildren(box('tcp-section',header,edit,list));
  }
  function show(next,focus=false) {
    cleanup?.();
    cleanup=null;
    if (next==='documents' && section!==next && !center[agent] && center.connected.length)
      agent=center.connected[0];
    section=next;
    const active=Object.keys(sections).indexOf(next);
    nav.style.setProperty('--section',active);
    nav.style.setProperty('--col',active%3);
    nav.style.setProperty('--row',Math.floor(active/3));
    for (const tab of nav.children) tab.setAttribute('aria-pressed',String(tab.dataset.id===next));
    toolbar.replaceChildren();
    toolbar.hidden=section==='display';
    if (!toolbar.hidden) for (const [id,label] of agentOptions()) {
      const b=button(label,()=>{
        if (agent===id) return;
        agent=id;
        show(section);
        toolbar.querySelector('[aria-pressed=true]').focus({preventScroll:true});
      });
      b.prepend(mark(id));
      b.setAttribute('aria-pressed',String(agent===id));
      toolbar.append(b);
    }
    inform('');
    // Detached sections must never draw an earlier agent's response in the new panel.
    const body=box('tcp-body');
    content.replaceWith(body);
    content=body;
    if (section==='display') display();
    if (section==='tasks') tasks();
    if (section==='commands') commands();
    if (section==='pins') cleanup=window.StellaTaskPinSettings.mount(content,agent);
    if (section==='models') cleanup=window.StellaTaskModelSettings.mount(content,agent);
    if (section==='documents') cleanup=window.StellaTaskPleadingSettings.mount(content,agent,ui,()=>connect(agent),toolbar);
    if (scroller) scroller.scrollTop=0;
    if (focus) nav.querySelector('[aria-pressed=true]').focus({preventScroll:true});
  }
  function close() {
    if (root.hidden) return;
    cleanup?.();
    cleanup=null;
    root.hidden=true;
    root.replaceChildren();
    scroller?.classList.remove('tcp-open');
  }
  function open(id='display') {
    agent=center.preferred();
    const back=button('',()=>{close();card.focus();},'tcp-back');
    back.title='返回 AI 与扩展功能';
    back.setAttribute('aria-label',back.title);
    back.append(icon('back'));
    const title=node('h2','AI 扩展任务中心');
    title.id='tcp-title';
    nav=box('tcp-tabs');
    nav.setAttribute('role','group');
    nav.setAttribute('aria-label','任务中心设置分类');
    for(const [key,[label]] of Object.entries(sections)) {
      const b=button(label,()=>{if (key!==section) show(key,true);});
      b.prepend(icon(key));
      b.dataset.id=key;
      nav.append(b);
    }
    toolbar=box('tcp-agents');
    toolbar.setAttribute('role','group');
    toolbar.setAttribute('aria-label','设置适用的智能体');
    content=box('tcp-body');
    const launch=button('打开任务中心',()=>{
      if (document.querySelector('iframe.workbuddy-frame')?.contentWindow.StellaWorkBuddy?.tasks?.hasDraft()) {
        closeSettingsModal();
        openWorkbuddyTaskCenter();
      } else openWorkbuddyFromSettings();
    },'tcp-launch');
    launch.title=launch.textContent;
    launch.append(icon('launch'));
    root.replaceChildren(box('tcp-header',back,title,status,launch),box('tcp-navigation',nav),toolbar,content);
    root.hidden=false;
    scroller?.classList.add('tcp-open');
    show(id,true);
    if (!center.checked) center.refresh().then(()=>{if (!root.hidden&&section==='display') display();});
  }
  window.addEventListener('apex:task-display',()=>{
    if (root.hidden) return;
    if (!center.display.visible.includes(agent)) agent=center.preferred();
    if (section==='display') {
      const focus=document.activeElement?.getAttribute('aria-label');
      display();
      Array.from(content.querySelectorAll('[aria-label]')).find(b=>b.getAttribute('aria-label')===focus&&!b.hidden)?.focus({preventScroll:true});
    } else show(section);
  });
  window.StellaTaskSettings={open,close};
})();
