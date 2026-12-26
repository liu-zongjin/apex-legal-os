async function openSeriesToolsPanel(){
  if(!requireOnlineAction())return;
  try{await flushSeriesTableEditors();}catch(e){return toast(e.message);}
  state.seriesToolCells=seriesSelectedCellModels().map(model=>({childId:model.item.id,field:model.columnDef.key}));
  state.seriesFindIndex=-1;
  showSeriesSide('表格工具','默认只操作打开工具时选中的区域；查找可扩大到当前可见表格。',`
    <div class="series-tools-panel"><section class="series-detail-block"><h3>查找与替换</h3>
    <label><input id="seriesFindSelectionOnly" type="checkbox" ${state.seriesToolCells.length?'checked':''}> 仅在选区内查找</label>
    <input class="input" id="seriesFindText" placeholder="查找内容（按原文匹配）">
    <input class="input" id="seriesReplaceText" placeholder="替换为（可留空）">
    <label><input id="seriesFindCase" type="checkbox"> 区分大小写</label>
    <div class="series-context-menu-group"><button class="btn" onclick="findSeriesText(-1)">上一处</button><button class="btn" onclick="findSeriesText(1)">下一处</button><button class="btn" onclick="replaceSeriesText(false)">替换当前</button><button class="btn" onclick="replaceSeriesText(true)">替换全部</button></div>
    <p id="seriesFindFeedback" role="status"></p></section>
    <section class="series-detail-block"><h3>选择性粘贴</h3><p>使用最近一次在本表复制的内容；格式粘贴不改变文字。</p>
    <button class="btn" onclick="pasteSeriesSpecial('values')">仅粘贴值</button><button class="btn" onclick="pasteSeriesSpecial('formats')">仅粘贴格式</button><button class="btn" onclick="pasteSeriesSpecial('skip')">跳过空白</button><button class="btn" onclick="pasteSeriesSpecial('transpose')">转置粘贴</button></section>
    <section class="series-detail-block"><h3>赋值与填充</h3>
    <input class="input" id="seriesFillValue" placeholder="统一填入的文字（可留空）">
    <label><input id="seriesFillOverwrite" type="checkbox"> 允许覆盖已有内容</label>
    <div><button class="btn" onclick="fillSeriesCells('value')">统一赋值</button><button class="btn" onclick="fillSeriesCells('down')">向下复制</button><button class="btn" onclick="fillSeriesCells('right')">向右复制</button></div>
    <div><input class="input" id="seriesSequenceStart" placeholder="起始序号或 YYYY-MM-DD" value="1"><input class="input" id="seriesSequenceStep" type="number" value="1" aria-label="递增步长"><button class="btn" onclick="fillSeriesCells('sequence')">按行递增</button></div></section></div>`,
    '<button class="btn" onclick="closeSeriesSide()">关闭</button>');
}
function seriesToolModels(){
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns),selected=new Set((state.seriesToolCells||[]).map(cell=>`${cell.childId}:${cell.field}`)),models=[];
  for(let row=0;row<items.length;row++)for(let column=0;column<columns.length;column++){
    const item=items[row],columnDef=columns[column];if(selected.has(`${item.id}:${columnDef.key}`))models.push({item,columnDef,row,column,value:String(seriesCellValue(item,columnDef.key)??'')});
  }
  return models;
}
function seriesFindMatches(){
  const query=$('seriesFindText')?.value||'';if(!query)return [];
  const escaped=query.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),pattern=new RegExp(escaped,$('seriesFindCase')?.checked?'g':'gi');
  let models=seriesToolModels();
  if(!$('seriesFindSelectionOnly')?.checked){const columns=currentSeriesVisibleColumns();models=seriesFilteredItems(columns).flatMap((item,row)=>columns.map((columnDef,column)=>({item,columnDef,row,column,value:String(seriesCellValue(item,columnDef.key)??'')})));}
  const matches=[];
  for(const model of models)for(const match of model.value.matchAll(pattern)){
    if(matches.length>=10000){toast('匹配超过 10000 处，请缩小查找范围');return matches;}
    matches.push({...model,matchStart:match.index,matchEnd:match.index+match[0].length,matchText:match[0]});
  }
  return matches;
}

