// Run the actual navigation code against anonymous data and deferred requests.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');

function fixture() {
  const store = new Map();
  const requests = [];
  const messages = [];
  const articles = [];
  const title = {};
  const noop = () => {};
  const ctx = vm.createContext({
    window: {addEventListener: noop}, document: {addEventListener: noop},
    clearTimeout, URLSearchParams, state: {}, articleListRequestVersion: 0, _domainsEditorCache: null,
    $: id => id === 'page-title' ? title : null,
    localStorage: {getItem: key => store.get(key), setItem: (key, value) => store.set(key, value)},
    apiFetch: url => url === '/api/domains/pending-count' ? Promise.resolve({count: 0})
      : new Promise((resolve, reject) => requests.push({url, resolve, reject})),
    showToast: text => messages.push(text), renderSearchScopeControl: noop,
    applyArticleDensity: noop, renderSortModeToggle: noop, openMyNotesTab: noop,
    loadArticles() {
      ctx.articleListRequestVersion++;
      articles.push([ctx.state.domain, ctx.state.subcategoryId]);
    }
  });
  for (const name of ['offline-data-and-pending-links', 'domain-and-author-directories', 'saved-views-and-bulk-actions']) {
    const filename = 'frontend/app-source/' + name + '.js';
    vm.runInContext(fs.readFileSync(filename, 'utf8'), ctx, {filename});
  }
  Object.assign(ctx, {
    renderDomains: noop, renderSavedViews: noop, closeSavedViewsDropdown: noop,
    renderDomainChildOrder: noop, domainManagerVisible: () => false,
    readSavedViewsStore: () => [
      {id: 'old', domain: '甲', subcategoryId: 10},
      {id: 'other', domain: '丙'}, {id: 'notes', view: 'notes'}
    ]
  });
  return {ctx, requests, messages, articles};
}

const catalog = [{domain: '乙', children: [{id: 20, merged_ids: [10]}]}];

test('a saved child waits for the startup directory and follows its merged ID', async () => {
  const {ctx, requests, articles} = fixture();
  const startup = ctx.loadDomains();
  ctx.restoreSavedView('old');
  assert.equal(requests.length, 1);
  assert.deepEqual(articles, []);
  requests[0].resolve(catalog);
  await startup;
  assert.deepEqual(articles, [['乙', 20]]);
});

test('a later view, notes or a search cancels deferred restoration', async () => {
  for (const next of ['other', 'notes', 'search']) {
    const {ctx, requests, articles} = fixture();
    const startup = ctx.loadDomains();
    ctx.restoreSavedView('old');
    if (next === 'search') ctx.articleListRequestVersion++;
    else ctx.restoreSavedView(next);
    requests[0].resolve(catalog);
    await startup;
    assert.deepEqual(articles, next === 'other' ? [['丙', null]] : []);
  }
});

test('a missing directory allows retry without broadening the filter', async () => {
  const {ctx, requests, messages, articles} = fixture();
  const first = ctx.restoreSavedView('old');
  requests[0].reject(new Error('offline'));
  await first;
  assert.deepEqual(articles, []);
  assert.match(messages[0], /分类目录/);
  const retry = ctx.restoreSavedView('old');
  requests[1].resolve(catalog);
  await retry;
  assert.deepEqual(articles, [['乙', 20]]);
});

test('a snapshot waiting for IndexedDB cannot write an older version after a merge', async () => {
  const {ctx} = fixture();
  let open, closed = false;
  ctx.openArticleOfflineDb = () => new Promise(resolve => { open = resolve; });
  const pending = ctx.writeArticleOfflineSnapshot({articles: []});
  ctx.cacheMergedDomainNode({source_id: 11}, {id: 20, domain: '乙', count: 1});
  open({close() { closed = true; }, transaction() { assert.fail('stale write'); }});
  await pending;
  assert(closed);
});

test('after merge, failed refresh and late downloads cannot restore stale navigation or articles', async () => {
  const {ctx, requests, articles} = fixture();
  ctx._domainsEditorCache = [
    {domain: '甲', children: [{id: 11, merged_ids: [10]}]},
    {domain: '乙', children: [{id: 20, count: 1, merged_ids: [19]}]}
  ];
  ctx.state = {domain: '甲', subcategoryId: 11};
  ctx.snapshot = {version: 3, articles: [
    {id: 1, domains: ['甲'], subcategory_ids: [11, 31]},
    {id: 2, domains: ['甲', '乙'], subcategory_ids: [11, 20]},
    {id: 3, domains: ['甲'], subcategory_ids: [10]},
    {id: 4, domains: ['甲'], subcategory_ids: []}
  ]};
  vm.runInContext('articleOfflineSnapshot = snapshot', ctx);
  let saved, finishDownload;
  ctx.writeArticleOfflineSnapshot = async data => { saved = JSON.parse(JSON.stringify(data)); };
  ctx.fetchWithTimeout = () => new Promise(resolve => { finishDownload = resolve; });
  const download = ctx.syncArticleOfflineSnapshot();
  const merge = ctx.applyDomainMerge({}, {source_id: 11, target_id: 20, review_key: 'test'}, '乙');
  requests[0].resolve({id: 20, domain: '乙', name: '合并主题', count: 3, domain_count: 5});
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(requests[1].url, '/api/domains');
  requests[1].reject(new Error('offline'));
  await merge;
  finishDownload({ok: true, json: async () => ctx.snapshot});
  assert.equal(await download, false);
  assert.equal(ctx._domainsEditorCache[0].children.length, 0);
  assert.equal(ctx._domainsEditorCache[1].count, 5);
  const target = ctx._domainsEditorCache[1].children[0];
  assert.equal(target.count, 3);
  assert.deepEqual([...target.merged_ids].sort(), [10, 11, 19]);
  assert.deepEqual(articles, [['乙', 20]]);
  ctx.restoreSavedView('old');
  assert.deepEqual(articles[1], ['乙', 20]);
  assert.deepEqual(saved.articles[0].domains, ['甲', '乙']);
  assert.deepEqual(saved.articles[0].subcategory_ids, [20, 31]);
  assert.deepEqual(saved.articles[1].subcategory_ids, [20]);
  assert.deepEqual(saved.articles[1].domains, ['甲', '乙']);
  assert.deepEqual(saved.articles[3], ctx.snapshot.articles[3]);
  const filter = new URLSearchParams({domain: '乙', subcategory_id: '20'});
  assert.deepEqual(saved.articles.filter(a => ctx.articleMatchesOffline(a, filter)).map(a => a.id), [1, 2, 3]);
});
