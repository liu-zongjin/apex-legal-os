const fs=require('fs'),path=require('path'),acorn=require('acorn'),assert=require('assert');
const {chromium,webkit}=require(process.env.STELLA_PLAYWRIGHT_MODULE||'playwright');
const root=path.resolve(__dirname,'..'),src=fs.readFileSync(path.join(root,'frontend/case-manager.js'),'utf8'),ast=acorn.parse(src,{ecmaVersion:'latest'});
const names=['seriesWorkspaceMainToolsHtml','seriesIntakeButtonHtml','seriesOverviewHtml','seriesOverviewAmountHtml','seriesAiWorkbenchHtml','seriesSheetBarHtml','applySeriesCellSelectionStyles','seriesSelectionBounds','seriesMultiCellKey','cancelSeriesTableClipboard','toggleSeriesTableEditMode','seriesWorkspaceRibbonTabsHtml','setSeriesRibbonTab','switchSeriesWorkspaceTab','closeSeriesActionsMenu','toggleSeriesActionsMenu','handleSeriesActionsKeydown','renderSeriesWorkspace','archiveSeries','openCaseActionDialog','closeCaseDeleteDialog','confirmCaseDelete','actionButtons','toggleSeriesChildSelection','updateSeriesSelectionSummary'];
names.push('installSeriesWebLinks','seriesWebLinks','seriesWebAnchor','linkSeriesCell','linkSeriesText','updateSeriesWebActions','seriesIcon','renderSeriesWorkspaceActions','seriesPublicInfoHtml','prepareSeriesPublicFieldOrder','syncSeriesPublicIndex',
  'seriesPublicContactData','seriesAssociatedParties','seriesStat','seriesMoney','formatMulti',
  'collectSeriesPublicEditor','openSeriesPublicFieldEditor','openSeriesCustomFieldEditor','saveSeriesPublicField',
  'seriesPublicValue','seriesPublicChanges','persistSeriesPublicUpdate','applySavedSeriesPublicValues','discardSeriesPublicEditor',
  'currentSeriesPublicEditor','cancelSeriesPublicInlineEdit','closeSeriesSide',
  'seriesPublicFieldSettings','seriesPublicFieldSetting','seriesPublicFieldLabel','seriesPublicFieldHidden');