function findSeriesText(direction){
  const matches=seriesFindMatches(),feedback=$('seriesFindFeedback');if(!matches.length){if(feedback)feedback.textContent='没有匹配内容';return;}
  const previous=(state.seriesFindIndex??-1)<0?(direction<0?0:-1):state.seriesFindIndex;
  state.seriesFindIndex=(previous+direction+matches.length)%matches.length;
  const model=matches[state.seriesFindIndex];state.seriesCellMultiSelection.clear();state.seriesCellSelection={startRow:model.row,endRow:model.row,startColumn:model.column,endColumn:model.column};applySeriesCellSelectionStyles();
  document.querySelector(`#seriesChildTableHost td[data-series-row-index="${model.row}"][data-series-column-index="${model.column}"]`)?.scrollIntoView({block:'nearest',inline:'nearest'});
  if(feedback)feedback.textContent=`第 ${state.seriesFindIndex+1} / ${matches.length} 处 · ${seriesCellAddress(model.row,model.column)}`;
}
async function replaceSeriesText(all){
  const workspace=state.seriesWorkspace,matches=seriesFindMatches(),query=$('seriesFindText')?.value||'',replacement=$('seriesReplaceText')?.value||'';
  if(!query||!matches.length)return toast('没有可替换的匹配内容');
  const index=Math.max(0,state.seriesFindIndex??0)%matches.length,chosen=(all?matches:[matches[index]]).filter(model=>seriesCellEditable(model.columnDef)&&model.matchText!==replacement),groups=new Map();
  for(const model of chosen){const key=`${model.item.id}:${model.columnDef.key}`;if(!groups.has(key))groups.set(key,{model,edits:[]});groups.get(key).edits.push({start:model.matchStart,end:model.matchEnd,text:replacement});}
  const updates=[];
  for(const {model,edits} of groups.values()){
    if(edits.length>1000)return toast('同一单元格匹配超过 1000 处，请缩小范围后分批替换');
    let value=model.value;for(const edit of edits.slice().sort((a,b)=>b.start-a.start))value=value.slice(0,edit.start)+edit.text+value.slice(edit.end);
    updates.push({childId:model.item.id,field:model.columnDef.key,value,edits});
  }
  if(!updates.length)return toast('匹配项只读或内容相同，无需修改');
  if(state.seriesWorkspace!==workspace)return;
  try{await saveSeriesCellBatch(updates,{label:all?'替换全部匹配内容':'替换当前匹配内容'});state.seriesFindIndex=all?-1:index-1;const feedback=$('seriesFindFeedback');if(feedback)feedback.textContent=`已替换 ${chosen.length} 处，可撤销`;}catch(e){toast(e.message);}
}

