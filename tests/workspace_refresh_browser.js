const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium, webkit } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '..', 'frontend');
const origin = 'http://workspace-refresh.test';
const caseContext = { type: 'case_database' };
const article = {
  id: 42, title: '合同审查要点', author: '示例作者', domains: ['合同法'],
  content: '<p>合同审查应先确认签约主体、履行期限与违约责任。</p><p>逐条核对付款节点、通知方式及争议解决条款。</p>',
  summary: '一份用于预览文章阅读界面的示例知识。', created_at: '2026-11-22T09:00:00+08:00', notes: [],
};
const readingNote = {
  id: 7, source_type: 'article', article_id: article.id, article_title: article.title,
  content: '确认通知地址', selected_text: '逐条核对付款节点', created_at: article.created_at,
};
const sampleCase = {
  id: 901, title: '匿名示例案件', case_kind: 'ordinary', source_status: 'active', current_stage: '一审',
  updated_at: '2026-11-17T16:01:00+08:00', hearing_count: 1, pinned: true,
};
const courtApi = '/api/case-manager/court-online';
const delivery = {
  id: 101, kind: 'delivery', unread: true, title: '示例电子送达通知书',
  published_at: '2026-11-20T15:21:00+08:00', court_name: '示例人民法院',
  attachments: [{ id: 1, filename: '示例通知书.pdf' }],
};
const rail = (page, id) => page.locator('[data-work-action="' + id + '"]');
const expectRailWidth = page => page.waitForFunction(() => {
  if (document.querySelector('#sidebar[data-sidebar-motion]')) return false;
  const sidebar = document.querySelector('#sidebar').getBoundingClientRect();
  const content = document.querySelector('#tab-content-area').getBoundingClientRect();
  return Math.abs(sidebar.width - 60) < 1 && Math.abs(content.left - sidebar.right) < 1;
});
const makeConversation = (history_key, askContext) => ({
  history_key,
  version: 1,
  records: [{ id: history_key, role: 'user', content: '匿名测试问题', askContext, ts: Date.now() }],
});
const history = [
  makeConversation('ask_history_global__chat_fixture', null),
  makeConversation('ask_history_case_database__chat_fixture', caseContext),
];

async function serve(route) {
  const url = new URL(route.request().url());
  if (url.origin !== origin) return route.abort();
  const name = url.pathname;
  if (name.startsWith('/api/')) {
    let json = { items: [], total: 0 };
    if (name === '/api/ai-ask/history') json = { conversations: history };
    if (name === '/api/ai-ask-models') json = { groups: [], default_model: '' };
    if (name === '/api/articles') json.articles = [article];
    if (name === '/api/articles/42') json = article;
    if (name === '/api/notes/42') json = [readingNote];
    if (name === '/api/notes/all') json = { notes: [readingNote] };
    if (name === '/api/domains') json = [{ id: 1, domain: '合同法', count: 1, children: [] }];
    if (name === '/api/authors') json = [{ author: '示例作者', count: 1 }];
    if (name === '/api/tag-categories') json = [{ id: 2, name: '示例库', count: 1, tags: [] }];
    if (name === '/api/case-workflows/cases/901') json = sampleCase;
    if (name === '/api/case-manager/cases') {
      json = url.searchParams.get('case_id') === '901' ? sampleCase : { items: [sampleCase], total: 1 };
    }
    if (name === '/api/case-manager/offline-snapshot') {
      json = { cases: { active: [sampleCase], archived: [] }, todos: [], hearings: [], preservations: [], appeals: [] };
    }
    if (name === courtApi + '/status') {
      json = { record_count: 259, todo_count: 29, message_count: 160, delivery_count: 70, case_count: 168,
        layy_count: 37, hearing_count: 83, credentials_configured: true };
    }
    if (name === courtApi + '/records') json = { items: [delivery], total: 70 };
    if (name === courtApi + '/readings') json = { items: [], total: 3 };
    if (name === '/api/server-status') json = { status: 'running' };
    if (name === '/api/personal-center/security/status') json = { protected: true, password_set: true };
    if (name.endsWith('/session-status')) json = { server_reachable: true, authenticated: true };
    return route.fulfill({ json });
  }
  const pages = new Set(['/case-workflows', '/case-manager', '/skill-manager', '/qq-mail', '/invoice-center', '/personal-center',
    '/power-attorney-generator', '/suohan-generator', '/document-bundle-generator']);
  const relative = name === '/' ? 'index.html' : pages.has(name) ? name.slice(1) + '.html' :
    name.startsWith('/static/') ? name.slice('/static/'.length) : '';
  const file = path.resolve(root, relative);
  if (!relative || !file.startsWith(root + path.sep) || !fs.existsSync(file)) return route.fulfill({ status: 404 });
  return route.fulfill({ path: file });
}

async function checkCourtAccounts(page) {
  const saved = ['fixture-primary'];
  let active = saved[0], loggedIn = true;
  const status = () => ({
    account: active, active_account_id: active, session_active: loggedIn, credentials_configured: true,
    accounts: saved.map(id => ({ id, label: id, active: id === active, credentials_configured: true })),
  });
  await page.route('**/court-online/status', route => route.fulfill({ json: status() }));
  await page.route('**/court-online/settings', route => {
    const body = route.request().postDataJSON();
    assert.equal(body.expected_account_id, active);
    assert.equal(body.add_account, true);
    assert.equal(body.account, 'fixture-new');
    saved.push(active = body.account);
    loggedIn = false;
    return route.fulfill({ json: status() });
  });
  await page.route('**/court-online/accounts/switch', route => {
    active = route.request().postDataJSON().account_id;
    return route.fulfill({ json: status() });
  });
  await page.goto(origin + '/case-manager?mode=court-online&tab=courtOnline');
  const settings = page.locator('.court-tools [aria-label="设置"]');
  await settings.waitFor();
  assert.equal(await page.locator('#courtStatusBtnText').textContent(), '已登录');
  loggedIn = false;
  await page.locator('#courtStatusBtn').click();
  await page.locator('#courtStatusBtnText:text-is("未登录")').waitFor();
  await page.locator('#courtSwitchAccountBtn').click();
  await page.locator('#courtAccountPicker .court-add-account').click();
  await page.locator('#coAccount:focus').waitFor();
  await page.locator('#coAddAccount').click();
  assert.equal(await page.locator('#coAccount').inputValue(), saved[0]);
  assert.equal(await page.locator('#coAccount').isEditable(), false);
  await page.locator('#coAddAccount').click();
  assert.equal(await page.locator('#coAccount').inputValue(), '');
  assert.equal(await page.locator('#coClearAccount').isVisible(), false);
  await page.locator('#coAccount').fill(saved[0]);
  await page.locator('#coPassword').fill('test-only');
  await page.locator('#coSaveSettings').click();
  assert.match(await page.locator('#coAccountHint').textContent(), /已保存/);
  await page.locator('#coAccount').fill('fixture-new');
  // Hold a search from the original account until the new account has loaded.
  let releaseOptions;
  const pending = new Promise(resolve => { releaseOptions = resolve; });
  await page.route('**/court-online/search-options', async route => {
    const owner = active;
    if (owner === saved[0]) await pending;
    await route.fulfill({ json: { case_no: [owner], court: [], party: [] } });
  });
  const requested = page.waitForRequest('**/court-online/search-options');
  const previousSearch = page.evaluate(() => courtLoadAdvOptions());
  await requested;
  await page.locator('#coSaveSettings').click();
  await page.locator('#courtSettingsModal').waitFor({state:'detached'});
  await settings.click();
  releaseOptions();
  await previousSearch;
  assert.deepEqual(await page.evaluate(async () => (await courtLoadAdvOptions()).case_no), ['fixture-new']);
  assert.equal(await page.locator('#coAccount').inputValue(), 'fixture-new');
  assert.match(await page.locator('#coAccountTitle').textContent(), /2 个账号/);
  assert.equal(await page.locator('#courtStatusBtnText').textContent(), '未登录');
  await page.locator('#coSwitchAccount').click();
  await page.locator('#coAccounts button:not([disabled])').click();
  await page.locator('#courtSettingsModal').waitFor({state:'detached'});
  assert.equal(active, saved[0]);
  await settings.click();
  for (const width of [1470, 390]) {
    await page.setViewportSize({ width, height: 850 });
    await page.locator('#coAddAccount').waitFor();
    assert.ok(await page.locator('.court-settings-dialog').evaluate(el => el.scrollWidth <= el.clientWidth + 1));
    if (process.env.STELLA_SIDEBAR_PREVIEWS) await page.screenshot({path:path.join(process.env.STELLA_SIDEBAR_PREVIEWS, 'accounts-' + width + '.png')});
  }
}

async function checkWorkspace(page, type, id, collapsed = true) {
  await page.waitForFunction(({ type, id }) => typeof appStartupComplete !== 'undefined' && appStartupComplete &&
    tabState.tabs.some(tab => tab.id === id && tab.type === type) &&
    tabState.activeTabId === id && document.getElementById(id)?.classList.contains('active'), { type, id });
  assert.equal(await page.locator('body').evaluate(el => el.classList.contains('sidebar-collapsed')), collapsed);
  assert.equal(await page.locator('#sidebar').evaluate(el => el.classList.contains('collapsed')), collapsed);
  if (type !== 'main') await expectRailWidth(page);
}

async function checkAiPosition(page, type, id, key) {
  await checkWorkspace(page, type, id);
  await page.waitForFunction(key => getAskHistoryKey(askContext) === key
    && document.querySelector('#ask-chat-area')?.textContent.includes('匿名测试问题'), key);
  assert.equal(await page.locator('#ask-history-btn').getAttribute('aria-expanded'), 'false');
  assert.equal(await page.locator('#ask-history-tab-cases').getAttribute('aria-selected'), 'true');
}

async function checkDesktopTabBar(page) {
  const layout = await page.locator('#tab-bar').evaluate(el => {
    const borders = [getComputedStyle(el).borderBottomWidth,
      getComputedStyle(el.querySelector('.tab-bar-actions')).borderLeftWidth];
    if (document.body.classList.contains('main-tab-active')) return { borders };
    const strip = el.querySelector('#tab-bar-tabs');
    const active = strip.querySelector('.tab-item.active');
    const tab = active.getBoundingClientRect();
    const x = tab.left + tab.width / 2;
    const edge = el.getBoundingClientRect().bottom;
    return {
      borders,
      shadowRoom: strip.getBoundingClientRect().bottom - tab.bottom,
      tabClickable: active.contains(document.elementFromPoint(x, tab.top + tab.height / 2)),
      contentClickable: document.querySelector('#tab-content-area').contains(document.elementFromPoint(x, edge + 2)),
    };
  });
  assert.deepEqual(layout.borders, ['0px', '0px']);
  if (layout.shadowRoom === undefined) return;
  assert.ok(layout.shadowRoom >= 10, 'The scrolling strip must leave room for the selection shadow');
  assert.ok(layout.tabClickable && layout.contentClickable, 'The shadow must not intercept tab or workspace clicks');
}

async function expectDirectTab(page, id) {
  assert.equal(await page.locator('#open-pages-overview.open').count(), 0, 'a single page needs no overview');
  assert.equal(await page.locator('#tab-bar-tabs .menu-open').count(), 0);
  assert.equal(await page.locator('.tab-page.active').getAttribute('id'), id);
}

async function expectGroupOverview(page, label, ids) {
  const overview = page.locator('#open-pages-overview.open');
  await overview.waitFor();
  assert.equal(await overview.locator('#open-pages-overview-title').innerText(), label);
  assert.equal(await overview.locator('[data-overview-category]:visible').count(), 0);
  assert.equal(await page.locator('#tab-bar-tabs .menu-open').count(), 0);
  const cards = await overview.locator('[data-overview-tab-id]').evaluateAll(nodes => nodes.map(n => n.dataset.overviewTabId));
  assert.deepEqual(cards.sort(), [...ids].sort());
}

