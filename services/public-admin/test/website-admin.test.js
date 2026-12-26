import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

function dashboard() {
  const elements = new Map();
  const listeners = new Map();
  const requests = [];
  const statuses = [];
  const resizeHandlers = new Map();
  function element(tagName) {
    const attributes = new Map();
    const events = new Map();
    return {
      tagName,children:[],dataset:{},style:{},
      set id(value) { elements.set(value,this); },
      append(...items) { this.children.push(...items); },
      replaceChildren(...items) { this.children = items; },
      setAttribute(key,value) { attributes.set(key,String(value)); },
      getAttribute(key) { return attributes.get(key); },
      addEventListener(name,handler) { events.set(name,handler); },
      getBoundingClientRect() { return {left:0,width:this.width ?? 300}; },
      dispatch(name,event) { return events.get(name)?.(event); },
      click() { return this.dispatch('click'); }
    };
  }
  function button(key,value,pressed) {
    const el = element('button');
    el.dataset[key] = String(value);
    el.setAttribute('aria-pressed',pressed);
    return el;
  }
  const filters = {
    '[data-days]':[button('days',30,true),button('days',7,false)],
    '[data-device]':[button('device','all',true),button('device','mobile',false)]
  };
  const document = {
    hidden:true,body:{dataset:{view:'website'}},createElement:element,
    createElementNS(_ns,tagName) { return element(tagName); },
    getElementById(id) {
      if (!elements.has(id)) elements.set(id,element('div'));
      return elements.get(id);
    },
    querySelectorAll(selector) { return filters[selector] || []; },
    addEventListener(name,handler) { listeners.set(name,handler); }
  };
  const context = {
    Intl,AbortController,document,
    ResizeObserver:class {
      constructor(callback) { this.callback = callback; }
      observe(target) { this.target = target; resizeHandlers.set(target,this.callback); }
      disconnect() { resizeHandlers.delete(this.target); }
    },
    setInterval(){},clearInterval(){},setTimeout(){},clearTimeout(){},
    window:{StellaAdmin:{setStatus(...status) { statuses.push(status); },showLogin() { statuses.push(['login']); }}},
    fetch(url,options) {
      return new Promise(resolve => requests.push({
        url,signal:options.signal,
        respond(data,status=200) { resolve({status,ok:status===200,async json() { return data; }}); }
      }));
    }
  };
  const source = fs.readFileSync(new URL('../public/website-admin.js',import.meta.url),'utf8').replace(
    /\}\)\(\);\s*$/,
    'Object.assign(globalThis,{renderDownloads,renderRows,valueLabel,showData,csvRows,quoteCsv});})();'
  );
  vm.runInNewContext(fs.readFileSync(new URL('../public/stat-chart.js',import.meta.url),'utf8'),context);
  vm.runInNewContext(source,context);
  return {context,document,elements,filters,listeners,requests,statuses,resizeHandlers};
}

const seconds = date => Date.parse(date)/1000;
function fixture(overrides = {}) {
  return {
    days:3,device:'all',start:seconds('2026-11-30T00:00:00+08:00'),
    started_at:seconds('2026-12-01T08:00:00+08:00'),as_of:seconds('2026-12-02T09:00:00+08:00'),
    pageviews:4,visitors:1,sessions:2,clicks:0,download_visitors:0,recent_visitors:0,
    copies:1,copy_successes:1,video_plays:0,chapter_seeks:0,assistant_clicks:0,
    trend:[{day:'2026-12-02',pageviews:4,visitors:1,clicks:0}],
    hours:[{label:'08',count:4}],
    ...overrides
  };
}
const cells = rows => rows.children.map(row => row.children.map(cell => cell.textContent));
const flush = () => new Promise(resolve => setImmediate(resolve));

test('download table shows all package targets, zero states and click shares', () => {
  const {context,elements} = dashboard();
  const values = () => cells(elements.get('web-downloads'));
  context.renderDownloads([{label:'windows',count:3,visitors:2},{label:'arm',count:1,visitors:1}]);
  assert.deepEqual(values(),[['macOS · Apple 芯片','1','1','25.0%'],['macOS · Intel','0','0','0.0%'],['Windows','3','2','75.0%']]);
  context.renderDownloads([]);
  assert.deepEqual(values(),[['macOS · Apple 芯片','0','0','—'],['macOS · Intel','0','0','—'],['Windows','0','0','—']]);
});

