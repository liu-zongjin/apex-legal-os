/* AI history uses the shared panel in two workspaces. No live service or user data. */
const assert = require('node:assert/strict');
const {chromium, webkit} = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const {origin, serve} = require('./ai_model_confirmation_ui');
const now = Date.now();
const conversations = Array.from({length: 100}, (_, i) => ({
  history_key: 'ask_history_global__chat_fixture' + i, version: 1,
  records: [{role:'user', id:'q' + i, content:'匿名问题 ' + i, ts:now - (i + 1) * 86400000}],
}));
conversations.push({
  history_key: 'ask_history_case_database__chat_fixture', version: 1,
  records: [{role:'user', id:'case', content:'案件管理问题', askContext:{type:'case_database'}, ts:now}],
});

async function run() {
  const executablePath = process.env.STELLA_TEST_WEBKIT_PATH;
  const browser = await (executablePath ? webkit : chromium).launch({headless:true, executablePath});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:900}, serviceWorkers:'block'});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.setDefaultTimeout(8000);
    await page.route('**/*', route => route.request().url() === origin + '/api/ai-ask/history'
      ? route.fulfill({json:{conversations}}) : serve(route));
    await page.addInitScript(host => {
      if (window === window.top && location.origin === host) localStorage.setItem('stella.welcome.dismissed.v1','1');
    }, origin);
    await page.goto(origin + '/');
    await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
    const rows = page.locator('#ask-history-temporary .ask-history-entry');
    const input = page.locator('#ask-input');
    const draft = '未发送的草稿\n保留换行';
    await page.evaluate(async () => {
      await ensureAskHistoryLoaded();
      window.additions = 0;
      new MutationObserver(changes => {
        for (const change of changes) for (const node of change.addedNodes) {
          if (node.classList?.contains('ask-history-item')) window.additions++;
        }
      }).observe(document.getElementById('ask-history-temporary'), {childList:true});
      openAskPanel();
    });
    await rows.nth(100).waitFor({state:'attached'});
    assert.equal(await page.evaluate(() => window.additions), 101, 'Mount renders each row once');
    await input.fill(draft);
    await page.evaluate(() => {
      window.previousDraft = getAskHistoryKey(askContext);
      switchTab('main');
      window.additions = 0;
      openAskPanel();
    });
    await page.waitForFunction(() => window.previousDraft !== getAskHistoryKey(askContext) && window.additions);
    assert.equal(await page.evaluate(() => window.additions), 1, 'Only the blank draft should change');
    assert.equal(await rows.count(), 101);
    await rows.nth(2).click();
    assert.equal(await rows.nth(1).getAttribute('aria-current'), 'true');
    assert.equal(await rows.count(), 100);
    assert.equal(await input.inputValue(), draft);
    await page.locator('#ask-chat-area').getByText('匿名问题 1', {exact:true}).waitFor();
    const list = page.locator('#ask-history-list');
    await list.evaluate(el => { el.scrollTop = 480; });
    await page.evaluate(() => toggleAskHistorySidebar(false));
    assert.equal(await rows.count(), 0);
    await page.evaluate(() => toggleAskHistorySidebar(true));
    assert.equal(await list.evaluate(el => el.scrollTop), 480);
    const search = page.locator('#ask-history-search-input');
    await search.fill('匿名问题 9');
    assert.equal(await rows.count(), 11);
    await page.evaluate(() => { askHistoryFilters.enhance.order = 'oldest'; renderAskHistoryIndex(); });
    assert.equal(await rows.first().getAttribute('title'), '匿名问题 99');
    await search.fill('');
    assert.equal(await rows.last().getAttribute('title'), '匿名问题 0');
    assert.equal(await rows.count(), 100);
    await page.evaluate(() => {
      selectAskHistoryTab('cases');
      toggleAskHistorySidebar(false);
      openCaseAiPanel();
    });
    await rows.getByText('案件管理问题', {exact:true}).waitFor();
    assert.equal(await rows.count(), 2);
    await page.evaluate(() => switchTab(tabState.tabs.find(t => t.type === TAB_TYPES.AI_ASK).id));
    await page.waitForFunction(() => document.getElementById('ask-history-tab-cases').getAttribute('aria-selected') === 'true');
    assert.equal(await list.locator('.ask-history-entry').count(), 0);
    assert.equal(await input.inputValue(), draft);
    await page.evaluate(() => { toggleAskHistorySidebar(true); selectAskHistoryTab('temporary'); });
    assert.equal(await rows.count(), 100);
    assert.deepEqual(errors, []);
    console.log('AI history mount, row reuse, collapse, filter, reorder, draft and workspace isolation passed.');
  } finally {
    await browser.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
