const fs = require('fs');
const assert = require('node:assert/strict');
const acorn = require('acorn');
const { chromium } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');

const source = fs.readFileSync('frontend/case-question-presets.js', 'utf8') +
  ['ai-panel-and-case-presets', 'ai-workspace-state-and-web-search', 'ai-capabilities-and-source-selection']
  .map(name => fs.readFileSync(`frontend/app-source/${name}.js`, 'utf8')).join('\n');
const tree = acorn.parse(source, { ecmaVersion: 'latest' });
const names = [
  'renderCaseHubQuestions', 'toggleCaseHubPresetPicker', 'closeCaseHubPresetPicker', 'showCaseHubPresetCategory',
  'selectCaseHubQuestion', 'getCaseHubDraftPreset', 'getActiveCaseHubQuestion', 'updateCaseHubDraftControls', 'clearCaseHubDraftPreset',
  'caseHubPresetSide', 'caseHubPresetStance', 'hasCaseHubCaseMcp', 'getCaseHubPresetSourceIssue',
  'onCaseHubPresetKeydown', 'setCaseHubSide', 'setCaseHubOcrConsent', 'resetCaseHubVisionCheck', 'updateCaseHubOcrControl',
  'askSourcesToContext', 'askEffectiveSources', 'askChipSources', 'toggleAskPublicWebSource',
  'toggleAskCombinedSource', 'setAskCombinedSources', 'getSelectedAskMcpSources', 'setSelectedAskMcpSources',
  'sourceModeForAskContext', 'askSourceModeFromSources', 'syncAskSourceModeFromSources', 'askCombinedSummary', 'saveAskDraft',
  'askCaseReadMode', 'askCaseScopeLabel',
];
const declarations = names.map(name => {
  const node = tree.body.find(node => node.type === 'FunctionDeclaration' && node.id.name === name);
  assert(node, name);
  return source.slice(node.start, node.end);
}).join('\n');
const presetConstants = ['CASE_HUB_QUESTIONS', 'CASE_HUB_QUESTION_GROUPS', 'CASE_HUB_SIDE_PATTERN', 'ASK_CASE_HUB_MCP_SOURCES'].map(name => {
  const node = tree.body.find(node => node.type === 'VariableDeclaration' && node.declarations.some(item => item.id.name === name));
  assert(node, name);
  return source.slice(node.start, node.end);
}).join('\n');

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1100, height: 800 } });
    await page.setContent(`
      <div id="ask-panel" class="ask-panel open">
        <div id="ask-chat-area" class="ask-chat-area"><p>聊天内容</p></div>
        <div class="ask-input-area"><section id="ask-case-hub-prompts" class="ask-case-hub-prompts"></section><textarea id="ask-input"></textarea></div>
      </div>`);
    await page.addStyleTag({ path: 'frontend/apex-design-tokens.css' });
    await page.addStyleTag({ path: 'frontend/style.css' });
    await page.addScriptTag({ content: `
      let askContext = {
        type: 'combined', caseHub: true, kinds: ['knowledge', 'files'], mcpSources: [],
        files: { type: 'case_files', caseId: 4, wholeCase: true, paths: ['__CASE_ROOT__'], files: [] },
      };
      let askSourceMode = 'local_only', askIsLoading = false, askDraftInitialized = false, askDraftStorageWarningShown = false;
      let askCaseHubVisionCheck = null;
      const ASK_DRAFT_STORAGE_KEY = 'test-draft';
      const DEFAULT_AI_ASK_MODEL = 'fixture', ASK_MODEL_CATALOG_TTL = 60000;
      const ASK_COMBINED_LABELS = { knowledge: '知识库', fada: '法答网', files: '文件', publicweb: '公开案例' };
      const ASK_KB_SCOPE_LABELS = {}, ASK_MCP_SOURCE_LABELS = { aluris: '法随', national_law: '国家法规库', yuandian_case: '元典', qcc_company: '企业信息' };
      function loadAskHistory() { return []; }
      function escapeHtml(s) { const x = document.createElement('span'); x.textContent = s; return x.innerHTML; }
      function syncAskContextToActiveTab() {}
      function _updateAskContextBar() {}
      function updateAskSourceModeUI() { renderCaseHubQuestions(); }
      function renderAskSelectedFiles() {}
      function renderAskHistory() {}
      function renderAskHistoryIndex() {}
      function refreshAskSourceScope() { renderCaseHubQuestions(); }
      function autoResizeAskInput() {}
      function showToast(x) { window.lastToast = x; }
      function leaveAskAutoMcp() { return false; }
      function stashAskLocalScope() {}
      function restoreAskLocalScope() {}
      function confirmArticleTrashAction() { return Promise.resolve(window.acceptReplacement !== false); }
      async function fetch() { return {ok: true, json: async () => ({vision: false})}; }
      ${presetConstants}
      ${declarations}
    ` });
    await page.evaluate(() => {
      renderCaseHubQuestions();
      document.getElementById('ask-input').addEventListener('input', event => saveAskDraft(event.target));
    });
    const chooser = page.locator('[data-case-hub-toggle]');
    const library = page.locator('#ask-case-hub-library');
    const side = page.locator('#ask-case-hub-side');
    const input = page.locator('#ask-input');
    assert.equal(await library.isVisible(), false);
    assert.equal(await side.isVisible(), false);

    const composer = page.locator('.ask-input-area');
    const initialComposer = await composer.boundingBox();
    await chooser.click();
    assert.equal(await library.isVisible(), true);
    assert.deepEqual(await composer.boundingBox(), initialComposer, 'opening the library leaves the composer in place');
    assert.equal(await library.evaluate(element => element.closest('.ask-chat-area') !== null), true);
    await page.keyboard.press('Escape');
    assert.equal(await library.isVisible(), false);
    assert.equal(await chooser.evaluate(button => button === document.activeElement), true);

    const choose = async (category, id, expectClose = true) => {
      await chooser.click();
      await page.locator(`[data-case-hub-category="${category}"]`).click();
      await page.locator(`[data-case-hub-preset="${id}"]`).click();
      if (expectClose) await library.waitFor({ state: 'hidden' });
    };
    const readState = () => page.evaluate(() => ({
      kinds: askContext.kinds, paths: askContext.files.paths, mcps: askContext.mcpSources,
      pack: Boolean(getActiveCaseHubQuestion(document.getElementById('ask-input'))?.exportPack),
    }));

    const views = ['knowledge', 'fada', 'files'];
    const cases = [...views, 'publicweb'];
    for (const [category, id, kinds, withSide, pack] of [
      ['views', 'kb-views', ['knowledge', 'files'], false, false],
      ['views', 'fada-views', ['fada', 'files'], false, false],
      ['views', 'compare-views', views, false, false],
      ['cases', 'public-cases', cases, true, false],
      ['cases', 'database-cases', cases, true, false],
      ['cases', 'adverse-cases', cases, true, false],
      ['preparation', 'issue-evidence', ['files'], false, false],
      ['preparation', 'research-brief', cases, true, false],
      ['preparation', 'knowledge-pack', views, false, true],
    ]) {
      await choose(category, id);
      assert.deepEqual(await readState(), { kinds, paths: ['__CASE_ROOT__'], mcps: [], pack }, id);
      assert.equal(await side.isVisible(), withSide, id);
      assert((await input.inputValue()).length > 0, id);
    }

    const sourceHint = page.locator('#ask-case-hub-provider-hint');
    await choose('cases', 'database-cases');
    assert.match(await sourceHint.innerText(), /专业案例库/);
    const jointDraft = await input.inputValue();
    const jointScope = await readState();
    await input.fill('只分析本案附件，先列证据缺口，不查询专业案例库。');
    assert.equal(await sourceHint.isVisible(), false, 'replacement text can be sent without the old preset requirement');
    assert.equal(await page.locator('#ask-case-hub-current').isVisible(), false);
    assert.deepEqual(await readState(), jointScope, 'editing the draft leaves the selected evidence scope intact');
    await input.fill(`\n${jointDraft}  `);
    assert.match(await sourceHint.innerText(), /专业案例库/, 'formatting edits retain the preset');
    await page.evaluate(() => setSelectedAskMcpSources(['national_law']));
    assert.match(await sourceHint.innerText(), /专业案例库/, 'a statute database does not satisfy joint case search');
    await page.evaluate(() => setSelectedAskMcpSources(['aluris']));
    assert.equal(await sourceHint.isVisible(), false);
    await page.evaluate(() => toggleAskPublicWebSource());
    assert.match(await sourceHint.innerText(), /公开案例/);
    await page.evaluate(() => setSelectedAskMcpSources(['national_law']));
    assert.equal(await side.isVisible(), false, 'a stance only applies when a case source is selected');

    await choose('cases', 'public-cases');
    const defendant = side.getByRole('button', { name: '被告', exact: true });
    await defendant.click();
    assert((await input.inputValue()).includes('支持被告观点'));
    assert.equal(await defendant.getAttribute('aria-pressed'), 'true');
    assert.equal(await input.evaluate(field => getActiveCaseHubQuestion(field)?.title), '检索支持类案');
    assert.equal(await input.evaluate(field => caseHubPresetStance(field.value)), 'support_defendant');
    await page.evaluate(() => setSelectedAskMcpSources(['aluris']));
    assert((await page.evaluate(() => askChipSources().has('publicweb'))));
    await choose('cases', 'database-cases');
    assert.deepEqual((await readState()).mcps, ['aluris']);
    await page.evaluate(() => setSelectedAskMcpSources(['aluris', 'qcc_company']));
    assert.deepEqual((await readState()).mcps, ['aluris']);
    await page.evaluate(() => toggleAskPublicWebSource());
    assert(!(await readState()).kinds.includes('publicweb'));
    assert.deepEqual((await readState()).mcps, ['aluris']);

    await chooser.click();
    const ocr = library.getByRole('checkbox', { name: /OCR/ });
    assert.equal(await ocr.isVisible(), false, 'a whole folder cannot use a blanket OCR grant');
    await page.evaluate(() => {
      askContext.files = { ...askContext.files, wholeCase:false, paths:['匿名.pdf'], files:[{path:'匿名.pdf'}] };
      updateCaseHubOcrControl();
    });
    assert.match(await ocr.evaluate(element => element.labels[0].textContent), /1 小时/);
    await ocr.check();
    assert(await page.evaluate(() => askContext.files.ocrConsentUntil > Date.now()));
    await ocr.uncheck();
    assert.equal(await page.evaluate(() => askContext.files.ocrConsentUntil), 0);
    await page.evaluate(() => {
      askContext.files = { ...askContext.files, wholeCase:true, paths:['__CASE_ROOT__'], files:[] };
      updateCaseHubOcrControl();
    });
    assert.equal(await ocr.isVisible(), false);
    await library.getByRole('button', { name: '收起预置问题' }).click();

    await choose('preparation', 'knowledge-pack');
    await page.evaluate(() => {
      toggleAskCombinedSource('knowledge');
      toggleAskCombinedSource('fada');
    });
    assert.match(await sourceHint.innerText(), /知识库或法答网/);
    await page.evaluate(() => toggleAskCombinedSource('fada'));
    assert.equal(await sourceHint.isVisible(), false);
    await input.fill('不用把这些材料导出为知识包，直接回答即可。');
    assert.equal((await readState()).pack, false, 'an explicit cancellation does not export a knowledge pack');
    await input.fill('我自己的问题');
    assert.equal((await readState()).pack, false, 'replacing the draft does not export a knowledge pack');
    assert.equal(await side.isVisible(), false);
    await page.evaluate(() => { window.acceptReplacement = false; });
    await choose('views', 'compare-views', false);
    assert.equal(await input.inputValue(), '我自己的问题');
    console.log('Case research library, source combinations, party selection and draft protection passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
