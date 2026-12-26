(() => {
'use strict';

const $ = id => document.getElementById(id);
const number = new Intl.NumberFormat('zh-CN').format;
const date = new Intl.DateTimeFormat('zh-CN', {timeZone:'Asia/Shanghai', dateStyle:'medium'}).format;
const dateTime = new Intl.DateTimeFormat('zh-CN', {timeZone:'Asia/Shanghai', dateStyle:'medium', timeStyle:'short'}).format;
const clock = new Intl.DateTimeFormat('zh-CN', {timeZone:'Asia/Shanghai', hour:'2-digit', minute:'2-digit', hourCycle:'h23'}).format;
const shanghaiDay = new Intl.DateTimeFormat('sv-SE', {timeZone:'Asia/Shanghai'}).format;
const labels = {
  all:'全部设备', home:'首页 / 历史未区分页面', cases:'案件管理', knowledge:'知识与阅读',
  office:'邮箱与发票', updates:'更新日志', install:'首页安装介绍', 'download-guide':'下载与安装指引',
  questions:'常见问题', download:'下载区 / 历史下载页', 'platform-downloads':'版本选择',
  watch:'功能介绍视频', film:'视频播放区', chapters:'按功能观看', 'agent-install':'AI 辅助源码安装',
  arm:'macOS · Apple 芯片', intel:'macOS · Intel', windows:'Windows', mac:'Mac 安装指令',
  quark:'夸克网盘', github:'GitHub', unknown:'历史 / 未区分渠道', desktop:'电脑', mobile:'手机',
  tablet:'平板', codex:'Codex', deepseek:'DeepSeek Harness', workbuddy:'WorkBuddy（腾讯）',
  doubao:'豆包（桌面版）', qwen:'千问办公', lingma:'通义灵码', trae:'TRAE',
  '直接访问 / 未知':'直接访问或来源不明'
};
const legacyChapterTitles = {'00':'全局总览','01':'案件管理系统','02':'自动化立案','03':'文书合集','04':'知识库与笔记','05':'法答网精选答问','06':'本地工作空间','07':'自由扩展'};
const chapterTitles = {
  intro:'片头', 'case-create':'从材料建立案件', 'case-timeline':'案件事实时间轴',
  'case-evidence':'核对关联原文', 'case-research':'案件研究与 AI 增强', 'case-citation':'依据追溯原文',
  'report-export':'导出 Word 报告', reminders:'司法短信与日历', shortcuts:'快捷键设置',
  'workspace-ai':'工作台与 AI 助手', 'auto-filing':'一张网自动立案', outro:'片尾'
};
const fixedTargets = {
  copy_targets:['mac','windows'], tab_targets:['arm','intel','windows'],
  chapter_targets:Object.keys(chapterTitles),
  assistant_targets:['workbuddy','codex','deepseek','doubao','qwen','lingma','trae']
};
const dimensions = {
  sources:'访问来源', countries:'国家与地区', regions:'地区细分', devices:'访问设备',
  systems:'操作系统', browsers:'浏览器', sections:'内容区块', landings:'最先打开的页面',
  downloads:'旧安装包系统', channels:'旧安装包渠道', copy_targets:'点击复制的指令',
  tab_targets:'切换到的安装系统', chapter_targets:'点击的视频章节', assistant_targets:'点击的 AI 助手入口'
};
const downloadTargets = ['arm','intel','windows'];
const metricIds = ['pageviews','visitors','sessions','clicks','copy_successes','copies','video_plays','chapter_seeks','assistant_clicks'];
const element = key => 'web-' + key.replace(/_/g, '-');
let days = 30;
let device = 'all';
let request = null;
let pollTimer;
let current = null;

function node(tag, text = '', className = '') {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = className;
  return el;
}

function label(value) {
  if (/^[A-Z]{2}$/.test(value)) return new Intl.DisplayNames(['zh-CN'], {type:'region'}).of(value);
  return Object.hasOwn(labels,value) ? labels[value] : value;
}

function valueLabel(key, value) {
  if (key === 'chapter_targets') {
    if (Object.hasOwn(chapterTitles,value)) return chapterTitles[value];
    return Object.hasOwn(legacyChapterTitles,value) ? `历史 ${value} · ${legacyChapterTitles[value]}` : `章节 ${value}`;
  }
  if (key === 'copy_targets' && value === 'windows') return 'Windows 安装指令';
  return label(value);
}

function dimensionRows(key, rows) {
  const targets = key === 'downloads' ? downloadTargets : fixedTargets[key];
  if (!targets) return rows;
  const map = new Map(rows.map(row => [row.label,row]));
  return [
    ...targets.map(target => map.get(target) || {label:target,count:0,visitors:0}),
    ...rows.filter(row => !targets.includes(row.label))
  ];
}

function renderRows(key, rows) {
  const values = dimensionRows(key,rows);
  const target = $(element(key));
  if (!values.length) {
    target.replaceChildren(node('p','所选范围内暂无记录。','empty-state'));
    return;
  }
  const maximum = Math.max(1,...values.map(row => row.count));
  target.replaceChildren(...values.map(row => {
    const item = node('div','','metric-row');
    const head = node('div');
    const count = row.visitors === undefined
      ? `${number(row.count)} 次`
      : `${number(row.count)} 次 · ${number(row.visitors)} 个访客`;
    head.append(node('span',valueLabel(key,row.label),'metric-label'),node('span',count,'metric-count'));
    const meter = node('meter','','metric-meter');
    meter.max = maximum;
    meter.value = row.count;
    meter.setAttribute('aria-hidden','true');
    item.append(head,meter);
    return item;
  }));
}

function renderDownloads(rows) {
  const total = rows.reduce((sum,row) => sum+row.count,0);
  $('web-downloads').replaceChildren(...dimensionRows('downloads',rows).map(row => {
    const tr = node('tr');
    const heading = node('th',label(row.label));
    heading.scope = 'row';
    tr.append(heading,node('td',number(row.count)),node('td',number(row.visitors)),node('td',total ? (row.count/total*100).toFixed(1)+'%' : '—'));
    return tr;
  }));
}

function dailyRows(data) {
  const trend = new Map(data.trend.map(row => [row.day,row]));
  const interactions = new Map((data.interaction_trend || []).map(row => [row.day,row.count]));
  const firstDay = data.started_at ? shanghaiDay(data.started_at*1000) : null;
  return Array.from({length:data.days},(_,i) => {
    const day = shanghaiDay((data.start+i*86400)*1000);
    const row = trend.get(day);
    return {
      day, collected:!!firstDay && day >= firstDay,
      pageviews:row?.pageviews ?? 0, visitors:row?.visitors ?? 0, clicks:row?.clicks ?? 0,
      interactions:interactions.get(day) ?? 0
    };
  });
}

function hourRows(data) {
  const counts = new Map(data.hours.map(row => [Number(row.label),row.count]));
  // start is Shanghai midnight. Each hour only needs one occurrence in the
  // collection window, including a partial first or last hour.
  const collected = new Set();
  if (data.started_at) {
    const first = Math.floor((Math.max(data.start,data.started_at)-data.start)/3600);
    const last = Math.floor((data.as_of-data.start)/3600);
    for (let slot = first; slot <= Math.min(first+23,last); slot++) collected.add(slot%24);
  }
  return Array.from({length:24},(_,hour) => ({
    label:String(hour).padStart(2,'0')+':00', count:counts.get(hour) ?? 0, collected:collected.has(hour)
  }));
}

function renderTrend(rows) {
  const shortDate = day => day.slice(5).replace('-','/');
  const labels = [...new Set([0,Math.floor(rows.length/2),rows.length-1])].map(i => shortDate(rows[i].day));
  window.renderStellaStatChart($('web-trend-chart'),rows.map(row => ({
    label:shortDate(row.day),title:row.day,count:row.pageviews,collected:row.collected,
    values:[`浏览量 ${number(row.pageviews)} 次`,`去重访客 ${number(row.visitors)} 个`,
      `旧安装包点击 ${number(row.clicks)} 次`,`互动（不含复制成功） ${number(row.interactions)} 次`]
  })),labels,{peakLabel:'单日最高浏览量',unit:'次',emptyText:'所选范围内没有页面浏览记录。'});
  $('web-trend').replaceChildren(...rows.slice().reverse().map(row => {
    const tr = node('tr');
    const heading = node('th',row.day);
    heading.scope = 'row';
    const counts = row.collected
      ? [row.pageviews,row.visitors,row.clicks,row.interactions].map(number)
      : ['未采集','—','—','—'];
    tr.append(heading,...counts.map(count => node('td',count)));
    return tr;
  }));
}

function renderHours(rows) {
  const target = $('web-hours');
  if (!target.children.length) {
    const details = node('details','','inline-details');
    const tableWrap = node('div','','table trend-table');
    tableWrap.tabIndex = 0;
    tableWrap.setAttribute('role','region');
    tableWrap.setAttribute('aria-label','各时段的浏览次数');
    const table = node('table'), head = node('thead'), header = node('tr');
    for (const text of ['时段（北京时间）','浏览量']) {
      const th = node('th',text);
      th.scope = 'col';
      header.append(th);
    }
    head.append(header);
    const body = node('tbody');
    body.id = 'web-hour-values';
    table.append(head,body);
    tableWrap.append(table);
    details.append(node('summary','查看每小时数字'),tableWrap);
    target.append(node('div'),details);
  }
  const [plot] = target.children;
  const plotRows = rows.map(row => ({ ...row, title:row.label+'–'+row.label.replace(':00',':59'),
    values:[`浏览量 ${number(row.count)} 次`] }));
  window.renderStellaStatChart(plot,plotRows,['00:00','06:00','12:00','18:00','23:00'],{
    peakLabel:'浏览量最高的时段',unit:'次',emptyText:'所选范围内没有页面浏览记录。'
  });
  $('web-hour-values').replaceChildren(...rows.map(row => {
    const tr = node('tr');
    const th = node('th',row.label+'–'+row.label.replace(':00',':59'));
    th.scope = 'row';
    tr.append(th,node('td',row.collected ? number(row.count) : '未采集'));
    return tr;
  }));
}

function periodText(data) {
  const start = shanghaiDay(data.start*1000);
  const end = shanghaiDay(data.as_of*1000);
  const dates = data.days === 1 ? date(data.start*1000)
    : start.replaceAll('-','.') + ' – ' + (start.slice(0,4) === end.slice(0,4) ? end.slice(5) : end).replaceAll('-','.');
  const range = `${dates} · 北京时间 · ${label(data.device)}`;
  if (!data.started_at) return range+'。尚未收到访问记录。';
  if (data.started_at > data.start) return range+`。官网统计始于 ${dateTime(data.started_at*1000)}。`;
  return range;
}

function copySuccessCount(data) {
  return data.started_at && Number.isSafeInteger(data.copy_successes) ? data.copy_successes : null;
}

function showData(data) {
  // Validate before mutating the last good view. Export uses that same snapshot.
  const totals = ['as_of','start','pageviews','visitors','sessions','recent_visitors','download_visitors','clicks'];
  if (!totals.every(key => Number.isFinite(data[key])) ||
      !Array.isArray(data.trend) || !Array.isArray(data.hours) ||
      Object.keys(dimensions).some(key => data[key] != null && (!Array.isArray(data[key]) ||
        data[key].some(row => typeof row?.label !== 'string' || !Number.isFinite(row.count))))) {
    throw new Error('incomplete_website_summary');
  }
  const period = periodText(data);
  const daily = dailyRows(data);
  const hourly = hourRows(data);
  for (const key of metricIds) {
    const count = key === 'copy_successes' ? copySuccessCount(data) : data[key];
    const field = $(element(key));
    field.textContent = count == null ? '—' : number(count);
    if (count == null) field.dataset.empty = '';
    else delete field.dataset.empty;
  }
  $('web-conversion').textContent = `涉及 ${number(data.download_visitors)} 个去重访客`;
  $('web-recent').textContent = `近 5 分钟记录到 ${number(data.recent_visitors)} 个访客`;
  $('web-recent').title = '受当前日期和设备筛选限制，浏览或互动均计入';
  $('website-empty').hidden = data.visitors > 0;
  renderTrend(daily);
  renderHours(hourly);
  for (const key of Object.keys(dimensions)) {
    if (key === 'downloads') renderDownloads(data[key] || []);
    else renderRows(key,data[key] || []);
  }
  $('website-data').hidden = false;
  $('website-export').disabled = false;
  $('website-period').dataset.state = 'ready';
  if ($('website-period').textContent !== period) $('website-period').textContent = period;
}

function visible() {
  return !document.hidden && document.body.dataset.view === 'website';
}

function cancelRequest() {
  if (!request) return;
  const previous = request;
  request = null;
  previous.abort();
}

async function refresh() {
  if (!visible() || request) return;
  const controller = new AbortController();
  request = controller;
  let timedOut = false;
  const timeout = setTimeout(() => {
    timedOut = true;
    controller.abort();
  },15000);
  const period = $('website-period');
  if (!current) period.textContent = '正在读取所选范围…';
  else if (period.dataset.state === 'error') period.textContent = periodText(current);
  period.dataset.state = 'loading';
  window.StellaAdmin.setStatus('website','读取中…','loading');
  try {
    const response = await fetch(`/api/website?days=${days}&device=${device}`,{cache:'no-store',signal:controller.signal});
    if (request !== controller) return;
    if (response.status === 401) { window.StellaAdmin.showLogin(); return; }
    if (!response.ok) throw new Error('website_read_failed');
    const data = await response.json();
    if (request !== controller) return;
    if (data.days !== days || data.device !== device) throw new Error('website_filter_mismatch');
    showData(data);
    current = data;
    window.StellaAdmin.setStatus('website','已更新 · '+clock(data.as_of*1000),'ready');
  } catch {
    if (request !== controller) return;
    const reason = timedOut ? '读取超时。' : '暂时无法读取官网数据。';
    $('website-period').dataset.state = 'error';
    $('website-period').textContent = reason+(current
      ? `当前显示 ${dateTime(current.as_of*1000)} 成功读取的数据，可点击“刷新”重试。`
      : '请点击“刷新”重试。');
    window.StellaAdmin.setStatus('website','读取失败','error');
  } finally {
    clearTimeout(timeout);
    if (request === controller) request = null;
  }
}

for (const attr of ['days','device']) {
  const buttons = document.querySelectorAll('[data-'+attr+']');
  for (const button of buttons) {
    button.addEventListener('click',() => {
      if (button.getAttribute('aria-pressed') === 'true') return;
      if (attr === 'days') days = Number(button.dataset.days);
      else device = button.dataset.device;
      for (const other of buttons) other.setAttribute('aria-pressed',String(other === button));
      current = null;
      $('website-data').hidden = true;
      $('website-export').disabled = true;
      cancelRequest();
      refresh();
    });
  }
}

function csvRows(data) {
  const rows = [
    ['统计范围（北京时间）',dateTime(data.start*1000),dateTime(data.as_of*1000)],
    ['访问设备',label(data.device)],
    ['官网开始采集时间',data.started_at ? dateTime(data.started_at*1000) : '未采集'],
    ['明细范围','访问来源、国家与地区、地区细分各列出浏览量前 20 项'],
    [],
    ['访问汇总','数量'],
    ['页面浏览次数',data.pageviews],['去重访客数',data.visitors],['访问会话数',data.sessions],
    ['旧安装包点击次数',data.clicks],['点击旧安装包的访客数',data.download_visitors],
    [],
    ['日期（北京时间）','页面浏览','去重访客','旧安装包点击','官网互动（不含复制成功）'],
    ...dailyRows(data).map(row => row.collected
      ? [row.day,row.pageviews,row.visitors,row.clicks,row.interactions]
      : [row.day,'未采集']),
    [],
    ['时刻（北京时间）','页面浏览'],
    ...hourRows(data).map(row => [row.label,row.collected ? row.count : '未采集']),
    [],
    ['互动汇总','次数'],
    ['点击复制安装指令（含失败）',data.copies],
    ['确认复制成功（自支持该统计起）',copySuccessCount(data) ?? '未采集'],
    ['切换安装系统',data.tabs],['介绍视频播放',data.video_plays],
    ['视频章节点击',data.chapter_seeks],['AI 助手入口点击',data.assistant_clicks]
  ];
  for (const [key,title] of Object.entries(dimensions)) {
    rows.push([], [title,'次数','去重访客']);
    for (const row of dimensionRows(key,data[key] || [])) {
      rows.push([valueLabel(key,row.label),row.count,row.visitors]);
    }
  }
  return rows;
}

function quoteCsv(value) {
  let text = String(value ?? '');
  if (/^\s*[=+\-@]|^[\t\r\n]/.test(text)) text = "'"+text;
  return '"'+text.replace(/"/g,'""')+'"';
}

$('website-export').addEventListener('click',() => {
  if (!current) return;
  const csv = csvRows(current).map(row => row.map(quoteCsv).join(',')).join('\r\n');
  const blob = new Blob(['\ufeff',csv],{type:'text/csv;charset=utf-8'});
  const url = URL.createObjectURL(blob);
  const link = node('a');
  link.href = url;
  link.download = `Stella-官网统计-${current.days}天-${label(current.device)}.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url),1000);
});

function refreshVisibleView() {
  if (visible()) {
    refresh();
    pollTimer ??= setInterval(refresh,120000);
  } else {
    clearInterval(pollTimer);
    pollTimer = undefined;
    cancelRequest();
  }
}
$('refresh').addEventListener('click',refresh);
document.addEventListener('apex:admin-view',refreshVisibleView);
document.addEventListener('visibilitychange',refreshVisibleView);
refreshVisibleView();
})();
