const fs=require('fs'),assert=require('assert'),acorn=require('acorn');
const browsers=require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const source=fs.readFileSync('frontend/app.js','utf8'),tree=acorn.parse(source,{ecmaVersion:'latest'});
const names=['ensureAskCaseFilePicker','updateAskCaseFilePickerStage','openAskCaseFilePicker','closeAskCaseFilePicker','renderAskCaseChoices','selectAskCaseForFiles','loadAskTreeChildren','renderAskCaseFileTree','askTreeRow','toggleAskCaseWholeFolder','updateAskCaseFilePickerCount','confirmAskCaseFiles','toggleAskCaseFile','findAskTreeItem','filterAskCaseFilePicker','renderAskCaseSearchResults','askCaseFilePickerBack','removeAskSelectedFile'];
const declarations=names.map(name=>{const n=tree.body.find(n=>n.type==='FunctionDeclaration'&&n.id.name===name);assert(n,name);return source.slice(n.start,n.end)}).join('\n');
(async()=>{
 const engine=process.env.STELLA_UI_ENGINE || 'chromium';
 const browser=await browsers[engine].launch(engine==='chromium'?{headless:true,channel:'chrome'}:{headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:900}});let request, holdPrepare, truncatePrepare=false;
 const caseTitle='匿名案件 · 建设工程施工合同纠纷';
 const quotedName="当事人's 案件材料.txt";
 await page.route('http://fixture.test/**',async route=>{const url=new URL(route.request().url());
  if(url.pathname==='/')return route.fulfill({contentType:'text/html',body:'<meta charset="utf-8"><button id="fixture-open" onclick="openAskCaseFilePicker()">添加案件文件</button><select id="ask-model-select"><option value="deepseek-flash">vision</option></select>'});
  if(url.pathname.endsWith('/case-lookup'))return route.fulfill({json:{items:[
    {id:7,title:caseTitle,case_type:'建设工程施工合同纠纷',case_numbers:[{case_no:'（2026）某民初100号'}],folder_bound:true,updated_at:'2026-12-01'},
    {id:8,title:'匿名案件 · 执行异议之诉',case_type:'执行异议之诉',folder_bound:true},
    {id:9,title:'匿名案件 · 劳动争议',case_type:'劳动争议',folder_bound:true},
    ...Array.from({length:9},(_,i)=>({id:20+i,title:'匿名案件 · 合同纠纷 '+(i+1),case_type:'合同纠纷',folder_bound:true})),
    {id:10,title:'未绑定案件',folder_bound:false},
  ]}});
  if(url.pathname.endsWith('/list') || url.pathname.endsWith('/search'))return route.fulfill({json:{items:[
    {name:'匿名.txt',path:'匿名.txt',ai_supported:true,is_directory:false},
    {name:quotedName,path:quotedName,ai_supported:true,is_directory:false},
    {name:'暂不支持.xlsx',path:'暂不支持.xlsx',ai_supported:false,is_directory:false},
  ]}});
  if(url.pathname.endsWith('/ai/prepare')){
    request=route.request().postDataJSON();
    if(holdPrepare) {
      const notify=holdPrepare; holdPrepare=null;
      await new Promise(resolve=>notify(resolve));
    }
    const paths=request.paths[0]==='__CASE_ROOT__'?['匿名.txt',quotedName]:request.paths;
    return route.fulfill({json:{files:(truncatePrepare?paths.slice(0,1):paths).map(path=>({path,name:path})),consent_required:[],truncated:truncatePrepare}});
  }
  return route.fulfill({json:{}});
 });
 await page.goto('http://fixture.test/');
 for(const path of ['frontend/apex-design-tokens.css','frontend/style.css','frontend/apex-case-picker.css']) await page.addStyleTag({path});
 await page.addScriptTag({path:'frontend/apex-case-picker.js'});
 await page.addScriptTag({content:`let askContext=null,askCaseFilePickerState,askCaseFilePickerOpener,askCaseFileSearchTimer;const DEFAULT_AI_ASK_MODEL='deepseek-flash',TAB_TYPES={AI_ASK:'ai'},tabState={tabs:[]};function escapeHtml(v){let e=document.createElement('span');e.textContent=String(v||'');return e.innerHTML}function renderFinderTagDots(){return ''}function renderFinderFolderIcon(){return ''}function showToast(text){window.lastToast=text}function applyAskFilesContext(x){window.lastFiles=x;if(askContext?.caseHub)askContext={...askContext,files:x};return true}function syncAskSourceModeFromSources(){}function startFreshAskConversation(){}function _updateAskContextBar(){}function updateAskSourceModeUI(){}function renderAskSelectedFiles(){}function renderAskHistory(){}function askCurrentFilesContext(){return askContext?.caseHub?askContext.files:window.lastFiles}function confirmArticleTrashAction(){throw Error('视觉模型不应请求OCR授权')}\n`+declarations});
 const dialog=page.getByRole('dialog');
 const search=page.locator('#ask-case-file-search');
 await page.locator('#fixture-open').press('Enter');
 await page.getByRole('option',{name:new RegExp(caseTitle)}).waitFor();
 assert.equal(await page.getByRole('heading',{name:'选择案件',exact:true}).isVisible(),true);
 assert.equal(await page.getByRole('button',{name:'更换案件'}).isVisible(),false);
 assert.equal(await page.locator('#ask-case-file-picker-footer').isVisible(),false);
 assert.equal(await dialog.getByRole('option').count(),12);
 assert.equal(await dialog.locator('.apex-case-picker-list').evaluate(list=>list.scrollHeight>list.clientHeight),true);
 if(process.env.STELLA_CASE_PICKER_SCREENSHOT) await dialog.screenshot({path:process.env.STELLA_CASE_PICKER_SCREENSHOT});
 assert.equal(await page.locator('#ask-case-file-whole-row').isVisible(),false);
 await search.press('ArrowDown');
 await search.press('Enter');
 await page.getByRole('heading',{name:'选择案件文件',exact:true}).waitFor();
 assert.equal(await page.locator('#ask-case-file-case-name').getAttribute('title'),caseTitle);
 assert.equal(await search.getAttribute('role'),null);
 const row=await page.locator('#ask-case-file-whole-row').boundingBox();assert(row.height<100 && row.width>300);
 await page.getByRole('button',{name:'更换案件'}).click();
 await page.getByRole('option',{name:new RegExp(caseTitle)}).waitFor();
 assert.equal(await page.getByRole('button',{name:'更换案件'}).isVisible(),false);
 await search.press('Escape');
 assert.equal(await dialog.isVisible(),false);
 assert.equal(await page.evaluate(()=>document.activeElement.id),'fixture-open');
 await page.setViewportSize({width:320,height:568});
 await page.evaluate(()=>document.body.classList.add('dark-mode'));
 await page.locator('#fixture-open').click();
 await page.getByRole('option',{name:new RegExp(caseTitle)}).click();
 await page.getByRole('checkbox',{name:'使用整个案件文件夹'}).check();
 assert.equal(await page.locator('#ask-case-file-picker-count').innerText(),'已选择整个案件文件夹');
 const bounds=await dialog.boundingBox(); assert(bounds.x>=0 && bounds.x+bounds.width<=320 && bounds.y>=0 && bounds.y+bounds.height<=568, JSON.stringify(bounds));
 await page.locator('#ask-case-file-picker-confirm').click();await page.waitForFunction(()=>window.lastFiles);
 assert.deepEqual(request.paths,['__CASE_ROOT__']);assert.equal(request.model,'deepseek-flash');assert.equal(request.allow_cloud_ocr,false);
 assert.deepEqual(await page.evaluate(()=>window.lastFiles.paths),['__CASE_ROOT__']);assert.equal(await page.evaluate(()=>window.lastFiles.wholeCase),true);

 // Reopening restores the entire-folder choice, which is cleared when an explicit file is selected.
 const confirm=page.locator('#ask-case-file-picker-confirm');
 const whole=dialog.getByRole('checkbox',{name:'使用整个案件文件夹'});
 const quoted=dialog.getByRole('checkbox',{name:new RegExp(quotedName)});
 await page.locator('#fixture-open').press('Enter');
 await quoted.waitFor();
 assert.equal(await whole.isChecked(),true);
 assert.equal(await dialog.getByRole('checkbox',{name:/暂不支持/}).isDisabled(),true);
 await quoted.check();
 assert.equal(await whole.isChecked(),false);
 assert.equal(await page.locator('#ask-case-file-picker-count').innerText(),'已选择 1 个文件');

 // Cancel remains effective when preparation is still in flight.
 const pendingStarted=new Promise(resolve=>{holdPrepare=resolve});
 const pending=page.evaluate(()=>confirmAskCaseFiles());
 const releasePending=await pendingStarted;
 assert.equal(await confirm.isDisabled(),true);
 await dialog.getByRole('button',{name:'取消'}).click();
 releasePending();
 await pending;
 assert.deepEqual(await page.evaluate(()=>window.lastFiles.paths),['__CASE_ROOT__']);

 // Report a partially prepared selection rather than silently attaching one of two checked files.
 await page.locator('#fixture-open').press('Enter');
 await quoted.check();
 await dialog.getByRole('checkbox',{name:/匿名\.txt/}).check();
 truncatePrepare=true;
 await page.evaluate(()=>confirmAskCaseFiles());
 assert.match(await page.evaluate(()=>window.lastToast),/超过处理上限/);
 assert.deepEqual(await page.evaluate(()=>window.lastFiles.paths),['__CASE_ROOT__']);
 assert.equal(await quoted.isChecked(),true);
 truncatePrepare=false;
 await page.evaluate(()=>confirmAskCaseFiles());
 assert.deepEqual(request.paths,[quotedName,'匿名.txt']);
 assert.deepEqual(await page.evaluate(()=>window.lastFiles.paths),[quotedName,'匿名.txt']);
 await page.locator('#fixture-open').press('Enter');
 await quoted.waitFor();
 assert.equal(await quoted.isChecked(),true);
 await search.fill('案件材料');
 await page.getByText(/搜索结果/).waitFor();
 assert.equal(await quoted.isChecked(),true);
 await quoted.uncheck();
 assert.equal(await page.locator('#ask-case-file-picker-count').innerText(),'已选择 1 个文件');

 // Case research keeps its initiating case after all files are removed; general AI retains case switching.
 await search.press('Escape');
 await page.evaluate(title=>{
   askContext={type:'combined',caseHub:true,kinds:['files'],files:{type:'case_files',caseId:7,caseTitle:title,wholeCase:true,paths:['__CASE_ROOT__'],files:[],ocrConsentUntil:Date.now()+3600000}};
   removeAskSelectedFile(0);
 },caseTitle);
 assert.deepEqual(await page.evaluate(()=>({caseId:askContext.files.caseId,paths:askContext.files.paths,consent:askContext.files.ocrConsentUntil})),{caseId:7,paths:[],consent:0});
 await page.locator('#fixture-open').press('Enter');
 await quoted.waitFor();
 assert.equal(await dialog.getByRole('button',{name:'更换案件'}).isVisible(),false);
 assert.equal(await page.locator('#ask-case-file-picker-step').isVisible(),false);
 assert.equal(await dialog.getByRole('option').count(),0);
 await quoted.check();
 await confirm.click();
 await dialog.waitFor({state:'hidden'});
 assert.deepEqual(await page.evaluate(()=>({caseId:askContext.files.caseId,paths:askContext.files.paths})),{caseId:7,paths:[quotedName]});
 await browser.close();console.log('whole case folder picker passed');
})().catch(error=>{console.error(error);process.exit(1)});
