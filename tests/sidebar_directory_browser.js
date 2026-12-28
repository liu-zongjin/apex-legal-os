// Optional browser QA: STELLA_PLAYWRIGHT_MODULE=/path/to/playwright node tests/sidebar_directory_browser.js [--webkit]
const { chromium, webkit } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const fs = require('fs');
const path = require('path');
const assert = require('assert');

async function checkHomeSidebarMotion(page) {
  const viewport = page.viewportSize();
  await page.setViewportSize({width: 1600, height: 870});
  await page.evaluate(() => {
    renderArticles(Array.from({length: 50}, (_, i) => ({
      id: 500 + i, title: '测试文章 ' + i, summary: '示例内容', created_at: '2026-01-01',
      domains: ['示例分类', '专题', '资料归档'],
      tags: Array.from({length: i % 16}, (_, j) => '示例专题 · 审查要点' + (j + 1))
    })));
    const grid = document.getElementById('article-grid');
    grid.querySelectorAll('.article-tag-toggle')[15].click();
    document.getElementById('tab-page-main').scrollTop = 420;
  });
  const inspect = () => page.evaluate(() => {
    const grid = document.getElementById('article-grid');
    const rows = [...grid.querySelectorAll('.article-tag-row')];
    const pinned = rows[15];
    return {
      scroll: document.getElementById('tab-page-main').scrollTop, rows: rows.length,
      measured: rows.every(row => Number(row.dataset.measuredWidth) === row.clientWidth),
      buttons: rows.filter(row => row.querySelector('.article-tag-toggle').offsetWidth).length,
      pinned: pinned.querySelector('.article-tag-toggle').getAttribute('aria-expanded'),
      fullHeight: parseFloat(pinned.style.getPropertyValue('--article-tags-expanded-height')) ===
        pinned.querySelector('.article-tag-items').scrollHeight,
      editor: getComputedStyle(document.getElementById('edit-body-modal')).left
    };
  });
  const before = await inspect();
  assert.equal(before.rows, 50);
  assert.equal(before.scroll, 420);
  assert.equal(before.pinned, 'true');
  assert.equal(before.editor, '240px');
  for (const collapsed of [true, false]) {
    const writes = await page.evaluate(async () => {
      const grid = document.getElementById('article-grid');
      const sidebar = document.getElementById('sidebar');
      let widths = 0, hidden = 0;
      const observer = new MutationObserver(records => {
        for (const record of records) {
          if (record.attributeName === 'data-measured-width') widths++;
          if (record.attributeName === 'hidden' && record.target.matches('.article-tag-toggle')) hidden++;
        }
      });
      observer.observe(grid, {subtree: true, attributeFilter: ['data-measured-width', 'hidden']});
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
      document.querySelector('#tab-page-main .sidebar-toggle').click();
      const deadline = performance.now() + 3000;
      while (sidebar.hasAttribute('data-sidebar-motion')) {
        if (performance.now() > deadline) throw new Error('Home sidebar motion did not finish');
        await frame();
      }
      await frame();
      await frame();
      observer.disconnect();
      return {widths, hidden};
    });
    assert.deepEqual(writes, {widths: 50, hidden: 0}, 'Measure each home row once per toggle');
    const current = await inspect();
    assert(current.measured && current.fullHeight);
    assert.equal(current.scroll, before.scroll);
    assert.equal(current.pinned, 'true');
    assert.equal(current.editor, collapsed ? '60px' : '240px');
    if (collapsed) assert(current.buttons < before.buttons, 'Wider rows fit more labels');
    else assert.deepEqual(current, before);
  }
  await page.evaluate(() => {
    document.getElementById('tab-page-main').scrollTop = 0;
    renderArticles(state.articles);
  });
  await page.setViewportSize(viewport);
}

