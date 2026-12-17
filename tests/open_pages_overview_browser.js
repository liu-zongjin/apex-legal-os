// Isolated UI regression: real overview markup/rendering/CSS; anonymous tabs only.
const fs = require('fs'), path = require('path'), assert = require('assert');
const { chromium, webkit } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'frontend/index.html'), 'utf8');
const markup = html.slice(html.indexOf('  <div class="open-pages-overview"'), html.indexOf('  <!-- 设置 Modal -->'));
const source = fs.readFileSync(path.join(root, 'frontend/app.js'), 'utf8');
const tabTypes = source.slice(source.indexOf('const TAB_TYPES ='), source.indexOf('const SMART_HIBERNATION_KEY ='));
const caseSystem = source.slice(source.indexOf('const CASE_SYSTEM_LABEL ='), source.indexOf('// 已打开的效率工具'));
const overview = source.slice(source.indexOf('const openPagesOverviewKeyState ='), source.indexOf('function getCaseManagerTabForMessageSource('));
const bootstrap = `
  ${tabTypes}
  ${caseSystem}
  const TAB_ICONS = new Proxy({}, {get: () => '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="7"/></svg>'});
  const TOOLS_GROUP_ICON = '', COURT_ONLINE_TAB_TYPES = new Set(),
    KNOWLEDGE_CENTER_TAB_TYPES = new Set(), SETTINGS_TAB_TYPES = new Set();
  const tabState = { activeTabId: 'tool-0', tabs: [
    ...Array.from({length: 7}, (_, i) => ({id: 'tool-'+i, type: TAB_TYPES.SCANNER_INBOX, title: '测试工具 '+i})),
    {id: 'case-1', type: TAB_TYPES.CASE_MANAGER, data: {caseTitle: '测试案件甲'}},
    {id: 'case-2', type: TAB_TYPES.CASE_MANAGER, data: {caseTitle: '测试案件乙'}},
    {id: 'case-workspace', type: TAB_TYPES.CASE_WORKFLOWS, title: '测试案件丙 · 案件中台'}
  ]};
  function escapeHtml(value) { return String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
  function sortTabsByRecentView(tabs) { return tabs; }
  function hideAllTabGroupMenus() {}
  function renderOpenPagesCommandSideSetting() {}
  function switchTab(id) { tabState.activeTabId = id; }
  function closeTab(id) {
    tabState.tabs = tabState.tabs.filter(tab => tab.id !== id);
    renderOpenPagesOverview();
  }
  ${overview}
  initOpenPagesOverview();
`;

