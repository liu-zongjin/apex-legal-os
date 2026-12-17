/* Run against the shipped inbox and reader, with all network requests intercepted. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium, webkit } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const origin = 'http://127.0.0.1:17882';
const law = { title: '示例市人民代表大会常务委员会关于完善公共文化服务设施开放管理的若干规定（试行）', bbbs: 'example', status_label: '有效', category: '地方性法规',
  issuer: '示例市人民代表大会常务委员会', published_at: '2025-12-28', effective_at: '2026-02-01',
  source_url: 'https://flk.npc.gov.cn/detail?id=example' };
const other = { ...law, bbbs: 'second', title: '示例市公共文化服务条例实施办法', category: '地方政府规章',
  issuer: '示例市人民政府', status_label: '尚未生效', published_at: '2026-12-01', effective_at: '2027-01-01',
  source_url: 'https://flk.npc.gov.cn/detail?id=second' };
const article = { id: 42, title: '网页文章「匿名示例」', content: '<p>网页文章的知识库正文</p>', domains: [], tags: [],
  summary: '摘要', source_url: 'https://example.org/test', source_type: 'url', created_at: '2026-01-01' };
const statute = { ...article, ...law, id: 31, source_type: 'file', source_filename: '测试条例.docx',
  tags: ['公共服务', '国家法律法规数据库', law.category, law.status_label, '作者:示例市人大常委会'],
  content: '<p>公 告</p><p><strong>' + law.title + '</strong></p>' +
    [...'一二三四五六七八九'].map(n => `<p><strong>第${n}条</strong>　法规的知识库正文示例第${n}段。</p>`).join('') };

async function homeSearch(page, width, dark, startURL) {
  const input = page.locator('#search-input'), results = page.locator('#authoritative-search-fallback');
  const sidebar = page.locator('#nav-sec-laws'), title = sidebar.getByRole('button', { name: '法律法规', exact: true });
  const lookups = [], localQueries = [];
  let preference = 'title';
  const branch = '诉讼与非诉讼程序法';
  const bodyQuery = '中国人民解放军', aiQuery = '人工智能';
  const saved = [{ ...statute, branch: '行政法', content: statute.content + `<p>仅在正文提及${bodyQuery}。</p>` }];
  const bodyLaw = { ...law, bbbs: 'body', title: `示例${bodyQuery}相关规定` };
  const aiLaw = { ...law, bbbs: 'ai', title: `示例市${aiQuery}发展条例` };
  const web = { title: '示例仲裁委员会仲裁规则（试行）', url: 'https://www.gov.cn/example', source: '示例官网', snippet: '<安全显示>' };
  const remote = { ...other, id: 32, title: '中华人民共和国民事诉讼法', branch };
  const showSidebar = async () => {
    if (width < 760) await page.locator('#tab-page-main .sidebar-toggle').click();
  };
  let release;
  const delayed = new Promise(resolve => { release = resolve; });
  await page.route('**/api/**', async route => {
    const req = route.request(), url = new URL(req.url()), key = url.pathname;
    const body = req.method() === 'POST' && req.postData() ? req.postDataJSON() : {};
    if (key === '/api/preferences/default-search-scope') {
      if (req.method() === 'PUT') preference = req.postDataJSON().scope;
      return route.fulfill({json: {success:true, scope:preference, updated_at:'2026-01-01T12:00:00'}});
    }
    if (key === '/api/national-laws/directory') return route.fulfill({ json: {items: saved} });
    if (key === '/api/articles') {
      const scope = url.searchParams.get('law_branch'), q = url.searchParams.get('q');
      const field = url.searchParams.get('search_scope') || 'all';
      if (q) localQueries.push({q, field, branch:scope});
      const articles = saved.filter(row => (!scope || scope === 'all' || scope === row.branch)
        && (!q || row.title.includes(q) || (field === 'all' && row.content.includes(q))))
        .map(row => q === bodyQuery ? {...row, content_snippets:[{text:`仅在正文提及${bodyQuery}。`, offset:0}]} : row);
      return route.fulfill({json:{articles, total: articles.length, page: 1, page_size: 10}});
    }
    if (key === '/api/national-laws/search') {
      lookups.push(['national', body.query]);
      if (body.query === '旧法规') await delayed;
      if (body.query === '不可用条例') return route.fulfill({status:502, json:{detail:'测试断线'}});
      if (body.query === bodyQuery) return route.fulfill({json: {results:[bodyLaw]}});
      if (body.query === aiQuery) return route.fulfill({json: {results:[aiLaw]}});
      return route.fulfill({json: { results: body.query === '民事诉讼法' ? [remote, law] : [law] }});
    }
    if (key === '/api/authoritative-legal-search') {
      lookups.push(['web', body.query]);
      return route.fulfill({json:{results: body.query === '不可用条例' ? [] : [web]}});
    }
    if (key === '/api/national-laws/import') {
      assert.equal(body.bbbs, remote.bbbs);
      saved.push({...statute, ...remote});
      return route.fulfill({json: {article_id: remote.id}});
    }
    if (key === '/api/submit/url') {
      assert.equal(body.url, web.url);
      assert.equal(body.explore_result, true);
      saved.push({...article, title:web.title, branch});
      return route.fulfill({json: {id:article.id}});
    }
    return route.fallback();
  });
  const checkScope = async scope => {
    await page.waitForFunction(value => appStartupComplete && state.searchScope === value &&
      document.querySelector('#search-scope').value === value &&
      document.querySelector('#settings-search-scope-select').value === value, scope);
    assert.equal(await page.locator('#search-scope span').textContent(), scope === 'title' ? '标题' : '全部');
  };
  const chooseScope = async scope => {
    await page.locator('#search-scope').click();
    await page.locator(`#search-scope-menu [value="${scope}"]`).click();
    await checkScope(scope);
    await page.waitForFunction(() => !localStorage.getItem('legal_kb_search_scope_dirty'));
    assert.equal(preference, scope);
  };
  await page.goto(startURL);
  await checkScope('title');
  await page.evaluate(() => localStorage.removeItem('legal_kb_search_scope'));
  await page.reload();
  await checkScope('title');
  await page.evaluate(() => { setDirectoryExpansionMode('click'); loadLawDirectory(); });
  await page.waitForFunction(() => document.querySelector('#law-directory-count').textContent === '1');
  await showSidebar();
  const tools = page.locator('#sidebar-nav .directory-tools');
  await tools.waitFor();
  const widths = await tools.evaluate(row => ({
    available: row.clientWidth,
    field: row.querySelector('.directory-search-field').clientWidth,
    input: row.querySelector('#directory-search').clientWidth,
    right: row.getBoundingClientRect().right - row.querySelector('button').getBoundingClientRect().right
  }));
  assert(widths.input >= 80 && widths.field >= widths.available * 0.65 && Math.abs(widths.right) <= 8,
    'Search collapsed or management button misplaced: ' + JSON.stringify(widths));
  if (width >= 760) {
    const layout = await page.locator('#sidebar').evaluate(root => {
      const boxes = selector => [...root.querySelectorAll(selector)].map(el => el.getBoundingClientRect());
      const counts = '.directory-section-heading small.directory-count';
      return {
        toolbar: boxes('#directory-search, [aria-label="管理目录"]').map(r => r.y + r.height / 2),
        counts: [...root.querySelectorAll(counts)].map(el => el.innerText.trim()),
        edges: boxes(counts).map(r => r.right),
        arrows: boxes('.law-directory-head .directory-arrow, .directory-section-heading .directory-chevron').map(r => r.x + r.width / 2)
      };
    });
    assert.deepEqual([...layout.counts].sort(), ['0', '0', '0', '1']);
    assert.equal(await page.locator('.directory-tools').getByText('目录', {exact:true}).count(), 0);
    for (const [key, count] of [['toolbar', 2], ['edges', 4], ['arrows', 4]]) {
      const positions = layout[key];
      assert.equal(positions.length, count, key);
      assert(Math.min(...positions) > 0 && Math.max(...positions) - Math.min(...positions) <= 2, key + ': ' + positions);
    }
    if (process.env.STELLA_LAW_SHOTS) await page.locator('#sidebar').screenshot({
      path:path.join(process.env.STELLA_LAW_SHOTS, `sidebar-${width}-${dark}.png`), animations:'disabled'
    });
  }
  await title.click();
  await checkScope('title');
  assert.equal(await sidebar.getByText('全部法律法规', {exact:true}).count(), 0);
  assert.match(await input.getAttribute('placeholder'), /法规名称/);
  await page.locator('#law-search-guide').getByText('去搜索').click();
  assert(await input.evaluate(el => el === document.activeElement));
  await input.fill('公共文化');
  await results.getByRole('button', {name:/检索国家法规库/}).waitFor();
  assert.deepEqual(localQueries.at(-1), {q:'公共文化', field:'title', branch:'all'});
  assert.deepEqual(lookups, []);
  await input.fill('旧法规');
  await results.getByText('正在检索国家法规库 MCP').waitFor();
  await input.fill('《民诉法》第七条');
  release();
  await results.getByText(remote.title, {exact:true}).waitFor();
  assert.deepEqual(lookups, [['national','旧法规'],['national','民事诉讼法']]);
  assert.equal(await results.locator('article').count(),1);
  await results.getByText('一键添加').click();
  await results.locator('[data-collected-id="32"]').waitFor();
  await page.waitForFunction(() => document.querySelector('#law-directory-count').textContent === '2');
  await page.locator('#search-clear').click();
  await chooseScope('all');
  await input.fill(bodyQuery);
  await page.locator('#article-grid .card-content-snippet').filter({hasText:bodyQuery}).waitFor();
  await results.getByText(bodyLaw.title, {exact:true}).waitFor();
  assert.deepEqual(localQueries.at(-1), {q:bodyQuery, field:'all', branch:'all'});
  assert.deepEqual(lookups.at(-1), ['national',bodyQuery]);
  await page.locator('#search-clear').click();
  await showSidebar();
  await page.locator('#sidebar-nav [data-view="all"]').click();
  await chooseScope('title');
  await input.fill(aiQuery);
  await results.getByText(aiLaw.title, {exact:true}).waitFor();
  assert.deepEqual(localQueries.at(-1), {q:aiQuery, field:'title', branch:null});
  assert.deepEqual(lookups.at(-1), ['national',aiQuery]);
  await input.fill('示例仲裁委员会仲裁规则');
  await results.getByText(web.title).waitFor();
  assert.deepEqual(lookups.slice(-2), [['national','示例仲裁委员会仲裁规则'],['web','示例仲裁委员会仲裁规则']]);
  assert.equal(await results.locator('.authoritative-result-snippet').textContent(), web.snippet);
  assert(await results.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  if (process.env.STELLA_LAW_SHOTS) await page.screenshot({path:path.join(process.env.STELLA_LAW_SHOTS, `home-${width}-${dark}.png`)});
  await results.getByText('一键添加').click();
  await results.locator('[data-collected-id="42"]').waitFor();
  await page.waitForFunction(() => document.querySelector('#law-directory-count').textContent === '3');
  await input.fill('不可用条例');
  await results.getByText(/国家法规库暂不可用/).waitFor();
  await results.getByRole('button',{name:'重新检索'}).waitFor();
  await page.locator('#search-clear').click();
  await showSidebar();
  await sidebar.locator('.directory-label').filter({hasText:branch}).click();
  await page.waitForFunction(() => document.querySelectorAll('#article-grid .article-card').length === 2);
  await showSidebar();
  await sidebar.getByRole('button',{name:branch+'子目录'}).click();
  assert.equal(await sidebar.locator('.directory-label.active').count(), 1);
  await sidebar.getByText(web.title).click();
  await page.locator('.tab-page.active[data-article-id="42"] .tab-article-body-text').getByText('网页文章的知识库正文').waitFor();
}

async function readerRecovery(page, startURL) {
  let attempts = 0, polls = 0;
  const claim = {id: 1, issue_title: '示例问题', statement: '示例结论', review_status: 'pending',
    evidence: [{paragraph_index: 1, char_start: 0, quote: '网页文章的知识库正文'}]};
  await page.route('**/api/national-laws/library/42', route => route.fulfill({json: {
    is_candidate: true, document_kind: '仲裁规则', status_label: '有效'
  }}));
  await page.route('**/api/articles/42/knowledge-extract?*', route => {
    assert.equal(route.request().method(), 'POST');
    attempts++;
    return route.fulfill({json: {created:true}});
  });
  await page.route('**/api/articles/42/knowledge', route => {
    const job = {id: 7, status: 'failed', error: '402: 余额不足', processed_batches: 0, total_batches: 2};
    const claims = [{...claim, id: 2, review_status: 'rejected'}];
    if (attempts) {
      job.processed_batches = 1;
      job.error = '模型输出仍因长度限制中断';
      claims.push(claim);
    }
    if (attempts === 2) {
      job.status = ++polls === 1 ? 'running' : 'completed';
      if (polls > 1) claims.push({...claim, id: 3});
    }
    return route.fulfill({json: {claims, job}});
  });
  await page.goto(startURL);
  await page.evaluate(() => openArticleInTab(42, '示例仲裁委员会仲裁规则'));
  const pageRoot = page.locator('.tab-page.active[data-article-id="42"]');
  const info = pageRoot.locator('.article-law-info'), panel = pageRoot.locator('.article-knowledge-panel');
  await info.getByText(/仲裁规则/).waitFor({state:'attached'});
  assert.doesNotMatch(await info.textContent(), /疑似|待核对|有效/);
  await panel.getByText(/上次 AI 服务返回 402/).waitFor();
  assert.equal(await panel.locator('.article-knowledge-item').count(), 0);
  await panel.getByRole('button', {name:'重新提取', exact:true}).click();
  await panel.getByText('已完成 1/2 批').waitFor();
  await panel.getByText('1 条结论').waitFor();
  await panel.getByRole('button', {name:'继续提取', exact:true}).click();
  await panel.getByText('正在提取 1/2 批').waitFor();
  assert(await panel.locator('.article-knowledge-refresh').isDisabled());
  await panel.getByText('2 条结论').waitFor({timeout:7000});
  await panel.getByRole('button', {name:'展开关联知识'}).click();
  assert.equal(await panel.locator('.article-knowledge-item').count(), 2);
  assert.doesNotMatch(await panel.innerText(), /402|中断|已驳回|未完成/);
  assert.equal(attempts, 2);
  assert.equal(await panel.evaluate(el => el.scrollWidth <= el.clientWidth + 1), true);
}