async function checkDomainReview(page, output) {
  const evidence = [
    '行政机关未履行法定职责时行政复议申请期限的起算与举证责任分配',
    '行政复议决定的送达与生效', '行政复议中的听证程序', '行政复议申请材料补正',
    '电子证据在行政复议中的审查', '行政复议机关在多名申请人对同一行政行为分别申请复议时如何确定审查范围'
  ].map((title, i) => ({ id: i + 11, title }));
  const examples = evidence.slice(0, 2);
  const suggestions = [
    { id: 11, name: '行政复议', parent_id: 1, parent_name: '行政法', support_count: 6, review_key:'articles-before',
      other_parents: ['行政争议'], example_articles: examples, example_titles: examples.map(item => item.title) },
    { id: 12, name: '数据合规', parent_id: null, parent_name: null, support_count: 3, review_key:'review-before',
      example_titles: ['跨境数据流动的合规审查', '个人信息处理的授权范围'] }
  ];
  const unchanged = { has_changes: false, add: [], remove: [], subcategory_add: [], subcategory_remove: [], needs_ai: false };
  const changed = [
    { ...unchanged, id: 51, title: '行政处罚决定作出前的告知义务与听证程序中当事人陈述申辩权的保障',
      has_changes: true, add: ['行政法'], subcategory_add: ['行政处罚'], review_key: 'a', evidence:['行政处罚 · 标题含「行政处罚」'] },
    { ...unchanged, id: 52, title: '行政许可申请材料的补正期限', has_changes: true,
      add: ['行政法'], subcategory_add: ['行政许可'], review_key: 'b' }
  ];
  const unmatched = { key: 'c:101', label: '行政法 › 行政处罚', reason: '正文有「行政处罚」，标题和摘要里未找到识别词。' };
  const posts = [], previews = [];
  const singles = Array.from({length: 21}, (_, i) => ({
    id: i + 101, name: '行政赔偿' + (i + 1), parent_id: 1, parent_name: '行政法',
    example_titles: ['申请行政赔偿的受理条件与范围'], support_count: 1
  }));
  let merged = false;
  const mergeTitles = ['案外人执行异议之诉的审理范围', '申请执行人提起异议之诉的条件', '执行异议之诉中的举证责任',
    '执行异议与异议之诉的衔接', '执行异议之诉的起诉期限', '执行异议之诉的裁判方式'];
  const sample = {source_id:201, source_name:'执行异议之诉', source_domain:'强制执行',
    target_id:202, target_name:'执行异议之诉', target_domain:'执行异议与复议',
    review_key:'merge-review', original_count:2, total:6, incoming:2, overlap:2, conflicts:0, has_more:false,
    items:mergeTitles.map((title, i) => ({title, id:i+11, original:i<2, status:i<2?'将转入':i<4?'两处都有':'原有'}))};
  const catalogRoute = route => route.fulfill({json:[
    {id:20,domain:sample.source_domain, count:7, rule_terms:['司法拍卖','参与分配'], children:merged ? [] :
      [{id:201,name:sample.source_name,count:4,merge_target:{id:202,domain:sample.target_domain,name:sample.target_name}}]},
    {id:21,domain:sample.target_domain,count:merged?6:4,rule_terms:['执行异议','执行复议'],
      children:[{id:202,name:sample.target_name,count:merged?6:4,rule_terms:['执行异议之诉','许可执行之诉'],merged_ids:merged?[201]:[]}]}
  ]});
  let stalePage = false, evidenceKey = 'articles-before';
  const domainRoute = async route => {
    const request = route.request();
    const { pathname, searchParams } = new URL(request.url());
    const after = Number(searchParams.get('after_id'));
    if (request.method() === 'POST') posts.push(pathname);
    if (pathname.endsWith('/categories/merge-preview')) {
      if (stalePage) {
        const next = Number(searchParams.get('offset')) > 0;
        return route.fulfill({json:{...sample, total:21, has_more:!next, review_key:next?'changed':'original',
          items:Array.from({length:next?1:20}, (_,i) => ({...sample.items[0], id:i+1}))}});
      }
      return route.fulfill({json:sample});
    }
    if (pathname.endsWith('/categories/merge')) {
      merged = true;
      return route.fulfill({json:{id:202,domain:sample.target_domain,name:sample.target_name,count:6}});
    }
    if (pathname.endsWith('/discovery-status')) return route.fulfill({ json: {
      total: 52, processed: 52, queued: 0, pending_suggestions: posts.length ? 2 : 0, single_suggestions: singles.length
    } });
    if (pathname.endsWith('/suggestions/scan'))
      return route.fulfill({ json: { scanned: 52, next_after_id: 52, has_more: false } });
    if (pathname === '/api/domains/suggestions/11/articles' && request.method() === 'GET') {
      const items = evidence.map(item => ({ ...item, existing_paths: ['行政争议 › 行政复议'], match_source: '标题含主题名' }));
      return route.fulfill({ json: { items, total: items.length, has_more: false, review_key:evidenceKey } });
    }
    if (pathname.endsWith('/suggestions/12/approve')) {
      suggestions[1].review_key = 'review-after';
      return route.fulfill({status:409, json:{detail:'相关文章已变化，请重新核对'}});
    }
    if (pathname.endsWith('/suggestions/page')) {
      const filter = searchParams.get('filter');
      if (filter === 'single') {
        const offset = Number(searchParams.get('offset'));
        const rows = singles.filter(row => row.name.includes(searchParams.get('q') || ''));
        return route.fulfill({json:{items:rows.slice(offset,offset+20), total:rows.length, has_more:offset+20 < rows.length}});
      }
      const items = posts.length ? suggestions.filter(row =>
        (filter === 'all' || filter === (row.parent_id ? 'children' : 'roots')) &&
        row.name.includes(searchParams.get('q') || '')) : [];
      return route.fulfill({ json: { items, total: items.length, has_more: false } });
    }
    if (pathname.endsWith('/reclassify/preview')) {
      const mode = searchParams.get('mode');
      previews.push([mode, after]);
      if (mode === 'review') {
        const item = { ...unchanged, id: 1, title: '行政执法程序中的听证权', has_changes: true,
          review_key: 'r', unmatched: [unmatched] };
        const other = {...item, id:2, title:'交易纠纷处理实务', review_key:'r2', unmatched:[
          {key:'c:103', label:'合同法 › 买卖合同', reason:'标题和摘要里未找到识别词（买卖合同）。'},
          {key:'c:104', label:'合同法 › 违约责任', reason:'标题和摘要里未找到识别词（违约责任、违约金）。'},
          {key:'r:合同法', label:'合同法', reason:'相关词加权得分为 6 分，未达到 10 分。', requires:['c:103','c:104']}
        ]};
        return route.fulfill({ json: { mode, items: [item,other], next_after_id: 2, has_more: false } });
      }
      const items = after === 50 ? changed : after ? [] : Array.from({length: 50}, (_, i) => ({ ...unchanged, id: i + 1 }));
      return route.fulfill({ json: { mode: 'supplement', items, next_after_id: items.at(-1)?.id ?? null, has_more: !after } });
    }
    if (pathname.endsWith('/reclassify/apply'))
      return route.fulfill({ json: { processed: 1, scanned: 2, next_after_id: 52 } });
    return route.fallback();
  };
  const modal = page.locator('.directory-manager');
  const desktop = page.viewportSize();
  const capture = async (name, narrow = false) => {
    const sizes = narrow ? [desktop, {width: 1024, height: 768}, {width: 390, height: 844}] : [desktop];
    for (const size of sizes) {
      await page.setViewportSize(size);
      await page.evaluate(dark => {
        document.body.classList.toggle('dark-mode', dark);
        document.documentElement.classList.toggle('dark-mode', dark);
      }, size.width === 1024);
      await modal.screenshot({ path: path.join(output, `domain-${name}-${size.width}.png`), animations: 'disabled' });
      assert(await modal.locator('#directory-manager-domain').evaluate(el => el.scrollWidth <= el.clientWidth + 1),
        `${name} fits at ${size.width}px`);
    }
    if (narrow) await page.setViewportSize(desktop);
  };
  await page.route('**/api/domains/**', domainRoute);
  await page.evaluate(() => openDomainClassificationModal());
  await modal.locator('#domain-tab-suggestions').click();
  const find = modal.locator('#domain-find-suggestions');
  await find.waitFor();
  assert(await modal.getByText('21 个单篇主题', {exact:true}).isVisible());
  await capture('suggestions-empty', true);
  await modal.getByRole('button', {name:'手动新建分类'}).click();
  assert(await page.locator('#domain-category-name').evaluate(el => el === document.activeElement));
  await modal.locator('#domain-tab-suggestions').click();
  await modal.getByRole('button', {name:'查看单篇主题'}).click();
  await modal.locator('[data-topic="行政赔偿1"]').waitFor();
  assert.equal(await modal.locator('.domain-accept').count(), 0);
  await capture('single-topics', true);
  await modal.locator('#domain-suggestion-search').fill('行政赔偿21');
  await modal.locator('[data-topic="行政赔偿21"]').waitFor();
  assert.equal(await modal.locator('[data-topic]').count(), 1);
  await modal.locator('#domain-suggestion-search').fill('');
  await modal.locator('[data-topic="行政赔偿1"]').waitFor();
  await modal.locator('#domain-suggestions-more').click();
  await modal.locator('[data-topic="行政赔偿21"]').click();
  assert.equal(await page.locator('#domain-category-name').inputValue(), '行政赔偿21');
  assert((await modal.locator('#domain-classification-parents .active').textContent()).includes('行政法'));
  assert.deepEqual(posts, []);
  await modal.locator('#domain-tab-suggestions').click();
  await find.click();
  const list = modal.locator('#domain-classification-suggestions');
  const child = list.getByText('行政复议', {exact: true});
  const root = list.getByText('数据合规');
  await child.waitFor();
  await root.waitFor();
  await capture('suggestions', true);
  const suggestion = list.locator('.domain-suggestion-row').filter({has: page.getByText('行政复议', {exact: true})});
  assert.deepEqual(await suggestion.locator('.domain-article-link').allTextContents(), suggestions[0].example_titles);
  const expand = suggestion.locator('button.domain-support-badge');
  assert.match(await expand.textContent(), /查看全部\s*6\s*篇/);
  const [evidenceRequest] = await Promise.all([
    page.waitForRequest(request => new URL(request.url()).pathname === '/api/domains/suggestions/11/articles'), expand.click()
  ]);
  assert.deepEqual(Object.fromEntries(new URL(evidenceRequest.url()).searchParams), {offset: '0', limit: '20'});
  const links = modal.locator('.domain-evidence-list .domain-article-link');
  await links.nth(5).waitFor();
  assert.equal(await links.count(), 6);
  assert.match(await modal.locator('.domain-evidence-head').innerText(), /6 篇均已归入 行政争议 › 行政复议/);
  await capture('evidence', true);
  const articlePath = '**/api/articles/16';
  const articleRoute = route => route.request().method() === 'GET'
    ? route.fulfill({json: {...evidence[5], content: '<p>第六篇依据的正文</p>', source_type: 'file', tags: [], domains: []}})
    : route.fallback();
  await page.route(articlePath, articleRoute);
  await links.nth(5).click();
  const preview = page.locator('#domain-article-preview');
  await preview.getByText('第六篇依据的正文').waitFor();
  await page.keyboard.press('Escape');
  await preview.waitFor({state: 'hidden'});
  await page.unroute(articlePath, articleRoute);
  await links.nth(5).waitFor();
  assert.equal(await links.count(), 6);
  assert(await links.nth(5).evaluate(el => el === document.activeElement));
  await modal.getByRole('button', {name: /收起列表/}).click();
  await links.first().waitFor({state: 'hidden'});
  assert.equal(await suggestion.locator('.domain-accept').count(), 0);
  assert(await suggestion.getByText('查看目录').isVisible());
  await page.waitForFunction(() => !directoryState.busy);
  assert.deepEqual(posts, ['/api/domains/suggestions/scan']);
  await modal.locator('[data-filter="children"]').click();
  await child.waitFor();
  assert(!(await root.isVisible()));
  await modal.locator('[data-filter="roots"]').click();
  await child.waitFor({state: 'hidden'});
  await root.waitFor();
  await modal.locator('.domain-accept').click();
  await page.locator('[data-confirm="cancel"]').click();
  await page.waitForFunction(() => !directoryState.busy);
  assert.deepEqual(posts, ['/api/domains/suggestions/scan']);
  const search = modal.locator('#domain-suggestion-search');
  await search.fill('无匹配结果');
  await root.waitFor({state: 'hidden'});
  await modal.locator('#domain-review-reset').click();
  await child.waitFor();
  assert.equal(await search.inputValue(), '');

  await modal.locator('#domain-tab-history').click();
  const start = modal.locator('#domain-reclass-start');
  await start.waitFor();
  await capture('reclass-start', true);
  assert.deepEqual(previews, []);
  await modal.locator('.domain-automatic button').click();
  await page.locator('[data-confirm="cancel"]').press('Escape');
  await page.waitForFunction(() => !directoryState.busy);
  assert(await start.isVisible());
  await modal.getByRole('button', {name: /复核原分类/}).click();
  const reviewCheck = modal.locator('.domain-unmatched input').first();
  const apply = modal.locator('#domain-reclass-apply');
  await reviewCheck.waitFor();
  assert.deepEqual(previews, [['review', 0]]);
  assert(!(await reviewCheck.isChecked()));
  assert(await apply.isDisabled());
  assert.equal(await modal.locator('#domain-reclass-all').count(), 0);
  assert(await modal.getByText(unmatched.reason).isVisible());
  const group = modal.locator('.domain-review-card').nth(1);
  await group.locator('summary').click();
  const boxes = group.locator('input');
  assert(await boxes.nth(2).isDisabled());
  await boxes.first().check();
  await boxes.nth(1).check();
  await boxes.nth(2).check();
  await boxes.first().uncheck();
  assert(await boxes.nth(2).isDisabled());
  assert(!(await boxes.nth(2).isChecked()));
  await modal.locator('#domain-reclass-skip').click();
  assert(await apply.isDisabled());
  await group.locator('summary').click();
  await reviewCheck.check();
  assert(await apply.isEnabled());
  assert.match(await apply.textContent(), /移除\s*1\s*项/);
  await capture('reclass-review', true);
  await apply.click();
  await page.locator('[data-confirm="cancel"]').click();
  await page.waitForFunction(() => !directoryState.busy);
  assert.deepEqual(posts, ['/api/domains/suggestions/scan']);
  previews.length = 0;
  await modal.locator('#domain-tab-catalog').click();
  await modal.locator('#domain-tab-history').click();
  await start.click();
  const checks = modal.locator('.domain-reclass-row input[type=checkbox]');
  await checks.nth(1).waitFor({state: 'attached'});
  assert.deepEqual(previews, [['supplement', 0], ['supplement', 50]]);
  assert.deepEqual(await checks.evaluateAll(nodes => nodes.map(node => node.checked)), [false, false]);
  assert(await apply.isDisabled());
  await modal.locator('#domain-reclass-all').check();
  assert.deepEqual(await checks.evaluateAll(nodes => nodes.map(node => node.checked)), [true, true]);
  await modal.locator('#domain-reclass-skip').click();
  assert(await apply.isDisabled());
  await checks.first().press('Space');
  assert(await checks.first().isChecked());
  await capture('reclass-changes', true);
  await apply.click();
  const confirm = page.locator('[data-confirm="accept"]');
  await confirm.waitFor();
  assert.deepEqual(posts, ['/api/domains/suggestions/scan']);
  await page.keyboard.press('Tab');
  assert(await confirm.evaluate(el => el === document.activeElement));
  const [response] = await Promise.all([page.waitForResponse('**/api/domains/reclassify/apply'), confirm.click()]);
  assert.deepEqual(response.request().postDataJSON(), {after_id: 50, limit: 50, mode: 'supplement', selected: [{id: 51, review_key: 'a'}]});
  await page.waitForFunction(() => !directoryState.busy);
  assert(await modal.getByText(/已更新 1 篇，跳过 1 篇/).isVisible());
  assert.deepEqual(posts, ['/api/domains/suggestions/scan', '/api/domains/reclassify/apply']);
  await page.route('**/api/domains',catalogRoute);
  await page.evaluate(async () => { await loadDomains(); renderDomainChildOrder(); });
  await modal.locator('#domain-tab-catalog').click();
  const guide = modal.locator('.domain-rule-guide');
  await guide.locator(':scope > summary').click();
  await guide.getByText('执行异议与复议',{exact:true}).click();
  assert(await guide.getByText('执行异议之诉、许可执行之诉').isVisible());
  await guide.locator(':scope > summary').click();
  const duplicates = modal.locator('#domain-duplicates');
  stalePage = true;
  await duplicates.getByText('核对合并').click();
  await duplicates.locator('[data-next]').click();
  await duplicates.getByText('核对合并').waitFor();
  assert(!merged);
  stalePage = false;
  await duplicates.getByText('核对合并').click();
  await duplicates.locator('[data-merge]').waitFor();
  await page.evaluate(() => renderDomainChildOrder());
  assert(await duplicates.locator('[data-merge]').isVisible());
  await duplicates.getByText('取消').click();
  assert(!merged);
  await duplicates.getByText('核对合并').click();
  await duplicates.locator('[data-merge]').waitFor();
  assert.deepEqual(await duplicates.locator('.domain-article-link').allTextContents(), mergeTitles);
  assert.equal(await duplicates.getByText('原建议 · 将转入').count(), 2);
  await capture('merge', true);
  await duplicates.locator('[data-merge]').click();
  await page.locator('[data-confirm="cancel"]').click();
  assert(!merged);
  await duplicates.locator('[data-merge]').click();
  const [mergeResult] = await Promise.all([page.waitForResponse('**/api/domains/categories/merge'), confirm.click()]);
  assert.deepEqual(mergeResult.request().postDataJSON(), {source_id:201,target_id:202,review_key:'merge-review'});
  await page.waitForFunction(() => !directoryState.busy);
  await duplicates.waitFor({state:'hidden'});
  await modal.locator('#domain-tab-suggestions').click();
  await expand.waitFor();
  evidenceKey = suggestions[0].review_key = 'articles-after';
  await expand.click();
  await list.locator('[data-review-key="articles-after"]').waitFor();
  assert.equal(await links.count(), 0);
  await modal.locator('.domain-accept').click();
  const [approval] = await Promise.all([page.waitForResponse('**/api/domains/suggestions/12/approve'), confirm.click()]);
  assert.deepEqual(approval.request().postDataJSON(), {review_key:'review-before'});
  await list.locator('[data-review-key="review-after"]').waitFor();
  await page.waitForFunction(() => !directoryState.busy);
  await page.unroute('**/api/domains',catalogRoute);
  await page.evaluate(async () => { await loadDomains(); renderDomainChildOrder(); });
  await page.evaluate(() => closeDomainClassificationModal());
  await page.unroute('**/api/domains/**', domainRoute);
}

