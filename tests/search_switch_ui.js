/* Composer provider selection with an isolated server and fictional API data. */
const {chromium} = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const fs = require('fs'), path = require('path'), http = require('http'), assert = require('assert'), acorn = require('acorn');
const root = path.resolve(__dirname, '..');
const index = fs.readFileSync(path.join(root, 'frontend/index.html'), 'utf8');
const webButton = index.match(/<button type="button" class="ask-file-action ask-source-toggle ask-web-search-btn"[\s\S]*?<\/button>/)[0];
const menu = index.slice(index.indexOf('    <div class="ask-skill-menu ask-search-menu"'), index.indexOf('    <div class="ask-preset-menu"'));
const providers = [
  {id:'yuanbao', name:'元宝搜索', configured:true},
  {id:'bocha', name:'博查搜索', configured:true},
  {id:'tavily', name:'Tavily', configured:true},
];
let selected = 'builtin', usageCalls = [];
const server = http.createServer(async (req,res) => {
  const url = new URL(req.url, 'http://fixture');
  if (url.pathname === '/composer') {
    res.setHeader('Content-Type','text/html; charset=utf-8');
    res.end(`<!doctype html><link rel="stylesheet" href="/static/style.min.css"><div id="ask-panel" class="ask-panel open fullscreen" style="position:relative;width:100%;height:750px"><div class="ask-file-actions" id="ask-combine-sources"><button id="kb" onclick="toggleAskCombinedSource('knowledge')">知识库</button>${webButton}</div>${menu}</div>`); return;
  }
  if (url.pathname === '/static/style.min.css') {res.setHeader('Content-Type','text/css');res.end(fs.readFileSync(path.join(root,'frontend/style.min.css')));return;}
  const usage = url.pathname.match(/^\/api\/search-providers\/([^/]+)\/usage$/);
  if (usage) {
    usageCalls.push(usage[1]);
    const data = usage[1] === 'yuanbao' ? {status:'console'} : usage[1] === 'bocha'
      ? {status:'ok',kind:'balance_cny',remaining:2.35,checked_at:'2026-12-01T00:00:00Z'}
      : {status:'ok',kind:'credits',remaining:729,key_remaining:700,checked_at:'2026-12-01T00:00:00Z'};
    res.setHeader('Content-Type','application/json');res.end(JSON.stringify(data));return;
  }
  if (url.pathname === '/api/search-providers/selection') {
    let body=''; for await (const chunk of req) body+=chunk;
    selected=JSON.parse(body).provider;
  }
  if (url.pathname.startsWith('/api/search-providers')) {
    res.setHeader('Content-Type','application/json');res.end(JSON.stringify({selected,providers}));return;
  }
  res.writeHead(404);res.end();
});
(async () => {
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const origin='http://127.0.0.1:'+server.address().port;
  const browser=await chromium.launch({headless:true,executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
  try {
    const page=await browser.newPage({viewport:{width:1100,height:900},reducedMotion:'reduce'});
    const errors=[];page.on('pageerror',error=>errors.push(error.message));
    await page.goto(origin+'/composer');
    const app=fs.readFileSync(path.join(root,'frontend/app.js'),'utf8'),tree=acorn.parse(app,{ecmaVersion:'latest'});
    const names=['sourceModeForAskContext','askWebEnabled','askSearchUsageText','updateAskSearchButton','loadAskSearchUsage','loadAskSearchProviders','renderAskSearchMenu','closeAskSearchMenu','toggleAskSearchMenu','selectAskSearchProvider','disableAskWebSearch','openAskSearchSettings','askEffectiveSources','askChipSources','askSourcesToContext','askSourceModeFromSources','syncAskSourceModeFromSources','setAskCombinedSources','toggleAskCombinedSource','positionAskPopupMenu'];
    const functions=names.map(name=>{const node=tree.body.find(item=>item.type==='FunctionDeclaration'&&item.id.name===name);assert(node,name);return app.slice(node.start,node.end);}).join('\n');
    await page.addScriptTag({content:`let askContext=null,askSourceMode='local_only',askIsLoading=false;let askSearchProviderState=null,askSearchProviderLoad=null,askSearchSelectionPending=false,askSearchSelectionRevision=0;const askSearchUsage=new Map(),askSearchUsageLoads=new Map();const ASK_COMBINED_LABELS={knowledge:'知识库',fada:'法答网',files:'文件',publicweb:'公开案例',web:'联网搜索'},ASK_KB_SCOPE_TYPES=new Set(['article','tag','category','domain','author','section','results']);const TAB_TYPES={SEARCH_API_MANAGER:'search'};function getAskHistoryKey(){return window.fixtureHistoryKey || "original"}function getSelectedAskMcpSources(){return []}function leaveAskAutoMcp(){return false}function setSelectedAskMcpSources(){}function syncAskContextToActiveTab(){}function _updateAskContextBar(){}function renderAskSelectedFiles(){}function renderAskHistory(){}function showToast(text){window.lastToast=text}function closeAskMcpMenu(){}function closeAskModelMenu(){}function closeAskSkillMenu(){}function closeAskPresetMenu(){}function closeAskReasoningMenu(){}function openTab(type,title){window.openedSettings=title}function escapeHtml(value){return String(value).replace(/[&<>\"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',"'":'&#39;'}[c]))}function updateAskSourceModeUI(){const btn=document.getElementById('ask-web-search-btn'),active=askWebEnabled();btn.classList.toggle('active',active);btn.setAttribute('aria-pressed',String(active));updateAskSearchButton()}\n${functions}`});
    await page.locator('#ask-web-search-btn').click();
    await page.locator('[data-search-provider="yuanbao"]').waitFor();
    await page.getByText('额度请到控制台查看',{exact:true}).waitFor();
    await page.getByText('余额 ¥2.35',{exact:true}).waitFor();
    await page.getByText('密钥约余 700 次（基础搜索 1 次／积分）',{exact:true}).waitFor();
    await page.screenshot({path:'/private/tmp/stella-search-menu-light.png'});
    await page.evaluate(()=>document.body.classList.add('dark-mode'));
    const darkBackground=await page.locator('#ask-search-menu').evaluate(el=>getComputedStyle(el).backgroundColor);
    assert.notEqual(darkBackground,'rgb(255, 255, 255)','dark menu must use a dark surface');
    await page.evaluate(()=>document.body.classList.remove('dark-mode'));
    assert.deepEqual(new Set(usageCalls),new Set(['yuanbao','bocha','tavily']));
    await page.locator('[data-search-provider="yuanbao"]').click();
    await page.waitForFunction(()=>askContext?.kinds?.includes('web'));
    assert.equal(selected,'yuanbao');
    assert.deepEqual(await page.evaluate(()=>askContext.kinds),['knowledge','web']);
    assert((await page.locator('#ask-web-search-btn').innerText()).includes('联网搜索 · 元宝'));
    await page.locator('#ask-web-search-btn').click();
    await page.locator('[data-search-provider="tavily"]').click();
    assert.equal(selected,'tavily');
    await page.getByText('约 700 次',{exact:true}).waitFor();
    assert((await page.locator('#ask-web-search-btn').innerText()).includes('Tavily'));
    await page.locator('#ask-web-search-btn').click();
    await page.getByText('关闭联网搜索',{exact:true}).click();
    assert.equal(await page.locator('#ask-web-search-btn').getAttribute('aria-pressed'),'false');
    assert.equal(await page.evaluate(()=>askContext),null);
    providers[1].configured=false;
    providers[2].show_in_ai=false;
    usageCalls=[];
    await page.setViewportSize({width:390,height:844});
    await page.locator('#ask-web-search-btn').click();
    await page.waitForFunction(()=>askSearchProviderState?.providers?.find(p=>p.id==='bocha')?.configured===false && askSearchProviderState?.providers?.find(p=>p.id==='tavily')?.show_in_ai===false);
    assert.equal(await page.locator('[data-search-provider="bocha"]').count(),0);
    assert.equal(await page.locator('[data-search-provider="tavily"]').count(),0);
    assert.equal(await page.locator('[data-search-provider="yuanbao"]').count(),1);
    assert(!usageCalls.includes('bocha') && !usageCalls.includes('tavily'));
    const bounds=await page.locator('#ask-search-menu').boundingBox();
    assert(bounds && bounds.x>=0 && bounds.x+bounds.width<=390 && bounds.y>=0 && bounds.y+bounds.height<=844,'mobile menu must remain visible');
    await page.screenshot({path:'/private/tmp/stella-search-menu-mobile.png'});
    await page.getByRole('button',{name:/管理搜索引擎 API/}).click();
    assert.equal(await page.evaluate(()=>window.openedSettings),'搜索引擎 API');
    assert.deepEqual(errors,[]);
    console.log('search switch and quota UI passed');
  } finally {await browser.close();server.close();}
})().catch(error=>{console.error(error);server.close();process.exitCode=1;});