function seriesSequenceValue(start,step,index){
  if(/^\d{4}-\d{2}-\d{2}$/.test(start)){
    const date=new Date(start+'T00:00:00Z');if(!Number.isFinite(date.getTime())||date.toISOString().slice(0,10)!==start)throw new Error('起始日期无效');
    if(!Number.isInteger(step))throw new Error('日期步长必须是整数天');date.setUTCDate(date.getUTCDate()+step*index);const result=date.toISOString().slice(0,10);if(!/^\d{4}-\d{2}-\d{2}$/.test(result))throw new Error('日期序列超出支持范围');return result;
  }
  if(!/^-?\d+$/.test(start)||!Number.isSafeInteger(step))throw new Error('序号起点和步长应为整数，或使用 YYYY-MM-DD 日期');
  const result=BigInt(start)+BigInt(step)*BigInt(index),width=start.startsWith('0')?start.length:0;
  return String(result).padStart(width,'0');
}
async function fillSeriesCells(mode){
  const models=seriesToolModels(),overwrite=$('seriesFillOverwrite')?.checked,updates=[];
  if(!models.length)return toast('请先选择区域，再打开表格工具');
  const rows=[...new Set(models.map(model=>model.row))].sort((a,b)=>a-b),columns=[...new Set(models.map(model=>model.column))].sort((a,b)=>a-b);
  try{
    const start=$('seriesSequenceStart')?.value||'1',step=Number($('seriesSequenceStep')?.value||1);
    for(const model of models){
      if(!seriesCellEditable(model.columnDef)||(!overwrite&&model.value.trim()))continue;
      let value=$('seriesFillValue')?.value||'';
      if(mode==='down')value=models.find(source=>source.column===model.column&&source.row===rows[0])?.value??'';
      if(mode==='right')value=models.find(source=>source.row===model.row&&source.column===columns[0])?.value??'';
      if(mode==='sequence')value=seriesSequenceValue(start,step,rows.indexOf(model.row));
      updates.push({childId:model.item.id,field:model.columnDef.key,value});
    }
    await saveSeriesCellBatch(updates,{label:'批量赋值或填充'});
  }catch(e){toast(e.message);}
}
async function pasteSeriesSpecial(mode){
  const copied=state.seriesTableClipboard,models=seriesToolModels();
  if(!copied||!models.length)return toast('请先复制内容，并选择目标区域后打开表格工具');
  if(state.seriesCut)return toast('剪切移动请使用普通粘贴');
  let matrix=copied.matrix.map(row=>row.slice()),formats=copied.formats||matrix.map(row=>row.map(()=>({})));
  if(mode==='transpose'){const width=Math.max(...matrix.map(row=>row.length));matrix=Array.from({length:width},(_,column)=>matrix.map(row=>row[column]??''));formats=Array.from({length:width},(_,column)=>formats.map(row=>row[column]||{}));}
  const rowStart=Math.min(...models.map(model=>model.row)),colStart=Math.min(...models.map(model=>model.column)),columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns);
  if(rowStart+matrix.length>items.length||colStart+Math.max(...matrix.map(row=>row.length))>columns.length)return toast('目标空间不足，请先插入足够的行列');
  const height=matrix.length,width=Math.max(...matrix.map(row=>row.length));
  if(models.length>1){
    const selected=new Set(models.map(model=>`${model.row}:${model.column}`));
    if(models.length!==height*width||matrix.some((row,r)=>row.some((_,c)=>!selected.has(`${rowStart+r}:${colStart+c}`))))return toast('复制区域与目标选区形状不一致，请选择一个起始单元格或同样大小的矩形区域');
  }
  const updates=[],formatUpdates=[];
  for(let row=0;row<matrix.length;row++)for(let col=0;col<matrix[row].length;col++){
    const item=items[rowStart+row],column=columns[colStart+col];
    if(!seriesCellEditable(column))return toast('目标包含只读字段，请调整粘贴范围');
    if(mode==='skip'&&!String(matrix[row][col]).trim())continue;
    if(mode==='formats')formatUpdates.push({childId:item.id,field:column.key,before:item.cell_formats?.[column.key]||{},format:cloneSeriesCellFormat(formats[row]?.[col])});
    else updates.push({childId:item.id,field:column.key,value:String(matrix[row][col])});
  }
  try{if(mode==='formats'){await saveSeriesCellFormatBatch(formatUpdates,{label:'仅粘贴格式'});renderSeriesChildTable();}else await saveSeriesCellBatch(updates,{label:'选择性粘贴'});}catch(e){toast(e.message);}
}