async function checkTabGroupOverviews(page) {
  await page.goto(origin + '/?native-shell=1');
  await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
  const entry = page.locator('#tab-bar-tabs .tab-case-home-entry');
  assert.equal((await entry.innerText()).trim(), '案件管理系统');
  const offsetInStrip = el => el.getBoundingClientRect().left - el.parentElement.getBoundingClientRect().left;
  const entryOffset = await entry.evaluate(offsetInStrip);
  const toolsAnchor = await page.locator('#tools-anchor').boundingBox();
  const notesId = await page.evaluate(() => {
    openMyNotesTab();
    const id = tabState.activeTabId;
    goToMainView();
    return id;
  });
  const notesGroup = page.locator('#tab-bar-tabs .knowledge-center-tab-group');
  assert.equal(await notesGroup.evaluate(offsetInStrip), entryOffset, 'empty strip entry aligns with the first tab');
  assert.deepEqual(await page.locator('#tools-anchor').boundingBox(), toolsAnchor);
  await notesGroup.click();
  await expectDirectTab(page, notesId);
  await page.evaluate(id => closeTab(id), notesId);
  const [articleId, invoiceId, documentId] = await page.evaluate(() => {
    openArticleInTab(42, '合同审查要点');
    const articleId = tabState.activeTabId;
    openInvoiceCenterTab();
    const invoiceId = tabState.activeTabId;
    openPowerAttorneyTab();
    return [articleId, invoiceId, tabState.activeTabId];
  });
  assert.equal(await entry.isVisible(), false);
  const articles = page.locator('#tab-bar-tabs .article-tab-group');
  const tools = page.locator('#tab-bar-tabs .tools-tab-group');
  const overview = page.locator('#open-pages-overview.open');
  await articles.locator('.article-tab-chevron').click();
  const menu = page.locator('#article-tab-floating-menu.open');
  await menu.waitFor();
  const toolsBox = await tools.boundingBox();
  const panelTop = await menu.evaluate(m =>
    m.querySelector('.article-tab-menu-header').getBoundingClientRect().top - parseFloat(getComputedStyle(m).paddingTop));
  assert.ok(panelTop >= toolsBox.y + toolsBox.height + 8, 'leave space below the neighboring selected tab');
  const tab = await articles.boundingBox();
  await page.mouse.move(tab.x + tab.width / 2, tab.y + tab.height + 4);
  assert.equal(await articles.getAttribute('aria-expanded'), 'true', 'crossing the gap must keep the list open');
  await menu.locator('.article-tab-menu-header').hover();
  assert.equal(await overview.count(), 0);
  await articles.locator('.tab-title').click();
  await expectDirectTab(page, articleId);
  await tools.hover();
  await tools.press('Space');
  await expectGroupOverview(page, '效率中心', [invoiceId, documentId]);
  await page.keyboard.press('Escape');
  await page.locator('#tab-bar-tabs .tools-tab-group:focus').waitFor();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  assert.equal(await overview.count(), 0);
  assert.equal(await tools.getAttribute('aria-expanded'), 'false', 'a stationary pointer must not reopen the menu after Escape');
  await page.keyboard.press('Alt+i');
  assert.equal(await overview.locator('#open-pages-overview-title').innerText(), '总览');
  assert.equal(await overview.locator('[data-overview-category]:visible').count(), 2);
  assert.equal(await overview.locator('[aria-selected="true"]').getAttribute('data-overview-category'), 'article');
  await page.keyboard.press('Escape');

  await tools.locator('.tab-title').click();
  await expectGroupOverview(page, '效率中心', [invoiceId, documentId]);
  await overview.locator(`[data-overview-close="${documentId}"]`).click();
  await expectGroupOverview(page, '效率中心', [invoiceId]);
  await overview.locator(`[data-overview-close="${invoiceId}"]`).click();
  assert.equal(await overview.count(), 0, 'closing the last tool must not show unrelated cards');
  assert.equal(await page.evaluate(() => tabState.activeTabId), articleId);
  assert.equal(await entry.isVisible(), false);
  await articles.click();
  await expectDirectTab(page, articleId);
  await articles.locator('.article-tab-chevron').click();
  await menu.locator(`[data-close-tab="${articleId}"]`).click();
  await entry.click();
  await page.frameLocator('.tab-page.active iframe').locator('#caseHome').waitFor();
  assert.equal(await entry.isVisible(), false);
}

async function checkSharedTabBar(page) {
  await page.goto(origin + '/?native-shell=1');
  await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
  const ids = await page.evaluate(() => {
    openCaseManagerTab({ initialTab: 'home' });
    openCourtOnlineService(0, { kind: 'delivery' });
    openArticleInTab(42, '合同审查要点');
    openInvoiceCenterTab();
    openSkillManagerTab();
    return tabState.tabs.map(tab => tab.id);
  });
  await expectRailWidth(page);
  const appearance = async id => {
    await page.evaluate(id => switchTab(id), id);
    await page.waitForFunction(() => document.querySelector('#tab-bar-tabs.nav-glass-ready > .tab-item.active'));
    await checkDesktopTabBar(page);
    return page.locator('#tab-bar').evaluate(bar => {
      const strip = bar.querySelector('#tab-bar-tabs');
      const active = strip.querySelector('.tab-item.active');
      const surface = el => {
        const s = getComputedStyle(el);
        return [s.background, s.border, s.borderRadius, s.boxShadow, s.color, s.fontWeight];
      };
      const box = el => {
        const { x, y, width, height } = el.getBoundingClientRect();
        return [x, y, width, height];
      };
      return {
        bar: box(bar),
        groups: [...strip.querySelectorAll('[role="button"]')].map(group => {
          const [x, ...rest] = box(group);
          return [x + strip.scrollLeft, ...rest]; // Selecting an offscreen group scrolls it into view.
        }),
        active: surface(active),
        count: surface(active.querySelector('.article-tab-count')),
        tools: surface(bar.querySelector('.assist-island-trigger')),
        actions: box(bar.querySelector('.tab-bar-actions')),
      };
    });
  };
  for (const viewport of [{ width: 1440, height: 900 }, { width: 1024, height: 768 }]) {
    await page.setViewportSize(viewport);
    for (const theme of ['light', 'dark']) {
      await page.evaluate(theme => setThemeMode(theme), theme);
      const reference = await appearance(ids[0]);
      assert.equal(reference.bar[3], 41);
      assert.equal(reference.active[2], '18px');
      for (const id of ids.slice(1)) {
        assert.deepEqual(await appearance(id), reference, `shared tab bar at ${viewport.width} in ${theme} mode`);
      }
    }
  }

  const articleGroup = page.locator('#tab-bar-tabs .article-tab-group');
  const articleMenu = page.locator('#article-tab-floating-menu');
  await articleGroup.hover();
  await articleMenu.locator('.article-tab-menu-header').hover();
  assert.equal(await articleGroup.getAttribute('aria-expanded'), 'true');
  assert.equal(await articleMenu.evaluate(m => m.getAnimations({ subtree: true }).length), 0, 'reduced motion');
  await page.mouse.move(12, 500);
  assert.ok(await articleMenu.evaluate(m => m.inert), 'pointer exit must close immediately');
  await articleGroup.press('ArrowDown');
  await articleMenu.locator('[role="menuitem"]:focus').waitFor();
  await page.locator('#tab-bar-tabs').evaluate(strip => {
    strip.scrollLeft = strip.scrollLeft > 0 ? 0 : strip.scrollWidth;
  });
  await page.waitForFunction(() => {
    const tab = document.querySelector('#tab-bar-tabs .article-tab-group').getBoundingClientRect();
    const menu = document.querySelector('#article-tab-floating-menu.open');
    return menu && menu.getBoundingClientRect().left === tab.left;
  });
  await page.keyboard.press('Escape');
  assert.equal(await articleGroup.getAttribute('aria-expanded'), 'false');
  assert.ok(await articleGroup.evaluate(g => g === document.activeElement));

  // Sample both directions synchronously, including hit testing before the first frame.
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  const menu = page.locator('#settings-tab-floating-menu');
  const motion = await menu.evaluate(m => {
    const group = document.querySelector('#tab-bar-tabs .settings-tab-group');
    const tab = group.getBoundingClientRect();
    const visibleWidth = Math.min(tab.right, group.parentElement.getBoundingClientRect().right) - tab.left;
    const sample = () => {
      const item = m.querySelector('[role="menuitem"]');
      const box = item.getBoundingClientRect();
      const target = document.elementFromPoint(box.right - 12, box.bottom - 10);
      const animations = m.getAnimations({ subtree: true });
      const bubble = animations.find(a => a.transitionProperty === 'transform');
      const duration = bubble?.effect.getTiming().duration;
      animations.forEach(a => a.finish());
      return { duration, hit: item.contains(target), box: box.toJSON() };
    };
    showWorkspaceTabMenu('settings');
    const panel = m.getBoundingClientRect();
    const opening = sample();
    const joined = panel.top === tab.bottom && panel.left < tab.left && panel.right <= innerWidth - 8 &&
      panel.left + parseFloat(m.style.getPropertyValue('--tab-start')) === tab.left &&
      parseFloat(m.style.getPropertyValue('--tab-width')) === visibleWidth &&
      getComputedStyle(group, '::before').backgroundColor === getComputedStyle(m, '::before').backgroundColor;
    hideWorkspaceTabMenu('settings');
    return { joined, opening, closing: sample() };
  });
  assert.ok(motion.joined, 'the menu must still join the tab when shifted away from the window edge');
  assert.ok(motion.opening.duration > 0 && motion.opening.duration <= 200);
  assert.ok(motion.closing.duration > 0 && motion.closing.duration <= 120);
  assert.ok(motion.opening.hit && !motion.closing.hit);
  assert.deepEqual(motion.opening.box, motion.closing.box, 'menu targets must not move with the bubble');

  await page.setViewportSize({ width: 1280, height: 800 });
  await page.evaluate(() => openPowerAttorneyTab());
  await page.locator('#tab-bar-tabs .tools-tab-group').hover();
  const tools = page.locator('#tools-tab-floating-menu.open');
  await tools.locator('.article-tab-menu-close').first().click();
  assert.equal(await tools.locator('[role="menuitem"]').count(), 1);
  await page.mouse.move(960, 505);
  assert.equal(await tools.count(), 0, 'one move into an embedded page must release the remaining list');
  const court = page.locator('#tab-bar-tabs .court-online-tab-group');
  await court.hover();
  await page.locator('#court-online-tab-floating-menu.open').waitFor();
  await court.locator('.tab-title').click();
  await expectDirectTab(page, ids[1]);
  await page.locator('#tab-bar-tabs .tools-tab-group').press('Enter');
  await expectDirectTab(page, ids[3]); // The tools group shrank from two pages to one.
}

async function checkHomeStartup(page) {
  await page.addInitScript(() => {
    if (window !== window.top) return;
    localStorage.setItem('stella.homeWorkbench.v1', JSON.stringify({
      mode: 'case', images: {case: {type: 'bundled', name: 'current.png', tone: 'dark'}, knowledge: {type: 'none'}},
    }));
    window.addEventListener('apex:app-ready', () => {
      window.readyCards = document.querySelectorAll('#article-grid [data-article-id]').length;
    });
  });
  const backgrounds = [];
  await page.route('**/api/home-backgrounds', route => route.fulfill({json: {
    items: ['current.png', 'other.png'].map(name => ({name, version: '1'})),
  }}));
  await page.route('**/static/home-backgrounds/**', route => {
    backgrounds.push(new URL(route.request().url()).pathname.split('/').pop());
    return route.fulfill({path: path.join(root, 'stella-brand.png')});
  });
  // Hold the list, sidebar and stats separately. The latter two must not block the first screen.
  let releaseList, releaseMetadata, statsRequests = 0;
  const list = new Promise(resolve => { releaseList = resolve; });
  const metadata = new Promise(resolve => { releaseMetadata = resolve; });
  await page.route('**/api/articles?*', async route => { await list; await serve(route); });
  await page.route('**/api/domains', async route => { await metadata; await serve(route); });
  await page.route('**/api/case-stats?*', async route => {
    statsRequests++;
    await metadata;
    await route.fulfill({json: {overview: {all_count: 17}}});
  });
  const requested = Promise.all(['**/api/articles?*', '**/api/domains', '**/static/home-backgrounds/current.png*']
    .map(url => page.waitForRequest(url)));
  await page.goto(origin + '/?native-shell=1&launch=1', {waitUntil: 'domcontentloaded'});
  await requested;
  assert.equal(await page.evaluate(() => window.readyCards), undefined);
  releaseList();
  await page.waitForFunction(() => window.readyCards !== undefined);
  assert.equal(await page.evaluate(() => window.readyCards), 1);
  assert.equal(await page.locator('#home-background-gallery img').count(), 0);
  assert.deepEqual(backgrounds, ['current.png']);
  assert.equal(statsRequests, 1);
  releaseMetadata();
  await page.waitForFunction(() => document.querySelector('.home-case-overview [data-stat="all_count"]').textContent === '17');
  await page.evaluate(() => openSettingsModal('appearance'));
  await page.locator('#settings-home-workbench .settings-section-head').click();
  await page.locator('[data-home-image-target="case"]').click();
  const gallery = page.locator('#home-background-gallery');
  assert.equal(await gallery.locator('img').count(), 2);
  assert.equal(await gallery.locator('[aria-label="current"]').getAttribute('aria-pressed'), 'true');
  await gallery.locator('[aria-label="other"]').click();
  await gallery.locator('[aria-label="other"][aria-pressed="true"]').waitFor();
  await page.evaluate(() => closeSettingsModal());
  assert.match(await page.locator('.kb-home-grid').evaluate(grid => grid.style.getPropertyValue('--home-image')), /other\.png/);
}

