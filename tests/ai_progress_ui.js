const fs = require('fs'), assert = require('assert'), {chromium, webkit} = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const src = ['ai-message-progress', 'ai-context-and-stream'].map(name => fs.readFileSync('frontend/app-source/' + name + '.js','utf8')).join('\n');
function extract(name) {
  const match = new RegExp('^(?:async )?function '+name+'\\(', 'm').exec(src); assert(match, name);
  const rest = src.slice(match.index), next = /\n(?:async )?function [\w]+\(/g; next.lastIndex = 1;
  const end = next.exec(rest), decl = /\n(?:const|let|var|class) \w/.exec(rest);
  return rest.slice(0, Math.min(end ? end.index : rest.length, decl ? decl.index : rest.length));
}
(async () => {
  const browser = process.env.STELLA_TEST_WEBKIT_PATH
    ? await webkit.launch({headless:true, executablePath:process.env.STELLA_TEST_WEBKIT_PATH})
    : await chromium.launch({headless:true});
  const page = await browser.newPage({viewport:{width:390,height:844}});
  await page.setContent('<div id="ask-panel"><div id="ask-chat-area" class="ask-chat-area" style="height:430px"></div></div>');
  for (const f of ['frontend/apex-design-tokens.css','frontend/style.css','frontend/styles/workspace/case-ai-and-workspace-controls.css']) await page.addStyleTag({content:fs.readFileSync(f,'utf8').replace(/@import[^;]+;/g,'')});
  await page.addScriptTag({content:`
    var askContext='a', askResearchProgressTimer=null, askResearchProgressPollTimer=null;
    var task={requestId:'request-a',historyKey:'a',startedAt:Date.now()}, askConversationTasks=new Map([['a', task]]);
    function getAskHistoryKey(){return askContext}
    function escapeHtml(s){const e=document.createElement('span');e.textContent=String(s);return e.innerHTML}
    function stopAskTask(){} function updateCaseAiShortcutToolbar(){} function genAskId(){return 'answer'}
    function pushAskRecord(){return Promise.resolve()}
    function _renderOneMessage(host, record){const p=document.createElement('p');p.style.flex='none';p.textContent=record.content;host.append(p);}
    const area=document.getElementById('ask-chat-area');
    const steps=count=>renderAskProgressEvents(Array.from({length:count},(_,i)=>({message:'正在调阅匿名材料 '+(i+1),status:'running'})));
    const gap=el=>Math.abs(el.scrollHeight-el.scrollTop-el.clientHeight);
  `+['askReadingOffset','followAskLiveOutput','showAskLoading','removeAskLoading','renderAskProgressEvents','formatAskProgressData','appendAskMessage','readAskStream'].map(extract).join('\n')});
  await page.evaluate(()=>{showAskLoading('');renderAskProgressEvents([{stage:'intent_start',message:'正在分析用户原话',status:'running'},{stage:'intent_plan',message:'已提取原话中的任务要点',status:'running',data:{tasks:['比较甲乙'] }},{stage:'coverage_start',message:'正在检查回答',status:'running'}])});
  assert.equal(await page.locator('.ask-research-step').count(), 3);
  assert.equal(await page.locator('.ask-research-step.active').count(), 1);
  assert((await page.locator('.ask-research-steps').innerText()).includes('比较甲乙'));
  await page.evaluate(() => renderAskProgressEvents([
    {stage:'reading',message:'正在读取案件文件并识别检索争点',status:'running'},
    {stage:'reading',message:'正在用所选模型阅读原页 1/21',status:'running'},
    {stage:'reading',message:'正在用所选模型阅读原页 2/21',status:'running'},
    {stage:'reading',message:'正在用所选模型阅读原页 3/21',status:'running'},
  ]));
  assert.deepEqual(await page.locator('.ask-research-step').allTextContents(), ['正在读取案件文件并识别检索争点', '正在用所选模型阅读原页 3/21']);
  assert.equal(await page.locator('.ask-research-step.active').innerText(), '正在用所选模型阅读原页 3/21');
  await page.evaluate(() => renderAskProgressEvents([
    {stage:'reading',message:'正在用所选模型阅读原页 1/21',status:'running'},
    {stage:'reading',message:'正在用所选模型阅读原页 21/21',status:'running'},
    {stage:'search',message:'正在检索知识库文章',status:'running'},
    {stage:'reading',message:'正在用所选模型阅读原页 1/3',status:'running'},
    {stage:'reading',message:'正在用所选模型阅读原页 2/3',status:'running'},
    {stage:'error',message:'读取失败',status:'error'},
  ]));
  assert.deepEqual(await page.locator('.ask-research-step').allTextContents(), ['正在用所选模型阅读原页 21/21', '正在检索知识库文章', '正在用所选模型阅读原页 2/3', '读取失败']);
  assert.equal(await page.locator('.ask-research-step.problem').innerText(), '读取失败');
  const dims = await page.locator('.ask-research-progress').boundingBox();assert(dims.width <= 390);
  await page.evaluate(()=>document.body.classList.add('dark-mode'));
  assert.equal(await page.locator('.ask-research-progress').count(),1);
  await page.evaluate(()=>steps(25));
  assert(await page.evaluate(()=>area.scrollTop > 0 && gap(area) <= 1), 'new steps should remain visible');
  const reading = await page.evaluate(()=>{area.scrollTop=75;steps(32);return area.scrollTop});
  assert.equal(reading, 75, 'progress must not drag a reader away');
  await page.evaluate(()=>{area.scrollTop=area.scrollHeight;steps(36)});
  assert(await page.evaluate(()=>gap(area) <= 1), 'returning to the bottom resumes following');

  await page.evaluate(()=>{
    const response=new Response(new ReadableStream({start(controller){
      window.chunk=(event,data)=>controller.enqueue(new TextEncoder().encode('event: '+event+'\ndata: '+JSON.stringify(data)+'\n\n'));
    }}));
    window.done=readAskStream(response, task);
    chunk('delta',{text:'匿名第一段\n'.repeat(60)});
  });
  const preview=page.locator('.ask-stream-preview');
  await preview.waitFor({state:'visible',timeout:3000});
  assert(await preview.evaluate(el=>el.clientHeight>100 && el.scrollTop>0 && gap(el)<=1 && gap(area)<=1));
  await preview.evaluate(el=>{el.scrollTop=80;chunk('delta',{text:'继续阅读\n'.repeat(15)})});
  await page.waitForFunction(()=>area.querySelector('.ask-stream-preview').textContent.includes('继续阅读'));
  assert.equal(await preview.evaluate(el=>el.scrollTop),80);
  await preview.evaluate(el=>{el.scrollTop=el.scrollHeight;chunk('delta',{text:'第三段\n'.repeat(15)})});
  await page.waitForFunction(()=>area.querySelector('.ask-stream-preview').textContent.includes('第三段'));
  assert(await preview.evaluate(el=>gap(el)<=1 && gap(area)<=1));

  // An inactive stream neither updates another chat nor loses its latest preview.
  await page.evaluate(()=>{askContext='b';removeAskLoading();area.replaceChildren();chunk('delta',{text:'第四段'})});
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
  assert.equal(await preview.count(),0);
  await page.evaluate(()=>{askContext='a';showAskLoading('');steps(36)});
  await preview.waitFor({state:'visible',timeout:2000});
  assert(await preview.evaluate(el=>el.textContent.includes('第四段') && gap(el)<=1 && gap(area)<=1));
  await page.evaluate(()=>{chunk('reset',{});chunk('delta',{text:'修订段落\n'.repeat(80)})});
  await page.waitForFunction(()=>area.querySelector('.ask-stream-preview')?.textContent.includes('修订段落'));
  assert(await preview.evaluate(el=>!el.textContent.includes('第四段') && gap(el)<=1 && gap(area)<=1));
  await page.evaluate(async()=>{
    area.scrollTop=120;
    chunk('result',{answer:'匿名终稿'.repeat(500)});
    const answer=await done;
    removeAskLoading();
    await appendAskMessage('ai',answer.answer,null,null,null,null,false,'',task.requestId);
  });
  assert.equal(await preview.count(),0);
  assert.equal(await page.evaluate(()=>area.scrollTop),120,'finishing should respect the reader’s position');
  await browser.close();console.log('Live progress events, state and narrow theme passed.');
})().catch(e=>{console.error(e);process.exit(1)});