async function checkInboxLayout(page) {
  const card = page.locator('#submit-modal-card');
  const labels = ['收录网页', '上传文件', '粘贴文件路径', '新建文章', '导入法规', '录音转写'];
  const measure = async source => {
    const layout = await card.evaluate(async root => {
      await Promise.allSettled(root.getAnimations({subtree:true})
        .filter(a => Number.isFinite(a.effect.getTiming().iterations)).map(a => a.finished));
      const panel = root.querySelector('.tab-panel.active');
      const nav = root.querySelector('.submit-source-tabs');
      const tabs = [...nav.querySelectorAll('[role="tab"]')];
      const bounds = nav.getBoundingClientRect();
      const rects = tabs.map(el => el.getBoundingClientRect());
      const clippedTabs = tabs.filter((tab, i) => {
        const r = rects[i];
        const overlaps = rects.some((other, j) => j < i && r.left < other.right && other.left < r.right
          && r.top < other.bottom && other.top < r.bottom);
        return overlaps || !r.width || !r.height || r.left < bounds.left || r.right > bounds.right
          || r.top < bounds.top || r.bottom > bounds.bottom
          || [tab, ...tab.querySelectorAll('span')].some(el => el.clientWidth &&
            (el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1));
      }).map(el => el.id);
      const close = root.querySelector('.submit-modal-close');
      const actions = [...panel.querySelectorAll(':scope > .modal-actions > button')];
      const box = el => {
        const {x, y, width, height} = el.getBoundingClientRect();
        return [x, y, width, height].map(Math.round);
      };
      const reachable = [close, ...actions].every(el => {
        const {x, y, width, height} = el.getBoundingClientRect();
        return x >= 0 && y >= 0 && x + width <= innerWidth && y + height <= innerHeight
          && el.contains(document.elementFromPoint(x + width / 2, y + height / 2));
      });
      // Read the inner controls first so WebKit accounts for a newly visible vertical scrollbar.
      const overflow = [root, nav, panel, ...panel.querySelectorAll('div,button,.file-selected')].reverse()
        .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 2)
        .map(el => [el.id || el.className, el.scrollWidth, el.clientWidth]);
      return {panel:panel.id, frame:[root, nav, close].map(box), actions:actions.map(box), reachable, overflow,
        clippedTabs, labels:tabs.map(tab => tab.innerText.trim())};
    });
    assert.equal(layout.panel, 'panel-' + source);
    assert(layout.reachable, source + ' buttons clipped or covered');
    assert.deepEqual(layout.overflow, [], source + ' horizontal overflow');
    assert.deepEqual(layout.clippedTabs, [], source + ' tabs outside navigation, overlapping or truncated');
    assert.deepEqual(layout.labels, labels, source + ' visible source labels');
    return layout;
  };
  const baseline = await measure('url');
  assert.equal(baseline.actions.length, 2);
  const nav = card.locator('.submit-source-tabs');
  for (const name of labels) {
    assert.equal((await nav.getByRole('tab', {name, exact:true}).innerText()).trim(), name);
  }
  await nav.getByRole('tab').first().focus();
  for (const [key, id] of [['ArrowDown', 'tab-file'], ['ArrowUp', 'tab-url']]) {
    await page.keyboard.press(key);
    assert.equal(await nav.locator('[aria-selected="true"]:focus').getAttribute('id'), id);
  }
  await card.locator('#btn-submit-url').focus();
  await page.keyboard.press('Tab');
  assert(await card.locator('.submit-modal-close').evaluate(el => document.activeElement === el));
  await page.keyboard.press('Shift+Tab');
  assert(await card.locator('#btn-submit-url').evaluate(el => document.activeElement === el));
  const settings = card.locator('[onclick*="toggleFeishuArticleSettings"]');
  await settings.click();
  await card.locator('#feishu-article-form-url').scrollIntoViewIfNeeded();
  assert.deepEqual(await measure('url'), baseline, 'Expanding Feishu settings moved the dialog or buttons');
  await settings.click();
  for (const source of ['file', 'localpath', 'blank', 'recording', 'national-law']) {
    await card.locator('#tab-' + source).click();
    const layout = await measure(source);
    assert.deepEqual(layout.frame, baseline.frame, source + ' moved the dialog or navigation');
    if (source !== 'national-law') assert.deepEqual(layout.actions, baseline.actions, source + ' moved the footer buttons');
    if (source === 'file') {
      await page.locator('#file-input').setInputFiles({
        name: '匿名文档' + 'v'.repeat(120) + '.pdf', mimeType: 'application/pdf', buffer: Buffer.from('fixture')
      });
      assert.deepEqual(await measure(source), layout, 'Long file name moved the dialog or buttons');
      // Resolve an import after switching pages. The originating panel owns its status and button.
      let finish;
      const wait = new Promise(resolve => { finish = resolve; });
      await page.route('**/api/submit/file', async route => {
        await wait;
        return route.fulfill({json:{success:true, title:'匿名文档', domains:[], summary:'示例'}});
      }, {times:1});
      await card.locator('#btn-submit-file').click();
      await card.locator('#panel-file .submit-progress').waitFor();
      await card.locator('#tab-blank').click();
      finish();
      await card.locator('#btn-submit-file:enabled').waitFor({state:'attached'});
      assert.equal(await card.locator('.submit-result:visible, .submit-progress:visible').count(), 0);
      await card.locator('#tab-file').click();
      await card.locator('#panel-file .submit-result').getByText('匿名文档').waitFor();
      assert.deepEqual(await measure(source), layout, 'Returning to a result moved the dialog or buttons');
    }
  }
}

