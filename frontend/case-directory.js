/* The disk browser shares checkbox, row and scrolling primitives with the
   organizer. Paths stay inside this frame, including during drag and drop. */
const CaseDirectory = (() => {
  'use strict';
  const windows = /win/i.test(navigator.userAgentData?.platform || navigator.platform || '') || /Windows/.test(navigator.userAgent);
  const bin = windows ? '回收站' : '废纸篓';
  const glyphs = {
    disk:'M2.5 7V5a2 2 0 0 1 2-2H9l2.2 2.5h8.3a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2h-15a2 2 0 0 1-2-2V7ZM3 9h18',
    events:'M12 3a9 9 0 1 1-9 9 9 9 0 0 1 9-9Zm0 4v5l3.5 2',
    stages:'m12 3 10 5-10 5L2 8Zm-9 9 9 4.5 9-4.5M3 16l9 4.5 9-4.5',
    parties:'M9 13a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9Zm-7 7c0-7.5 14-7.5 14 0m0-15a4 4 0 0 1 0 7.5m1 2.5q5 1 5 5',
    kinds:'M5 3h4a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V4q0-1 2-1ZM14 3h7v7h-7zM3 14h7v7H3zm11 0h7v7h-7z',
    specials:'M3 11V5a2 2 0 0 1 2-2h6l10 10-8 8ZM8 7.5h.01',
    all:'M4 5h16M4 12h16M4 19h16',
    organize:'M13 6H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h15a2 2 0 0 0 2-2v-5M2 10h10m5-8q0 5-5 5 5 0 5 5 0-5 5-5-5 0-5-5Z',
    more:'M5 12h.01M12 12h.01M19 12h.01',
    refresh:'M20 6v5h-5M4 18v-5h5M20 11a8 8 0 0 0-14-4M4 13a8 8 0 0 0 14 4',
    eye:'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Zm13 0a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z',
    move:'M4 11V5a1 1 0 0 1 1-1h5l2 3h8v13H4v-2m-2-4h12m-4-4 4 4-4 4',
    search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
    next:'m9 5 7 7-7 7', back:'m15 5-7 7 7 7',
    undo:'M9 5 3 11l6 6M3 11h11a6 6 0 0 1 6 6v2',
  };
  function glyph(key) {
    return `<svg class="disk-glyph" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      stroke-linecap="round" stroke-linejoin="round" stroke-width="${key==='more'?3.6:1.7}"><path d="${glyphs[key]}"/></svg>`;
  }
  function localize(el) {
    if (!windows) return;
    const walker = document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const n = walker.currentNode;
      n.nodeValue = n.nodeValue.replaceAll('访达','文件资源管理器').replaceAll('废纸篓',bin).replaceAll('⌘','Ctrl+');
    }
  }

  let lists = [], drag, moveList, moveRead, popover, explicit = false;
  const rootName = () => state.binding?.real_path?.split(/[\\/]/).filter(Boolean).pop() || '案件文件夹';
  const selectedPaths = () => new Set(state.selected.keys());
  function clearSelection() {
    explicit=false;
    state.active = state.selectionAnchor = null;
    state.selected.clear();
  }
  function reset() {
    lists.forEach(entry=>entry.scroll.destroy());
    lists=[];
    state.rename=null;
    clearSelection();
    endDrag();
    clearTimeout(scheduleSearch.timer);
    state.searchRequest++;
    state.searchQuery = $('fileSearch').value = '';
    state.searchResults = [];
    state.scrollPositions.clear();
    state.horizontalScroll = 0;
    state.columns = [];
    state.clipboard = null;
    state.undoStack = [];
    state.redoStack = [];
    state.eventSource?.close();
    clearInterval(state.poll);
    $('cfvOrganize').hidden = true;
    $('diskOptions').hidden = true;
  }
  function jump(index) {
    if (index < 0 || index >= state.columns.length) return;
    clearSelection();
    clearTimeout(scheduleSearch.timer);
    state.searchRequest++;
    state.searchQuery = $('fileSearch').value = '';
    state.searchResults = [];
    state.columns = state.columns.slice(0,index + 1);
    renderColumns();
    requestAnimationFrame(() => {
      const cols = $('columns');
      if (cols) cols.scrollLeft = cols.scrollWidth;
    });
  }
  function crumbs() {
    const host = $('diskCrumbs');
    host.innerHTML = state.columns.map(({path},index) =>
      `<button type="button" data-home="${index}" data-folder="${esc(path)}" title="${esc(absolutePath(path))}">
      ${index ? glyph('next') : glyph('disk')}<span>${esc(path.split('/').pop()||rootName())}</span></button>`
    ).join('');
    host.scrollLeft = host.scrollWidth;
  }

  function row(item,index) {
    const search = index < 0, path = item.path;
    const parent = state.columns[index+1]?.path === path && !search;
    const checked = state.selected.has(path);
    const renaming = state.rename?.path===path;
    const caption = item.is_directory ? '文件夹' : item.kind || item.extension || '文件';
    const date = state.sortKey.endsWith('_at') ? state.sortKey : 'modified_at';
    return ApexFilePicker.row(item,{
      nameClass:search?'search-row-name':'file-name', openable:!renaming, column:true,
      rowClass:[search?'search-row':'file-row',checked&&'checked',parent&&'path-active',
        !parent&&state.active?.path===path&&'active',renaming&&'renaming'].filter(Boolean).join(' '),
      data:{index,dir:item.is_directory?'1':'0',folder:item.is_directory?path:null},
      checked, checkClass:'disk-check', checkLabel:'勾选 '+item.name, title:path, openLabel:item.name,
      detail:search?parentPath(path)||'案件根目录':'',
      iconHtml:item.is_symlink?icons.link:item.is_directory?finderFolderIcon(item.finder_tags):'',
      extraHtml:finderTagHtml(item.finder_tags)+
        `<span class="disk-kind">${esc(caption)}</span><span class="disk-date">${esc(formatDate(item[date]))}</span>
        <span class="disk-size">${esc(item.is_directory?'—':formatSize(item.size))}</span>
        <span class="disk-mini">${esc(item.is_directory?'':itemMeta(item))}</span>`,
    });
  }

  function decorate(el,item) {
    el.draggable = !state.rename;
    if (state.rename?.path !== item.path) return;
    const input = document.createElement('input');
    input.className = 'inline-rename-input';
    input.dataset.inlineRename = '1';
    input.value = state.rename.draft ?? item.name;
    input.oninput = () => {if(state.rename)state.rename.draft=input.value};
    input.maxLength = 240;
    input.setAttribute('aria-label','重命名 '+item.name);
    input.onkeydown = handleInlineRenameKey;
    input.ondblclick = e => e.stopPropagation();
    el.querySelector('.apf-name').replaceWith(input);
    for(const [action,label,onClick] of [['save','保存',commitInlineRename],['cancel','取消',cancelInlineRename]]) {
      const button=document.createElement('button');
      button.type='button';
      button.className=action==='save'?'btn primary':'btn';
      button.dataset.inlineRenameAction=action;
      button.textContent=label;
      button.onclick=onClick;
      input.parentElement.append(button);
    }
  }

  function head({path},index,items) {
    const date = state.sortKey.endsWith('_at') ? state.sortKey : 'modified_at';
    const title = index<0 ? '搜索结果' : path.split('/').pop() || rootName();
    const order = (key,label) => `<button class="disk-${key===date?'date':key}" data-sort="${key}">${esc(label)}${state.sortKey===key ? (state.direction==='asc'?' ↑':' ↓'):''}</button>`;
    const n = items.length;
    const note = index<0 && state.searchTruncated ? '前 '+n+' 项，请缩小搜索范围' : n+' 项';
    return `<header class="column-head" ${index<0?'':`data-folder="${esc(path)}"`} title="${esc(index<0?state.searchQuery:absolutePath(path))}">
      <input type="checkbox" class="apf-check disk-all" aria-label="全选${esc(title)}下的项目" ${n?'':'disabled'}>
      <span class="column-name"><span>${esc(title)}</span>${finderTagHtml(state.columns[index]?.folderFinderTags)}<small>${note}</small></span>
      ${order('name','名称')}${order('kind','种类')}${order(date,$('sortKey').querySelector(`option[value="${date}"]`).textContent)}${order('size','大小')}
    </header>`;
  }

  function trim(index) {
    lists.splice(index+1).forEach(entry=>{
      entry.scroll.destroy();
      entry.col.remove();
    });
    crumbs();
  }
  function render() {
    const search = !!state.searchQuery, host = $('workspace');
    const active = document.activeElement, prior = active.closest('.apf-row')?.dataset.path;
    const focus = active.matches('.apf-check') ? '.apf-check' : '.apf-open';
    const top = host.querySelector('.search-list')?.scrollTop || 0;
    const restoreSearch = host.dataset.lastSearch === state.searchQuery;
    host.dataset.lastSearch = state.searchQuery;
    lists.forEach(entry => entry.scroll.destroy());
    const columns = search ? [{path:'',items:state.searchResults}] : state.columns;
    const sortedColumns = columns.map(col => sorted(col.items));
    host.innerHTML = '<div class="columns" id="columns">' + columns.map((column,i) => {
      const index = search?-1:i;
      return `<section class="column ${search?'search-view':''}" data-column="${index}" data-column-path="${esc(column.path)}"
          style="--column-width:${columnWidth(column.path)}px">
        ${head(column,index,sortedColumns[i])}
        <div class="${search?'search-list':'column-list'}"></div>
        <div class="column-resizer" data-column-path="${esc(column.path)}" title="拖动调整分栏宽度" role="separator" aria-orientation="vertical" aria-label="拖动调整分栏宽度"></div>
      </section>`;
    }).join('') + '</div>';
    lists = sortedColumns.map((items,i) => {
      const index=search?-1:i, col=$('columns').children[i], list=col.children[1];
      const scroll=StellaFileScroll.attach(list,{height:search?58:44,focus:'.disk-check, .apf-open',
        row:item=>row(item,index),after:decorate});
      scroll.render(items,{empty:`<div class="empty"><span>${glyph(search?'search':'disk')}<strong>${search?state.searchMessage||'没有找到相关文件':'这个文件夹是空的'}</strong>${search?(state.searchMessage?'':'试试更短的名称，或勾选模糊搜索'):'可从相邻列表拖入本案文件'}</span></div>`});
      list.scrollTop = search ? (restoreSearch?top:0) : state.scrollPositions.get(scrollKey(columns[i].path)) || 0;
      const follow = items.findIndex(item=>item.path===(state.rename?.path || prior || state.active?.path));
      if (follow>=0 && (state.rename || prior || !state.scrollPositions.has(scrollKey(columns[i].path)))) scroll.reveal(follow);
      return {items,scroll,col};
    });
    if(!search) $('columns').scrollLeft=state.horizontalScroll;
    if (prior) host.querySelector(`.apf-row[data-path="${CSS.escape(prior)}"] ${focus}`)?.focus({preventScroll:true});
    crumbs();
    updateActions();
  }

  function update(files) {
    const n=files.length, one=n===1;
    if(!n)explicit=false;
    $('diskOptions').hidden = $('diskClear').hidden = $('diskFileActions').hidden = !n;
    $('diskPreview').disabled = $('openBtn').disabled = $('renameBtn').disabled = !one;
    $('moveBtn').disabled = $('trashBtn').disabled = !n;
    $('askBtn').disabled = !files.some(file=>file.is_directory||file.ai_supported);
    $('backBtn').disabled = !state.searchQuery && state.columns.length<=1;
    $('diskGroup').hidden = n<2 || new Set(files.map(item=>parentPath(item.path))).size!==1;
    $('diskMerge').hidden = n<2 || !files.every(item=>!item.is_directory&&!item.is_symlink&&['.pdf','.png','.jpg','.jpeg'].includes(item.extension));
    $('diskLocate').hidden = !(one && state.searchQuery);
    $('diskUndo').disabled = !state.undoStack.length;
    $('diskRedo').disabled = !state.redoStack.length;
    $('diskPaste').disabled = !!state.searchQuery || (!isNativeShell() && !state.clipboard);
    const summary=$('selectionSummary'), path=$('pathSummary');
    summary.textContent = n ? '已选择 '+n+' 项'+(one?' · '+files[0].name:'') : '勾选可多选，拖入文件夹可移动';
    summary.title = n ? files.map(item=>item.name).join('、') : '';
    path.textContent = n>1 ? files.map(item=>item.name).join('、') : one?itemFullPath(files[0]):'';
    path.title = files.map(itemFullPath).join('\n');
    const paths = selectedPaths();
    for(const entry of lists) {
      if(!entry.col.isConnected) continue;
      const all=entry.col.querySelector('.disk-all'), count=entry.items.reduce((sum,item)=>sum+paths.has(item.path),0);
      all.checked=!!count && count===entry.items.length;
      all.indeterminate = count>0&&!all.checked;
    }
  }
  function trap(event,host) {
    const list=[...host.querySelectorAll('button,input,select,[tabindex="0"]')].filter(el=>!el.disabled&&el.offsetWidth);
    if (!list.length) return;
    if (!list.includes(event.target) || event.shiftKey&&event.target===list[0] || !event.shiftKey&&event.target===list.at(-1)) {
      event.preventDefault();
      (event.shiftKey?list.at(-1):list[0]).focus();
    }
  }

  function closeMove() {
    moveRead?.abort();
    moveList?.destroy();
    moveList=moveRead=null;
  }
  function move(files, directory) {
    if(!files.length || state.busy || $('dialogMask').classList.contains('show')) return;
    const paths=new Set(files.map(f=>f.path));
    const inside=path=>path.split('/').some((_,i,parts)=>paths.has(parts.slice(0,i+1).join('/')));
    const sources=files.filter(item=>!inside(parentPath(item.path)));
    if(new Set(sources.map(file=>file.name.normalize('NFC').toLowerCase())).size!==sources.length) {
      return notify('选中的项目里有同名文件，请分别移动，或先改名');
    }
    let target;
    const name=path=>path ? path.split('/').join(' › ') : rootName();
    const invalid=path=>inside(path)||sources.some(item=>parentPath(item.path)===path);
    const direct=directory!==undefined;
    if(direct&&invalid(directory))return notify('请选择其他文件夹，不能移入自身或原位置');
    showDialog({
      title:direct?'确认移动原件？':'移动到哪个文件夹？',
      text:'只移动本案中的实际文件，不保留副本。',
      body:`<div class="disk-moving"><strong>${sources.length} 项</strong>
        <div class="disk-moving-list">${sources.map(item=>esc(item.path)).join('<br>')}</div></div>
        <div class="disk-to">${glyph('move')}<b id="moveTarget"></b></div>
        ${direct?'':'<button class="btn" id="moveBack">返回上一级</button><div id="moveFolders" aria-label="目标文件夹"></div>'}
        <div id="moveHelp" role="status"></div>`,
      confirm:direct?'确认移动':'移动到这里',
      onConfirm:async()=>{
        if(target===undefined||invalid(target))throw new Error('请选择其他目标文件夹');
        state.busy=true;
        try{
          await performMove(sources.map(item=>item.path),target);
          clearSelection();
          await refreshColumns();
          notify('已移动到“'+name(target)+'”');
        }finally{state.busy=false}
      }
    });
    function location(path) {
      target=path;
      $('moveTarget').textContent=name(path);
      $('dialogConfirm').disabled=invalid(path);
      $('moveHelp').textContent=invalid(path)?'所选项目已在此处，请选择另一个文件夹。':'';
    }
    if(direct)return location(directory);
    const container=$('moveFolders');
    moveList=StellaFileScroll.attach(container,{height:42,focus:'button',
      row:item=>`<button data-to="${esc(item.path)}" title="${esc(item.name)}">${finderFolderIcon(item.finder_tags)}<span>${esc(item.name)}</span>${glyph('next')}</button>`});
    async function browse(path,focus=false){
      if(state.busy)return;
      moveRead?.abort();
      const request=moveRead=new AbortController();
      $('dialogConfirm').disabled=true;
      $('moveBack').disabled=!path;
      $('moveBack').onclick=()=>browse(parentPath(path),true);
      $('moveTarget').textContent=name(path);
      $('moveHelp').textContent='正在查看文件夹…';
      moveList.clear();
      try{
        const data=await readColumn(path,request.signal);
        if(request!==moveRead)return;
        const folders=data.items.filter(f=>f.is_directory&&!f.is_symlink&&!inside(f.path));
        moveList.render(sorted(folders),{reset:true,empty:'<div class="empty">这里没有其他可选的子文件夹</div>'});
        location(path);
        if(focus) (container.querySelector('button') || $('dialogConfirm')).focus({preventScroll:true});
      }catch(error){if(request===moveRead)$('moveHelp').textContent=error.message}
    }
    container.onclick=event=>{
      const row=event.target.closest('[data-to]');
      if(row)browse(row.dataset.to,true);
    };
    browse('');
  }
  function setOver(node) {
    if(!drag||drag.over===node)return;
    drag.over?.classList.remove('drop-target');
    drag.over=node;
    node?.classList.add('drop-target');
    $('selectionSummary').textContent=node?'松开后核对移动到“'+(node.dataset.folder.split('/').pop()||rootName())+'”':'拖到目标文件夹后松开';
  }
  function endDrag() {
    if(!drag)return;
    const previous=drag;
    drag=null;
    cancelAnimationFrame(previous.frame);
    previous.over?.classList.remove('drop-target');
    document.documentElement.classList.remove('disk-dragging');
    updateActions();
  }
  function dragTarget(el) {
    const folder=el?.closest('[data-folder]');
    if(folder)return folder;
    const list=el?.closest('.column-list');
    return list&&!el.closest('.apf-row')?list.previousElementSibling:null;
  }
  function edgeScroll(){
    if(!drag)return;
    const {x,y}=drag, el=document.elementFromPoint(x,y);
    const list=el?.closest('.column-list,.search-list'),cols=$('columns');
    function step(n,min,max){
      return n<min+32?-10:n>max-32?10:0;
    }
    if(list){
      const r=list.getBoundingClientRect();
      list.scrollTop+=step(y,r.top,r.bottom);
    }
    if(cols?.contains(el)){
      const r=cols.getBoundingClientRect();
      cols.scrollLeft+=step(x,r.left,r.right);
    }
    setOver(dragTarget(document.elementFromPoint(x,y)));
    drag.frame=requestAnimationFrame(edgeScroll);
  }
  function bindDrag(host) {
    host.addEventListener('dragstart',e=>{
      const el=e.target.closest('.apf-row');
      if(!el||state.busy||state.rename||!e.dataTransfer)return e.preventDefault();
      const item=itemForSelectionRow(el);
      if(!item)return e.preventDefault();
      if(!state.selected.has(item.path)){
        clearSelection();
        state.selected.set(item.path,item);
      }
      state.active=item;
      syncSelectionClasses();
      drag={files:selectedItems(),frame:0};
      el.addEventListener('dragend',endDrag,{once:true});
      e.dataTransfer.effectAllowed='move';
      e.dataTransfer.setData('application/x-stella-case-move','local');
      document.documentElement.classList.add('disk-dragging');
    });
    const app=document.querySelector('.app');
    for (const eventName of ['dragenter','dragover']) app.addEventListener(eventName,e=>{
      if(!drag)return;
      e.preventDefault();
      drag.x=e.clientX;
      drag.y=e.clientY;
      if(!drag.frame)edgeScroll();
      const dest=dragTarget(e.target);
      setOver(dest);
      e.dataTransfer.dropEffect=dest?'move':'none';
    });
    app.addEventListener('drop',e=>{
      // WebKit can retain the row that was hovered before auto-scrolling.
      // Only commit the visibly highlighted destination.
      const dest=drag?.over?.isConnected?drag.over:null,files=drag?.files;
      endDrag();
      if(!files||!dest||!e.dataTransfer?.types.includes('application/x-stella-case-move'))return;
      e.preventDefault();
      move(files,dest.dataset.folder);
    });
    document.addEventListener('dragend',endDrag,true);
    app.addEventListener('dragleave',e=>{
      if(!drag || e.relatedTarget || (e.clientX>0 && e.clientY>0 && e.clientX<innerWidth && e.clientY<innerHeight))return;
      cancelAnimationFrame(drag.frame);
      drag.frame=0;
      setOver(null);
    });
    document.addEventListener('pointerdown',endDrag,true);
    window.addEventListener('blur',endDrag);
    document.addEventListener('keydown',e=>{if(e.key==='Escape')endDrag()});
  }
  function toggleMore(show,restore=false) {
    popover.hidden=!show;
    $('diskMore').setAttribute('aria-expanded',String(show));
    if(!show){
      if(restore)$('diskMore').focus();
      return;
    }
    updateActions();
    const rect=$('diskMore').getBoundingClientRect();
    popover.style.top=rect.bottom+6+'px';
    popover.style.maxHeight=Math.max(110,innerHeight-rect.bottom-16)+'px';
    popover.style.right=Math.max(8,innerWidth-rect.right)+'px';
    popover.querySelector('button').focus({preventScroll:true});
  }
  function setup(){
    const host=$('workspace');
    host.classList.add('apf-picker');
    $('cfvNav').append(document.querySelector('.file-search'));
    $('cfvNav').querySelectorAll('[data-view]').forEach(b=>b.insertAdjacentHTML('afterbegin',glyph(b.dataset.view)));
    for(const [id,key] of Object.entries({diskRefresh:'refresh',diskMore:'more',diskPreview:'eye',moveBtn:'move',cfvOrganize:'organize',cfvRefresh:'refresh',cfvUndo:'undo'})){
      $(id).insertAdjacentHTML('afterbegin',glyph(key));
    }
    document.querySelectorAll('#cfvPanes .apf-search').forEach(el=>el.insertAdjacentHTML('afterbegin',glyph('search')));
    $('backBtn').innerHTML=glyph('back');
    $('backBtn').setAttribute('aria-label','返回上一层');
    $('fileSearch').placeholder='搜索本案文件或文件夹';
    $('diskPreview').onclick=previewActive;
    $('diskRefresh').onclick=refreshColumns;
    $('diskClear').onclick=()=>{clearSelection();syncSelectionClasses()};
    $('diskLocate').onclick=()=>{const item=selectedItems()[0];if(item)revealSearchResult(item.path).catch(e=>notify(e.message))};
    $('diskCrumbs').onclick=e=>{
      const el=e.target.closest('button');
      if(el)jump(Number(el.dataset.home));
    };
    $('diskUndo').onclick=undoAction;
    $('diskRedo').onclick=redoAction;
    $('diskCopy').onclick=()=>copySelection();
    $('diskCut').onclick=()=>copySelection('cut');
    $('diskPaste').onclick=()=>pasteSelection();
    $('diskGroup').onclick=newFolderWithSelection;
    $('diskMerge').onclick=mergeSelectedToPdf;
    popover=$('diskPopover');
    localize(popover);
    $('diskMore').onclick=()=>toggleMore(popover.hidden);
    popover.addEventListener('click',e=>{if(e.target.closest('button'))toggleMore(false)});
    document.addEventListener('pointerdown',e=>{if(!popover.hidden&&!e.target.closest('#diskMore,#diskPopover'))toggleMore(false)});
    popover.onkeydown=e=>{
      if(e.key==='Escape')toggleMore(false,true);
      if(e.key==='Tab')trap(e,popover);
    };
    window.addEventListener('resize',()=>{if(!popover.hidden)toggleMore(false)});
    ApexFilePicker.attach(host,{
      async open(path,event,el){
        if(state.rename)return;
        const modified=event.shiftKey||event.ctrlKey||event.metaKey;
        const search=el.classList.contains('search-row');
        if(el.dataset.dir==='1'&&!modified){
          if(search)return revealSearchResult(path).catch(e=>notify(e.message));
          if(!explicit){clearSelection();syncSelectionClasses()}
          const next=Number(el.dataset.index)+1;
          if(state.columns[next]?.path===path && state.columns.length===next+1){
            navigationRequest++;
            lists[next]?.col.scrollIntoView({block:'nearest',inline:'nearest'});
            return;
          }
          try{
            if(!await loadColumn(path,next))return;
            if(!event.detail && state.columns[next]?.path===path){
              const column=lists[next]?.col;
              (column?.querySelector('.apf-open')||$('backBtn')).focus();
            }
          }catch(error){notify(error.message)}
          return;
        }
        explicit=modified;
        return el.classList.contains('search-row')?selectSearchResult(event,encodePath(path)):selectItem(event,Number(el.dataset.index),encodePath(path));
      },
      change(path,checked,event,el){
        const item=itemForSelectionRow(el);
        if(!item)return;
        explicit=true;
        if(checked)state.selected.set(path,item);else state.selected.delete(path);
        state.active=checked?item:[...state.selected.values()].at(-1)||null;
        state.selectionAnchor={scope:el.classList.contains('search-row')?'search':'column:'+parentPath(path),path};
        syncSelectionClasses();
      },
      preview(path,event,el){
        if(!state.rename && el.dataset.dir!=='1')el.classList.contains('search-row')?openSearchResult(encodePath(path)):openItem(encodePath(path));
      },
      context(path,event,el){openContext(event,Number(el.dataset.index),encodePath(path))}
    });
    host.addEventListener('change',event=>{
      if(!event.target.matches('.disk-all'))return;
      explicit=true;
      const {items}=lists.find(entry=>entry.col.contains(event.target));
      for(const item of items){
        if(event.target.checked)state.selected.set(item.path,item);
        else state.selected.delete(item.path);
      }
      state.active=[...state.selected.values()].at(-1)||null;
      syncSelectionClasses();
    });
    host.addEventListener('click',e=>{
      const key=e.target.closest('[data-sort]')?.dataset.sort;
      if(!key)return;
      if(state.sortKey===key)$('sortDirection').click();
      else{
        state.direction='asc';
        renderSortDirection();
        $('sortKey').value=key;
        $('sortKey').onchange();
      }
    });
    host.addEventListener('contextmenu',e=>{
      const el=e.target.closest('.column-head[data-folder]');
      if(el)openFolderContext(e,encodePath(el.dataset.folder));
    });
    bindDrag(host);
  }
  function reveal(path) {
    const entry=lists.at(-1);
    if(!entry)return;
    const index=entry.items.findIndex(item=>item.path===path);
    if(index>=0)entry.scroll.reveal(index);
  }
  return {setup,reset,localize,render,trim,update,trap,glyph,move,closeMove,windows,bin,reveal,
    back:()=>jump(state.columns.length-2),dragging:()=>!!drag};
})();
