import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const script = fs.readFileSync(new URL('../public/admin.js', import.meta.url), 'utf8');
const asOf = Date.parse('2026-12-25T16:05:00Z') / 1000;
const summary = {
  as_of:asOf, today_active:2, online:3, installations:8, active_month:5, downloads:null,
  application_clean_since:asOf - 28 * 86400, activity_history_since:asOf - 2 * 86400,
  days:[{day:'2026-12-26',count:2}], systems:[{system:'mac', count:5}],
  versions:[{channel:'unknown', version:'123', count:8}]
};
const source = {
  updated_at:asOf, referrers:[], paths:[], days:[],
  views:{count:4,uniques:2,views:[{timestamp:'2026-12-24T00:00:00Z',count:4,uniques:2}]},
  clones:{count:7,uniques:3,clones:[{timestamp:'2026-12-25T00:00:00Z',count:7,uniques:3}]}
};
const cells = table => table.children.map(row => row.children.map(cell => cell.textContent));

function dashboard() {
  class Element extends EventTarget {
    children = [];
    dataset = {};
    toggleAttribute() {}
    setAttribute() {}
    replaceChildren(...items) { this.children = items; }
    append(...items) { this.children.push(...items); }
    fire(name) { this.dispatchEvent(new Event(name)); }
  }
  const requests = [], statuses = [], elements = new Map();
  const byId = id => {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  };
  const document = Object.assign(new Element(), {
    hidden:false, body:{dataset:{view:'application'}}, getElementById:byId, createElement:() => new Element()
  });
  const window = {
    StellaAdmin:{setStatus(...args) { statuses.push(args); }, showLogin() { statuses.push(['login']); }},
    renderStellaStatChart(chart, rows) { chart.rows = rows; }
  };
  vm.runInNewContext(script, {
    document, window, Intl, AbortController, setTimeout(){}, clearTimeout(){}, setInterval(){}, clearInterval(){},
    fetch(url,{signal}) {
      return new Promise(resolve => requests.push({
        url, signal, async respond(data,status=200) {
          resolve({ok:status === 200, status, json:async () => data});
          await new Promise(done => setImmediate(done));
        }
      }));
    }
  });
  function openSource(open = true) {
    byId('application-source').open = open;
    byId('application-source').fire('toggle');
  }
  function view(key) {
    document.body.dataset.view = key;
    document.fire('apex:admin-view');
  }
  return {byId, requests, statuses, view, openSource};
}

test('Shanghai days preserve missing values, unknown channels and the rolling test cutoff', async () => {
  const {byId, requests} = dashboard();
  await requests[0].respond(summary);
  assert.equal(byId('today-active').textContent,'2');
  assert.deepEqual(cells(byId('activity-days')).slice(0,4), [
    ['2026-12-26','2'], ['2026-12-25','0'], ['2026-12-24','0'], ['2026-12-23','未采集']
  ]);
  assert.match(byId('versions').children[0].children[0].textContent,/来源未记录/);
  assert.match(byId('application-quality').textContent,/近 30 天/);
  byId('refresh').fire('click');
  await requests[1].respond({...summary, application_clean_since:asOf - 31 * 86400});
  assert.doesNotMatch(byId('application-quality').textContent,/影响.*近 30 天/);
  assert.match(byId('application-quality').textContent,/累计/);
});

test('download requests show a delayed zero separately from a missing snapshot', async () => {
  const {byId, requests} = dashboard();
  const downloads = {total:0, stale:true, checked_at:asOf - 3600, assets:[{name:'demo.zip',release:'v1',count:0}]};
  await requests[0].respond({...summary, downloads});
  assert.equal(byId('downloads').textContent,'0');
  assert.deepEqual(cells(byId('assets')), [['demo.zip','v1','0']]);
  assert.match(byId('download-status').textContent,/同步延迟/);
  byId('refresh').fire('click');
  await requests[1].respond(summary);
  assert.equal(byId('downloads').textContent,'—');
  assert.match(byId('download-status').textContent,/尚未取得/);
  assert.equal(byId('assets').children[0].children[0].colSpan,3);
});

test('failed summary refresh keeps the last complete snapshot and permits retry', async () => {
  const {byId, requests, statuses} = dashboard();
  await requests[0].respond(summary);
  byId('refresh').fire('click');
  await requests[1].respond({as_of:asOf, today_active:99});
  assert.equal(byId('today-active').textContent,'2');
  assert.equal(byId('application-feedback').hidden,false);
  assert.equal(statuses.at(-1)[2],'error');
  byId('refresh').fire('click');
  await requests[2].respond({...summary,today_active:3});
  assert.equal(byId('today-active').textContent,'3');
  assert.equal(byId('application-feedback').hidden,true);
});

test('repository activity distinguishes independent dates and clears outdated rows on an empty snapshot', async () => {
  const {byId, requests, openSource} = dashboard();
  await requests[0].respond(summary);
  assert.equal(requests.length,1);
  openSource();
  await requests[1].respond(source);
  assert.deepEqual(cells(byId('source-days')), [['2026-12-25','—','—','7','3'],['2026-12-24','4','2','—','—']]);
  assert.match(byId('source-traffic').textContent,/浏览 4 次[^。]*2026-12-24/);
  assert.match(byId('source-traffic').textContent,/获取源码 7 次[^。]*2026-12-25/);
  byId('refresh-source').fire('click');
  await requests[2].respond(null,503);
  assert.equal(byId('source-detail').hidden,false);
  assert.match(byId('source-traffic').textContent,/更新失败.*浏览 4 次/);
  byId('refresh-source').fire('click');
  await requests[3].respond(null);
  assert.equal(byId('source-detail').hidden,true);
});

test('switching views or closing the archive cancels traffic refresh without leaving a loading message or handling late errors', async () => {
  const {byId, requests, statuses, view, openSource} = dashboard();
  await requests[0].respond(summary);
  openSource();
  await requests[1].respond(source);
  byId('refresh-source').fire('click');
  view('website');
  assert.equal(requests[2].signal.aborted,true);
  view('application');
  await requests[2].respond(null,401);
  assert.ok(!statuses.some(([key]) => key === 'login'));
  for (const request of requests.slice(3)) await request.respond(request.url === '/api/summary' ? summary : source);
  assert.match(byId('source-traffic').textContent,/浏览 4 次/);
  byId('refresh-source').fire('click');
  openSource(false);
  assert.equal(requests.at(-1).signal.aborted,true);
  assert.equal(byId('refresh-source').disabled,false);
});

test('refreshing an open repository archive keeps the current page within bounds', async () => {
  const {byId, requests, openSource} = dashboard();
  const days = Array.from({length:31}, (_,i) => ({
    day:new Date(Date.UTC(2026,9,1+i)).toISOString().slice(0,10),
    views:i, view_uniques:i, clones:i, clone_uniques:i
  }));
  await requests[0].respond(summary);
  openSource();
  await requests[1].respond({...source,days});
  byId('source-next').fire('click');
  assert.equal(byId('source-days').children.length,3);
  byId('refresh').fire('click');
  await requests[2].respond(summary);
  await requests[3].respond({...source,days});
  assert.equal(byId('source-days').children.length,3);
  assert.equal(byId('source-next').disabled,true);
  byId('refresh-source').fire('click');
  await requests[4].respond(source);
  assert.equal(byId('source-days').children.length,2);
  assert.equal(byId('source-pages').hidden,true);
  assert.equal(byId('source-prev').disabled,true);
});
