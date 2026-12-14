// Run with node --test tests/search_scope_preference.js. No live storage or network.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { setImmediate: tick } = require('node:timers/promises');

const source = (file) => fs.readFileSync('frontend/' + file + '.js', 'utf8');
function between(text, start, end) {
  const i = text.indexOf(start), j = text.indexOf(end, i);
  assert.ok(i >= 0 && j > i, start);
  return text.slice(i, j);
}
const directory = source('sidebar-directory');
const script = new vm.Script([
  between(source('app-source/knowledge-list'), 'const SEARCH_SCOPE_KEY', 'function loadArticleDensityPreference'),
  between(source('app-source/knowledge-search-and-sidebar'), 'function onSearchScopeChanged', 'function initSmartSearchTooltip'),
  between(source('app-source/api-and-connectivity'), 'function handleServerProbeResult', 'async function probeServerConnection'),
  between(directory, 'function selectLawBranch', 'function applyDirectorySections'),
  between(directory, 'function chooseDirectoryFilter', 'selectDomain =')
].join('\n'));

const key = 'legal_kb_search_scope', dirty = key + '_dirty';
const response = (scope) => ({ ok: true, json: async () => ({ scope, success: true, updated_at: 1 }) });
function storage() {
  const values = new Map();
  return {
    getItem: k => values.get(k) ?? null,
    setItem: (k, v) => values.set(k, v),
    removeItem: k => values.delete(k)
  };
}
function launch(fetchWithTimeout, localStorage = storage(), sessionStorage = storage()) {
  const state = { view: 'all', q: '', searchScope: 'all' };
  const trigger = { querySelector: () => ({}), setAttribute() {} };
  const elements = { 'search-scope': trigger, 'search-scope-menu': { querySelectorAll: () => [] },
    'settings-search-scope-select': {}, 'page-title': {}, 'search-clear': { style: {} }, 'tab-content-area': {} };
  const ctx = vm.createContext({
    state, $: id => elements[id], fetchWithTimeout, localStorage, sessionStorage, setTimeout, clearTimeout,
    console: { warn() {} }, showToast() {}, hideSearchSuggestions() {}, refreshKnowledgeDirectory() {},
    loadSortModePreference: () => 'time', directoryState: {}, directoryPathOpen: () => true,
    clearActiveSavedView() { state.activeSavedViewId = null; }, clearDirectoryArticleSearch() { state.q = ''; },
    looksLikeLawQuery: () => true, renderLawSearchGuide() {},
    loadArticles() { state.requestScope = state.searchScope; },
    onSearchInput() { state.requestScope = trigger.value; },
    appStartupComplete: true, serverConnectionOnline: true, applyServerConnectionState: online => online
  });
  ctx.window = ctx;
  script.runInContext(ctx);
  ctx.applySearchScopePreference();
  return ctx;
}

function checkScope(ctx, scope) {
  assert.equal(ctx.state.searchScope, scope);
  assert.equal(ctx.$('search-scope').value, scope);
  assert.equal(ctx.$('settings-search-scope-select').value, scope);
}

test('a cold start restores the server default, including entry into and switching law branches', async () => {
  for (const scope of ['title', 'summary', 'content', 'tags', 'notes', 'author', 'all']) {
    const ctx = launch(async () => response(scope));
    await ctx.syncSearchScopeFromServer();
    checkScope(ctx, scope);
    ctx.state.activeSavedViewId = 'temporary';
    ctx.state.searchScope = 'all';
    ctx.renderSearchScopeSetting();
    assert.equal(ctx.$('settings-search-scope-select').value, scope);
    for (const branch of ['all', '民法商法', 'all']) {
      ctx.selectLawBranch(branch);
      checkScope(ctx, scope);
      assert.equal(ctx.state.requestScope, scope);
    }
    ctx.chooseDirectoryFilter({ view: 'all' }, '全部知识');
    checkScope(ctx, scope);
  }
});

