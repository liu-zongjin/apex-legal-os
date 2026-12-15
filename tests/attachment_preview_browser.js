// Standalone, fully intercepted browser check. Use --webkit to exercise WebKit.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium, webkit } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '..', 'frontend');
const origin = 'http://attachment-preview.test';
const court = '/api/case-manager/court-online';
const mail = '/api/qq-mail/mails/71';
const scope = { account_scope: 'example-account', cache_scope: 'example-folder-generation' };
const summary = { uid: '71', date: '2026-10-01 12:00', from: 'sender@example.test', subject: '示例通知', read: true, attachment_count: 4 };
const filename = '示例文件与附表'.repeat(12) + '.pdf';
const delivery = {
  id: 12, kind: 'delivery', title: '示例电子送达', unread: true, delivery_status: '1',
  linked_case_id: 18, attachments: [{ id: 59, filename, extension: 'pdf' }],
};
const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=', 'base64');
const previews = [], writes = [], errors = [];

async function serve(route) {
  const req = route.request(), url = new URL(req.url()), name = url.pathname;
  // WebKit also intercepts the local object URL created from the image response.
  if (url.protocol === 'blob:') return route.continue();
  if (url.origin !== origin) return route.abort();
  if (name === '/qq-mail' || name === '/case-manager') return route.fulfill({ path: path.join(root, name.slice(1) + '.html') });
  if (name.startsWith('/static/')) {
    const file = path.resolve(root, name.slice('/static/'.length));
    if (file.startsWith(root + path.sep) && fs.existsSync(file)) return route.fulfill({ path: file });
  }
  if (!name.startsWith('/api/')) return route.fulfill({ status: 404 });
  if (req.method() !== 'GET' && [court, mail, '/api/download-center/'].some(prefix => name.startsWith(prefix))) writes.push(name);
  if (name.endsWith('/preview')) {
    previews.push({ name, method: req.method(), query: Object.fromEntries(url.searchParams) });
    if (name === mail + '/attachments/7/preview') return route.fulfill({ contentType: 'text/plain; charset=utf-8', body: '示例正文 <b>原样显示</b>' });
    if (name === mail + '/attachments/9/preview') return route.fulfill({ status: 415, json: { detail: '示例格式暂不支持预览' } });
    return route.fulfill({ contentType: 'image/png', headers: { 'X-Preview-Pages': '2', 'X-Preview-Id': 'sample-preview' }, body: png });
  }
  let json = { items: [], total: 0 };
  if (name.endsWith('/session-status')) json = { server_reachable: true, authenticated: true };
  if (name === '/api/mcp-servers') json = { servers: [{ id: 'netease_exmail', usable: true }] };
  if (name === '/api/qq-mail/status') json = { ok: true, total: 1, latency_ms: 100, account_scope: scope.account_scope };
  if (name === '/api/qq-mail/team-labels') json = { members: [], assignments: {} };
  if (name === '/api/qq-mail/mails') json = { ...scope, mails: [summary] };
  if (name === mail) json = { ...scope, ...summary, folder: 'inbox', body: '匿名正文', attachments: [
    { id: '3', filename, size: 4321 }, { id: '7', filename: '摘录.docx', size: 128 }, { id: '9', filename: '示例.zip', size: 64 },
    { id: '10', filename: '大文件.pdf', size: 51 * 1024 * 1024 },
  ] };
  if (name === court + '/status') json = { record_count: 1, delivery_count: 1, credentials_configured: true };
  if (name === court + '/records') json = { items: [delivery], total: 1 };
  if (name.startsWith('/api/download-center/')) json = { id: 'example', status: 'completed' };
  return route.fulfill({ json });
}

