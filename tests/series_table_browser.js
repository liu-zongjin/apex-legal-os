/* Anonymous production-render checks; no live case data or backend writes. */
const fs=require('fs'),path=require('path'),assert=require('assert'),acorn=require('acorn');
const {chromium,webkit}=require(process.env.STELLA_PLAYWRIGHT_MODULE||'playwright');
const root=path.resolve(__dirname,'..'),source=fs.readFileSync(path.join(root,'frontend/case-manager/series.js'),'utf8');
const tree=acorn.parse(source,{ecmaVersion:'latest'});
const names=['seriesIcon','seriesTableViewport','captureSeriesTablePosition','restoreSeriesTablePosition','toggleSeriesTableEditMode','cancelSeriesTableClipboard','renderSeriesChildTable','mountSeriesBrowseRows','toggleSeriesCompleteBrowse','seriesStickyColumnStyle','seriesFrozenRowStyle','prepareSeriesCellLayout','seriesAutoGrowCell','seriesCellHtml','seriesCellVerticalAlignStyle','seriesCellBackgroundClass','seriesRichTextHtml','seriesRichFormatSegments','seriesPlainTextFromFragment','seriesRichEditorValue','saveSeriesRichCell','persistSeriesRichCell','handleSeriesEditorKeydown','flushSeriesTableEditors','closeSeriesWorkspace'];
names.push('seriesWorkspaceMainToolsHtml','seriesWorkspaceRibbonTabsHtml','seriesIntakeButtonHtml','filterSeriesChildren',
  'seriesBaseItemsIgnoringColumn','seriesFilteredItems','toggleSeriesChildSelection','toggleAllSeriesChildren','updateSeriesSelectionSummary');