(async () => {
  const engine = process.env.STELLA_TEST_WEBKIT ? webkit : chromium;
  const browser = await engine.launch({headless: true, executablePath: process.env.STELLA_TEST_WEBKIT ? process.env.STELLA_TEST_WEBKIT_PATH : undefined});
  try {
    const page = await browser.newPage();
    await page.route('http://overview.test/**', async route => {
      const url = new URL(route.request().url());
      if (url.pathname === '/') return route.fulfill({contentType:'text/html', body:
        `<html><head><meta charset="utf-8"><link rel="stylesheet" href="/static/apex-design-tokens.css"><link rel="stylesheet" href="/static/style.css"><script src="/static/apex-page-lifecycle.js"></script></head><body>${markup}<script>${bootstrap}</script></body></html>`});
      const file = path.join(root, 'frontend', url.pathname.replace('/static/', ''));
      if (!fs.existsSync(file)) return route.fulfill({status:404, body:''});
      return route.fulfill({body:fs.readFileSync(file), contentType:file.endsWith('.css')?'text/css':file.endsWith('.js')?'text/javascript':'image/png'});
    });
    for (const size of [{width:1440,height:900}, {width:1024,height:768}]) {
      await page.setViewportSize(size);
      for (const reducedMotion of ['no-preference', 'reduce']) {
        await page.emulateMedia({reducedMotion});
        await page.goto('http://overview.test/');
        const fade = await page.evaluate(async native => {
          document.documentElement.classList.toggle('native-shell',native);
          const node = document.getElementById('open-pages-overview');
          const style = getComputedStyle(node);
          const startingVisibility = style.visibility;
          const opacityTransition = () => node.getAnimations().find(a=>a.transitionProperty==='opacity');
          openPagesOverview();
          const entering = opacityTransition();
          const active = style.pointerEvents;
          if (entering) await entering.finished;
          closeOpenPagesOverview();
          const leaving = opacityTransition();
          const inactive = style.pointerEvents;
          if (leaving) await leaving.finished;
          return [startingVisibility,active,inactive,!!entering,!!leaving,style.visibility];
        },size.width===1440);
        const normal = reducedMotion === 'no-preference';
        assert.deepEqual(fade,['hidden','auto','none',normal,normal,'hidden']);
        // Freeze animation before rendering: reproduces the original blank cards.
        await page.evaluate(() => { document.documentElement.classList.add('apex-page-inactive'); openPagesOverview(); });
        const caseCategory = page.locator('[data-overview-category="case-manager"]');
        const workflowCard = page.locator('[data-overview-tab-id="case-workspace"]');
        assert.equal(await caseCategory.locator('span').textContent(), '案件系统');
        assert.equal(await caseCategory.locator('small').textContent(), '3');
        for (const dark of [false, true]) {
          await page.evaluate(value => document.body.classList.toggle('dark-mode', value), dark);
          for (const [category, count] of [['case-manager',3], ['tools',7]]) {
            await page.locator(`[data-overview-category="${category}"]`).click();
            assert.equal(await workflowCard.count(), category === 'case-manager' ? 1 : 0);
            const cards = await page.locator('.open-page-card').evaluateAll(nodes => nodes.map(node => {
              const style = getComputedStyle(node), rect = node.getBoundingClientRect();
              return {opacity:style.opacity, width:rect.width, height:rect.height};
            }));
            assert.equal(cards.length, count);
            assert(cards.every(card => Number(card.opacity) === 1 && card.width > 100 && card.height > 100), JSON.stringify(cards));
            const viewport = await page.locator('#open-pages-overview-grid').evaluate(node => {
              const r = node.getBoundingClientRect(); return {height:r.height, bottom:r.bottom};
            });
            assert(viewport.height > 200 && viewport.bottom <= size.height, JSON.stringify(viewport));
          }
        }
        await page.addStyleTag({content:'.open-page-card {animation:none!important}'});
        for (let i = 0; i < 20; i++) {
          await page.evaluate(() => {closeOpenPagesOverview(); openPagesOverview();});
        }
        // Delayed close cleanup must not erase a newly opened overview.
        await page.waitForTimeout(260);
        assert.equal(await page.locator('.open-page-card').count(), 7);
        assert.equal(await page.locator('.open-page-card').first().evaluate(node => getComputedStyle(node).opacity), '1');
        if (process.env.STELLA_OVERVIEW_QA_OUTPUT) {
          fs.mkdirSync(process.env.STELLA_OVERVIEW_QA_OUTPUT, {recursive:true});
          await page.screenshot({path:path.join(process.env.STELLA_OVERVIEW_QA_OUTPUT, `overview-${size.width}-${reducedMotion}.png`)});
        }
      }
    }
    const overlay = page.locator('#open-pages-overview');
    const header = await overlay.locator('.open-pages-overview-header').boundingBox();
    const categories = await overlay.locator('#open-pages-overview-categories').boundingBox();
    const cards = overlay.locator('.open-page-card');
    const first = await cards.nth(0).boundingBox();
    const second = await cards.nth(1).boundingBox();
    for (const [label, x, y] of [
      ['outer backdrop', 4, 4],
      ['blank header', header.x + header.width / 2, header.y + header.height / 2],
      ['category bar padding', categories.x + 2, categories.y + categories.height / 2],
      ['gap between cards', (first.x + first.width + second.x) / 2, first.y + first.height / 2],
    ]) {
      await page.mouse.click(x, y);
      assert.equal(await overlay.getAttribute('aria-hidden'), 'true', label);
      assert.equal(await page.evaluate(() => tabState.activeTabId), 'tool-0', label);
      await page.evaluate(() => openPagesOverview());
    }

    const caseCategory = overlay.locator('[data-overview-category="case-manager"]');
    await caseCategory.locator('small').click();
    assert.equal(await overlay.getAttribute('aria-hidden'), 'false');
    assert.equal(await caseCategory.getAttribute('aria-selected'), 'true');
    await overlay.locator('[data-overview-close="case-2"]').click();
    assert.equal(await overlay.getAttribute('aria-hidden'), 'false');
    assert.equal(await overlay.locator('[data-overview-tab-id="case-2"]').count(), 0);
    await overlay.locator('[data-overview-tab-id="case-1"] strong').click();
    assert.equal(await overlay.getAttribute('aria-hidden'), 'true');
    await page.waitForFunction(() => tabState.activeTabId === 'case-1');
    console.log('Overview UI: blank-area dismissal, card actions, categories, repeated reopening, and layout passed');
  } finally { await browser.close(); }
})().catch(error => {console.error(error); process.exit(1);});
