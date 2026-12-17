const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const acorn = require('acorn');

const source = fs.readFileSync('frontend/app.js', 'utf8');
const tree = acorn.parse(source, {ecmaVersion: 'latest'});
const getFunction = name => {
  const node = tree.body.find(item => item.type === 'FunctionDeclaration' && item.id.name === name);
  assert(node, name);
  return source.slice(node.start, node.end);
};
const context = vm.createContext({});
vm.runInContext(`
  let askContext, askSourceMode, askLocalSourceMemory;
  const tabState = {activeTabId:'case', tabs:[]}, TAB_TYPES = {AI_ASK:'ai'};
  function openAskPanel() {}
  function showToast(message) { globalThis.notice = message; }
  function currentAskWorkspaceTab() { return null; }
  function askCurrentFilesContext() { return askContext.files; }
  function syncAskContextToActiveTab() {}
  function syncAskSourceModeFromSources() {}
  function _updateAskContextBar() {}
  function updateAskSourceModeUI() {}
  function renderAskSelectedFiles() {}
  function renderAskHistory() {}
  function saveTabsState() {}
  ${getFunction('openCaseHubKnowledge')}
  ${getFunction('askCaseReadMode')}
  ${getFunction('removeAskSelectedFile')}
  openCaseHubKnowledge(7, '匿名案件', undefined, ['诉讼材料/合同.pdf', '付款.pdf']);
  globalThis.first = JSON.parse(JSON.stringify(askContext));
  removeAskSelectedFile(0);
  globalThis.afterRemove = JSON.parse(JSON.stringify(askContext));
  openCaseHubKnowledge(7, '匿名案件', 'knowledge_only');
  globalThis.noFolder = JSON.parse(JSON.stringify(askContext));
  openCaseHubKnowledge(7, '匿名案件', undefined, []);
  globalThis.noTimeline = JSON.parse(JSON.stringify(askContext));
  openCaseHubKnowledge(7, '匿名案件', 'research');
  globalThis.otherMode = JSON.parse(JSON.stringify(askContext));
`, context);
assert.deepEqual(Array.from(context.first.kinds), ['knowledge', 'files']);
assert.deepEqual(Array.from(context.first.files.paths), ['诉讼材料/合同.pdf', '付款.pdf']);
assert.equal(context.first.files.wholeCase, false);
assert.deepEqual(Array.from(context.afterRemove.files.paths), ['付款.pdf']);
assert.deepEqual(Array.from(context.otherMode.files.paths), ['__CASE_ROOT__']);
assert.equal(context.otherMode.files.caseReadMode, 'smart');
assert.deepEqual(context.noTimeline, context.otherMode);
assert.deepEqual(Array.from(context.noFolder.kinds), ['knowledge']);
assert.equal(context.noFolder.files, undefined);
assert.match(context.notice, /未带入案件材料/);
console.log('Timeline knowledge scope and file removal passed');
