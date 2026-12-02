// Anonymous, isolated browser regression for retained mailbox tabs.
const fs = require('fs'), path = require('path'), http = require('http'), assert = require('assert');
const { chromium } = require('playwright');

(async () => {
  const frontend = path.resolve('frontend');
  const row = (uid, date) => ({ uid, date, from: 'sender@example.test', subject: '测试邮件 ' + uid, read: true });
  let mails = Array.from({ length: 30 }, (_, i) => row(String(100 - i), '2026-10-19 09:00'));
  let requests = 0, failure = false, release = null, hold = true;
  let detailRelease = null, holdDetail = false;
  let statusRelease = null, holdStatus = false;
  let detail = row('103', '2026-10-20 16:00');
  let accountScope = 'anonymous-account-a', cacheScope = 'anonymous-folder-generation-a';
  let deleteRequests = 0;
  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url, 'http://localhost');
    const json = (body, status = 200) => { res.writeHead(status, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(body)); };
    if (url.pathname === '/qq-mail') {
      res.writeHead(200, { 'Content-Type': 'text/html' });
      return res.end(fs.readFileSync(process.env.MAIL_SYNC_HTML || path.join(frontend, 'qq-mail.html')));
    }
    if (url.pathname.startsWith('/static/')) {
      const file = path.join(frontend, path.basename(url.pathname));
      if (!fs.existsSync(file)) { res.writeHead(404); return res.end(); }
      res.writeHead(200, { 'Content-Type': file.endsWith('.js') ? 'text/javascript' : 'text/css' });
      return res.end(fs.readFileSync(file));
    }
    if (url.pathname === '/api/qq-mail/mails') {
      requests++;
      const result = failure ? { detail: '测试连接中断', account_scope: accountScope } : { mails: mails.slice(), account_scope: accountScope, cache_scope: cacheScope };
      const status = failure ? 502 : 200;
      if (hold) await new Promise(resolve => { release = resolve; });
      return json(result, status);
    }
    if (url.pathname === '/api/qq-mail/team-labels') return json({ members: [], assignments: {} });
    if (/^\/api\/qq-mail\/mails\/\d+$/.test(url.pathname)) {
      if (req.method === 'DELETE') { deleteRequests++; return json({ success: true }); }
      if (url.searchParams.get('cache_scope') !== cacheScope) return json({ detail: '邮箱文件夹已更改' }, 409);
      const identity = { uid:url.pathname.split('/').pop(), cache_scope: cacheScope, account_scope: accountScope };
      const response = url.searchParams.get('verify_cached') === 'true' ? { ...identity, cached_body_valid:true }
        : { ...detail, ...identity, body: '匿名正文', body_render_version: 2, attachments: [] };
      if (holdDetail) await new Promise(resolve => { detailRelease = resolve; });
      return json(response);
    }
    if (url.pathname === '/api/qq-mail/status') {
      if (holdStatus) await new Promise(resolve => { statusRelease = resolve; });
      return json({ ok: !failure, total: mails.length, latency_ms: 10, account_scope: accountScope });
    }
    return json({});
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({ headless: true, executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const visible = active => page.evaluate(active => window.postMessage({ type: 'apex:page-visibility', version: 1, active }, location.origin), active);
  const synced = () => page.waitForFunction(() => document.getElementById('cache-hint').textContent.startsWith('已同步'));
  const localURL = `http://127.0.0.1:${server.address().port}/qq-mail?account=netease_exmail`;
  async function waitForServer(predicate) {
    for (let attempt = 0; attempt < 300; attempt++) {
      if (predicate()) return;
      await new Promise(resolve => setTimeout(resolve, 10));
    }
    assert.fail('mail fixture did not receive its expected request');
  }
  try {
    await page.clock.install();
    await page.addInitScript(scope => {
      localStorage.setItem('qqmail_cache_v2_netease_exmail_inbox', JSON.stringify({
        mails: { '500': { uid:'500', subject:'旧账号未校验邮件' } }, order: ['500']
      }));
      // Reminder-opened detail plus an older complete orphan: neither was indexed.
      localStorage.setItem('qqmail_cache_v3_netease_exmail_inbox', JSON.stringify({
        scope, mails: { '100': { _detail: { subject: '先读正文' } }, '99': { uid: '99', subject: '已缓存摘要', date: '2026-10-19 09:00' } }, order: []
      }));
    }, cacheScope);
    await page.goto(localURL);
    await page.waitForFunction(() => document.getElementById('cache-hint').textContent.includes('正在首次同步'));
    assert.equal(await page.locator('.mail-item').count(), 0, 'unverified storage must not render while IMAP scope is pending');
    hold = false;
    await waitForServer(() => release);
    release();
    // Check recovery before any lifecycle sync: manual refresh used to leave both hidden.
    await page.waitForFunction(() => !document.getElementById('cache-hint').textContent.includes('正在'));
    assert.equal(await page.locator('.mail-item').count(), 30, 'existing cached mails must regain missing list entries');
    await synced();
    assert.equal(requests, 1);
    mails.unshift(row('101', '2026-10-20 12:40'));
    await page.clock.fastForward(60000);
    await page.locator('[data-uid="101"]').waitFor();
    assert.equal(await page.locator('.mail-item').first().getAttribute('data-uid'), '101');

    await visible(false);
    const beforeHidden = requests;
    mails.unshift(row('102', '2026-10-20 15:53'));
    await page.clock.fastForward(180000);
    assert.equal(requests, beforeHidden, 'inactive tabs must not poll');
    await visible(true);
    await page.locator('[data-uid="102"]').waitFor();
    assert.equal(await page.locator('.mail-item').first().getAttribute('data-uid'), '102');

    await page.locator('#mail-list').evaluate(list => { list.scrollTop = 140; });
    await page.clock.fastForward(60000);
    await synced();
    assert.equal(await page.locator('#mail-list').evaluate(list => list.scrollTop), 140);

    failure = true;
    await page.locator('#refresh-btn').click();
    await page.locator('#cache-hint').filter({ hasText: '同步失败' }).waitFor();
    assert.equal(await page.locator('.mail-item').count(), 32, 'failed sync must preserve cached mail');
    failure = false;
    hold = true;
    await page.clock.fastForward(60000);
    await page.waitForFunction(() => document.getElementById('cache-hint').textContent.includes('正在检查'));
    const beforeHeld = requests;
    await page.clock.fastForward(120000);
    assert.equal(requests, beforeHeld, 'automatic sync must not overlap');
    hold = false;
    release();
    await synced();

    // A reminder can open mail outside the loaded summary window. Its delayed
    // detail must merge with, rather than overwrite, a more recent list sync.
    holdDetail = true;
    await page.evaluate(scope => window.postMessage({ type: 'openHomeReminderMail', uid: '103', cache_scope: scope }, location.origin), cacheScope);
    await page.waitForRequest(request => request.url().includes('/api/qq-mail/mails/103'));
    mails.unshift(row('104', '2026-10-20 16:30'));
    await page.locator('#refresh-btn').click();
    await page.locator('[data-uid="104"]').waitFor();
    holdDetail = false;
    detailRelease();
    await page.locator('#detail-subject').filter({ hasText: '测试邮件 103' }).waitFor();
    await page.locator('#refresh-btn').click();
    await synced();
    await page.locator('[data-uid="103"]').waitFor();
    assert.equal(await page.locator('.mail-item').first().getAttribute('data-uid'), '104');
    assert.equal(await page.locator('.mail-item').count(), 34);
    assert.equal(await page.locator('[data-uid="500"]').count(), 0, 'legacy unscoped storage must be ignored');

    // Even a same-scope persisted body is checked online before rendering.
    holdDetail = true;
    detailRelease = null;
    const verifiedCacheRequest = page.waitForRequest(request => {
      const url = new URL(request.url());
      return url.pathname.endsWith('/mails/103') && url.searchParams.get('verify_cached') === 'true';
    });
    await page.locator('[data-uid="103"] .mail-open').click();
    await verifiedCacheRequest;
    await waitForServer(() => detailRelease);
    assert.equal(await page.locator('#detail-body-text').textContent(), '');
    holdDetail = false;
    detailRelease();
    await page.locator('#detail-body-text').filter({ hasText:'匿名正文' }).waitFor();

    // A late detail from the previous generation must not restore a reused UID.
    detail = row('105', '2026-10-20 17:00');
    mails.unshift(detail);
    await page.locator('#refresh-btn').click();
    await synced();
    holdDetail = true;
    detailRelease = null;
    const detailRequested = page.waitForRequest(request => request.url().includes('/api/qq-mail/mails/105'));
    await page.locator('[data-uid="105"] .mail-open').click();
    await detailRequested;
    await waitForServer(() => detailRelease);
    const previousScope = cacheScope;
    cacheScope = 'anonymous-folder-generation-b';
    detail = { ...detail, subject: '同 UID 的新邮件' };
    mails = [detail];
    await page.locator('#refresh-btn').click();
    await synced();
    holdDetail = false;
    detailRelease();
    assert.equal(await page.locator('.mail-item').count(), 1);
    assert.equal(await page.locator('#detail-content').isVisible(), false);
    await page.evaluate(scope => window.postMessage({ type: 'openHomeReminderMail', uid: '105', cache_scope: scope }, location.origin), previousScope);
    await page.locator('#toast').filter({ hasText: '邮件提醒已失效' }).waitFor();
    assert.equal(await page.locator('#detail-content').isVisible(), false);
    await page.locator('[data-uid="105"] .mail-open').click();
    await page.locator('#detail-subject').filter({ hasText: '同 UID 的新邮件' }).waitFor();

    // Deletion confirmation must also be tied to the scope visible when it opened.
    await page.locator('#delete-mail-btn').click();
    const confirmation = page.getByRole('dialog').getByRole('button', { name: '删除邮件' });
    await confirmation.waitFor();
    cacheScope = 'anonymous-folder-generation-c';
    await page.evaluate(() => document.getElementById('refresh-btn').click());
    await synced();
    await confirmation.click();
    assert.equal(deleteRequests, 0);
    assert.equal(await page.locator('#detail-content').isVisible(), false);

    // A newly configured mailbox can fail to connect. Its failed response must
    // still invalidate the prior account cache and fence a retained compose.
    await page.locator('#compose-btn').click();
    await page.locator('#compose-to').fill('original@example.test');
    accountScope = 'anonymous-account-b';
    failure = true;
    await page.evaluate(() => document.getElementById('list-btn').click());
    await page.locator('#cache-hint').filter({ hasText: '同步失败' }).waitFor();
    assert.equal(await page.locator('.mail-item').count(), 0);
    await page.locator('#compose-progress-label').filter({ hasText: '邮箱账号已切换' }).waitFor();
    assert.equal(await page.locator('#compose-send').isEnabled(), false);
    assert.equal(await page.locator('#compose-to').inputValue(), 'original@example.test');
    await page.locator('#compose-close').click();
    await page.locator('#compose-btn').click();
    assert.equal(await page.locator('#compose-to').inputValue(), '');

    // The first status may observe a new configuration before an older list
    // request finishes. The old response must never populate an empty tab.
    failure = false; hold = true; holdStatus = true;
    release = null; statusRelease = null;
    const startup = await browser.newPage();
    await startup.goto(localURL);
    await waitForServer(() => release && statusRelease);
    await startup.evaluate(() => {
      const list = document.getElementById('mail-list');
      window.listSnapshots = [];
      new MutationObserver(() => window.listSnapshots.push(list.textContent)).observe(list, { childList:true });
    });
    accountScope = 'anonymous-account-c';
    cacheScope = 'anonymous-folder-generation-d';
    mails = [{ ...row('106', '2026-10-21 09:00'), subject:'启动期间切换后的新邮箱' }];
    holdStatus = false; statusRelease();
    await startup.locator('#status-text').filter({ hasText:'已连接' }).waitFor();
    hold = false; release();
    await startup.locator('[data-uid="106"]').waitFor();
    assert((await startup.evaluate(() => window.listSnapshots)).every(text => !text.includes('同 UID 的新邮件')));
    await startup.close();
    assert.deepEqual(errors, []);
    console.log('Mailbox sync: scoped storage, orphan recovery, stale detail and reminder, deletion confirmation, account switch, periodic/resume, no overlap, and failure cache passed');
  } finally {
    if (release) release();
    if (detailRelease) detailRelease();
    if (statusRelease) statusRelease();
    await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