test('interaction panels name current controls, public chapters and zero states', () => {
  const {context,elements} = dashboard();
  assert.equal(context.valueLabel('copy_targets','mac'),'Mac 安装指令');
  assert.equal(context.valueLabel('copy_targets','windows'),'Windows 安装指令');
  assert.equal(context.valueLabel('tab_targets','arm'),'macOS · Apple 芯片');
  assert.equal(context.valueLabel('chapter_targets','03'),'历史 03 · 文书合集');
  assert.equal(context.valueLabel('chapter_targets','case-timeline'),'案件事实时间轴');
  assert.equal(context.valueLabel('chapter_targets','99'),'章节 99');
  assert.equal(context.valueLabel('assistant_targets','workbuddy'),'WorkBuddy（腾讯）');
  assert.equal(context.valueLabel('assistant_targets','codex'),'Codex');
  assert.equal(context.valueLabel('sections','agent-install'),'AI 辅助源码安装');
  assert.equal(context.valueLabel('landings','watch'),'功能介绍视频');
  context.renderRows('tab_targets',[{label:'arm',count:2,visitors:1}]);
  const rows = elements.get('web-tab-targets').children;
  assert.equal(rows.length,3);
  assert.equal(rows[0].children[0].children[0].textContent,'macOS · Apple 芯片');
  assert.equal(rows[0].children[0].children[1].textContent,'2 次 · 1 个访客');
  assert.equal(rows[0].children[1].tagName,'meter');
  assert.equal(rows[0].children[1].value,2);
  assert.equal(rows[2].children[0].children[0].textContent,'Windows');
  assert.equal(rows[2].children[0].children[1].textContent,'0 次 · 0 个访客');
});

test('plots distinguish missing collection from zero, and support a precise table', () => {
  const {context,elements} = dashboard();
  context.showData(fixture());
  assert.equal(elements.get('website-empty').hidden,true);
  assert.deepEqual(cells(elements.get('web-trend')),[
    ['2026-12-02','4','1','0','0'],['2026-12-01','0','0','0','0'],['2026-11-30','未采集','—','—','—']
  ]);
  const [frame,note] = elements.get('web-trend-chart').children;
  const [svg] = frame.children[1].children;
  assert.equal(svg.getAttribute('aria-hidden'),'true');
  const bars = svg.children.filter(el => el.getAttribute('class') === 'web-plot-bar');
  assert.equal(bars.length,1);
  assert.ok(Number(bars[0].getAttribute('height')) > 0);
  assert.match(note.textContent,/最高浏览量 4 次（12\/02）.*尚未采集/);
  const details = elements.get('web-hours').children[1];
  details.open = true;
  assert.deepEqual(cells(elements.get('web-hour-values'))[8],['08:00–08:59','4']);
  context.showData(fixture({pageviews:0,visitors:1,copy_successes:2,hours:[],trend:[]}));
  assert.equal(elements.get('website-empty').hidden,true);
  assert.equal(elements.get('web-copy-successes').textContent,'2');
  context.showData(fixture());
  assert.equal(elements.get('web-hours').children[1],details);
  assert.equal(details.open,true);
});

test('CSV labels and displayed dates keep an uncollected day distinct from a collected zero', () => {
  const {context} = dashboard();
  const rows = Array.from(context.csvRows(fixture()),row => Array.from(row));
  assert.deepEqual(rows.find(row => row[0] === '2026-11-30'),['2026-11-30','未采集']);
  assert.deepEqual(rows.find(row => row[0] === '2026-12-01'),['2026-12-01',0,0,0,0]);
  assert.deepEqual(rows.find(row => row[0] === '确认复制成功（自支持该统计起）'),['确认复制成功（自支持该统计起）',1]);
  assert.deepEqual(rows.find(row => row[0] === '访问来源'),['访问来源','次数','去重访客']);
  assert.equal(context.quoteCsv('团队"资料"'),'"团队""资料"""');
  assert.equal(context.quoteCsv('+8 时区'),'"\'+8 时区"');
});

