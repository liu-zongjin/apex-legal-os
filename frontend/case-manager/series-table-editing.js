
function cloneSeriesCellFormat(format={}){
  const cloned={};
  if(Array.isArray(format?.runs)&&format.runs.length)cloned.runs=format.runs.map(run=>({...run}));
  if(format?.align)cloned.align=format.align;
  if(format?.vertical_align)cloned.vertical_align=format.vertical_align;
  if(format?.cell_background)cloned.cell_background=format.cell_background;
  return cloned;
}
function seriesCellFormatHasContent(format={}){return Boolean(format?.runs?.length||format?.align||format?.vertical_align||format?.cell_background);}
function saveSeriesCellFormatBatch(...args){
  const pending=persistSeriesCellFormatBatch(...args);
  seriesPendingCellSaves.add(pending);
  pending.then(()=>seriesPendingCellSaves.delete(pending),()=>seriesPendingCellSaves.delete(pending));
  return pending;
}
async function persistSeriesCellFormatBatch(updates,{label='设置单元格格式',recordHistory=true}={}){
  if(!updates.length)return;
  const workspace=state.seriesWorkspace;
  if(!workspace?.id)return;
  const normalized=updates.map(update=>({childId:Number(update.childId??update.model?.item?.id),field:String(update.field??update.model?.columnDef?.key??''),before:cloneSeriesCellFormat(update.before),format:cloneSeriesCellFormat(update.format)})).filter(update=>update.childId&&update.field);
  if(!normalized.length)return;
  await api(`/api/case-manager/series/${workspace.id}/cells/batch`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({updates:normalized.map(({childId,field,format,before})=>({childId,field,format,expectedFormat:before}))})});
  scheduleCaseOfflineSnapshot(true,3000);
  if(state.seriesWorkspace!==workspace)return;
  const itemsById = new Map((workspace.children || []).map(item => [Number(item.id), item]));
  normalized.forEach(update=>{
    const item = itemsById.get(update.childId);
    if (!item) return;
    item.cell_formats={...(item.cell_formats||{})};
    if(seriesCellFormatHasContent(update.format))item.cell_formats[update.field]=update.format;else delete item.cell_formats[update.field];
  });
  if(recordHistory)pushSeriesHistory({type:'cell_formats',label,before:normalized.map(update=>({childId:update.childId,field:update.field,format:update.before})),after:normalized.map(update=>({childId:update.childId,field:update.field,format:update.format}))});
}
function saveSeriesCellBatch(...args){
  const pending=persistSeriesCellBatch(...args);
  seriesPendingCellSaves.add(pending);
  pending.then(()=>seriesPendingCellSaves.delete(pending),()=>seriesPendingCellSaves.delete(pending));
  return pending;
}
async function persistSeriesCellBatch(updates,{label='编辑单元格',recordHistory=true}={}) {
  if(!updates.length)return toast('所选区域没有可编辑的单元格');
  const workspace=state.seriesWorkspace;
  if(!workspace?.id)return;
  const unique=new Map();
  updates.forEach(update=>unique.set(`${Number(update.childId)}::${update.field}`,{...update,childId:Number(update.childId),value:String(update.value??'')}));
  const itemsById = new Map((workspace.children || []).map(item => [Number(item.id), item]));
  const effective = [];
  const effectiveBefore = [];
  for (const update of unique.values()) {
    const item = itemsById.get(update.childId);
    const value = String(item ? seriesCellValue(item, update.field) ?? '' : '');
    const format = cloneSeriesCellFormat(item?.cell_formats?.[update.field]);
    if (update.value === value && (!('format' in update) || JSON.stringify(update.format) === JSON.stringify(format))) continue;
    effectiveBefore.push({...update, value, format});
    effective.push({...update, expectedValue: value, expectedFormat: format});
  }
  if (!effective.length) return toast('没有需要写入的变化');
  try{
    await api(`/api/case-manager/series/${workspace.id}/cells/batch`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({updates:effective})});
    scheduleCaseOfflineSnapshot(true,3000);
    if(state.seriesWorkspace!==workspace)return;
    const refreshed=await reloadSeriesWorkspace();
    if(refreshed===false||state.seriesWorkspace?.id!==workspace.id)return;
    if (recordHistory) {
      const savedItems = new Map((state.seriesWorkspace.children || []).map(item => [Number(item.id), item]));
      const after = effective.map(({expectedValue, expectedFormat, ...update}) => ({
        ...update, format: cloneSeriesCellFormat(savedItems.get(update.childId)?.cell_formats?.[update.field]),
      }));
      pushSeriesHistory({type:'cells',label,before:effectiveBefore,after});
    }
    toast(`已更新 ${effective.length} 个单元格${recordHistory?'，可撤销':''}`);
  }catch(e){if(state.seriesWorkspace===workspace)toast(e.message);throw e;}
}
async function applySeriesFormulaBar() {
  const models=seriesSelectedCellModels();if(!models.length)return toast('请先拖动选择要编辑的单元格');
  const input=$('seriesFormulaInput'),source=input?.value??'';if(!String(source).trim())return toast('请输入要填入的内容或公式');
  try{
    const value=String(source).trim().startsWith('=')?evaluateSeriesFormula(source):source;
    const editable=models.filter(model=>seriesCellEditable(model.columnDef));
    const blank=editable.filter(model=>!String(model.value??'').trim());
    const skipped=editable.length-blank.length;
    if(!blank.length)return toast('所选区域没有空白单元格；为防止覆盖，未作修改');
    await saveSeriesCellBatch(blank.map(model=>({childId:Number(model.item.id),field:model.columnDef.key,value})),{label:'填入空白单元格'});
    if(skipped)toast(`已跳过 ${skipped} 个原有数据单元格，可撤销本次填入`);
  }catch(e){toast(e.message);}
}
async function fillSeriesSelectionDown() {
  const bounds=seriesSelectionBounds();if(!bounds||bounds.rowStart===bounds.rowEnd)return toast('请至少选择两行单元格');
  const models=seriesSelectedCellModels(),updates=[];
  for(let column=bounds.columnStart;column<=bounds.columnEnd;column++){
    const source=models.find(model=>model.row===bounds.rowStart&&model.column===column);if(!source)continue;
    models.filter(model=>model.column===column&&model.row>bounds.rowStart&&seriesCellEditable(model.columnDef)&&!String(model.value??'').trim()).forEach(model=>updates.push({childId:Number(model.item.id),field:model.columnDef.key,value:source.value}));
  }
  if(!updates.length)return toast('下方没有空白单元格；原有数据未被覆盖');
  await saveSeriesCellBatch(updates,{label:'向下填充空白单元格'});
}
async function applySeriesRowOrder(ids,{recordHistory=true,before=null}={}){
  const next=ids.map(Number);
  const previous=before||seriesBaseItemsIgnoringColumn('').map(item=>Number(item.id));
  await api(`/api/case-manager/series/${state.seriesWorkspace.id}/children/order`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({child_ids:next})});
  await reloadSeriesWorkspace();
  if(recordHistory)pushSeriesHistory({type:'row_order',label:'调整行顺序',before:previous,after:next});
}
async function applySeriesHistory(entry,direction){
  const target=direction==='undo'?'before':'after';
  if(entry.type==='paste_transaction'){
    await api(`/api/case-manager/series/${state.seriesWorkspace.id}/table/paste-replay`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:entry.token,direction})});
    await reloadSeriesWorkspace();
  }
  else if(entry.type==='cells'){
    const expected=entry[direction==='undo'?'after':'before'];
    for(const cell of expected){const item=state.seriesWorkspace.children.find(item=>Number(item.id)===Number(cell.childId));if(!item||String(seriesCellValue(item,cell.field)??'')!==String(cell.value??''))throw new Error('单元格内容已变化，无法撤销或重做，请先核对');}
    await saveSeriesCellBatch(entry[target],{label:entry.label,recordHistory:false});
  }
  else if(entry.type==='cell_formats'){await saveSeriesCellFormatBatch(entry[target],{label:entry.label,recordHistory:false});renderSeriesChildTable();}
  else if(entry.type==='row_order')await applySeriesRowOrder(entry[target],{recordHistory:false});
  else if(entry.type==='columns'){if(!await persistSeriesColumns(entry[target],[],entry[`${target}Settings`]||currentSeriesSettings(),{recordHistory:false}))throw new Error('设置保存失败');if(entry[`${target}View`]){state.seriesSortKey='';state.seriesSortRules=entry[`${target}View`].sorts;state.seriesColumnFilters=entry[`${target}View`].filters;renderSeriesChildTable();}}
  else if(entry.type==='insert_rows'){
    const operation=direction==='undo'?'delete':'restore';
    await api(`/api/case-manager/series/${state.seriesWorkspace.id}/children/bulk`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({child_ids:entry.ids,operation,payload:{}})});
    if(direction==='redo')await applySeriesRowOrder(entry.afterOrder,{recordHistory:false});
    else await reloadSeriesWorkspace();
  }
}
async function undoSeriesEdit(){
  if(state.seriesHistoryBusy||!state.seriesUndoStack.length)return;
  const entry=state.seriesUndoStack.pop();state.seriesHistoryBusy=true;updateSeriesHistoryButtons();
  try{await applySeriesHistory(entry,'undo');state.seriesRedoStack.push(entry);toast(`已撤销：${entry.label}`);}
  catch(e){state.seriesUndoStack.push(entry);toast(`撤销失败：${e.message}`);}
  finally{state.seriesHistoryBusy=false;updateSeriesHistoryButtons();}
}
async function redoSeriesEdit(){
  if(state.seriesHistoryBusy||!state.seriesRedoStack.length)return;
  const entry=state.seriesRedoStack.pop();state.seriesHistoryBusy=true;updateSeriesHistoryButtons();
  try{await applySeriesHistory(entry,'redo');state.seriesUndoStack.push(entry);toast(`已重做：${entry.label}`);}
  catch(e){state.seriesRedoStack.push(entry);toast(`重做失败：${e.message}`);}
  finally{state.seriesHistoryBusy=false;updateSeriesHistoryButtons();}
}
function seriesSelectionInsertPosition(axis){
  const bounds=seriesSelectionBounds();
  if(axis==='row'){
    const items=seriesFilteredItems(currentSeriesVisibleColumns());
    return bounds&&items[bounds.rowStart]?{index:bounds.rowStart,label:`第 ${bounds.rowStart+1} 行（${seriesCellValue(items[bounds.rowStart],currentSeriesVisibleColumns()[0]?.key)||'当前行'}）`}:{index:items.length,label:'表格末尾'};
  }
  const columns=currentSeriesVisibleColumns();
  return bounds&&columns[bounds.columnStart]?{index:bounds.columnStart,label:`“${columns[bounds.columnStart].label}”列`}:{index:columns.length,label:'最右侧'};
}
function openSeriesInsertRowsPanel(){
  if(!requireOnlineAction())return;
  const reference=seriesSelectionInsertPosition('row');
  showSeriesSide('插入行',`当前参照位置：${reference.label}`,`<section class="series-detail-block"><h3>插入位置和数量</h3><div class="series-form-grid"><div><label>位置</label><select class="input" id="seriesInsertRowSide"><option value="before">当前行之前</option><option value="after" ${reference.index>=(seriesFilteredItems(currentSeriesVisibleColumns()).length)?'selected':''}>当前行之后／表格末尾</option></select></div><div><label>插入行数</label><input class="input" id="seriesInsertRowCount" type="number" min="1" max="100" value="1"></div></div><p class="series-paste-help">先在主表选择任意单元格，即可把新行插入该行之前或之后。</p></section>`,`<button class="btn" onclick="closeSeriesSide()">取消</button><button class="btn primary" onclick="confirmInsertSeriesRows()">插入</button>`);
}
async function confirmInsertSeriesRows(){
  const reference=seriesSelectionInsertPosition('row'),count=Math.max(1,Math.min(100,Number($('seriesInsertRowCount')?.value||1))),side=$('seriesInsertRowSide')?.value||'before';
  const total=seriesFilteredItems(currentSeriesVisibleColumns()).length;
  const position=Math.min(total,reference.index+(side==='after'&&reference.index<total?1:0));
  try{
    const beforeOrder=seriesBaseItemsIgnoringColumn('').map(item=>Number(item.id));
    const data=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/children/insert`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({position,count})});
    closeSeriesSide();await reloadSeriesWorkspace();
    const afterOrder=seriesBaseItemsIgnoringColumn('').map(item=>Number(item.id));
    pushSeriesHistory({type:'insert_rows',label:`插入 ${count} 行`,ids:(data.items||[]).map(item=>Number(item.id)),beforeOrder,afterOrder});
    toast(`已插入 ${count} 行，可撤销`);
  }catch(e){toast(e.message);}
}
function openSeriesInsertColumnsPanel(){
  if(!requireOnlineAction())return;
  const reference=seriesSelectionInsertPosition('column');
  showSeriesSide('插入列',`当前参照位置：${reference.label}`,`<section class="series-detail-block"><h3>插入位置和列名</h3><div class="series-form-grid"><div><label>位置</label><select class="input" id="seriesInsertColumnSide"><option value="before">当前列之前</option><option value="after" ${reference.index>=currentSeriesVisibleColumns().length?'selected':''}>当前列之后／最右侧</option></select></div><div><label>插入列数</label><input class="input" id="seriesInsertColumnCount" type="number" min="1" max="50" value="1"></div><div class="full"><label>列名（可选，每行一个）</label><textarea class="input" id="seriesInsertColumnLabels" placeholder="例如：房号&#10;合同金额&#10;经办律师"></textarea></div></div><p class="series-paste-help">未填写的列名将自动命名为“新列 1、 新列 2……”。</p></section>`,`<button class="btn" onclick="closeSeriesSide()">取消</button><button class="btn primary" onclick="confirmInsertSeriesColumns()">插入</button>`);
}
async function confirmInsertSeriesColumns(){
  const reference=seriesSelectionInsertPosition('column'),count=Math.max(1,Math.min(50,Number($('seriesInsertColumnCount')?.value||1))),side=$('seriesInsertColumnSide')?.value||'before';
  const labels=String($('seriesInsertColumnLabels')?.value||'').split(/\r?\n/).map(value=>value.trim()).filter(Boolean);
  const before=currentSeriesColumns().map(column=>({...column})),beforeSettings={...currentSeriesSettings()};
  const visible=currentSeriesVisibleColumns(),target=visible[reference.index],rawIndex=target?before.findIndex(column=>column.key===target.key):before.length;
  const position=Math.max(0,Math.min(before.length,rawIndex+(side==='after'&&target?1:0)));
  const stamp=Date.now().toString(36);
  const additions=Array.from({length:count},(_,index)=>({key:`custom_${stamp}_${index}`,label:labels[index]||`新列 ${index+1}`,source:'custom',field_type:'text',semantic_type:'',currency:'CNY',width:160}));
  const after=[...before.slice(0,position),...additions,...before.slice(position)];
  if(await persistSeriesColumns(after,[],beforeSettings,{recordHistory:false})){
    pushSeriesHistory({type:'columns',label:`插入 ${count} 列`,before,after,beforeSettings,afterSettings:beforeSettings});
    closeSeriesSide();toast(`已插入 ${count} 列，可撤销`);
  }
}
function selectSeriesCellFromEditor(childId,key){
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns),row=items.findIndex(item=>Number(item.id)===Number(childId)),column=columns.findIndex(item=>item.key===key);
  if(row<0||column<0)return;
  state.seriesCellMultiSelection.clear();
  state.seriesCellSelection={startRow:row,startColumn:column,endRow:row,endColumn:column};applySeriesCellSelectionStyles();
}
function seriesEditorHasTextSelection(target){
  const editor=target instanceof Element?target.closest('.series-cell-rich-input'):null;
  if(editor){const selection=window.getSelection();return !!selection&&!selection.isCollapsed&&editor.contains(selection.anchorNode)&&editor.contains(selection.focusNode);}
  return (target instanceof HTMLTextAreaElement||target instanceof HTMLInputElement)&&Number.isInteger(target.selectionStart)&&target.selectionStart!==target.selectionEnd;
}
function seriesSelectedCellMatrix(){
  const keys=seriesSelectedCellKeySet();if(!keys.size)return [];
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns);
  const rows=[...new Set([...keys].map(key=>Number(key.split(':')[0])))].sort((a,b)=>a-b);
  const cols=[...new Set([...keys].map(key=>Number(key.split(':')[1])))].sort((a,b)=>a-b);
  const matrix=[];
  rows.forEach(row=>{
    if(!items[row])return;
    const values=[];
    cols.forEach(column=>values.push(keys.has(seriesMultiCellKey(row,column))?String(seriesCellValue(items[row],columns[column]?.key)??''):''));
    matrix.push(values);
  });
  return matrix;
}
function seriesClipboardTableHtml(matrix,formats=[],token=''){
  const contents=(value,format)=>seriesRichFormatSegments(value,format).map(segment=>{
    const style=segment.style||{},css=[style.bold?'font-weight:700':'',style.italic?'font-style:italic':'',style.underline?'text-decoration:underline':'',style.color?'color:#dc2626':'',style.highlight?'background-color:#fef08a':''].filter(Boolean).join(';');
    const text=esc(String(value).slice(segment.start,segment.end)).replace(/\n/g,'<br>');return css?`<span style="${css}">${text}</span>`:text;
  }).join('');
  return `<table data-stella-clipboard="${esc(token)}"><tbody>${matrix.map((row,r)=>`<tr>${row.map((value,c)=>{const format=formats[r]?.[c]||{},align=['left','center','right'].includes(format.align)?`text-align:${format.align};`:'';return `<td style="${align}${format.cell_background==='yellow'?'background-color:#fef08a;':''}">${contents(String(value),format)}</td>`}).join('')}</tr>`).join('')}</tbody></table>`;
}

function handleSeriesTableCopy(event){
  if(!state.seriesTableEditMode||seriesEditorHasTextSelection(event.target))return;
  const dirty=document.querySelector('#seriesChildTableHost .series-cell-rich-input:focus');
  if(seriesPendingCellSaves.size||(dirty&&seriesRichEditorValue(dirty)!==String(dirty.dataset.original??''))){event.preventDefault();toast('请先完成当前单元格保存，再复制表格区域');return;}
  state.seriesCut=null;
  const matrix=seriesSelectedCellMatrix();if(!matrix.length||!event.clipboardData)return;
  event.preventDefault();
  const models=seriesSelectedCellModels(),columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns),keys=seriesSelectedCellKeySet();
  const rows=[...new Set(models.map(model=>model.row))].sort((a,b)=>a-b),cols=[...new Set(models.map(model=>model.column))].sort((a,b)=>a-b);
  if(keys.size!==rows.length*cols.length){toast('选区不是完整的行列组合，请分开复制各区域，或选择完整行列');return false;}
  event.clipboardData.setData('text/plain',matrix.map(row=>row.join('\t')).join('\n'));
  const fullRows=rows.every(row=>columns.every((_,col)=>keys.has(seriesMultiCellKey(row,col))));
  const fullColumns=cols.every(col=>items.every((_,row)=>keys.has(seriesMultiCellKey(row,col))));
  const snapshotColumns=fullRows?currentSeriesColumns():cols.map(col=>columns[col]);
  const snapshotItems=fullColumns&&!fullRows?state.seriesWorkspace.children.filter(item=>item.source_status!=='deleted'):rows.map(row=>items[row]);
  const formats=rows.map(row=>cols.map(col=>cloneSeriesCellFormat(items[row].cell_formats?.[columns[col].key]))),token=Date.now().toString(36)+Math.random().toString(36).slice(2);
  event.clipboardData.setData('text/html',seriesClipboardTableHtml(matrix,formats,token));
  state.seriesTableClipboard={token,seriesId:state.seriesWorkspace.id,axis:fullRows?'row':fullColumns?'column':'cells',source_ids:rows.map(row=>items[row].id),source_keys:cols.map(col=>columns[col].key),matrix,
    formats,
    snapshot:{columns:snapshotColumns.map(column=>({...column})),rows:snapshotItems.map(item=>({id:item.id,values:Object.fromEntries(snapshotColumns.map(column=>[column.key,String(seriesCellValue(item,column.key)??'')])),formats:Object.fromEntries(snapshotColumns.map(column=>[column.key,cloneSeriesCellFormat(item.cell_formats?.[column.key])]))}))}};
  state.seriesCut=null;
  applySeriesCellSelectionStyles();
  return true;
}
async function clearSeriesSelection(mode){
  const models=seriesSelectedCellModels().filter(model=>seriesCellEditable(model.columnDef));
  try{
    if(mode==='format'){await saveSeriesCellFormatBatch(models.map(model=>({childId:model.item.id,field:model.columnDef.key,before:model.item.cell_formats?.[model.columnDef.key]||{},format:{}})),{label:'清除所选格式'});renderSeriesChildTable();}
    else await saveSeriesCellBatch(models.map(model=>({childId:model.item.id,field:model.columnDef.key,value:'',...(mode==='all'?{format:{}}:{})})),{label:mode==='all'?'清除内容和格式':'清除所选内容'});
    closeSeriesTableContextMenu();
  }catch(e){toast(e.message);}
}
async function seriesClipboardMenuAction(action){
  closeSeriesTableContextMenu();
  document.querySelector('#seriesChildTableHost .series-table-wrap')?.focus();
  try{
    await flushSeriesTableEditors();
    if(action==='paste'){
      const workspace=state.seriesWorkspace,anchor=JSON.stringify(seriesSelectionAnchorBounds()),data=new Map();
      if(navigator.clipboard.read){const items=await navigator.clipboard.read();for(const item of items)for(const type of ['text/plain','text/html'])if(item.types.includes(type))data.set(type,await (await item.getType(type)).text());}
      else data.set('text/plain',await navigator.clipboard.readText());
      if(state.seriesWorkspace!==workspace||JSON.stringify(seriesSelectionAnchorBounds())!==anchor)throw new Error('目标选区已变化');
      await handleSeriesTablePaste({clipboardData:{getData:type=>data.get(type)||''},preventDefault(){}});return;
    }
    const data=new Map();const event={defaultPrevented:false,preventDefault(){this.defaultPrevented=true;},target:document.querySelector('#seriesChildTableHost .series-table-wrap'),clipboardData:{setData:(key,value)=>data.set(key,value),getData:key=>data.get(key)||''}};
    action==='cut'?handleSeriesTableCut(event):handleSeriesTableCopy(event);
    if(!event.defaultPrevented||!data.has('text/plain'))return;
    if(navigator.clipboard.write&&window.ClipboardItem)await navigator.clipboard.write([new ClipboardItem({'text/plain':new Blob([data.get('text/plain')],{type:'text/plain'}),'text/html':new Blob([data.get('text/html')],{type:'text/html'})})]);
    else await navigator.clipboard.writeText(data.get('text/plain'));
    toast(action==='cut'?'已剪切，粘贴成功后移动源内容':'已复制所选区域');
  }catch(e){cancelSeriesTableClipboard();toast('剪贴板操作失败，请使用系统快捷键');}
}
async function insertSeriesCopiedAxis(side){
  const copied=state.seriesTableClipboard,context=state.seriesTableContext;
  if(!copied||!context||copied.seriesId!==state.seriesWorkspace.id||!['row','column'].includes(copied.axis))return toast('请先复制当前系列的完整行或列');
  if(state.seriesCut)return toast('剪切移动请使用粘贴；插入复制用于创建独立副本');
  const before=currentSeriesColumns().map(column=>({...column})),settings={...currentSeriesSettings()},beforeOrder=seriesBaseItemsIgnoringColumn('').map(item=>item.id);
  const items=seriesFilteredItems(currentSeriesVisibleColumns()),columns=currentSeriesVisibleColumns();
  const body={axis:copied.axis,side,record_history:true,source_ids:copied.source_ids,source_keys:copied.source_keys,snapshot:copied.snapshot,target_id:items[context.row]?.id,target_key:columns[context.column]?.key};
  try{
    const response=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/table/insert-copy`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    await reloadSeriesWorkspace();
    pushSeriesHistory({type:'paste_transaction',label:copied.axis==='row'?'插入复制的子案':'插入复制的列',token:response.undo_token});
    closeSeriesTableContextMenu();toast('已插入独立副本，可撤销');
  }catch(e){toast(e.message);}
}
function handleSeriesTableCut(event){
  if(!state.seriesTableEditMode||seriesEditorHasTextSelection(event.target))return;
  const copied=handleSeriesTableCopy(event);
  if(copied!==true)return;
  if($('seriesCancelClipboard'))$('seriesCancelClipboard').textContent='取消剪切';
  state.seriesCut={seriesId:state.seriesWorkspace.id,text:event.clipboardData.getData('text/plain'),sources:seriesSelectedCellModels().filter(model=>seriesCellEditable(model.columnDef)).map(model=>({childId:model.item.id,field:model.columnDef.key,value:String(model.value??''),expectedFormat:cloneSeriesCellFormat(model.item.cell_formats?.[model.columnDef.key])}))};
}
function seriesClipboardHasTable(clipboardData){
  return /<table[\s>]/i.test(String(clipboardData?.getData('text/html')||''));
}
function seriesClipboardIsGrid(clipboardData){
  return seriesClipboardHasTable(clipboardData)||String(clipboardData?.getData('text/plain')||'').includes('\t');
}
function seriesClipboardMatrix(clipboardData){
  const text=String(clipboardData?.getData('text/plain')||'');
  const html=String(clipboardData?.getData('text/html')||'');
  if(html&&/<table[\s>]/i.test(html)){
    const table=new DOMParser().parseFromString(html,'text/html').querySelector('table');
    const rows=[...(table?.rows||[])];
    if(rows.length){
      const matrix=[];
      rows.forEach((sourceRow,rowIndex)=>{
        matrix[rowIndex]??=[];
        let columnIndex=0;
        [...sourceRow.cells].forEach(cell=>{
          while(matrix[rowIndex][columnIndex]!==undefined)columnIndex++;
          const content=cell.cloneNode(true);content.querySelectorAll('br').forEach(br=>br.replaceWith('\n'));
          const value=String(content.textContent??'').replace(/\r\n?/g,'\n');
          const rowSpan=Math.max(1,Number(cell.rowSpan||1)),columnSpan=Math.max(1,Number(cell.colSpan||1));
          for(let targetRow=rowIndex;targetRow<rowIndex+rowSpan;targetRow++){
            matrix[targetRow]??=[];
            for(let targetColumn=columnIndex;targetColumn<columnIndex+columnSpan;targetColumn++)matrix[targetRow][targetColumn]=targetRow===rowIndex&&targetColumn===columnIndex?value:'';
          }
          columnIndex+=columnSpan;
        });
      });
      return matrix.map(row=>row.map(value=>value??''));
    }
  }
  return text.replace(/\r\n/g,'\n').replace(/\r/g,'\n').replace(/\n$/,'').split('\n').map(row=>row.split('\t'));
}
function handleSeriesTablePaste(...args){
  const pending=persistSeriesTablePaste(...args);
  seriesPendingCellSaves.add(pending);
  pending.then(()=>seriesPendingCellSaves.delete(pending),()=>seriesPendingCellSaves.delete(pending));
  return pending;
}
async function persistSeriesTablePaste(event){
  if(!state.seriesTableEditMode||isOfflineReadonly())return;
  // 纯文本换行属于一个单元格的内容，应交给 textarea 的原生粘贴处理。
  // 只有 HTML 表格或制表符分列的数据，才按连续单元格区域写入。
  const isGrid=seriesClipboardIsGrid(event.clipboardData);
  if(!isGrid&&event.target?.closest?.('input,textarea,[contenteditable="true"]'))return;
  if(!isGrid&&!event.clipboardData?.getData('text/plain'))return;
  event.preventDefault();
  const bounds=seriesSelectionAnchorBounds();if(!bounds)return toast('请先点击要开始粘贴的单元格');
  const matrix=isGrid?seriesClipboardMatrix(event.clipboardData):[[event.clipboardData.getData('text/plain')]];
  if(!matrix.length||!matrix.some(row=>row.length))return;
  let columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns);
  const copied=state.seriesTableClipboard;
  const internal=!!copied?.token&&String(event.clipboardData.getData('text/html')||'').includes(`data-stella-clipboard="${copied.token}"`);
  const isCut=internal&&state.seriesCut?.seriesId===state.seriesWorkspace.id&&state.seriesCut.text===event.clipboardData.getData('text/plain');
  if(isCut&&state.seriesTableClipboard?.axis==='column'){
    const sourceKeys=state.seriesTableClipboard.source_keys,target=columns[bounds.columnStart]?.key,before=currentSeriesColumns().map(column=>({...column})),settings={...currentSeriesSettings()};
    if(!target||sourceKeys.includes(target))return;
    if(sourceKeys.some(key=>!before.some(column=>column.key===key)))return toast('剪切的列已变化，请重新剪切');
    const next=before.filter(column=>!sourceKeys.includes(column.key)),position=next.findIndex(column=>column.key===target);
    next.splice(position,0,...sourceKeys.map(key=>before.find(column=>column.key===key)));
    if(await persistSeriesColumns(next,[],settings,{recordHistory:false})){
      pushSeriesHistory({type:'columns',label:'移动所选列',before,after:next,beforeSettings:settings,afterSettings:settings});state.seriesCut=null;state.seriesTableClipboard=null;applySeriesCellSelectionStyles();toast('已移动列，保留原有字段关联');
    }
    return;
  }
  if(isCut&&state.seriesTableClipboard?.axis==='row'){
    const sources=state.seriesTableClipboard.source_ids.map(Number),target=Number(items[bounds.rowStart]?.id);
    if(!target||sources.includes(target))return;
    const all=state.seriesWorkspace.children.filter(item=>item.source_status!=='deleted').map(item=>Number(item.id));
    const order=all.filter(id=>!sources.includes(id)),position=order.indexOf(target);
    order.splice(position,0,...sources);
    try{await applySeriesRowOrder(order,{before:all});state.seriesCut=null;state.seriesTableClipboard=null;applySeriesCellSelectionStyles();toast('已移动子案，保留原有文件夹和台账关联');}catch(e){toast(e.message);}return;
  }
  try{
    const workspace=state.seriesWorkspace,models=seriesSelectedCellModels();
    let values=matrix.map(row=>Array.from({length:Math.max(...matrix.map(item=>item.length))},(_,column)=>String(row[column]??''))),formats=internal?copied.formats:undefined;
    let rowIds=items.map(item=>Number(item.id)),keys=columns.map(column=>column.key),row=bounds.rowStart,column=bounds.columnStart;
    if(models.length>1){
      const rows=[...new Set(models.map(model=>model.row))].sort((a,b)=>a-b),cols=[...new Set(models.map(model=>model.column))].sort((a,b)=>a-b);
      if(rows.length*cols.length!==models.length||rows.length%values.length||cols.length%values[0].length)return toast('目标选区形状不匹配，请选择起始单元格或匹配的行列区域');
      if(isCut&&(rows.length!==values.length||cols.length!==values[0].length))return toast('剪切区域不能重复填充，请选择同样大小的目标');
      const original=values,originalFormats=formats;
      values=rows.map((_,r)=>cols.map((_,c)=>original[r%original.length][c%original[0].length]));
      if(originalFormats)formats=rows.map((_,r)=>cols.map((_,c)=>cloneSeriesCellFormat(originalFormats[r%original.length]?.[c%original[0].length])));
      rowIds=rows.map(row=>Number(items[row].id));keys=cols.map(col=>columns[col].key);row=0;column=0;
    }
    const response=await api(`/api/case-manager/series/${workspace.id}/table/paste`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({matrix:values,row_ids:rowIds,keys,row,column,...(formats?{formats}:{}),cut:isCut?state.seriesCut.sources:[]})});
    if(state.seriesWorkspace!==workspace)return;
    pushSeriesHistory({type:'paste_transaction',label:'粘贴表格区域',token:response.undo_token});
    state.seriesCut=null;if(isCut)state.seriesTableClipboard=null;
    try{await reloadSeriesWorkspace();}catch(e){toast('粘贴已保存，页面刷新失败，请重新打开系列案件');return;}
    toast('粘贴已保存，可整体撤销');
    const status=$('seriesSheetStatus');if(status)status.textContent='最近 16 次表格粘贴可在 30 分钟内整体撤销；关闭或重新打开系列后撤销列表清空。';
  }catch(e){toast(`粘贴失败：${e.message}`);}
}

