// Run with node --test tests/document_editor_proofing.js
const test = require('node:test');
const assert = require('node:assert/strict');
const {attachProofing,compareLines} = require('../scripts/document_editor/layout-check.js');

test('checks share one PDF per revision and never serve stale or unflushed input', async t => {
  const mount = new EventTarget();
  global.document = {getElementById: () => mount, querySelector: () => null};
  t.after(() => { delete global.document; });
  let revision = 1, typing = false, renders = 0, change;
  const ed = {
    getDocumentHandle: () => ({revision}),
    getTotalPages: () => 1,
    on(name, callback) { assert.equal(name, 'change'); change = callback; },
    surface: {flushPendingInput() {
      if (typing) { typing = false; revision++; change(); }
    }}
  };
  const started = Promise.withResolvers(), finish = Promise.withResolvers();
  const proof = attachProofing(ed, {
    automatic: false, button: {toggleAttribute() {}, hasAttribute: () => false},
    source: async () => Uint8Array.of(revision),
    api: async (_, bytes) => {
      renders++;
      return new Response(bytes, {headers: {'X-Preview-Engine': 'WPS'}});
    },
    json: async () => {
      started.resolve();
      await finish.promise;
      return {pages: [], total: 0};
    }
  });
  t.after(() => proof.close());
  const first = proof.request();
  await started.promise;
  const same = proof.request();
  const discarded = Promise.all([first, same].map(job => assert.rejects(job, /文件已变化/)));
  revision++;
  change();
  const next = proof.request();
  finish.resolve();
  await discarded;
  const current = await next;
  assert.deepEqual(new Uint8Array(current.pdf), Uint8Array.of(2));
  assert.equal(await proof.request(), current);
  assert.equal(renders, 2);
  typing = true;
  assert.deepEqual(new Uint8Array((await proof.request()).pdf), Uint8Array.of(3));
  assert.equal(renders, 3);
});

test('a rejected preview expires only its own snapshot and never retries on its own', async t => {
  const mount = new EventTarget();
  global.document = {getElementById: () => mount, querySelector: () => null};
  t.after(() => { delete global.document; });
  let renders = 0;
  const proof = attachProofing({
    getDocumentHandle: () => ({revision: 1}), getTotalPages: () => 1, on() {},
  }, {
    automatic: false, button: {toggleAttribute() {}, hasAttribute: () => false},
    source: async () => Uint8Array.of(1),
    api: async (_, bytes) => {
      renders++;
      return new Response(bytes, {headers: {'X-Preview-Engine': 'WPS'}});
    },
    json: async (_, pdf) => {
      if (renders === 1) {
        proof.expire(pdf);
        throw Error('预览凭证已失效');
      }
      if (renders === 2) throw Error('本次排版核对不可用');
      return {pages: [], total: 0};
    },
  });
  t.after(() => proof.close());
  await assert.rejects(proof.request(), /凭证已失效/);
  assert.equal(renders, 1);
  const old = await proof.request();
  assert.equal(await proof.request(), old);
  proof.expire(old.pdf);
  assert.equal(renders, 2);
  const fresh = await proof.request();
  proof.expire(old.pdf);
  assert.equal(await proof.request(), fresh);
  assert.equal(renders, 3);
});

test('proofing releases checked rows and stops scanning at the server limit without declaring a pass', async t => {
  const mount = new EventTarget(), button = {toggleAttribute() {}, hasAttribute: () => false};
  let index = 0, scans = 0;
  const page = {
    get dataset() { return {pageIndex: String(index)}; },
    getBoundingClientRect: () => ({top: 0, left: 0, width: 800, height: 1000}),
    querySelectorAll: () => [{
      textContent: '文稿',
      getBoundingClientRect: () => ({top: 100, left: 100}),
    }]
  };
  global.document = {
    getElementById: () => mount,
    querySelector: () => ({querySelectorAll: () => { scans++; return [page]; }}),
  };
  t.after(() => { delete global.document; });
  const proof = attachProofing({
    getDocumentHandle: () => ({revision: 1}), getTotalPages: () => 3,
    getZoom: () => 1, on() {},
  }, {
    automatic: false, button, source: async () => Uint8Array.of(1),
    api: async (_, bytes) => new Response(bytes, {headers: {'X-Preview-Engine': 'WPS'}}),
    json: async () => ({
      total: 3, pages: ['文稿', '文稿'].map(text => ({width: 600, height: 750, rows: [[text, 75, 75, 110]]})),
    }),
  });
  t.after(() => proof.close());
  const result = await proof.request();
  assert.equal(result.layout.pages[0], null);
  assert.equal(result.layout.pages[1].rows.length, 1);
  index = 1;
  await proof.request();
  assert.deepEqual(result.layout.pages, [null, null]);
  index = 2;
  await proof.request();
  assert.equal(scans, 2);
  assert.equal(button.textContent, '已核对 2/3 页 · WPS');
  assert.match(result.report.more, /仅前 2 页/);
  assert.equal(result.report.progress, '已核对 2/3 页 · 2 行');
});

test('the report lists affected pages in order with separate font, paper and line findings', () => {
  const checks = new Map([
    [3, {checked: 10, unmatched: 2, font: '仿宋 → 苹方'}],
    [0, {checked: 3, paper: true}],
    [1, {checked: 7}],
    [2, {checked: 4, font: '宋体 → 黑体'}],
  ]);
  const report = compareLines({getTotalPages: () => 4}, {total: 4, pages: Array(4)}, checks);
  assert.equal(report.label, '排版差异 · 3 页');
  assert.equal(report.progress, '已核对 4/4 页 · 24 行');
  assert.deepEqual(report.issues.map(r => r.page), [1, 3, 4]);
  assert.match(report.issues[0].reason, /纸张/);
  assert.match(report.issues[2].reason, /2 行.*仿宋 → 苹方/);
  assert.match(report.font, /第 3 页.*宋体 → 黑体/);
});

test('a font substitution alone is distinguished from pagination and wrap errors', () => {
  const checks = new Map([[0, {checked: 3, font: '仿宋 → 苹方'}]]);
  const report = compareLines({getTotalPages: () => 1}, {total: 1, pages: [null]}, checks);
  assert.match(report.label, /1 页字体不同/);
  assert.match(report.summary, /行位置一致/);
  const mismatch = compareLines({getTotalPages: () => 2}, {total: 1, pages: [null]}, checks);
  assert.match(mismatch.label, /页数不同/);
});
