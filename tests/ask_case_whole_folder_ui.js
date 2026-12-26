const fs=require('fs'),assert=require('assert'),acorn=require('acorn');
const browsers=require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const source=fs.readFileSync('frontend/app.js','utf8'),tree=acorn.parse(source,{ecmaVersion:'latest'});
const names=['ensureAskCaseFilePicker','updateAskCaseFilePickerStage','openAskCaseFilePicker','closeAskCaseFilePicker','renderAskCaseChoices','selectAskCaseForFiles','loadAskTreeChildren','renderAskCaseFileTree','askTreeRow','toggleAskCaseWholeFolder','updateAskCaseFilePickerCount','confirmAskCaseFiles','toggleAskCaseFile','findAskTreeItem','filterAskCaseFilePicker','renderAskCaseSearchResults','askCaseFilePickerBack','removeAskSelectedFile'];
names.push('askCaseReadMode','askCaseScopeLabel','setAskCaseReadMode','clearAskCaseSelection','toggleAskTreeFolder','locateAskTreeFolder');
const declarations=names.map(name=>{const n=tree.body.find(n=>n.type==='FunctionDeclaration'&&n.id.name===name);assert(n,name);return source.slice(n.start,n.end)}).join('\n');
(async()=>{
 const engine=process.env.STELLA_UI_ENGINE || 'chromium';
 const browser=await browsers[engine].launch({headless:true,executablePath:engine==='webkit'?process.env.STELLA_TEST_WEBKIT_PATH:undefined});
 const page=await browser.newPage({viewport:{width:1440,height:900}});let request, holdPrepare, truncatePrepare=false;
 const caseTitle='匿名案件 · 建设工程施工合同纠纷';
 const quotedName="当事人's 案件材料.txt";
 const longName='庭审记录与证据材料'.repeat(9)+' <副本>.pdf';
 await page.route('http://fixture.test/**',async route=>{const url=new URL(route.request().url());
  if(url.pathname==='/')return route.fulfill({contentType:'text/html',body:'<meta charset="utf-8"><button id="fixture-open" onclick="openAskCaseFilePicker()">添加案件文件</button><select id="ask-model-select"><option value="deepseek-flash">vision</option></select>'});
  if(url.pathname.endsWith('/case-lookup'))return route.fulfill({json:{items:[
    {id:7,title:caseTitle,current_stage:'一审',case_type:'建设工程施工合同纠纷',case_numbers:[{case_no:'（2026）某民初100号'}],folder_bound:true,updated_at:'2026-12-01'},
    {id:8,title:'远舟城市建设发展有限公司与晴川投资管理有限公司、云岚实业有限公司、青屿建筑工程有限公司执行异议之诉',case_type:'执行异议之诉',current_stage:'再审审查',case_numbers:[{case_no:'（2026）某民终320号'},{case_no:'（2025）某民初120号'}],folder_bound:true,updated_at:'2026-11-28'},
    {id:9,title:'云海花园商品房买卖合同纠纷',case_kind:'series',case_type:'商品房买卖合同纠纷',folder_bound:true,updated_at:'2026-11-26',children:[
      {id:11,title:'云海花园商品房买卖合同纠纷 · 甲方子案',current_stage:'仲裁',folder_bound:true,updated_at:'2026-11-25',case_numbers:[{case_no:'（2026）某仲字第216号'}]},
      {id:12,title:'未绑定子案',folder_bound:false}
    ]},
    {id:13,title:'星屿设计工作室与甲方公司服务合同纠纷',case_numbers:[{case_no:'（2026）某民初719号'}],current_stage:'一审',folder_bound:true,updated_at:'2026-11-18'},
    {id:14,title:'林某与安禾商业管理有限公司劳动争议',case_numbers:[{case_no:'（2026）某劳仲字第39号'}],current_stage:'仲裁',folder_bound:true,updated_at:'2026-11-11'},
    {id:15,title:'青山科技有限公司股权转让纠纷',case_numbers:[{case_no:'（2025）某执252号'}],current_stage:'执行',folder_bound:true,updated_at:'2026-11-06'},
    ...Array.from({length:5},(_,i)=>({id:20+i,title:'匿名案件 · 合同纠纷 '+(i+1),case_type:'合同纠纷',folder_bound:true})),
    {id:10,title:'未绑定案件',folder_bound:false},
  ]}});
  if(url.pathname.endsWith('/list') || url.pathname.endsWith('/search'))return route.fulfill({json:{items:[
    {name:'匿名.txt',path:'匿名.txt',ai_supported:true,is_directory:false},
    {name:quotedName,path:quotedName,ai_supported:true,is_directory:false},
    {name:'暂不支持.xlsx',path:'暂不支持.xlsx',ai_supported:false,is_directory:false},
    {name:longName,path:longName,ai_supported:true,kind:'PDF 文稿'},
  ]}});
  if(url.pathname.endsWith('/ai/prepare')){
    request=route.request().postDataJSON();
    if(holdPrepare) {
      const notify=holdPrepare; holdPrepare=null;
      await new Promise(resolve=>notify(resolve));
    }
    const paths=request.paths;
    if(paths.includes('__CASE_ROOT__'))return route.fulfill({json:{ok:true,deferred:true,paths,whole_case:true,files:[]}});
    return route.fulfill({json:{files:(truncatePrepare?paths.slice(0,1):paths).map(path=>({path,name:path})),consent_required:[],truncated:truncatePrepare}});
  }
  return route.fulfill({json:{}});
 });
 await page.goto('http://fixture.test/');
 for(const path of ['frontend/apex-design-tokens.css','frontend/style.css','frontend/apex-case-picker.css','frontend/apex-file-picker.css']) await page.addStyleTag({path});
 await page.addScriptTag({path:'frontend/apex-case-picker.js'});
 await page.addScriptTag({path:'frontend/apex-file-picker.js'});
 await page.addScriptTag({content:'let askPendingLocalFiles=[],askIsLoading=false; function getAskHistoryKey(){return window.historyKey || "fixture";}'});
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
 assert.equal(await dialog.getByText('未绑定子案').count(),0);
 assert.match(await dialog.getByRole('option',{name:/执行异议之诉/}).getAttribute('title'),/某民初120号/);
 for(const width of [320,390,1024,1440]){
   await page.setViewportSize({width,height:width<500?640:900});
   await page.evaluate(dark=>[document.documentElement,document.body].forEach(node=>node.classList.toggle('dark-mode',dark)),width<500);
   assert.deepEqual(await dialog.evaluate(el=>[el,...el.querySelectorAll('.apex-case-picker-head,.apex-case-picker-list,[role=option]')].filter(n=>n.scrollWidth>n.clientWidth+1).map(n=>n.className)),[],String(width));
 }
 if(process.env.STELLA_CASE_PICKER_SCREENSHOT) {
   const path = process.env.STELLA_CASE_PICKER_SCREENSHOT;
   await dialog.screenshot({path});
   await page.evaluate(()=>[document.documentElement,document.body].forEach(node=>node.classList.add('dark-mode')));
   await page.setViewportSize({width:390,height:844});
   await dialog.screenshot({path:path.replace(/\.png$/, '-dark.png'),animations:'disabled'});
   await page.evaluate(()=>[document.documentElement,document.body].forEach(node=>node.classList.remove('dark-mode')));
   await page.setViewportSize({width:1440,height:900});
 }
 await dialog.getByRole('button',{name:'按客户'}).click();
 assert.equal(await page.evaluate(()=>document.activeElement.id),'ask-case-file-search');
 await dialog.getByRole('button',{name:'常用优先'}).click();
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
 const smart=dialog.getByRole('button',{name:'智能检索'}), full=dialog.getByRole('button',{name:'全卷审阅'});
 assert.equal(await smart.getAttribute('aria-pressed'),'true');
 assert.match(await page.locator('#ask-case-read-hint').innerText(),/相对路径和相关片段发送给所选模型/);
 await full.click();
 assert.match(await page.locator('#ask-case-read-hint').innerText(),/费用/);
 await page.getByRole('button',{name:'更换案件'}).click();
 assert.equal(await full.isVisible(),false);
 await page.getByRole('option',{name:/执行异议之诉/}).click();
 await page.getByRole('checkbox',{name:'使用整个案件文件夹'}).check();
 assert.equal(await smart.getAttribute('aria-pressed'),'true');
 await full.press('Enter');
 assert.equal(await page.locator('#ask-case-file-picker-count').innerText(),'已选择整个案件文件夹');
 const bounds=await dialog.boundingBox(); assert(bounds.x>=0 && bounds.x+bounds.width<=320 && bounds.y>=0 && bounds.y+bounds.height<=568, JSON.stringify(bounds));
 await page.locator('#ask-case-file-picker-confirm').click();await page.waitForFunction(()=>window.lastFiles);
 assert.deepEqual(request.paths,['__CASE_ROOT__']);assert.equal(request.model,'deepseek-flash');assert.equal(request.allow_cloud_ocr,false);
 assert.deepEqual(await page.evaluate(()=>window.lastFiles.paths),['__CASE_ROOT__']);assert.equal(await page.evaluate(()=>window.lastFiles.wholeCase),true);
 assert.equal(await page.evaluate(()=>window.lastFiles.caseReadMode),'full');

 // Reopening restores the entire-folder choice, which is cleared when an explicit file is selected.
 const confirm=page.locator('#ask-case-file-picker-confirm');
 const whole=dialog.getByRole('checkbox',{name:'使用整个案件文件夹'});
 const quoted=dialog.getByRole('checkbox',{name:new RegExp(quotedName)});
 await page.locator('#fixture-open').press('Enter');
 await quoted.waitFor();
 assert.equal(await whole.isChecked(),true);
 assert.equal(await full.getAttribute('aria-pressed'),'true');
 assert.equal(await dialog.getByRole('checkbox',{name:/暂不支持/}).isDisabled(),true);
 const longRow=dialog.locator('.apf-row').filter({hasText:longName});
 assert.equal(await longRow.getAttribute('title'),longName);
 assert(await longRow.locator('.apf-name').evaluate(el=>el.clientWidth>0 && el.scrollWidth>el.clientWidth));
 assert(await dialog.evaluate(el=>[el,el.querySelector('.ask-case-file-picker-list')].every(node=>node.scrollWidth<=node.clientWidth+1)));
 assert.equal(await search.evaluate(el=>getComputedStyle(el).backgroundColor),'rgba(0, 0, 0, 0)');
 await dialog.getByText(quotedName,{exact:true}).click();
 assert(await quoted.isChecked());
 assert.equal(await whole.isChecked(),false);
 assert.equal(await full.isVisible(),false);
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
 assert.equal(await page.evaluate(()=>window.lastFiles.caseReadMode),undefined);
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
 // The shortcut runs without a modal. A new chat can have the exact same context object.
 const shortcutStarted=new Promise(resolve=>{holdPrepare=resolve});
 const shortcut=page.evaluate(()=>openAskCaseFilePicker({wholeCase:true}));
 const releaseShortcut=await shortcutStarted;
 await page.evaluate(()=>{window.historyKey='second-chat'});
 releaseShortcut();await shortcut;
 assert.deepEqual(await page.evaluate(()=>window.lastFiles.paths),[quotedName,'匿名.txt']);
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
 await page.close();
 await checkFolderQuestions(browser);
 await browser.close();console.log(engine,'whole case shortcut, mixed folders, reading modes, citations and OCR consent passed');
})().catch(error=>{console.error(error);process.exit(1)});

