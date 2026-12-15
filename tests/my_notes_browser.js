// STELLA_PLAYWRIGHT_MODULE=/path/to/playwright node tests/my_notes_browser.js [--webkit]
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium, webkit } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');

const web = process.argv.includes('--webkit');
const output = process.env.STELLA_NOTES_QA_OUTPUT;
const root = path.resolve(__dirname, '../frontend');
const origin = 'http://notes.test';

// Fictional articles, excerpts and annotations. Each source has several notes.
const articles = [
  ['电子证据的保存与审查方法', '如何还原完整的沟通过程？\n核对邮件的原始附件，再对照发送记录和收件回执。时间线中单独列出转发、撤回和重新发送的节点。',
    '整理电子邮件时，应当保留上下文与原始附件。若同一文件先后出现多个版本，可以结合邮件头、文件名及发送时间逐一核对。'],
  ['合同解释的层次与方法', '从条款的上下文理解交易目的', '同一用语在正文和附件中是否有相同含义，需要结合双方的履行记录判断。'],
  ['庭前会议实务手册', '争议焦点清单应当逐项对应证据目录。', ''],
  ['商业秘密保护与举证', '保密范围如何界定？留意公开信息和内部资料的边界。', '同一份资料中的不同部分可能具有不同的公开程度。'],
  ['民事证据整理指南', '原件与扫描件分开编号，核验时一并标出页码。', '建立证据索引时，另行记录材料取得的日期和方式。'],
  ['关于跨区域技术服务合同履行过程中文件版本管理、成果验收标准和异议通知方式的实务观察与研究', '分阶段交付的验收节点', '先查看签收单，再回到合同约定的验收流程。'.repeat(35)],
  ['知识产权案例研读', '【研读】作品的不同版本可以用修改日志串联。 #复盘', ''],
  ['仲裁程序中的书证交换', '按提交日期复核双方材料清单。', '证据交换笔录应与附件目录一并核对。'],
  ['数据合规审查要点', '区分收集目的与使用范围', '先列明信息类型与使用场景。'],
  ['公司决议的审查路径', '会议记录与签名册可以交叉比对。', '检查通知发出的时间和参会人员名单。']
].map(([title, note, quote], i) => ({
  id: i + 1, title, note, quote, content: '<p>' + quote + '</p>',
  domains: [], tags: [], source_type: 'file', created_at: '2026-01-01'
}));
const notes = Array.from({ length: 60 }, (_, i) => {
  // Include one-off sources beyond the first 30 entries in the directory.
  const a = i < 38 ? articles[i % articles.length] : { id:i + 1, title:'资料整理示例 ' + (i + 1) };
  const content = i < articles.length ? a.note : ['核对时间顺序', '补充论证材料', '整理索引', '比对原始记录', '复查附件'][Math.floor(i / 10) - 1] + ' · ' + a.title;
  return {
    id: i + 1, article_id: a.id, article_title: a.title, source_type: 'article', content,
    selected_text: i < articles.length ? a.quote : '',
    created_at: new Date(Date.UTC(2026, 11, 15 - i * 2, 12, 20)).toISOString().slice(0, 19)
  };
});
for (const [i, topic] of ['举证期限', '送达地址'].entries()) {
  const fada_id = 'fada-a123456' + i;
  notes.push({
    id: 'fada:' + fada_id, fada_id, source_type: 'fada', article_id: null, article_title: topic + '如何确定？',
    source_title: '法答网精选答问（示例）', content: '复核' + topic + '的确认流程。', selected_text: '参见庭前材料清单。',
    created_at: i ? '2025-11-07' : '2026-08-16'
  });
}

