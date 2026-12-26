// Optional real-worker QA with anonymous data and a fresh standalone storage context.
const {chromium,webkit}=require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const http=require('http'),fs=require('fs'),path=require('path'),assert=require('assert');
const phoneHeight=Number(process.env.STELLA_QA_HEIGHT||844);
const root=process.cwd(),version=/SHELL_VERSION = '(\d+)'/.exec(fs.readFileSync(path.join(root,'frontend/case-manager-sw.js'),'utf8'))[1];
const fixtures={'/api/domains':[], '/api/authors':[], '/api/tag-categories':[], '/api/custom-tags':[], '/api/articles':{articles:[],total:0,page:1,page_size:10},'/api/saved-views':[], '/api/brand':{custom:false,revision:'default',configured:false},'/api/server-status':{status:'current'}, '/api/case-manager/dashboard':{counts:{}}, '/api/case-manager/cases':[], '/api/case-manager/todos':[], '/api/case-manager/hearings':[], '/api/case-manager/preservations':[], '/api/case-manager/appeals':[], '/api/case-manager/offline-snapshot':{cases:{active:[],trash:[]},todos:[],hearings:[],preservations:[],appeals:[],snapshot_version:1,generated_at:new Date().toISOString()}};
fixtures['/api/domains/discovery-status']={queued:0,processed:0,total:0,pending_suggestions:0};
const sampleCase={id:1,title:'测试案件：'+ '较长的案件名称与当事人信息'.repeat(8),case_type:'民事',parties:[],case_numbers:[],todos:[],hearings:[],preservations:[],appeals:[],audit_logs:[]};
fixtures['/api/case-manager/cases']={items:[sampleCase]};
fixtures['/api/case-manager/cases/1']=sampleCase;
fixtures['/api/case-manager/offline-snapshot'].cases={active:[sampleCase],trash:[]};
for(const tab of ['todos','hearings','preservations','appeals'])fixtures['/api/case-manager/'+tab]={items:[]};
let serverUnavailable=false;
const server=http.createServer((req,res)=>{
 if(serverUnavailable){req.socket.destroy();return;}
 const u=new URL(req.url,'http://localhost');
 const signedIn=(req.headers.cookie||'').includes('fixture_session=yes');
 if(req.method==='POST'&&u.pathname==='/login'){res.writeHead(303,{'Set-Cookie':'fixture_session=yes; Path=/; HttpOnly; SameSite=Lax','Location':'/'});return res.end();}
 if(u.pathname==='/'&&!signedIn || u.pathname==='/login'){res.setHeader('Content-Type','text/html');return res.end('<meta charset="utf-8"><title>登录法律操作系统</title><form action="/login" method="post"><input name="username"><input name="password"><button>登录</button></form>');}
 if(u.pathname==='/api/pwa/session-status'){res.setHeader('Content-Type','application/json');return res.end(JSON.stringify({server_reachable:true,authenticated:signedIn,shell_version:version}));}
 if(u.pathname.startsWith('/api/')&&!signedIn&&!['/api/brand','/api/server-status'].includes(u.pathname)){res.writeHead(401,{'Content-Type':'application/json'});return res.end('{"detail":"login required"}');}
 if(process.env.STELLA_QA_DISPLAY==='1'&&u.pathname==='/api/storage/uploads'){res.writeHead(503,{'Content-Type':'application/json'});return res.end('{"detail":"匿名测试：读取暂不可用"}');}
 if(u.pathname==='/api/case-manager/cases'&&u.searchParams.has('case_id')){res.setHeader('Content-Type','application/json');return res.end(JSON.stringify(sampleCase));}
 if(u.pathname==='/api/preferences/legal-assistant-tool-order' && req.method==='PUT'){
   let data='';req.setEncoding('utf8');req.on('data',chunk=>data+=chunk);
   return req.on('end',()=>{fixtures[u.pathname]=JSON.parse(data);res.setHeader('Content-Type','application/json');res.end(data);});
 }
 if(u.pathname.startsWith('/api/')){res.setHeader('Content-Type','application/json');return res.end(JSON.stringify(fixtures[u.pathname]||{}));}
 let file=(u.pathname==='/'||u.pathname==='/app-shell')?'index.html':u.pathname==='/case-manager'?'case-manager.html':u.pathname==='/brand-logo.png'?'stella-brand.png':u.pathname.replace(/^\/static\//,'').slice(u.pathname.startsWith('/static/')?0:1);
 if(/^\/(app-icon-\d+|apple-touch-icon(?:-\d+x\d+)?)(?:-precomposed)?\.png$/.test(u.pathname))file='static/'+file.replace('-precomposed','');
 if(u.pathname==='/case-manager-sw.js')file='case-manager-sw.js';
 if(u.pathname.includes('manifest')){res.setHeader('Content-Type','application/manifest+json');return res.end(JSON.stringify({id:'/case-manager',start_url:'/',name:'Stella',display:'standalone'}));}
 const f=path.join(root,'frontend',file);if(!fs.existsSync(f)||fs.statSync(f).isDirectory()){res.statusCode=404;return res.end();}
 res.setHeader('Content-Type',({'.js':'application/javascript','.json':'application/json','.css':'text/css','.html':'text/html','.png':'image/png'})[path.extname(f)]||'application/octet-stream');
 if(file==='index.html'||file==='case-manager.html')res.setHeader('X-APEX-Shell-Version',version);
 if(file==='case-manager-sw.js')res.setHeader('Service-Worker-Allowed','/');res.end(fs.readFileSync(f));
});
(async()=>{await new Promise(r=>server.listen(0,'127.0.0.1',r));const origin='http://127.0.0.1:'+server.address().port;
const useWebKit=process.env.STELLA_QA_WEBKIT==='1';
const publicCases=process.env.STELLA_QA_PUBLIC_CASES==='1';
const browser=await (useWebKit?webkit:chromium).launch(useWebKit?{headless:true,timeout:30000,executablePath:process.env.STELLA_TEST_WEBKIT_PATH}:{headless:true});
const desktopReview=publicCases||process.env.STELLA_QA_DESKTOP_DISPLAY==='1';
const context=await browser.newContext({viewport:desktopReview?{width:1440,height:900}:{width:390,height:phoneHeight},...(desktopReview?{userAgent:'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15 LegalKB-NativeShell'}:{}),hasTouch:process.env.STELLA_QA_TOUCH==='1',reducedMotion:'reduce'});
if(!desktopReview)await context.addInitScript(()=>{
  Object.defineProperty(navigator,'standalone',{get:()=>true});
  if (window === top) localStorage.setItem('stella.homeWorkbench.v1',JSON.stringify({mode:'both',interval:0}));
});
await context.addInitScript(()=>{
  if (window.top===window) localStorage.setItem('stella.welcome.dismissed.v1','1');
});
const page=await context.newPage();const errors=[],transportErrors=[];
page.on('pageerror',e=>{
 // WebKit reports cancelled navigation requests and disconnected fixture API requests as transport events.
 if(useWebKit && /127\.0\.0\.1:\d+\/api\//.test(e.message) && e.message.includes('due to access control checks'))transportErrors.push(e.message);
 else errors.push(e.message);
});
if(desktopReview){
 fixtures['/api/ai-ask-models']={default_model:'deepseek-flash',groups:[{provider:'deepseek',label:'DeepSeek',models:[{value:'deepseek-flash',label:'DeepSeek Flash'},{value:'deepseek-v4-pro',label:'DeepSeek Pro'}]}]};
 await context.addCookies([{name:'fixture_session',value:'yes',url:origin}]);
 await page.goto(origin+'/?native-shell=1');
 await page.waitForFunction(()=>appStartupComplete&&typeof openAskPanel==='function');
 assert(await page.evaluate(()=>!document.documentElement.classList.contains('stella-mobile')));

 if(publicCases)await require('./ask_case_report_ui')(page,useWebKit?'webkit':'chromium');
 else await require('./desktop_display_review_ui')(page,useWebKit?'webkit':'chromium');
 if(process.env.STELLA_QA_DISPLAY==='1')await require('./display_layout_review_ui')(page,useWebKit?'webkit':'chromium');
 assert.deepEqual(errors,[]);await browser.close();server.close();return;
}
// A Home Screen app with no Safari cookies or caches must offer login, not offline-only cases.
await page.goto(origin+'/case-manager'); await page.waitForFunction(()=>document.title==='登录法律操作系统');
assert.equal(await page.locator('#tab-bar').count(),0);await page.locator('button').click();
await page.waitForURL(origin+'/');
await page.goto(origin+'/');
await page.waitForFunction(()=>!!navigator.serviceWorker.controller);
assert(await page.evaluate(async shellVersion=>{
 const cache=await caches.open('legal-kb-app-shell-v'+shellVersion);
 return !!(await cache.match('/__stella_home_ready__/'+shellVersion));
},version),'the active worker must have prepared the current home shell');
// Expired cookie inside a case iframe must move the entire app to login.
await context.clearCookies();await page.evaluate(()=>openCaseManagerTab());
await page.waitForURL('**/login?next=*');assert.equal(await page.title(),'登录法律操作系统');
await page.locator('button').click();await page.waitForURL(origin+'/');
await page.waitForFunction(()=>!!navigator.serviceWorker.controller);
await page.waitForFunction(()=>typeof initKnowledgeDirectory==='function' && appStartupComplete);
if(process.env.STELLA_QA_DISPLAY==='1'){await require('./display_layout_review_ui')(page,useWebKit?'webkit':'chrome');assert.deepEqual(errors,[]);await browser.close();server.close();return;}
if(process.env.STELLA_QA_EFFICIENCY==='1'){await require('./mobile_efficiency_menu_ui')(page,useWebKit?'webkit':'chrome');assert.deepEqual(errors,[]);await browser.close();server.close();return;}

// The second dashboard used to lose its first action on a phone. Also test
// the real narrow toolbar and long metadata, not only the document width.
await page.evaluate(()=>switchTab('main'));
for (const [width,height] of [[320,568],[390,844],[760,900],[780,390],[844,390]]) {
 await page.setViewportSize({width,height});
 await page.waitForFunction(()=>getComputedStyle(document.body).getPropertyValue('--mobile-hit').trim()==='44px');
 for (const kind of ['case','knowledge']) {
  await page.locator('.home-workbench-switch [data-page="'+kind+'"]').click();
  const actions = page.locator('.kb-home-hero-copy:not([hidden]) .kb-home-actions > button');
  assert.equal(await actions.count(),3);
  for (const btn of await actions.all()) {
   assert(await btn.evaluate(el=>{
    const r=el.getBoundingClientRect(), outer=el.closest('.kb-home-hero').getBoundingClientRect();
    return r.width>0 && r.height>=40 && r.x>=outer.x-1 && r.right<=outer.right+1 &&
      r.bottom<=outer.bottom+1 && el.scrollWidth<=el.clientWidth+1;
   }),width+' '+kind+' '+await btn.innerText());
  }
 }
 const issues=await page.evaluate(()=>{
  const errors=[];
  const header=document.querySelector('#tab-page-main > .topbar');
  const inputs=[...header.querySelectorAll('.sidebar-toggle,#page-title,.search-input-wrap,#fuzzy-toggle-container,#density-trigger,.topbar-right > button')];
  const visible=inputs.filter(n=>n.offsetWidth>0);
  for(const [i,n] of visible.entries()){
   const r=n.getBoundingClientRect();
   if(r.left<0 || r.right>innerWidth+1) errors.push(n.id||n.className);
   for(const other of visible.slice(i+1)){
    const p=other.getBoundingClientRect();
    if(Math.min(p.right,r.right)-Math.max(p.left,r.left)>1 && Math.min(p.bottom,r.bottom)-Math.max(p.top,r.top)>1)
     errors.push([n.id||n.className,other.id||other.className]);
   }
  }
  if(document.querySelector('#tab-page-main').scrollWidth>document.querySelector('#tab-page-main').clientWidth+1)errors.push('page');
  return errors;
 });
 assert.deepEqual(issues,[],JSON.stringify({width,issues}));
}
await page.setViewportSize({width:320,height:568});
await page.evaluate(()=>{
 renderArticles([{id:99,title:'匿名长标题'.repeat(8),source_filename:'example_'.repeat(16)+'.docx',
  created_at:'2026-11-15',tags:['作者:'+'示例'.repeat(15),'实务','案例'],domains:[]}]);
 renderHomeReminderCenter({items:[{type:'todos',label:'待办',due_at:'2026-11-18 09:30',title:'核实证据交换时间及地点',target:{}}]});
});
assert(await page.locator('.article-metadata-bar').first().evaluate(n=>n.scrollWidth<=n.clientWidth+1));
assert(await page.locator('#reminder-center-list .kb-reminder-copy').first().evaluate(n=>n.offsetWidth>200));
await page.locator('#search-input').fill('示例');
assert(!await page.locator('.kb-reminder-center').isVisible());
assert(await page.locator('.kb-home-hero-copy:not([hidden]) .kb-home-actions').isVisible());
await page.locator('#search-clear').click();
await page.locator('.kb-reminder-center').waitFor({state:'visible'});
await page.setViewportSize({width:761,height:900});
await page.waitForFunction(()=>!getComputedStyle(document.body).getPropertyValue('--mobile-hit'));
for(const width of (process.env.STELLA_QA_WIDTH?[Number(process.env.STELLA_QA_WIDTH)]:[320,375,390,430,768])){
 await page.setViewportSize({width,height:phoneHeight});
 for(const dark of [false,true]){
  await page.evaluate(dark=>document.body.classList.toggle('dark-mode',dark),dark);
  for(const section of ['workspace','appearance','security','system','backup']){
   await page.evaluate(section=>openSettingsModal(section),section);
   const overflow=await page.locator('.settings-modal').evaluate(n=>({width:n.clientWidth,scroll:n.scrollWidth,bodyWidth:n.querySelector('.modal-body').clientWidth,bodyScroll:n.querySelector('.modal-body').scrollWidth,bodyOffset:n.querySelector('.modal-body').offsetWidth}));

   assert(overflow.width>0 && overflow.scroll<=overflow.width+2 && overflow.bodyScroll<=overflow.bodyOffset+2,JSON.stringify({width,dark,section,overflow}));
  }
  await page.evaluate(()=>closeSettingsModal());
  for(const [open,selector,close] of [['openOfflineCacheManager','.offline-cache-modal','closeOfflineCacheManager'],['openPagesOverview','#open-pages-overview','closeOpenPagesOverview'],['openAskPanel','#ask-panel','closeAskPanel']]){
   await page.evaluate(name=>window[name](),open);await page.locator(selector).waitFor({state:'visible'});await page.waitForTimeout(300);
   const bounds=await page.locator(selector).evaluate(n=>{const r=n.getBoundingClientRect();return {left:r.left,right:r.right,width:n.clientWidth,scroll:n.scrollWidth};});

   assert(bounds.left>=-2&&bounds.right<=width+2&&bounds.scroll<=bounds.width+2,JSON.stringify({width,dark,selector,bounds}));
   if(process.env.STELLA_MOBILE_QA_OUTPUT){fs.mkdirSync(process.env.STELLA_MOBILE_QA_OUTPUT,{recursive:true});await page.screenshot({path:path.join(process.env.STELLA_MOBILE_QA_OUTPUT,`${useWebKit?'webkit':'chrome'}-${open}-${width}-${dark?'dark':'light'}.png`)});}
   await page.evaluate(name=>window[name](),close);
  }

 }
}
await page.setViewportSize({width:390,height:phoneHeight});
await page.evaluate(()=>openCaseManagerTab());await page.waitForFunction(()=>document.querySelector('.tab-page.active iframe[src*="case-manager"]'));
// Exercise the actual mobile case screens at narrow and wide phone widths.
const frame=await (await page.locator('.tab-page.active iframe[src*="case-manager"]').elementHandle()).contentFrame();
await frame.waitForFunction(()=>window.__apexCaseManagerInteractive===true);
assert(await frame.evaluate(()=>syncOfflineSnapshot(false)));
for(const width of (process.env.STELLA_QA_WIDTH?[Number(process.env.STELLA_QA_WIDTH)]:[320,375,390,430,768])){
 await page.setViewportSize({width,height:phoneHeight});
 for(const dark of [false,true]){
 await frame.evaluate(dark=>{document.documentElement.classList.toggle('dark-mode',dark);document.body.classList.toggle('dark-mode',dark);},dark);
 for(const tab of ['cases','todos','hearings','preservations','appeals','judicialMessages','caseCalendar','import']){
  await frame.evaluate(tab=>switchTab(tab),tab);await page.waitForTimeout(100);
  const overflow=await frame.evaluate(()=>[...document.querySelectorAll('.topbar,.main,.drawer.show')].map(n=>({class:n.className,width:n.clientWidth,scroll:n.scrollWidth})).filter(n=>n.scroll>n.width+2));
  assert.deepEqual(overflow,[],JSON.stringify({width,tab,overflow}));
  if(['cases','todos','hearings','preservations','appeals'].includes(tab)){await frame.evaluate(tab=>openEditor(tab),tab);await frame.locator('#drawer.show').waitFor({state:'visible'});await page.waitForTimeout(350);
   const clipped=await frame.locator('#drawer').evaluate(n=>[...n.querySelectorAll('button,input,textarea')].filter(e=>{const r=e.getBoundingClientRect();return r.width&&r.height&&(r.left<0||r.right>innerWidth+2)}).map(e=>({text:e.textContent.slice(0,40),class:e.className})));
   assert.deepEqual(clipped,[],JSON.stringify({width,tab,clipped}));
   if(tab==='cases') {
    // Check the new-case actions as well as an existing long-title case.
    await frame.evaluate(()=>openDetail('cases',1));await page.waitForTimeout(350);
    // The section strip intentionally scrolls. Check its bounds and reach the last section.
    const detail=await frame.locator('#drawer').evaluate(n=>[...n.querySelectorAll('button, #caseDetailNav')].filter(e=>{
      const r=e.getBoundingClientRect();
      const nav=e.parentElement.closest('#caseDetailNav');
      if(nav && ['auto','scroll'].includes(getComputedStyle(nav).overflowX)) return false;
      return r.width&&(r.left<0||r.right>innerWidth+2);
    }).map(e=>e.textContent));
    assert.deepEqual(detail,[],JSON.stringify({width,detail}));
    const lastSection=frame.locator('#caseDetailNav button:visible').last();
    await lastSection.click();
    assert.equal(await lastSection.getAttribute('aria-current'),'location');
    assert(await frame.locator('#drawerTitle').evaluate(n=>n.getBoundingClientRect().height<60),'long title must leave room for content');
    await frame.evaluate(()=>toast('离线缓存已更新'));
    assert(await frame.locator('#toast').evaluate(n=>n.getBoundingClientRect().bottom<=document.getElementById('drawerFoot').getBoundingClientRect().top),'toast must clear drawer actions');
    if(process.env.STELLA_MOBILE_QA_OUTPUT){await frame.locator('#drawer').screenshot({path:path.join(process.env.STELLA_MOBILE_QA_OUTPUT,`${useWebKit?'webkit':'chrome'}-case-${width}-${dark?'dark':'light'}.png`)});}
   }

   await frame.evaluate(()=>closeEditor());
  }
 }
}
}
await page.setViewportSize({width:390,height:phoneHeight});
await frame.evaluate(()=>switchTab('cases'));

await page.evaluate(()=>writeArticleOfflineSnapshot({articles:[{id:77,title:'离线文章测试',content:'<p>离线正文测试</p>'}],generated_at:new Date().toISOString()}));
await frame.evaluate(()=>enqueueCaseOp({action:'upsert',id:-100,payload:{title:'离线待同步测试'}}));
if(useWebKit)serverUnavailable=true;else await context.setOffline(true);await page.goto(origin+'/case-manager');assert.equal(new URL(page.url()).pathname,'/');await page.waitForFunction(()=>document.querySelector('.tab-page.active iframe[src*="case-manager"]'),{},{timeout:20000});


const offlineFrame=await (await page.locator('.tab-page.active iframe[src*="case-manager"]').elementHandle()).contentFrame();
await offlineFrame.waitForFunction(()=>window.__apexCaseManagerInteractive===true);
for (const [target, sheet] of [[page,'workspace'],[offlineFrame,'cases']]) {
 await target.waitForFunction(()=>getComputedStyle(document.body).getPropertyValue('--mobile-hit').trim()==='44px');
 const styles=await target.evaluate(()=>Array.from(document.styleSheets).filter(s=>s.href).map(s=>new URL(s.href).pathname));
 for (const name of ['layout',sheet]) assert(styles.includes('/static/mobile-'+name+'.css'),name+' styles must be available offline');
}
assert((await offlineFrame.evaluate(()=>offlineCaseById(1).title)).startsWith('测试案件'));
assert(await offlineFrame.evaluate(async()=>{
 const response=await fetch('/static/apex-case-stage-catalog.json?v=1');
 return response.ok && Number.isInteger((await response.json()).version);
}),'case stage catalog must remain available offline');
const bar=page.locator('#tab-bar');assert(await bar.isVisible());const rect=await bar.boundingBox();assert(rect.y>phoneHeight-144&&rect.y+rect.height<=phoneHeight,'existing floating bar must stay at bottom');
await page.locator('#tab-bar-home-btn').click();await page.waitForFunction(()=>document.querySelector('#tab-page-main').classList.contains('active'));assert(await bar.isVisible());
await page.reload();await page.waitForTimeout(2000);assert(await bar.isVisible());await page.locator('#tab-bar-home-btn').click();assert(await page.locator('#tab-page-main').isVisible());
await page.waitForFunction(()=>appStartupComplete && articleOfflineReady);
assert.equal(await page.evaluate(()=>offlineArticleDetail('/api/articles/77').title),'离线文章测试');
assert(await page.evaluate(()=>JSON.parse(localStorage.getItem('case-manager-pending-case-ops')).some(op=>op.id===-100)));
assert.deepEqual(errors,[],'unexpected browser errors: '+JSON.stringify(errors));
await page.screenshot({path:path.join(require('os').tmpdir(),'stella-safari-standalone-mobile.png')});console.log(JSON.stringify({engine:useWebKit?'WebKit':'Chrome',passed:true,bar:rect,pageErrors:errors,expectedTransportEvents:transportErrors.length}));await browser.close();server.close();
})().catch(e=>{console.error(e);server.close();process.exit(1)});
