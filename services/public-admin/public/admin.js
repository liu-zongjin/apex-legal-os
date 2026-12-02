(() => {
  'use strict';

  const byId = id => document.getElementById(id);
  const formatter = new Intl.NumberFormat('zh-CN');
  const shanghai = 'Asia/Shanghai';
  const clock = new Intl.DateTimeFormat('zh-CN', { timeZone: shanghai, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  const when = new Intl.DateTimeFormat('zh-CN', { timeZone: shanghai, year: 'numeric', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  const formatDay = seconds => new Date((seconds + 28800) * 1000).toISOString().slice(0, 10);
  const formatNumber = value => Number.isFinite(value) ? formatter.format(value) : '—';
  const sourceArchive = byId('application-source');
  const sourcePageSize = 30;
  let applicationRequest, sourceRequest;
  let sourceHistory, sourceRows = [], sourcePage = 0;
  let hasSummary = false;

  function node(tag, text, className = '') {
    const item = document.createElement(tag);
    item.textContent = text;
    if (className) item.className = className;
    return item;
  }

  function tableRow(values) {
    const row = document.createElement('tr');
    const heading = node('th', values[0]);
    heading.scope = 'row';
    row.append(heading, ...values.slice(1).map(value => node('td', value)));
    return row;
  }

  function emptyTable(message, columns) {
    const row = document.createElement('tr');
    const cell = node('td', message);
    cell.colSpan = columns;
    row.append(cell);
    return row;
  }

  function metricRow(label, value, maximum, unit = '个') {
    const item = node('div', '', 'metric-row');
    const title = document.createElement('div');
    title.append(node('span', label, 'metric-label'), node('span', formatNumber(value) + ' ' + unit, 'metric-count'));
    item.append(title);
    if (maximum > 0) {
      const meter = document.createElement('meter');
      meter.max = maximum;
      meter.value = value;
      meter.className = 'metric-meter';
      meter.setAttribute('aria-hidden', 'true');
      item.append(meter);
    }
    return item;
  }

  function score(id, value) {
    const item = byId(id);
    item.textContent = formatNumber(value);
    item.toggleAttribute('data-empty', !Number.isFinite(value));
  }

  function active() {
    return document.body.dataset.view === 'application' && !document.hidden;
  }

  async function read(path, controller) {
    const timer = setTimeout(() => controller.abort('timeout'), 15000);
    try {
      const response = await fetch(path, { cache: 'no-store', signal: controller.signal });
      if (response.status === 401) {
        if (active()) window.StellaAdmin.showLogin();
        return null;
      }
      if (!response.ok) throw new Error('request_failed');
      return await response.json();
    } finally {
      clearTimeout(timer);
    }
  }

  function renderActivity(data) {
    const counts = new Map(data.days.map(item => [item.day, item.count]));
    const started = data.activity_history_since ? formatDay(data.activity_history_since) : null;
    const days = Array.from({ length: 30 }, (_, index) => formatDay(data.as_of - (29 - index) * 86400));
    const chart = byId('activity');
    const chartTable = byId('activity-table');
    const showActivity = Boolean(started);
    chart.hidden = !showActivity;
    chartTable.hidden = !showActivity;
    byId('empty').hidden = showActivity;
    if (!showActivity) return;

    const values = days.map(day => {
      const count = counts.get(day) ?? 0;
      return { day, title: day, label: day.slice(5).replace('-', '/'), count, collected: day >= started, values: ['上报安装标识 ' + formatNumber(count) + ' 个'] };
    });
    window.renderStellaStatChart(chart, values, [values[0].label, values[14].label, values.at(-1).label + '（今天）'], {
      peakLabel: '单日最高', unit: '个安装标识', emptyText: '近 30 天没有保存到活跃记录。',
    });
    byId('activity-days').replaceChildren(...values.slice().reverse().map(item =>
      tableRow([item.day, item.collected ? formatNumber(item.count) : '未采集'])));
  }

  function renderSummary(data) {
    score('today-active', data.today_active);
    score('active-six-hours', data.online);
    score('active_month', data.active_month);
    score('installations', data.installations);
    score('downloads', data.downloads?.total);
    const systems = new Map((data.systems || []).map(item => [item.system, item.count]));
    const deviceSystems = [['mac', 'macOS'], ['windows', 'Windows'], ['unknown', '无法识别']];
    byId('device-systems').replaceChildren(...deviceSystems.map(([key, label]) =>
      metricRow(label, systems.get(key) ?? 0, data.active_month)));
    const channelLabels = { source: '源码安装', package: '安装包', unknown: '来源未记录' };
    const channels = (data.channels || []).map(item => (channelLabels[item.channel] || '其他') + ' ' + formatNumber(item.count));
    byId('application-coverage').textContent = channels.length ? '近 30 天的安装来源 · ' + channels.join('、') : '近 30 天暂无安装来源记录。';

    byId('application-quality').textContent = data.application_clean_since
      ? '从 ' + when.format(data.application_clean_since * 1000) + '（北京时间）起，已隔离已知自动化测试。此前数据可能包含测试，仍会影响累计和近 30 天数字。'
      : '历史数据可能包含自动化测试，目前没有可用的隔离起点。';
    renderActivity(data);

    const versions = data.versions.map(item => {
      const row = node('div', '', 'version');
      row.append(node('span', item.channel === 'source' ? '源码统计格式 ' + item.version : '应用构建编号 ' + item.version),
        node('span', formatNumber(item.count) + ' 个'));
      return row;
    });
    byId('versions').replaceChildren(...(versions.length ? versions : [node('p', '暂无上报版本记录。', 'empty-state')]));
    const downloads = data.downloads ? data.downloads.assets.map(item => tableRow([item.name, item.release, formatNumber(item.count)])) : [];
    byId('assets').replaceChildren(...(downloads.length ? downloads : [emptyTable('暂无安装包明细。', 3)]));
    byId('download-status').textContent = data.downloads
      ? (data.downloads.stale ? '同步延迟，以下为上次结果。' : '') + 'GitHub 数据同步于 ' + when.format(data.downloads.checked_at * 1000) + '（北京时间）。'
      : '尚未取得 GitHub 请求数据。';
    byId('legacy-activity').textContent = (data.legacy_days || []).map(row => row.day + ' · ' + formatNumber(row.count) + ' 个').join('，') || '暂无历史记录。';
    const healthLabels = {
      accepted: '已接收请求（旧记录）', sampled: '已保存的上报记录', rate_limited: '超出接收频率（历史记录）',
      invalid_event: '上报内容格式错误', json_required: '内容类型不受支持（历史记录）', too_large: '内容超过限制',
      method_not_allowed: '请求方式不受支持（历史记录）', storage_failure: '保存失败',
    };
    const health = (data.telemetry_health || []).map(item => node('p',
      (healthLabels[item.outcome] || '其他接收结果') + ' · ' + formatNumber(item.count) + ' 次，最后记录于 ' + when.format(item.last_at * 1000)));
    byId('telemetry-health').replaceChildren(...(health.length ? health : [node('p', '暂无上报接收记录。')]));
  }

  async function refresh() {
    if (!active() || applicationRequest) return;
    const controller = applicationRequest = new AbortController();
    window.StellaAdmin.setStatus('application', '正在更新…', 'loading');
    try {
      const data = await read('/api/summary', controller);
      if (!data || controller.signal.aborted) return;
      renderSummary(data);
      hasSummary = true;
      byId('application-data').hidden = false;
      byId('application-feedback').hidden = true;
      window.StellaAdmin.setStatus('application', '已更新 · ' + clock.format(data.as_of * 1000), 'ready');
    } catch {
      if (applicationRequest !== controller) return;
      const feedback = byId('application-feedback');
      feedback.textContent = hasSummary ? '更新失败，当前显示上次成功读取的数据。可以点“刷新”重试。' : '暂时读不到应用统计。请点“刷新”重试。';
      feedback.dataset.state = 'error';
      feedback.hidden = false;
      window.StellaAdmin.setStatus('application', '读取失败', 'error');
    } finally {
      if (applicationRequest === controller) applicationRequest = undefined;
    }
  }

  function renderSourcePage() {
    const start = sourcePage * sourcePageSize;
    byId('source-days').replaceChildren(...(sourceRows.length ? sourceRows.slice(start, start + sourcePageSize).map(row =>
      tableRow([row.day, formatNumber(row.views), formatNumber(row.view_uniques), formatNumber(row.clones), formatNumber(row.clone_uniques)]))
      : [emptyTable('尚无已同步的逐日记录。', 5)]));
    byId('source-pages').hidden = sourceRows.length <= sourcePageSize;
    byId('source-prev').disabled = sourcePage === 0;
    byId('source-next').disabled = start + sourcePageSize >= sourceRows.length;
    byId('source-page').textContent = '第 ' + (sourcePage + 1) + ' / ' + Math.ceil(sourceRows.length / sourcePageSize) + ' 页';
  }

  async function refreshSource() {
    if (!active() || !sourceArchive.open || sourceRequest) return;
    const controller = sourceRequest = new AbortController();
    const status = byId('source-traffic');
    const button = byId('refresh-source');
    button.disabled = true;
    status.textContent = '正在读取仓库流量…';
    try {
      const history = await read('/api/source-traffic', controller);
      if (controller.signal.aborted) return;
      if (!history) {
        status.textContent = '尚无仓库流量快照。';
        return;
      }
      sourceHistory = history;
      sourcePage = 0;
      const daily = new Map(history.days.map(row => [row.day, { ...row }]));
      const dates = new Set();
      for (const key of ['views', 'clones']) {
        for (const item of history[key][key]) {
          const day = item.timestamp.slice(0, 10);
          dates.add(day);
          const record = daily.get(day) || { day };
          record[key] = item.count;
          record[key === 'views' ? 'view_uniques' : 'clone_uniques'] = item.uniques;
          daily.set(day, record);
        }
      }
      sourceRows = Array.from(daily.values()).sort((a, b) => b.day.localeCompare(a.day));
      const snapshotDays = Array.from(dates).sort();
      const age = Date.now() / 1000 - history.updated_at;
      status.textContent = (age > 36 * 3600 ? '同步延迟，以下为上次快照。' : '') +
        (snapshotDays.length ? snapshotDays[0] + ' 至 ' + snapshotDays.at(-1) + '（UTC）。' : '最近快照没有逐日日期。') +
        '浏览 ' + formatNumber(history.views.count) + ' 次（去重访客 ' + formatNumber(history.views.uniques) + '），' +
        '获取源码 ' + formatNumber(history.clones.count) + ' 次（去重来源 ' + formatNumber(history.clones.uniques) + '）。' +
        '同步于 ' + when.format(history.updated_at * 1000) + '（北京时间）。';
      renderSourcePage();
      for (const [id, items, key] of [['source-referrers', history.referrers, 'referrer'], ['source-paths', history.paths, 'path']]) {
        byId(id).replaceChildren(...(items.length
          ? items.map(item => metricRow(item[key], item.count, 0, '次'))
          : [node('p', '暂无记录。', 'empty-state')]));
      }
      byId('source-detail').hidden = false;
    } catch {
      if (sourceRequest === controller) status.textContent = sourceHistory ? '更新失败，保留上次成功读取的记录。' : '读取失败，可以点下方按钮重试。';
    } finally {
      if (sourceRequest === controller) {
        sourceRequest = undefined;
        button.disabled = false;
      }
    }
  }

  function checkVisibility() {
    if (active()) {
      refresh();
      if (sourceArchive.open && !sourceHistory) refreshSource();
      return;
    }
    const oldApplication = applicationRequest;
    const oldSource = sourceRequest;
    applicationRequest = sourceRequest = undefined;
    oldApplication?.abort();
    oldSource?.abort();
    byId('refresh-source').disabled = false;
  }

  byId('refresh').addEventListener('click', refresh);
  byId('refresh-source').addEventListener('click', refreshSource);
  sourceArchive.addEventListener('toggle', () => {
    if (sourceArchive.open && !sourceHistory) refreshSource();
  });
  byId('source-prev').addEventListener('click', () => { sourcePage -= 1; renderSourcePage(); });
  byId('source-next').addEventListener('click', () => { sourcePage += 1; renderSourcePage(); });
  document.addEventListener('apex:admin-view', checkVisibility);
  document.addEventListener('visibilitychange', checkVisibility);
  setInterval(refresh, 30000);
  checkVisibility();
})();