const pageHtml=fs.readFileSync(path.join(root,'frontend/case-manager.html'),'utf8');
const caseDialog=pageHtml.slice(pageHtml.indexOf('  <div class="complete-dialog-mask" id="caseDeleteDialogMask"'),pageHtml.indexOf('  <div class="mobile-record-action-mask"'));
const clipboardEscape=ast.body.find(n=>n.type==='ExpressionStatement'&&src.slice(n.start,n.end).includes('&&cancelSeriesTableClipboard()'));
assert(clipboardEscape);
const code=names.map(name=>{const n=ast.body.find(n=>n.type==='FunctionDeclaration'&&n.id.name===name);assert(n,name);return src.slice(n.start,n.end)}).join('\n')+'\n'+src.slice(clipboardEscape.start,clipboardEscape.end);
(async()=>{for(const engine of [chromium,webkit]){const executablePath=engine===webkit?process.env.STELLA_WEBKIT_EXECUTABLE:process.env.STELLA_CHROMIUM_EXECUTABLE;const b=await engine.launch({headless:true,executablePath}),p=await b.newPage({viewport:{width:1440,height:900}}),errors=[];p.on('pageerror',e=>errors.push(e.message));p.setDefaultTimeout(5000);
await p.setContent('<aside id="seriesSide"></aside><section class="series-workspace show" id="seriesWorkspace"><header class="series-workspace-head"><div class="series-workspace-title"><h1 id="seriesWorkspaceTitle"></h1><p id="seriesWorkspaceSubtitle"></p></div><div id="seriesWorkspaceActions" class="series-workspace-actions"></div></header><nav id="seriesWorkspaceNav" class="series-workspace-nav"></nav><main id="seriesWorkspaceBody" class="series-workspace-body"></main></section><input id="seriesImportFile" type="file">'+caseDialog);
for (const file of ['case-manager.css','color-theme.css','apex-design-tokens.css','apex-components.css']) {
  await p.addStyleTag({content:fs.readFileSync(path.join(root,'frontend',file),'utf8')});
}
await p.addScriptTag({content:`const $=id=>document.getElementById(id),seriesPendingCellSaves=new Set();const state={seriesWorkspace:{id:12,title:'示例系列案件',case_type:'合同纠纷',children:[],profile:{},stats:{total:0,stage_distribution:{}}},seriesWorkspaceTab:'children',seriesTableEditMode:true,seriesTableFocusMode:false,seriesSelectedChildIds:new Set(),seriesUndoStack:[],seriesRedoStack:[],seriesChildQuery:'',seriesCellMultiSelection:new Set()};function esc(s){return String(s)}function isOfflineReadonly(){return false}function seriesStageText(){return '待补充'}
const SERIES_WORKSPACE_TAB_LABELS={overview:'系列案中台',children:'子案信息主表',public:'系列案公共信息'};
const SERIES_DATA_GAP_LABELS={};
const SERIES_ATTENTION_BUCKETS={};
function isSeriesWorkspaceTab(tab){return Object.hasOwn(SERIES_WORKSPACE_TAB_LABELS,tab)}
function seriesPreferredTab(){return 'overview'}
async function readSeriesWorkspaceTab(){return {id:12,title:'示例系列案件',stats:{total:0},attention:{}}}
function openSeriesIntake(){window.intakeOpens=(window.intakeOpens||0)+1}
async function canLeaveSeriesPublicEditor(){return true}
let seriesEditorRowSeed=0;
function invalidateSeriesOverview(){} function scheduleCaseOfflineSnapshot(){}
function renderSeriesChildTable(){
  document.getElementById('seriesChildTableHost').innerHTML='<div class="series-table-wrap" style="height:200px"><table><tbody><tr><td data-series-row-index="0" data-series-column-index="0">匿名主表</td></tr></tbody></table></div>';
  applySeriesCellSelectionStyles();
}function scheduleSeriesMobileLayoutSync(){}function syncSeriesTableStickyOffset(){}function currentSeriesVisibleColumns(){return [{key:'memo'}]}function seriesFilteredItems(){return [{id:1}]}function seriesSelectedCellModels(){return []}function seriesParseAmount(){return NaN}function notifyCaseManagerContext(){}function seriesSelectionRangeLabel(){return 'A1'}function captureSeriesTablePosition(){}function restoreSeriesTablePosition(){}function toast(message){window.lastMessage=message}
function closeSeriesWorkspace(){window.lastAction='back';state.seriesWorkspace=null;$('seriesWorkspace').classList.remove('show')}
function requireOnlineAction(){return true}
function refreshAll(){window.refreshCount=(window.refreshCount||0)+1}
async function api(url,options){
  if (url.endsWith('/public')) {
    window.lastPublicChange=JSON.parse(options.body).changes;
    if (window.failPublic) throw Object.assign(new Error('Internal Server Error'),{status:500});
    return {values:Object.fromEntries(Object.entries(lastPublicChange).map(([k,v])=>[k,v.value]))};
  }
  window.archiveRequests=(window.archiveRequests||[]).concat({url,method:options.method,body:JSON.parse(options.body)});
  if(window.failArchive)throw new Error('暂时无法归档');
}function exportSeriesWorkbook(){window.lastAction='export'}function openSeriesImportHistory(){}function openSeriesBatchPanel(){window.batchOpens=(window.batchOpens||0)+1}function deleteSeries(){}async function flushSeriesTableEditors(){}function closeSeriesFilterPopover(){}function persistSeriesHash(){}function notifySeriesWorkspaceContext(){}function resizeSeriesPublicInlineEditor(){}function activateSeriesLookups(){}function caseContactHub(){return ''}${code} renderSeriesWorkspace();`});
assert.deepEqual(errors, []);
assert.equal(await p.locator('#seriesActionsToggle').count(), 1);
for(const mode of [{width:1440,dark:false},{width:1024,dark:true},{width:700,dark:false},{width:320,dark:true}]){await p.setViewportSize({width:mode.width,height:900});await p.evaluate(dark=>{document.documentElement.classList.toggle('dark-mode',dark);document.documentElement.dataset.theme=dark?'dark':'light'},mode.dark);assert.equal(await p.locator('#seriesWorkspaceTitle').textContent(),'示例系列案件');await p.locator('#seriesActionsToggle').click();assert.equal(await p.locator('#seriesActionsToggle').getAttribute('aria-expanded'),'true');assert.equal(await p.getByRole('menuitem',{name:/导出 Excel/}).count(),1);await p.getByRole('menuitem',{name:/导出 Excel/}).click();assert.equal(await p.evaluate(()=>window.lastAction),'export');assert(await p.locator('#seriesActionsMenu').isHidden());await p.getByRole('tab',{name:'数据'}).click();assert.equal(await p.locator('[data-ribbon-panel]:visible').getAttribute('data-ribbon-panel'),'data');assert(await p.locator('.series-workspace-head').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
const nav=p.locator('.series-view-segments'),navBounds=await nav.boundingBox();
const originalTab=await p.getByRole('button',{name:'子案信息主表',exact:true}).elementHandle();
await p.getByRole('button',{name:'AI 快捷收案',exact:true}).click();
for(const destination of ['系列案中台','系列案公共信息','子案信息主表']) {
  const button=p.getByRole('button',{name:destination,exact:true});
  await button.focus();await button.press('Enter');
  assert.equal(await button.getAttribute('aria-current'),'page');
  assert(await button.evaluate(el=>el===document.activeElement));
  assert.deepEqual(await nav.boundingBox(),navBounds);
  if(destination==='系列案中台') {
    const overview=await p.locator('.series-tab-panel.series-overview').boundingBox();
    const workspace=await p.locator('#seriesWorkspace').boundingBox();
    assert(overview.width>=workspace.width-48);
    await p.getByRole('button',{name:'AI 快捷收案',exact:true}).click();
  }
}
assert(await originalTab.evaluate(el=>el.isConnected));
assert(await p.locator('.series-grid-tools-head').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
const before=(await p.locator('.series-table-wrap').boundingBox()).y;
await p.getByRole('button',{name:'完成编辑'}).click();
assert.equal((await p.locator('.series-table-wrap').boundingBox()).y,before);
await p.getByRole('button',{name:'编辑主表'}).click();
assert.equal((await p.locator('.series-table-wrap').boundingBox()).y,before);
await p.getByRole('tab',{name:'开始'}).click();
assert.equal((await p.locator('.series-table-wrap').boundingBox()).y,before);
}
assert.equal(await p.evaluate(()=>window.intakeOpens),8);
await p.setViewportSize({width:1440,height:900});
const batchButton=p.locator('#seriesSelectionBatch');
assert(await batchButton.isHidden());
await p.evaluate(()=>toggleSeriesChildSelection(1,true));
assert(await batchButton.isVisible());
await batchButton.click();
await p.locator('#seriesActionsToggle').click();
await p.getByRole('menuitem',{name:/批量操作/}).click();
assert.equal(await p.evaluate(()=>window.batchOpens),2);
await p.evaluate(()=>toggleSeriesChildSelection(1,false));
assert(await batchButton.isHidden());
await p.evaluate(()=>{document.documentElement.classList.remove('dark-mode');state.seriesTableClipboard={seriesId:12,source_ids:[1],source_keys:['memo']};applySeriesCellSelectionStyles()});
assert.equal(await p.locator('td.series-copy-top').count(),1);
await p.locator('#seriesFormulaInput').press('Escape');
assert.equal(await p.locator('td.series-copy-top').count(),0);
assert(await p.locator('#seriesCancelClipboard').isHidden());
assert.equal(await p.evaluate(()=>state.seriesTableClipboard),null);
await p.evaluate(()=>{state.seriesTableClipboard={seriesId:12,source_ids:[1],source_keys:['memo']};applySeriesCellSelectionStyles()});
await p.getByRole('button',{name:'取消复制'}).click();
assert.equal(await p.evaluate(()=>state.seriesTableClipboard),null);
await p.getByRole('button',{name:'系列案公共信息',exact:true}).press('Enter');
assert.equal(await p.locator('[data-series-workspace-tab="public"]').getAttribute('aria-current'),'page');
assert.equal(await p.locator('.series-ribbon-tabs').count(),0);
await p.getByRole('button',{name:'子案信息主表',exact:true}).click();
assert.equal(await p.locator('[data-series-workspace-tab="children"]').getAttribute('aria-current'),'page');
assert(await p.getByRole('tab',{name:'数据'}).isVisible());
const rowActions=await p.evaluate(()=>{
  const item={id:12,title:'示例系列案件'};
  const buttons=document.createElement('div');
  const result=[];
  for(const kind of ['ordinary','series']){
    buttons.innerHTML=actionButtons('cases',{...item,case_kind:kind});
    result.push([...buttons.querySelectorAll('button')].map(button=>[button.textContent,button.getAttribute('onclick')]));
  }
  return result;
});
assert.match(rowActions[0][0][0],/^案件中台/);
assert.match(rowActions[0][0][1],/openCaseWorkflows\(12,/);
assert.match(rowActions[1][0][0],/^系列案中台/);
assert.match(rowActions[1][0][1],/openSeriesWorkspace\(12, 'overview'\)/);

const dialog=p.getByRole('dialog',{name:'结案并归档？'});
const openArchive=async()=>{
  await p.locator('#seriesActionsToggle').click();
  await p.getByRole('menuitem',{name:/结案归档/}).click();
  assert(await dialog.isVisible());
  assert(await p.locator('#seriesWorkspace').isVisible());
};
await openArchive();
assert((await dialog.innerText()).includes('仍在办的子案也将一并结案归档'));
await dialog.getByRole('button',{name:'取消'}).click();
assert(await dialog.isHidden());
assert.equal(await p.evaluate(()=>window.archiveRequests),undefined);
await openArchive();
await p.evaluate(()=>{window.failArchive=true});
await dialog.getByRole('button',{name:'确认结案'}).click();
assert(await dialog.isVisible());
assert(await dialog.getByRole('button',{name:'确认结案'}).isEnabled());
assert.equal(await p.evaluate(()=>window.lastMessage),'暂时无法归档');
await p.evaluate(()=>{window.failArchive=false});
await dialog.getByRole('button',{name:'确认结案'}).click();
assert(await dialog.isHidden());
assert(await p.locator('#seriesWorkspace').isHidden());
assert.equal(await p.evaluate(()=>window.refreshCount),1);

await p.evaluate(()=>{
  state.seriesWorkspace={id:41,title:'原系列'};
  archiveSeries();
  state.seriesWorkspace={id:42,title:'另一系列'};
});
await dialog.getByRole('button',{name:'确认结案'}).click();
assert.equal(await p.evaluate(()=>state.seriesWorkspace.id),42);
assert.deepEqual(await p.evaluate(()=>window.archiveRequests),[12,12,41].map(id=>({
  url:'/api/case-manager/series/'+id+'/archive',method:'POST',body:{force:true},
})));
// The public index follows the saved order, even when long and short fields alternate.
await p.emulateMedia({reducedMotion:'reduce'});
await p.evaluate(()=>{
  installSeriesWebLinks($('seriesWorkspace'));
  state.seriesWorkspaceTab='public';
  state.seriesWorkspace={id:43,title:'匿名系列案',current_stage:'审理中',profile:{
    public_field_order:['common_facts','current_stage','common_contract_terms'],
    custom_fields:[{key:'new',label:'原始字段名',value:'1'}],
    public_field_settings:[{key:'current_stage',label:'当前阶段'},{key:'stage_distribution',hidden:true},
      {key:'custom:new',label:'匿名通知 https://example.invalid/'+'长标题'.repeat(35),hidden:false}],
    common_facts:'双方已核对合同与交付记录。'.repeat(400),
    common_contract_terms:'CLAUSE'.repeat(650),
  }};
  $('seriesWorkspace').classList.add('show');
  const body=$('seriesWorkspaceBody');
  body.scrollTop=0;
  body.addEventListener('scroll',syncSeriesPublicIndex);
  renderSeriesWorkspace();
});
assert.equal(await p.locator('.series-public-section h3 a.series-web-link').count(),1);
assert.equal(await p.locator('.series-public-index a').count(),0);
assert.deepEqual(await p.evaluate(()=>seriesWebLinks('（https://example.invalid/a(b)?c=1&d=2#x），www.example.org。 user@www.example.org javascript:alert(1)').map(link=>link.href)),['https://example.invalid/a(b)?c=1&d=2#x','https://www.example.org/']);
const publicFields=p.locator('.series-public-grid > [data-series-public-field-key]');
const indexButtons=p.locator('.series-public-index button');
assert.equal(await p.locator('[data-series-public-field-key="stage_distribution"]').count(),0);
assert.equal(await indexButtons.filter({hasText:'子案阶段分布'}).count(),0);
assert.deepEqual(await publicFields.evaluateAll(fields=>fields.slice(0,3).map(el=>el.dataset.seriesPublicFieldKey)),
  ['common_facts','current_stage','common_contract_terms']);
assert.deepEqual(await indexButtons.evaluateAll(buttons=>buttons.slice(0,3).map(el=>el.textContent.trim())),
  ['共同基本案情','当前阶段','共同合同条款']);
const stage=publicFields.nth(1).locator('h3');
assert((await stage.boundingBox()).y>p.viewportSize().height);
await indexButtons.nth(1).click();
await p.waitForFunction(()=>{
  const body=document.getElementById('seriesWorkspaceBody').getBoundingClientRect();
  const heading=document.querySelector('.series-public-grid [data-series-public-field-key="current_stage"] h3').getBoundingClientRect();
  const current=document.querySelector('.series-public-index button[aria-current="location"]');
  return heading.top>=body.top-1 && heading.bottom<=body.bottom && current?.textContent.trim()==='当前阶段';
});
assert.equal(await p.locator('.series-public-index [aria-current="location"]').count(),1);
await p.locator('#seriesWorkspaceBody').evaluate(body=>body.scrollTop=0);
await p.waitForFunction(()=>document.querySelector('.series-public-index button')?.getAttribute('aria-current')==='location');
for(const width of [1440,320]){
  await p.setViewportSize({width,height:900});
  const long=indexButtons.filter({hasText:'匿名通知'});
  assert((await long.getAttribute('title')).endsWith('长标题'));
  assert(await long.evaluate(button=>button.offsetHeight<52 && button.offsetWidth<=button.parentElement.clientWidth));
  const rects=await publicFields.evaluateAll(fields=>fields.map(el=>el.getBoundingClientRect().toJSON()));
  for(let i=1;i<rects.length;i++){
    assert(rects[i].top>=rects[i-1].bottom-1 && Math.abs(rects[i].left-rects[0].left)<1,
      'Public fields must stay in a single column at '+width);
  }
  assert(await p.locator('#seriesWorkspaceBody, .series-public-grid, .series-public-section p')
    .evaluateAll(elements=>elements.every(el=>el.scrollWidth<=el.clientWidth+1)), 'Public text overflows at '+width);
}
// An alias is separate from the stored field name. A failed write must leave both inputs intact.
await p.setViewportSize({width:1440,height:900});
const custom=p.locator('[data-series-public-field-key="custom:new"]');
await p.evaluate(async()=>{
  await openSeriesCustomFieldEditor('new');
  $('seriesCustomFieldValue').focus();
  await new Promise(requestAnimationFrame);
});
assert.equal(await p.evaluate(()=>document.activeElement.id),'seriesCustomFieldValue');
assert.equal(await p.locator('#seriesCustomFieldLabel').count(),1);
assert.equal(await custom.locator('h3').textContent(),'编辑自定义字段');
await p.locator('#seriesCustomFieldValue').fill('2');
await custom.getByText('保存',{exact:true}).click();
const edit=await p.evaluate(()=>window.lastPublicChange);
assert.deepEqual(Object.keys(edit),['custom:new']);
assert.deepEqual(edit['custom:new'].value,{key:'new',label:'原始字段名',value:'2'});
await custom.locator('h3 button').click();
await p.locator('#seriesCustomFieldLabel').fill('材料链接');
await p.locator('#seriesCustomFieldValue').fill('3');
await p.evaluate(()=>{window.failPublic=true});
await custom.getByText('保存',{exact:true}).click();
assert.match(await p.evaluate(()=>window.lastMessage),/输入已保留/);
assert.equal(await p.locator('#seriesCustomFieldLabel').inputValue(),'材料链接');
assert.equal(await p.locator('#seriesCustomFieldValue').inputValue(),'3');
await p.evaluate(()=>{window.failPublic=false});
await custom.getByText('保存',{exact:true}).click();
assert.equal(await indexButtons.filter({hasText:'材料链接'}).count(),1);
assert.equal(await custom.locator('p').innerText(),'3');
assert.equal(await p.evaluate(()=>state.seriesWorkspace.profile.custom_fields[0].label),'原始字段名');
await p.getByText('新增自定义字段',{exact:true}).click();
await p.locator('#seriesCustomFieldLabel').fill('记录二');
await p.locator('#seriesCustomFieldValue').fill('独立内容');
await p.locator('.series-public-inline-edit').getByText('保存',{exact:true}).click();
assert.equal(await p.evaluate(()=>state.seriesWorkspace.profile.custom_fields.length),2);
await p.evaluate(()=>{
  state.seriesSideSession={publicFields:{},workspace:state.seriesWorkspace};
  renderSeriesWorkspace();
});
assert.equal(await p.locator('#seriesActionsMenu').getByText('结案归档').count(),0);
await p.evaluate(()=>closeSeriesSide());
assert.equal(await p.locator('#seriesActionsMenu').getByText('结案归档').count(),1);
assert.deepEqual(errors,[]);await b.close();console.log(engine.name()+': title switching, stable table position, clipboard cancellation and public index layouts passed');}})().catch(e=>{console.error(e);process.exit(1)});
