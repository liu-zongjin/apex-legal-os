const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync(process.argv[2] || 'frontend/case-manager.js', 'utf8');
const spans = [
  ['function caseManagerApiTimeout(', '\nasync function parseApiResponse('],
  ['async function openDetail(', '\nfunction openCaseDetailDrawer('],
  ['function openNewCaseDetail(', '\nfunction resetCaseResearchWorkspace('],
  ['async function editCaseSection(', '\nfunction readInlineParties('],
  ['function caseNumberDisplayValues(', '\nfunction caseNumbersSectionHtml('],
  ['async function saveCaseSection(', '\n// 所有案件详情视图'],
  ['function closeEditor(', '\nfunction clearContractWorkspaceChrome('],
  ['async function saveEditor(', '\nasync function deleteItem('],
  ['let contactOrgTimer', '\nasync function syncContactToICloud('],
  ['function offlineEvents(', '\nfunction offlineApi('],
  ['function calendarGridStart(', '\nfunction renderCalendar('],
  ['let judicialListLoadSequence', '\nfunction setJudicialFilter('],
  ['function isEventOverdue(', '\nfunction setHideOverdue('],
];
const code = spans.map(([start, end]) => {
  const a = source.indexOf(start), b = source.indexOf(end, a);
  assert(a >= 0 && b > a, `Missing function span: ${start}`);
  return source.slice(a, b);
}).join('\n');
const preservationStart = source.indexOf('async function savePreservationEditor(');
assert(preservationStart >= 0);
const preservationSave = source.slice(preservationStart, source.indexOf('\n}\n', preservationStart) + 2);
function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return {promise, resolve, reject};
}
function setup(tab = 'todos') {
  const requests = [], opened = [], messages = [], menuClosures = [], nodes = new Map();
  const noop = () => {};
  const state = {editing: {tab, item: {id: 1, title: '匿名案件'}, mode: 'detail'}, items: {cases: []}};
  const context = vm.createContext({
    state, console, URL, URLSearchParams, location: {origin: 'http://localhost'}, activeTab: tab, tabMeta: {todos: {endpoint: '/api/case-manager/todos'}},
    api: (url, options) => { const call = {url, options, ...deferred()}; requests.push(call); return call.promise; },
    $: id => {
      if (!nodes.has(id)) nodes.set(id, {innerHTML: '', classList: {add: noop, remove: noop, toggle: noop}});
      return nodes.get(id);
    },
    clearContractWorkspaceChrome: noop, setSeriesChildDetailOverlay: noop,
    hideCaseFolderMenu: (restoreFocus, immediate) => menuClosures.push({restoreFocus, immediate}),
    offlineCaseById: () => null, isOfflineReadonly: () => false,
    openCaseDetailDrawer: item => opened.push(item),
    ApexCasePicker: {closeAll: noop}, closeSeriesSide: noop, closeOptionManager: noop,
    resetCaseResearchWorkspace: noop, renderCaseResearchFloatHost: noop,
    forgetOpenCaseDetail: noop, rememberOpenCaseDetail: noop, renderOpenCaseDetail: noop,
    notifyCaseManagerContext: noop, currentCaseManagerPageLabel: () => '案件管理',
    dateOnly: value => String(value || '').slice(0, 10),
    fmt: value => String(value || ''), esc: value => String(value || ''),
    parseDateLoose: value => value ? new Date(value.length === 10 ? `${value}T00:00:00` : value) : null,
    formatDateInput: value => `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`,
    messageSourceBadge: () => '',
    toast: text => messages.push(text),
    collectForm: () => ({todo_title: '匿名待办', remind_at: '2026-11-20T09:00'}),
    caseHomeTrack: () => {}, refreshAll: async () => {}, refreshSeriesOverview: async () => {}, requireOnlineAction: () => true,
    updatedCaseFromSection: () => ({...state.editing.item, memo: '修改内容'}),
    caseSavePayload: item => item, caseDetailSaveUrl: id => `/api/case-manager/cases/${id}`,
    readMasterClients: () => [{id: 1, name: '匿名客户'}],
    loadCaseAutomationPanel: noop, hasCaseClient: () => true,
    prepareCaseSection: async () => {}, bindIntakeFolder: async () => {},
    scheduleCaseOfflineSnapshot: noop,
  });
  vm.runInContext(`let caseDetailLoadSequence = 0;\n${code}\n${preservationSave}`, context);
  return {context, state, requests, opened, messages, menuClosures};
}

