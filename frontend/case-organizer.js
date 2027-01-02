/* A shared, versioned organizer. Only the confirmed server-side plan can write files. */
(() => {
  'use strict';
  const esc = text => String(text ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
  const names = {native:'Stella 内置 AI',codex:'Codex',workbuddy:'WorkBuddy',harness:'DeepSeek Harness',kimi:'Kimi'};
  const steps = ['选文件夹','核对目录','多维文件管理'];
  const fileViews = {events:'时间轴',stages:'阶段',parties:'当事人',kinds:'材料性质',specials:'专项程序'};
  const preferenceKey = caseId => 'stella:file-view:' + caseId;
  function preferredView(caseId, batch, allowDisk=false) {
    let saved;
    try { saved=JSON.parse(localStorage.getItem(preferenceKey(caseId))); } catch {}
    if (batch && saved?.batch===batch &&
        (Object.hasOwn(fileViews,saved.view) || (allowDisk && saved.view==='disk'))) return saved.view;
    return 'kinds';
  }
  const explorer = /win/i.test(navigator.userAgentData?.platform || navigator.platform || '') || /Windows/.test(navigator.userAgent)
    ? '资源管理器' : '访达';
  const businesses={court:'法院诉讼',arbitration:'仲裁',nonlitigation:'非诉'};
  const suggestions=[['同日合并','同一天收到的同类材料放在一起。'],['细分大文件夹','材料多的文件夹请按具体事项和批次继续细分，保留原来有用的子文件夹。'],['鉴定单独放','把鉴定材料单独放在一起，按提交时间和批次整理。']];
  const strategies = {time:'按时间',party:'按当事人',kind:'按材料性质'};
  const readingModes={smart:'按需阅读',full:'全面阅读'};
  const readingHelp={
    smart:'AI 先看文件名和目录，只在需要时读正文。内置 AI 读 PDF 时最多取前两页有效内容，其他文档取开头节选。',
    full:'AI 会逐份尝试读取支持的材料，通常用时更长。'
  };
  const readingHint=(mode,agent)=>mode==='smart'&&agent!=='native'
    ?'AI 直接给出文件夹建议，成套材料一起分。只有去向不清时才需要看内容。'
    :readingHelp[mode];
  const compareBooks=(mode,agent)=>mode==='full'||(mode==='smart'&&agent==='native');
  const states = {preview:'待确认',waiting:'等待交回',analyzing:'分析中',applying:'整理中',complete:'已完成',interrupted:'待恢复',partial:'部分完成',undoing:'撤销中',undone:'已撤销',rebuilding:'核对中'};
  const actions = {move:'将移动',copy:'将复制',review:'待判断',stay:'位置不变',keep:'留在原处',pending:'未执行',failed:'失败',copied:'已复制',moved:'已移动',skipped:'跳过',undone:'已撤销'};
  const fields = {stage:'阶段或事项',party:'提交方',kind:'材料性质',special:'专项程序',received:'收件日',submitted:'提交日',group:'批次名称',event:'事项',override:'实际目标（含文件名）'};
  const icons = {
    eye:'M2 12Q12 -3 22 12Q12 27 2 12Zm13 0a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
    expand:'M4 9V4h5m6 0h5v5m0 6v5h-5M9 20H4v-5',
    close:'m6 6 12 12M18 6 6 18',
    people:'M12 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0Zm-10 12v-2a6 5 0 0 1 12 0v2M16 4a4 4 0 0 1 0 8m1 2q5 0 5 6',
    alert:'M21 12a9 9 0 1 1-9-9 9 9 0 0 1 9 9ZM12 7v6m0 3v.2',
    clock:'M21 12a9 9 0 1 1-9-9 9 9 0 0 1 9 9Zm-9-5v5l3 2',
    search:'M17 10.5A6.5 6.5 0 1 1 4 10.5a6.5 6.5 0 0 1 13 0Zm-1.5 5 5 5',
    lock:'M7 10V7a5 5 0 0 1 10 0v3m-12 0h14v11H5zm7 4v3',
    chevron:'m9 5 7 7-7 7', file:'M6 3h8l5 5v13H5V3zm8 0v5h5M9 12h6m-6 4h4',
    check:'m5 12 4 4 10-10', copy:'M9 9h11v12H9zM5 15H3V3h11v2',
    move:'M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10H3zM8 13h8m-3-3 3 3-3 3',
    new:'M4 6h9M4 12h7M4 18h5m8-6v8m-4-4h8',
    all:'m3 7 9-4 9 4-9 4zM3 12l9 4 9-4M3 17l9 4 9-4',
    sparkle:'M10 4c1 7 2 8 9 9-7 1-8 2-9 9-1-7-2-8-8-9 6-1 7-2 8-9Zm8-2v6m-3-3h6',
    grip:'M9 6h.1M9 12h.1M9 18h.1M15 6h.1M15 12h.1M15 18h.1'
  };
  const icon = key => `<svg class="org-icon" aria-hidden="true" viewBox="0 0 24 24" stroke="currentColor" stroke-linejoin="round" stroke-linecap="round" stroke-width="${key==='grip'?3.2:1.7}" fill="none"><path d="${icons[key]}"/></svg>`;
  const folderIcon = () => `<span class="apf-picker org-folder-icon">${ApexFilePicker.folderIcon}</span>`;
  const fileIcon = name => '<span class="apf-picker org-doc"><span class="apf-icon">'+ApexFilePicker.fileIcon(name)+'</span></span>';
  const pathCard = path => `<div class="org-path">${folderIcon()}<div><strong>${esc(path.split(/[\\/]/).filter(Boolean).pop()||path)}</strong><span title="${esc(path)}">${esc(path)}</span></div></div>`;
  const btn = (id,label,kind='',disabled=false) => `<button type="button" data-cmd="${esc(id)}" class="${kind}" ${disabled?'disabled':''}>${esc(label)}</button>`;
  const segment = (key,items,selected) => `<div class="org-segment">${Object.entries(items).map(([v,label]) =>
    `<button type="button" data-option="${key}" data-value="${esc(v)}" aria-pressed="${String(selected)===v}">${esc(label)}</button>`).join('')}</div>`;
  const label = (heading,content) => `<div class="org-control"><div class="org-label">${heading}</div>${content}</div>`;
  const note = text => `<p class="org-note">${esc(text)}</p>`;
  const pending = d => d && ['waiting','analyzing','applying','rebuilding','undoing'].includes(d.state);
  const count = list => list.length.toLocaleString('zh-CN');
  const order = new Intl.Collator('zh-CN',{numeric:true});
  const folderOf = f => f.dst.slice(0,Math.max(f.dst.lastIndexOf('/'),0));
  // Treat numeric spellings such as 01 and 1 as distinct physical directories.
  const compare = (a,b) => order.compare(a,b) || (a===b?0:a<b?-1:1);
  // Give known litigation stages procedural order. Keep explicit user numbering
  // and compare dates numerically within each folder.
  const stages = ['委托','委托合同及授权材料','起诉准备','诉前调解','立案','仲裁','一审','二审','再审','执行','执行异议'];
  function stageRank(folder) {
    if (!folder || folder==='阶段待核') return stages.length+1;
    if (/^[#0-9]/.test(folder)) return -1;
    const rank=stages.indexOf(folder.replace(/证据$/,''));
    return rank<0?stages.length:rank;
  }
  const compareStages=(a,b)=>stageRank(a)-stageRank(b);
  const compareFolders=(a,b)=>compareStages(a.split('/',1)[0],b.split('/',1)[0])||compare(a,b);
  let release;
  function mount({caseId,title='',agent='native',draftId='',audit=false,paths,onBack}={}) {
    caseId=Number(caseId);
    const host=document.getElementById('organizerPage');
    if(!host||!Number.isSafeInteger(caseId)||caseId<=0) return;
    release?.();
    const base='/api/case-manager/cases/'+caseId;
    const lifecycle=new AbortController();
    const panel=document.createElement('section');
    panel.className='stella-organizer';
    panel.setAttribute('aria-labelledby','orgHeading');
    host.replaceChildren(panel);
    panel.innerHTML=`<header><div class="org-heading">
        <button class="org-back" type="button" data-cmd="close" title="返回来源页面">${icon('chevron')}返回</button>
        <div class="org-title"><h1 id="orgHeading" tabindex="-1">整理案件文件夹</h1><div class="org-sub"></div></div>
      </div><ol class="org-steps" aria-label="整理步骤">${steps.map((text,i)=>`<li><span>${i+1}</span>${text}</li>`).join('')}</ol>
      <div class="org-line"><button type="button" data-cmd="home" hidden class="org-quiet">${icon('clock')}整理记录</button></div></header>
      <div class="org-msg" role="status" aria-live="polite" hidden></div><div class="org-main"></div><footer></footer>`;
    const $ = sel => panel.querySelector(sel);
    const main = $('.org-main'), footer = $('footer');
    let home, draft, timer, busy=false, chosen=new Set(), listView, query='', filter='all', layout='tree', section='folders', prompt='', sheet, taskId;
    let openWhenDone=false, moreFilters=false;
    let settings={destination:'original',range:'new',agent:Object.hasOwn(names,agent)?agent:'native',read:'smart',ocr:'no',model:''};
    let reference,copy,folderList,folderSearch='';
    let folderReturn=0, revealFolder=false;
    let batch=false, folder=null, mobileTree=false, moreRules=false, moreOcr=false;
    let expandAll=false, collapseAll=false;
    let readingFile='', closeContent, readingWide=false;
    const fold=new Map(), searchFold=new Map();
    function resetPreview() {
      folderReturn=0;revealFolder=false;
      query=folderSearch=prompt='';
      filter='all';taskId=folder=null;
      section='folders';openWhenDone=moreFilters=false;
      batch=mobileTree=expandAll=collapseAll=false;
      fold.clear();searchFold.clear();chosen.clear();
    }
    const message = (text,bad=false) => {
      const line=$('.org-msg');
      line.textContent=text || '';
      line.hidden=!text;
      line.classList.toggle('org-warning',bad);
    };
    const titleLine = (text,step=0) => {
      $('.org-sub').textContent=$('.org-sub').title=text;
      panel.dataset.step=step;
      $('.org-steps').hidden=step===2;
      $('[data-cmd=home]').hidden=!step;
      panel.querySelectorAll('.org-steps li').forEach((item,i)=>{
        if(i===step) item.setAttribute('aria-current','step');
        else item.removeAttribute('aria-current');
        item.firstElementChild.innerHTML=i<step?icon('check'):String(i+1);
      });
    };
    titleLine(title);
    $('#orgHeading').focus({preventScroll:true});
    async function api(path,body,method='POST',prefix=base+'/organizer/') {
      const response=await fetch(prefix+path,body===undefined?{cache:'no-store'}:
        {method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body),cache:'no-store'});
      const data=await response.json().catch(()=>({}));
      // A pending third-party handoff still needs its draft ID so it can be stopped.
      if(!panel.isConnected&&path!=='analyze') throw new DOMException('已离开整理页面','AbortError');
      if(!response.ok) throw new Error(typeof data.detail==='string'?data.detail:'操作失败，请刷新后重试');
      return data;
    }
    const ref = () => ({draft_id:draft.id,revision:draft.revision});
    function view(html,buttons) {
      closeReader();
      finishDrag();
      listView?.destroy();
      folderList?.destroy();
      listView=folderList=null;
      main.innerHTML=html;
      main.scrollTop=0;
      footer.innerHTML=buttons;
    }
    function notify() {
      window.dispatchEvent(new CustomEvent('apex:organizer-updated',{detail:{caseId}}));
      if(parent!==window) parent.postMessage({type:'apex:organizer-updated',version:1,caseId},location.origin);
    }
    function start() {
      const active=document.activeElement?.dataset.option;
      const saved=$('.org-settings')?.scrollTop||0;
      openWhenDone=false;
      $('#orgHeading').textContent='整理案件文件夹';
      draft=null;
      folderSearch='';
      chosen.clear();
      clearTimeout(timer);
      titleLine(home.title || title);
      message('');
      const recent=home.history.map(h=>`<button type="button" class="org-history" data-cmd="load:${esc(h.id)}">
        <span><strong>${states[h.state]||'记录'}</strong> · ${h.count} 份 · ${strategies[h.strategy]}
        <time>${new Date(1000*h.updated).toLocaleString('zh-CN',{hour12:false})}</time></span>${icon('chevron')}</button>`).join('');
      const option=(key,value,symbol,name,info)=>`<button type="button" data-option="${key}" data-value="${value}" aria-pressed="${settings[key]===value}">
        <strong>${icon(symbol)}${name}</strong><span>${info}</span></button>`;
      const example=`<div class="org-example"><h3>整理后会像这样</h3>${note('同一组证据放在一起，点文件就能看内容。')}
        <div class="org-sample">
          <div>${folderIcon()}一审</div>
          <div class="org-branch">${folderIcon()}20261230 补充证据</div>
          <div class="org-leaf">${fileIcon('证据清单.pdf')}证据清单.pdf</div>
          <div class="org-leaf">${folderIcon()}微信聊天记录</div>
          <div class="org-deep">${fileIcon('20260712.pdf')}20260712.pdf</div>
          <div class="org-deep">${fileIcon('20260715.pdf')}20260715.pdf</div>
          <div>${folderIcon()}鉴定程序</div>
          <div class="org-branch">${folderIcon()}20261231 第一批送鉴材料</div>
          <div class="org-leaf">${fileIcon('工程量清单.xlsx')}工程量清单.xlsx</div>
        </div>
        ${note('同一份文件可以按时间、当事人或材料性质查找。下一步可预览本案目录并调整。')}</div>`;
      view(`<div class="org-start"><div class="org-settings">${home.bound?`
        <div><h3>整理这个案件文件夹</h3>${note('先看分好的文件，满意后再确认。')}</div>
        ${home.last_view?btn('manager','打开已整理的多维文件','org-open-folder'):''}
        ${pathCard(home.bound)}
        ${label('确认后，文件放在哪里？',`<div class="org-options">${option('destination','original','move','原地整理','在本案文件夹内移动文件')}${option('destination','copy','copy','整理一份副本','保留原件，复制到新位置')}</div>`)}
        ${settings.destination==='copy'?`<div>${btn('pickCopy',copy?.label||'选择副本文件夹')}${note('副本和原件分别保存，后续修改互不同步。')}</div>`:''}
        ${label('整理哪些文件？',`<div class="org-options">${option('range','new','new','只整理新材料','第一次整理会查看所有材料')}${option('range','all','all','全部重新整理','以前整理过的也一起看')}</div>`)}
        <div class="org-reference"><div><strong>参考已有的整理习惯</strong>
        ${note(reference?reference.label+' · 已统计 '+reference.count+' 个子目录':'默认沿用本案目录和已确认的习惯。也可选其他文件夹，只参考目录结构。')}</div>
        <div class="org-line">${btn('pickRef',reference?'添加参考':'指定参考文件夹')}${reference?btn('clearRef','移除','org-quiet'):''}</div></div>
        `:`<div class="org-bind">${folderIcon()}<h3>先选择案件文件夹</h3>${note('选择存放本案材料的文件夹，绑定后就能预览。')}${btn('bind','绑定案件文件夹','org-primary')}</div>`}
        </div>${example}${recent?`<div class="org-history-list"><h3>${icon('clock')}整理记录</h3>${note('选择记录可继续上次预览或查看结果。')}${recent}</div>`:''}</div>`,
        `<span>${icon('lock')}先在本机查看文件名和目录。不会发送给 AI，也不会改动文件。</span>${home.bound?btn('scan','先看看效果','org-primary',settings.destination==='copy'&&!copy):''}`);
      $('.org-settings').scrollTop=saved;
      if(active) $('[data-option="'+active+'"][aria-pressed=true]')?.focus({preventScroll:true});
    }
    async function loadHome(resume='',opening=false) {
      clearTimeout(timer);
      home=await api('home');
      if(!home.models.items.some(m=>m.value===settings.model)) settings.model=home.models.default_model;
      if(resume) return load(resume,opening&&!audit);
      if(opening && audit && home.history.length) return load(home.last_view?.id || home.history[0].id);
      start();
    }
    // The tab can be restored while the extension is still processing. Only
    // remember the local status handle for this exact preview and revision.
    const handleKey=d=>'stella:organizer-task:'+caseId+':'+d.agent+':'+d.id+':'+d.revision;
    async function readPreview(id) {
      const path='draft?draft_id='+encodeURIComponent(id);
      const data=await api(path);
      if(!data.needs_route_review) return data;
      message('正在本机复核文件去向，原件不变…');
      try {
        return await api('revise',{draft_id:data.id,revision:data.revision,review_routes:true});
      } catch(error) {
        // Another tab may already have saved the reviewed revision.
        const latest=await api(path);
        if(!latest.needs_route_review) return latest;
        throw error;
      }
    }
    async function load(id,automatic=false) {
      resetPreview();
      const data=await readPreview(id);
      openWhenDone=automatic || data.state==='applying';
      if(data.agent && agent==='native') settings.agent=data.agent;
      if(data.state==='preview'&&data.route_review_version) section='folders';
      if(data.state==='waiting'&&Object.hasOwn(names,data.agent)) {
        try { taskId=sessionStorage.getItem(handleKey(data)); } catch {}
      }
      setDraft(data);
    }
    function setDraft(data) {
      if(draft?.state==='waiting'&&draft.id===data.id&&draft.revision!==data.revision) {
        try { sessionStorage.removeItem(handleKey(draft)); } catch {}
        taskId=null;
      }
      if(data.state==='preview'&&draft&&draft.state!=='preview') {
        filter='all';folder=null;section='folders';mobileTree=false;query=folderSearch='';
      }
      draft=data;
      clearTimeout(timer);
      if(!panel.isConnected) return;
      render();
      openCompleted();
      if(data.running || data.state==='waiting') timer=setTimeout(poll,1150);
    }
    function openCompleted() {
      if(openWhenDone && draft?.state==='complete' && !draft.running && !draft.reversing &&
          !document.hidden && window.ApexLifecycle?.active!==false &&
          !draft.layout_check?.error && !draft.layout_check?.changed?.length &&
          draft.files.some(f=>['moved','copied','stay'].includes(f.result))) {
        openWhenDone=false;
        StellaOrganizerEntry.openView(caseId,preferredView(caseId,draft.id),draft.target,{automatic:true,title:home.title});
      }
    }
    // WorkBuddy and Codex can finish while WebKit suspends the organizer.
    // Wake the waiting preview as soon as its app or host tab becomes active.
    let polling=false;
    function resumePoll() {
      if(!panel.isConnected||busy||polling||document.hidden||window.ApexLifecycle?.active===false) return;
      if(draft?.state==='complete') return openCompleted();
      if(!draft?.running&&draft?.state!=='waiting') return;
      clearTimeout(timer);
      timer=setTimeout(poll,0);
    }
    for(const event of ['focus','pageshow','apex:page-visibility']) {
      window.addEventListener(event,resumePoll,{signal:lifecycle.signal});
    }
    document.addEventListener('visibilitychange',resumePoll,{signal:lifecycle.signal});
    async function poll() {
      if(!panel.isConnected || !draft) return;
      if(polling || busy || document.hidden || window.ApexLifecycle?.active===false) {timer=setTimeout(poll,1600);return;}
      polling=true;
      const id=draft.id, revision=draft.revision;
      try {
        const status=await api('draft?brief=true&draft_id='+encodeURIComponent(id));
        const next=status.revision===revision&&draft?.running===status.running&&draft.state===status.state?status:await readPreview(id);
        if(!panel.isConnected || busy || draft?.id!==id || draft.revision!==revision) return;
        if(next.state==='waiting' && taskId && next.revision===revision) {
          const response=await fetch('/api/'+draft.agent+'/tasks/details',{method:'POST',
            headers:{'Content-Type':'application/json','X-Stella-Tasks':'1'},body:JSON.stringify({id:taskId})});
          const task=await response.json().catch(()=>null);
          if(!panel.isConnected||busy||draft?.id!==id||draft.revision!==revision) return;
          if(response.status===404) {
            setDraft(await api('stop',{draft_id:id,revision}));
            message('这次任务已失效，仍保留原来的预览。请重新发起分析。',true);return;
          }
          if(response.ok && ['failed','cancelled','expired','error','stopped'].includes(task?.state)) {
            setDraft(await api('stop',{draft_id:id,revision}));message('第三方任务已结束，未更新整理建议。',true);return;
          }
          if(response.ok && task?.state==='reading') {
            const seen=task.case_total?'已调阅 '+(task.case_opened||0)+' / '+task.case_total+' 份原件':'正在核对分类';
            const left=Number.isFinite(task.remaining)&&task.remaining<600?' · 授权剩余约 '+Math.ceil(task.remaining/60)+' 分钟':'';
            message(seen+left+(task.suggested?' · 已收到 '+task.suggested+' / '+task.suggestion_total+' 份建议':'')+' · 原件未改动');
          }
        }
        if(next.revision!==revision || next.running!==draft.running || next.state!==draft.state) {
          if(['complete','partial','interrupted','undone'].includes(next.state)) notify();
          setDraft(next);
        } else {
          if(next.state==='waiting' && next.expires*1000<Date.now()) {
            setDraft(await api('stop',{draft_id:id,revision}));message('授权已过期，请重新发起分析。',true);return;
          }
          if(next.state!=='waiting') message(next.progress);
          timer=setTimeout(poll,next.state==='waiting'?2500:950);
        }
      } catch(error) {
        if(draft?.id!==id||draft.revision!==revision) return;
        message(error.message,true);
        if(panel.isConnected && pending(draft)) timer=setTimeout(poll,3500);
      } finally {
        polling=false;
      }
    }
    function limit() {
      return draft.files.filter(f=>!f.keep && !f.locked);
    }
    function choices() {
      const d=draft;
      if(section==='folders') return '';
      if(section==='rules') {
        const stage=d.business==='arbitration'?'仲裁':'一审';
        const example={time:stage+' › 20261230 补充证据 › 微信记录',party:stage+' › 我方当事人材料 › 20261230',kind:'法律文书、证据 › '+(d.evidence==='party'?'我方':stage+'证据')};
        const plans=Object.entries(strategies).map(([key,title])=>`<button type="button" data-option="strategy" data-value="${key}" aria-pressed="${d.strategy===key}">
          ${icon({time:'clock',kind:'all',party:'people'}[key])}<span><strong>${title}${key===d.recommendation?'<small>推荐</small>':''}</strong><span>${example[key]}</span></span>${d.strategy===key?icon('check'):''}</button>`).join('');
        return `${label('这是什么案件？',segment('business',businesses,d.business))}
          ${d.business==='nonlitigation'?label('涉及哪些业务？',`<div class="org-line">${['常年法律顾问','合同审查','尽职调查','专项法律服务','律师函'].map((s,i)=>btn('subtype:'+i,s)).join('')}</div>
          <div class="org-line"><input aria-label="非诉业务" maxlength="72" id="orgSubtype" placeholder="可以组合多种业务" value="${esc(d.subtype)}">${btn('business','应用')}</div>`):
          `<div class="org-plans">${plans}</div>${note(d.reason||'点选即可预览，原件不变。')}`}
          ${d.strategy==='kind'&&d.business!=='nonlitigation'?label('证据怎么分？',segment('evidence',{stage:'按阶段',party:'按提交方'},d.evidence)):''}
          <details ${moreRules?'open':''} data-more="rules"><summary>日期、委托和鉴定</summary>
          ${label('日期文件夹名称',segment('date_style',{date:'只写日期',event:'日期和事项'},d.date_style))}
          ${label('委托、鉴定等材料',segment('special',{true:'单独建文件夹',false:'跟其他材料一起分'},d.special))}</details>
          ${note('同批聊天截图放在一起。已指定位置的文件不跟着变。')}${btn('preview','查看整理效果')}`;
      }
      const native=settings.agent==='native';
      const model=home.models.items.find(m=>m.value===settings.model);
      return `${label('想让 AI 怎么调整？',`<textarea id="orgPrompt" maxlength="2000" placeholder="例如，同一天收到的鉴材放在一起" aria-label="微调或识别要求">${esc(prompt)}</textarea>
        <div class="org-line">${suggestions.map(([name],i)=>btn('suggest:'+i,name)).join('')}</div>
        ${btn('refine','只调整当前方案','',!prompt.trim())}${note('会发送当前分类和位置，可调整手工更正过的分类。无需重读原件。')}`)}
        ${label('分析时怎么读？',segment('read',readingModes,settings.read)+note(readingHint(settings.read,settings.agent)))}
        ${label('交给谁分析？',segment('agent',names,settings.agent))}
        ${native?home.models.items.length?`<details class="org-model"><summary>${esc(model?.label||'选择模型')}</summary>
          ${segment('model',Object.fromEntries(home.models.items.map(m=>[m.value,m.label])),settings.model)}</details>`:note('可在设置中接入 AI 模型，或选择已授权的扩展。'):note('请先在 AI 扩展中心接入并授权该工具调阅案件材料。')}
        ${native&&home.ocr?.configured?`<details ${moreOcr||settings.ocr==='yes'?'open':''} data-more="ocr"><summary>扫描件的文字识别</summary>
          ${note('如果模型不能识别图片，是否允许把扫描页和内嵌图片交给 SCNet 识别？')}
          ${segment('ocr',{no:'不另发图片',yes:'允许发给 SCNet'},settings.ocr)}</details>`:''}
        ${btn('preview','返回文件夹')}`;
    }
    function results() {
      const d=draft;
      const counts={};
      for(const f of d.files) counts[f.result||f.action]=(counts[f.result||f.action]||0)+1;
      const done=['complete','partial'].includes(d.state);
      const canBrowse=done&&(counts.moved||counts.copied||counts.stay);
      const check=d.layout_check;
      const canClean=d.state==='complete'&&!d.copy&&!(d.cleanup_version>=2)&&!check?.error&&!check?.changed?.length&&d.files.some(f=>f.result==='moved'&&f.src.includes('/'));
      const checked=check&&!check.error;
      const issues=checked?check.changed.length+check.extra.length:0;
      const shortcuts=Object.entries(fileViews).map(([key,text])=>btn('view:'+key,text)).join('');
      return `<h3>${states[d.state]}</h3><div class="org-tip">${Object.entries(counts).map(([k,v])=>actions[k]+' '+v+' 份').join('　')}</div>
        ${checked?note('已核对 '+(check.total-check.changed.length)+' / '+check.total+' 份文件的位置和版本。'+(check.whole?'':'仅核对本批文件。')):check?.error?note(check.error):''}
        ${issues?btn('differences','查看 '+issues+' 项磁盘差异','org-open-folder'):''}
        ${checked&&check.folders.length?btn('folders','另有 '+check.folders.length+' 个目录保留，查看原因'):''}
        ${canClean?btn('cleanup','清理本次留下的空文件夹'):''}
        ${done?btn('openFolder','在'+explorer+'中打开整理后的'+(d.copy?'副本':'文件夹'),'org-open-folder'):''}
        ${canBrowse?label('在案件文件中查看'+(d.copy?'副本':''),`<nav class="org-view-links" aria-label="案件文件视图">${shortcuts}</nav>`):''}
        ${done&&d.cleaned!=null&&!d.reversing?note(d.cleaned?'已清理 '+d.cleaned+' 个原位置的空文件夹。':'没有可安全清理的空文件夹。'):''}
        ${d.copy?note('副本单独展示，原案绑定和原件均不变。'):''}
        ${note(d.copy||d.result_root||home.bound)}
        ${d.state!=='undone'&&!pending(d)?btn('rebuild','按记录重建视图'):''}`;
    }
    const changed=f=>f.action==='move'||f.action==='copy';
    const needsReview=f=>f.action==='review';
    const searchLinks=f=>f.keep||!f.book_match?'':[f.book_match,...(f.book_match.alternatives||[])]
      .map(m=>[m.title,m.book_party,m.item_number?'清单第'+m.item_number+'项':''].join(' ')).join(' ');
    const hasLink=f=>!f.keep&&!!f.book_match;
    const showTargets=()=>['review','linked','preparation'].includes(filter);
    const preparing=f=>!f.keep&&needsReview(f)&&!!(f.preparation||f.related_preparation);
    const preparationLabel=f=>f.related_preparation?'汇编中的'+f.related_preparation+'备证线索 · AI 未单独阅读此图':
      f.preparation==='归属未定'?'备证线索 · 归属未定':f.preparation+'备证线索';
    const destinationKnown=f=>!f.keep&&!needsReview(f)&&!f.issue;
    const corrected=f=>destinationKnown(f)&&!!f.route_adjusted;
    const alternative=f=>destinationKnown(f)&&!!f.suggested_path;
    const suggestedFolder=f=>f.suggested_path.slice(0,f.suggested_path.lastIndexOf('/'));
    const inferred=(f,k)=>!!(f[k]&&(f[k+'_estimated']??f.estimated));
    function attention(f) {
      if(f.issue||f.error) return f.issue||f.error;
      if(needsReview(f)) return f.review||'缺少确定位置的依据';
      if(f.keep) return !f.supported?'暂时读不了这种文件':f.unchanged?'已整理过':f.uncertain?'文件有变化':'不参加这次整理';
      const folder=folderOf(f);
      if(folder.includes('待核')) return '位置待核实';
      if(['received','submitted'].some(k=>inferred(f,k)&&folder.includes(f[k].replaceAll('-','')))) return '日期是推测的';
      if(/未读|无法|失败|未调阅|部分|未提取/.test(f.reading)||!f.supported) return f.reading||'未读内容';
      return '';
    }
    function planSummary(moving,issues,waiting,hasAI) {
      const d=draft, scheme=d.files.some(f=>f.override||f.route)?'自定义目录':
        d.business==='nonlitigation'?d.subtype||'按事项':strategies[d.strategy];
      const stats=new Map();
      for(const f of d.files) {
        if(f.keep) continue;
        const reason=f.basis==='ai'&&f.reading==='未调阅'?'只看名称与目录':
          (f.reading||'阅读情况未知').replace(/^(部分正文|已读正文)[（( ·].+$/,'$1');
        stats.set(reason,(stats.get(reason)||0)+1);
      }
      const namesOnly=stats.size===1&&stats.has('仅看名称');
      const linked=d.files.filter(f=>!f.keep&&f.book_match?.confirmed).length;
      const info=linked?'已对照证据册核实 '+linked+' 份材料的举证方，点文件可查看对应页。':
        !stats.size?'还没有选中要整理的材料。':namesOnly?'已按名称和目录初分，未读正文。':
        [...stats].map(([name,n])=>name+' '+n+' 份').join(' · ');
      const source=hasAI?'AI 分析后预览':'本机预览';
      const hint=filter==='corrected'?'这些位置已经在预览中调整。点文件可查看原件。':
        filter==='advice'?'根据同系列文件找到其他存放位置。点「采用建议」只修改预览。':
        filter==='preparation'?'AI 推测了谁在准备材料。点文件查看依据，尚未确认由谁递交。':filter==='linked'?'点文件查看对应页。证据册能说明谁在本案举证，不能证明同名副本也单独交过。':issues.length?`${issues.length} 份文件的位置有冲突，请换个文件夹或留在原处。`:
        waiting?(filter==='review'?'这些文件暂留原处。点文件看内容，再拖进左侧文件夹或指定位置。':
          `${info} ${waiting} 份待判断，暂留原处。`):
        moving.length?info:'目前没有文件需要移动或复制。';
      const paths=folderCounts(d.copy?moving:d.files);
      let deepest='',depth=0;
      for(const path of paths.keys()) {
        const levels=path?path.split('/').length:0;
        if(levels>depth) {deepest=path;depth=levels;}
      }
      const diagram=depth&&!issues.length?`<div class="org-diagram">${folderIcon()}${paths.size-Number(paths.has(''))} 个文件夹
        ${depth>2?`<button type="button" data-cmd="deepest" title="${esc(deepest)}" data-folder="${esc(deepest)}">最深 ${depth} 层${icon('chevron')}</button>`:''}</div>`:'';
      return `<div class="org-plan ${issues.length?'org-problem':''}"><div class="org-symbol">${icon(issues.length?'alert':'all')}</div>
        <div><h3>${d.copy?'副本目录':'整理后的目录'} <small>${source} · ${esc(scheme)}</small></h3>${note(hint)}
          ${d.book_check_incomplete?note('部分材料未能完成本机比图，请结合清单核对。'):''}</div>
        ${diagram}${issues.length?btn('conflicts','查看冲突'):d.other_folders?.length?btn('folders','原目录去留 '+d.other_folders.length,'org-quiet'):''}
        ${d.can_restore?btn('restore','上一版'):''}</div>`;
    }
    function render(reset=false) {
      const d=draft, editing=d.state==='preview', moving=d.files.filter(changed), issues=moving.filter(f=>f.issue);
      if(editing&&d.outdated) {
        titleLine(home.title||title,1);
        message('');
        return view(`<div class="org-stale"><div class="org-symbol">${icon('clock')}</div>
          <h3>需要重新预览</h3>
          ${note('这份预览使用了旧版分类规则，不能直接整理。请先按新规则核对，无法确定位置的材料会单独列出。')}
          ${btn('reclassify','重新预览','org-primary',d.running)}</div>`,
          `<span>${icon('lock')}只更新本机预览，原件不变。</span>`);
      }
      const waiting=d.files.filter(needsReview).length;
      const hasAI=d.files.some(f=>!f.keep&&f.basis==='ai');
      const isBusy=pending(d);
      if(!editing) filter='all';
      else if(waiting&&waiting===d.files.length) filter='review';
      else if(!d.files.some(filtered)) filter=moving.length?'changed':waiting?'review':'all';
      if(!editing) {folder=null;batch=false;chosen.clear();}
      if(folder!==null&&!d.files.some(f=>inFolder(f)&&filtered(f))) folder=null;
      titleLine(home.title||title, editing||['waiting','analyzing'].includes(d.state)?1:2);
      $('#orgHeading').textContent=editing||isBusy?'整理案件文件夹':'整理记录';
      message(d.error||d.progress,!!d.error);
      if(isBusy&&(d.running||d.state==='waiting')) {
        const analysis=d.state==='analyzing'||d.state==='waiting';
        return view(`<div class="org-stale"><div class="org-symbol">${icon(analysis?'sparkle':'move')}</div>
          <h3>${esc(states[d.state])}</h3>${note(analysis?'完成后会显示目录预览。确认前不会移动文件。':
            d.state==='applying'?'正在按确认的目录整理，完成后自动进入多维文件管理。':'正在核对本次记录和文件位置。')}</div>`,
          `<span>${icon('clock')}${esc(home.title)}</span>${btn('stop','停止')}`);
      }
      const offset=$('.org-controls')?.scrollTop||0;
      const focus=document.activeElement?.dataset.option;
      const top=reset?0:$('.org-list')?.scrollTop||0;
      const folderTop=$('.org-destinations .org-options-list')?.scrollTop||0;
      const kept=d.files.filter(f=>f.keep).length, same=d.files.filter(f=>f.action==='stay').length;
      const verb=d.copy?'复制':'移动';
      const references=d.files.filter(hasLink).length, prep=d.files.filter(preparing).length;
      const fixed=d.files.filter(corrected).length, suggested=d.files.filter(alternative).length;
      const primaryFilters={all:'全部 '+count(d.files),...(moving.length?{changed:'将'+verb+' '+moving.length}:{}),
        ...(waiting?{review:'待判断 '+waiting}:{}),...(issues.length?{conflict:'冲突 '+issues.length}:{}),
        ...(prep?{preparation:'备证线索 '+prep}:{}),...(references?{linked:'有对应页 '+references}:{})};
      const extraFilters={...(kept?{keep:'留在原处 '+kept}:{}),...(same?{stay:'位置不变 '+same}:{}),
        ...(fixed?{corrected:'复核调整 '+fixed}:{}),...(suggested?{advice:'另有建议 '+suggested}:{})};
      const compact=Object.keys(extraFilters).length>0&&Object.keys(primaryFilters).length+Object.keys(extraFilters).length>5;
      const visibleFilters=compact&&!moreFilters ? (Object.hasOwn(extraFilters,filter)?{[filter]:extraFilters[filter]}:{}) : extraFilters;
      const filters=editing?segment('filter',{...primaryFilters,...visibleFilters},filter)+
        (compact?`<button type="button" class="org-quiet" data-cmd="moreFilters" aria-expanded="${moreFilters}">${moreFilters?'收起筛选':'更多筛选'}</button>`:''):'';
      const toolbar=`${editing?planSummary(moving,issues,waiting,hasAI):''}<div class="org-tools">
        <label class="org-search">${icon('search')}<input id="orgSearch" type="search" aria-label="筛选文件" placeholder="搜索文件或文件夹" value="${esc(query)}"></label>
        ${segment('layout',{tree:'按文件夹看',changes:'整理前后对比'},layout)}
        ${editing?btn('scope','选择范围')+btn('bulk',batch?'退出批量':'批量修改'):''}</div>
        <div class="org-tools org-filters">${filters}${folder!==null?btn('clearFolder',(folder.split('/').pop()||'案件主文件夹')+' ×','org-current'):''}
        ${editing&&filter==='keep'?note('留在原处的材料不会发送给 AI。'):editing&&filter==='stay'?note('这些文件已在合适的位置，仍参与分类。'):''}</div>`;
      let commands='',summary=states[d.state];
      if(editing) {
        const applyDisabled=!moving.length||!!issues.length||d.running;
        const ask=settings.agent==='native'?'AI':names[settings.agent];
        const eligible=limit(), suggestAI=!moving.length&&!hasAI&&eligible.some(needsReview);
        const analysis=btn('analyze','请 '+ask+(hasAI?' 重新分析':' 分析'),suggestAI||applyDisabled?'org-primary':'',!eligible.length||d.running);
        const apply=moving.length?btn('apply','核对'+verb+'清单','org-primary',applyDisabled):'';
        commands=analysis+apply;
        summary=(d.copy?'另存副本':'原地整理')+(moving.length?' · 将'+verb+' '+moving.length+' 份':'')
          +(waiting?' · '+waiting+' 份待判断，暂不'+verb:'')+' · 确认前原件不变';
      } else if(isBusy && (d.running||d.state==='waiting'||d.state==='analyzing')) commands=btn('stop','停止');
      else if(d.state!=='undone') {
        const interrupted=d.state==='interrupted'||isBusy;
        commands=btn('undo','撤销整理')+(interrupted?btn('recover','核对并继续','org-primary')+btn('finish','停止剩余操作'):
          btn('home','再次整理')+(d.files.some(f=>['moved','copied','stay'].includes(f.result))?btn('manager','进入多维文件管理','org-primary'):''));
      } else commands=btn('home','返回记录');
      const showTree=editing&&section==='folders';
      const noTargets=showTargets()&&!d.files.some(destinationKnown);
      view(`<div class="org-review" data-section="${editing?section:'results'}" data-open="${mobileTree}">
        <div class="org-side">${editing?segment('section',{folders:'文件夹',rules:'换种分法',assistant:'AI 助手'},section):''}
          <div class="org-controls" ${showTree?'hidden':''}>${editing?choices():results()}</div>
          <div class="org-destinations" ${showTree?'':'hidden'}>
            <div class="org-tree-heading"><h3>${noTargets?'指定文件位置':showTargets()?'可拖入的文件夹':filter==='keep'?'原来的文件夹':'预览中的文件夹'}</h3>${btn('expand',expandAll?'全部收起':'全部展开','org-quiet')}</div>
            <label class="org-search" ${noTargets?'hidden':''}>${icon('search')}<input id="orgFolderSearch" type="search" placeholder="找文件夹" aria-label="查找文件夹" value="${esc(folderSearch)}"></label>
            <button type="button" class="org-root" aria-pressed="${folder===null}" data-cmd="clearFolder">${icon('all')}${filter==='preparation'?'有备证线索的文件':filter==='linked'?'有对应页的文件':filter==='review'?'待判断的文件':'全部文件夹'}<small></small></button>
            <div class="org-options-list" aria-label="文件夹列表" tabindex="0"></div>
            ${editing?`<div class="org-keep-drop" data-keep>拖到这里，留在原处</div>${noTargets?'':note('点文件看原件，拖进文件夹换位置。')}`:''}
          </div>
        </div>
        <div class="org-files">${toolbar}<div class="org-batch"></div>
          <div class="org-reading-context"><h3>点文件切换预览</h3>${btn('closeReader','返回整理')}</div>
          <div class="org-list" tabindex="0" aria-label="材料清单"></div></div>
        <aside class="org-reader" aria-label="原件预览" hidden></aside>
        </div>`,
        `<span>${icon('lock')}${esc(summary)}
        ${d.skipped.length?btn('skipped','已跳过 '+d.skipped.length+' 项','org-quiet'):''}</span><div class="org-line">${commands}</div>`);
      $('.org-controls').scrollTop=editing?offset:0;
      rows();
      if(editing) sidebar(folderTop);
      if(top) {
        $('.org-list').scrollTop=top;
        $('.org-list').dispatchEvent(new Event('scroll'));
      }
      if(focus) panel.querySelector('[data-option="'+focus+'"][aria-pressed=true]')?.focus({preventScroll:true});
    }
    function filtered(f) {
      if(filter==='corrected') return corrected(f);
      if(filter==='advice') return alternative(f);
      return filter==='all'||filter==='preparation'&&preparing(f)||filter==='linked'&&hasLink(f)||filter==='conflict'&&f.issue||filter==='keep'&&f.keep||filter==='review'&&needsReview(f)||filter==='stay'&&f.action==='stay'||filter==='changed'&&changed(f);
    }
    function inFolder(f) {
      return folder===null||(!needsReview(f)||!draft.copy&&!showTargets())&&(folderOf(f)===folder||f.dst.startsWith(folder+'/'));
    }
    function matches() {
      const q=query.trim().toLowerCase();
      const list=draft.files.filter(f=>filtered(f)&&inFolder(f)&&
          (!q||[f.src,f.dst,f.stage,f.party,f.kind,f.special,f.review,searchLinks(f),preparing(f)?preparationLabel(f):"",f.review_note,f.suggested_path].join(' ').toLowerCase().includes(q)));
      if(layout==='tree') {
        list.sort((a,b)=>Number(needsReview(a))-Number(needsReview(b))||(draft.copy&&Number(a.keep)-Number(b.keep))||compareFolders(folderOf(a),folderOf(b))||compare(a.dst,b.dst));
      }
      return list;
    }
    const packets=new Map();
    const packetKey=f=>f.bundle&&JSON.stringify([f.src.slice(0,f.src.lastIndexOf('/')+1),f.bundle]);
    function rows(reset=false) {
      const list=matches(),edit=draft.state==='preview';
      const groups=new Map();
      packets.clear();
      const totals=new Map();
      if(edit&&!batch&&!query&&layout==='tree') {
        for(const f of draft.files) {
          const key=packetKey(f);
          if(key) totals.set(key,(totals.get(key)||0)+1);
        }
      }
      const docs=list.map(f=>{
        const folder=folderOf(f);
        const original=!!(draft.copy&&f.keep);
        const key=(needsReview(f)?'r':original?'s':'d')+folder;
        let group=groups.get(key);
        const heading=layout==='tree'&&!group;
        if(!group) {
          group={folder,original,size:0,members:[]};
          groups.set(key,group);
        }
        group.size++;
        group.members.push(f);
        return {f,group,heading};
      });
      // Only offer the shortcut for a complete, unmodified packet. A filter,
      // a split destination or a hand-picked exception must never expand it.
      for(const group of groups.values()) {
        const first=group.members[0], key=packetKey(first);
        if(group.size>1&&totals.get(key)===group.size&&group.members.every(
          f=>packetKey(f)===key&&!f.keep&&!f.override&&!f.locked&&!f.uncertain&&!f.issue
        )) packets.set(first.id,group.members.map(f=>f.id));
      }
      listView=StellaFileScroll.attach($('.org-list'),{
        key:item=>item.f.id,
        height:({heading})=>64+(heading?38:0),
        focus:'.org-file, .org-edit, .org-tick, .org-hold',
        row:({f,group,heading})=>{
          const {folder,original,size}=group;
          const waiting=needsReview(f), locate=edit&&!waiting;
          const path=(waiting?'待判断 · 原位置　':original?'保留原件 · ':'')+(folder||'案件主文件夹');
          const element=locate?'button':'div';
          const headingRow=heading?`<${element} class="org-folder" ${locate?'type="button" data-cmd="locate" data-folder="'+esc(folder)+'"':''} ${locate&&!original?'data-destination="'+esc(folder)+'"':''} title="${esc(path)}">${folderIcon()}<strong>${esc(path)}</strong><small>${size} 份</small>${locate?icon('chevron'):''}</${element}>`:'';
          const header=heading&&packets.has(f.id)?`<div class="org-packet">${headingRow}${btn('packet:'+f.id,'整组调整','org-quiet')}</div>`:headingRow;
          const checked=chosen.has(f.id), canDrag=edit&&!f.keep;
          const name=f.dst.split('/').pop(), concern=attention(f);
          const source=f.src.includes('/')?f.src.slice(0,f.src.lastIndexOf('/')):'案件主文件夹';
          const stamp=f.bundle&&f.events?.find(e=>e.label==='材料标注日期');
          const topic=source.split('/').pop().replace(/^#+/,'');
          const subject=topic&&topic!=='案件主文件夹'&&!/^\d+$/.test(topic)?topic:f.bundle;
          const byDate=stamp&&/^\d{4}[-年.]?\d{1,2}[-月.]?\d{1,2}日?(?:[ _（）()\d-]*)\.[^.]+$/.test(name);
          const location=layout==='tree'?(f.keep?concern:stamp?(byDate?subject+' · ':'材料日期　')+stamp.date+(stamp.estimated?'（推测）':''):'来自　'+source):'原来　'+f.src;
          const reason=f.issue||f.error;
          const advise=filter==='advice'&&alternative(f);
          const status=filter==='corrected'?actions[f.action]:advise?'':waiting?'待判断':!edit?actions[f.result||f.action]:reason?'冲突':!f.keep&&concern?concern:f.override?'指定位置':filter==='all'?actions[f.action]:'';
          const caption=advise?'建议放入　'+suggestedFolder(f):filter==='corrected'&&layout==='tree'?f.reason:
            preparing(f)?[preparationLabel(f),f.review_note].filter(Boolean).join(' · '):waiting?(layout==='tree'?'':'待判断 · ')+concern:layout==='tree'?location:f.keep?'留在原处':f.action==='stay'?'位置不变':'→ '+f.dst;
          return `<div class="org-item">${header}<div class="org-row ${reason?'org-conflict':''}" data-selected="${checked}">
            ${edit&&batch?`<button class="org-tick" type="button" role="checkbox" aria-label="选择 ${esc(f.src)}" aria-checked="${checked}" data-cmd="tick:${f.id}">${checked?icon('check'):''}</button>`:''}
            <button class="org-file" type="button" data-cmd="file:${f.id}" draggable="${canDrag}" ${edit?'aria-pressed="'+(readingFile===f.id)+'"':''} title="${esc([f.src,waiting?'待判断':'→ '+f.dst,concern,waiting?'':f.reason,edit?'点开看原件，拖动换位置':'查看详情'].filter(Boolean).join('\n'))}">
              ${fileIcon(name)}<span class="org-file-info"><strong>${esc(layout==='tree'?name:location)}</strong>
              ${reason&&layout==='tree'?`<b>${esc(reason)}</b>`:`<span>${fileSource(f)}${esc(caption)}</span>`}</span>${edit?`<span class="org-look">${icon('eye')}<span>预览</span></span>`:''}</button>
            ${status?`<span class="org-tag" title="${esc(concern)}">${esc(status)}</span>`:''}
            ${edit&&!batch&&advise?btn('adopt:'+f.id,'采用建议','org-quiet org-edit'):edit&&!batch&&!f.keep?btn('edit:'+f.id,waiting?'指定位置':'修改','org-quiet org-edit'):''}
            ${edit&&!batch?btn('keep:'+f.id,f.keep?'加入整理':'留在原处','org-quiet org-hold'):''}</div></div>`;
        }
      });
      listView.render(docs,{reset,empty:`<div class="org-empty">${icon('search')}${note('这里没有符合条件的文件')}${filter!=='all'||folder!==null||query?btn('reset','查看全部文件'):''}</div>`});
      $('.org-batch').innerHTML=edit&&batch?`${btn('select','选中这 '+list.length+' 份','org-quiet',!list.length)}${chosen.size?btn('clear','取消选择','org-quiet')+btn('batch','修改已选 '+chosen.size+' 份')+btn('keepBatch','留在原处')+btn('includeBatch','加入整理'):note('勾选要一起修改的文件。')}`:'';
    }
    // Include intermediate nodes even when no file is stored directly there.
    function folderCounts(files=draft.files.filter(destinationKnown)) {
      const entries=new Map();
      for(const f of files) {
        let path='';
        for(const part of folderOf(f).split('/')) {
          path=path?path+'/'+part:part;
          entries.set(path,(entries.get(path)||0)+1);
        }
      }
      return entries;
    }
    function destinationList(host,paths) {
      const list=StellaFileScroll.attach(host,{
        height:42,focus:'button',key:path=>path,
        row:path=>`<button type="button" class="org-folder" data-destination="${esc(path)}" title="${esc(path)}">
          ${folderIcon()}<strong>${esc(path||'案件主文件夹')}</strong></button>`
      });
      list.render(paths,{reset:true,empty:note('没有匹配的文件夹')});
      return list;
    }
    function sidebar(top) {
      const host=$('.org-destinations .org-options-list');
      const files=draft.files.filter(filtered);
      $('.org-root small').textContent=count(files);
      // A tentative file's current path is never a proposed destination.
      // Keep the known folders available for drag-and-drop while reviewing it.
      const entries=folderCounts(showTargets()?draft.files.filter(destinationKnown):files.filter(f=>!draft.copy||!needsReview(f)&&!f.keep)), children=new Map();
      const parentOf=path=>path.includes('/')?path.slice(0,path.lastIndexOf('/')):null;
      for(const path of entries.keys()) {
        const parent=parentOf(path);
        if(!children.has(parent)) children.set(parent,[]);
        children.get(parent).push(path);
      }
      for(const paths of children.values()) paths.sort(compareFolders);
      const input=$('#orgFolderSearch');
      const opened=path=>fold.has(path)?fold.get(path):expandAll||(!collapseAll&&!path.includes('/'));
      let treePaths=[];
      function show(scrollTop=0) {
        const keyword=folderSearch.trim().toLowerCase();
        const visible=[], hits=new Set();
        if(keyword) {
          for(const path of entries.keys()) {
            if(!path.toLowerCase().includes(keyword)) continue;
            for(let item=path;item!==null&&!hits.has(item);item=parentOf(item)) hits.add(item);
          }
        }
        function branch(parent,depth) {
          for(const path of children.get(parent)||[]) {
            if(keyword&&!hits.has(path)) continue;
            const open=keyword?searchFold.get(path)!==false:opened(path);
            visible.push({path,depth,open});
            if(open) branch(path,depth+1);
          }
        }
        branch(null,0);
        treePaths=visible;
        folderList=StellaFileScroll.attach(host,{
          height:38,focus:'.org-target-link, button.org-fold',key:item=>item.path,
          row:({path,depth,open})=>{
            const name=path.split('/').pop()||'案件主文件夹', attr=esc(path);
            return `<div class="org-node" style="--level:${Math.min(depth,10)}">
              ${children.has(path)?`<button type="button" class="org-fold" data-branch="${attr}" aria-expanded="${open}" aria-label="${open?'收起':'展开'}${esc(name)}">${icon('chevron')}</button>`:'<span class="org-fold"></span>'}
              <button type="button" class="org-target-link" data-destination="${attr}" aria-pressed="${path===folder}" title="${attr}" aria-label="${attr||'案件主文件夹'}，${entries.get(path)} 份">
              ${folderIcon()}<strong>${esc(name)}</strong><small>${entries.get(path)}</small></button></div>`;
          }
        });
        folderList.render(visible,{top:scrollTop,empty:note(showTargets()&&!entries.size?
          '还没有确定的文件夹。点「指定位置」选择或新建文件夹。':'没有匹配的文件夹')});
        $('[data-cmd=expand]').hidden=children.size<2||!!keyword;
      }
      show(top);
      if(revealFolder&&folder!==null) {
        revealFolder=false;
        const target=treePaths.findIndex(item=>item.path===folder);
        if(target>=0) folderList.reveal(target);
      }
      input.oninput=()=>{folderSearch=input.value;searchFold.clear();show();};
      host.onclick=event=>{
        const link=event.target.closest('button');
        if(!link||busy||drag) return;
        if(link.hasAttribute('data-branch')) {
          const path=link.dataset.branch;
          (folderSearch.trim()?searchFold:fold).set(path,link.getAttribute('aria-expanded')!=='true');
          show(host.scrollTop);
          host.querySelector('[data-branch="'+CSS.escape(path)+'"]')?.focus({preventScroll:true});
          return;
        }
        if(folder===null) folderReturn=$('.org-list').scrollTop;
        if(showTargets()) filter='all';
        folder=link.dataset.destination;
        if(children.has(folder)) (folderSearch.trim()?searchFold:fold).set(folder,true);
        mobileTree=false;
        query='';
        render(true);
      };
    }
    // Dragging adjusts only the reviewed draft. Keep platform file drops and other cases out.
    let drag;
    function finishDrag() {
      if(!drag) return;
      drag.target?.classList.remove('org-target');
      drag.edge.stop();
      panel.classList.remove('org-dragging');
      $('.org-destinations').hidden=section!=='folders';
      drag=null;
    }
    function highlight(element) {
      const target=element?.closest('[data-destination],[data-keep]');
      if(drag.target===target) return;
      drag.target?.classList.remove('org-target');
      drag.target=target;
      target?.classList.add('org-target');
    }
    panel.addEventListener('dragstart',event=>{
      const source=event.target.closest('.org-file[draggable=true]');
      if(!source||busy||sheet?.open||draft?.state!=='preview') return;
      const file=draft.files.find(f=>'file:'+f.id===source.dataset.cmd);
      if(!file||file.keep) return;
      event.stopPropagation();
      event.dataTransfer.effectAllowed='move';
      event.dataTransfer.setData('application/x-stella-plan','destination');
      source.addEventListener('dragend',finishDrag,{once:true});
      panel.classList.add('org-dragging');
      $('.org-destinations').hidden=false;
      const host=$('.org-destinations .org-options-list');
      drag={file,version:draft,host,edge:StellaFileScroll.dragEdge(host,highlight)};
    });
    function dragOver(event) {
      if(!drag) return;
      drag.edge.update(event);
      if(!drag.host.contains(event.target)) highlight(event.target);
      if(!drag.target) return;
      event.preventDefault();
      event.stopPropagation();
      event.dataTransfer.dropEffect='move';
    }
    panel.addEventListener('dragenter',dragOver);
    panel.addEventListener('dragover',dragOver);
    panel.addEventListener('dragleave',event=>{
      if(drag&&!panel.contains(event.relatedTarget)) drag.edge.stop();
    });
    panel.addEventListener('keydown',event=>{
      if(drag&&event.key==='Escape') {event.preventDefault();finishDrag();}
    });
    panel.addEventListener('drop',event=>{
      if(!drag) return;
      event.preventDefault();
      event.stopPropagation();
      const {file,version}=drag;
      const target=event.target.closest('[data-destination],[data-keep]');
      finishDrag();
      if(!target||busy||draft!==version) return;
      const destination=target.dataset.destination;
      const next=destination===undefined?{keep:true}:{override:[destination,file.dst.split('/').pop()].filter(Boolean).join('/')};
      if(next.override===file.dst&&!needsReview(file)) return;
      run(async()=>{
        await change({ids:[file.id],fields:next});
        if(!panel.isConnected) return;
        const corrected=draft.files.find(f=>f.id===file.id);
        const index=matches().findIndex(f=>f===corrected);
        if(index>=0) listView.reveal(index);
        message(corrected.issue||(next.keep?'已设为保留原位':'预览位置已更新，分类信息未变')+'。可用「上一版」恢复。',!!corrected.issue);
      });
    });
    function sheetView(heading,html,action='',label='确认') {
      openReview(heading,'org-editor',`<div class="org-body">${html}</div>`,action,label,action?'取消':'关闭');
    }
    function scopePicker() {
      const files=draft.files, selected=new Set(files.filter(f=>!f.keep).map(f=>f.src));
      sheetView('选择整理范围',note('按原目录选择要整理的材料。取消勾选的文件保留原位，也不会发送给 AI。')+
        '<div class="org-line">'+btn('scopeAll','包括之前保留的文件')+btn('scopeNone','全部取消')+'<span class="org-total"></span></div>'+
        '<input id="orgScopeSearch" type="search" aria-label="查找原文件" placeholder="搜索原文件名或所在文件夹"><div class="org-select apf-picker" tabindex="0" aria-label="整理范围"></div>',
        'scopeSave','应用范围');
      const pane=sheet.querySelector('.org-select'), opened=new Set();
      const paths=files.map(f=>f.src), sizes=new Map(), folders=new Map();
      for(const path of paths) {
        const parts=path.split('/');
        parts.pop();
        let parent='';
        for(const part of parts) {
          parent+= (parent?'/':'')+part;
          if(!folders.has(parent)) folders.set(parent,[]);
          folders.get(parent).push(path);
        }
      }
      const search=sheet.querySelector('#orgScopeSearch');
      sheet._list=StellaFileScroll.attach(pane,{
        height:44,focus:'.apf-check, .apf-open',key:item=>item.path,
        row:item=>{
          const path=item.path, n=sizes.get(path), total=folders.get(path)?.length;
          const options={depth:search.value.trim()?0:path.split('/').length-1,checked:selected.has(path)};
          if(total) Object.assign(options,{checked:n===total,mixed:n>0&&n<total,expanded:opened.has(path),meta:n+' / '+total+' 份'});
          return ApexFilePicker.row(item,options);
        },after:el=>ApexFilePicker.sync(el)
      });
      function draw(reset=false) {
        const items=[],q=search.value.trim().toLowerCase();
        const visible=path=>!path.includes('/')||opened.has(path.slice(0,path.lastIndexOf('/')));
        if(q) {
          for(const path of paths) if(path.toLowerCase().includes(q)) items.push({path,name:path});
        } else {
          for(const [path,list] of folders) if(visible(path)) {
            sizes.set(path,list.filter(p=>selected.has(p)).length);
            items.push({path,is_directory:true});
          }
          for(const path of paths) if(visible(path)) items.push({path});
        }
        items.sort((a,b)=>compare(a.path,b.path));
        sheet._list.render(items,{reset,empty:note('未找到文件')});
        sheet.querySelector('.org-total').textContent='已选 '+selected.size+' / '+files.length+' 份';
      }
      search.oninput=()=>draw(true);
      ApexFilePicker.attach(pane,{
        change(path,checked) {
          for(const key of folders.get(path)||[path]) checked?selected.add(key):selected.delete(key);
          draw();
        },
        open(path) {
          if(opened.has(path)) for(const key of [...opened]) {
            if(path===key||key.startsWith(path+'/')) opened.delete(key);
          } else opened.add(path);
          draw();
        }
      });
      sheet._action=cmd=>{
        if(cmd==='scopeSave') return change({scope:files.filter(f=>selected.has(f.src)).map(f=>f.id)});
        if(cmd==='scopeAll') paths.forEach(p=>selected.add(p));
        if(cmd==='scopeNone') selected.clear();
        draw();
      };
      draw();
    }
    // Keep the actual list and its scroll position while reading an original.
    // Replacing the draft, changing filters or leaving the page drops all blobs.
    function markReader() {
      for(const link of panel.querySelectorAll('.org-file[aria-pressed]')) {
        link.setAttribute('aria-pressed',String(link.dataset.cmd==='file:'+readingFile));
      }
    }
    function closeReader(restore=false) {
      if(!readingFile) return;
      const prior=readingFile;
      closeContent?.();
      closeContent=null;
      readingFile='';readingWide=false;
      const pane=$('.org-reader');
      pane.hidden=true;
      pane.replaceChildren();
      delete $('.org-review').dataset.reading;
      panel.classList.remove('org-reading');
      markReader();
      if(restore) {
        const index=matches().findIndex(f=>f.id===prior);
        if(index>=0) listView.reveal(index);
        const link=$('[data-cmd="'+CSS.escape('file:'+prior)+'"]');
        (link||$('.org-list')).focus({preventScroll:true});
      }
    }
    function fileSource(file) {
      const match=file.book_match;
      if(!match||file.keep) return '';
      if(match.alternatives?.length) return '有 '+(1+match.alternatives.length)+' 处对应材料 · ';
      const pages=match.pages;
      const label=pages.length>1?'第 '+pages[0]+' 页等':'第 '+pages[0]+' 页';
      const clue=match.partial?'局部见':match.similar?'相似页见':'同图见';
      return esc((match.party||clue+(match.book_party||''))+(match.compilation?'聊天汇编':'证据册')+label+(match.item_number?' · 清单第 '+match.item_number+' 项':'')+' · ');
    }
    function readFile(id,step=0,target='',choice=0) {
      const list=matches(), from=list.findIndex(f=>f.id===id), index=from+step;
      if(from<0||!list[index]||draft.state!=='preview') return;
      const file=list[index], first=!file.keep&&file.book_match;
      const sources=first?[first,...(first.alternatives||[])]:[];
      const match=sources[choice];
      const linked=key=>key&&draft.files.find(f=>f.id===key&&!f.keep);
      const book=linked(match?.book), register=linked(match?.register);
      const shown=(target==='register'?register:target==='book'?book:null)||file;
      const name=shown.src.split('/').pop(), lookingUp=shown!==file;
      const citations=sources.map((m,i)=>{
        if(!linked(m.book)) return '';
        const label=m.compilation?'聊天汇编':(m.party||m.book_party||'')+'证据册';
        const title=sources.length>1?m.title:label;
        const range=m.pages.length>1?'第 '+m.pages[0]+' 页等':'第 '+m.pages[0]+' 页';
        const jump=btn('book:'+i,'查看'+title+range,'org-quiet');
        const item=linked(m.register)?btn('register:'+i,'查清单第 '+m.item_number+' 项','org-quiet'):'';
        return '<div class="org-line">'+jump+item+'</div>';
      }).join('');
      closeContent?.();
      readingFile=file.id;
      const pane=$('.org-reader');
      pane.hidden=false;
      panel.classList.add('org-reading');
      $('.org-review').dataset.reading=readingWide?'wide':'split';
      const position=file.keep||needsReview(file)||file.action==='stay'?'留在原处':(draft.copy?'将复制到':'将移到');
      const destination=folderOf(file)||'案件主文件夹';
      const explain=file.issue||file.review||file.reason||attention(file);
      pane.innerHTML=`<div class="org-reader-head">
          <div class="org-line">
            <button type="button" data-cmd="prevFile" ${index===0?'disabled':''}>${icon('chevron')}上一份</button>
            <span>${index+1} / ${list.length}</span>
            <button type="button" data-cmd="nextFile" ${index===list.length-1?'disabled':''}>下一份${icon('chevron')}</button>
            <button type="button" data-cmd="wide" aria-pressed="${readingWide}">${icon('expand')}${readingWide?'还原':'放大看'}</button>
            <button type="button" data-cmd="closeReader" aria-label="关闭预览" title="关闭预览 (Esc)">${icon('close')}</button>
          </div>
          <h3 tabindex="-1" title="${esc(shown.src)}">${fileIcon(name)}<span>${esc(name)}</span></h3>
        </div>
        <div class="org-reader-body"></div>
        <div class="org-reader-foot">
          ${lookingUp?btn('original','返回原件'):citations}
          ${shown===book&&match.pages.length>1?note('对应第 '+match.pages.slice(0,8).join('、')+(match.pages.length>8?' 等':'')+' 页'):''}
          ${book&&(sources.length===1||lookingUp)&&!match.confirmed&&match.book_party?note((match.partial?'只对上局部画面':match.similar?(match.pages.length>1?'连续多页相似':'画面相似，请核对细节'):'内容相符')+'，可关联到'+match.book_party+'证据。原件是否另行提交仍需核实。'):''}
          ${lookingUp?note('正在核对「'+file.src.split('/').pop()+'」，可滚动查看前后页。'):`
          ${preparing(file)?note(preparationLabel(file)+' · 未确认递交'):''}
          ${alternative(file)?note('另一个可选位置　'+suggestedFolder(file))+btn('adopt:'+file.id,'采用建议','org-quiet'):''}
          <details ${preparing(file)?'open':''}><summary title="${esc(destination)}">${position}　${esc(destination)}</summary>
            ${note('原件　'+file.src)}
            ${explain?note(explain):''}${file.reading?note('分类依据　'+file.reading):''}
          ${file.review_note?note('AI 找到的线索，尚未确认　'+file.review_note):''}
          </details>
          <div class="org-line">
            <span>${icon('lock')}本机只读</span>
            ${btn('keep:'+file.id,file.keep?'加入整理':'留在原处','org-quiet')}
            ${file.keep?'':btn('edit:'+file.id,needsReview(file)?'指定位置':'修改分类')}
          </div>`}
        </div>`;
      markReader();
      listView.reveal(index);
      pane.querySelector('h3').focus({preventScroll:true});
      closeContent=StellaOrganizerReader.open(pane.querySelector('.org-reader-body'),{
        url:base+'/organizer/preview',body:{...ref(),file_id:shown.id},name,
        initialPage:shown===file?1:shown===register?match.register_page:match.pages[0]
      });
    }
    function detail(id,packet) {
      const file=draft.files.find(f=>f.id===id);
      const ids=packet||(file?[id]:[...chosen]);
      const edit=draft.state==='preview';
      const inputs=Object.entries(fields).filter(([key])=>key!=='override').map(([key,name])=>{
        const date=key==='received'||key==='submitted';
        const guess=date&&file&&inferred(file,key);
        const defaults={
          stage:draft.business==='court'?['一审','二审','执行']:[],
          party:({court:['原告','被告'],arbitration:['申请人','被申请人']}[draft.business]||[]).concat('我方','对方'),
          kind:['法律文书','证据','其他材料'],special:['委托','鉴定程序','保全材料']
        };
        const values=edit&&defaults[key]?[...new Set([...defaults[key],...draft.files.map(f=>f[key]).filter(v=>v&&!v.includes('待核')&&v.length<=9)])].slice(0,4):[];
        return `<div><label>${name}${guess?'（推测）':''}
          ${date&&edit?`<span class="org-date"><input type="date" data-key="${key}" value="${esc(file?.[key])}"><span aria-hidden="true">${esc(file?.[key]||'选择日期')}</span></span>`:
          `<input type="text" data-key="${key}" value="${esc(file?.[key])}" ${edit?'':'readonly'}>`}</label>
          ${values.length?`<div class="org-presets">${values.map(v=>`<button type="button" data-preset="${esc(v)}" aria-pressed="${file?.[key]===v}">${esc(v)}</button>`).join('')}</div>`:''}
          ${guess&&edit?btn('date:'+key,'确认这个日期','org-quiet'):''}</div>`;
      }).join('');
      const location=file?`<div class="org-location">
        <div class="org-filename">${fileIcon(file.src)}<h3>${esc(file.src.split('/').pop())}</h3></div>
        ${note('原位置　'+file.src)}${file.error||file.issue?`<p class="org-warning">${esc(file.error||file.issue)}</p>`:''}
        ${needsReview(file)?`<div class="org-review-note"><strong>待判断，暂不${draft.copy?'复制':'移动'}</strong>${note(attention(file))}</div>`:''}
        ${edit&&!file.keep?`<h3>放到哪个文件夹？</h3><div class="org-crumbs" aria-label="预览位置"></div>
          <div class="org-line">${btn('dest','换个文件夹')}${btn('child','新建子文件夹')}${btn('automatic','按规则安排','org-quiet')}</div>
          <div class="org-add org-line" hidden><input id="orgChild" maxlength="120" placeholder="新文件夹名称" aria-label="新文件夹名称">${btn('append','添加')}${btn('skipChild','取消','org-quiet')}</div>
          <div class="org-target-picker" hidden><input type="search" placeholder="搜索预览中的文件夹" aria-label="搜索目标文件夹">
          <div class="org-options-list" aria-label="可选文件夹" tabindex="0"></div></div>
          <div class="org-location-hint"></div>
          <details><summary>改文件名或手动填写位置</summary><label>相对案件文件夹的位置，含完整文件名
            <input type="text" data-key="override" value="${esc(file.override)}" placeholder="${esc(file.dst)}"></label></details>`:
          note(file.keep?'已选留在原处。要换位置，请返回预览，点「加入整理」。':'预览位置　'+file.dst)}
          ${note([{ai:'AI 分析',manual:'手工更正',local:'本机判断'}[file.basis],file.reading,file.reason!==file.review?file.reason:''].filter(Boolean).join(' · '))}
          ${file.review_note?note('AI 找到的线索，尚未确认　'+file.review_note):''}
          ${file.events?.map(e=>note([e.date,e.label,e.estimated?'推测':''].join(' '))).join('')||''}
        </div>`:'';
      sheetView(file?'文件详情':'一起修改 '+ids.length+' 份文件',`<div class="org-edit-grid">${location}
        <div class="org-fieldset"><h3>分类和日期</h3>${!file?note('只修改你填过的项目。使用相同的日期和批次名称，可把材料归到一起。'):''}
        <div class="org-form">${inputs}</div>
        ${note('多个阶段或当事人用顿号分隔，第一项决定默认位置。时间轴会标出推测的日期。')}
        ${edit?note('保存更正后，再次分析会跳过这些文件。'):''}</div></div>`,
        edit?'save:'+(id||''):'','保存到预览');
      sheet._ids=ids;
      for(const presets of sheet.querySelectorAll('.org-presets')) {
        const input=presets.parentNode.querySelector('input');
        input.oninput=()=>presets.querySelectorAll('button').forEach(choice=>choice.setAttribute('aria-pressed',String(input.value===choice.dataset.preset)));
        presets.onclick=event=>{
          const choice=event.target.closest('[data-preset]');
          if(choice) {input.value=choice.dataset.preset;input.oninput();}
        };
      }
      if(!file||!edit) return;
      for(const confirm of sheet.querySelectorAll('[data-cmd^="date:"]')) {
        const input=confirm.parentNode.querySelector('input');
        confirm.onclick=()=>{
          input.dataset.confirmed='yes';confirm.disabled=true;confirm.textContent='保存后确认';
        };
      }
      if(file.keep) return;
      const target=sheet.querySelector('[data-key=override]');
      const picker=sheet.querySelector('.org-target-picker');
      const add=sheet.querySelector('.org-add'), child=add.querySelector('input');
      const crumbs=sheet.querySelector('.org-crumbs');
      const search=picker.querySelector('input');
      const folders=['',...[...folderCounts().keys()].filter(Boolean).sort(compareFolders)];
      const parts=()=>(target.value||file.dst).split('/');
      const draw=()=>{
        const route=parts();
        const name=route.pop();
        crumbs.innerHTML=['案件主文件夹',...route].map((part,index)=>`<button type="button" data-level="${index}">${folderIcon()}${esc(part)}</button>`).join(icon('chevron'));
        sheet.querySelector('.org-location-hint').innerHTML=note((target.value?'已指定位置':needsReview(file)?'当前仍在原位置':'按规则安排')+' · '+name+'。点击上面的文件夹可以回到那一层。');
      };
      const choose=path=>{
        target.value=[path,parts().pop()].filter(Boolean).join('/');
        picker.hidden=add.hidden=true;
        draw();
      };
      crumbs.onclick=event=>{
        const item=event.target.closest('[data-level]');
        if(item) choose(parts().slice(0,Number(item.dataset.level)).join('/'));
      };
      target.oninput=draw;
      draw();
      const show=()=>{
        const q=search.value.trim().toLowerCase();
        sheet._list=destinationList(picker.querySelector('.org-options-list'),folders.filter(folder=>!q||folder.toLowerCase().includes(q)));
      };
      search.oninput=show;
      sheet.querySelector('[data-cmd=dest]').onclick=()=>{
        add.hidden=true;
        picker.hidden=!picker.hidden;
        if(!picker.hidden) {
          show();search.focus();
          picker.scrollIntoView({block:'nearest'});
        }
      };
      picker.onclick=event=>{
        const choice=event.target.closest('[data-destination]');
        if(choice) choose(choice.dataset.destination);
      };
      sheet.querySelector('[data-cmd=child]').onclick=()=>{
        picker.hidden=true;add.hidden=false;child.value='';child.focus();
      };
      sheet.querySelector('[data-cmd=skipChild]').onclick=()=>{add.hidden=true;child.oninput();};
      const append=()=>{
        const name=child.value.trim();
        const warn=sheet.querySelector('[role="alert"]');
        if(/^(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9¹²³])(?: *\.|$)/i.test(name)) {
          warn.textContent='Windows 保留了这个名称，请换个文件夹名称。';child.focus();return false;
        }
        if(new TextEncoder().encode(name).length>255) {
          warn.textContent='文件夹名太长，请缩短一些。';child.focus();return false;
        }
        if(!name||/[\\/<>|:*?"\x00-\x1f]|^\.|^~\$|\.$|\.(lnk|url|webloc|alias)$/i.test(name)) {
          sheet.querySelector('[role="alert"]').textContent='请输入一个文件夹的名称，不能含有斜杠或特殊符号。';
          child.focus();
          return false;
        }
        choose([...parts().slice(0,-1),name].join('/'));
        return true;
      };
      child.oninput=()=>{sheet.querySelector('[role="alert"]').textContent='';};
      child.onkeydown=event=>{if(event.key==='Enter'&&!event.isComposing) {event.preventDefault();append();}};
      sheet.querySelector('[data-cmd=append]').onclick=append;
      sheet._prepare=()=>add.hidden||!child.value.trim()||append();
      sheet.querySelector('[data-cmd=automatic]').onclick=()=>{
        target.value='';
        target.placeholder='按整理规则自动安排';
        picker.hidden=add.hidden=true;
        draw();
      };
    }
    async function change(body) {
      const updated=await api('revise',{...ref(),...body});
      sheet?.close();
      setDraft(updated);
    }
    // A checkpoint replaces the workspace temporarily. Keep the exact list,
    // scroll position and filters alive underneath until the user decides.
    function checkpoint(title,summary,caption,paths,action,label) {
      const page=openReview(title,'org-checkpoint',`<div class="org-check-grid">
        <div class="org-check-info">${summary}</div>
        <div class="org-check-list"><h3>${esc(caption)} · ${count(paths)} ${action?'份':'项'}</h3><ol tabindex="0" aria-label="${esc(caption)}"></ol></div></div>`,action,label);
      page._list=manifest(page.querySelector('ol'),paths);
    }
    function openReview(title,style,html,action,label,cancel='返回预览') {
      sheet?.close();
      const previous=document.activeElement;
      const page=document.createElement('section');
      sheet=page;
      page.className='org-sheet '+style;
      page.setAttribute('aria-label',title);
      page.open=true;
      page.innerHTML=`<h2 tabindex="-1">${esc(title)}<small title="${esc(home.title||home.bound||'')}">${esc(home.title||home.bound||'')}</small></h2>${html}
        <div role="alert" class="org-warning"></div><footer>${btn('dismiss',cancel)}${action?btn(action,label,'org-primary'):''}</footer>`;
      page.close=()=>{
        if(!page.open) return;
        page.open=false;
        page._list?.destroy();
        page.remove();
        panel.classList.remove('org-checking');
        previous?.focus({preventScroll:true});
      };
      page.onkeydown=event=>{
        if(event.key==='Escape'&&!busy&&!document.querySelector('#apexDatePicker.show')) page.close();
      };
      panel.append(page);
      panel.classList.add('org-checking');
      page.querySelector('h2').focus({preventScroll:true});
      return page;
    }
    function reviewAI(mode) {
      const files=mode==='refine'?draft.files.filter(f=>!f.keep):limit();
      if(!files.length) throw new Error('还没有可分析的材料。请先选择整理范围。');
      const native=settings.agent==='native',model=home.models.items.find(m=>m.value===settings.model);
      if(native&&!model) {
        section='assistant';render();
        $('.org-controls [data-option=agent]')?.scrollIntoView({block:'nearest'});
        return message('请在设置中接入 AI 模型，或在「AI 助手」里选择已授权的工具。',true);
      }
      const recipient=native?names.native+' · '+model.label:names[settings.agent];
      const omitted=draft.files.length-files.length;
      const unreadable=files.filter(f=>!f.supported).length;
      const waiting=files.filter(needsReview).length;
      const summary=`<div class="org-check-title">${icon('sparkle')}<h3>${esc(recipient)}</h3></div>
        <strong>会发给 AI 什么？</strong>
        <p>案件名称、类型和阶段，材料名称和所在文件夹，整理习惯统计、分类方式及你的要求。</p>
        ${waiting?`<p>本次共 ${count(files)} 份，包含 ${waiting} 份待判断的材料。</p>`:''}
        ${mode==='refine'?'<p>还会发送当前分类和预览位置，包括手工更正的分类。只调整方案，不重读原件。</p>':
          `<strong>本次阅读方式</strong>${segment('reviewRead',readingModes,mode)}
          <p class="org-read-hint" aria-live="polite">${readingHint(mode,settings.agent)}</p>
          ${draft.business==='court'?`<p class="org-book-hint" ${compareBooks(mode,settings.agent)?'':'hidden'}>本机会比对所选的证据册、聊天汇编和原图，让 AI 结合对应页、清单和笔录核对。聊天汇编中的同图只作线索。</p>`:''}
          <p>读取时 AI 可以看到正文和页面图片。${unreadable?unreadable+' 份格式不支持，只提供文件名和位置。':''}</p>
          ${native&&settings.ocr==='yes'?`<p class="org-warning">模型无法看图时，扫描页和文档内的图片还会发送给 ${esc(home.ocr.provider)} 识别文字。</p>`:''}`}
        ${prompt.trim()?`<strong>你的要求</strong><p>${esc(prompt)}</p>`:''}
        <strong>哪些文件不会发送？</strong>
        <p>留在原处的材料${mode==='refine'?'':'和手工更正过的材料'}不会发送。${omitted?'本次共排除 '+omitted+' 份。':''}</p>
        ${note('搜索和批量勾选不改变发送范围。要增减文件，请返回预览，点「选择范围」。')}
        ${native?'':note('下一步还需要核对扩展权限。')}
        <div class="org-assurance">${icon('lock')}分析只会更新预览，文件不会移动。</div>`;
      checkpoint('让 AI 帮你分析这些文件？',summary,'将发送的材料',files.map(f=>({src:f.src,nameOnly:mode!=='refine'&&!f.supported})),'send:'+mode,native?'确认发送并分析':'核对扩展权限');
    }
    async function analyze(mode) {
      const model=home.models.items.find(m=>m.value===settings.model);
      taskId=null;
      const ocr=settings.agent==='native'&&mode!=='refine'&&settings.ocr==='yes';
      const data=await api('analyze',{...ref(),agent:settings.agent,mode,instruction:prompt,approved:true,
        crosscheck:compareBooks(mode,settings.agent)&&draft.business==='court',
        model:model?.value,model_revision:model?.revision,ocr,ocr_revision:ocr?home.ocr.revision:undefined});
      sheet?.close();
      setDraft(data);
      if(settings.agent==='native') return;
      try {
        const result=await window.StellaFolderTasks.start({caseId,draftId:data.id,revision:data.revision,
          agent:data.agent,mode,paths:data.paths,signal:lifecycle.signal,onStatus:text=>message(text)});
        taskId=result.taskId;
        if(taskId) {
          try { sessionStorage.setItem(handleKey(data),taskId); } catch {}
        }
      } catch(error) {
        setDraft(await api('stop',ref()));
        throw error;
      }
    }
    function confirmAction(action) {
      const files=draft.files.filter(changed);
      const summary={
        undo:['撤销这次整理',draft.copy?'将移除本次生成且原件和副本均未变化的副本。已编辑或失联的项目会保留。':'按操作记录恢复原位置。原位置被占用、文件失联或已被编辑的项目会保留。'],
        recover:['继续上次整理','先核对已完成的项目，再继续未完成的操作。'],
        finish:['停止剩余操作','保留本次已完成操作与记录，不再处理剩余文件。'],
        cleanup:['清理本次留下的空文件夹','只检查这次移动文件的原目录。仍有材料、目录已更换或无法核实的会保留。仅有访达布局缓存的空目录会一并清理。撤销整理时会重建原路径。'],
        rebuild:['按记录重建视图','按已核实的执行结果更新分类，不重新分析或移动文件。']
      }[action];
      if(action!=='apply') return sheetView(summary[0],`<p>${esc(summary[1])}</p>`,'confirm:'+action,summary[0]);
      const verify=files.filter(attention);
      const unchanged=draft.files.length-files.length;
      const waiting=draft.files.filter(needsReview).length;
      const verb=draft.copy?'复制':'移动';
      const info=`<div class="org-check-title">${icon(draft.copy?'copy':'move')}<h3>${verb} ${count(files)} 份文件</h3></div>
        <p>${draft.copy?'保留所有原件，在新文件夹中整理副本。':'将在本案目录内移动原件。全部成功后，自动清理本次腾空且可安全移除的目录。'}</p>
        ${unchanged?`<p>另有 ${unchanged} 份文件保持原样。${waiting?'其中 '+waiting+' 份待判断，本次不会'+verb+'。':''}</p>`:''}
        ${pathCard(draft.copy||home.bound)}
        ${verify.length?note(count(verify)+' 份材料的位置含推测日期、待核信息或阅读受限。可返回预览修改。'):''}
        ${query||filter!=='all'||folder!==null||batch?note('按完整清单执行，筛选和批量勾选不影响范围。'):''}
        ${note('不会覆盖已有文件。完成后进入多维文件管理，可在「整理记录」撤销。')}`;
      checkpoint('确认后开始整理',info,'本次变动清单',files.map(({src,dst})=>({src,dst})),'confirm:apply','确认'+verb+' '+count(files)+' 份');
    }
    async function command(cmd,button) {
      const [key,id]=cmd.split(':');
      if(draft?.state==='preview'&&draft.outdated&&key!=='home') {
        if(key==='reclassify') {
          resetPreview();
          section='folders';
          return change({reclassify:true});
        }
        return;
      }
      if(key==='reset') {folder=null;query=folderSearch='';filter='all';return render(true);}
      if(key==='locate'||key==='deepest') {
        if(key==='deepest') {filter='all';layout='tree';}
        if(folder===null) folderReturn=$('.org-list').scrollTop;
        folder=button.dataset.folder;
        folderSearch=query='';
        section='folders';mobileTree=false;revealFolder=true;
        const parents=folder.split('/');
        while(parents.length) {fold.set(parents.join('/'),true);parents.pop();}
        return render(true);
      }
      if(key==='clearFolder') {
        const top=folder===null?0:folderReturn;
        folder=null;mobileTree=false;render(true);
        $('.org-list').scrollTop=top;
        return;
      }
      if(key==='expand') {expandAll=!expandAll;collapseAll=!expandAll;fold.clear();return render();}
      if(key==='bulk') {batch=!batch;chosen.clear();return render();}
      if(key==='conflicts') {filter='conflict';folder=null;query='';return render(true);}
      if(key==='preview') {section='folders';mobileTree=false;return render();}
      if(key==='suggest') {
        const field=$('#orgPrompt');
        field.value=(field.value.trim()+' '+suggestions[id][1]).trim().slice(0,2000);
        field.dispatchEvent(new Event('input',{bubbles:true}));field.focus();return;
      }
      if(key==='subtype') {
        const input=$('#orgSubtype');
        const current=input.value.split('、').filter(Boolean);
        input.value=current.includes(button.textContent)?current.filter(v=>v!==button.textContent).join('、'):[...current,button.textContent].join('、');
        return;
      }
      if(key==='scope') return scopePicker();
      if(key.startsWith('scope')) return sheet._action(key);
      if(key==='option') {
        const k=button.dataset.option,v=button.dataset.value;
        if(k==='reviewRead') {
          // This choice applies only to the pending authorization. Do not
          // replace or narrow the manifest when the reading mode changes.
          for(const option of sheet.querySelectorAll('[data-option=reviewRead]'))
            option.setAttribute('aria-pressed',String(option===button));
          sheet.querySelector('.org-read-hint').textContent=readingHint(v,settings.agent);
          const books=sheet.querySelector('.org-book-hint');
          if(books) books.hidden=!compareBooks(v,settings.agent);
          sheet.querySelector('[data-cmd^="send:"]').dataset.cmd='send:'+v;
        } else if(k==='section') {
          mobileTree=v==='folders'&&section==='folders'&&!mobileTree;
          section=v;render();$('.org-controls').scrollTop=0;
          $('.org-side [aria-pressed=true]')?.focus({preventScroll:true});
        } else if(k==='layout'||k==='filter') {
          if(k==='layout') layout=v; else {filter=v;folder=null;query='';folderSearch='';searchFold.clear();}
          render(true);
        } else if(Object.hasOwn(settings,k)) {
          settings[k]=v;
          if(draft) render(); else start();
        } else {folder=null;return change({options:{[k]:k==='special'?v==='true':v}});}
        return;
      }
      if(key==='home') return loadHome();
      if(key==='moreFilters') {
        moreFilters=!moreFilters;
        render();
        $('[data-cmd=moreFilters]')?.focus({preventScroll:true});
        return;
      }
      if(key==='manager') {
        const result=draft||home.last_view;
        return StellaOrganizerEntry.openView(caseId,preferredView(caseId,result?.id),result?.target||'',{title:home.title});
      }
      if(key==='folders') {
        const list=draft.layout_check?.folders || draft.other_folders;
        return checkpoint('原目录去留',note('只清理本次腾空且身份可核实的目录。系统目录、已有空目录和含其他项目的目录均会保留。'),
          '文件夹',list.map(([src,reason])=>({src,reason})));
      }
      if(key==='differences') {
        const {changed,extra}=draft.layout_check;
        return checkpoint('核对磁盘差异',note('以下路径与本批整理记录不同。请在实际目录核对，系统不会自动覆盖。'),
          '需要核对的文件',[...changed.map(src=>({src,reason:'原路径缺失或版本已变化'})),...extra.map(src=>({src,reason:'本批记录之外的文件'}))]);
      }
      if(key==='openFolder') {
        await api('open-folder',ref());
        return message('已在'+explorer+'中打开整理后的文件夹。');
      }
      if(key==='view') return StellaOrganizerEntry.openView(caseId,id,draft.target);
      if(key==='bind') {
        const res=await api('folder-binding/select',{},'POST',base+'/');
        if(res.cancelled) return;
        sheetView('绑定案件文件夹',note(res.folder_path)+note('绑定后可在案件中台和案件文件页使用此目录。'),'saveBinding','确认绑定');
        sheet._folder=res.folder_path;
      } else if(key==='saveBinding') {
        await api('folder-binding',{folder_path:sheet._folder},'PUT',base+'/');
        sheet.close();
        return loadHome();
      } else if(key==='pickCopy'||key==='pickRef') {
        const result=await api('pick',{kind:key==='pickCopy'?'copy':'reference'});
        if(!result.cancelled) {
          if(key==='pickCopy') copy=result;
          else if(!reference) reference=result;
          else {
            reference.label+='、'+result.label;
            reference.count+=result.count;
            for(const [k,n] of Object.entries(result.rules))
              reference.rules[k]=Math.min(100000,(reference.rules[k]||0)+n);
          }
          start();
        }
      } else if(key==='clearRef') {reference=null;start();}
      else if(key==='scan') {
        message('正在本机清点文件，未调阅正文…');
        resetPreview();
        section='folders';
        setDraft(await api('scan',{paths,all:settings.range==='all',copy_token:settings.destination==='copy'?copy.token:undefined,rules:reference?.rules}));
      } else if(key==='load') return load(id);
      else if(key==='business') return change({options:{subtype:$('#orgSubtype').value}});
      else if(key==='restore') return change({restore:true});
      else if(key==='adopt') {
        const file=draft.files.find(f=>f.id===id&&alternative(f));
        if(file) return change({ids:[id],fields:{override:file.suggested_path}});
      }
      else if(key==='file'&&draft.state==='preview') readFile(id);
      else if(key==='book'||key==='register') readFile(readingFile,0,key,Number(id));
      else if(key==='original') readFile(readingFile);
      else if(key==='closeReader') closeReader(true);
      else if(key==='wide') {
        readingWide=!readingWide;
        $('.org-review').dataset.reading=readingWide?'wide':'split';
        button.setAttribute('aria-pressed',String(readingWide));
        button.innerHTML=icon('expand')+(readingWide?'还原':'放大看');
      }
      else if(key==='prevFile'||key==='nextFile') readFile(readingFile,key==='prevFile'?-1:1);
      else if(key==='packet'&&packets.has(id)) detail(undefined,packets.get(id));
      else if(key==='file'||key==='edit'||key==='batch') detail(id);
      else if(key==='skipped') {
        checkpoint('本次跳过的项目',note('这些项目未参与整理，也不会发给 AI。'),'跳过的项目',draft.skipped.map(([src,reason])=>({src,reason})));
      }
      else if(key==='save') {
        if(sheet._prepare&&!sheet._prepare()) return;
        const f=draft.files.find(f=>f.id===id),patch={};
        for(const el of sheet.querySelectorAll('[data-key]')) {
          if(el.dataset.confirmed||el.value!==(f?.[el.dataset.key]||'')) patch[el.dataset.key]=el.value;
        }
        if(!Object.keys(patch).length) return sheet.close();
        return change({ids:sheet._ids,fields:patch});
      } else if(key==='tick') {
        if(chosen.has(id)) chosen.delete(id); else chosen.add(id);
        rows();$('[data-cmd="tick:'+id+'"]')?.focus({preventScroll:true});
      } else if(key==='select'||key==='clear') {
        chosen=key==='select'?new Set(matches().map(f=>f.id)):new Set();rows();
      } else if(key==='keep'||key==='keepBatch'||key==='includeBatch') {
        const keep=id?!draft.files.find(f=>f.id===id).keep:key==='keepBatch';
        return change({ids:id?[id]:[...chosen],fields:{keep}});
      } else if(key==='analyze'||key==='refine') reviewAI(key==='refine'?'refine':settings.read);
      else if(key==='send') return analyze(id);
      else if(key==='stop') setDraft(await api('stop',ref()));
      else if(key==='confirm') {
        const result=await api(id==='finish'?'stop':id==='apply'?'execute':'history',{...ref(),action:id,confirmed:true,finish:id==='finish'});
        openWhenDone=id==='apply'||id==='recover';
        sheet.close();setDraft(result);
      } else if(['apply','undo','recover','rebuild','finish','cleanup'].includes(key)) confirmAction(key);
    }
    async function run(fn) {
      if(busy) return;
      busy=true;panel.setAttribute('aria-busy','true');
      try { await fn(); }
      catch(error) {
        if(sheet?.open) sheet.querySelector('[role="alert"]').textContent=error.message;
        else message(error.message,true);
      } finally {
        busy=false;panel.removeAttribute('aria-busy');
        if(panel.isConnected && pending(draft) && (draft.running||draft.state==='waiting')) {
          clearTimeout(timer);timer=setTimeout(poll,1000);
        }
      }
    }
    panel.addEventListener('click',event=>{
      const button=event.target.closest('button');
      if(!button || button.disabled || (!button.dataset.cmd && !button.dataset.option)) return;
      if(button.dataset.cmd==='close') {
        if(typeof onBack==='function') onBack();
        else history.back();
        return;
      }
      if(button.dataset.cmd==='dismiss') return busy?undefined:sheet?.close();
      run(()=>command(button.dataset.cmd||'option',button));
    });
    panel.addEventListener('toggle',event=>{
      if(!panel.contains(event.target)) return;
      if(event.target.dataset.more==='rules') moreRules=event.target.open;
      if(event.target.dataset.more==='ocr') moreOcr=event.target.open;
    },true);
    panel.addEventListener('input',event=>{
      if(event.target.matches('.org-date input')) {
        event.target.nextElementSibling.textContent=event.target.value||'选择日期';
      }
      if(event.target.id==='orgSearch') {closeReader();query=event.target.value;rows(true);}
      if(event.target.id==='orgPrompt') {prompt=event.target.value;$('[data-cmd="refine"]').disabled=!prompt.trim();}
    });
    panel.addEventListener('keydown',event=>{
      if(readingFile&&!busy&&!drag&&!sheet?.open&&!event.target.closest('.org-sheet')&&!event.defaultPrevented&&!event.isComposing) {
        if(event.key==='Escape'&&!event.target.matches('input,textarea')) {
          event.preventDefault();closeReader(true);
        } else if(event.target.closest('.org-reader')&&['ArrowLeft','ArrowRight'].includes(event.key)
          &&!event.ctrlKey&&!event.metaKey&&!event.altKey&&!event.shiftKey) {
          event.preventDefault();readFile(readingFile,event.key==='ArrowLeft'?-1:1);
        }
      }
      if(event.key!=='Escape'||!document.querySelector('#apexDatePicker.show')) event.stopPropagation();
    });
    function dispose() {
      if(release!==dispose) return;
      release=null;
      delete window.StellaOrganizer.resume;
      lifecycle.abort();
      clearTimeout(timer);
      closeReader();
      finishDrag();
      listView?.destroy();
      folderList?.destroy();
      sheet?.close();
      panel.remove();
    }
    release=dispose;
    window.StellaOrganizer.resume=()=>{
      if(busy||sheet?.open||pending(draft)) return;
      if(audit||draftId||draft&&['complete','undone'].includes(draft.state)) run(()=>loadHome(draftId,true));
    };
    run(()=>loadHome(draftId,true));
    return dispose;
  }
  // Both authorization checkpoints show the complete manifest, including long nested paths.
  function manifest(host,paths) {
    return window.StellaFolderTasks.manifest(host,paths);
  }
  window.StellaOrganizer={mount,manifest,compareStages,preferenceKey,preferredView};
})();
