const fs = require('fs'), path = require('path'), http = require('http'), assert = require('assert');
const { chromium } = require('playwright');
const front = path.resolve('frontend');
(async () => {
  const requests = [];
  const server = http.createServer((req, res) => {
    const u = new URL(req.url, 'http://localhost');
    if (u.pathname === '/qq-mail') { res.writeHead(200, {'Content-Type':'text/html'}); return res.end(fs.readFileSync(path.join(front, 'qq-mail.html'))); }
    if (u.pathname.startsWith('/static/')) { const f = path.join(front, path.basename(u.pathname)); if (fs.existsSync(f)) { res.writeHead(200, {'Content-Type': f.endsWith('.js') ? 'text/javascript' : 'text/css'}); return res.end(fs.readFileSync(f)); } }
    const json = x => {res.writeHead(200, {'Content-Type':'application/json'}); res.end(JSON.stringify(x));};
    if (u.pathname === '/api/qq-mail/mails') {
      requests.push(u.searchParams.toString()); const before = Number(u.searchParams.get('before_uid') || 11);
      const ids = Array.from({length:Math.min(3, before - 1)}, (_,i) => String(before - i - 1));
      return json({account_scope:'account', cache_scope:'scope', next_before_uid:ids.length === 3 ? ids[ids.length - 1] : null, mails:ids.map(uid => ({uid, date:'2026-11-01 00:00', from:'anonymous@example.test', subject:'邮件 '+uid, read:true}))});
    }
    if (u.pathname === '/api/qq-mail/status') return json({ok:true, total:10, account_scope:'account'});
    if (u.pathname === '/api/qq-mail/team-labels') return json({members:[], assignments:{}});
    return json({});
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({headless:true, executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH});
  try {
    const page = await browser.newPage({viewport:{width:1100,height:420}});
    await page.addInitScript(() => {
      const mails = {};
      for (const uid of ['7','6','5']) mails[uid] = {uid, date:'2026-11-01 00:00', from:'anonymous@example.test', subject:'邮件 '+uid, read:true};
      localStorage.setItem('qqmail_cache_v3_qq_mail_inbox', JSON.stringify({scope:'scope', mails, order:['7','6','5']}));
    });
    await page.goto(`http://127.0.0.1:${server.address().port}/qq-mail?account=qq_mail`);
    await page.locator('[data-uid="8"]').waitFor();
    const button=page.locator('#older-mail-btn'); await button.click(); await page.locator('[data-uid="2"]').waitFor();
    assert(requests.some(x => x.includes('before_uid=8') && x.includes('cache_scope=scope')));
    assert(requests.some(x => x.includes('before_uid=5')), 'must skip an entirely cached page');
    assert(await page.locator('#mail-list').evaluate(e => e.scrollTop > 0), 'must reveal newly loaded older mail');
    await button.click(); await page.locator('[data-uid="1"]').waitFor();
    assert.equal(await page.locator('.mail-item').count(),10); assert.equal(await button.isVisible(),false);
    await page.locator('#mailbox-switch-trigger').hover();
    await page.locator('[data-mail-account="netease_exmail"]').click();
    await page.locator('iframe.mail-session-frame[data-mail-session="netease_exmail"]').waitFor({state:'visible'});
    await page.reload();
    await page.locator('#page-title').filter({hasText:'网易企业邮箱'}).waitFor();
    console.log('mail history pagination UI passed');
  } finally { await browser.close(); server.close(); }
})().catch(e => {console.error(e);process.exitCode=1;});
