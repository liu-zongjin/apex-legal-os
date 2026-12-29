/* Only bundled Chromium, a disposable profile, and intercepted fictional data. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');

const frontend = path.resolve(__dirname, '..', 'frontend');
const origin = 'http://127.0.0.1:43210';
const reads = ['knowledge', 'cases', 'schedule', 'article_details', 'contacts', 'case_records',
  'case_materials', 'deadlines', 'business_finance', 'documents', 'saved_memories'];
const writes = ['create_case', 'create_article', 'create_todo', 'add_material'];
const grants = (...keys) => Object.fromEntries([...reads, ...writes].map(key => [key, keys.includes(key)]));
const records = [
  ['write', 'success', '新建案件', '示例合同纠纷 · #26', '/case-manager?case_id=26'],
  ['read', 'success', '查看最近收录的文章', '本次返回 3 条', '/?open_article=7'],
  ['write', 'failed', '保存案件材料', '目标冲突或操作已处理（409）', '//example.invalid'],
  ['write', 'running', '新增待办', '正在执行，若连接中断请核对实际记录', ''],
  ['connection', 'success', '保存连接权限', '读取 3 项，新增 1 项', ''],
  ['write', 'success', '保存案件材料', '示例目录/' + 'verylongfilename'.repeat(7) + '.pdf', '/case-files?case_id=26'],
  ['write', 'success', '新增待办', '核对材料清单 · #15', '/case-manager?tab=todos'],
  ['read', 'success', '查看文章', '<i>仅供测试</i>', 'javascript:alert(1)'],
  ...Array.from({ length: 13 }, (_, i) => ['read', 'success', '检索知识库', '测试记录 ' + i, '']),
].map(([kind, status, label, summary, open_in_stella], index) => ({
  kind, status, label, summary, open_in_stella, id: 21 - index,
  created_at: '2026-12-20T11:03:29',
  source: kind === 'connection' ? 'Stella' : index === 1 ? 'WorkBuddy · 技能' : 'WorkBuddy · MCP',
}));

records[5].file_event = records[5].id;
records[5].lines = ['目录中已归档的材料'];
records[5].line_file_events = [records[5].id];
records[5].line_links = ['/case-files?case_id=26'];

(async () => {
  const executablePath = process.env.STELLA_CHROME_EXECUTABLE || undefined;
  if (executablePath) assert.match(path.basename(fs.realpathSync(executablePath)), /^chrome-headless-shell(?:\.exe)?$/);
  const browser = await chromium.launch({ headless: true, executablePath });
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 900 }, serviceWorkers: 'block', reducedMotion: 'reduce',
    });
    page.setDefaultTimeout(6000);
    const errors = [], saves = [], queries = [], launches = [];
    const shortcuts = [
      { id:'create_case', group:'案件', title:'从材料建案', subtitle:'附上材料', prompt:'测试建案模板', scopes:['create_case'] },
      { id:'save_article', group:'知识', title:'收录文章', subtitle:'保留原文', prompt:'测试收录模板', scopes:['create_article'] },
      { id:'add_todo', group:'日程', title:'记一条待办', subtitle:'提醒时间', prompt:'测试待办模板', scopes:['create_todo'] },
      { id:'archive', group:'案件', title:'归档材料', subtitle:'保存附件', prompt:'测试归档模板', scopes:['add_material'] },
      { id:'recent', group:'知识', title:'最近收录', subtitle:'按入库时间回看最近三篇文章', prompt:'测试最近模板', scopes:['article_details'] },
      { id:'today', group:'日程', title:'今日安排', subtitle:'查看开庭、待办和时间冲突', prompt:'测试日程模板', scopes:['schedule'] },
      { id:'research', group:'知识', title:'检索知识库', subtitle:'查找依据', prompt:'测试检索模板', scopes:['knowledge'] },
      { id:'inventory', group:'案件', title:'清点材料', subtitle:'材料清单', prompt:'材料模板', scopes:['case_materials'] },
      { id:'find_case', group:'案件', title:'查案件', subtitle:'查找案件', prompt:'查询模板', scopes:['cases'] },
      { id:'deadlines', group:'日程', title:'核对近期期限', subtitle:'查询期限', prompt:'期限模板', scopes:['deadlines'] },
      { id:'brief', group:'定时任务', title:'工作日晨报', subtitle:'汇总日程与冲突', prompt:'测试晨报模板', scopes:['schedule'] },
      { id:'phone', group:'手机', title:'Stella 随手记', subtitle:'置顶', prompt:'测试手机模板', scopes:[] }
    ];
    await page.addInitScript(() => Object.defineProperty(navigator, 'clipboard', {
      value:{ writeText: async text => { window.copiedDraft = text; } }
    }));
    let permissions = grants('knowledge'), enabled = false, offline = false;
    const review = { id:'task1', title:'起草文书', state:'reading', kind:'custom',
      created_at:'2026-12-20T11:03:29', remaining:600 };
    let lastSaved = true;
    let connection = 'missing', settingsOffline = false;
    const manualConfig = {mcpServers:{'stella-local':{command:'fictional-launcher'}}};
    let embeddingModel = 'model_required', attempts = 0;
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', async route => {
      const request = route.request();
      const { origin: host, pathname, searchParams } = new URL(request.url());
      if (host !== origin) return route.abort();
      if (pathname === '/fixture') {
        return route.fulfill({ contentType: 'text/html', body: `
          <script>
            window.openArticleInTab = id => window.selected = ['article', id];
            window.openCaseManagerTab = data => window.selected = ['case', data];
            window.openCaseFilesTab = id => window.selected = ['files', id];
          </script><iframe width="1100" height="740" src="/workbuddy-manager"></iframe>` });
      }
      if (pathname === '/workbuddy-manager') return route.fulfill({ path: path.join(frontend, 'workbuddy-manager.html') });
      if (pathname.startsWith('/static/')) return route.fulfill({ path: path.join(frontend, pathname.slice(8)) });
      if (pathname === '/api/workbuddy/settings') {
        if (settingsOffline) return route.fulfill({status:503, json:{detail:'无法读取示例配置'}});
        if (request.method() === 'PUT') {
          permissions = request.postDataJSON();
          saves.push(permissions);
          enabled = true;
          if (connection === 'missing') connection = 'registered';
        }
        if (request.method() === 'DELETE') {
          enabled = false;
          permissions = grants('knowledge');
          return route.fulfill({json:{enabled}});
        }
        const registered = connection === 'registered';
        return route.fulfill({ json: { enabled, permissions, registered, connection_state:connection,
          configuration: enabled && !registered ? manualConfig : null,
          shortcuts: request.method() === 'GET' ? shortcuts : undefined, embedding_model: embeddingModel } });
      }
      if (pathname === '/api/workbuddy/embedding-model') {
        assert.equal(request.method(), 'POST');
        assert.equal(request.postData(), null);
        if (++attempts === 1) return route.fulfill({status:502, json:{ detail:'下载失败，请重试' }});
        embeddingModel = 'installed';
        return route.fulfill({json:{embedding_model:embeddingModel}});
      }
      if (pathname === '/api/workbuddy/tasks/activity-file') {
        const {event,line} = request.postDataJSON();
        assert.equal(event, records[5].id);
        return route.fulfill({json:{case_id:26,path:(line===0?'子目录/':'')+'模拟材料.pdf'}});
      }
      if (pathname === '/api/case-manager/cases/26/local-files/reveal') return route.fulfill({json:{ok:true}});
      if (pathname === '/api/workbuddy/open') {
        launches.push([request.method(), searchParams.get('shortcut'), request.postData()]);
        return route.fulfill({ json: {opened:true} });
      }
      if (pathname === '/api/workbuddy/tasks' && request.method()==='GET') {
        return route.fulfill({json:{items:[review]}});
      }
      if (pathname === '/api/workbuddy/tasks/history') {
        const {offset,omit_active} = request.postDataJSON();
        if(omit_active) return route.fulfill({json:{items:[],next_offset:null}});
        const count = offset ? Number(lastSaved) : 20;
        const items = Array.from({length:count},(_,i)=>({...review,id:'saved'+(offset+i),brief:'匿名成果'+(offset+i)}));
        return route.fulfill({json:{items,next_offset:offset||!lastSaved?null:20}});
      }
      if (pathname === '/api/workbuddy/activity/search') {
        const {query,offset} = request.postDataJSON();
        assert.equal(offset,0);
        if(query==='较早请求') await new Promise(resolve=>setTimeout(resolve,450));
        return route.fulfill({json:{items:[{...records[0],label:query}]}});
      }
      if (pathname === '/api/workbuddy/activity') {
        if (offline) return route.fulfill({ status: 503, json: { detail: '测试服务暂不可用' } });
        const query = Object.fromEntries(searchParams);
        queries.push(query);
        const start = Number(query.offset), stop = start + Number(query.limit);
        const rows = records.filter(row => ['status', 'kind'].every(key => query[key] === 'all' || row[key] === query[key]));
        return route.fulfill({ json: { items: rows.slice(start, stop), next_offset: rows.length > stop ? stop : null } });
      }
      return route.fulfill({ status: 404 });
    });
    await page.goto(origin + '/workbuddy-manager');
    const rows = page.locator('#workbuddy-activity-list li');
    const button = name => page.getByRole('button', { name, exact: true });
    const scope = key => page.locator(`[data-workbuddy-scope="${key}"]`);
    const nav = name => page.getByRole('navigation').getByRole('link', { name, exact:true }).click();
    const onPage = async name => {
      await page.getByRole('navigation').locator('a[aria-current="page"]').filter({hasText:name}).waitFor();
      const together = name === '快捷操作' && enabled && await page.locator('#wb-task-home').isVisible();
      assert.equal(await page.locator('.wb-content > section:visible').count(), together ? 2 : 1);
    };
    async function checkLayout(view, widths = [1440, 1024, 680, 390, 320]) {
      for (const width of widths) {
        await page.setViewportSize({ width, height: 900 });
        const dark = width % 2 !== 0 || width === 390 || width === 1024;
        await page.emulateMedia({ colorScheme: dark ? 'dark' : 'light' });
        await page.waitForFunction(value => document.documentElement.classList.contains('dark-mode') === value, dark);
        const overflow = await page.evaluate(() => {
          const elements = document.querySelectorAll('main button, main a, #workbuddy-activity-list li');
          return [...elements].filter(el => el.clientWidth && (el.scrollWidth > el.clientWidth + 1 ||
            el.getBoundingClientRect().right > innerWidth + 1)).map(el => el.textContent.trim().slice(0, 25));
        });
        assert.deepEqual(overflow, [], view + ' ' + width + 'px controls and long records fit');
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), view + ' ' + width + 'px page fits');
        if (view === 'guide') {
          const service = page.getByRole('img', {name:/stella-local.*开关/});
          assert((await service.boundingBox()).height >= 34, 'service row remains legible at ' + width);
          if (process.env.STELLA_UI_CAPTURE) {
            await page.locator('#wb-trust').screenshot({ path: path.join(process.env.STELLA_UI_CAPTURE, 'workbuddy-guide-' + width + '.png') });
          }
        } else if (process.env.STELLA_UI_CAPTURE && [1440, 390].includes(width)) {
          await page.screenshot({ path: path.join(process.env.STELLA_UI_CAPTURE, 'workbuddy-' + view + '-' + width + '.png') });
        }
      }
    }
    const ready = () => page.locator('#workbuddy-activity-list[aria-busy="false"]').waitFor({ state: 'attached' });
    await onPage('连接管理');
    assert.equal(queries.length, 0, 'do not load history on startup');
    await checkLayout('connect');
    await nav('快捷操作');
    await button('复制通用提示词 · 从材料建案').click();
    assert.equal(await page.evaluate(() => window.copiedDraft), '测试建案模板');
    await button('从材料建案，需先连接 WorkBuddy').click();
    await onPage('连接管理');
    assert.equal(launches.length + saves.length, 0, 'a locked action cannot grant or launch');
    await button('连接 WorkBuddy').click();
    await onPage('权限设置');
    await button('一键开启全部权限').waitFor();
    await page.locator('#wb-save:enabled').waitFor();
    assert.deepEqual(saves, [grants('knowledge')]);
    assert.deepEqual(launches, [['POST', null, null]]);
    await page.reload();
    await onPage('权限设置');
    await page.getByRole('link',{name:'查看图解'}).click();
    await onPage('使用指南');
    assert(await page.locator('#wb-trust[open]').isVisible());
    const map = page.locator('#wb-guide-map figure');
    assert.match(await map.innerText(), /专家·技能·连接器[\s\S]*顶部选「连接器」[\s\S]*自定义连接器[\s\S]*搜索 MCP/);
    await map.getByRole('img', {name:/stella-local.*开关/}).scrollIntoViewIfNeeded();
    await map.locator('img:visible').evaluateAll(images => Promise.all(images.map(img => img.decode())));
    assert.equal(await map.getByRole('switch').count(), 0, 'the guide cannot toggle a WorkBuddy service');
    await checkLayout('guide');
    await page.locator('[data-workbuddy-copy="workbuddy-prompt-check"]').click();
    assert.match(await page.evaluate(()=>window.copiedDraft), /stella-local.*stella_list_readable_data/);
    assert.equal(saves.length, 1);
    assert.equal(launches.length, 1);
    await nav('快捷操作');
    const grid = page.locator('#wb-grid [data-wb-start]');
    assert.equal(await grid.count(), 6);
    assert.equal(await grid.first().getAttribute('data-wb-start'), 'research', 'usable shortcuts go first');
    await button('案件').click();
    const search = page.getByRole('textbox', {name:'搜索全部快捷操作'});
    await search.fill('晨报');
    assert.deepEqual(await grid.evaluateAll(els => els.map(el => el.dataset.wbStart)), ['brief']);
    await search.fill('不存在的操作');
    assert.equal(await grid.count(), 0);
    assert.match(await page.locator('#wb-results').innerText(), /没有匹配/);
    await search.press('Escape');
    assert.equal(await search.inputValue(), '');
    assert.equal(await button('案件').getAttribute('aria-pressed'), 'true');
    await search.fill('文章全文');
    await button('最近收录，需先开启文章全文与笔记').click();
    await onPage('权限设置');
    assert(await scope('article_details').evaluate(el => el === document.activeElement));
    assert.equal(await scope('article_details').getAttribute('aria-checked'), 'false');
    assert.equal(launches.length, 1);
    assert.equal(saves.length, 1);
    await checkLayout('permissions');
    await nav('快捷操作');
    await button('清除搜索').click();
    await button('常用').click();
    await nav('任务与历史');
    await button('操作明细').click();
    await ready();
    assert.equal(await rows.count(), 20);
    assert.deepEqual(queries[0], { offset: '0', limit: '20', kind: 'all', status: 'all' });
    assert.match(await rows.nth(1).textContent(), /WorkBuddy · 技能/);
    assert.match(await rows.nth(7).textContent(), /<i>仅供测试<\/i>/);
    assert.equal(await rows.locator('a').count(), 4, 'reject external links and non-HTTP schemes');
    assert.equal(await rows.first().locator('a').getAttribute('href'), origin + '/case-manager?case_id=26');
    await checkLayout('activity', [1440, 1024, 781, 780, 681, 680, 561, 560, 390, 320]);
    const material=rows.nth(5);
    await material.locator('.wb-record-toggle').click();
    for (const [selector,path] of [['.wb-read-lines button','子目录/模拟材料.pdf'],['dd > .wb-file-target','模拟材料.pdf']]) {
      const [reveal]=await Promise.all([page.waitForRequest('**/local-files/reveal'),material.locator(selector).click()]);
      assert.deepEqual(reveal.postDataJSON(),{path});
    }
    await button('下一页').click();
    await ready();
    assert.equal(await rows.count(), 1);
    assert.equal(queries.at(-1).offset, '20');
    assert(await button('下一页').isDisabled());
    await button('刷新记录').click();
    await ready();
    assert.equal(queries.at(-1).offset, '20', 'refresh keeps the current page');
    await button('上一页').click();
    await ready();
    assert.equal(await rows.count(), 20);
    await button('下一页').click();
    await ready();
    const find = page.locator('#wb-history-search');
    await find.fill('较早请求');
    const oldResponse = page.waitForResponse(res=>res.url().endsWith('/activity/search') && res.request().postDataJSON().query==='较早请求');
    await Promise.all([page.waitForRequest('**/api/workbuddy/activity/search'), button('刷新记录').click()]);
    await find.fill('新内容');
    await find.press('Enter');
    await rows.filter({hasText:'新内容'}).waitFor();
    await oldResponse;
    assert.match(await rows.first().textContent(), /新内容/);
    await find.press('Escape');
    await ready();
    assert.equal(await rows.count(),20);
    assert(await page.locator('#wb-history-filters').isHidden());
    await button('筛选').click();
    await button('失败').click();
    await ready();
    assert.equal(await rows.count(), 1);
    assert.match(await rows.first().textContent(), /目标冲突/);
    await page.keyboard.press('Escape');
    assert(await page.locator('#wb-history-filter').evaluate(b=>b===document.activeElement && b.getAttribute('aria-expanded')==='false'));
    assert.match(await page.locator('#wb-applied').innerText(), /失败/);
    await button('筛选').click();
    await button('读取').click();
    await ready();
    assert.equal(await rows.count(), 0);
    assert.match(await page.locator('#workbuddy-activity-message').textContent(), /没有符合条件/);
    await button('清除筛选').click();
    await ready();
    assert.equal(await rows.count(), 20);
    assert.equal(await button('全部类型').getAttribute('aria-pressed'), 'true');
    await button('写入').click();
    await button('执行中').click();
    await ready();
    assert.match(await rows.first().textContent(), /新增待办/);
    offline = true;
    await button('刷新记录').click();
    await ready();
    assert.match(await page.locator('#workbuddy-activity-message').textContent(), /测试服务暂不可用/);
    offline = false;
    await button('刷新记录').click();
    await ready();
    assert.equal(await rows.count(), 1);

    await button('返回任务列表').click();
    await button('待我处理').click();
    await page.locator('#workbuddy-activity-message').filter({hasText:'没有符合条件'}).waitFor();
    Object.assign(review,{state:'done',draft_status:'待审方案'});
    await page.locator('#wb-journal .wb-row-action').filter({hasText:'审核方案'}).waitFor({timeout:8000});
    await button('已完成').click();
    await page.locator('#workbuddy-activity-message').filter({hasText:'没有符合条件'}).waitFor();
    await button('筛选').click();
    await button('仅看本机保存').click();
    await button('筛选').click();
    await button('下一页').click();
    await page.getByText('匿名成果20',{exact:true}).waitFor();
    lastSaved=false;
    await button('刷新记录').click();
    await page.getByText('匿名成果0',{exact:true}).waitFor();
    assert(await page.locator('.workbuddy-pagination').isHidden());
    await page.setViewportSize({ width: 1024, height: 768 });
    await nav('权限设置');
    for (const key of writes) assert.equal(await scope(key).getAttribute('aria-checked'), 'false');
    await scope('knowledge').click();
    await button('授权全部读取').click();
    await page.locator('#workbuddy-status').filter({hasText:'已授权全部读取'}).waitFor();
    assert.equal(await scope('knowledge').getAttribute('aria-checked'), 'true', 'bulk reads supersede pending read edits');
    assert.deepEqual(saves.at(-1), grants(...reads));
    for (const key of reads) await scope(key).click();
    assert(await button('保存权限').isDisabled(), 'cannot save zero scopes');
    await scope('create_article').click();
    await button('保存权限').click();
    await onPage('快捷操作');
    assert.deepEqual(saves.at(-1), grants('create_article'));
    await page.reload();
    await onPage('快捷操作');
    assert.equal(await grid.first().getAttribute('data-wb-start'), 'save_article');
    assert.equal(attempts, 0);
    await nav('权限设置');
    await page.locator('#wb-embedding-link').click();
    await onPage('快捷操作');
    await nav('手机接入');
    await checkLayout('phone');
    await page.locator('#wb-phone-embedding-link').click();
    await onPage('快捷操作');
    await page.setViewportSize({ width: 320, height: 680 });
    const download = page.locator('#wb-install-model');
    await download.waitFor();
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await download.click();
    await page.locator('#wb-embedding-status').filter({hasText:'下载失败'}).waitFor();
    await download.click();
    await page.locator('#wb-embedding-status').filter({hasText:'后台补齐'}).waitFor();
    assert.equal(await download.isVisible(), false);
    assert.equal(attempts, 2);
    await page.setViewportSize({ width: 1024, height: 768 });
    await button('知识').click();
    await page.locator('#wb-article-note').filter({hasText:'WorkBuddy 生成目录、摘要和待审核的关联知识'}).waitFor();
    await button('在 WorkBuddy 预填收录文章').click();
    await page.locator('#wb-quick [data-wb-feedback]').filter({hasText:'已请求预填'}).waitFor();
    assert.deepEqual(launches, [['POST', null, null], ['POST', 'save_article', null]]);
    await nav('手机接入');
    assert.equal(await page.locator('#wb-phone-embedding-link').isVisible(), false);
    assert.match(await page.locator('#wb-examples').innerText(), /公开案例链接/);
    assert.match(await page.locator('#wb-examples').innerText(), /摘要和关联知识/);
    assert.match(await page.locator('#wb-examples').innerText(), /非公开起诉状/);
    await button('在 WorkBuddy 准备随手记').click();
    await page.locator('#wb-phone [data-wb-feedback]').filter({hasText:'已请求预填'}).waitFor();
    assert.deepEqual(launches.at(-1), ['POST', 'phone', null]);
    assert.equal(await page.locator('#wb-examples [data-ready="true"]').count(),1);
    await button('仅复制指令').click();
    assert.equal(await page.evaluate(() => window.copiedDraft), '测试手机模板');
    await page.locator('#wb-examples').getByRole('button', {name:/新建案件/}).click();
    await onPage('权限设置');
    assert(await scope('create_case').evaluate(el => el === document.activeElement));
    await scope('create_case').click();
    await button('授权全部读取').click();
    await page.locator('#workbuddy-status').filter({hasText:'尚未保存'}).waitFor();
    assert.deepEqual(saves.at(-1), grants(...reads, 'create_article'));
    assert.equal(await scope('create_case').getAttribute('aria-checked'), 'true', 'write draft preserved');
    await button('还原选择').click();
    assert.equal(await scope('create_case').getAttribute('aria-checked'), 'false');
    await nav('连接管理');
    await button('撤销授权').click();
    await button('取消').click();
    assert(enabled);
    await button('撤销授权').click();
    await button('确认撤销').click();
    await button('重新选择权限').waitFor();
    for (const key of writes) assert.equal(await scope(key).getAttribute('aria-checked'), 'false');

    // Revocation leaves the registered entry. A returning user chooses grants again.
    await page.reload();
    await onPage('权限设置');
    await button('授权并连接').waitFor();
    const beforeAll = saves.length;
    await button('一键开启全部权限').click();
    await onPage('快捷操作');
    await page.locator('#workbuddy-open-app:enabled').waitFor();
    assert.deepEqual(saves.slice(beforeAll), [grants(...reads, ...writes)]);
    assert.equal(attempts, 2);
    await page.evaluate(() => localStorage.clear());
    await page.reload();
    await onPage('快捷操作');
    await page.setViewportSize({ width: 1410, height: 860 });
    await page.locator('[data-wb-start=deadlines]').waitFor();
    assert.deepEqual(await grid.evaluateAll(els => els.map(el => el.dataset.wbStart)), [
      'create_case','save_article','add_todo','archive','recent','today','inventory','research','deadlines'
    ]);
    await checkLayout('quick');
    assert.equal(await grid.count(), 6);
    await button('全部').click();
    assert.equal(await grid.count(), shortcuts.length - 2);
    assert.equal(await page.locator('#wb-grid [data-locked="true"]').count(), 0);

    // A stale or broken registration must not silently replace existing grants.
    permissions = grants('cases', 'create_todo');
    const beforeRepair = saves.length, beforeLaunch = launches.length;
    connection = 'unavailable';
    await page.reload();
    await page.getByRole('heading', {name:'先打开 WorkBuddy 桌面版'}).waitFor();
    assert(await button('打开 WorkBuddy').isVisible());
    assert.equal(await page.locator('#workbuddy-manual').isVisible(), false);
    await nav('权限设置');
    assert(await button('一键开启全部权限').isDisabled());
    assert(await button('授权全部读取').isDisabled());
    assert(await page.locator('#wb-save').isDisabled());
    await page.getByRole('link', {name:'前往连接管理'}).click();
    await onPage('连接管理');
    connection = 'conflict';
    await page.reload();
    await onPage('连接管理');
    assert.equal(await page.locator('#workbuddy-connect').isVisible(), false);
    assert.equal(await page.locator('#workbuddy-manual').isVisible(), false);
    await nav('权限设置');
    assert(await button('一键开启全部权限').isDisabled());
    assert(await button('授权全部读取').isDisabled());
    assert(await page.locator('#wb-save').isDisabled());
    await nav('连接管理');
    connection = 'invalid';
    await button('重新检查').click();
    await button('复制配置').click();
    assert.deepEqual(JSON.parse(await page.evaluate(() => window.copiedDraft)), manualConfig);
    await button('重新连接').click();
    await page.locator('#workbuddy-status').filter({hasText:'还需完成'}).waitFor();
    assert.deepEqual(saves.slice(beforeRepair), [grants('cases', 'create_todo')]);
    assert.equal(launches.length, beforeLaunch);
    connection = 'missing';
    await button('重新连接').click();
    await onPage('权限设置');
    assert.deepEqual(saves.at(-1), grants('cases', 'create_todo'));
    assert.equal(launches.length, beforeLaunch);
    await button('使用当前权限').click();
    await onPage('快捷操作');
    assert.equal(saves.length, beforeRepair + 2);
    settingsOffline = true;
    await page.reload();
    await page.getByRole('heading', {name:'无法读取连接状态'}).waitFor();
    assert.match(await page.locator('#workbuddy-status').innerText(), /无法读取示例配置/);
    settingsOffline = false;
    await button('重新检查').click();
    await onPage('快捷操作');
    await page.goto(origin + '/workbuddy-manager#workbuddy-access-title');
    await page.reload();
    await onPage('权限设置');
    assert.equal(await scope('create_todo').getAttribute('aria-checked'), 'true');

    await page.setViewportSize({ width: 1200, height: 850 });
    await page.goto(origin + '/fixture');
    const frame = page.frameLocator('iframe');
    await frame.getByRole('link', {name:'任务与历史', exact:true}).click();
    await frame.getByRole('button',{name:'操作明细',exact:true}).click();
    for (const [label, expected] of [
      ['新建案件', ['case', { caseId: 26 }]], ['查看最近收录的文章', ['article', 7]],
      ['保存案件材料', ['files', 26]], ['新增待办', ['case', { initialTab: 'todos' }]],
    ]) {
      await frame.getByRole('link', { name: '在 Stella 打开' + label }).click();
      assert.deepEqual(await page.evaluate(() => window.selected), expected);
      assert.equal(page.context().pages().length, 1);
    }
    assert.deepEqual(errors, []);
    console.log('WorkBuddy activity, navigation, permissions and narrow layouts passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