async function checkCaseStartup(page) {
  await page.addInitScript(() => {
    if (window === window.top) localStorage.setItem('legal_kb_launch_workspace', 'case');
  });
  const calls = [];
  page.on('request', request => calls.push(new URL(request.url()).pathname));
  let release;
  const pending = new Promise(resolve => { release = resolve; });
  // Both the hidden knowledge list and a slow court feed can finish after the case list.
  for (const url of ['**/api/articles?*', '**/api/case-manager/court-online/records?*']) {
    await page.route(url, async route => { await pending; await serve(route); });
  }
  await page.goto(origin + '/?native-shell=1&launch=1');
  const frame = page.frameLocator('.tab-page.active > iframe.tab-iframe');
  await frame.locator('#caseHome .cardrow').first().waitFor();
  assert.equal(await page.evaluate(() => appStartupComplete), true);
  release();
  await page.waitForFunction(() => document.querySelector('.tab-page.active > iframe').contentWindow.__apexCaseManagerInteractive);
  for (const path of ['/api/pwa/session-status', '/api/case-manager/dashboard', '/api/case-manager/events',
    '/api/case-manager/court-online/records', '/api/case-manager/offline-snapshot']) {
    assert.equal(calls.filter(value => value === path).length, 1, path);
  }

  // A cached launch can display the last committed list before the session check returns.
  let resumeSession;
  const session = new Promise(resolve => { resumeSession = resolve; });
  await page.route('**/api/pwa/session-status?*', async route => { await session; await serve(route); });
  await page.reload();
  await frame.locator('#caseHome .cardrow').first().waitFor();
  assert.ok(await frame.locator('#caseHome').evaluate(() =>
    window.__apexStartupEvents.some(event => event.stage === 'offline-cache')));
  resumeSession();
  await frame.locator('#offlineStatus:not(.offline)').waitFor({state: 'attached'});
  await page.evaluate(() => switchTab('main'));
  await page.locator('#article-grid .article-card-list').first().waitFor();
  await page.waitForFunction(() => Number(document.querySelector('#article-grid .article-tag-row')?.dataset.measuredWidth) > 0);
}

async function checkLaunchWorkspace(page) {
  const frame = page.frameLocator('.tab-page.active > iframe.tab-iframe');
  const choose = async workspace => {
    await page.evaluate(() => openSettingsModal('appearance'));
    await page.locator('#settings-section-launch .settings-section-head').click();
    const button = page.locator(`[data-launch-workspace="${workspace}"]`);
    await button.click();
    assert.equal(await button.getAttribute('aria-pressed'), 'true');
    await page.evaluate(() => closeSettingsModal());
  };
  const launch = async query => {
    await page.goto(origin + '/?native-shell=1&' + query);
    await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
  };
  const current = () => page.evaluate(() => tabState.activeTabId);
  const caseIds = () => page.evaluate(() => tabState.tabs.filter(t => t.type === TAB_TYPES.CASE_MANAGER).map(t => t.id));
  const visibleHome = () => frame.locator('#tabs [data-tab="home"].active').waitFor();

  await launch('launch=1');
  assert.equal(await current(), 'main');
  await choose('case');
  assert.equal(await current(), 'main', 'setting the next launch must not switch pages');
  await launch('launch=2');
  await visibleHome();
  const first = await current();
  await frame.locator('#tabs [data-tab="todos"]').click();
  await page.waitForFunction(() => tabState.tabs.find(t => t.id === tabState.activeTabId).data.pageKey === 'todos');
  assert.equal(await page.locator('.tab-page.active.case-home-page').count(), 0);
  await page.reload();
  await checkWorkspace(page, 'case_manager', first);
  await frame.locator('#tabs [data-tab="todos"].active').waitFor();

  await launch('launch=3');
  await visibleHome();
  const second = await current();
  assert.notEqual(first, second, 'the task list must have its own workspace');
  const tabs = await caseIds();
  // A new web view restores the shell from localStorage without per-frame session keys.
  await page.evaluate(() => {
    for (const key of Object.keys(sessionStorage)) if (key.startsWith('case-manager:')) sessionStorage.removeItem(key);
  });
  await launch('launch=4');
  await visibleHome();
  assert.equal(await current(), second);
  assert.deepEqual(await caseIds(), tabs, 'reuse the existing home on a fresh launch');
  await page.evaluate(id => switchTab(id), first);
  await frame.locator('#tabs [data-tab="todos"].active').waitFor();
  await launch('reload=100');
  assert.equal(await current(), first);
  await frame.locator('#tabs [data-tab="todos"].active').waitFor();
  await launch('manual=home');
  await page.waitForFunction(() => tabState.activeTabId === 'main');
  await page.evaluate(() => openRegisteredLegalTool('case_manager'));
  await visibleHome();
  await choose('knowledge');
  await launch('launch=5');
  assert.equal(await current(), 'main');
  assert.equal((await caseIds()).length, tabs.length + 1);

  // The original shortcut still opens a separate list. Lookup only borrows
  // that page, then returns to its own query without adding another tab.
  await page.keyboard.press('Alt+4');
  const search = frame.locator('.jm-search-field [data-apex-page-search]');
  await search.fill('匿名');
  const listId = await current();
  await search.press('Alt+5');
  await visibleHome();
  await frame.locator('[data-apex-page-search]:focus').waitFor();
  await page.keyboard.press('Escape');
  await frame.locator('#tabs [data-tab="cases"].active').waitFor();
  assert.equal(await current(), listId);
  assert.equal(await search.inputValue(), '匿名');

  // A separate web view gets shared localStorage but no per-tab drawer snapshot.
  // A page with an open detail must never be used as the startup home.
  await choose('case');
  await page.evaluate(() => openRegisteredLegalTool('case_manager'));
  const detailId = await current();
  await frame.locator('#caseHome [data-act="detail"]').first().click();
  await page.waitForFunction(() => tabState.tabs.find(t => t.id === tabState.activeTabId).data.caseId === 901);
  const cold = await page.context().newPage();
  const active = cold.frameLocator('.tab-page.active > iframe.tab-iframe');
  const drawerTitle = active.locator('#drawer.show').getByText('匿名示例案件', { exact: true }).first();
  const closeAndReload = async (id, key) => {
    await active.locator('#drawerCloseButton').click();
    await cold.waitForFunction(() => !tabState.tabs.find(t => t.id === tabState.activeTabId).data.caseId);
    await cold.reload();
    await checkWorkspace(cold, 'case_manager', id);
    await active.locator(`#tabs [data-tab="${key}"].active`).waitFor();
    assert.doesNotMatch(await cold.locator('.tab-page.active > iframe').getAttribute('src'), /[?&](?:restore_)?case_id=/);
    assert.equal(await active.locator('#drawer.show').count(), 0);
  };
  await cold.goto(origin + '/?native-shell=1&launch=6');
  await active.locator('#tabs [data-tab="home"].active').waitFor();
  assert.notEqual(await cold.evaluate(() => tabState.activeTabId), detailId);
  await cold.evaluate(id => switchTab(id), detailId);
  await drawerTitle.waitFor();
  await closeAndReload(detailId, 'home');
  await cold.evaluate(() => openCaseManagerTab({ caseId: 901 }));
  await drawerTitle.waitFor();
  const directId = await cold.evaluate(() => tabState.activeTabId);
  const directUrl = new URL(await cold.locator('.tab-page.active > iframe').getAttribute('src'), origin);
  assert.equal(directUrl.searchParams.get('workspace_id'), directId);
  assert.equal(directUrl.searchParams.get('case_id'), '901');
  await closeAndReload(directId, 'cases');
  // The old window snapshot must not win when only the persistent store can save the new tab.
  const latest = await cold.evaluate(() => {
    const write = Storage.prototype.setItem;
    Storage.prototype.setItem = function(key, value) {
      if (this === sessionStorage && key === WORKSPACE_RELOAD_KEY) throw new DOMException('full', 'QuotaExceededError');
      return write.call(this, key, value);
    };
    openCaseManagerTab({ initialTab:'todos' });
    return tabState.activeTabId;
  });
  await active.locator('#tabs [data-tab="todos"].active').waitFor();
  await cold.reload();
  await checkWorkspace(cold, 'case_manager', latest);
  await active.locator('#tabs [data-tab="todos"].active').waitFor();
  await cold.close();
}

async function checkReaderTabReuse(page) {
  const content = '<p>匿名长文，保留阅读位置。</p>'.repeat(350);
  await page.route('**/api/articles/43', route => route.fulfill({json:{...article, id:43, title:'长文', content}}));
  await page.route('**/api/notes/43', route => route.fulfill({json:[]}));
  await page.goto(origin + '/?native-shell=1');
  await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
  await page.evaluate(() => openArticleInTab(43, '长文'));
  const reader = page.locator('.tab-page.active[data-article-id="43"] .tab-article-body');
  await reader.waitFor();
  await reader.evaluate(el => {
    el.scrollTop = 360;
    handleArticleScroll(tabState.activeTabId, el);
    tabState.tabs[0].data.caseReadingReturn = {tabId:'source',caseId:901};
    openArticleInTab(42, '合同审查要点');
  });
  await page.locator('.tab-page.active[data-article-id="42"] .tab-article-body').waitFor();
  const result = await page.evaluate(async () => {
    const [first, second] = tabState.tabs;
    const menu = document.querySelector('#article-tab-floating-menu .article-tab-menu-list');
    const row = menu.lastElementChild;
    const note = document.getElementById('tab-note-input-' + first.id);
    note.value = '未提交笔记';
    const body = first.data.article;
    switchTab(first.id);
    await new Promise(requestAnimationFrame);
    const selected = menu.querySelector('[aria-current="page"]');
    const saved = JSON.parse(sessionStorage.getItem(WORKSPACE_RELOAD_KEY));
    const compact = !saved.tabs.some(tab => 'article' in tab.data)
      && !JSON.parse(readWorkspaceValue(WORKSPACE_RELOAD_KEY)).tabs.some(tab => 'article' in tab.data);
    const same = selected === row && selected === menu.firstElementChild &&
      selected.dataset.articleTabId === first.id && state.currentArticle === body &&
      first.data.article === body && note.value === '未提交笔记' && note.isConnected;
    switchTab(second.id);
    flushAllArticleReadPositions();
    return {compact, same, position:getSavedArticleReadPosition(43), source:saved.tabs[0].data.caseReadingReturn};
  });
  assert.deepEqual(result, {compact:true, same:true, position:360, source:{tabId:'source',caseId:901}});
  await page.reload();
  await page.locator('.tab-page.active[data-article-id="42"] .tab-article-body').waitFor();
  await page.evaluate(() => switchTab(tabState.tabs[0].id));
  await reader.waitFor();
  await page.waitForFunction(() => document.querySelector('.tab-page.active .tab-article-body')?.scrollTop === 360);
  assert.equal(await page.evaluate(() => state.currentArticle.content), content);
}

