// Isolated provider setup. Intercept the entire browser context, including popups.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const playwright = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const engine = process.env.STELLA_UI_ENGINE || 'chromium';
const screenshots = process.env.STELLA_UI_SCREENSHOT_DIR;
const root = path.resolve(__dirname, '../frontend');
const origin = 'http://127.0.0.1:17899';
const api = '/api/ai-providers';
const demoKey = name => 'sk-' + name.padEnd(32, '0');
const dsKey = demoKey('anonymousdeepseek'), qwKey = demoKey('anonymousqianwen');
const planKey = demoKey('sp-anonymousplan');
const flash = 'deepseek-flash', qwen = 'qianwen:qwen3.8-flash';
const initialDefault = 'opencode:' + flash;
const failed = '账户余额不足，请到平台充值后重试';
const syncedLabel = 'DeepSeek V4.1 Flash · 已同步';

function providers() {
  const base = {configured:false, key_masked:'', managed_key:false, managed_url:false, setup_supported:true, color:'#64748b'};
  return [
    {...base, id:'deepseek', name:'DeepSeek', caption:'深度求索',
      portal_url:'https://platform.deepseek.com/usage', api_url:'https://api.deepseek.com/chat/completions',
      models:[{model:flash, label:'DeepSeek V4.1 Flash', hidden:true}, {model:'deepseek-v4-pro', label:'DeepSeek V4 Pro', hidden:true}]},
    {...base, id:'qianwen', name:'千问 AI 平台', caption:'通义千问',
      portal_url:'https://platform.qianwenai.com/home/api-keys', api_url:'https://maas.qianwenaiapi.com/compatible-mode/v1/chat/completions',
      models:[{model:qwen, label:'Qwen3.8 Flash', hidden:false}]},
    {...base, id:'opencode', name:'OpenCode Go', caption:'OpenCode', setup_supported:false,
      models:[{model:initialDefault, label:'OpenCode Go·DeepSeek V4.1 Flash', hidden:false}]},
  ];
}

function gate() {
  let release;
  const waiting = new Promise(resolve => { release = resolve; });
  return {waiting, release};
}

