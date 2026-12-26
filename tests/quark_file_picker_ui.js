// Anonymous fixture only. Intercept every request, including installation and login.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const browsers = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const engine = process.env.STELLA_UI_ENGINE || 'chromium';
const folder = { fid: 'folder-a', name: '匿名资料 "第一组" & <副本>' };
const child = { fid: '~search_1|Folder-b', name: '很长的匿名子文件夹名称'.repeat(8) + ' "甲" & <副本>' };
const browsedChild = {...child, fid: '~browse_2|Folder-b'};
const documentItem = { fid: 'file-c', name: '资料.pdf', is_folder: false, category_label: '文档', size: 2048 };
const index = fs.readFileSync('frontend/index.html', 'utf8');
const overlay = index.match(/<div class="ask-quark-scope-overlay"[\s\S]*?<\/footer>\s*<\/section>\s*<\/div>/)[0];
const files = index.match(/<section class="ask-workspace-menu" id="ask-files-menu"[\s\S]*?<\/section>/)[0];

async function fixture(browser, mcp) {
  const page = await browser.newPage({viewport: {width: 1180, height: 820}, reducedMotion: 'reduce'});
  page.setDefaultTimeout(5000);
  const calls = {global: [], setup: [], browse: [], search: [], settings: [], errors: []};
  const setup = {node_ready:false, node_version:'', installed:false, cli_path:'', authenticated:null, ready:false, login_pending:false, detail:''};
  if (mcp) await page.addInitScript(() => { window.returnToAskFromQuarkSetup = () => { window.returned = true; }; });
  page.on('pageerror', error => calls.errors.push(error.message));
  await page.route('**/*', route => {
    const req = route.request();
    const {origin, pathname} = new URL(req.url());
    const json = data => route.fulfill({json: data});
    if (origin !== 'http://fixture.test') return route.abort();
    if (pathname === '/') return route.fulfill({contentType: 'text/html', body: `
      <meta charset="utf-8">
      <div id="ask-panel" class="ask-panel ask-tabbed open" style="min-height:100vh">
        <div id="ask-quark-scope-panel"><button class="ask-quark-scope-toggle" onclick="openAskQuarkScopeModal(event)">限定范围</button><span id="ask-quark-scope-summary"></span></div>
        <button id="ask-files-btn" onclick="toggleAskWorkspaceMenu('files')">添加文件</button>
        ${files}
        ${overlay}
      </div>`});
    if (pathname === '/mcp-manager') return route.fulfill({path: 'frontend/mcp-manager.html'});
    if (/^\/static\/[\w-]+\.(js|css)$/.test(pathname)) return route.fulfill({path: 'frontend/' + pathname.slice(8)});
    if (pathname === '/api/mcp-servers') return json({
      total_count: 2, configured_count: Number(setup.installed), pending_auth_count: 1,
      servers: [
        {id:'quark_drive', name:'夸克网盘', tools:['检索'], quark_setup:setup, url:'不应展示原路径',
          folder_scope_count:1, folder_scope_names:['旧版范围'], configured:setup.installed, usable:setup.ready},
        {id:'qq_mail', name:'QQ邮箱', tools:['查收邮件'], url:'', url_label:'邮箱地址', needs_key:true},
      ],
    });
    if (pathname.startsWith('/api/quark-drive/setup/')) {
      const step = pathname.split('/').pop();
      calls.setup.push([step, req.method(), req.postData()]);
      if (step === 'install') Object.assign(setup, {installed:true, cli_path:'/anonymous/' + 'directory/'.repeat(8) + 'quark'});
      if (step === 'check' && !setup.ready && !setup.detail) setup.authenticated = false;
      if (step === 'login') setup.login_pending = true;
      if (step === 'status' && setup.login_pending) Object.assign(setup, {login_pending:false, ready:true, authenticated:true});
      return json(setup);
    }
    if (pathname === '/api/mcp-servers/quark_drive') {
      calls.settings.push(req.postDataJSON());
      return json({ok: true});
    }
    if (pathname === '/api/quark-drive/folder-scopes') {
      calls.global.push(req.method());
      return json({folders:[folder]});
    }
    if (pathname === '/api/quark-drive/folders/search') {
      calls.search.push(req.postDataJSON());
      if (req.postDataJSON().keyword === '未授权') return route.fulfill({status:502, json:{detail:'请重新登录'}});
      if (req.postDataJSON().parent_fid) return json({folders: [{...documentItem, location: '目录内命中'}]});
      return json({folders: [{...folder, is_folder: true, item_count: 2, location: '上级目录', updated_at: 1740000000000},
        documentItem, {...child, is_folder: true, path_fids: [folder.fid]}]});
    }
    if (pathname === '/api/quark-drive/folders/browse') {
      const current = req.postDataJSON();
      calls.browse.push(current);
      if (current.fid === '0') return json({folder: current, items: [{...folder, is_folder: true}]});
      const entry = calls.browse.length === 1 ? browsedChild : {...child, fid: '~reopen_5|Folder-b'};
      const items = current.fid === folder.fid ? [{...entry, is_folder: true, parent_fid: folder.fid}, documentItem] : [];
      return json({folder: current, items, folder_seen: true});
    }
    return route.abort();
  });
  await page.goto('http://fixture.test/' + (mcp ? 'mcp-manager?setup=quark_drive' : ''));
  return {page, calls, setup};
}

