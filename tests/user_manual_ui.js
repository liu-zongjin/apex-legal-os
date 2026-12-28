// Isolated workspace, real navigation and destination controls, no local database or external services.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium, webkit } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(__dirname, '../frontend');
const origin = 'http://127.0.0.1:18089';
const web = process.argv.includes('--webkit');
const screens = new Set(['/workbuddy-manager', '/user-manual', '/case-manager', '/case-workflows', '/interest-calculator',
  '/legal-knowledge', '/knowledge-expand', '/mcp-manager']);
const fixtures = {
  '/api/articles': { articles: [{ id: 1, title: '示例文章', domains: [], tags: [] }], total: 1 },
  '/api/stats': { total: 1, note_count: 0 }, '/api/notes/all': { notes: [] },
  '/api/domains': [], '/api/authors': [], '/api/tag-categories': [],
  '/api/pwa/session-status': { server_reachable: true, authenticated: true },
  '/api/phone-sync/status': { enabled: false, running: false, addresses: ['192.168.1.8'],
    ip: '', url: '', fingerprint: '', devices: [], pairing: null, error: '' },
  '/api/case-manager/dashboard': { counts: {} },
  '/api/case-manager/offline-snapshot': { dashboard: {counts:{}}, cases: { active: [], archived: [] }, todos: [], hearings: [], preservations: [], appeals: [], events: [] },
  '/api/case-manager/court-online/status': { accounts: [], record_count: 0 },
  '/api/ai-ask/presets': { presets: [] },
  '/api/mcp-servers': { servers: ['qq_mail', 'qq_exmail', 'netease_exmail'].map(id => ({
    id, name: id, caption: id, tools: [], protocol_label: 'IMAP', url_label: '邮箱地址', color: '#333',
  })) },
};
async function serve(route, pairedPhone = false) {
  const url = new URL(route.request().url());
  // WebKit sends local playback requests through the same interception handler.
  if (url.protocol === 'blob:' && url.origin === origin) return route.continue();
  if (url.origin !== origin) return route.abort();
  const name = url.pathname;
  if (name.startsWith('/api/')) return route.fulfill({ json: fixtures[name] || { items: [], total: 0, counts: {}, events: [] } });
  const relative = name === '/' ? 'index.html' : name === '/user-manual.md' ? 'user-manual.md'
    : screens.has(name) ? name.slice(1) + '.html' : name.startsWith('/static/') ? name.slice(8) : '';
  const file = path.resolve(root, relative);
  // Match the local desktop's settings registration in backend.phone_sync.render_page.
  if (name === '/') {
    const html = fs.readFileSync(file, 'utf8');
    const body = pairedPhone ? html.replace('<html lang="zh-CN">', '<html lang="zh-CN" data-phone-sync="lan">')
      : html.replace('<script defer src="/static/settings-accordion.js',
      '<link rel="stylesheet" href="/static/phone-sync-settings.css">' +
      '<script defer src="/static/phone-sync-settings.js"></script>$&');
    return route.fulfill({ contentType: 'text/html', body });
  }
  if (relative && file.startsWith(root + path.sep) && fs.existsSync(file) && fs.statSync(file).isFile()) return route.fulfill({ path: file });
  if (route.request().resourceType() === 'document') return route.fulfill({ contentType: 'text/html', body: '<main></main>' });
  return route.fulfill({ status: 404 });
}

