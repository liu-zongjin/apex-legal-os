const fs=require('node:fs'),assert=require('node:assert/strict'),acorn=require('acorn');
const {chromium}=require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const source=['ai-answer-rendering','ai-conversations','ai-panel-and-case-presets']
 .map(name=>fs.readFileSync(`frontend/app-source/${name}.js`,'utf8')).join('\n');
const tree=acorn.parse(source,{ecmaVersion:'latest'});
const names=['openAskCaseCitationPreview','syncAskConversationView','closeCaseHubPresetPicker'];
const code=names.map(name=>{const node=tree.body.find(n=>n.type==='FunctionDeclaration'&&n.id.name===name);assert(node);return source.slice(node.start,node.end)}).join('\n');
(async()=>{
 const browser=await chromium.launch({headless:true}),page=await browser.newPage();
 try {
 await page.setContent('<div id="ask-chat-area"><section id="ask-case-hub-library" data-previous-scroll="0"></section></div><button type="button" data-case-hub-toggle aria-expanded="true">预置问题</button><button id="ask-send-btn"></button>');
 await page.addStyleTag({path:'frontend/apex-design-tokens.css'});
 await page.addStyleTag({path:'frontend/styles/workspace/ai-controls-and-reading-overrides.css'});
 await page.addScriptTag({content:`let askContext={},askConversationTasks=new Map([['key',{requestId:'r'}]]),askCaseHubVisionCheck=null,askIsLoading=false,askActiveRequestId,askActiveRequestContext,askActiveRequestHistoryKey,askAbortController;function getAskHistoryKey(){return 'key'}function restoreAskDraft(){}function removeAskLoading(){}function showAskLoading(){}function renderAskProgressEvents(){}function showToast(){}window.fetch=async()=>({ok:true,json:async()=>({kind:'docx',paragraphs:[{number:1,text:'无关段落'},{number:2,text:'合同双方约定的付款时间为二零二六年十二月三十一日，具体条款见合同。'}]})});\n`+code});
 await page.evaluate(()=>syncAskConversationView(false));
 assert.equal(await page.locator('#ask-case-hub-library').count(),0);
 assert.equal(await page.locator('[data-case-hub-toggle]').getAttribute('aria-expanded'),'false');
 const opener=page.locator('[data-case-hub-toggle]');
 await opener.focus();
 await page.evaluate(()=>openAskCaseCitationPreview(1,{source:'材料.docx',quote:'合同双方约定的付款时间为二零二六年十二月三十一日，具体条款见合同。'}));
 await page.waitForSelector('dialog .match');assert((await page.locator('dialog .match').innerText()).includes('第2段'));
 await page.locator('dialog [data-close]').click();await page.locator('dialog').waitFor({state:'detached'});
 assert(await opener.evaluate(element=>document.activeElement===element));

 await page.setViewportSize({width:410,height:720});
 const name='匿名案卷/'+ '匿名长文件名'.repeat(20)+'扫描传票.pdf';
 const quote='模型从扫描传票中识读的文字，需和原件核对。'.repeat(25);
 await page.evaluate(async ({name,quote})=>{
   window.fetch=async (url,options)=>{
     const request=JSON.parse(options.body);
     if (url.endsWith('/open')) {
       window.openedOriginal=request.path;
       return new Response('{}');
     }
     window.requestedPreview=request;
     window.previewCalls=(window.previewCalls || 0)+1;
     const canvas=Object.assign(document.createElement('canvas'),{width:500,height:700});
     const blob=await new Promise(resolve=>canvas.toBlob(resolve));
     const headers={'X-Stella-Citation-Status':window.located?'exact_text':'not_found','X-Stella-Citation-Page':'1'};
     if (window.located) headers['X-Stella-Citation-Y']='0.85';
     return new Response(blob,{headers});
   };
   await openAskCaseCitationPreview(1,{source:name,vision:true,locator:'第 7 页（模型视觉识读，待核对）',quote});
 },{name,quote});
 const preview=page.locator('dialog.ask-case-source-preview');
 assert(await preview.getByRole('img',{name:'原件第 1 页'}).isVisible());
 assert.match(await preview.locator('[data-note]').innerText(),/引用记录为第 7 页。当前显示原件第 1 页。未在文字层定位/);
 assert.deepEqual(await page.evaluate(()=>window.requestedPreview),{path:name,page:7,quote:quote.slice(0,700),text_only:true});
 const rect=await preview.boundingBox(),close=await preview.locator('[data-close]').boundingBox();
 assert(Math.abs(rect.x+rect.width/2-205)<=1 && Math.abs(rect.y+rect.height/2-360)<=1);
 assert(close.width>30 && close.x+close.width<=rect.x+rect.width);
 assert((await preview.locator('[data-body]').boundingBox()).height>rect.height/2);
 assert.equal(await preview.locator('[data-quote]').isVisible(),false);
 const pageImage=preview.getByRole('img',{name:'原件第 1 页'});
 const imageUrl=await pageImage.getAttribute('src');
 const frame=preview.locator('iframe');
 assert.equal(await frame.count(),0);
 await preview.getByRole('button',{name:'查看完整 PDF'}).click();
 assert(await frame.isVisible());
 assert((await frame.getAttribute('src')).endsWith('#page=1'));
 await frame.evaluate(element=>{window.fullPdfFrame=element;});
 await preview.getByRole('button',{name:'返回引用页'}).click();
 assert.equal(await frame.isVisible(),false);
 assert.equal(await pageImage.getAttribute('src'),imageUrl);
 assert.match(await preview.locator('[data-note]').innerText(),/未在文字层定位/);
 await preview.getByRole('button',{name:'查看完整 PDF'}).click();
 assert(await frame.evaluate(element=>window.fullPdfFrame===element));
 await preview.getByRole('button',{name:'返回引用页'}).click();
 assert.equal(await page.evaluate(()=>window.previewCalls),1);
 await preview.getByText('查看识读文字（待核对）').click();
 assert(await preview.locator('[data-quote]').isVisible());
 await preview.locator('[data-open]').click();
 assert.equal(await page.evaluate(()=>window.openedOriginal),name);
 await page.keyboard.press('Escape');
 await preview.waitFor({state:'detached'});

 await page.evaluate(async ()=>{
   window.located=true;
   await openAskCaseCitationPreview(1,{source:'合同.pdf',locator:'第 1 页',quote:'合同约定付款。'});
 });
 assert.match(await preview.locator('[data-note]').innerText(),/已在文字层定位引用片段/);
 console.log('case citation preview and preset collapse passed');
 } finally {
   await browser.close();
 }
})().catch(error=>{console.error(error);process.exit(1)});
