/* Real page styles with anonymous API data and isolated Playwright profiles. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium, webkit} = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '..', 'frontend');
const clients = Array.from({length: 96}, (_, index) => ({
  id: index + 1,
  name: `匿名客户${String(index + 1).padStart(3, '0')}有限公司`,
  client_type: '单位',
  identity_code: `ANONYMOUS${String(index + 1).padStart(9, '0')}`,
}));
const pages = [
  'business-approval-generator',
  'power-attorney-generator',
  'rep-identity-cert-generator',
  'suohan-generator',
  'document-bundle-generator',
  'case-manager',
];

function routeFixture(route) {
  const url = new URL(route.request().url());
  if (url.hostname !== 'stella.test') return route.abort();
  if (url.pathname.startsWith('/api/')) {
    return route.fulfill({json: {items: url.pathname === '/api/case-manager/clients' ? clients : []}});
  }
  const relative = url.pathname.startsWith('/static/')
    ? url.pathname.slice('/static/'.length)
    : `${url.pathname.slice(1)}.html`;
  const file = path.resolve(root, relative);
  if (!file.startsWith(root + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
    return route.fulfill({status: 404, body: ''});
  }
  const type = {'.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'text/javascript',
    '.json': 'application/json'}[path.extname(file)] || 'application/octet-stream';
  return route.fulfill({path: file, contentType: type});
}

async function checkLayout(menu) {
  const layout = await menu.evaluate(element => {
    const bounds = element.getBoundingClientRect();
    return [...element.querySelectorAll('.apex-client-picker-sort, .apex-client-picker-total')].map(el => {
      const rect = el.getBoundingClientRect();
      const range = document.createRange();
      range.selectNodeContents(el);
      return {
        text: el.textContent.trim(), left: rect.left, right: rect.right,
        top: rect.top, bottom: rect.bottom, lines: range.getClientRects().length,
        clipped: el.scrollWidth > el.clientWidth + 1 || rect.left < bounds.left - 1 || rect.right > bounds.right + 1,
      };
    });
  });
  assert.deepEqual(layout.map(item => item.text), ['常用优先', '名称', '最近更新', '共 96 位客户']);
  for (const item of layout) {
    assert.equal(item.lines, 1, JSON.stringify(item));
    assert.equal(item.clipped, false, JSON.stringify(item));
  }
  for (let index = 1; index < layout.length; index++) {
    const a = layout[index - 1], b = layout[index];
    assert.ok(!(a.right > b.left + 1 && a.bottom > b.top + 1), JSON.stringify([a, b]));
  }
}

async function checkPage(browser, pageName) {
  const page = await browser.newPage({viewport: {width: 1440, height: 900}, serviceWorkers: 'block'});
  try {
    await page.route('**/*', routeFixture);
    await page.addInitScript(() => {
      localStorage.setItem('apex.clientPicker.recent', JSON.stringify(['匿名客户001有限公司']));
    });
    await page.goto(`http://stella.test/${pageName}`, {waitUntil: 'domcontentloaded'});
    let input;
    if (pageName === 'case-manager') {
      await page.waitForFunction(() => window.ApexClientPicker && window.ApexAPI);
      await page.evaluate(items => {
        const input = document.createElement('input');
        input.id = 'client-layout-fixture';
        input.className = 'input';
        const menu = document.createElement('div');
        menu.className = 'lookup-results';
        document.body.prepend(input, menu);
        ApexClientPicker.attach({input, menu, items});
      }, clients);
      input = page.locator('#client-layout-fixture');
    } else {
      input = page.locator('#clientInput');
      await page.waitForFunction(() => window.ApexClientPicker && ApexClientPicker.forInput('#clientInput'));
    }
    const menu = page.locator('.apex-client-picker-menu.is-open');
    for (const width of [1440, 1024]) {
      await page.setViewportSize({width, height: width === 1440 ? 900 : 768});
      for (const dark of [false, true]) {
        await page.evaluate(value => {
          document.documentElement.classList.toggle('dark-mode', value);
          document.body.classList.toggle('dark-mode', value);
        }, dark);
        for (const fieldWidth of [200, 270, 400]) {
          await input.evaluate((el, value) => { el.style.width = `${value}px`; }, fieldWidth);
          await input.click();
          await menu.locator('.apex-client-picker-sort').first().waitFor();
          try {
            await checkLayout(menu);
          } catch (error) {
            error.message = `${pageName} viewport=${width} dark=${dark} field=${fieldWidth}: ${error.message}`;
            throw error;
          }
          if (process.env.STELLA_CLIENT_PICKER_SCREENSHOT && pageName === 'business-approval-generator' &&
              width === 1440 && !dark && fieldWidth === 270) {
            await menu.screenshot({path: process.env.STELLA_CLIENT_PICKER_SCREENSHOT});
          }
          await page.keyboard.press('Escape');
        }
      }
    }

    await input.click();
    await menu.getByRole('button', {name: '名称', exact: true}).click();
    assert.equal(await menu.getByRole('button', {name: '名称', exact: true}).getAttribute('aria-pressed'), 'true');
    await menu.getByRole('button', {name: '常用优先', exact: true}).click();
    assert.equal(await menu.locator('.apex-client-picker-group-label.is-recent').innerText(), '最近使用');
    await input.fill('匿名客户002');
    const option = menu.getByRole('option', {name: /匿名客户002有限公司/});
    await option.waitFor();
    await option.click();
    if (pageName === 'suohan-generator') {
      assert.equal(await option.getAttribute('aria-selected'), 'true');
    } else {
      await menu.waitFor({state: 'hidden'});
      assert.equal(await input.inputValue(), '匿名客户002有限公司');
    }
  } finally {
    await page.close();
  }
}

(async () => {
  for (const engine of [chromium, webkit]) {
    const executablePath = process.env[`STELLA_TEST_${engine.name().toUpperCase()}`];
    if (executablePath) assert.ok(path.resolve(executablePath).split(path.sep).includes('ms-playwright'));
    const browser = await engine.launch({headless: true, ...(executablePath ? {executablePath} : {})});
    try {
      for (const pageName of pages) await checkPage(browser, pageName);
      console.log(`${engine.name()}: ${pages.length} client picker pages passed`);
    } finally {
      await browser.close();
    }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