let rejectEdit = false;
let pendingCreate;
async function serve(route) {
  const request = route.request();
  const url = new URL(request.url());
  if (url.origin !== origin) return route.abort();
  const name = url.pathname;
  // WebKit also routes local blob reads through Playwright.
  if (url.protocol === 'blob:') return route.continue();
  if (name.startsWith('/api/')) {
    const id = Number(name.split('/').at(-1));
    if (name === '/api/download-center/records' && request.method() === 'POST')
      return route.fulfill({json: { ...request.postDataJSON(), id: 'demo', status: 'preparing' }});
    if (name === '/api/download-center/records/demo/file') {
      if (request.method() === 'POST') {
        return route.fulfill({json:{status:'completed'}});
      }
      return route.fulfill({body:'', headers:{'content-disposition':'attachment; filename="notes.md"'}});
    }
    if (name === '/api/notes' && request.method() === 'POST') {
      await pendingCreate;
      const form = await new Response(request.postDataBuffer(), {headers:request.headers()}).formData();
      const article = articles.find(a => a.id === Number(form.get('article_id')));
      const note = {id: 123, content:form.get('content'), selected_text:'', created_at:'2026-12-16T09:00:00'};
      notes.unshift({...note, article_id:article.id, article_title:article.title, source_type:'article'});
      return route.fulfill({json:note});
    }
    if (/^\/api\/notes\/\d+$/.test(name) && request.method() === 'DELETE') {
      assert.equal(id, 123);
      notes.splice(notes.findIndex(n => n.id === id), 1);
      return route.fulfill({json:{success:true}});
    }
    const fixtures = {
      '/api/notes/all': { notes },
      '/api/notes/search': { notes: notes.filter(n => [n.content, n.selected_text, n.article_title].join(' ').includes(url.searchParams.get('q'))) },
      '/api/articles': { articles, total: articles.length },
      '/api/stats': { total: articles.length, note_count: notes.length },
      '/api/reading-note-links/1': [102],
      '/api/domains': [], '/api/authors': [], '/api/tag-categories': []
    };
    if (/^\/api\/articles\/\d+$/.test(name)) return route.fulfill({ json: articles.find(a => a.id === id) });
    if (/^\/api\/notes\/\d+$/.test(name) && request.method() === 'PUT') {
      if (rejectEdit) return route.fulfill({ status: 503, json: { detail: '模拟写入失败' } });
      const note = notes.find(n => n.id === id);
      note.content = request.postDataJSON().content;
      return route.fulfill({ json: { ...note, success: true } });
    }
    if (/^\/api\/notes\/\d+$/.test(name))
      return route.fulfill({ json: notes.filter(n => n.article_id === id) });
    return route.fulfill({ json: fixtures[name] || { items: [], total: 0 } });
  }
  const file = path.resolve(root, name === '/' ? 'index.html' : name.slice('/static/'.length));
  if ((name !== '/' && !name.startsWith('/static/')) || !file.startsWith(root + path.sep) || !fs.existsSync(file))
    return route.fulfill({ status: 404 });
  return route.fulfill({ path: file });
}