async function askCheck(browser) {
  const {page, calls} = await fixture(browser, false);
  for (const file of ['apex-design-tokens', 'style', 'apex-file-picker']) await page.addStyleTag({path: 'frontend/' + file + '.css'});
  await page.addScriptTag({path: 'frontend/apex-file-picker.js'});
  await page.addScriptTag({content: `
    let askContext = 'alpha';
    window.byChat = {};
    function getAskHistoryKey(value) { return value; }
    function openMcpManagerTab(id) { window.setupId = id; }
    function readAskQuarkItems() { return window.byChat[askContext] || []; }
    function applyAskQuarkItems(items) { window.byChat[askContext] = items; return true; }
    function escapeHtml(value) {
      const e = document.createElement('span');
      e.textContent = value;
      return e.innerHTML.replaceAll('"', '&quot;');
    }
    function showToast(message) { window.toast = message; }
    function closeAskModelMenu(){} function closeAskReasoningMenu(){}
    function closeAskPresetMenu(){} function closeAskSearchMenu(){}
  `});
  await page.addScriptTag({path: 'frontend/app-source/ai-source-and-skill-menus.js'});
  const open = page.locator('.ask-quark-scope-toggle');
  const apply = page.locator('#ask-quark-scope-apply');
  const added = page.locator('[data-quark-action="remove"]');
  const current = page.locator('#ask-quark-scope-add-current');
  const modal = page.locator('#ask-quark-scope-overlay');
  await open.press('Enter');
  await page.locator('#ask-quark-scope-modal-summary').filter({hasText: '可多选文件和文件夹'}).waitFor();
  const search = page.locator('#ask-quark-scope-modal-keyword');
  assert(await apply.isDisabled());
  await page.getByRole('button', {name: '取消'}).press('Tab');
  assert(await page.locator('.ask-quark-scope-close').evaluate(button => button === document.activeElement));
  await search.fill('资料');
  await search.press('Enter');
  const results = page.locator('#ask-quark-scope-modal-results');
  const first = results.getByRole('checkbox').first();
  await first.waitFor();
  assert.equal(await results.locator('.apf-row').count(), 3);
  assert.match(await results.locator('.apf-detail').first().innerText(), /上级目录/);
  assert.match(await results.locator('.apf-meta').first().innerText(), /2025-02/);
  assert.match(await results.locator('.apf-document').innerText(), /文档 · 2.0 KB/);
  assert.equal(await results.locator('.apf-name').first().innerText(), folder.name);
  await results.locator('.apf-document .apf-name').click();
  assert(await results.locator('.apf-document .apf-check').isChecked());
  if (process.env.STELLA_QUARK_PICKER_SCREENSHOT) await page.locator('.ask-quark-scope-modal').screenshot({path: process.env.STELLA_QUARK_PICKER_SCREENSHOT + '-ask.png'});
  await page.getByRole('button', {name: '仅文件夹'}).click();
  assert.equal(await results.locator('.apf-row').count(), 2);
  await first.press('Space');
  assert(await first.isChecked());
  assert(await first.evaluate(box => box === document.activeElement));
  assert.equal(calls.browse.length, 0);
  await results.locator('.apf-open').first().press('Enter');
  const contents = page.locator('#ask-quark-scope-modal-contents');
  await contents.locator('.apf-folder .apf-check').check();
  assert(await contents.locator('.apf-document .apf-check').isChecked());
  assert.deepEqual(calls.browse, [folder]);
  assert(await current.isDisabled());
  await contents.locator('.apf-open').click();
  await contents.getByText('此目录为空。').waitFor();
  assert.deepEqual(calls.browse, [folder, browsedChild]);
  await page.setViewportSize({width: 320, height: 568});
  await page.evaluate(() => {
    document.documentElement.classList.add('dark-mode');
    document.body.classList.add('dark-mode');
  });
  await page.locator('[data-quark-action="remove"][data-fid="folder-a"]').click();
  await page.locator('[data-quark-scope-tab="browse"]').press('ArrowLeft');
  assert.equal(await first.isChecked(), false);
  assert.equal(await results.locator('.apf-check').last().isChecked(), true);
  assert.equal(await search.evaluate(input => getComputedStyle(input).backgroundColor), 'rgba(0, 0, 0, 0)');
  assert(await results.locator('.apf-meta').first().evaluate(meta => meta.scrollWidth <= meta.clientWidth + 1));
  if (process.env.STELLA_QUARK_PICKER_SCREENSHOT) await page.locator('.ask-quark-scope-modal').screenshot({path: process.env.STELLA_QUARK_PICKER_SCREENSHOT + '-ask-mobile.png'});
  for (const selector of ['.ask-quark-scope-modal', '.ask-quark-scope-body', '.ask-quark-scope-footer']) {
    assert(await page.locator(selector).evaluate(el => el.scrollWidth <= el.clientWidth + 1), selector);
  }
  await apply.click();
  assert(await modal.isHidden());
  const saved = [{fid: documentItem.fid, name: documentItem.name, is_folder: false}, {...browsedChild, is_folder: true}];
  assert.deepEqual(await page.evaluate(() => byChat.alpha), saved);
  assert.equal(calls.browse.length, 2);
  // Uncheck via the search result, whose prefix differs from the saved selection.
  await open.press('Enter');
  await search.fill('资料');
  await search.press('Enter');
  await first.waitFor();
  assert(await results.locator('.apf-check').last().isChecked());
  await results.locator('.apf-check').last().uncheck();
  await results.locator('.apf-document .apf-check').uncheck();
  assert.equal(await added.count(), 0);
  assert.equal(await apply.innerText(), '移除全部材料');
  await page.keyboard.press('Escape');
  assert(await open.evaluate(button => button === document.activeElement));
  assert.deepEqual(await page.evaluate(() => byChat.alpha), saved);
  await page.locator('#ask-files-btn').click();
  await page.getByRole('button', {name: '夸克网盘文件与文件夹'}).click();
  assert(await page.locator('#ask-files-menu').isHidden());
  assert.equal(await added.count(), 2);
  await page.locator('[data-quark-scope-tab="browse"]').click();
  await contents.locator('.apf-open').click();
  assert.equal(calls.browse[2].fid, '0');
  await contents.locator('.apf-document').waitFor();
  assert(await contents.locator('.apf-folder .apf-check').isChecked());
  await current.click();
  assert.equal(await added.count(), 3);
  const locate = page.locator('#ask-quark-scope-browse-locate');
  await locate.fill('资料');
  await locate.press('Enter');
  await contents.getByText(/目录内命中/).waitFor();
  assert.deepEqual(calls.search.at(-1), {keyword:'资料', category:null, parent_fid:folder.fid});
  assert(await contents.locator('.apf-check').isChecked());
  await locate.fill('');
  await contents.locator('.apf-folder').waitFor();
  await page.locator('[data-quark-action="crumb"]').first().click();
  await contents.locator('.apf-folder').waitFor();
  assert(await current.isHidden());
  assert.equal(calls.browse.at(-1).fid, '0');
  await page.getByRole('button', {name: '取消'}).click();
  assert.equal(await page.locator('#ask-quark-scope-summary').innerText(), '本对话 · 1 个文件夹、1 个文件');
  // An outstanding response belongs to the closed picker, even if beta reopens it.
  await open.click();
  let release;
  const waiting = new Promise(resolve => { release = resolve; });
  await page.route('**/api/quark-drive/folders/search', async route => {
    await waiting;
    await route.fulfill({json:{folders:[documentItem]}});
  }, {times:1});
  await search.fill('旧对话未返回的关键词');
  const pending = page.waitForRequest('**/api/quark-drive/folders/search');
  await page.evaluate(() => { window.oldSearch = searchAskQuarkScopeItems(); });
  await pending;
  await page.evaluate(() => { askContext = 'beta'; renderAskQuarkScopeSummary(); });
  assert(await modal.isHidden());
  await open.click();
  release();
  await page.evaluate(() => window.oldSearch);
  assert.equal(await results.locator('.apf-row').count(), 0);
  assert.equal(await added.count(), 0);
  assert.equal(await search.inputValue(), '');
  await search.fill('资料');
  await search.press('Enter');
  await first.check();
  await apply.click();
  assert.deepEqual(await page.evaluate(() => byChat), {alpha: saved, beta: [{...folder, is_folder:true}]});
  await open.click();
  await added.click();
  await apply.click();
  assert.deepEqual(await page.evaluate(() => byChat), {alpha: saved, beta: []});
  await open.click();
  await search.fill('未授权');
  await search.press('Enter');
  await results.getByRole('button', {name:'检查夸克网盘连接'}).click();
  assert(await modal.isHidden());
  assert.equal(await page.evaluate(() => window.setupId), 'quark_drive');
  assert.deepEqual(calls.global, []);
  assert.deepEqual(calls.errors, []);
  await page.close();
}