function seriesIcon(name) {
  const paths = {
    overview:'M4 4h6v7H4zM14 4h6v4h-6zM4 15h6v5H4zM14 12h6v8h-6z',
    children:'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM3 9h18M3 14.5h18M10 9v11',
    public:'M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9Zm0 0v6h6M8 12h8M8 16h6',
    back:'m14.5 5-7 7 7 7', down:'m6 9 6 6 6-6', next:'m9 5 7 7-7 7',
    edit:'m15 5 4 4M4 20l4.6-1.1L20 7.5a2.8 2.8 0 0 0-4-4L4.9 15Z',
    done:'m4 12 5 5L20 6', add:'M12 5v14M5 12h14',
    upload:'M12 16V3m-5 5 5-5 5 5M4 14v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4',
    shield:'m12 3 8 3v5c0 5-3 8-8 10-5-2-8-5-8-10V6l8-3Zm-3 9 2 2 4-4',
    agenda:'M7 3v4m10-4v4M3 10h18M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM7 14h2m3 0h2m-7 3h2',
    overdue:'M12 7v5l3 2m6-2a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z',
    upcoming:'M4 4h16v16H4zM8 2v4m8-4v4M4 9h16M8.5 14l2.5 2.5 4.5-5',
    needs_review:'M3 10a7 7 0 1 1 14 0 7 7 0 0 1-14 0m12 5 6 6M10 7v3m0 3h.01',
    summary:'M12 3a9 9 0 1 0 9 9h-9V3Zm4 0v5h5a8 8 0 0 0-5-5Z',
    ai:'M10 4c1 6 2 8 8 9-6 1-7 2-8 8-1-6-2-7-8-8 6-1 7-3 8-9Zm8-2v6m-3-3h6',
    search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
    undo:'M9 5 3 11l6 6M3 11h11a6 6 0 0 1 6 6v2',
    redo:'m15 5 6 6-6 6m6-6H10a6 6 0 0 0-6 6v2',
    trash:'M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15m-8 4v7m4-7v7',
    filter:'M4 6h16M7 12h10m-7 6h4',
  };
  return `<svg class="series-icon" width="16" height="16" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
}

function seriesWorkspaceMainToolsHtml(stats={}) {
  if(state.seriesWorkspaceTab!=='children')return '';
  const hiddenCount=(state.seriesWorkspace?.children||[]).filter(item=>item.source_status!=='deleted'&&Number(item.series_row_hidden||0)===1).length;
  const editing=!isOfflineReadonly()&&state.seriesTableEditMode;
  if(!editing&&['insert','view'].includes(state.seriesRibbonTab))state.seriesRibbonTab='start';
  const active=state.seriesRibbonTab||'start';
  const gapLabel = state.seriesGapFilter && SERIES_DATA_GAP_LABELS[state.seriesGapFilter];
  const gapBanner = gapLabel ? `<div class="series-gap-banner"><strong>${gapLabel}</strong><button type="button" class="btn" id="seriesGapClear" onclick="clearSeriesDataGap()">恢复原筛选</button></div>` : '';
  const editToggle = isOfflineReadonly() ? '' : `<button class="series-workspace-edit-toggle ${editing?'active':''}" type="button" onclick="toggleSeriesTableEditMode()">${seriesIcon(editing?'done':'edit')}${editing?'完成编辑':'编辑主表'}</button>`;
  const search = `<label class="series-search">${seriesIcon('search')}<input class="input series-main-search" aria-label="搜索表格内容" placeholder="搜索表格内容" value="${esc(state.seriesChildQuery)}" oninput="filterSeriesChildren(this)"></label>`;
  const stages = ['', ...Object.keys(stats.stage_distribution||{})].map(stage =>
    `<button class="btn" type="button" data-series-stage="${esc(stage)}" aria-pressed="${stage===(state.seriesStageFilter||'')}" onclick="filterSeriesChildren(this)">${esc(stage||'全部阶段')}</button>`
  ).join('');
  return `${gapBanner}<div class="series-grid-tools-head">
    ${seriesWorkspaceRibbonTabsHtml()}
    <div class="series-ribbon" aria-label="主表工具栏">
    ${editing?'':search}
    <div class="series-ribbon-group" data-ribbon-panel="start" ${active==='start'?'':'hidden'}><div>${editing?`<button class="btn" id="seriesUndoButton" title="撤销" aria-label="撤销" onclick="undoSeriesEdit()" ${state.seriesUndoStack.length?'':'disabled'}>${seriesIcon('undo')}</button><button class="btn" id="seriesRedoButton" title="重做" aria-label="重做" onclick="redoSeriesEdit()" ${state.seriesRedoStack.length?'':'disabled'}>${seriesIcon('redo')}</button><button class="btn" onclick="seriesClipboardMenuAction('copy')">复制</button><button class="btn" onclick="seriesClipboardMenuAction('cut')">剪切</button><button class="btn" onclick="seriesClipboardMenuAction('paste')">粘贴</button>${seriesSheetBarHtml()}`:'<span class="series-ribbon-label" id="seriesBrowseCount"></span>'}</div></div>
    ${editing?`<div class="series-ribbon-group" data-ribbon-panel="insert" ${active==='insert'?'':'hidden'}><span class="series-ribbon-label">行和列</span><div><button class="btn" onclick="openSeriesInsertRowsPanel()">插入行</button><button class="btn" onclick="openSeriesInsertColumnsPanel()">插入列</button><button class="btn" onclick="openSeriesColumnManager()">管理列</button><button class="btn danger" id="seriesDeleteSelectedRows" onclick="deleteSelectedSeriesRows()" ${state.seriesSelectedChildIds.size?'':'disabled'}>删除所选行</button></div></div>`:''}
    <div class="series-ribbon-group" data-ribbon-panel="data" ${active==='data'?'':'hidden'}><div>${editing?search:''}<button class="btn" onclick="clearSeriesTableFilters()">清除筛选和排序</button>${editing?'<button class="btn" onclick="openSeriesToolsPanel()">查找与填充</button>':''}<div class="series-stages" role="group" aria-label="按阶段筛选">${stages}</div></div></div>
    ${editing?`<div class="series-ribbon-group" data-ribbon-panel="view" ${active==='view'?'':'hidden'}><span class="series-ribbon-label">视图</span><div><button class="btn" onclick="openSeriesAdvancedPanel()">视图与列设置</button><button class="btn" id="seriesHiddenRowsToggle" onclick="toggleSeriesHiddenRowsView()">${state.seriesShowHiddenRows?'收起隐藏行':'显示隐藏行'}${hiddenCount?`（${hiddenCount}）`:''}</button><button class="btn" id="seriesHideSelectedRows" onclick="setSelectedSeriesRowsHidden(${state.seriesShowHiddenRows?'false':'true'})" ${state.seriesSelectedChildIds.size?'':'disabled'}>${state.seriesShowHiddenRows?'恢复所选行':'隐藏所选行'}</button></div></div>`:''}
    </div>
    <div class="series-grid-tools-actions">${seriesIntakeButtonHtml()}${editToggle}</div>
  </div>`;
}
async function filterSeriesChildren(control) {
  const search=control.matches('input');
  // A pending blur save can reject the redraw. Keep the controls and displayed rows in sync.
  if (seriesPendingCellSaves.size) await Promise.all([...seriesPendingCellSaves]);
  if (!control.isConnected) return;
  if (document.querySelector('#seriesChildTableHost .series-cell-rich-input[data-series-dirty]')) {
    if (search) control.value=state.seriesChildQuery;
    return toast('请先保存单元格，或按 Esc 放弃修改');
  }
  if (search) state.seriesChildQuery=control.value;
  else {
    state.seriesStageFilter=control.dataset.seriesStage;
    for (const item of control.parentElement.children) item.setAttribute('aria-pressed',String(item===control));
  }
  renderSeriesChildTable();
}
function seriesIntakeButtonHtml() {
  return isOfflineReadonly() ? '' : `<button type="button" class="series-intake-entry" aria-controls="seriesSide" title="用 AI 识别案件材料，也可粘贴正文或上传单份文件" onclick="openSeriesIntake()">${seriesIcon('ai')}AI 快捷收案</button>`;
}
function seriesWorkspaceRibbonTabsHtml() {
  if(state.seriesWorkspaceTab!=='children')return '';
  const editing=!isOfflineReadonly()&&state.seriesTableEditMode;
  const active=state.seriesRibbonTab||'start';
  const tabs=editing?[['start','开始'],['insert','插入'],['data','数据'],['view','视图']]:[['start','浏览'],['data','数据']];
  return `<div class="series-ribbon-tabs" role="tablist" aria-label="表格工具分类" data-active="${active}">${tabs.map(([key,label])=>`<button type="button" role="tab" data-ribbon-tab="${key}" aria-selected="${active===key}" class="${active===key?'active':''}" onclick="setSeriesRibbonTab('${key}')">${label}</button>`).join('')}</div>`;
}
function setSeriesRibbonTab(tab){
  if(!['start','insert','data','view'].includes(tab))return;
  state.seriesRibbonTab=tab;
  const tabs=document.querySelector('.series-ribbon-tabs');if(tabs)tabs.dataset.active=tab;
  document.querySelectorAll('[data-ribbon-panel]').forEach(panel=>panel.hidden=panel.dataset.ribbonPanel!==tab);
  document.querySelectorAll('[data-ribbon-tab]').forEach(button=>{const active=button.dataset.ribbonTab===tab;button.classList.toggle('active',active);button.setAttribute('aria-selected',String(active));});
}
