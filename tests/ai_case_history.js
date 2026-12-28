const fs = require('fs');
const assert = require('assert');
const vm = require('vm');
const acorn = require('acorn');

const source = fs.readFileSync('frontend/app.js', 'utf8');
const tree = acorn.parse(source, {ecmaVersion: 'latest'});
const functions = ['getAskContextCaseLink', 'getAskHistoryIndexes', 'getAskHistoryType', 'getAskScopeLabel',
  'askCaseReadMode', 'askCaseScopeLabel', 'cloneAskContext', 'getAskBaseHistoryKey', 'getStableAskHistoryHash',
  'askCombinedKbScope'].map(name => {
  const node = tree.body.find(item => item.type === 'FunctionDeclaration' && item.id.name === name);
  assert(node, name);
  return source.slice(node.start, node.end);
}).join('\n');
const sandbox = {
  askContext: null,
  askHistoryCache: new Map(),
  temporaryTaskAnswers: new WeakSet(),
  askHistoryFiledCases: new Map(),
  askEmptyConversationCreatedAt: new Map(),
  getAskHistoryKey: () => 'current',
};
vm.createContext(sandbox);
vm.runInContext(functions, sandbox);
const folder = {type:'combined', kinds:['knowledge','files'], files:{type:'case_files', caseId:7, caseTitle:'匿名甲案', paths:['__CASE_ROOT__']}};
const selected = {type:'combined', kinds:['files'], files:{type:'case_files', caseId:8, caseTitle:'匿名乙案', paths:['证据.pdf']}};
const local = {type:'combined', kinds:['files'], files:{type:'local_attachments', sessionId:'upload'}};
const inactive = {...folder, kinds:['knowledge']};
for (const [key, context] of Object.entries({folder, selected, local, inactive})) {
  sandbox.askHistoryCache.set(key, [{role:'user', content:key, askContext:context, ts:1}]);
}
// Simulate both the saved-context reload and the live list, including a manual filing.
sandbox.askHistoryFiledCases.set('folder', {caseId:7, caseTitle:'匿名甲案'});
const taskPreview = [{role:'user', content:'未转为对话的预览', ts:2}];
sandbox.askHistoryCache.set('preview', taskPreview);
sandbox.temporaryTaskAnswers.add(taskPreview);
const indexed = Object.fromEntries(sandbox.getAskHistoryIndexes().map(item => [item.key, item]));
assert.equal(indexed.preview, undefined);
assert.deepEqual(Array.from(indexed.folder.caseLinks, item => item.caseId), [7]);
assert.deepEqual(Array.from(indexed.selected.caseLinks, item => item.caseId), [8]);
assert.equal(indexed.local.caseLinks.length, 0);
assert.equal(indexed.inactive.caseLinks.length, 0);
assert.equal(sandbox.getAskContextCaseLink({type:'case_files',caseId:9}).caseId, 9);
assert.equal(sandbox.getAskContextCaseLink({type:'case_database'}), null);
assert.equal(sandbox.getAskHistoryIndexes('匿名乙案')[0].key, 'selected');
const mixed = {...folder, files:{...folder.files, paths:['卷二/原件/', '卷一/', '附件.txt'],
  caseReadMode:'smart', wholeCase:true, allowCloudOcr:true, ocrConsentUntil:Date.now()+3600000}};
const restored = sandbox.cloneAskContext(mixed);
assert.equal(restored.files.wholeCase, false);
assert.equal(restored.files.allowCloudOcr, false);
assert.equal(restored.files.ocrConsentUntil, 0);
assert.deepEqual(Array.from(restored.files.files, file => file.name), ['原件', '卷一', '附件.txt']);
assert.equal(sandbox.getAskHistoryType(restored), 'case_files');
assert.equal(sandbox.getAskScopeLabel(restored), '2 个文件夹、1 个文件 · 智能检索');
const key = sandbox.getAskBaseHistoryKey(restored);
restored.files.paths.reverse();
assert.equal(sandbox.getAskBaseHistoryKey(restored), key);
assert.notEqual(sandbox.getAskBaseHistoryKey(folder), key);
restored.files.caseReadMode = 'full';
assert.notEqual(sandbox.getAskBaseHistoryKey(restored), key);
restored.files.caseReadMode = 'smart';
restored.files.paths.pop();
assert.notEqual(sandbox.getAskBaseHistoryKey(restored), key);
console.log('Case file conversation classification passed.');
