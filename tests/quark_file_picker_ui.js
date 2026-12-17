// Anonymous fixture only. Intercept every request, including the MCP configuration save.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const browsers = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const engine = process.env.STELLA_UI_ENGINE || 'chromium';
const folder = { fid: 'folder-a', name: '匿名资料 "第一组" & <副本>' };
const child = { fid: 'folder-b', name: '很长的匿名子文件夹名称'.repeat(8) };
const documentItem = { fid: 'file-c', name: '资料.pdf', is_folder: false, category_label: '文档', size: 2048 };
const index = fs.readFileSync('frontend/index.html', 'utf8');
const overlay = index.match(/<div class="ask-quark-scope-overlay"[\s\S]*?<\/footer>\s*<\/section>\s*<\/div>/)[0];

async function fixture(browser, mcp) {
  const page = await browser.newPage({viewport: {width: 1180, height: 820}, reducedMotion: 'reduce'});
  page.setDefaultTimeout(5000);
  const calls = {save: [], browse: [], search: [], settings: [], errors: []};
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
        ${overlay}
      </div>`});
    if (pathname === '/mcp-manager') return route.fulfill({path: 'frontend/mcp-manager.html'});
    if (/^\/static\/[\w-]+\.(js|css)$/.test(pathname)) return route.fulfill({path: 'frontend/' + pathname.slice(8)});
    if (pathname === '/api/mcp-servers') return json({
      total_count: 1, configured_count: 1, pending_auth_count: 0,
      servers: [{id: 'quark_drive', name: '夸克网盘', tools: ['检索'], managed_url: true,
        needs_key: true, configured: true, key_masked: '•••示例', url_label: '服务地址'}],
    });
    if (pathname === '/api/mcp-servers/quark_drive') {
      calls.settings.push(req.postDataJSON());
      return json({ok: true});
    }
    if (pathname === '/api/quark-drive/folder-scopes') {
      if (req.method() === 'PUT') calls.save.push(req.postDataJSON());
      return json(calls.save.at(-1) || {folders: mcp ? [folder] : []});
    }
    if (pathname === '/api/quark-drive/folders/search') {
      calls.search.push(req.postDataJSON());
      return json({folders: [{...folder, is_folder: true, item_count: 2, updated_at: 1740000000000},
        documentItem, {...child, is_folder: true, path_fids: [folder.fid]}]});
    }
    if (pathname === '/api/quark-drive/folders/browse') {
      const current = req.postDataJSON();
      calls.browse.push(current);
      const items = current.fid === folder.fid ? [{...child, is_folder: true, parent_fid: folder.fid}, documentItem] : [];
      return json({folder: current, items, folder_seen: true});
    }
    return route.abort();
  });
  await page.goto('http://fixture.test/' + (mcp ? 'mcp-manager' : ''));
  return {page, calls};
}

async function askCheck(browser) {
  const {page, calls} = await fixture(browser, false);
  for (const file of ['apex-design-tokens', 'style', 'apex-file-picker']) await page.addStyleTag({path: 'frontend/' + file + '.css'});
  await page.addScriptTag({path: 'frontend/apex-file-picker.js'});
  await page.addScriptTag({content: `
    let askQuarkFolderScopes = [], askQuarkScopesLoaded = false;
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
  await open.press('Enter');
  await page.locator('#ask-quark-scope-modal-summary').filter({hasText: '未限定文件夹'}).waitFor();
  const search = page.locator('#ask-quark-scope-modal-keyword');
  await page.getByRole('button', {name: '保存范围'}).press('Tab');
  assert(await page.locator('.ask-quark-scope-close').evaluate(button => button === document.activeElement));
  await search.fill('资料');
  await search.press('Enter');
  const results = page.locator('#ask-quark-scope-modal-results');
  const first = results.getByRole('checkbox').first();
  await first.waitFor();
  assert.equal(await results.locator('.apf-row').count(), 3);
  assert.equal(await results.locator('.apf-document button, .apf-document input').count(), 0);
  assert.match(await results.locator('.apf-document').innerText(), /文档 · 2.0 KB/);
  assert.equal(await results.locator('.apf-name').first().innerText(), folder.name);
  if (process.env.STELLA_QUARK_PICKER_SCREENSHOT) await page.locator('.ask-quark-scope-modal').screenshot({path: process.env.STELLA_QUARK_PICKER_SCREENSHOT + '-ask.png'});
  await page.getByRole('button', {name: '仅文件夹'}).click();
  assert.equal(await results.locator('.apf-row').count(), 2);
  await first.press('Space');
  assert(await first.isChecked());
  assert(await first.evaluate(box => box === document.activeElement));
  assert.equal(calls.browse.length, 0);
  await results.locator('.apf-open').first().press('Enter');
  const contents = page.locator('#ask-quark-scope-modal-contents');
  await contents.locator('.apf-check').check();
  assert.deepEqual(calls.browse, [folder]);
  assert(await page.locator('#ask-quark-scope-add-current').isDisabled());
  await contents.locator('.apf-open').click();
  await contents.locator('[data-quark-action="search-children"]').waitFor();
  assert.deepEqual(calls.browse, [folder, child]);
  await page.setViewportSize({width: 320, height: 568});
  await page.evaluate(() => {
    document.documentElement.classList.add('dark-mode');
    document.body.classList.add('dark-mode');
  });
  await page.locator('[data-quark-action="remove"]').first().click();
  await page.locator('[data-quark-scope-tab="browse"]').press('ArrowLeft');
  assert.equal(await first.isChecked(), false);
  assert.equal(await results.locator('.apf-check').last().isChecked(), true);
  assert.equal(await search.evaluate(input => getComputedStyle(input).backgroundColor), 'rgba(0, 0, 0, 0)');
  assert(await results.locator('.apf-meta').first().evaluate(meta => meta.scrollWidth <= meta.clientWidth + 1));
  if (process.env.STELLA_QUARK_PICKER_SCREENSHOT) await page.locator('.ask-quark-scope-modal').screenshot({path: process.env.STELLA_QUARK_PICKER_SCREENSHOT + '-ask-mobile.png'});
  for (const selector of ['.ask-quark-scope-modal', '.ask-quark-scope-body', '.ask-quark-scope-footer']) {
    assert(await page.locator(selector).evaluate(el => el.scrollWidth <= el.clientWidth + 1), selector);
  }
  await page.getByRole('button', {name: '保存范围'}).click();
  await page.waitForFunction(() => window.toast?.includes('已严格限定'));
  assert.deepEqual(calls.save, [{folders: [child]}]);
  assert.equal(calls.browse.length, 2);
  await page.keyboard.press('Escape');
  assert(await open.evaluate(button => button === document.activeElement));
  await open.press('Enter');
  await page.locator('[data-quark-scope-tab="browse"]').click();
  const locate = page.locator('#ask-quark-scope-browse-locate');
  await locate.fill('资料');
  await locate.press('Enter');
  await contents.locator('.apf-open').first().waitFor();
  assert.equal(await contents.locator('.apf-check').count(), 0);
  assert.deepEqual(calls.search.map(call => call.category), [null, 0]);
  await contents.locator('.apf-open').first().click();
  await contents.locator('.apf-check').waitFor();
  await page.locator('#ask-quark-scope-add-current').click();
  await page.getByRole('button', {name: '取消'}).click();
  assert.equal(await page.locator('#ask-quark-scope-summary').innerText(), '严格限定 1 个文件夹');
  assert.equal(calls.save.length, 1);
  assert.equal(calls.browse.length, 3);
  assert.deepEqual(calls.errors, []);
  await page.close();
}

