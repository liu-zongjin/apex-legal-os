/* Exercise the actual offline projection and shared case/contact helpers without any live data. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const storage = new Map(), deliveries = new Map();
const page = vm.createContext({
  localStorage: { getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value) },
  caseHomeDeliverySignals: () => deliveries,
  parseDateLoose: value => value ? new Date(value) : null,
  document: {addEventListener() {}}, window: {addEventListener() {}},
});
for (const name of ['contacts', 'case-detail-fields', 'records', 'home-records']) {
  vm.runInContext(fs.readFileSync('frontend/case-manager/' + name + '.js', 'utf8'), page, {filename: name + '.js'});
}
const project = active => page.caseHomeRecords({cases: {active}});
const court = '示例区人民法院';
const one = {number_type:'一审', case_no:'（2026）例民初101号', court};
const two = {number_type:'二审', case_no:'（2026）例民终202号', court:'示例市中级人民法院'};
const keep = {case_no:'（2026）例财保303号', court};
const item = {
  title:'星环工程合同', id:1, source_status:'active', current_stage:'二审',
  parties:[
    {role:'原告', party_group:'client', name:'星环示范有限公司'},
    {role:'被告', party_group:'other', name:'示例乙'},
    {role:'第三人', party_group:'other', name:'示例丙'},
    {role:'第三人', party_group:'other', name:'示例丁'}
  ],
  case_numbers:[one,two,keep],
  court_contact: page.serializeContactGroups({
    litigation: [
      {name:'示例甲', department:'法官', phone:'020-0000 0001', organization:court},
      {name:'示例乙', department:'一审/书记员', phone:'020-0000 0002'},
      {name:'示例丙', department:'二审法官', phone:'020-0000 0003'},
      {name:'示例丁', department:'法官助理', organization:two.court, phone:'020-0000 0004'},
      {name:'不明书记员', department:'书记员', phone:'020-0000 0099'},
    ],
    enforcement: [{name:'示例戊', department:'保全书记员', phone:'020-0000 0005'}],
  }, 'court'),
};
function search(records, query) { return page.caseHomeSearch(records, query); }
function answer(records, query) {
  const {found, f} = search(records, query);
  assert.equal(found.length, 1, query);
  const [{c, inds}] = found;
  assert.equal(inds.length, 1, query);
  return page.caseHomeValue(c.numbers[inds[0]], f);
}

const original = JSON.stringify(item);
const records = project([item]);
assert.equal(records[0].numbers[0].stage, '二审');
assert.equal(JSON.stringify(item), original);
assert.equal(answer(records, '星环公司 一审 书记员电话'), '020-0000 0002');
assert.equal(answer(records, '星环 一审 经办法官的联系电话'), '020-0000 0001');
assert.equal(answer(records, '星环 二审 书记员电话'), '');
assert.equal(answer(records, '星环 二审 承办法官姓名'), '示例丙');
assert.equal(answer(records, '星环 二审 所有当事人'), '原告　星环示范有限公司\n被告　示例乙\n第三人　示例丙\n第三人　示例丁');
assert.equal(answer(records, '星环 一审 被告'), '示例乙');
assert.equal(answer(records, '星环 一审 第三人'), '示例丙、示例丁');
assert.equal(answer(records, '星环 二审 上诉人'), '');
assert.equal(answer(records, '星环保全书记员电话'), '020-0000 0005');
assert.equal(answer(records, '星环 保全 法官电话'), '');
assert.equal(answer(records, '（２０２６） 例民终 202 号 审理法院'), two.court);
assert.equal(answer(records, '02000000002 案号'), one.case_no);
assert.equal(search(records, '星环 书记员电话').found[0].inds.length, 3);
assert.equal(search(records, '星环 二审 例民初101号').found.length, 0);
assert.equal(search(records, '星环 执行法官电话').found.length, 0);
assert.equal(search(records, '示例区法院 02000000003').found.length, 0);
assert.equal(search(records, '02000000099').found.length, 0);
assert.equal(project([{...item, case_number_display_selection: [['一审', one.case_no, court]]}])[0].numbers[0].stage, '一审');
const enforcement = project([{id:8,title:'执行事项',case_numbers:[
  {case_no:'（2026）示执509号',court,handler_contact:'执行法官：示例甲 020-00002001'},
]}]);
assert.equal(answer(enforcement, '执行事项 执行法官'), '示例甲');

// 案件置顶按详情表的顺序展示，不能靠置顶推断案号或拆分同一条电话。
const shared = {name:'审判员示例甲、书记员示例乙',phone:'020-00003001',pinned:true,order:1};
const judge = {name:'示例丙法官',organization:'示例法院',phone:'020-00003002',pinned:true,order:0};
const first = {number_type:'首次执行',case_no:'（2026）例执401号',court};
const resumed = {number_type:'恢复执行',case_no:'（2026）例执恢402号',court};
const pinned = {
  id:9, title:'松屿工程', case_numbers:[first,resumed,one,two],
  court_contact:page.serializeContactGroups({litigation:[shared], enforcement:[judge]}, 'court'),
  party_contact:page.serializeContactGroups({client:[
    {name:'示例委托人',phone:'020-00003003',pinned:true,order:2},
    {name:'未置顶委托人',phone:'020-00003004'},
  ]}, 'party'),
};
const saved = JSON.stringify(pinned);
const withPins = project([pinned]);
const view = (c, i) => Array.from(page.caseHomeDisplayContacts(c, c.numbers[i]), p => p.phone);
assert.deepEqual(view(withPins[0],0),[judge.phone,shared.phone,'020-00003003']);
assert.deepEqual(view(withPins[0],1),view(withPins[0],0));
assert.equal(search(withPins, '02000003002').found.length,1);
assert.equal(search(withPins, '未置顶委托人').found.length,0);
assert.equal(answer(withPins, '401号 执行法官电话'),'');
assert.equal(answer(withPins, '402号 电话'),'');
assert.equal(JSON.stringify(pinned),saved);
const assigned = project([{...pinned, case_numbers:[first,one], court_contact:page.serializeContactGroups({
  litigation:[shared], enforcement:[{...judge,organization:court}],
}, 'court')}]);
assert.equal(answer(assigned, '401号 执行法官电话'),judge.phone);
assert.equal(answer(assigned, '一审 法官电话'),'');
assert.equal(answer(assigned, '一审 书记员电话'),'');
assert.deepEqual(view(assigned[0],0),view(withPins[0],0));
assert.equal(search(assigned, '02000003002').found[0].inds.length,1);
const unpinned = project([{...pinned, court_contact:'',party_contact:''}]);
assert.deepEqual(view(unpinned[0],0),[undefined,undefined]);

const many = project([{id:2, title:'同级两案', case_numbers:[
  {...one, handler_contact:'法官：示例甲 电话：020-00001001，书记员：示例乙 电话：020-00001002'},
  {...one, case_no:'（2026）例民初102号', handler_contact:'法官示例丁 书记员示例戊 020-00001003'},
], court_contact:'一审法官：示例庚 020-00001004'}]);
assert.equal(new Set(many[0].numbers.map(n => n.label)).size, 2);
assert.equal(answer(many, '101号 法官电话'), '020-00001001');
assert.equal(answer(many, '101号 书记员电话'), '020-00001002');
assert.equal(answer(many, '102号 法官电话'), '');
assert.equal(answer(many, '102号 书记员电话'), '');
const joined = project([{id:21,title:'历史导入', case_numbers:[{
  case_no:one.case_no+'\n'+two.case_no, court:one.court+'\n'+two.court, handler_contact:'书记员示例乙 020-00001002',
}]}]);
assert.equal(answer(joined, '历史导入 二审 法院'), two.court);
assert.equal(answer(joined, '历史导入 一审 书记员电话'), '');
const conflicted = project([{...item, hearings:[
  {case_no:two.case_no, court:two.court, court_contact:'二审法官示例戊 020-00001005'},
  {case_no:two.case_no, court:one.court, court_contact:'二审书记员示例己 020-00001006'},
]}]);
assert.equal(answer(conflicted, '星环 二审 法官电话'), '');
assert.equal(answer(conflicted, '星环 二审 书记员电话'), '');
assert.equal(conflicted[0].numbers[0].contacts.filter(c => c.key === 'judge').length, 2);

const series = {id:3, title:'示例系列', case_kind:'series', series_children:[
  {id:4,parent_series_id:3,series_code:'A01',series_display_name:'甲栋',source_status:'active',case_kind:'series_child',
   case_numbers:[{case_no:'（2026）示仲101号',court:'示例仲裁委员会',handler_contact:'仲裁员：示例甲 020-00002001，秘书：示例乙 020-00002002'}]},
  {id:5,parent_series_id:3,series_display_name:'乙栋',source_status:'archived'},
  {id:6,parent_series_id:3,series_display_name:'丙栋',source_status:'deleted'},
]};
const children = project([series,{id:7,source_status:'archived'}]);
assert.equal(children.length, 2);
assert.equal(search(children, '').found.length, 1);
assert.equal(answer(children, '示例系列 甲栋 仲裁员电话'), '020-00002001');
assert.equal(answer(children, '示例系列 甲栋 仲裁员'), '示例甲');
assert.equal(answer(children, 'A01 秘书电话'), '020-00002002');
assert.equal(answer(children, '甲栋 法官电话'), '');
assert.equal(answer(children, '甲栋 书记员电话'), '');
assert.equal(search(children, '乙栋').found.length, 0);

const sample = Array.from({length:8}, (_, i) => ({id:i+40,title:'候选'+i}));
sample[7].audit_logs = [{action:'updated', created_at:new Date().toISOString()}];
deliveries.set('46', [Date.now() - 1000, Date.now() - 120000]);
page.caseHomeTrack(45); page.caseHomeTrack('45');
const top = search(project(sample), '').found;
assert.equal(top.length, sample.length);
assert.equal(top.map(({c}) => c.id).slice(0,3).join(','), '46,47,45');
assert.equal(top[0].c.reason, '新收送达');
assert.equal(top[2].c.reason, '最近查看');
assert.equal(JSON.parse(storage.get('cm_home_activity_v1')).length, 1);
for(let id=100;id<380;id++) page.caseHomeTrack(id);
assert.equal(JSON.parse(storage.get('cm_home_activity_v1')).length, 240);
assert(!storage.get('cm_home_activity_v1').includes('候选'));
storage.set('cm_home_activity_v1','invalid');
assert.equal(project(sample).length, sample.length);
page.localStorage = null;
page.caseHomeTrack(1);
assert.equal(project([]).length, 0);
console.log('PASS case home lookup, contact isolation, series membership, ranking and privacy');

async function checkRefresh() {
  const stub = {classList:{toggle(){}}, dataset:{}, scrollTop:0, querySelector:()=>stub, querySelectorAll:()=>[], remove(){}};
  const elements = {
    bucket:{...stub, append(el){ this.echo = el.innerHTML; }},
    searchQ:{value:'示例甲 法官电话'}, dataView:{...stub}, instruction:{...stub},
  };
  const snapshot = (first, second) => ({cases:{active:[{id:1, title:'示例工程合同', case_numbers:[
    {...one, handler_contact:'法官'+first+' 020-00001001'}, {...two, handler_contact:'法官'+second+' 020-00001002'},
  ]}]}});
  const before = snapshot('示例甲', '示例乙'), after = snapshot('示例乙', '示例甲');
  before.serverEtag = 'v1';
  const listeners = {}, queue = new Set(), pending = [];
  let tick, readCount = 0, days = 0, deliveries = 0, saved = 0;
  const lifecycle = {active:true, interval(callback){ tick = callback; }};
  Object.assign(page, {
    window:{ApexLifecycle:lifecycle, __apexCaseManagerInteractive:true, addEventListener:(type, fn)=>{listeners[type]=fn;}},
    document:{createElement:()=>({})}, activeTab:'home', $:id=>elements[id] || stub,
    state:{offlineMode:false,offlineReady:true,offlineSnapshot:before},
    esc:String, formatDateInput:()=> '2026-01-01', addDays:d=>d, updateOfflineStatus(){},
    setTimeout:fn=>{queue.add(fn); return fn;}, clearTimeout:fn=>queue.delete(fn),
    localStorage:{getItem(){return null;},setItem(){throw new DOMException('Full','QuotaExceededError');}},
    pendingCaseOps:()=>pending, caseHomeDeliveryHtml:()=>'', caseHomeOnlineHtml:()=>'',
    api:async()=>{days++;return {items:[]};},caseHomeLoadDeliveries:async()=>{deliveries++;},
    writeOfflineSnapshot:async()=>{throw new Error('IndexedDB unavailable');},
    fetchWithTimeout:async(url,{headers})=>{
      readCount++;
      assert.equal(headers['If-None-Match'],'v1');
      return {ok:true,status:200,headers:new Map(),json:async()=>after};
    },
  });
  const workspace = fs.readFileSync('frontend/case-manager/workspace.js','utf8');
  vm.runInContext(workspace.slice(workspace.indexOf('const OFFLINE_SYNCED_AT_KEY'),workspace.indexOf("['pointerdown', 'touchstart'")) +
    workspace.slice(workspace.indexOf('function lastCaseOfflineSync'),workspace.indexOf('function scheduleCaseOfflineSnapshot')) +
    workspace.slice(workspace.indexOf('let offlineSnapshotRequest'),workspace.indexOf('function requireOnlineAction')),page);
  vm.runInContext(fs.readFileSync('frontend/case-manager/home.js','utf8'),page);
  page.caseHomeAgenda = ()=>{};
  const home = vm.runInContext('caseHome',page);
  page.renderCaseHome();
  page.caseHomeSearchInput();
  assert.equal(home.copy,'020-00001001');
  const initialNumbers = home.records[0].numbers;
  page.caseHomeRefreshFeeds();
  assert.equal(home.records[0].numbers, initialNumbers, 'feed-only updates should reuse the same procedure projection');
  page.caseHomeSnapshotFailed();
  assert.match(elements.bucket.innerHTML, /刷新未完成/);
  page.caseHomeReceiveSnapshot(before);
  assert.doesNotMatch(elements.bucket.innerHTML, /刷新未完成/);
  assert.equal(home.copy,'020-00001001');
  assert.equal(await page.syncOfflineSnapshot(),false);
  page.caseHomeRefreshFeeds();
  assert.equal(page.state.offlineSnapshot,before);
  assert.match(elements.bucket.innerHTML,/离线缓存未更新/);
  assert.match(elements.bucket.echo,/020-00001002/);
  assert.match(elements.dataView.innerHTML,/020-00001002/);
  assert.equal(home.copy,'020-00001002','Enter must use the updated matching procedure');
  page.state.offlineMode = true;
  page.renderCaseHome();
  assert.equal(home.copy,'020-00001001','offline must only use the durable cache');
  page.state.offlineMode = false;
  page.writeOfflineSnapshot = async()=>{saved++;};
  const show = active=>listeners['apex:page-visibility']({detail:{active}});
  home.day = '2026-01-01';
  home.refreshAt = Date.now();
  show(true); show(false);
  assert.equal(queue.size,0);
  show(true); show(true);
  assert.equal(queue.size,1);
  for (const run of queue) run();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(readCount,2);
  assert.equal(saved,1);
  assert.equal(page.state.offlineSnapshot,after);
  assert.equal(home.error,'','a full localStorage must not invalidate a successful IndexedDB transaction');
  assert.equal(home.copy,'020-00001002');
  home.refreshAt -= 61000;
  lifecycle.active = false; await tick();
  assert.equal(deliveries,1);
  lifecycle.active = true; await tick();
  assert.equal(days,2);
  assert.equal(deliveries,2);
  assert.equal(readCount,2,'minute tick must not request a full snapshot');
  pending.push({id:1,action:'upsert'});
  assert.equal(await page.syncOfflineSnapshot(),false);
  assert.equal(readCount,2);
  // A delivery can point to another procedure, and a literal title ending in
  // “执行” must not be parsed as a stage qualifier that selects a different case.
  vm.runInContext(fs.readFileSync('frontend/case-manager/home-deliveries.js','utf8'),page);
  const notices = [];
  page.toast = text => notices.push(text);
  stub.focus = elements.searchQ.focus = () => {};
  elements.bucket.children = [];
  const linked = {id:31, title:'示例执行', case_numbers:[one,two,{number_type:'诉前联调',court}]};
  const unrelated = {id:32, title:'示例纠纷', case_numbers:[{number_type:'执行',case_no:'（2026）示执99号'}]};
  const showCases = (...active) => page.caseHomeReceiveSnapshot({cases:{active}});
  showCases(linked,unrelated);
  page.caseHomeSelectById(linked.id, two.case_no.normalize('NFKC'));
  assert.equal(page.caseHomeSelected().id, linked.id);
  assert.equal(home.copy,two.case_no);
  await page.caseHomeAction({target:{closest:()=>({dataset:{act:'shortcut', ref:'法院'}})}});
  assert.equal(home.copy,two.court);
  showCases(unrelated,linked);
  assert.equal(home.copy,two.court);
  showCases({...linked, case_numbers:[one]});
  assert.equal(page.caseHomeSelected(),null);
  assert.equal(home.copy,'');
  showCases(unrelated,linked);
  assert.equal(home.copy,two.court);
  page.caseHomeChangeStage(0);
  assert.equal(home.copy,one.court);
  page.caseHomeSelectById(linked.id,unrelated.case_numbers[0].case_no);
  assert.match(notices.pop(),/核对关联案号/);
  assert.equal(home.copy,'');
  page.caseHomeSelectById(linked.id,two.case_no);
  showCases(unrelated);
  assert.equal(page.caseHomeSelected(),null);
  assert.equal(home.copy,'');
  showCases(linked,unrelated);
  elements.searchQ.value = one.case_no;
  page.caseHomeSearchInput();
  page.caseHomeChangeStage(2);
  assert.equal(page.caseHomeSelected().id,linked.id);
  assert.equal(home.proc,2);
  assert.equal(home.copy,'');
  elements.searchQ.value = unrelated.case_numbers[0].case_no;
  page.caseHomeSearchInput();
  assert.equal(page.caseHomeSelected().id,unrelated.id);
  pending.length = 0;
  const live = {serverEtag:'v3', cases:{active:[linked, unrelated]}};
  page.state.offlineSnapshot = live;
  elements.searchQ.value = '';
  page.caseHomeSearchInput();
  page.caseHomeReceiveSnapshot(live);
  assert.equal(home.found[0].c.id,'31');
  vm.runInContext("caseHomeFeed.court = [{kind:'delivery', linked_case_id:32, published_at:new Date().toISOString()}]", page);
  page.caseHomeRefreshFeeds();
  assert.equal(home.found[0].c.id,'32','a fresh delivery still changes the ranking');
  assert.equal(page.caseHomeSelected().id,31);
  page.caseHomeChangeStage(1);
  assert.equal(home.copy,two.case_no);
  stub.close = () => {};
  page.leaveCaseHome();
  assert.equal(home.records.length + home.found.length,0);
  assert.equal(home.widgetSnapshot,null);
  page.renderCaseHome();
  assert.equal(page.caseHomeSelected().id,31);
  assert.equal(home.copy,two.case_no,'returning to the home tab restores the selected procedure');
  delete live.serverEtag;
  live.cases.active[0] = {...linked, case_numbers:[one]};
  page.caseHomeRefreshFeeds();
  assert.equal(page.caseHomeSelected().id,31);
  assert.equal(home.copy,one.case_no,'a local change to the same snapshot must drop the old procedure');
  console.log('PASS case home pending edits, quota, matching procedure, tab refresh and active feed polling');
}
checkRefresh().catch(error=>{console.error(error); process.exitCode=1;});
