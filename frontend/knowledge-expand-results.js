// ── 渲染结果 ───────────────────────────────────────
let currentSearchResults = [];
let currentResultLimit = 30;
let searchSourcesUnavailable = false;

// ── 结果优先工作台状态与渲染（覆盖旧版列表渲染）──────
let activePreviewKey = '';
let previewFocusKey = '';
const selectedResultKeys = new Set();
const importedArticleIds = new Map();
const pendingImports = new Map();
const batchSavingKeys = new Set();
const resultView = { query: '', source: '', domain: '', verification: '', sort: 'date_desc' };

function resultKey(item) { return String(item && (item.url || item.title) || ''); }
function resultByKey(key) { return currentSearchResults.find(item => resultKey(item) === key); }
function resultSource(item) { return item.source || item.source_name || '其他来源'; }
function plainResultText(value) { return String(value || '').replace(/<[^>]*>/g, ' ').replace(/[#*_`>\[\]]/g, ' ').replace(/\s+/g, ' ').trim(); }
function resultExcerpt(item, limit = 210) {
  const text = plainResultText(item.body_text || item.search_proof || '');
  if (text) return text.slice(0, limit) + (text.length > limit ? '…' : '');
  return item.verification_level === 'source_verified'
    ? '标题、发布日期与权威来源已经确认；正文将在单篇加入知识库时重新抓取并校验。'
    : '已通过正文质量与领域相关性验证，可打开预览进一步判断。';
}

function renderResults(results, dateRange, meta = {}, config = null) {
  currentSearchResults = (results || []).filter(item => resultKey(item));
  importedArticleIds.clear();
  activeSearchConfig = meta.search_config || config;
  currentResultLimit = 30;
  selectedResultKeys.clear();
  activePreviewKey = '';
  Object.assign(resultView, { query: '', source: '', domain: '', verification: '', sort: 'date_desc' });
  document.getElementById('resultSearchInput').value = '';
  document.getElementById('resultsHeading').textContent = activeSearchConfig?.query || meta.query || '近期发布';
  document.getElementById('resultsRange').textContent = dateRange.replace(/^检索(?:范围)?[：:]\s*/, '');
  document.getElementById('welcomeState').hidden = true;
  document.getElementById('resultsWrap').classList.add('show');
  document.getElementById('resultToolbar').hidden = !currentSearchResults.length;
  const follow = document.getElementById('exploreFollow');
  follow.hidden = !activeSearchConfig;
  follow.textContent = '关注检索';
  renderSearchInsights(meta, currentSearchResults.length);
  renderResultFilters();
  renderVisibleResults();
  updateBatchBar();
}

function renderSearchInsights(meta, resultCount) {
  const box = document.getElementById('searchInsights');
  const stats = meta.sourceStats || [];
  const totalCandidates = Number(meta.totalCandidates || 0);
  searchSourcesUnavailable = Boolean(stats.length && stats.every(source =>
    ['failed', 'not_started', 'unavailable'].includes(source.status)));
  const coverage = document.getElementById('sourceCoverageStatus');
  const unavailable = stats.filter(source => ['failed', 'not_started', 'unavailable', 'no_candidates'].includes(source.status)).length;
  const partial = stats.filter(source => source.listChecked && source.listFailures > 0 && !['unavailable', 'no_candidates'].includes(source.status)).length;
  coverage.hidden = unavailable === 0 && partial === 0;
  coverage.textContent = [
    unavailable ? unavailable + ' 个来源暂未取得可核验的列表' : '',
    partial ? partial + ' 个来源仅返回部分列表' : ''
  ].filter(Boolean).join('，') + '。';
  if (!stats.length && !totalCandidates) {
    box.innerHTML = '';
    document.getElementById('diagnosticsBtn').style.display = 'none';
    return;
  }
  document.getElementById('diagnosticsBtn').style.display = '';
  const issueCount = stats.filter(s => !s.matched).length;
  const rows = stats.map(s => {
    const rejected = s.rejected || {};
    let detail = `候选 ${s.candidates || 0} · 命中 ${s.matched || 0}`;
    if (s.sourceOnly) detail += ` · 来源核验 ${s.sourceOnly}`;
    if (s.status === 'failed') detail = '抓取失败，可稍后重试';
    else if (s.status === 'unavailable') detail = '该来源已停用或无法识别';
    else if (s.status === 'no_candidates') detail = '未抓到有效列表';
    else if (s.status === 'no_relevant_candidates') detail = `候选 ${s.candidates || 0} · 本次条件未命中`;
    else if (!s.matched && s.fetched) {
      const reasons = [];
      if (rejected.date) reasons.push(`日期外 ${rejected.date}`);
      if (rejected.article_quality) reasons.push(`正文不足 ${rejected.article_quality}`);
      if (rejected.domain) reasons.push(`领域不符 ${rejected.domain}`);
      if (rejected.no_body) reasons.push(`正文未取到 ${rejected.no_body}`);
      if (reasons.length) detail = reasons.join(' · ');
    }
    return `<div class="diagnostic-item"><span title="${escAttr(s.source || '')}">${escHtml(s.source || '')}</span><span>${escHtml(detail)}</span></div>`;
  }).join('');
  box.innerHTML = `<div class="insight-panel-head"><strong>来源覆盖</strong><button type="button" onclick="toggleDiagnostics(false,true)" aria-label="关闭来源覆盖"><i class="apex-close-icon" aria-hidden="true"></i></button></div><div class="insight-main"><span class="insight-chip">检查 ${totalCandidates} 条候选</span><span class="insight-chip">${stats.length} 个来源</span><span>保留 ${resultCount} 条 · ${issueCount} 个来源暂无结果</span></div><div class="diagnostic-grid">${rows}</div>`;
}

function toggleDiagnostics(force, restoreFocus = false) {
  const box = document.getElementById('searchInsights');
  const shouldOpen = typeof force === 'boolean' ? force : !box.classList.contains('panel-open');
  box.classList.toggle('panel-open', shouldOpen);
  const button = document.getElementById('diagnosticsBtn');
  button.setAttribute('aria-expanded', String(shouldOpen));
  if (shouldOpen) box.querySelector('button')?.focus();
  else if (restoreFocus) button.focus();
}

function uniqueSorted(values) { return [...new Set(values.filter(Boolean))].sort((a,b) => String(a).localeCompare(String(b),'zh-CN')); }
function exploreMenu(label, options, current, change) {
  const optionIndex = options.findIndex(([value]) => value === current);
  return '<details class="explore-menu"><summary aria-label="' + escAttr(label) + '">' + escHtml(options[optionIndex]?.[1] || label) + '</summary>'
    + '<div class="explore-menu-options">' + options.map(([value, text]) =>
      '<button type="button" data-value="' + escAttr(value) + '" aria-pressed="' + (value === current) + '" onclick="' + change + '">'
      + escHtml(text) + '</button>').join('') + '</div></details>';
}

function renderResultFilters() {
  const sources = uniqueSorted(currentSearchResults.map(resultSource));
  const domains = uniqueSorted(currentSearchResults.map(r => r.domain || ''));
  const menus = [
    ['source', '按来源筛选', [['', '全部来源'], ...sources.map(value => [value, value])]],
    ['domain', '按领域筛选', [['', '全部领域'], ...domains.map(value => [value, value])]],
    ['verification', '按核验状态筛选', [['', '全部结果'], ['content_verified', '正文已核验'], ['source_verified', '待核验正文']]],
    ['sort', '结果排序', [['date_desc', '最新发布'], ['verified_first', '正文已核验优先'], ['source', '按来源']]]
  ];
  document.getElementById('resultFilters').innerHTML = menus.map(([name, label, options]) =>
    '<div data-result-filter="' + name + '">' + exploreMenu(label, options, resultView[name],
      'setResultFilter(this.closest(\'[data-result-filter]\').dataset.resultFilter,this.dataset.value)') + '</div>'
  ).join('');
}

function setResultQuery(value) { resultView.query = String(value || '').trim().toLowerCase(); currentResultLimit = 30; renderVisibleResults(); }

function closeExploreResultMenus(restoreFocus = false, target = null) {
  const open = [...document.querySelectorAll('#resultFilters .explore-menu[open]')];
  const closing = open.filter(menu => !target || !menu.contains(target));
  closing.forEach(menu => { menu.open = false; });
  if (closing.length && restoreFocus) closing.at(-1).querySelector('summary').focus();
  return closing.length > 0;
}

document.addEventListener('click', event => closeExploreResultMenus(false, event.target));
function setResultFilter(name, value) {
  resultView[name] = value || '';
  currentResultLimit = 30;
  renderResultFilters();
  renderVisibleResults();
  document.querySelector('[data-result-filter="' + name + '"] summary')?.focus();
}
function filteredResults() {
  const query = resultView.query;
  const list = currentSearchResults.filter(item => {
    if (resultView.source && resultSource(item) !== resultView.source) return false;
    if (resultView.domain && (item.domain || '') !== resultView.domain) return false;
    if (resultView.verification && item.verification_level !== resultView.verification) return false;
    if (query && !`${item.title || ''} ${resultSource(item)} ${item.domain || ''} ${resultExcerpt(item,400)}`.toLowerCase().includes(query)) return false;
    return true;
  });
  return list.sort((a,b) => {
    if (resultView.sort === 'verified_first') return Number(b.verification_level === 'content_verified') - Number(a.verification_level === 'content_verified') || String(b.date || '').localeCompare(String(a.date || ''));
    if (resultView.sort === 'source') return resultSource(a).localeCompare(resultSource(b),'zh-CN') || String(b.date || '').localeCompare(String(a.date || ''));
    return String(b.date || '').localeCompare(String(a.date || ''));
  });
}
function renderVisibleResults() {
  const filtered = filteredResults();
  const visible = filtered.slice(0, currentResultLimit);
  document.getElementById('resultsCount').textContent = currentSearchResults.length === filtered.length
    ? filtered.length + ' 条结果' : '显示 ' + filtered.length + ' / ' + currentSearchResults.length + ' 条';
  const list = document.getElementById('resultsList');
  if (visible.length) {
    list.innerHTML = visible.map(renderResultRow).join('');
  } else if (currentSearchResults.length) {
    list.innerHTML = '<div class="explore-empty"><strong>当前筛选没有匹配结果</strong><button type="button" class="btn-text" onclick="resetResultFilters()">清除结果筛选</button></div>';
  } else {
    const retry = searchSourcesUnavailable ? '重试本次检索' : '检索近30天';
    const message = searchSourcesUnavailable ? '没有来源完成查询' : '所查来源暂未找到匹配内容';
    const help = searchSourcesUnavailable ? '请查看来源覆盖，或稍后重试。' : '可以调整时间、主题或来源后再查。';
    list.innerHTML = '<div class="explore-empty"><strong>' + message + '</strong><span>' + help
      + '</span><button type="button" class="workspace-btn" onclick="retryExploreSearch()">' + retry + '</button></div>';
    list.querySelector('button').hidden = !activeSearchConfig || (!searchSourcesUnavailable && (
      activeSearchConfig.date_from || Number(activeSearchConfig.days) >= 30));
  }
  document.getElementById('loadMoreWrap').innerHTML = filtered.length > visible.length
    ? '<button type="button" class="workspace-btn" onclick="showMoreResults()">显示更多</button>' : '';
}

function resetResultFilters() {
  Object.assign(resultView, { query: '', source: '', domain: '', verification: '', sort: 'date_desc' });
  document.getElementById('resultSearchInput').value = '';
  renderResultFilters();
  renderVisibleResults();
}

function retryExploreSearch() {
  if (!activeSearchConfig) return;
  const config = activeSearchConfig;
  const wider = !searchSourcesUnavailable;
  restoreExploreSearchConfig(config);
  if (wider) setTimeRange(30);
  startSearch(config.query ? 'topic' : 'browse');
}

function showMoreResults() {
  currentResultLimit += 30;
  renderVisibleResults();
}

function safeExploreUrl(raw) {
  try {
    const url = new URL(raw);
    return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : '';
  } catch {
    return '';
  }
}

function resultIsSaved(item) {
  return Number(item.article_id || importedArticleIds.get(resultKey(item))) > 0;
}

function resultIsSaving(key) {
  return pendingImports.has(key) || batchSavingKeys.has(key);
}

function resultTrustLabel(item) {
  return item.verification_level === 'content_verified'
    ? '<span class="verified-badge">正文已核验</span>'
    : '<span class="result-status" title="保存时会重新获取原文">待核验正文</span>';
}

function renderResultRow(item) {
  const key = resultKey(item);
  const verified = item.verification_level === 'content_verified';
  const saved = resultIsSaved(item);
  const saving = resultIsSaving(key);
  const original = safeExploreUrl(item.url);
  const title = item.title || '未命名内容';
  return '<article class="result-item" data-key="' + escAttr(encodeURIComponent(key)) + '">'
    + '<input class="result-check" type="checkbox" aria-label="选择 ' + escAttr(title) + '" '
    + (selectedResultKeys.has(key) ? 'checked ' : '') + (verified && original && !saved && !saving ? '' : 'disabled ')
    + 'onchange="toggleResultSelection(this.closest(\'.result-item\').dataset.key,this.checked)">'
    + '<div class="result-main"><div class="result-meta"><span class="result-source">' + escHtml(resultSource(item))
    + '</span><span class="result-date">' + escHtml(item.date || '日期待核验') + '</span>'
    + (item.domain ? '<span class="result-domain">' + escHtml(item.domain) + '</span>' : '') + resultTrustLabel(item) + '</div>'
    + '<h3 class="result-title"><button type="button" class="explore-result-title" onclick="openResultPreviewByKey(this.closest(\'.result-item\').dataset.key)">'
    + escHtml(title) + '</button></h3><p class="result-excerpt">' + escHtml(resultExcerpt(item)) + '</p></div>'
    + '<div class="result-actions">' + (original ? '<a class="btn-action btn-action-secondary" href="' + escAttr(original)
    + '" target="_blank" rel="noopener">原文<span aria-hidden="true">↗</span></a>' : '')
    + '<button type="button" class="btn-action btn-action-secondary" onclick="addToKBByKey(this.closest(\'.result-item\').dataset.key,this)" '
    + (saved || saving || !original ? 'disabled' : '') + '>'
    + (saved ? '已在知识库' : saving ? '保存中…' : original ? '存知识库' : '缺少原文链接') + '</button></div></article>';
}

function toggleResultSelection(encodedKey, checked) {
  const key = decodeURIComponent(encodedKey);
  const item = resultByKey(key);
  if (!item || item.verification_level !== 'content_verified' || resultIsSaved(item)) return;
  if (checked && selectedResultKeys.size === 20) {
    const row = [...document.querySelectorAll('.result-item')].find(el => el.dataset.key === encodedKey);
    if (row) row.querySelector('.result-check').checked = false;
    showToast('一次最多保存 20 条', 'error');
    return;
  }
  if (checked) selectedResultKeys.add(key);
  else selectedResultKeys.delete(key);
  updateBatchBar();
}

function clearResultSelection() {
  selectedResultKeys.clear();
  updateBatchBar();
  if (currentSearchResults.length) renderVisibleResults();
}

function updateBatchBar() {
  const count = selectedResultKeys.size;
  const bar = document.getElementById('batchBar');
  const shown = count > 0 && document.body.dataset.exploreView === 'search';
  bar.classList.toggle('show', shown);
  bar.setAttribute('aria-hidden', String(!shown));
  bar.inert = !shown;
  document.getElementById('batchSummary').textContent = '已选择 ' + count + ' 条';
  document.getElementById('batchImportBtn').disabled = count === 0 || batchSaving;
}

function renderPreviewSaveState(item) {
  const button = document.getElementById('previewAddBtn');
  const saved = resultIsSaved(item);
  const saving = resultIsSaving(resultKey(item));
  const canSave = Boolean(safeExploreUrl(item.url));
  button.disabled = saved || saving || !canSave;
  document.getElementById('previewProjectBtn').disabled = !canSave && !saved;
  button.textContent = saved ? '已在知识库' : saving ? '保存中…' : '存入知识库';
}

function openResultPreviewByKey(encodedKey) {
  const key = decodeURIComponent(encodedKey);
  const item = resultByKey(key);
  if (!item) return;
  activePreviewKey = key;
  previewFocusKey = encodedKey;
  document.getElementById('previewTitle').textContent = item.title || '未命名内容';
  document.getElementById('previewTrustText').textContent = item.verification_level === 'content_verified'
    ? '已取得正文，可与原文对照' : '已核验发布来源，保存时会重新获取正文';
  document.getElementById('previewMeta').innerHTML = '<span class="result-source">' + escHtml(resultSource(item))
    + '</span><span class="result-date">' + escHtml(item.date || '日期待核验') + '</span>' + resultTrustLabel(item);
  const original = document.getElementById('previewOriginal');
  const originalUrl = safeExploreUrl(item.url);
  original.hidden = !originalUrl;
  original.href = originalUrl;
  const body = String(item.body_text || '').replace(/<\/(?:p|h[1-6]|div|li)>|<br\s*\/?>/gi, '\n').replace(/<[^>]*>/g, '').trim();
  document.getElementById('previewBody').textContent = body ? body.slice(0, 8000) + (body.length > 8000 ? '\n\n… 完整内容请查阅原文。' : '') : resultExcerpt(item, 500);
  renderPreviewSaveState(item);
  document.getElementById('previewBackdrop').classList.add('show');
  const drawer = document.getElementById('previewDrawer');
  drawer.classList.add('show');
  drawer.setAttribute('aria-hidden', 'false');
  drawer.inert = false;
  document.body.classList.add('drawer-open');
  drawer.querySelector('.drawer-close').focus();
}

function closeResultPreview() {
  const drawer = document.getElementById('previewDrawer');
  if (!drawer.classList.contains('show')) return;
  activePreviewKey = '';
  document.getElementById('previewBackdrop').classList.remove('show');
  drawer.classList.remove('show');
  drawer.setAttribute('aria-hidden', 'true');
  drawer.inert = true;
  if (!document.getElementById('filterDrawer').classList.contains('show')) document.body.classList.remove('drawer-open');
  const row = [...document.querySelectorAll('.result-item')].find(el => el.dataset.key === previewFocusKey);
  row?.querySelector('.explore-result-title')?.focus();
}

function addPreviewItem() {
  if (activePreviewKey) addToKBByKey(encodeURIComponent(activePreviewKey), document.getElementById('previewAddBtn'));
}

function importSingleItem(item) {
  return exploreRequest('/api/submit/url', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      url: item.url, title: item.title, source: resultSource(item), domain: item.domain, explore_result: true,
      content: item.verification_level === 'content_verified' ? item.body_text || '' : '', author: item.author || ''
    })
  });
}

