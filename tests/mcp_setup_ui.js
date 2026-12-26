// Anonymous loopback fixture. No MCP, browser profile, or real key is used.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const playwright = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const engine = process.env.STELLA_UI_ENGINE || 'chromium';
const screenshots = process.env.STELLA_UI_SCREENSHOT_DIR;
const root = path.resolve(__dirname, '../frontend');
const origin = 'http://127.0.0.1:17899';
const api = '/api/mcp-servers';
const demoKey = 'anonymous-yuandian-test-value';
const qccKey = 'anonymous-qcc-test-value';
const failure = '匿名服务授权未通过，请检查后重试';

function servers() {
  const publicService = {configured:true, usable:true, needs_key:false, managed_key:true, key_label:''};
  const portal = {
    yuandian:'https://open.chineselaw.com/profile',
    pkulaw:'https://mcp.pkulaw.com/console/apps',
    finchina:'https://mcp.finchina.com/guide/mcp/tools/setup',
    qcc:'https://agent.qcc.com/profile/api-key',
  };
  function entry(id, name, group, url, extra = {}) {
    return {id, name, caption:name, description:name, url, color:'#64748b', tools:['检索'],
      configured:false, usable:false, needs_key:true, has_key:false, key_masked:'', managed_key:false, managed_url:false,
      protocol:'streamable_http', protocol_label:'Streamable HTTP', url_label:'MCP 地址', key_label:'Authorization',
      setup_group:group, setup_supported:!!group, portal_url:portal[group] || '', test:null, ...extra};
  }
  const qcc = {company:'企业信息', risk:'司法风险', ipr:'知识产权', operation:'经营信息', history:'历史信息',
    executive:'董监高画像', regulation:'法律法规', case:'司法案例', tender:'招投标', document:'智能文档'};
  return [
    entry('aluris','法随·案例库','','https://aluris.top/mcp', publicService),
    entry('national_law','国家法律法规数据库','','https://flk.npc.gov.cn',
      {...publicService, protocol:'http_api', protocol_label:'公开网页接口'}),
    entry('yuandian_case','元典·案例库','yuandian','https://open.chineselaw.com/mcp/case/stream'),
    entry('yuandian_law','元典·法律法规','yuandian','https://open.chineselaw.com/mcp/law/stream'),
    entry('pkulaw_case','北大法宝·案例库','pkulaw','https://apim-gateway.pkulaw.com/mcp-case-search-service'),
    entry('pkulaw_law','北大法宝·法律法规','pkulaw','https://apim-gateway.pkulaw.com/mcp-law-search-service'),
    entry('finchina','万得财汇','finchina','https://mcp.finchina.com/finchina-data-mcp-server/mcp',
      {protocol:'finchina', protocol_label:'Streamable HTTP + x-api-key', key_label:'API Key'}),
    ...Object.entries(qcc).map(([id, label]) => entry('qcc_' + id,'企查查·' + label,'qcc','https://agent.qcc.com/mcp/' + id + '/stream')),
    entry('qcc_document_mcp','企查查·本地文档服务','','npx -y qcc-document-mcp',
      {protocol:'stdio', protocol_label:'本地进程（stdio）', url_label:'启动命令', portal_url:portal.qcc}),
    entry('quark_drive','夸克网盘','','',{needs_key:false,quark_setup:{installed:false}}),
    ...['qq_mail','qq_exmail','netease_exmail'].map(id => entry(id,'示例邮箱 ' + id,'','',
      {protocol:'imap_mail',optional_key_name:'cookie',url_label:'邮箱地址'})),
  ];
}

