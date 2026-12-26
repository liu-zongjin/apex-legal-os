let activeSearchConfig = null;
let searchPending = false;
let exploreReady = false;
let restoredExploreScope = null;
let restoredExploreSources = null;

let historyRequest = 0;

const quickSearchPresets = [
  ['执行异议', '执行异议'],
  ['公司股权', '股权转让、股东出资'],
  ['建设工程', '建设工程、工程款'],
  ['破产重整', '破产重整']
];

function renderQuickSearchPresets() {
  document.getElementById('quickSearchGrid').innerHTML = quickSearchPresets.map(([title], index) =>
    '<button type="button" class="explore-topic" onclick="applyQuickSearchPreset(' + index + ')">' + escHtml(title) + '</button>'
  ).join('');
}

function applyQuickSearchPreset(index) {
  const input = document.getElementById('exploreTopic');
  input.value = quickSearchPresets[index][1];
  handleExploreTopicInput();
  input.focus();
}

function handleExploreTopicInput() {
  restoredExploreScope = null;
  updateConditionSummary();
  showSearchError('');
}

function showSearchError(message) {
  const error = document.getElementById('searchError');
  error.textContent = message;
  error.hidden = !message;
}

function getExploreSearchConfig() {
  return activeSearchConfig;
}

function restoreExploreSearchConfig(config) {
  if (!config) return;
  setExploreView('search');
  showExploreStart();
  restoredExploreSources = Array.isArray(config.sources) ? [...config.sources] : null;
  if (restoredExploreSources) {
    const sources = new Set(config.sources);
    document.querySelectorAll('#sourceGrid input[type="checkbox"]').forEach(input => {
      input.checked = !sources.size || sources.has(input.value);
      input.closest('.source-item').classList.toggle('selected', input.checked);
    });
    updateSelectAllSourcesState();
  }
  if (config.domains?.length) {
    const domains = new Set(config.domains);
    document.querySelectorAll('#domainGrid > label.domain-item input[type="checkbox"]').forEach(input => {
      input.checked = domains.has(input.value);
      input.closest('.domain-item').classList.toggle('selected', input.checked);
    });
    customDomains.forEach(domain => { domain.selected = domains.has(domain.name); });
    renderCustomDomains();
    updateSelectAllDomainsState();
    updateKeywordsBrief();
  }
  if (config.date_from && config.date_to) {
    document.getElementById('dateFrom').value = config.date_from;
    document.getElementById('dateTo').value = config.date_to;
    showCustomDatePicker(false);
    setCustomTimeRange();
  } else if (Number(config.days) > 0) {
    setTimeRange(Number(config.days));
  }
  document.getElementById('exploreTopic').value = config.query || '';
  restoredExploreScope = config;
  showSearchError('');
  updateConditionSummary();
  persistWorkspaceFilters();
}

function showExploreStart() {
  activeSearchConfig = null;
  document.getElementById('resultsWrap').classList.remove('show');
  document.getElementById('welcomeState').hidden = false;
  toggleDiagnostics(false);
  closeResultPreview();
  clearResultSelection();
  document.getElementById('exploreTopic').focus();
}

