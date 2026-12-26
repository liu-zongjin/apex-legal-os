/* Isolated settings/provider/notice UI: fake keys and no external AI requests. */
const {chromium}=require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright'),acorn=require('acorn'),fs=require('fs'),path=require('path'),http=require('http'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),out=path.join(root,'.tmp/unified-settings-ui');fs.mkdirSync(out,{recursive:true});
const source=fs.readFileSync(path.join(root,'frontend/app.js'),'utf8'),tree=acorn.parse(source,{ecmaVersion:'latest'});
const functions=['escapeHtml','_getTimeGreeting','currentAskWelcomeText'].map(name=>{const node=tree.body.find(n=>n.type==='FunctionDeclaration'&&n.id.name===name);assert(node,name);return source.slice(node.start,node.end);}).join('\n');
const listener=source.slice(source.indexOf("window.addEventListener('apex:appearance-changed'"),source.indexOf('function renderAskHistory()'));
const index=fs.readFileSync(path.join(root,'frontend/index.html'),'utf8');const settings=index.slice(index.indexOf('<div id="settings-brand-main">'),index.indexOf('<div class="brand-history-page"'));
let profile={user_name:'新用户',firm_name:'',firm_logo:'',firm_code:'',firm_address:'',firm_phone:''};let custom=null,purpose={},lastPayload=null;
const builtin={id:'deepseek',name:'DeepSeek',caption:'fixture',models:[{model:'deepseek-flash',label:'测试模型',hidden:false}],configured:false,api_url:'https://example.test/chat/completions',color:'#64748b'};
const qianwen={...builtin,id:'qianwen',name:'千问 AI 平台',caption:'通义千问',portal_url:'https://platform.qianwenai.com/home/api-keys',
 api_url:'https://fixture.test/v1/chat/completions',models:['base','plus'].map(id=>({model:'qianwen:'+id,label:'千问 '+id,hidden:false}))};
