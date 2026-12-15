const fs=require('fs'),path=require('path'),assert=require('assert'),{chromium}=require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
(async()=>{
let presetPayload, combinedPayload;
const question='匿名测试：请比对履约证据与公开裁判观点。';
const reply='这是组合检索的匿名测试回答。';
const searchProviders={selected:'builtin',providers:[{id:'tavily',name:'Tavily',configured:true,show_in_ai:true}]};
let releaseQuestionSave;
const questionSaveGate=new Promise(resolve=>{releaseQuestionSave=resolve;});
const browser=await chromium.launch({headless:true,executablePath:process.env.STELLA_CHROME_EXECUTABLE});const page=await browser.newPage({viewport:{width:1440,height:900}}),errors=[];
await page.addInitScript(()=>{
  if(window===window.top && location.origin==='http://fada-ui.test')localStorage.setItem('stella.welcome.dismissed.v1','1');
});
page.on('pageerror',e=>errors.push(e.message));
await page.route('http://fada-ui.test/**',async route=>{
 const u=new URL(route.request().url()),p=u.pathname;
 if(p.startsWith('/api/')){
  let json={};
  if(p==='/api/ai-ask/history')json={conversations:[]};
  if(p==='/api/ai-ask-models')json={default_model:'deepseek-flash',groups:[{provider:'deepseek',label:'DeepSeek',models:[{value:'deepseek-flash',label:'DeepSeek V4.1 Flash 1017'},{value:'deepseek-v4-pro',label:'DeepSeek V4 Pro'}]}]};
  if(p==='/api/skills')json={skills:[]};
  if(p==='/api/articles')json={items:[],articles:[],total:0,has_more:false};
  if(p==='/api/ai-ask/history/save') {
   const save=route.request().postDataJSON();
   if(save.records.at(-1)?.role==='user' && save.records.at(-1).content===question) await questionSaveGate;
   json={version:save.version+1};
  }
  if(p==='/api/search-providers')json=searchProviders;
  if(p==='/api/search-providers/selection') {
   searchProviders.selected=route.request().postDataJSON().provider;
   json=searchProviders;
  }
  if(p==='/api/ask-combined') {
   const request=route.request();
   const multipart=new Response(request.postDataBuffer(),{headers:{'Content-Type':request.headers()['content-type']}});
   combinedPayload=Object.fromEntries(await multipart.formData());
   json={answer:reply,model_used:'deepseek-flash',sources:[]};
  }
  if(p==='/api/ai-providers/deepseek/balance')json={ok:true,balance:1,currency:'CNY'};
  if(p==='/api/preferences/case-search-source')json={value:'mcp'};
  if(p==='/api/ai-ask/presets'){json={presets:[]};if(route.request().method()==='POST'){presetPayload=route.request().postDataJSON();json={preset:{id:'fixture',...presetPayload}};}}
  if(p==='/api/fada-items')json={items:[],total:0,facets:{topics:[],batches:[],legal_basis:[],procedures:[],experts:[]}};
  return route.fulfill({json});
 }
 let file=p==='/'?'frontend/index.html':p==='/fada-wang'?'fada-wang/fada_wang_search.html':p.startsWith('/static/')?'frontend/'+p.slice(8):null;
 if(file&&fs.existsSync(file))return route.fulfill({path:path.resolve(file),contentType:file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':file.endsWith('.html')?'text/html':'image/png'});
 return route.fulfill({status:404,body:''});
});
await page.goto('http://fada-ui.test/');await page.waitForFunction(()=>typeof openFadaWangTab==='function');
await page.evaluate(()=>openFadaWangTab());
const frame=page.frameLocator('iframe[src="/fada-wang"]');
await frame.locator('.qa-card').first().waitFor();
const header=frame.locator('#headerSearchContainer');
await header.evaluate(()=>window.scrollTo(0,350));
await frame.locator('#headerSearchContainer.sticky').waitFor();
for(const width of [1920,1024,1440]){
  await page.setViewportSize({width,height:900});
  const layout=await header.evaluate(async el=>{
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
    const bar=el.getBoundingClientRect();
    const rect=selector=>document.querySelector(selector).getBoundingClientRect();
    const content=rect('.container');
    return {
      edges:[bar.left,document.documentElement.clientWidth-bar.right],
      insets:[rect('#searchInput').left-content.left,content.right-rect('#fadaAiBtn').right],
      filterBottom:rect('.sidebar').bottom,firstAnswer:rect('.qa-card').top,
    };
  });
  assert.deepEqual(layout.edges,[0,0],'The pinned search background must reach both edges');
  assert.ok(Math.abs(layout.insets[0]-layout.insets[1])<1 && layout.insets[0]>0);
  if(width===1024)assert.ok(layout.filterBottom<=layout.firstAnswer,'Filters must clear the first answer');
}
await frame.locator('#fadaAiBtn').click();
await page.waitForFunction(()=>document.querySelector('#ask-panel-title')?.textContent==='法答网 AI增强');
assert.equal(await page.locator('#ask-source-mode-text').innerText(),'仅基于所选法答网精选答问原文回答');
assert.equal(await page.locator('#ask-mcp-source-btn').isVisible(),false);
assert(await page.locator('#ask-skill-btn').isVisible());assert(await page.locator('#ask-preset-btn').isVisible());
await page.locator('#ask-files-btn').click();
assert(await page.locator('#ask-local-files-btn').isVisible());assert(await page.locator('#ask-case-files-btn').isVisible());
await page.keyboard.press('Escape');
assert(await page.locator('#ask-files-btn').evaluate(el=>document.activeElement===el));
await page.waitForFunction(()=>document.querySelector('#ask-model-select')?.value==='deepseek-flash');
await page.locator('#ask-preset-btn').click();await page.locator('#ask-preset-name').fill('匿名搭配');
await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/ai-ask/presets')&&r.request().method()==='POST'),page.locator('#ask-preset-name').press('Enter')]);
assert.equal(presetPayload.source_mode,'fada');assert.equal(presetPayload.model,'deepseek-flash');
await page.keyboard.press('Escape');
await page.waitForTimeout(350);if(process.env.STELLA_FADA_SCREENSHOTS)await page.screenshot({path:process.env.STELLA_FADA_SCREENSHOTS+'/workspace-light.png'});
await page.emulateMedia({colorScheme:'dark'});await page.setViewportSize({width:1024,height:768});await page.evaluate(()=>toggleAskHistorySidebar(false));await page.waitForTimeout(350);
if(process.env.STELLA_FADA_SCREENSHOTS)await page.screenshot({path:process.env.STELLA_FADA_SCREENSHOTS+'/workspace-compact.png'});

// Send through the real composer, with the saved question held before the retrieval POST.
await page.setViewportSize({width:1440,height:900});
const sourcesButton=page.locator('#ask-sources-btn');
await sourcesButton.click();
const publicCases=page.locator('[data-combine-source="publicweb"]');
await publicCases.click();
assert.equal(await publicCases.getAttribute('aria-pressed'),'true');
await page.locator('#ask-web-search-btn').click();
await page.locator('#ask-search-menu [data-search-provider="tavily"]').click();
await page.waitForFunction(()=>document.getElementById('ask-web-search-btn')?.getAttribute('aria-pressed')==='true');

const reasoningButton=page.locator('#ask-reasoning-btn');
const reasoningSlider=page.getByRole('slider',{name:'思考深度'});
await reasoningButton.click();
await reasoningSlider.press('End');
assert.equal(await page.locator('#ask-reasoning-label').innerText(),'最深');
const optionsButton=page.locator('#ask-options-btn');
await optionsButton.click();
const noMemory=page.getByRole('checkbox',{name:'暂停跨对话记忆'});
await noMemory.check();
await page.keyboard.press('Escape');

const input=page.locator('#ask-input');
await input.fill(question);
const [saveRequest]=await Promise.all([
 page.waitForRequest(request=>request.url().endsWith('/api/ai-ask/history/save') && request.postDataJSON().records.at(-1)?.content===question),
 page.locator('#ask-send-btn').click(),
]);
const saved=saveRequest.postDataJSON();
const userRecord=saved.records.at(-1);
assert.equal(userRecord.role,'user');
assert.equal(userRecord.noMemory,true);
assert.equal(combinedPayload,undefined);

const nextDraft='保存期间继续编辑的匿名草稿';
try {
 await reasoningButton.click();
 await reasoningSlider.press('Home');
 assert.equal(await page.locator('#ask-reasoning-label').innerText(),'快速');
 await page.locator('#ask-model-picker-btn').click();
 await page.locator('#ask-model-menu [data-model-value="deepseek-v4-pro"]').click();
 assert.equal(await page.locator('#ask-model-select').inputValue(),'deepseek-v4-pro');
 await optionsButton.click();
 await noMemory.uncheck();
 await page.keyboard.press('Escape');
 await input.fill(nextDraft);
} finally {
 releaseQuestionSave();
}
await page.locator('#ask-chat-area').getByText(reply,{exact:true}).waitFor();
assert.equal(combinedPayload.question,question);
assert.deepEqual(combinedPayload.sources.split(',').sort(),['fada','publicweb','web']);
assert.equal(combinedPayload.source_mode,'combined');
assert.equal(combinedPayload.search_provider,'tavily');
assert.equal(combinedPayload.model,'deepseek-flash');
assert.equal(combinedPayload.reasoning_effort,'max');
assert.equal(combinedPayload.memory_enabled,'false');
assert.equal(combinedPayload.history_key,saved.history_key);
assert.equal(combinedPayload.current_message_id,userRecord.id);
assert.equal(await input.inputValue(),nextDraft);
assert.deepEqual(errors,[]);console.log('Fada workspace and delayed combined request preserve the selected sources, provider, model, reasoning, memory and draft');await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