const funcs=names.map(name=>{const n=tree.body.find(n=>n.type==='FunctionDeclaration'&&n.id.name===name);assert(n,name);return source.slice(n.start,n.end)}).join('\n');
(async()=>{
 for(const engine of [chromium,webkit]){
 const executablePath = engine === webkit ? process.env.STELLA_WEBKIT_EXECUTABLE : process.env.STELLA_CHROMIUM_EXECUTABLE;
 const browser=await engine.launch({headless:true,executablePath});
 const page=await browser.newPage({viewport:{width:1440,height:900}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.setContent('<div id="seriesWorkspace"><div id="seriesWorkspaceBody" style="height:780px;overflow:auto"></div></div>');
 const cssSources=require('../frontend/source-bundles.json')['case-manager.css'];
 await page.addStyleTag({content:cssSources.map(file=>fs.readFileSync(path.join(root,'frontend',file),'utf8')).join('')});
 await page.addScriptTag({content:`
 const $=id=>document.getElementById(id),seriesPendingCellSaves=new Set();
 const state={seriesWorkspace:{id:1,children:Array.from({length:60},(_,i)=>({id:i+1,case_no:'（2026）示例初字'+i+'号\\n（2026）示例终字'+i+'号',memo:'匿名长文字材料。'.repeat(i%4+1),source_status:'active'}))},seriesTableEditMode:false,seriesColumnFilters:{},seriesSelectedChildIds:new Set(),seriesCellMultiSelection:new Set()};
 let freeze=0,calls=[],failSave=false,outerScroll=false,saveDelay=30;
 const columns=Array.from({length:8},(_,i)=>({key:i===0?'case_no':'memo'+i,label:i===0?'案号':'匿名列'+i,width:210}));
 function currentSeriesSettings(){return{freeze_columns:freeze,freeze_rows:freeze}}
 function currentSeriesVisibleColumns(){return columns} function seriesSheetBarHtml(){return ''}
 function caseDetailIcon(){return ''} function seriesColumnsWithSmartWidths(c){return c} function isSeriesMobileCardMode(){return false}
 function seriesCellValue(item,key){return item[key]??item.memo} function seriesCellEditable(){return true} function seriesDetailDisplayColumn(){return false}
 function isOfflineReadonly(){return false} function activateSeriesLookups(){} function applySeriesCellSelectionStyles(){} function selectSeriesCellFromEditor(){} function beginSeriesEditorSelection(){} function startSeriesCellSelection(){} function extendSeriesCellSelection(){}
 function syncSeriesTableStickyOffset(){document.querySelector('.series-table-wrap')?.style.setProperty('--series-table-sticky-top','0px')} function toast(){} function pushSeriesHistory(){} function scheduleSeriesViewStateSync(){}
 async function canLeaveSeriesPublicEditor(){return true} function discardSeriesPublicEditor(){}
 function closeSeriesFilterPopover(){}function closeSeriesSide(){}function closeSeriesDeleteDialog(){}function clearSeriesHash(){}function notifyCaseManagerContext(){}function currentCaseManagerPageLabel(){return ''}function loadList(){}
 function esc(value){return String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
 async function api(url,options){calls.push(JSON.parse(options.body));await new Promise(r=>setTimeout(r,saveDelay));if(failSave)throw Error('匿名保存失败');const id=Number(url.split('/').at(-2)),item=state.seriesWorkspace.children.find(x=>x.id===id);return {...item,[calls.at(-1).field]:calls.at(-1).value,cell_formats:{}}}
 function renderSeriesWorkspace(){ $('seriesWorkspaceBody').innerHTML='<div class="series-workspace-tabs" style="height:60px">主表<button id="mode" onclick="toggleSeriesTableEditMode()">编辑</button></div><div class="series-toolbar" style="position:static;height:'+(state.seriesTableEditMode?100:30)+'px">工具栏</div><div id="seriesChildTableHost"></div>';renderSeriesChildTable();if(outerScroll)document.querySelector('.series-table-wrap').style.maxHeight='none';}
 `+funcs});
 // The stage count includes blank stages. Batch commands must only retain selections still in the filtered list.
 await page.evaluate(()=>{
   Object.assign(state,{seriesWorkspaceTab:'children',seriesTableEditMode:true,seriesRibbonTab:'data',seriesChildQuery:'',seriesUndoStack:[],seriesRedoStack:[]});
   state.seriesWorkspace.children.forEach((item,i)=>{item.current_stage=i<4?['仲裁','','待补充',null][i]:'仲裁'});
   renderSeriesWorkspace();
   document.querySelector('.series-toolbar').innerHTML=seriesWorkspaceMainToolsHtml({stage_distribution:{待补充:3,仲裁:57}});
 });
 const all=page.locator('.series-table thead input[type="checkbox"]');
 const headerState=()=>all.evaluate(el=>[el.checked,el.indeterminate]);
 const selectedIds=()=>page.evaluate(()=>[...state.seriesSelectedChildIds]);
 const childRows=page.locator('tr[data-series-child-id]');
 await all.click();
 assert.deepEqual(await headerState(),[true,false]);
 assert.equal((await selectedIds()).length,60);
 await all.click();
 assert.deepEqual(await headerState(),[false,false]);
 assert.deepEqual(await selectedIds(),[]);
 await childRows.nth(0).getByRole('checkbox').click();
 await childRows.nth(1).getByRole('checkbox').click();
 assert.deepEqual(await headerState(),[false,true]);
 await page.getByRole('button',{name:'待补充',exact:true}).click();
 assert.deepEqual(await childRows.evaluateAll(rows=>rows.map(row=>Number(row.dataset.seriesChildId))),[2,3,4]);
 assert.deepEqual(await selectedIds(),[2]);
 assert.deepEqual(await headerState(),[false,true]);
 await all.click();
 assert.deepEqual(await selectedIds(),[2,3,4]);
 assert.deepEqual(await headerState(),[true,false]);
 await page.getByRole('button',{name:'仲裁',exact:true}).click();
 assert.deepEqual(await selectedIds(),[]);
 assert.deepEqual(await headerState(),[false,false]);
 await page.getByRole('button',{name:'全部阶段',exact:true}).click();
 assert.equal(await childRows.count(),60);
 assert.deepEqual(await selectedIds(),[]);
 // A filter must not claim a different set of rows while a failed draft is still on screen.
 await page.evaluate(()=>{failSave=true});
 const firstDraft=page.locator('.series-cell-rich-input').first();
 await firstDraft.fill('输入未保存');
 await page.getByRole('button',{name:'待补充',exact:true}).click();
 await page.waitForFunction(()=>!seriesPendingCellSaves.size);
 assert.equal(await firstDraft.innerText(),'输入未保存');
 assert.equal(await page.getByRole('button',{name:'全部阶段',exact:true}).getAttribute('aria-pressed'),'true');
 await page.locator('.series-main-search').fill('未保存');
 await page.waitForFunction(()=>!seriesPendingCellSaves.size);
 assert.equal(await page.locator('.series-main-search').inputValue(),'');
 assert.equal(await childRows.count(),60);
 await firstDraft.press('Escape');
 await page.evaluate(()=>{failSave=false});
 for(const appearance of [{width:1440,height:900,dark:false},{width:1024,height:768,dark:true}]){
 await page.setViewportSize({width:appearance.width,height:appearance.height});
 await page.evaluate(dark=>document.documentElement.classList.toggle("dark-mode",dark),appearance.dark);
 for(const frozen of [0,1]){
  await page.evaluate(frozen=>{freeze=frozen;state.seriesTableEditMode=false;renderSeriesWorkspace()},frozen);
  await page.waitForTimeout(80);
  await page.evaluate(()=>{const table=document.querySelector('.series-table-wrap');table.scrollTop=1120;table.scrollLeft=530});
  const initial=await page.evaluate(()=>captureSeriesTablePosition());
  for(let i=0;i<6;i++){
   await page.evaluate(()=>toggleSeriesTableEditMode());await page.waitForTimeout(80);
   const next=await page.evaluate(()=>captureSeriesTablePosition());
   assert.equal(next.rowId,initial.rowId,engine.name()+' row freeze='+frozen);
   assert(Math.abs(next.offset-initial.offset)<2,JSON.stringify({initial,next}));
   assert.equal(next.columnKey,initial.columnKey);
   assert(Math.abs(next.columnOffset-initial.columnOffset)<2,JSON.stringify({initial,next}));
  }
 }
 }
 // In the narrow editor the desktop offset of a frozen column must not shift its input out of the card.
 await page.setViewportSize({width:320,height:720});
 await page.evaluate(()=>{freeze=2;state.seriesTableEditMode=true;renderSeriesWorkspace()});
 const cardCells=await page.locator('tr[data-series-child-id]').first().evaluate(row=>{
   const bounds=row.getBoundingClientRect();
   return [...row.querySelectorAll('td[data-series-column-key]')].map(cell=>{
     const rect=cell.getBoundingClientRect();
     return rect.left>=bounds.left && rect.right<=bounds.right && rect.right<=window.innerWidth;
   });
 });
 assert.equal(cardCells.length,8);
 assert(cardCells.every(Boolean),'Mobile fields must stay inside the card, including frozen columns');
 await page.setViewportSize({width:1440,height:900});
 await page.evaluate(()=>{state.seriesTableEditMode=false});
 // Outer workspace scrolling and local table rerenders retain the reading row.
 await page.evaluate(()=>{freeze=0;outerScroll=true;renderSeriesWorkspace()});await page.waitForTimeout(80);
 await page.evaluate(()=>{$('seriesWorkspaceBody').scrollTop=1450});
 const outer=await page.evaluate(()=>captureSeriesTablePosition());
 for(let i=0;i<4;i++){
  await page.evaluate(()=>toggleSeriesTableEditMode());await page.waitForTimeout(80);
  const next=await page.evaluate(()=>captureSeriesTablePosition());
  assert.equal(next.rowId,outer.rowId);assert(Math.abs(next.offset-outer.offset)<2);
 }
 await page.evaluate(()=>{outerScroll=false;renderSeriesWorkspace()});await page.waitForTimeout(80);
 await page.evaluate(()=>{const el=document.querySelector('.series-table-wrap');el.scrollTop=950;el.scrollLeft=500});
 const beforeRender=await page.evaluate(()=>captureSeriesTablePosition());
 await page.evaluate(()=>renderSeriesChildTable());await page.waitForTimeout(80);
 assert.deepEqual(await page.evaluate(()=>captureSeriesTablePosition()),beforeRender);
 // A blur save must finish before the completed-view DOM is rendered.
 await page.evaluate(()=>{freeze=0;state.seriesTableEditMode=true;renderSeriesWorkspace()});await page.waitForTimeout(80);
 const editor=page.locator('.series-cell-rich-input').first();
 await editor.fill('（2026）示例初字999号\n（2026）示例终字888号');
 await page.locator('#mode').click();await page.waitForTimeout(100);
 assert.equal(await page.evaluate(()=>state.seriesTableEditMode),false);
 assert.equal(await page.locator('.series-cell-display').first().innerText(),'（2026）示例初字999号\n（2026）示例终字888号');
 await page.evaluate(()=>toggleSeriesTableEditMode());await page.waitForTimeout(80);
 await page.locator('.series-cell-rich-input').first().fill('保存失败时保留输入');
 await page.evaluate(()=>{failSave=true});await page.locator('#mode').click();await page.waitForTimeout(100);
 assert.equal(await page.evaluate(()=>state.seriesTableEditMode),true);
 assert.equal(await page.locator('.series-cell-rich-input').first().innerText(),'保存失败时保留输入');
 await page.evaluate(()=>{failSave=false});await page.locator('#mode').click();await page.waitForTimeout(100);
 assert.equal(await page.evaluate(()=>state.seriesTableEditMode),false);
 assert.equal(await page.locator('.series-cell-display').first().innerText(),'保存失败时保留输入');
 // Rapid mode clicks coalesce while a save is pending.
 await page.evaluate(()=>toggleSeriesTableEditMode());await page.waitForTimeout(80);
 await page.locator('.series-cell-rich-input').first().fill('连续点击时保存');
 await page.evaluate(()=>Promise.all([toggleSeriesTableEditMode(),toggleSeriesTableEditMode()]));
 assert.equal(await page.evaluate(()=>state.seriesTableEditMode),false);
 // A second blur while the first save is pending must drain the latest edit.
 await page.evaluate(()=>toggleSeriesTableEditMode());await page.waitForTimeout(80);
 await page.locator('.series-cell-rich-input').first().fill('第一次提交');
 await page.evaluate(()=>{saveDelay=100;const editor=document.querySelector('.series-cell-rich-input');editor.blur();editor.focus();editor.textContent='第二次提交';editor.blur()});
 await page.evaluate(()=>toggleSeriesTableEditMode());
 assert.equal(await page.locator('.series-cell-display').first().innerText(),'第二次提交');
 // Escape cancels text editing rather than saving the discarded draft.
 await page.evaluate(()=>toggleSeriesTableEditMode());await page.waitForTimeout(80);
 const callsBeforeEscape=await page.evaluate(()=>calls.length);
 await page.locator('.series-cell-rich-input').first().fill('需要取消的输入');await page.locator('.series-cell-rich-input').first().press('Escape');
 assert.equal(await page.locator('.series-cell-rich-input').first().innerText(),'第二次提交');assert.equal(await page.evaluate(()=>calls.length),callsBeforeEscape);
 // A failed save prevents closing and leaves the draft available for correction.
 await page.locator('.series-cell-rich-input').first().fill('关闭失败后保留输入');await page.evaluate(()=>{failSave=true});
 await page.evaluate(()=>closeSeriesWorkspace());assert.equal(await page.evaluate(()=>state.seriesWorkspace.id),1);assert.equal(await page.locator('.series-cell-rich-input').first().innerText(),'关闭失败后保留输入');
 await page.evaluate(()=>closeSeriesWorkspace());
 assert.equal(await page.evaluate(()=>state.seriesWorkspace.id),1);
 await page.evaluate(()=>renderSeriesChildTable());
 assert.equal(await page.locator('.series-cell-rich-input[aria-invalid="true"]').first().innerText(),'关闭失败后保留输入');
 await page.evaluate(()=>{failSave=false;saveDelay=30});await page.evaluate(()=>toggleSeriesTableEditMode());
 assert.equal(await page.locator('.series-cell-display').first().innerText(),'关闭失败后保留输入');
 // Navigating to a fresh workspace, even with the same series ID, fences old callbacks.
 await page.evaluate(()=>toggleSeriesTableEditMode());await page.waitForTimeout(80);
 await page.locator('.series-cell-rich-input').first().fill('旧页面的保存');
 await page.evaluate(async()=>{
   const pending=toggleSeriesTableEditMode();
   state.seriesWorkspace={...state.seriesWorkspace,children:state.seriesWorkspace.children.map(item=>({...item,case_no:'新页面当前值'}))};
   state.seriesTableEditMode=false;renderSeriesWorkspace();await pending;
 });
 assert.equal(await page.evaluate(()=>state.seriesTableEditMode),false);
 assert.equal(await page.locator('.series-cell-display').first().innerText(),'新页面当前值');
 // Desktop browsing skips offscreen DOM and retains the same rows for edits.
 await page.evaluate(()=>{
   freeze=2;
   state.seriesWorkspace.children=Array.from({length:1000},(_,i)=>({
     id:i+1,case_no:'匿名案号 '+(i+1),memo:('匿名长文本内容。\n').repeat(1+i%6),source_status:'active'
   }));
   renderSeriesWorkspace();
 });
 const wrap=page.locator('.series-table-wrap');
 const virtualRows=wrap.locator('tr[data-series-child-id]');
 assert(await virtualRows.count()>6&&await virtualRows.count()<65);
 assert.equal(await wrap.locator('table').getAttribute('aria-rowcount'),'1001');
 assert.equal(await wrap.locator('tr[data-series-child-id="1"]').count(),1);
 await wrap.evaluate(el=>{el.scrollTop=28000;el.scrollLeft=500;});
 await page.waitForFunction(()=>!document.querySelector('tr[data-series-child-id="3"]'));
 assert.equal(await wrap.locator('tr[data-series-child-id="1"]').count(),1);
 assert.equal(await wrap.locator('tr[data-series-child-id="2"]').count(),1);
 assert(await virtualRows.count()<65);
 const scrolled=await page.evaluate(()=>captureSeriesTablePosition());
 assert(Number(scrolled.rowId)>100);
 await page.getByRole('button',{name:'显示完整主表'}).click();
 assert.equal(await virtualRows.count(),1000);
 assert.equal((await page.evaluate(()=>captureSeriesTablePosition())).rowId,scrolled.rowId);
 await page.getByRole('button',{name:'返回快速浏览'}).click();
 assert(await virtualRows.count()<65);
 assert.equal((await page.evaluate(()=>captureSeriesTablePosition())).rowId,scrolled.rowId);
 await wrap.evaluate(el=>{el.scrollTop=el.scrollHeight;});
 await wrap.locator('tr[data-series-child-id="1000"]').waitFor();
 const endAnchor=await page.evaluate(()=>captureSeriesTablePosition());
 await page.evaluate(()=>toggleSeriesTableEditMode());
 assert.equal(await virtualRows.count(),1000);
 assert.equal((await page.evaluate(()=>captureSeriesTablePosition())).rowId,endAnchor.rowId);
 // Continue the editable test using the last visible anchor.
 await page.evaluate(()=>{const table=document.querySelector('.series-table-wrap');table.scrollTop=0;});
 // Closing waits for its focused editor and does not clear state prematurely.
 await page.locator('.series-cell-rich-input').first().fill('关闭前必须保存');
 await page.evaluate(()=>closeSeriesWorkspace());assert.equal(await page.evaluate(()=>state.seriesWorkspace),null);assert.equal(await page.evaluate(()=>calls.at(-1).value),'关闭前必须保存');
 assert.deepEqual(errors,[]);await browser.close();
 console.log(engine.name()+': 1,000-row browsing, full-table anchor, frozen rows/columns, multiline blur save and failure retention passed');
 }
})().catch(e=>{console.error(e);process.exit(1)});