async function checkFolderQuestions(browser) {
 const page=await browser.newPage({viewport:{width:1440,height:900}});
 page.setDefaultTimeout(8000);
 const forms=[],errors=[],history=[],downloads=[],lists=[],preparations=[];
 const folder=path=>({path,name:path.split('/').pop(),is_directory:true,ai_supported:false});
 const file=path=>({path,name:path.split('/').pop(),is_directory:false,ai_supported:true});
 const treeItems={
   '':[folder('卷一'),folder('卷一补充'),folder('卷二'),{...folder('Stella 办案成果'),ai_excluded:true},file('附件.txt')],
   '卷一':[file('卷一/本证.pdf'),file('卷一/同名.pdf')],
   '卷二':[folder('卷二/子卷'),file('卷二/其他.txt'),file('卷二/同名.pdf')],
   '卷二/子卷':[file('卷二/子卷/函件.txt')],
 };
 let preview,challengeAgain=false;
 page.on('pageerror',error=>errors.push(error.message));
 await page.addInitScript(()=>{if(window===window.top && location.host==='case-ask.test')localStorage.setItem('stella.welcome.dismissed.v1','1')});
 await page.route(/^https?:/,async route=>{
   const request=route.request(),url=new URL(request.url()),path=url.pathname;
   if(url.host!=='case-ask.test')return route.abort();
   if(!path.startsWith('/api/')){
     const file=path==='/'?'frontend/index.html':path.startsWith('/static/')?'frontend/'+path.slice(8):null;
     return file && fs.existsSync(file) ? route.fulfill({path:file}) : route.fulfill({status:404});
   }
   let json={};
   if(path==='/api/ai-ask/history')json={conversations:[]};
   if(path==='/api/ai-ask/history/save'){
     const body=request.postDataJSON();history.push(body);json={version:body.version+1};
   }
   if(path==='/api/ai-ask-models')json={default_model:'deepseek-flash',groups:[{provider:'deepseek',label:'测试模型',models:[{value:'deepseek-flash',label:'测试模型'}]}]};
   if(path==='/api/ai-providers/deepseek/balance')json={ok:true,balance:2,currency:'CNY'};
   if(path==='/api/skills')json={skills:[]};
   if(path==='/api/articles')json={items:[],articles:[],total:0,has_more:false};
   if(path==='/api/search-providers')json={selected:'builtin',providers:[]};
   if(path==='/api/ai-ask/presets')json={presets:[]};
   if(path==='/api/preferences/case-search-source')json={value:'mcp'};
   if(path.endsWith('/case-lookup'))json={items:[
     {id:7,title:'匿名测试案',folder_bound:true},
     {id:8,title:'未绑定案件',folder_bound:false},
   ]};
   if(path.endsWith('/local-files/list')){
     const parent=url.searchParams.get('path')||'';
     lists.push(parent);
     json={items:treeItems[parent]||[]};
   }
   if(path.endsWith('/local-files/search')){
     json={items:Object.values(treeItems).flat().filter(item=>item.name.includes(url.searchParams.get('q')))};
   }
   if(path.endsWith('/local-files/ai/prepare')){
     const body=request.postDataJSON(),paths=body.paths;
     preparations.push({path,...body});
     json={ok:true,deferred:true,paths,whole_case:paths.includes('__CASE_ROOT__'),files:[]};
   }
   if(path.endsWith('/local-files/citation-page')){
     preview=request.postDataJSON();
     return route.fulfill({contentType:'image/png',headers:{'X-Stella-Citation-Page':'3'},
       body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=','base64')});
   }
   if(path==='/api/download-center/records' && request.method()==='POST'){
     downloads.push(request.postDataJSON());
     json={...downloads.at(-1),id:'7'.repeat(32),status:'preparing'};
   }
   if(path.startsWith('/api/download-center/records/') && path.endsWith('/file')){
     if(request.method()==='POST')json={id:'7'.repeat(32),status:'completed',name:'案件知识包.zip',category:'ai'};
     else return route.fulfill({contentType:'application/zip',body:'fixture'});
   }
   if(path==='/api/ask-combined' || path.endsWith('/local-files/ask') || path==='/api/case-hub/knowledge-pack'){
     const body=new Response(request.postDataBuffer(),{headers:{'Content-Type':request.headers()['content-type']}});
     const form=Object.fromEntries(await body.formData());
     forms.push({path,...form});
     const source=JSON.parse(form.paths).includes('卷一/')?'卷一/本证.pdf':'证据/匿名合同.pdf';
     if(!form.case_ocr_grant || challengeAgain)return route.fulfill({status:409,json:{detail:{
       code:'CASE_OCR_CONSENT_REQUIRED',grant:'anonymous-grant',files:[{name:source,pages:[1,3]}],
     }}});
     if(path.endsWith('knowledge-pack'))return route.fulfill({contentType:'application/zip',body:'fixture'});
     const text='智能检索，未通读全卷。检索已缓存正文 22 份。';
     json={answer:'请核对租金原文【依据1】。',warnings:[text,'本次仅查阅 2 份文件。'],research_trace:[text,'按问题选取材料'],
       file_reading:{mode:'smart',complete:false,discovered:186,opened:2,skipped_pages:3,partial_pages:1,ocr_pages:form.case_ocr_grant==='declined'?0:2},
       cited_sources:[{id:'file-1',source_type:'local_file',case_id:7,source,title:source.split('/').pop(),locator:'第 3 页',quote:'租金'}]};
   }
   return route.fulfill({json});
 });
 await page.goto('http://case-ask.test/');
 // Wait for workspace restoration before opening a case, including on slower WebKit runs.
 await page.waitForFunction(()=>typeof openCaseHubKnowledge==='function' && appStartupComplete);
 await page.evaluate(()=>openCaseHubKnowledge(7,'匿名测试案','knowledge_only'));
 await page.locator('#ask-panel.open').waitFor();
 assert.deepEqual(await page.evaluate(()=>[...askEffectiveSources().kinds]), ['knowledge']);
 assert.equal(await page.evaluate(()=>Boolean(askCurrentFilesContext())),false);
 await page.evaluate(()=>openCaseHubKnowledge(7,'匿名测试案'));
 await page.waitForFunction(()=>document.getElementById('ask-model-select')?.value==='deepseek-flash');
 const chip=page.locator('.ask-case-scope'),input=page.locator('#ask-input'),send=page.locator('#ask-send-btn');
 const consent=page.getByRole('alertdialog',{name:/云端 OCR/});
 const accept=consent.getByRole('button',{name:'仅本次允许'});
 const finished=()=>page.waitForFunction(()=>!askConversationTasks.size);
 const ask=async (text,source='证据/匿名合同.pdf')=>{
   await input.fill(text);await send.click();await consent.waitFor();
   assert((await consent.innerText()).includes(source+'（第 1、3 页）'));
 };
 await chip.waitFor();
 assert.match(await chip.innerText(),/智能检索/);
 assert.match(await page.locator('.ask-welcome p').innerText(),/所选模型.*相对路径和相关片段/);
 await page.evaluate(()=>{askContext.files.ocrConsentUntil=Date.now()+3600000;});
 await ask('月租金是多少？');
 await accept.click();await finished();
 assert.equal(forms.length,2);assert.equal(forms[0].path,'/api/ask-combined');
 assert.equal(forms[0].case_read_mode,'smart');assert.equal(forms[0].allow_cloud_ocr,'false');
 assert.equal(forms[0].paths,'["__CASE_ROOT__"]');assert(!forms[0].case_ocr_grant);
 assert.deepStrictEqual(forms[1],{...forms[0],case_ocr_grant:'anonymous-grant'});
 assert(!JSON.stringify(history).includes('anonymous-grant'));
 assert.equal(history.at(-1).records.length,2);
 assert.match(history.at(-1).records[1].content,/智能检索，未通读全卷.*可处理 186 份，调阅 2 份，1 页仅部分识读，2 页未识读，云端 OCR 2 页/);
 assert.equal(history.at(-1).records[1].content.includes('检索已缓存正文'),false);
 assert.match(history.at(-1).records[1].reasoning,/检索已缓存正文/);
 assert.match(await page.locator('#ask-chat-area').innerText(),/本次仅查阅 2 份文件/);
 await page.getByRole('button',{name:/证据\/匿名合同.pdf · 第 3 页/}).first().press('Enter');
 await page.locator('.ask-case-source-preview img').waitFor().catch(async error=>{
   console.error('preview', preview, errors, await page.locator('.ask-case-source-preview').allInnerTexts());
   throw error;
 });
 assert.equal(preview.path,'证据/匿名合同.pdf');assert.equal(preview.page,3);
 await page.locator('.ask-case-source-preview [data-close]').click();
 await ask('还有哪些相关材料？');
 await consent.getByRole('button',{name:'跳过这些页'}).click();await finished();
 assert.equal(forms.length,4);assert(!forms[2].case_ocr_grant);
 assert.equal(forms[3].case_ocr_grant,'declined');

 // A case-hub scope supports both modes, including the knowledge-pack export.
 await chip.click();
 await page.getByRole('button',{name:'全卷审阅',exact:true}).click();
 await page.locator('#ask-case-file-picker-confirm').click();
 await page.locator('#ask-case-file-picker.open').waitFor({state:'hidden'});
 assert.match(await chip.innerText(),/全卷审阅/);
 assert.equal(await page.evaluate(()=>!!currentAskWorkspaceTab().data.freshStart),false);
 await page.locator('[data-case-hub-toggle]').click();
 await page.locator('[data-case-hub-category="preparation"]').click();
 await page.locator('[data-case-hub-preset="knowledge-pack"]').click();
 await send.click();await accept.click();
 await page.waitForFunction(()=>!document.getElementById('ask-send-btn').disabled);
 assert.equal(downloads.length,1);
 assert.equal(forms[4].path,'/api/case-hub/knowledge-pack');assert.equal(forms[4].case_read_mode,'full');
 assert.deepStrictEqual(forms[5],{...forms[4],case_ocr_grant:'anonymous-grant'});
 await page.locator('[data-dismiss]').first().click();

 // The dedicated file route also sends the mode. A second challenge cannot trigger an automatic loop.
 await page.evaluate(()=>{askContext=askContext.files;askSourceMode='local_only';startFreshAskConversation();renderAskHistory();});
 challengeAgain=true;
 await ask('请通读案卷');await accept.click();await finished();
 assert.equal(forms.length,8);assert.equal(forms[6].path,'/api/case-manager/cases/7/local-files/ask');
 assert.equal(forms[6].case_read_mode,'full');
 assert.match(await page.locator('#ask-chat-area').innerText(),/需重新确认扫描页/);
 await page.evaluate(key=>openAskHistoryEntry(encodeURIComponent(key)),forms[0].history_key);
 assert.match(await chip.innerText(),/智能检索/);
 await ask('检索扫描件');
 await page.evaluate(()=>createNewAskConversation());
 await accept.click();await finished();
 assert.equal(forms.length,9,'the grant must not follow a changed conversation');
 await ask('停止读取扫描件');
 await page.evaluate(()=>stopAskTask());
 await consent.waitFor({state:'hidden'});await finished();
 assert.equal(forms.length,10,'stopping with consent pending must not send a retry');
 assert.match(await page.locator('#ask-chat-area').innerText(),/任务已停止/);

 // File numbers identify source spans, not positions in the filtered list of cards.
 await page.evaluate(()=>{
   const file={id:'file-7',source_type:'local_file',case_id:7,source:'证据/同名合同.pdf',title:'同名合同.pdf',locator:'第 3 页'};
   const area=document.getElementById('ask-chat-area');
   _renderOneMessage(area,{id:'sparse',role:'ai',content:'[FILE:1] [FILE:7] [WEB:1]',citedSources:[
     file,{id:'web-1',source_type:'public_web',title:'匿名网页',url:'https://example.test/notice'},
   ]});
   _renderOneMessage(area,{id:'uncited',role:'ai',content:'仅供核对',sources:[file]});
 });
 const refs=page.locator('[data-msg-id="sparse"] .ask-file-ref');
 await refs.first().click();
 assert.equal(await page.locator('.ask-cited-flash').count(),0);
 await refs.nth(1).click();
 assert.equal(await page.locator('.ask-cited-flash[data-cite-id="file-7"]').count(),1);
 await refs.last().click();
 await page.locator('.ask-cited-flash[data-cite-id="web-1"]').waitFor();
 await page.locator('[data-msg-id="uncited"] .ask-source-tag').click();
 await page.locator('.ask-case-source-preview img').waitFor();
 assert.equal(preview.path,'证据/同名合同.pdf');assert.equal(preview.page,3);
 await page.locator('.ask-case-source-preview [data-close]').click();
 await page.evaluate(()=>setAskSourceMode('direct_ai'));
 assert.equal(await chip.count(),0);
 challengeAgain=false;
 await checkMixedScope(page,{forms,history,lists,preparations,downloads,ask,accept,send,finished});
 assert.deepEqual(errors,[]);
}

async function checkMixedScope(page,{forms,history,lists,preparations,downloads,ask,accept,send,finished}) {
 const picker=page.locator('#ask-case-file-picker'),search=picker.locator('#ask-case-file-search');
 const edit=page.locator('#ask-edit-case-files'),whole=page.locator('#ask-use-whole-case');
 const clear=picker.locator('#ask-case-file-picker-clear'),ok=picker.locator('#ask-case-file-picker-confirm');
 const box=path=>picker.locator('.ask-file-picker-row[data-path="'+path+'"] input[type=checkbox]');
 const expand=path=>picker.locator('button.ask-folder-open[data-path="'+path+'"]').click();
 const partial=path=>box(path).evaluate(input=>input.indeterminate);
 const submit=async()=>{await ok.click();await picker.waitFor({state:'hidden'})};
 const scope=()=>page.evaluate(()=>askCurrentFilesContext());
 const mixed=['卷一/','卷二/子卷/','附件.txt'];
 const samePaths=(actual,expected=mixed)=>assert.deepStrictEqual([...actual].sort(),[...expected].sort());
 const checkScope=files=>{
   assert.equal(files.wholeCase,false);assert.equal(files.caseReadMode,'smart');
   samePaths(files.paths);samePaths(files.files.map(file=>file.path));
   samePaths(files.files.filter(file=>file.is_directory).map(file=>file.path),mixed.slice(0,2));
   assert.equal(files.files.find(file=>file.path==='卷二/子卷/').name,'子卷');
   assert(!files.allowCloudOcr);assert(!files.ocrConsentUntil);
 };
 const checkRequests=(start,route,mode,paths)=>{
   const [first,retry]=forms.slice(start);
   assert.equal(forms.length,start+2);
   assert.equal(first.path,route);assert.equal(first.case_read_mode,mode);
   assert.equal(first.allow_cloud_ocr,'false');assert(!first.case_ocr_grant);
   samePaths(JSON.parse(first.paths),paths);
   assert.deepStrictEqual(retry,{...first,case_ocr_grant:'anonymous-grant'});
 };

 // A shortcut without a bound case only needs the case chooser. Neither shortcut loads the file tree.
 const before=lists.length;
 await page.evaluate(()=>{askContext=null;setAskSourceMode('local_only')});
 await page.locator('#ask-files-btn').click();await page.locator('#ask-whole-case-btn').click();
 await picker.getByRole('option',{name:/匿名测试案/}).waitFor();
 assert.equal(await picker.getByRole('option').count(),1);
 await picker.getByRole('option',{name:/匿名测试案/}).click();
 await page.waitForFunction(()=>askCurrentFilesContext()?.wholeCase);
 assert.equal(lists.length,before);
 assert.deepStrictEqual(preparations.at(-1).paths,['__CASE_ROOT__']);
 assert.equal(preparations.at(-1).path,'/api/case-manager/cases/7/local-files/ai/prepare');
 assert.equal((await scope()).caseReadMode,'smart');

 await edit.click();await clear.click();assert(await ok.isDisabled());
 assert(await box('Stella 办案成果').isDisabled());
 const firstFolder=picker.locator('button.ask-folder-open[data-path="卷一"]');
 await firstFolder.press('ArrowRight');
 await box('卷一/本证.pdf').waitFor();
 assert(await firstFolder.evaluate(el=>el===document.activeElement));
 assert(!await box('卷一').isChecked());
 await page.keyboard.press('ArrowDown');
 assert(await box('卷一/本证.pdf').evaluate(el=>el===document.activeElement));
 await page.keyboard.press('Space');
 assert(await partial('卷一'));
 await firstFolder.press('ArrowLeft');
 assert.equal(await box('卷一/本证.pdf').count(),0);
 await firstFolder.press('ArrowRight');
 assert(await box('卷一/本证.pdf').isChecked());
 await box('卷一').click();
 assert(await box('卷一').isChecked());assert(!await partial('卷一'));
 assert(await box('卷一/本证.pdf').isChecked());assert(await box('卷一/本证.pdf').isDisabled());
 assert(!await box('卷一补充').isChecked());assert(await box('卷一补充').isEnabled());

 // Selecting a search result must not enumerate it. The independent open button locates the directory.
 const listed=lists.length;
 await search.fill('同名');
 await box('卷二/同名.pdf').waitFor();
 assert.deepStrictEqual(await picker.locator('.apf-detail').allTextContents(),['卷一','卷二']);
 assert(await box('卷一/同名.pdf').isDisabled());
 assert(!await box('卷二/同名.pdf').isChecked());
 await search.fill('子卷');await box('卷二/子卷').check();
 assert.equal(lists.length,listed);
 await expand('卷二/子卷');await box('卷二/子卷/函件.txt').waitFor();
 assert.equal(await search.inputValue(),'');assert(await partial('卷二'));
 assert(await box('卷二/子卷/函件.txt').isChecked());assert(await box('卷二/子卷/函件.txt').isDisabled());
 assert(!await box('卷二/其他.txt').isChecked());
 await box('附件.txt').check();
 assert.equal(await picker.locator('[data-case-read-mode="smart"]').getAttribute('aria-pressed'),'true');
 assert.match(await picker.locator('#ask-case-file-picker-count').innerText(),/2 个文件夹、1 个文件/);
 await page.setViewportSize({width:320,height:568});
 const blocked=await picker.locator('#ask-case-file-picker-footer button,[data-case-read-mode]').evaluateAll(buttons=>
   buttons.filter(button=>{
     const {left,top,width,height,right,bottom}=button.getBoundingClientRect();
     return left<0 || right>innerWidth || top<0 || bottom>innerHeight ||
       !button.contains(document.elementFromPoint(left+width/2,top+height/2));
   }).map(button=>button.textContent));
 assert.deepStrictEqual(blocked,[],'all review and confirmation controls must remain reachable on narrow screens');
 await submit();
 await page.setViewportSize({width:1440,height:900});
 samePaths(preparations.at(-1).paths);assert.equal(preparations.at(-1).allow_cloud_ocr,false);
 checkScope(await scope());

 // Cancelling a draft leaves the committed scope and mode intact.
 const prepared=preparations.length;
 await edit.click();assert(await box('卷一').isChecked());assert(await box('附件.txt').isChecked());
 assert(await partial('卷二'));await expand('卷二');assert(await box('卷二/子卷').isChecked());
 await picker.locator('[data-case-read-mode="full"]').click();await clear.click();
 assert(await ok.isDisabled());await picker.getByRole('button',{name:'取消',exact:true}).click();
 assert.equal(preparations.length,prepared);checkScope(await scope());

 // Simulate an old permission. Both the request and history must ignore it.
 await page.evaluate(()=>Object.assign(askCurrentFilesContext(),{allowCloudOcr:true,ocrConsentUntil:Date.now()+3600000}));
 const start=forms.length;
 await ask('仅查询所选目录及附件','卷一/本证.pdf');await accept.click();await finished();
 checkRequests(start,'/api/ask-combined','smart',mixed);
 assert(!JSON.stringify(history).includes('anonymous-grant'));
 checkScope(history.at(-1).records.at(-1).askContext.files);
 await page.getByRole('button',{name:'取消 子卷',exact:true}).click();
 samePaths((await scope()).paths,['卷一/','附件.txt']);
 const listedBeforeShortcut=lists.length;
 await whole.click();await page.waitForFunction(()=>askCurrentFilesContext()?.wholeCase);
 assert.deepStrictEqual((await scope()).paths,['__CASE_ROOT__']);
 assert.deepStrictEqual(preparations.at(-1).paths,['__CASE_ROOT__']);
 assert.equal(lists.length,listedBeforeShortcut);
 await page.evaluate(key=>openAskHistoryEntry(encodeURIComponent(key)),forms[start].history_key);
 checkScope(await scope());
 await page.getByRole('button',{name:'取消 卷一',exact:true}).click();
 await page.getByRole('button',{name:'取消 子卷',exact:true}).click();
 const remaining=await scope();
 assert.deepStrictEqual(remaining.paths,['附件.txt']);assert(!remaining.caseReadMode);
 assert(!remaining.allowCloudOcr);assert(!remaining.ocrConsentUntil);

 // Case Hub exports must keep the narrowed scope and explicit review mode on the one-time OCR retry.
 await page.evaluate(()=>openCaseHubKnowledge(7,'匿名测试案'));
 await edit.click();await clear.click();
 await box('卷一').check();await box('附件.txt').check();
 await picker.locator('[data-case-read-mode="full"]').click();await submit();
 const pack=forms.length,priorDownloads=downloads.length;
 await page.locator('[data-case-hub-toggle]').click();
 await page.locator('[data-case-hub-category="preparation"]').click();
 await page.locator('[data-case-hub-preset="knowledge-pack"]').click();
 await send.click();await accept.click();await page.waitForFunction(()=>!document.getElementById('ask-send-btn').disabled);
 assert.equal(downloads.length,priorDownloads+1);
 checkRequests(pack,'/api/case-hub/knowledge-pack','full',['卷一/','附件.txt']);
}
