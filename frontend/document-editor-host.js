// Loaded only on demand. The task account owns the document, independently of the suggested editor.
const limit = 16 * 1024 ** 2;
function base64(bytes) {
  return new Promise((resolve,reject)=>{
    const reader = new FileReader();
    reader.onload = ()=>resolve(reader.result.split(',')[1]);
    reader.onerror = ()=>reject(Error('无法读取待保存的文书。'));
    reader.readAsDataURL(new Blob([bytes]));
  });
}
async function requestDraft(base, operation, payload) {
  const response = await fetch(base+'/pleading-'+operation,{
    method:'POST',cache:'no-store',headers:{'X-Stella-Tasks':'1','Content-Type':'application/json'},
    body:JSON.stringify(payload)
  });
  if(!response.ok) throw Error((await response.json().catch(()=>null))?.detail||'无法读取文稿，请核对本机连接。');
  return response;
}

// Reload only by the original account and exact version. The stored reference
// never supplies a URL, filename, document body or authorization.
export async function reopenDraft({agentKey, case_id, version_id, kind, id}) {
  const agents=window.StellaTaskCenter?.agents;
  if(!agents || !Object.hasOwn(agents,agentKey) || !Number.isSafeInteger(case_id) || case_id<0 ||
     typeof version_id!=='string' || !version_id || typeof kind!=='string' || (id && typeof id!=='string')) {
    throw Error('文稿来源已失效，请从任务中心重新打开。');
  }
  const base='/api/'+agentKey+'/tasks';
  const args={case_id,version_id,...(id?{id}:{})};
  const info=await (await requestDraft(base,'load',args)).json();
  if(info.id!==version_id || info.case_id!==case_id || !info.documents?.[kind]?.file) {
    throw Error('文稿版本已变化，请从任务中心重新打开。');
  }
  return {agent:agents[agentKey].name,agentKey,base,kind,info,args};
}

function session({file, agent, agentKey, info, args, kind, base, onSaved, onVersion, onError}, dispose) {
  const taskDraft = !file && !!args?.version_id;
  const versions = [];
  let original, counter = 0;
  function hold(bytes, label) {
    const v = String(++counter);
    versions.unshift({v,label,bytes});
    let total = 0;
    const overflow = versions.findIndex(({bytes})=>(total+=bytes.byteLength)>64*1024**2);
    versions.splice(Math.min(10, overflow<0?versions.length:overflow));
    return {v,label};
  }
  const task=(operation,payload)=>requestDraft(base,operation,payload);
  return {
    agent,agentKey:agentKey||agent,taskDraft,kind,onVersion,
    reloadReference(row){
      if(taskDraft && row) return {agentKey:this.agentKey, case_id:row.case_id, version_id:row.id, kind,
        ...(!row.saved && args.id ? {id:args.id} : {})};
    },
    get temporary(){return !info?.saved},
    get local(){return !!info?.local},
    title:(file?.name||info.documents[kind].file).split('/').pop().replace(/\.docx$/i,''),
    async versions(){
      if(file) return versions.map(({v,label})=>({v,label}));
      if(!info.saved) return [{v:args.version_id,label:'初始副本'}];
      const response=await task('history',{case_id:args.case_id,series:info.series});
      return (await response.json()).items.filter(row=>row.series===info.series)
        .map(row=>({v:row.id,label:'版本 '+row.version,time:row.date.replace('T',' ')}));
    },
    async read(version) {
      if(file && version) {
        const row=versions.find(r=>r.v===version.v);
        if(!row) throw Error('临时版本已释放，请重新选择。');
        return {...version,bytes:row.bytes.slice()};
      }
      if(file){
        const bytes=new Uint8Array(await file.arrayBuffer());
        return {...hold(bytes,'初始副本'),bytes:bytes.slice()};
      }
      const v=version?.v||args.version_id;
      const payload={...args,version_id:v};
      // History rows omit the document list. Keep the selected version's
      // metadata and digest together, including when returning to an older one.
      const selected=v===args.version_id?info:await (await task('load',payload)).json();
      const response=await task('editor',{...payload,kind});
      const bytes=new Uint8Array(await response.arrayBuffer());
      if(!selected.saved)original=bytes.slice();
      return {v,bytes,info:selected,label:selected.saved?'版本 '+selected.version:'初始副本',
        hash:response.headers.get('X-Document-Hash')};
    },
    async save(bytes,current,hash) {
      // Preserve the exact DOCX when keeping an untouched temporary result.
      bytes??=original;
      if(!bytes?.byteLength||bytes.byteLength>limit) throw Error('保存支持 16 MiB 以内的文书，请先导出 DOCX。');
      if(file) return hold(bytes.slice(),'暂存 '+counter);
      if(!current.hash) throw Error('缺少原版本校验信息，请先导出 DOCX。');
      if(current.info.saved && current.hash===hash) return current;
      const response=await task('revise',{...args,version_id:current.v,editor_sha256:current.hash,
        ...(!info.saved?{local:true}:{}),replacement:kind,blob:await base64(bytes)});
      info=await response.json();
      original=null;
      // The task id only authorizes the temporary source, never the new copy.
      args={case_id:info.case_id,version_id:info.id};
      try{await onSaved?.(info)}
      catch{onError?.('文书已保存，请刷新任务中心查看新版。')}
      return {v:info.id,label:'版本 '+info.version,info,hash};
    },
    close:dispose
  };
}

