// Exercise the real scan loop with anonymous, deliberately sparse article IDs.
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const source = fs.readFileSync('frontend/app-source/domain-and-author-directories.js', 'utf8');
const requests = [], responses = [], nodes = new Map();
const unchanged = {id: 7, has_changes: false, suggestions: [{name: '已有主题'}], needs_ai: true};
const changed = {id: 92, title: '<测试文章>', has_changes: true, add: [], remove: [],
  subcategory_add: ['新子分类'], subcategory_remove: [], needs_ai: false, review_key: 'k'};
const makeNode = () => ({focus() {}, before() {}, setAttribute() {}, style: {setProperty() {}}, querySelector: makeNode});
const get = id => {
  if (!nodes.has(id)) nodes.set(id, makeNode());
  return nodes.get(id);
};
const context = vm.createContext({
  $: get, clearTimeout, document: {createElement: makeNode, querySelectorAll: () => [{checked: false}]},
  apiFetch: async path => {requests.push(path); return {mode:'supplement', ...await responses.shift()};},
  escapeHtml: text => String(text).replaceAll('<', '&lt;').replaceAll('>', '&gt;')
});
vm.runInContext(source, context);
const html = () => get('domain-reclass-preview').innerHTML;
(async () => {
  responses.push({items:[unchanged], next_after_id:7, has_more:true},
    {items:[changed], next_after_id:92, has_more:true}, {items:[unchanged], next_after_id:114, has_more:false});
  await context.previewDomainReclassification();
  assert(requests[1].includes('after_id=7'));
  assert(get('domain-reclass-apply').disabled);
  assert(!html().includes('已有主题'));
  assert(html().includes('新增子分类') && html().includes('新子分类'));
  assert(!html().includes('移除子分类') && !html().includes('AI 可能进一步调整'));
  assert(requests.every(url => url.includes('mode=supplement')));
  assert(html().includes('&lt;测试文章&gt;'));
  await context.continueDomainReclassification();
  assert(requests[2].includes('after_id=92'));
  assert(html().includes('检查 3 篇') && html().includes('跳过 1 篇'));
  assert(get('domain-reclass-actions').hidden);

  // An old server would ignore a selection and apply the entire batch.
  for (const batch of [{items:[unchanged]}, {items:[changed], has_more:false, mode:undefined},
    {items:[{...changed, subcategory_remove:['旧子分类']}], has_more:false},
    {items:[{...changed, review_key:undefined}], has_more:false}]) {
    responses.push(batch);
    await context.previewDomainReclassification();
    assert(html().includes('更新本地服务'));
    assert(get('domain-reclass-actions').hidden);
  }

  let release;
  responses.push(new Promise(resolve => { release = resolve; }));
  const late = context.previewDomainReclassification();
  context.suspendDomainReview();
  responses.push({items:[unchanged], has_more:false});
  await context.previewDomainReclassification();
  release({items:[changed], has_more:true, next_after_id:92});
  await late;
  assert(html().includes('无需更新'));
  assert(get('domain-reclass-actions').hidden);
  assert(requests.every(url => url.startsWith('/api/domains/reclassify/preview?')));
  console.log('Reclassification scan, escaping, skip, old service and stale responses passed');
})().catch(error => {console.error(error); process.exitCode = 1;});