async function checkCollectedLaws(page, width) {
  const items = Array.from({length:73}, (_, i) => ({
    id: 173 - i, bbbs: 'fixture-' + i, is_candidate: true,
    title: i ? '示例市公共服务管理规定（样本' + i + '）' : '示例市人民代表大会常务委员会关于加强公共文化设施管理的若干规定',
    issuer: law.issuer, category: law.category, status_label: law.status_label, effective_at: law.effective_at
  }));
  const list = page.locator('#national-law-collected');
  const checkPage = async index => {
    const rows = list.locator('.national-law-card');
    assert.match(await list.innerText(), /73\s*部/);
    assert.equal((await list.locator('.national-law-pages span').innerText()).replace(/\s/g, ''), (index + 1) + '/15');
    const expected = items.slice(index * 5, index * 5 + 5);
    assert.deepEqual(await rows.locator('h4').allInnerTexts(), expected.map(item => item.title));
    assert.equal(await rows.getByRole('button', {name:'打开正文'}).count(), 5);
    if (width < 1024) return;
    for (const text of await rows.allInnerTexts()) {
      for (const value of [law.issuer, law.category, law.status_label, law.effective_at]) assert(text.includes(value), text);
      assert.doesNotMatch(text, /公布/);
    }
    const clipped = await page.locator('#national-law-search').evaluate(root => {
      const bounds = root.getBoundingClientRect();
      const rows = [...root.querySelectorAll('#national-law-collected .national-law-card')];
      const hidden = rows.filter(row => {
        const r = row.getBoundingClientRect();
        return !r.height || r.top < bounds.top || r.bottom > bounds.bottom || r.bottom > innerHeight
          || [row, ...row.querySelectorAll('h4, .national-law-card-meta')].some(el =>
            !el.clientWidth || el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1);
      });
      return {scroll:root.scrollTop, overflow:Math.max(0, root.scrollHeight - root.clientHeight), hidden:hidden.map(row => row.dataset.bbbs)};
    });
    assert.deepEqual(clipped, {scroll:0, overflow:0, hidden:[]}, 'Five collected laws should fit without scrolling');
  };
  // Wait for the initial library request before substituting one anonymous response.
  await page.locator('#national-law-library-items .national-law-library-item').first().waitFor({state:'attached'});
  await page.route('**/api/national-laws/library', route => route.fulfill({json:{items}}), {times:1});
  await page.evaluate(() => loadNationalLawLibrary());
  try {
    await checkPage(0);
    await list.getByRole('button', {name:'下一页'}).click();
    await checkPage(1);
    await list.getByRole('button', {name:'上一页'}).click();
    await checkPage(0);
  } finally {
    await page.evaluate(() => loadNationalLawLibrary());
  }
}

