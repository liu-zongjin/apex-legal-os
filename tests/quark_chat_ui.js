// Exercise the built Stella workspace. All requests stay inside the anonymous fixture.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const playwright = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const engine = process.env.STELLA_UI_ENGINE || 'chromium';
const root = path.resolve(__dirname, '../frontend');
const origin = 'http://quark-chat.test';
const searchPath = '/api/quark-drive/folders/search';
const folder = {fid:'~search_A|dir-A', name:'甲组材料', is_folder:true};
const file = {fid:'~search_B|file-B', name:'复函.pdf', is_folder:false};
const duplicates = ['第一组', '第二组'].map((location, i) => ({
  fid:'~search_C|dir-' + i, name:'同名资料', is_folder:true, location,
}));
const late = {fid:'~search_D|dir-D', name:'延迟目录', is_folder:true};
const model = {default_model:'deepseek-flash', groups:[{
  provider:'deepseek', label:'DeepSeek', models:[{value:'deepseek-flash', label:'DeepSeek Flash'}],
}]};

async function run(browser) {
  const page = await browser.newPage({viewport:{width:1440, height:900}, reducedMotion:'reduce', serviceWorkers:'block'});
  page.setDefaultTimeout(8000);
  const history = new Map();
  const connected = {node_ready:true, installed:true, ready:true, authenticated:true, login_pending:false};
  const asks = [], searches = [], errors = [], writes = [];
  let releaseLate;
  const holdLate = new Promise(resolve => { releaseLate = resolve; });
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => { if (self === top) localStorage.setItem('stella.welcome.dismissed.v1', '1'); });
  await page.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname;
    if (url.origin !== origin) return route.abort();
    if (!p.startsWith('/api/')) {
      const relative = p === '/' ? 'index.html' : p === '/mcp-manager' ? 'mcp-manager.html'
        : p.startsWith('/static/') ? p.slice(8) : '';
      const disk = path.resolve(root, relative);
      if (!relative || !disk.startsWith(root + path.sep) || !fs.existsSync(disk)) return route.fulfill({status:404});
      return route.fulfill({path:disk});
    }
    let json = {items:[], total:0};
    if (p === '/api/server-status') json = {status:'running'};
    if (p.endsWith('/session-status')) json = {authenticated:true, server_reachable:true};
    if (p === '/api/articles') json.articles = [];
    if (['/api/domains', '/api/authors', '/api/tag-categories'].includes(p)) json = [];
    if (p === '/api/ai-ask-models' || p === '/api/ai-providers/sync-models') json = model;
    if (p === '/api/ai-providers/deepseek/balance') json = {ok:true, balance:1, currency:'CNY'};
    if (p === '/api/ai-strategies/active') json = {config:{routing:{allowed_sources:['quark_drive','national_law','qcc_law']}}};
    if (p === '/api/search-providers') json = {selected:'builtin', providers:[]};
    if (p === '/api/ai-ask/history') json = {conversations:[...history.values()]};
    if (p === '/api/ai-ask/history/save') {
      const data = req.postDataJSON();
      json = {version:(data.version || 0) + 1};
      history.set(data.history_key, {...data, ...json});
    }
    if (p === '/api/quark-drive/setup/status') json = connected;
    if (p === '/api/mcp-servers') json = {
      servers:[{id:'quark_drive', name:'夸克网盘', tools:['检索'], quark_setup:connected, configured:true, usable:true}],
      total_count:1, configured_count:1, pending_auth_count:0,
    };
    if (p === '/api/quark-drive/folder-scopes') {
      if (req.method() !== 'GET') writes.push(req.method());
      json = {folders:[]};
    }
    if (p === searchPath) {
      const {keyword} = req.postDataJSON();
      searches.push(keyword);
      if (keyword === late.name) await holdLate;
      const folders = [folder, file, ...duplicates, late].filter(item => item.name.includes(keyword));
      json = {folders};
    }
    if (p === '/api/ask') {
      const body = new Response(req.postDataBuffer(), {headers:{'Content-Type':req.headers()['content-type']}});
      const form = Object.fromEntries(await body.formData());
      asks.push(form);
      json = {answer:'匿名答复 ' + asks.length, sources:[], model_used:form.model, quark_drive_used:form.source_mode === 'mcp:quark_drive'};
    }
    return route.fulfill({json});
  });

  const input = page.locator('#ask-input');
  const send = page.locator('#ask-send-btn');
  const choices = page.locator('#ask-quark-suggestions button[data-quark-choice]');
  const chips = page.locator('#ask-selected-files .ask-quark-item');
  async function openWorkspace(fromSetup = false) {
    await page.goto(origin + '/?native-shell=1');
    await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
    if (fromSetup) {
      assert.equal(await page.evaluate(() => openAskFromMcpSetup('national_law')), true);
      await page.locator('#ask-mcp-source-menu [data-mcp-source="national_law"][data-setup-target]:enabled').waitFor();
      assert.deepEqual(await page.evaluate(() => getSelectedAskMcpSources()), []);
      await page.locator('#ask-sources-btn').click();
    } else await page.evaluate(() => openAskPanel());
    await page.waitForFunction(() => document.querySelector('#ask-model-select').value === 'deepseek-flash');
    await page.evaluate(() => ensureAskHistoryLoaded());
    await input.waitFor();
  }
  async function newChat() {
    const previous = await page.evaluate(() => getAskHistoryKey(askContext));
    await page.locator('#ask-new-chat-btn').click();
    await page.waitForFunction(key => getAskHistoryKey(askContext) !== key, previous);
    assert.equal(await chips.count(), 0);
    assert.deepEqual(await page.evaluate(() => readAskQuarkItems()), []);
  }
  async function reopen(key, item) {
    await page.locator('.ask-history-entry[data-history-focus="temporary:' + encodeURIComponent(key) + ':open"]').click();
    await page.waitForFunction(k => getAskHistoryKey(askContext) === k, key);
    await chips.filter({hasText:item.name}).waitFor();
    assert.deepEqual(await page.evaluate(() => readAskQuarkItems().map(x => x.fid)), [item.fid]);
  }
  async function expectAsk(item, trigger = () => send.click()) {
    const count = asks.length;
    await Promise.all([page.waitForResponse(origin + '/api/ask'), trigger()]);
    await page.waitForFunction(() => !askConversationTasks.size);
    assert.equal(asks.length, count + 1);
    const form = asks[count];
    assert.equal(form.source_mode, 'mcp:quark_drive');
    assert.equal(form.memory_enabled, 'false');
    assert.deepEqual(JSON.parse(form.quark_items).map(({fid,name,is_folder}) => ({fid,name,is_folder})),
      [{fid:item.fid, name:item.name, is_folder:item.is_folder}]);
    await chips.filter({hasText:item.name}).waitFor();
    return form.history_key;
  }

  try {
    await openWorkspace(true);
    await input.fill('请查阅我的夸克网盘里的“甲组材料”文件夹，梳理交付日期。');
    const a = await expectAsk(folder);
    await input.fill('其中的签收人是谁？');
    assert.equal(await expectAsk(folder), a);
    assert.deepEqual(searches, [folder.name], 'A follow-up must not search again');

    await newChat();
    await input.fill('帮我概括 @夸克 复函');
    await choices.filter({hasText:file.name}).click();
    await chips.filter({hasText:file.name}).waitFor();
    assert.equal((await input.inputValue()).trim(), '帮我概括');
    const b = await expectAsk(file);
    assert.notEqual(a, b);
    await openWorkspace();
    await reopen(a, folder);
    await reopen(b, file);
    await chips.locator('.ask-selected-file-remove').click();
    assert.deepEqual(await page.evaluate(() => readAskQuarkItems()), []);
    assert.equal(await chips.count(), 0);

    await newChat();
    const missing = '请查看夸克网盘中的“空缺材料”文件夹，列出清单。';
    await input.fill(missing);
    await page.evaluate(() => sendAskQuestion());
    assert.equal(searches.at(-1), '空缺材料');
    assert.equal(asks.length, 3, 'Missing targets must block dispatch');
    assert.equal(await input.inputValue(), missing);
    await input.fill('请查看夸克网盘中的“同名资料”文件夹，列出清单。');
    await send.click();
    await choices.nth(1).waitFor();
    assert.equal(asks.length, 3, 'Ambiguous names require a choice');
    await expectAsk(duplicates[1], () => choices.nth(1).click());

    await newChat();
    await input.fill('请查看夸克网盘中的“延迟目录”文件夹，概括主要内容。');
    await Promise.all([
      page.waitForRequest(r => new URL(r.url()).pathname === searchPath && r.postDataJSON().keyword === late.name),
      page.evaluate(() => { window.lateSend = sendAskQuestion(); }),
    ]);
    await reopen(a, folder);
    releaseLate();
    await page.evaluate(() => window.lateSend);
    assert.equal(asks.length, 4, 'A delayed search must not send against a different conversation');
    assert.deepEqual(await page.evaluate(() => readAskQuarkItems().map(x => x.fid)), [folder.fid]);
    assert.equal(await choices.first().isVisible(), false);
    await newChat();
    await input.fill('请转述“@夸克 复函”');
    assert.equal(await page.evaluate(() => askQuarkLookup), null);
    await input.fill('不要使用 @夸克 复函');
    assert.equal(await page.evaluate(() => askQuarkLookup), null);
    await input.fill('帮我概括这些资料。');
    await page.locator('#ask-files-btn').click();
    await page.locator('#ask-quark-files-btn').click();
    const keyword = page.locator('#ask-quark-scope-modal-keyword');
    const results = page.locator('#ask-quark-scope-modal-results');
    for (const name of [folder.name,file.name]) {
      await keyword.fill(name);
      await keyword.press('Enter');
      await results.locator('.apf-row').filter({hasText:name}).locator('.apf-check').check();
    }
    await page.locator('#ask-quark-scope-apply').click();
    assert.equal(await chips.count(), 2);
    assert.equal(await input.inputValue(), '帮我概括这些资料。');
    await chips.filter({hasText:file.name}).locator('.ask-selected-file-remove').click();
    await page.evaluate(() => { document.querySelector('#ask-model-select').value = ''; });
    const manualKey = await expectAsk(folder);
    assert.notEqual(manualKey, a);
    assert.equal(await page.evaluate(() => askSourceMode), 'mcp:quark_drive');
    await input.fill('这次请不要调用夸克网盘');
    await page.evaluate(() => sendAskQuestion());
    assert.equal(asks.length, 5);
    await newChat();
    await input.fill('再查 @夸克 复函');
    await choices.first().waitFor();
    await input.press('ArrowDown');
    await input.press('Enter');
    assert.equal(await chips.count(), 1);
    assert.equal(asks.length, 5);
    await chips.locator('.ask-selected-file-remove').click();
    assert.equal(await page.evaluate(() => askSourceMode), 'local_only');
    await reopen(a, folder);
    await input.fill('继续核对签收时间');
    for (let i = 0; i < 2; i++) {
      await page.locator('#ask-files-btn').click();
      await page.locator('#ask-quark-files-btn').click();
      await page.locator('#ask-quark-scope-overlay .ask-quark-scope-setup').first().click();
      const setup = page.frameLocator('.mcp-manager-frame');
      await setup.locator('#quarkStatus[data-phase="ready"]').waitFor();
      await setup.locator('#returnToQuarkAsk').click();
      await input.waitFor();
      assert.equal(await input.inputValue(), '继续核对签收时间');
      assert.equal(await page.evaluate(() => getAskHistoryKey(askContext)), a);
      assert.deepEqual(await page.evaluate(() => readAskQuarkItems().map(x => x.fid)), [folder.fid]);
    }
    // A setup shortcut must locate the new provider without changing this conversation's materials.
    await page.evaluate(() => openMcpManagerTab());
    const manager = page.frameLocator('.mcp-manager-frame');
    await manager.locator('[data-edit="quark_drive"]').waitFor();
    assert.equal(await manager.locator('body').evaluate(() => parent.openAskFromMcpSetup('qcc_regulation')), true);
    const target = page.locator('#ask-mcp-source-menu [data-mcp-source="qcc_law"][data-setup-target]');
    await target.waitFor();
    assert.equal(await target.getAttribute('aria-checked'), 'false');
    assert.equal(await input.inputValue(), '继续核对签收时间');
    assert.equal(await page.evaluate(() => getAskHistoryKey(askContext)), a);
    assert.equal(await page.evaluate(() => askSourceMode), 'mcp:quark_drive');
    assert.deepEqual(await page.evaluate(() => readAskQuarkItems().map(x => x.fid)), [folder.fid]);
    await page.locator('#ask-sources-btn').click();
    assert.equal(await target.count(), 0);
    assert.equal(asks.length, 5);
    // A first-time user may request an official-law lookup without setting up any AI service.
    await newChat();
    await page.evaluate(() => {
      buildAskModelSelect({groups:[],default_model:''});
      setSelectedAskMcpSources(['national_law','qcc_law']);
    });
    await input.fill('民诉法一共有多少条？');
    await page.evaluate(() => sendAskQuestion());
    assert.equal(asks.length, 5, 'Mixed requests still need an enabled AI model');
    assert.equal(await input.inputValue(), '民诉法一共有多少条？');
    await page.evaluate(() => { setSelectedAskMcpSources(['national_law']); return sendAskQuestion(); });
    assert.equal(asks.length, 6);
    assert.equal(asks.at(-1).source_mode, 'mcp:national_law');
    assert.equal(asks.at(-1).national_lookup_only, 'true');
    assert.equal(asks.at(-1).model, '');
    assert.equal(asks.at(-1).memory_enabled, 'false');
    assert(!('reasoning_effort' in asks.at(-1)));
    await input.fill('民法典第110条');
    await page.evaluate(catalog => { buildAskModelSelect(catalog); return sendAskQuestion(); }, model);
    assert.equal(asks.length, 7);
    assert.equal(asks.at(-1).model, 'deepseek-flash');
    assert(!('national_lookup_only' in asks.at(-1)));
    assert.deepEqual(writes, [], 'Conversation selections must not overwrite the global drive scope');
    assert.deepEqual(errors, []);
  } finally {
    releaseLate();
    await page.close();
  }
}

(async () => {
  assert(['chromium','webkit'].includes(engine));
  const browser = await playwright[engine].launch({headless:true});
  try {
    await run(browser);
    console.log(engine, 'Quark chat search, inline choices, persistence, isolation and late results passed');
  } finally { await browser.close(); }
})().catch(error => {console.error(error); process.exitCode = 1;});