export function openEditor(options, tab) {
  const file=options.file;
  if(file && (!file.size||file.size>limit||!(/\.docx$/i).test(file.name))) throw Error('请选择 16 MiB 以内的 DOCX。');
  const source=window.frameElement;
  const fromTasks=source?.classList.contains('workbuddy-frame');
  if(fromTasks && window.parent.openDocumentEditorTab) {
    return window.parent.openDocumentEditorTab(source,options).catch(()=>options.onError?.('无法打开文书，请刷新 Stella 后重试。'));
  }
  const page=fromTasks?window.parent.document:document;
  // Keep the article below Stella's tabs and beside its sidebar.
  const workspace=options.article && page.querySelector('#edit-body-modal .body-editor-modal');
  const mount=tab?.mount || workspace || page.body;
  if(mount.querySelector('iframe[data-stella-editor]:not([hidden])')) return;
  const focus=tab?.focus || document.activeElement, frame=page.createElement('iframe');
  frame.title=options.article?'Stella 文章 Word 编辑':'Stella 文书编辑';
  frame.dataset.stellaEditor='';
  if(options.article){
    frame.dataset.articleId=options.article.id;
    frame.dataset.loading='';
  }
  if(tab)frame.className='tab-iframe';
  else Object.assign(frame.style,{position:workspace?'absolute':'fixed',inset:0,zIndex:2147483646,border:0,width:'100%',height:'100%',background:'var(--apex-surface-solid, white)'});
  // Use the active workspace, including changes made while this tab is hidden.
  // The shared theme script handles broadcasts. The host also knows about
  // direct appearance changes which have not been persisted or broadcast.
  const root=page.documentElement;
  function syncAppearance(){
    const doc=frame.contentDocument;
    if(!doc?.body)return;
    const dark=root.classList.contains('dark-mode');
    doc.documentElement.classList.toggle('dark-mode',dark);
    doc.body.classList.toggle('dark-mode',dark);
    doc.defaultView.applyKnowledgeColorTheme?.(root.dataset.colorTheme);
  }
  const appearance=(options.article || tab) && new MutationObserver(syncAppearance);
  appearance?.observe(root,{attributeFilter:['class','data-color-theme']});
  const hidden=[...mount.children].filter(e=>!e.inert && !['SCRIPT','STYLE','LINK'].includes(e.tagName)
    && !e.matches('iframe[data-stella-editor]'));
  function visible(show){
    // Reparenting the iframe destroys its document and its undo history.
    frame.hidden=!show;
    const active=show && !frame.hasAttribute('data-loading');
    hidden.forEach(e=>e.inert=active);
    if(active)frame.focus({preventScroll:true});
  }
  function dispose(fromTab=false) {
    if(!frame.stellaDocument)return;
    appearance?.disconnect();
    window.removeEventListener('pagehide',dispose);
    const active=!frame.hidden;
    if(active)visible(false);
    frame.remove();
    delete frame.stellaDocument;
    options.article?.disposed?.();
    if(tab && !fromTab)tab.close();
    if(!fromTab&&active&&focus?.isConnected)focus.focus({preventScroll:true});
  }
  frame.stellaDocument=options.article ? {
    article:options.article, title:options.article.title, temporary:false,
    close(){dispose();options.article.close();}
  } : session(options,dispose);
  frame.stellaDocument.reloadPosition=options.reloadPosition;
  if(frame.stellaDocument.taskDraft && options.onContinue){
    frame.stellaDocument.continueRevision=async ({info,hash})=>{
      if(!info?.saved||!hash)throw Error('请重新打开已保存的文稿，再交给 AI 续改。');
      // A standalone task center is inert underneath the editor. Release it
      // before the callback focuses the new request, restoring it on failure.
      if(!tab)visible(false);
      try{
        const opened=await options.onContinue({info,kind:options.kind,sha256:hash});
        if(opened===false)throw Error('未能打开续改要求，请重试。');
        if(!tab)dispose(true);
      }catch(error){
        if(!tab)visible(true);
        throw error;
      }
    };
  }
  if(tab && typeof page.defaultView.toggleTheme==='function'){
    frame.stellaDocument.toggleTheme=()=>page.defaultView.toggleTheme();
  }
  frame.onload=()=>{
    if(!frame.stellaDocument)return;
    // The frame's theme bootstrap runs again at DOMContentLoaded. Apply
    // the workspace override after it, before revealing the article.
    if(tab || options.article)syncAppearance();
    const onKeydown=tab?.onKeydown || options.article?.onKeydown;
    if(onKeydown)frame.contentDocument?.addEventListener('keydown',onKeydown,true);
    if(!frame.contentDocument?.getElementById('close')) {
      dispose();
      options.onError?.('无法加载文书编辑器，请刷新 Stella 后重试。');
    } else if(!frame.stellaDocument?.ready) {
      if(options.article){
        dispose();
        options.onError?.('文章编辑器未能启动，请刷新 Stella 后重试。');
        return;
      }
      const close=frame.contentDocument.getElementById('close');
      close.hidden=false;
      close.onclick=()=>dispose();
      frame.contentDocument.querySelector('.studio').before(frame.contentDocument.getElementById('status'));
      frame.contentDocument.getElementById('status').textContent='编辑器未能启动，请关闭后刷新 Stella。';
    } else if(options.article){
      delete frame.dataset.loading;
      if(!frame.hidden)visible(true);
    }
  };
  frame.src='/static/document-editor/index.html';
  if(tab || options.article){
    page.body.classList.remove('work-sidebar-expanded');
    page.defaultView.collapseSidebar?.();
  }
  mount.append(frame);
  visible(true);
  if(!tab)window.addEventListener('pagehide',dispose,{once:true});
  const hasChanges=()=>!!frame.stellaDocument?.hasChanges?.();
  if(tab)return {hasChanges,requestClose:()=>frame.stellaDocument?.requestClose?.(),dispose:()=>frame.stellaDocument?.close(true)};
  if(options.article)return {visible,dispose,hasChanges,isSaving:()=>!!frame.stellaDocument?.isSaving?.()};
}