async function checkNativeLongReader(page) {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const content = Array.from({length:140}, (_, i) =>
    '<p>位置' + i + '号，' + '核对交付与付款记录。'.repeat(2 + (i * 17) % 54) + '</p>').join('');
  await page.route('**/api/articles/44', route => route.fulfill({json:{...article, id:44, content}}));
  await page.route('**/api/notes/44', route => route.fulfill({json:[]}));
  await page.goto(origin + '/?native-shell=1');
  await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
  await page.evaluate(() => openArticleInTab(42, '短文'));
  await page.locator('[data-article-id="42"] .tab-article-body').waitFor();
  await page.evaluate(() => openArticleInTab(44, '长文'));
  await page.locator('[data-article-id="44"] .tab-article-body').waitFor();
  await page.waitForFunction(() => !document.getElementById('tab-content-area').getAnimations().length);
  // Simulate leaving in the middle of a sidebar animation deterministically,
  // including on systems that prefer reduced motion.
  assert.equal(await page.evaluate(() => {
    const [small, large] = tabState.tabs;
    const body = $('tab-detail-body-' + large.id);
    $('sidebar').setAttribute('data-sidebar-motion', '');
    switchTab(small.id);
    $('sidebar').removeAttribute('data-sidebar-motion');
    const measured = !!body.readerLayout;
    switchTab(large.id);
    return measured;
  }), false);
  const initial = await page.evaluate(async () => {
    const [small, large] = tabState.tabs;
    const body = $('tab-detail-body-' + large.id);
    const scroller = body.closest('.tab-article-body');
    const frame = () => new Promise(requestAnimationFrame);
    const inspect = () => {
      const r = scroller.getBoundingClientRect();
      const at = document.elementFromPoint(r.left + 96, r.top + 180);
      return [scroller.scrollHeight, scroller.scrollTop, at?.textContent.slice(0,10)];
    };
    const visible = node => {
      const rect = node.getBoundingClientRect(), pane = scroller.getBoundingClientRect();
      return rect.bottom > pane.top && rect.top < pane.bottom;
    };
    window.readerCheck = {small, large, body, scroller, inspect, frame, visible, html:body.innerHTML};
    scroller.scrollTop = 10000;
    await frame();
    return inspect();
  });
  assert.equal(initial[1], 10000);
  const returned = await page.evaluate(async () => {
    const {small, large, body, frame, inspect, html} = readerCheck;
    for (let n=0; n<4; n++) {
      switchTab(small.id);
      await frame();
      switchTab(large.id);
      await frame();
    }
    return [inspect(), body.innerHTML === html, getComputedStyle(body.firstElementChild).contentVisibility];
  });
  assert.deepEqual(returned, [initial, true, 'auto']);
  // Reflow on resize must match an unoptimized, full layout down to the same paragraph.
  await page.evaluate(() => switchTab(readerCheck.small.id));
  await page.setViewportSize({width:1160,height:850});
  await page.evaluate(async () => {
    const {large, frame} = readerCheck;
    await frame();
    switchTab(large.id);
    await frame();
  });
  const after = await page.evaluate(async () => {
    const {large, small, frame, body, inspect, visible} = readerCheck;
    const normal = inspect();
    switchTab(small.id);
    await frame();
    switchTab(large.id);
    await frame();
    const resumed = inspect();
    applyTabDetailSearch(large.id, '位置138号');
    await frame();
    const found = body.querySelector('mark.detail-search-mark');
    const result = found && visible(found);
    clearTabDetailSearch(large.id);
    applyArticleNoteAnchors(body, [{id:81, selected_text:'位置80号'}]);
    await frame();
    scrollToBodyNoteAnchorInTab(large.id, 81);
    await frame();
    const anchor = body.querySelector('.note-anchor[data-note-id="81"]');
    const note = anchor && visible(anchor);
    const range = document.createRange();
    range.selectNodeContents(anchor.firstChild);
    const selection = getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    const quote = selection.toString();
    selection.removeAllRanges();
    switchTab(small.id);
    closeTab(large.id);
    return {normal, resumed, result, note, quote, closed:!body.isConnected && !body.readerLayout};
  });
  assert.deepEqual(after.normal, after.resumed);
  assert.equal(after.result, true);
  assert.equal(after.note, true);
  assert.equal(after.quote, '位置80号');
  assert.equal(after.closed, true);
  assert.deepEqual(errors, []);
}

async function checkNavigationShortcuts(page) {
  await page.goto(origin + '/?native-shell=1');
  await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
  const bindings = await page.evaluate(async () => {
    renderShortcutKeyboard();
    for (const [key,action] of Object.entries({
      ArrowLeft:'page_back',ArrowRight:'page_forward',ArrowUp:'toggle_sidebar',ArrowDown:'toggle_sidebar'
    })) {
      openShortcutEditor(key);
      document.getElementById('shortcut-action-select').value = action;
      await saveShortcutEditor();
    }
    return [document.querySelectorAll('#shortcut-keyboard .shortcut-key').length,
      Object.keys(loadShortcutBindings()).filter(key => key.startsWith('Arrow')).length];
  });
  assert.deepEqual(bindings, [42,4]);
  assert.equal(await page.locator('.shortcut-key-row-5 .shortcut-key.bound').count(), 4);
  await page.evaluate(() => openSettingsModal('shortcuts'));
  const arrows = page.locator('.shortcut-key-row-5');
  await arrows.scrollIntoViewIfNeeded();
  const modifier = await page.evaluate(() => SHORTCUT_WINDOWS ? 'Alt + ' : '⌥');
  assert.deepEqual(await arrows.locator('.shortcut-key-combo').allTextContents(),
    ['←', '↑', '↓', '→'].map(key => '已绑定 · ' + modifier + key));
  assert(await arrows.locator('strong, .shortcut-key-combo').evaluateAll(labels =>
    labels.every(el => el.scrollWidth <= el.clientWidth + 1)));
  await page.evaluate(() => closeSettingsModal());
  await page.evaluate(() => activateCaseHome());
  const frame = page.frameLocator('.tab-page.active > iframe.tab-iframe');
  await frame.locator('#caseHome').waitFor();
  const source = await page.evaluate(() => tabState.activeTabId);
  const body = frame.locator('body');
  await body.press('Alt+ArrowUp');
  await page.waitForFunction(() => document.getElementById('sidebar').offsetWidth >= 239);
  await body.press('Alt+ArrowDown');
  await expectRailWidth(page);
  await frame.locator('#tabs [data-tab="cases"]').click();
  const search = frame.locator('.jm-search-field [data-apex-page-search]');
  await search.fill('匿名');
  await search.press('Alt+ArrowLeft');
  assert.equal(await page.evaluate(() => tabState.activeTabId), source);
  await frame.locator('#tabs [data-tab="cases"]').press('Alt+ArrowLeft');
  await page.waitForFunction(() => tabState.activeTabId === 'main');
  await page.locator('body').press('Alt+ArrowRight');
  await search.waitFor();
  assert.equal(await search.inputValue(), '匿名');
  assert.equal(await page.evaluate(() => tabState.activeTabId), source);
  await frame.locator('#tabs [data-tab="cases"]').press('Alt+ArrowLeft');
  await page.waitForFunction(() => tabState.activeTabId === 'main');
  await page.evaluate(() => openArticleInTab(42, '合同审查要点'));
  await page.locator('body').press('Alt+ArrowRight');
  await page.locator('.tab-page.active .tab-article-body').waitFor();
}

async function checkHubReturn(page) {
  await page.goto(origin + '/?native-shell=1');
  await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
  const frame = page.frameLocator('.tab-page.active > iframe.tab-iframe');
  const back = frame.getByRole('button', { name: '返回', exact: true });
  await page.evaluate(() => activateCaseHome());
  await frame.locator('#caseHome').waitFor();
  const source = await page.evaluate(() => tabState.activeTabId);
  await frame.locator('#tabs [data-tab="cases"]').click();
  const search = frame.locator('.jm-search-field [data-apex-page-search]');
  await search.fill('匿名');
  await frame.locator('body').evaluate(() => window.openCaseWorkflows(901, '匿名示例案件'));
  await back.click();
  await search.waitFor();
  assert.equal(await page.evaluate(() => tabState.activeTabId), source);
  assert.equal(await search.inputValue(), '匿名');
  await page.setViewportSize({width: 390, height: 844});
  await page.evaluate(() => { switchTab('main'); openCaseWorkflowsTab(901); });
  await back.waitFor();
  assert.equal(await page.evaluate(() => tabState.tabs.filter(t => t.type === TAB_TYPES.CASE_WORKFLOWS).length), 1);
  await back.click();
  await page.waitForFunction(() => tabState.activeTabId === 'main');
  await page.evaluate(id => { switchTab(id); openCaseWorkflowsTab(901); closeTab(id); }, source);
  await back.click();
  await frame.locator('#caseHome').waitFor();
}

async function checkCaseHomeNavigation(page) {
  await page.addInitScript(() => {
    if (window === top) localStorage.setItem('stella.homeWorkbench.v1', JSON.stringify({mode: 'case'}));
  });
  await page.goto(origin + '/?native-shell=1');
  await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
  const frame = page.frameLocator('.tab-page.active > iframe.tab-iframe');
  const group = page.locator('#tab-bar-tabs .case-manager-tab-group');
  const menu = page.locator('#case-manager-tab-floating-menu.open');
  const current = () => page.evaluate(() => tabState.activeTabId);
  const home = () => frame.locator('#caseHome').waitFor();
  const count = () => page.evaluate(() => tabState.tabs.filter(t => t.type === TAB_TYPES.CASE_MANAGER).length);
  const title = group.locator('.tab-title');
  const choosePage = async id => {
    await page.mouse.move(10, 600);
    await group.hover();
    assert.equal(await title.innerText(), '案件系统', 'hovering on the case home keeps the ordinary label');
    await menu.locator(`[data-workspace-tab-id="${id}"]`).click();
    assert.equal(await current(), id);
  };

  // A custom Command+1 binding and an unfinished edit both survive preference changes.
  await page.evaluate(() => {
    saveShortcutBindings({ ...loadShortcutBindings(), '1': {actionId: 'return_home', modifiers: ['meta']} });
    openSettingsModal('productivity');
    openShortcutEditor('1');
    document.querySelector('#shortcut-editor input[value="shift"]').checked = true;
    selectSettingsSection('appearance');
  });
  const action = page.locator('#shortcut-action-select option:checked');
  assert.equal(await action.textContent(), '返回首页');
  await page.locator('#settings-section-launch .settings-section-head').click();
  await page.locator('[data-launch-workspace="case"]').click();
  assert.equal(await action.textContent(), '案件首页');
  assert.equal(await page.locator('#shortcut-keyboard .shortcut-key strong').first().textContent(), '案件首页');
  assert.equal(await page.locator('#shortcut-editor input[value="shift"]').isChecked(), true);
  await page.evaluate(() => closeSettingsModal());
  assert.equal(await current(), 'main');
  await page.keyboard.press('Meta+1');
  await home();
  const listId = await current();
  const enter = page.locator('.home-case-copy').getByRole('button', {name: '进入案件管理', exact: true});
  await page.evaluate(() => switchTab('main'));
  await page.emulateMedia({reducedMotion: 'no-preference'});
  await enter.waitFor();
  const sizes = await enter.evaluate(async button => {
    button.click();
    const sidebar = document.getElementById('sidebar');
    const frame = document.querySelector('.case-home-page.active > iframe');
    const widths = new Set();
    const deadline = performance.now() + 3000;
    if (!sidebar.hasAttribute('data-sidebar-motion')) throw new Error('Expected the sidebar to collapse on entry');
    do {
      if (performance.now() > deadline) throw new Error('Case entry motion did not finish');
      widths.add(frame.getBoundingClientRect().width);
      await new Promise(requestAnimationFrame);
    } while (sidebar.hasAttribute('data-sidebar-motion'));
    return {widths: [...widths], final: frame.getBoundingClientRect().width, right: frame.getBoundingClientRect().right};
  });
  assert.deepEqual(sizes.widths, [sizes.final], 'Keep the incoming case viewport stable throughout the reveal');
  assert.equal(sizes.right, page.viewportSize().width);
  assert.equal(await current(), listId);
  assert.equal(await count(), 1);
  await page.emulateMedia({reducedMotion: 'reduce'});
  await frame.locator('#tabs [data-tab="cases"]').click();
  const search = frame.locator('.jm-search-field [data-apex-page-search]');
  await search.fill('匿名');
  const arrow = group.locator('.workspace-tab-chevron');
  // The embedded page can replace the group between locator resolution and evaluation.
  const arrowCenter = () => page.evaluate(() => {
    const rect = document.querySelector('#tab-bar-tabs .case-manager-tab-group .workspace-tab-chevron').getBoundingClientRect();
    return rect.x + rect.width / 2;
  });
  const beforeHover = await arrowCenter();
  assert.equal(await title.innerText(), '案件系统');
  await group.hover();
  await menu.waitFor();
  assert.equal(await title.innerText(), '案件系统');
  assert.ok(Math.abs(await arrowCenter() - beforeHover) < 1, 'hover must keep the menu arrow in place');
  const heading = menu.locator('.workspace-tab-menu-heading');
  await heading.hover();
  assert.equal(await title.innerText(), '案件系统');
  assert.equal(await heading.textContent(), '案件系统 1');
  assert.equal(await current(), listId);
  await title.click();
  await expectDirectTab(page, listId);
  assert.equal(await search.inputValue(), '匿名');
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  assert.equal(await menu.count(), 0, 'a stationary pointer must not reopen the menu after activation');
  await page.mouse.move(10, 600);
  await page.keyboard.press('Meta+1');
  await home();
  const firstHome = await current();
  assert.notEqual(firstHome, listId);
  assert.equal(await menu.count(), 0);
  assert.equal(await title.innerText(), '案件系统');
  await choosePage(listId);
  assert.equal(await search.inputValue(), '匿名');
  await group.hover();
  assert.equal(await title.innerText(), '案件系统');
  await page.mouse.move(10, 600);
  await frame.locator('#tabs [data-tab="cases"]').press('Meta+1');
  await page.waitForFunction(id => tabState.activeTabId === id, firstHome);
  assert.equal(await count(), 2);

  // Repeated requests before the next iframe loads must open only one new page.
  await frame.locator('#caseHome').evaluate(() => openEditor('todos'));
  const draft = frame.locator('#drawer.show [name="todo_title"]');
  await draft.fill('未保存的待办');
  await page.evaluate(() => switchTab('main'));
  await enter.evaluate(button => {
    for (let i = 0; i < 3; i++) button.click();
  });
  await home();
  const nextHome = await current();
  assert.notEqual(firstHome, nextHome);
  assert.equal(await count(), 3);
  await choosePage(firstHome);
  assert.equal(await draft.inputValue(), '未保存的待办');
  await arrow.click();
  await menu.waitFor();
  assert.equal(await current(), firstHome);
  await group.press('ArrowDown');
  await menu.locator('.workspace-tab-menu-item:focus').waitFor();
  await page.keyboard.press('Escape');
  assert.equal(await menu.count(), 0);
  assert.equal(await group.evaluate(node => document.activeElement === node), true);
  await group.press('Enter');
  await expectGroupOverview(page, '案件系统', [listId, firstHome, nextHome]);
  assert.equal(await current(), firstHome);
  await page.locator(`[data-overview-tab-id="${nextHome}"]`).click();
  await page.waitForFunction(id => tabState.activeTabId === id, nextHome);
  await page.evaluate(() => setLaunchWorkspace('knowledge'));
  assert.equal(await action.textContent(), '返回首页');
  await group.press('Meta+1');
  await page.waitForFunction(() => tabState.activeTabId === 'main');
  await group.locator('.tab-icon').click();
  await expectGroupOverview(page, '案件系统', [listId, firstHome, nextHome]);
  assert.equal(await current(), 'main');
  assert.equal(await count(), 3);
  assert.deepEqual(await page.evaluate(() => loadShortcutBindings()['1']), {actionId: 'return_home', modifiers: ['meta']});
}