async function ensureResultArticle(item) {
  const key = resultKey(item);
  const existingId = Number(item.article_id || importedArticleIds.get(key));
  if (existingId > 0) return { id: existingId, duplicate: true };
  if (!safeExploreUrl(item.url)) throw new Error('原文链接无效');
  if (pendingImports.has(key)) return pendingImports.get(key);
  if (batchSavingKeys.has(key)) throw new Error('这篇文章正在批量保存，请稍后重试');
  const operation = importSingleItem(item).then(data => {
    if (!(Number(data.id) > 0)) throw new Error(data.message || '暂时无法定位知识库文章');
    selectedResultKeys.delete(key);
    importedArticleIds.set(key, Number(data.id));
    return data;
  }).finally(() => pendingImports.delete(key));
  pendingImports.set(key, operation);
  return operation;
}

async function addToKBByKey(encodedKey, button) {
  const item = resultByKey(decodeURIComponent(encodedKey));
  if (!item || resultIsSaved(item)) return;
  button.disabled = true;
  button.textContent = '保存中…';
  try {
    const data = await ensureResultArticle(item);
    showToast(data.duplicate ? '知识库已收录这条内容' : '已存入知识库', 'success');
  } catch (error) {
    showToast(error.message, 'error');
  } finally {
    renderVisibleResults();
    updateBatchBar();
    if (activePreviewKey === resultKey(item)) renderPreviewSaveState(item);
    else {
      const row = [...document.querySelectorAll('.result-item')].find(el => el.dataset.key === encodedKey);
      row?.querySelector('.explore-result-title')?.focus();
    }
  }
}

