const fs = require('fs'), path = require('path'), http = require('http'), assert = require('assert');
const { chromium, webkit } = require('playwright');
const front = path.resolve('frontend');

async function checkMigration(browser, origin) {
  const page = await browser.newPage();
  await page.goto(origin + '/empty');
  await page.evaluate(() => {
    const cache = JSON.stringify({scope:'verified', mails:{'1':{_detail:{body:'正文'}}}, order:['1']});
    window.seeds = {
      qqmail_cache_v1_qq_mail: '{"order":[]}',
      qqmail_cache_v2_qq_exmail_inbox: JSON.stringify({mails:{'2':{subject:'旧账号', body:'件'.repeat(1600000)}}, order:['2']}),
      qqmail_cache_v3_qq_mail_inbox: cache,
      qqmail_cache_v3_netease_exmail_sent: cache,
      qqmail_cache_v3_qq_mail_drafts: cache,
      qqmail_cache_v3_qq_exmail_sent: cache,
      qqmail_cache_v3_qq_exmail_drafts: '{damaged',
      qqmail_cache_v4_future: 'unknown version',
      legal_kb_body_draft_test: '未保存的草稿',
      stella_mail_default_account: 'qq_mail',
      qqmail_hide_english_qq_mail: '1',
      cm_home_layout_v1: 'layout'
    };
    for (const [key, value] of Object.entries(seeds)) localStorage.setItem(key, value);
    const put = IDBObjectStore.prototype.put;
    IDBObjectStore.prototype.put = function(value, key) {
      if (key.endsWith('qq_exmail_sent')) value += 'corrupted';
      const request = put.call(this, value, key);
      if (key.endsWith('qq_mail_drafts')) request.onsuccess = () => this.transaction.abort();
      if (key.endsWith('netease_exmail_sent')) localStorage.setItem(key, 'concurrent update');
      return request;
    };
  });
  await page.addScriptTag({url:origin + '/static/mail-cache.js'});
  const checks = await page.evaluate(async () => {
    const cache = await StellaMailCache.read('qq_mail', 'inbox', 'verified');
    const db = await new Promise((resolve, reject) => {
      const request = indexedDB.open('stella-mail-cache');
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    const matches = await Promise.all(Object.entries(seeds).map(async ([key, raw]) => {
      if (key.endsWith('netease_exmail_sent')) return localStorage.getItem(key) === 'concurrent update';
      if (!['qqmail_cache_v1_qq_mail', 'qqmail_cache_v2_qq_exmail_inbox', 'qqmail_cache_v3_qq_mail_inbox'].includes(key)) {
        return localStorage.getItem(key) === raw;
      }
      const copy = await new Promise(resolve => {
        const request = db.transaction('folders').objectStore('folders').get(key);
        request.onsuccess = () => resolve(request.result);
      });
      return copy === raw && localStorage.getItem(key) === null;
    }));
    db.close();
    return [matches.every(Boolean), cache.mails['1']._detail.body,
      await StellaMailCache.read('qq_mail', 'inbox', 'changed'),
      await StellaMailCache.read('qq_exmail', 'inbox', 'verified')];
  });
  assert.deepStrictEqual(checks, [true, '正文', null, null], 'only verified copies move and only matching v3 scopes are usable');
  await page.reload();
  await page.addScriptTag({url:origin + '/static/mail-cache.js'});
  assert(await page.evaluate(async () => {
    const retry = await StellaMailCache.read('qq_mail', 'drafts', 'verified');
    return retry?.order[0] === '1' && !localStorage.getItem('qqmail_cache_v3_qq_mail_drafts');
  }), 'interrupted copy retries at next startup');
  assert(await page.evaluate(async () => {
    const newer = {scope:'new', order:['2'], mails:{'2':{subject:'新邮件'}}};
    await StellaMailCache.write('qq_mail', 'inbox', newer);
    await StellaMailCache.invalidate('qq_mail', 'inbox', 'verified');
    const afterStaleError = await StellaMailCache.read('qq_mail', 'inbox', 'new');
    await StellaMailCache.invalidate('qq_mail', 'inbox', 'new');
    return afterStaleError?.order[0] === '2' && await StellaMailCache.read('qq_mail', 'inbox', 'new') === null;
  }), 'a stale UID conflict cannot remove a newer folder generation');
  await page.reload();
  await page.evaluate(() => {
    localStorage.setItem('qqmail_cache_v3_qq_mail_inbox', JSON.stringify({scope:'ok', order:['3'], mails:{'3':{}}}));
    IDBFactory.prototype.open = () => { throw new DOMException('denied', 'SecurityError'); };
  });
  await page.addScriptTag({url:origin + '/static/mail-cache.js'});
  assert(await page.evaluate(async () => {
    const key = 'qqmail_cache_v3_qq_mail_inbox', before = localStorage.getItem(key);
    const previous = await StellaMailCache.read('qq_mail', 'inbox', 'ok');
    const saved = await StellaMailCache.write('qq_mail', 'inbox', {scope:'ok', mails:{}, order:[]});
    return previous?.order[0] === '3' && !saved && localStorage.getItem(key) === before;
  }), 'unavailable storage keeps the source usable without writing to it');
  await page.close();
}

(async () => {
  const requests = [];
  const server = http.createServer((req, res) => {
    const u = new URL(req.url, 'http://localhost');
    if (u.pathname === '/') {
      res.writeHead(200, {'Content-Type':'text/html'});
      return res.end('<script src="/static/mail-cache.js"></script><iframe src="/qq-mail" width="1080" height="400"></iframe>');
    }
    if (u.pathname === '/empty') { res.writeHead(200, {'Content-Type':'text/html'}); return res.end('<html></html>'); }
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
  const browser = process.env.STELLA_TEST_WEBKIT_PATH
    ? await webkit.launch({headless:true, executablePath:process.env.STELLA_TEST_WEBKIT_PATH})
    : await chromium.launch({headless:true, executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH});
  try {
    await checkMigration(browser, 'http://127.0.0.1:' + server.address().port);
    const page = await browser.newPage({viewport:{width:1100,height:420}});
    page.setDefaultTimeout(6000);
    await page.addInitScript(() => {
      const mails = {};
      for (const uid of ['7','6','5']) mails[uid] = {uid, date:'2026-11-01 00:00', from:'anonymous@example.test', subject:'邮件 '+uid, read:true};
      mails['7']._detail = {body:'匿名正文'};
      mails['4'] = {_detail:{body:'先于列表读取的正文'}};
      if (!sessionStorage.seeded) {
        localStorage.setItem('qqmail_cache_v3_qq_mail_inbox', JSON.stringify({scope:'scope', mails, order:['7','6','5']}));
        sessionStorage.setItem('seeded', '1');
      }
      window.mailWrites = 0;
      const save = Storage.prototype.setItem;
      Storage.prototype.setItem = function(key, value) {
        if (key.startsWith('qqmail_cache_')) window.mailWrites++;
        return save.call(this, key, value);
      };
      const put = IDBObjectStore.prototype.put;
      IDBObjectStore.prototype.put = function(value, key) {
        if (key.endsWith('_sent') || (key.endsWith('_inbox') && value.includes('"history"') && value.includes('"_detail"'))) {
          throw new DOMException('full', 'QuotaExceededError');
        }
        return put.call(this, value, key);
      };
    });
    await page.goto(`http://127.0.0.1:${server.address().port}/qq-mail?account=qq_mail`);
    await page.locator('[data-uid="8"]').waitFor();
    const button=page.locator('#older-mail-btn');
    await page.locator('[data-uid="1"]').waitFor();
    assert(requests.some(x => x.includes('before_uid=8') && x.includes('cache_scope=scope')));
    assert(requests.some(x => x.includes('before_uid=5')), 'must skip an entirely cached page');
    const stored = await page.evaluate(() => StellaMailCache.read('qq_mail', 'inbox', 'scope'));
    assert.equal(await page.evaluate(() => localStorage.getItem('qqmail_cache_v3_qq_mail_inbox')), null);
    assert.equal(await page.evaluate(() => window.mailWrites), 0);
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
    await hint.filter({hasText:/列表 300 封.*仅本次/}).waitFor();
    assert.equal(await page.evaluate(() => window.mailWrites), 0, 'quota failures must not spill into settings');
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
