// Only the local, authorized preset library receives files. No task is prepared here.
(() => {
  const uses={layout:'仅套版式',both:'行文与版式',writing:'仅仿行文'};
  function mount(host,agent,ui,connect,toolbar) {
    const {node,box,row,note,copy,button,toggle,select,icon,badge}=ui;
    const controller=new AbortController();
    const name=window.StellaTaskCenter.agents[agent].name;
    let presets, documents, kinds, skills, shared, shared_exists, personal_count;
    function accept(result) {
      ({presets,shared=false,shared_exists=false,personal_count=0}=result);
      toolbar.hidden=shared;
    }
    function notify(switched=false) {
      const detail={agent,shared,switched};
      // No file names or content in cross-window messages.
      if (typeof BroadcastChannel==='function') {
        const channel=new BroadcastChannel('apex:pleading-presets');
        channel.postMessage(detail);
        channel.close();
      } else {
        const frame=document.querySelector('iframe.workbuddy-frame');
        frame?.contentWindow.dispatchEvent(new CustomEvent('apex:pleading-presets',{detail}));
      }
    }
    async function request(operation,form) {
      const headers={'X-Stella-Tasks':'1'};
      if (!form) headers['Content-Type']='application/json';
      const response=await fetch('/api/'+agent+'/tasks/pleading-'+operation,{
        method:'POST',headers,body:form||'{}',cache:'no-store',signal:form?undefined:controller.signal
      });
      const data=await response.json().catch(()=>null);
      if (!response.ok || !data?.presets) throw new Error(typeof data?.detail==='string'?data.detail:'未能读取或保存范本，请检查本机连接。');
      return data;
    }
    function skillName(id) {
      if (!id) return '';
      const entry=skills.find(skill=>skill.id===id);
      return entry ? entry.source+' · '+(entry.source==='Stella'&&entry.detail||entry.name) :
        id.startsWith('named:')?id.slice(6):'原技能暂不可用';
    }
    function sharing() {
      const label='所有 AI 共用一套范本';
      const description=shared?'所有已授权的 AI 使用本机同一套范本。关闭后恢复各自的设置，共用范本会保留。':
        shared_exists?'开启后，本机已授权的 AI 账号将恢复使用上次的共用范本。':'开启后，本机已授权的 AI 账号可使用同一套范本，各自原有的设置会保留。';
      const feedback=note('');
      feedback.setAttribute('role','status');
      feedback.hidden=true;
      const choices=box('tcp-stack tcp-seed');
      choices.hidden=true;
      const change=async seed=>{
        const form=new FormData();
        form.append('options',JSON.stringify({set_shared:!shared,shared,seed}));
        host.inert=true;
        feedback.hidden=false;
        feedback.textContent='正在切换范本…';
        try {
          const result=await request('presets',form);
          shared=result.shared;
          notify(true);
          if (!host.isConnected) return;
          accept(result);
          list();
          host.inert=false;
          host.querySelector('[role=switch]')?.focus({preventScroll:true});
        } catch(error) {
          feedback.classList.add('tcp-error');
          feedback.textContent=error.message;
        } finally { host.inert=false; }
      };
      const control=toggle(label,shared,()=>{
        if (!shared && !shared_exists && personal_count) {
          choices.hidden=false;
          control.disabled=true;
          const cancel=button('取消',()=>{choices.hidden=true;control.disabled=false;control.focus();},'tcp-link');
          const copyCurrent=button('沿用 '+name+' 的范本',()=>change(true),'tcp-primary');
          choices.replaceChildren(note('可复制 '+name+' 已有的 '+personal_count+' 类范本和可共用的 Stella 技能。客户端专属技能仍保留在原设置中。'),
            box('tcp-doc-actions',cancel,button('从空白开始',()=>change(false)),copyCurrent));
          copyCurrent.focus();
        } else void change(false);
        return false;
      });
      return box('tcp-card tcp-sharing',row(badge('share'),copy(label,description),control),choices,feedback);
    }
    function list(message='',returnTo) {
      const rows=box('tcp-library');
      const batch=button('批量设置',()=>edit(),'tcp-primary');
      batch.prepend(icon('models'));
      const hint=shared?'支持 Stella 通用技能。参考原文需在起草时手动选用。':
        '保存在本机的 '+name+' 当前账号下。同一套范本可用于多种文书。';
      const info=copy(shared?'共用范本与写作技能':'写作技能与 Word 范本',message||hint);
      if(message) info.lastChild.setAttribute('role','status');
      const count=kinds.filter(id=>presets[id]?.names?.length||presets[id]?.skill).length;
      info.firstChild.append(node('span',count+' / '+kinds.length,'tcp-count'));
      const title=row(info,batch);
      for(const id of kinds) {
        const saved=presets[id];
        const files=saved?.names||[];
        const description=[files.length?files.length+' 份 · '+uses[saved.reference]:skillName(saved?.skill),
          (files.length||saved?.skill)?(saved.auto_apply?'自动应用':'起草时选用'):''].filter(Boolean).join(' · ');
        const item=button('',()=>edit(id),'tcp-document');
        item.dataset.kind=id;
        item.setAttribute('aria-label','设置'+documents[id]+'范本');
        const text=node('span','','tcp-copy');
        text.append(node('strong',documents[id]));
        if(description) {
          item.classList.add('is-set');
          item.setAttribute('aria-description',description);
          item.title=[documents[id],...files,skillName(saved.skill),description].filter(Boolean).join(' · ');
          text.append(node('small',description));
        }
        item.append(icon('documents'),text,icon(description?'edit':'add'));
        rows.append(item);
      }
      const library=box('tcp-section',title,rows);
      host.replaceChildren(sharing(),library);
      if (message) title.scrollIntoView({block:'nearest'});
      if (returnTo) {
        const trigger=Array.from(rows.children).find(item=>item.dataset.kind===returnTo)||batch;
        trigger.focus({preventScroll:true});
        trigger.scrollIntoView({block:'nearest'});
      }
    }
    function edit(source) {
      const saved=presets[source];
      const targets=new Set(source?[source]:[]);
      const files=(saved?.names||[]).map((name,index)=>({name,preset:saved.stamp,index}));
      let anchor=files[saved?.layout_index], reference=saved?.reference||'layout';
      let automatic=saved?saved.auto_apply:true;
      let skill;
      const title=(shared?'所有 AI 共用 · ':'')+(source?documents[source]:'批量设置');
      const cancel=()=>list('',source||'batch');
      const back=button('返回列表',cancel,'tcp-link');
      back.prepend(icon('back'));
      const head=row(copy(title),back);
      const panel=box('tcp-stack tcp-editor');
      const status=note('');
      status.setAttribute('role','status');
      const fail=message=>{
        status.classList.add('tcp-error');
        status.textContent=message;
        status.scrollIntoView({block:'nearest'});
      };
      const picker=node('input');
      picker.type='file'; picker.hidden=true; picker.accept='.doc,.docx'; picker.multiple=true;
      const upload=button('上传范本',()=>picker.click());
      const samples=box('tcp-samples');
      const usage=select('范本用途',Object.entries(uses),reference,value=>{
        reference=value;
        paint();
      });
      usage.disabled=!shared && agent==='kimi';
      const usageLabel=copy('范本用途');
      const guidance=node('small');
      usageLabel.append(guidance);
      const useRow=row(usageLabel,usage);
      const follow=toggle('起草时自动应用',automatic,v=>{automatic=v;});
      const autoRow=row(copy('起草时自动应用','自动套用所选版式和可用技能。关闭后，起草时点击「用常用搭配」再使用。'),follow);
      const choices=[['keep',saved?.skill?'保留各自技能 · 当前为 '+skillName(saved.skill):'保留各文书原有技能'],['','不指定技能'],
        ...skills.filter(entry=>!shared||entry.source==='Stella').map(entry=>[entry.id,skillName(entry.id)])];
      const selectSkill=select('写作技能',choices,'keep',v=>{skill=v==='keep'?undefined:v;paint();});
      const skillRow=row(copy('写作技能',shared?'共用时可选 Stella 技能。客户端专属技能可在起草时单独选择。':'选择新技能会应用到全部选中文书。'),selectSkill);
      const flags=box('tcp-kinds');
      const checked=node('strong');
      const all=button('全选',()=>{
        const clear=targets.size===kinds.length;
        for(const id of kinds) clear?targets.delete(id):targets.add(id);
        paint();
      },'tcp-link');
      for (const id of kinds) {
        const b=button(documents[id],()=>{
          if (targets.has(id)) targets.delete(id); else targets.add(id);
          paint();
        },'tcp-choice');
        b.dataset.kind=id;
        b.setAttribute('aria-label',documents[id]);
        flags.append(b);
      }
      const apply=button('保存',()=>save(false),'tcp-primary');
      const actions=box('tcp-doc-actions',button('取消',cancel),apply);
      const confirm=box('tcp-stack');
      const replace=button('替换全部',()=>{picker.dataset.replace='1';picker.click();},'tcp-link');
      upload.onclick=()=>{delete picker.dataset.replace;picker.click();};
      const hasOriginal=()=>files.length>0&&reference!=='layout';
      function paint() {
        status.textContent='';
        confirm.hidden=true;
        actions.hidden=false;
        upload.textContent=files.length?'继续添加':'上传范本';
        upload.prepend(icon('upload'));
        replace.hidden=!files.length;
        samples.replaceChildren();
        for(const [index,file] of files.entries()) {
          const item=row(icon('documents'),node('span',file.name,'tcp-file'));
          if(files.length>1&&reference!=='writing') {
            const pin=button(anchor===file?'已选排版':'按这份排版',()=>{anchor=anchor===file?null:file;paint();},'tcp-link');
            pin.setAttribute('aria-pressed',String(anchor===file));
            item.append(pin);
          }
          const remove=button('移除',()=>{
            if (anchor===file) anchor=null;
            files.splice(index,1);
            paint();
          },'tcp-link');
          remove.setAttribute('aria-label','移除范本 '+file.name);
          item.append(remove);
          samples.append(item);
        }
        useRow.hidden=!files.length;
        guidance.textContent=hasOriginal()?'须在起草时手动选用。原文未脱敏，可能发送至云端。隔离模式仅在本机提取版式。':
          '仅套版式时，Stella 在本机提取格式，不向智能体发送范本正文。';
        autoRow.hidden=!!hasOriginal();
        follow.setAttribute('aria-checked',String(automatic));
        for(const b of flags.children) b.setAttribute('aria-pressed',String(targets.has(b.dataset.kind)));
        checked.textContent='适用文书 · 已选 '+targets.size+' / '+kinds.length;
        all.textContent=targets.size===kinds.length?'清空选择':'全选';
        apply.textContent=targets.size>1?'应用到 '+targets.size+' 种文书':'保存设置';
        apply.disabled=!targets.size || (!files.length&&!skill&&![...targets].some(id=>presets[id]));
      }
      picker.onchange=()=>{
        const batch=Array.from(picker.files);
        picker.value='';
        if (!batch.length) return;
        if(batch.some(f=>!f.size||f.size>16*1024**2||!/[.]docx?$/i.test(f.name))) return fail('请选择非空的 DOC 或 DOCX 文件，每份不超过 16 MiB。');
        const replaceAll=!!picker.dataset.replace;
        const bytes=(replaceAll?[]:files).reduce((total,item)=>total+(item.file?.size||0),0);
        if (bytes+batch.reduce((total,f)=>total+f.size,0)>64*1024**2) return fail('上传的范本合计超过 64 MiB，请减少文件。');
        if (replaceAll) { files.length=0; anchor=null; }
        files.push(...batch.map(file=>({file,name:file.name})));
        paint();
      };
      async function save(confirmed) {
        const overwritten=[...targets].filter(id=>presets[id]);
        if(!confirmed&&overwritten.length) {
          const warning=note('将'+(files.length?'替换':'清除')+overwritten.map(id=>'「'+documents[id]+'」').join('、')+'原有的范本。'+
            (skill===undefined?'各文书原有技能保留。':skill?'同时更新所选技能。':'同时移除已选技能。')+'已有文稿不受影响。');
          const proceed=button('确认保存',()=>save(true),'tcp-primary');
          confirm.replaceChildren(warning,box('tcp-doc-actions',button('返回修改',paint),proceed));
          confirm.hidden=false;
          actions.hidden=true;
          proceed.focus();
          return;
        }
        const form=new FormData();
        let count=0;
        const refs=files.map(entry=>{
          if(!entry.file) return {preset:entry.preset,index:entry.index};
          form.append('sample',entry.file,entry.name);
          return {sample:count++};
        });
        form.append('options',JSON.stringify({shared,source,samples:refs,skill,reference,
          layout_index:reference!=='writing'&&anchor?files.indexOf(anchor):null,
          auto_apply:!!automatic&&!hasOriginal(),
          targets:Object.fromEntries([...targets].map(id=>[id,presets[id]?.stamp||null]))}));
        panel.inert=head.inert=true;
        status.classList.remove('tcp-error');
        status.textContent='正在本机核对并保存…';
        try {
          const result=await request('presets',form);
          notify();
          if (!host.isConnected) return;
          accept(result);
          list('已更新 '+targets.size+' 种文书的设置。');
        } catch(error) {
          fail(error.message);
        } finally { panel.inert=head.inert=false; }
      }
      const uploadRow=row(copy('Word 范本','可多选 DOC 或 DOCX，每份不超过 16 MiB，合计不超过 64 MiB。'),
        box('tcp-doc-actions',replace,upload,picker));
      const filesAndUsage=box('tcp-card tcp-files',uploadRow,samples,useRow,skillRow,autoRow);
      const selection=box('tcp-card tcp-selection',box('tcp-doc-head',checked,all),flags);
      panel.append(filesAndUsage,selection,status,actions,confirm);
      host.replaceChildren(box('tcp-section',head,panel));
      paint();
      head.scrollIntoView({block:'nearest'});
      upload.focus({preventScroll:true});
    }
    async function load() {
      host.replaceChildren(note('正在读取 '+name+' 的写作技能与范本…'));
      try {
        const result=await request('skills');
        if(!host.isConnected) return;
        ({documents,skills}=result);
        accept(result);
        kinds=Object.keys(documents).filter(id=>!['folder','custom'].includes(id));
        list();
      } catch(error) {
        if(!controller.signal.aborted) host.replaceChildren(box('tcp-card',row(copy('暂时无法读取 '+name+' 的范本',error.message),
          button('重新读取',load),button('连接与权限',connect,'tcp-link'))));
      }
    }
    void load();
    return ()=>controller.abort();
  }
  window.StellaTaskPleadingSettings={mount};
})();