let batchSaving = false;

async function importSelectedResults() {
  if (batchSaving) return;
  const items = [...selectedResultKeys].map(resultByKey)
    .filter(item => item && item.verification_level === 'content_verified' && !resultIsSaved(item) && !pendingImports.has(resultKey(item)));
  if (!items.length) return;
  batchSaving = true;
  items.forEach(item => batchSavingKeys.add(resultKey(item)));
  const button = document.getElementById('batchImportBtn');
  button.disabled = true;
  button.textContent = '保存中…';
  renderVisibleResults();
  try {
    const data = await exploreRequest('/api/knowledge-expand/import-batch', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items })
    });
    for (const row of data.results || []) {
      if (!['imported', 'duplicate'].includes(row.status)) continue;
      if (Number(row.article_id) > 0) {
        importedArticleIds.set(row.url, Number(row.article_id));
        selectedResultKeys.delete(row.url);
      }
    }
    showToast('已保存 ' + (data.imported || 0) + ' 条，已存在 ' + (data.duplicates || 0) + ' 条，失败 ' + (data.failed || 0) + ' 条',
      data.failed ? 'error' : 'success');
  } catch (error) {
    showToast(error.message, 'error');
  } finally {
    batchSaving = false;
    batchSavingKeys.clear();
    button.textContent = '批量存入知识库';
    renderVisibleResults();
    updateBatchBar();
    const previewed = resultByKey(activePreviewKey);
    if (previewed) renderPreviewSaveState(previewed);
  }
}

