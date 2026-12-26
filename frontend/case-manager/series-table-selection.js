function seriesColumnLetters(index) {
  let value=Number(index)+1, result='';
  while(value>0){value-=1;result=String.fromCharCode(65+(value%26))+result;value=Math.floor(value/26);}
  return result;
}
function seriesCellAddress(row,column){return `${seriesColumnLetters(column)}${Number(row)+1}`;}
function seriesSelectionBounds() {
  const selection=state.seriesCellSelection;
  if(!selection)return null;
  return {rowStart:Math.min(selection.startRow,selection.endRow),rowEnd:Math.max(selection.startRow,selection.endRow),columnStart:Math.min(selection.startColumn,selection.endColumn),columnEnd:Math.max(selection.startColumn,selection.endColumn)};
}
function seriesMultiCellKey(row,column){return `${row}:${column}`;}
function seriesSelectedCellKeySet(){
  const bounds=seriesSelectionBounds(),keys=new Set();
  if(bounds)for(let row=bounds.rowStart;row<=bounds.rowEnd;row++)for(let column=bounds.columnStart;column<=bounds.columnEnd;column++)keys.add(seriesMultiCellKey(row,column));
  (state.seriesCellMultiSelection||new Set()).forEach(key=>keys.add(key));
  return keys;
}
function seriesSelectionAnchorBounds(){
  const bounds=seriesSelectionBounds();
  if(bounds)return bounds;
  const first=(state.seriesCellMultiSelection||new Set()).values().next().value;
  if(first===undefined)return null;
  const [row,column]=first.split(':').map(Number);
  return {rowStart:row,rowEnd:row,columnStart:column,columnEnd:column};
}
function seriesSelectionRangeLabel() {
  const bounds=seriesSelectionBounds();
  const extra=(state.seriesCellMultiSelection||new Set()).size;
  if(!bounds)return extra?`${extra} 个单元格`:'未选择';
  const start=seriesCellAddress(bounds.rowStart,bounds.columnStart),end=seriesCellAddress(bounds.rowEnd,bounds.columnEnd);
  const base=start===end?start:`${start}:${end}`;
  return extra?`${base} +${extra} 个单元格`:base;
}
function seriesSheetBarHtml() {
  return `<div class="series-sheet-bar">
    <span class="series-range-label" id="seriesRangeLabel">${seriesSelectionRangeLabel()}</span>
    <input class="input series-formula-input" id="seriesFormulaInput" aria-label="值或公式" placeholder="输入值或公式" title="例如 =SUM(F1:F10)" onkeydown="if(event.key==='Enter'){event.preventDefault();applySeriesFormulaBar()}">
    <button class="btn" type="button" onclick="prepareSeriesSumFormula()" title="只计算当前区域，不改动任何单元格">Σ 求和</button>
    <button class="btn" type="button" onclick="fillSeriesSelectionDown()" title="仅将第一行内容填入下方空白单元格">向下填充</button>
    <button class="btn series-fill" type="button" onclick="applySeriesFormulaBar()">填入空白格</button>
  </div>`;
}
let seriesSelectionAutoScrollFrame = 0;
let seriesSelectionPointer = null;
function seriesSelectionCellAtPoint(x,y){
  const host=document.querySelector('#seriesChildTableHost .series-table-wrap');if(!host)return null;
  const direct=document.elementFromPoint(x,y)?.closest?.('td[data-series-row-index]');
  if(direct&&host.contains(direct))return direct;
  const cells=[...host.querySelectorAll('td[data-series-row-index]')];if(!cells.length)return null;
  const rows=new Map();
  cells.forEach(cell=>{const row=Number(cell.dataset.seriesRowIndex);if(!rows.has(row))rows.set(row,[]);rows.get(row).push(cell);});
  const rowEntries=[...rows.entries()].sort((a,b)=>a[0]-b[0]);
  let selectedRow=rowEntries[0];let rowDistance=Infinity;
  rowEntries.forEach(entry=>{
    const rect=entry[1][0].getBoundingClientRect();
    const distance=y<rect.top?rect.top-y:y>rect.bottom?y-rect.bottom:0;
    if(distance<rowDistance){rowDistance=distance;selectedRow=entry;}
  });
  const rowCells=selectedRow?.[1]||[];if(!rowCells.length)return null;
  let selectedCell=rowCells[0],cellDistance=Infinity;
  rowCells.forEach(cell=>{
    const rect=cell.getBoundingClientRect();
    const distance=x<rect.left?rect.left-x:x>rect.right?x-rect.right:0;
    if(distance<cellDistance){cellDistance=distance;selectedCell=cell;}
  });
  return selectedCell;
}
function scheduleSeriesSelectionAutoScroll(){
  if(seriesSelectionAutoScrollFrame||!state.seriesSelectionDragging)return;
  seriesSelectionAutoScrollFrame=requestAnimationFrame(seriesSelectionAutoScrollStep);
}
function seriesSelectionScrollContainers(){
  const host=document.querySelector('#seriesChildTableHost .series-table-wrap');if(!host)return [];
  const containers=[];let node=host;
  while(node&&node!==document.body){
    const style=getComputedStyle(node),scrollable=['auto','scroll'].includes(style.overflowY||style.overflow);
    if(scrollable&&node.scrollHeight>node.clientHeight+1)containers.push(node);
    node=node.parentElement;
  }
  const documentScroller=document.scrollingElement;
  if(documentScroller&&documentScroller.scrollHeight>documentScroller.clientHeight+1&&!containers.includes(documentScroller))containers.push(documentScroller);
  return containers;
}
function seriesSelectionAutoScrollStep(){
  seriesSelectionAutoScrollFrame=0;
  if(!state.seriesSelectionDragging||!seriesSelectionPointer)return;
  const containers=seriesSelectionScrollContainers();
  for(const container of containers){
    const rect=container===document.scrollingElement?{top:0,bottom:window.innerHeight,height:window.innerHeight}:container.getBoundingClientRect();
    if(rect.height<=0)continue;
    const edge=Math.min(72,Math.max(30,rect.height*.18));
    let delta=0;
    if(seriesSelectionPointer.y<rect.top+edge)delta=-Math.min(32,Math.max(2,Math.ceil((rect.top+edge-seriesSelectionPointer.y)/edge*24)));
    else if(seriesSelectionPointer.y>rect.bottom-edge)delta=Math.min(32,Math.max(2,Math.ceil((seriesSelectionPointer.y-(rect.bottom-edge))/edge*24)));
    if(delta){
      const previous=container.scrollTop;
      container.scrollTop=Math.max(0,Math.min(container.scrollHeight-container.clientHeight,container.scrollTop+delta));
      if(container.scrollTop!==previous){
        const cell=seriesSelectionCellAtPoint(seriesSelectionPointer.x,seriesSelectionPointer.y);
        if(cell)extendSeriesCellSelection(Number(cell.dataset.seriesRowIndex),Number(cell.dataset.seriesColumnIndex));
        break;
      }
    }
  }
  scheduleSeriesSelectionAutoScroll();
}
function handleSeriesSelectionPointerMove(event){
  if(!state.seriesSelectionDragging)return;
  event.preventDefault();
  seriesSelectionPointer={x:event.clientX,y:event.clientY};
  const cell=seriesSelectionCellAtPoint(event.clientX,event.clientY);
  if(cell)extendSeriesCellSelection(Number(cell.dataset.seriesRowIndex),Number(cell.dataset.seriesColumnIndex));
  scheduleSeriesSelectionAutoScroll();
}
function startSeriesSelectionAutoScroll(event,listen=true){
  seriesSelectionPointer={x:event.clientX,y:event.clientY};
  if(listen)window.addEventListener('mousemove',handleSeriesSelectionPointerMove);
  scheduleSeriesSelectionAutoScroll();
}
function stopSeriesSelectionAutoScroll(){
  window.removeEventListener('mousemove',handleSeriesSelectionPointerMove);
  if(seriesSelectionAutoScrollFrame)cancelAnimationFrame(seriesSelectionAutoScrollFrame);
  seriesSelectionAutoScrollFrame=0;seriesSelectionPointer=null;
}
function startSeriesCellSelection(event,row,column) {
  if(!state.seriesTableEditMode||event.button!==0||(!event.shiftKey&&!event.metaKey&&!event.ctrlKey&&event.target.closest('input,textarea,button,select,a,[contenteditable="true"]')))return;
  event.preventDefault();
  event.currentTarget?.closest('.series-table-wrap')?.focus({preventScroll:true});
  if(event.metaKey||event.ctrlKey){
    const key=seriesMultiCellKey(row,column);
    if(state.seriesCellMultiSelection.has(key))state.seriesCellMultiSelection.delete(key);
    else state.seriesCellMultiSelection.add(key);
    state.seriesSelectionDragging=false;
    applySeriesCellSelectionStyles();
    return;
  }
  if(event.shiftKey&&state.seriesCellSelection){event.preventDefault();state.seriesCellSelection.endRow=row;state.seriesCellSelection.endColumn=column;applySeriesCellSelectionStyles();return;}
  state.seriesCellMultiSelection.clear();
  state.seriesCellSelection={startRow:row,startColumn:column,endRow:row,endColumn:column};
  state.seriesSelectionDragging=true;
  applySeriesCellSelectionStyles();
  startSeriesSelectionAutoScroll(event);
  window.addEventListener('mouseup',finishSeriesCellSelection,{once:true});
}
function beginSeriesEditorSelection(event,childId,key) {
  if(!state.seriesTableEditMode||event.button!==0)return;
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns),row=items.findIndex(item=>Number(item.id)===Number(childId)),column=columns.findIndex(item=>item.key===key);
  if(row<0||column<0)return;
  if(event.shiftKey||event.metaKey||event.ctrlKey){startSeriesCellSelection(event,row,column);return;}
  const startX=event.clientX,startY=event.clientY;
  let selecting=false;
  const move=moveEvent=>{
    if(!selecting&&Math.hypot(moveEvent.clientX-startX,moveEvent.clientY-startY)<5)return;
    const hovered=seriesSelectionCellAtPoint(moveEvent.clientX,moveEvent.clientY);
    if(!selecting&&(!hovered||(Number(hovered.dataset.seriesRowIndex)===row&&Number(hovered.dataset.seriesColumnIndex)===column)))return;
    if(!selecting){
      selecting=true;
      window.getSelection()?.removeAllRanges();
      state.seriesCellMultiSelection.clear();
      state.seriesCellSelection={startRow:row,startColumn:column,endRow:row,endColumn:column};
      state.seriesSelectionDragging=true;
    }
    moveEvent.preventDefault();
    window.getSelection()?.removeAllRanges();
    startSeriesSelectionAutoScroll(moveEvent,false);
    const cell=seriesSelectionCellAtPoint(moveEvent.clientX,moveEvent.clientY);
    if(cell)extendSeriesCellSelection(Number(cell.dataset.seriesRowIndex),Number(cell.dataset.seriesColumnIndex));
  };
  const up=()=>{window.removeEventListener('mousemove',move);if(selecting)finishSeriesCellSelection();};
  window.addEventListener('mousemove',move);
  window.addEventListener('mouseup',up,{once:true});
}
function extendSeriesCellSelection(row,column) {
  if(!state.seriesSelectionDragging||!state.seriesCellSelection)return;
  state.seriesCellSelection.endRow=row;state.seriesCellSelection.endColumn=column;
  applySeriesCellSelectionStyles();
}
function finishSeriesCellSelection(){state.seriesSelectionDragging=false;stopSeriesSelectionAutoScroll();applySeriesCellSelectionStyles();document.querySelector('#seriesChildTableHost .series-table-wrap')?.focus({preventScroll:true});}
function selectSeriesColumn(event,column) {
  if(!state.seriesTableEditMode||event.target.closest('input,button,select,textarea'))return;
  const rows=seriesFilteredItems(currentSeriesVisibleColumns()).length;
  if(!rows)return;
  event.preventDefault();
  state.seriesCellMultiSelection.clear();
  state.seriesCellSelection={startRow:0,startColumn:column,endRow:rows-1,endColumn:column};
  applySeriesCellSelectionStyles();
}
function seriesSelectedCellModels() {
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns),result=[];
  seriesSelectedCellKeySet().forEach(key=>{
    const [row,column]=key.split(':').map(Number);
    if(items[row]&&columns[column])result.push({row,column,item:items[row],columnDef:columns[column],value:seriesCellValue(items[row],columns[column].key)});
  });
  return result;
}
function applySeriesCellSelectionStyles() {
  const bounds=seriesSelectionBounds();
  const multi=state.seriesCellMultiSelection||new Set(),copied=state.seriesTableClipboard?.seriesId===state.seriesWorkspace?.id?state.seriesTableClipboard:null;
  const cancelButton=$('seriesCancelClipboard');
  if(cancelButton){
    cancelButton.hidden=!copied;
    cancelButton.textContent=state.seriesCut?'取消剪切':'取消复制';
  }
  const copyRows=new Set(copied?.source_ids?.map(Number)||[]),copyColumns=new Set(copied?.source_keys||[]),items=seriesFilteredItems(currentSeriesVisibleColumns()),columns=currentSeriesVisibleColumns();
  const isCopied=(r,c)=>!!items[r]&&!!columns[c]&&copyRows.has(Number(items[r].id))&&copyColumns.has(columns[c].key);
  document.querySelectorAll('#seriesChildTableHost td[data-series-row-index]').forEach(cell=>{
    const row=Number(cell.dataset.seriesRowIndex),column=Number(cell.dataset.seriesColumnIndex);
    const inRect=!!bounds&&row>=bounds.rowStart&&row<=bounds.rowEnd&&column>=bounds.columnStart&&column<=bounds.columnEnd;
    const inMulti=multi.has(seriesMultiCellKey(row,column));
    const selected=inRect||inMulti;
    const copiedHere=isCopied(row,column);
    for(const [edge,dr,dc] of [['top',-1,0],['bottom',1,0],['left',0,-1],['right',0,1]])cell.classList.toggle('series-copy-'+edge,copiedHere&&!isCopied(row+dr,column+dc));
    cell.classList.toggle('series-cell-selected',selected);
    cell.classList.toggle('series-cell-anchor',inRect&&row===state.seriesCellSelection.startRow&&column===state.seriesCellSelection.startColumn);
  });
  const label=$('seriesRangeLabel');if(label)label.textContent=seriesSelectionRangeLabel();
  const status=$('seriesSheetStatus');
  if(status){
    const models=seriesSelectedCellModels(),numbers=models.map(model=>seriesParseAmount(model.value)).filter(value=>!Number.isNaN(value));
    status.title=status.textContent=models.length?`已选择 ${models.length} 个单元格${numbers.length?` · 数值 ${numbers.length} 项 · 求和 ${numbers.reduce((sum,value)=>sum+value,0).toLocaleString('zh-CN',{maximumFractionDigits:8})} · 平均值 ${(numbers.reduce((sum,value)=>sum+value,0)/numbers.length).toLocaleString('zh-CN',{maximumFractionDigits:8})}`:''}`:'选择单元格后可计算或填充，默认只填空白格。';
  }
}
function seriesFormulaReferenceValue(reference) {
  const match=String(reference||'').match(/^([A-Z]+)(\d+)$/i);if(!match)return NaN;
  let column=0;for(const char of match[1].toUpperCase())column=column*26+char.charCodeAt(0)-64;column-=1;
  const row=Number(match[2])-1,columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns);
  return seriesParseAmount(items[row]?seriesCellValue(items[row],columns[column]?.key):'');
}
function seriesFormulaRangeValues(range) {
  const [start,end]=String(range).split(':');const first=String(start||'').match(/^([A-Z]+)(\d+)$/i),last=String(end||start||'').match(/^([A-Z]+)(\d+)$/i);
  if(!first||!last)return [];
  const letterIndex=value=>{let result=0;for(const char of value.toUpperCase())result=result*26+char.charCodeAt(0)-64;return result-1;};
  const rowStart=Math.min(Number(first[2]),Number(last[2]))-1,rowEnd=Math.max(Number(first[2]),Number(last[2]))-1,columnStart=Math.min(letterIndex(first[1]),letterIndex(last[1])),columnEnd=Math.max(letterIndex(first[1]),letterIndex(last[1]));
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns),values=[];
  for(let row=rowStart;row<=rowEnd;row++)for(let column=columnStart;column<=columnEnd;column++){const value=seriesParseAmount(items[row]?seriesCellValue(items[row],columns[column]?.key):'');if(!Number.isNaN(value))values.push(value);}
  return values;
}
function evaluateSeriesFormula(formula) {
  const source=String(formula||'').trim();if(!source.startsWith('='))return source;
  const functionMatch=source.match(/^=(SUM|AVERAGE|MIN|MAX)\(([A-Z]+\d+(?::[A-Z]+\d+)?)\)$/i);
  if(functionMatch){
    const values=seriesFormulaRangeValues(functionMatch[2]);if(!values.length)throw new Error('公式引用范围中没有可计算的数字');
    const operation=functionMatch[1].toUpperCase();
    if(operation==='SUM')return values.reduce((sum,value)=>sum+value,0);
    if(operation==='AVERAGE')return values.reduce((sum,value)=>sum+value,0)/values.length;
    return operation==='MIN'?Math.min(...values):Math.max(...values);
  }
  const expression=source.slice(1).replace(/[A-Z]+\d+/gi,reference=>{const value=seriesFormulaReferenceValue(reference);if(Number.isNaN(value))throw new Error(`单元格 ${reference.toUpperCase()} 不是数字`);return `(${value})`;});
  if(!/^[\d+\-*/().\s]+$/.test(expression))throw new Error('仅支持单元格引用、数字和 + - * / 四则运算');
  const result=Function(`"use strict";return (${expression})`)();
  if(!Number.isFinite(result))throw new Error('公式计算结果无效');
  return result;
}
function prepareSeriesSumFormula() {
  const bounds=seriesSelectionBounds();if(!bounds)return toast('请先拖动选择需要求和的单元格');
  const formula=`=SUM(${seriesCellAddress(bounds.rowStart,bounds.columnStart)}:${seriesCellAddress(bounds.rowEnd,bounds.columnEnd)})`;
  try{
    const result=evaluateSeriesFormula(formula);
    const input=$('seriesFormulaInput');if(input)input.value=formula;
    const status=$('seriesSheetStatus');if(status)status.textContent=`求和结果：${Number(result).toLocaleString('zh-CN',{maximumFractionDigits:8})}（仅计算，未修改表格）`;
  }catch(e){toast(e.message);}
}
function seriesCellEditable(column){return column&&column.field_type!=='readonly'&&column.source!=='derived'&&!seriesDetailDisplayColumn(column.key)&&!isOfflineReadonly();}
function updateSeriesHistoryButtons(){
  const undo=$('seriesUndoButton'),redo=$('seriesRedoButton');
  if(undo)undo.disabled=!state.seriesUndoStack.length||state.seriesHistoryBusy;
  if(redo)redo.disabled=!state.seriesRedoStack.length||state.seriesHistoryBusy;
}
function pushSeriesHistory(entry){
  if(!entry||state.seriesHistoryBusy)return;
  state.seriesUndoStack.push(entry);if(state.seriesUndoStack.length>80)state.seriesUndoStack.shift();
  state.seriesRedoStack=[];updateSeriesHistoryButtons();
}
function cancelSeriesTableClipboard(){
  if(!state.seriesTableClipboard&&!state.seriesCut)return false;
  state.seriesTableClipboard=null;
  state.seriesCut=null;
  applySeriesCellSelectionStyles();
  return true;
}
document.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&!event.isComposing&&$('seriesWorkspace')?.classList.contains('show')&&cancelSeriesTableClipboard()){
    event.preventDefault();
    event.stopPropagation();
  }
},true);
function handleSeriesWorkspaceKeydown(event){
  if(state.seriesWorkspaceTab!=='children'||!state.seriesTableEditMode||event.isComposing||event.keyCode===229)return;
  if(event.target.closest('button,a,summary,input,textarea,select,[contenteditable="true"]'))return;
  const command=event.metaKey||event.ctrlKey,key=String(event.key||'').toLowerCase();
  if(command&&key==='z'){event.preventDefault();event.shiftKey?redoSeriesEdit():undoSeriesEdit();return;}
  if(command&&key==='y'){event.preventDefault();redoSeriesEdit();return;}
  if(command&&(key==='f'||key==='h')){event.preventDefault();openSeriesToolsPanel().then(()=>$('seriesFindText')?.focus());return;}
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns);
  if(!columns.length||!items.length)return;
  if(command&&key==='a'){event.preventDefault();state.seriesCellMultiSelection.clear();state.seriesCellSelection={startRow:0,startColumn:0,endRow:items.length-1,endColumn:columns.length-1};applySeriesCellSelectionStyles();return;}
  if(key==='escape'){state.seriesCellSelection=null;state.seriesCellMultiSelection.clear();applySeriesCellSelectionStyles();return;}
  if(key==='delete'||key==='backspace'){event.preventDefault();saveSeriesCellBatch(seriesSelectedCellModels().filter(model=>seriesCellEditable(model.columnDef)).map(model=>({childId:model.item.id,field:model.columnDef.key,value:''})),{label:'清除所选内容'}).catch(()=>{});return;}
  const bounds=seriesSelectionAnchorBounds();if(!bounds)return;
  if((key===' '||key==='spacebar')&&(event.shiftKey||event.ctrlKey)){event.preventDefault();if(event.shiftKey&&event.ctrlKey){state.seriesCellMultiSelection.clear();state.seriesCellSelection={startRow:0,startColumn:0,endRow:items.length-1,endColumn:columns.length-1};applySeriesCellSelectionStyles();}else selectSeriesAxis(event,event.shiftKey?'row':'column',event.shiftKey?bounds.rowStart:bounds.columnStart);return;}
  if(key==='enter'||key==='f2'){event.preventDefault();document.querySelector(`#seriesChildTableHost td[data-series-row-index="${bounds.rowStart}"][data-series-column-index="${bounds.columnStart}"] [contenteditable]`)?.focus();return;}
  const directions={arrowup:[-1,0],arrowdown:[1,0],arrowleft:[0,-1],arrowright:[0,1],tab:[0,event.shiftKey?-1:1]};
  const delta=directions[key];if(!delta)return;
  event.preventDefault();
  const current=state.seriesCellSelection;
  let row=current?.endRow??bounds.rowStart,column=current?.endColumn??bounds.columnStart;
  row=command&&delta[0]?(delta[0]<0?0:items.length-1):Math.max(0,Math.min(items.length-1,row+delta[0]));
  column=command&&delta[1]?(delta[1]<0?0:columns.length-1):column+delta[1];
  if(key==='tab'&&column>=columns.length){column=0;row=Math.min(items.length-1,row+1);}
  if(key==='tab'&&column<0){column=columns.length-1;row=Math.max(0,row-1);}
  column=Math.max(0,Math.min(columns.length-1,column));
  state.seriesCellMultiSelection.clear();
  state.seriesCellSelection=event.shiftKey&&key!=='tab'&&current?{...current,endRow:row,endColumn:column}:{startRow:row,startColumn:column,endRow:row,endColumn:column};
  applySeriesCellSelectionStyles();document.querySelector(`#seriesChildTableHost td[data-series-row-index="${row}"][data-series-column-index="${column}"]`)?.scrollIntoView({block:'nearest',inline:'nearest'});
}