async function checkFirstVisit(browser, mode) {
  const paired = mode === 'paired' || mode === 'nativeInstall';
  const page = await browser.newPage({
    viewport: paired ? {width: 1060, height: 700} : {width: 390, height: 844},
    ...(mode === 'phone' ? {userAgent: 'Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1'} : {}),
    reducedMotion: 'reduce',
  });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.setDefaultTimeout(7500);
  await page.route('**/*', route => serve(route, paired));
  await page.addInitScript(mode => {
    delete Navigator.prototype.serviceWorker;
    Object.defineProperty(navigator, 'install', { value: mode === 'nativeInstall' ? async () => {
      window.installCalls = (window.installCalls || 0) + 1;
      if (window.installCalls === 1) throw new DOMException('Cancelled', 'AbortError');
    } : undefined });
    if (mode === 'standalone') Object.defineProperty(navigator, 'standalone', {value: true});
  }, mode);
  await page.goto(origin + (paired ? '/?manual=guide' : '/'));
  await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
  if (mode === 'narrowDesktop') {
    assert.equal(await page.locator('#mobile-install-banner, #mobile-install-settings').count(), 0);
    await page.locator('#stella-welcome').waitFor();
    assert(await page.evaluate(() => typeof StellaWelcome.openSmsSetup === 'function'));
  } else {
    // Cover both the 800 ms first-visit timer and a saved link to the desktop demo.
    await page.waitForTimeout(1000);
    const banner = page.locator('#mobile-install-banner');
    const sheet = page.locator('#mobile-install-sheet');
    const shortcut = page.locator('#mobile-install-settings');
    if (mode === 'nativeInstall') {
      assert.equal(await page.evaluate(() => window.installCalls), undefined);
      assert.equal(await banner.locator('b').innerText(), '安装');
      await banner.locator('.mi-action').click();
      assert.equal(await page.evaluate(() => window.installCalls), 1);
      assert.equal(await sheet.count(), 0);
      await banner.locator('.mi-action').click();
      await banner.waitFor({state:'detached'});
      assert.equal(await page.evaluate(() => window.installCalls), 2);
      assert.deepEqual(errors, []);
      return page.close();
    } else if (mode === 'standalone') {
      assert.equal(await banner.count() + await shortcut.count(), 0);
    } else {
      await banner.locator('.mi-action').click();
      await sheet.waitFor();
      assert.match(await sheet.innerText(), mode === 'phone' ? /分享[\s\S]*作为网页 App 打开/ : /安装应用/);
      await sheet.getByRole('button', { name:'知道了' }).click();
      await banner.waitFor({state:'detached'});
      await page.reload();
      await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
      assert.equal(await banner.count(), 0);
    }
    await page.evaluate(() => { StellaWelcome.open(); openSettingsModal(); });
    assert.equal(await page.locator('#stella-welcome').count(), 0, mode);
    assert.equal(await page.getByRole('button', {name: '新手引导', exact: true}).count(), 0, mode);
    assert(await page.evaluate(() => !StellaWelcome.openSmsSetup && !localStorage.getItem('stella.welcome.dismissed.v1')));
    if (mode === 'phone') {
      await shortcut.click();
      await sheet.getByRole('button', { name:'知道了' }).click();
    } else if (mode === 'paired') {
      await page.evaluate(() => {
        const event = new Event('beforeinstallprompt', {cancelable: true});
        event.prompt = () => { window.prompts = (window.prompts || 0) + 1; };
        event.userChoice = Promise.resolve({outcome:'accepted'});
        window.dispatchEvent(event);
      });
      assert.equal(await page.evaluate(() => window.prompts), undefined);
      await shortcut.click();
      assert.equal(await page.evaluate(() => window.prompts), 1);
      assert.equal(await shortcut.count(), 1);
      await page.evaluate(() => window.dispatchEvent(new Event('appinstalled')));
      await shortcut.waitFor({state:'detached'});
    }
    await page.getByRole('button', {name: '使用说明书', exact: true}).click();
    const manual = page.frameLocator('.user-manual-frame');
    await manual.locator('[data-manual="home"]').first().waitFor();
    assert.doesNotMatch(await manual.locator('#doc-content').innerText(), /新手引导|desktop-guide/);
    assert.equal(await manual.locator('[data-manual="guide"]').count(), 0, mode);
  }
  assert.deepEqual(errors, [], mode);
  await page.close();
}

