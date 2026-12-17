const fs = require('fs');
const assert = require('node:assert/strict');
const acorn = require('acorn');
const {chromium} = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const source = fs.readFileSync('frontend/app.js', 'utf8');
const html = fs.readFileSync('frontend/index.html', 'utf8');
const tree = acorn.parse(source, {ecmaVersion:'latest'});
const functions = [
  'askReasoningOptions', 'askEffectiveSources', 'askSourcesToContext', 'sourceModeForAskContext', 'positionAskPopupMenu',
  'closeAskPresetMenu', 'askPresetSourcesLabel', 'renderAskPresets', 'toggleAskPresetMenu',
  'saveAskPreset', 'askPresetScope', 'applyAskPreset', 'deleteAskPreset',
].map(name => {
  const node = tree.body.find(node => node.type === 'FunctionDeclaration' && node.id.name === name);
  assert(node, name);
  return source.slice(node.start, node.end);
}).join('\n');

(async () => {
  const browser = await chromium.launch({headless:true});
  try {
    const page = await browser.newPage();
    let presets = [];
    let caseDefault = 'both';
    let casePrefsWrites = 0;
    await page.route('http://presets.test/**', async route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.pathname === '/') {
        const start = html.indexOf('    <div class="ask-preset-menu"');
        const end = html.indexOf('    <div class="ask-skill-menu"', start);
        return route.fulfill({contentType:'text/html', body:`
          <style>
            #ask-panel { position: fixed; inset: 0; }
            #ask-preset-btn { position: absolute; bottom: 24px; left: 230px; }
            #ask-preset-menu { width: 330px; padding: 12px; border: 1px solid; background: white; }
            .ask-preset-row { min-height: 54px; }
            .ask-preset-apply small { display: block; }
          </style>
          <div id="ask-panel">
            <button id="ask-preset-btn" onclick="toggleAskPresetMenu(event)">固定搭配</button>
            ${html.slice(start, end)}
            <select id="ask-model-select">
              <option value="deepseek-flash">Flash</option><option value="other">Other</option>
            </select><textarea id="ask-input"></textarea>
          </div>`});
      }
      if (url.pathname === '/api/preferences/case-search-source') {
        if (request.method() === 'PUT') {
          casePrefsWrites += 1;
          caseDefault = request.postDataJSON().value;
        }
        return route.fulfill({json:{value:caseDefault}});
      }
      if (url.pathname === '/api/ai-ask/presets' && request.method() === 'POST') {
        const item = {...request.postDataJSON(), id:String(presets.length + 1).padStart(32, '0')};
        presets.push(item);
        return route.fulfill({json:{preset:item}});
      }
      if (url.pathname === '/api/ai-ask/presets') return route.fulfill({json:{presets}});
      if (url.pathname.startsWith('/api/ai-ask/presets/')) {
        presets = presets.filter(item => item.id !== url.pathname.split('/').pop());
        return route.fulfill({json:{success:true}});
      }
      return route.fulfill({status:404});
    });
    await page.goto('http://presets.test/');
    await page.addScriptTag({content:`
      let askPresetItems = [], askContext = null, askIsLoading = false, askLocalSourceMemory = null;
      let askSourceMode = 'mcp:aluris', askSkillId = 'personal---demo', askSkillListLoaded = true, askSkillList = [{id:'personal---demo'}];
      const ASK_MODEL_LABELS = {}, ASK_REASONING_LABELS = {fast:'快速', low:'轻度', high:'深度', max:'最深'};
      const ASK_MCP_SOURCE_LABELS = {aluris:'法随', yuandian_case:'元典'};
      const ASK_COMBINED_LABELS = {knowledge:'知识库', fada:'法答网', files:'文件', publicweb:'公开案例', web:'联网搜索'};
      const ASK_KB_SCOPE_TYPES = new Set(['article']);
      const CASE_SEARCH_SOURCE_DEFAULTS = {mcp:'mcp', both:'both', public_web:'public_web'};
      const ASK_WORKSPACE_MENUS = ['options', 'sources', 'files'];
      function escapeHtml(s) { const x = document.createElement('span'); x.textContent = String(s); return x.innerHTML; }
      function closeAskModelMenu() {}
      function closeAskReasoningMenu() {}
      function closeAskMcpMenu() {}
      function closeAskSkillMenu() {}
      function closeAskSearchMenu() {}
      function closeAskWorkspaceMenu() {}
      function showToast(x) { window.lastToast = x; }
      function askReasoningForModel(model) { return model === 'deepseek-flash' ? localStorage.getItem('ask-reasoning-' + model) || 'fast' : ''; }
      function applyCaseSearchSourceDefault(value) { window.caseSelected = value; }
      function selectAskModel(value) { document.getElementById('ask-model-select').value = value; }
      function setAskSourceMode(value) { askSourceMode = value; }
      function setAskCombinedSources(scope) { askContext = askSourcesToContext(scope); askSourceMode = sourceModeForAskContext(askContext); }
      function getSelectedAskMcpSources() { return askContext?.mcpSources || []; }
      function getSelectableAskMcpSources() { return Object.keys(ASK_MCP_SOURCE_LABELS); }
      function updateAskSkillUI() {}
      function updateAskSourceModeUI() {}
      function syncAskContextToActiveTab() {}
      async function loadAskSkillList() {}
      ${functions}
    `});
    const trigger = page.locator('#ask-preset-btn');
    const menu = page.locator('#ask-preset-menu');
    const anchoredAbove = async () => {
      const buttonBox = await trigger.boundingBox();
      const menuBox = await menu.boundingBox();
      assert(menuBox.y + menuBox.height <= buttonBox.y - 7, 'expanded preset menu clears its trigger');
      return menuBox;
    };
    const open = () => trigger.click();
    const save = async name => {
      await page.fill('#ask-preset-name', name);
      await page.locator('.ask-preset-form button').click();
      await page.locator('.ask-preset-apply').filter({hasText:name}).waitFor();
    };
    const apply = async name => {
      await page.locator('.ask-preset-apply').filter({hasText:name}).click();
      await page.waitForFunction(name => window.lastToast === '已应用固定搭配：' + name, name);
    };
    await page.evaluate(() => localStorage.setItem('ask-reasoning-deepseek-flash','max'));
    await open();
    await page.waitForSelector('.ask-preset-empty');
    const emptyMenu = await anchoredAbove();
    await save('我的研究');
    const expandedMenu = await anchoredAbove();
    assert(expandedMenu.height > emptyMenu.height && expandedMenu.y < emptyMenu.y);
    const {id: _, ...first} = presets[0];
    assert.deepEqual(first, {
      name:'我的研究', model:'deepseek-flash', source_mode:'mcp:aluris', skill_id:'personal---demo',
      reasoning_effort:'max', case_source:'both',
    });
    await page.evaluate(() => {
      askSourceMode = 'local_only'; askSkillId = '';
      localStorage.setItem('ask-reasoning-deepseek-flash','fast');
    });
    caseDefault = 'mcp';
    await apply('我的研究');
    assert.deepEqual(await page.evaluate(() => ({
      mode:askSourceMode, skill:askSkillId, effort:localStorage.getItem('ask-reasoning-deepseek-flash'), caseSource:window.caseSelected,
    })), {mode:'mcp:aluris', skill:'personal---demo', effort:'max', caseSource:'both'});

    await page.evaluate(() => {
      askContext = {type:'combined', kinds:['knowledge','fada','web','files'],
        files:{type:'local_attachments', sessionId:'sample', files:[{id:'test', name:'材料.txt'}]}};
      askSourceMode = 'local_only';
    });
    await open();
    await save('两库和网页');
    assert.deepEqual(presets[1].sources, ['knowledge','fada','web']);
    assert.equal(Object.hasOwn(presets[1], 'files'), false);
    assert(!JSON.stringify(presets[1]).includes('sample'));
    await page.evaluate(() => { askContext.kinds = ['files']; });
    await apply('两库和网页');
    assert.deepEqual(await page.evaluate(() => askContext.kinds), ['knowledge','fada','files','web']);
    assert.equal(await page.evaluate(() => askContext.files.sessionId), 'sample');

    await open();
    const writesBefore = casePrefsWrites;
    await page.locator('.ask-preset-apply').filter({hasText:'我的研究'}).click();
    await page.waitForFunction(() => window.lastToast.includes('请先退出当前'));
    assert.equal(casePrefsWrites, writesBefore, 'reject an incompatible preset before changing global preferences');

    await page.evaluate(() => {
      askContext = {type:'combined', caseHub:true, kinds:['knowledge','files','publicweb'],
        mcpSources:['yuandian_case'], files:{type:'case_files', caseId:17, paths:['__CASE_ROOT__']}};
      askSourceMode = 'public_web_cases';
    });
    await save('案件组合');
    assert.deepEqual(presets[2].case_mcp_sources, ['yuandian_case']);
    await page.evaluate(() => { askContext.mcpSources = []; });
    await apply('案件组合');
    assert.deepEqual(await page.evaluate(() => ({sources:askContext.mcpSources,path:askContext.files.paths[0]})), {
      sources:['yuandian_case'], path:'__CASE_ROOT__',
    });

    await open();
    await page.locator('.ask-preset-apply').first().waitFor();
    const beforeDelete = await anchoredAbove();
    const firstDelete = page.locator('.ask-preset-delete').first();
    await firstDelete.click();
    assert.equal(presets.length, 3);
    await firstDelete.click();
    await page.waitForFunction(() => document.querySelectorAll('.ask-preset-apply').length === 2);
    assert.equal(presets.length, 2);
    const afterDelete = await anchoredAbove();
    assert(afterDelete.height < beforeDelete.height && afterDelete.y > beforeDelete.y);
    console.log('Fixed presets saved and restored sources, model, reasoning and Skill while keeping the current document scope.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exit(1); });
