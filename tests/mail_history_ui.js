const fs = require('fs'), path = require('path'), http = require('http'), assert = require('assert');
const { chromium } = require('playwright');
const front = path.resolve('frontend');
(async () => {
  const requests = [];
  const server = http.createServer((req, res) => {
    const u = new URL(req.url, 'http://localhost');
    if (u.pathname === '/') {
      res.writeHead(200, {'Content-Type':'text/html'});
      return res.end('<iframe src="/qq-mail" width="1080" height="400"></iframe>');
    }
    if (u.pathname === '/qq-mail') { res.writeHead(200, {'Content-Type':'text/html'}); return res.end(fs.readFileSync(path.join(front, 'qq-mail.html'))); }
    if (u.pathname.startsWith('/static/')) { const f = path.join(front, path.basename(u.pathname)); if (fs.existsSync(f)) { res.writeHead(200, {'Content-Type': f.endsWith('.js') ? 'text/javascript' : 'text/css'}); return res.end(fs.readFileSync(f)); } }
    const json = x => {res.writeHead(200, {'Content-Type':'application/json'}); res.end(JSON.stringify(x));};
    if (u.pathname === '/api/qq-mail/mails') {
      requests.push(u.searchParams.toString());
      const sent = u.searchParams.get('folder') === 'sent';
      const before = Number(u.searchParams.get('before_uid') || (sent ? 326 : 11));
      const limit = sent ? Number(u.searchParams.get('limit')) : 3;
      const ids = Array.from({length:Math.min(limit, before - 1)}, (_,i) => String(before - i - 1));
      return json({
        account_scope:'account', cache_scope:sent ? 'sent-scope' : 'scope',
        next_before_uid:ids.length === limit ? ids[ids.length - 1] : null,
        mails:ids.map(uid => ({
          uid, date:sent && uid === '1' ? '2026-12-01 00:00' : '2026-11-01 00:00',
          from:'anonymous@example.test', subject:'邮件 '+uid, read:true
        }))
      });
    }
    if (u.pathname === '/api/qq-mail/status') return json({ok:true, total:10, account_scope:'account'});
    if (u.pathname === '/api/qq-mail/team-labels') return json({members:[], assignments:{}});
    return json({});
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({headless:true, executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH});
  try {
    const page = await browser.newPage({viewport:{width:1100,height:420}});
    page.setDefaultTimeout(6000);
    await page.addInitScript(() => {
      const mails = {};
      for (const uid of ['7','6','5']) mails[uid] = {uid, date:'2026-11-01 00:00', from:'anonymous@example.test', subject:'邮件 '+uid, read:true};
      mails['7']._detail = {body:'匿名正文'};
      mails['4'] = {_detail:{body:'先于列表读取的正文'}};
      if (!localStorage.getItem('qqmail_cache_v3_qq_mail_inbox')) localStorage.setItem('qqmail_cache_v3_qq_mail_inbox', JSON.stringify({scope:'scope', mails, order:['7','6','5']}));
      const save = Storage.prototype.setItem;
      Storage.prototype.setItem = function(key, value) {
        if (key.endsWith('_sent') || (key.endsWith('_inbox') && value.includes('"_detail"'))) {
          throw new DOMException('full', 'QuotaExceededError');
        }
        return save.call(this, key, value);
      };
    });
    await page.goto(`http://127.0.0.1:${server.address().port}/qq-mail?account=qq_mail`);
    await page.locator('[data-uid="8"]').waitFor();
    const button=page.locator('#older-mail-btn');
    await page.locator('[data-uid="1"]').waitFor();
    assert(requests.some(x => x.includes('before_uid=8') && x.includes('cache_scope=scope')));
    assert(requests.some(x => x.includes('before_uid=5')), 'must skip an entirely cached page');
    const stored = await page.evaluate(() => JSON.parse(localStorage.getItem('qqmail_cache_v3_qq_mail_inbox')));
    assert.equal(stored.order.length, 10);
    assert(!stored.mails['7']._detail, 'fall back to summaries when bodies exceed the quota');
    const list = page.locator('#mail-list');
    assert.equal(await list.evaluate(e => e.scrollTop), 0, 'background sync must not move the reader');
    assert.equal(await page.locator('.mail-item').count(),10);
    assert.equal(await button.isVisible(),false);
    const beforeReload = requests.length;
    await page.reload();
    await page.locator('[data-uid="1"]').waitFor();
    assert.equal(requests.length, beforeReload + 1, 'verified complete cache only needs one head request');
    await page.locator('#mailbox-switch-trigger').hover();
    await page.locator('[data-mail-account="netease_exmail"]').click();
    await page.locator('iframe.mail-session-frame[data-mail-session="netease_exmail"]').waitFor({state:'visible'});
    await page.reload();
    await page.locator('#page-title').filter({hasText:'网易企业邮箱'}).waitFor();

    // A full shared origin used to drop every newly fetched row after 20.
    await page.locator('[data-folder="sent"]').click();
    await page.locator('[data-uid="325"]').waitFor();
    const hint = page.locator('#cache-hint');
    await page.locator('[data-uid="26"]').waitFor();
    assert.equal(await list.evaluate(e=>e.scrollTop),0);
    assert.match(await hint.textContent(), /列表 300 封.*仅本次/);
    for (let pass=0;pass<2;pass++) {
      if (pass) {
        await page.locator('#refresh-btn').click();
        await page.locator('[data-uid="325"]').waitFor();
      }
      await list.evaluate(e=>{e.scrollTop=e.scrollHeight;});
      await page.locator('[data-uid="1"]').waitFor();
      const rows = await page.locator('.mail-item').evaluateAll(items => items.map(item => Number(item.dataset.uid)));
      assert.deepEqual(rows.sort((a,b) => a-b), Array.from({length:300}, (_,i) => i+1));
      assert.equal(await button.isVisible(),false);
      assert.match(await hint.textContent(), /已到最早邮件/);
    }

    // The outer Stella workspace rebuilds a generic iframe without an account query.
    await page.evaluate(()=>localStorage.setItem('stella_mail_default_account','netease_exmail'));
    await page.goto(`http://127.0.0.1:${server.address().port}/`);
    const mailbox = page.frameLocator('iframe').first();
    await mailbox.locator('#page-title').filter({hasText:'网易企业邮箱'}).waitFor();
    await mailbox.locator('#mailbox-switch-trigger').hover();
    await mailbox.locator('[data-mail-account="qq_mail"]').click();
    await mailbox.locator('[data-mail-session="qq_mail"]').waitFor({state:'visible'});
    await page.reload();
    await mailbox.locator('#page-title').filter({hasText:'QQ邮箱'}).waitFor();
    assert.equal(await page.evaluate(()=>localStorage.getItem('stella_mail_default_account')),'netease_exmail');
    console.log('mail history pagination UI passed');
  } finally { await browser.close(); server.close(); }
})().catch(e => {console.error(e);process.exitCode=1;});
