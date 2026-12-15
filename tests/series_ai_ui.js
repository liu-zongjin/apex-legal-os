const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const child = {id: 42, series_code: '007', series_display_name: '新子案 7',
  participant: '匿名申请人', participant_role: '申请人', case_no: '示例案号'};
const result = {model: '匿名模型', selected_count: 1, sourced_child_count: 1, findings: [
  {kind: 'check', text: '复核 <所引记录>', citations: [
    {child_id: 42, label: '子案 007', field: '事实差异', quote: '<已录文本>'},
    {child_id: 42, label: '子案 007', field: '子案主表 · 开庭时间', quote: '2026-12-01'},
    {child_id: null, label: '系列案公共信息', field: '共同事实', quote: '匿名公共事实'},
  ]},
]};
const children = new Map();
const actions = [];
const requests = [];
let finishReview;
const state = {seriesWorkspace: {id: 10}, seriesSideSession: null};
const context = vm.createContext({
  state, URLSearchParams, seriesIcon: () => '',
  isOfflineReadonly: () => false, requireOnlineAction: () => true,
  esc: (value) => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;'),
  $: (id) => {
    if (!children.has(id)) children.set(id, {
      value: '', textContent: '', innerHTML: '', setAttribute() {}, removeAttribute() {}, querySelectorAll: () => [],
      focus() {}, replaceChildren() { this.innerHTML = ''; },
    });
    return children.get(id);
  },
  showSeriesSide() { children.clear(); state.seriesSideSession = {workspace: state.seriesWorkspace}; },
  closeSeriesSide() { state.seriesSideSession = null; },
  openCaseWorkflows(id, label) { actions.push(['workbench', id, label]); },
  openSeriesChildDetail(id) { actions.push(['detail', id]); },
  async switchSeriesWorkspaceTab(tab) { actions.push(['tab', tab]); },
  async api(url, options) {
    requests.push([url, options]);
    if (url.includes('/ai-scope')) return {items: [child], max_selected: 20};
    return new Promise((resolve) => { finishReview = resolve; });
  },
});
const source = path.join(__dirname, '../frontend/case-manager/series-ai.js');
vm.runInContext(fs.readFileSync(source, 'utf8'), context, {filename: source});

(async () => {
  assert.match(context.seriesAiWorkbenchHtml({stats: {total: 1}}), /选择子案/);
  assert.equal(requests.length, 0);
  context.openSeriesAiWorkbench();
  await new Promise(setImmediate);
  assert.equal(requests.length, 1);
  assert.match(requests[0][0], /\/10\/ai-scope/);
  assert.match(context.$('seriesAiScope').innerHTML, /申请人 匿名申请人/);
  assert.match(context.$('seriesAiScope').innerHTML, /示例案号/);
  context.toggleSeriesAiPage();
  context.openSeriesAiChild();
  assert.deepEqual(actions[0], ['workbench', 42, '申请人 匿名申请人']);
  context.$('seriesAiQuestion').value = '只检查事实';
  const firstReview = context.runSeriesAiReview();
  await context.runSeriesAiReview();
  assert.equal(requests.length, 2);
  assert.match(requests[1][0], /\/10\/ai-review$/);
  assert.deepEqual(JSON.parse(requests[1][1].body), {child_ids: [42], question: '只检查事实'});
  finishReview(result);
  await firstReview;
  const html = context.$('seriesAiResult').innerHTML;
  assert.match(html, /&lt;已录文本&gt;/);
  assert.match(html, /openSeriesAiCitation\(42, false\)/);
  assert.match(html, /openSeriesAiCitation\(42, true\)/);
  assert.match(html, /openSeriesAiCitation\(0, false\)/);
  await context.openSeriesAiCitation(42, false);
  await context.openSeriesAiCitation(42, true);
  assert.deepEqual(actions.slice(1), [['detail', 42], ['tab', 'children']]);
  context.openSeriesAiWorkbench();
  await new Promise(setImmediate);
  assert.equal(context.$('seriesAiResult').innerHTML, html);
  await context.openSeriesAiCitation(0, false);
  assert.deepEqual(actions.at(-1), ['tab', 'public']);

  context.openSeriesAiWorkbench();
  await new Promise(setImmediate);
  const stale = context.runSeriesAiReview();
  state.seriesWorkspace = {id: 11};
  context.openSeriesAiWorkbench();
  await new Promise(setImmediate);
  finishReview(result);
  await stale;
  assert.equal(context.$('seriesAiResult').innerHTML, '');
  assert.equal(requests.filter(([url]) => url.includes('/ai-review')).length, 2);
  console.log('series AI workbench UI checks passed');
})().catch((error) => { console.error(error); process.exitCode = 1; });