test('a late startup read cannot replace a new selection, even after the write completes', async () => {
  const read = Promise.withResolvers(), writes = [];
  const ctx = launch((url, options) => {
    if (options.method !== 'PUT') return read.promise;
    const { scope } = JSON.parse(options.body);
    writes.push(scope);
    return response(scope);
  });
  const startup = ctx.syncSearchScopeFromServer();
  ctx.setSearchScopePreference('title');
  await tick();
  read.resolve(response('all'));
  await startup;
  assert.deepEqual(writes, ['title']);
  checkScope(ctx, 'title');
});

test('rapid toolbar changes keep the latest pending value until the server accepts it', async () => {
  const writes = [];
  const ctx = launch((url, options) => {
    const deferred = Promise.withResolvers();
    writes.push({ ...deferred, scope: JSON.parse(options.body).scope });
    return deferred.promise;
  });
  ctx.setSearchScopePreference('title');
  ctx.$('search-scope').value = 'summary';
  ctx.onSearchScopeChanged();
  ctx.renderSearchScopeSetting();
  checkScope(ctx, 'summary');
  assert.deepEqual(writes.map(x => x.scope), ['title']);
  writes[0].resolve(response('title'));
  await tick();
  assert.ok(ctx.localStorage.getItem(dirty));
  assert.equal(writes[1].scope, 'summary');
  writes[1].resolve({ ok: false, status: 503 });
  await tick();
  ctx.handleServerProbeResult(true);
  await tick();
  assert.equal(writes[2].scope, 'summary');
  writes[2].resolve(response('summary'));
  await tick();
  assert.equal(ctx.localStorage.getItem(dirty), null);
});

test('storage quota and a backend restart do not turn a pending title choice into all', async () => {
  const local = storage(), session = storage();
  local.setItem(key, 'all');
  local.setItem = () => { throw Error('quota'); };
  const ctx = launch(async () => { throw Error('offline'); }, local, session);
  ctx.setSearchScopePreference('title');
  ctx.selectLawBranch();
  checkScope(ctx, 'title');
  await tick();
  const writes = [];
  const restored = launch(async (url, options) => {
    if (options.method !== 'PUT') return response('all');
    const { scope } = JSON.parse(options.body);
    writes.push(scope);
    return response(scope);
  }, local, session);
  await restored.syncSearchScopeFromServer();
  checkScope(restored, 'title');
  assert.deepEqual(writes, ['title']);
  assert.equal(session.getItem(dirty), null);
  const offline = launch(async () => { throw Error('offline'); }, local, session);
  await offline.syncSearchScopeFromServer();
  checkScope(offline, 'title');
});

test('a successful probe retries a failed initial read and refreshes an active law query', async () => {
  let calls = 0;
  const ctx = launch(async () => ++calls === 1 ? { ok: false, status: 503 } : response('title'));
  await ctx.syncSearchScopeFromServer();
  ctx.selectLawBranch();
  ctx.state.q = '测试词';
  ctx.handleServerProbeResult(true);
  await tick();
  checkScope(ctx, 'title');
  assert.equal(ctx.state.requestScope, 'title');
  ctx.handleServerProbeResult(true);
  assert.equal(calls, 2);
});

test('an active saved view retains its own scope until the user opens the law directory', async () => {
  const ctx = launch(async () => response('author'));
  ctx.state.activeSavedViewId = 'temporary';
  ctx.state.searchScope = 'notes';
  ctx.renderSearchScopeControl('notes');
  await ctx.syncSearchScopeFromServer();
  assert.equal(ctx.$('search-scope').value, 'notes');
  assert.equal(ctx.$('settings-search-scope-select').value, 'author');
  ctx.selectLawBranch();
  checkScope(ctx, 'author');
});

test('old local-only and unsynced settings migrate to the server', async () => {
  for (const pending of [null, '1']) {
    const local = storage(), writes = [];
    local.setItem(key, 'content');
    if (pending) local.setItem(dirty, pending);
    const ctx = launch(async (url, options) => {
      if (options.method !== 'PUT') return { ok: true, json: async () => ({ scope: 'all', updated_at: null }) };
      const { scope } = JSON.parse(options.body);
      writes.push(scope);
      return response(scope);
    }, local);
    await ctx.syncSearchScopeFromServer();
    checkScope(ctx, 'content');
    assert.deepEqual(writes, ['content']);
    assert.equal(local.getItem(dirty), null);
  }
});
