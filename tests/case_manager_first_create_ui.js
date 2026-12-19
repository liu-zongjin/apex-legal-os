const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium, webkit } = require('playwright');
const root = path.resolve(__dirname, '..');

async function fixture(browser, width) {
  const context = await browser.newContext({
    viewport: { width, height: 900 }, userAgent: 'LegalKB-NativeShell Fixture',
    serviceWorkers: 'block', reducedMotion: 'reduce',
  });
  let releaseResponse;
  let requestArrived;
  const requestStarted = new Promise(resolve => { requestArrived = resolve; });
  const collectionRequests = [];
  const cases = Array.from({ length: 40 }, (_, index) => ({
    id: index + 1, title: `匿名测试案件 ${index + 1}`, current_stage: '一审',
    updated_at: '2026-11-24T12:00:00+08:00', pinned: index < 3,
  }));
  await context.route('**/*', async route => {
    const { pathname, searchParams } = new URL(route.request().url());
    if (pathname === '/case-manager') return route.fulfill({
      contentType: 'text/html; charset=utf-8', body: fs.readFileSync(path.join(root, 'frontend/case-manager.html')),
    });
    if (pathname.startsWith('/static/')) {
      const file = path.join(root, 'frontend', pathname.slice(8));
      if (!fs.existsSync(file)) return route.fulfill({ status: 404, body: '' });
      const ext = path.extname(file);
      return route.fulfill({
        contentType: ext === '.css' ? 'text/css' : ext === '.js' ? 'text/javascript' : 'application/json',
        body: fs.readFileSync(file),
      });
    }
    if (pathname === '/api/pwa/session-status') return route.fulfill({
      json: { server_reachable: true, authenticated: true, shell_version: 'fixture' },
    });
    if (pathname === '/api/case-manager/first-click-fixture') {
      requestArrived();
      await new Promise(resolve => { releaseResponse = resolve; });
      return route.fulfill({ json: { items: [] } });
    }
    if (pathname === '/api/case-manager/cases') {
      const status = searchParams.get('status');
      if (status) collectionRequests.push(status);
      const rows = status ? [{ id: 77, title: '历史记录' }] : cases;
      const items = rows.filter(row => row.title.includes(searchParams.get('q') || ''));
      return route.fulfill({ json: { items, total: items.length } });
    }
    if (pathname.startsWith('/api/')) return route.fulfill({
      json: pathname.endsWith('/offline-snapshot')
        ? { version: 1, cases: [], todos: [], hearings: [], preservations: [], appeals: [], options: {} }
        : { ok: true, items: [], counts: {} },
    });
    return route.fulfill({ status: 404, body: '' });
  });
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('http://stella.test/case-manager', { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => window.__apexCaseManagerInteractive === true);
  return { context, page, errors, collectionRequests, requestStarted, release: () => releaseResponse() };
}

async function backgroundRefreshDuringClick(page, target, requestStarted, release) {
  // A real case API completion updates the offline status and top action while
  // the user's pointer is held down, as can happen during first-page startup.
  await page.evaluate(() => {
    window.__firstClickRefreshDone = false;
    void api('/api/case-manager/first-click-fixture').then(() => { window.__firstClickRefreshDone = true; });
  });
  await requestStarted;
  const box = await page.locator(target).boundingBox();
  assert.ok(box, `${target} is visible`);
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  release();
  await page.waitForFunction(() => window.__firstClickRefreshDone === true);
  await page.mouse.up();
}

async function checkEditPosition(page, width) {
  const desktop = width > 900;
  const scroller = page.locator(desktop ? '.case-list-table-wrap .table-x-scroll' : '.case-list-table-wrap');
  const enter = page.getByRole('button', { name: desktop ? '编辑列表' : '编辑', exact: true });
  const finish = page.getByRole('button', { name: desktop ? '完成编辑' : '完成', exact: true });
  await scroller.locator(desktop ? '.table-cases > tbody > tr' : '.mobile-record-cases').nth(39).waitFor({ state: 'attached' });
  const startingTop = await scroller.evaluate(node => { node.scrollTop = 650; return node.scrollTop; });
  assert.ok(startingTop > 0, 'the fixture must have enough rows to scroll');
  await enter.click();
  await finish.waitFor();
  assert.ok(Math.abs(await scroller.evaluate(node => node.scrollTop) - startingTop) <= 1, 'entering edit mode preserves scroll');
  await finish.click();
  await enter.waitFor();
  assert.ok(Math.abs(await scroller.evaluate(node => node.scrollTop) - startingTop) <= 1, 'leaving edit mode preserves scroll');
}

async function checkCaseSearch({page, collectionRequests}, width) {
  const desktop = width > 900;
  const input = page.locator(desktop ? '[data-apex-page-search]' : '.mobile-filter-search');
  const row = desktop ? '.table-cases tr[data-stella-case-id]' : '.mobile-record-cases';
  const archive = page.locator('[data-collection="archived"]');
  const requests = collectionRequests.length;
  assert.equal(await page.locator('.collapsed-body > *').count(), 0);
  await input.fill('无匹配案件');
  await input.press('Enter');
  await page.locator('.table-wrap .empty').first().waitFor();
  assert.equal(await page.locator(row).count(), 0);
  await archive.locator('.collapsed-title-btn').click();
  await archive.getByText('历史记录').waitFor();
  await archive.locator('.collapsed-title-btn').click();
  assert.equal(await archive.locator('.collapsed-body > *').count(), 0);
  await input.press('Escape');
  await page.locator(row).nth(39).waitFor({state: 'attached'});
  assert.equal(await input.inputValue(), '');
  assert.equal(collectionRequests.length, requests, 'active search must not reload unrelated collections');
}

async function checkManualEntries(page) {
  const add = page.locator('#topAddBtn');
  const cancel = page.locator('#drawerFoot').getByRole('button', {name: '取消', exact: true});
  await page.evaluate(() => { closeEditor(); switchTab('judicialMessages'); });
  assert.equal(await add.getAttribute('aria-label'), '新增司法短信');
  await add.click();
  await page.locator('#jmImportText').fill('匿名短信草稿');
  await cancel.click();
  assert.equal(await page.evaluate(() => activeTab), 'judicialMessages');
  await page.evaluate(() => switchTab('caseCalendar'));
  assert.equal(await add.getAttribute('aria-label'), '新增日程');
  const month = await page.locator('.calendar-month').innerText();
  const options = page.locator('#calendarAddDropdown [role="menuitem"]');
  await add.press('Enter');
  await options.first().waitFor();
  assert.deepEqual(await options.allTextContents(), ['待办', '开庭', '财产保全', '上诉/异议期']);
  await page.keyboard.press('ArrowDown');
  assert.equal(await page.evaluate(() => document.activeElement.dataset.calendarAdd), 'hearings');
  await page.keyboard.press('Escape');
  assert.equal(await add.getAttribute('aria-expanded'), 'false');
  assert.equal(await page.evaluate(() => document.activeElement.id), 'topAddBtn');
  for (const option of await options.all()) {
    await add.click();
    const title = '新增' + await option.textContent();
    await option.click();
    await page.locator('#drawer.show').waitFor();
    assert.equal(await page.locator('#drawerTitle').textContent(), title);
    await cancel.click();
    assert.equal(await page.evaluate(() => activeTab), 'caseCalendar');
    assert.equal(await page.locator('.calendar-month').innerText(), month);
  }
  await page.evaluate(() => { state.offlineMode = true; updateTopAdd(); });
  assert.equal(await add.isDisabled(), true);
  await page.evaluate(() => switchTab('judicialMessages'));
  assert.equal(await add.isDisabled(), true);
  await page.evaluate(() => { state.offlineMode = false; updateTopAdd(); });
}

async function check(engine, name, width) {
  const browser = await engine.launch({
    headless: true,
    executablePath: engine === chromium ? process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH : process.env.STELLA_TEST_WEBKIT_PATH,
  });
  try {
    const f = await fixture(browser, width);
    await checkEditPosition(f.page, width);
    await checkCaseSearch(f, width);
    await backgroundRefreshDuringClick(f.page, '#topAddBtn', f.requestStarted, f.release);
    assert.equal(await f.page.locator('#drawer').evaluate(el => el.classList.contains('show')), true,
      `${name} ${width}: first click must open the new case drawer`);
    assert.equal(await f.page.locator('#drawerTitle').textContent(), '新建案件');
    await f.page.evaluate(() => closeEditor());
    await f.page.locator('#topAddBtn').focus();
    await f.page.keyboard.press('Enter');
    assert.equal(await f.page.locator('#drawer').evaluate(el => el.classList.contains('show')), true,
      `${name} ${width}: keyboard activation must still work`);
    await f.page.evaluate(() => { closeEditor(); switchTab('todos'); });
    assert.equal(await f.page.locator('#topAddBtn').getAttribute('aria-label'), '新建待办');
    await f.page.locator('#topAddBtn').click();
    assert.equal(await f.page.locator('#drawerTitle').textContent(), '新增待办');
    await checkManualEntries(f.page);
    await f.page.evaluate(() => { closeEditor(); switchTab('prepaidExpenses'); });
    assert.equal(await f.page.locator('#topAddBtn').getAttribute('aria-label'), '新增团队费用收支记录');
    await f.page.locator('#topAddBtn').click();
    assert.equal(await f.page.locator('#drawerTitle').textContent(), '新增收支记录');
    assert.deepEqual(f.errors, []);
    await f.context.close();

    if (width > 900) {
      const menu = await fixture(browser, width);
      await backgroundRefreshDuringClick(menu.page, '#topAddCaret', menu.requestStarted, menu.release);
      assert.equal(await menu.page.locator('#topAddCaret').getAttribute('aria-expanded'), 'true');
      await menu.page.getByRole('button', { name: '新建系列案件' }).waitFor({ state: 'visible' });
      await menu.page.keyboard.press('Escape');
      assert.equal(await menu.page.locator('#topAddCaret').getAttribute('aria-expanded'), 'false');
      assert.deepEqual(menu.errors, []);
      await menu.context.close();
    }
  } finally {
    await browser.close();
  }
}

(async () => {
  for (const [name, engine] of [['chromium', chromium], ['webkit', webkit]]) {
    for (const width of [1440, 600]) await check(engine, name, width);
  }
  console.log('case manager edit position, first-click and background refresh scenarios passed');
})().catch(error => { console.error(error); process.exit(1); });
