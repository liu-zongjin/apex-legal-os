(function(){
  const D=window.ApexDownloads, $=id=>document.getElementById(id), esc=D.escape;
  const filterFields=['dc-min','dc-max','dc-from','dc-to'];
  let category='',status='',page=1,total=0,timer=null,loading=null,searchTimer=null,migrated=false,sort='newest',availability='',reloadPending=false;
  let appliedFilters=filterFields.map(()=>''), loadError='';
  const selected=new Map();let missingIds=[];
  const glyphs={file:'<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z"/><path d="M14 2v6h6"/>',folder:'<path d="M3 7h7l2 2h9v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Zm0 0V5a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v2"/>',download:'<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',save:'<path d="M3 7h7l2 2h9v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7ZM12 12v6m-3-3h6"/>',arrow:'<path d="M6 18 18 6M6 6h12v12"/>',batch:'<rect x="5" y="7" width="15" height="14" rx="2"/><path d="M16 3H4a2 2 0 0 0-2 2v12M9 12h7M9 16h5"/>'};
  const icon=name=>'<svg viewBox="0 0 24 24" aria-hidden="true">'+glyphs[name]+'</svg>';

  const active=()=>!document.hidden&&window.ApexLifecycle?.active!==false;
  const states={preparing:'准备中',queued:'排队中',downloading:'下载中',saving:'保存中',packing:'打包中',completed:'完成',downloaded:'已下载',partial:'部分失败',failed:'失败',interrupted:'已中断',paused:'已暂停',needs_action:'需验证',cancelled:'已取消',waiting_confirmation:'待确认案件'};
  const sourcePaths={mail:'/qq-mail',invoice:'/invoice-center',court:'/case-manager?mode=court-online',judicial:'/case-manager?tab=judicialMessages',document:'/document-bundle-generator',ai:'/?open_ai=1',case:'/case-manager',archive:'/case-archive',knowledge:'/',calculator:'/interest-calculator',recording:'/recording',scanner:'/scanner-inbox',expenses:'/case-manager',filing:'/automation-filing',settings:'/?settings=1'};
  function sourceHref(row){if(row.category==='mail'){const account=row.source?.includes('网易')?'netease_exmail':row.source?.includes('腾讯企业')?'qq_exmail':'qq_mail';return '/qq-mail?account='+account;}if(row.category==='document'){const routes={'所函':'suohan','授权委托书':'power-attorney','法定代表人':'rep-identity-cert','业务审批':'business-approval'};const key=Object.keys(routes).find(key=>row.source?.includes(key));return '/'+(key?routes[key]:'document-bundle')+'-generator'+(row.case_id?'?case_id='+Number(row.case_id):'');}return sourcePaths[row.category]||'/download-center';}
  const labels={mail:'邮箱材料',invoice:'发票归集',court:'一张网',judicial:'司法短信',document:'文书生成',ai:'AI增强',export:'其他导出',case:'案件管理',archive:'案卷归档',knowledge:'知识库',calculator:'计算工具',recording:'会议录音',scanner:'扫描件',expenses:'团队费用',filing:'自动化立案',settings:'设置与备份'};
  function sourceLabel(row){
    if(row.category==='mail')return row.source?.includes('网易')?'打开网易企业邮箱':row.source?.includes('腾讯企业')?'打开腾讯企业邮箱':'打开 QQ 邮箱';
    if(row.category==='document'){const name=['所函','授权委托书','法定代表人','业务审批'].find(name=>row.source?.includes(name));return name?'打开'+({'所函':'所函生成器','授权委托书':'授权委托书生成器','法定代表人':'身份证明生成器','业务审批':'业务审批表生成器'}[name]):'打开文书生成器';}
    return {invoice:'打开发票中心',court:'打开一张网',judicial:'打开司法短信',ai:'打开 AI 增强',case:'打开案件管理',archive:'打开案卷归档',knowledge:'打开知识库',calculator:'打开计算工具',recording:'打开会议录音',scanner:'打开扫描件收件箱',expenses:'打开团队费用',filing:'打开自动化立案',settings:'打开设置'}[row.category]||'';
  }
  function errorMessage(row){const label=sourceLabel(row);return String(row.error||'').replace(/请(?:返回来源(?:重新下载|重试)|打开原下载页面(?:后重新发起下载|重新下载))/g,label?'请点击“'+label+'”后重新发起下载':'请重新执行导出操作');}
  function legacy(){try{return JSON.parse(localStorage.getItem('apex_download_center_records')||'[]').filter(item=>!(/^[a-f0-9]{32}$/.test(String(item.id)))).map(item=>({...item,id:'legacy-'+item.id,status:'completed',category:item.category||'export',name:item.name,source:item.source,created_at:item.createdAt,legacy:true,destination:'历史浏览器记录：保存位置未确认',case_title:item.case_title||''}));}catch(_){return [];}}
  function displayTime(value){const text=String(value||'');if(text.length<=10)return text;const normalized=/[zZ]$|[+-]\d{2}:\d{2}$/.test(text)?text:text.replace(' ','T')+'+08:00';const date=new Date(normalized);return Number.isNaN(date.getTime())?text:date.toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});}
  function load(){
    clearTimeout(timer);
    reloadPending=true;
    if(!loading)loading=(async()=>{
      try {
        do {
          reloadPending=false;
          await loadRecords();
        } while(reloadPending);
      } finally {loading=null;}
    })();
    return loading;
  }
  async function loadRecords(){try{
    // Server pagination covers managed history; legacy records remain clearly unlocated.
    if(!migrated){const items=legacy();if(items.length){for(let offset=0;offset<items.length;offset+=200)await D.api('/import-legacy',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({items:items.slice(offset,offset+200).map(item=>({...item,id:String(item.id).replace('legacy-',''),createdAt:item.created_at}))})});const remaining=JSON.parse(localStorage.getItem('apex_download_center_records')||'[]').filter(item=>/^[a-f0-9]{32}$/.test(String(item.id)));localStorage.setItem('apex_download_center_records',JSON.stringify(remaining));}migrated=true;}
    const [min,max,from,to]=appliedFilters;
    const params=new URLSearchParams({q:$('dc-search').value,category,status:status==='partial'?'issues':status,page:String(page),page_size:'40',sort,availability,min_bytes:String(Math.ceil(Number(min||0)*1048576)),max_bytes:max===''?'-1':String(Math.floor(Number(max)*1048576)),date_from:from,date_to:to});
    const data=await D.api('/records?'+params);
    if(reloadPending)return;
    const lastPage=Math.max(1,Math.ceil(data.total/40));
    if(page>lastPage){page=lastPage;reloadPending=true;return;}
    const rows=data.items;
    total=data.total;const sum=data.summary;
    $('dc-total').textContent=sum.total+legacy().length;$('dc-active').textContent=sum.active;$('dc-failed').textContent=sum.failed;$('dc-unassigned').textContent=sum.unassigned;
    $('dc-count').textContent=total+' 条记录';$('dc-page').textContent='第 '+page+' 页';$('dc-prev').disabled=page===1;$('dc-next').disabled=page*40>=total;
    $('dc-records').innerHTML=rows.length?rows.map(row=>{
      const progress=['preparing','downloading','saving','queued','packing'].includes(row.status);
      const issue=['failed','partial','interrupted'].includes(row.status);
      const caseText=row.case_title?'案件 · '+row.case_title:row.purpose==='case'?'待关联案件':'';
      const destination=row.is_batch&&!row.path?'本条为任务汇总，具体文件单独列出':row.destination||row.path||'尚未保存';
      const stateNote={missing:'文件已不在原位置',unavailable:'暂时无法访问保存位置',unknown:'尚未确认保存位置'}[row.file_state]||'';
      const name=row.is_batch?(row.batch_title||row.name||'获取批次'):(row.name||'下载任务');
      const extension=/\.([a-z0-9]{1,6})$/i.exec(row.name||'')?.[1]?.toUpperCase()||'FILE';
      const caseFolder=row.category==='mail'&&row.purpose==='case'&&Number(row.case_id)>0?`<button data-case-folder="${Number(row.case_id)}" title="打开案件绑定的本地文件夹">${icon('folder')}打开案卷文件夹</button>`:'';
      const fileActions=caseFolder+(row.file_available?`<button data-open="${esc(row.id)}" aria-label="在访达中显示" title="在访达中显示">${icon('folder')}</button><button data-file="${esc(row.id)}" aria-label="重新下载文件" title="将文件另存一份">${icon('download')}</button>${row.category!=='invoice'&&!row.case_saved?`<button data-case="${esc(row.id)}" aria-label="存入案件文件夹" title="选择案件并存入文件夹">${icon('save')}</button>`:''}`:'');
      return `<article class="dc-record ${selected.has(row.id)?'is-selected':''}"><div class="dc-row-select">${row.file_available&&!progress?`<input type="checkbox" data-select="${esc(row.id)}" aria-label="选择 ${esc(row.name)}" ${selected.has(row.id)?'checked':''}>`:''}</div><div class="dc-file-icon ${row.is_batch?'is-batch':''}">${icon(row.is_batch?'batch':'file')}${row.is_batch?'':`<span>${esc(extension)}</span>`}</div><div class="dc-record-main"><div class="dc-name-line"><h3 class="dc-name" title="${esc(name)}">${esc(name)}</h3><span class="dc-status ${issue?'is-issue':progress?'is-active':''}">${esc(states[row.status]||row.status)}</span></div><div class="dc-meta"><span>${esc(row.source||'Stella')}</span>${row.source!==labels[row.category]?`<span class="dc-meta-separator">·</span><span class="dc-tag">${esc(labels[row.category]||'其他导出')}</span>`:''}${stateNote?`<span class="dc-meta-separator">·</span><span>${esc(stateNote)}</span>`:''}</div>${caseText?`<div class="dc-case" title="${esc(caseText)}">${esc(caseText)}</div>`:''}${row.source_case_title?`<div class="dc-case" title="来源案件：${esc(row.source_case_title)}">来源案件 · ${esc(row.source_case_title)}</div>`:''}<div class="dc-path" title="保存位置：${esc(destination)}">${icon('folder')}<span>${esc(destination)}</span></div>${progress?D.progressHtml(row):''}${row.error?`<div class="dc-error">${esc(errorMessage(row))}</div>`:''}</div><div class="dc-file-info"><div class="dc-file-size">${row.is_batch?'任务汇总':row.size_bytes==null?'大小待确认':D.size(row.size_bytes)}</div><div class="dc-file-date">${esc(displayTime(row.created_at))}</div></div><div class="dc-record-actions">${fileActions}${row.detail_url?`<button data-court="${esc(row.job_id)}" aria-label="查看阅卷下载进度" title="查看进度、暂停或重试">${icon('batch')}</button>`:''}${!row.file_available&&sourcePaths[row.category]?`<a data-source="${esc(row.id)}" href="${esc(sourceHref(row))}">${esc(sourceLabel(row))}${icon('arrow')}</a>`:''}${row.legacy?'<span class="dc-meta">历史位置未确认</span>':''}</div></article>`;
    }).join(''):'<div class="dc-empty">没有符合条件的下载记录</div>';
    if(loadError&&$('dc-notice').textContent===loadError)$('dc-notice').textContent='';
    loadError='';
    rows.forEach(row=>{if(selected.has(row.id)&&!row.file_available)selected.delete(row.id);});
    $('dc-records').querySelectorAll('[data-select]').forEach(box=>box.onchange=()=>{const row=rows.find(r=>r.id===box.dataset.select);if(box.checked)selected.set(row.id,{id:row.id,revision:row.file_revision});else selected.delete(row.id);selection();});selection();
    $('dc-records').querySelectorAll('[data-open]').forEach(b=>b.onclick=()=>action(async()=>D.api('/records/'+b.dataset.open+'/open',{method:'POST'})));
    $('dc-records').querySelectorAll('[data-case-folder]').forEach(b=>b.onclick=()=>action(async()=>{const response=await fetch('/api/case-manager/cases/'+b.dataset.caseFolder+'/folder-binding/open',{method:'POST'});const result=await response.json();if(!response.ok)throw new Error(result.detail||'无法打开案卷文件夹');}));
    $('dc-records').querySelectorAll('[data-case]').forEach(b=>b.onclick=()=>action(async()=>{const result=await D.saveCase(b.dataset.case);if(result){await load();$('dc-notice').textContent='已保存到：'+result.destination;}}));
    $('dc-records').querySelectorAll('[data-file]').forEach(b=>b.onclick=()=>action(async()=>{const original=rows.find(r=>r.id===b.dataset.file);const r=await D.fetch('/api/download-center/records/'+b.dataset.file+'/file',{}, {source:original.source,category:original.category,purpose:original.purpose||'other',case_id:original.case_id||0});if(!r.ok)throw new Error('文件无法下载');const blob=await r.blob();const link=document.createElement('a');link.href=ApexDownloads.objectURL(blob);const disposition=r.headers.get('content-disposition')||'';const match=disposition.match(/filename\*=UTF-8''([^;]+)/i);link.download=match?decodeURIComponent(match[1]):'下载文件';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);}));
    $('dc-records').querySelectorAll('[data-source]').forEach(link=>link.onclick=event=>{if(window.parent===window)return;event.preventDefault();const row=rows.find(r=>r.id===link.dataset.source);window.parent.postMessage({type:'apex:open-download-source',version:1,category:row.category,source:row.source,caseId:row.case_id||0},location.origin);});
    $('dc-records').querySelectorAll('[data-court]').forEach(b=>b.onclick=()=>openCourt(b.dataset.court));
    if(active()&&sum.active)timer=setTimeout(load,1000);
  }catch(error){if(reloadPending)return;loadError='下载记录读取失败：'+error.message;$('dc-notice').textContent=loadError;if(active())timer=setTimeout(load,3000);}}
  async function action(work){$('dc-notice').textContent='';try{await work();}catch(error){$('dc-notice').textContent=error.message;}}
  function openCourt(jobId=''){if(window.parent!==window)window.parent.postMessage({type:'apex:open-court-downloads',version:1,jobId},location.origin);else location.href='/court-online-downloads?job='+encodeURIComponent(jobId);}
  function selection(){document.querySelector('.dc-selection').classList.toggle('has-selection',selected.size>0);document.querySelectorAll('[data-select]').forEach(box=>box.closest('.dc-record').classList.toggle('is-selected',selected.has(box.dataset.select)));const boxes=[...document.querySelectorAll('[data-select]')];$('dc-selected-count').textContent='已选 '+selected.size+' 个文件';$('dc-trash').disabled=!selected.size;$('dc-select-page').checked=!!boxes.length&&boxes.every(b=>b.checked);$('dc-select-page').indeterminate=boxes.some(b=>b.checked)&&!boxes.every(b=>b.checked);}
  $('dc-select-page').onchange=()=>{const checked=$('dc-select-page').checked;document.querySelectorAll('[data-select]').forEach(box=>{box.checked=checked;box.onchange();});};
  $('dc-trash').onclick=()=>action(async()=>{const items=[...selected.values()];if(items.length>100)throw new Error('每次最多选择 100 个文件');if(!await D.confirmAction('将所选文件移到废纸篓','将移动 '+items.length+' 个实际文件，包括所选案件文件。来源页面中的这些文件也会不可用；可在访达的废纸篓中恢复。','移到废纸篓'))return;const result=await D.api('/trash',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({confirmed:true,items})});result.moved.forEach(id=>selected.delete(id));await load();$('dc-notice').textContent='已移到废纸篓 '+result.moved.length+' 个；失败 '+result.errors.length+' 个。';});
  $('dc-analyze').onclick=()=>action(async()=>{const button=$('dc-analyze');button.disabled=true;try{const result=await D.api('/analyze',{method:'POST'});missingIds=result.items.map(r=>r.id);$('dc-analysis').hidden=false;$('dc-analysis-text').textContent='有 '+result.total+' 条记录对应的文件已不在原保存位置。移除这些记录不会删除文件；暂时无法访问的位置、未确认的位置及进行中的任务会保留。';$('dc-clean-missing').disabled=!missingIds.length;}finally{button.disabled=false;}});
  $('dc-clean-missing').onclick=()=>action(async()=>{if(!await D.confirmAction('移除失效记录','确认移除 '+missingIds.length+' 条记录？执行前会再次核对文件是否缺失，实际文件不受影响。','移除记录'))return;const result=await D.api('/clean-missing',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({confirmed:true,ids:missingIds})});$('dc-analysis').hidden=true;page=1;await load();$('dc-notice').textContent='已移除 '+result.removed+' 条，跳过 '+result.skipped+' 条。';});
  $('dc-show-missing').onclick=()=>{availability='missing';updateFilterBadge();page=1;load();};$('dc-close-analysis').onclick=()=>$('dc-analysis').hidden=true;
  const filterToggle=$('dc-filter-toggle'),filterPanel=$('dc-options'),sortMenu=$('dc-sort-menu');
  function setFilterOpen(open){filterPanel.hidden=!open;filterToggle.setAttribute('aria-expanded',String(open));}
  function updateFilterBadge(){const [min,max,from,to]=appliedFilters;const count=Number(!!(min||max))+Number(!!(from||to))+Number(!!availability);$('dc-filter-count').hidden=!count;$('dc-filter-count').textContent=count;filterToggle.classList.toggle('has-filters',!!count);}
  filterToggle.onclick=()=>setFilterOpen(filterPanel.hidden);
  document.querySelectorAll('[data-sort]').forEach(b=>{b.setAttribute('aria-pressed',String(b.classList.contains('selected')));b.onclick=()=>{sort=b.dataset.sort;document.querySelectorAll('[data-sort]').forEach(x=>{x.classList.toggle('selected',x===b);x.setAttribute('aria-pressed',String(x===b));});$('dc-sort-label').textContent=b.firstChild.textContent;sortMenu.open=false;sortMenu.querySelector('summary').focus();page=1;load();};});
  $('dc-apply').onclick=()=>{const filters=filterFields.map(id=>$(id).value.trim());if(filters.slice(2).some(value=>value&&!/^\d{4}-\d{2}-\d{2}$/.test(value))){$('dc-notice').textContent='日期请使用 YYYY-MM-DD 格式';return;}$('dc-notice').textContent='';appliedFilters=filters;updateFilterBadge();setFilterOpen(false);filterToggle.focus();page=1;load();};
  $('dc-reset').onclick=()=>{filterFields.forEach(id=>$(id).value='');appliedFilters=filterFields.map(()=>'');availability='';selected.clear();$('dc-notice').textContent='';updateFilterBadge();page=1;document.querySelector('[data-sort="newest"]').click();};
  const more=document.querySelector('.dc-more');
  document.addEventListener('click',event=>{document.querySelectorAll('.dc-menu[open]').forEach(menu=>{if(!menu.contains(event.target))menu.open=false;});});
  document.addEventListener('keydown',event=>{if(event.key!=='Escape')return;const menu=document.querySelector('.dc-menu[open]');if(menu){menu.open=false;menu.querySelector('summary').focus();}else if(!filterPanel.hidden){setFilterOpen(false);filterToggle.focus();}});
  $('dc-clear').onclick=()=>action(async()=>{more.open=false;if(await D.confirmAction('移除已完成记录','只从下载中心移除记录，保留实际文件。正在下载及尚未确认存入案件的材料会保留。','移除记录')){await D.api('/clear-completed',{method:'POST',headers:{'Content-Type':'application/json'},body:'{"confirmed":true}'});page=1;await load();}});
  $('dc-court').onclick=()=>openCourt();$('dc-refresh').onclick=load;
  const select=(buttons,chosen)=>buttons.forEach(x=>{x.classList.toggle('selected',x===chosen);x.setAttribute('aria-pressed',String(x===chosen));});
  $('dc-filters').querySelectorAll('button').forEach(b=>{b.setAttribute('aria-pressed',String(b.classList.contains('selected')));b.onclick=()=>{category=b.dataset.category;$('dc-title').textContent=b.textContent.trim();page=1;select($('dc-filters').querySelectorAll('button'),b);load();};});
  document.querySelectorAll('[data-status]').forEach(b=>{b.setAttribute('aria-pressed',String(b.classList.contains('selected')));b.onclick=()=>{status=b.dataset.status;page=1;select(document.querySelectorAll('[data-status]'),b);load();};});
  $('dc-search').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>{page=1;load();},250);};$('dc-prev').onclick=()=>{page=Math.max(1,page-1);load();};$('dc-next').onclick=()=>{page++;load();};
  const resume=()=>{clearTimeout(timer);if(active())load();};document.addEventListener('visibilitychange',resume);window.addEventListener('apex:page-visibility',resume);window.addEventListener('storage',e=>{if(e.key==='apex_download_center_records'&&active())load();});load();
})();
