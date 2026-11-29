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
  await context.route('**/*', async route => {
    const pathname = new URL(route.request().url()).pathname;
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
  return { context, page, errors, requestStarted, release: () => releaseResponse() };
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

async function check(engine, name, width) {
  const browser = await engine.launch({
    headless: true,
    ...(engine === chromium ? { executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' } : {}),
  });
  try {
    const f = await fixture(browser, width);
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
  console.log('case manager first-click and background refresh scenarios passed');
})().catch(error => { console.error(error); process.exit(1); });
