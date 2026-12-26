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
  let applicationRequest, sourceRequest, pollTimer;
  let sourceSummary = '', sourceRows = [], sourcePage = 0;
  let lastSummaryAt;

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
      if (controller.signal.aborted) return;
      if (response.status === 401) {
        if (active()) window.StellaAdmin.showLogin();
        return;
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
    // Reject an incomplete response before mixing new cards with the previous chart.
    if (!data || ![data.as_of, data.today_active, data.online, data.active_month, data.installations].every(Number.isFinite)
        || ![data.days, data.systems, data.versions, data.channels ?? [], data.legacy_days ?? [], data.telemetry_health ?? []]
          .every(rows => Array.isArray(rows) && rows.every(row => Number.isFinite(row?.count)))
        || (data.downloads && (!Array.isArray(data.downloads.assets) || !Number.isFinite(data.downloads.checked_at)))) {
      throw new Error('invalid_summary');
    }
    score('today-active', data.today_active);
    score('active-six-hours', data.online);
    score('active_month', data.active_month);
    score('installations', data.installations);
    score('downloads', data.downloads?.total);
    const systems = new Map(data.systems.map(item => [item.system, item.count]));
    const deviceSystems = [['mac', 'macOS'], ['windows', 'Windows'], ['unknown', '无法识别']];
    byId('device-systems').replaceChildren(...deviceSystems.map(([key, label]) =>
      metricRow(label, systems.get(key) ?? 0, data.active_month)));
    const channelLabels = { source: '源码安装', package: '安装包', unknown: '来源未记录' };
    const channels = (data.channels || []).map(item => (channelLabels[item.channel] || '其他') + ' ' + formatNumber(item.count));
    byId('application-coverage').textContent = channels.length ? '近 30 天的安装来源 · ' + channels.join('、') : '近 30 天暂无安装来源记录。';

    const includesEarlierSamples = data.as_of - 30 * 86400 < data.application_clean_since;
    byId('application-quality').textContent = data.application_clean_since
      ? '从 ' + when.format(data.application_clean_since * 1000) + '（北京时间）起，已隔离已知自动化测试。此前测试可能影响累计' +
        (includesEarlierSamples ? '和近 30 天' : '') + '数据。'
      : '历史数据可能包含自动化测试，目前没有可用的隔离起点。';
    renderActivity(data);

    const versions = data.versions.map(item => {
      const row = node('div', '', 'version');
      const label = item.channel === 'source' ? '源码统计格式' : item.channel === 'package' ? '应用构建编号' : '来源未记录';
      row.append(node('span', label + ' ' + item.version), node('span', formatNumber(item.count) + ' 个'));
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
      if (data === undefined || controller.signal.aborted) return;
      renderSummary(data);
      lastSummaryAt = when.format(data.as_of * 1000);
      byId('application-data').hidden = false;
      byId('application-feedback').hidden = true;
      window.StellaAdmin.setStatus('application', '已更新 · ' + clock.format(data.as_of * 1000), 'ready');
    } catch {
      if (applicationRequest !== controller) return;
      const feedback = byId('application-feedback');
      feedback.textContent = lastSummaryAt ? '更新失败，当前显示 ' + lastSummaryAt + '（北京时间）的数据。请点“刷新”重试。' : '暂时读不到应用统计。请点“刷新”重试。';
      feedback.dataset.state = 'error';
      feedback.hidden = false;
      window.StellaAdmin.setStatus('application', '读取失败', 'error');
    } finally {
      if (applicationRequest === controller) applicationRequest = undefined;
    }
  }

  function renderSourcePage() {
    const pageCount = Math.max(1, Math.ceil(sourceRows.length / sourcePageSize));
    sourcePage = Math.min(sourcePage, pageCount - 1);
    const start = sourcePage * sourcePageSize;
    byId('source-days').replaceChildren(...(sourceRows.length ? sourceRows.slice(start, start + sourcePageSize).map(row =>
      tableRow([row.day, formatNumber(row.views), formatNumber(row.view_uniques), formatNumber(row.clones), formatNumber(row.clone_uniques)]))
      : [emptyTable('尚无已同步的逐日记录。', 5)]));
    byId('source-pages').hidden = sourceRows.length <= sourcePageSize;
    byId('source-prev').disabled = sourcePage === 0;
    byId('source-next').disabled = start + sourcePageSize >= sourceRows.length;
    byId('source-page').textContent = '第 ' + (sourcePage + 1) + ' / ' + pageCount + ' 页';
  }

  function seriesRange(rows) {
    const dates = rows.map(row => row.timestamp.slice(0, 10)).sort();
    if (!dates.length) return '无逐日记录';
    if (dates.length === 1) return dates[0] + ' UTC';
    return dates[0] + ' 至 ' + dates.at(-1) + '，共 ' + dates.length + ' 天（UTC）';
  }

  function cancelSource() {
    if (!sourceRequest) return;
    sourceRequest.abort();
    sourceRequest = undefined;
    byId('refresh-source').disabled = false;
    byId('source-traffic').textContent = sourceSummary;
  }

  async function refreshSource() {
    if (!active() || !sourceArchive.open || sourceRequest) return;
    const controller = sourceRequest = new AbortController();
    const status = byId('source-traffic');
    const button = byId('refresh-source');
    button.disabled = true;
    status.textContent = '正在读取仓库流量…' + sourceSummary;
    try {
      const history = await read('/api/source-traffic', controller);
      if (controller.signal.aborted || history === undefined) return;
      if (history === null) {
        sourceSummary = '';
        sourceRows = [];
        sourcePage = 0;
        byId('source-detail').hidden = true;
        status.textContent = '尚无仓库流量快照。';
        return;
      }
      const daily = new Map(history.days.map(row => [row.day, { ...row }]));
      for (const key of ['views', 'clones']) {
        for (const item of history[key][key]) {
          const day = item.timestamp.slice(0, 10);
          const record = daily.get(day) || { day };
          record[key] = item.count;
          record[key === 'views' ? 'view_uniques' : 'clone_uniques'] = item.uniques;
          daily.set(day, record);
        }
      }
      const age = Date.now() / 1000 - history.updated_at;
      // GitHub reports two independent series; a missing date is not a zero.
      sourceSummary = (age > 36 * 3600 ? '同步延迟，以下为上次快照。' : '') +
        '浏览 ' + formatNumber(history.views.count) + ' 次（去重访客 ' + formatNumber(history.views.uniques) + '），' + seriesRange(history.views.views) + '。' +
        '获取源码 ' + formatNumber(history.clones.count) + ' 次（去重来源 ' + formatNumber(history.clones.uniques) + '），' + seriesRange(history.clones.clones) + '。' +
        '同步于 ' + when.format(history.updated_at * 1000) + '（北京时间）。';
      status.textContent = sourceSummary;
      sourceRows = Array.from(daily.values()).sort((a, b) => b.day.localeCompare(a.day));
      renderSourcePage();
      for (const [id, items, key] of [['source-referrers', history.referrers, 'referrer'], ['source-paths', history.paths, 'path']]) {
        byId(id).replaceChildren(...(items.length
          ? items.map(item => metricRow(item[key], item.count, 0, '次'))
          : [node('p', '暂无记录。', 'empty-state')]));
      }
      byId('source-detail').hidden = false;
    } catch {
      if (sourceRequest === controller) status.textContent = sourceSummary ? '更新失败，保留上次结果。' + sourceSummary : '读取失败，可以点下方按钮重试。';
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
      refreshSource();
      pollTimer ??= setInterval(refresh, 30000);
      return;
    }
    clearInterval(pollTimer);
    pollTimer = undefined;
    applicationRequest?.abort();
    applicationRequest = undefined;
    cancelSource();
  }

  byId('refresh').addEventListener('click', () => {
    refresh();
    refreshSource();
  });
  byId('refresh-source').addEventListener('click', refreshSource);
  sourceArchive.addEventListener('toggle', () => {
    if (sourceArchive.open) refreshSource();
    else cancelSource();
  });
  function changeSourcePage(delta) {
    sourcePage += delta;
    renderSourcePage();
    byId('source-table').scrollTop = 0;
  }
  byId('source-prev').addEventListener('click', () => changeSourcePage(-1));
  byId('source-next').addEventListener('click', () => changeSourcePage(1));
  document.addEventListener('apex:admin-view', checkVisibility);
  document.addEventListener('visibilitychange', checkVisibility);
  checkVisibility();
})();