async function run(browser) {
  const context = await browser.newContext({viewport:{width:1440,height:900}, colorScheme:'light',
    serviceWorkers:'block', reducedMotion:'reduce'});
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  const calls = [], errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    window.askSources = [];
    window.openAskFromMcpSetup = id => { window.askSources.push(id); return true; };
  });
  let items = servers(), reads = 0;
  const item = id => items.find(server => server.id === id);
  await context.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname;
    const reply = (json, status = 200) => route.fulfill({json, status});
    if (url.origin !== origin) {
      errors.push('Unexpected external request to ' + url.hostname);
      return route.abort();
    }
    if (p === '/mcp-manager') return route.fulfill({path:path.join(root, 'mcp-manager.html')});
    if (p.startsWith('/static/')) {
      const asset = path.resolve(root, p.slice(8));
      if (asset.startsWith(root + path.sep) && fs.existsSync(asset)) return route.fulfill({path:asset});
    }
    if (p === api && req.method() === 'GET') {
      reads++;
      return reply({servers:items, total_count:items.length, configured_count:items.filter(server => server.usable).length,
        pending_auth_count:items.filter(server => server.needs_key && !server.has_key).length});
    }
    const match = p.match(/^\/api\/mcp-servers\/([\w_]+)\/setup$/);
    if (match && req.method() === 'POST') {
      const server = item(match[1]), body = req.postDataJSON();
      calls.push({id:match[1], body});
      if (!server?.setup_supported || !server.setup_group || server.managed_key) return reply({detail:'禁止提交'}, 403);
      if (calls.length === 1) return reply({detail:failure}, 502);
      const group = items.filter(peer => peer.setup_group === server.setup_group);
      if (body.api_key) {
        for (const peer of group) Object.assign(peer, {configured:true, usable:true, has_key:true, key_masked:'••••••••'});
      }
      server.test = {ok:true, latency_ms:18};
      return reply({...server.test, shared_count:group.length});
    }
    if (p.startsWith('/api/')) errors.push(req.method() + ' ' + p);
    return route.fulfill({status:404});
  });

  const guide = page.locator('#mcpGuide'), catalog = page.locator('#providerList');
  const backdrop = page.locator('#drawerBackdrop.open'), service = page.locator('#serviceGuide');
  const key = page.locator('#apiKey'), address = page.locator('#apiUrl'), save = page.locator('#saveBtn');
  const feedback = page.locator('#serviceFeedback'), result = page.locator('#serviceResult');
  const setup = id => guide.locator('[data-setup="' + id + '"]');
  const group = name => catalog.locator('[data-group-toggle="' + name + '"]');
  const edit = id => catalog.locator('[data-edit="' + id + '"]');
  async function reload() {
    await page.goto(origin + '/mcp-manager');
    await group('元典').waitFor({state:'attached'});
  }
  async function screenshot(name) {
    if (!screenshots) return;
    fs.mkdirSync(screenshots, {recursive:true});
    await page.screenshot({path:path.join(screenshots, 'mcp-setup-' + engine + '-' + name + '.png')});
  }
  async function checkLayout(...selectors) {
    for (const selector of ['html', 'main', ...selectors]) {
      assert(await page.locator(selector).evaluate(el => el.scrollWidth <= el.clientWidth + 1), selector + ' overflows');
    }
  }
  async function openGuide(id) {
    if (await guide.isHidden()) await page.locator('#guideToggle').click();
    await setup(id).click();
    await backdrop.waitFor();
    await service.waitFor();
    assert(await address.isHidden());
    const url = new URL(await page.locator('#servicePortal').getAttribute('href'));
    assert.equal(url.protocol, 'https:');
    assert.equal(url.hostname, new URL(item(id).portal_url).hostname);
  }
  async function close() {
    await page.keyboard.press('Escape');
    await backdrop.waitFor({state:'hidden'});
  }
  async function checkNoLeaks() {
    const text = await page.evaluate(() => [location.href, document.body.innerText,
      JSON.stringify(localStorage), JSON.stringify(sessionStorage)].join('\n'));
    for (const secret of [demoKey,qccKey]) assert(!text.includes(secret));
  }
  async function submit(id, body) {
    const before = reads;
    const updated = page.waitForResponse(origin + api);
    await save.click();
    await updated;
    await result.waitFor();
    await page.locator('#serviceAsk').waitFor();
    assert(reads > before);
    assert.deepEqual(calls.at(-1), {id,body});
    assert.equal(await key.inputValue(), '');
    await checkNoLeaks();
  }
  try {
    await reload();
    await guide.waitFor();
    assert(await catalog.isHidden(), 'Built-in public services should not suppress setup');
    assert.equal(await page.locator('#configuredCount').textContent(), '2');
    assert.equal(await guide.locator('[data-setup]').count(), 8);
    await checkLayout('#mcpGuide');
    await screenshot('first');
    for (const id of ['national_law','aluris']) {
      await guide.locator('[data-ask="' + id + '"]').click();
      assert.equal(await page.evaluate(() => window.askSources.at(-1)), id);
      assert(await backdrop.isHidden());
    }
    await page.locator('#catalogToggle').click();
    await catalog.waitFor();
    await page.locator('#catalogToggle').click();
    assert(await catalog.isHidden());
    assert.deepEqual(calls, []);

    await setup('qq_mail').click();
    await page.locator('#mailDrawerGuide').waitFor();
    assert(await page.locator('#optionalApiKey').isHidden());
    await page.locator('#optionalKeyField summary').click();
    assert(await page.locator('#optionalApiKey').isVisible());
    await close();

    await openGuide('pkulaw_case');
    await key.fill('anonymous-discarded-draft');
    await close();
    await openGuide('finchina');
    assert.equal(await key.inputValue(), '');
    await page.locator('#serviceAdvanced').click();
    await address.waitFor();
    assert.equal(await address.inputValue(), item('finchina').url);
    await close();
    await page.setViewportSize({width:360,height:780});
    for (const colorScheme of ['light','dark']) {
      await page.emulateMedia({colorScheme});
      await page.waitForFunction(dark => document.body.classList.contains('dark') === dark, colorScheme === 'dark');
      await page.evaluate(() => window.scrollTo(0,0));
      await checkLayout('#mcpGuide');
      await screenshot('mobile-' + colorScheme);
    }

    await openGuide('yuandian_case');
    await key.waitFor();
    assert.equal(await key.getAttribute('type'), 'password');
    assert.equal(await key.inputValue(), '');
    await checkLayout('#providerForm', '#serviceGuide', '.drawer-foot');
    await screenshot('drawer');
    await key.fill(demoKey);
    // Re-activate the host to trigger the real foreground refresh during editing.
    const refreshed = page.waitForResponse(origin + api);
    await page.evaluate(() => {
      window.ApexLifecycle.setLocalActive(false);
      window.ApexLifecycle.setLocalActive(true);
    });
    await refreshed;
    await page.locator('#refreshBtn:enabled').waitFor({state:'attached'});
    assert.equal(await key.inputValue(), demoKey);
    assert.deepEqual(calls, []);
    await save.click();
    await feedback.filter({hasText:failure}).waitFor();
    const first = {id:'yuandian_case', body:{api_key:demoKey}};
    assert.deepEqual(calls, [first]);
    assert.equal(await key.inputValue(), demoKey);
    assert(await result.isHidden());
    await checkNoLeaks();
    await submit(first.id, first.body);
    assert.deepEqual(calls, [first,first]);
    assert.doesNotMatch(await result.innerText(), /(?:全部|所有|两项均|均已).{0,5}(?:检测通过|连接正常)/);
    await checkLayout('#providerForm', '.drawer-foot');
    await screenshot('success-mobile');
    await page.setViewportSize({width:1440,height:900});
    await page.emulateMedia({colorScheme:'light'});
    await page.locator('body:not(.dark)').waitFor();
    await screenshot('success');
    await page.locator('#serviceAsk').click();
    assert.deepEqual(await page.evaluate(() => window.askSources), ['national_law','aluris','yuandian_case']);

    // Both official services share a key, but only the target has a test result.
    await reload();
    await catalog.waitFor();
    assert(await guide.isHidden());
    assert.equal(await page.locator('#configuredCount').textContent(), '4');
    await page.locator('#guideToggle').click();
    await guide.waitFor();
    await page.locator('#guideToggle').click();
    const yuan = group('元典');
    await yuan.locator('[data-setup="yuandian_case"]').press('Enter');
    await service.waitFor();
    assert(await key.isHidden());
    await submit('yuandian_case', {});
    await close();
    if (await yuan.getAttribute('aria-expanded') !== 'true') await yuan.click();
    const caseCard = catalog.locator('.provider').filter({has:page.locator('[data-edit="yuandian_case"]')});
    const lawCard = catalog.locator('.provider').filter({has:page.locator('[data-edit="yuandian_law"]')});
    assert.match(await caseCard.locator('.provider-status').innerText(), /18\s*ms/i);
    assert.doesNotMatch(await lawCard.locator('.provider-status').innerText(), /\d+\s*ms/i);
    assert(await lawCard.locator('[data-test]').isEnabled());

    await openGuide('qcc_company');
    assert.equal(await key.inputValue(), '');
    await key.fill(qccKey);
    await submit('qcc_company', {api_key:qccKey});
    await close();
    assert.equal(await page.locator('[data-setup="qcc_document_mcp"]').count(), 0);
    const qcc = group('企查查');
    if (await qcc.getAttribute('aria-expanded') !== 'true') await qcc.click();
    assert(await catalog.locator('[data-test="qcc_document"]').isEnabled());
    assert(await catalog.locator('[data-test="qcc_document_mcp"]').isDisabled());
    await edit('qcc_document_mcp').click();
    await address.waitFor();
    assert(await service.isHidden());
    assert.equal(await address.inputValue(), item('qcc_document_mcp').url);
    assert.equal(await key.inputValue(), '');
    await close();

    // A protected group must not let a new key reach an unintended endpoint.
    for (const managed of [true,false]) {
      items = servers();
      if (managed) item('yuandian_case').managed_key = true;
      else {
        item('yuandian_law').url = 'https://unofficial.invalid/law';
        for (const server of items) if (server.setup_group === 'yuandian') server.setup_supported = false;
      }
      await reload();
      const quick = setup('yuandian_case');
      if (await quick.isVisible() && await quick.isEnabled()) {
        await quick.click();
        await backdrop.waitFor();
        if (await address.isHidden()) {
          assert(await key.isHidden() || !await key.isEditable() || await save.isDisabled() || await save.isHidden());
          await page.locator('#serviceAdvanced').click();
        }
      } else {
        if (await catalog.isHidden()) await page.locator('#catalogToggle').click();
        await yuan.click();
        await edit('yuandian_case').click();
      }
      await address.waitFor();
      if (managed) assert(!await key.isEditable());
      await close();
    }
    assert.equal(calls.length, 4);
    assert.deepEqual(errors, []);
  } finally { await context.close(); }
}

(async () => {
  assert(['chromium', 'webkit'].includes(engine));
  const browser = await playwright[engine].launch({headless:true});
  try {
    await run(browser);
    console.log(engine, 'MCP setup, public services, shared authorization, protected settings and responsive layouts passed');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