async function checkPhoneBar(page, current) {
  const nav = page.locator('#tab-bar > nav#mobile-navigation');
  await nav.locator(`#${current}[aria-current="page"]`).waitFor();
  assert.equal(await nav.locator('[aria-current="page"]').count(), 1);
  assert.equal(await page.locator('#tab-bar-tabs').isVisible(), false);
  const layout = await nav.evaluate(el => {
    const bar = el.parentElement.getBoundingClientRect();
    const slots = Array.from(el.children).map(slot => {
      const button = slot.matches('button') ? slot : slot.querySelector('.assist-island-trigger');
      const r = button.getBoundingClientRect();
      return {
        id: slot.id, width: slot.getBoundingClientRect().width, left: r.left, right: r.right,
        fits: r.width >= 44 && r.height >= 44 && r.top >= bar.top - 1 && r.bottom <= bar.bottom + 1 &&
          r.left >= bar.left - 1 && r.right <= bar.right + 1 && button.scrollWidth <= button.clientWidth + 1,
        hit: button.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)),
      };
    });
    return {slots, fits: bar.left >= 0 && bar.right <= innerWidth && el.scrollWidth <= el.clientWidth + 1};
  });
  assert.deepEqual(layout.slots.map(slot => slot.id),
    ['tab-bar-home-btn', 'mobile-bar-cases', 'tools-anchor', 'mobile-bar-pages', 'mobile-bar-more']);
  assert(layout.fits && layout.slots.every((slot, i, slots) =>
    slot.fits && slot.hit && Math.abs(slot.width - slots[0].width) <= 1 &&
    (!i || slot.left >= slots[i - 1].right - 1)), JSON.stringify(layout));
}

async function checkCaseHomeTouch(page) {
  await page.goto(origin + '/');
  await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
  await checkPhoneBar(page, 'tab-bar-home-btn');
  const cases = page.locator('#mobile-bar-cases');
  const listId = await page.evaluate(() => {
    openCaseManagerTab({ initialTab: 'cases' });
    return tabState.activeTabId;
  });
  await page.frameLocator('.tab-page.active iframe').locator('#tabs [data-tab="cases"].active').waitFor({state:'attached'});
  await page.locator('#tab-bar-home-btn').tap();
  await cases.tap();
  await expectDirectTab(page, listId);
  await checkPhoneBar(page, 'mobile-bar-cases');
  await page.evaluate(() => activateCaseHome());
  await page.frameLocator('.tab-page.active iframe').locator('#caseHome').waitFor();
  const homeId = await page.evaluate(() => tabState.activeTabId);
  assert.notEqual(homeId, listId);
  await cases.tap();
  await expectGroupOverview(page, '案件系统', [listId, homeId]);
  await page.locator(`[data-overview-tab-id="${listId}"]`).tap();
  await page.waitForFunction(id => tabState.activeTabId === id, listId);
  await page.locator('#mobile-bar-pages').tap();
  const overview = page.locator('#open-pages-overview.open');
  await overview.locator('[data-overview-category="case-manager"]').waitFor();
  await overview.locator(`[data-overview-tab-id="${homeId}"]`).tap();
  await page.waitForFunction(id => tabState.activeTabId === id, homeId);
  const more = page.locator('#mobile-bar-more');
  const sheet = page.locator('dialog#mobile-more-sheet[open]');
  await more.tap();
  await sheet.locator('#work-sidebar-mobile-toggle').waitFor();
  await sheet.locator('#download-center-btn').waitFor();
  await sheet.getByRole('button', {name: '关闭更多'}).tap();
  await sheet.waitFor({state: 'hidden'});
  await more.tap();
  await sheet.locator('#mobile-manage-group').tap();
  const group = page.locator('#case-manager-tab-floating-menu.open');
  await group.waitFor();
  assert.equal(await group.locator('[data-workspace-tab-id]').count(), 2);
  await group.locator(`[data-workspace-tab-id="${homeId}"]`).tap();
  await group.waitFor({state: 'hidden'});
  await more.tap();
  await sheet.locator('#tab-bar-close-all-btn').tap();
  await sheet.waitFor({state: 'hidden'});
  await page.locator('#tab-close-all-confirm-popover.show [data-close-all-cancel]').tap();
  assert.equal(await page.evaluate(() => tabState.tabs.length), 2);
  assert.equal(await page.evaluate(() => tabState.activeTabId), homeId);
  await more.tap();
  await page.setViewportSize({width:844, height:390});
  await page.locator('#mobile-navigation').waitFor({state:'detached'});
  assert.equal(await page.locator('#tab-bar > .tab-bar-actions > #tools-anchor').count(), 1);
  assert.equal(await page.locator('#tab-bar > .tab-bar-actions > #tab-bar-home-btn').count(), 1);
  await page.setViewportSize({width:375, height:812});
  await checkPhoneBar(page, 'mobile-bar-cases');
  await more.tap();
  await page.keyboard.press('Escape');
  await sheet.waitFor({state:'hidden'});
}