function prepareSeriesCellLayout(host){
  host.querySelectorAll('textarea.series-cell-input').forEach(seriesAutoGrowCell);
  const frozenRows=currentSeriesSettings().freeze_rows;if(!frozenRows)return;
  const table=host.querySelector('.series-table'),head=table?.tHead;if(!table||!head)return;
  let top=head.getBoundingClientRect().height;
  [...table.tBodies[0].rows].slice(0,frozenRows).forEach(row=>{[...row.cells].forEach(cell=>cell.style.top=`calc(var(--series-table-sticky-top, 0px) + ${top}px)`);top+=row.getBoundingClientRect().height;});
}
function copySeriesCellText(el){
  const raw=String(el?.dataset?.copy??'');
  if(!raw.trim())return toast('该单元格暂无内容');
  const preview=raw.replace(/\s+/g,' ').slice(0,14)+(raw.length>14?'…':'');
  const done=()=>{el.classList.add('copied');toast(`已复制：${preview}`);setTimeout(()=>el.classList.remove('copied'),1200);};
  const fallback=()=>{const area=document.createElement('textarea');area.value=raw;area.style.cssText='position:fixed;top:0;left:0;opacity:0;pointer-events:none;';document.body.appendChild(area);area.focus();area.select();try{document.execCommand('copy');done();}catch(e){toast('复制失败，请手动选择文本复制');}area.remove();};
  if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(raw).then(done).catch(fallback);}
  else fallback();
}
function seriesRichFormatSegments(value,format={}){
  const text=String(value??''),length=text.length;
  const runs=(format?.runs||[]).map(run=>({
    start:Math.max(0,Math.min(length,Number(run.start)||0)),end:Math.max(0,Math.min(length,Number(run.end)||0)),
    bold:!!run.bold,italic:!!run.italic,underline:!!run.underline,color:run.color==='red'?'red':'',highlight:run.highlight==='yellow'?'yellow':''
  })).filter(run=>run.end>run.start&&(run.bold||run.italic||run.underline||run.color||run.highlight));
  const points=[0,length,...runs.flatMap(run=>[run.start,run.end])].filter((point,index,all)=>all.indexOf(point)===index).sort((a,b)=>a-b),segments=[];
  for(let index=0;index<points.length-1;index++){
    const start=points[index],end=points[index+1],style={};
    runs.filter(run=>run.start<=start&&run.end>=end).forEach(run=>{if(run.bold)style.bold=true;if(run.italic)style.italic=true;if(run.underline)style.underline=true;if(run.color)style.color=run.color;if(run.highlight)style.highlight=run.highlight;});
    segments.push({start,end,style});
  }
  return segments;
}
function seriesRichTextHtml(value,format={}){
  const text=String(value??'');if(!text)return '';
  return seriesRichFormatSegments(text,format).map(segment=>{
    const classes=[segment.style.bold?'series-rich-bold':'',segment.style.italic?'series-rich-italic':'',segment.style.underline?'series-rich-underline':'',segment.style.color==='red'?'series-rich-red':'',segment.style.highlight==='yellow'?'series-rich-highlight':''].filter(Boolean).join(' ');
    const content=esc(text.slice(segment.start,segment.end)).replace(/\n/g,'<br>');
    return classes?`<span class="${classes}">${content}</span>`:content;
  }).join('');
}
function seriesPlainTextFromFragment(node){
  let result='';
  const walk=current=>{
    if(current.nodeType===Node.TEXT_NODE){result+=current.nodeValue||'';return;}
    if(current.nodeType!==Node.ELEMENT_NODE&&current.nodeType!==Node.DOCUMENT_FRAGMENT_NODE)return;
    const tag=current.nodeType===Node.ELEMENT_NODE?current.tagName:'';
    if(tag==='BR'){result+='\n';return;}
    const isBlock=['DIV','P','LI'].includes(tag);
    // 块级分隔符要加在块“前面”：WebKit 回车后 DOM 是 `第一行<div>第二行</div>`，
    // 若只在块后面补 \n，会得到 `第一行第二行\n`，末尾 \n 又被去掉，换行就丢了。
    if(isBlock&&result&&!result.endsWith('\n'))result+='\n';
    const before=result.length;
    current.childNodes.forEach(walk);
    if(isBlock&&result.length>before&&!result.endsWith('\n'))result+='\n';
  };
  walk(node);return result.replace(/\r/g,'');
}
function seriesRichEditorValue(editor){return seriesPlainTextFromFragment(editor).replace(/\n$/,'');}
function seriesEditorSelectionOffsets(editor){
  const selection=window.getSelection();if(!selection||selection.isCollapsed||!selection.rangeCount||!editor.contains(selection.anchorNode)||!editor.contains(selection.focusNode))return null;
  const range=selection.getRangeAt(0),before=range.cloneRange();before.selectNodeContents(editor);before.setEnd(range.startContainer,range.startOffset);
  const start=seriesPlainTextFromFragment(before.cloneContents()).length,end=start+seriesPlainTextFromFragment(range.cloneContents()).length;
  return end>start?{start,end}:null;
}
function seriesFormatModelFromSegments(segments){
  const runs=[];
  segments.forEach(segment=>{
    const style=segment.style||{};if(!style.bold&&!style.italic&&!style.underline&&!style.color&&!style.highlight)return;
    const previous=runs[runs.length-1];
    const same=previous&&previous.end===segment.start&&previous.bold===!!style.bold&&previous.italic===!!style.italic&&previous.underline===!!style.underline&&(previous.color||'')===(style.color||'')&&(previous.highlight||'')===(style.highlight||'');
    if(same){previous.end=segment.end;return;}
    runs.push({start:segment.start,end:segment.end,...(style.bold?{bold:true}:{}),...(style.italic?{italic:true}:{}),...(style.underline?{underline:true}:{}),...(style.color?{color:style.color}:{}),...(style.highlight?{highlight:style.highlight}:{})});
  });
  return runs.length?{runs}:{};
}
function toggleSeriesRichFormat(value,format,start,end,key){
  const segments=seriesRichFormatSegments(value,format),affected=segments.filter(segment=>segment.end>start&&segment.start<end);
  if(!affected.length)return format||{};
  const enabled=affected.every(segment=>!!segment.style[key]);
  affected.forEach(segment=>{if(enabled)delete segment.style[key];else segment.style[key]=key==='color'?'red':key==='highlight'?'yellow':true;});
  return seriesFormatModelFromSegments(segments);
}
const seriesPendingCellSaves=new Set();
function saveSeriesRichCell(editor,childId,field){
  if(editor._seriesSavePromise){editor._seriesResaveRequested=true;return editor._seriesSavePromise;}
  const workspace=state.seriesWorkspace;
  const pending=(async()=>{
    let success;
    do{
      editor._seriesResaveRequested=false;
      success=await persistSeriesRichCell(editor,childId,field);
    }while(success&&editor._seriesResaveRequested&&state.seriesWorkspace===workspace&&editor.isConnected&&seriesRichEditorValue(editor)!==String(editor.dataset.original??''));
    if (success) {
      editor.removeAttribute('aria-invalid');
      if (seriesRichEditorValue(editor)===String(editor.dataset.original??'')) delete editor.dataset.seriesDirty;
    } else {
      editor.setAttribute('aria-invalid','true');
      editor.dataset.seriesDirty='1';
    }
    return success;
  })();
  editor._seriesSavePromise=pending;
  seriesPendingCellSaves.add(pending);
  pending.finally(()=>{seriesPendingCellSaves.delete(pending);if(editor._seriesSavePromise===pending)delete editor._seriesSavePromise;});
  return pending;
}
function handleSeriesEditorKeydown(event){
  if(event.isComposing||event.keyCode===229)return;
  const editor=event.currentTarget;
  if(event.key==='Escape'){
    event.preventDefault();event.stopPropagation();
    const cell=editor.closest('td'),item=state.seriesWorkspace?.children.find(item=>Number(item.id)===Number(cell?.dataset.seriesChildId));
    editor.innerHTML=seriesRichTextHtml(String(editor.dataset.original??''),item?.cell_formats?.[cell?.dataset.seriesColumnKey]);
    editor.blur();return;
  }
  if((event.metaKey||event.ctrlKey)&&event.key==='Enter'){event.preventDefault();editor.blur();}
}

