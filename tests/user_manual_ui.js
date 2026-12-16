// Isolated workspace, real navigation and destination controls, no local database or external services.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium, webkit } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(__dirname, '../frontend');
const origin = 'http://127.0.0.1:18089';
const web = process.argv.includes('--webkit');
const screens = new Set(['/user-manual', '/case-manager', '/case-workflows', '/interest-calculator',
  '/legal-knowledge', '/knowledge-expand', '/mcp-manager']);
const fixtures = {
  '/api/articles': { articles: [{ id: 1, title: '示例文章', domains: [], tags: [] }], total: 1 },
  '/api/stats': { total: 1, note_count: 0 }, '/api/notes/all': { notes: [] },
  '/api/domains': [], '/api/authors': [], '/api/tag-categories': [],
  '/api/pwa/session-status': { server_reachable: true, authenticated: true },
  '/api/case-manager/dashboard': { counts: {} },
  '/api/case-manager/offline-snapshot': { dashboard: {counts:{}}, cases: { active: [], archived: [] }, todos: [], hearings: [], preservations: [], appeals: [], events: [] },
  '/api/case-manager/court-online/status': { accounts: [], record_count: 0 },
  '/api/ai-ask/presets': { presets: [] },
  '/api/mcp-servers': { servers: ['qq_mail', 'qq_exmail', 'netease_exmail'].map(id => ({
    id, name: id, caption: id, tools: [], protocol_label: 'IMAP', url_label: '邮箱地址', color: '#333',
  })) },
};
async function serve(route) {
  const url = new URL(route.request().url());
  if (url.origin !== origin) return route.abort();
  const name = url.pathname;
  if (name.startsWith('/api/')) return route.fulfill({ json: fixtures[name] || { items: [], total: 0, counts: {}, events: [] } });
  const relative = name === '/' ? 'index.html' : name === '/user-manual.md' ? 'user-manual.md'
    : screens.has(name) ? name.slice(1) + '.html' : name.startsWith('/static/') ? name.slice(8) : '';
  const file = path.resolve(root, relative);
  if (relative && file.startsWith(root + path.sep) && fs.existsSync(file) && fs.statSync(file).isFile()) return route.fulfill({ path: file });
  if (route.request().resourceType() === 'document') return route.fulfill({ contentType: 'text/html', body: '<main></main>' });
  return route.fulfill({ status: 404 });
}

async function check(page) {
  const errors = [];
  page.on('pageerror', error => errors.push(error.stack || error.message));
  page.on('console', msg => { if (msg.text().includes('说明书跳转失败')) errors.push(msg.text()); });
  await page.goto(origin + '/?native-shell=1');
  await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
  await page.evaluate(() => openSettingsModal());
  await page.getByRole('button', { name: '使用说明书', exact: true }).click();
  const manual = page.frameLocator('.user-manual-frame');
  const active = page.locator('.tab-page.active');
  const child = active.frameLocator('iframe.tab-iframe');
  const link = id => manual.locator('a[data-manual="' + id + '"]').first();
  await link('guide').waitFor();
  const doc = manual.locator('#doc-content');
  const text = await doc.innerText();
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
    const context = await browser.newContext({ viewport: {width:1440, height:900}, reducedMotion: 'reduce' });
    await context.route('**/*', serve);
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