async function checkWelcome(page) {
  const key = 'stella.welcome.dismissed.v1';
  const openGuide = page.getByRole('button', { name: '新手引导', exact: true });
  const guide = page.locator('#stella-welcome');
  const activeTopic = guide.locator('.welcome-topic[aria-current]');
  const title = guide.locator('.welcome-step-title');
  const video = guide.locator('.welcome-stage video');
  const play = guide.locator('.welcome-play');
  const expanded = guide.locator('.welcome-dialog.expanded');
  const ready = async (previous = '') => {
    // Switching topics may leave the previous clip visible until the next fetch resolves.
    await page.waitForFunction(previous => {
      const v = document.querySelector('#stella-welcome .welcome-stage video');
      return v?.currentSrc.startsWith('blob:') && v.currentSrc !== previous && v.videoWidth && v.duration > 0;
    }, previous);
    return video.evaluate(v => v.currentSrc);
  };
  const playing = (after = 0) => page.waitForFunction(after => {
    const v = document.querySelector('#stella-welcome .welcome-stage video');
    return v && !v.paused && v.currentTime > after;
  }, after);
  await page.evaluate(key => { localStorage.removeItem(key); openSettingsModal(); }, key);
  await openGuide.click();
  const model = await ready();
  assert.equal(await activeTopic.getAttribute('data-topic'), 'model');
  assert.equal(await guide.locator('#welcome-title').innerText(), '接入 AI 模型');
  assert(await video.evaluate(v => v.muted && v.paused && v.playbackRate === 1));
  await guide.locator('.welcome-next').click();
  assert.equal(await activeTopic.getAttribute('data-topic'), 'workbuddy');
  const diagram = guide.locator('.wb-connector-map');
  await diagram.getByText('stella-local', {exact:true}).waitFor();
  assert(await video.isHidden() && await play.isHidden());
  assert(await video.evaluate(v => v.paused && !v.hasAttribute('src')));
  assert.match(await diagram.innerText(), /自定义连接器/);
  const service = diagram.getByRole('img', {name:/stella-local.*开关/});
  await service.evaluate(img => img.decode());
  assert.match(await title.innerText(), /stella-local/);
  const desktop = page.viewportSize();
  for (const width of [1440,390]) {
    await page.setViewportSize({width,height:780});
    if (width === 390) await page.evaluate(() => { state.darkMode = true; applyTheme(); });
    assert(await guide.locator('.welcome-main').evaluate(e => e.scrollWidth <= e.clientWidth + 1));
    assert(await diagram.evaluate(e => e.scrollWidth <= e.clientWidth + 1));
    assert(await service.isVisible(), 'the actual Stella service row is visible at ' + width);
    if (process.env.STELLA_MANUAL_QA_OUTPUT) await page.screenshot({path:path.join(process.env.STELLA_MANUAL_QA_OUTPUT, 'connector-' + width + '.png')});
  }
  await page.evaluate(() => { state.darkMode = false; applyTheme(); });
  await page.setViewportSize(desktop);
  await guide.locator('.welcome-visit').click();
  const task = page.frameLocator('iframe.workbuddy-frame');
  await task.locator('#workbuddy-connect').waitFor();
  assert(await task.locator('.apex-settings-return').isHidden());
  await page.evaluate(() => closeTab(tabState.activeTabId));
  await title.filter({hasText:'stella-local'}).waitFor();
  assert(await page.locator('#settings-modal-overlay').isHidden());
  await guide.locator('.welcome-next').click();
  const folder = await ready(model);
  assert(await diagram.isHidden() && await play.isVisible());
  assert.equal(await activeTopic.getAttribute('data-topic'), 'folder');
  await guide.locator('.welcome-topic[data-topic="book"]').click();
  const book = await ready(folder);
  assert.equal(await title.innerText(), '打开添加知识');
  await guide.locator('.welcome-forward').click();
  await title.filter({hasText: '选择文件'}).waitFor();
  await page.keyboard.press('ArrowRight');
  await title.filter({hasText: '核对文件名'}).waitFor();
  await guide.locator('.welcome-back').click();
  await title.filter({hasText: '选择文件'}).waitFor();
  assert(await video.evaluate(v => v.paused && v.currentTime > 0));
  await guide.locator('.welcome-expand').click();
  await expanded.waitFor();
  await page.keyboard.press('Escape');
  await expanded.waitFor({ state: 'hidden' });
  await guide.locator('.welcome-visit').click();
  await page.locator('#submit-modal.open').waitFor();
  assert(await guide.isHidden());
  await page.getByRole('button', { name: '关闭添加知识', exact: true }).click();
  await title.waitFor();
  assert.equal(await title.innerText(), '选择文件');
  const viewport = page.viewportSize();
  await page.setViewportSize({width:390, height:780});
  await guide.locator('.welcome-picker').click();
  await guide.locator('.welcome-topic[data-topic="grid"]').click();
  await ready(book);
  assert(await guide.locator('.welcome-nav').isHidden());
  await play.click();
  await playing();
  await play.click();
  assert(await video.evaluate(v => v.paused));
  const seek = guide.locator('.welcome-seek');
  await seek.scrollIntoViewIfNeeded();
  const box = await seek.boundingBox();
  await page.mouse.move(box.x + 6, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * .7, box.y + box.height / 2, {steps: 8});
  await page.mouse.up();
  await page.waitForFunction(() => {
    const v = document.querySelector('#stella-welcome .welcome-stage video');
    return !v.seeking && v.currentTime > v.duration * .55 && v.currentTime < v.duration * .85;
  });
  await page.setViewportSize(viewport);
  await guide.locator('#welcome-dismiss').check();
  await guide.locator('.welcome-close').click();
  await guide.waitFor({ state: 'hidden' });
  assert.equal(await page.evaluate(key => localStorage.getItem(key), key), '1');
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.evaluate(() => openSettingsModal());
  await openGuide.click();
  assert(await guide.locator('#welcome-dismiss').isChecked());
  await ready();
  await playing();
  const rate = guide.locator('select.welcome-rate');
  assert.equal(await rate.inputValue(), '1');
  await rate.selectOption('1.5');
  await playing(await video.evaluate(v => v.currentTime));
  assert(await video.evaluate(v => v.muted && v.playbackRate === 1.5));
  await guide.locator('.welcome-close').click();
  await page.emulateMedia({ reducedMotion: 'reduce' });
}