async function startSearch(mode = 'topic') {
  if (searchPending || !exploreReady) return;
  const topic = document.getElementById('exploreTopic');
  const query = mode === 'browse' ? '' : topic.value.trim();
  showSearchError('');
  if (!query && mode !== 'browse') {
    showSearchError('请输入争点或主题。也可以选择浏览近期发布。');
    topic.focus();
    return;
  }
  const dates = document.getElementById('timeCustom');
  const from = document.getElementById('dateFrom').value;
  const to = document.getElementById('dateTo').value;
  if (dates.style.display !== 'none' && (!from || !to || from > to)) {
    showSearchError('请选择有效的起止日期。');
    document.getElementById('dateFrom').focus();
    return;
  }
  const sources = restoredExploreSources ?? getSelectedSources();
  const allSourcesRequested = restoredExploreSources?.length === 0;
  const domains = query ? (restoredExploreScope?.domains || []) : getSelectedDomains();
  if ((!sources.length && !allSourcesRequested) || (!query && !domains.length)) {
    openFilterDrawer(sources.length ? 'domains' : 'sources');
    showToast(sources.length ? '请选择要浏览的专业领域' : '请至少选择一个来源', 'error');
    return;
  }
  const config = { query, sources, domains, ...getTimeRangeParams() };
  if (!query) {
    const previousKeywords = restoredExploreScope?.query ? null : restoredExploreScope?.keywords;
    config.keywords = Object.fromEntries(Object.entries(getAllKeywords()).map(([domain, keywords]) =>
      [domain, previousKeywords?.[domain] ?? keywords]));
  }
  const button = document.getElementById('searchBtn');
  const browseButton = document.getElementById('browseBtn');
  const wasShowingResults = document.getElementById('resultsWrap').classList.contains('show');
  historyRequest += 1;
  if (mode === 'browse') {
    topic.value = '';
    if (restoredExploreScope?.query) restoredExploreScope = null;
  }
  closeResultPreview();
  clearResultSelection();
  toggleDiagnostics(false);
  searchPending = true;
  button.disabled = true;
  browseButton.disabled = true;
  button.textContent = '检索中…';
  document.getElementById('resultsWrap').classList.remove('show');
  document.getElementById('welcomeState').hidden = true;
  document.getElementById('loadingSites').textContent = '正在检索 ' + (sources.length || allSources.length) + ' 个来源';
  document.getElementById('loadingWrap').classList.add('show');
  try {
    const data = await exploreRequest('/api/knowledge-expand/search', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(config)
    });
    const record = {
      ...config, search_config: config, date_range: data.dateRange || '',
      result_count: data.results?.length || 0, results: data.results || [],
      total_candidates: data.totalCandidates || 0, source_stats: data.sourceStats || []
    };
    if (data.history_id) {
      homeSummary.recent_history = [
        { ...record, results: undefined, id: data.history_id, searched_at: nowLocalString() },
        ...(homeSummary.recent_history || []).filter(item => item.id !== data.history_id)
      ].slice(0, 4);
    } else {
      saveLocalSearchHistory(record);
    }
    renderHomeSummary();
    renderResults(record.results, record.date_range, data, config);
  } catch (error) {
    document.getElementById('resultsWrap').classList.toggle('show', wasShowingResults);
    document.getElementById('welcomeState').hidden = wasShowingResults;
    showSearchError(error.message);
  } finally {
    searchPending = false;
    button.disabled = false;
    browseButton.disabled = false;
    button.textContent = '搜索';
    document.getElementById('loadingWrap').classList.remove('show');
  }
}

// ── 检索历史 ───────────────────────────────────
const LOCAL_HISTORY_KEY = 'knowledgeExpandSearchHistory:v1';

