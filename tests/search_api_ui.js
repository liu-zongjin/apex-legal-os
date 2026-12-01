/* Isolated search-provider settings, with fake keys and no external calls. */
const {chromium} = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const fs = require('fs'), path = require('path'), http = require('http'), assert = require('assert'), acorn = require('acorn');
const root = path.resolve(__dirname, '..');
const providers = [
  {id:'yuanbao',name:'元宝搜索',caption:'腾讯云',configured:false,key_masked:'',managed_key:false},
  {id:'bocha',name:'博查搜索',caption:'博查',configured:false,key_masked:'',managed_key:false},
  {id:'tavily',name:'Tavily',caption:'国际搜索',configured:false,key_masked:'',managed_key:false},
];
let selected = 'builtin', lastKey = '';
const server = http.createServer(async (req,res) => {
  const url = new URL(req.url, 'http://fixture');
  if (url.pathname === '/search-api-manager') {
    res.setHeader('Content-Type','text/html; charset=utf-8');
    res.end(fs.readFileSync(path.join(root,'frontend/search-api-manager.html'))); return;
  }
  if (url.pathname.startsWith('/static/')) {
    const name=path.basename(url.pathname), file=path.join(root,'frontend',name);
    if (fs.existsSync(file)) {res.setHeader('Content-Type',name.endsWith('.css')?'text/css':'text/javascript');res.end(fs.readFileSync(file));return;}
  }
  if (url.pathname.startsWith('/api/search-providers')) {
    let body=''; for await (const chunk of req) body+=chunk;
    const payload=body ? JSON.parse(body) : {};
    if (url.pathname === '/api/search-providers/selection') selected=payload.provider;
    else {
      const match=url.pathname.match(/\/api\/search-providers\/([^/]+)(\/test)?$/);
      if (match && req.method==='PUT') {
        const provider=providers.find(item=>item.id===match[1]);
        if (payload.clear_key) {provider.configured=false;provider.key_masked='';if(selected===provider.id)selected='builtin';}
        else {if(payload.api_key){lastKey=payload.api_key;provider.configured=true;provider.key_masked='fix••••••••1234';}if(payload.show_in_ai !== undefined){provider.show_in_ai=payload.show_in_ai;if(!provider.show_in_ai && selected===provider.id)selected='builtin';}if(payload.enable){selected=provider.id;provider.show_in_ai=true;}}
      }
      if (match && match[2]) {res.setHeader('Content-Type','application/json');res.end(JSON.stringify({ok:true,message:'连接成功，返回 1 条结果'}));return;}
    }
    res.setHeader('Content-Type','application/json');res.end(JSON.stringify({selected,providers}));return;
  }
  res.writeHead(404);res.end();
});
(async () => {
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const origin='http://127.0.0.1:'+server.address().port;
  const browser=await chromium.launch({headless:true,executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
  const page=await browser.newPage({viewport:{width:1100,height:900},reducedMotion:'reduce'}), errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  try {
    await page.goto(origin+'/search-api-manager');
    await page.getByText('元宝搜索',{exact:true}).waitFor();
    assert(await page.getByText('Stella 原有搜索',{exact:true}).isVisible());
    assert.equal(await page.locator('article.provider').count(),3);
    assert(await page.getByRole('switch',{name:'在 AI 增强中显示元宝搜索'}).isDisabled());
    await page.locator('[data-id="yuanbao"] summary').click();
    assert(await page.locator('[data-id="yuanbao"] details').getByText('第一次使用，按以下步骤操作').isVisible());
    assert(await page.getByText(/服务 API KEY 方式/).isVisible());
    await page.locator('#key-yuanbao').fill('fixture-search-key-1234');
    await page.locator('[data-form="yuanbao"] button[type=submit]').click();
    await page.getByText('已保存并启用，已在联网搜索菜单中显示').waitFor();
    assert.equal(lastKey,'fixture-search-key-1234');
    assert.equal(await page.locator('#selectedName').textContent(),'元宝搜索');
    assert.equal(await page.locator('#key-yuanbao').inputValue(),'');
    assert(!((await page.locator('body').innerText()).includes('fixture-search-key-1234')));
    await page.getByRole('switch',{name:'在 AI 增强中显示元宝搜索'}).click();
    await page.waitForFunction(()=>document.getElementById('selectedName').textContent==='Stella 原有搜索');
    assert.equal(await page.locator('#selectedName').textContent(),'Stella 原有搜索');
    assert.equal(await page.getByRole('switch',{name:'在 AI 增强中显示元宝搜索'}).getAttribute('aria-checked'),'false');
    await page.getByRole('switch',{name:'在 AI 增强中显示元宝搜索'}).click();
    await page.waitForFunction(()=>document.querySelector('[data-visibility="yuanbao"]').getAttribute('aria-checked')==='true');
    assert.equal(await page.getByRole('switch',{name:'在 AI 增强中显示元宝搜索'}).getAttribute('aria-checked'),'true');
    await page.locator('[data-test="yuanbao"]').click();
    await page.getByText('连接成功，返回 1 条结果',{exact:true}).first().waitFor();
    await page.locator('[data-id="bocha"] summary').click();
    assert(await page.getByText(/博查 AI 开放平台/).isVisible());
    await page.locator('[data-id="tavily"] summary').click();
    assert(await page.getByText(/Tavily 控制台/).isVisible());
    const out=path.join(root,'.tmp/search-api-ui');fs.mkdirSync(out,{recursive:true});
    await page.screenshot({path:path.join(out,'light.png'),fullPage:true});
    await page.evaluate(()=>document.body.classList.add('dark-mode'));
    await page.screenshot({path:path.join(out,'dark.png'),fullPage:true});
    await page.setViewportSize({width:390,height:844});
    await page.evaluate(()=>window.scrollTo(0,0));
    await page.screenshot({path:path.join(out,'mobile.png')});
    await page.locator('[data-form="yuanbao"]').scrollIntoViewIfNeeded();
    await page.screenshot({path:path.join(out,'mobile-form.png')});
    const overflow=await page.evaluate(()=>document.documentElement.scrollWidth > innerWidth+1);
    assert.equal(overflow,false,'mobile page must not overflow');
    await page.locator('[data-clear="yuanbao"]').click();
    assert.equal(await page.locator('[data-clear="yuanbao"]').textContent(),'确认清除');
    await page.locator('[data-clear="yuanbao"]').click();
    await page.getByText('已清除密钥',{exact:true}).waitFor();
    assert.equal(await page.locator('#selectedName').textContent(),'Stella 原有搜索');
    assert.deepEqual(errors,[]);
    // Exercise the real source-selection functions with an isolated composer.
    const app=fs.readFileSync(path.join(root,'frontend/app.js'),'utf8'),tree=acorn.parse(app,{ecmaVersion:'latest'});
    const names=['sourceModeForAskContext','askEffectiveSources','askChipSources','askSourcesToContext','askSourceModeFromSources','syncAskSourceModeFromSources','setAskCombinedSources','toggleAskCombinedSource','toggleAskPublicWebSource','askCombinedSummary'];
    const functions=names.map(name=>{const node=tree.body.find(item=>item.type==='FunctionDeclaration'&&item.id.name===name);assert(node,name);return app.slice(node.start,node.end);}).join('\n');
    const composer=await browser.newPage();
    await composer.setContent(`<button id="web" onclick="toggleAskCombinedSource('web')">联网搜索</button>
      <button id="kb" onclick="toggleAskCombinedSource('knowledge')">知识库</button>
      <button id="public" onclick="toggleAskPublicWebSource()">公开案例</button>`);
    await composer.addScriptTag({content:`let askContext=null,askSourceMode='local_only',askIsLoading=false;const ASK_COMBINED_LABELS={knowledge:'知识库',fada:'法答网',files:'文件',publicweb:'公开案例',web:'联网搜索'}, ASK_KB_SCOPE_TYPES=new Set(['article','tag','category','domain','author','section','results']),ASK_KB_SCOPE_LABELS={};function getSelectedAskMcpSources(){return []}function leaveAskAutoMcp(){return false}function setSelectedAskMcpSources(){}function syncAskContextToActiveTab(){}function _updateAskContextBar(){}function updateAskSourceModeUI(){}function renderAskSelectedFiles(){}function renderAskHistory(){}function showToast(text){window.lastToast=text}\n${functions}`});
    await composer.click('#web');
    assert.deepEqual(await composer.evaluate(()=>askContext.kinds),['knowledge','web']);
    await composer.click('#kb');
    assert.deepEqual(await composer.evaluate(()=>askContext.kinds),['web']);
    assert.equal(await composer.evaluate(()=>askCombinedSummary(askContext)),'联网搜索');
    await composer.click('#web');
    assert.equal(await composer.evaluate(()=>window.lastToast),'至少要保留一个数据源');
    await composer.click('#kb');await composer.click('#web');
    assert.equal(await composer.evaluate(()=>askContext),null);
    assert.equal(await composer.evaluate(()=>askSourceMode),'local_only');
    await composer.click('#public');
    await composer.click('#kb');
    assert.deepEqual(await composer.evaluate(()=>[...askChipSources()]),['publicweb']);
    await composer.click('#public');
    assert.deepEqual(await composer.evaluate(()=>askContext.kinds),['publicweb']);
    await composer.click('#kb');
    await composer.click('#public');
    assert.deepEqual(await composer.evaluate(()=>[...askChipSources()]),['knowledge']);
    await composer.close();
    console.log('search API settings UI passed');
  } finally {await browser.close();server.close();}
})().catch(error=>{console.error(error);server.close();process.exitCode=1;});