async function check(page) {
  const errors = [];
  page.on('pageerror', error => errors.push(error.stack || error.message));
  page.on('console', msg => { if (msg.text().includes('说明书跳转失败')) errors.push(msg.text()); });
  await page.goto(origin + '/?native-shell=1');
  await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
  await checkWelcome(page);
  await page.evaluate(() => openSettingsModal());
  await page.getByRole('button', { name: '使用说明书', exact: true }).click();
  const manual = page.frameLocator('.user-manual-frame');
  const active = page.locator('.tab-page.active');
  const child = active.frameLocator('iframe.tab-iframe');
  const link = id => manual.locator('a[data-manual="' + id + '"]').first();
  await link('guide').waitFor();
  const doc = manual.locator('#doc-content');
  const text = await doc.innerText();
  assert.match(text, /新手引导/);
  assert.doesNotMatch(text, /desktop-guide/);
  assert.match(text, /材料分析/);
  assert.doesNotMatch(text, /⇧⌘M|APEX|六小时最多发送一次|\]\(/);
  assert.match(text, /Alt \+ 5\s+案件首页速查/);
  const defaults = await page.evaluate(() => Object.keys(DEFAULT_SHORTCUT_BINDINGS).sort());
  assert.deepEqual(await doc.locator('tbody tr td:first-child').evaluateAll(els => els.map(el => el.textContent.slice(-1).toLowerCase()).sort()), defaults);
  assert(await doc.locator('a[target="_blank"][rel~="noopener"]').count() >= 2);
  const targets = await doc.locator('a[data-manual]').evaluateAll(els => Array.from(new Set(els.map(el => el.dataset.manual))).sort());
  const shot = async name => {
    if (process.env.STELLA_MANUAL_QA_OUTPUT) await page.screenshot({ path: path.join(process.env.STELLA_MANUAL_QA_OUTPUT, name + '.png') });
  };
  await shot('desktop');
  const panels = {
    add_knowledge: '#submit-modal.open', guide: '#stella-welcome', pages: '#open-pages-overview.open',
    recent_workspace: '#recent-workspace-modal.open', trash: '#article-trash-overlay:not([hidden])',
    settings: '#settings-modal-overlay.open', tools: '#tools-popup.show', reminders: '#reminder-popup.is-open',
    search: '#search-input:focus', home: '#tab-page-main.active', all_knowledge: '#tab-page-main.active',
    laws: '#tab-page-main.active #law-search-guide:not([hidden])',
  };
  const tabTypes = {
    'ai-api': 'ai_api_manager', 'search-api': 'search_api_manager', skills: 'skill_manager', ocr: 'ocr_settings',
    'case-stats': 'case_stats', mcp: 'mcp_manager', workbuddy: 'workbuddy_manager', notes: 'my_notes',
    center: 'legal_knowledge', explore: 'knowledge_expand', interest: 'interest_calc', qq_mail: 'email',
    court_online_service: 'court_online', fada: 'fada_wang', ask_results: 'ai_ask', rep_identity: 'rep_identity_cert',
  };
  const caseViews = {
    new: '#drawer.detail-mode.show', series: '#seriesCreateButton', clients: '#clientManager.show',
    opponents: '#opponentManager.show', 'sms-settings': '#drawer.show',
  };
  const flowIds = { tasks: 'agent', evidence: 'book' };
  async function verify(key) {
    const [group, name] = key.split('.');
    let selector = panels[key], nested;
    if (group === 'group') selector = '.settings-nav-item.active[data-settings-section="' + name + '"]';
    if (group === 'setting') selector = (name === 'home-workbench' ? '#settings-home-workbench' : '#settings-section-' + name) + '.active.settings-accordion-open .settings-section-head';
    if (group === 'add') selector = name === 'check' ? '#national-law-check:not([hidden])' : '#panel-' + name + '.active';
    if (group === 'directory') selector = ['suggestions','history'].includes(name) ?
      '#domain-tab-' + name + '[aria-selected=true]' : '[data-manager-tab="' + name + '"][aria-selected=true]';
    if (group === 'ai') selector = name === 'ask' ? '#ask-panel.open' : name === 'history' ? '#ask-panel.history-open' : '#ask-' + name + '-menu:not([hidden])';
    if (group === 'case') nested = caseViews[name] || '.tab.active[data-tab="' + name + '"]';
    if (key === 'case_manager') nested = '#tabs [data-tab="home"].active';
    if (group === 'court') nested = '#courtKindTabs .tab.active[data-kind="' + name + '"]';
    if (key === 'court-settings') nested = '#courtSettingsModal #coAccount';
    if (group === 'flow') nested = '#' + (flowIds[name] || name) + 'Mode[aria-pressed=true]';
    if (group === 'calc') nested = '#' + (name === 'risk' ? 'risk-fee' : name) + '-tool-tab[aria-selected=true]';
    if (group === 'center' && name) nested = '#page-' + name + '.active';
    if (group === 'explore' && name) nested = '[data-explore-tab="' + name + '"][aria-current=page]';
    if (group === 'mail') nested = '#drawerBackdrop.open #mailConfigPanel[aria-labelledby="mail-tab-' + name + '"]';
    const destination = nested ? child.locator(nested) : page.locator(selector || '.tab-page.active[data-tab-type="' + (tabTypes[key] || key) + '"]');
    await destination.first().waitFor({ state: 'visible', timeout: 4000 });
    if (key === 'group.phone-sync') await page.locator('#phone-sync-switch:enabled').waitFor();
    if (group === 'setting') {
      assert(await destination.evaluate(head => {
        const r = head.getBoundingClientRect(), bounds = head.closest('.settings-modal-body').getBoundingClientRect();
        return r.bottom <= bounds.bottom + 2 && r.top >= bounds.top - 2;
      }), key + ' must scroll into view');
    }
  }
  for (const key of targets) {
    try {
      await link(key).click({ timeout: 4000 });
      await verify(key);
      if (key === 'mail.qq_mail') {
        await child.locator('#apiUrl').fill('draft@example.invalid');
        await child.locator('[data-mail="qq_exmail"]').click();
        await verify('mail.qq_exmail');
        await page.evaluate(() => openUserManualFromSettings());
        await link(key).click();
        await verify(key);
        assert.equal(await child.locator('#apiUrl').inputValue(), 'draft@example.invalid');
      }
      await page.evaluate(() => {
        closeSettingsModal(); closeSubmitModal(); closeDomainClassificationModal(); closeRecentWorkspace();
        closeArticleTrash(); closeOpenPagesOverview(); closeToolsMenu(); closeHomeReminderPopup();
        document.querySelector('.welcome-close')?.click();
        openUserManualFromSettings();
      });
      assert.equal(await page.locator('.user-manual-frame').count(), 1);
    } catch (error) {
      console.error('Manual target:', key, errors);
      await shot('failure');
      throw error;
    }
  }
  await page.setViewportSize({ width: 390, height: 780 });
  await manual.locator('#toc-toggle-btn[aria-expanded=false]').waitFor();
  await manual.locator('#toc-toggle-btn').click();
  await manual.locator('#toc-body').getByText('默认快捷键', {exact:true}).click();
  await manual.locator('#toc-toggle-btn[aria-expanded=false]').waitFor();
  assert(await doc.evaluate(el => el.ownerDocument.documentElement.scrollWidth <= el.ownerDocument.documentElement.clientWidth));
  await page.evaluate(() => document.querySelector('.user-manual-frame').contentWindow.postMessage({type:'theme',dark:true},location.origin));
  await manual.locator('html.dark-mode').waitFor();
  await shot('narrow');
  const keyboardLink = manual.locator('table a[data-manual="notes"]');
  await keyboardLink.focus();
  const position = await doc.evaluate(el => el.ownerDocument.scrollingElement.scrollTop);
  await keyboardLink.press('Enter');
  await verify('notes');
  await page.evaluate(() => openUserManualFromSettings());
  assert.equal(await doc.evaluate(el => el.ownerDocument.scrollingElement.scrollTop), position);
  await page.goto(origin + '/user-manual');
  await page.locator('a[data-manual="setting.case-folder-names"]').first().click();
  await verify('setting.case-folder-names');
  assert.equal(page.url(), origin + '/');
  assert.deepEqual(errors, []);
  console.log((web ? 'WebKit' : 'Chromium') + ': ' + targets.length + ' manual destinations, narrow TOC, keyboard, standalone navigation passed');
}

(async () => {
  const executablePath = web ? process.env.STELLA_TEST_WEBKIT_PATH : process.env.STELLA_CHROME_EXECUTABLE;
  if (!web && executablePath) assert.match(path.basename(fs.realpathSync(executablePath)), /^chrome-headless-shell(?:\.exe)?$/);
  const browser = await (web ? webkit : chromium).launch({ headless: true, executablePath });
  try {
    for (const mode of ['paired', 'phone', 'nativeInstall', 'standalone', 'narrowDesktop']) await checkFirstVisit(browser, mode);
    const context = await browser.newContext({ viewport: {width:1440, height:900}, reducedMotion: 'reduce' });
    await context.route('**/*', route => serve(route));
    await context.addInitScript(() => {
      // Playwright's serviceWorkers: 'block' reads navigator.serviceWorker in sandboxed previews.
      // Only remove the API for this isolated fixture, without accessing the sandboxed getter.
      delete Navigator.prototype.serviceWorker;
      if (window === top) localStorage.setItem('stella.welcome.dismissed.v1', '1');
    });
    const page = await context.newPage();
    page.setDefaultTimeout(7500);
    await check(page);
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
