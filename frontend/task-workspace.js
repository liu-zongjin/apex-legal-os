// Local task preferences, saved answers and explicit desktop handoffs.
(() => {
  const wb = window.StellaWorkBuddy;
  const get = id => document.getElementById('wb-' + id);
  if (!wb || !get('journal')) return;
  const {node} = wb;
  const table = get('journal'), sheet = get('draft-panel');
  const periods = {'':'临时使用','7':'本机 7 天','30':'本机 30 天',always:'长期保留'};
  const api = (...args) => wb.tasks.api(...args);
  const ctrl = () => node('div','','wb-compose-tools');
  const agent = () => document.body.dataset.agent || 'workbuddy';
  const key = field => 'stella.tasks.' + agent() + '.' + field;
  function read(k,fallback) {
    try { return JSON.parse(localStorage.getItem(key(k))) ?? fallback; }
    catch { return fallback; }
  }
  function write(k,value) {
    try { localStorage.setItem(key(k),JSON.stringify(value)); return true; }
    catch { window.showToast('无法保存本机偏好，请检查存储空间。','error'); return false; }
  }
  function button(text,run,cls='wb-tool') {
    const b = node('button',text,cls);
    b.onclick = async () => {
      if (b.disabled) return;
      b.disabled=true;
      try { await run(b); }
      catch(error) { window.showToast(error.message || '操作未完成，请重试。','error'); }
      finally { b.disabled=false; }
    };
    return b;
  }
  function reviewAction(trigger,warning,label,run) {
    const row=trigger.parentElement, original=Array.from(row.children);
    const group=ctrl();
    group.setAttribute('role','group');
    group.setAttribute('aria-label',warning);
    const cancel=button('取消',()=>{
      row.replaceChildren(...original);
      trigger.focus();
    });
    const confirm=button(label,async ()=>{
      cancel.disabled=true;
      try { await run(); }
      finally { cancel.disabled=false; }
    });
    group.append(node('small',warning),cancel,confirm);
    group.onkeydown=e=>{
      if(e.key==='Escape' && !e.isComposing) {e.stopPropagation();cancel.click();}
    };
    row.replaceChildren(group);
    cancel.focus();
  }
  function field(label,limit=160) {
    const input=node('input','','form-input');
    input.type='text'; input.autocomplete='off'; input.maxLength=limit;
    input.placeholder=label; input.setAttribute('aria-label',label);
    return input;
  }
  function selectBar(row,items,selected,onChange) {
    row.replaceChildren();
    for (const [id,text] of items) {
      const b=button(text,()=>{
        for (const sibling of row.children) sibling.setAttribute('aria-pressed',String(sibling===b));
        return onChange(id);
      });
      b.setAttribute('aria-pressed',String(id===selected)); row.append(b);
    }
  }
  const privateOnce=new Set();
  function retention() {
    if(privateOnce.has(agent())) return '';
    const value=read('keep','always');
    return Object.hasOwn(periods,value) ? value : 'always';
  }
  function paintRetention() {
    get('period').textContent=privateOnce.has(agent())?'仅本次临时':periods[retention()];
  }
  function sent(recipient) {
    privateOnce.delete(recipient);
    if(agent()===recipient) paintRetention();
  }
  const sheetButtons = {retention:get('keep'), library:get('templates')};
  function closeSheet(restoreFocus=false) {
    const trigger = sheetButtons[sheet.dataset.name];
    trigger?.setAttribute('aria-expanded','false');
    if (restoreFocus) trigger?.focus({preventScroll:true});
    sheet.replaceChildren(); sheet.hidden=true; delete sheet.dataset.name; delete sheet.updateLayouts;
  }
  sheet.onkeydown = event => {
    if (event.key === 'Escape' && !event.isComposing) {
      event.stopPropagation();
      closeSheet(true);
    }
  };
  function panel(name,title) {
    const same=sheet.dataset.name===name && !sheet.hidden;
    closeSheet();
    if (same) return false;
    sheet.hidden=false; sheet.dataset.name=name;
    sheetButtons[name].setAttribute('aria-expanded','true');
    const head=node('div','','workbuddy-access-head');
    head.append(node('strong',title),button('收起',()=>closeSheet(true),'wb-link'));
    sheet.append(head);
    return true;
  }
  const retentionNote='保存在这台电脑上的内容包括任务要求、回答、材料名称及可用的对话，不保存原件。保存拆分任务时也会记录输出目录的位置。修改偏好只影响新任务。';
  const draftNote='对话保存不含文书文件和材料原件。存入案件或本机文稿的文件独立保留。';
  get('keep').onclick=()=>{
    if(!panel('retention','新任务如何保存？')) return;
    const row=ctrl();
    selectBar(row,['always','30','7',''].map(id=>[id,periods[id]]),read('keep','always'),value=>{
      if(write('keep',value)) {privateOnce.delete(agent()); paintRetention(); closeSheet(true);}
    });
    const life=agent()!=='workbuddy'?'材料调阅最长 2 小时，服务重启后结束。':'材料调阅最长 30 分钟，交回后结束。';
    const once=button(privateOnce.has(agent())?'取消本次临时使用':'仅本次临时使用',()=>{
      if(privateOnce.has(agent())) privateOnce.delete(agent()); else privateOnce.add(agent());
      paintRetention(); closeSheet(true);
    });
    sheet.append(once,node('small','仅本次临时使用不会保存对话，发送成功后恢复原偏好。操作回执仍会保留。'),node('strong','默认保存期限'));
    const drafting=get('compose').classList.contains('wb-drafting');
    sheet.append(row,node('p',(drafting?draftNote+'修改偏好只影响新任务。':retentionNote)+' '+life));
    row.querySelector('[aria-pressed=true]').focus();
  };
  function compose(draft) {
    if (!get('quick').hidden || document.body.dataset.agent) {
      wb.showPage('wb-quick-title');
      wb.tasks.prefill(draft);
    }
  }
  get('templates').onclick=async ()=>{
    if (!panel('library','我的常用指令')) return;
    const draft=wb.tasks.draft(), saved=read('templates',[]);
    for (const [i,item] of saved.entries()) {
      const row=ctrl();
      const title=button(item.name,()=>{
        if(JSON.stringify(read('templates',[]))!==JSON.stringify(saved)) {
          return window.showToast('常用指令已更新，请重新打开核对。','error');
        }
        closeSheet();
        compose(item.draft);
      });
      title.title=item.draft.text;
      row.append(title,node('small',item.draft.text.slice(0,48)),button('移除',b=>
        reviewAction(b,'将从本机移除常用指令「'+item.name+'」，无法恢复。已发出的任务不受影响。取消会保留这条指令。','确认移除',()=>{
          if(JSON.stringify(read('templates',[]))!==JSON.stringify(saved)) {
            closeSheet();
            return window.showToast('常用指令已更新，请重新打开核对。','error');
          }
          const copy=saved.filter(entry=>entry!==item);
          if(write('templates',copy)) {closeSheet();get('templates').click();}
        }),'wb-link'));
      sheet.append(row);
    }
    const label=field('指令名称，如「合同初审」',36);
    const contents=node('textarea','','form-input');
    contents.value=draft.text;contents.rows=3;contents.placeholder='填写可重复使用的任务要求';
    contents.setAttribute('aria-label','指令内容');
    const layouts=ctrl(), row=ctrl();
    function fill(custom=[]) {
      const options=[["auto","按文书类型匹配"],...ASK_WORD_LAYOUT_OPTIONS.map(t=>[t.id,askWordBuiltinNames[t.id]||t.title]),
        ...custom.map(t=>[t.id,t.name])];
      selectBar(layouts,options,draft.layout,id=>{draft.layout=id;});
    }
    fill();
    sheet.updateLayouts=value=>{draft.layout=value;fill(askWordCustomLayouts);};
    row.append(label,button('保存指令',()=>{
      if (!label.value.trim() || !contents.value.trim()) return window.showToast('请填写名称和任务要求。','error');
      const latest=read('templates',[]);
      if (latest.some(t=>t.name===label.value.trim())) return window.showToast('已有同名指令，请更换名称。','error');
      if (latest.length>=30) return window.showToast('最多保存 30 条指令，请先移除一条。','error');
      draft.text=contents.value.trim();
      if(write('templates',[{name:label.value.trim(),draft},...latest])) {
        wb.tasks.setLayout(draft.layout);
        closeSheet(); window.showToast('已保存到本机「我的指令」。','success');
      }
    }));
    const scope= wb.agentName(agent()) + ' · ' + (wb.action(draft.workflow || draft.kind)?.title || (draft.kind==='study'?'法律研究':'自定义任务'));
    sheet.append(node('p',scope+'。保存下方文字、模型、思考强度、检索设置及 Word 版式。案件、指定文章和附件需重新选择，请先移除文字中的敏感信息。'),
      contents,node('small','Word 默认版式'),layouts,row);
    (sheet.querySelector('.wb-tool') || contents).focus();
    try { const custom=await loadAskWordCustomLayouts(); if(layouts.isConnected) fill(custom); }
    catch { if(layouts.isConnected) layouts.append(node('small','暂时只能选择内置版式。')); }
  };

  const box=get('preview');
  let previewVersion=0, screenVersion=0;
  const speedButtons=get('speed').querySelectorAll('[data-preview]');
  function markPreview(kind) {
    box.hidden=!kind;
    box.dataset.kind=kind;
    wb.updateWorkspaceNav?.();
    speedButtons.forEach(b=>b.setAttribute('aria-expanded',String(b.dataset.preview===kind)));
  }
  function hidePreview() {
    ++previewVersion;
    get('quick').classList.remove('wb-reading');
    markPreview('');
    box.replaceChildren();
  }
  async function preview(kind,offset,{fromSpeed=false,focused=false}={}) {
    if(offset===undefined && !box.hidden && box.dataset.kind===kind) return hidePreview();
    offset ??= 0;
    if(!wb.check(wb.action(kind),get('speed'))) return;
    const turn=++previewVersion;
    const recent = kind === 'recent', deadlines = kind === 'deadlines';
    const title = wb.action(kind).title;
    function back() {
      hidePreview();
      const trigger = focused ? get('grid').querySelector('[data-wb-start="'+kind+'"]') :
        get('speed').querySelector('[data-preview="'+kind+'"]');
      if (trigger?.getClientRects().length) trigger.focus();
      else get('request').focus();
    }
    get('quick').classList.toggle('wb-reading',focused);
    markPreview(kind);
    const header=node('div','','workbuddy-access-head');
    const heading=node(focused ? 'h2':'strong',title + (focused ? '' : ' · 本机查看'),'wb-preview-kind');
    heading.prepend(wb.icon(kind));
    heading.tabIndex=-1;
    const close=button(focused?'返回快捷操作':'收起',back,focused?'wb-quick-back':'wb-link');
    if (focused) close.prepend(get('filing-back').querySelector('svg').cloneNode(true));
    header.append(heading,close);
    const body=node('div','','wb-preview-body');
    body.setAttribute('role','status');
    body.textContent='正在读取本机记录…';
    box.replaceChildren(header,body);
    if (focused) heading.focus({preventScroll:true});
    if (!fromSpeed) header.scrollIntoView({block:'nearest'});
    const pageAt = next=>preview(kind,next,{focused,fromSpeed});
    try {
      const data=await api('preview',{kind,offset});
      if(turn!==previewVersion) return;
      const hint = recent ? '按入库时间排列，每页 3 篇。勾选感兴趣的文章，可以一起总结。' :
        deadlines ? data.start+' 至 '+data.end+' · 仅显示已登记的保全、上诉和异议期限。' :
        '今天的开庭和未完成待办，按时间排列。';
      body.replaceChildren(node('small',hint));
      if(!data.items.length) body.append(node('p',offset ? '本页暂无更多记录。' :
        recent?'暂无收录文章。':deadlines?'这七天暂无已登记的期限。':'今天暂无已登记的安排。','wb-preview-empty'));
      const chosen=new Set(data.items.map(a=>a.article_id));
      for (const item of data.items) {
        const row=node('div','','wb-saved-row');
        const stamp=(item.recorded_at || item.record_date || '').replace('T',' ').slice(0,16);
        const label=recent?'':deadlines?item.category:item.kind==='todo'?'待办':'';
        row.append(node('span',stamp+(label?' · '+label:'')),node('strong',item.title || '未命名'));
        if (recent) {
          const check=button('已选',b=>{
            const id=item.article_id;
            if (chosen.has(id)) chosen.delete(id);
            else chosen.add(id);
            b.textContent=chosen.has(id)?'已选':'选取';
            b.setAttribute('aria-pressed',String(chosen.has(id)));
            analyze.disabled=!chosen.size;
            analyze.textContent='用 AI 总结所选文章（'+chosen.size+'）';
          });
          check.setAttribute('aria-pressed','true');
          check.setAttribute('aria-label','选取正文 · '+item.title);
          row.children[1].prepend(check);
        }
        if (item.case_title) row.children[1].append(node('small',item.case_title));
        const link=wb.activityLink(item.open_in_stella,item.title);
        if(link) row.append(link);
        body.append(row);
      }
      const bar=ctrl();
      if(offset) bar.append(button('上一页',()=>pageAt(Math.max(0,offset-(recent?3:12)))));
      if(data.next_offset!=null) bar.append(button('下一页',()=>pageAt(data.next_offset)));
      const analyze=button(recent?'用 AI 总结所选文章（'+chosen.size+'）':deadlines?'用 AI 核对期限':'用 AI 检查今天的冲突',()=>{
        hidePreview();
        compose({kind,articles:recent?data.items.filter(a=>chosen.has(a.article_id)):[],
          text:recent?'逐篇概括所选文章的要点，附上原文链接。':deadlines?
            '按日期核对未来七天（含今天）已登记的保全、上诉和异议期限，列出案件、提醒和链接。':
            '核对今日开庭和未完成待办，标出时间冲突，列出可用的空档。'});
      },focused?'btn-primary':'wb-tool');
      bar.append(node('small',data.items.length?'仅在本机查看。需要 AI 分析时，下一步再确认发送。':'仅在本机查看，未发送给 AI。'));
      if(data.items.length) bar.append(analyze);
      body.append(bar);
    } catch(error) {
      if(turn===previewVersion) body.replaceChildren(node('span',error.message),button('重试',()=>pageAt(offset)));
    }
  }
  speedButtons.forEach(b=>{
    b.setAttribute('aria-controls',box.id); b.setAttribute('aria-expanded','false');
    b.prepend(wb.icon(b.dataset.preview)); b.onclick=()=>preview(b.dataset.preview,undefined,{fromSpeed:true});
  });
  function pendingAction(task,owner=agent()) {
    if (task.state==='cancelled' || task.past || task.interrupted) return '';
    if (task.question) return task.question.plan ? '审阅方案' : '补充答复';
    if (task.goal?.paused) return '继续执行';
    if (task.state==='review') return '选择委托人并核对';
    if (!task.running && task.draft_status) {
      return ({待澄清:'补充信息',待审方案:'审核方案',尚有缺件:'核对缺件',保存失败:'检查保存'})[task.draft_status] || '';
    }
    return ({等待审批:'查看审批',待核对草稿:'核对立案草稿',未收到草稿:'查看并重试',等待回复:'补充答复'})[task.phase] ||
      (task.state==='waiting' && (task.agent || owner)==='workbuddy'?'查看发送状态':'');
  }
  function needsMe(task) {
    return !!pendingAction(task);
  }
  function attention(items) {
    const panel=get('attention');
    panel.hidden=!items.length;panel.replaceChildren();
    if (!items.length) return;
    panel.append(node('h3','待我处理 · '+items.length));
    for (const task of items) {
      const row=node('div','','wb-saved-row');
      row.append(node('span',task.created_at.slice(11,16)),node('strong',task.subject||task.title),
        button(pendingAction(task)+' ›',()=>wb.tasks.jump(task.id),'wb-link'));
      panel.append(row);
    }
  }

  function followup(tools,text,task) {
    const old=tools.querySelector('.wb-followup');
    if (old) return old.remove();
    const choices=ctrl();
    choices.classList.add('wb-followup');
    for(const [kind,name] of [['notes','整理为知识笔记'],['add_todo','提取待办'],['custom','继续修改']]) {
      choices.append(button(name,()=>{
        if (!wb.check(wb.action(kind),tools)) return;
        compose({kind,text:name+'，请依据附上的回答处理。',answer:text,caseId:task.case?.case_id,
          caseTitle:task.case?.title,layout:task.layout});
      }));
    }
    tools.append(choices);
  }
  function reuse(item) {
    if(item.interrupted && !item.drafting) return compose({kind:'custom',text:item.request});
    const workflow=item.drafting?'pleadings':item.workflow;
    compose({kind:workflow?'case_workflow':item.kind,workflow,paths:[],savedInstruction:!!workflow,text:item.request,layout:item.layout,
      sources:(item.sources || item.study?.sources || []).filter(k=>k!=='article'),
      modelChoice:item.modelChoice || (item.model ? {model:item.model,effort:item.effort} : null),settings:item.settings || item.study?.settings});
  }
  function toolDetails(title,...content) {
    const group=node('details','','wb-fold-tools');
    const summary=node('summary',title);
    summary.append(node('i','','wb-row-chevron'));
    group.append(summary,...content);
    group.ontoggle=()=>{
      if(group.open) group.scrollIntoView({block:'nearest'});
      group.closest('.cx-lines')?.onscroll?.();
    };
    group.onkeydown=event=>{
      if(event.key==='Escape' && group.open && !event.isComposing) {
        event.stopPropagation();
        group.open=false;
        summary.focus();
      }
    };
    return group;
  }
  function actions(out,task) {
    if(task.running || task.approval || task.question || task.draft_result?.review_key || task.state==='cancelled') { out.replaceChildren(); return; }
    const bar=ctrl(), opts=node('div','','wb-sheet');
    if(task.interrupted) {
      reuseConversation(bar,task);
      out.replaceChildren(bar);
      return;
    }
    opts.hidden=true;
    if (task.state==='done') {
      bar.append(button(task.saved_id?'更改保存期限':task.drafting?'保存对话':'保存结果',()=>{
        opts.hidden=false; opts.replaceChildren(node('p',task.drafting?draftNote:retentionNote+' 再次保存会更新这份成果。'));
        const choices=ctrl();
        for(const [keep,label] of Object.entries(periods)) if (keep) choices.append(button(label,()=>save(keep,false)));
        choices.append(button('长期保留并收藏',()=>save('always',true)),button('取消',()=>{opts.hidden=true;}));
        opts.append(choices);
      }));
      async function save(keep,star) {
        const version=screenVersion;
        const result=await api('save',{id:task.id,revision:task.revision,keep,star});
        if(version!==screenVersion || !out.isConnected) return;
        task.keep=keep;task.saved_id=result.id;task.saved_until=null;task.save_error=false;
        actions(out,task); void wb.tasks.refresh();
      }
    }
    if (!task.organizer_id && (task.request || task.kind!=='custom')) bar.append(button(task.drafting?'复用起草要求':'复用任务',()=>reuse(task)));
    if (agent()==='codex' && !task.organizer_id && !task.drafting && !task.interrupted && (task.request || task.result || task.chat?.length)) {
      bar.append(button('在 Codex 中继续',()=>handoff(opts,task)));
    }
    if(task.save_error) bar.append(node('small','未能保存，临时内容仍在，请重试。'));
    else if(task.saved_id) bar.append(node('small',(task.drafting?'对话已存本机':'已存本机')+' · '+
      (task.saved_until?'沿用原保存期限':periods[task.keep])));
    else if(task.state==='done') bar.append(node('small',(task.drafting?'临时对话':'临时结果')+' · 剩余约 '+Math.ceil(task.remaining/60)+' 分钟'));
    if(task.state==='done' && !task.workflow && task.saved_id && !task.save_error) {
      const group=toolDetails('对话管理',bar,opts);
      group.open=!!out.querySelector('.wb-fold-tools[open]');
      out.replaceChildren(group);
    } else out.replaceChildren(bar,opts);
  }

  const bridge=document.getElementById('cx-bridge');
  async function connection() {
    const version=screenVersion;
    bridge.hidden=false;
    bridge.replaceChildren(node('strong','Codex 客户端接续'));
    async function change(op) {
      const data=await api('desktop',{op});
      if (version!==screenVersion) return;
      bridge.replaceChildren(node('strong','Codex 客户端接续 · '+(data.enabled?'已开启':'未开启')),
        node('p','通过官方命令注册本机只读连接器 stella-history。与此电脑共用 Codex 配置的客户端可按交接编号领取内容、检索你逐条允许的成果。内容可能交给云端模型。'));
      if(data.enabled) {
        bridge.append(node('p','首次配置后请在 Codex 新开对话。关闭后立即停止读取并清除待领取的交接，已发送的内容仍在客户端。可在 Codex 设置中移除连接器。'),
          button('关闭读取并清除交接',()=>change('disable')));
      } else bridge.append(button('注册并开启只读连接',()=>change('enable')));
    }
    try {await change('status');} catch(error) { if(version===screenVersion) bridge.append(node('p',error.message)); }
  }
  async function handoff(out,task) {
    if(task.interrupted) return;
    const version=screenVersion;
    out.hidden=false;
    out.replaceChildren(node('strong','在 Codex 新对话中继续'));
    const choices=ctrl(), parts=new Map();
    const fields={request:['原任务',task.request],result:['交回结果',task.result],
      names:['材料清单',task.names?.join('\n')],chat:['本次对话',(task.chat||[]).filter(l=>['user','codex'].includes(l.who))
        .map(l=>(l.who==='user'?'我':'Codex')+' · '+l.text).join('\n\n')]};
    const preview=node('textarea','','form-input');
    preview.rows=5;preview.readOnly=true;preview.setAttribute('aria-label','交接内容预览');
    const selected=()=>[...parts.keys()].filter(k=>parts.get(k).getAttribute('aria-pressed')==='true');
    const update=()=>{preview.value=selected().map(k=>fields[k][0]+'\n'+fields[k][1]).join('\n\n');};
    for(const [k,[label,text]] of Object.entries(fields)) if(text) {
      const b=button(label,b=>{b.setAttribute('aria-pressed',String(b.getAttribute('aria-pressed')!=='true'));update();});
      b.setAttribute('aria-pressed',String(k==='request'||k==='result'||(k==='chat'&&!task.result)));
      parts.set(k,b);choices.append(b);
    }
    update();
    const bar=ctrl(), msg=node('p');
    out.replaceChildren(node('strong','在 Codex 新对话中继续'),node('p','核对下方内容后，在 Codex 中自行发送。另选附件将以整份临时副本提供，内容可能发往云端。新对话使用客户端权限，原任务与审批不转移。'),
      choices,preview,bar,msg);
    out.scrollIntoView({block:'nearest'});
    const {enabled}=await api('desktop',{op:'status'});
    if(version!==screenVersion || !out.isConnected || !out.contains(bar)) return;
    if (enabled) {
      const files=node('input'), names=node('small');
      files.type='file';files.multiple=true;files.hidden=true;files.accept='.pdf,.doc,.docx,.jpeg,.jpg,.png,.txt,.md,.csv';
      files.onchange=()=>{names.textContent=[...files.files].map(f=>f.name).join('、');};
      bar.append(files,button('另选附件',()=>files.click()),names,button('打开并准备交接',async b=>{
        if(!selected().length && !files.files.length) return void(msg.textContent='请先选择交接内容。');
        const data=new FormData();
        data.append('kind','handoff');
        data.append('text',JSON.stringify({id:task.id,revision:task.revision,archived:!!task.archived,parts:selected()}));
        for (const f of files.files) data.append('file',f,f.name);
        await api('',data);
        b.remove();files.value='';names.textContent='';
        msg.textContent='请在 Codex 中发送已预填的指令。交接内容最多保留 10 分钟，也会随原内容到期。';
      },'btn-primary'));
    } else {
      msg.textContent='未开启只读连接。可复制预览内容后手动粘贴，附件需在客户端另选。';
      bar.append(button('设置只读连接',()=>wb.showPage('cx-connect-title')));
    }
    bar.append(button('复制并打开空白对话',async ()=>{
      if (!preview.value) return;
      try {await navigator.clipboard.writeText(preview.value);}
      catch {preview.select(); msg.textContent='请先手动复制选中内容。';return;}
      if(version!==screenVersion) return;
      await api('desktop',{op:'open'});
      msg.textContent='已复制到系统剪贴板，请在新对话中粘贴并核对。';
    }),button('取消',()=>{out.hidden=true;out.replaceChildren();}));
  }

  function openConversation(id,source) {
    const toggle=source.closest('li')?.querySelector('.wb-record-toggle') || source;
    ++editRequest;
    historyOrigin={id,agent:agent(),offset,scroll:window.scrollY,anchor:toggle.dataset.id,record:toggle.dataset.record,fromQuick:!get('quick').hidden};
    return wb.tasks.jump(id,true);
  }
  function historyAnchor(target,origin) {
    return Array.from(target.querySelectorAll('.wb-record-toggle')).find(b=>b.dataset.id &&
      (b.dataset.id===origin.anchor || b.dataset.id===origin.id || (origin.record && b.dataset.record===origin.record)));
  }
  function historyBack(header,task) {
    if(historyOrigin?.id!==task.id || historyOrigin.agent!==agent() || header.querySelector('.wb-history-back')) return;
    const back=button('返回任务与历史',()=>{
      const origin=historyOrigin;
      if(origin?.id!==task.id || origin.agent!==agent()) return;
      get('detail').querySelector(':scope.wb-focus .wb-fullscreen')?.click();
      if(origin.fromQuick) return showAllTasks();
      restoring=origin;
      wb.showPage(history,false);
    },'wb-link wb-history-back');
    const close=header.lastChild;
    traceTools(task,header,header.parentElement);
    header.append(back,close);
  }
  function traceButton(task,out) {
    return button('操作明细',async b=>{
      if(!out.hidden) {
        out.hidden=true;out.replaceChildren();b.setAttribute('aria-expanded','false');return;
      }
      const {items}=await api('trace',{id:task.id,archived:!!task.archived});
      if(!b.isConnected) return;
      out.hidden=false;b.setAttribute('aria-expanded','true');
      if(!items.length) { out.replaceChildren(node('li','这项任务还没有可核对的操作记录。'));return; }
      const row=wb.activityRow(items[0],true);
      out.replaceChildren(row);
      row.querySelector('.wb-record-toggle').click();
      out.scrollIntoView({block:'nearest'});
    });
  }
  function traceTools(task,bar,parent) {
    const trace=node('ol','','wb-linked-trace');
    trace.hidden=true;
    const toggle=traceButton(task,trace);
    toggle.className='wb-link wb-trace-toggle';
    toggle.setAttribute('aria-expanded','false');
    bar.append(toggle);
    if(bar.parentElement===parent) bar.after(trace);
    else parent.append(trace);
  }
  function conversation(out,data,source) {
    wb.tasks.savedConversation(data,out);
    continueSaved(out,data,source);
  }
  // Follow-ups stay in this page only. Reopening a row or refreshing the list keeps unsent text.
  const historyDrafts=new Map();
  function continueSaved(out,data,source,documents=out.draftHost||out) {
    if(wb.harness.readOnly() || data.organizer_id) return;
    const recipient=agent(), desktop=recipient==='workbuddy';
    if(!data.archived && (data.snapshot_id || data.saved_id) && (!desktop || data.interrupted)) {
      // An interrupted/live task uses a different id and revision from its retained checkpoint.
      const mount=node('div');
      out.append(mount);
      api('saved',{id:data.saved_id || data.snapshot_id}).then(saved=>{
        if(mount.isConnected && recipient===agent()) continueSaved(mount,saved,source,documents);
      }).catch(error=>{if(mount.isConnected) mount.textContent=error.message;});
      return;
    }
    const current=source===get('detail');
    const open=id=>current?wb.tasks.jump(id):openConversation(id,source);
    if(data.pending_id) {
      out.append(button('查看当前任务',()=>open(data.pending_id),'wb-link'));
      return;
    }
    if(!(data.request || (!data.interrupted && !data.drafting && data.result) || data.draft_result?.plan ||
        data.chat?.some(line=>['user',recipient].includes(line.who) && line.text && line.phase!=='commentary'))) return;
    const form=node('div','','cx-reply wb-history-reply');
    const input=node('textarea');
    input.rows=1;
    input.placeholder='继续向 '+wb.agentName(recipient)+' 提问…';
    input.setAttribute('aria-label','继续对话');
    input.title='Enter 发送，Shift+Enter 换行';
    const hint=node('small'),status=node('small');
    status.setAttribute('role','status');
    const bar=node('div','','cx-controls');
    const scope=data.live_id ? (data.live_mode==='full'?'原会话仍使用完全访问权限':'沿用原会话和本次授权范围') :
      data.draft_version?(desktop?'不沿用原件授权，需在 WorkBuddy 确认发送':'沿用已保存问答，不含原始材料和原授权'):
      desktop?'仅带上问答文字，需在 WorkBuddy 确认发送':'仅沿用已保存问答，不含原件和原授权';
    hint.textContent=(data.interrupted?'中断的操作不会重做。':'')+scope;
    if(!data.live_id) hint.title='沿用最近 60000 个字符的问答，可能包含材料摘录。需要原件时请重新提供。';
    const send=node('button','','cx-send');
    send.title=desktop?'在 WorkBuddy 中继续':'发送追问';
    send.setAttribute('aria-label',send.title);
    send.append(wb.icon('send'));
    const unsent=historyDrafts.get(data.id);
    input.value=unsent?.text||'';
    send.disabled=!input.value.trim();
    input.oninput=()=>{
      send.disabled=!input.value.trim();
      if(input.value) {
        historyDrafts.set(data.id,{text:input.value,quote:form.quoteDraft});
        if(historyDrafts.size>pageSize) historyDrafts.delete(historyDrafts.keys().next().value);
      } else historyDrafts.delete(data.id);
      if(!CSS.supports('field-sizing','content')) {
        input.style.height='auto';
        input.style.height=input.scrollHeight+'px';
      }
    };
    send.onclick=async()=>{
      const text=input.value.trim(),version=screenVersion;
      if(!text || input.readOnly || recipient!==agent() || wb.harness.readOnly()) return;
      input.readOnly=send.disabled=true;
      status.textContent='正在接续对话…';
      const same=()=>version===screenVersion && form.isConnected && recipient===agent();
      try {
        const params=desktop && !data.archived?{source_id:data.id}:{id:data.id,revision:data.revision};
        if(data.live_id) params.live_id=data.live_id;
        const task=await api('continue',{...params,text,...form.quoteFields?.()});
        if(recipient===agent() && historyDrafts.get(data.id)?.text===input.value) historyDrafts.delete(data.id);
        if(!same()) return;
        input.value='';
        if(desktop) {
          try { await api('open',{id:task.id}); }
          catch(error) { if(same()) window.showToast(error.message,'error'); }
        }
        if(same()) await open(task.id);
      } catch(error) {
        if(!same()) return;
        status.textContent=error.message;
        input.readOnly=send.disabled=false;
        input.focus({preventScroll:true});
      }
    };
    input.onkeydown=e=>{
      if(e.key==='Enter' && !e.isComposing && !e.shiftKey && !e.altKey && e.keyCode!==229) {
        e.preventDefault();
        if(!e.repeat) send.click();
      }
    };
    bar.append(hint,send);
    form.append(input,bar,status);
    if(data.draft_version || data.draft_result?.documents || data.local_drafts || data.draft_source_id) {
      wb.tasks.draftQuote(form,documents,unsent?.quote);
      if(unsent) unsent.quote=form.quoteDraft;
    }
    out.append(form);
  }
  function reuseConversation(bar,data,includeCopy=false) {
    if(data.organizer_id) return;
    if((data.interrupted || data.drafting) && data.request) {
      const again=button(data.drafting?'复用起草要求':'复用要求新建',()=>reuse(data));
      again.title='只带入任务要求，核对后自行发送。原附件和授权不会带入。';
      bar.append(again);
    }
    if(!includeCopy || data.interrupted || data.live_id || data.pending_id) return;
    const lines=wb.tasks.chatLines(data).filter(line=>line.text && line.phase!=='commentary' &&
      ['user',agent()].includes(line.who) && !(line.index===null && data.workflow));
    if(!lines.some(line=>line.who===agent())) return;
    const next=button('复制对话到新任务',()=>{
      const turns=lines.map(line=>(line.who==='user'?'我':wb.agentName(agent()))+'\n'+line.text);
      if(data.request) turns.unshift('我\n'+data.request);
      compose({kind:'custom',answer:turns.join('\n\n'),conversation:true,layout:data.layout,
        caseId:data.case?.case_id,caseTitle:data.case?.title});
    });
    next.title='仅附上原要求和问答文字，核对后自行发送。原附件和权限不会带入。';
    bar.append(next);
  }
  function activityActions(out,item) {
    if(!item.id || wb.harness.readOnly()) return;
    const bar=ctrl(), opts=node('div','','wb-sheet');
    opts.hidden=true;
    if (!item.archived) bar.append(button(item.can_continue?'继续原对话':'查看任务',b=>openConversation(item.id,b),'wb-link'));
    else bar.append(button('查看保存的对话',async b=>{
      const data=await api('saved',{id:item.id,process:true});
      if(!b.isConnected) return;
      out.replaceChildren(bar,opts);
      conversation(out,data,out);
      b.remove();
      out.scrollTop=0;
    },'wb-link'));
    if (agent()==='codex' && !item.running && !item.interrupted && item.state!=='cancelled') {
      const version=screenVersion;
      bar.append(button('在 Codex 中继续',async ()=>{
        const task=await api(item.archived?'saved':'details',{id:item.id});
        if(version===screenVersion && opts.isConnected) return handoff(opts,task);
      },'wb-link'));
    }
    out.append(bar,opts);
  }
  const history = 'workbuddy-activity-title', quick = 'wb-quick-title';
  const section = table.closest('.workbuddy-activity');
  const receipts = get('receipts'), list = receipts.querySelector('ol');
  const message = document.getElementById('workbuddy-activity-message');
  const refresh = document.getElementById('workbuddy-refresh');
  const allConversations = get('all-conversations'), historyTools = refresh.parentElement;
  allConversations.onclick=showAllTasks;
  const pagination = section.querySelector('footer');
  const [previous, next] = pagination.querySelectorAll('button');
  const search = get('history-search'), clearSearch = get('history-clear');
  const states = get('task-states'), stars = get('stars');
  const logButton=get('log'), logBack=get('log-back'), savedOnly=get('saved-only'), documents=get('documents');
  const pressed=b=>b.getAttribute('aria-pressed')==='true';
  const taskView=()=>pressed(savedOnly)||wb.harness.readOnly()?'saved':'all';
  const filterButton = get('history-filter'), filters = get('history-filters'), applied = get('applied');
  const receiptFilters = get('receipt-filters'), taskFilters = get('task-filters'), types = get('task-types');
  const start = get('history-from'), end = get('history-to');
  const caseButton=get('history-case'), caseClear=get('history-case-clear');
  const casePanel=get('history-case-panel'), findCase=get('history-case-search');
  const matches=get('matches');
  let matchSearch, journalSearch, taskPosition, historyPosition;
  const pageSize = 20;
  let historyCaseId=null, historyAgent, view='all', offset=0, nextOffset=null, tasksAvailable=false;
  let historyOrigin, restoring, editRequest=0;
  let searchVersion=0, searchTimer, expiry, validUntil=0;
  const rowKeys=new WeakMap();
  const hostTab=window.frameElement?.closest('.tab-page');
  const liveVisible=()=>!section.hidden && view!=='receipts' && !document.hidden && (!hostTab || hostTab.classList.contains('active'));
  const casePicker=ApexCasePicker.attach({input:findCase,menu:get('history-case-menu'),inline:true,detailed:true,
    onSelect:item=>changeHistoryCase(item)});
  function closeHistoryCase() {
    casePicker.close();casePanel.hidden=true;
    caseButton.setAttribute('aria-expanded','false');
  }
  function setHistoryCase(item) {
    historyCaseId=item?Number(item.id):null;
    casePicker.setValue(historyCaseId);
    const title=item?ApexCasePicker.caseName(item):'全部案件';
    const hint=item?(item.case_numbers?.find(row=>row.case_no)?.case_no || '案件 #'+item.id):'';
    caseButton.querySelector('span').textContent=title;
    caseButton.querySelector('small').textContent=hint;
    caseButton.title=item?title+' · '+hint:'按案名、案号或当事人筛选';
    caseClear.hidden=!item;
  }
  function changeHistoryCase(item) {
    closeHistoryCase();setHistoryCase(item);caseButton.focus();
    void load();
  }
  caseButton.onclick=()=>{
    if (!casePanel.hidden) return closeHistoryCase();
    showFilters(false);
    casePanel.hidden=false;caseButton.setAttribute('aria-expanded','true');
    findCase.value='';findCase.focus();
  };
  caseClear.onclick=()=>changeHistoryCase(null);
  casePanel.onkeydown=e=>{
    if(e.key==='Escape' && !e.isComposing) {
      e.stopPropagation();closeHistoryCase();caseButton.focus();
    }
  };
  const selected = group=>group.querySelector('[aria-pressed=true]');
  function pick(group,choice) {
    for(const option of group.children) option.setAttribute('aria-pressed',String(option===choice));
  }
  function fillOptions(group,items) {
    group.replaceChildren(...items.map(([value,label])=>{
      const option=node('button',label);
      option.value=value;
      return option;
    }));
    pick(group,group.firstElementChild);
  }
  function fillTypes() {
    const kinds=[['all','全部类型'],['custom','自定义任务'],['study','法律研究']];
    for(const name of [...wb.tasks.caseKinds,'create_case','filing','pdf_split','save_article','add_todo','archive','today','recent','research','inventory','deadlines','find_case','notes','brief','digest']) {
      const action=wb.action(name);
      if(action) kinds.push([name,action.title]);
    }
    fillOptions(types,kinds);
  }
  function showFilters(open) {
    filters.hidden=!open;
    filterButton.setAttribute('aria-expanded',String(open));
  }
  filterButton.onclick=()=>{
    closeHistoryCase();
    showFilters(filters.hidden);
  };
  section.addEventListener('keydown',e=>{
    if(e.key==='Escape' && !e.isComposing && !filters.hidden && !e.defaultPrevented) {
      e.stopPropagation();showFilters(false);filterButton.focus();
    }
  });
  function activeFilters() {
    const isLog=view==='receipts';
    const choices=[...(isLog?receiptFilters:taskFilters).querySelectorAll('[aria-pressed=true]')]
      .filter(b=>b.value!=='all').map(b=>b.textContent);
    if(!isLog && (start.value || end.value)) choices.push((start.value||'不限')+' 至 '+(end.value||'不限'));
    applied.hidden=!choices.length;
    applied.querySelector('span').textContent=choices.join(' · ');
    return choices.length;
  }
  function resetFilters() {
    for(const group of section.querySelectorAll('.wb-filter-options:not(#wb-task-content)')) pick(group,group.firstElementChild);
    for(const option of [savedOnly,documents]) option.setAttribute('aria-pressed','false');
    stars.setAttribute('aria-pressed','false');
    start.value=end.value=search.value='';
    clearSearch.hidden=true;
    setHistoryCase(null);
  }
  get('reset-filters').onclick=()=>{
    if(view!=='receipts') start.value=end.value='';
    for(const group of (view==='receipts'?receiptFilters:taskFilters).querySelectorAll('.wb-filter-options')) {
      pick(group,group===get('task-content')?null:group.firstElementChild);
    }
    filterButton.focus();
    if(view==='receipts') void load();
    else historyTab(taskView(),true);
  };
  for(const group of section.querySelectorAll('.wb-filter-options:not(#wb-task-content)')) {
    group.onclick=e=>{
      const choice=e.target.closest('button');
      if(!choice || choice===selected(group)) return;
      pick(group,choice);void load();
    };
  }
  for(const option of [stars,documents,savedOnly]) {
    option.onclick=()=>{
      option.setAttribute('aria-pressed',String(!pressed(option)));
      if(option===savedOnly) {
        pick(states,states.firstElementChild);
        historyTab(taskView(),true);
      } else void load();
    };
  }
  logButton.onclick=()=>{
    taskPosition={offset,query:search.value.trim(),caseId:historyCaseId};
    historyTab('receipts');logBack.focus();
  };
  logBack.onclick=()=>{
    const same=taskPosition?.query===search.value.trim() && taskPosition.caseId===historyCaseId;
    historyTab(taskView(),false,same?taskPosition.offset:0);logButton.focus();
  };
  function historyTab(value,keepOpen=false,at=0) {
    const readOnly=wb.harness.readOnly();
    view=readOnly && value==='all' ? 'saved' : value;
    closeHistoryCase();
    if(!keepOpen) showFilters(false);
    const isLog=view==='receipts', latest=view==='latest';
    section.classList.toggle('wb-latest-only',latest);
    section.classList.remove('wb-other-detail');
    allConversations.hidden=!latest;
    if(latest) applied.hidden=true;
    const tools=latest?allConversations.parentElement:historyTools;
    if(refresh.parentElement!==tools) tools.append(refresh);
    table.hidden=isLog;receipts.hidden=!isLog;
    receiptFilters.hidden=!isLog;taskFilters.hidden=isLog;
    states.hidden=view!=='all';stars.hidden=isLog;
    savedOnly.hidden=readOnly;
    logButton.hidden=isLog;logBack.hidden=!isLog || !tasksAvailable;
    const heading=latest?'最近对话':isLog?'操作明细':'任务与历史';
    document.getElementById(history).textContent=heading;
    search.placeholder=isLog?'搜索操作、案号或日期':'搜索对话、案名或材料';
    search.setAttribute('aria-label',isLog?'搜索操作明细':'搜索任务与对话');
    table.setAttribute('aria-label',wb.agentName(agent())+' · '+(view==='saved'?'本机保存':heading));
    const origin=restoring;
    restoring=null;
    // WebKit can keep focus in the hidden detail until the next layout.
    // Start the return on a visible heading so a later search always wins.
    if(origin) document.getElementById(history).focus({preventScroll:true});
    void load(origin?.offset??at,false,false,origin);
  }
  function clearKeyword() {
    search.value='';clearSearch.hidden=true;search.focus();void load();
  }
  function queueSearch(event) {
    clearTimeout(searchTimer);clearTimeout(expiry);
    clearMatches();journalSearch?.abort();
    ++searchVersion;
    offset=0;pagination.hidden=true;refresh.disabled=false;
    clearSearch.hidden=!search.value;
    if (!event.isComposing) searchTimer=setTimeout(()=>load(),240);
  }
  clearSearch.onclick=clearKeyword;
  for(const input of [search,start,end]) {
    input.oninput=input.oncompositionend=queueSearch;
    input.onkeydown=event=>{
      if(event.isComposing || event.keyCode===229) return;
      if(event.key==='Enter') void load();
      if(input===search && event.key==='Escape' && search.value) {
        event.stopPropagation();clearKeyword();
      }
    };
  }
  previous.onclick=()=>load(Math.max(0,offset-pageSize),true);
  next.onclick=()=>load(nextOffset,true);
  async function refreshHistory() {
    const expanded=Array.from(table.querySelectorAll('.wb-record-toggle:not(.wb-task-row)[aria-expanded=true]'),b=>b.dataset.record).filter(Boolean);
    const version=screenVersion, expected=searchVersion+1;
    await load(offset);
    if(version!==screenVersion || expected!==searchVersion || !expanded.length) return;
    for(const b of table.querySelectorAll('.wb-record-toggle:not(.wb-task-row)[aria-expanded=false]')) {
      if(expanded.includes(b.dataset.record)) b.click();
    }
  }
  refresh.onclick=()=>{
    if(!get('quick').hidden) void wb.tasks.refresh(true);
    void refreshHistory();
  };
  function splitLinks(item, archived=false) {
    const links=ctrl();
    for (const [label,parent] of [['打开拆分目录',false],['原件目录',true]]) {
      links.append(button(label,()=>api('pdf-open',{id:item.id,archived,parent}),'wb-link'));
    }
    return links;
  }
  function taskState(task,owner=agent()) {
    if(task.interrupted || task.state==='cancelled') return 'failed';
    if(pendingAction(task,owner)) return 'pending';
    return task.running || ['waiting','reading'].includes(task.state)?'running':task.state;
  }
  function beginDraftEdit() {
    const ticket=++editRequest;
    return ()=>ticket===editRequest;
  }
  function journalRow(entry,item,title,subtitle,action,run) {
    const row=node('div','','wb-saved-row');
    const toggle=node('button','','wb-record-toggle');
    toggle.onclick=async event=>{
      if(toggle.getAttribute('aria-busy')==='true') return;
      ++editRequest;
      row.querySelector('.wb-documents')?.remove();
      toggle.setAttribute('aria-busy','true');
      try { await run(toggle,event.target.closest('.wb-row-action') || (event.isTrusted && event.detail===0),event.isTrusted); }
      catch(error) { if(toggle.isConnected) window.showToast(error.message,'error'); }
      finally { toggle.removeAttribute('aria-busy'); }
    };
    const body=node('span','','wb-row-body');
    const heading=node('strong',title);
    heading.title=title;
    const meta=node('small',subtitle);meta.title=subtitle;
    body.append(heading,meta);
    const symbol=node('span','','wb-row-symbol');
    const kind=item.history_kind||item.kind;
    symbol.dataset.icon=item.workflow || ({custom:'notes',study:'research'})[kind] || kind;
    symbol.append(wb.icon(symbol.dataset.icon));
    toggle.append(symbol,body,wb.historyTime(item.created_at),node('span',action,'wb-row-action'));
    row.append(toggle);
    if(!wb.harness.readOnly()) {
      if(kind==='pdf_split' && !item.interrupted && item.has_split!==false) {
        if(item.history_kind) {
          // A continuation owns no files. Use the original still-bound task or its saved directory.
          const copy=item.saved_id || item.snapshot_id;
          if(item.split_source_id) row.append(splitLinks({id:item.split_source_id}));
          else if(copy) row.append(splitLinks({id:copy},true));
        } else if(item.archived || item.state==='done') row.append(splitLinks(item,!!item.archived));
      }
      if(agent()==='workbuddy' && item.receipt?.filing_id) {
        row.append(button('核对立案材料',()=>wb.tasks.openFiling(item.receipt.filing_id),'wb-link wb-open-filing'));
      }
      if(item.has_draft) {
        const edit=button('编辑文稿',async()=>{
          if(toggle.getAttribute('aria-busy')==='true') return;
          const valid=beginDraftEdit();
          const current=()=>valid() && row.isConnected && !section.hidden;
          // Honor the displayed version in the row, saved thread or live detail.
          let shown=row.querySelector('.wb-documents');
          if(!shown && toggle.getAttribute('aria-expanded')==='true') {
            if(item.archived) shown=row.nextElementSibling;
            else {
              const chat=get('detail').querySelector('.cx-chat');
              if(chat?.taskId===item.id) shown=chat.draftHost;
            }
          }
          if(shown) return wb.tasks.draftDelivery(shown.draftHost||shown,null,{edit:true,existing:true,isCurrent:current});
          const data=await api(item.archived?'saved':'details',{id:item.draft_source_id || item.id});
          if(!current()) return;
          const host=node('div','','wb-documents');
          const close=button('收起文稿',()=>{host.remove();edit.focus();},'wb-link');
          host.append(close);
          row.append(host);
          await wb.tasks.draftDelivery(host,data,{edit:true,isCurrent:current});
        },'wb-link wb-edit-draft');
        edit.title='编辑「'+title+'」的文稿';
        row.append(edit);
      }
    }
    entry.append(row);
    return toggle;
  }
  function liveRow(entry,item) {
    const state=taskState(item);
    const label=wb.tasks.stateLabel(item);
    let action='查看详情';
    if(state==='pending') action=pendingAction(item);
    else if(item.can_continue || item.can_followup) action='继续对话';
    else if(state==='running') action='查看进度';
    else if(state==='done') {
      action=item.workflow || item.receipt || item.kind==='pdf_split'?'查看成果':'查看对话';
      if(agent()==='workbuddy' && item.receipt?.filing_id) action='查看对话';
    }
    const save=item.recovery_error?'暂存失败，重启可能中断':item.save_error?'保存失败，请重试':
      item.saved_id?(item.drafting?'对话已存本机':'已存本机'):item.snapshot_id?'进度已存本机':
      state==='done' && !item.receipt?'临时保留至 '+new Date(Date.now()+item.remaining*1000).toTimeString().slice(0,5):'';
    const heading=item.subject||item.brief||item.title;
    const materials=item.pdf_pages?(item.pdf_read==null?'整份 PDF · '+item.pdf_pages+' 页':
      '已提供 '+item.pdf_read+' / '+item.pdf_pages+' 页'):item.count && item.count+(item.case_total?' 份附件':' 份材料');
    const subtitle=[heading!==item.title && item.title,label,item.case_total && '已调阅 '+item.case_opened+' / '+item.case_total+' 份原件',
      materials,save,item.subject && item.brief].filter(Boolean).join(' · ');
    const toggle=journalRow(entry,item,(item.star?'★ ':'')+heading,subtitle,action,b=>openConversation(item.id,b));
    toggle.classList.add('wb-task-row');
    toggle.dataset.state=state;toggle.dataset.id=item.id;
    if(item.record_id) toggle.dataset.record=item.record_id;
    toggle.setAttribute('aria-controls','wb-detail');
  }
  function savedRow(entry,item) {
    const details=node('section','','wb-sheet');
    details.hidden=true;
    const text=item.subject||item.brief||item.title;
    const days=item.star?'收藏期间保留':item.expires?new Date(item.expires*1000).toLocaleDateString()+' 到期':'长期保留';
    const canReply=item.can_followup && !wb.harness.readOnly();
    const action=canReply?'继续对话':!item.workflow && (item.has_chat || ['custom','study','research'].includes(item.kind))?'查看对话':'查看成果';
    const toggle=journalRow(entry,item,(item.star?'★ ':'')+text,[text!==item.title && item.title,item.interrupted && '已中断','已存本机',days,item.subject && item.brief].filter(Boolean).join(' · '),action,async (b,act,userInitiated)=>{
      const label=b.querySelector('.wb-row-action');
      if (!details.hidden) {
        details.hidden=true;details.replaceChildren();label.textContent=action;
        b.setAttribute('aria-expanded','false');
        // Once unstuck, keep the collapsed row in view even deep into a long conversation.
        const top=entry.getBoundingClientRect().top;
        if(top<0) window.scrollBy({top,behavior:'instant'});
        return;
      }
      const focused=document.activeElement, top=window.scrollY;
      const data=await api('saved',{id:item.id,process:true});
      if (!b.isConnected) return;
      // A restored checkpoint may already be open in the live detail slot.
      if(view==='latest' && !get('detail').hidden) wb.tasks.closeDetail();
      details.hidden=false;label.textContent='收起';
      b.setAttribute('aria-expanded','true');
      if (wb.harness.readOnly()) {
        details.append(node('small','本机历史 · 只读。重新启用并授权后可续办。'));
        wb.tasks.savedConversation(data,details);
        return;
      }
      const buttons=ctrl();
      async function change(op,value) {
        await api('modify',{id:data.id,revision:data.revision,op,value});
        if(op==='delete') historyDrafts.delete(data.id);
        if(b.isConnected) await load(offset);
      }
      buttons.classList.add('wb-history-actions');
      if(data.live_id) buttons.append(button('继续原对话',()=>openConversation(data.live_id,b),'wb-tool wb-resume'));
      traceTools(data,buttons,details);
      const extra=ctrl();
      extra.hidden=true;
      const more=button('更多操作',b=>{
        extra.hidden=!extra.hidden;
        b.setAttribute('aria-expanded',String(!extra.hidden));
      });
      more.setAttribute('aria-expanded','false');
      buttons.append(button(data.star?'取消收藏':'收藏',b=>{
        if(data.star && data.expires && data.expires*1000<=Date.now()) {
          return reviewAction(b,'这条记录已过保存期限。取消收藏会删除本机副本，无法恢复。','确认取消收藏并删除',()=>change('star',false));
        }
        return change('star',!data.star);
      }),more);
      reuseConversation(extra,data,true);
      if(data.organizer_id && data.interrupted) buttons.append(wb.tasks.resultLink(data,'wb-link'));
      if(!data.organizer_id && !data.drafting && !data.interrupted) extra.append(button('复用任务',()=>reuse(data)));
      if (agent()==='codex' && !data.organizer_id && !data.interrupted) {
        const out=node('div','','wb-sheet');out.hidden=true;
        extra.append(button('在 Codex 中继续',()=>handoff(out,data)));
        if(data.desktop) extra.append(button(data.shared?'停止客户端读取':'允许客户端读取此成果',b=>{
          if(data.shared) return change('share',false);
          reviewAction(b,'允许已连接的 Codex 客户端读取本次要求、结果、对话和材料清单，不含原件。内容可能发往云端，停止授权也无法收回已读取的内容。取消则不开放读取。',
            '确认允许读取',()=>change('share',true));
        }));
        details.append(out);
      }
      extra.append(button('删除本机副本',b=>reviewAction(b,
        '将删除本机保存的这份成果和对话，无法恢复。原件和另存的文件不受影响。取消会保留本机副本。','确认删除此副本',()=>change('delete')),'wb-link'));
      details.prepend(buttons,extra);
      conversation(details,data,b);
      // Do not pull focus or scroll back after the user has moved on.
      if(!userInitiated || !liveVisible() || document.activeElement!==focused || top!==window.scrollY) return;
      const input=canReply && act && details.querySelector('.wb-history-reply textarea');
      if(input) input.focus({preventScroll:true});
      (input || b).scrollIntoView({block:'nearest'});
    });
    toggle.dataset.id=item.id;
    if(item.record_id) toggle.dataset.record=item.record_id;
    details.id='wb-saved-'+item.id;
    toggle.setAttribute('aria-expanded','false');
    toggle.setAttribute('aria-controls',details.id);
    entry.append(details);
  }
  function validDate(value) {
    if(!value) return true;
    const parsed=new Date(value+'T00:00:00Z');
    return /^\d{4}-\d\d-\d\d$/.test(value) && !value.startsWith('0000') &&
      Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0,10)===value;
  }
  const isMoving=task=>task.running || ['waiting','reading'].includes(task.state);
  async function journalPage(query,at,owner=agent(),signal) {
    if(view==='receipts') {
      const choices={};
      for(const group of receiptFilters.children) choices[group.dataset.workbuddyFilter]=selected(group)?.value||'all';
      return wb.readActivity({query,case_id:historyCaseId,offset:at,limit:pageSize,...choices});
    }
    const read=saved=>wb.tasks.readJournal(owner,query,saved,signal);
    if(view==='latest') {
      // Compare whole conversations. History puts live tasks first even when
      // a newer saved conversation has already left the live session.
      const tasks=await read();
      if(signal.aborted) return;
      const saved=await read({omit_active:true,offset:0});
      const newest=wb.tasks.latestConversation([...tasks.items,...saved.items.map(t=>({...t,archived:true}))]);
      return {items:newest?[newest]:[],moving:tasks.items.some(isMoving),next_offset:null};
    }
    const type=selected(types);
    const kind=type.value==='all'?'':wb.action(type.value)?.workflow?'custom':type.value;
    const title=kind==='custom'?type.textContent:'';
    const params={case_id:historyCaseId,query,kind,task_title:title,from:start.value,to:end.value};
    if(pressed(stars)) params.star=true;
    if(pressed(documents)) params.has_draft=true;
    if(view==='saved') return read({...params,offset:at});
    const state=selected(states).value;
    const tasks=await read();
    if(signal.aborted) return;
    const items=tasks.items.filter(task=>{
      const day=task.created_at.slice(0,10);
      return (!params.star||task.star) && (!params.has_draft||task.has_draft) &&
        (state==='all'||taskState(task,owner)===state) && (!kind||kind===(task.history_kind||task.kind)) && (!title||title===task.title) &&
        (!params.case_id||params.case_id===task.case_id) && day>=params.from && (!params.to||day<=params.to);
    });
    // A task can enter a currently empty “待我处理” view without a navigation.
    const moving=tasks.items.some(isMoving);
    // Live tasks come first. Saved copies are excluded before applying the archive offset.
    const page=items.slice(at,at+pageSize);
    let more=items.length>at+pageSize;
    if(!more && ['all','done','failed'].includes(state)) {
      const saved=await read({...params,...(state==='all'?{}:{state}),omit_active:true,offset:Math.max(0,at-items.length)});
      more=saved.next_offset!=null || page.length+saved.items.length>pageSize;
      for(const item of saved.items.slice(0,pageSize-page.length)) page.push({...item,archived:true});
    }
    return {items:page,moving,next_offset:more?at+pageSize:null};
  }
  function clearMatches() {
    matchSearch?.abort();
    matches.hidden=true;
    matches.replaceChildren();
  }
  async function otherMatches(query) {
    const center=window.StellaTaskCenter;
    const others=center.connected.filter(id=>id!==agent());
    if(!others.length || wb.harness.readOnly()) return;
    matchSearch=new AbortController();
    const {signal}=matchSearch;
    const pages=await Promise.allSettled(others.map(id=>journalPage(query,0,id,signal)));
    if(signal.aborted) return;
    const links=[],unavailable=[];
    for(const [index,page] of pages.entries()) {
      const id=others[index],name=wb.agentName(id);
      if(!center.connected.includes(id)) continue;
      if(page.status==='rejected') {
        unavailable.push(node('small',name+' 暂时无法检索'));
        continue;
      }
      const count=page.value.items.length;
      if(!count) continue;
      const link=button(name+' · '+count+(page.value.next_offset!=null?'+':'')+' 条',()=>{
        if(!signal.aborted && center.connected.includes(id)) return wb.switchAgent(id,true);
      },'wb-history-tool');
      link.title='保留筛选条件，切换到 '+name+' 查看';
      links.push(link);
    }
    if(!links.length && !unavailable.length) return;
    matches.replaceChildren(node('small','当前显示 '+wb.agentName(agent())+(links.length?'，切换查看':'')),...links,...unavailable);
    matches.hidden=false;
  }
  window.addEventListener('apex:task-display',clearMatches);
  function emptyMessage(filtered) {
    if(filtered) {
      message.textContent=(view==='receipts'?'':wb.agentName(agent())+' · ')+(historyCaseId?'该案件没有匹配记录。':search.value.trim()?'未找到匹配记录。':'没有符合条件的记录。');
      message.append(button('清空条件',()=>{
        resetFilters();search.focus();historyTab(view==='receipts'?view:taskView());
      },'wb-link'));
      if(tasksAvailable && search.value.trim() && view==='receipts') message.append(button('搜索任务与对话',()=>historyTab(taskView()),'wb-link'));
    } else if(view==='receipts') message.textContent='还没有操作记录。';
    else if(view==='saved') message.textContent='还没有本机保存的成果。可在任务完成后点「保存结果」。';
    else message.textContent='还没有任务。发送后可在这里查看进度、继续对话或编辑文稿。';
  }
  function clearResults() {
    clearMatches();journalSearch?.abort();
    validUntil=0;
    clearTimeout(searchTimer);clearTimeout(expiry);
    searchTimer=null;
    ++searchVersion;
    table.replaceChildren();list.replaceChildren();
    wb.expireResults();
    message.replaceChildren();pagination.hidden=true;
  }
  function refreshLive() {
    if(liveVisible() && !searchTimer && !refresh.disabled) void load(offset,false,true);
  }
  document.addEventListener('visibilitychange',refreshLive);
  if(hostTab) new MutationObserver(refreshLive).observe(hostTab,{attributes:true,attributeFilter:['class']});
  async function load(at=0,paging=false,background=false,origin=null) {
    if(!background) clearResults();
    else { clearTimeout(expiry);++searchVersion; }
    const version=searchVersion;
    const log=view==='receipts', saved=view==='saved', latest=view==='latest';
    const target=log?list:table;
    const before=document.activeElement;
    offset=at;
    const query=latest?'':search.value.trim();
    const filtered=!latest && (activeFilters() || query || historyCaseId ||
      (!log && (pressed(stars) || selected(states).value!=='all')));
    refresh.disabled=true;
    if(!background) {
      target.setAttribute('aria-busy','true');
      message.textContent='正在读取…';
    }
    try {
      if(!log && !latest) {
        if(!validDate(start.value) || !validDate(end.value)) throw new Error('请按 YYYY-MM-DD 填写有效日期。');
        if(end.value && end.value<start.value) throw new Error('截止日期不能早于起始日期。');
        if(!background && (query || historyCaseId)) void otherMatches(query);
      }
      journalSearch=new AbortController();
      const data=await journalPage(query,at,agent(),journalSearch.signal);
      if(version!==searchVersion) return;
      if(!Array.isArray(data.items)) throw new Error('未能读取记录，请刷新后重试。');
      if(!data.items.length && at) return load(Math.max(0,at-pageSize),true);
      const focused=table.contains(document.activeElement) && document.activeElement.dataset.id;
      message.replaceChildren();
      if(log) {
        const categories=get('activity-categories');
        if(data.categories && !categories.childElementCount) {
          fillOptions(categories,Object.entries(data.categories));categories.hidden=false;
        }
        list.replaceChildren(...data.items.map(item=>wb.activityRow(item)));
      } else {
        if(saved) for(const item of data.items) item.archived=true;
        const now=Date.now();
        validUntil=Math.min(...data.items.map(t=>t.archived?
          (t.expires?t.expires*1000:Infinity):now+t.remaining*1000));
        if(data.moving || Number.isFinite(validUntil)) {
          expiry=setTimeout(refreshLive,Math.min(2147483647,data.moving?4000:Infinity,Math.max(1000,validUntil-now+1000)));
        }
        // Compare the fields shown by each row. A different task's progress must not
        // detach the current editor, selection, or conversation.
        const keys=new Map(data.items.map(t=>[t.id,JSON.stringify([t.subject,t.title,t.created_at,t.state,t.phase,t.draft_status,
          t.running,t.can_continue,t.count,t.saved_id,t.snapshot_id,t.interrupted,t.save_error,t.expires,t.star,t.brief,
          t.has_draft,t.draft_source_id,t.has_split,t.split_source_id,t.can_followup,t.case_opened,t.pdf_read,t.recovery_error,t.kind,t.history_kind,t.workflow,
          t.has_chat,t.receipt?.filing_id,t.question?.key,t.goal?.paused])]));
        const held=new Map();
        for(const entry of table.querySelectorAll(':scope > .wb-journal-item')) {
          const row=entry.firstElementChild;
          const id=row.firstElementChild.dataset.id;
          if(keys.has(id) && (keys.get(id)===rowKeys.get(entry) || row.querySelector('.wb-documents,.wb-edit-draft:disabled'))) {
            held.set(id,entry);
          } else {
            entry.remove();
          }
        }
        let anchor=table.firstElementChild;
        for(const item of data.items) {
          const existing=held.get(item.id);
          if(existing) {
            anchor=existing.nextElementSibling;
            continue;
          }
          // Keep the heading and its details together for refresh and sticky positioning.
          const entry=node('div','','wb-journal-item');
          if(item.archived) savedRow(entry,item);
          else liveRow(entry,item);
          rowKeys.set(entry,keys.get(item.id));
          table.insertBefore(entry,anchor);
        }
        wb.tasks.markCurrent();
        if(focused && !table.contains(document.activeElement)) {
          const replacement=Array.from(table.querySelectorAll('.wb-record-toggle')).find(b=>b.dataset.id===focused);
          (replacement || (latest?allConversations:search)).focus({preventScroll:true});
        }
      }
      section.classList.toggle('wb-empty-journal',!filtered && !log && !data.items.length);
      if(!data.items.length) emptyMessage(filtered);
      nextOffset=data.next_offset;
      pagination.hidden=!at && nextOffset==null;
      pagination.querySelector('p').textContent='第 '+(at+1)+'–'+(at+data.items.length)+' 条';
      previous.disabled=!at;next.disabled=nextOffset==null;
      if(document.hidden || document.activeElement!==before) return;
      if(origin) {
        const anchor=historyAnchor(target,origin);
        window.scrollTo(0,origin.scroll);
        (anchor || document.getElementById(history)).focus({preventScroll:true});
        anchor?.scrollIntoView({block:'nearest'});
      } else if(paging) {
        const heading=document.getElementById(history);
        heading.focus({preventScroll:true});heading.scrollIntoView({block:'start'});
      }
    } catch(error) {
      if(version===searchVersion) {
        section.classList.remove('wb-empty-journal');
        // Only a temporary service failure may keep unexpired rows. A permission
        // error or an expired result must remove the old content immediately.
        const transient=error.status>=500 || error.status===0;
        if(background && transient && table.childElementCount && Date.now()<validUntil) {
          message.textContent='暂时保留上次列表，正在重试。'+error.message;
          expiry=setTimeout(refreshLive,5000);
        } else {
          target.replaceChildren();pagination.hidden=true;message.textContent=error.message;
        }
      }
    } finally {
      if(version===searchVersion) {
        refresh.disabled=false;
        target.setAttribute('aria-busy','false');
      }
    }
  }
  function showAllTasks() {
    resetFilters();
    offset=0;view='all';restoring=null;
    wb.showPage(history);
  }
  function page(id,current,enabled,keepSearch=false) {
    ++screenVersion;
    ++editRequest;
    tasksAvailable=enabled || wb.harness.readOnly();
    if(view==='latest') ({view,offset}=historyPosition);
    clearResults();
    hidePreview();closeSheet();closeHistoryCase();
    if(id!==quick || historyAgent!==current) {
      historyOrigin=null;
      get('detail')?.querySelectorAll('.wb-history-back,.wb-trace-toggle,:scope > .wb-linked-trace').forEach(el=>el.remove());
    }
    if(historyAgent!==current || !enabled) historyDrafts.clear();
    if(historyAgent!==current) {
      section.classList.add('wb-empty-journal');
      restoring=taskPosition=null;offset=0;view='all';
      if(!keepSearch) {
        resetFilters();
        types.replaceChildren();
      }
      historyAgent=current;
    }
    bridge.hidden=true;bridge.replaceChildren();
    if(!section.hidden) {
      if(!enabled) view=wb.harness.readOnly() ? 'saved' : 'receipts';
      if(!types.childElementCount) fillTypes();
      if(id===quick && enabled) {
        historyPosition={view,offset};
        historyTab('latest');
      } else historyTab(view==='receipts'?view:taskView(),false,offset);
    }
    if(id==='cx-connect-title' && current==='codex' && enabled) void connection();
    if(id!==quick || !enabled) return;
    paintRetention();
    const intro=get('first-use');
    intro.hidden=read('introduced',false);
    intro.replaceChildren(node('span',current!=='workbuddy'?'发送后可继续追问，保存资料前由你核对。':
      '先信任 stella-local，再到 WorkBuddy 点发送。'),
      button(current!=='workbuddy'?'检查连接':'查看配置',()=>wb.showPage(current!=='workbuddy'?'cx-connect-title':'wb-trust'),'wb-link'),
      button('保存偏好',()=>{get('keep').click();sheet.scrollIntoView({block:'nearest'});},'wb-link'),
      button('知道了',()=>{write('introduced',true);intro.hidden=true;},'wb-link'));
  }
  window.addEventListener('storage',event=>{
    if (event.key===key('introduced')) get('first-use').hidden=read('introduced',false);
    if (event.key===key('keep')) {
      paintRetention();
      if (sheet.dataset.name==='retention') closeSheet();
    }
  });
  wb.workspace={read,page,showAllTasks,beginDraftEdit,historyBack,liveChanged:refreshLive,refreshHistory,continueSaved,reuseConversation,hasReply:()=>historyDrafts.size>0,closeSheet,splitLinks,activityActions,retention,sent,hasPreference:()=>privateOnce.has(agent())||Object.hasOwn(periods,read('keep',null)),attention,actions,needsMe,preview,hidePreview,followup,toolDetails};
})();
