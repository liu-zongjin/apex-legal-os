// Local task preferences, saved answers and explicit desktop handoffs.
(() => {
  const wb = window.StellaWorkBuddy;
  const get = id => document.getElementById('wb-' + id);
  if (!wb || !get('journal')) return;
  const {node} = wb;
  const table = get('journal'), tabs = get('journal-tabs'), sheet = get('draft-panel');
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
  function pendingAction(task) {
    if (task.state==='cancelled' || task.past || task.interrupted) return '';
    if (task.question) return task.question.plan ? '审阅方案' : '补充答复';
    if (task.goal?.paused) return '继续执行';
    if (task.state==='review') return '选择委托人并核对';
    if (!task.running && task.draft_status) {
      return ({待澄清:'补充信息',待审方案:'审核方案',尚有缺件:'核对缺件',保存失败:'检查保存'})[task.draft_status] || '';
    }
    return ({等待审批:'查看审批',待核对草稿:'核对立案草稿',未收到草稿:'查看并重试',等待回复:'补充答复'})[task.phase] ||
      (task.state==='waiting' && (task.agent || agent())==='workbuddy'?'查看发送状态':'');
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
      continueSaved(bar,task,out);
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
        task.keep=keep;task.saved_id=result.id;task.save_error=false;
        actions(out,task); void wb.tasks.refresh();
      }
    }
    if (task.request || task.kind!=='custom') bar.append(button(task.drafting?'复用起草要求':'复用任务',()=>reuse(task)));
    if (agent()==='codex' && !task.drafting && !task.interrupted && (task.request || task.result || task.chat?.length)) {
      bar.append(button('在 Codex 中继续',()=>handoff(opts,task)));
    }
    if(task.save_error) bar.append(node('small','未能保存，临时内容仍在，请重试。'));
    else if(task.saved_id) bar.append(node('small',(task.drafting?'对话已存本机':'已存本机')+' · '+periods[task.keep]));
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
    historyOrigin={id,agent:agent(),offset,scroll:window.scrollY,anchor:toggle.dataset.id};
    return wb.tasks.jump(id,true);
  }
  function historyBack(header,task) {
    const origin=historyOrigin;
    if(!origin || origin.id!==task.id || origin.agent!==agent() || header.querySelector('.wb-history-back')) return;
    const back=button('返回任务与历史',()=>{
      if(origin.agent!==agent()) return;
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
  function conversation(out,data) {
    out.append(wb.tasks.savedConversation(data));
    if(data.drafting) wb.tasks.draftDelivery(out,data);
  }
  function continueHarness(bar,data,source) {
    if (!(data.request || (!data.interrupted && data.result) || data.chat?.some(line =>
      ['user','harness'].includes(line.who) && line.text && line.phase !== 'commentary'))) return;
    const form = node('div','','harness-continue');
    const input = node('textarea');
    input.rows = 2;
    input.placeholder = '输入续办要求…';
    input.setAttribute('aria-label','续办要求');
    const status = node('small');
    status.setAttribute('role','status');
    const send = button('在原窗口续办',async ()=>{
      if (!input.value.trim() || wb.harness.readOnly()) return input.focus();
      input.readOnly = true;
      status.textContent = '正在接续对话…';
      const version = screenVersion;
      try {
        const task = await api('continue',{id:data.id,revision:data.revision,text:input.value.trim()});
        if (version !== screenVersion || !form.isConnected || agent() !== 'harness') return;
        input.value = '';
        status.textContent = '续办已提交。';
        if (source === get('detail')) await wb.tasks.jump(task.id);
        else await openConversation(task.id,source);
      } catch(error) {
        status.textContent = error.message;
      } finally { input.readOnly = false; }
    }, 'btn-primary');
    input.onkeydown = event=>{
      if (event.key === 'Enter' && !event.isComposing && !event.shiftKey && !event.altKey && event.keyCode !== 229) {
        event.preventDefault();
        send.click();
      }
    };
    form.append(node('small',(data.interrupted ? '中断的操作不会重做。' : '') + '仅沿用已保存问答，文字可能含有材料摘录。原件、工具记录及授权不再沿用。需要原件时请重新追加材料。'),
      input,send,status);
    bar.append(form);
  }
  function continueSaved(bar,data,source) {
    if (wb.harness.readOnly()) return;
    const primary=data.drafting || bar.classList.contains('wb-history-actions')?'wb-tool wb-resume':'btn-primary';
    if(data.live_id && !data.interrupted) {
      bar.append(button('继续原对话',()=>openConversation(data.live_id,source),primary));
      return;
    }
    if (agent()==='harness') return continueHarness(bar,data,source);
    if(data.interrupted) bar.append(node('small','任务已中断。新任务需重新选材和授权。'));
    if((data.interrupted || data.drafting) && data.request) {
      const again=button(data.drafting?'复用起草要求':'复用要求新建',()=>reuse(data));
      again.title='只带入任务要求，核对后自行发送。原附件和授权不会带入。';
      bar.append(again);
    }
    if(data.interrupted) return;
    const lines=wb.tasks.chatLines(data).filter(line=>line.text && line.phase!=='commentary' &&
      ['user',agent()].includes(line.who) && !(line.index===null && data.workflow));
    if(!lines.some(line=>line.who===agent())) return;
    const next=button('带上对话新建',()=>{
      const turns=lines.map(line=>(line.who==='user'?'我':wb.agentName(agent()))+'\n'+line.text);
      if(data.request) turns.unshift('我\n'+data.request);
      compose({kind:'custom',answer:turns.join('\n\n'),conversation:true,layout:data.layout,
        caseId:data.case?.case_id,caseTitle:data.case?.title});
    },primary);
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
      continueSaved(bar,data,out);
      conversation(out,data);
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
  const pagination = section.querySelector('footer');
  const [previous, next] = pagination.querySelectorAll('button');
  const search = get('history-search'), clearSearch = get('history-clear');
  const states = get('task-states'), stars = get('stars');
  const filterButton = get('history-filter'), filters = get('history-filters'), applied = get('applied');
  const receiptFilters = get('receipt-filters'), taskFilters = get('task-filters'), types = get('task-types');
  const start = get('history-from'), end = get('history-to');
  const caseButton=get('history-case'), caseClear=get('history-case-clear');
  const casePanel=get('history-case-panel'), findCase=get('history-case-search');
  const pageSize = 20;
  let historyCaseId=null, historyAgent, view='all', offset=0, nextOffset=null;
  let historyOrigin, restoring;
  let searchVersion=0, searchTimer, expiry, liveKey='';
  const hostTab=window.frameElement?.closest('.tab-page');
  const liveVisible=()=>!section.hidden && view==='all' && !document.hidden && (!hostTab || hostTab.classList.contains('active'));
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
    for(const group of section.querySelectorAll('.wb-filter-options')) pick(group,group.firstElementChild);
    stars.setAttribute('aria-pressed','false');
    start.value=end.value=search.value='';
    clearSearch.hidden=true;
    setHistoryCase(null);
  }
  get('reset-filters').onclick=()=>{
    if(view!=='receipts') start.value=end.value='';
    for(const group of (view==='receipts'?receiptFilters:taskFilters).querySelectorAll('.wb-filter-options')) {
      pick(group,group.firstElementChild);
    }
    filterButton.focus();void load();
  };
  for(const group of section.querySelectorAll('.wb-filter-options')) {
    group.onclick=e=>{
      const choice=e.target.closest('button');
      if(!choice || choice===selected(group)) return;
      pick(group,choice);void load();
    };
  }
  stars.onclick=()=>{
    stars.setAttribute('aria-pressed',String(stars.getAttribute('aria-pressed')!=='true'));
    void load();
  };
  tabs.onclick=e=>{
    const option=e.target.closest('button');
    if(option && option.value!==view) historyTab(option.value);
  };
  function historyTab(value) {
    const readOnly = wb.harness.readOnly();
    tabs.querySelector('[value=all]').hidden = readOnly;
    view=readOnly && value==='all' ? 'saved' : value;
    closeHistoryCase();showFilters(false);
    const isLog=view==='receipts';
    table.hidden=isLog;receipts.hidden=!isLog;
    receiptFilters.hidden=!isLog;taskFilters.hidden=isLog;
    states.hidden=view!=='all';stars.hidden=view!=='saved';
    const tab=tabs.querySelector('button[value="'+view+'"]');
    pick(tabs,tab);
    search.placeholder=isLog?'搜索操作、案号或日期':'搜索对话、案名或材料';
    search.setAttribute('aria-label','搜索'+tab.textContent);
    table.setAttribute('aria-label',wb.agentName(agent())+' · '+tab.textContent);
    const origin=restoring;
    restoring=null;
    void load(origin?.offset||0,false,false,origin);
  }
  function clearKeyword() {
    search.value='';clearSearch.hidden=true;search.focus();void load();
  }
  function queueSearch(event) {
    clearTimeout(searchTimer);clearTimeout(expiry);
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
    const expanded=Array.from(table.querySelectorAll('.wb-record-toggle[aria-expanded=true]'),b=>b.dataset.record).filter(Boolean);
    const version=screenVersion, expected=searchVersion+1;
    await load(offset);
    if(version!==screenVersion || expected!==searchVersion || !expanded.length) return;
    for(const b of table.querySelectorAll('.wb-record-toggle[aria-expanded=false]')) {
      if(expanded.includes(b.dataset.record)) b.click();
    }
  }
  refresh.onclick=refreshHistory;
  function splitLinks(item, archived=false) {
    const links=ctrl();
    for (const [label,parent] of [['打开拆分目录',false],['原件目录',true]]) {
      links.append(button(label,()=>api('pdf-open',{id:item.id,archived,parent}),'wb-link'));
    }
    return links;
  }
  function taskState(task) {
    if(task.interrupted) return 'failed';
    if(needsMe(task)) return 'pending';
    return task.running || ['waiting','reading'].includes(task.state)?'running':task.state;
  }
  function journalRow(item,title,subtitle,action,run) {
    const row=node('div','','wb-saved-row');
    const toggle=node('button','','wb-record-toggle');
    toggle.onclick=async ()=>{
      if(toggle.getAttribute('aria-busy')==='true') return;
      toggle.setAttribute('aria-busy','true');
      try { await run(toggle); }
      catch(error) { if(toggle.isConnected) window.showToast(error.message,'error'); }
      finally { toggle.removeAttribute('aria-busy'); }
    };
    const body=node('span','','wb-row-body');
    const heading=node('strong',title);
    heading.title=title;
    const meta=node('small',subtitle);meta.title=subtitle;
    body.append(heading,meta);
    const symbol=node('span','','wb-row-symbol');
    symbol.dataset.icon=item.workflow || ({custom:'notes',study:'research'})[item.kind] || item.kind;
    symbol.append(wb.icon(symbol.dataset.icon));
    toggle.append(symbol,body,wb.historyTime(item.created_at),node('span',action,'wb-row-action'));
    row.append(toggle);
    if(item.kind==='pdf_split' && !item.interrupted && (item.archived || item.state==='done')) row.append(splitLinks(item,!!item.archived));
    table.append(row);
    return toggle;
  }
  function liveRow(item) {
    const state=taskState(item);
    const label=wb.tasks.stateLabel(item);
    let action='查看详情';
    if(state==='pending') action=pendingAction(item);
    else if(item.can_continue) action='继续对话';
    else if(state==='running') action='查看进度';
    else if(state==='done') {
      action=item.workflow || item.receipt || item.kind==='pdf_split'?'查看成果':'查看对话';
      if(agent()==='workbuddy' && item.receipt?.filing_id) action='打开立案';
    }
    const save=item.save_error?'保存失败':item.saved_id?(item.drafting?'对话已存本机':'已存本机'):
      item.snapshot_id?'进度已存本机':state==='done' && !item.receipt?
      '临时保留至 '+new Date(Date.now()+item.remaining*1000).toTimeString().slice(0,5):'';
    const heading=item.subject||item.brief||item.title;
    const subtitle=[heading!==item.title && item.title,label,item.count && item.count+' 份材料',save,
      item.subject && item.brief].filter(Boolean).join(' · ');
    const toggle=journalRow(item,heading,subtitle,action,b=>openConversation(item.id,b));
    toggle.dataset.state=state;toggle.dataset.id=item.id;
  }
  function savedRow(item) {
    const details=node('section','','wb-sheet');
    details.hidden=true;
    const text=item.subject||item.brief||item.title;
    const days=item.star?'收藏期间保留':item.expires?new Date(item.expires*1000).toLocaleDateString()+' 到期':'长期保留';
    const action=!item.workflow && (item.has_chat || ['custom','study','research'].includes(item.kind))?'查看对话':'查看成果';
    const toggle=journalRow(item,(item.star?'★ ':'')+text,[text!==item.title && item.title,item.interrupted && '已中断','已存本机',days,item.subject && item.brief].filter(Boolean).join(' · '),action,async b=>{
      const label=b.querySelector('.wb-row-action');
      if (!details.hidden) {
        details.hidden=true;details.replaceChildren();label.textContent=action;
        b.setAttribute('aria-expanded','false');return;
      }
      const data=await api('saved',{id:item.id,process:true});
      if (!b.isConnected) return;
      details.hidden=false;label.textContent='收起';
      b.setAttribute('aria-expanded','true');
      if (wb.harness.readOnly()) {
        details.append(node('small','本机历史 · 只读。重新启用并授权后可续办。'),wb.tasks.savedConversation(data));
        if (data.draft_result?.plan) details.append(node('strong','起草方案 · 只读'),node('p',data.draft_result.plan));
        if (data.draft_version) details.append(node('small',data.draft_version.case_id?'已另存的文稿仍可在本案中查看。':'已另存的文稿仍可在本机文稿中查看。'));
        return;
      }
      const buttons=ctrl();
      async function change(op,value) {
        await api('modify',{id:data.id,revision:data.revision,op,value});
        if(b.isConnected) await load(offset);
      }
      buttons.classList.add('wb-history-actions');
      continueSaved(buttons,data,b);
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
      if(!data.drafting && !data.interrupted) extra.append(button('复用任务',()=>reuse(data)));
      if (agent()==='codex' && !data.interrupted) {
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
      conversation(details,data);
      b.scrollIntoView({block:'nearest'});
    });
    toggle.dataset.id=item.id;
    if(item.record_id) toggle.dataset.record=item.record_id;
    details.id='wb-saved-'+item.id;
    toggle.setAttribute('aria-expanded','false');
    toggle.setAttribute('aria-controls',details.id);
    table.append(details);
  }
  function validDate(value) {
    if(!value) return true;
    const parsed=new Date(value+'T00:00:00Z');
    return /^\d{4}-\d\d-\d\d$/.test(value) && !value.startsWith('0000') &&
      Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0,10)===value;
  }
  async function journalPage(query,at) {
    if(view==='receipts') {
      const choices={};
      for(const group of receiptFilters.children) choices[group.dataset.workbuddyFilter]=selected(group)?.value||'all';
      return wb.readActivity({query,case_id:historyCaseId,offset:at,limit:pageSize,...choices});
    }
    if(!validDate(start.value) || !validDate(end.value)) throw new Error('请按 YYYY-MM-DD 填写有效日期。');
    if(end.value && end.value<start.value) throw new Error('截止日期不能早于起始日期。');
    const type=selected(types);
    const kind=type.value==='all'?'':wb.action(type.value)?.workflow?'custom':type.value;
    const title=kind==='custom'?type.textContent:'';
    const params={case_id:historyCaseId,query,kind,task_title:title,from:start.value,to:end.value};
    if(view==='saved') return api('history',{...params,star:stars.getAttribute('aria-pressed')==='true',offset:at});
    const state=selected(states).value;
    const version=searchVersion;
    const tasks=await api('journal',query?{query}:undefined);
    if(version!==searchVersion) return;
    const items=tasks.items.filter(task=>{
      const day=task.created_at.slice(0,10);
      return (state==='all'||taskState(task)===state) && (!kind||kind===task.kind) && (!title||title===task.title) &&
        (!historyCaseId||historyCaseId===task.case_id) && day>=start.value && (!end.value||day<=end.value);
    });
    // A task can enter a currently empty “待我处理” view without a navigation.
    const moving=tasks.items.some(task=>task.running || ['waiting','reading'].includes(task.state));
    // Live tasks come first. Saved copies are excluded before applying the archive offset.
    const page=items.slice(at,at+pageSize);
    let more=items.length>at+pageSize;
    if(!more && ['all','done','failed'].includes(state)) {
      const saved=await api('history',{...params,...(state==='all'?{}:{state}),omit_active:true,offset:Math.max(0,at-items.length)});
      more=saved.next_offset!=null || page.length+saved.items.length>pageSize;
      for(const item of saved.items.slice(0,pageSize-page.length)) page.push({...item,archived:true});
    }
    return {items:page,moving,next_offset:more?at+pageSize:null};
  }
  function emptyMessage(filtered) {
    if(filtered) {
      message.textContent=historyCaseId?'该案件没有匹配记录。':search.value.trim()?'未找到匹配记录。':'没有符合条件的记录。';
      message.append(button('清空条件',()=>{
        resetFilters();search.focus();void load();
      },'wb-link'));
      if(search.value.trim()) message.append(button(view==='receipts'?'搜索任务对话':'搜索操作明细',
        ()=>historyTab(view==='receipts'?'all':'receipts'),'wb-link'));
    } else if(view==='receipts') message.textContent='还没有操作记录。';
    else if(view==='saved') message.textContent='还没有本机保存的成果。可在任务完成后点「保存结果」。';
    else {
      message.textContent='暂无可查看的对话。临时任务到期前可用「保存结果」保留问答。';
      message.append(button('查看操作明细',()=>historyTab('receipts'),'wb-link'));
    }
  }
  function clearResults() {
    liveKey='';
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
    const log=view==='receipts', saved=view==='saved';
    const target=log?list:table;
    offset=at;
    const query=search.value.trim();
    const filtered=activeFilters() || query || historyCaseId ||
      (saved?stars.getAttribute('aria-pressed')==='true':!log && selected(states).value!=='all');
    refresh.disabled=true;
    if(!background) {
      target.setAttribute('aria-busy','true');
      message.textContent='正在读取…';
    }
    try {
      const data=await journalPage(query,at);
      if(version!==searchVersion) return;
      if(!Array.isArray(data.items)) throw new Error('未能读取记录，请刷新后重试。');
      if(!data.items.length && at) return load(Math.max(0,at-pageSize),true);
      const focused=table.contains(document.activeElement) && document.activeElement.dataset.id;
      if(view==='all') {
        const until=Math.min(...data.items.map(t=>t.archived?
          (t.expires?t.expires*1000-Date.now()+1000:Infinity):t.remaining*1000+1000));
        if(data.moving || Number.isFinite(until)) expiry=setTimeout(refreshLive,Math.min(2147483647,data.moving?4000:Infinity,until));
        const key=JSON.stringify([data.next_offset,...data.items.map(t=>[t.id,t.subject,t.state,t.phase,t.draft_status,
          t.running,t.can_continue,t.count,t.saved_id,t.snapshot_id,t.interrupted,t.save_error,t.expires,t.star,t.brief])]);
        if(background && key===liveKey) return;
        liveKey=key;
        // Leave open saved conversations mounted when a different task changes state.
        const keep=new Set(data.items.filter(t=>t.archived).map(t=>t.id));
        for(const row of table.querySelectorAll(':scope > .wb-saved-row')) {
          const b=row.firstElementChild;
          if(b.dataset.state || !keep.has(b.dataset.id)) {
            if(!b.dataset.state) row.nextElementSibling?.remove();
            row.remove();
          }
        }
      }
      message.replaceChildren();
      if(log) {
        const categories=get('activity-categories');
        if(data.categories && !categories.childElementCount) {
          fillOptions(categories,Object.entries(data.categories));categories.hidden=false;
        }
        list.replaceChildren(...data.items.map(item=>wb.activityRow(item)));
      } else if(saved) {
        data.items.forEach(item=>savedRow({...item,archived:true}));
        const nextExpiry=Math.min(...data.items.map(t=>t.expires?t.expires*1000-Date.now():Infinity));
        if(Number.isFinite(nextExpiry)) expiry=setTimeout(()=>load(at),Math.min(2147483647,Math.max(0,nextExpiry)+1000));
      } else {
        const firstSaved=table.firstElementChild;
        for(const item of data.items) {
          if(!item.archived) {
            liveRow(item);
            if(firstSaved) table.insertBefore(table.lastElementChild,firstSaved);
          } else if(!document.getElementById('wb-saved-'+item.id)) savedRow(item);
        }
        if(focused) (Array.from(table.querySelectorAll('[data-id]')).find(b=>b.dataset.id===focused) || selected(states)).focus({preventScroll:true});
      }
      if(!data.items.length) emptyMessage(filtered);
      nextOffset=data.next_offset;
      pagination.hidden=!at && nextOffset==null;
      pagination.querySelector('p').textContent='第 '+(at+1)+'–'+(at+data.items.length)+' 条';
      previous.disabled=!at;next.disabled=nextOffset==null;
      if(origin) {
        const anchor=Array.from(target.querySelectorAll('.wb-record-toggle')).find(b=>b.dataset.id===origin.anchor);
        window.scrollTo(0,origin.scroll);
        (anchor || document.getElementById(history)).focus({preventScroll:true});
        anchor?.scrollIntoView({block:'nearest'});
      } else if(paging) {
        const heading=document.getElementById(history);
        heading.focus({preventScroll:true});heading.scrollIntoView({block:'start'});
      }
    } catch(error) {
      if(version===searchVersion) {
        liveKey='';
        table.replaceChildren();message.textContent=error.message;
      }
    } finally {
      if(version===searchVersion) {
        refresh.disabled=false;
        target.setAttribute('aria-busy','false');
      }
    }
  }
  function moreTasks(firstHidden) {
    resetFilters();
    view=firstHidden?.past?(firstHidden.archived?'saved':'receipts'):'all';
    wb.showPage(history);
  }
  function page(id,current,enabled) {
    ++screenVersion;
    clearResults();
    hidePreview();closeSheet();closeHistoryCase();
    if(id!==quick || historyAgent!==current) {
      historyOrigin=null;
      get('detail')?.querySelectorAll('.wb-history-back,.wb-trace-toggle,:scope > .wb-linked-trace').forEach(el=>el.remove());
    }
    if(historyAgent!==current) {
      restoring=null;
      resetFilters();historyAgent=current;
      types.replaceChildren();
    }
    bridge.hidden=true;bridge.replaceChildren();
    if(id===history) {
      if(!enabled) view=wb.harness.readOnly() ? 'saved' : 'receipts';
      if(!types.childElementCount) fillTypes();
      historyTab(view);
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
  wb.workspace={read,page,historyBack,moreTasks,refreshHistory,continueSaved,closeSheet,splitLinks,activityActions,retention,sent,hasPreference:()=>privateOnce.has(agent())||Object.hasOwn(periods,read('keep',null)),attention,actions,needsMe,preview,hidePreview,followup,toolDetails};
})();