function nowLocalString(d = new Date()) {
  const pad = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function getLocalSearchHistory() {
  try {
    const raw = localStorage.getItem(LOCAL_HISTORY_KEY);
    const history = raw ? JSON.parse(raw) : [];
    return Array.isArray(history) ? history : [];
  } catch (e) {
    return [];
  }
}

function saveLocalSearchHistory(record) {
  try {
    const history = getLocalSearchHistory();
    history.unshift({
      id: Date.now(),
      searched_at: nowLocalString(),
      domains: record.domains || [],
      sources: record.sources || [],
      keywords: record.keywords || {},
      query: record.query || '',
      search_config: record.search_config,
      date_range: record.date_range || '',
      result_count: record.result_count || 0,
      results: record.results || [],
      total_candidates: record.total_candidates || 0,
      source_stats: record.source_stats || [],
      local_only: true
    });
    localStorage.setItem(LOCAL_HISTORY_KEY, JSON.stringify(history.slice(0, 80)));
  } catch (e) {
    console.warn('保存本地检索历史失败:', e);
  }
}

function getLocalHistoryDetail(historyId) {
  const numericId = Number(historyId);
  return getLocalSearchHistory().find(item => Number(item.id) === numericId) || null;
}

function formatHistoryDate(value) {
  if (!value) return '';
  return String(value).slice(0, 10);
}

function formatHistoryTime(value) {
  if (!value) return '';
  return String(value).slice(11, 16) || String(value);
}

function groupHistoryByDay(items) {
  return items.reduce((acc, item) => {
    const day = formatHistoryDate(item.searched_at) || '未知日期';
    if (!acc[day]) acc[day] = [];
    acc[day].push(item);
    return acc;
  }, {});
}

function historyTitle(item) {
  return item.query || (item.domains || []).slice(0, 3).join('、') || '近期发布';
}

function mergeExploreHistory(serverItems) {
  const server = serverItems || [];
  const historyTime = item => String(item.searched_at || '').replace('T', ' ').slice(0, 16);
  const key = item => [historyTime(item), item.date_range, item.result_count, historyTitle(item)].join('|');
  const keys = new Set(server.map(key));
  return [...server, ...getLocalSearchHistory().filter(item => !keys.has(key(item)))]
    .sort((a, b) => String(b.searched_at || '').replace('T', ' ').localeCompare(String(a.searched_at || '').replace('T', ' ')));
}

async function openHistoryModal() {
  const session = showExploreDialog('historyModal');
  if (!session) return;
  const body = document.getElementById('historyModalBody');
  body.innerHTML = '<div class="history-empty">正在加载检索历史…</div>';
  try {
    const data = await exploreRequest('/api/knowledge-expand/history');
    if (exploreDialogFocus.get('historyModal') === session) renderHistoryList(mergeExploreHistory(data.history));
  } catch (error) {
    if (exploreDialogFocus.get('historyModal') === session) {
      renderHistoryList(mergeExploreHistory(homeSummary.recent_history), '服务器历史暂时无法读取。');
    }
  }
}

function closeHistoryModal() {
  historyRequest += 1;
  closeExploreDialog('historyModal');
}

function renderHistoryList(history, status = '') {
  const body = document.getElementById('historyModalBody');
  const grouped = groupHistoryByDay(history);
  body.innerHTML = (status ? '<p class="explore-muted">' + escHtml(status) + '</p>' : '')
    + (history.length ? Object.entries(grouped).map(([day, records]) =>
      '<section class="history-day"><h4 class="history-day-title">' + escHtml(day) + '</h4>'
      + records.map(item => '<button type="button" class="explore-list-link" onclick="openHistoryDetail(' + Number(item.id) + ',' + Boolean(item.local_only) + ')">'
        + '<span><strong>' + escHtml(historyTitle(item)) + '</strong><small>' + escHtml(formatHistoryTime(item.searched_at) + ' · ' + (item.date_range || '')) + '</small></span>'
        + '<span>' + Number(item.result_count || 0) + ' 条 <span aria-hidden="true">›</span></span></button>').join('') + '</section>'
    ).join('') : '<div class="history-empty">暂无检索记录</div>');
}

async function openHistoryDetail(historyId, localOnly) {
  if (searchPending || !exploreReady) {
    showToast('请等当前检索完成', 'error');
    return;
  }
  const request = ++historyRequest;
  try {
    const data = localOnly ? getLocalHistoryDetail(historyId) : await exploreRequest('/api/knowledge-expand/history/' + historyId);
    if (request !== historyRequest) return;
    if (!data) throw new Error('这条检索记录已无法读取');
    const config = data.search_config || {
      query: data.query || '', sources: data.sources, domains: data.domains, keywords: data.keywords,
      ...historyDateConfig(data.date_range)
    };
    closeExploreDialog('historyModal', false);
    restoreExploreSearchConfig(config);
    renderResults(data.results || [], data.date_range || '', {
      query: data.query, totalCandidates: data.total_candidates, sourceStats: data.source_stats
    }, config);
    const heading = document.getElementById('resultsHeading');
    heading.tabIndex = -1;
    heading.focus();
  } catch (error) {
    if (request === historyRequest) showToast(error.message, 'error');
  }
}

function historyDateConfig(label) {
  const days = { 三天: 3, 七天: 7, 一个月: 30 };
  const relative = String(label || '').match(/检索近(三天|七天|一个月|\d+天)/)?.[1];
  if (relative) return { days: days[relative] || Number.parseInt(relative, 10) };
  const dates = String(label || '').match(/\d{4}-\d{2}-\d{2}/g);
  return dates?.length === 2 ? { date_from: dates[0], date_to: dates[1] } : { days: 7 };
}
