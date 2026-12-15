const seriesAiInFlight = new Set();
const SERIES_AI_FINDING_LABELS = {common: '共同信息', difference: '子案差异', check: '待核查'};
let recentSeriesAiReview;

function seriesAiWorkbenchHtml(data) {
  const available = !isOfflineReadonly() && Number(data.stats?.total || 0) > 0;
  return `<section class="series-overview-panel series-overview-ai" aria-labelledby="series-ai-title">
    <header class="series-overview-panel-head"><h2 id="series-ai-title">${seriesIcon('ai')}AI 办案</h2>
      ${available ? '<button class="series-overview-link" type="button" onclick="openSeriesAiWorkbench()">选择子案</button>' : ''}
    </header>
    <p>${available ? '对比各子案的共同事实和差异，逐项核查来源，查看时间轴和材料分析。' : (isOfflineReadonly() ? '联网后可分析子案与公共信息。' : '添加子案后可开始分析。')}</p>
  </section>`;
}

function openSeriesAiWorkbench() {
  const seriesId = Number(state.seriesWorkspace?.id);
  if (!seriesId || !requireOnlineAction()) return;
  showSeriesSide('系列案 AI 办案', '', `<div class="series-ai-drawer">
    <section class="series-ai-section" aria-labelledby="series-ai-scope-title">
      <h3 id="series-ai-scope-title">选择子案</h3>
      <form class="series-ai-search" onsubmit="event.preventDefault(); loadSeriesAiScope(1, $('seriesAiSearch').value)">
        <input class="input" id="seriesAiSearch" type="search" maxlength="100" aria-label="搜索子案" placeholder="案号、当事人、序号或子案名称">
        <button class="btn" type="submit">搜索</button>
      </form>
      <div id="seriesAiScopeStatus" class="series-ai-help" role="status"></div>
      <div id="seriesAiScope" class="series-ai-scope" role="group" aria-label="子案列表"></div>
      <div id="seriesAiPagination" class="series-ai-pagination"></div>
      <div class="series-ai-selection">
        <span id="seriesAiSelected" role="status"></span>
        <button id="seriesAiSelectPage" class="series-overview-link" type="button" onclick="toggleSeriesAiPage()">勾选本页</button>
        <button id="seriesAiClear" class="series-overview-link" type="button" onclick="clearSeriesAiSelection()">清空</button>
      </div>
      <button id="seriesAiOpenChild" class="series-overview-link series-ai-child-link" type="button" onclick="openSeriesAiChild()" disabled>进入所选子案的案件中台</button>
    </section>
    <section class="series-ai-section" aria-labelledby="series-ai-review-title">
      <h3 id="series-ai-review-title">比对已选子案</h3>
      <p class="series-ai-help">开始分析后，Stella 会将所选子案的已录入事实、阶段、请求和部分主表字段，以及本系列的共同事实、条款和请求摘录，发送至当前配置的 AI 模型。</p>
      <label for="seriesAiQuestion">关注点 <small>可选</small></label>
      <textarea id="seriesAiQuestion" class="input" rows="2" maxlength="300" placeholder="例如梳理请求差异，找出需要分别核查的事项" oninput="clearSeriesAiResult()"></textarea>
      <div id="seriesAiResult" role="status" aria-live="polite"></div>
    </section>
  </div>`, '<button class="btn" type="button" onclick="closeSeriesSide()">关闭</button><button id="seriesAiReview" class="btn primary" type="button" onclick="runSeriesAiReview()" disabled>开始分析</button>');
  const recent = recentSeriesAiReview?.seriesId === seriesId ? recentSeriesAiReview : null;
  state.seriesSideSession.ai = {seriesId, selected: new Map(recent?.selected), items: [],
    maxSelected: recent?.maxSelected || 0, page: 1, query: '', sequence: 0};
  if (recent) {
    $('seriesAiQuestion').value = recent.question;
    $('seriesAiResult').innerHTML = renderSeriesAiFindings(recent.data);
  }
  updateSeriesAiActions(state.seriesSideSession.ai);
  loadSeriesAiScope(1, '');
  $('seriesAiSearch').focus();
}

function activeSeriesAiSession() {
  const session = state.seriesSideSession;
  return session?.ai && Number(state.seriesWorkspace?.id) === session.ai.seriesId ? session.ai : null;
}