async function check(page) {
  const mask = page.locator('.apex-preview-mask'), dialog = mask.locator('[role="dialog"]');
  const close = dialog.locator('[aria-label="关闭预览"]');
  const imageReady = () => page.waitForFunction(() => document.querySelector('.apex-preview-mask img')?.naturalWidth === 1);
  const mailURL = origin + '/qq-mail?account=netease_exmail';
  await page.goto(mailURL);
  await page.locator('.mail-open').click();
  const check = page.locator('.detail-attachment-check').first();
  await check.uncheck();
  assert.equal(previews.length, 0);
  const names = page.locator('.attachment-name');
  await names.first().click();
  await imageReady();
  const initialWidth = await dialog.locator('img').evaluate(img => img.clientWidth);
  await dialog.getByRole('button', {name: '放大'}).click();
  assert.ok(await dialog.locator('img').evaluate(img => img.clientWidth) > initialWidth);
  await dialog.locator('[aria-label="下一页"]').click();
  await dialog.locator('[aria-label="上一页"]:enabled').waitFor();
  assert.equal(previews.length, 2);
  for (const { name, method, query } of previews) {
    assert.equal(name, mail + '/attachments/3/preview');
    assert.equal(method, 'GET');
    assert.equal(query.account, 'netease_exmail');
    assert.equal(query.folder, 'inbox');
    assert.equal(query.cache_scope, scope.cache_scope);
  }
  assert.equal(previews[1].query.page, '2');
  assert.equal(previews[1].query.preview_id, 'sample-preview');
  await page.keyboard.press('Escape');
  await mask.waitFor({ state: 'detached' });
  assert.equal(await check.isChecked(), false);
  assert.ok(await names.first().evaluate(el => document.activeElement === el));
  await names.nth(1).press('Enter');
  assert.equal(await dialog.locator('pre').textContent(), '示例正文 <b>原样显示</b>');
  await close.click();
  await names.nth(2).click();
  await mask.locator('[role="status"]').filter({ hasText: '暂不支持预览' }).waitFor();
  await dialog.getByRole('button', {name: '下载原件'}).click();
  await page.locator('.ad-modal-mask [data-cancel]').click();
  await names.nth(3).click();
  await mask.locator('[role="status"]').filter({ hasText: '超过 50 MB' }).waitFor();
  await mask.click({position: {x: 5, y: 5}});
  await mask.waitFor({state: 'detached'});
  assert.equal(page.url(), mailURL);
  assert.equal(await page.locator('.ad-modal-mask').count(), 0);
  await page.locator('.detail-attachment-download').first().click();
  await page.locator('.ad-modal-mask [data-cancel]').click();
  assert.equal(previews.length, 4);

  const courtURL = origin + '/case-manager?mode=court-online';
  await page.goto(courtURL);
  const card = page.locator('#court-record-12'), details = page.locator('#courtOnlineDetailModal');
  await card.locator('.court-file-ext').click();
  await imageReady();
  await dialog.locator('[data-page]').fill('2');
  await dialog.locator('[data-page]').press('Enter');
  await dialog.locator('[aria-label="上一页"]:enabled').waitFor();
  assert.equal(previews.at(-1).query.page, '2');
  assert.equal(await details.count(), 0, 'preview must not activate the parent record');
  await close.click();
  await card.getByText('查看详情', { exact: true }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.evaluate(() => document.documentElement.classList.add('dark-mode'));
  await details.locator('.court-file-name').click();
  await imageReady();
  assert.ok(await dialog.evaluate(el => {
    const box = el.getBoundingClientRect();
    return box.left >= 0 && box.right <= innerWidth && box.top >= 0 && box.bottom <= innerHeight && el.scrollWidth <= el.clientWidth + 1;
  }), 'long title fits narrow preview');
  await page.keyboard.press('Escape');
  await mask.waitFor({ state: 'detached' });
  assert.ok(await details.isVisible());
  assert.equal(page.url(), courtURL);
  assert.deepEqual(previews.slice(4).map(item => item.name), Array(3).fill(court + '/attachments/59/preview'));
  assert.deepEqual(writes, [], 'preview must keep read, download and archive state untouched');
  await Promise.all([page.waitForResponse('**/download-center/court-jobs'),
    details.locator('.court-file-btn[aria-label^="下载"]').click()]);
  await Promise.all([page.waitForResponse('**/attachments/59/archive'),
    details.locator('.court-file-btn[aria-label^="归档"]').click()]);
  assert.deepEqual(writes, ['/api/download-center/court-jobs', court + '/attachments/59/archive']);
  assert.equal(previews.length, 7);
  assert.deepEqual(errors, []);
}

(async () => {
  const useWebKit = process.argv.includes('--webkit');
  const executablePath = useWebKit ? process.env.STELLA_TEST_WEBKIT_PATH : process.env.STELLA_CHROME_EXECUTABLE;
  if (executablePath) {
    const bundled = useWebKit ? /\/ms-playwright\/webkit-\d+\/pw_run\.sh$/ : /\/ms-playwright\/chromium_headless_shell-\d+\/[^/]+\/chrome-headless-shell$/;
    assert.match(fs.realpathSync(executablePath), bundled, 'Use only a bundled Playwright browser');
  }
  const browser = await (useWebKit ? webkit : chromium).launch({ executablePath, headless: true });
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, serviceWorkers: 'block', reducedMotion: 'reduce' });
    await context.route('**/*', serve);
    const page = await context.newPage();
    page.setDefaultTimeout(6000);
    page.on('pageerror', error => errors.push(error.message));
    page.on('popup', () => errors.push('Unexpected popup'));
    page.on('download', () => errors.push('Unexpected browser download'));
    try {
      await check(page);
    } catch (error) {
      console.error({previews, writes, errors, status: await page.locator('.apex-preview-mask [role=status]').allTextContents()});
      throw error;
    }
    console.log('Attachment preview OK', browser.browserType().name());
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
