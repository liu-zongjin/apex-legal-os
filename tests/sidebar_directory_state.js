// Behavioral regressions run in a VM with anonymous fixtures and deferred I/O.
const fs = require('fs'),
  vm = require('vm'),
  assert = require('assert');
const app = fs.readFileSync('frontend/app.js', 'utf8');
const directory = fs.readFileSync('frontend/sidebar-directory.js', 'utf8');
const store = new Map();
const grid = { innerHTML: '' };
const title = { textContent: '' };
const scopeLabel = { textContent: '' };
const scopeTrigger = { value: 'all', querySelector: () => scopeLabel, setAttribute: () => {} };
const elements = {
  'article-grid': grid,
  'page-title': title,
  'search-scope': scopeTrigger,
  'search-scope-menu': { querySelectorAll: () => [] }
};
const ctx = {
  console,
  URLSearchParams,
  URL,
  Set,
  Map,
  JSON,
  Number,
  String,
  Date,
  Array,
  Promise,
  setTimeout,
  clearTimeout,
  cancelAnimationFrame: () => {},
  localStorage: {
    getItem: (key) => store.get(key) || null,
    setItem: (key, value) => store.set(key, value)
  },
  document: { querySelectorAll: () => [], activeElement: null },
  navigator: { onLine: true },
  location: { origin: 'http://test' },
  state: { view: 'all', page: 1, pageSize: 10, fuzzy: true, q: '', sortMode: 'time' },
  $: (id) => elements[id] || null,
  requestAnimationFrame: (fn) => fn(),
  escapeHtml: String,
  readJsonStore: (key, fallback) => {
    try {
      return JSON.parse(store.get(key)) || fallback;
    } catch {
      return fallback;
    }
  },
  writeJsonStore: (key, value) => store.set(key, JSON.stringify(value)),
  generateArticleListPinScope: () => '',
  applyArticleOrder: (x) => x,
  renderPagination: () => {},
  renderNotesList: (notes) => {
    grid.innerHTML = notes.map((x) => x.title).join(',');
  },
  renderNoteSearchResults: (notes) => {
    grid.innerHTML = notes.map((x) => x.title).join(',');
  },
  refreshNavCounts: () => {},
  renderArticles: (articles) => {
    grid.innerHTML = articles.map((x) => x.title).join(',');
  },
  clearActiveSavedView: () => {},
  loadSortModePreference: () => 'time',
  renderDomains: () => {},
  renderAuthors: () => {},
  renderTagGroups: () => {},
  selectDomain: () => {},
  selectAuthor: () => {},
  selectSubcategory: () => {},
  selectCustomTag: () => {},
  selectCustomCategory: () => {},
  selectPendingDomains: () => {},
  switchView: () => {},
  createDomainCategoryFromModal: () => {},
  reviewDomainSuggestion: () => {},
  restartDomainDiscovery: () => {},
  applyDomainReclassification: () => {},
  openDomainClassificationModal: () => {},
  closeDomainClassificationModal: () => {},
  openTagListEditorModal: () => {},
  renderDomainChildOrder: () => {},
  _domainsEditorCache: [],
  _authorsEditorCache: [],
  _tagCategoriesCache: [],
  _domainPendingCount: 0,
  domainDirectoryRequestVersion: 0,
  authorsDirectoryRequestVersion: 0,
  tagGroupsDirectoryRequestVersion: 0,
  DOMAINS_OFFLINE_CACHE_KEY: 'domains',
  AUTHORS_OFFLINE_CACHE_KEY: 'authors',
  TAG_CATEGORIES_OFFLINE_CACHE_KEY: 'cats',
  writeNavDirectoryCache: (key, value) => store.set(key, JSON.stringify(value)),
  _readFacetOrder: (key) => JSON.parse(store.get(key) || '[]'),
  _sortedFacetItems: (items) => items || [],
  showToast: () => {},
  articleSearchText: (article) => article.title || '',
  articleOfflineSnapshot: null,
  closeSavedViewsDropdown: () => {},
  readSavedViewsStore: () => ctx.savedViews,
  applyArticleDensity: () => {},
  renderSortModeToggle: () => {},
  renderSavedViews: () => {}
};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(
  app.match(/^const SEARCH_SCOPE_LABELS = .*$/m)[0] + '\n' +
    app.slice(app.indexOf('function renderSearchScopeControl('), app.indexOf('\nfunction initSearchScopeMenu(')),
  ctx
);
vm.runInContext(
  app.slice(app.indexOf('function readJsonStore('), app.indexOf('function readSavedViewsStore(')),
  ctx
);
vm.runInContext(
  app.slice(
    app.indexOf('let articleListRequestVersion ='),
    app.indexOf('\nfunction renderArticles')
  ),
  ctx
);
vm.runInContext(
  app.slice(
    app.indexOf('function articleMatchesOffline('),
    app.indexOf('\nfunction offlineContentSnippets')
  ),
  ctx
);
vm.runInContext(
  app.slice(
    app.indexOf('function getCurrentViewPayload('),
    app.indexOf('\nfunction deleteSavedView')
  ),
  ctx
);
vm.runInContext(
  app.slice(app.indexOf('function loadNotesList('), app.indexOf('function renderNotesList(')),
  ctx
);
vm.runInContext(
  app.slice(
    app.indexOf('function offlineArticleList('),
    app.indexOf('function offlineArticleDetail(')
  ),
  ctx
);
vm.runInContext(directory, ctx);
vm.runInContext(
  'renderDomainChildOrder=()=>{};renderDirectoryManagerExtra=()=>{};refreshKnowledgeDirectory=()=>{};renderDomains=()=>{};',
  ctx
);
vm.runInContext("directoryState.hoverOpen.add('domain:1')", ctx);
assert(vm.runInContext("directoryPathOpen('domain:1')", ctx));
vm.runInContext("toggleDirectoryPath('domain:1')", ctx);
assert(!vm.runInContext("directoryPathOpen('domain:1')", ctx));
const tick = () => new Promise((resolve) => setImmediate(resolve));
(async () => {
  const requests = [];
  ctx.apiFetch = (url) => new Promise((resolve, reject) => requests.push({ url, resolve, reject }));
  ctx.state.domain = '旧领域';
  ctx.loadArticles();
  ctx.state.domain = '新领域';
  ctx.loadArticles();
  requests[1].resolve({ articles: [{ title: '新结果' }], total: 1, page: 1, page_size: 10 });
  await tick();
  requests[0].resolve({ articles: [{ title: '旧结果' }], total: 9, page: 1, page_size: 10 });
  await tick();
  assert.equal(grid.innerHTML, '新结果');
  assert.equal(ctx.state.total, 1);
  assert(requests[0].url.includes(encodeURIComponent('旧领域')));
  ctx.loadArticles();
  ctx.loadArticles();
  requests[3].resolve({ articles: [{ title: '仍是新结果' }], total: 1, page: 1, page_size: 10 });
  await tick();
  requests[2].reject(new Error('旧请求失败'));
  await tick();
  assert.equal(grid.innerHTML, '仍是新结果');
  ctx.state.view = 'notes';
  ctx.state.q = '';
  ctx.loadArticles();
  ctx.state.view = 'all';
  ctx.loadArticles();
  requests[5].resolve({ articles: [{ title: '文章结果' }], total: 1, page: 1, page_size: 10 });
  await tick();
  requests[4].resolve({ notes: [{ title: '旧笔记' }] });
  await tick();
  assert.equal(grid.innerHTML, '文章结果');

  ctx.state.view = 'notes';
  ctx.state.q = '旧查询';
  ctx.loadArticles();
  ctx.state.q = '新查询';
  ctx.loadArticles();
  const [oldSearch, newSearch] = requests.slice(-2);
  assert.equal(oldSearch.url, `/api/notes/search?q=${encodeURIComponent('旧查询')}`);
  newSearch.resolve({ notes: [{ title: '新笔记' }] });
  await tick();
  oldSearch.resolve({ notes: [{ title: '过期笔记' }] });
  await tick();
  assert.equal(grid.innerHTML, '新笔记');
  ctx.state.view = 'all';
  ctx.state.q = '';

  ctx._domainsEditorCache = [
    {
      id: 1,
      domain: '行政法',
      children: [
        { id: 10, name: '行政处罚' },
        { id: 11, name: '行政诉讼' }
      ]
    }
  ];
  ctx.state.domain = '行政法';
  ctx.state.subcategoryId = 10;
  assert.equal(ctx.getCurrentViewPayload().subcategoryId, 10);
  ctx.savedViews = [{ id: 'saved', domain: '行政法', subcategoryId: 11, searchScope: 'notes' }];
  ctx.restoreSavedView('saved');
  assert.equal(ctx.state.subcategoryId, 11);
  assert.equal(scopeTrigger.value, 'notes');
  assert.equal(scopeLabel.textContent, '笔记');
  ctx.savedViews = [{ id: 'law', view: 'laws', lawBranch: '民法商法' }];
  ctx.restoreSavedView('law');
  assert.equal(ctx.getCurrentViewPayload().lawBranch, '民法商法');
  assert.equal(ctx.state.domain, null);
  assert(ctx.looksLikeLawQuery('《公司法解释（二）》'));
  assert(ctx.looksLikeLawQuery('民法典第七条'));
  assert(!ctx.looksLikeLawQuery('整理合同的方法'));
  ctx.savedViews = [{ id: 'legacy', domain: '行政法' }];
  ctx.restoreSavedView('legacy');
  assert.equal(ctx.state.lawBranch, null);
  assert.equal(ctx.state.subcategoryId, null);
  ctx.savedViews = [{ id: 'deleted', domain: '行政法', subcategoryId: 99 }];
  ctx.restoreSavedView('deleted');
  assert.equal(ctx.state.domain, '行政法');
  assert.equal(ctx.state.subcategoryId, null);
  ctx.articleOfflineSnapshot = { version: 2, articles: [] };
  assert.throws(() => ctx.offlineArticleList('/api/articles?subcategory_id=10'), /暂不可离线/);
  ctx.articleOfflineSnapshot = { version: 3, articles: [{ id: 1 }] };
  assert.throws(() => ctx.offlineArticleList('/api/articles?subcategory_id=10'), /暂不可离线/);
  assert.throws(() => ctx.offlineArticleList('/api/articles?law_branch=all'), /没有法规分类/);
  const law = { title: '文件', law_branch: '民法商法', law_official_title: '中华人民共和国公司法' };
  assert(ctx.articleMatchesOffline(law, new URLSearchParams({ law_branch: 'all', q: '公司法' })));
  assert(!ctx.articleMatchesOffline(law, new URLSearchParams({ law_branch: '经济法' })));
  assert(!ctx.articleMatchesOffline({title: '公司法解读'}, new URLSearchParams({ law_branch: 'all' })));
  ctx.articleOfflineSnapshot = null;
  const params = new URLSearchParams({ domain: '行政法', subcategory_id: '10' });
  assert(!ctx.articleMatchesOffline({ domains: ['行政法'], subcategory_ids: [11] }, params));
  assert(ctx.articleMatchesOffline({ domains: ['行政法'], subcategory_ids: [10] }, params));
  assert(
    !ctx.articleMatchesOffline(
      { classification_status: 'classified' },
      new URLSearchParams({ classification_status: 'needs_review' })
    )
  );
  vm.runInContext(app.slice(app.indexOf('function renderArticleDomainTags('), app.indexOf('async function renderArticleDetailInTab(')), ctx);
  const escape = ctx.escapeHtml;
  ctx.escapeHtml = value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
  const labeled = {domains: ['建设工程'], subcategory_ids: [7, 9], subcategories: [
    {id: 7, domain: '建设工程', name: '工程价款'},
    {id: 7, domain: '建设工程', name: '重复'},
    {id: 8, domain: '建设工程', name: '已排除'},
    {id: 9, domain: '合同法', name: '<测试>'}
  ]};
  const tags = ctx.renderArticleDomainTags(labeled, true);
  assert(tags.includes('建设工程 · 工程价款'));
  assert(tags.includes('合同法 · &lt;测试&gt;'));
  assert(!tags.includes('重复') && !tags.includes('已排除'));
  assert(ctx.renderArticleDomainTags(labeled).includes('class="domain-tag article-subcategory-tag article-list-tag"'));
  const catalog = ctx._domainsEditorCache;
  ctx._domainsEditorCache = [{domain: '建设工程', children: [{id: 7, name: '工程价款'}]}];
  assert(ctx.renderArticleDomainTags({domains: ['建设工程'], subcategory_ids: [7, 999]}, true).includes('建设工程 · 工程价款'));
  assert(!ctx.renderArticleDomainTags({subcategory_ids: [999]}).includes('article-subcategory-tag'));
  const tagClasses = new Set();
  const disclosureButton = {hidden: true, textContent: '展开标签', setAttribute(key, value) { this[key] = value; }};
  const tagItems = {scrollWidth: 300, scrollHeight: 78};
  const tagRow = {clientWidth: 300, dataset: {}, style: {setProperty() {}}, classList: {
    contains: value => tagClasses.has(value),
    toggle(value, force) { if (force !== undefined) { if (force) tagClasses.add(value); else tagClasses.delete(value); return force; } if (tagClasses.has(value)) { tagClasses.delete(value); return false; } tagClasses.add(value); return true; }
  }, querySelector: selector => selector === '.article-tag-items' ? tagItems : disclosureButton};
  disclosureButton.closest = () => tagRow;
  ctx.updateArticleTagOverflow(tagRow);
  assert.equal(disclosureButton.hidden, false, 'Overflow offers disclosure');
  let canceled = 0;
  const disclosureEvent = {preventDefault() { canceled++; }, stopPropagation() { canceled++; }};
  ctx.toggleArticleTags(disclosureEvent, disclosureButton);
  assert.equal(disclosureButton['aria-expanded'], 'true');
  assert.equal(disclosureButton.textContent, '收起标签');
  tagItems.scrollHeight = 78; // Expanded labels remain available to collapse.
  ctx.updateArticleTagOverflow(tagRow);
  assert.equal(disclosureButton.hidden, false);
  ctx.toggleArticleTags(disclosureEvent, disclosureButton);
  assert.equal(disclosureButton['aria-expanded'], 'false');
  tagItems.scrollHeight = 26;
  ctx.updateArticleTagOverflow(tagRow);
  assert.equal(disclosureButton.hidden, true, 'Wide rows need no disclosure');
  assert.equal(canceled, 4, 'Disclosure cannot trigger the card click');

  ctx._domainsEditorCache = catalog;
  ctx.escapeHtml = escape;
  // Drops insert before/after the target after accounting for source removal.
  assert.equal(ctx.directoryDropIndex(0, 3, false), 2);
  assert.equal(ctx.directoryDropIndex(0, 3, true), 3);
  assert.equal(ctx.directoryDropIndex(3, 0, false), 0);
  assert.equal(ctx.directoryDropIndex(3, 0, true), 1);
  assert.equal(ctx.directoryDropIndex(1, 1, false), 1);
  assert.equal(ctx.directoryDropIndex(1, 1, true), 1);
  // Anonymous fixtures exercise the rendered handle and the actual drop callback.
  const makeElement = () => ({
    children: [], dataset: {}, attributes: {}, disabled: false, offsetHeight: 40,
    classList: { add() {}, remove() {}, toggle() {} },
    addEventListener() {},
    replaceChildren(...nodes) { this.children = nodes; },
    append(node) { this.children.push(node); },
    setAttribute(key, value) { this.attributes[key] = value; },
    getBoundingClientRect: () => ({top: 100}), closest: () => null,
    contains: () => false, focus() {}, setPointerCapture() {}, releasePointerCapture() {}, hasPointerCapture: () => false
  });
  ctx.document.createElement = makeElement;
  const lawHeading = makeElement(), lawList = makeElement();
  elements['nav-sec-laws'] = { ...makeElement(), querySelector: () => lawHeading };
  elements['law-list'] = lawList;
  elements['law-directory-count'] = makeElement();
  ctx.state.view = 'laws';
  ctx.state.lawBranch = 'all';
  ctx.renderLawDirectory();
  assert.equal(lawList.children[0].textContent, '暂无已收录法规');
  vm.runInContext("lawDirectoryItems = [{id:1,title:'公司法',branch:'民法商法'},{id:2,title:'劳动法',branch:'社会法'}]", ctx);
  ctx.renderLawDirectory();
  assert.equal(lawHeading.attributes['aria-current'], 'true');
  assert.equal(elements['law-directory-count'].textContent, 2);
  assert.deepEqual(lawList.children.map(row => row.dataset.directoryKey), ['laws:民法商法', 'laws:社会法']);
  ctx.state.lawBranch = '社会法';
  vm.runInContext("directoryState.query = '劳动法'", ctx);
  ctx.renderLawDirectory();
  assert.equal(lawHeading.attributes['aria-current'], 'false');
  assert.deepEqual(lawList.children.map(row => row.dataset.directoryKey), ['laws:社会法']);
  vm.runInContext("directoryState.query = '法律法规'", ctx);
  ctx.renderLawDirectory();
  assert.equal(lawList.children.length, 2);
  vm.runInContext("directoryState.query = ''", ctx);
  ctx.state.view = 'all';
  ctx.state.lawBranch = null;
  ctx._tagCategoriesCache = [{id: 8, name: '测试', tags: [
    {id: 80, name: '甲'}, {id: 81, name: '乙'}, {id: 82, name: '丙'}
  ]}];
  const painted = ctx.directoryManagerRows('tag', 8);
  const calls = [];
  const realReorder = ctx.reorderDirectory;
  ctx.reorderDirectory = (...args) => calls.push(args);
  const handle = painted.children[0].children[0];
  assert.equal(handle.draggable, false);
  assert.equal(handle.attributes['aria-label'], '调整甲顺序');
  ctx.document.elementFromPoint = () => ({closest: () => painted.children[2]});
  handle.onpointerdown({button: 0, pointerId: 1, clientX: 10, clientY: 105, preventDefault() {}});
  handle.onpointermove({pointerId: 1, clientX: 20, clientY: 135});
  handle.onpointerup({pointerId: 1, clientX: 20, clientY: 135});
  assert.deepEqual(calls.pop(), ['tag', 8, 0, 2]);
  painted.children[2].children[0].onkeydown({altKey: true, key: 'Home', preventDefault() {}});
  assert.deepEqual(calls.pop(), ['tag', 8, 2, 0]);
  handle.onpointerdown({button: 0, pointerId: 2, clientX: 10, clientY: 105, preventDefault() {}});
  handle.onpointermove({pointerId: 2, clientX: 20, clientY: 135});
  ctx.clearDirectoryDrag();
  handle.onpointerup({pointerId: 2, clientX: 20, clientY: 135});
  assert.equal(calls.length, 0, 'Cancelled drags must not save');
  painted.children[2].dataset.sortParent = '99';
  handle.onpointerdown({button: 0, pointerId: 3, clientX: 10, clientY: 105, preventDefault() {}});
  handle.onpointermove({pointerId: 3, clientX: 20, clientY: 135});
  handle.onpointerup({pointerId: 3, clientX: 20, clientY: 135});
  assert.equal(calls.length, 0, 'Child drags must stay within their parent');
  // Root sorting hides all descendants only during an active gesture.
  ctx._tagCategoriesCache = [
    {id: 5, name: '一级甲', tags: [{id: 50, name: '二级甲'}]},
    {id: 6, name: '一级乙', tags: [{id: 60, name: '二级乙'}]}
  ];
  const roots = ctx.directoryManagerRows('category');
  const classes = new Set();
  roots.classList = {add: (name) => classes.add(name), remove: (name) => classes.delete(name)};
  const firstRootHandle = roots.children[0].children[0], targetRoot = roots.children[2];
  targetRoot.getBoundingClientRect = () => ({top: classes.has('directory-sorting-roots') ? 100 : 1000});
  ctx.document.elementFromPoint = () => ({closest: () => targetRoot});
  firstRootHandle.onpointerdown({button: 0, pointerId: 4, clientX: 10, clientY: 105, preventDefault() {}});
  assert(!classes.has('directory-sorting-roots'), 'Clicking alone should leave children visible');
  firstRootHandle.onpointermove({pointerId: 4, clientX: 20, clientY: 135});
  assert(classes.has('directory-sorting-roots'));
  firstRootHandle.onpointerup({pointerId: 4, clientX: 20, clientY: 135});
  assert(!classes.has('directory-sorting-roots'), 'Drop restores descendants');
  assert.deepEqual(calls.pop(), ['category', null, 0, 1], 'Drop must use collapsed geometry');
  firstRootHandle.onpointerdown({button: 0, pointerId: 5, clientX: 10, clientY: 105, preventDefault() {}});
  firstRootHandle.onpointermove({pointerId: 5, clientX: 20, clientY: 135});
  assert(classes.has('directory-sorting-roots'));
  firstRootHandle.onpointercancel();
  assert(!classes.has('directory-sorting-roots'), 'Cancel restores descendants');
  assert.equal(calls.length, 0);
  ctx.reorderDirectory = realReorder;
  ctx._tagCategoriesCache = [
    {
      id: 2,
      name: '测试库',
      tags: [
        { id: 20, name: '甲' },
        { id: 21, name: '乙' }
      ]
    }
  ];
  ctx.apiFetch = async () => {
    throw new Error('保存失败');
  };
  await ctx.reorderDirectory('tag', 2, 0, 1);
  assert.equal(ctx._tagCategoriesCache[0].tags[0].id, 20);
  ctx.applyDirectoryMutation('delete', 'child', { id: 10, name: '行政处罚' }, 1, '');
  assert.equal(ctx._domainsEditorCache[0].children.length, 1);
  assert(!JSON.parse(store.get('domains'))[0].children.some((x) => x.id === 10));
  // A subsequent offline fallback reads the new cache, so the deleted node stays gone.
  ctx.readNavDirectoryCache = (key) => JSON.parse(store.get(key) || '[]');
  vm.runInContext(
    app.slice(app.indexOf('async function loadDomains('), app.indexOf('let _domainPendingCount')),
    ctx
  );
  await ctx.loadDomains();
  assert.equal(ctx._domainsEditorCache[0].children[0].id, 11);
  vm.runInContext(
    "directoryState.expanded.add('domain');directoryState.query='命中';toggleDirectoryPath('domain');directoryState.query='';",
    ctx
  );
  assert(vm.runInContext("directoryState.expanded.has('domain')", ctx));
  const getter = ctx.localStorage.getItem;
  ctx.localStorage.getItem = () => {
    throw new Error('storage unavailable');
  };
  assert.equal(Object.keys(ctx.readJsonStore('unavailable', {})).length, 0);
  ctx.localStorage.getItem = getter;
  store.set('legal_kb_cat_collapsed', '{corrupt');
  vm.runInContext(
    app.slice(
      app.indexOf('let _catCollapsed ='),
      app.indexOf('// 当前弹窗操作上下文', app.indexOf('let _catCollapsed ='))
    ),
    ctx
  );
  assert.equal(vm.runInContext('Object.keys(_catCollapsed).length', ctx), 0);
  console.log(
    'directory regressions: reverse responses, stale errors, saved/legacy/deleted views, offline filters, sort failure, delete cache, corrupt storage passed'
  );
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
