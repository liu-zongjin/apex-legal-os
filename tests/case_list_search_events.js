const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('frontend/case-manager/case-list.js', 'utf8');
const handlers = source.slice(0, source.indexOf('function installAxisLockScroller'));
let timer;
let compositionEnd;
const queries = [];
const state = {q: ''};
const context = vm.createContext({
  state,
  document: {addEventListener: (type, fn) => { if (type === 'compositionend') compositionEnd = fn; }},
  clearTimeout: () => { timer = null; },
  setTimeout: fn => { timer = fn; return 1; },
  loadList: () => { queries.push(state.q); },
});
vm.runInContext(`let caseListLoadSequence = 0; ${handlers}`, context);
const input = {value: '匿名客户', focus() {}, matches: () => true};
context.updateListSearch(input, {type: 'input', isComposing: true});
assert.equal(timer, null);
compositionEnd({type: 'compositionend', isComposing: true, target: input});
assert.equal(state.q, '匿名客户');
timer();
assert.deepEqual(queries, ['匿名客户']);
input.value = '另一个案件';
context.listSearchKey(input, {key: 'Enter', preventDefault() {}});
assert.deepEqual(queries, ['匿名客户', '另一个案件']);
context.clearListSearch(input);
assert.deepEqual(queries, ['匿名客户', '另一个案件', '']);
assert.equal(vm.runInContext('caseListLoadSequence', context), 2);
console.log('case list search input events passed');