const tests = {
  async 'arrival coalesces notices and waits for selections and in-flight edits'() {
    const {context, state, requests} = setup('judicialMessages');
    const jm = state.judicialMessages = {page: 1, pageSize: 50, selectedIds: [3], q:'模拟'};
    const timers = [], renders = [];
    Object.assign(context, {
      JM_API:'/sms', document:{hidden:false, querySelector:()=>null}, window:{}, $:()=>null,
      setTimeout:fn=>timers.push(fn), renderJudicialMessages:keep=>renders.push(keep),
    });
    state.editing = null;
    context.scheduleJudicialArrival();
    context.scheduleJudicialArrival();
    assert.equal(timers.length,1);
    timers.shift()();
    assert.equal(requests.length,0);
    jm.selectedIds = [];
    timers.shift()();
    assert.equal(new URL(requests[1].url,'http://localhost').searchParams.get('q'),'模拟');
    state.editing = {mode:'import'};
    requests[0].resolve({new_count:1});
    requests[1].resolve({items:[{id:4}],total:1});
    await new Promise(resolve=>setImmediate(resolve));
    assert.deepEqual(renders,[]);
    state.editing = null;
    timers.shift()();
    requests[2].resolve({new_count:2});
    requests[3].resolve({items:[{id:5},{id:4}],total:2});
    await new Promise(resolve=>setImmediate(resolve));
    assert.deepEqual(renders,[true]);
    assert.equal(jm.items[0].id,5);
  },
  async 'the latest SMS filter wins over slower results and errors'() {
    const {context, state, requests, messages} = setup('judicialMessages');
    const jm = state.judicialMessages = {page: 1, pageSize: 50, status: 'pending'};
    const renders = [];
    context.JM_API = '/api/case-manager/judicial-messages';
    context.$ = () => null;
    context.renderJudicialMessages = () => renders.push(jm.items[0].id);
    const slow = context.loadJudicialMessages();
    const failure = context.loadJudicialMessages(true);
    jm.status = 'suggested';
    const current = context.loadJudicialMessages();
    assert.match(requests[5].url, /status=suggested/);
    requests[4].resolve({new_count: 1});
    requests[5].resolve({items: [{id: 3}], total: 1});
    await current;
    requests[0].resolve({new_count: 8});
    requests[1].resolve({items: [{id: 1}], total: 8});
    requests[2].resolve({});
    requests[3].reject(new Error('stale request'));
    await Promise.all([slow, failure]);
    assert.deepEqual(renders, [3]);
    assert.equal(jm.statusData.new_count, 1);
    assert.equal(jm.total, 1);
    assert.deepEqual(messages, []);

    jm.status = 'confirmed';
    const retry = context.loadJudicialMessages();
    requests[6].resolve({});
    requests[7].reject(new Error('network unavailable'));
    await retry;
    assert.equal(jm.status, 'suggested');
    assert.equal(jm.items[0].id, 3);
    assert.deepEqual(messages, ['network unavailable']);
  },
  'a stale detail never clears previously checked case numbers'() {
    const fx = setup('cases');
    const first = {number_type: '一审', case_no: '（2026）示例民初1号', court: '匿名法院'};
    const second = {number_type: '再审审查', case_no: '（2026）示例民申2号', court: '匿名上级法院'};
    const legacy = [first, second].map(row => fx.context.caseNumberDisplayValues(row).join('||'));
    let writes = 0;
    fx.context.localStorage = {
      getItem: () => JSON.stringify(legacy),
      setItem: () => { writes++; },
    };
    const rows = [second, first];
    assert.deepEqual([...fx.context.caseNumberDisplayRows({id: 1}, [first])], [first]);
    assert.deepEqual([...fx.context.caseNumberDisplayRows({id: 1}, rows)], rows);
    assert.equal(writes, 0);

    const display = [fx.context.caseNumberDisplayValues(second)];
    fx.context.localStorage.getItem = () => { throw new Error('存储不可用'); };
    assert.deepEqual([...fx.context.caseNumberDisplayRows({id: 1, case_number_display_selection: display}, rows)], [second]);
    assert.equal(fx.context.caseNumberDisplayRows({id: 1, case_number_display_selection: []}, rows).size, 0);
  },
  async 'paired phone opens the requested saved case without a network or after a disconnect'() {
    const fx = setup('cases');
    let offline = true;
    fx.context.StellaOfflineView = {openOfflineCase(id) {
      if (offline) fx.opened.push(id);
      return offline;
    }};
    await fx.context.openDetail('cases', 7);
    assert.equal(fx.requests.length, 0);
    offline = false;
    const waiting = fx.context.openDetail('cases', 8);
    offline = true;
    fx.requests[0].reject({kind: 'offline'});
    await waiting;
    assert.deepEqual(fx.opened, [7, 8]);
    offline = false;
    const forbidden = fx.context.openDetail('cases', 9);
    offline = true;
    fx.requests[1].reject({kind: 'server', status: 403});
    await assert.rejects(forbidden, {status: 403});
    assert.deepEqual(fx.opened, [7, 8]);
  },
  async 'only the latest requested case can open'() {
    const fx = setup('cases');
    const first = fx.context.openDetail('cases', 1);
    const second = fx.context.openDetail('cases', 2);
    fx.requests[1].resolve({id: 2}); await second;
    fx.requests[0].resolve({id: 1}); await first;
    assert.deepEqual(fx.opened.map(x => x.id), [2]);
    assert.equal(fx.menuClosures.length, 2);
    assert(fx.menuClosures.every(close => close.immediate && !close.restoreFocus));
  },
  async 'closing or creating cancels an older detail response'() {
    for (const action of ['closeEditor', 'openNewCaseDetail']) {
      const fx = setup('cases');
      const pending = fx.context.openDetail('cases', 1);
      fx.menuClosures.length = 0;
      fx.context[action]();
      if (action === 'closeEditor') assert.deepEqual(fx.menuClosures, [{restoreFocus: false, immediate: true}]);
      const editor = fx.state.editing;
      fx.requests[0].resolve({id: 1}); await pending;
      assert.deepEqual(fx.opened, []);
      assert.equal(fx.state.editing, editor);
    }
  },
  async 'reminder save submits once while pending'() {
    const fx = setup();
    const first = fx.context.saveEditor();
    const second = fx.context.saveEditor();
    assert.equal(fx.requests.length, 1);
    fx.requests[0].resolve({id: 1}); await Promise.all([first, second]);
  },
  async 'reminder completion leaves a newer editor open'() {
    const fx = setup();
    const pending = fx.context.saveEditor();
    const newer = fx.state.editing = {tab: 'todos', item: {id: 2, title: '另一事项'}};
    fx.requests[0].resolve({id: 1}); await pending;
    assert.equal(fx.state.editing, newer);
  },
  async 'failed saves retain input and allow retry'() {
    const fx = setup();
    const editor = fx.state.editing;
    const first = fx.context.saveEditor();
    fx.requests[0].reject(new Error('模拟保存失败')); await first;
    assert.equal(fx.state.editing, editor);
    assert.equal(Boolean(editor.saving), false);
    assert(fx.messages.includes('模拟保存失败'));
    const retry = fx.context.saveEditor();
    assert.equal(fx.requests.length, 2);
    fx.requests[1].resolve({id: 1}); await retry;
  },
  async 'multiple preservation groups submit once and keep the editor on failure'() {
    const fx = setup('preservations');
    const editor = fx.state.editing;
    editor.item = null;
    editor.renewalMaterials = { selected: {}, original: {} };
    fx.context.tabMeta.preservations = { endpoint: '/api/case-manager/preservations' };
    fx.context.collectForm = () => ({ case_id: 1, title: '匿名案件' });
    fx.context.collectPreservationGroups = () => [
      { asset_content: '匿名资产甲' }, { asset_content: '匿名资产乙' },
    ];
    assert.equal(fx.context.caseManagerApiTimeout('POST', false, '/api/case-manager/preservations/batch'), 0);
    const failed = fx.context.saveEditor();
    assert.equal(fx.requests.length, 1);
    assert.equal(fx.requests[0].url, '/api/case-manager/preservations/batch');
    const payload = JSON.parse(fx.requests[0].options.body);
    assert.equal(payload.items.length, 2);
    fx.requests[0].reject(new Error('第2组：模拟错误'));
    await failed;
    assert.equal(fx.state.editing, editor);
    assert(fx.messages.includes('第2组：模拟错误'));

    const retry = fx.context.saveEditor();
    assert.equal(fx.requests.length, 2);
    assert.deepEqual(JSON.parse(fx.requests[1].options.body), payload);
    fx.requests[1].resolve({ ids: [3, 3] });
    await retry;
    assert(fx.messages.includes('已保存 1 组财产保全信息，相同记录已合并'));
  },
  async 'case section submits once and preserves a newer case'() {
    const fx = setup('cases');
    const pending = fx.context.saveCaseSection('contacts');
    const duplicate = fx.context.saveCaseSection('contacts');
    assert.equal(fx.requests.length, 1);
    const newer = fx.state.editing = {tab: 'cases', item: {id: 2, title: '另一案件'}};
    fx.requests[0].resolve({id: 1, title: '已保存案件'}); await Promise.all([pending, duplicate]);
    assert.equal(fx.state.editing, newer);
    assert.equal(newer.item.id, 2);
  },
  async 'client save finishes for the original case without changing a new editor'() {
    const fx = setup('cases');
    const pending = fx.context.saveCaseSection('clients');
    const newer = fx.state.editing = {tab: 'cases', item: {id: 2, title: '另一案件'}};
    fx.context.api = async (url, options) => { fx.requests.push({url, options}); return {id: 1}; };
    fx.requests[0].resolve({id: 1, name: '匿名客户'}); await pending;
    assert.equal(fx.requests.length, 2);
    assert.equal(fx.requests[1].url, '/api/case-manager/cases/1');
    assert.equal(fx.state.editing, newer);
    assert.equal(newer.item.id, 2);
  },
  async 'a new case retains its chosen folder after switching editors'() {
    const fx = setup('cases'), bindings = [];
    fx.state.editing = {tab: 'cases', item: {title: '匿名新案件'}, isNew: true, intake: {folderPath: '/anonymous/original'}};
    fx.context.bindIntakeFolder = async (id, path) => bindings.push({id, path});
    const pending = fx.context.saveCaseSection('basic');
    const newer = fx.state.editing = {tab: 'cases', item: {id: 2}, intake: {folderPath: '/anonymous/other'}};
    fx.requests[0].resolve({id: 3}); await pending;
    assert.deepEqual(bindings, [{id: 3, path: '/anonymous/original'}]);
    assert.equal(fx.state.editing, newer);
  },
  async 'delayed section loading cannot change a new case or canceled section'() {
    for (const action of ['replace', 'cancel']) {
      const fx = setup('cases'), preparation = deferred();
      fx.context.prepareCaseSection = () => preparation.promise;
      const pending = fx.context.editCaseSection('contacts');
      if (action === 'replace') fx.state.editing = {tab: 'cases', item: {id: 2}};
      else fx.context.cancelCaseSectionEdit();
      const editor = fx.state.editing;
      preparation.resolve(); await pending;
      assert(!editor.inlineSection);
    }
  },
  async 'organization lookup ignores a delayed response after changing case'() {
    const fx = setup('cases'), rendered = [];
    const box = {};
    const input = caseId => ({
      value: '同名单位', isConnected: true,
      closest: selector => selector === '[data-contact-case-id]'
        ? {dataset: {contactCaseId: caseId}}
        : {querySelector: () => box},
    });
    const oldInput = input(10), newInput = input(11);
    let timer;
    Object.assign(fx.context, {
      document: {activeElement: oldInput},
      hideLookupResults: () => {},
      setTimeout: callback => { timer = callback; },
      clearTimeout: () => { timer = null; },
      renderSimpleLookup: (_box, items, field) => rendered.push({items, field}),
    });

    fx.context.lookupContactOrganizations(oldInput);
    const first = timer();
    fx.context.document.activeElement = newInput;
    fx.context.lookupContactOrganizations(newInput);
    const second = timer();
    assert.match(fx.requests[0].url, /case_id=10$/);
    assert.match(fx.requests[1].url, /case_id=11$/);
    fx.requests[1].resolve({items: ['案十一的单位']});
    await second;
    fx.requests[0].resolve({items: ['旧案件的单位']});
    await first;
    assert.deepEqual(rendered, [{items: ['案十一的单位'], field: newInput}]);

    fx.context.lookupContactOrganizations(newInput);
    await timer();
    assert.equal(fx.requests.length, 2);
    assert.equal(rendered.length, 2);
  },
  'pending judgment service shows a calendar reminder without deadline urgency'() {
    const {context, state} = setup('caseCalendar');
    state.caseCalendarDate = new Date(2026, 1, 1);
    const pending = {id: 1, item_type: 'appeal', label: '待核送达日', reminder_status: '待核送达日',
      due_at: '2026-02-02', days_left: null, series_id: 1, series_title: '匿名系列案件'};
    const confirmed = {...pending, id: 2, label: '上诉/异议', reminder_status: '', days_left: 2};
    state.caseCalendarEvents = context.groupSeriesCalendarEvents([pending, confirmed]);
    assert.equal(state.caseCalendarEvents.length, 2);
    assert.match(context.eventPill(pending), /待核送达日/);
    assert.doesNotMatch(context.eventPill(pending), /class="[^"]*urgent/);
    const pendingMobile = context.mobileCalendarListHtml().split('</button>')
      .find(html => html.includes('<span class="tag">待核送达日</span>'));
    assert(pendingMobile);
    assert.doesNotMatch(pendingMobile, /class="[^"]*due-soon/);
    assert.match(context.eventPill(confirmed), /class="[^"]*urgent/);
    assert.equal(context.isEventOverdue(pending), false);
  },
  async 'calendar queries the displayed 42 days and ignores obsolete responses'() {
    const {context, state, requests, messages} = setup('caseCalendar');
    state.caseCalendarDate = new Date(2026, 1, 1);
    state.caseCalendarTypes = {todo: true};
    context.renderCaseCalendar = () => {};
    const february = context.loadCaseCalendar();
    assert.match(requests[0].url, /start=2026-02-01&end=2026-03-14/);
    state.caseCalendarDate = new Date(2026, 2, 1);
    const march = context.loadCaseCalendar();
    requests[1].resolve({items: [{id: 2}]});
    await march;
    requests[0].resolve({items: [{id: 1}]});
    await february;
    assert.deepEqual(Array.from(state.caseCalendarEvents, event => event.id), [2]);

    const departed = context.loadCaseCalendar();
    context.activeTab = 'todos';
    requests[2].reject(new Error('过时请求失败'));
    await departed;
    assert.deepEqual(messages, []);
    assert.deepEqual(Array.from(state.caseCalendarEvents, event => event.id), [2]);
  },
  'offline calendar includes the final day and respects an empty selection'() {
    const {context, state} = setup('caseCalendar');
    state.offlineSnapshot = {events: [
      {id: 1, item_type: 'todo', due_at: '2026-02-02T18:30'},
      {id: 2, item_type: 'todo', due_at: '2026-02-03T00:00'},
    ]};
    const url = '/api/case-manager/events?start=2026-02-01&end=2026-02-02';
    assert.deepEqual(Array.from(context.offlineEvents(url).items, event => event.id), [1]);
    assert.equal(context.offlineEvents(`${url}&types=`).items.length, 0);
  },
};

(async () => {
  let failed = 0;
  for (const [name, test] of Object.entries(tests)) {
    try { await test(); console.log(`PASS ${name}`); }
    catch (error) { failed++; console.error(`FAIL ${name}: ${error.message}`); }
  }
  if (failed) process.exitCode = 1;
})().catch(error => { console.error(error); process.exitCode = 1; });