async function mcpCheck(browser) {
  const {page, calls} = await fixture(browser, true);
  await page.locator('[data-edit="quark_drive"]').click();
  const selected = page.locator('#quarkScopeList');
  await selected.locator('.apf-row').waitFor();
  await selected.locator('.apf-name').click();
  assert.equal(await selected.locator('.apf-row').count(), 1);
  const search = page.locator('#quarkFolderKeyword');
  await search.fill('匿名');
  await search.press('Enter');
  const results = page.locator('#quarkFolderResults');
  await results.locator('[data-add-scope]').waitFor();
  assert.equal(await results.locator('.apf-row').count(), 1);
  assert.equal(await page.locator('#quarkScopeField .apf-open').count(), 0);
  assert.deepEqual(calls.search, [{keyword: '匿名', category: 0}]);
  await results.locator('[data-add-scope]').press('Enter');
  assert.equal(await selected.locator('.apf-row').count(), 2);
  await selected.locator('[data-remove-scope]').first().press('ArrowDown');
  assert(await selected.locator('[data-remove-scope]').last().evaluate(button => button === document.activeElement));
  await page.setViewportSize({width: 360, height: 700});
  await page.emulateMedia({colorScheme: 'dark'});
  await page.locator('html.dark-mode body.dark').waitFor();
  assert.equal(await search.evaluate(input => getComputedStyle(input).backgroundColor), 'rgba(0, 0, 0, 0)');
  assert(await selected.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  if (process.env.STELLA_QUARK_PICKER_SCREENSHOT) await page.locator('#quarkScopeField').screenshot({path: process.env.STELLA_QUARK_PICKER_SCREENSHOT + '-mcp.png'});
  await selected.locator('[data-remove-scope]').first().click();
  await page.locator('#saveBtn').click();
  await page.locator('#drawerBackdrop.open').waitFor({state: 'hidden'});
  assert.deepEqual(calls.browse, []);
  assert.deepEqual(calls.settings, [{clear_key: false, clear_optional_key: false}]);
  assert.deepEqual(calls.save, [{folders: [child]}]);
  assert.deepEqual(calls.errors, []);
  await page.close();
}

(async () => {
  assert(['chromium', 'webkit'].includes(engine));
  const browser = await browsers[engine].launch({headless: true});
  try {
    await askCheck(browser);
    await mcpCheck(browser);
    console.log(engine, 'Quark scope picker, read-only files, directory navigation, MCP add/remove and saved IDs passed');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
