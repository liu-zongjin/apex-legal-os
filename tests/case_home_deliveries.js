/* Isolated case-home feeds with the real renderers, modal and court-tab adapter. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const requests = [], actions = [], notices = [], listeners = {};
const number = '（2026）例民初101号';
const other = '（2026）例民终102号';
const current = {
  id: 7, title: '示例合同纠纷', case_numbers: [{case_no: number}, {case_no: other}],
  court_online: { records: [
    {kind:'message', title:'一审消息', case_number:number},
    {kind:'delivery', title:'二审送达', case_number:other},
  ] },
};
const sms = {
  id:17, category:'变更/取消', institution:'示例人民法院', workflow_status:'suggested', suggested_case_id:7,
  received_at:'2026-12-02 12:00', original_hearing_at:'2026-12-10 09:30', replacement_hearing_at:'2026-12-15 14:00',
  case_numbers_json:JSON.stringify([number.normalize('NFKC')]),
};
const todo = {id:21, kind:'todo', title:'缴费通知', case_number:number, unread:true};
const delivery = {
  id:22, kind:'delivery', title:'示例<送达>', case_number:number, delivery_status:'1',
  attachments:[{file_name:'附件.pdf'}], published_at:'2026-12-02 13:00',
};
const reading = {id:23, linked_case_id:7, case_number:number, status_label:'已开放',
  updated_at:'2026-12-03T21:19:05.123456+00:00'};
const mail = {
  title:'通知<script>', summary:'示例仲裁委', judicial:{case_numbers:[number]},
  target:{account:'qq_mail', cache_scope:'account-a', uid:101}, due_at:'2026-12-02 11:00',
};
const responses = new Map([
  ['/sms?home=true&page_size=60', [sms]],
  ['/court/records?home=true&page_size=60', [todo, delivery]],
  ['/court/readings?cache_only=true&page_size=10', [reading]],
]);
const dialog = {showModal(){this.open=true;}, close(){this.open=false;}};
const parent = {
  caseHomeMailReminders:() => [mail], sendToMailReminder:item => actions.push(item),
  openAutomatedFilingTab:() => actions.push('filing'),
  postMessage:message => actions.push(message),
};
const page = vm.createContext({
  JM_API:'/sms', CO_API:'/court', activeTab:'home', location:{origin:'http://localhost'},
  window:{parent, frameElement:{}, setInterval(){}, addEventListener(name, fn){listeners[name]=fn;}},
  state:{offlineMode:false, judicialMessages:{}, offlineSnapshot:{cases:{active:[current]}}},
  $:name => name === 'caseHomePanel' ? dialog : null,
  esc:v => String(v ?? '').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;'),
  fmt:v => String(v || '').replace('T',' ').slice(0,16),
  parseDateLoose:v => v ? new Date(v.replace(' ', 'T')) : null,
  requireOnlineAction:() => !page.state.offlineMode, toast:v => notices.push(v),
  openCaseAutomatedFiling:id => actions.push(id),
  openHomeReminderItem:(kind,id) => actions.push([kind,id]),
  courtKindTabs:[{value:'message',label:'消息'}],
  api:async (url, options) => {
    requests.push([url, options]);
    if (!responses.has(url)) throw Error(url);
    return {items:responses.get(url)};
  },
});
for (const filename of ['case-detail-fields', 'home', 'home-deliveries']) {
  vm.runInContext(fs.readFileSync('frontend/case-manager/' + filename + '.js', 'utf8'), page, {filename});
}
const act = page.caseHomeDeliveryAction;

async function check() {
  let refreshes = 0;
  page.caseHomeRefreshFeeds = () => ++refreshes;
  page.caseHomeSelected = () => current;
  await page.caseHomeLoadDeliveries();
  await page.caseHomeLoadDeliveries();
  assert.deepEqual(requests.map(([url]) => url), [...responses.keys()]);
  assert(requests.every(([,opts]) => opts.bypassOffline && !opts.method && !opts.body));
  assert.equal(refreshes, 1);
  const inbox = page.caseHomeDeliveryHtml();
  assert.match(inbox, /收件与送达.*待核对 3/);
  assert.match(inbox, /示例&lt;送达&gt;/);
  assert.match(inbox, /通知&lt;script&gt;/);
  assert.match(inbox, /核对改期/);
  assert.doesNotMatch(inbox, /缴费通知|<script>/);
  const records = responses.get('/court/records?home=true&page_size=60');
  records.push({id:24,kind:'message',title:'旧消息',stored_at:'2026-11-30 14:20',updated_at:'2026-12-04 10:30'});
  const reordered = page.caseHomeInboxRows();
  assert.equal(reordered.at(-1).ref,'court-24');
  assert.equal(reordered.at(-1).date,'2026-11-30 14:20');
  assert.doesNotMatch(page.caseHomeDeliveryHtml(),/旧消息/);
  records.pop();
  const net = page.caseHomeOnlineHtml();
  assert.match(net, /缴费通知/);
  assert.match(net, /阅卷申请 · 已开放/);
  const synced = new Date(reading.updated_at);
  const expected = synced.getFullYear() + '-' + [synced.getMonth()+1,synced.getDate()].map(n=>String(n).padStart(2,'0')).join('-') +
    ' ' + [synced.getHours(),synced.getMinutes()].map(n=>String(n).padStart(2,'0')).join(':');
  assert.equal(page.caseHomeRecordTime('message','2026-12-01T21:15:03'),'2026-12-01 21:15');
  assert.equal(page.caseHomeRecordTime('message','2026-12-01'),'2026-12-01');
  assert.equal(page.caseHomeRecordTime('readings',''),'');
  act('netShow','reading-23');
  assert.ok(dialog.innerHTML.includes('缓存同步于 ' + expected));
  const linkedRef = dialog.innerHTML.match(/data-act="deliveryCase" data-ref="([^"]+)"/)[1].replaceAll('&quot;','"');
  const selected = [];
  page.caseHomeSelectById = (id, no) => selected.push([id,no]);
  act('deliveryCase',linkedRef);
  assert.deepEqual(selected,[[7,number]]);
  reading.linked_case_id = 8;
  act('deliveryCase',linkedRef);
  assert.match(notices.pop(),/已更新/);
  reading.linked_case_id = 7;
  reading.case_number = other;
  act('deliveryCase',linkedRef);
  assert.match(notices.pop(),/已更新/);
  assert.equal(selected.length,1);
  reading.case_number = number;
  assert.equal(page.caseHomeDeliverySignals().get('7').length, 3);
  const active = page.state.offlineSnapshot.cases.active;
  active.push({...current, id:8});
  assert.equal(page.caseHomeDeliverySignals().size, 0);
  active.pop();
  const event = {item_type:'hearing', case_id:7, case_no:number, due_at:'2026-12-10T09:30:00'};
  assert.equal(page.caseHomeReschedule(event).ref,'sms-17');
  for (const wrong of [{case_id:1},{case_no:other},{due_at:'2026-12-10 10:30'},{item_type:'todo'}]) {
    assert.equal(page.caseHomeReschedule({...event,...wrong}),null);
  }
  const messages = responses.values().next().value;
  messages.push({...sms,id:18});
  assert.equal(page.caseHomeReschedule(event),null);
  messages.pop();
  act('deliveryShow','sms-17');
  assert.match(dialog.innerHTML, /原时间.*2026-12-10 09:30/);
  assert.match(dialog.innerHTML, /新时间.*2026-12-15 14:00/);
  act('deliveryShow','court-22');
  assert.match(dialog.innerHTML, /附件.pdf/);
  await page.caseHomeOpenCourt(current,number);
  assert.match(dialog.innerHTML, /一审消息/);
  assert.ok(dialog.innerHTML.includes('缓存同步于 ' + expected));
  assert.doesNotMatch(dialog.innerHTML, /二审送达/);
  const ref = page.caseHomeMailRef(mail);
  act('deliveryShow',ref);
  mail.target.cache_scope = 'account-b';
  act('deliveryMail',ref);
  assert.match(notices.pop(), /已更新/);
  act('filing');
  assert.match(dialog.innerHTML, /带入当前案件/);
  assert.deepEqual(actions, []);
  act('netFiling','7');
  act('netFiling','');
  act('deliverySMS','17');
  act('deliveryMail',page.caseHomeMailRef(mail));
  assert.deepEqual(actions, [7,'filing',['judicialMessages',17],mail]);
  act('netOpen',JSON.stringify(['cases',number]));
  assert.equal(actions.at(-1).type,'openCourtOnline');
  assert.equal(actions.at(-1).query,number);
  for (const kind of ['cases','layy','readings']) {
    act('netKind',kind);
    assert.equal(actions.at(-1).kind,kind);
  }
  const update = {source:parent, origin:page.location.origin, data:{type:'apex:case-mail-updated',version:1}};
  listeners.message({...update,source:null});
  listeners.message({...update,origin:'http://another.localhost'});
  assert.equal(refreshes,1);
  listeners.message(update);
  assert.equal(refreshes,2);
  responses.delete('/court/records?home=true&page_size=60');
  await page.caseHomeLoadDeliveries(true);
  assert.doesNotMatch(page.caseHomeDeliveryHtml(), /示例&lt;送达/);
  assert.match(page.caseHomeDeliveryHtml(), /核对改期/);
  assert.match(page.caseHomeOnlineHtml(), /已开放/);
  assert.match(page.caseHomeOnlineHtml(), /一张网读取失败/);
  assert.match(page.caseHomeOnlineHtml(), /retryFeeds/);
  responses.set('/court/records?home=true&page_size=60', [todo, delivery]);
  await act('retryFeeds','',{});
  assert.doesNotMatch(page.caseHomeOnlineHtml(), /读取失败/);
  assert.match(page.caseHomeDeliveryHtml(), /示例&lt;送达/);
  page.state.offlineMode = true;
  await page.caseHomeLoadDeliveries(true);
  assert.equal(requests.length,9);
  assert.equal(page.caseHomeDeliverySignals().size,0);
  assert.equal(page.caseHomeReschedule(event),null);
  assert.match(page.caseHomeDeliveryHtml(), /联网后查看/);
}
check().catch(error => { console.error(error); process.exitCode=1; });
