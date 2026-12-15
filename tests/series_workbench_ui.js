const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const acorn = require('acorn');

function extractDeclarations(file, names) {
  const source = fs.readFileSync(file, 'utf8');
  const functions = acorn.parse(source, {ecmaVersion: 'latest'}).body;
  return names.map(name => {
    const match = functions.find(node => (node.type === 'FunctionDeclaration' && node.id.name === name)
      || (node.type === 'VariableDeclaration' && node.declarations.some(declaration => declaration.id.name === name)));
    assert.ok(match, name);
    return source.slice(match.start, match.end);
  }).join('\n');
}

const preferences = new Map();
const location = {hash: '#series/12'};
const context = vm.createContext({
  localStorage: {
    getItem: key => preferences.get(key),
    setItem: (key, value) => preferences.set(key, value),
  },
  location,
  URLSearchParams,
  isOfflineReadonly: () => false,
});

vm.runInContext(`
  const SERIES_HASH_PREFIX = '#series/';
  function seriesCellValue(item, key) { return item[key]; }
  ${extractDeclarations('frontend/case-manager.js', [
    'seriesPreferredTabKey', 'isSeriesWorkspaceTab', 'seriesPreferredTab', 'setSeriesPreferredTab',
    'seriesResumeTargetFromHash', 'seriesTextUnits', 'seriesAutoColumnWidth',
  ])}
  ${extractDeclarations('frontend/app.js', ['caseManagerFrameSrc'])}
  ${extractDeclarations('frontend/case-manager.js', [
    'esc', 'fmt', 'SERIES_ATTENTION_BUCKETS', 'SERIES_ATTENTION_TYPES', 'SERIES_DATA_GAP_LABELS',
    'seriesOverviewHtml', 'seriesOverviewAmountHtml', 'renderSeriesAttentionRows', 'seriesIcon','seriesIntakeButtonHtml', 'seriesAiWorkbenchHtml',
  ])}
`, context);

assert.equal(context.seriesPreferredTab(12), 'overview');
assert.equal(context.setSeriesPreferredTab(12, 'public'), true);
assert.equal(context.setSeriesPreferredTab(24, 'children'), true);
assert.equal(context.setSeriesPreferredTab(12, 'unknown'), false);
assert.equal(context.setSeriesPreferredTab(0, 'overview'), false);
assert.equal(context.seriesPreferredTab(12), 'public');
assert.equal(context.seriesPreferredTab(24), 'children');
assert.equal(context.seriesPreferredTab(100), 'overview');

for (const [hash, tab] of [
  ['#series/12', 'children'],
  ['#series/12/children', 'children'],
  ['#series/12/public', 'public'],
  ['#series/12/overview', 'overview'],
]) {
  location.hash = hash;
  assert.equal(context.seriesResumeTargetFromHash().tab, tab);
  assert.equal(context.seriesResumeTargetFromHash().id, 12);
  const restored = context.caseManagerFrameSrc({data: {viewState: {seriesId: 12, seriesTab: tab}}});
  assert.equal(restored.split('#').at(-1), tab === 'children' ? 'series/12' : hash.slice(1));
}
assert.equal(context.seriesPreferredTab(12), 'public', 'deep links do not change the preference');
context.localStorage.getItem = () => { throw new Error('storage denied'); };
context.localStorage.setItem = () => { throw new Error('storage denied'); };
assert.equal(context.seriesPreferredTab(12), 'overview');
assert.equal(context.setSeriesPreferredTab(12, 'children'), false);

const ascii = (length) => 'a'.repeat(length);
const percentileRows = [0, ...Array(9).fill(1), 15, 200].map(n => ({sample: ascii(n)}));
assert.equal(context.seriesAutoColumnWidth({key:'sample', label:'字段'}, percentileRows), 123);
assert.equal(context.seriesAutoColumnWidth({key:'sample', label:'字段'}, [...percentileRows, {sample: ascii(200)}]), 240);
assert.equal(context.seriesAutoColumnWidth({key:'sample', label:'超长'.repeat(400)}, []), 240);
assert.equal(context.seriesAutoColumnWidth({key:'sample', width: 200, manual_width:true}, percentileRows), 200);
assert.equal(context.seriesTextUnits('案🗂\r\n字 号'), 5);
assert.equal(context.seriesTextUnits('案🗂\r\n字 号', 4), 4);

const preview = {
  id: 12, today: '2026-12-11', stats: {total: 14, active: 14, archived: 0, claim_totals: {CNY:'9876543210987654.17'}},
  attention: {
    overdue: {total: 1, items: [{id: 9, item_type:'todo', label:'提交匿名材料', case_id:13, series_code:'024', series_display_name:'24', due_at:'2026-12-10 10:30'}]},
    upcoming: {total: 5, items: Array.from({length: 5}, (_,i)=>({
      id:i+1, item_type:'hearing', label:'开庭', case_id:13, series_display_name:'匿名子案乙', due_at:'2026-12-12',
      case_participant_role:'申请人', case_participant:'匿名当事人', case_no:'匿名案号 12',
    }))},
    history: {total: 14, items: [{id: 99, label:'历史记录正文'}]},
  },
};
const overview = context.seriesOverviewHtml(preview);
assert.match(overview, /办案事项/);
assert.match(overview, /openSeriesAiWorkbench\(\)/);
assert.match(overview, /openSeriesIntake\(\)/);
assert.match(overview, /openSeriesAttentionPage\('history',1\)/);
assert.match(overview, /历史记录 <strong>14/);
assert.doesNotMatch(overview, /历史记录正文|series-attention-needs_review/);
assert.match(overview, /子案 024/);
assert.doesNotMatch(overview, /子案 024 · 24/);
assert.match(overview, /<strong>申请人 匿名当事人<\/strong><span>开庭 · 匿名案号 12/);
assert.match(overview, /9,876,543,210,987,654\.17/);
assert.equal((overview.match(/onclick="openSeriesAttentionItem/g) || []).length, 5);
context.isOfflineReadonly = () => true;
assert.doesNotMatch(context.seriesOverviewHtml(preview), /提交匿名材料|openSeriesAttentionPage|openSeriesAiWorkbench|openSeriesIntake/);

console.log('Series preferences, overview priorities, workspace restoration, and capped column widths passed');
