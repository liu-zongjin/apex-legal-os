/* Isolated UI checks for extension settings, using fictional WorkBuddy permissions. */
const {chromium}=require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const fs=require('fs'),path=require('path'),http=require('http'),assert=require('assert'),acorn=require('acorn');
const root=path.resolve(__dirname,'..');
const index=fs.readFileSync(path.join(root,'frontend/index.html'),'utf8');
const app=fs.readFileSync(path.join(root,'frontend/app.js'),'utf8'),tree=acorn.parse(app,{ecmaVersion:'latest'});
const func=name=>{const node=tree.body.find(n=>n.type==='FunctionDeclaration'&&n.id.name===name);assert(node,name);return app.slice(node.start,node.end)};
const start=index.indexOf('        <section class="settings-section settings-group-leading active" data-settings-group="ai-extensions"');
const end=index.indexOf('\n        <div class="settings-group-intro" id="settings-group-intro-workspace"',start);
const list=index.slice(start,end);
assert(!index.includes("closeAskPanel();openCaseWorkflowsTab(0, '', 'tasks')"));
const pages={'/ai-api-manager':'ai-api-manager.html','/search-api-manager':'search-api-manager.html','/ocr-settings':'ocr-settings.html','/mcp-manager':'mcp-manager.html','/skill-manager':'skill-manager.html','/workbuddy-manager':'workbuddy-manager.html'};
const defaultPermissions={knowledge:true,cases:false,schedule:false,contacts:false,case_records:false,case_materials:false,deadlines:false,business_finance:false,documents:false,saved_memories:false,article_details:false,create_case:false,create_article:false,create_todo:false,add_material:false};
let permissions=defaultPermissions, enabled=false;
const saves=[];
const mcpServers=[['fixture_cases','示例服务·案例'],['fixture_laws','示例服务·法规'],['fixture_single','独立示例服务']].map(([id,name])=>({id,name,configured:true,usable:true,caption:'匿名连接',protocol_label:'HTTP',url:'https://example.invalid/a-long-service-address',tools:['示例工具'],portal_url:'https://example.invalid/settings',color:'#8b1f1f'}));
const server=http.createServer(async(req,res)=>{
 const url=new URL(req.url,'http://fixture'),pathname=url.pathname;
 const json=data=>{res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(data))};
 if(pathname==='/real'){res.setHeader('Content-Type','text/html; charset=utf-8');res.end(index);return;}
 if(pathname==='/fixture'){
  res.setHeader('Content-Type','text/html; charset=utf-8');
  res.end(`<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="/static/apex-design-tokens.css"><link rel="stylesheet" href="/static/style.min.css"><link rel="stylesheet" href="/static/settings-accordion.css"><link rel="stylesheet" href="/static/task-center-settings.css"><style>body{display:block;overflow:auto}.settings-modal{display:block;position:static;width:900px;max-width:100%;padding:30px;background:var(--bg-card)}iframe{width:100%;height:760px;border:0}</style><div class="settings-modal" id="settings-fixture"><div class="settings-modal-body" data-settings-choices>${list}</div></div><script>
   const TAB_TYPES={ARTICLE:'article',RESEARCH_PROJECTS:'research',CASE_FILES:'casefiles',CASE_MANAGER:'case',AI_ASK:'ask',CASE_AI:'caseai',USER_MANUAL:'manual',AI_API_MANAGER:'ai',SEARCH_API_MANAGER:'search',OCR_SETTINGS:'ocr',MCP_MANAGER:'mcp',SKILL_MANAGER:'skill',WORKBUDDY_MANAGER:'workbuddy'};
   const SETTINGS_TAB_TYPES=new Set([TAB_TYPES.AI_API_MANAGER,TAB_TYPES.SEARCH_API_MANAGER,TAB_TYPES.OCR_SETTINGS,TAB_TYPES.MCP_MANAGER,TAB_TYPES.SKILL_MANAGER,TAB_TYPES.USER_MANUAL]);
   let tabState={tabs:[],activeTabId:'main'},settingsReturnTabType=null,appStartupComplete=true;const hibernatedTabState=new Map(),askCitationReturnByTabId=new Map();
   const routes={ai:'/ai-api-manager',search:'/search-api-manager',ocr:'/ocr-settings',mcp:'/mcp-manager',skill:'/skill-manager',workbuddy:'/workbuddy-manager'};
   function $(id){return document.getElementById(id)}function isAskWorkspaceTab(){return false}function detachAskPanelFromTab(){}function saveTabsState(){}function renderTabs(){}function switchTab(id){tabState.activeTabId=id}function showToast(){}function closeSettingsModal(){StellaTaskSettings.close();document.getElementById('settings-fixture').hidden=true}function openSettingsModal(section){window.returnedSection=section;document.getElementById('settings-fixture').hidden=false}function openArticleInTab(id){window.openedArticle=id}
   function openTab(type,title){const tab={id:'setting-tab',type,title,data:{}};tabState.tabs=[tab];tabState.activeTabId=tab.id;const el=document.createElement('div');el.id=tab.id;const f=document.createElement('iframe');f.src=routes[type];el.append(f);document.body.append(el)}
   ${func('hasPendingNoteWrite')}\n${func('removeClosedTabPage')}\n${func('closeTab')}\n${func('openWorkbuddyTaskCenter')}\n${func('openWorkbuddyFromSettings')}\n${func('handleExtensionSettingsReturn')}\n${func('openRequestedExtensionSettings')}
   window.addEventListener('message',handleExtensionSettingsReturn);
   </script><script defer src="/static/automation-filing-menus.js"></script><script defer src="/static/ai-task-center.js"></script>
   <script defer src="/static/task-center-settings.js"></script><script defer src="/static/workbuddy-settings.js"></script>`);return;
 }
 if(pathname==='/api/ai-task-center')return json({workbuddy:enabled,codex:false});
 if(pathname==='/api/workbuddy/settings'){
  if(req.method==='PUT'){let body='';for await(const part of req)body+=part;permissions=JSON.parse(body);saves.push(permissions);enabled=true;}
  if(req.method==='DELETE'){permissions=defaultPermissions;enabled=false;}
  return json({enabled,registered:enabled,connection_state:enabled?'registered':'missing',permissions});
 }
 if(pathname==='/api/workbuddy/open' && req.method==='POST')return json({opened:true});
 if(pathname.startsWith('/api/')){
  if(pathname==='/api/mcp-servers')return json({servers:mcpServers,configured_count:3,total_count:3,pending_auth_count:0});
  if(pathname==='/api/mcp-servers/fixture_single/test')return json({ok:true,latency_ms:10});
  if(pathname==='/api/search-providers')return json({selected:'builtin',providers:[]});
  if(pathname==='/api/ocr-settings')return json({key_mode:'shared',configured:true,key_masked:'••••',managed_mode:false,managed_key:false});
  if(pathname==='/api/skills')return json({skills:[],summary:{total:0,created:0,applied:0,plugins:0}});
  return json({providers:[],configured_count:0,models:[],summary:{},categories:[]});
 }
 const file=pages[pathname] ? path.join(root,'frontend',pages[pathname]) : pathname.startsWith('/static/') ? path.join(root,'frontend',pathname.slice(8)) : '';
 if(file && fs.existsSync(file) && fs.statSync(file).isFile()){
  const ext=path.extname(file);res.setHeader('Content-Type',ext==='.css'?'text/css':ext==='.js'?'application/javascript':ext==='.jpg'?'image/jpeg':'text/html; charset=utf-8');res.end(fs.readFileSync(file));return;
 }
 if(pathname==='/'){res.setHeader('Content-Type','text/html');res.end('<main>fixture</main>');return;}
 res.writeHead(404);res.end();
});
(async()=>{
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const executablePath=process.env.STELLA_CHROME_EXECUTABLE;
 if(executablePath) assert.match(path.basename(fs.realpathSync(executablePath)), /^chrome-headless-shell(?:\.exe)?$/, 'Use Playwright’s bundled headless shell only');
 const origin='http://127.0.0.1:'+server.address().port,browser=await chromium.launch({headless:true,executablePath});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:900},reducedMotion:'reduce'});
  await page.goto(origin+'/fixture?open_article=8');
  await page.locator('#workbuddy-card:visible').waitFor();
  assert.equal(await page.evaluate(()=>window.openedArticle),8);
  assert(!page.url().includes('open_article'));
  const cards=page.locator('#settings-section-manage > button');assert.equal(await cards.count(),7);
  const boxes=await cards.evaluateAll(els=>els.map(el=>{const r=el.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width}}));
  assert(Math.abs(boxes[0].y-boxes[1].y)<2 && boxes[1].x>boxes[0].x,'settings cards should use two columns');
  assert(boxes[2].y>boxes[0].y && Math.abs(boxes[0].width-boxes[1].width)<2);
  await page.screenshot({path:'/private/tmp/stella-extension-grid.png'});
  await page.locator('#workbuddy-card').click();
  const panel=page.locator('#task-center-settings');
  await panel.waitFor();
  assert.equal(await page.locator('#setting-tab iframe').count(),0,'the settings card must not launch a task tab');
  await panel.getByRole('button',{name:'打开任务中心',exact:true}).click();
  let frame=page.frameLocator('#setting-tab iframe');
  await frame.getByRole('heading',{name:'WorkBuddy 任务中心',exact:true}).waitFor();
  await frame.getByRole('button',{name:'切换至 Codex 任务中心'}).waitFor();
  await frame.getByRole('button',{name:'切换至 Kimi 任务中心'}).waitFor();
  await frame.getByRole('button',{name:'连接图解'}).click();
  await frame.locator('#wb-trust[open] .wb-connector-map').getByText('stella-local',{exact:true}).waitFor();
  assert.equal(saves.length,0,'reading the guide cannot grant access');
  await frame.locator('.wb-nav a[href="#wb-connect-title"]').click();
  await frame.getByRole('button',{name:'连接 WorkBuddy',exact:true}).click();
  await frame.locator('[data-workbuddy-scope="cases"][aria-checked="false"]').waitFor();
  assert.equal(saves.length,1);
  assert.deepStrictEqual(Object.keys(saves[0]).filter(key=>saves[0][key]),['knowledge']);
  await frame.locator('[data-workbuddy-scope="cases"]').click();
  await frame.getByRole('button',{name:'保存权限',exact:true}).click();
  await frame.locator('#wb-quick-title').waitFor();
  assert.equal(saves.length,2);
  assert.deepStrictEqual(Object.keys(saves[1]).filter(key=>saves[1][key]).sort(),['cases','knowledge']);
  await Promise.all([
   page.waitForResponse(res=>res.url()===origin+'/api/workbuddy/settings' && res.request().method()==='GET'),
   page.locator('#setting-tab iframe').evaluate(el=>el.contentWindow.location.reload())
  ]);
  await frame.getByRole('link',{name:'权限设置',exact:true}).click();
  await frame.locator('[data-workbuddy-scope="cases"][aria-checked="true"]').waitFor();
  await frame.getByRole('button',{name:'返回设置'}).click();
  await page.locator('#setting-tab').waitFor({state:'detached'});
  assert.equal(await page.evaluate(()=>window.returnedSection),'manage');
  for(const [type,route] of [['ai','/ai-api-manager'],['search','/search-api-manager'],['ocr','/ocr-settings'],['mcp','/mcp-manager?mail=qq_exmail'],['mcp','/mcp-manager'],['skill','/skill-manager']]){
   await page.evaluate(({type,route})=>{openTab(type,type);document.querySelector('#setting-tab iframe').src=route;window.returnedSection='';}, {type,route});
   frame=page.frameLocator('#setting-tab iframe');
   await frame.getByRole('button',{name:'返回设置'}).waitFor();
   const titleBox=await frame.locator('main h1').boundingBox(),returnBox=await frame.getByRole('button',{name:'返回设置'}).boundingBox();
   assert(Math.abs((titleBox.y+titleBox.height/2)-(returnBox.y+returnBox.height/2))<3,`${route}: return control should share the title row`);
   await frame.locator('body').evaluate(el=>el.classList.add('dark','dark-mode'));
   const colors=await frame.getByRole('button',{name:'返回设置'}).evaluate(el=>{const s=getComputedStyle(el);return {text:s.color,background:s.backgroundColor}});
   const luminance=value=>{const rgb=value.match(/[\d.]+/g).slice(0,3).map(Number).map(x=>{x/=255;return x<=0.04045?x/12.92:((x+0.055)/1.055)**2.4});return rgb[0]*0.2126+rgb[1]*0.7152+rgb[2]*0.0722};
   const light=[luminance(colors.text),luminance(colors.background)].sort((a,b)=>b-a);
   assert((light[0]+0.05)/(light[1]+0.05)>=4.5,`${route}: dark return button needs readable contrast`);
   await page.evaluate(()=>handleExtensionSettingsReturn({origin:'https://other.invalid',data:{type:'apex:return-extension-settings',version:1},source:document.querySelector('#setting-tab iframe').contentWindow}));
   assert.equal(await page.locator('#setting-tab').count(),1,'foreign origin must be ignored');
   await page.evaluate(()=>handleExtensionSettingsReturn({origin:location.origin,data:{type:'apex:return-extension-settings',version:1},source:window}));
   assert.equal(await page.locator('#setting-tab').count(),1,'unrelated frame must be ignored');
   await frame.getByRole('button',{name:'返回设置'}).click();
   await page.locator('#setting-tab').waitFor({state:'detached'});
   assert.equal(await page.evaluate(()=>window.returnedSection),'manage');
  }
  await page.setViewportSize({width:600,height:900});
  const small=await cards.evaluateAll(els=>els.slice(0,2).map(el=>{const r=el.getBoundingClientRect();return {x:r.x,y:r.y}}));
  assert(small[1].y>small[0].y && Math.abs(small[1].x-small[0].x)<2,'narrow settings should use one column');
  await page.evaluate(()=>document.body.classList.add('dark-mode'));
  assert(await cards.first().isVisible());
  await page.goto(origin+'/fixture?settings=ai-extensions');
  await page.evaluate(()=>openRequestedExtensionSettings());
  assert.equal(await page.evaluate(()=>window.returnedSection),'manage');assert(!page.url().includes('settings='));
  await page.setViewportSize({width:1440,height:900});
  await page.goto(origin+'/workbuddy-manager');
  await page.getByRole('heading',{name:'WorkBuddy 任务中心',exact:true}).waitFor();
  await page.screenshot({path:'/private/tmp/stella-workbuddy-settings.png'});
  await page.setViewportSize({width:390,height:844});
  await page.evaluate(()=>document.body.classList.add('dark-mode'));
  assert(await page.getByRole('button',{name:'返回设置'}).isVisible());
  const mobileTitle=await page.locator('main h1').boundingBox(),mobileReturn=await page.getByRole('button',{name:'返回设置'}).boundingBox();
  assert(Math.abs((mobileTitle.y+mobileTitle.height/2)-(mobileReturn.y+mobileReturn.height/2))<3,'WorkBuddy title and return control should fit on a narrow screen');
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'WorkBuddy should fit a narrow viewport');
  await page.screenshot({path:'/private/tmp/stella-workbuddy-settings-mobile.png'});
  await page.getByRole('button',{name:'返回设置'}).click();
  await page.waitForURL(url=>url.pathname==='/' && url.searchParams.get('settings')==='ai-extensions');
  const mcpPage=await browser.newPage({reducedMotion:'reduce'});
  await mcpPage.goto(origin+'/mcp-manager');
  await mcpPage.locator('[data-group-toggle]').click();
  for(const width of [1440,1080,1024,860,560,390]){
   await mcpPage.setViewportSize({width,height:900});
   for(const dark of [false,true]){
    await mcpPage.locator('body').evaluate((body,dark)=>body.classList.toggle('dark',dark),dark);
    const clipped=await mcpPage.locator('.provider-actions .icon-btn:visible').evaluateAll(children=>children.flatMap(button=>{
     const r=button.getBoundingClientRect(),row=button.closest('.provider,.group-head').getBoundingClientRect();
     return r.left<row.left || r.right>row.right || r.top<row.top || r.bottom>row.bottom ? [button.textContent] : [];
    }));
    assert.deepEqual(clipped,[],`${width}px MCP controls should stay within their card`);
   }
  }
  await mcpPage.setViewportSize({width:1024,height:768});
  await mcpPage.locator('[data-test="fixture_single"]').click();
  await mcpPage.getByText('连接正常，响应 10 ms').waitFor();
  await mcpPage.close();
  const appPage=await browser.newPage({viewport:{width:1440,height:900},reducedMotion:'reduce',serviceWorkers:'block'});
  await appPage.route('**/*',route=>new URL(route.request().url()).origin===origin ? route.continue() : route.abort());
  await appPage.addInitScript(()=>localStorage.setItem('stella.welcome.dismissed.v1','1'));
  await appPage.goto(origin+'/real');
  await appPage.waitForFunction(()=>typeof appStartupComplete!=='undefined' && appStartupComplete,null,{timeout:15000});
  await appPage.evaluate(()=>openSettingsModal('manage'));
  for(const [name,selector] of [
   ['AI API 管理','iframe.ai-api-manager-frame'],['搜索引擎 API','iframe[title="搜索引擎 API"]'],
   ['OCR 配置与测试','iframe.ocr-settings-frame'],['邮箱配置','iframe.mcp-manager-frame'],
   ['MCP 服务管理','iframe.mcp-manager-frame'],['Skill 管理','iframe.skill-manager-frame']
  ]){
   await appPage.locator('#settings-section-manage button').filter({hasText:name}).click();
   const realFrame=appPage.frameLocator(selector);
   await realFrame.getByRole('button',{name:'返回设置'}).click();
   await appPage.locator('#settings-modal-overlay.open #settings-section-manage.active').waitFor();
   assert.equal(await appPage.locator(selector).count(),0,`${name} tab should close`);
  }
  const entry=appPage.locator('#workbuddy-task-btn:has(+ #tools-anchor)');
  const task=appPage.frameLocator('iframe.workbuddy-frame');
  const preferences=appPage.locator('#task-center-settings');
  await appPage.locator('#workbuddy-card').click();
  await preferences.waitFor();
  assert.equal(await appPage.locator('iframe.workbuddy-frame').count(),0);
  await preferences.locator('[aria-label="只显示 Codex"]').click();
  assert.deepEqual(await entry.locator('img:visible').evaluateAll(items=>items.map(img=>img.dataset.logo)),['codex']);
  assert.equal(await entry.getAttribute('aria-label'),'Codex 任务中心');
  await preferences.getByRole('button',{name:'恢复自动显示'}).click();
  assert.deepEqual(await entry.locator('img:visible').evaluateAll(items=>items.map(img=>img.dataset.logo)),['workbuddy']);
  assert.equal(saves.length,2,'display choices never grant access');
  await preferences.getByRole('button',{name:'打开任务中心',exact:true}).click();
  await task.getByRole('button',{name:'返回设置'}).click();
  await appPage.locator('#settings-modal-overlay.open #settings-section-manage.active').waitFor();
  assert.equal(await appPage.locator('iframe.workbuddy-frame').count(),0);
  await appPage.evaluate(()=>closeSettingsModal());
  await entry.focus();
  await appPage.keyboard.press('Enter');
  await task.locator('#wb-demo').waitFor();
  assert(await task.locator('.apex-settings-return').isHidden());
  assert(await appPage.evaluate(()=>TOOL_TAB_TYPES.has(TAB_TYPES.WORKBUDDY_MANAGER)));
  await task.locator('.wb-nav a[href="#wb-quick-title"]').click();
  await task.locator('#wb-search').fill('保留搜索');
  await appPage.evaluate(()=>openSettingsModal('manage'));
  await appPage.locator('#workbuddy-card').click();
  await preferences.getByRole('button',{name:'打开任务中心',exact:true}).click();
  await task.locator('.apex-settings-return').waitFor();
  await entry.click();
  assert.equal(await appPage.locator('.workbuddy-frame').count(),1);
  assert.equal(await task.locator('#wb-search').inputValue(),'保留搜索');
  assert(await task.locator('.apex-settings-return').isHidden());
  await task.locator('#wb-demo').click();
  await task.locator('#wb-trust[open] .wb-connector-map').getByText('stella-local',{exact:true}).waitFor();
  assert(await appPage.locator('#stella-welcome').isHidden());
  await task.locator('.wb-nav a[href="#wb-quick-title"]').click();
  assert.equal(await task.locator('#wb-search').inputValue(),'保留搜索');
  for (const width of [1440,1024,761,390,320]) {
   await appPage.setViewportSize({width,height:850});
   // Adjacent actions resize together. Compare all three boxes in the same animation frame.
   const [tools,center,bell]=await appPage.evaluate(()=>['tools-anchor','workbuddy-task-btn','system-messages-btn']
     .map(id=>document.getElementById(id).getBoundingClientRect().toJSON()));
   assert(center.x+center.width<=tools.x+1 && tools.x+tools.width<=bell.x+1 && bell.x<width, 'toolbar placement '+width);
  }
  await appPage.setViewportSize({width:1440,height:900});
  await task.getByRole('button',{name:'切换至 Codex 任务中心'}).click();
  await task.locator('body[data-agent="codex"]').waitFor();
  assert(await task.locator('#wb-demo').isHidden());
  await appPage.evaluate(()=>StellaWelcome.open('workbuddy'));
  await appPage.locator('.welcome-connector .wb-connector-map').getByText('stella-local',{exact:true}).waitFor();
  await appPage.locator('.welcome-visit').click();
  assert.equal(await task.locator('body').getAttribute('data-agent'),'codex');
  assert.equal(saves.length,2,'viewing a WorkBuddy lesson must not change access');
  await appPage.evaluate(()=>closeTab(tabState.activeTabId));
  await appPage.locator('.welcome-close').click();
  assert(await appPage.locator('#settings-modal-overlay').isHidden());
  assert.equal(await appPage.locator('#ask-panel').getByRole('button',{name:'执行任务',exact:true}).count(),0);
  await appPage.close();
  console.log('extension settings grid, WorkBuddy and return navigation passed');
 }finally{await browser.close();server.close();}
})().catch(error=>{console.error(error);server.close();process.exitCode=1});
