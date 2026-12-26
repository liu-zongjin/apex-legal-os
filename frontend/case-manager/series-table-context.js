function closeSeriesTableContextMenu(){
  $('seriesTableContextMenu')?.classList.remove('show');state.seriesTableContext=null;
}
function selectSeriesAxis(event,axis,index){
  if(!state.seriesTableEditMode)return;
  event.preventDefault();event.stopPropagation();
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns);
  const anchor=state.seriesAxisAnchor;
  const first=event.shiftKey&&anchor?.axis===axis?anchor.index:index;
  if(!(event.metaKey||event.ctrlKey))state.seriesCellMultiSelection.clear();
  else seriesSelectedCellKeySet().forEach(key=>state.seriesCellMultiSelection.add(key));
  state.seriesCellSelection=null;
  const low=Math.min(first,index),high=Math.max(first,index);
  const keys=[];
  for(let row=0;row<items.length;row++)for(let col=0;col<columns.length;col++)if((axis==='row'?row:col)>=low&&(axis==='row'?row:col)<=high)keys.push(seriesMultiCellKey(row,col));
  const remove=(event.metaKey||event.ctrlKey)&&keys.every(key=>state.seriesCellMultiSelection.has(key));
  keys.forEach(key=>remove?state.seriesCellMultiSelection.delete(key):state.seriesCellMultiSelection.add(key));
  if(!event.shiftKey)state.seriesAxisAnchor={axis,index};
  if(axis==='row'){
    state.seriesSelectedChildIds.clear();
    items.forEach((item,row)=>{if(columns.every((_,col)=>state.seriesCellMultiSelection.has(seriesMultiCellKey(row,col))))state.seriesSelectedChildIds.add(Number(item.id));});
    document.querySelectorAll('#seriesChildTableHost tr[data-series-child-id] input[type="checkbox"]').forEach(box=>box.checked=state.seriesSelectedChildIds.has(Number(box.closest('tr').dataset.seriesChildId)));
  }
  applySeriesCellSelectionStyles();updateSeriesSelectionSummary();
}
function startSeriesAxisDrag(event,axis,index){
  if(!state.seriesTableEditMode||event.button!==0||event.altKey)return;
  event.preventDefault();event.stopPropagation();
  selectSeriesAxis(event,axis,index);
  const start=index, base=(event.metaKey||event.ctrlKey)?new Set(seriesSelectedCellKeySet()):new Set();
  let moved=false;
  const move=e=>{
    const target=document.elementFromPoint(e.clientX,e.clientY);
    const marker=axis==='row'?target?.closest('tr[data-series-child-id]'):target?.closest('th[data-series-column-index]');
    if(!marker)return;
    const next=Number(axis==='row'?marker.dataset.seriesRowIndex:marker.dataset.seriesColumnIndex);
    if(!Number.isInteger(next))return;
    if(next!==start)moved=true;
    if(!moved)return;
    e.preventDefault();window.getSelection()?.removeAllRanges();
    const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns),lo=Math.min(start,next),hi=Math.max(start,next);
    state.seriesCellSelection=null;state.seriesCellMultiSelection=new Set(base);
    for(let r=0;r<items.length;r++)for(let c=0;c<columns.length;c++)if((axis==='row'?r:c)>=lo&&(axis==='row'?r:c)<=hi)state.seriesCellMultiSelection.add(seriesMultiCellKey(r,c));
    state.seriesSelectedChildIds.clear();
    items.forEach((item,r)=>{if(columns.every((_,c)=>state.seriesCellMultiSelection.has(seriesMultiCellKey(r,c))))state.seriesSelectedChildIds.add(Number(item.id));});
    document.querySelectorAll('#seriesChildTableHost tr[data-series-child-id] input[type="checkbox"]').forEach(box=>box.checked=state.seriesSelectedChildIds.has(Number(box.closest('tr').dataset.seriesChildId)));
    applySeriesCellSelectionStyles();updateSeriesSelectionSummary();
  };
  const up=()=>{window.removeEventListener('mousemove',move);window.removeEventListener('mouseup',up);document.querySelector('#seriesChildTableHost .series-table-wrap')?.focus({preventScroll:true});};
  window.addEventListener('mousemove',move);window.addEventListener('mouseup',up,{once:true});
}
function selectSeriesRow(row){
  const columns=currentSeriesVisibleColumns();if(!columns.length)return;
  state.seriesCellMultiSelection.clear();
  state.seriesCellSelection={startRow:row,startColumn:0,endRow:row,endColumn:columns.length-1};applySeriesCellSelectionStyles();
}
function selectSeriesColumnIndex(column){
  const rows=seriesFilteredItems(currentSeriesVisibleColumns()).length;if(!rows)return;
  state.seriesCellMultiSelection.clear();
  state.seriesCellSelection={startRow:0,startColumn:column,endRow:rows-1,endColumn:column};applySeriesCellSelectionStyles();
}
function seriesExtractPhone(text){
  const match=String(text||'').match(/(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d{9}(?!\d)|(?<!\d)0\d{2,3}[-\s]?\d{7,8}(?!\d)/);
  return match?match[0].trim():'';
}
function seriesExtractEmail(text){
  const match=String(text||'').match(/[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}/);
  return match?match[0].trim():'';
}
function seriesContactNameForRow(item, columns){
  if(!item)return '';
  const cols = Array.isArray(columns) && columns.length ? columns : currentSeriesColumns();
  const nameColumns=cols.filter(column=>/姓名|联系人|负责人|名称/.test(String(column.label||'')));
  for(const column of nameColumns){
    const value=String(seriesCellValue(item,column.key)||'').trim();
    if(value&&!/[\d@]/.test(value))return value;
  }
  for(const key of ['display_name','clients','opponents']){
    const value=String(seriesCellValue(item,key)||'').trim();
    if(value&&!/[\d@]/.test(value))return value;
  }
  const party=Array.isArray(item.parties)?item.parties.find(entry=>String(entry?.name||'').trim()):null;
  if(party)return String(party.name).trim();
  return '';
}
function seriesContactNameFromCell(raw){
  const excluded=/公司|集团|事务所|法院|银行|合作社|委员会|中心|机构/;
  const lines=String(raw||'').split(/\r?\n/).map(line=>line.trim()).filter(Boolean);
  for(const line of lines){
    if(/电话|手机|邮箱|email|@/i.test(line))continue;
    const candidate=line.replace(/^(?:联系人|承办人|经办人|立案人|姓名|秘书)\s*[：:]\s*/,'').split(/[，,；;]/)[0].trim();
    if(candidate.length<2||excluded.test(candidate)||/[\d]/.test(candidate))continue;
    if(/[\u4e00-\u9fff]/.test(candidate))return candidate;
  }
  return '';
}
function seriesCellContactSyncHtml(context){
  if(context.scope!=='cell')return '';
  const columns=currentSeriesVisibleColumns();
  const items=seriesFilteredItems(columns);
  const item=items[context.row];
  const column=columns[context.column];
  if(!item||!column)return '';
  const raw=String(seriesCellValue(item,column.key)||'');
  const phone=seriesExtractPhone(raw),email=seriesExtractEmail(raw);
  if(!phone&&!email)return '';
  const name=seriesContactNameFromCell(raw)||seriesContactNameForRow(item)||phone||email;
  const caseNumber=String(seriesCellValue(item,'case_no')||item.case_no||'').split(/\r?\n/).map(value=>value.trim()).find(Boolean)||'';
  const contact={roleType:'联系人',name,phone,email,caseNumber,notes:`系列案「${String(state.seriesWorkspace?.title||'')}」${column.label||''}列`};
  const encoded=encodeURIComponent(JSON.stringify(contact));
  return `<button type="button" class="series-context-menu-item" onclick="closeSeriesTableContextMenu();syncContactToICloud(this,'${encoded}')">${contactSyncIcon()} 同步到 iCloud 通讯录</button>`;
}
function seriesContextMenuTitle(context){
  if(context.scope==='text')return '已选文字';
  if(context.scope==='row')return `第 ${context.row+1} 行`;
  if(context.scope==='column')return `${seriesColumnLetters(context.column)} 列`;
  return seriesCellAddress(context.row,context.column);
}
function openSeriesTableContextMenu(event,context){
  if(isOfflineReadonly())return;
  event.preventDefault();event.stopPropagation();
  state.seriesTableContext=context;
  const menu=$('seriesTableContextMenu');if(!menu)return;
  if(!state.seriesTableEditMode){
    // 非编辑模式：仅当单元格包含电话或邮箱时，提供“同步到 iCloud 通讯录”。
    const syncEntry=seriesCellContactSyncHtml(context);
    if(!syncEntry)return;
    menu.innerHTML=`<div class="series-context-menu-title">${esc(seriesContextMenuTitle(context))}</div><div class="series-context-menu-group">${syncEntry}</div>`;
    menu.classList.add('show');
    const width=226,height=menu.offsetHeight||276,left=Math.max(8,Math.min(event.clientX,window.innerWidth-width-8)),top=Math.max(8,Math.min(event.clientY,window.innerHeight-height-8));
    menu.style.left=`${left}px`;menu.style.top=`${top}px`;
    return;
  }
  const insertRows=context.scope!=='text'&&context.scope!=='column';
  const insertColumns=context.scope!=='text'&&context.scope!=='row';
  const formats=`<div class="series-context-menu-group"><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextTextFormat('bold')"><strong>B</strong> 加粗</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextTextFormat('highlight')"><strong>▇</strong> 文字高亮</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextTextFormat('color')"><strong style="color:#dc2626">A</strong> 标红</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextTextFormat('underline')"><strong><u>U</u></strong> 下划线</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextTextFormat('italic')"><strong><i>I</i></strong> 倾斜</button></div>`;
  const cellBackground=context.scope==='text'?'':`<div class="series-context-menu-group"><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextCellBackground('yellow')"><strong style="background:#fde68a">▇</strong> 高亮单元格</button></div>`;
  const alignments=context.scope==='text'?'':`<div class="series-context-menu-group"><div class="series-context-menu-label">水平对齐</div><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextAlign('left')"><strong>⯇</strong> 左对齐</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextAlign('center')"><strong>≡</strong> 居中</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextAlign('right')"><strong>⯈</strong> 右对齐</button></div>`;
  const verticalAlignments=context.scope==='text'?'':`<div class="series-context-menu-group"><div class="series-context-menu-label">垂直对齐</div><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextVerticalAlign('top')"><strong>↥</strong> 上对齐</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextVerticalAlign('center')"><strong>↕</strong> 居中</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextVerticalAlign('bottom')"><strong>↧</strong> 下对齐</button></div>`;
  const clipboardTools=context.scope==='text'?'':`<div class="series-context-menu-group"><button type="button" class="series-context-menu-item" onclick="seriesClipboardMenuAction('copy')">复制</button><button type="button" class="series-context-menu-item" onclick="seriesClipboardMenuAction('cut')">剪切</button><button type="button" class="series-context-menu-item" onclick="seriesClipboardMenuAction('paste')">粘贴</button><button type="button" class="series-context-menu-item" onclick="clearSeriesSelection('content')">清除内容</button><button type="button" class="series-context-menu-item" onclick="clearSeriesSelection('format')">清除格式</button><button type="button" class="series-context-menu-item" onclick="clearSeriesSelection('all')">清除内容和格式</button>${state.seriesTableClipboard?.axis==='row'||state.seriesTableClipboard?.axis==='column'?`<button type="button" class="series-context-menu-item" onclick="insertSeriesCopiedAxis('before')">在${state.seriesTableClipboard.axis==='row'?'上方':'左侧'}插入复制的${state.seriesTableClipboard.axis==='row'?'行':'列'}</button><button type="button" class="series-context-menu-item" onclick="insertSeriesCopiedAxis('after')">在${state.seriesTableClipboard.axis==='row'?'下方':'右侧'}插入复制的${state.seriesTableClipboard.axis==='row'?'行':'列'}</button>`:''}</div>`;
  menu.innerHTML=`<div class="series-context-menu-title">${esc(seriesContextMenuTitle(context))}</div>${clipboardTools}${insertRows?`<div class="series-context-menu-group"><button type="button" class="series-context-menu-item" onclick="insertSeriesContextRows('before')">在上方插入行</button><button type="button" class="series-context-menu-item" onclick="insertSeriesContextRows('after')">在下方插入行</button></div>`:''}${insertColumns?`<div class="series-context-menu-group"><button type="button" class="series-context-menu-item" onclick="insertSeriesContextColumns('before')">在左侧插入列</button><button type="button" class="series-context-menu-item" onclick="insertSeriesContextColumns('after')">在右侧插入列</button></div>`:''}${formats}${cellBackground}${alignments}${verticalAlignments}`;
  menu.classList.add('show');
  const width=226,height=menu.offsetHeight||276,left=Math.max(8,Math.min(event.clientX,window.innerWidth-width-8)),top=Math.max(8,Math.min(event.clientY,window.innerHeight-height-8));
  menu.style.left=`${left}px`;menu.style.top=`${top}px`;
}
function openSeriesCellContextMenu(event,row,column){
  const editor=event.target instanceof Element?event.target.closest('.series-cell-rich-input'):null;
  const offsets=editor?seriesEditorSelectionOffsets(editor):null;
  if(offsets){
    selectSeriesCellFromEditor(Number(editor.closest('td')?.dataset.seriesChildId||0),editor.closest('td')?.dataset.seriesColumnKey||'');
    return openSeriesTableContextMenu(event,{scope:'text',row,column,start:offsets.start,end:offsets.end});
  }
  const inside=seriesSelectedCellKeySet().has(seriesMultiCellKey(row,column));
  if(!inside){state.seriesCellMultiSelection.clear();state.seriesCellSelection={startRow:row,startColumn:column,endRow:row,endColumn:column};applySeriesCellSelectionStyles();}
  openSeriesTableContextMenu(event,{scope:'cell',row,column});
}
function openSeriesRowContextMenu(event,row){if(!currentSeriesVisibleColumns().every((_,col)=>seriesSelectedCellKeySet().has(seriesMultiCellKey(row,col))))selectSeriesRow(row);openSeriesTableContextMenu(event,{scope:'row',row,column:0});}
function openSeriesColumnContextMenu(event,column){if(!seriesFilteredItems(currentSeriesVisibleColumns()).every((_,row)=>seriesSelectedCellKeySet().has(seriesMultiCellKey(row,column))))selectSeriesColumnIndex(column);openSeriesTableContextMenu(event,{scope:'column',row:0,column});}
async function insertSeriesContextRows(side){
  const context=state.seriesTableContext;if(!context)return;
  const items=seriesFilteredItems(currentSeriesVisibleColumns()),position=Math.min(items.length,Math.max(0,context.row+(side==='after'?1:0)));
  try{
    const beforeOrder=seriesBaseItemsIgnoringColumn('').map(item=>Number(item.id));
    const data=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/children/insert`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({position,count:1})});
    await reloadSeriesWorkspace();const afterOrder=seriesBaseItemsIgnoringColumn('').map(item=>Number(item.id));
    pushSeriesHistory({type:'insert_rows',label:`在${side==='before'?'上方':'下方'}插入行`,ids:(data.items||[]).map(item=>Number(item.id)),beforeOrder,afterOrder});
    closeSeriesTableContextMenu();toast('已插入一行，可直接编辑');
  }catch(e){toast(e.message);}
}
async function insertSeriesContextColumns(side){
  const context=state.seriesTableContext;if(!context)return;
  const before=currentSeriesColumns().map(column=>({...column})),visible=currentSeriesVisibleColumns(),target=visible[context.column];
  const rawIndex=target?before.findIndex(column=>column.key===target.key):before.length,position=Math.max(0,Math.min(before.length,rawIndex+(side==='after'&&target?1:0))),stamp=Date.now().toString(36);
  const addition={key:`custom_${stamp}`,label:'新列',source:'custom',field_type:'text',semantic_type:'',currency:'CNY',width:160};
  const after=[...before.slice(0,position),addition,...before.slice(position)];
  if(await persistSeriesColumns(after,[],{...currentSeriesSettings()},{recordHistory:false})){
    pushSeriesHistory({type:'columns',label:`在${side==='before'?'左侧':'右侧'}插入列`,before,after,beforeSettings:{...currentSeriesSettings()},afterSettings:{...currentSeriesSettings()}});
    closeSeriesTableContextMenu();toast('已插入“新列”，可直接修改列名');
  }
}
async function applySeriesContextTextFormat(key){
  const context=state.seriesTableContext;if(!context)return;
  const models=context.scope==='text'
    ? seriesSelectedCellModels().filter(model=>model.row===context.row&&model.column===context.column)
    : seriesSelectedCellModels();
  const updates=models.map(model=>{
    const value=String(model.value??'');if(!value)return null;
    const start=context.scope==='text'?context.start:0,end=context.scope==='text'?context.end:value.length;
    const existing=model.item.cell_formats?.[model.columnDef.key]||{};
    return {model,before:cloneSeriesCellFormat(existing),format:{...toggleSeriesRichFormat(value,existing,start,end,key),...(existing.align?{align:existing.align}:{}),...(existing.vertical_align?{vertical_align:existing.vertical_align}:{}),...(existing.cell_background?{cell_background:existing.cell_background}:{})}};
  }).filter(Boolean);
  if(!updates.length){closeSeriesTableContextMenu();return toast('所选单元格没有可设置格式的文字');}
  try{
    await saveSeriesCellFormatBatch(updates.map(({model,before,format})=>({model,before,format})),{label:`设置${key==='highlight'?'文字高亮':key==='bold'?'加粗':key==='color'?'标红':key==='underline'?'下划线':'倾斜'}`});
    closeSeriesTableContextMenu();renderSeriesChildTable();
    const names={bold:'加粗',highlight:'文字高亮',color:'标红',underline:'下划线',italic:'倾斜'};toast(`已${names[key]||'设置格式'} ${updates.length} 个单元格；再次点击同一选项可取消`);
  }catch(e){toast(`设置格式失败：${e.message}`);}
}
async function applySeriesContextCellBackground(value='yellow'){
  const context=state.seriesTableContext;if(!context||context.scope==='text')return;
  const models=seriesSelectedCellModels();if(!models.length){closeSeriesTableContextMenu();return toast('请先选择需要高亮的单元格');}
  const allEnabled=models.every(model=>model.item.cell_formats?.[model.columnDef.key]?.cell_background===value);
  const updates=models.map(model=>{
    const existing=model.item.cell_formats?.[model.columnDef.key]||{};
    const format={...(existing.runs?.length?{runs:existing.runs}:{}),...(existing.align?{align:existing.align}:{}),...(existing.vertical_align?{vertical_align:existing.vertical_align}:{}),...(allEnabled?{}:{cell_background:value})};
    return {model,before:cloneSeriesCellFormat(existing),format};
  });
  try{
    await saveSeriesCellFormatBatch(updates,{label:`${allEnabled?'取消':'设置'}单元格高亮`});
    closeSeriesTableContextMenu();renderSeriesChildTable();
    toast(`${allEnabled?'已取消':'已设置'}单元格高亮 ${updates.length} 个单元格；再次点击可${allEnabled?'重新设置':'取消'}`);
  }catch(e){toast(`设置单元格底色失败：${e.message}`);}
}
async function applySeriesContextAlign(value){
  const context=state.seriesTableContext;if(!context||context.scope==='text')return;
  const models=seriesSelectedCellModels();if(!models.length){closeSeriesTableContextMenu();return;}
  // 对齐是幂等设置：已是该对齐的单元格保持原状，不做切换或清除。
  const updates=models.map(model=>{
    const existing=model.item.cell_formats?.[model.columnDef.key]||{};
    if(existing.align===value)return null;
    return {model,before:cloneSeriesCellFormat(existing),format:{...(existing.runs?.length?{runs:existing.runs}:{}),...(existing.vertical_align?{vertical_align:existing.vertical_align}:{}),...(existing.cell_background?{cell_background:existing.cell_background}:{}),align:value}};
  }).filter(Boolean);
  if(!updates.length){closeSeriesTableContextMenu();return toast('所选单元格已是该对齐方式，保持原状');}
  try{
    await saveSeriesCellFormatBatch(updates,{label:`设置${value==='left'?'左对齐':value==='center'?'居中':'右对齐'}`});
    closeSeriesTableContextMenu();renderSeriesChildTable();
    const names={left:'左对齐',center:'居中',right:'右对齐'};toast(`已设置${names[value]} ${updates.length} 个单元格`);
  }catch(e){toast(`设置对齐失败：${e.message}`);}
}
async function applySeriesContextVerticalAlign(value){
  const context=state.seriesTableContext;if(!context||context.scope==='text')return;
  const models=seriesSelectedCellModels();if(!models.length){closeSeriesTableContextMenu();return;}
  const updates=models.map(model=>{
    const existing=model.item.cell_formats?.[model.columnDef.key]||{};
    if(existing.vertical_align===value)return null;
    return {model,before:cloneSeriesCellFormat(existing),format:{...(existing.runs?.length?{runs:existing.runs}:{}),...(existing.align?{align:existing.align}:{}),...(existing.cell_background?{cell_background:existing.cell_background}:{}),vertical_align:value}};
  }).filter(Boolean);
  if(!updates.length){closeSeriesTableContextMenu();return toast('所选单元格已是该垂直对齐方式，保持原状');}
  try{
    await saveSeriesCellFormatBatch(updates,{label:`设置${value==='top'?'上对齐':value==='center'?'垂直居中':'下对齐'}`});
    closeSeriesTableContextMenu();renderSeriesChildTable();
    const names={top:'上对齐',center:'垂直居中',bottom:'下对齐'};toast(`已设置${names[value]} ${updates.length} 个单元格`);
  }catch(e){toast(`设置垂直对齐失败：${e.message}`);}
}
function chooseSeriesCellCause(button, childId, field) {
  const editor = button.parentElement.querySelector('[contenteditable]');
  if (!editor) return;
  window.ApexCausePicker?.choose(button, {
    value: seriesRichEditorValue(editor),
    items: caseCauseOptions,
    onChange(value) {
      if (!editor.isConnected || value === seriesRichEditorValue(editor)) return;
      editor.textContent = value;
      saveSeriesRichCell(editor, childId, field);
    }
  });
}
async function chooseSeriesCellStage(button, childId, field) {
  const editor = button.parentElement.querySelector('[contenteditable]');
  if (!editor) return;
  try {
    await ApexCaseStagePicker.open(button, {
      value: seriesRichEditorValue(editor), customValues: state.caseStages || [],
      onCustom: saveCustomCaseStage,
      onChange(value) {
        if (!editor.isConnected || value === seriesRichEditorValue(editor)) return;
        editor.textContent = value;
        saveSeriesRichCell(editor, childId, field);
      }
    });
  } catch (_) { toast('阶段目录暂不可用，请稍后重试'); }
}
async function chooseSeriesCellTribunal(button, childId, field) {
  const editor = button.parentElement.querySelector('[contenteditable]');
  if (!editor) return;
  await ApexTribunalPicker.open(button, {value:seriesRichEditorValue(editor), onChange(value) {
    if (!editor.isConnected || value === seriesRichEditorValue(editor)) return;
    editor.textContent = value;
    saveSeriesRichCell(editor, childId, field);
  }});
}
document.addEventListener('pointerdown',event=>{const menu=$('seriesTableContextMenu');if(menu?.classList.contains('show')&&!menu.contains(event.target))closeSeriesTableContextMenu();});
document.addEventListener('keydown',event=>{if(event.key==='Escape')closeSeriesTableContextMenu();});