async function inbox(browser, width, dark) {
  const nativeShell = browser.browserType().name() === 'webkit';
  const page = await browser.newPage({ viewport: { width, height: width === 1024 ? 768 : 900 },
    // The desktop shell disables registration itself. WebKit's injected blocker throws in sandboxed frames.
    ...(nativeShell ? { userAgent: 'LegalKB-NativeShell Fixture' } : { serviceWorkers: 'block' }),
    colorScheme: dark ? 'dark' : 'light', reducedMotion: width < 760 ? 'reduce' : 'no-preference' });
  const errors = [];
  page.setDefaultTimeout(5000);
  page.on('pageerror', error => {
    const message = error.stack?.slice(0, 350) || error.message;
    errors.push(message);
  });
  await page.addInitScript(dark => {
    if (window !== top) return;
    localStorage.setItem('stella.welcome.dismissed.v1', '1');
    localStorage.setItem('theme', dark ? 'dark' : 'light');
    localStorage.setItem('legal_kb_color_theme', dark ? 'teal' : 'gray');
  }, dark);
  const library = [{ id: 8, title: '示例法院工作指引', is_candidate: true }];
  const imports = [];
  let lastScan, submitted, urlCount = 0;
  await page.route('**/*', route => {
    const req = route.request(), url = new URL(req.url());
    if (url.origin !== origin) return route.abort();
    const key = url.pathname;
    if (key === '/' || key.startsWith('/static/')) {
      const file = path.join('frontend', key === '/' ? 'index.html' : key.slice(8));
      return fs.existsSync(file) && fs.statSync(file).isFile() ? route.fulfill({ path: file }) : route.fulfill({ status: 404 });
    }
    if (key === '/api/submit/url') {
      if (++urlCount > 1) return route.fulfill({ json: { success: false, duplicate: true, id: urlCount === 2 ? 42 : null, title: article.title, message: '相同正文' } });
      const result = { success: true, ...article, ai_summary_pending: true };
      return route.fulfill({ contentType: 'application/x-ndjson', body: '{"phase":"save"}\n' + JSON.stringify({ result }) + '\n' });
    }
    let data = {};
    if (key === '/api/articles') data = { articles: [], total: 0, page: 1, page_size: 20 };
    if (/^\/api\/(notes\/|domains|authors|tag-categories)/.test(key)) data = [];
    if (key === '/api/articles/42') data = article;
    if (key === '/api/articles/31') data = statute;
    if (key === '/api/national-laws/library/31') data = { ...law, id: 31, is_candidate: true };
    if (key === '/api/articles/32') data = { ...article, ...other, id: 32, content: '<p>另存的新版本</p>' };
    if (key === '/api/national-laws/status') data = { connected: true };
    if (key === '/api/national-laws/library') data = { items: library };
    if (key === '/api/national-laws/search') {
      const query = req.postDataJSON().query;
      data = query === '空结果' ? { results: [] } : { total: 2, results: [law, other] };
    }
    if (key === '/api/national-laws/import') {
      const post = req.postDataJSON();
      imports.push(post);
      if (post.bbbs === 'second' && post.conflict_action === 'confirm') {
        data = { requires_confirmation: true, conflicts: [{ id: 17, title: other.title }] };
      } else {
        const item = post.bbbs === 'second' ? { ...other, id: 32 } : { ...law, id: 31 };
        library.push({ ...item, is_candidate: true });
        data = { success: true, article_id: item.id, title: item.title };
      }
    }
    if (key === '/api/national-laws/update-scans') {
      lastScan = req.postDataJSON();
      data = { scan_id: 9, status: 'running' };
    }
    if (key === '/api/national-laws/update-scans/9') data = { scan: { status: 'completed', total: 1, processed: 1, current_count: 1 },
      items: [{ id: 1, article_id: 31, local_title: law.title, status: 'current', detail: { current: law } }] };
    if (key === '/api/national-laws/update-scans/9/apply') {
      submitted = req.postDataJSON();
      data = { results: [{ success: true }] };
    }
    return route.fulfill({ json: data });
  });
  try {
    const startURL = nativeShell ? origin + '/?native-shell=1' : origin;
    if (process.argv.includes('--reader')) {
      await readerRecovery(page, startURL);
      assert.deepEqual(errors, []);
      return;
    }
    if (process.argv.includes('--home')) {
      await homeSearch(page, width, dark, startURL);
      assert.deepEqual(errors, []);
      return;
    }
    await page.goto(startURL);
    await page.evaluate(() => openSubmitModal());
    await checkInboxLayout(page);
    await checkCollectedLaws(page, width);
    const panel = page.locator('#panel-national-law');
    const query = page.locator('#national-law-query');
    await query.fill('公共文化');
    await query.press('Enter');
    const results = page.locator('#national-law-search-results');
    await results.getByText(law.title, { exact: true }).waitFor();
    await results.getByRole('button', { name: '收录到知识库' }).first().click();
    await results.getByRole('button', { name: '打开正文' }).waitFor();
    assert.equal(imports.length, 1);
    const shot = async name => {
      if (!process.env.STELLA_LAW_SHOTS) return;
      await page.locator('#submit-modal-card').screenshot({path: path.join(process.env.STELLA_LAW_SHOTS, `${name}-${width}-${dark}.png`), animations:'disabled'});
    };
    const checkWidth = async () => {
      const overflow = await panel.evaluate(root => {
        // Measure contents first so WebKit accounts for the pane's vertical scrollbar.
        const nodes = [root, ...root.querySelectorAll('div,article,button,h4')].reverse();
        return nodes.filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 2)
          .map(el => el.id || el.className);
      });
      assert.deepEqual(overflow, []);
    };
    await shot('search');
    await checkWidth();
    const open = async (container, expected) => {
      const button = container.getByRole('button', { name: '打开正文' }).first();
      const id = await button.getAttribute('data-collected-id');
      await button.click();
      const reader = page.locator(`.tab-page.active[data-article-id="${id}"]`);
      await reader.locator('.tab-article-body-text').getByText(expected).first().waitFor();
      assert.equal(await page.locator('#submit-modal.open, #detail-modal.open').count(), 0);
      assert.equal(await page.locator(`.tab-page[data-article-id="${id}"]`).count(), 1);
      if (width > 760) {
        const tabs = page.locator('#tab-bar .article-tab-group.active');
        await tabs.waitFor();
        assert(await tabs.evaluate(el => {
          const rect = el.getBoundingClientRect();
          return el.contains(document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2));
        }), '顶部文章导航被遮挡');
        const bar = await tabs.boundingBox(), toolbar = await reader.locator('.tab-article-toolbar').boundingBox();
        assert(bar.y >= 0 && bar.y + bar.height <= toolbar.y + 1);
      }
      if (id === '31') {
        await reader.locator('.article-law-kind', {hasText: law.category}).waitFor({state:'attached'});
        assert.equal(await reader.locator('.tab-article-title').textContent(), law.title);
        const toc = reader.locator('.sidebar-toc-link');
        assert.equal(await toc.count(), 9);
        assert.match(await toc.last().textContent(), /第九条/);
        if (width === 1440) {
          assert(await toc.first().isVisible());
          assert(await reader.locator('.tab-article-notes').isVisible());
          assert(await reader.locator('.tab-article-meta .meta-tag').first().isVisible());
        }
        if (process.env.STELLA_LAW_SHOTS) await page.screenshot({
          path: path.join(process.env.STELLA_LAW_SHOTS, `reader-${width}-${dark}.png`), animations: 'disabled'
        });
      }
      if (width === 1440) await page.locator('[data-work-action="add"]').click();
      else await page.evaluate(() => openSubmitModal());
      await button.waitFor();
    };
    await open(results, '法规的知识库正文');
    if (width > 760) {
      assert.equal(await query.inputValue(), '公共文化');
      await query.press('Enter');
      await open(results, '法规的知识库正文');
      assert.equal(imports.length, 1);
      await page.locator('#national-law-mode-check').click();
      await page.locator('#btn-national-law-choose').click();
      await page.locator('#national-law-library-query').fill('公共文化');
      await page.locator('.national-law-library-item:visible input').check();
      await page.locator('#btn-national-law-selected').click();
      await page.getByText('检测完成').waitFor();
      assert.deepEqual(lastScan, { article_ids: [31] });
      await checkWidth();
      await shot('scan');
      await open(page.locator('#national-law-scan-items'), '法规的知识库正文');
      await page.waitForSelector('#national-law-scan-glow canvas', {state:'detached'});
      await page.evaluate(() => renderNationalLawScan({scan:{status:'running',total:2,processed:0},items:[]}));
      assert.equal(await page.locator('#national-law-scan-glow canvas').count(), 1);
      assert.equal(await panel.getByRole('progressbar').getAttribute('aria-valuenow'), '0');
      assert(await panel.getByRole('button', {name:'停止检测'}).isVisible());
      assert(!await page.locator('#national-law-scan-items').innerText());
      await page.evaluate(() => renderNationalLawScan({scan:{status:'running',total:2,processed:1},items:[]}));
      assert.equal(await panel.getByRole('progressbar').getAttribute('aria-valuenow'), '50');
      const detail = { comparison_version: 2, content_changed: true, local_content_hash: 'local', official_content_hash: 'official',
        target: law, excerpts: [{location: '第一条', local: '知识库测试内容', official: '官方测试内容'}] };
      const mixed = {scan: {status:'completed',total:5,processed:5,completed_at:'2026-12-13T09:20:00'}, items:[
        {id:1, article_id:31, status:'current', local_title:law.title, detail:{current:law}},
        {id:2, article_id:8, status:'unmatched', local_title:'示例法院工作指引'},
        {id:3, article_id:3, status:'pending_match', local_title:'关于进一步规范示例市公共文化设施建设项目申报和管理工作若干问题的实施意见（试行）', candidates:[law, other]},
        {id:4, article_id:31, status:'update_available', local_title:law.title, detail},
        {id:5, article_id:31, status:'review', local_title:law.title, detail},
      ]};
      await page.waitForSelector('#national-law-scan-glow canvas', {state:'attached'});
      await page.evaluate(data => renderNationalLawScan(data), mixed);
      assert(!await page.locator('#national-law-scan-glow').isVisible());
      await checkWidth();
      await shot('mixed');
      const filter = key => panel.locator(`[data-filter="${key}"]`).click();
      await filter('failed');
      assert.equal(await panel.getByRole('button', {name:'检索候选'}).count(), 1);
      assert.equal(await panel.getByRole('button', {name:'查找公开来源'}).count(), 1);
      assert.match(await page.locator('#national-law-scan-items').innerText(), /不代表文件失效/);
      await filter('review');
      const candidates = panel.locator('#national-law-candidate-3');
      await candidates.getByRole('radio').first().check();
      assert.match(await candidates.innerText(), /示例市人民代表大会常务委员会/);
      assert.match(await candidates.locator('a').first().getAttribute('href'), /^https:\/\/flk\.npc\.gov\.cn\/detail\?id=example/);
      await panel.locator('#national-law-confirm-3').check();
      await candidates.getByRole('radio').last().check();
      assert(!await panel.locator('#national-law-confirm-3').isChecked());
      await panel.locator('.national-law-update-checkbox:visible').check();
      await filter('update');
      await panel.locator('.national-law-evidence:visible summary').click();
      await panel.getByRole('radio', {name:'另存为新版本'}).check();
      await panel.getByRole('button', {name:'全选可更新项'}).click();
      await panel.getByRole('button', {name:'更新选中项'}).click();
      assert.match(await page.getByRole('alertdialog').innerText(), /另存新版本 1 部/);
      await page.keyboard.press('Escape');
      assert(await panel.isVisible());
      assert.equal(submitted, undefined);
      await panel.getByRole('button', {name:'更新选中项'}).click();
      await page.getByRole('button', {name:'确认更新', exact:true}).click();
      await panel.getByText('未发现变化', {exact:true}).waitFor();
      assert.deepEqual(submitted, {items:[{item_id:4, action:'new_version'}]});
      await page.locator('#national-law-mode-search').click();
      await results.getByRole('button', { name: '打开正文' }).waitFor();
      const conflict = results.locator('[data-bbbs="second"]');
      await conflict.getByRole('button', {name:'收录到知识库'}).click();
      await conflict.getByRole('button', {name:'取消'}).click();
      assert.equal(imports.length, 2);
      await conflict.getByRole('button', {name:'收录到知识库'}).click();
      await conflict.getByRole('button', {name:'另存为新版本'}).click();
      await open(conflict, '另存的新版本');
      assert.deepEqual(imports.at(-1), {bbbs:'second', conflict_action:'new_version', article_id:null});
      await query.fill('空结果');
      await query.press('Enter');
      await results.getByText(/未找到/).waitFor();
      await page.getByRole('button', {name:'清空检索'}).click();
      await shot('start');
    }
    await page.locator('#tab-url').click();
    await page.locator('#url-input').fill(article.source_url);
    await page.locator('#btn-submit-url').click();
    const result = page.locator('#submit-result');
    await result.getByText('收录成功').waitFor();
    await shot('url');
    await open(result, '网页文章的知识库正文');
    if (width > 760) {
      await page.locator('#btn-submit-url').click();
      await result.getByText('已在知识库中').waitFor();
      await open(result, '网页文章的知识库正文');
      await page.locator('#tab-national-law').click();
      assert(!await result.isVisible());
      await page.locator('#tab-url').click();
      await page.locator('#btn-submit-url').click();
      await result.getByText('相同正文').waitFor();
      assert.equal(await result.getByRole('button').count(), 0);
    }
    assert.deepEqual(errors, []);
  } finally {
    if (errors.length) console.error(errors);
    await page.close();
  }
}

(async () => {
  const useWebKit = process.argv.includes('--webkit');
  const browser = await (useWebKit ? webkit : chromium).launch({ headless: true,
    ...(useWebKit ? { executablePath: process.env.STELLA_TEST_WEBKIT_PATH } : {}) });
  try {
    for (const [width, dark] of [[1440,false],[1024,true],[1440,true],[1024,false],[390,false]]) {
      await inbox(browser, width, dark);
      console.log(process.argv.includes('--reader') ? 'Reader passed' : process.argv.includes('--home') ? 'Law directory passed' : 'Inbox passed', width, dark ? 'dark' : 'light');
    }
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
