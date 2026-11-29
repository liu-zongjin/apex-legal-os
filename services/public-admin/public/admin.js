const views={website:['官网访问','了解访客从哪里来、关注什么，以及如何使用源码安装指引。'],application:['应用统计','优先查看成功上报的安装标识、近期活跃和系统分布。'],messages:['系统消息','管理向公开版用户展示的系统消息。']};
function selectView() {
  const view=Object.hasOwn(views,location.hash.slice(1))?location.hash.slice(1):'website';
  document.body.dataset.view=view;
  for(const key of Object.keys(views)) $('view-'+key).hidden=key!==view;
  document.querySelectorAll('[data-view]').forEach(link=>{if(link.dataset.view===view)link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');});
  $('page-title').textContent=views[view][0];$('page-description').textContent=views[view][1];
  $('status').textContent='正在读取';
  document.dispatchEvent(new CustomEvent('apex:admin-view',{detail:view}));
  if(view==='application')refresh();
}
window.addEventListener('hashchange',selectView);
const $ = id => document.getElementById(id);
let loading = false;
const number = value => new Intl.NumberFormat('zh-CN').format(value);
function cell(text, tag='td') { const node=document.createElement(tag); node.textContent=text; return node; }
async function refresh() {
  if (loading || document.hidden || document.body.dataset.view!=='application') return;
  loading=true; $('refresh').disabled=true;
  try {
    const result=await fetch('/api/summary', {cache:'no-store'});
    if (result.status===401) { location.replace('/login'); return; }
    if (!result.ok) throw new Error('暂时无法读取，请稍后刷新');
    const data=await result.json();
    fetch('/api/source-traffic',{cache:'no-store'}).then(r=>r.ok?r.json():null).then(history=>{if(history){history.start=history.views.views[0]?.timestamp.slice(0,10);history.end=history.views.views.at(-1)?.timestamp.slice(0,10);history.fetched_at=new Date(history.updated_at*1000).toISOString();} if(history)$('source-traffic').textContent=`${Date.now()/1000-history.updated_at>36*3600?'同步延迟 · ':''}${history.start} — ${history.end}（UTC）· 克隆 ${number(history.clones.count)} 次 / ${number(history.clones.uniques)} 个去重来源 · 仓库访问 ${number(history.views.count)} 次 / ${number(history.views.uniques)} 个去重访客；同步于 ${new Date(history.fetched_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}`; if(history){const views=new Map(history.days.map(r=>[r.day,{count:r.views,uniques:r.view_uniques}]));const clones=new Map(history.days.map(r=>[r.day,{count:r.clones,uniques:r.clone_uniques}]));$('source-days').replaceChildren(...[...new Set([...views.keys(),...clones.keys()])].sort().reverse().map(day=>{const row=document.createElement('tr'),v=views.get(day),c=clones.get(day);row.append(cell(day),cell(v?`${number(v.count)} / ${number(v.uniques)}`:'—'),cell(c?`${number(c.count)} / ${number(c.uniques)}`:'—'));return row;}));for(const [id,items,key] of [['source-referrers',history.referrers,'referrer'],['source-paths',history.paths,'path']])$(id).replaceChildren(...(items||[]).map(item=>cell(`${item[key]} · ${number(item.count)} 次 / ${number(item.uniques)} 位访客`,'p')));}}).catch(()=>{$('source-traffic').textContent='仓库流量快照读取失败';});
    $('device-systems').replaceChildren(...['mac','windows','unknown'].map(system=>({system,count:(data.systems||[]).find(row=>row.system===system)?.count||0})).map(item=>cell(({windows:'Windows',mac:'macOS',unknown:'未知系统'}[item.system]||'未知系统')+' · '+number(item.count)+' 台','p')));
    const healthLabels={accepted:'旧口径接收请求',sampled:'新口径已保存采样'};
    const health=(data.telemetry_health||[]).map(x=>`${healthLabels[x.outcome]||x.outcome}：${number(x.count)}，最近 ${new Date(x.last_at*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}`).join('；');
    $('telemetry-health').textContent=(data.telemetry_health_since?`记录始于 ${data.telemetry_health_since}（UTC）；`:'')+(health||'暂无采集记录');
    for (const key of ['installations','active_month']) $(key).textContent=number(data[key]);
    $('online').textContent=Number.isFinite(data.today_active)?number(data.today_active):'—';
    $('downloads').textContent=data.downloads?number(data.downloads.total):'—';
    if(document.body.dataset.view==='application')$('status').textContent='更新于 '+new Date(data.as_of*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'});
    $('download-status').textContent=data.downloads?
      `${data.downloads.stale?'同步延迟 · ':''}GitHub 数据更新于 ${new Date(data.downloads.checked_at*1000).toLocaleString('zh-CN')}`:
      '尚未取得 GitHub 数据；使用统计仍正常显示。';
    $('versions').replaceChildren(...data.versions.map(item=>{
      const row=document.createElement('div');row.className='version';row.append(cell(item.channel==='source'?'源码上报协议 '+item.version+'（不是应用版本）':'构建 '+item.version,'span'),cell(number(item.count)+' 台','span'));return row;
    }));
    if (!data.versions.length) $('versions').append(cell('还没有版本数据。', 'p'));
    $('assets').replaceChildren(...(data.downloads?.assets||[]).map(item=>{
      const row=document.createElement('tr');row.append(cell(item.name),cell(item.release),cell(number(item.count)));return row;
    }));
    const days=Array.from({length:30},(_,i)=>new Date((data.as_of-(29-i)*86400)*1000).toLocaleDateString('sv-SE',{timeZone:'Asia/Shanghai'}));
    const started=data.activity_history_since?new Date(data.activity_history_since*1000).toLocaleDateString('sv-SE',{timeZone:'Asia/Shanghai'}):null;
    const clean=data.application_clean_since?new Date(data.application_clean_since*1000):null;
    const channels=(data.channels||[]).map(item=>({source:'源码安装',package:'安装包',unknown:'历史未区分'}[item.channel]||'其他')+' '+number(item.count)).join('、');
    $('application-coverage').textContent='新版默认开启，可在应用中关闭；仅覆盖成功上报的安装标识；30 天来源：'+(channels||'暂无记录')+'。未上报使用无法补采。';
    $('application-quality').textContent=clean?`新口径起点：${clean.toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}（北京时间）；起点当天仅统计此后采样，之前的数据可能包含自动化测试。`:'历史数据可能包含自动化测试；新口径起点尚未设置。';
    const counts=new Map(data.days.map(item=>[item.day,item.count]));
    const maximum=Math.max(1,...data.days.map(item=>item.count));
    $('activity').replaceChildren(...days.map(day=>{
      const bar=document.createElement('div'), count=counts.get(day)||0;
      bar.className='bar';bar.style.height=Math.max(1,count/maximum*100)+'%';
      bar.title=`${day} · ${!started||day<started?'未采集':number(count)+' 台'}`;bar.setAttribute('aria-label',bar.title);return bar;
    }));
    $('activity').hidden=data.days.length===0;
    $('empty').hidden=data.days.length>0;
    $('empty').textContent='北京时间每日记录从修复上线后开始；旧 UTC 记录保留在下方，历史上报仍计入 30 天总数。';
    $('legacy-activity').textContent=(data.legacy_days||[]).map(row=>`${row.day}：${number(row.count)} 台`).join('；')||'暂无历史记录';
  } catch(error) { if(document.body.dataset.view==='application')$('status').textContent=error.message; }
  finally { loading=false; $('refresh').disabled=false; }
}
$('refresh').addEventListener('click',refresh);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
setInterval(refresh,30000);
refresh();

$('logout').addEventListener('click',async()=>{ const result=await fetch('/api/logout',{method:'POST'}); if(result.ok)location.replace('/login'); });

selectView();