async function checkPhoneDirectory(page) {
  await page.setViewportSize({width:320, height:568});
  await page.locator('#tab-page-main .sidebar-toggle').tap();
  const drawer = page.locator('#sidebar.mobile-open');
  await drawer.waitFor();
  await drawer.locator('#nav-sec-domain .directory-section-heading').tap();
  await drawer.locator('#domain-list .directory-arrow:not([disabled])').first().tap();
  const child = drawer.locator('#domain-list .directory-children .directory-label').first();
  await child.waitFor();
  assert(await child.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  for (const selector of ['.sidebar-mobile-close', '#sidebar-settings-btn', '.directory-tools button',
                          '#nav-sec-domain .directory-section-heading']) {
    const button = drawer.locator(selector).first();
    const rect = await button.boundingBox();
    assert(rect.width >= 44 && rect.height >= 44 && rect.x >= 0 && rect.x + rect.width <= 321, selector);
    await button.tap({trial: true});
  }
  await drawer.locator('#directory-search').fill('买卖');
  await child.tap();
  await drawer.waitFor({state:'hidden'});
  await page.setViewportSize({width:390, height:844});
}

async function checkPhoneReader(page, aboveNavigation) {
  const reader = page.locator('.tab-page.active .tab-article-detail');
  const body = reader.locator('.tab-article-body');
  const more = reader.locator('.mobile-reader-more');
  await body.waitFor();
  const height = (await body.boundingBox()).height;
  assert(height >= 680, 'reader must leave room for text above the dock');
  await aboveNavigation(body);
  await body.evaluate(el => { el.scrollTop = 360; });
  await more.tap();
  const panel = reader.locator('.mobile-reader-panel');
  await panel.waitFor();
  const source = await panel.locator('.article-reader-provenance').boundingBox();
  const tags = await panel.locator('.article-tag-row').boundingBox();
  assert(source.y >= tags.y + tags.height - 1, 'source and labels need separate rows');
  await aboveNavigation(panel.locator('.article-reading-actions'));
  await more.tap();
  assert.equal(await body.evaluate(el => el.scrollTop), 360);
  const swipe = (y1, y2) => body.evaluate((el, points) => {
    for (const [index, clientY] of points.entries()) {
      const event = new Event(index ? 'touchmove' : 'touchstart', {bubbles:true});
      Object.defineProperty(event, 'touches', {value:[{clientY, clientX:110}]});
      el.dispatchEvent(event);
    }
  }, [y1, y2]);
  await swipe(400, 305);
  assert(!await page.locator('#mobile-navigation').isVisible());
  assert((await body.boundingBox()).height > height + 50);
  await swipe(305, 400);
  await checkPhoneBar(page, 'mobile-bar-pages');
  await reader.locator('.mobile-reader-find').tap();
  await reader.locator('.detail-search-input').fill('合同');
  await reader.locator('.detail-search-dropdown-item').first().tap();
  await reader.locator('.mobile-reader-find').tap();
  await reader.locator('.reader-sidebar-toggle').tap();
  await reader.locator('.reader-close-sidebar').tap();
  await page.setViewportSize({width:844, height:390});
  assert((await body.boundingBox()).width > 680);
  await more.tap();
  await panel.locator('.reader-notes-toggle').tap();
  await reader.locator('.reader-close-notes').tap();
  await page.setViewportSize({width:390, height:844});
}

async function checkPhoneCaseDrawer(page) {
  const frame = await (await page.locator('.tab-page.active .tab-iframe').elementHandle()).contentFrame();
  await frame.waitForFunction(() => window.__apexCaseManagerInteractive);
  await frame.evaluate(item => openCaseDetailDrawer(item, 42), {
    ...sampleCase, title:'示例系列案与长名称测试'.repeat(3),
    parties:[{party_group:'client', name:'示例委托人', credit_code:'TEST01234567890123'}],
    case_numbers:[{number_type:'一审', case_no:'示例案号001', court:'示例法院'}],
  });
  await frame.locator('#drawer.show').waitFor();
  assert.equal(await frame.locator('#caseAutomationPanel').count(), 0);
  assert.equal(await frame.locator('#caseDetailNav button').first().innerText(), '基础信息');
  for (const width of [393, 320]) {
    await page.setViewportSize({width,height:width === 320 ? 568 : 814});
    assert((await frame.locator('#drawerFoot').boundingBox()).height <= 64);
    assert(await frame.locator('#caseNumberScroll').evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  }
  await frame.locator('#drawerCloseButton').tap();
  await page.setViewportSize({width:390,height:844});
}

async function checkMobileWorkspaceLayout(page) {
  await page.route('**/api/domains', route => route.fulfill({json:[{
    id:1, domain:'合同履行与司法裁判参考案例长标题测试', count:13259,
    children:[{name:'买卖合同违约责任及损失赔偿相关实务认定参考长标题', count:12345, id:303}],
  }]}));
  await page.route('**/api/articles/42', route => route.fulfill({json:{
    ...article, title:'合同履行期限的约定与付款节点审查'.repeat(3), content:article.content.repeat(28),
  }}));
  await page.route(url => url.pathname === '/case-manager', route => route.fulfill({
    contentType:'text/html;charset=utf-8',
    body: fs.readFileSync(path.join(root,'case-manager.html'),'utf8')
      .replace('<html lang="zh-CN">','<html lang="zh-CN" data-phone-sync="lan">'),
  }));
  await page.goto(origin + '/');
  await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
  await page.evaluate(() => {
    document.documentElement.style.setProperty('--mobile-tabbar-safe-height', '34px');
    applyServerConnectionState(false, true);
    applyServerConnectionState(true, true);
  });
  const aboveNavigation = async locator => {
    await locator.waitFor();
    const bar = await page.locator('#tab-bar').boundingBox();
    const box = await locator.boundingBox();
    assert(box.y + box.height <= bar.y + 1, 'bottom navigation covers ' + locator);
  };
  await aboveNavigation(page.locator('#tab-page-main'));
  assert.equal(await page.locator('.kb-home-overview:visible').count(), 1);
  const controls = await page.locator('#tab-page-main .topbar-right > *:visible').evaluateAll(nodes =>
    nodes.map(n => n.getBoundingClientRect().toJSON()).sort((a, b) => a.x - b.x));
  assert.equal(controls.length, 5);
  assert(controls.every((r, i) => r.y === controls[0].y && (!i || r.left >= controls[i-1].right - 1)));

  await checkPhoneDirectory(page);
  const frame = page.locator('.tab-page.active iframe');
  await page.evaluate(() => openCaseManagerTab({ initialTab: 'cases' }));
  await aboveNavigation(frame);
  await checkPhoneCaseDrawer(page);
  await page.evaluate(() => openArticleInTab(42, '合同审查要点'));
  await checkPhoneReader(page, aboveNavigation);
  await checkPhoneBar(page, 'mobile-bar-pages');
  await page.locator('#mobile-bar-pages').tap();
  const overview = page.locator('#open-pages-overview.open');
  await overview.locator('[data-overview-category="article"][aria-selected="true"]').waitFor();
  await overview.locator('[data-overview-category="case-manager"]').tap();
  await overview.locator('[data-overview-tab-id]').tap();
  await aboveNavigation(frame);
  await checkPhoneBar(page, 'mobile-bar-cases');

  await page.setViewportSize({ width: 320, height: 568 });
  const embedded = page.frameLocator('.tab-page.active iframe');
  for (const type of ['POWER_ATTORNEY', 'SUOHAN', 'DOCUMENT_BUNDLE', 'PERSONAL_CENTER']) {
    await page.evaluate(type => openTab(TAB_TYPES[type], '匿名测试', { caseId: 901 }), type);
    await aboveNavigation(frame);
    const card = embedded.locator(type === 'PERSONAL_CENTER' ? '.gate-card' : '.form-card');
    await card.waitFor();
    assert(await card.evaluate(e => e.getBoundingClientRect().right <= innerWidth && e.scrollWidth <= e.clientWidth + 1),
      type + ' form overflows on narrow screens');
  }
  await page.evaluate(() => openQqMailTab());
  const mail = page.frameLocator('.tab-page.active .qq-mail-frame');
  await mail.locator('#compose-btn').tap();
  for (const width of [320, 393]) {
    await page.setViewportSize({ width, height: width === 320 ? 568 : 793 });
    await checkPhoneBar(page, 'mobile-bar-pages');
    await aboveNavigation(frame);
    for (const selector of ['#compose-draft', '#compose-send']) {
      const button = mail.locator(selector);
      await aboveNavigation(button);
      await button.tap({ trial: true });
    }
  }
}

async function checkLaunchStorage(browser) {
  const ctx = await browser.newContext({ serviceWorkers: 'block', reducedMotion: 'reduce' });
  await ctx.route('**/*', serve);
  await ctx.addInitScript(() => {
    if (window !== window.top || location.origin !== 'http://workspace-refresh.test') return;
    if (!localStorage.getItem('stella.welcome.dismissed.v1')) localStorage.setItem('stella.welcome.dismissed.v1', '1');
  });
  const start = async n => {
    const page = await ctx.newPage();
    await page.goto(origin + '/?native-shell=1&launch=' + n);
    await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
    return page;
  };
  const page = await start(1);
  await page.evaluate(() => openRegisteredLegalTool('case_manager'));
  await page.frameLocator('.tab-page.active > iframe').locator('#caseHome').waitFor();
  // Leave an older, valid binding in Web Storage before it fills up.
  await page.evaluate(() => saveShortcutBindings({
    ...loadShortcutBindings(), b: { actionId: 'notes', modifiers: ['meta'] },
  }));
  // Exercise real Web Storage quota rather than simulating only the setter exception.
  const size = await page.evaluate(() => {
    let bytes = 0;
    for (let step = 1024 * 1024; step; step >>= 1) {
      while (bytes < 12 * 1024 * 1024) {
        try { localStorage.setItem('test-mail-cache', 'x'.repeat(bytes + step)); }
        catch (e) { if (e.name !== 'QuotaExceededError') throw e; break; }
        bytes += step;
      }
    }
    return bytes;
  });
  assert(size > 0 && size < 12 * 1024 * 1024);
  await page.evaluate(() => openSettingsModal('shortcuts'));
  const count = Number(await page.locator('#shortcut-bound-count').innerText());
  await page.getByRole('button', { name: '←，未绑定' }).click();
  await page.locator('#shortcut-action-select').click();
  await page.getByRole('combobox', { name: '搜索执行动作' }).fill('返回到上一页面');
  await page.locator('.settings-choices [role=option]').click();
  await page.locator('.shortcut-save-button').click();
  await page.locator('#shortcut-editor').waitFor({ state: 'hidden' });
  const left = p => p.locator('.shortcut-key-row-5 .shortcut-key').first();
  assert.equal(await left(page).locator('strong').innerText(), '返回到上一页面');
  assert.match(await left(page).innerText(), /已绑定/);
  assert.equal(Number(await page.locator('#shortcut-bound-count').innerText()), count + 1);
  await page.evaluate(() => closeSettingsModal());
  await page.evaluate(() => openSettingsModal('appearance'));
  await page.locator('#settings-section-launch .settings-section-head').click();
  const choice = page.locator('[data-launch-workspace="case"]');
  await choice.click();
  assert.equal(await choice.getAttribute('aria-pressed'), 'true');
  await page.locator('#launch-ready-switch').click();
  await page.locator('#launch-duration-range').evaluate(input => {
    input.value = '2.5';
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await page.evaluate(() => {
    openRegisteredLegalTool('case_manager');
    closeSettingsModal();
  });
  await page.frameLocator('.tab-page.active > iframe').locator('#caseHome').waitFor();
  const ids = await page.evaluate(() => tabState.tabs.map(t => t.id));
  assert.equal(ids.length, 2);
  assert.equal(await page.evaluate(() => localStorage.getItem('test-mail-cache').length), size);
  const cold = await start(2);
  await cold.frameLocator('.tab-page.active > iframe').locator('#caseHome').waitFor();
  assert.deepEqual(await cold.evaluate(() => tabState.tabs.map(t => t.id)), ids);
  assert.deepEqual(await cold.evaluate(() => [getLaunchWorkspace(), launchWhenReadyEnabled(), getLaunchDurationMs()]), ['case', false, 2500]);
  await cold.evaluate(() => openSettingsModal('shortcuts'));
  assert.match(await left(cold).innerText(), /已绑定/);
  assert.equal(await cold.locator('.shortcut-key-row-5 .bound').count(), 1);
  assert.equal(await cold.evaluate(() => loadShortcutBindings().b.actionId), 'notes');
  await cold.evaluate(() => setShortcutKeyFilter('bound'));
  assert.equal(await cold.locator('.shortcut-key-row-5 .shortcut-key').count(), 1);
  await cold.evaluate(() => setShortcutKeyFilter('all'));
  await cold.evaluate(() => replaceShortcutModifiers());
  assert.deepEqual(await cold.evaluate(() => loadShortcutBindings().ArrowLeft.modifiers),
    [await cold.evaluate(() => SHORTCUT_WINDOWS ? 'ctrl' : 'meta')]);
  await left(cold).click();
  assert.equal(await cold.locator('#shortcut-action-select').inputValue(), 'page_back');
  await cold.locator('.shortcut-unbind-button').click();
  await cold.locator('#shortcut-editor').waitFor({ state: 'hidden' });
  assert.match(await left(cold).innerText(), /未绑定/);
  await cold.evaluate(() => closeSettingsModal());
  await cold.evaluate(async () => {
    // Available storage again must not revive an old preference. The last click wins.
    localStorage.removeItem('test-mail-cache');
    await Promise.all(['knowledge', 'case', 'knowledge'].map(setLaunchWorkspace));
  });
  const knowledge = await start(3);
  assert.equal(await knowledge.evaluate(() => tabState.activeTabId), 'main');
  // Failure of both stores must keep the last saved selection and explain the failure.
  await knowledge.evaluate(async () => {
    const transaction = IDBDatabase.prototype.transaction;
    const write = Storage.prototype.setItem;
    Storage.prototype.setItem = function(key, value) {
      if (key === 'legal_kb_launch_workspace') throw new DOMException('blocked', 'SecurityError');
      return write.call(this, key, value);
    };
    IDBDatabase.prototype.transaction = function(...args) {
      if (this.name === 'stella-local-workspace') throw new DOMException('blocked', 'SecurityError');
      return transaction.apply(this, args);
    };
    try {
      await setLaunchWorkspace('case');
      openSettingsModal('shortcuts');
      openShortcutEditor('ArrowRight');
      document.getElementById('shortcut-action-select').value = 'page_forward';
      await saveShortcutEditor();
    }
    finally { Storage.prototype.setItem = write; IDBDatabase.prototype.transaction = transaction; }
  });
  assert.equal(await knowledge.evaluate(() => getLaunchWorkspace()), 'knowledge');
  assert.match(await knowledge.locator('#toast-container').innerText(), /无法保存启动设置/);
  assert.match(await knowledge.locator('#toast-container').innerText(), /快捷键未保存/);
  assert.equal(await knowledge.locator('#shortcut-action-select').inputValue(), 'page_forward');
  assert.equal(await knowledge.locator('.shortcut-key-row-5 .bound').count(), 0);
  await knowledge.evaluate(() => resetShortcutBindings());
  const reset = await start(4);
  assert.deepEqual(await reset.evaluate(() => loadShortcutBindings()), await reset.evaluate(() => cloneDefaultShortcutBindings()));
  await ctx.close();
}

(async () => {
  const browsers = [
    ['Chromium', chromium, {executablePath: process.env.STELLA_CHROMIUM_EXECUTABLE}],
    ['WebKit', webkit, {executablePath: process.env.STELLA_TEST_WEBKIT_PATH}],
  ];
  for (const [name, engine, options] of browsers) {
    const browser = await engine.launch(options);
    try {
      if (engine === webkit && !process.env.STELLA_COURT_ACCOUNTS_ONLY) {
        const native = await browser.newContext({viewport:{width:1440,height:900}, serviceWorkers:'block',
          userAgent:'Mozilla/5.0 AppleWebKit/605.1.15 LegalKB-NativeShell', reducedMotion:'reduce'});
        await native.addInitScript(() => {
          if (window === window.top) localStorage.setItem('stella.welcome.dismissed.v1', '1');
        });
        await native.route('**/*', serve);
        await checkNativeLongReader(await native.newPage());
        await native.close();
      }
      for (const check of process.env.STELLA_COURT_ACCOUNTS_ONLY ? [checkCourtAccounts] : [checkReaderTabReuse, checkCourtAccounts, checkHomeStartup, checkCaseStartup, checkSharedTabBar, checkTabGroupOverviews, checkNavigationShortcuts, checkHubReturn, checkCaseHomeNavigation, checkCaseHomeTouch, checkMobileWorkspaceLayout, checkLaunchWorkspace]) {
        const hasTouch = check === checkCaseHomeTouch || check === checkMobileWorkspaceLayout;
        const viewport = hasTouch ? { width: 390, height: 844 } : { width: 1280, height: 800 };
        const startup = await browser.newContext({ viewport, hasTouch, serviceWorkers: 'block', reducedMotion: 'reduce',
          ...(hasTouch ? {isMobile: true, userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1'} : {}),
        });
        await startup.addInitScript(() => {
          if (window === window.top) localStorage.setItem('stella.welcome.dismissed.v1', '1');
        });
        await startup.route('**/*', serve);
        await check(await startup.newPage());
        await startup.close();
      }

      if (process.env.STELLA_COURT_ACCOUNTS_ONLY) { console.log(name + ' court accounts passed'); continue; }
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, serviceWorkers: 'block', reducedMotion: 'reduce' });
      await context.addInitScript(() => {
        if (location.origin === 'http://workspace-refresh.test') localStorage.setItem('stella.welcome.dismissed.v1', '1');
      });
      await context.route('**/*', serve);
      const page = await context.newPage();
      await page.goto(origin + '/?native-shell=1');
      await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);

      const previews = name === 'Chromium' && process.env.STELLA_SIDEBAR_PREVIEWS;
      const capture = async filename => {
        if (previews) await page.screenshot({ path: path.join(previews, filename) });
      };
      await page.waitForFunction(() => document.querySelector('#sidebar').getBoundingClientRect().width >= 239);
      await checkDesktopTabBar(page);
      await capture('stella-home.png');
      await page.emulateMedia({ reducedMotion: 'no-preference' });
      const moved = await page.evaluate(async () => {
        // Let the media change event settle before starting the transition.
        await new Promise(requestAnimationFrame);
        openArticleInTab(42, '合同审查要点');
        const sidebar = document.getElementById('sidebar');
        while (sidebar.hasAttribute('data-sidebar-motion')) {
          await new Promise(requestAnimationFrame);
          const box = sidebar.getBoundingClientRect();
          if (box.width > 62 && box.width < 238) {
            return Math.abs(document.getElementById('tab-content-area').getBoundingClientRect().left - box.right) < 1;
          }
        }
        return false;
      });
      assert(moved, 'opening a page should smoothly collapse the sidebar and move the content together');
      await expectRailWidth(page);
      await page.locator('.tab-article-body').waitFor();
      assert.equal(await rail(page, 'all').getAttribute('aria-current'), 'true');
      assert.equal(await page.locator('.work-sidebar-button').count(), 12);
      const element = rail(page, 'stats');
      const box = await element.boundingBox();
      assert.equal(box.width, box.height);
      await rail(page, 'home').hover();
      await page.getByRole('tooltip', { name: '返回首页' }).waitFor();
      await page.waitForFunction(() => {
        const tip = document.querySelector('#work-sidebar-tooltip');
        const tabs = document.querySelector('#tab-bar').getBoundingClientRect();
        const box = tip.getBoundingClientRect();
        return box.top >= tabs.bottom && tip.contains(document.elementFromPoint(box.x + 4, box.top + 5));
      });
      await element.hover();
      await page.waitForFunction(() => {
        const tooltip = document.querySelector('#work-sidebar-tooltip');
        const box = document.querySelector('[data-work-action="stats"]').getBoundingClientRect();
        const tip = tooltip.getBoundingClientRect();
        return Math.abs(tip.top + tip.height / 2 - box.top - box.height / 2) < 1;
      });
      const tip = page.locator('#work-sidebar-tooltip[aria-hidden="false"][aria-label="可视化统计"]');
      await tip.waitFor();
      assert.ok((await tip.boundingBox()).x > box.x + box.width);
      await capture('stella-article-tooltip.png');
      await page.setViewportSize({ width: 1440, height: 710 });
      await page.waitForFunction(() => {
        const tip = document.querySelector('#work-sidebar-tooltip');
        const box = document.querySelector('[data-work-action="stats"]').getBoundingClientRect();
        const panel = tip.getBoundingClientRect();
        return tip.getAttribute('aria-hidden') === 'true' ||
          Math.abs(panel.top + panel.height / 2 - box.top - box.height / 2) < 1;
      });
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.mouse.move(500, 450);
      const settingsRail = rail(page, 'settings');
      await settingsRail.hover();
      await page.getByRole('tooltip', { name: '设置' }).waitFor();
      await page.keyboard.press('Escape');
      assert.equal(await page.getByRole('tooltip').count(), 0);
      await settingsRail.press('Enter');
      await page.locator('#settings-modal-overlay.open').waitFor();
      await page.evaluate(() => closeSettingsModal());
      await rail(page, 'trash').click();
      await page.getByRole('dialog', { name: '知识库回收站' }).waitFor();
      await page.evaluate(() => closeArticleTrash());
      await rail(page, 'add').click();
      await page.locator('#submit-modal.open').waitFor();
      await page.evaluate(() => closeSubmitModal());
      await rail(page, 'knowledge').click();
      await page.waitForFunction(() => tabState.tabs.find(tab => tab.id === tabState.activeTabId)?.type === 'legal_knowledge');
      assert.equal(await rail(page, 'knowledge').getAttribute('aria-current'), 'true');
      await rail(page, 'stats').click();
      await page.waitForFunction(() => tabState.tabs.find(tab => tab.id === tabState.activeTabId)?.type === 'kb_stats');
      assert.equal(await rail(page, 'stats').getAttribute('aria-current'), 'true');
      await page.evaluate(() => openArticleInTab(42, '合同审查要点'));
      for (const key of ['laws', 'domain', 'customLib', 'author']) {
        const directory = rail(page, key);
        await directory.click();
        assert.equal(await directory.getAttribute('aria-expanded'), 'true');
        await page.locator('#section-' + key).waitFor();
        assert(await page.locator('#directory-search').evaluate(el => el.clientWidth >= 80),
          'Directory search should fit the placeholder in the compact panel');
        await page.keyboard.press('Escape');
        assert.equal(await directory.getAttribute('aria-expanded'), 'false');
      }
      for (const key of ['laws', 'domain', 'customLib', 'author']) {
        await rail(page, key).click();
        await page.getByRole('button', { name: '管理目录' }).click();
        const dialog = page.getByRole('dialog', { name: '目录管理' });
        await dialog.waitFor();
        assert.equal(await dialog.locator('[data-manager-tab][aria-selected=true]').getAttribute('data-manager-tab'), key);
        await page.keyboard.press('Escape');
        await dialog.waitFor({ state: 'hidden' });
        assert.equal(await rail(page, key).evaluate(el => el === document.activeElement), true);
      }

      await rail(page, 'domain').click();
      await capture('stella-article-directory.png');
      await page.locator('#domain-list .directory-label').getByText('合同法').click();
      await page.waitForFunction(() => tabState.activeTabId === 'main' && state.domain === '合同法');
      await rail(page, 'domain').waitFor({ state: 'hidden' });
      await page.waitForFunction(() => document.querySelector('#sidebar').getBoundingClientRect().width >= 239);
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await page.evaluate(() => openArticleInTab(42, '合同审查要点'));
      const readerDraft = page.locator('.tab-page.active .notes-input-area textarea');
      await page.locator('.tab-page.active .note-anchor[data-note-id="7"]').first().waitFor();
      await readerDraft.evaluate(input => { input.value = '尚未提交的笔记'; });
      await rail(page, 'notes').click();
      const notesId = await page.evaluate(() => tabState.activeTabId);
      await checkWorkspace(page, 'my_notes', notesId);
      assert.equal(await rail(page, 'notes').getAttribute('aria-current'), 'true');
      assert.equal(await page.evaluate(() => state.domain), '合同法');
      assert.equal(await page.locator('#knowledge-center-tab-floating-menu .workspace-tab-menu-item').count(), 2);
      await page.keyboard.press('Control+f');
      await page.locator('#my-notes-search:focus').waitFor();
      await page.keyboard.press('Control+f');
      assert.equal(await page.locator('#my-notes-search:focus').count(), 0);
      await page.getByRole('button', { name: '打开原文', exact: true }).click();
      await page.locator('.tab-page.active .note-anchor.active[data-note-id="7"]').first().waitFor();
      assert.equal(await readerDraft.inputValue(), '尚未提交的笔记');
      await page.evaluate(() => closeTab(tabState.activeTabId));
      await checkWorkspace(page, 'my_notes', notesId);
      await page.evaluate(() => closeTab(tabState.tabs.find(t => t.type === 'legal_knowledge').id));
      await rail(page, 'home').click();
      await page.waitForFunction(() => tabState.activeTabId === 'main' && state.domain === '合同法');
      await page.getByRole('button', { name: /^我的笔记，共/ }).click();
      await checkWorkspace(page, 'my_notes', notesId);
      await page.evaluate(() => goToMainView());
      await page.keyboard.press('Alt+t');
      await checkWorkspace(page, 'my_notes', notesId);
      assert.equal(await page.evaluate(() => tabState.tabs.filter(tab => tab.type === 'my_notes').length), 1);
      await page.reload();
      await checkWorkspace(page, 'my_notes', notesId);

      await page.evaluate(() => openCaseManagerTab());
      const caseId = await page.evaluate(() => tabState.activeTabId);
      const cases = page.frameLocator('.tab-page.active iframe');
      for (const width of [1470, 1160, 1024, 961]) {
        await page.setViewportSize({ width, height: 900 });
        await cases.locator('.table-cases .date-main').first().waitFor();
        const cells = await cases.locator('.table-cases tbody tr').first().evaluate(row => {
          const date = document.createRange();
          date.selectNodeContents(row.querySelector('.date-main'));
          const action = row.querySelector('.action-cell .actions');
          const scroll = row.closest('.table-x-scroll');
          return [date.getClientRects().length, action.scrollWidth <= action.clientWidth + 1,
            scroll.scrollWidth <= scroll.clientWidth + 2];
        });
        assert.deepEqual(cells, [1, true, true], 'case fields at width ' + width);
      }
      await page.setViewportSize({ width: 1440, height: 900 });
      const frame = page.frameLocator('iframe[src^="/case-manager"]');
      await frame.locator('[data-tab="todos"]').first().click();
      await page.waitForFunction(() => tabState.tabs.find(t => t.id === tabState.activeTabId)?.data?.pageLabel === '待办事项');
      await page.reload();
      await checkWorkspace(page, 'case_manager', caseId);
      await frame.locator('[data-tab="todos"].active').first().waitFor();
      await checkDesktopTabBar(page);
      await capture('stella-case-manager.png');

      // A different window writing the persistent fallback must not switch
      // this window's page on reload.
      const other = await context.newPage();
      await other.goto(origin + '/');
      await other.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
      await other.evaluate(() => goToMainView());
      await other.close();
      await page.goto(origin + '/?native-shell=1&reload=100');
      await checkWorkspace(page, 'case_manager', caseId);
      await frame.locator('[data-tab="todos"].active').first().waitFor();

      const casePage = page.frames().find(item => new URL(item.url()).pathname === '/case-manager');
      await casePage.evaluate(async () => {
        switchTab('cases');
        await openDetail('cases', 901);
      });
      await frame.locator('#drawer').getByText('匿名示例案件', { exact: true }).first().waitFor();
      await page.reload();
      await checkWorkspace(page, 'case_manager', caseId);
      await frame.locator('#drawer').getByText('匿名示例案件', { exact: true }).first().waitFor();

      for (const [type, key] of [
        ['ai_ask', 'ask_history_global__chat_fixture'],
        ['case_ai', 'ask_history_case_database__chat_fixture'],
      ]) {
        await page.evaluate(type => {
          if (type === 'case_ai') openCaseAiPanel();
          else { askContext = null; openAskPanel(); }
        }, type);
        await page.waitForFunction(key => askHistoryCache.has(key), key);
        await page.locator('#ask-history-list .ask-history-entry').filter({ hasText: '匿名测试问题' }).click();
        await page.evaluate(() => { selectAskHistoryTab('cases'); toggleAskHistorySidebar(false); });
        const id = await page.evaluate(() => tabState.activeTabId);
        const openTabs = await page.evaluate(() => tabState.tabs.map(tab => tab.id));
        await expectRailWidth(page);
        await capture(type === 'case_ai' ? 'stella-case-ai.png' : 'stella-ai-enhance.png');
        await rail(page, 'home').hover();
        await page.getByRole('tooltip', { name: '返回首页' }).waitFor();
        assert.ok(await page.evaluate(() => {
          const tip = document.querySelector('#work-sidebar-tooltip').getBoundingClientRect();
          const heading = document.querySelector('.tab-page.active .ask-panel-head-left').getBoundingClientRect();
          return tip.left >= heading.right;
        }), 'the home tooltip must clear the AI header controls');
        if (type === 'case_ai') {
          await page.setViewportSize({ width: 1024, height: 540 });
          await page.evaluate(() => setThemeMode('dark'));
          await rail(page, 'stats').focus();
          await page.keyboard.press('Tab');
          await page.getByRole('tooltip', { name: '设置' }).waitFor();
          await capture('stella-case-ai-dark.png');
          await page.keyboard.press('Escape');
          assert.equal(await page.evaluate(() => tabState.activeTabId), id);
          await page.evaluate(() => setThemeMode('light'));
          await page.setViewportSize({ width: 1440, height: 900 });
        }
        await page.locator('#ask-input').fill('未发送的匿名草稿');
        await page.reload();
        await checkAiPosition(page, type, id, key);
        await expectRailWidth(page);
        assert.deepEqual(await page.evaluate(() => tabState.tabs.map(tab => tab.id)), openTabs);
        assert.equal(await page.locator('#ask-input').inputValue(), '未发送的匿名草稿');
        // Each AI tab reloads in turn, so the second page already has a new timestamp.
        const previousReload = new URL(page.url()).searchParams.get('reload');
        await Promise.all([
          page.waitForURL(url => url.searchParams.has('reload') && url.searchParams.get('reload') !== previousReload),
          page.keyboard.press('Alt+Meta+r'),
        ]);
        await checkAiPosition(page, type, id, key);
        assert.equal(new URL(page.url()).searchParams.get('native-shell'), '1');

        await page.evaluate(() => createNewAskConversation());
        const emptyKey = await page.evaluate(() => getAskHistoryKey(askContext));
        assert.notEqual(emptyKey, key);
        await page.reload();
        await checkWorkspace(page, type, id);
        await page.waitForFunction(emptyKey => getAskHistoryKey(askContext) === emptyKey
          && askHistoryCache.has(emptyKey) && askHistoryCache.get(emptyKey).length === 0, emptyKey);

        await page.evaluate(() => closeTab(tabState.activeTabId));
        await page.reload();
        await page.waitForFunction(id => typeof appStartupComplete !== 'undefined' && appStartupComplete && !tabState.tabs.some(tab => tab.id === id), id);
      }

      await page.evaluate(() => openCourtOnlineService(0, { kind: 'delivery' }));
      await expectRailWidth(page);
      const court = page.frameLocator('.tab-page.active iframe');
      await court.getByText('示例电子送达通知书', { exact: true }).waitFor();
      for (const width of [1470, 1024, 769, 390]) {
        await page.setViewportSize({ width, height: 900 });
        const layout = await court.locator('.court-filter-toolbar').evaluate(toolbar => {
          const total = toolbar.querySelector('.court-result-count');
          const range = document.createRange();
          range.selectNodeContents(total);
          const bounds = toolbar.getBoundingClientRect();
          const controls = [...toolbar.querySelectorAll('.court-search-controls > :not([hidden])')];
          return [range.getClientRects().length,
            controls.every(el => el.getBoundingClientRect().right <= bounds.right + 1),
            bounds.width > 0];
        });
        assert.deepEqual(layout, [1, true, true], 'court toolbar at width ' + width);
        const category = court.locator('#courtKindTabs [data-kind="cases"]').first();
        await category.focus();
        const submenu = court.locator('#courtCaseAjlbMenu');
        await submenu.waitFor();
        assert.ok(await submenu.evaluate(el => {
          const bounds = el.getBoundingClientRect();
          return bounds.left >= 0 && bounds.right <= innerWidth;
        }), 'court category submenu at width ' + width);
        await court.locator('#courtSearch').focus();
        if (width === 1470) await capture('stella-court-online.png');
      }
      await court.locator('#courtKindTabs [data-kind="readings"]').click();
      await court.locator('.court-reading-filters').waitFor();
      const caseTab = court.locator('#courtKindTabs [data-kind="cases"]');
      await caseTab.press('ArrowDown');
      await court.locator('#courtCaseAjlbMenu button:focus').waitFor();
      await page.keyboard.press('Escape');
      assert.equal(await caseTab.getAttribute('aria-expanded'), 'false');
      await caseTab.click();
      await court.locator('#courtKindTabs [data-kind="cases"].active').waitFor();
      assert.equal(await court.locator('#courtUnreadOnly').isVisible(), false);
      await court.locator('#courtKindTabs [data-kind="delivery"]').click();
      await court.locator('#courtUnreadOnly').waitFor();
      await court.locator('#courtAdvToggle').click();
      await court.locator('#coAsCaseNo:focus').waitFor();
      await court.locator('#courtAdvToggle').click();
      await court.locator('#courtAdvToggle').press('Tab');
      assert.equal(await court.locator('#courtAdvancedSearch :focus').count(), 0);
      await page.setViewportSize({ width: 1440, height: 900 });

      await page.setViewportSize({ width: 769, height: 844 });
      await page.evaluate(() => {
        openCaseFilesTab(901, '匿名示例案件');
        openCaseArchiveTab(901, '匿名示例案件');
        openAiApiManagerTab();
      });
      await page.waitForFunction(() => {
        const strip = document.querySelector('#tab-bar-tabs');
        const active = strip.querySelector(':scope > .tab-item.active');
        const tab = active?.getBoundingClientRect();
        const bar = strip.getBoundingClientRect();
        const actions = document.querySelector('.tab-bar-actions').getBoundingClientRect();
        return tab?.width && strip.scrollWidth > strip.clientWidth &&
          getComputedStyle(strip).overflowX === 'auto' &&
          tab.left >= bar.left - 1 && tab.right <= actions.left + 1;
      });
      await checkDesktopTabBar(page);
      assert.ok(await page.locator('#tab-bar-tabs').evaluate(strip => {
        const active = strip.querySelector('.tab-item.active');
        const tab = active.getBoundingClientRect();
        const previous = active.previousElementSibling.getBoundingClientRect();
        return document.elementFromPoint((previous.right + tab.left) / 2, tab.top + tab.height / 2) === strip;
      }), 'Trackpad scrolling between tabs should reach the strip after it scrolls');
      await page.setViewportSize({ width: 1440, height: 900 });

      await page.evaluate(() => goToMainView());
      const homeToggle = page.getByRole('button', { name: '切换侧边栏' });
      await homeToggle.click();
      await expectRailWidth(page);
      // The desktop collapsed preference must not squeeze the tablet drawer.
      for (const width of [768, 761]) {
        await page.setViewportSize({ width, height: 844 });
        await homeToggle.click();
        await page.waitForFunction(() => {
          const box = document.getElementById('sidebar').getBoundingClientRect();
          return box.left === 0 && box.width === innerWidth;
        });
        await page.getByRole('button', { name: '收起侧边栏' }).click();
        await page.waitForFunction(() => document.getElementById('sidebar').inert);
      }
      await page.setViewportSize({ width: 1440, height: 900 });
      await expectRailWidth(page);
      await page.reload();
      await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete && tabState.activeTabId === 'main');
      assert.equal(await page.locator('body').evaluate(el => el.classList.contains('sidebar-collapsed')), true);
      await page.evaluate(() => toggleSidebar());
      await page.reload();
      await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
      assert.equal(await page.locator('body').evaluate(el => el.classList.contains('sidebar-collapsed')), false);

      await page.evaluate(() => openSettingsModal('work-sidebar'));
      const switcher = page.getByRole('switch', { name: '收起时显示窄边栏' });
      if (!(await switcher.isVisible())) await page.getByRole('button', { name: '侧边栏', exact: true }).click();
      assert.equal(await switcher.getAttribute('aria-checked'), 'true');
      await capture('stella-sidebar-setting.png');
      await switcher.click();
      assert.equal(await switcher.getAttribute('aria-checked'), 'false');
      await page.evaluate(() => closeSettingsModal());
      await page.evaluate(() => openCaseManagerTab());
      await page.waitForFunction(() => document.querySelector('#sidebar').getBoundingClientRect().width === 0 &&
        document.querySelector('#tab-content-area').getBoundingClientRect().left === 0);
      await page.reload();
      await page.waitForFunction(() => appStartupComplete && tabState.activeTabId !== 'main');
      assert.equal(await rail(page, 'home').isVisible(), false);
      await page.evaluate(() => goToMainView());
      await homeToggle.click();
      await page.waitForFunction(() => document.querySelector('#sidebar').getBoundingClientRect().width === 0);
      await homeToggle.click();
      await page.waitForFunction(() => document.querySelector('#sidebar').getBoundingClientRect().width >= 239);
      await page.evaluate(() => openSettingsModal('work-sidebar'));
      if (!(await switcher.isVisible())) await page.getByRole('button', { name: '侧边栏', exact: true }).click();
      await switcher.click();
      await page.evaluate(() => closeSettingsModal());

      await page.evaluate(() => openToolsMenu());
      const gear = page.locator('#tools-popup').getByRole('button', { name: '打开设置' });
      const pencil = page.locator('#tools-popup').getByRole('button', { name: '编辑效率中心入口' });
      await pencil.waitFor();
      assert.ok((await gear.boundingBox()).x < (await pencil.boundingBox()).x);
      await gear.press('Enter');
      await page.locator('#settings-modal-overlay.open').waitFor();
      assert.equal(await page.locator('#tools-popup').getAttribute('aria-hidden'), 'true');

      await page.evaluate(() => { closeSettingsModal(); goToMainView(); });
      for (const width of [1024, 820]) {
        await page.setViewportSize({ width, height: 670 });
        await page.locator('.assist-island-trigger').click();
        await page.locator('#tools-popup [data-tool-id="invoice_center"]').click();
        await page.locator('.tab-page.active iframe.invoice-center-frame').waitFor();
        await page.evaluate(() => goToMainView());
      }
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.evaluate(() => openInvoiceCenterTab());
      const invoiceFrame = page.frameLocator('iframe.invoice-center-frame');
      assert.equal(await invoiceFrame.locator('#account-select').inputValue(), 'qq_mail');
      for (const [open, account] of [['openQqExmailTab', 'qq_exmail'], ['openNeteaseExmailTab', 'netease_exmail']]) {
        await page.evaluate(open => window[open](), open);
        await page.frameLocator('.tab-page.active iframe.qq-mail-frame').locator('#invoice-center-btn').click();
        await page.waitForFunction(account => document.querySelector('.tab-page.active iframe.invoice-center-frame')
          ?.contentDocument?.getElementById('account-select')?.value === account, account);
        assert.equal(await page.locator('iframe.invoice-center-frame').count(), 1);
      }

      await page.evaluate(() => openPowerAttorneyTab(901));
      const activeDocument = page.locator('.tab-page.active iframe');
      const draft = page.frameLocator('.tab-page.active iframe').locator('#lawyerInput');
      await draft.fill('匿名文书草稿');
      const firstTab = await activeDocument.evaluate(frame => frame.closest('.tab-page').id);
      await page.evaluate(() => openPowerAttorneyTab(902));
      assert.match(await activeDocument.getAttribute('src'), /[?&]case_id=902(?:&|$)/);
      assert.equal(await draft.inputValue(), '');
      await page.evaluate(() => openPowerAttorneyTab(901));
      assert.equal(await activeDocument.evaluate(frame => frame.closest('.tab-page').id), firstTab);
      assert.equal(await draft.inputValue(), '匿名文书草稿');
      assert.equal(await page.locator('iframe[src*="/power-attorney-generator?"]').count(), 2);

      const mobile = await context.newPage();
      await mobile.setViewportSize({ width: 390, height: 844 });
      await mobile.goto(origin + '/');
      await mobile.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
      await mobile.evaluate(() => toggleSidebar());
      await mobile.reload();
      await mobile.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete && document.body.classList.contains('mobile-sidebar-open'));
      await mobile.evaluate(() => closeMobileSidebar());
      await mobile.reload();
      await mobile.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
      assert.equal(await mobile.locator('body').evaluate(el => el.classList.contains('mobile-sidebar-open')), false);

      await mobile.evaluate(() => openArticleInTab(42, '合同审查要点'));
      assert.equal(await rail(mobile, 'settings').isVisible(), false);
      const drawer = mobile.getByRole('button', { name: '打开工作区导航' });
      assert.equal(await mobile.locator('#sidebar').evaluate(el => el.inert), true);
      await drawer.click();
      assert.equal(await drawer.getAttribute('aria-expanded'), 'true');
      await mobile.getByRole('button', { name: '管理目录' }).click();
      await mobile.getByRole('dialog', { name: '目录管理' }).waitFor();
      assert.equal(await mobile.locator('#sidebar').evaluate(el => el.inert), true);
      await mobile.keyboard.press('Escape');
      await mobile.getByRole('dialog', { name: '目录管理' }).waitFor({ state: 'hidden' });
      await mobile.waitForFunction(() => document.activeElement?.id === 'work-sidebar-mobile-toggle');
      await drawer.click();
      assert.equal(await drawer.getAttribute('aria-expanded'), 'true');
      if (previews) await mobile.screenshot({ path: path.join(previews, 'stella-mobile-drawer.png') });
      await mobile.locator('#sidebar-nav [data-view="notes"]').click();
      await mobile.locator('.tab-page.active[data-tab-type="my_notes"]').waitFor();
      assert.equal(await mobile.locator('#sidebar').evaluate(el => el.classList.contains('mobile-open')), false);

      await mobile.evaluate(() => openArticleInTab(42, '合同审查要点'));
      await mobile.setViewportSize({ width: 768, height: 844 });
      assert.equal(await drawer.isVisible(), true);
      await drawer.click();
      await mobile.getByRole('button', { name: '收起侧边栏' }).click();
      await mobile.setViewportSize({ width: 769, height: 844 });
      await expectRailWidth(mobile);
      assert.equal(await drawer.isVisible(), false);

      await checkLaunchStorage(browser);
      console.log(name + ': workspace, case details, AI history, navigation layout and reload passed');
      await context.close();
    } finally {
      await browser.close();
    }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