async function check(page) {
  const tab = page.locator('.tab-page[data-tab-type="my_notes"]');
  const rows = tab.locator('.mn-row');
  const reader = tab.locator('.mn-reader');
  const action = name => tab.locator('[data-action="' + name + '"]:visible');
  const filter = name => tab.locator('[data-filter="' + name + '"]:visible');
  const row = id => tab.locator('.mn-row[data-key="article:' + id + '"]');
  const search = tab.locator('#my-notes-search');
  const capture = async label => {
    await page.mouse.move(0, 0);
    await page.waitForFunction(() => innerWidth > 768 || document.querySelector('#sidebar').getBoundingClientRect().right <= 1);
    if (output) await page.screenshot({ path: path.join(output, (web ? 'webkit-' : 'chromium-') + label + '.png') });
    const fits = await tab.locator('.mn-workspace, .mn-reader:visible').evaluateAll(items =>
      items.length && items.every(el => el.scrollWidth <= el.clientWidth + 1 && el.getBoundingClientRect().right <= innerWidth + 1)
    );
    assert.ok(fits, 'workspace fits at ' + label);
  };
  await page.goto(origin + (web ? '/?native-shell=1' : '/'));
  await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
  const open = page.locator('#sidebar-nav [data-view="notes"]');
  await page.locator('#search-input').fill('审查');
  await open.click();
  await rows.first().waitFor();
  await reader.waitFor();
  await capture('desktop');
  assert.ok((await reader.innerText()).includes('原始附件'));
  assert.ok(!await page.locator('#tab-page-main').isVisible());

  const rail = tab.locator('.mn-rail');
  const bottom = el => { el.scrollTop = el.scrollHeight; return el.scrollTop; };
  const scrollTop = el => el.scrollTop;
  const beforeExpand = await rail.evaluate(bottom);
  await action('more-sources').click();
  assert.equal(await rail.evaluate(scrollTop), beforeExpand);
  const offset = await rail.evaluate(bottom);
  assert.ok(offset > 500);
  for (const id of [59, 58, 59]) {
    const source = filter('source:' + id);
    await source.click();
    await row(id).waitFor();
    await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))));
    assert.equal(await rail.evaluate(scrollTop), offset, 'keep the source list in place on selection');
    assert.equal(await source.getAttribute('aria-pressed'), 'true');
    assert.equal(await rows.count(), 1);
  }
  await filter('source:58').press('Enter');
  await row(58).waitFor();
  assert.equal(await rail.evaluate(scrollTop), offset);
  await action('star').click();
  assert.equal(await rail.evaluate(scrollTop), offset);
  await action('star').click();
  await filter('all').click();
  const list = tab.locator('.mn-rows');
  const end = await list.evaluate(bottom);
  await row(49).click();
  assert.equal(await list.evaluate(scrollTop), end);
  await row(1).click();

  await page.evaluate(() => setThemeMode('dark'));
  await page.setViewportSize({ width: 1024, height: 768 });
  await row(6).click();
  await capture('dark');
  await page.evaluate(() => setThemeMode('light'));
  await page.setViewportSize({ width: 390, height: 844 });
  if (await action('back').isVisible()) await action('back').click();
  await row(1).waitFor();
  await capture('mobile-list');
  assert.ok(await action('page-next').evaluate(el => el.getBoundingClientRect().bottom <
    document.querySelector('#tab-bar').getBoundingClientRect().top));
  await action('filters').click();
  await filter('fada').waitFor();
  await capture('mobile-filters');
  await filter('all').click();
  await row(1).click();
  await reader.waitFor();
  await capture('mobile-reader');
  await action('back').click();
  await page.setViewportSize({ width: 1440, height: 900 });

  await action('page-next').click();
  assert.equal(await rows.count(), 12);
  await action('page-prev').click();
  await action('month').click();
  await tab.locator('[data-action="set-month"][data-value="2025-11"]').click();
  assert.equal(await rows.count(), 1);
  assert.ok((await reader.innerText()).includes('发布于'));
  assert.ok((await reader.innerText()).includes('答问摘要'));
  await action('month').click();
  await tab.locator('[data-action="set-month"][data-value=""]').click();
  await filter('tag:研读').click();
  assert.equal(await rows.count(), 1);
  await filter('tag:复盘').click();
  await row(7).waitFor();
  await filter('all').click();
  await action('scope').click();
  await tab.locator('[data-action="set-scope"][data-value="quote"]').click();
  await search.fill('沟通过程');
  assert.equal(await rows.count(), 0);
  await action('reset').click();
  await row(1).waitFor();
  await action('scope').click();
  await tab.locator('[data-action="set-scope"][data-value="full"]').click();
  await search.fill('沟通过程');
  await row(1).waitFor();
  await search.fill('证据');
  await row(5).click();
  await page.locator('[data-work-action="home"]').click();
  const refreshed = page.waitForResponse(r => r.url().includes('/api/notes/search?'));
  await open.click();
  await refreshed;
  await page.waitForFunction(() => !document.querySelector('.mn-rows .mn-empty'));
  assert.equal(await row(5).getAttribute('aria-pressed'), 'true');
  await action('scope').click();
  await tab.locator('[data-action="set-scope"][data-value="all"]').click();
  await action('clear').click();
  await row(1).waitFor();
  await action('review').click();
  await filter('review').click();
  assert.equal(await rows.count(), 1);
  await action('review').click();
  assert.equal(await rows.count(), 0);
  await filter('all').click();

  // The note tab owns query, selection and marks independently of the home list.
  await search.fill('交易目的');
  await row(1).waitFor({ state: 'detached' });
  assert.equal(await rows.count(), 1);
  await row(2).click();
  await action('star').click();
  await page.locator('[data-work-action="home"]').click();
  assert.equal(await page.locator('#search-input').inputValue(), '审查');
  assert.equal(await page.evaluate(() => state.view), 'all');
  await open.click();
  await search.waitFor();
  assert.equal(await tab.count(), 1);
  assert.equal(await search.inputValue(), '交易目的');
  await search.fill('');
  await row(1).waitFor();
  await filter('star').click();
  assert.equal(await rows.count(), 1);
  await row(2).waitFor();
  await filter('fada').click();
  assert.equal(await rows.count(), 2);
  await filter('all').click();
  await action('batch').click();
  for (const id of [1, 3]) {
    await row(id).click();
    assert.equal(await row(id).getAttribute('aria-pressed'), 'true');
  }
  // WebKit omits the file bytes in Playwright's intercepted multipart body.
  // Read the actual File before sending the unmodified request.
  await page.evaluate(() => {
    const fetch = window.fetch;
    window.fetch = async (url, options) => {
      if (String(url).endsWith('/records/demo/file') && options?.method === 'POST')
        window.exportedNotes = await options.body.get('file').text();
      return fetch(url, options);
    };
  });
  await action('export').click();
  const file = page.waitForResponse(r => r.url().endsWith('/records/demo/file') && r.request().method()==='POST');
  await tab.locator('[data-action=download][data-value=md]').click();
  await file;
  const exported = await page.evaluate(() => window.exportedNotes);
  assert.ok(exported.includes(notes[0].selected_text) && exported.includes(notes[2].article_title), exported.slice(0, 500));
  assert.ok(!exported.includes(notes[1].content));
  await action('bulk-star').click();
  if (await action('bulk-star').isVisible()) await action('batch').click();
  await filter('star').click();
  assert.equal(await rows.count(), 3);

  // A failed write should leave the draft in place and allow a direct retry.
  await row(1).click();
  await action('edit').click();
  const editor = tab.locator('.mn-editor textarea');
  assert.equal(await editor.inputValue(), notes[0].content);
  const draft = '补充核对时间戳与文件名。\n原样保留 <b> 与 & 符号。';
  await editor.fill(draft);
  rejectEdit = true;
  const rejected = page.waitForResponse(r => r.url().endsWith('/api/notes/1') && r.status() === 503);
  await action('save').click();
  await rejected;
  assert.equal(await editor.inputValue(), draft);
  rejectEdit = false;
  await action('save').click();
  await editor.waitFor({ state: 'detached' });
  assert.equal(notes[0].content, draft);
  assert.ok((await reader.innerText()).includes('<b> 与 &'));
  await action('origin').click();
  await page.locator('.tab-page.active .note-anchor.active[data-note-id="1"]').first().waitFor();
  await page.locator('[data-work-action="notes"]').click();
  await reader.waitFor();
  assert.equal(await tab.count(), 1);
  await action('case').click();
  const caseDialog = page.getByRole('dialog', {name:'选择笔记关联案件'});
  await caseDialog.waitFor();
  await caseDialog.getByText('已选择 1 个案件').waitFor();
  await caseDialog.getByRole('button', {name:'取消'}).click();

  await filter('all').click();
  await action('new').click();
  await action('choose-article').first().waitFor();
  await capture('new');
  await action('choose-article').first().click();
  await editor.fill('测试新增与取消删除');
  await page.reload();
  await editor.waitFor();
  assert.equal(await editor.inputValue(), '测试新增与取消删除');
  let releaseCreate;
  pendingCreate = new Promise(resolve => { releaseCreate = resolve; });
  const writing = page.waitForRequest(r => r.url().endsWith('/api/notes') && r.method() === 'POST');
  await editor.press('Control+Enter');
  await writing;
  await page.evaluate(() => closeTab(tabState.activeTabId));
  assert.equal(await editor.isVisible(), true);
  releaseCreate();
  await row(123).waitFor();
  assert.equal(await row(123).getAttribute('aria-pressed'), 'true');
  assert.ok((await reader.innerText()).includes(articles[0].title));
  await action('more').click();
  await action('delete').click();
  await page.locator('[data-confirm=cancel]').click();
  assert.equal(notes.length, 63);
  await action('more').click();
  await action('delete').click();
  await page.locator('[data-confirm=accept]').click();
  await row(123).waitFor({state:'detached'});
  assert.equal(notes.length,62);
  await filter('star').click();
  assert.equal(await rows.count(), 3);
  await action('focus').click();
  assert.equal(await tab.locator('.mn-list').isVisible(), false);
  await page.keyboard.press('Escape');
  await rows.first().waitFor();
  await filter('source:1').click();
  await search.fill('当前文章无匹配');
  await action('new').click();
  assert.ok((await tab.locator('.mn-choice').innerText()).includes(articles[0].title));
  await action('cancel').click();
  await action('reset').click();
  await action('edit').click();
  await editor.fill('仍在编辑的文本');
  notes[0].content = '另一窗口已保存';
  await action('save').click();
  await tab.getByRole('alert').filter({hasText:'这条笔记已在其他页面修改或删除'}).waitFor();
  assert.equal(notes[0].content, '另一窗口已保存');
  assert.equal(await editor.inputValue(), '仍在编辑的文本');
}

(async () => {
  const browser = await (web ? webkit : chromium).launch({
    headless: true,
    executablePath: web ? process.env.STELLA_TEST_WEBKIT_PATH : process.env.STELLA_CHROME_EXECUTABLE
  });
  try {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 }, serviceWorkers: 'block', reducedMotion: 'reduce', colorScheme: 'light'
    });
    await context.route('**/*', serve);
    await context.addInitScript(() => { if (window === top) localStorage.setItem('stella.welcome.dismissed.v1', '1'); });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await check(page);
    assert.deepEqual(errors, []);
    console.log((web ? 'WebKit' : 'Chromium') + ': notes workspace passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