function seriesAiChildLabel(item) {
  const participant = [item.participant_role, item.participant].filter(Boolean).join(' ');
  return participant || item.series_display_name || item.title || `子案 ${item.series_code || item.id}`;
}

function renderSeriesAiScope(session) {
  $('seriesAiScope').innerHTML = session.items.map(item => {
    const id = Number(item.id);
    const meta = [item.case_no, `子案 ${item.series_code || id}`, item.source_status === 'archived' ? '已归档' : ''].filter(Boolean).join(' · ');
    return `<label class="series-ai-child">
      <input type="checkbox" data-series-ai-child="${id}" onchange="setSeriesAiChild(${id}, this.checked)">
      <span><strong>${esc(seriesAiChildLabel(item))}</strong><small>${esc(meta)}</small></span>
    </label>`;
  }).join('');
  $('seriesAiPagination').innerHTML = session.hasMore || session.page > 1 ? `
    <button class="series-overview-link" type="button" ${session.page === 1 ? 'disabled' : ''} onclick="loadSeriesAiScope(${session.page - 1})">上一页</button>
    <span>第 ${session.page} 页</span>
    <button class="series-overview-link" type="button" ${session.hasMore ? '' : 'disabled'} onclick="loadSeriesAiScope(${session.page + 1})">下一页</button>` : '';
  updateSeriesAiActions(session);
}

async function loadSeriesAiScope(page, query) {
  const session = activeSeriesAiSession();
  if (!session) return;
  const sequence = ++session.sequence;
  const requestedQuery = query === undefined ? session.query : query.trim();
  $('seriesAiScopeStatus').textContent = '正在读取子案…';
  $('seriesAiScope').setAttribute('aria-busy', 'true');
  const params = new URLSearchParams({q: requestedQuery, page: String(page)});
  try {
    const data = await api(`/api/case-manager/series/${session.seriesId}/ai-scope?${params}`, {bypassOffline: true});
    if (session !== activeSeriesAiSession() || sequence !== session.sequence) return;
    session.items = data.items || [];
    session.query = requestedQuery;
    session.page = page;
    session.hasMore = data.has_more;
    session.maxSelected = Number(data.max_selected);
    $('seriesAiScopeStatus').textContent = session.items.length ? '' : '没有匹配的子案';
    renderSeriesAiScope(session);
  } catch (error) {
    if (session === activeSeriesAiSession() && sequence === session.sequence) {
      $('seriesAiScopeStatus').textContent = error.message || '读取子案失败，请搜索后重试';
    }
  } finally {
    if (session === activeSeriesAiSession() && sequence === session.sequence) $('seriesAiScope').removeAttribute('aria-busy');
  }
}

function updateSeriesAiActions(session) {
  const count = session.selected.size;
  const busy = seriesAiInFlight.has(session.seriesId);
  const checkedOnPage = session.items.filter(item => session.selected.has(Number(item.id))).length;
  const selectPage = $('seriesAiSelectPage');
  const allOnPage = session.items.length > 0 && checkedOnPage === session.items.length;
  selectPage.textContent = allOnPage ? '取消勾选本页' : '勾选本页';
  selectPage.disabled = busy || !session.items.length || (!allOnPage && count + session.items.length - checkedOnPage > session.maxSelected);
  $('seriesAiClear').disabled = !count || busy;
  $('seriesAiOpenChild').disabled = count !== 1 || busy;
  $('seriesAiReview').disabled = !count || busy;
  $('seriesAiReview').textContent = busy ? '正在分析…' : '开始分析';
  $('seriesAiQuestion').disabled = busy;
  const selected = $('seriesAiSelected');
  selected.textContent = session.maxSelected ? `已选 ${count} / ${session.maxSelected} 案` : '';
  selected.title = [...session.selected.values()].map(seriesAiChildLabel).join('、');
  $('seriesAiScope').querySelectorAll('[data-series-ai-child]').forEach(box => {
    box.checked = session.selected.has(Number(box.dataset.seriesAiChild));
    box.disabled = busy || (!box.checked && count >= session.maxSelected);
  });
}

function setSeriesAiChild(id, checked) {
  const session = activeSeriesAiSession();
  if (!session || seriesAiInFlight.has(session.seriesId)) return;
  const child = session.items.find(item => Number(item.id) === id);
  if (checked && child && session.selected.size < session.maxSelected) session.selected.set(id, child);
  if (!checked) session.selected.delete(id);
  clearSeriesAiResult();
  updateSeriesAiActions(session);
}

