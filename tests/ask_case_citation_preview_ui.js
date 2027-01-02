const fs=require('node:fs'),assert=require('node:assert/strict'),acorn=require('acorn');
const {chromium,webkit}=require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const source=['ai-markdown','ai-answer-rendering','ai-conversations','ai-panel-and-case-presets','statistics-navigation-and-shared-ui']
 .map(name=>fs.readFileSync(`frontend/app-source/${name}.js`,'utf8')).join('\n');
const tree=acorn.parse(source,{ecmaVersion:'latest'});
const names=['openAskCaseCitationPreview','syncAskConversationView','closeCaseHubPresetPicker','appendAskCitationReview'];
names.push('_renderOneMessage','getAskArtifactPresentation','normaliseCaseDatabaseCitation','renderAskMarkdown',
  'getWikiCaseSource','getAskCitationClaim','openAskCitationSource','escapeHtml','setAskCitationsExpanded');
const code=names.map(name=>{const node=tree.body.find(n=>n.type==='FunctionDeclaration'&&n.id.name===name);assert(node);return source.slice(node.start,node.end)}).join('\n');
async function checkCitationReview(page) {
 await page.route(/^https?:/, route=>route.abort());
 await page.addStyleTag({content:fs.readFileSync('frontend/style.css','utf8').replace(/@import[^;]+;/g,'')});
 await page.addStyleTag({path:'frontend/user-memory.css'});
 await page.addScriptTag({content:'const askHistorySaveQueues=new Map();'});
 await page.evaluate(()=>{
   document.body.innerHTML='<section class="ask-panel open fullscreen" id="ask-panel"><div class="ask-chat-area" id="ask-chat-area"></div></section>';
   window.reviewRecord={id:'reply-1',role:'ai',content:'合同约定了付款期限【依据1】。',noMemory:false,
     contextUsage:{enabled:true,history_key:'key',private_context:false,items:[]},
     citedSources:[{source_type:'local_file',case_id:3,id:'file-1',source:'材料/'+'匿名补充协议'.repeat(15)+'.docx',
       review_key:'a'.repeat(64),evidence_roles:['合同约定'],quote:'甲方应在交货后三日内付款。',
       review_check:'请核对凭证 <img>。'}]};
   window.requests=[];
   window.fetch=async (url,options)=>{
     const body=JSON.parse(options.body);
     requests.push({url,method:options.method,body});
     if (url.endsWith('/citation-preview')) return Response.json({kind:'docx',paragraphs:[{number:1,text:body.quote}]});
     if (window.rejectReview) return Response.json({detail:'原回答、案件或引文已变化，请重新打开回答核对'},{status:409});
     return Response.json({id:7,version:1});
   };
   _renderOneMessage(document.getElementById('ask-chat-area'),{...reviewRecord,noMemory:true});
 });
 assert.equal(await page.locator('.ask-citation-review button').count(),0);
 const panel=page.locator('.ask-citation-review');
 const card=page.locator('.ask-cited-card');
 const note=panel.locator('textarea[name=note]');
 const repeat=panel.locator('input[name=repeat]');
 const submit=panel.locator('button[type=submit]');
 const status=panel.locator('[role=status]');
 const draft='这段是付款义务，请核对实际流水。';
 for (const dark of [false,true]) {
   await page.setViewportSize({width:375,height:740});
   await page.evaluate(dark=>{
     document.body.classList.toggle('dark-mode',dark);
     document.documentElement.dataset.theme=dark?'dark':'light';
     const area=document.getElementById('ask-chat-area');
     area.replaceChildren();
     requests.length=0;
     window.rejectReview=dark;
     _renderOneMessage(area,reviewRecord);
   },dark);
   assert.match(await card.locator('.ask-citation-roles').innerText(),/合同约定/);
   assert.match(await card.locator('.ask-citation-check').innerText(),/核对凭证 <img>/);
   assert.equal(await card.locator('img').count(),0);
   await card.press('Enter');
   await page.locator('dialog .match').waitFor();
   await page.locator('dialog [data-close]').click();
   await page.locator('dialog').waitFor({state:'detached'});
   assert.equal(await page.evaluate(()=>requests[0].body.path===reviewRecord.citedSources[0].source),true);
   await panel.locator(':scope > button').press('Enter');
   assert.equal(await page.locator('dialog').count(),0);
   assert.equal(await repeat.isChecked(),false);
   assert(await submit.isDisabled());
   assert.equal(await note.getAttribute('maxlength'),'300');
   await panel.locator('input[name=reason][value=obligation]').check();
   await note.fill(draft);
   if (dark) await repeat.check();
   for (const width of [960,375]) {
     await page.setViewportSize({width,height:740});
     const overflow=await page.evaluate(()=>[...document.querySelectorAll('#ask-chat-area,.ask-cited-card,.ask-citation-review,.ask-citation-review form')]
       .filter(el=>el.clientWidth<1 || el.scrollWidth>el.clientWidth+1)
       .map(el=>[el.className,el.scrollWidth,el.clientWidth]));
     assert.deepEqual(overflow,[], 'citation review overflow at '+width+'px: '+JSON.stringify(overflow));
   }
   await page.evaluate(()=>askHistorySaveQueues.set('key',new Promise(resolve=>{window.historySaved=resolve;})));
   await submit.click();
   assert(await submit.isDisabled());
   assert.equal(await page.evaluate(()=>requests.length),1,'wait for the original answer to be saved');
   await page.evaluate(()=>{historySaved();askHistorySaveQueues.delete('key');});
   if (dark) {
     await status.filter({hasText:'引文已变化'}).waitFor();
     assert.equal(await note.inputValue(),draft);
     assert(await repeat.isChecked());
     await page.evaluate(()=>{window.rejectReview=false;});
     await submit.click();
   }
   await status.filter({hasText:'已保存'}).waitFor();
   assert.match(await status.innerText(),dark?/再次使用同一原文时会核对/:/仅标注本条/);
   assert.match(await status.innerText(),/案件背景/);
   const payload={url:'/api/ai-context/citation-review',method:'POST',
     body:{history_key:'key',message_id:'reply-1',review_key:'a'.repeat(64),reason:'obligation',note:draft,repeat:dark}};
   assert.deepEqual(await page.evaluate(()=>requests.slice(1)),dark?[payload,payload]:[payload]);
 }
}
(async()=>{
 const browser=process.env.STELLA_TEST_WEBKIT_PATH
   ? await webkit.launch({headless:true,executablePath:process.env.STELLA_TEST_WEBKIT_PATH})
   : await chromium.launch({headless:true});
 const page=await browser.newPage();
 page.setDefaultTimeout(4000);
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

 const dialog=page.locator('dialog.ask-case-source-preview');
 const dismiss=async()=>{await dialog.locator('[data-close]').click();await dialog.waitFor({state:'detached'});};
 await page.evaluate(()=>{
   window.renderAskArtifacts=()=>{};
   window.wordFixture={kind:'docx',blocks:[
     {location:'第1段',text:'匿名起诉状'},{location:'第1表第11行',text:'请求返还本金 12,345元'},
     {location:'第1表第12行',text:'并承担诉讼费用'},{location:'第2段',text:'签字盖章'},
   ],paragraphs:[{number:1,text:'匿名起诉状'},{number:2,text:'签字盖章'}]};
   window.fetch=async(url,options)=>{
     window.wordEndpoint=url;
     window.wordRequest=JSON.parse(options.body);
     return Response.json(window.wordFixture);
   };
   return openAskCaseCitationPreview(3,{source:'申请书.docx',quote:'请求返还本金12,345元 并承担诉讼费用'});
 });
 assert.equal(await dialog.locator('.match').count(),2);
 assert.match(await dialog.locator('[data-note]').innerText(),/第1表第11行/);
 await dismiss();
 await page.evaluate(()=>{
   const prefix='相似表格标题'.repeat(12);
   wordFixture.blocks=[{location:'第1表第2行',text:prefix+'不予退还。'}];
   return openAskCaseCitationPreview(3,{source:'申请书.docx',quote:prefix+'应当退还。'});
 });
 assert.equal(await dialog.locator('.match').count(),0,'a shared prefix cannot confirm contradictory evidence');
 assert.match(await dialog.locator('[data-note]').innerText(),/未在当前/);
 await dismiss();

 // Repeated inline references point to distinct fields with the same amount.
 await page.evaluate(()=>{
   const area=document.querySelector('#ask-chat-area');
   area.style.cssText='height:120px;overflow:auto';
   area.innerHTML='<div style="height:500px"></div>';
   const file={source_type:'local_file',case_id:3,id:'file-8',source:'证据/起诉状.DOCX',citation_span_version:2,
    locator:'提取文本片段 1（未取得原件页码或段落位置）',quote:'返还本金12,345元',word_quotes:['标的总额\t12,345元']};
   _renderOneMessage(area,{id:'narrow',role:'ai',content:'返还本金12,345元[FILE:8]。\n\n“标的总额”栏为 **12,345元**[FILE:8]。',citedSources:[file]});
   _renderOneMessage(area,{id:'legacy',role:'ai',content:'“标的总额”栏为 **12,345元**【依据1】【依据2】。',
     citedSources:[{title:'匿名材料'},{...file,id:'file-2',citation_span_version:1,quote:'原片段'.padEnd(400,' '),word_quotes:[]}]});
   const rows=Array.from({length:40},(_,i)=>i===21
     ? '<tr class="match"><th scope="row">第22行</th><td><mark>标的总额</mark></td><td><mark>12,345元</mark></td></tr>'
     : '<tr><th scope="row">第'+(i+1)+'行</th><td colspan="2">其他内容 &lt;img&gt;</td></tr>');
   window.wordFixture={kind:'docx',location:'Word 第1表第22行',match_status:'exact',matched_quote:file.word_quotes[0],
     word_html:'<section><header><small>第1段</small></header><p>起诉状</p></section>'+
       '<div class="word-table"><table><caption>第1表</caption><tbody>'+rows.join('')+'</tbody></table></div>'};
 });
 const answer=page.locator('[data-msg-id="narrow"]');
 assert.match(await answer.locator('.ask-cited-card-title').innerText(),/Word 原文/);
 const ref=answer.locator('.ask-file-ref').last();
 await ref.focus();
 const chatScroll=await page.locator('#ask-chat-area').evaluate(el=>el.scrollTop);
 await ref.press('Enter');
 await dialog.locator('mark').first().waitFor();
 assert.equal(await page.evaluate(()=>wordEndpoint),'/api/case-manager/cases/3/local-files/citation-preview');
 assert.deepEqual(await page.evaluate(()=>wordRequest),{path:'证据/起诉状.DOCX',quote:'返还本金12,345元',
   claim:'“标的总额”栏为 12,345元',word_quotes:['标的总额\t12,345元'],citation_span_version:2});
 assert.equal(await dialog.locator('[data-quote]').textContent(),'标的总额\t12,345元');
 assert.match(await dialog.locator('[data-note]').innerText(),/第1表第22行.*定位引用文字/);
 assert.equal(await dialog.locator('img').count(),0);
 const centered=()=>dialog.locator('[data-word]').evaluate(body=>{
   const focus=body.querySelector('mark').getBoundingClientRect(),frame=body.getBoundingClientRect();
   return body.scrollTop>0 && Math.abs(focus.y+focus.height/2-frame.y-frame.height/2)<6 &&
     focus.x>=frame.x && focus.right<=frame.right && body.scrollWidth<=body.clientWidth+1;
 });
 assert(await centered());
 await dismiss();
 assert.equal(await page.locator('#ask-chat-area').evaluate(el=>el.scrollTop),chatScroll);
 assert(await ref.evaluate(el=>document.activeElement===el));
 await answer.locator('.ask-cited-card').click();
 await dialog.locator('mark').first().waitFor();
 assert.equal(await page.evaluate(()=>wordRequest.claim),'','card requests the saved primary quote');
 await dismiss();
 await page.setViewportSize({width:375,height:700});
 await page.evaluate(()=>{document.body.classList.add('dark-mode');wordFixture.match_status='related';wordFixture.matched_quote='';});
 const old=page.locator('[data-msg-id="legacy"]');
 await old.locator('.ask-file-ref').last().click();
 await dialog.locator('mark').first().waitFor();
 assert.equal(await page.evaluate(()=>wordRequest.claim),'“标的总额”栏为 12,345元');
 assert.equal(await page.evaluate(()=>wordRequest.quote.length),400);
 assert.match(await dialog.locator('[data-note]').innerText(),/旧回答保存的片段未包含.*相邻原文/);
 assert.equal(await dialog.locator('[data-quote]').textContent(),'原片段');
 assert(await centered());
 await dismiss();
 await page.evaluate(()=>{document.body.classList.remove('dark-mode');wordFixture={kind:'docx',word_html:'<p>重复项目</p>',match_status:'ambiguous',truncated:true};});
 await old.locator('.ask-cited-label').click();
 await old.locator('.ask-cited-card').last().click();
 await dialog.locator('[data-word]').waitFor();
 assert.equal(await page.evaluate(()=>wordRequest.claim),'“标的总额”栏为 12,345元','legacy card includes the associated statement');
 assert.match(await dialog.locator('[data-note]').innerText(),/多处匹配.*未包含全部/);
 assert.equal(await dialog.locator('mark').count(),0);
 await dismiss();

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
 await dismiss();
 // A conversation rendered before a move still resolves the original on click.
 await page.evaluate(()=>{
   window.requests=[];
   window.movedRecord={id:'moved',role:'ai',content:'旧出处[FILE:1]。',ts:1700000000000,
      citedSources:[{source_type:'local_file',case_id:3,id:'file-1',source:'原来.docx',quote:'核对原件'}]};
   window.fetch=async(url,options)=>{
     requests.push(JSON.parse(options.body));
     if(url.endsWith('/citation-location')){
       if(window.replaced) return Response.json({detail:'引文原件已被替换'},{status:409});
       return Response.json({current_path:'一审/现址.docx'});
     }
     return Response.json({kind:'docx',paragraphs:[{number:1,text:'核对原件'}]});
   };
   _renderOneMessage(document.querySelector('#ask-chat-area'),movedRecord);
 });
 const moved=page.locator('[data-msg-id="moved"] .ask-cited-card');
 await moved.click();
 await dialog.locator('.match').waitFor();
 assert.equal(await dialog.locator('h2').innerText(),'现址.docx');
 await dialog.locator('[data-open]').click();
 assert.deepEqual(await page.evaluate(()=>requests.map(req=>req.path)),['原来.docx','一审/现址.docx','一审/现址.docx']);
 assert.equal(await page.evaluate(()=>requests[0].recorded_at_ms),1700000000000);
 assert.equal(await page.evaluate(()=>movedRecord.citedSources[0].source),'原来.docx');
 await dismiss();
 await page.evaluate(()=>{window.replaced=true;});
 await moved.click();
 await dialog.locator('[data-note]').filter({hasText:'已被替换'}).waitFor();
 assert(await dialog.locator('[data-open]').isDisabled());
 assert.equal(await page.evaluate(()=>requests.length),4);
 await dismiss();
 await checkCitationReview(page);
 console.log('case citation preview, correction and preset collapse passed');
 } finally {
   await browser.close();
 }
})().catch(error=>{console.error(error);process.exit(1)});
