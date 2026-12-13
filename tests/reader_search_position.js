const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('frontend/app-source/reader-position-and-search.js', 'utf8');
const start = source.indexOf('function restoreArticleReadPositionInTab(');
const end = source.indexOf('\nfunction updateArticleBackToTopVisibility(', start);
assert(start >= 0 && end > start);
let frame;
const search = {value: ''};
const scroller = {isConnected: true, scrollTop: 0, scrollHeight: 2000, clientHeight: 400};
const context = vm.createContext({
  getSavedArticleReadPosition: () => 600,
  document: {getElementById: () => ({querySelector: () => scroller})},
  $: () => search,
  requestAnimationFrame: fn => { frame = fn; },
  setTimeout: () => {},
});
vm.runInContext(source.slice(start, end), context);
context.restoreArticleReadPositionInTab('tab', 1);
frame();
assert.equal(scroller.scrollTop, 600);
scroller.scrollTop = 0;
context.restoreArticleReadPositionInTab('tab', 1);
search.value = '关键词';
frame();
assert.equal(scroller.scrollTop, 0);
console.log('reader search preserves navigation position');