async function openExploreProjectPicker() {
  const item = resultByKey(activePreviewKey);
  if (!item) return;
  const session = showExploreDialog('exploreProjectModal');
  if (!session) return;
  const isCurrent = () => exploreDialogFocus.get('exploreProjectModal') === session;
  const list = document.getElementById('exploreProjectList');
  list.inert = false;
  list.textContent = '正在加载研究项目…';
  try {
    const { projects } = await exploreRequest('/api/research-projects');
    if (!isCurrent()) return;
    list.replaceChildren();
    if (!projects?.length) {
      list.innerHTML = '<div class="explore-empty">请先在「案件研究」创建研究项目。</div>';
      return;
    }
    for (const project of projects) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'explore-list-link';
      button.textContent = project.name || '未命名项目';
      button.addEventListener('click', async () => {
        if (list.inert) return;
        list.inert = true;
        button.textContent = '正在加入 ' + project.name + '…';
        try {
          const article = await ensureResultArticle(item);
          if (!article.id) throw new Error('暂时无法定位知识库中的文章');
          const form = new FormData();
          form.append('added_from', 'knowledge_expand');
          await exploreRequest('/api/research-projects/' + Number(project.id) + '/articles/' + Number(article.id), { method: 'POST', body: form });
          if (isCurrent()) closeExploreDialog('exploreProjectModal');
          showToast('已加入「' + project.name + '」', 'success');
        } catch (error) {
          if (isCurrent()) button.textContent = project.name;
          showToast(error.message, 'error');
        } finally {
          if (isCurrent()) list.inert = false;
          renderVisibleResults();
          updateBatchBar();
          if (activePreviewKey === resultKey(item)) renderPreviewSaveState(item);
        }
      });
      list.appendChild(button);
    }
  } catch (error) {
    if (isCurrent()) list.textContent = error.message;
  }
}