async function persistSeriesRichCell(editor,childId,field){
  const original=String(editor.dataset.original??''),next=seriesRichEditorValue(editor);if(original===next)return true;
  const workspace=state.seriesWorkspace;
  if(!workspace?.id)return false;
  const seriesId=workspace.id;
  const originalFormat=JSON.parse(JSON.stringify((workspace.children||[]).find(item=>Number(item.id)===Number(childId))?.cell_formats?.[field]||{}));
  editor.classList.add('saving');
  try{
    const updated=await api(`/api/case-manager/series/${seriesId}/children/${childId}/cell`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({field,value:next,preserve_format:true,expected_value:original})});
    if(state.seriesWorkspace!==workspace)return true;
    const index=(state.seriesWorkspace.children||[]).findIndex(item=>Number(item.id)===Number(childId));
    if(index>=0)state.seriesWorkspace.children[index]={...state.seriesWorkspace.children[index],...updated,cell_formats:{...(updated.cell_formats||{})}};
    const item=state.seriesWorkspace.children[index];
    const saved=String(item?seriesCellValue(item,field)??next:next);
    if(editor.isConnected&&document.activeElement!==editor&&seriesRichEditorValue(editor)===next)editor.innerHTML=seriesRichTextHtml(saved,item?.cell_formats?.[field]);
    editor.dataset.original=saved;editor.classList.remove('saving');editor.classList.add('saved');
    pushSeriesHistory({type:'cells',label:'编辑单元格',before:[{childId:Number(childId),field,value:original,format:originalFormat}],after:[{childId:Number(childId),field,value:saved,format:item?.cell_formats?.[field]||{}}]});
    setTimeout(()=>editor.classList.remove('saved'),700);
    return true;
  }catch(e){editor.classList.remove('saving');toast(e.message);return false;}
}
