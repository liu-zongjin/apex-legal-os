/* Anonymous document-generator fixtures; no live case data or database. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { chromium } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '..', 'frontend');
const row = (court, case_no = '') => ({court, case_no, number_type: ''});
const change = (before, after) => ({field: 'case_numbers', before: JSON.stringify(before), after: JSON.stringify(after)});
const log = (before, after, summary = '编辑案件信息') => ({
  entity_type: 'case', action: 'updated', summary, changes: [change(before, after)]
});
const oldCourt = row('示例基层法院', '（2025）样例1号');
const newCourt = row('示例仲裁委员会');
const thirdCourt = row('示例中级法院', '（2026）样例2号');
const emptyCourt = row('   ', '（2026）样例3号');
const fixtures = {
  1: {numbers: [oldCourt], logs: [], expected: oldCourt.court},
  2: {numbers: [newCourt, oldCourt, emptyCourt], logs: [log([oldCourt], [newCourt, oldCourt])], expected: newCourt.court},
  3: {numbers: [oldCourt, newCourt, emptyCourt], logs: [log([oldCourt], [oldCourt, newCourt], '由开庭提醒同步案号及受理机构')], expected: newCourt.court},
  4: {numbers: [oldCourt, newCourt], logs: [log([newCourt, oldCourt], [oldCourt, newCourt]), log([oldCourt], [newCourt, oldCourt])], expected: newCourt.court},
  5: {numbers: [thirdCourt, newCourt, oldCourt], logs: [log([oldCourt], [thirdCourt, newCourt, oldCourt])], expected: thirdCourt.court, uncertain: true},
  6: {numbers: [oldCourt, newCourt, thirdCourt], logs: [log([oldCourt], [oldCourt, newCourt, thirdCourt], '由开庭提醒同步案号及受理机构')], expected: thirdCourt.court, uncertain: true},
  7: {numbers: [oldCourt, emptyCourt], logs: [], expected: oldCourt.court},
  8: {numbers: [emptyCourt], logs: [], expected: ''},
  9: {numbers: [oldCourt, newCourt], logs: [], expected: newCourt.court, uncertain: true},
  10: {numbers: [oldCourt, newCourt], logs: [
    {entity_type: 'hearing', action: 'updated', changes: [{field: 'court', before: '', after: oldCourt.court}]},
    log([oldCourt], [oldCourt, newCourt], '由开庭提醒同步案号及受理机构')
  ], expected: newCourt.court},
  11: {numbers: [oldCourt, newCourt], logs: [
    {entity_type: 'case', action: 'synced', changes: [{field: 'court', before: '', after: newCourt.court}]}
  ], expected: newCourt.court},
  12: {numbers: [oldCourt, newCourt], logs: [
    {changes: [{field: 'case_numbers', before: 'invalid', after: 'invalid'}]},
    log([oldCourt], [oldCourt, newCourt], '由开庭提醒同步案号及受理机构')
  ], expected: newCourt.court, uncertain: true},
  13: {numbers: [oldCourt, newCourt], logs: [], expected: newCourt.court, uncertain: true},
};

function context(fixture) {
  return {
    case: {court: '合同的旧覆盖值', number: oldCourt.case_no, stage: '一审', type: '示例纠纷'},
    case_numbers: fixture.numbers, client: {}, opponents: {}, lawyers: [], entrust_types: [], defaults: {}
  };
}

const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://fixture');
  const contextMatch = url.pathname.match(/^\/api\/case-manager\/cases\/(\d+)\/authorization-material-context$/);
  if (contextMatch) {
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify(context(fixtures[contextMatch[1]])));
    return;
  }
  if (url.pathname === '/api/case-manager/cases') {
    const id = url.searchParams.get('case_id');
    if (id === '13') { res.writeHead(503); res.end(); return; }
    const fixture = fixtures[id];
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify({case_numbers: fixture.numbers, audit_logs: fixture.logs}));
    return;
  }
  if (url.pathname.startsWith('/api/')) {
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify({items: [], templates: {}, types: [], court: [], caseType: [], stage: [], lawyer: []}));
    return;
  }
  const file = url.pathname === '/document-bundle-generator'
    ? 'document-bundle-generator.html' : url.pathname.replace(/^\/static\//, '');
  const absolute = path.resolve(root, file);
  if (!absolute.startsWith(root + path.sep) || !fs.existsSync(absolute) || !fs.statSync(absolute).isFile()) {
    res.writeHead(404); res.end(); return;
  }
  res.setHeader('Content-Type', file.endsWith('.html') ? 'text/html; charset=utf-8' :
    file.endsWith('.css') ? 'text/css' : file.endsWith('.js') ? 'text/javascript' : 'application/octet-stream');
  res.end(fs.readFileSync(absolute));
});

(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const executablePath = process.env.STELLA_TEST_BROWSER_PATH;
  const browser = await chromium.launch({headless: true, ...(executablePath ? {executablePath} : {})});
  try {
    for (const [id, fixture] of Object.entries(fixtures)) {
      const page = await browser.newPage({serviceWorkers: 'block', viewport: {width: 1440, height: 900}});
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.goto(`${origin}/document-bundle-generator?case_id=${id}`);
      await page.waitForFunction(() => document.querySelector('.form-card')?.dataset.previewBound === '1');
      assert.equal(await page.locator('#courtInput').inputValue(), fixture.expected, `case ${id}`);
      assert.equal(await page.locator('#courtOrderHint').isVisible(), Boolean(fixture.uncertain), `case ${id} ordering hint`);
      assert.equal(await page.locator('#caseNumber').inputValue(), oldCourt.case_no, 'stage-matched case number remains unchanged');
      assert.equal(await page.evaluate(() => collectRequestData().court), fixture.expected);
      if (fixture.expected) assert.match(await page.locator('#previewSuohan').innerText(), new RegExp(fixture.expected));
      if (id === '2') {
        await page.locator('#courtInput').fill('手动填写法院');
        assert.equal(await page.evaluate(() => collectRequestData().court), '手动填写法院');
        await page.waitForFunction(() => document.querySelector('#previewSuohan').textContent.includes('手动填写法院'));
      }
      if (id === '9') {
        await page.locator('#courtInput').fill('核对后的法院');
        assert.equal(await page.locator('#courtOrderHint').isVisible(), false);
      }
      if (id === '6') {
        await page.locator('.case-number-candidate').first().click();
        assert.equal(await page.locator('#courtInput').inputValue(), oldCourt.court);
        assert.equal(await page.locator('#courtOrderHint').isVisible(), false);
        assert.equal(await page.evaluate(() => collectRequestData().court), oldCourt.court);
      }
      assert.deepEqual(errors, [], `case ${id} script errors`);
      await page.close();
    }

    // A late case-detail response must not overwrite a user edit, including clearing the field.
    for (const manual of ['加载期间手动填写', '']) {
      const page = await browser.newPage({serviceWorkers: 'block'});
      let release, requested;
      const requestStarted = new Promise(resolve => { requested = resolve; });
      const gate = new Promise(resolve => { release = resolve; });
      await page.route('**/api/case-manager/cases?case_id=2', async route => {
        requested(); await gate; await route.continue();
      });
      await page.goto(`${origin}/document-bundle-generator?case_id=2`, {waitUntil: 'domcontentloaded'});
      await requestStarted;
      await page.locator('#courtInput').fill(manual || '暂时输入');
      if (!manual) await page.locator('#courtInput').fill('');
      release();
      await page.waitForFunction(() => document.querySelector('.form-card')?.dataset.previewBound === '1');
      assert.equal(await page.locator('#courtInput').inputValue(), manual);
      assert.equal(await page.locator('#courtOrderHint').isVisible(), false);
      assert.equal(await page.evaluate(() => collectRequestData().court), manual);
      await page.close();
    }
    console.log('document bundle case-court prefill passed');
  } finally {
    await browser.close();
    server.close();
  }
})().catch(error => { console.error(error); server.close(); process.exitCode = 1; });