test('hourly table and CSV only count hours reached within the Shanghai collection window', () => {
  const {context,elements} = dashboard();
  const check = (data,expected) => {
    context.showData(data);
    const table = cells(elements.get('web-hour-values'));
    const csv = new Map(context.csvRows(data).filter(([key]) => /^\d\d:00$/.test(key)));
    for (const [hour,count] of Object.entries(expected)) {
      assert.equal(table[Number(hour)][1],String(count));
      assert.equal(csv.get(hour.padStart(2,'0')+':00'),count);
    }
  };
  const today = fixture({days:1,start:seconds('2026-12-02T00:00:00+08:00')});
  check(today,{0:0,8:4,9:0,10:'未采集',23:'未采集'});
  check({...today,started_at:seconds('2026-12-02T08:25:00+08:00')},{7:'未采集',8:4,9:0,10:'未采集'});
  check(fixture({started_at:seconds('2026-12-01T22:52:00+08:00')}),{0:0,8:4,9:0,10:'未采集',21:'未采集',22:0,23:0});
  check(fixture(),{0:0,8:4,9:0,10:0,23:0});
  check(fixture({started_at:null,hours:[]}),{0:'未采集',8:'未采集',23:'未采集'});
});

test('copy success stays unknown without collection or a compatible count', () => {
  const {context,elements} = dashboard();
  for (const data of [
    fixture({started_at:null,copy_successes:0,trend:[],hours:[]}),
    fixture({copy_successes:undefined})
  ]) {
    context.showData(data);
    assert.equal(elements.get('web-copy-successes').textContent,'—');
    assert.equal(context.csvRows(data).find(row => row[0] === '确认复制成功（自支持该统计起）')[1],'未采集');
  }
  context.showData(fixture({copy_successes:0}));
  assert.equal(elements.get('web-copy-successes').textContent,'0');
});

test('changing filters cancels the previous request and keeps mismatched statistics hidden', async () => {
  const {document,elements,filters,listeners,requests,statuses} = dashboard();
  document.hidden = false;
  listeners.get('visibilitychange')();
  requests[0].respond(fixture({days:30}));
  await flush();
  assert.equal(elements.get('website-data').hidden,false);

  const refresh = elements.get('refresh').click();
  filters['[data-days]'][1].click();
  assert.equal(requests[1].signal.aborted,true);
  assert.equal(requests[2].url,'/api/website?days=7&device=all');
  assert.equal(elements.get('website-data').hidden,true);
  assert.equal(elements.get('website-export').disabled,true);

  requests[2].respond(null,503);
  requests[1].respond(fixture({days:30,pageviews:99}));
  await refresh;
  await flush();
  assert.match(elements.get('website-period').textContent,/请点击“刷新”重试/);
  assert.equal(elements.get('website-data').hidden,true);
  assert.equal(elements.get('web-pageviews').textContent,'4');
  assert.equal(elements.get('website-period').dataset.state,'error');
  assert.deepEqual(statuses.at(-1),['website','读取失败','error']);

  const retry = elements.get('refresh').click();
  requests[3].respond(fixture({days:7,pageviews:3}));
  await retry;
  assert.equal(elements.get('web-pageviews').textContent,'3');
  assert.equal(elements.get('website-export').disabled,false);
  assert.equal(elements.get('website-period').dataset.state,'ready');

  const reload = elements.get('refresh').click();
  requests[4].respond(null,503);
  await reload;
  assert.equal(elements.get('website-data').hidden,false);
  assert.match(elements.get('website-period').textContent,/成功读取的数据/);
  const retryAgain = elements.get('refresh').click();
  assert.doesNotMatch(elements.get('website-period').textContent,/无法读取|重试/);
  requests[5].respond(fixture({days:7,pageviews:6}));
  await retryAgain;
  assert.equal(elements.get('web-pageviews').textContent,'6');
});