(async () => {
  const useWebKit = process.argv.includes('--webkit');
  const output =
    process.env.STELLA_DIRECTORY_QA_OUTPUT ||
    path.join(require('os').tmpdir(), useWebKit ? 'stella-directory-test-webkit' : 'stella-directory-test');
  fs.mkdirSync(output, { recursive: true });
  const root = process.cwd(),
    browser = await (useWebKit ? webkit : chromium).launch({
      headless: true,
      executablePath: useWebKit ? process.env.STELLA_TEST_WEBKIT_PATH : process.env.STELLA_CHROME_EXECUTABLE
    });
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    ...(useWebKit ? { userAgent: 'LegalKB-NativeShell Fixture' } : { serviceWorkers: 'block' }),
    reducedMotion: 'reduce'
  });
  const page = await context.newPage();
  await page.addInitScript(() => {
    if (window === top) localStorage.setItem('stella.welcome.dismissed.v1', '1');
  });
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const domains = [
    {
      id: 1,
      domain: '行政法',
      count: 17,
      children: [
        { id: 101, name: '行政处罚', count: 3 },
        { id: 102, name: '党政领导干部依法履职与政绩观', count: 0 }
      ]
    },
    { id: 2, domain: '行政法相关', count: 4, children: [] }
  ];
  const authors = [
    { author: '测试作者', count: 2 },
    { author: '测试作者甲', count: 3 }
  ];
  const cats = [
    {
      id: 11,
      name: '常用资料',
      count: 4,
      tags: [
        { id: 201, name: '案例分析', count: 2 },
        { id: 202, name: '法律实务长名称用于检查目录省略与弹窗换行效果', count: 2 }
      ]
    }
  ];
  let failDirectoryRefresh = false;
  const defaultOrder = [
    '宪法及宪法相关法', '民法商法', '行政法', '经济法', '社会法', '生态环境法', '刑法',
    '诉讼与非诉讼程序法', '仲裁规则', '其他规范性文件'
  ];
  const arbitration = {
    id: 103, title: '示例仲裁委员会关于多方争议合并审理及电子文书送达的仲裁规则（试行）', branch: '仲裁规则'
  };
  const laws = [
    { id: 1, title: '示例选举法', branch: '宪法及宪法相关法' },
    { id: 2, title: '示例商法', branch: '民法商法' },
    ...Array.from({ length: 100 }, (_, i) => ({ id: i + 3, title: '测试法规' + i, branch: '社会法' })),
    arbitration
  ];
  const writes = [];
  let lawOrder = defaultOrder, rejectSave = false;
  const fixtures = {
    '/api/stats': {total: 288, note_count: 186},
    '/api/articles/103': {
      ...arbitration, content: '<p>匿名示例仲裁规则正文</p>', domains: [], tags: [],
      source_type: 'file', created_at: '2026-01-01'
    },
    '/api/notes/103': [],
    '/api/domains': domains,
    '/api/authors': authors,
    '/api/tag-categories': cats,
    '/api/domains/pending-count': { count: 2 },
    '/api/domains/discovery-status': { queued: 0, total: 0, pending_suggestions: 0 },
    '/api/domains/suggestions': [],
    '/api/domains/suggestions/page': { items: [], total: 0, has_more: false },
    '/api/articles': { articles: [], total: 0, page: 1, page_size: 10 }
  };
  await page.route('**/*', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.startsWith('/api/')) {
      const method = route.request().method();
      if (method === 'GET' && url.pathname === '/api/national-laws/directory') {
        const items = lawOrder.flatMap(branch => laws.filter(law => law.branch === branch));
        return route.fulfill({ json: { items, branch_order: lawOrder, default_order: defaultOrder } });
      }
      if (method === 'PUT' && url.pathname === '/api/national-laws/directory/order') {
        const body = route.request().postDataJSON();
        writes.push(body);
        if (body.previous_order.join() !== lawOrder.join())
          return route.fulfill({status: 409, json: {detail: '顺序已变化'}});
        if (rejectSave) return route.fulfill({ status: 503, json: { detail: '模拟排序保存失败' } });
        lawOrder = body.order.length ? body.order : defaultOrder;
        return route.fulfill({ json: { branch_order: lawOrder, default_order: defaultOrder } });
      }
      if (method === 'DELETE' && url.pathname === '/api/domains/categories/102') {
        domains[0].children = domains[0].children.filter((x) => x.id !== 102);
        failDirectoryRefresh = true;
        return route.fulfill({ json: { ok: true } });
      }
      if (failDirectoryRefresh && url.pathname === '/api/domains')
        return route.fulfill({ status: 503, json: { detail: '模拟刷新失败' } });
      if (url.pathname === '/api/articles') {
        const domain = domains.find((row) => row.domain === url.searchParams.get('domain'));
        const childId = url.searchParams.get('subcategory_id');
        const total = childId ? domain?.children.find((row) => row.id === Number(childId))?.count : domain?.count;
        return route.fulfill({ json: { ...fixtures[url.pathname], total: total ?? 0 } });
      }
      return route.fulfill({ json: fixtures[url.pathname] || {} });
    }
    let file = url.pathname === '/' ? 'index.html' : url.pathname.replace(/^\/static\//, '');
    let target = path.join(root, 'frontend', file);
    if (!fs.existsSync(target) || fs.statSync(target).isDirectory())
      return route.fulfill({ status: 404, body: '' });
    const content = fs.readFileSync(target);
    const ext = path.extname(file);
    return route.fulfill({
      body: content,
      contentType:
        {
          '.html': 'text/html',
          '.js': 'application/javascript',
          '.css': 'text/css',
          '.svg': 'image/svg+xml',
          '.png': 'image/png'
        }[ext] || 'application/octet-stream'
    });
  });
  const waitForStartup = () => page.waitForFunction(() =>
    typeof appStartupComplete !== 'undefined' && appStartupComplete &&
    document.querySelector('#law-directory-count').textContent === '103'
  );
  await page.goto(useWebKit ? 'http://stella.test/?native-shell=1' : 'http://stella.test/');
  await waitForStartup();
  await page.evaluate(() => { showToast = () => {}; });
  await checkDomainReview(page, output);
  assert.deepEqual(errors, []);
  await page.evaluate(() => {
    window._testApiFetch = apiFetch;
  });
  await page.evaluate(() => setDirectoryExpansionMode('click'));
  const counts = () => page.locator('.directory-section-heading .directory-count').evaluateAll(rows =>
    Object.fromEntries(rows.map(node => [node.closest('.directory-section').dataset.section, node.textContent])));
  const totals = {laws:'103', domain:'2', customLib:'1', author:'2'};
  assert.deepEqual(await counts(), totals);
  await page.locator('#sidebar').screenshot({ path: path.join(output, 'sidebar-roots.png'), animations: 'disabled' });
  const viewGroup = page.locator('#nav-sec-view .nav-section-header');
  await viewGroup.press('Enter');
  assert.equal(await viewGroup.getAttribute('aria-expanded'), 'false');
  await page.keyboard.press('Tab');
  assert(await page.locator('#directory-search').evaluate(el => el === document.activeElement));
  await viewGroup.press('Space');
  assert.equal(await viewGroup.getAttribute('aria-expanded'), 'true');

  // Check the first layout at rail width, before the shell finishes expanding.
  const sidebarToggle = page.locator('#tab-page-main .sidebar-toggle');
  const shortcut = id => page.locator('[data-work-action="' + id + '"]');
  await page.locator('.law-directory-head .directory-section-heading').click();
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  const measure = expand => {
    if (expand) document.querySelector('#tab-page-main .sidebar-toggle').click();
    return [...document.querySelectorAll('#sidebar .directory-section-heading, #sidebar .directory-toolbar, #sidebar .btn-add, #sidebar .btn-stats')]
      .map(el => [el.offsetWidth, el.offsetHeight]);
  };
  const expanded = await page.evaluate(measure, false);
  const settled = width => page.waitForFunction(w => {
    const sidebar = document.querySelector('#sidebar');
    const rail = sidebar.querySelector('.work-sidebar-rail');
    return sidebar.offsetWidth === w && !rail.inert && !document.querySelector('#sidebar-nav').inert &&
      (w === 60 ? !document.querySelector('#sidebar-nav').offsetWidth : !rail.offsetWidth);
  }, width);

  // Sample the actual controls in both directions, including the horizontal
  // footer-to-rail movement. A width transition alone used to swap them instantly.
  const sample = duringFade => {
    const side = document.querySelector('#sidebar');
    const nav = document.querySelector('#sidebar-nav');
    const rail = side.querySelector('.work-sidebar-rail');
    const opacity = nav.offsetWidth ? Number(getComputedStyle(nav).opacity) : 0;
    if (duringFade && !(opacity > .08 && opacity < .92)) return false;
    const center = selector => {
      const r = side.querySelector(selector).getBoundingClientRect();
      return [r.left + r.width / 2, r.top + r.height / 2];
    };
    const pairs = [
      ['[data-view="all"] > svg', 'all'], ['#nav-sec-laws .directory-section-icon', 'laws'],
      ['.btn-add svg', 'add'], ['#sidebar-settings-btn svg', 'settings']
    ];
    return {
      width: side.getBoundingClientRect().right,
      left: document.querySelector('#tab-content-area').getBoundingClientRect().left,
      labels: opacity,
      railOpacity: rail.offsetWidth ? Number(getComputedStyle(rail).opacity) : 0,
      icons: pairs.map(([selector, id]) => {
        const [x, y] = center(selector);
        const [u, v] = center('[data-work-action="' + id + '"] svg');
        return { x: rail.offsetWidth ? u : x, y: rail.offsetWidth ? v : y,
          distance: nav.offsetWidth && rail.offsetWidth ? Math.hypot(x - u, y - v) : 0 };
      })
    };
  };
  const wide = await page.evaluate(sample);
  const duringFade = async () => (await page.waitForFunction(sample, true)).jsonValue();
  await sidebarToggle.click();
  const closing = await duringFade();
  await settled(60);
  const narrow = await page.evaluate(sample);
  assert.equal(await shortcut('laws').getAttribute('aria-current'), 'true');
  assert.deepEqual(await page.evaluate(measure, true), expanded, 'Buttons do not wrap during expansion');
  const openings = [await duringFade()];
  await settled(240);
  assert.deepEqual(await page.evaluate(measure, false), expanded);

  // Home navigation used a separate staggered fade that hid both sets of icons.
  for (const trigger of [shortcut('home'), shortcut('all'), page.locator('#tab-bar-home-btn')]) {
    await sidebarToggle.click();
    await settled(60);
    await trigger.click();
    openings.push(await duringFade());
    await settled(240);
  }
  for (const frame of openings) {
    assert(Math.max(frame.railOpacity, frame.labels) > .8, 'Keep the rail visible until the expanded icons take over');
  }
  for (const frame of [closing, ...openings]) {
    assert(frame.labels > 0 && frame.labels < 1, 'Labels fade progressively');
    assert(Math.abs(frame.width - frame.left) < 1, 'Workspace stays against the moving edge');
    assert(frame.icons.every(icon => icon.distance < 1.5), 'Each glyph crossfades at its moving center');
    assert(frame.icons[1].y < wide.icons[1].y && frame.icons[1].y > narrow.icons[1].y);
    assert(frame.icons[3].x < wide.icons[3].x && frame.icons[3].x > narrow.icons[3].x);
  }
  await sidebarToggle.click();
  await settled(60);
  await shortcut('home').press('Enter');
  await settled(240);
  assert(await page.locator('#section-view [data-view="all"]').evaluate(el => el === document.activeElement));
  await sidebarToggle.click();
  await page.waitForFunction(() => document.querySelector('#sidebar').offsetWidth < 165);
  const [beforeReverse, afterReverse] = await page.evaluate(() => {
    const x = () => document.querySelector('[data-work-action="settings"] svg').getBoundingClientRect().x;
    const first = x();
    document.querySelector('#tab-page-main .sidebar-toggle').click();
    return [first, x()];
  });
  assert(Math.abs(beforeReverse - afterReverse) < 12, 'Reversing continues from the current icon position');
  await settled(240);
  await checkHomeSidebarMotion(page);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await sidebarToggle.click();
  assert.equal(await page.locator('#sidebar').evaluate(el => el.offsetWidth), 60, 'Reduced motion switches immediately');
  await shortcut('laws').click();
  await sidebarToggle.click();
  assert.equal(await page.locator('#sidebar').evaluate(el => el.offsetWidth), 240);
  await sidebarToggle.click();
  await shortcut('laws').click();
  await page.locator('#directory-search').fill('合并审理');
  await page.locator('.law-directory-head .directory-arrow').click();
  await page.keyboard.press('Escape');
  await shortcut('laws').click();
  assert(await page.locator('#section-laws').isVisible());
  assert.equal(await page.locator('#directory-search').inputValue(), '合并审理');
  await shortcut('author').click();
  assert.equal(await page.locator('#directory-search').inputValue(), '');
  await page.locator('#author-list .directory-label').first().click();
  assert.equal(await shortcut('author').getAttribute('aria-current'), 'true');
  await shortcut('home').hover();
  await page.getByRole('tooltip', { name: '返回首页' }).waitFor();
  assert(await sidebarToggle.evaluate(el => {
    const box = el.getBoundingClientRect();
    return el.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
  }), 'The home hint should not cover the expand button');
  await sidebarToggle.click();

  await page.locator('#nav-sec-domain .directory-section-heading').click();
  assert(await page.locator('#section-domain').isVisible());
  await page.locator('#domain-list .directory-arrow').nth(1).click();
  await page.getByRole('button', { name: '党政领导干部依法履职与政绩观 0', exact: true }).click();
  assert.equal(await page.evaluate(() => state.subcategoryId), 102);
  for (const width of [769, 1180, 1181]) {
    await page.setViewportSize({ width, height: 768 });
    assert(await page.locator('#tab-page-main > .topbar').evaluate(bar => {
      const rect = selector => bar.querySelector(selector).getBoundingClientRect();
      return rect('.page-title').right <= rect('.search-bar').left &&
        rect('.fuzzy-toggle').right <= innerWidth && rect('.topbar-tactile-add').right <= innerWidth;
    }), 'Long directory names leave room for the search and add controls at ' + width);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole('button', { name: '行政法 17', exact: true }).click();
  assert.equal(await page.evaluate(() => state.domain), '行政法');
  assert.equal(await page.evaluate(() => state.subcategoryId), null);
  await page.getByRole('button', { name: '行政法 17', exact: true }).click();
  assert.equal(await page.evaluate(() => state.domain), '行政法');
  await page.locator('#directory-search').fill('党政');
  assert.deepEqual(await counts(), totals, 'Filtering the tree preserves totals');
  assert(
    await page
      .getByRole('button', { name: '党政领导干部依法履职与政绩观 0', exact: true })
      .isVisible()
  );
  await page.locator('#directory-search').fill('');
  assert.equal(await page.evaluate(() => state.domain), '行政法');
  await page.locator('#nav-sec-author .directory-section-heading').click();
  assert(!(await page.locator('#section-domain').isVisible()));
  await page.getByRole('button', { name: '测试作者 2', exact: true }).click();
  assert.equal(await page.evaluate(() => state.domain), null);
  assert.equal(await page.evaluate(() => state.author), '测试作者');
  await page.getByRole('button', { name: '管理目录', exact: true }).click();
  await page.waitForTimeout(100);
  assert(await page.getByRole('tab', { name: '专业领域', exact: true }).isVisible());
  const tabs = page.locator('[data-manager-tab]');
  assert.deepEqual(await tabs.evaluateAll(nodes => nodes.map(node => node.dataset.managerTab)),
    ['laws', 'domain', 'customLib', 'author']);
  assert.equal(await tabs.nth(1).getAttribute('aria-selected'), 'true');
  await page.evaluate(() => {
    document.getElementById('tab-page-main').style.display = 'none';
  });
  assert(await page.locator('#domain-classification-modal').isVisible());
  await page.evaluate(() => {
    document.getElementById('tab-page-main').style.display = '';
  });
  await page.getByRole('tab', { name: '自定义库', exact: true }).click();
  assert(await page.getByRole('button', { name: '常用资料改名', exact: true }).isVisible());
  await page.getByRole('button', { name: '常用资料改名', exact: true }).click();
  await page.locator('#directory-action-name').fill('新的资料库');
  await page.evaluate(() => {
    apiFetch = async () => {
      throw new Error('模拟保存失败');
    };
  });
  await page.locator('#directory-action-submit').click();
  await page.waitForTimeout(80);
  assert.equal(await page.locator('#directory-action-name').inputValue(), '新的资料库');
  assert.equal(await page.evaluate(() => _tagCategoriesCache[0].name), '常用资料');
  assert(await page.locator('#directory-action-error').textContent());
  await page.locator('#directory-action-modal .btn-secondary').click();
  await page.evaluate(() => {
    apiFetch = window._testApiFetch;
  });
  await page.getByRole('tab', { name: '专业领域', exact: true }).click();
  await page.getByRole('button', { name: '党政领导干部依法履职与政绩观删除', exact: true }).click();
  await page.locator('#directory-action-submit').click();
  await page.waitForTimeout(120);
  assert.equal(
    await page.evaluate(() => _domainsEditorCache[0].children.some((x) => x.id === 102)),
    false
  );
  assert.equal(
    await page.evaluate(() =>
      JSON.parse(localStorage.getItem(DOMAINS_OFFLINE_CACHE_KEY))[0].children.some(
        (x) => x.id === 102
      )
    ),
    false
  );
  await page.getByRole('tab', { name: '自定义库', exact: true }).click();
  await page.screenshot({ path: path.join(output, 'manager-light-1440.png') });
  await page.evaluate(() => {
    document.documentElement.classList.add('dark-mode');
    document.body.classList.add('dark-mode');
  });
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.waitForTimeout(300);
  await page.screenshot({ path: path.join(output, 'manager-dark-1024.png') });
  await page.evaluate(() => closeDomainClassificationModal());
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.evaluate(() => {
    document.documentElement.classList.remove('dark-mode');
    document.body.classList.remove('dark-mode');
    setDirectoryExpansionMode('hover');
    directoryState.expanded.clear();
    refreshKnowledgeDirectory();
  });
  await page.mouse.move(700, 500);
  await page.locator('#nav-sec-domain .directory-section-heading').hover();
  await page.waitForTimeout(280);
  assert(await page.locator('#section-domain').isVisible());
  // A quick click replaces the hovered row before its delayed submenu opens.
  const domainArrow = page.locator('#domain-list .directory-arrow:enabled').first();
  await domainArrow.evaluate(button => {
    button.closest('.directory-row').dispatchEvent(new PointerEvent('pointerenter', { pointerType: 'mouse' }));
    button.nextElementSibling.click();
  });
  await domainArrow.hover();
  await page.locator('#domain-list .directory-arrow[aria-expanded="true"]').first().waitFor();
  await domainArrow.click();
  await page.waitForTimeout(160);
  assert.equal(await domainArrow.getAttribute('aria-expanded'), 'false', 'Clicking the arrow keeps the hovered row closed');
  assert.deepEqual(errors, []);
  await page.locator('#nav-sec-domain .directory-section-heading').hover();
  assert(!(await page.getByRole('button', { name: '行政处罚 3', exact: true }).isVisible()));
  await page.getByRole('button', { name: '行政法 17', exact: true }).hover();
  await page.waitForTimeout(120);
  assert(await page.getByRole('button', { name: '行政处罚 3', exact: true }).isVisible());
  await page.getByRole('button', { name: '行政法相关 4', exact: true }).hover();
  await page.waitForTimeout(200);
  assert(!(await page.getByRole('button', { name: '行政处罚 3', exact: true }).isVisible()));
  assert(await page.locator('#section-domain').isVisible());
  await page.mouse.move(700, 500);
  await page.waitForTimeout(100);
  assert(await page.locator('#section-domain').isVisible());
  await page.waitForTimeout(220);
  assert(!(await page.locator('#section-domain').isVisible()));
  await page.locator('#nav-sec-customLib .directory-section-heading').hover();
  await page.waitForTimeout(280);
  assert(!(await page.getByRole('button', { name: '案例分析 2', exact: true }).isVisible()));
  await page.getByRole('button', { name: '常用资料 4', exact: true }).hover();
  await page.mouse.move(700, 500);
  await page.waitForTimeout(160);
  assert(!(await page.getByRole('button', { name: '案例分析 2', exact: true }).isVisible()));
  await page.locator('#nav-sec-customLib .directory-section-heading').hover();
  await page.waitForTimeout(280);
  await page.getByRole('button', { name: '常用资料 4', exact: true }).hover();
  await page.waitForTimeout(120);
  assert(await page.getByRole('button', { name: '案例分析 2', exact: true }).isVisible());
  await page.mouse.move(700, 500);
  await page.waitForTimeout(300);
  assert(!(await page.getByRole('button', { name: '案例分析 2', exact: true }).isVisible()));
  await page.locator('#nav-sec-domain .directory-section-heading').hover();
  await page.waitForTimeout(80);
  await page.mouse.move(700, 500);
  await page.waitForTimeout(300);
  assert(!(await page.locator('#section-domain').isVisible()));
  await page.locator('#nav-sec-domain .directory-section-heading').hover();
  await page.waitForTimeout(60);
  await page.evaluate(() => setDirectoryExpansionMode('click'));
  await page.waitForTimeout(300);
  assert(!(await page.locator('#section-domain').isVisible()));
  await page.locator('#nav-sec-domain .directory-section-heading').click();
  await page.locator('#domain-list .directory-arrow').nth(1).click();
  const before = await page.evaluate(() => [...directoryState.expanded]);
  await page.locator('#directory-search').fill('行政处罚');
  await page.locator('#domain-list .directory-arrow').nth(0).click();
  await page.locator('#directory-search').fill('');
  assert.deepEqual(await page.evaluate(() => [...directoryState.expanded]), before);
  await page.evaluate(() => refreshKnowledgeDirectory());
  assert(await page.getByRole('button', { name: '行政处罚 3', exact: true }).isVisible());
  await page.screenshot({ path: path.join(output, 'sidebar-light-1440.png') });
  await page.reload();
  await page.waitForTimeout(1600);
  await page.evaluate(
    ({ domains, authors, cats }) => {
      _domainsEditorCache = domains;
      _authorsEditorCache = authors;
      _tagCategoriesCache = cats;
      initKnowledgeDirectory();
    },
    { domains, authors, cats }
  );
  assert.equal(await page.evaluate(() => directoryState.mode), 'click');
  assert(await page.locator('#section-domain').isVisible());
  await page.evaluate(() => {
    document.documentElement.style.setProperty('--apex-accent', '#456a57');
    document.body.style.setProperty('--sb-ink', '#31473a');
  });
  await page.screenshot({ path: path.join(output, 'sidebar-theme-1440.png') });
  await page.getByRole('button', { name: '管理目录', exact: true }).click();
  await page.getByRole('tab', { name: '专业领域', exact: true }).focus();
  await page.keyboard.press('Home');
  assert.equal(await tabs.first().getAttribute('aria-selected'), 'true');
  await page.keyboard.press('ArrowLeft');
  assert.equal(await tabs.last().getAttribute('aria-selected'), 'true');
  await page.keyboard.press('ArrowRight');
  assert.equal(await tabs.first().getAttribute('aria-selected'), 'true');
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('ArrowRight');
  assert(
    (await page
      .getByRole('tab', { name: '自定义库', exact: true })
      .getAttribute('aria-selected')) === 'true'
  );
  await page.keyboard.press('Escape');
  assert(!(await page.locator('#domain-classification-modal').isVisible()));
  // Touch is verified on the same production DOM using dispatch of a touch pointer.
  await page
    .locator('#nav-sec-author .directory-section-heading')
    .dispatchEvent('pointerenter', { pointerType: 'touch' });
  await page.waitForTimeout(300);
  assert(!(await page.locator('#section-author').isVisible()));
  await page.locator('#nav-sec-author .directory-section-heading').click();
  assert(await page.locator('#section-author').isVisible());
  assert.deepEqual(errors, []);
  await page.evaluate(() => {
    document.body.classList.add('dark-mode');
    document.documentElement.classList.add('dark-mode');
  });
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.getByRole('button', { name: '管理目录', exact: true }).click();
  await page.getByRole('tab', { name: '专业领域', exact: true }).click();
  await page.evaluate(() => {
    window._qaDirs = _domainsEditorCache;
    _domainsEditorCache = [
      {
        id: 1,
        domain: '行政法',
        count: 80,
        children: Array.from({ length: 80 }, (_, i) => ({
          id: 1000 + i,
          name: `较长的行政法律主题分类名称用于检查滚动与换行 ${i}`,
          count: i
        }))
      }
    ];
    renderDomainChildOrder();
    refreshKnowledgeDirectory();
  });
  assert(
    await page
      .locator('#domain-classification-modal .domain-modal-content')
      .first()
      .evaluate((el) => el.scrollHeight > el.clientHeight)
  );
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  if (!useWebKit) {
    const cdp = await context.newCDPSession(page);
    await cdp.send('Emulation.setEmulatedMedia', {
      features: [{ name: 'prefers-reduced-transparency', value: 'reduce' }]
    });
    assert.equal(
      await page.locator('.directory-manager').evaluate((el) => getComputedStyle(el).backdropFilter),
      'none'
    );
    await cdp.detach();
  }
  await page.screenshot({ path: path.join(output, 'manager-long-1024.png') });
  await page.evaluate(() => {
    _domainsEditorCache = window._qaDirs;
    closeDomainClassificationModal();
  });
  assert(
    await page
      .locator('.sidebar-footer')
      .evaluate((el) => el.getBoundingClientRect().bottom <= innerHeight)
  );
  assert.deepEqual(errors, []);

  // The manager includes empty branches. Only branches with articles belong in the sidebar.
  failDirectoryRefresh = false;
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.reload();
  await waitForStartup();
  const manager = page.locator('#directory-manager-extra');
  const rows = manager.locator('.directory-manager-row[data-sort-kind="law"]');
  const handles = rows.locator(':scope > .directory-drag-handle');
  const search = page.locator('#law-manager-search');
  const sidebarLabels = page.locator('#law-list > .directory-node > .directory-row > .directory-label > span');
  const checkOrder = async expected => {
    assert.deepEqual(await handles.evaluateAll(nodes => nodes.map(el => el.getAttribute('aria-label'))),
      expected.map(name => `调整${name}顺序`));
    assert.deepEqual(await sidebarLabels.allTextContents(),
      expected.filter(name => laws.some(law => law.branch === name)));
    assert.equal(await page.locator('#law-directory-count').textContent(), '103');
  };
  const openLawManager = async () => {
    const [refresh] = await Promise.all([
      page.waitForResponse('**/api/national-laws/directory'),
      page.getByRole('button', { name: '管理目录', exact: true }).click()
    ]);
    await refresh.finished();
    assert.equal(await tabs.first().getAttribute('aria-selected'), 'true');
    await manager.locator('.directory-drag-handle:enabled').first().waitFor();
    await checkOrder(lawOrder);
  };
  const checkSave = async (action, order) => {
    const previous_order = lawOrder;
    const sent = writes.length;
    const [response] = await Promise.all([
      page.waitForResponse(res => res.url().endsWith('/api/national-laws/directory/order')),
      action()
    ]);
    assert.equal(response.status(), rejectSave ? 503 : 200);
    await response.finished();
    await page.waitForFunction(() => !directoryState.busy);
    assert.deepEqual(writes.slice(sent), [{ order, previous_order }]);
    await checkOrder(rejectSave ? previous_order : order.length ? order : defaultOrder);
  };
  await page.locator('#nav-sec-laws .directory-section-heading').click();
  await sidebarLabels.first().waitFor();
  await page.locator('#directory-search').fill('合并审理');
  assert.deepEqual(await sidebarLabels.allTextContents(), ['仲裁规则']);
  assert(await page.locator('#law-list').getByText(arbitration.title).isVisible());
  assert.deepEqual(await counts(), totals);

  // The long title is clamped in the tree. Its full text is available by pointer and keyboard.
  const lawTooltip = page.locator('#directory-name-tooltip');
  const longLaw = page.locator('#law-list .directory-label').filter({ hasText: arbitration.title });
  const checkTooltip = async () => {
    await lawTooltip.waitFor({ timeout: 2000 });
    assert.equal(await lawTooltip.textContent(), arbitration.title);
    assert(await lawTooltip.evaluate(el => {
      const box = el.getBoundingClientRect();
      return box.x >= 0 && box.y >= 0 && box.right <= innerWidth && box.bottom <= innerHeight &&
        el.clientHeight >= el.scrollHeight && getComputedStyle(el).pointerEvents === 'none';
    }));
  };
  const tooltipHidden = () => lawTooltip.waitFor({ state: 'hidden', timeout: 1500 });
  await longLaw.hover();
  await checkTooltip();
  assert(!await longLaw.locator('span').evaluate(el => el.closest('[title]')?.title), 'No native tooltip');
  await page.screenshot({ path: path.join(output, 'directory-name-tooltip.png'), animations: 'disabled' });
  await page.mouse.move(700, 500);
  await tooltipHidden();
  await page.locator('#law-list > .directory-node > .directory-row > .directory-label').press('Tab');
  assert(await longLaw.evaluate(el => document.activeElement === el));
  await checkTooltip();
  await page.keyboard.press('Escape');
  await tooltipHidden();
  await page.locator('#directory-search').focus();
  await longLaw.hover();
  await checkTooltip();
  await page.setViewportSize({width: 780, height: 540});
  await page.mouse.move(550, 350);
  await longLaw.hover();
  await checkTooltip();
  await page.locator('#sidebar-nav').evaluate(el => {
    const before = el.scrollTop;
    el.scrollTop = before > 4 ? before - 4 : before + 4;
    if (before === el.scrollTop) throw Error('Expected a scrollable directory');
  });
  await tooltipHidden();
  await page.setViewportSize({width: 1440, height: 900});
  await page.locator('#directory-search').fill('示例选举法');
  await tooltipHidden();
  await page.locator('#law-list').getByText('示例选举法', { exact: true }).hover();
  await page.waitForTimeout(250);
  assert(!(await lawTooltip.isVisible()), 'A short title needs no tooltip');
  await page.locator('#directory-search').fill('');
  await openLawManager();
  assert.equal(await manager.locator('.directory-row-actions').count(), 0);
  assert.match(await rows.nth(2).textContent(), /行政法.*0/);
  assert(await rows.nth(2).locator('.law-branch-toggle').isDisabled());
  await page.screenshot({ path: path.join(output, 'laws-light-1440.png'), animations: 'disabled' });

  // Move the first branch past a populated branch and an empty one, cancelling the first attempt.
  const dragFirst = async () => {
    await handles.first().hover();
    const origin = await rows.first().boundingBox();
    await page.mouse.down();
    await page.mouse.move(origin.x + 20, origin.y + origin.height / 2 + 8, {steps: 2});
    await manager.locator('.directory-sorting-roots').waitFor();
    const target = await rows.nth(2).boundingBox();
    await page.mouse.move(target.x + target.width / 2, target.y + target.height * 0.75, { steps: 8 });
    await manager.locator('.directory-drop-after[data-sort-index="2"]').waitFor();
    assert.equal(await manager.locator('.directory-shift-up').count(), 2);
    assert(Math.abs((await rows.nth(1).boundingBox()).y - origin.y) <= 1, 'Rows move into the gap');
  };
  await rows.nth(1).locator('.law-branch-toggle').click();
  await dragFirst();
  await page.keyboard.press('Escape');
  await page.mouse.up();
  assert(await manager.isVisible());
  assert.equal(await manager.locator('.directory-dragging, .directory-drop-after, .directory-shift-up').count(), 0);
  assert.equal(await rows.nth(1).locator('.law-branch-toggle').getAttribute('aria-expanded'), 'true');
  await rows.nth(1).locator('.law-branch-toggle').click();
  await checkOrder(defaultOrder);
  assert.equal(writes.length, 0);
  const dragged = [defaultOrder[1], defaultOrder[2], defaultOrder[0], ...defaultOrder.slice(3)];
  await dragFirst();
  await checkSave(() => page.mouse.up(), dragged);
  await tabs.first().press('Escape');
  assert(!(await manager.isVisible()));
  await openLawManager();
  await page.reload();
  await waitForStartup();
  await page.locator('#nav-sec-laws .directory-section-heading').click();
  await openLawManager();
  await checkOrder(dragged);

  const movedLast = [...dragged.slice(1), dragged[0]];
  await checkSave(() => handles.first().press('Alt+End'), movedLast);
  assert(await handles.last().evaluate(el => el === document.activeElement));
  await checkSave(() => handles.last().press('Alt+Home'), dragged);
  rejectSave = true;
  await checkSave(() => handles.first().press('Alt+End'), movedLast);
  assert.match(await page.locator('#law-manager-status').textContent(), /未保存/);
  rejectSave = false;
  // A second window saved a different order. A stale edit must refresh instead of overwriting it.
  lawOrder = movedLast;
  const [conflictRefresh] = await Promise.all([
    page.waitForResponse('**/api/national-laws/directory'),
    handles.first().press('Alt+ArrowDown')
  ]);
  await conflictRefresh.finished();
  await page.waitForFunction(() => document.getElementById('law-manager-status').textContent.includes('其他页面'));
  await checkOrder(movedLast);
  await checkSave(() => handles.last().press('Alt+Home'), dragged);
  const beforeOffline = writes.length;
  await page.evaluate(() => {
    Object.defineProperty(navigator, 'onLine', { configurable: true, value: false });
  });
  await handles.first().press('Alt+End');
  await checkOrder(dragged);
  await page.evaluate(async items => {
    articleOfflineSnapshot = { articles: items.map(item => ({ ...item, law_branch: item.branch })) };
    await loadLawDirectory(true);
    delete navigator.onLine;
  }, laws);
  assert.match(await page.locator('#law-manager-status').textContent(), /离线/);
  assert.equal(await manager.locator('.directory-drag-handle:enabled').count(), 0);
  await checkOrder(dragged);
  assert.equal(writes.length, beforeOffline);
  await page.locator('#law-manager-refresh').click();
  await manager.locator('.directory-drag-handle:enabled').first().waitFor();
  await checkOrder(dragged);
  await search.fill('示例');
  assert.equal(await rows.count(), 3);
  assert.equal(await manager.locator('.directory-drag-handle:enabled').count(), 0);
  assert(await page.locator('#law-manager-reset').isDisabled());
  await search.press('Escape');
  assert.equal(await search.inputValue(), '');
  await checkOrder(dragged);
  await checkSave(() => page.locator('#law-manager-reset').click(), []);

  await search.fill('社会法');
  assert.equal(await rows.count(), 1);
  assert.match(await rows.first().textContent(), /社会法.*100/);
  assert(await handles.first().isDisabled());
  const result = manager.locator('.law-manager-article');
  assert.equal(await result.count(), 30);
  await manager.locator('.law-manager-more').click();
  assert.equal(await result.count(), 60);
  await search.fill('合并审理');
  await result.waitFor();
  assert.equal(await result.textContent(), arbitration.title);
  assert(await handles.first().isDisabled());
  const toggle = manager.locator('.law-branch-toggle');
  await toggle.click();
  assert(!(await result.isVisible()));
  await toggle.click();
  assert(await result.isVisible());
  await page.evaluate(() => {
    document.body.classList.add('dark-mode');
    document.documentElement.classList.add('dark-mode');
  });
  for (const [width, height] of [[1024, 768], [390, 844]]) {
    await page.setViewportSize({ width, height });
    await page.screenshot({ path: path.join(output, `laws-dark-${width}.png`), animations: 'disabled' });
    assert(await page.locator('.directory-manager').evaluate(el => {
      const bounds = el.getBoundingClientRect();
      const controls = el.querySelectorAll('[data-manager-tab], #law-manager-search, #law-manager-reset, #law-manager-refresh, .law-manager-article, .law-branch-toggle');
      return bounds.left >= -1 && bounds.right <= innerWidth + 1 && [...controls].every(node => {
        const rect = node.getBoundingClientRect();
        return rect.left >= bounds.left - 1 && rect.right <= bounds.right + 1;
      });
    }), 'Law management controls fit at ' + width);
  }
  await result.click();
  await page.locator('.tab-page.active[data-article-id="103"] .tab-article-body-text')
    .getByText('匿名示例仲裁规则正文').waitFor();
  assert(!(await page.locator('#domain-classification-modal').isVisible()));
  assert.deepEqual(errors, []);
  console.log('browser directory workflows passed; light/dark/theme screenshots saved');
  await browser.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