async function run(browser) {
  const context = await browser.newContext({viewport:{width:1440,height:900}, reducedMotion:'reduce',
    colorScheme:'light', serviceWorkers:'block'});
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  const errors = [], calls = [];
  page.on('pageerror', error => errors.push(error.message));
  const sync = gate(), retry = gate();
  let items = providers(), defaultProvider = 'deepseek', defaultModel = initialDefault;
  let reads = 0, syncs = 0;
  function catalog() {
    return {providers:items, configured_count:items.filter(item => item.configured).length, total_count:items.length,
      default_provider:defaultProvider, default_model:defaultModel,
      default_label:items.flatMap(item => item.models).find(item => item.model === defaultModel)?.label};
  }
  await context.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname;
    const reply = (json, status = 200) => route.fulfill({json, status});
    if (url.origin !== origin) {
      errors.push('Unexpected external request to ' + url.hostname);
      return route.abort();
    }
    if (p === '/ai-api-manager') return route.fulfill({path:path.join(root, 'ai-api-manager.html')});
    if (p.startsWith('/static/')) {
      const asset = path.resolve(root, p.slice(8));
      if (asset.startsWith(root + path.sep) && fs.existsSync(asset)) return route.fulfill({path:asset});
    }
    if (p === api && req.method() === 'GET') { reads++; return reply(catalog()); }
    if (p === api + '/sync-models' && req.method() === 'POST' && !req.postData()) {
      if (++syncs === 1) {
        await sync.waiting;
        items[0].models[0].label = syncedLabel;
      }
      return reply(catalog());
    }
    if (p === api + '/purposes' && req.method() === 'GET') {
      return reply({default_provider:defaultProvider, default_model:defaultModel,
        purposes:[{key:'judicial_messages', label:'司法短信分析', overridden:false, selected_model:'', model:defaultModel}]});
    }
    if (p.endsWith('/balance') && req.method() === 'GET') return reply({unsupported:true,message:'未提供余额接口'});
    const setup = p.match(/^\/api\/ai-providers\/(deepseek|qianwen)\/setup$/);
    if (setup && req.method() === 'POST') {
      const body = req.postDataJSON();
      calls.push({provider:setup[1], body});
      if (calls.length === 1) return reply({detail:failed}, 502);
      if (calls.length === 2) await retry.waiting;
      const provider = items.find(item => item.id === setup[1]);
      provider.configured = true;
      provider.key_masked = '••••••••';
      if (body.enable_model) provider.models.find(item => item.model === body.model).hidden = false;
      if (body.make_default) { defaultProvider = provider.id; defaultModel = body.model; }
      return reply({ok:true,latency_ms:18});
    }
    if (p.startsWith('/api/')) errors.push(req.method() + ' ' + p);
    return route.fulfill({status:404});
  });

  const guide = page.locator('#apiGuide'), toggle = page.locator('#guideToggle');
  const ds = guide.locator('#configureDeepSeek'), qw = guide.locator('#configureQianwen');
  const key = page.locator('#setupKey'), submit = page.locator('#setupSubmit');
  const feedback = page.locator('#setupFeedback'), result = page.locator('#setupResult');
  const list = page.locator('#providerList'), advanced = page.locator('#advancedToggle');
  const model = page.locator('[data-model-toggle="deepseek"][data-model="deepseek-flash"]');
  async function reload() {
    await page.goto(origin + '/ai-api-manager');
    await list.locator('[data-edit="deepseek"]').waitFor({state:'attached'});
  }
  async function screenshot(name) {
    if (!screenshots) return;
    fs.mkdirSync(screenshots, {recursive:true});
    await page.screenshot({path:path.join(screenshots, 'ai-setup-' + engine + '-' + name + '.png')});
  }
  async function checkLayout() {
    for (const selector of ['html','main','#apiGuide']) {
      assert(await page.locator(selector).evaluate(el => el.scrollWidth <= el.clientWidth + 1), selector + ' overflows');
    }
  }
  async function checkPortal(provider) {
    const link = guide.locator('#setupPortal');
    const url = new URL(await link.getAttribute('href'));
    assert.equal(url.origin, provider === 'deepseek' ? 'https://platform.deepseek.com' : 'https://platform.qianwenai.com');
    assert.match(url.pathname + url.hash, /api[-_]?keys?/i);
  }
  async function checkNoLeaks() {
    const visible = await page.evaluate(() => [document.body.innerText, JSON.stringify(localStorage), JSON.stringify(sessionStorage), location.href].join('\n'));
    for (const secret of [dsKey, qwKey, planKey]) assert(!visible.includes(secret), 'Draft exposed outside password field');
  }
  async function finishSetup(start) {
    const before = reads;
    const updated = page.waitForResponse(response => new URL(response.url()).pathname === api && response.request().method() === 'GET');
    await start();
    await updated;
    await result.waitFor();
    assert(reads > before);
    assert.equal(await key.inputValue(), '');
    await checkNoLeaks();
  }
  try {
    await reload();
    await key.waitFor();
    assert.equal(await toggle.getAttribute('aria-expanded'), 'true');
    assert.equal(await ds.getAttribute('aria-pressed'), 'true');
    assert.equal(await key.getAttribute('type'), 'password');
    assert(await list.isHidden());
    await checkPortal('deepseek');
    await checkLayout();
    await screenshot('first');
    await toggle.click();
    assert(await guide.isHidden());
    await toggle.click();
    await advanced.click();
    await list.waitFor();
    await advanced.click();
    assert(await list.isHidden());
    await page.setViewportSize({width:360,height:780});
    for (const colorScheme of ['light','dark']) {
      await page.emulateMedia({colorScheme});
      await page.waitForFunction(dark => document.body.classList.contains('dark') === dark, colorScheme === 'dark');
      await checkLayout();
      await screenshot('mobile-' + colorScheme);
    }

    // The delayed first sync changes the actual catalog while the user is typing.
    await key.fill(dsKey);
    sync.release();
    await model.filter({hasText:syncedLabel}).waitFor({state:'attached'});
    assert.equal(await key.inputValue(), dsKey);
    await checkNoLeaks();
    assert.deepEqual(calls, []);
    assert.deepEqual(errors, []);
    await qw.click();
    assert.equal(await qw.getAttribute('aria-pressed'), 'true');
    await checkPortal('qianwen');
    assert.equal(await key.inputValue(), '');
    await key.fill(planKey);
    if (await submit.isEnabled()) await submit.click();
    await feedback.waitFor();
    await checkLayout();
    assert.deepEqual(calls, [], 'Token Plan must be rejected locally');
    await ds.click();
    assert.notEqual(await key.inputValue(), planKey);
    await key.fill(dsKey);
    await submit.click();
    await feedback.filter({hasText:'余额不足'}).waitFor();
    const first = {provider:'deepseek',body:{api_key:dsKey,model:flash,make_default:true,enable_model:true,
      expected_default_provider:'deepseek',expected_default_model:initialDefault}};
    assert.deepEqual(calls, [first]);
    assert.equal(defaultModel, initialDefault);
    assert.equal(await key.inputValue(), dsKey);
    assert(await result.isHidden());
    await checkNoLeaks();
    await checkLayout();

    // A second click while the request is outstanding must not incur another test.
    const posted = page.waitForRequest(origin + api + '/deepseek/setup');
    await submit.click();
    await posted;
    assert(await submit.isDisabled());
    await submit.evaluate(button => button.click());
    await finishSetup(() => retry.release());
    assert.deepEqual(calls, [first, first]);
    assert.equal(defaultModel, flash);
    assert.deepEqual(items[0].models.filter(item => !item.hidden).map(item => item.model), [flash]);
    await checkLayout();
    await screenshot('success-mobile');
    await page.setViewportSize({width:1440,height:900});
    await page.emulateMedia({colorScheme:'light'});
    await page.evaluate(() => window.scrollTo(0,0));
    await screenshot('success');

    await reload();
    assert(await guide.isHidden());
    assert.equal(await toggle.getAttribute('aria-expanded'), 'false');
    assert.equal(calls.length, 2);
    await toggle.click();
    await ds.click();
    assert(await key.isHidden());
    await finishSetup(() => submit.click());
    const existing = calls.at(-1);
    assert.equal(existing.provider, 'deepseek');
    assert(!Object.hasOwn(existing.body, 'api_key'));
    assert.equal(existing.body.model, flash);
    assert(!existing.body.enable_model);

    await reload();
    await toggle.click();
    await qw.click();
    assert.equal(await key.inputValue(), '');
    await key.fill(qwKey);
    await finishSetup(() => submit.click());
    const added = calls.at(-1);
    assert.equal(added.provider, 'qianwen');
    assert.deepEqual({enable_model:false, ...added.body}, {api_key:qwKey, model:qwen, enable_model:false, make_default:false,
      expected_default_provider:'deepseek', expected_default_model:flash});
    assert.equal(defaultModel, flash);
    assert.equal(defaultProvider, 'deepseek');
    assert.equal(calls.length, 4);

    // An empty managed key and a custom endpoint cannot accept a new key via setup.
    for (const blocked of [{managed_key:true}, {setup_supported:false, api_url:'https://unofficial.invalid/chat/completions'}]) {
      items = providers();
      defaultModel = initialDefault;
      Object.assign(items[0], blocked);
      await reload();
      await guide.waitFor();
      if (await ds.isVisible() && await ds.isEnabled()) await ds.click();
      if (await ds.getAttribute('aria-pressed') === 'true' && await key.isVisible() && await key.isEditable()) {
        await key.fill(dsKey);
        if (await submit.isEnabled()) await submit.click();
        await feedback.waitFor();
      }
      assert.equal(calls.length, 4);
    }
    assert.deepEqual(errors, []);
  } finally {
    sync.release();
    retry.release();
    await context.close();
  }
}

(async () => {
  assert(['chromium', 'webkit'].includes(engine));
  const browser = await playwright[engine].launch({headless:true});
  try {
    await run(browser);
    console.log(engine, 'AI API setup, draft isolation, error recovery, defaults, protected keys and responsive layouts passed');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