test('leaving the dashboard cancels pending JSON and returning refreshes only the selected filters', async () => {
  const {document,elements,filters,listeners,requests,statuses} = dashboard();
  document.hidden = false;
  listeners.get('visibilitychange')();
  filters['[data-device]'][1].click();
  assert.equal(requests[0].signal.aborted,true);
  let finish;
  requests[1].respond(new Promise(resolve => { finish = resolve; }));
  await flush();
  document.body.dataset.view = 'messages';
  listeners.get('apex:admin-view')();
  assert.equal(requests[1].signal.aborted,true);
  elements.get('refresh').click();
  assert.equal(requests.length,2);
  document.body.dataset.view = 'website';
  listeners.get('apex:admin-view')();
  listeners.get('visibilitychange')();
  assert.equal(requests.length,3);
  assert.equal(requests[2].url,'/api/website?days=30&device=mobile');
  requests[2].respond(fixture({days:30,device:'mobile',pageviews:9}));
  await flush();
  finish(fixture({days:30,device:'mobile',pageviews:99}));
  requests[0].respond(null,401);
  await flush();
  assert.equal(elements.get('web-pageviews').textContent,'9');
  assert.equal(elements.get('website-export').disabled,false);
  assert.equal(statuses.at(-1)[2],'ready');
  assert.ok(!statuses.some(([view]) => view === 'login'));
  const refreshing = elements.get('refresh').click();
  document.hidden = true;
  listeners.get('visibilitychange')();
  assert.equal(requests[3].signal.aborted,true);
  requests[3].respond(null,503);
  await refreshing;
  document.hidden = false;
  listeners.get('visibilitychange')();
  assert.equal(requests[4].url,requests[2].url);
  requests[4].respond(fixture({days:30,device:'mobile',pageviews:10}));
  await flush();
  assert.equal(elements.get('web-pageviews').textContent,'10');
  assert.equal(statuses.at(-1)[2],'ready');
});

test('chart slots show precision for pointer, keyboard and touch, including uncollected days and zeroes', () => {
  const {context,elements} = dashboard();
  context.showData(fixture());
  const area = elements.get('web-trend-chart').children[0].children[1];
  const [plot, tooltip, announcement] = area.children;
  const cursor = plot.children.find(el => el.getAttribute('class') === 'web-plot-cursor');
  const text = () => tooltip.children.map(item => item.textContent);
  area.dispatch('pointermove',{pointerType:'mouse',clientX:10});
  assert.deepEqual(text(),['2026-11-30','未采集']);
  area.dispatch('pointermove',{pointerType:'mouse',clientX:150});
  assert.deepEqual(text(),['2026-12-01','浏览量 0 次','去重访客 0 个','旧安装包点击 0 次','互动（不含复制成功） 0 次']);
  assert.equal(cursor.getAttribute('x'),'240');
  area.dispatch('pointerleave');
  assert.equal(tooltip.hidden,true);
  area.dispatch('keydown',{key:'ArrowRight',preventDefault(){}});
  assert.match(announcement.textContent,/2026-12-02，浏览量 4 次/);
  area.dispatch('keydown',{key:'Escape',preventDefault(){}});
  assert.equal(tooltip.hidden,true);
  area.dispatch('click',{detail:1,pointerType:'touch',clientX:10});
  assert.deepEqual(text(),['2026-11-30','未采集']);
});

test('an open chart tooltip repositions when the chart becomes narrow', () => {
  const {context,elements,resizeHandlers} = dashboard();
  context.showData(fixture());
  const area = elements.get('web-trend-chart').children[0].children[1];
  const [plot,tooltip] = area.children;
  tooltip.width = 100;
  area.dispatch('pointermove',{pointerType:'mouse',clientX:285});
  assert.equal(parseFloat(tooltip.style.left),142);
  plot.width = 170;
  resizeHandlers.get(area)();
  assert.equal(parseFloat(tooltip.style.left) + tooltip.width <= plot.width,true);
  assert.equal(tooltip.children[0].textContent,'2026-12-02');
  context.showData(fixture({pageviews:0,trend:[]}));
  assert.equal(resizeHandlers.has(area),false);
});

test('a partial refresh cannot mix new cards with an old table or CSV', async () => {
  const {document,elements,requests,statuses,listeners} = dashboard();
  document.hidden = false;
  listeners.get('visibilitychange')();
  requests[0].respond(fixture({days:30}));
  await flush();
  const reload = elements.get('refresh').click();
  requests[1].respond(fixture({days:30,pageviews:99,sources:[null]}));
  await reload;
  assert.equal(statuses.at(-1)[2],'error');
  assert.equal(elements.get('web-pageviews').textContent,'4');
  assert.equal(elements.get('website-export').disabled,false);
});

test('untouched hours are shaded at the correct ends of the time axis', () => {
  const {context,elements} = dashboard();
  context.showData(fixture({days:1,start:seconds('2026-12-02T00:00:00+08:00'),started_at:seconds('2026-12-02T08:25:00+08:00')}));
  const svg = elements.get('web-hours').children[0].children[0].children[1].children[0];
  const missing = svg.children.filter(el => el.getAttribute('class') === 'web-plot-uncollected');
  assert.deepEqual(missing.map(rect => [rect.getAttribute('x'),rect.getAttribute('width')]),[['0','240'],['300','420']]);
});