function toggleSeriesAiPage() {
  const session = activeSeriesAiSession();
  if (!session || $('seriesAiSelectPage').disabled) return;
  const selected = session.items.filter(item => session.selected.has(Number(item.id))).length;
  if (selected === session.items.length) {
    session.items.forEach(item => session.selected.delete(Number(item.id)));
  } else {
    session.items.forEach(item => session.selected.set(Number(item.id), item));
  }
  clearSeriesAiResult();
  updateSeriesAiActions(session);
}

function clearSeriesAiSelection() {
  const session = activeSeriesAiSession();
  if (!session || seriesAiInFlight.has(session.seriesId)) return;
  session.selected.clear();
  clearSeriesAiResult();
  updateSeriesAiActions(session);
}

function clearSeriesAiResult() {
  const session = activeSeriesAiSession();
  if (!session) return;
  if (recentSeriesAiReview?.seriesId === session.seriesId) recentSeriesAiReview = undefined;
  $('seriesAiResult').replaceChildren();
}

function openSeriesAiChild() {
  const session = activeSeriesAiSession();
  if (!session || session.selected.size !== 1 || seriesAiInFlight.has(session.seriesId)) return;
  const [child] = session.selected.values();
  openCaseWorkflows(child.id, seriesAiChildLabel(child));
}

async function openSeriesAiCitation(childId, fromTable) {
  if (!activeSeriesAiSession()) return;
  if (childId && !fromTable) return openSeriesChildDetail(childId);
  closeSeriesSide();
  await switchSeriesWorkspaceTab(fromTable ? 'children' : 'public');
}

function renderSeriesAiFindings(data) {
  const findings = Array.isArray(data.findings) ? data.findings : [];
  const groups = Object.entries(SERIES_AI_FINDING_LABELS).map(([kind, label]) => {
    const rows = findings.filter(item => item.kind === kind).map(item => {
      const citations = item.citations.map(cite => `<li><p class="series-ai-quote">${esc(cite.quote)}</p>
        <button class="series-overview-link" type="button" onclick="openSeriesAiCitation(${Number(cite.child_id) || 0}, ${String(cite.field.startsWith('子案主表 · '))})">
          ${esc(cite.label)} · ${esc(cite.field)}
        </button></li>`).join('');
      return `<div class="series-ai-finding"><p>${esc(item.text)}</p><ul>${citations}</ul></div>`;
    }).join('');
    return rows ? `<section class="series-ai-finding-group"><h4>${label}</h4>${rows}</section>` : '';
  }).join('');
  const coverage = `已选 ${Number(data.selected_count)} 案，${Number(data.sourced_child_count)} 案有可供分析的摘录`;
  return `<div class="series-ai-results">
    <h4 tabindex="-1" id="seriesAiResultTitle">分析结果</h4>
    <p class="series-ai-help">${esc(coverage)}${data.model ? ` · ${esc(data.model)}` : ''}。</p>
    <p class="series-ai-help">引文已与分析开始时的数据库摘录逐字比对，归纳和判断仍需结合完整资料复核。</p>
    ${groups || '<p>这次没有找到能附原文的分析结果。</p>'}
  </div>`;
}

async function runSeriesAiReview() {
  const session = activeSeriesAiSession();
  if (!session || !session.selected.size || seriesAiInFlight.has(session.seriesId)) return;
  const question = $('seriesAiQuestion').value;
  seriesAiInFlight.add(session.seriesId);
  updateSeriesAiActions(session);
  $('seriesAiResult').textContent = '正在比对所选子案与公共信息…';
  try {
    const data = await api(`/api/case-manager/series/${session.seriesId}/ai-review`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({child_ids: [...session.selected.keys()], question}),
    });
    if (session !== activeSeriesAiSession()) return;
    recentSeriesAiReview = {seriesId: session.seriesId, selected: new Map(session.selected),
      maxSelected: session.maxSelected, question, data};
    $('seriesAiResult').innerHTML = renderSeriesAiFindings(data);
    $('seriesAiResultTitle').focus();
  } catch (error) {
    if (session === activeSeriesAiSession()) $('seriesAiResult').textContent = error.message || '分析失败，请重试';
  } finally {
    seriesAiInFlight.delete(session.seriesId);
    const current = activeSeriesAiSession();
    if (current?.seriesId === session.seriesId) updateSeriesAiActions(current);
  }
}