async function mcpCheck(browser) {
  const {page, calls, setup} = await fixture(browser, true);
  const phase = name => page.locator('#quarkStatus[data-phase="' + name + '"]').waitFor();
  const action = page.locator('#quarkSetupAction');
  const check = page.locator('#quarkSetupCheck');
  await phase('node');
  assert.deepEqual(calls.setup, [['status', 'GET', null]]);
  assert.match(await page.locator('#quarkNodeLink').getAttribute('href'), /^https:\/\/nodejs\.org\//);
  assert.equal(await page.locator('#quarkSetup li').count(), 3);
  assert.match(await page.locator('#quarkSetup').innerText(), /当前对话/);
  assert.doesNotMatch(await page.locator('#providerList').innerText(), /旧版范围|不应展示原路径/);
  assert.equal(await page.locator('#quarkScopeField').count(), 0);
  for (const selector of ['#apiKey', '#apiUrl', '#saveBtn', '#quarkCliPath']) assert(await page.locator(selector).isHidden(), selector);
  Object.assign(setup, {node_ready:true, node_version:'v22.0.0'});
  await check.click();
  await phase('install');
  assert.match(await page.locator('#quarkSteps [aria-current]').innerText(), /准备工具/);
  assert(await page.locator('#returnToQuarkAsk').isHidden());
  await action.click();
  await phase('login');
  assert.deepEqual(calls.setup.slice(-2), [['install', 'POST', '{}'], ['check', 'POST', '{}']]);
  await action.press('Enter');
  await phase('pending');
  assert(await action.isHidden());
  await phase('ready');
  assert.equal(await page.locator('#quarkSteps .done').count(), 2);
  assert.deepEqual(calls.setup.slice(-2), [['login', 'POST', '{}'], ['status', 'GET', null]]);
  await page.setViewportSize({width: 360, height: 700});
  await page.emulateMedia({colorScheme: 'dark'});
  await page.locator('body.dark').waitFor();
  await page.locator('#quarkAdvanced summary').click();
  assert.equal(await page.locator('#quarkCliPath').innerText(), setup.cli_path);
  assert(await page.locator('#providerForm').evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  if (process.env.STELLA_QUARK_PICKER_SCREENSHOT) await page.locator('.drawer').screenshot({path: process.env.STELLA_QUARK_PICKER_SCREENSHOT + '-mcp.png'});
  await page.locator('#returnToQuarkAsk').click();
  await page.locator('#drawerBackdrop.open').waitFor({state:'hidden'});
  assert(await page.evaluate(() => window.returned));
  // Re-entry from the same AI tab, an inconclusive check, then an expired session.
  Object.assign(setup, {ready:false, authenticated:null, detail:'网络暂不可用'});
  await page.evaluate(() => openQuarkSetup());
  await phase('check');
  await action.click();
  await phase('error');
  assert.match(await page.locator('#quarkSetupHint').innerText(), /网络暂不可用/);
  setup.detail = '';
  await action.click();
  await phase('login');
  await page.keyboard.press('Escape');
  await page.locator('#drawerBackdrop.open').waitFor({state:'hidden'});
  await page.locator('[data-edit="quark_drive"]').click();
  await phase('login');
  await page.locator('#cancelDrawer').click();
  // Reusing the drawer for another provider restores its own fields and save action.
  await page.locator('[data-edit="qq_mail"]').click();
  await page.locator('#apiUrl').waitFor();
  assert(await page.locator('#apiKey').isVisible());
  assert(await page.locator('#saveBtn').isVisible());
  assert(await page.locator('#quarkSetup').isHidden());
  assert(await page.locator('#returnToQuarkAsk').isHidden());
  assert.deepEqual(calls.settings, []);
  assert.deepEqual(calls.global, []);
  assert.deepEqual(calls.browse, []);
  assert.deepEqual(calls.search, []);
  assert.deepEqual(calls.errors, []);
  await page.close();
}

(async () => {
  assert(['chromium', 'webkit'].includes(engine));
  const browser = await browsers[engine].launch({headless: true});
  try {
    await askCheck(browser);
    await mcpCheck(browser);
    console.log(engine, 'Quark file and folder selection, per-chat scope, directory navigation and MCP settings passed');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
