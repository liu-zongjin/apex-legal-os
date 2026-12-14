// Optional browser QA: STELLA_PLAYWRIGHT_MODULE=/path/to/playwright node tests/sidebar_directory_browser.js [--webkit]
const { chromium, webkit } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const fs = require('fs');
const path = require('path');
const assert = require('assert');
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
    '/api/domains/suggestions/review': { items: [], total: 0 },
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
  await page.locator('#nav-sec-domain .directory-section-heading').click();
  assert(await page.locator('#section-domain').isVisible());
  await page.locator('#domain-list .directory-arrow').nth(1).click();
  await page.getByRole('button', { name: '党政领导干部依法履职与政绩观 0', exact: true }).click();
  assert.equal(await page.evaluate(() => state.subcategoryId), 102);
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
