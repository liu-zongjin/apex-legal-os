// The case panel and task center share one explicit, revision-bound handoff.
(() => {
  const recipients = {codex:'Codex', workbuddy:'WorkBuddy', kimi:'Kimi', harness:'DeepSeek Harness'};
  const periods = {always:'长期保存', '7':'保存 7 天', '30':'保存 30 天', '':'仅临时使用'};
  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  function button(text, click, primary=false) {
    const b = element('button', text, primary ? 'btn-primary' : 'btn-secondary');
    b.type = 'button';
    b.onclick = click;
    return b;
  }
  function panel(title) {
    const view = element('dialog', '', 'organizer-agent-panel');
    view.setAttribute('aria-label', title);
    const heading=element('h2',title);
    heading.tabIndex=-1;
    heading.autofocus=true;
    view.append(heading);
    view.addEventListener('keydown', event => {
      if (event.key === 'Escape') event.stopPropagation();
    });
    document.body.append(view);
    return view;
  }
  let closePicker;
  function pickCase(agent) {
    if (!Object.hasOwn(recipients, agent)) return;
    const grid=document.getElementById('wb-grid');
    if(!grid) return;
    closePicker?.(false);
    const source=document.activeElement;
    const view=element('section','','organizer-agent-panel');
    view.setAttribute('aria-label','整理案件文件夹');
    const heading=element('header');
    const cancel=button('取消',()=>closePicker());
    heading.append(element('h3','选择要整理的案件'),cancel);
    const search=element('input','','form-input');
    search.type='search';
    search.autocomplete='off';
    search.placeholder='查找已绑定文件夹的案件';
    search.setAttribute('aria-label',search.placeholder);
    const menu=element('div');
    view.append(heading,element('p', '由 '+recipients[agent]+' 协助整理。任务中心的草稿和附件不会随本次整理发送。'),search,menu);
    grid.before(view);
    const picker=ApexCasePicker.attach({
      input:search, menu, inline:true, detailed:true, layout:'association', filter:item=>item.folder_bound===true,
      onSelect(item) {
        if(item.folder_bound!==true||!view.isConnected) return;
        closePicker();
        if(document.body.dataset.agent!==agent) return;
        window.StellaOrganizerEntry.open({caseId:Number(item.id),title:ApexCasePicker.caseName(item),agent});
      }
    });
    const observer=new MutationObserver(()=>{
      if(document.body.dataset.agent!==agent) closePicker?.(false);
    });
    observer.observe(document.body,{attributes:true,attributeFilter:['data-agent']});
    closePicker=(restore=true)=>{
      observer.disconnect();
      picker.destroy();
      view.remove();
      closePicker=null;
      if(restore&&source?.isConnected) source.focus({preventScroll:true});
    };
    view.addEventListener('keydown',event=>{
      if(event.key==='Escape'&&!event.isComposing) {
        event.stopPropagation();
        event.preventDefault();
        closePicker();
      }
    });
    view.scrollIntoView({block:'nearest'});
    search.focus({preventScroll:true});
  }
  // Filtering only affects the display. Keep the original ordinal on every row,
  // even when two nested folders contain files with the same name.
  function manifest(host,paths) {
    const skipped=['排除项目','跳过的项目'].includes(host.getAttribute('aria-label'));
    const normalize=text=>text.normalize('NFKC').replaceAll('\\','/').toLowerCase();
    const split=path=>{
      const at=Math.max(path.lastIndexOf('/'),path.lastIndexOf('\\'));
      return {name:path.slice(at+1),folder:at<0?'':path.slice(0,at)};
    };
    const records=paths.map((value,index)=>{
      const text=typeof value==='string';
      const nameOnly=text?value.endsWith('（仅名称）'):value.nameOnly;
      const src=text?(nameOnly?value.slice(0,-5):value):value.src;
      const dst=text?'':value.dst||'';
      const reason=text?'':value.reason||'';
      const {name,folder}=split(src);
      const target=split(dst);
      return {index,src,dst,reason,nameOnly,name,folder,target:target.folder,
        label:dst?src+' → '+dst:reason?src+' · '+reason:src,
        search:normalize([src,dst,reason].join(' '))};
    });
    const changed=records.some(item=>item.dst);
    const root=element('section','','org-manifest apf-picker');
    const bar=element('div','','org-mf-tools');
    const field=element('label','','org-mf-find apf-search');
    field.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 5 5"/></svg>';
    const search=element('input');
    search.type='search';
    search.placeholder=changed?'搜索文件名、原位置或目标位置':skipped?'搜索名称或跳过原因':'搜索文件名或文件夹';
    search.setAttribute('aria-label','搜索本次清单');
    search.autocomplete='off';
    field.append(search);
    const count=element('span','','org-mf-count');
    count.setAttribute('role','status');
    bar.append(field,count);
    const body=element('div','','org-mf-body');
    const aside=element('div','','org-mf-side');
    const groups=element('div','','org-mf-folders');
    groups.tabIndex=0;
    groups.setAttribute('aria-label','按文件夹筛选');
    const all=element('button',skipped?'全部项目':'全部文件','org-mf-all');
    all.type='button';
    const folderMode=element('div','','org-mf-mode');
    const scope=element('p',skipped?
      '这 '+records.length+' 项均已跳过，搜索和筛选只改变显示。':
      '搜索和筛选只改变显示，确认范围仍为全部 '+records.length+' 份。','org-mf-scope');
    const detail=element('div','','org-mf-detail');
    detail.hidden=true;
    const description=element('div','','org-mf-text');
    description.setAttribute('aria-live','polite');
    const close=element('button');
    close.type='button';
    close.setAttribute('aria-label','收起完整位置');
    close.innerHTML='<i class="apex-close-icon" aria-hidden="true"></i>';
    detail.append(description,close);
    const list=element('div','','org-mf-rows');
    aside.append(folderMode,all,groups);
    host.before(root);
    host.classList.add('org-mf-files');
    list.append(host,detail);
    body.append(aside,list);
    root.append(bar,body,scope);

    const folders=new Map();
    const targets=new Map();
    for(const file of records) {
      folders.set(file.folder,(folders.get(file.folder)||0)+1);
      if(changed) targets.set(file.target,(targets.get(file.target)||0)+1);
    }
    let mode=changed&&targets.size>1?'target':'folder';
    let filter=null, selected=null;
    const visibleGroups=changed?Math.max(folders.size,targets.size)>1:folders.size>1;
    aside.hidden=!visibleGroups;
    const modes=[];
    if(changed&&visibleGroups) {
      for(const [key,title] of [['folder','原位置'],['target','目标位置']]) {
        const toggle=element('button',title);
        toggle.type='button';
        toggle.dataset.mode=key;
        toggle.onclick=()=>{
          mode=key;
          filter=null;
          renderGroups(true);
          filterFiles();
        };
        folderMode.append(toggle);
        modes.push(toggle);
      }
    } else folderMode.hidden=true;

    const folderList=StellaFileScroll.attach(groups,{
      height:44,focus:'button',key:group=>group.path,
      row:({path,size})=>{
        const choice=element('button');
        choice.type='button';
        choice.dataset.folder=path;
        choice.title=path||'案件主文件夹';
        choice.setAttribute('aria-pressed',String(filter===path));
        choice.innerHTML=ApexFilePicker.folderIcon;
        const caption=element('span');
        caption.append(element('bdi',choice.title));
        choice.append(caption,element('small',String(size)));
        return choice;
      }
    });
    const byName=new Intl.Collator('zh-CN',{numeric:true});
    const compareStages=window.StellaOrganizer?.compareStages;
    const groupsFor=map=>[...map].map(([path,size])=>({path,size,stage:path.split(/[\\/]/,1)[0]})).sort((a,b)=>
      Number(!b.path)-Number(!a.path)||compareStages?.(a.stage,b.stage)||byName.compare(a.path,b.path));
    const choices={folder:groupsFor(folders),target:groupsFor(targets)};
    if(folderMode.hidden) aside.append(element('small',folders.size+' 个文件夹','org-mf-folder-count'));
    function renderGroups(reset=false) {
      if(!visibleGroups) return;
      for(const item of modes) item.setAttribute('aria-pressed',String(item.dataset.mode===mode));
      all.setAttribute('aria-pressed',String(filter===null));
      folderList.render(choices[mode],{reset});
    }
    const files=StellaFileScroll.attach(host,{
      height:62,focus:'button',key:file=>file.index,
      row:file=>{
        const li=element('li');
        li.value=file.index+1;
        const line=element('button');
        line.type='button';
        line.title=file.label;
        line.setAttribute('aria-expanded',String(file===selected));
        const fileIcon=element('span','','apf-icon');
        fileIcon.innerHTML=ApexFilePicker.fileIcon(file.name);
        const label=element('span','','org-mf-caption');
        const source=file.folder||'案件主文件夹';
        label.append(element('strong',file.name),element('span',file.dst?source+' → '+file.dst:
          file.reason?file.reason+' · '+source:source));
        line.append(element('small',String(li.value)),fileIcon,label);
        if(file.nameOnly) line.append(element('span','仅名称','org-mf-name-only'));
        const chevron=element('span','','org-mf-arrow');
        chevron.innerHTML='<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="m6 8 4 4 4-4"/></svg>';
        line.append(chevron);
        li.append(line);
        return li;
      }
    });
    function showFile(file) {
      selected=file;
      detail.hidden=!file;
      description.replaceChildren();
      host.querySelector('button[aria-expanded=true]')?.setAttribute('aria-expanded','false');
      if(!file) return;
      const row=host.querySelector('li[value="'+(file.index+1)+'"] button');
      row?.setAttribute('aria-expanded','true');
      description.append(element('strong',file.dst?'原位置':'完整位置'),element('span',file.src));
      if(file.dst) description.append(element('strong','目标位置'),element('span',file.dst));
      if(file.reason) description.append(element('strong','跳过原因'),element('span',file.reason));
      detail.scrollTop=0;
      if(row) files.reveal(Number(row.parentElement.dataset.cfsIndex));
      // In a stacked layout the detail may be below the outer page's fold.
      detail.scrollIntoView({block:'nearest',inline:'nearest'});
    }
    const onRow=event=>{
      const row=event.target.closest('li');
      if(row) showFile(records[row.value-1]===selected?null:records[row.value-1]);
    };
    host.addEventListener('click',onRow);
    close.onclick=()=>{
      const row=host.querySelector('button[aria-expanded=true]');
      showFile(null);
      (row||host).focus({preventScroll:true});
    };
    function filterFiles() {
      showFile(null);
      const q=normalize(search.value.trim());
      const shown=records.filter(item=>(filter===null||item[mode]===filter)&&(!q||item.search.includes(q)));
      count.textContent=shown.length+' / '+records.length+(skipped?' 项':' 份');
      files.render(shown,{reset:true,empty:'<p class="org-mf-empty">没有匹配的文件</p>'});
    }
    function filterFolder(path) {
      filter=path;
      renderGroups();
      filterFiles();
    }
    all.onclick=()=>filterFolder(null);
    groups.onclick=event=>{
      const target=event.target.closest('[data-folder]');
      if(target) filterFolder(target.dataset.folder);
    };
    search.oninput=filterFiles;
    renderGroups();
    filterFiles();
    return {destroy(){
      host.removeEventListener('click',onRow);
      files.destroy();
      folderList.destroy();
      host.classList.remove('org-mf-files');
      root.replaceWith(host);
    }};
  }
  function approve(review, keep, desktop, signal) {
    return new Promise(resolve => {
      const refine=review.mode==='refine';
      const view=panel('核对整理授权');
      view.classList.add('org-grant-page');
      const {files,recipient,title,model}=review;
      const count=files.filter(f=>Number.isInteger(f.file_id)).length;
      const header=element('header');
      const caseName=element('p',title);
      caseName.title=title;
      header.append(view.querySelector('h2'),caseName);
      const body=element('main','','org-grant-body');
      const aside=element('aside','','org-grant-context');
      const life=desktop?'30 分钟':'2 小时';
      function section(name,text) {
        const entry=element('section');
        entry.append(element('h3',name),element('p',text));
        aside.append(entry);
      }
      section('接收方',recipient+(model?' · '+model:''));
      section('将发送的内容','本案概况、整理习惯、本次要求和 '+files.length+' 份材料的名称与所在文件夹'+
        (refine?'及当前方案。':'。')+'这些内容可能由云端处理。');
      section('材料调阅',refine?'本次只微调方案，不调阅原件。':
        '其中 '+count+' 份可'+(review.mode==='full'?'逐份':'按需')+'调阅正文和页图。最长 '+life+'，交回即结束。');
      section('使用方式',desktop?'请在 WorkBuddy 核对后自行发送。本次范围只约束 Stella 交接，不影响 WorkBuddy 已有的独立权限。':'本次使用隔离模式。');
      section('任务记录','在本机'+periods[keep]+'。整理预览单独保留。');
      const filesArea=element('section','','org-grant-list');
      const host=element('ol');
      host.tabIndex=0;
      host.setAttribute('aria-label','本次整理清单');
      filesArea.append(element('h3','本次整理清单'),host);
      body.append(aside,filesArea);
      const footer=element('footer');
      footer.append(element('p','授权后只生成建议，在 Stella 确认后才会整理文件。'),
        button('取消',()=>view.close()),
        button(desktop?'授权并预填 WorkBuddy':'授权并交给 '+recipient,()=>view.close('allow'),true));
      view.append(header,body,footer);
      view.showModal();
      const list=manifest(host,files.map(f=>({src:f.path,nameOnly:!refine&&!Number.isInteger(f.file_id)})));
      const cancel=()=>view.close();
      signal?.addEventListener('abort',cancel,{once:true});
      view.onclose=()=>{
        signal?.removeEventListener('abort',cancel);
        list.destroy();
        view.remove();
        resolve(view.returnValue==='allow'&&!signal?.aborted);
      };
    });
  }
  function manualHandoff(message, prompt) {
    const view = panel('请在 WorkBuddy 发送');
    const field = element('textarea', '', 'form-input');
    field.readOnly = true;
    field.rows = 4;
    field.value = prompt;
    field.setAttribute('aria-label','本次任务指令');
    const footer = element('footer');
    const copy = button('复制指令', async () => {
      try { await navigator.clipboard.writeText(prompt); copy.textContent = '已复制'; }
      catch { field.focus(); field.select(); copy.textContent = '请按复制快捷键'; }
    }, true);
    footer.append(button('关闭', () => view.close()), copy);
    view.append(element('p', message), field, footer);
    view.onclose = () => view.remove();
    view.showModal();
  }
  function retention(agent) {
    const source=window.StellaOrganizerEntry?.taskCenter?.()||window;
    if (source.document.body?.dataset.agent === agent && source.StellaWorkBuddy?.workspace) {
      return source.StellaWorkBuddy.workspace.retention();
    }
    try {
      const saved = JSON.parse(localStorage.getItem('stella.tasks.' + agent + '.keep'));
      if (typeof saved === 'string' && Object.hasOwn(periods, saved)) return saved;
    } catch { /* Use the task center default if preferences cannot be read. */ }
    return 'always';
  }
  async function start({caseId,draftId,revision,agent,paths,mode,signal,onStatus}) {
    if(signal?.aborted) throw new DOMException('已离开整理页面','AbortError');
    const recipient = recipients[agent];
    if (!Object.hasOwn(recipients, agent)) throw new Error('请重新选择整理工具。');
    const keep = retention(agent);
    const desktop = agent === 'workbuddy';
    async function post(operation, data) {
      const response = await fetch('/api/' + agent + '/tasks/' + operation, {
        method:'POST', cache:'no-store', credentials:'same-origin',
        headers:{'Content-Type':'application/json','X-Stella-Tasks':'1','X-Stella-Retention':keep || 'temporary'},
        body:JSON.stringify(data)
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : '未能完成任务交接，请检查本机连接和材料权限。');
      return result;
    }
    onStatus?.('正在核对 ' + recipient + ' 的授权与材料清单…');
    const body = {case_id:caseId, draft_id:draftId, revision, paths:mode === 'refine' ? [] : [...paths], mode};
    const review = await post('organizer-review', body);
    if (!review.review_id || review.recipient !== recipient || review.mode !== mode || !review.files?.length)
      throw new Error('接收方或整理范围不一致，请重新核对。');
    if (signal?.aborted||!await approve(review, keep, desktop, signal)||signal?.aborted) throw new DOMException('已取消授权，未发送。', 'AbortError');
    onStatus?.('正在交给 ' + recipient + '…');
    const task = await post('organizer-start', {...body, approved_for:recipient, review_id:review.review_id});
    const source=window.StellaOrganizerEntry?.taskCenter?.()||window;
    const wb=source.StellaWorkBuddy;
    wb?.workspace?.sent(agent);
    if(source.document.body?.dataset.agent===agent) wb?.tasks?.refresh();
    if (desktop) {
      try { await post('open', {id:task.id}); }
      catch (error) { if(!signal?.aborted) manualHandoff(error.message, task.prompt); }
      onStatus?.('请在 WorkBuddy 里核对并发送。等待交回整理建议…');
    } else onStatus?.('已交给 ' + recipient + '，可在「任务与历史」查看进度。');
    return {taskId:task.id};
  }
  window.StellaFolderTasks = {start, pickCase, manifest};
})();