let syncGate, syncCalls=[], purposeWrites=[];
function catalog(){
 const providers=[builtin,qianwen,...(custom?[publicCustom()]:[])];
 return {providers,default_provider:'deepseek',default_model:'deepseek-flash',default_label:builtin.models[0].label,
  configured_count:providers.filter(item=>item.configured).length,total_count:providers.length};
}
function publicCustom(){return custom?{...custom,api_key:undefined,key_masked:'••••••••',custom:true,caption:'自定义 API',models:custom.models.map(m=>({model:custom.id+':'+m,label:m,hidden:false})),color:'#64748b',configured:true,managed_key:false,managed_url:false}:null;}
function json(res,value){res.setHeader('Content-Type','application/json');res.end(JSON.stringify(value));}
const server=http.createServer(async(req,res)=>{
 const url=new URL(req.url,'http://fixture');
 if(url.pathname==='/settings'){res.setHeader('Content-Type','text/html; charset=utf-8');res.end(`<meta charset="utf-8"><link rel="stylesheet" href="/static/apex-design-tokens.css"><link rel="stylesheet" href="/static/apex-appearance.css"><style>body{padding:32px;max-width:900px;font:14px var(--apex-font-sans)}button{padding:10px;border-radius:10px}#settings-brand-main{padding:24px;background:var(--apex-surface-muted)}</style><script>let askContext=null;${functions}\n${listener}</script><script src="/static/apex-appearance.js" defer></script><div id="greetingUsername"></div><div id="ask-chat-area"><div class="ask-welcome"><p></p></div></div>${settings}`);return;}
 if(url.pathname==='/ai-api-manager'){res.setHeader('Content-Type','text/html; charset=utf-8');res.end(fs.readFileSync(path.join(root,'frontend/ai-api-manager.html')));return;}
 if(url.pathname==='/settings-frame'){res.setHeader('Content-Type','text/html; charset=utf-8');res.end('<script>window.modelChanges=0;window.addEventListener("apex:ai-models-changed",()=>modelChanges++);window.purposeChanges=[];window.addEventListener("apex:ai-purpose-models-changed",event=>purposeChanges.push(event.detail))</script><iframe style="width:100%;height:95vh" src="/ai-api-manager"></iframe>');return;}
 if(url.pathname==='/mingsi-meeting' || url.pathname==='/quick-approval'){
  if(url.searchParams.get('experience')==='1'){res.setHeader('Content-Type','text/html; charset=utf-8');res.end('<p id="experience">已进入体验页面</p>');return;}
  res.setHeader('Content-Type','text/html; charset=utf-8');res.end(`<meta name="stella-experience-route" content="${url.pathname}"><script src="/static/apex-customization.js" defer></script><label><input type="checkbox" id="customization-remember">知悉以上情况，不再提示</label><button id="customization-continue">打开明思律所版本体验</button>`);return;
 }
 if(url.pathname.startsWith('/api/')){
  let body='';for await(const chunk of req)body+=chunk;const payload=body?JSON.parse(body):{};
  if(url.pathname==='/api/appearance'){if(req.method==='PUT')profile={...profile,...payload};json(res,profile);return;}
  if(url.pathname==='/api/ai-providers'){json(res,catalog());return;}
  if(url.pathname==='/api/ai-providers/sync-models'&&req.method==='POST'){
   syncCalls.push(url.search);
   if(syncGate)await syncGate;
   json(res,catalog());return;
  }
  if(url.pathname==='/api/ai-providers/qianwen'&&req.method==='PUT'){
   lastPayload=payload;qianwen.configured=true;qianwen.key_masked='••••••••';json(res,{success:true,provider:qianwen});return;
  }
  if(url.pathname==='/api/ai-providers/qianwen/models'&&req.method==='PUT'){
   qianwen.models.find(item=>item.model===payload.model).hidden=payload.hidden;
   json(res,{success:true});return;
  }
  if(url.pathname==='/api/ai-providers/purposes'){
   if(req.method==='PUT'){purposeWrites.push(payload.purpose_models);Object.assign(purpose,payload.purpose_models);}
   json(res,{purposes:['judicial_messages','hearing_notice','case_intake'].map((key,i)=>({key,label:['司法短信分析','传票与开庭通知分析','新建案件智能识别'][i],overridden:!!purpose[key],selected_model:purpose[key]||'',model:purpose[key]||'deepseek-flash'}))});return;
  }
  if(url.pathname==='/api/ai-providers/openai/models'){json(res,{models:['wire-model','second-model']});return;}
  if(url.pathname==='/api/ai-providers/custom'&&req.method==='POST'){lastPayload=payload;custom={...payload,id:'custom_1234567890abcdef'};json(res,{provider:publicCustom()});return;}
  if(url.pathname.startsWith('/api/ai-providers/custom/')&&req.method==='DELETE'){custom=null;purpose={};json(res,{success:true});return;}
  if(url.pathname==='/api/ai-providers/custom_1234567890abcdef'&&req.method==='PUT'){custom={...custom,...payload};json(res,{provider:publicCustom()});return;}
  if(url.pathname.endsWith('/balance')){json(res,{unsupported:true,message:'未提供余额接口'});return;}
  json(res,{});return;
 }
 const name=path.basename(url.pathname),candidate=path.join(root,'frontend',name==='settings-choices.css'?'styles/workspace':'',name);
 if(fs.existsSync(candidate)&&fs.statSync(candidate).isFile()){res.setHeader('Content-Type',name.endsWith('.css')?'text/css':'text/javascript');res.end(fs.readFileSync(candidate));return;}
 res.writeHead(404);res.end();
});
(async()=>{
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const origin='http://127.0.0.1:'+server.address().port;
 const browser=await chromium.launch({headless:true});const page=await browser.newPage({viewport:{width:1440,height:900}}),errors=[];page.on('pageerror',error=>errors.push(error.message));
 try{
  await page.goto(origin+'/settings');await page.getByText(/新用户，我可以/).waitFor();
  await page.locator('#appearance-user_name').fill('示例律师 <测试>');await page.locator('#appearance-firm_name').fill('示例律所');
  await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));assert.equal(await page.locator('#appearance-user_name').inputValue(),'示例律师 <测试>');
  await page.locator('#appearance-save').click();await page.getByText('已保存，姓名与律所资料已同步至相关页面').waitFor();
  assert.equal(await page.locator('#greetingUsername').innerText(),'示例律师 <测试>');assert.ok((await page.locator('.ask-welcome p').innerText()).includes('示例律师 <测试>'));
  await page.evaluate(()=>{askContext={type:'case_database',caseId:1,caseTitle:'虚构示例案'};window.dispatchEvent(new CustomEvent('apex:appearance-changed'));});
  assert.ok((await page.locator('.ask-welcome p').innerText()).includes('虚构示例案'));
  await page.locator('#appearance-user_name').fill('另一名称');await page.locator('#appearance-save').click();await page.waitForFunction(()=>document.querySelector('.ask-welcome p').textContent.includes('另一名称'));
  assert.ok((await page.locator('.ask-welcome p').innerText()).includes('虚构示例案'));await page.screenshot({path:path.join(out,'appearance.png')});
  await page.goto(origin+'/ai-api-manager');
  await page.getByRole('heading',{name:'接入第一个 AI 服务'}).waitFor();
  await page.locator('#setupBlocked').waitFor(); // fixture uses a non-official address
  assert(await page.locator('#setupKey').isHidden());
  await page.locator('#advancedToggle').click();
  await page.getByRole('heading',{name:'全局默认模型',exact:true}).waitFor();await page.getByText(/若未另行指定模型/).waitFor();
  await page.locator('[data-edit="deepseek"]').click();assert.equal(await page.locator('#drawerTitle').textContent(),'DeepSeek');await page.locator('#cancelDrawer').click();
  await page.locator('#guideToggle').click();assert.equal(await page.locator('#guideToggle').getAttribute('aria-expanded'),'false');
  assert.equal(await page.locator('#configuredCount').innerText(),'0');assert.equal(await page.locator('#configuredCount').locator('..').innerText(),'0个');
  assert.equal(await page.locator('#purposeContent').isHidden(),true);await page.locator('#purposeToggle').click();assert.equal(await page.locator('#purposeToggle').getAttribute('aria-expanded'),'true');
  assert.equal(await page.locator('[data-purpose-provider="judicial_messages"]').inputValue(),'');assert.equal(await page.locator('.purpose-name small').count(),0);
  assert.equal(await page.locator('[data-purpose-provider="judicial_messages"] option').count(),1);
  assert.equal(await page.locator('[data-purpose-provider="hearing_notice"] option').count(),3);
  await page.getByRole('button',{name:'接入 ChatGPT / OpenAI API',exact:true}).click();
  assert.equal(await page.locator('#apiUrl').inputValue(),'https://api.openai.com/v1/responses');assert.equal(await page.locator('#protocolResponses').getAttribute('aria-pressed'),'true');
  await page.locator('#apiKey').fill('fixture-key-never-real');
  await page.locator('#fetchOpenAI').click();
  const choices=page.locator('#modelChoices button');
  await choices.first().click();await choices.last().click();await choices.last().click();
  assert.equal(await page.locator('#customModels').inputValue(),'wire-model');
  await choices.last().click();
  await page.locator('#customAdvanced summary').click();
  const levels=page.locator('#customReasoningModels');
  await levels.fill('wire-model low high\nwire-model medium high');
  await page.locator('#saveBtn').click();
  await page.getByText('同一模型的思考档位请写在一行').waitFor();assert.equal(custom,null);
  await levels.fill('wire-model low medium high\nsecond-model none high');
  await page.locator('#saveBtn').click();
  await page.getByText('配置已保存并立即生效',{exact:true}).waitFor();assert.equal(lastPayload.protocol,'responses');assert.deepEqual(lastPayload.models,['wire-model','second-model']);
  assert.deepEqual(lastPayload.reasoning_models,{'wire-model':['low','medium','high'],'second-model':['none','high']});
  await page.locator('[data-edit="' + custom.id + '"]').click();
  await page.locator('#modelChoices button[aria-pressed=true]').first().waitFor();
  await page.locator('#customAdvanced summary').click();
  assert.equal(await levels.inputValue(),'wire-model low medium high\nsecond-model none high');
  await page.locator('#cancelDrawer').click();
  const model=custom.id+':wire-model';
  for(const key of ['judicial_messages','hearing_notice','case_intake']){await page.locator(`[data-purpose-provider="${key}"]`).selectOption(custom.id);await page.locator(`[data-purpose="${key}"]`).selectOption(model);}
  await page.locator('#savePurposeBtn').click();await page.getByText('各功能默认模型已保存并生效',{exact:true}).waitFor();assert.equal(purpose.judicial_messages,model);assert.equal(purpose.hearing_notice,model);assert.equal(purpose.case_intake,model);
  await page.locator('#purposeToggle').click();await page.locator('#purposeToggle').click();assert.equal(await page.locator('[data-purpose="judicial_messages"]').inputValue(),model);
  await page.locator('[data-purpose-provider="case_intake"]').selectOption('');await page.locator('#savePurposeBtn').click();await page.waitForFunction(()=>document.querySelector('[data-purpose-provider="case_intake"]').value==='');assert.equal(purpose.case_intake,'');
  await page.getByRole('button',{name:'接入 Kimi API',exact:true}).click();assert.equal(await levels.inputValue(),'');assert.equal(await page.locator('#apiUrl').inputValue(),'https://api.moonshot.cn/v1/chat/completions');assert.equal(await page.locator('#protocolChat').getAttribute('aria-pressed'),'true');await page.locator('#cancelDrawer').click();
  for(const width of [1440,1024])for(const dark of [false,true]){
   await page.setViewportSize({width,height:900});
   await page.evaluate(d=>{
    window.scrollTo(0,0);
    localStorage.setItem('theme',d?'dark':'light');
    window.dispatchEvent(new StorageEvent('storage',{key:'theme'}));
   },dark);
   await page.screenshot({path:path.join(out,`api-${width}-${dark?'dark':'light'}.png`)});
  }
  await page.locator(`[data-edit="${custom.id}"]`).click();await page.locator('#deleteCustom').click();assert(custom);await page.locator('#deleteCustom').click();await page.getByText('已移除自定义 API',{exact:true}).waitFor();assert.equal(custom,null);
  let releaseSync;
  syncGate=new Promise(resolve=>{releaseSync=resolve;});
  syncCalls=[];
  await page.clock.install();
  const firstSync=page.waitForRequest(request=>request.url().endsWith('/api/ai-providers/sync-models')&&request.method()==='POST');
  await page.goto(origin+'/settings-frame');
  const frame=page.frameLocator('iframe');
  await firstSync;
  assert.deepEqual(await frame.locator('.provider-name strong').allTextContents(),['DeepSeek','千问 AI 平台']);
  assert.deepEqual(await frame.locator('.guide-actions button').allTextContents(),['DeepSeek','千问']);
  await frame.locator('#advancedToggle').click();
  await frame.locator('#configureQianwen').click();
  await frame.locator('#setupManage').click();
  await frame.locator('#drawerTitle').waitFor();
  assert.equal(await frame.locator('#drawerTitle').textContent(),'千问 AI 平台');
  assert.equal(await frame.locator('#apiUrl').inputValue(),qianwen.api_url);
  assert.equal(await frame.locator('#qianwenHelp a').getAttribute('href'),qianwen.portal_url);
  assert.match(await frame.locator('#qianwenHelp').innerText(),/按量付费.*暂不支持 Token Plan/);
  await frame.locator('#cancelDrawer').click();
  await frame.locator('#defaultProvider').selectOption('qianwen');
  await frame.locator('#defaultModelSelect').selectOption('qianwen:plus');
  await frame.locator('#purposeToggle').click();
  await frame.locator('[data-purpose-provider="case_intake"]').selectOption('qianwen');
  await frame.locator('[data-purpose="case_intake"]').selectOption('qianwen:plus');
  await frame.locator('[data-model-menu="deepseek"]').click();
  const menu=frame.locator('[data-model-menu-panel="deepseek"]');
  builtin.models[0].label='官方 Flash 新版';
  builtin.model_sync={source:'官方模型表',updated_at:1780000000,message:''};
  syncGate=null;releaseSync();
  await menu.getByText(builtin.models[0].label,{exact:true}).waitFor();
  assert.match(await menu.innerText(),/官方模型表.*上次更新/);
  assert.equal(await frame.locator('#defaultModel').innerText(),'未设置');
  assert.equal(await frame.locator('#defaultModelSelect').inputValue(),'qianwen:plus');
  assert.equal(await frame.locator('[data-purpose="case_intake"]').inputValue(),'qianwen:plus');
  assert.equal(await page.evaluate(()=>window.modelChanges),1);
  await frame.locator('[data-edit="qianwen"]').click();
  await frame.locator('#apiKey').fill('fixture-no-real-key');
  const savedSync=page.waitForResponse(response=>response.url().endsWith('/api/ai-providers/sync-models'));
  await frame.locator('#saveBtn').click();
  await savedSync;
  assert.equal(lastPayload.api_key,'fixture-no-real-key');
  assert.equal(lastPayload.api_url,qianwen.api_url);
  assert.equal(await frame.locator('#configuredCount').innerText(),'1');
  builtin.model_sync.message='暂时无法连接，沿用上次模型列表';
  await frame.locator('#refreshBtn').click();
  await frame.getByText(/未能同步/).waitFor();
  await frame.locator('[data-model-menu="deepseek"]').click();
  await menu.getByText(/沿用上次模型列表/).waitFor();
  assert.deepEqual(syncCalls,['','','?force=true']);
  assert.equal(await page.evaluate(()=>window.modelChanges),2);
  assert.equal(await frame.locator('#defaultModelSelect').inputValue(),'qianwen:plus');
  assert.equal(await frame.locator('[data-purpose="case_intake"]').inputValue(),'qianwen:plus');
  await page.locator('iframe').evaluate(element=>element.style.display='none');
  await page.clock.fastForward(31*60*1000);
  assert.equal(syncCalls.length,3);
  builtin.model_sync.message='';
  const resumed=page.waitForResponse(response=>response.url().endsWith('/api/ai-providers/sync-models'));
  await page.locator('iframe').evaluate(element=>element.style.display='block');
  await resumed;
  await menu.getByText(/沿用上次模型列表/).waitFor({state:'hidden'});
  assert.equal(await page.evaluate(()=>window.modelChanges),2);
  await frame.locator('#defaultModelSelect').click();
  const choice=frame.locator('.settings-choices [role=option]').getByText('千问 base',{exact:true});
  qianwen.models[0].label='千问 更新版';
  const periodic=page.waitForResponse(response=>response.url().endsWith('/api/ai-providers/sync-models'));
  await page.clock.fastForward(31*60*1000);
  await periodic;
  await page.waitForFunction(()=>window.modelChanges===3);
  await choice.click();
  assert.equal(await frame.locator('#defaultModelSelect').inputValue(),'qianwen:base');
  assert.equal(await frame.locator('#defaultModelSelect option:checked').innerText(),'千问 更新版');
  assert.deepEqual(syncCalls,['','','?force=true','','']);
  const smsProvider=frame.locator('[data-purpose-provider="judicial_messages"]');
  const sms=frame.locator('[data-purpose="judicial_messages"]');
  const smsChanged=async value=>{
   purpose.judicial_messages=value;
   const previous=await sms.elementHandle();
   const refresh=page.waitForResponse(response=>response.url().endsWith('/api/ai-providers/purposes')&&response.request().method()==='GET');
   await page.evaluate(()=>window.dispatchEvent(new CustomEvent('apex:ai-purpose-models-changed',{detail:{source:'judicial-messages',keys:['judicial_messages']}})));
   await refresh;
   await previous.waitForElementState('hidden');
  };
  const saveChanges=async key=>{
   const index=await page.evaluate(()=>purposeChanges.length);
   await frame.locator('#savePurposeBtn').click();
   await page.waitForFunction(n=>purposeChanges.length>n,index);
   assert.deepEqual(await page.evaluate(()=>purposeChanges.at(-1)),{keys:[key],source:'ai-api-manager'});
  };
  assert.deepEqual(await smsProvider.locator('option').allTextContents(),['跟随 AI 默认 API','千问 AI 平台']);
  await smsChanged('deepseek-flash');
  await sms.locator('option:checked:disabled').waitFor({state:'attached'});
  assert.match(await sms.locator('option:checked').innerText(),/未配置/);
  assert.equal(await sms.inputValue(),'deepseek-flash');
  assert.equal(await frame.locator('[data-purpose="case_intake"]').inputValue(),'qianwen:plus');
  await saveChanges('case_intake');
  assert.deepEqual(purposeWrites.at(-1),{case_intake:'qianwen:plus'});
  assert.equal(purpose.judicial_messages,'deepseek-flash');
  await smsChanged('qianwen:plus');
  await sms.locator('option:checked[value="qianwen:plus"]').waitFor({state:'attached'});
  await frame.locator('[data-model-menu="qianwen"]').click();
  await frame.locator('[data-model-toggle="qianwen"][data-model="qianwen:plus"]').click();
  await page.waitForFunction(()=>window.modelChanges===4);
  assert.equal(await sms.inputValue(),'qianwen:plus');
  assert.match(await sms.locator('option:checked:disabled').innerText(),/已隐藏/);
  await sms.click();
  assert.deepEqual(await frame.locator('.settings-choices [role=option]').allTextContents(),['千问 更新版']);
  await frame.locator('.settings-choices [role=option]').click();
  await smsChanged('deepseek-flash');
  assert.equal(await sms.inputValue(),'qianwen:base');
  await saveChanges('judicial_messages');
  assert.deepEqual(purposeWrites.at(-1),{judicial_messages:'qianwen:base'});
  await smsProvider.selectOption('');
  await saveChanges('judicial_messages');
  assert.deepEqual(purposeWrites.at(-1),{judicial_messages:''});
  assert.equal(await sms.inputValue(),'');
  await smsProvider.selectOption('qianwen');
  assert.deepEqual(await sms.locator('option').allTextContents(),['千问 更新版']);
  await smsProvider.selectOption('');
  const count=purposeWrites.length;
  await frame.locator('#savePurposeBtn').click();
  await frame.getByText('没有要保存的更改',{exact:true}).waitFor();
  assert.equal(purposeWrites.length,count);
  await smsProvider.selectOption('qianwen');
  await smsChanged('qianwen:base');
  await smsChanged('');
  await sms.locator('option:checked[value=""]').waitFor({state:'attached'});
  assert.equal(await smsProvider.inputValue(),'');
  await page.setViewportSize({width:390,height:844});
  await frame.locator('[data-model-menu="qianwen"]').click();
  assert.equal(await frame.locator('.page').evaluate(el=>el.scrollWidth<=el.clientWidth),true);
  await page.goto(origin+'/mingsi-meeting');await page.locator('#customization-continue').click();await page.locator('#experience').waitFor();
  await page.goto(origin+'/mingsi-meeting');await page.locator('#customization-remember').check();await page.locator('#customization-continue').click();await page.locator('#experience').waitFor();
  await page.goto(origin+'/quick-approval');await page.locator('#experience').waitFor();
  assert.deepEqual(errors,[]);console.log('APPEARANCE_API_NOTICE_UI_OK: profile, Qianwen setup, model sync and fallback, unsaved drafts, OpenAI/Kimi presets, purpose controls, removal, notice opt-out');
 }finally{await browser.close();server.close();}
})().catch(error=>{console.error(error);server.close();process.exitCode=1;});
