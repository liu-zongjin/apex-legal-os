// Real application bundles, isolated anonymous case data, no external model or download.
const assert = require('node:assert/strict');

module.exports = async (page, engine) => {
  page.setDefaultTimeout(6000);
  const screenshot = async name => {
    if (process.env.STELLA_CASE_REPORT_UI_DIR) {
      await page.screenshot({path:process.env.STELLA_CASE_REPORT_UI_DIR + '/' + engine + '-' + name + '.png'});
    }
  };
  const shortcut = page.locator('#ask-public-cases-btn');
  const input = page.locator('#ask-input');
  const picker = page.locator('#ask-case-sources');
  const choose = async channel => {
    await shortcut.click();
    await picker.locator('[data-channel='+channel+']').click();
    await picker.locator('[data-confirm]').click();
    await picker.waitFor({state:'detached'});
    await page.waitForFunction(() => askContext?.type === 'public_web_cases');
  };
  const checkShortcut = async () => {
    const width = page.viewportSize().width;
    await shortcut.click({trial:true});
    await page.mouse.move(1,1);
    const button = await shortcut.boundingBox();
    const toolbar = await page.locator('.ask-composer-toolbar').boundingBox();
    const files = await page.locator('#ask-files-btn').boundingBox();
    const preset = await page.locator('#ask-preset-btn').boundingBox();
    assert(button && button.x >= 0 && button.x + button.width <= width + 1, 'shortcut visible at ' + width);
    assert(button.y >= toolbar.y && button.y + button.height <= toolbar.y + toolbar.height + 1,
      'shortcut stays in the toolbar at ' + width);
    const precedes = (a,b) => a.y + a.height <= b.y + 1 || (Math.abs(a.y - b.y) < 2 && a.x + a.width <= b.x + 1);
    assert(precedes(files,button) && precedes(button,preset), 'tool order at ' + width);
  };
  const modal = page.locator('#ask-case-report');
  const report = page.locator('.ask-report-action');
  const ready = () => page.waitForFunction(() => document.getElementById('ask-model-select').value && !currentAskWorkspaceTab()?.data?.freshStart);
  await page.evaluate(() => {
    const item = {number:'（2025）示民终1号', court:'示例市中级人民法院', date:'2025-06-12', cause:'买卖合同纠纷',
      stance:'analogy', indexed_copy:true, source_position:0,
      stage:'民事二审', title:'甲公司与乙公司买卖合同纠纷案', digest:'签收凭证未列明品名，不能认定已经交货。',
      excerpt:'本院认为，签收凭证未列明品名，不能认定已经交货。', focus:'不能认定已经交货。', url:'https://example.invalid/judgment'};
    const original = window.fetch.bind(window);
    window.qa = {requests:[], summaries:[], documents:[], history:[], configReads:0};
    window.fetch = async (url, opts = {}) => {
      const path = String(url);
      const json = data => new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
      if (path === '/api/ai-ask/case-sources') {
        qa.configReads++;
        return json({sources:[{id:'aluris',name:'法随·案例库',usable:!qa.off,configured:!qa.off,allowed:true},
          {id:'yuandian_case',name:'元典·案例库',usable:!qa.off,configured:!qa.off,allowed:true},
          {id:'pkulaw_case',name:'北大法宝·案例库',usable:false,configured:false,allowed:true},
          {id:'qcc_case',name:'企查查·司法案例',usable:false,configured:true,allowed:false}]});
      }
      if (path === '/api/ask' || path === '/api/ask-combined') {
        qa.requests.push({path, params:Object.fromEntries(opts.body)});
        if (qa.poor) return json({answer:'本次只有分论点案例。', case_search_offer:'公开检索尚无直接支持案例。'});
        return json({answer:'测试裁判说明\n\n[查看原文](https://example.invalid/judgment)', source_mode:'public_web_cases', model_used:'deepseek-flash',
          external_sources:[{source_type:'public_case', title:item.title, url:item.url, report_case:item}]});
      }
      if (path === '/api/ai-ask/history/save') {
        qa.history.push(JSON.parse(opts.body));
        return json({success:true,version:qa.history.length});
      }
      if (path === '/api/download-center/records' && opts.method === 'POST') {
        return json({...JSON.parse(opts.body),id:'test-report'});
      }
      if (path === '/api/download-center/records/test-report/file') return json({status:'completed'});
      if (path.endsWith('/case-report/summarize')) {
        qa.summaries.push(JSON.parse(opts.body));
        return json({opinion:'归纳后的裁判观点。',digests:['归纳后的裁判要旨。'],reference:'比较签收记录的内容。'});
      }
      if (/\/case-source\/[05]$/.test(path)) {
        if (opts.method !== 'POST') return original(url,opts);
        if (path.endsWith('/5')) qa.recovered = true;
        return json({body_text:'示例市中级人民法院\n'+item.number+'\n'+item.excerpt, case_number:item.number,
          indexed_copy:true, excerpt:item.excerpt});
      }
      if (path.endsWith('/case-report')) {
        if (qa.multiple) {
          const cases = Array.from({length:qa.recovered ? 6 : 5}, (_,i) => ({...item, number:'（2025）示民终'+(i+1)+'号',
            source_position:i, stance:i === 2 ? 'different' : i >= 4 ? 'related' : 'analogy'}));
          return json({issue:'签收能否证明交付', profile:'compact', cases, date:'2026-12-01', cover:'',
            unavailable:qa.recovered ? [] : [{position:5,number:'（2025）示民终6号',reason:'待核对'}]});
        }
        return json({issue:'签收能否证明交付', profile:'compact', cases:[item], date:'2026-12-01', cover:''});
      }
      return original(url,opts);
    };
    ApexDownloads.fetch = async (url, opts) => {
      qa.documents.push({url, payload:JSON.parse(opts.body)});
      return new Response('anonymous-test-file',{headers:{'Content-Type':'application/vnd.openxmlformats-officedocument.wordprocessingml.document'}});
    };
    document.addEventListener('click',event => {
      if (event.target.closest('a[download]')) { event.preventDefault(); event.stopImmediatePropagation(); }
    },true);
    openAskPanel();
  });
  await ready();
  await checkShortcut();
  assert(await shortcut.evaluate(el => {
    const normal = getComputedStyle(document.querySelector('#ask-files-btn'));
    const search = getComputedStyle(el);
    return search.color === normal.color && search.backgroundColor === normal.backgroundColor;
  }), 'idle shortcut should look like its peers');
  await screenshot('entry');
  await input.fill('签收能否证明交付？');
  await shortcut.click();
  await picker.waitFor();
  assert.equal(await page.evaluate(() => qa.configReads),0);
  await page.keyboard.press('Escape');
  await picker.waitFor({state:'detached'});
  assert.equal(await shortcut.getAttribute('aria-pressed'),'false');
  assert.equal(await input.inputValue(),'签收能否证明交付？');
  await choose('public');
  assert.equal(await input.inputValue(),'签收能否证明交付？');
  assert.equal(await shortcut.getAttribute('aria-pressed'),'true');
  assert(await input.evaluate(el => document.activeElement === el));
  assert.deepEqual(await page.evaluate(() => askContext),{type:'public_web_cases'});
  assert.equal(await page.evaluate(() => qa.requests.length),0);
  await screenshot('public');
  await shortcut.click();
  assert.equal(await page.evaluate(() => askSourceMode),'local_only');
  await input.fill('');
  await page.evaluate(() => openCaseHubKnowledge(7,'匿名案件','all',['证据/测试合同.pdf']));
  await ready();
  await checkShortcut();
  await choose('public');
  await shortcut.click();
  assert.deepEqual(await page.evaluate(() => askContext.files.paths),['证据/测试合同.pdf']);
  await page.evaluate(async () => { removeAskSelectedFile(0); await selectCaseHubQuestion('public-cases'); });
  const preset = await input.inputValue();
  assert(preset.includes('检索支持'));
  assert.equal(await shortcut.getAttribute('aria-pressed'),'false');
  await screenshot('case-preset');
  for (const width of [1024, 761, 390, 375]) {
    await page.setViewportSize({width,height:840});
    await page.evaluate(open => toggleAskHistorySidebar(open), width > 760);
    await checkShortcut();
    if (width <= 390) {
      const skill = await page.locator('#ask-skill-btn').boundingBox();
      assert(Math.abs(skill.y - (await shortcut.boundingBox()).y) < 2, 'avoid a lone Skill row at ' + width);
    }
    if (width === 390) await screenshot('narrow-preset');
    if (width === 375) await screenshot('compact-preset');
  }
  await page.setViewportSize({width:1440,height:900});
  await page.evaluate(() => toggleAskHistorySidebar(true));
  await choose('public');
  assert.equal(await input.inputValue(),'');
  await input.fill('签收能否证明交付？');
  await input.press('Enter');
  await report.waitFor({state:'visible'});
  await page.waitForFunction(() => !askIsLoading);
  const [request] = await page.evaluate(() => qa.requests);
  assert.equal(request.path,'/api/ask');
  assert.equal(request.params.source_mode,'public_web_cases');
  assert.match(request.params.history_key,/^ask_history_public_web_cases__chat_/);
  for (const key of ['sources','paths','case_hub','focus_case_id','case_stance','case_preset_id','skill_id','kb_scope','files_kind','case_mcp_consent','case_mcp_sources']) {
    assert(!Object.hasOwn(request.params,key),key);
  }
  assert(!JSON.stringify(await page.evaluate(() => qa.history)).includes('匿名案件'));
  const preview = page.getByRole('dialog',{name:'案例来源文本'});
  const answerOriginal = page.locator('.ask-msg-bubble').getByRole('button',{name:'查看原文'});
  await answerOriginal.click();
  await preview.getByText(/公开索引留存正文/).waitFor();
  assert((await preview.locator('.ask-wiki-preview-body').textContent()).includes('不能认定已经交货'));
  await page.keyboard.press('Escape');
  await preview.waitFor({state:'detached'});
  assert(await answerOriginal.evaluate(el => document.activeElement === el));
  await report.click();
  await modal.waitFor({state:'visible'});
  const scopeNote = await modal.locator('.ask-report-row summary span').textContent();
  assert(scopeNote.includes('分论点支持') && scopeNote.includes('原站待核'));
  assert.equal(await modal.locator('[data-profile=compact]').getAttribute('aria-pressed'),'true');
  assert(!await modal.locator('[name=reference]').isVisible());
  await modal.locator('[data-profile=standard]').click();
  assert(await modal.locator('[name=reference]').isVisible());
  assert.equal(await page.evaluate(() => qa.summaries.length),0);
  await modal.locator('.ask-report-include').click();
  assert(await modal.locator('[type=submit]').isDisabled());
  await modal.locator('.ask-report-include').click();
  await screenshot('report');
  await modal.locator('[data-profile=topic]').click();
  await modal.locator('.ask-report-cover summary').click();
  await modal.locator('[name=submitter]').fill('测试提交人');
  await modal.locator('.ask-report-summarize').click();
  await page.waitForFunction(() => document.querySelector('#ask-case-report [name=opinion]').value.startsWith('归纳后'));
  assert(!JSON.stringify(await page.evaluate(() => qa.summaries)).includes('测试提交人'));
  await modal.locator('.ask-report-row summary').click();
  assert.equal(await modal.locator('blockquote strong').textContent(),'不能认定已经交货。');
  const originalButton = modal.getByRole('button',{name:'在 Stella 核对原文'});
  await originalButton.click();
  await preview.getByText(/公开索引留存正文/).waitFor();
  await preview.getByRole('button',{name:'关闭'}).click();
  assert(await originalButton.evaluate(el => document.activeElement === el));
  for (const width of [1024,761,760,600,390]) {
    await page.setViewportSize({width,height:840});
    assert(await modal.locator('form').evaluate(el => el.scrollWidth <= el.clientWidth + 1), 'report overflow at '+width);
  }
  await page.evaluate(() => { document.documentElement.dataset.theme='dark'; document.body.classList.add('dark-mode'); });
  await modal.locator('form').evaluate(el => {el.scrollTop=0;});
  await screenshot('narrow');
  await modal.locator('[type=submit]').click();
  await modal.waitFor({state:'detached'});
  const [doc] = await page.evaluate(() => qa.documents);
  assert(doc.url.endsWith('/case-report'));
  assert.equal(doc.payload.profile,'topic');
  assert.equal(doc.payload.cases[0].digest,'归纳后的裁判要旨。');
  assert.equal(doc.payload.submitter,'测试提交人');
  const dismissProgress = page.getByRole('button',{name:'收起进度提示'});
  if (await dismissProgress.isVisible()) await dismissProgress.click();
  await page.evaluate(() => toggleAskHistorySidebar(false));
  for (const width of [390,600,760,761,960,1440]) {
    await page.setViewportSize({width,height:840});
    await checkShortcut();
    if(width===390) {
      assert(await report.evaluate(el => el.offsetHeight < 48), 'report text should stay on one line');
      await screenshot('narrow-shortcut');
    }
  }
  await shortcut.click();
  assert.deepEqual(await page.evaluate(() => askContext.files.paths),[]);
  assert.equal(await input.inputValue(),preset);
  await page.evaluate(key => openAskHistoryEntry(encodeURIComponent(key)), request.params.history_key);
  assert.equal(await shortcut.getAttribute('aria-pressed'),'true');
  await page.evaluate(() => { qa.multiple = true; });
  await report.click();
  await modal.waitFor();
  assert.match(await modal.locator('[role=status]').textContent(), /已选 3 \/ 6 份.*待补读/);
  assert.match(await modal.locator('.ask-report-row').nth(2).textContent(), /文书对象有别/);
  await modal.getByRole('button',{name:'补读原文'}).click();
  await modal.locator('.ask-report-include').nth(5).waitFor();
  for (const button of await modal.locator('.ask-report-include').all()) {
    if (await button.getAttribute('aria-pressed') === 'false') await button.click();
  }
  assert.match(await modal.locator('[role=status]').textContent(), /已选 6 \/ 6 份/);
  await screenshot('six');
  await modal.locator('[type=submit]').click();
  await modal.waitFor({state:'detached'});
  assert.equal(await page.evaluate(() => qa.documents.at(-1).payload.cases.length),6);
  assert.equal(await page.evaluate(() => qa.requests.length),1);
  await page.locator('#askFsBtn').click();
  await page.locator('#ask-panel.open:not(.ask-tabbed)').waitFor();
  await checkShortcut();
  await screenshot('drawer');
  await page.setViewportSize({width:1440,height:900});
  await page.evaluate(() => { qa.off=true; qa.poor=true; });
  await page.locator('#ask-sources-btn').click();
  await picker.locator('[data-channel=mcp]').click();
  await picker.getByText(/暂无可用案例库/).waitFor();
  assert(await picker.locator('[data-confirm]').isDisabled());
  assert(await picker.locator('[data-settings]').isVisible());
  await page.evaluate(() => { qa.off=false; });
  await picker.locator('[data-reload]').click();
  await picker.locator('input[value=yuandian_case]:enabled').waitFor();
  assert(await picker.locator('input[value=pkulaw_case]').isDisabled());
  assert(await picker.locator('input[value=qcc_case]').isDisabled());
  await picker.locator('[data-channel=both]').click();
  await picker.locator('[data-all]').click();
  await screenshot('sources');
  assert.equal(await picker.locator('input:checked').count(),2);
  assert.match(await picker.locator('#ask-case-cost').textContent(), /第三方积分/);
  await picker.locator('[data-confirm]').click();
  assert.match(await page.locator('#ask-source-mode-text').textContent(), /互联网公开信息.*法随.*元典/);
  await input.fill('混合检索测试');
  await input.press('Enter');
  await page.waitForFunction(() => !askIsLoading && qa.requests.length === 2);
  assert.equal(await picker.count(),0);
  const mixed = await page.evaluate(() => qa.requests.at(-1).params);
  assert.equal(mixed.case_channel,'both');
  assert.equal(mixed.case_mcp_sources,'aluris,yuandian_case');
  assert.equal(mixed.case_mcp_consent,'true');
  await page.getByRole('button',{name:'重新生成'}).last().click();
  await picker.waitFor();
  await picker.locator('[data-cancel]').click();
  assert.equal(await page.evaluate(() => qa.requests.length),2);
  await page.locator('#ask-case-sources-change').click();
  await picker.locator('[data-channel=public]').click();
  await picker.locator('[data-confirm]').click();
  await input.fill('补查测试');
  await input.press('Enter');
  await picker.getByText(/公开检索尚无直接支持案例/).waitFor();
  assert.equal(await picker.locator('[data-channel]').count(),0);
  assert.equal(await page.evaluate(() => qa.requests.length),3);
  assert.equal((await page.evaluate(() => qa.requests.at(-1).params)).case_mcp_consent,undefined);
  await picker.locator('[data-cancel]').click();
  assert.equal(await page.evaluate(() => qa.requests.length),3);
  await input.fill('保留未发送的草稿');
  await page.getByRole('button',{name:'MCP 补查'}).last().click();
  await picker.locator('input[value=aluris]').uncheck();
  assert(await picker.locator('[data-confirm]').isDisabled());
  await picker.locator('input[value=yuandian_case]').check();
  await page.setViewportSize({width:375,height:760});
  assert(await picker.evaluate(node => node.scrollWidth <= node.clientWidth));
  assert(await picker.locator('[data-confirm]').evaluate(el => el.getBoundingClientRect().bottom <= innerHeight));
  await screenshot('supplement');
  await picker.locator('[data-confirm]').click();
  await page.waitForFunction(() => !askIsLoading && qa.requests.length === 4);
  const extra = await page.evaluate(() => qa.requests.at(-1).params);
  assert.equal(extra.question,'补查测试');
  assert.equal(extra.case_channel,'mcp');
  assert.equal(extra.case_mcp_sources,'yuandian_case');
  assert.equal(extra.case_mcp_consent,'true');
  assert.equal(await input.inputValue(),'保留未发送的草稿');
  assert.equal(await picker.count(),0);
  assert(!JSON.stringify(await page.evaluate(() => qa.history)).includes('case_mcp_consent'));
  await page.setViewportSize({width:1280,height:850});
  await page.evaluate(() => { state.darkMode = false; applyTheme(); });
  await shortcut.click();
  await shortcut.click();
  await picker.locator('[data-channel=mcp]').click();
  await picker.locator('input[value=aluris]').waitFor();
  await screenshot('mcp-only');
  await picker.locator('[data-confirm]').click();
  await input.fill('仅用专业数据库');
  await input.press('Enter');
  await page.waitForFunction(() => !askIsLoading && qa.requests.length === 5);
  const only = await page.evaluate(() => qa.requests.at(-1).params);
  assert.equal(only.case_channel,'mcp');
  assert.equal(only.case_mcp_sources,'aluris');
  assert.equal(only.case_mcp_consent,'true');
  assert.notEqual(only.history_key, extra.history_key);
  await page.locator('#ask-sources-btn').click();
  await picker.locator('[data-settings]').click();
  await page.waitForFunction(() => tabState.tabs.find(t => t.id === tabState.activeTabId)?.type === TAB_TYPES.MCP_MANAGER);
  assert.equal(await page.evaluate(() => qa.requests.length),5);
  assert(!await page.locator('#ask-panel').evaluate(el => el.classList.contains('open')));
  console.log(engine, 'source picker, disabled providers, mixed search, fresh consent, supplement and draft retention OK');
  console.log(engine, 'public search, isolated history, preset restoration, export, report choices and widths OK');
};
