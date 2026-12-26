function seriesCellHtml(item,column){
  const value=seriesCellValue(item,column.key),format=item.cell_formats?.[column.key]||{};const readonly=!seriesCellEditable(column);
  const alignStyle=format.align?`text-align:${format.align};`:'';
  if(readonly||!state.seriesTableEditMode)return `<div class="series-cell-display series-cell-copyable" style="${alignStyle}" data-copy="${esc(String(value||''))}" title="单击复制单元格内容" onclick="copySeriesCellText(this)">${value?seriesRichTextHtml(String(value),format):'—'}</div>`;
  const id=`seriesCell${Number(item.id)}${String(column.key).replace(/[^a-zA-Z0-9]/g,'')}`;
  const causePicker = column.source === 'case_types' && column.validation?.type !== 'choice'
    ? `<button class="series-choice-button btn" type="button" onclick="event.stopPropagation();chooseSeriesCellCause(this,${Number(item.id)},'${esc(column.key)}')">选择案由</button>` : '';
  const stagePicker = column.source === 'stages' && column.validation?.type !== 'choice'
    ? `<button class="series-choice-button btn" type="button" aria-label="选择${esc(column.label)}" onclick="event.stopPropagation();chooseSeriesCellStage(this,${Number(item.id)},'${esc(column.key)}')">选择阶段</button>` : '';
  const tribunalPicker = column.source === 'courts' && column.validation?.type !== 'choice' ? `<button class="series-choice-button btn" type="button" onclick="event.stopPropagation();chooseSeriesCellTribunal(this,${Number(item.id)},'${esc(column.key)}')">选择机构</button>` : '';
  return `${causePicker}${stagePicker}${tribunalPicker}${column.validation?.type==='choice'?`<button class="series-choice-button btn" type="button" aria-label="选择${esc(column.label)}候选值" onclick="event.stopPropagation();openSeriesChoicePanel(${Number(item.id)},'${esc(column.key)}')">选择候选值</button>`:''}<div class="series-cell-rich-input" id="${id}" contenteditable="true" role="textbox" aria-multiline="true" spellcheck="true" style="${alignStyle}" data-original="${esc(String(value??''))}" title="直接编辑；选中文字后右键可设置格式；从单元格拖动可多选" onclick="event.stopPropagation()" onmousedown="beginSeriesEditorSelection(event,${Number(item.id)},'${esc(column.key)}')" onfocus="selectSeriesCellFromEditor(${Number(item.id)},'${esc(column.key)}')" oninput="this.dataset.seriesDirty='1'" onblur="saveSeriesRichCell(this,${Number(item.id)},'${esc(column.key)}')" onkeydown="handleSeriesEditorKeydown(event)">${seriesRichTextHtml(String(value??''),format)}</div>`;
}
function seriesCellVerticalAlignStyle(item,column){
  const value=item.cell_formats?.[column.key]?.vertical_align;
  return value?`vertical-align:${value==='center'?'middle':value};`:'';
}
function seriesCellBackgroundClass(item,column){
  return (item.cell_formats?.[column.key]?.cell_background==='yellow'?' series-cell-background-yellow':'')+(window.StellaSeriesAdvanced?.cellClass(item,column)||'');
}
function seriesMobileChildCardHtml(item){
  // 子案标识可能是纯数字；移动端卡片标题应优先显示案件正式名称。
  const title=String(item.title||'').trim()||seriesCellValue(item,'display_name')||item.series_display_name||'未命名子案';
  const code=seriesCellValue(item,'series_code');
  const stage=seriesCellValue(item,'current_stage')||'待补充';
  const caseNo=String(seriesCellValue(item,'case_no')||'').replace(/\s*\n\s*/g,'、');
  const court=String(seriesCellValue(item,'court')||'').replace(/\s*\n\s*/g,'、');
  const subline=[caseNo,court].filter(Boolean).join(' · ')||seriesCellValue(item,'opponents')||seriesCellValue(item,'clients')||'';
  const archived=item.source_status==='archived';
  const detailLabel=`查看子案详情：${String(title)}`;
  return `<article class="mobile-record-card mobile-record-cases series-mobile-child-card${archived?' archived':''}" role="button" tabindex="0" aria-label="${esc(detailLabel)}" onclick="openSeriesChildDetail(${Number(item.id)})" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();openSeriesChildDetail(${Number(item.id)})}">
    <div class="mobile-card-content">
      <div class="mobile-card-title-row"><strong class="mobile-card-title">${esc(title)}</strong></div>
      <div class="mobile-card-meta"><span class="tag stage-tag">${esc(stage)}</span>${archived?'<span class="tag">已结案</span>':''}<span>编号 <strong>${esc(code||'待补充')}</strong></span><span>更新 <strong>${esc(compactRecordDate(item.updated_at))}</strong></span></div>
      ${subline?`<div class="mobile-card-subline">${esc(subline)}</div>`:''}
    </div>
  </article>`;
}
function seriesMobileChildListHtml(items){
  if(!items.length)return `<div class="empty series-mobile-child-empty">没有匹配的子案</div>`;
  return `<div class="mobile-record-list series-mobile-child-list">${items.map(seriesMobileChildCardHtml).join('')}</div>`;
}
function seriesStickyColumnStyle(columnIndex,columns,header=false){const freeze=currentSeriesSettings().freeze_columns;if(columnIndex<0)return `position:sticky;left:0;z-index:${header?20:5};width:62px;min-width:62px;max-width:62px;`;if(columnIndex>=freeze)return '';const base=state.seriesTableEditMode?62:0;const left=base+columns.slice(0,columnIndex).reduce((sum,column)=>sum+Number(column.width||150),0);return `position:sticky;left:${left}px;z-index:${header?15:5};`;}
function seriesFrozenRowStyle(rowIndex,columnIndex=null){const count=currentSeriesSettings().freeze_rows;if(rowIndex>=count)return '';const zIndex=columnIndex==='actions'?8:(columnIndex===-1||Number(columnIndex)<currentSeriesSettings().freeze_columns?6:4);return `position:sticky;top:${70+rowIndex*48}px;z-index:${zIndex};`;}
function seriesFilterValue(item,key){const value=seriesCellValue(item,key);return value===null||value===undefined?'':String(value);}
function seriesMatchesColumnFilter(item,key,filter){
  const value=seriesFilterValue(item,key);
  if(filter&&typeof filter==='object')return (!Array.isArray(filter.values)||filter.values.includes(value))&&(!filter.condition||!window.StellaSeriesAdvanced||window.StellaSeriesAdvanced.conditionMatches(value,filter.condition));
  const query=String(filter||'').trim().toLowerCase();
  return !query||value.toLowerCase().includes(query);
}
function seriesBaseItemsIgnoringColumn(ignoreKey=''){
  const gap = state.seriesGapFilter;
  const q=String(state.seriesChildQuery||'').trim().toLowerCase(),stage=state.seriesStageFilter||'';
  const items = (state.seriesWorkspace?.children || []).filter(item => {
    if (item.source_status === 'deleted') return false;
    if (gap && !seriesChildMatchesGap(item,gap)) return false;
    if (!gap && !state.seriesShowHiddenRows && Number(item.series_row_hidden || 0) === 1) return false;
    return (!q || childSearchText(item).includes(q)) && (!stage || (String(item.current_stage||'').trim() || '待补充') === stage);
  });
  return items.filter(item=>Object.entries(state.seriesColumnFilters||{}).every(([key,filter])=>key===ignoreKey||seriesMatchesColumnFilter(item,key,filter)));
}
function seriesChildMatchesGap(item, gap) {
  if (item.source_status !== 'active') return false;
  if (gap === 'missing_case_no') return !String(item.case_no || '').trim();
  const stage = String(item.current_stage || '').trim();
  return !stage || stage === '待补充';
}
function seriesColumnValueOptions(key){
  const counts=new Map();
  seriesBaseItemsIgnoringColumn(key).forEach(item=>{const value=seriesFilterValue(item,key);counts.set(value,(counts.get(value)||0)+1);});
  return [...counts.entries()].map(([value,count])=>({value,count})).sort((a,b)=>String(a.value).localeCompare(String(b.value),'zh-CN',{numeric:true}));
}
function ensureSeriesFilterPopover(){
  let host=$('seriesFilterPopover');
  if(host)return host;
  host=document.createElement('div');host.id='seriesFilterPopover';host.className='series-filter-popover';host.setAttribute('role','dialog');host.setAttribute('aria-modal','false');host.onclick=event=>event.stopPropagation();document.body.appendChild(host);
  return host;
}
function closeSeriesFilterPopover(){
  const host=$('seriesFilterPopover');if(host){host.classList.remove('show');host.innerHTML='';}
  state.seriesFilterDraft=null;state.seriesFilterComposing=false;
  if(seriesFilterOutsideHandler){document.removeEventListener('pointerdown',seriesFilterOutsideHandler);seriesFilterOutsideHandler=null;}
}
function openSeriesColumnFilter(event,key){
  event.preventDefault();event.stopPropagation();
  const column=currentSeriesColumns().find(item=>item.key===key);if(!column)return;
  const options=seriesColumnValueOptions(key),current=state.seriesColumnFilters?.[key];
  const currentValues=current&&typeof current==='object'&&Array.isArray(current.values)?current.values:options.map(item=>item.value);
  state.seriesFilterDraft={key,column,options,selected:new Set(currentValues),query:''};
  const host=ensureSeriesFilterPopover();
  host.innerHTML=`<div class="series-filter-head"><strong>${esc(column.label)} · 筛选</strong><button class="btn" type="button" onclick="closeSeriesFilterPopover()">关闭</button></div><div class="series-filter-sort-actions"><button class="btn ${state.seriesSortKey===key&&state.seriesSortDirection==='asc'?'primary':''}" type="button" onclick="applySeriesFilterSort('asc')">A→Z 升序</button><button class="btn ${state.seriesSortKey===key&&state.seriesSortDirection==='desc'?'primary':''}" type="button" onclick="applySeriesFilterSort('desc')">Z→A 降序</button><button class="btn" type="button" onclick="clearCurrentSeriesColumnFilter()">清除本列筛选</button></div><input class="input series-filter-search" id="seriesFilterSearch" placeholder="搜索候选内容，支持中文输入" oncompositionstart="state.seriesFilterComposing=true" oncompositionend="state.seriesFilterComposing=false;updateSeriesFilterSearch(this.value)" oninput="if(!state.seriesFilterComposing)updateSeriesFilterSearch(this.value)"><div class="series-filter-quick"><button type="button" onclick="selectSeriesFilterValues('all')">全选</button><button type="button" onclick="selectSeriesFilterValues('invert')">反选</button><button type="button" onclick="selectSeriesFilterValues('matching')">仅选匹配项</button></div><div class="series-filter-options" id="seriesFilterOptions"></div><div class="series-filter-foot"><span class="series-paste-help" id="seriesFilterCount"></span><button class="btn" type="button" onclick="closeSeriesFilterPopover()">取消</button><button class="btn primary" type="button" onclick="confirmSeriesColumnFilter()">确定</button></div>`;
  host.onkeydown=keyEvent=>{if(keyEvent.key==='Escape'){keyEvent.preventDefault();closeSeriesFilterPopover();}else if(keyEvent.key==='Enter'&&keyEvent.target?.id==='seriesFilterSearch'&&!state.seriesFilterComposing){keyEvent.preventDefault();selectSeriesFilterValues('matching');confirmSeriesColumnFilter();}};
  const rect=event.currentTarget.getBoundingClientRect(),width=Math.min(380,window.innerWidth-24),left=Math.max(12,Math.min(rect.left,window.innerWidth-width-12)),top=Math.max(12,Math.min(rect.bottom+6,window.innerHeight-Math.min(650,window.innerHeight-24)-12));
  host.style.left=`${left}px`;host.style.top=`${top}px`;host.classList.add('show');renderSeriesFilterOptions();
  const outsideHandler=outsideEvent=>{if(!host.contains(outsideEvent.target))closeSeriesFilterPopover();};seriesFilterOutsideHandler=outsideHandler;setTimeout(()=>{if(seriesFilterOutsideHandler===outsideHandler)document.addEventListener('pointerdown',outsideHandler);},0);
  $('seriesFilterSearch')?.focus();
}
function visibleSeriesFilterOptions(){const draft=state.seriesFilterDraft;if(!draft)return[];const query=String(draft.query||'').trim().toLowerCase();return draft.options.filter(item=>!query||String(item.value).toLowerCase().includes(query));}
function renderSeriesFilterOptions(){
  const draft=state.seriesFilterDraft,host=$('seriesFilterOptions');if(!draft||!host)return;
  const visible=visibleSeriesFilterOptions();
  host.innerHTML=visible.length?visible.slice(0,500).map(item=>{const index=draft.options.indexOf(item),label=item.value||'(空白)';return `<label class="series-filter-option"><input type="checkbox" ${draft.selected.has(item.value)?'checked':''} onchange="toggleSeriesFilterValue(${index},this.checked)"><span>${esc(label)}</span><small>(${item.count})</small></label>`;}).join(''):`<div class="series-filter-empty">没有匹配的候选内容</div>`;
  const count=$('seriesFilterCount');if(count)count.textContent=`已选 ${draft.selected.size}/${draft.options.length} 项${visible.length>500?' · 仅显示前500项':''}`;
}
function updateSeriesFilterSearch(value){if(!state.seriesFilterDraft)return;state.seriesFilterDraft.query=value;renderSeriesFilterOptions();}
function toggleSeriesFilterValue(index,checked){const draft=state.seriesFilterDraft,item=draft?.options?.[index];if(!item)return;if(checked)draft.selected.add(item.value);else draft.selected.delete(item.value);renderSeriesFilterOptions();}
function selectSeriesFilterValues(mode){
  const draft=state.seriesFilterDraft;if(!draft)return;const visible=visibleSeriesFilterOptions();
  if(mode==='all')visible.forEach(item=>draft.selected.add(item.value));
  else if(mode==='invert')visible.forEach(item=>draft.selected.has(item.value)?draft.selected.delete(item.value):draft.selected.add(item.value));
  else if(mode==='matching'){draft.selected.clear();visible.forEach(item=>draft.selected.add(item.value));}
  renderSeriesFilterOptions();
}
function confirmSeriesColumnFilter(){const draft=state.seriesFilterDraft;if(!draft)return;const next={...(state.seriesColumnFilters[draft.key]||{})};if(draft.selected.size===draft.options.length)delete next.values;else next.values=[...draft.selected];if(Object.keys(next).length)state.seriesColumnFilters[draft.key]=next;else delete state.seriesColumnFilters[draft.key];closeSeriesFilterPopover();renderSeriesChildTable();}
function clearCurrentSeriesColumnFilter(){const key=state.seriesFilterDraft?.key;if(!key)return;delete state.seriesColumnFilters[key];closeSeriesFilterPopover();renderSeriesChildTable();}
function applySeriesFilterSort(direction){const key=state.seriesFilterDraft?.key;if(!key)return;state.seriesSortRules=[];state.seriesSortKey=key;state.seriesSortDirection=direction;closeSeriesFilterPopover();renderSeriesChildTable();}
function toggleSeriesColumnSort(key){closeSeriesFilterPopover();state.seriesSortRules=[];if(state.seriesSortKey===key)state.seriesSortDirection=state.seriesSortDirection==='asc'?'desc':'asc';else{state.seriesSortKey=key;state.seriesSortDirection='asc';}renderSeriesChildTable();}
function clearSeriesTableFilters(){closeSeriesFilterPopover();state.seriesColumnFilters={};state.seriesSortRules=[];state.seriesSortKey='';state.seriesSortDirection='asc';state.seriesChildQuery='';state.seriesStageFilter='';renderSeriesWorkspace();}
function seriesFilteredItems(columns){let items=seriesBaseItemsIgnoringColumn('');if(window.StellaSeriesAdvanced)return window.StellaSeriesAdvanced.sortItems(items,columns);if(state.seriesSortKey){const column=columns.find(item=>item.key===state.seriesSortKey)||{};const direction=state.seriesSortDirection==='desc'?-1:1;items=[...items].sort((a,b)=>{const av=seriesCellValue(a,state.seriesSortKey),bv=seriesCellValue(b,state.seriesSortKey);if(column.semantic_type==='amount'||column.field_type==='number'){const an=seriesParseAmount(av),bn=seriesParseAmount(bv);if(!Number.isNaN(an)||!Number.isNaN(bn))return ((Number.isNaN(an)?-Infinity:an)-(Number.isNaN(bn)?-Infinity:bn))*direction;}return String(av||'').localeCompare(String(bv||''),'zh-CN',{numeric:true})*direction;});}return items;}
function seriesColumnDragStart(event,key){state.seriesDraggingColumnKey=key;event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',key);event.currentTarget.classList.add('dragging');}
function seriesColumnDragOver(event){event.preventDefault();event.dataTransfer.dropEffect='move';event.currentTarget.classList.add('drag-over');}
function seriesColumnDragLeave(event){event.currentTarget.classList.remove('drag-over');}
function seriesColumnDragEnd(event){event.currentTarget.classList.remove('dragging');document.querySelectorAll('.series-column-head.drag-over').forEach(el=>el.classList.remove('drag-over'));state.seriesDraggingColumnKey='';}
async function seriesColumnDrop(event,targetKey){event.preventDefault();const workspace=state.seriesWorkspace;if(!workspace?.id)return;event.currentTarget.classList.remove('drag-over');const sourceKey=event.dataTransfer.getData('text/plain')||state.seriesDraggingColumnKey;if(!sourceKey||sourceKey===targetKey)return;const before=currentSeriesColumns().map(column=>({...column})),columns=before.map(column=>({...column}));const from=columns.findIndex(item=>item.key===sourceKey),to=columns.findIndex(item=>item.key===targetKey);if(from<0||to<0)return;const [moved]=columns.splice(from,1);columns.splice(to,0,moved);const settings=currentSeriesSettings();const previousColumns=state.seriesWorkspace?.profile?.table_columns;state.seriesWorkspace.profile.table_columns=columns;renderSeriesChildTable();const committedHead=Array.from(document.querySelectorAll('.series-column-head')).find(head=>head.closest('th')?.dataset.seriesColumnKey===sourceKey);if(committedHead)markApexReorderCommitted(committedHead);const accepted=await persistSeriesColumns(columns,[],settings,{recordHistory:false,skipRender:true});if(state.seriesWorkspace!==workspace)return;if(accepted)pushSeriesHistory({type:'columns',label:'调整列顺序',before,after:columns,beforeSettings:settings,afterSettings:settings});else{state.seriesWorkspace.profile.table_columns=previousColumns;renderSeriesChildTable();}}
function seriesRowDragStart(event,childId){
  if(state.seriesGapFilter||state.seriesChildQuery||state.seriesSortKey||state.seriesSortRules?.length||Object.keys(state.seriesColumnFilters||{}).length||state.seriesStageFilter){event.preventDefault();return toast('请先清除搜索、筛选和排序，再拖动排列行');}
  state.seriesDraggingRowId=Number(childId);event.currentTarget.closest('tr')?.classList.add('dragging');event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',String(childId));
}
function seriesRowDragOver(event){if(!state.seriesDraggingRowId)return;event.preventDefault();event.currentTarget.classList.add('series-row-drop-target');}
function seriesRowDragLeave(event){event.currentTarget.classList.remove('series-row-drop-target');}
function seriesRowDragEnd(){state.seriesDraggingRowId=0;document.querySelectorAll('.series-row-drop-target').forEach(row=>row.classList.remove('series-row-drop-target'));document.querySelectorAll('#seriesChildTableHost tr.dragging').forEach(row=>row.classList.remove('dragging'));}
async function seriesRowDrop(event,targetId){
  event.preventDefault();seriesRowDragLeave(event);
  const sourceId=Number(event.dataTransfer.getData('text/plain')||state.seriesDraggingRowId);if(!sourceId||sourceId===Number(targetId))return seriesRowDragEnd();
  const before=seriesBaseItemsIgnoringColumn('').map(item=>Number(item.id)),next=[...before],from=next.indexOf(sourceId),to=next.indexOf(Number(targetId));if(from<0||to<0)return seriesRowDragEnd();
  const sourceRow=document.querySelector(`#seriesChildTableHost tr[data-series-child-id="${sourceId}"]`),targetRow=event.currentTarget,tbody=targetRow?.parentElement;
  const [moved]=next.splice(from,1);next.splice(to,0,moved);seriesRowDragEnd();
  if(sourceRow&&targetRow&&tbody){const beforeRects=captureApexReorderRects(tbody,':scope > tr[data-series-child-id]'),reference=from<to?targetRow.nextElementSibling:targetRow;if(reference!==sourceRow&&sourceRow.nextElementSibling!==reference){tbody.insertBefore(sourceRow,reference);animateApexReorder(tbody,beforeRects,{skip:sourceRow});markApexReorderCommitted(sourceRow);}}
  try{await applySeriesRowOrder(next,{before});toast('行顺序已保存，可撤销');}catch(e){await reloadSeriesWorkspace();toast(e.message);}
}
function startSeriesColumnResize(event,key){
  if(!state.seriesTableEditMode)return;event.preventDefault();event.stopPropagation();
  const raw=currentSeriesColumns(),column=raw.find(item=>item.key===key);if(!column)return;
  const startX=event.clientX,startWidth=document.querySelector(`th[data-series-column-key="${CSS.escape(key)}"]`)?.getBoundingClientRect().width||column.width||150;
  const handle=event.currentTarget;handle.classList.add('resizing');
  const move=moveEvent=>{const width=Math.max(80,Math.min(420,Math.round(startWidth+moveEvent.clientX-startX)));document.querySelectorAll(`[data-series-column-key="${CSS.escape(key)}"]`).forEach(cell=>{cell.style.width=`${width}px`;cell.style.minWidth=`${width}px`;cell.style.maxWidth=`${width}px`;});};
  const up=async upEvent=>{window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',up);handle.classList.remove('resizing');const width=Math.max(80,Math.min(420,Math.round(startWidth+upEvent.clientX-startX)));await persistSeriesColumns(raw.map(item=>item.key===key?{...item,width,manual_width:true}:item));};
  window.addEventListener('pointermove',move);window.addEventListener('pointerup',up,{once:true});
}
async function resetSeriesColumnWidth(event,key){event.preventDefault();event.stopPropagation();const next=currentSeriesColumns().map(item=>item.key===key?{...item,manual_width:false}:item);await persistSeriesColumns(next);toast('已恢复按内容智能调整列宽');}
let seriesMobileLayoutTimer = null;
function isSeriesMobileCardMode(){
  const host=$('seriesChildTableHost'),width=host?.getBoundingClientRect?.().width||document.documentElement.clientWidth||window.innerWidth||0;
  return width>0?width<=900:isMobileCaseCardMode();
}
function syncSeriesMobileLayout(){
  if(!state.seriesWorkspace||state.seriesWorkspaceTab!=='children'||!$('seriesChildTableHost'))return;
  const next=isSeriesMobileCardMode();
  if(state.seriesMobileCardLayout===next){
    document.querySelector('#seriesChildTableHost .series-table-wrap')?.seriesRows?.update();
    return;
  }
  state.seriesMobileCardLayout=next;
  renderSeriesChildTable();
}
function scheduleSeriesMobileLayoutSync(){
  clearTimeout(seriesMobileLayoutTimer);
  seriesMobileLayoutTimer=setTimeout(()=>requestAnimationFrame(syncSeriesMobileLayout),40);
}
function toggleSeriesCompleteBrowse(button){
  const id=state.seriesWorkspace?.id;
  if(!id||state.seriesTableEditMode)return;
  state.seriesCompleteBrowseId=state.seriesCompleteBrowseId===id?null:id;
  renderSeriesChildTable();
  if(button&&!button.isConnected)$('seriesCompleteBrowse')?.focus({preventScroll:true});
}
function mountSeriesBrowseRows(wrap, rowIds, frozenCount, renderRows) {
  const top=wrap.querySelector('[data-series-spacer="top"]');
  const bottom=wrap.querySelector('[data-series-spacer="bottom"]');
  const rowCount=rowIds.length;
  const viewportBuffer=480;
  const ids=new Map(rowIds.map((id,index)=>[String(id),index]));
  const heights=new Float64Array(rowCount).fill(64);
  const offsets=new Float64Array(rowCount+1);
  const buildOffsets=(start=0)=>{
    for(let row=start;row<rowCount;row++)offsets[row+1]=offsets[row]+heights[row];
  };
  const measureRows=(rows)=>{
    let changed=rowCount;
    for(const row of rows){
      const index=Number(row.dataset.seriesRowIndex);
      const height=row.getBoundingClientRect().height;
      if(height>0&&Math.abs(heights[index]-height)>.1){
        heights[index]=height;
        changed=Math.min(changed,index);
      }
    }
    if(changed<rowCount)buildOffsets(changed);
  };
  buildOffsets();
  measureRows(wrap.querySelectorAll('tr[data-series-row-index]'));
  const rowAt=offset=>{
    let start=frozenCount,end=rowCount-1;
    while(start<end){
      const mid=Math.floor((start+end)/2);
      if(offsets[mid+1]<=offset)start=mid+1;
      else end=mid;
    }
    return start;
  };
  const spacer=(row,height)=>{
    row.hidden=height<=0;
    row.cells[0].style.height=`${Math.max(height,0)}px`;
  };
  let start=frozenCount,end=frozenCount,frame=null,scrollTop=NaN;
  const render=(requestedTop=wrap.scrollTop)=>{
    const origin=offsets[frozenCount];
    const visible=Math.max(0,requestedTop)+origin;
    const first=rowAt(Math.max(origin,visible-viewportBuffer));
    const last=rowAt(visible+wrap.clientHeight+viewportBuffer)+1;
    if(first===start&&last===end&&requestedTop===wrap.scrollTop){
      scrollTop=wrap.scrollTop;
      return;
    }
    const anchor=rowAt(visible);
    const previousAnchor=offsets[anchor];
    start=first;end=last;
    let row=top.nextElementSibling;
    while(row!==bottom){
      const next=row.nextElementSibling;
      const index=Number(row.dataset.seriesRowIndex);
      if(index<start||index>=end){
        if(row.contains(document.activeElement))wrap.focus({preventScroll:true});
        row.remove();
      }
      row=next;
    }
    if(top.nextElementSibling===bottom)bottom.insertAdjacentHTML('beforebegin',renderRows(start,end));
    else{
      const firstMounted=Number(top.nextElementSibling.dataset.seriesRowIndex);
      const lastMounted=Number(bottom.previousElementSibling.dataset.seriesRowIndex)+1;
      if(start<firstMounted)top.insertAdjacentHTML('afterend',renderRows(start,firstMounted));
      if(lastMounted<end)bottom.insertAdjacentHTML('beforebegin',renderRows(lastMounted,end));
    }
    const mounted=[];
    for(let row=top.nextElementSibling;row!==bottom;row=row.nextElementSibling)mounted.push(row);
    measureRows(mounted);
    spacer(top,offsets[start]-offsets[frozenCount]);
    spacer(bottom,offsets[rowCount]-offsets[end]);
    // Compensate for newly measured multiline rows above the visible anchor.
    wrap.scrollTop=requestedTop+offsets[anchor]-previousAnchor;
    scrollTop=wrap.scrollTop;
    if(state.seriesCellSelection||state.seriesCellMultiSelection?.size||state.seriesTableClipboard){
      applySeriesCellSelectionStyles();
    }
  };
  wrap.addEventListener('scroll',()=>{
    if(frame!==null||scrollTop===wrap.scrollTop)return;
    frame=requestAnimationFrame(()=>{
      frame=null;
      if(wrap.isConnected)render();
    });
  },{passive:true});
  // When Tab reaches the edge of the mounted rows, load the next row in order.
  wrap.addEventListener('keydown',event=>{
    if(event.key!=='Tab')return;
    const row=event.target.closest('tr[data-series-row-index]');
    if(!row)return;
    const buttons=[...row.querySelectorAll('.series-actions-cell button:not(:disabled)')];
    const index=Number(row.dataset.seriesRowIndex);
    let next;
    if(event.shiftKey&&event.target===buttons[0]&&index===start&&start>frozenCount)next=index-1;
    else if(!event.shiftKey&&event.target===buttons.at(-1)&&index+1===end&&end<rowCount)next=index+1;
    if(next===undefined)return;
    render(offsets[next]-offsets[frozenCount]);
    const actions=wrap.querySelectorAll(`tr[data-series-row-index="${next}"] .series-actions-cell button:not(:disabled)`);
    if(!actions.length)return;
    event.preventDefault();
    (event.shiftKey?actions[actions.length-1]:actions[0]).focus();
  });
  wrap.seriesRows={
    update:()=>render(),
    reveal(position){
      const index=ids.get(position.rowId);
      render(index>=frozenCount?Math.max(0,offsets[index]-offsets[frozenCount]-(position.offset||0)):wrap.scrollTop);
    }
  };
  render();
}
function renderSeriesChildTable() {
  if(seriesPendingCellSaves.size){
    if(!renderSeriesChildTable._waiting){
      const workspace=state.seriesWorkspace;
      renderSeriesChildTable._waiting=true;
      Promise.all([...seriesPendingCellSaves]).then(results=>{delete renderSeriesChildTable._waiting;if(!results.includes(false)&&state.seriesWorkspace===workspace)renderSeriesChildTable();},()=>{delete renderSeriesChildTable._waiting;});
    }
    return;
  }
  const host = $('seriesChildTableHost'); if (!host) return;
  if (host.querySelector('.series-cell-rich-input[data-series-dirty]')) return toast('请先保存单元格，或按 Esc 放弃修改');
  const position=captureSeriesTablePosition();
  const sourceColumns=currentSeriesVisibleColumns();
  const items = seriesFilteredItems(sourceColumns);
  const count=$('seriesBrowseCount');
  if(count) count.textContent=`显示 ${items.length} 个子案 · ${sourceColumns.length} 列`;
  const rowIds=items.map(item=>Number(item.id));
  if (state.seriesSelectedChildIds.size) {
    const visible=new Set(rowIds);
    for (const id of state.seriesSelectedChildIds) if (!visible.has(id)) state.seriesSelectedChildIds.delete(id);
  }
  const signature=JSON.stringify([rowIds,sourceColumns.map(column=>column.key)]);
  if(state.seriesGridSignature&&state.seriesGridSignature!==signature){state.seriesCellSelection=null;state.seriesCellMultiSelection.clear();state.seriesAxisAnchor=null;}
  state.seriesGridSignature=signature;
  const mobileCards=isSeriesMobileCardMode();
  state.seriesMobileCardLayout=mobileCards;
  if(mobileCards&&!state.seriesTableEditMode){
    host.classList.remove('series-browse-table');
    host.innerHTML=seriesMobileChildListHtml(items);
    updateSeriesSelectionSummary();
    return;
  }
  const widthSourceItems=(state.seriesWorkspace?.children||[]).filter(item=>item.source_status!=='deleted');
  const columns=seriesColumnsWithSmartWidths(sourceColumns,widthSourceItems);
  const browseLarge = !state.seriesTableEditMode && items.length>=240;
  const windowed = browseLarge && state.seriesCompleteBrowseId!==state.seriesWorkspace?.id;
  const frozenRows = windowed?Math.min(currentSeriesSettings().freeze_rows,items.length-1):0;
  host.classList.toggle('series-browse-table',browseLarge);
  const actionWidth=state.seriesTableEditMode?202:124;
  const frozenEdge=currentSeriesSettings().freeze_columns-1;
  const folderIcon=caseDetailIcon('folder'), ledgerIcon=caseDetailIcon('ledger'), trashIcon=seriesIcon('trash');
  const renderRows = (start,end) => items.slice(start,end).map((item,index) => {
    const rowIndex=start+index;
    return `<tr class="${Number(item.series_row_hidden||0)===1?'series-row-hidden':''}" data-series-row-index="${rowIndex}" data-series-child-id="${Number(item.id)}" ${windowed?`aria-rowindex="${rowIndex+2}"`:''} ${state.seriesTableEditMode?`ondragover="seriesRowDragOver(event)" ondragleave="seriesRowDragLeave(event)" ondrop="seriesRowDrop(event,${Number(item.id)})"`:''}>
    <td class="series-select-cell ${state.seriesTableEditMode?'':'view-hidden'}" style="${seriesStickyColumnStyle(-1,columns)}${seriesFrozenRowStyle(rowIndex,-1)}" onclick="event.stopPropagation()" oncontextmenu="openSeriesRowContextMenu(event,${rowIndex})" ondblclick="openSeriesRowContextMenu(event,${rowIndex})"><button class="series-row-drag" type="button" draggable="true" title="拖动选择多行；按住 Option 拖动可排列行" aria-label="选择行" onmousedown="startSeriesAxisDrag(event,'row',${rowIndex})" onclick="event.stopPropagation();if(event.detail===0)selectSeriesAxis(event,'row',${rowIndex})" ondragstart="seriesRowDragStart(event,${Number(item.id)})" ondragend="seriesRowDragEnd()">⋮⋮</button><input type="checkbox" aria-label="选择第 ${rowIndex+1} 行" ${state.seriesSelectedChildIds.has(Number(item.id))?'checked':''} onchange="toggleSeriesChildSelection(${Number(item.id)},this.checked)"></td>
    ${columns.map((column,columnIndex)=>`<td class="${state.seriesTableEditMode&&seriesCellEditable(column)?'series-cell-editing':''}${seriesCellBackgroundClass(item,column)}${columnIndex===frozenEdge?' series-frozen-edge':''}" data-series-column-key="${esc(column.key)}" data-series-mobile-label="${esc(column.label)}" data-series-row-index="${rowIndex}" data-series-column-index="${columnIndex}" data-series-child-id="${Number(item.id)}" style="width:${Number(column.width||150)}px;min-width:${Number(column.width||150)}px;max-width:${Number(column.width||150)}px;${window.StellaSeriesAdvanced?.rowHeightStyle(item)||''}${seriesCellVerticalAlignStyle(item,column)}${seriesStickyColumnStyle(columnIndex,columns)}${seriesFrozenRowStyle(rowIndex,columnIndex)}" onmousedown="startSeriesCellSelection(event,${rowIndex},${columnIndex})" onmouseenter="extendSeriesCellSelection(${rowIndex},${columnIndex})" oncontextmenu="openSeriesCellContextMenu(event,${rowIndex},${columnIndex})" ondblclick="openSeriesCellContextMenu(event,${rowIndex},${columnIndex})">${seriesCellHtml(item,column)}</td>`).join('')}
    <td class="series-actions-cell" style="${seriesFrozenRowStyle(rowIndex,'actions')}" onclick="event.stopPropagation()"><div class="series-row-actions">${Number(item.series_row_hidden||0)===1?'<span class="series-row-hidden-label">已隐藏</span>':''}<button class="btn" type="button" aria-label="文件夹" title="文件夹" onclick="openSeriesChildFolder(${Number(item.id)})">${folderIcon}</button><button class="btn" type="button" onclick="openSeriesChildDetail(${Number(item.id)})">详情</button><button class="btn" type="button" aria-label="台账" title="台账" onclick="openSeriesChildLedger(${Number(item.id)})">${ledgerIcon}</button>${!isOfflineReadonly()&&state.seriesTableEditMode?`<button class="btn" type="button" onclick="setSeriesChildStatus(${Number(item.id)},'${item.source_status==='archived'?'restore':'archive'}')">${item.source_status==='archived'?'恢复在办':'结案'}</button><button class="btn danger" type="button" aria-label="删除行" title="删除行" onclick="deleteSeriesInlineRow(${Number(item.id)})">${trashIcon}</button>`:''}</div></td></tr>`;
  }).join('');
  const spacer=side=>`<tr aria-hidden="true" data-series-spacer="${side}" hidden><td colspan="${columns.length+1}"></td></tr>`;
  const rows=windowed?`${renderRows(0,frozenRows)}${spacer('top')}${spacer('bottom')}`:renderRows(0,items.length);
  const filterIcon=seriesIcon('filter');
  const heads=columns.map((column,columnIndex)=>`<th data-series-column-index="${columnIndex}" data-series-column-key="${esc(column.key)}" class="${state.seriesTableEditMode?'series-cell-editing':''}" style="width:${Number(column.width||150)}px;min-width:${Number(column.width||150)}px;max-width:${Number(column.width||150)}px;${seriesStickyColumnStyle(columnIndex,columns,true)}" oncontextmenu="openSeriesColumnContextMenu(event,${columnIndex})" ondblclick="openSeriesColumnContextMenu(event,${columnIndex})"><div class="series-column-head" draggable="${state.seriesTableEditMode&&!isOfflineReadonly()?'true':'false'}" ${state.seriesTableEditMode?`ondragstart="seriesColumnDragStart(event,'${esc(column.key)}')" ondragover="seriesColumnDragOver(event)" ondragleave="seriesColumnDragLeave(event)" ondragend="seriesColumnDragEnd(event)" ondrop="seriesColumnDrop(event,'${esc(column.key)}')"`:''}>${state.seriesTableEditMode?`<span class="series-column-drag-handle" onmousedown="startSeriesAxisDrag(event,'column',${columnIndex})" onclick="event.stopPropagation()" title="拖动选择多列；按住 Option 拖动可排列列">⋮⋮</span><input class="series-column-title-input" value="${esc(column.label)}" aria-label="编辑列标题${esc(column.label)}" title="直接编辑列标题" onmousedown="event.stopPropagation()" onclick="event.stopPropagation()" onkeydown="if(event.key==='Enter'){event.preventDefault();this.blur();}" onblur="saveSeriesColumnLabel('${esc(column.key)}',this.value)">`:`<span class="series-column-title" title="${esc(column.label)}">${esc(column.label)}</span>`}<button class="series-sort-btn ${state.seriesSortKey===column.key?'active':''}" type="button" aria-label="排序${esc(column.label)}" title="按本列排序" onclick="event.stopPropagation();toggleSeriesColumnSort('${esc(column.key)}')">${window.StellaSeriesAdvanced?.sortSymbol(column.key)||(state.seriesSortKey===column.key?(state.seriesSortDirection==='asc'?'↑':'↓'):'↕')}</button><button class="series-filter-btn ${state.seriesColumnFilters[column.key]?'active':''}" type="button" aria-label="筛选${esc(column.label)}" title="筛选本列" onclick="openSeriesColumnFilter(event,'${esc(column.key)}')">${filterIcon}</button>${state.seriesTableEditMode?`<button class="series-column-remove" title="删除此列" onclick="event.stopPropagation();removeSeriesColumn('${esc(column.key)}')" aria-label="删除此列"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>`:''}</div>${state.seriesTableEditMode?`<span class="series-column-resizer" title="拖动调整列宽；双击恢复智能列宽" onpointerdown="startSeriesColumnResize(event,'${esc(column.key)}')" ondblclick="resetSeriesColumnWidth(event,'${esc(column.key)}')"></span>`:''}</th>`).join('');
  const browseControls=browseLarge?`<div class="series-browse-controls"><span>${items.length} 个子案</span><button class="btn" id="seriesCompleteBrowse" type="button" onclick="toggleSeriesCompleteBrowse(this)">${windowed?'显示完整主表':'返回快速浏览'}</button></div>`:'';
  host.innerHTML = `${browseControls}<div class="series-table-wrap" data-series-edit-mode="${state.seriesTableEditMode?'true':'false'}" ${windowed?'data-series-windowed':''} tabindex="0" aria-label="系列案件主表" oncopy="handleSeriesTableCopy(event)" oncut="handleSeriesTableCut(event)" onpaste="handleSeriesTablePaste(event)" onscroll="scheduleSeriesViewStateSync()"><table class="series-table" ${windowed?`aria-rowcount="${items.length+1}"`:''} style="min-width:${Math.max(900,columns.reduce((sum,c)=>sum+Number(c.width||150),0)+actionWidth+(state.seriesTableEditMode?62:0))}px"><thead><tr ${windowed?'aria-rowindex="1"':''}><th class="series-select-cell ${state.seriesTableEditMode?'':'view-hidden'}" style="${seriesStickyColumnStyle(-1,columns,true)}"><input aria-label="选择所有子案" data-row-count="${items.length}" type="checkbox" onchange="toggleAllSeriesChildren(this.checked)"></th>${heads}<th class="series-actions-cell" style="width:${actionWidth}px;min-width:${actionWidth}px;max-width:${actionWidth}px">操作</th></tr></thead><tbody>${rows||`<tr><td colspan="${columns.length+2}"><div class="empty">没有匹配的子案${state.seriesTableEditMode?'，点击“插入行”即可直接录入':''}</div></td></tr>`}</tbody></table></div>`;
  if(windowed)mountSeriesBrowseRows(host.querySelector('.series-table-wrap'),items.map(item=>item.id),frozenRows,renderRows);
  syncSeriesTableStickyOffset();
  activateSeriesLookups(host);
  prepareSeriesCellLayout(host);
  restoreSeriesTablePosition(position);
  requestAnimationFrame(()=>{prepareSeriesCellLayout(host);syncSeriesTableStickyOffset();restoreSeriesTablePosition(position);});
  requestAnimationFrame(applySeriesCellSelectionStyles);
  updateSeriesSelectionSummary();
}
async function saveSeriesInlineCell(input,childId,field){
  const workspace = state.seriesWorkspace;
  const original = input.defaultValue, next = input.value;
  if (!workspace?.id || String(original) === String(next)) return;
  input.classList.add('saving');
  let saved = false;
  try {
    const updated = await api(`/api/case-manager/series/${workspace.id}/children/${childId}/cell`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({field,value:next})});
    saved = true;
    if (state.seriesWorkspace !== workspace) return;
    const index = (workspace.children || []).findIndex(x=>Number(x.id)===Number(childId));
    if (index >= 0) workspace.children[index] = {...workspace.children[index],...updated};
    input.defaultValue = next;
    input.classList.add('saved');
    pushSeriesHistory({type:'cells',label:'编辑单元格',before:[{childId:Number(childId),field,value:original}],after:[{childId:Number(childId),field,value:next}]});
    const column = currentSeriesColumns().find(item=>item.key===field);
    if (column?.semantic_type === 'amount') await reloadSeriesWorkspace();
    else setTimeout(()=>input.classList.remove('saved'),700);
  } catch(e) {
    if (state.seriesWorkspace === workspace) { input.value = original; toast(e.message); }
  } finally {
    input.classList.remove('saving');
    if (saved) scheduleCaseOfflineSnapshot(true,3000);
  }
}
async function addSeriesInlineRow(){
  if (!requireOnlineAction()) return;
  const workspace = state.seriesWorkspace;
  if (!workspace?.id) return;
  const count = (workspace.children || []).length + 1;
  let saved = false;
  try {
    const item = await api(`/api/case-manager/series/${workspace.id}/children`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({display_name:`新子案 ${count}`})});
    saved = true;
    if (state.seriesWorkspace !== workspace) return;
    workspace.children.push(applySeriesDetailMappings(item, workspace));
    workspace.stats.total = Number(workspace.stats.total || 0) + 1;
    workspace.stats.active = Number(workspace.stats.active || 0) + 1;
    renderSeriesWorkspace();
    setTimeout(()=>{if(state.seriesWorkspace===workspace)document.querySelector(`#seriesChildTableHost .series-cell-rich-input[id^="seriesCell${item.id}"]`)?.focus();},0);
    toast('已新增一行，可直接在表格中填写');
  } catch(e) { if (state.seriesWorkspace === workspace) toast(e.message); }
  finally { if (saved) scheduleCaseOfflineSnapshot(true,3000); }
}
async function setSeriesChildStatus(childId,operation,skipConfirm=false){const archive=operation==='archive';if(!skipConfirm){openCaseActionDialog(archive?'series_child_archive':'series_child_restore',[Number(childId)],archive?'确认将这个子案单独结案？':'确认恢复这个子案为在办状态？');return;}try{await api(`/api/case-manager/series/${state.seriesWorkspace.id}/children/bulk`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({child_ids:[Number(childId)],operation,payload:{}})});await reloadSeriesWorkspace();toast(archive?'该子案已单独结案':'该子案已恢复在办');if(archive&&Number(state.seriesWorkspace?.stats?.active||0)===0)await archiveSeries();}catch(e){toast(e.message);}}
function openSeriesDeleteDialog(ids){
  if(!requireOnlineAction())return;
  const normalized=[...new Set((ids||[]).map(Number).filter(Boolean))];
  if(!normalized.length)return toast('请先勾选需要删除的行');
  state.seriesPendingDeleteIds=normalized;
  $('seriesDeleteDialogTitle').textContent=normalized.length===1?'删除这一行？':`删除所选的 ${normalized.length} 行？`;
  $('seriesDeleteDialogDescription').textContent=`对应的 ${normalized.length} 个子案将移入垃圾站，可在垃圾站中恢复。`;
  const button=$('confirmSeriesDeleteRowsButton');button.disabled=false;button.textContent='确认删除';
  $('seriesDeleteDialogMask').classList.add('show');
  setTimeout(()=>button.focus(),0);
}
function closeSeriesDeleteDialog(){
  $('seriesDeleteDialogMask')?.classList.remove('show');
  state.seriesPendingDeleteIds=[];
}
function deleteSeriesInlineRow(childId){openSeriesDeleteDialog([childId]);}
function deleteSelectedSeriesRows(){openSeriesDeleteDialog([...state.seriesSelectedChildIds]);}
async function confirmDeleteSeriesRows(){
  const ids=[...(state.seriesPendingDeleteIds||[])];
  if(!ids.length)return closeSeriesDeleteDialog();
  const button=$('confirmSeriesDeleteRowsButton');button.disabled=true;button.textContent='删除中…';
  try{
    await flushSeriesTableEditors();
    const result=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/table/delete`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({axis:'row',ids})});
    pushSeriesHistory({type:'paste_transaction',label:`删除 ${ids.length} 行`,token:result.undo_token});
    closeSeriesDeleteDialog();
    state.seriesSelectedChildIds.clear();
    await reloadSeriesWorkspace();
    await refreshAll();
    toast(`已将 ${ids.length} 行移入垃圾站，可撤销`);
  }catch(e){
    button.disabled=false;button.textContent='确认删除';
    toast(e.message);
  }
}
async function persistSeriesColumns(columns,deletedKeys=[],settings=currentSeriesSettings(),options={}){
  const workspace = state.seriesWorkspace;
  if (!workspace?.id) return false;
  let saved = false;
  try {
    const data = await api(`/api/case-manager/series/${workspace.id}/columns`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({columns,deleted_keys:deletedKeys,settings})});
    saved = true;
    if (state.seriesWorkspace !== workspace) return false;
    workspace.profile.table_columns = data.items;
    workspace.profile.table_settings = data.settings || settings;
    if (!options.skipRender) renderSeriesWorkspace();
    return true;
  } catch(e) { if (state.seriesWorkspace === workspace) toast(e.message); return false; }
  finally { if (saved) scheduleCaseOfflineSnapshot(true,3000); }
}
async function saveSeriesColumnLabel(key,value){const column=currentSeriesColumns().find(item=>item.key===key);const label=String(value||'').trim();if(!column)return;if(!label){toast('列标题不能为空');renderSeriesWorkspace();return;}if(label===column.label)return;const next=currentSeriesColumns().map(item=>item.key===key?{...item,label}:item);if(await persistSeriesColumns(next))toast(`已更新列标题：${label}`);}
async function removeSeriesColumn(key){
  const column=currentSeriesColumns().find(column=>column.key===key);if(!column)return;
  state.seriesPendingDeleteColumnKeys=[key];
  showSeriesSide('删除主表列',column.label,`<p>${key.startsWith('custom_')?'该列内容会一并删除，可通过撤销恢复。':'案件原始数据会保留，只从主表移除此列。'}</p><p>主表至少保留一列显示。</p>`,'<button class="btn" onclick="closeSeriesSide()">取消</button><button class="btn danger" onclick="confirmDeleteSeriesColumns()">确认删除列</button>');
}
async function confirmDeleteSeriesColumns(){
  const keys=state.seriesPendingDeleteColumnKeys||[];if(!keys.length)return;
  try{
    await flushSeriesTableEditors();
    const result=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/table/delete`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({axis:'column',keys})});
    await reloadSeriesWorkspace();pushSeriesHistory({type:'paste_transaction',label:'删除主表列',token:result.undo_token});closeSeriesSide();toast('已删除列，可撤销恢复内容与格式');
  }catch(e){toast(e.message);}
}

function openSeriesColumnManager(){const columns=currentSeriesColumns(),visibleColumns=currentSeriesVisibleColumns(),settings=currentSeriesSettings();const rows=columns.map((column,index)=>`<div class="series-column-item ${column.hidden===true?'is-hidden':''}"><span>${index+1}</span><strong>${esc(column.label)}${column.hidden===true?' <span class="tag">已隐藏</span>':''}</strong><span class="tag">${esc(seriesColumnKindLabel(column))}</span><button class="btn series-column-visibility ${column.hidden===true?'primary':''}" type="button" aria-pressed="${column.hidden===true?'false':'true'}" onclick="toggleSeriesColumnVisibility('${esc(column.key)}')">${column.hidden===true?'显示':'隐藏'}</button>${column.source==='derived'?'<span></span>':`<button class="btn" onclick="toggleSeriesAmountColumn('${esc(column.key)}')">${column.semantic_type==='amount'?'取消金额汇总':'设为金额列'}</button>`}<button class="btn danger" onclick="removeSeriesColumn('${esc(column.key)}')">删除</button></div>`).join('');const freezeOptions=[`<option value="0" ${settings.freeze_columns===0?'selected':''}>不冻结数据列</option>`,...visibleColumns.map((column,index)=>`<option value="${index+1}" ${settings.freeze_columns===index+1?'selected':''}>冻结至：${esc(column.label)}</option>`)].join('');showSeriesSide('管理主表列',`选择列的显示状态；已显示 ${visibleColumns.length} 列，共 ${columns.length} 列。隐藏不会删除任何数据。`,`<div style="display:flex;justify-content:flex-end;margin-bottom:10px"><button class="btn" type="button" onclick="showAllSeriesColumns()" ${visibleColumns.length===columns.length?'disabled':''}>全部显示</button></div><div class="series-column-list">${rows||'<div class="empty">暂无列</div>'}</div><section class="series-detail-block"><h3>冻结行列</h3><div class="series-freeze-controls"><div><label>冻结到某一列</label><select class="input" id="seriesFreezeColumns">${freezeOptions}</select></div><div><label>冻结前几行子案</label><input class="input" id="seriesFreezeRows" type="number" min="0" max="20" value="${Number(settings.freeze_rows||0)}"></div></div><p class="series-paste-help">表头始终冻结；冻结列只计算当前显示的列，冻结行从第一条子案向下计算。</p></section><section class="series-detail-block"><h3>新增列</h3><div class="series-form-grid"><div class="full"><label>列名称</label><input class="input" id="seriesNewColumnLabel" placeholder="例如：房号、合同金额、经办律师"></div><div><label>关联案件字段</label><select class="input" id="seriesNewColumnBinding" onchange="syncSeriesNewColumnSource()"><option value="custom">自定义字段</option><option value="series_code">子案编号</option><option value="display_name">子案名称</option><option value="clients">委托人</option><option value="opponents">对方当事人</option><option value="case_type">案由</option><option value="case_no">案号</option><option value="court">法院/仲裁委</option><option value="current_stage">阶段</option><option value="other_differences">案件差异</option><option value="case_focus">侧重点</option><option value="memo">备忘</option></select></div><div><label>列类型</label><select class="input" id="seriesNewColumnType"><option value="text">普通文本</option><option value="amount">金额（纳入顶部汇总）</option></select></div><div><label>候选数据来源</label><select class="input" id="seriesNewColumnSource"><option value="custom">普通文本</option><option value="parties">全部当事人库</option><option value="clients">委托人库</option><option value="opponents">对方当事人库</option><option value="case_types">案由库</option><option value="stages">阶段库</option><option value="courts">法院/仲裁委库</option><option value="party_roles">诉讼地位库</option><option value="number_types">案号性质库</option></select></div><div><label>默认币种</label><select class="input" id="seriesNewColumnCurrency"><option value="CNY">人民币 CNY</option><option value="USD">美元 USD</option><option value="HKD">港币 HKD</option><option value="EUR">欧元 EUR</option></select></div></div></section>`,`<button class="btn" onclick="closeSeriesSide()">关闭</button><button class="btn" onclick="saveSeriesFreezeSettings()">保存冻结设置</button><button class="btn primary" onclick="addSeriesColumnFromPanel()">新增列</button>`);}
async function toggleSeriesColumnVisibility(key){const columns=currentSeriesColumns(),column=columns.find(item=>item.key===key);if(!column)return;const visibleCount=columns.filter(item=>item.hidden!==true).length;if(column.hidden!==true&&visibleCount<=1)return toast('主表至少保留一列显示');delete state.seriesColumnFilters[key];state.seriesSortRules=(state.seriesSortRules||[]).filter(rule=>rule.key!==key);if(state.seriesSortKey===key){state.seriesSortKey='';state.seriesSortDirection='asc';}const next=columns.map(item=>item.key===key?{...item,hidden:item.hidden!==true}:item);if(await persistSeriesColumns(next)){openSeriesColumnManager();toast(column.hidden===true?`已显示“${column.label}”列`:`已隐藏“${column.label}”列，数据仍完整保留`);}}
async function showAllSeriesColumns(){const columns=currentSeriesColumns();if(columns.every(column=>column.hidden!==true))return;const next=columns.map(column=>({...column,hidden:false}));if(await persistSeriesColumns(next)){openSeriesColumnManager();toast('已显示全部列');}}
function syncSeriesNewColumnSource(){const binding=$('seriesNewColumnBinding').value;const map={clients:'clients',opponents:'opponents',case_type:'case_types',current_stage:'stages',court:'courts'};if(map[binding])$('seriesNewColumnSource').value=map[binding];}
async function toggleSeriesAmountColumn(key){const lookupSources=['clients','opponents','parties','case_types','stages','courts','party_roles','number_types'];const next=currentSeriesColumns().map(column=>column.key===key?{...column,semantic_type:column.semantic_type==='amount'?'':'amount',field_type:column.semantic_type==='amount'?(lookupSources.includes(column.source)?'lookup':'text'):'amount',currency:column.currency||'CNY'}:column);if(await persistSeriesColumns(next)){openSeriesColumnManager();toast(next.find(item=>item.key===key)?.semantic_type==='amount'?'已纳入顶部金额汇总':'已取消金额汇总');}}
async function saveSeriesFreezeSettings(){const settings={freeze_columns:Number($('seriesFreezeColumns')?.value||0),freeze_rows:Number($('seriesFreezeRows')?.value||0)};if(await persistSeriesColumns(currentSeriesColumns(),[],settings)){closeSeriesSide();toast('冻结设置已保存');}}
async function addSeriesColumnFromPanel(){const label=$('seriesNewColumnLabel').value.trim();const binding=$('seriesNewColumnBinding').value;const source=$('seriesNewColumnSource').value;const semantic=$('seriesNewColumnType').value==='amount'?'amount':'';const currency=$('seriesNewColumnCurrency').value||'CNY';if(!label)return toast('请填写列名称');if(binding!=='custom'&&currentSeriesColumns().some(x=>x.key===binding))return toast('该案件字段已经显示在主表中');const key=binding==='custom'?`custom_${Date.now().toString(36)}`:binding;const fieldType=semantic==='amount'?'amount':(source==='custom'?'text':'lookup');const linkedSource={clients:'clients',opponents:'opponents',case_type:'case_types',current_stage:'stages',court:'courts'}[binding]||'builtin';const next=[...currentSeriesColumns(),{key,label,source:binding==='custom'?source:linkedSource,field_type:binding==='custom'?fieldType:(semantic==='amount'?'amount':(linkedSource==='builtin'?'text':'lookup')),semantic_type:semantic,currency,width:160}];if(await persistSeriesColumns(next)){closeSeriesSide();toast('新列已添加，可直接填写');}}
function toggleSeriesHiddenRowsView(){if(!state.seriesTableEditMode)return;state.seriesShowHiddenRows=!state.seriesShowHiddenRows;state.seriesSelectedChildIds.clear();renderSeriesChildTable();}
async function setSelectedSeriesRowsHidden(hidden){if(!requireOnlineAction())return;const ids=[...state.seriesSelectedChildIds].map(Number).filter(Boolean);if(!ids.length)return toast(hidden?'请先勾选需要隐藏的行':'请先勾选需要恢复显示的行');try{await api(`/api/case-manager/series/${state.seriesWorkspace.id}/children/bulk`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({child_ids:ids,operation:hidden?'hide':'unhide',payload:{}})});state.seriesSelectedChildIds.clear();await reloadSeriesWorkspace();await refreshAll();toast(hidden?`已隐藏 ${ids.length} 行，数据仍保留`:`已恢复显示 ${ids.length} 行`);}catch(e){toast(e.message);}}
function toggleSeriesChildSelection(id,checked){ if(checked)state.seriesSelectedChildIds.add(id);else state.seriesSelectedChildIds.delete(id); updateSeriesSelectionSummary(); }
function toggleAllSeriesChildren(checked){
  state.seriesSelectedChildIds.clear();
  for (const box of document.querySelectorAll('#seriesChildTableHost tbody .series-select-cell input')) {
    box.checked=checked;
    if (checked) state.seriesSelectedChildIds.add(Number(box.closest('tr').dataset.seriesChildId));
  }
  updateSeriesSelectionSummary();
}
function updateSeriesSelectionSummary(){
  const size = state.seriesSelectedChildIds.size;
  const all = document.querySelector('#seriesChildTableHost thead .series-select-cell input');
  if (all) {
    const count = Number(all.dataset.rowCount);
    all.checked = size>0 && size===count;
    all.indeterminate = size>0 && size<count;
    all.disabled = !count;
  }
  const summary = $('seriesSelectionSummary');
  if (summary) summary.textContent = size ? `已选择 ${size} 个子案` : '编辑模式';
  const deleteButton = $('seriesDeleteSelectedRows');
  if (deleteButton) deleteButton.disabled = !size;
  const hiddenButton = $('seriesHideSelectedRows');
  if (hiddenButton) hiddenButton.disabled = !size;
  const batchButton = $('seriesSelectionBatch');
  if (batchButton) batchButton.hidden = !size;
}
