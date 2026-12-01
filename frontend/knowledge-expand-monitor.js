const RADAR_PAGE_SIZE = 25;
const RADAR_BATCH_LIMIT = 20;
const radar = {
  tab: 'inbox',
  filters: { status: 'unread', task_id: '', domain: '', source: '', verification: '', q: '' },
  results: [], tasks: [], digests: [], facets: {},
  offset: 0, total: 0, newestId: null, nextOffset: null, selected: new Set(),
  digestId: null, digestDetail: null, digestLimit: RADAR_PAGE_SIZE,
  controller: null, digestController: null, dialog: null, followedSearch: null, followedSearchId: null
};

function compactText(value, limit = 120) {
  const text = String(value || '').replace(/\s+/g, ' ').trim();
  return text.length > limit ? text.slice(0, limit).trim() + '…' : text;
}

function parseJsonArray(raw) {
  try {
    const value = JSON.parse(raw || '[]');
    return Array.isArray(value) ? value : [];
  } catch {
    return [];
  }
}

function radarTime(value, length = 16) {
  return value ? String(value).slice(0, length).replace('T', ' ') : '';
}

function radarTrustLabel(value) {
  return ({
    content_verified: '正文已核验', source_verified: '来源已核验', structured_data: '企业数据', unverified: '待核验'
  })[value] || '待核验';
}

function radarJson(url, method, data) {
  return exploreRequest(url, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data)
  });
}

function radarEmpty(title, message = '', actions = '') {
  return `<div class="radar-empty"><strong>${escHtml(title)}</strong>${message ? `<p>${escHtml(message)}</p>` : ''}${actions ? `<div>${actions}</div>` : ''}</div>`;
}

async function refreshRadarBadge() {
  await loadHomeSummary();
}

async function openRadarCenter(tab = 'inbox') {
  setExploreView('monitor');
  await switchRadarTab(tab);
}

function closeRadarCenter() {
  radar.controller?.abort();
  radar.digestController?.abort();
  setExploreView('search');
}

function openRadarDigestShortcut() {
  radar.digestId = homeSummary?.latest_digest?.id || null;
  return openRadarCenter('digests');
}

async function switchRadarTab(tab) {
  if (tab !== 'digests') radar.digestController?.abort();
  radar.tab = tab;
  document.getElementById('radarInboxPanel').hidden = tab !== 'inbox';
  document.querySelectorAll('#radarModal .radar-tab').forEach(button => {
    if (button.dataset.tab === tab) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  await loadRadarCenter(tab);
}

function isRadarTab(tab) {
  return radar.tab === tab && !document.getElementById('radarModal').hidden;
}

async function loadRadarCenter(tab = radar.tab) {
  if (!isRadarTab(tab)) return;
  radar.controller?.abort();
  const controller = new AbortController();
  const { signal } = controller;
  radar.controller = controller;
  const body = document.getElementById('radarModalBody');
  body.setAttribute('aria-busy', 'true');
  body.innerHTML = '<p class="radar-loading" role="status">加载中…</p>';
  try {
    if (tab === 'tasks') {
      const data = await exploreRequest('/api/knowledge-expand/radars', { signal });
      if (!signal.aborted && isRadarTab(tab)) {
        radar.tasks = data.radars || [];
        renderRadarTasks();
      }
    } else if (tab === 'digests') {
      const data = await exploreRequest('/api/knowledge-expand/radar-digests?brief=1', { signal });
      if (signal.aborted || !isRadarTab(tab)) return;
      radar.digests = data.digests || [];
      const active = radar.digests.find(item => item.id === radar.digestId) || radar.digests[0];
      radar.digestId = active?.id || null;
      radar.digestDetail = null;
      renderRadarDigests();
      if (active) await selectRadarDigest(active.id, { preserveFocus: false });
    } else {
      const params = new URLSearchParams(Object.entries(radar.filters).filter(([, value]) => value !== ''));
      params.set('limit', String(RADAR_PAGE_SIZE));
      params.set('offset', String(radar.offset));
      params.set('brief', '1');
      const data = await exploreRequest('/api/knowledge-expand/radar-inbox?' + params, { signal });
      if (signal.aborted || !isRadarTab(tab)) return;
      radar.results = data.results || [];
      radar.facets = data.facets || {};
      radar.total = Number(data.total ?? radar.results.length);
      radar.newestId = data.newest_id ?? null;
      radar.nextOffset = data.next_offset ?? null;
      if (!radar.results.length && radar.offset) {
        radar.offset = Math.max(0, Math.floor((radar.total - 1) / RADAR_PAGE_SIZE) * RADAR_PAGE_SIZE);
        return loadRadarCenter('inbox');
      }
      updateExploreUnread(data.unread);
      renderRadarInbox();
    }
  } catch (error) {
    if (!signal.aborted && isRadarTab(tab)) {
      body.innerHTML = radarEmpty('动态监测加载失败', error.message,
        '<button class="workspace-btn" type="button" onclick="loadRadarCenter()">重试</button>');
    }
  } finally {
    if (radar.controller === controller) body.setAttribute('aria-busy', 'false');
  }
}

function updateRadarFilter(key, value) {
  if (!(key in radar.filters)) return;
  radar.filters[key] = value;
  radar.offset = 0;
  radar.selected.clear();
  syncRadarFilterControls();
  renderRadarSelection();
  return loadRadarCenter('inbox');
}

function resetRadarFilters() {
  radar.filters = { ...radar.filters, task_id: '', domain: '', source: '', verification: '', q: '' };
  document.querySelector('.radar-inbox-search input').value = '';
  updateRadarFilter('status', radar.filters.status);
}

function syncRadarFilterControls() {
  document.querySelectorAll('[data-radar-status]').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.radarStatus === radar.filters.status));
  });
  const count = Object.entries(radar.filters).filter(([key, value]) => key !== 'status' && key !== 'q' && value).length;
  const counter = document.getElementById('radarFiltersCount');
  counter.hidden = count === 0;
  counter.textContent = count;
}

function radarFacet(key, label, choices) {
  const value = String(radar.filters[key]);
  const items = [['', '不限'], ...choices];
  if (value && !items.some(([id]) => String(id) === value)) items.push([value, value]);
  return `<fieldset><legend>${label}</legend><div class="radar-facet-options">${items.map(([id, text]) =>
    `<button type="button" class="radar-choice" aria-pressed="${String(id) === value}" data-value="${escAttr(id)}" onclick="updateRadarFilter('${key}',this.dataset.value)">${escHtml(text)}</button>`
  ).join('')}</div></fieldset>`;
}

function renderRadarInbox() {
  syncRadarFilterControls();
  const facets = radar.facets;
  document.getElementById('radarFacets').innerHTML =
    radarFacet('task_id', '关注任务', (facets.tasks || []).map(task => [task.id, task.name])) +
    radarFacet('domain', '专业领域', (facets.domains || []).map(value => [value, value])) +
    radarFacet('source', '来源', (facets.sources || []).map(value => [value, value])) +
    radarFacet('verification', '核验状态', (facets.verifications || []).map(value => [value, radarTrustLabel(value)]));
  renderRadarSelection();

  const hasFilters = Object.entries(radar.filters).some(([key, value]) => key !== 'status' && value);
  const actions = hasFilters
    ? '<button class="workspace-btn" type="button" onclick="resetRadarFilters()">清除筛选</button>'
    : '<button class="workspace-btn" type="button" onclick="switchRadarTab(\'tasks\')">查看关注任务</button>';
  const empty = hasFilters
    ? radarEmpty('没有符合条件的动态', '可以换个关键词或调整筛选。', actions)
    : radarEmpty(radar.filters.status === 'unread' ? '没有待查看的动态' : '这里还没有动态',
      '已关注的主题和企业出现新进展时，会更新到收件箱。', actions);
  const markAll = radar.total && radar.filters.status === 'unread'
    ? '<button class="btn-text" type="button" onclick="markRadarInboxRead()">将筛选结果标为已读</button>' : '';
  const pagination = radar.offset || radar.nextOffset !== null
    ? `<nav class="radar-pagination" aria-label="收件箱分页"><span>第 ${radar.offset + 1}–${radar.offset + radar.results.length} 条，共 ${radar.total} 条</span><button class="workspace-btn" type="button" ${radar.offset ? '' : 'disabled'} onclick="changeRadarPage(-1)">上一页</button><button class="workspace-btn" type="button" ${radar.nextOffset === null ? 'disabled' : ''} onclick="changeRadarPage(1)">下一页</button></nav>` : '';
  document.getElementById('radarModalBody').innerHTML = `<div class="radar-list-heading"><span aria-live="polite">${radar.total} 条动态</span>${markAll}</div>
    ${radar.results.length ? `<div class="radar-list">${radar.results.map(renderRadarInboxItem).join('')}</div>` : empty}${pagination}`;
}

function radarOriginalAvailable(item) {
  return /^https?:\/\//i.test(item.url || '');
}

function renderRadarInboxItem(item) {
  const id = Number(item.id);
  const date = radarTime(item.published_at, 10) || radarTime(item.created_at, 10);
  const task = (item.radar_names || []).join('、');
  const metadata = [item.source_name, item.domain, date, task].filter(Boolean).join(' · ');
  const isUnread = !item.is_read && !item.is_ignored;
  const stateAction = isUnread ? 'read' : 'unread';
  const stateLabel = item.is_ignored ? '恢复到未读' : isUnread ? '标为已读' : '标为未读';
  return `<article class="radar-inbox-row ${isUnread ? 'is-unread' : ''}">
    <input type="checkbox" aria-label="选择 ${escAttr(item.title || '动态')}" ${radar.selected.has(id) ? 'checked' : ''} onchange="toggleRadarSelection(${id},this)">
    <div class="radar-inbox-copy">
      <div class="radar-item-meta"><span>${escHtml(radarTrustLabel(item.verification_level))}</span>${metadata ? `<small>${escHtml(metadata)}</small>` : ''}</div>
      <h3><button type="button" class="radar-title-button" onclick="openRadarItem(${id},this)">${escHtml(item.title || '未命名动态')}</button></h3>
      ${item.summary ? `<p>${escHtml(compactText(item.summary, 260))}</p>` : ''}
    </div>
    <div class="radar-item-actions">
      <button class="workspace-btn" type="button" onclick="radarResultAction(${id},'${stateAction}',this)">${stateLabel}</button>
      ${item.is_ignored ? '' : `<button class="btn-text" type="button" onclick="radarResultAction(${id},'ignore',this)">忽略</button>`}
    </div>
  </article>`;
}

function changeRadarPage(direction) {
  radar.offset = direction > 0 ? radar.nextOffset : Math.max(0, radar.offset - RADAR_PAGE_SIZE);
  radar.selected.clear();
  renderRadarSelection();
  document.getElementById('radarInboxPanel').scrollIntoView({ block: 'nearest' });
  return loadRadarCenter('inbox');
}

function toggleRadarSelection(id, input) {
  if (input.checked && radar.selected.size >= RADAR_BATCH_LIMIT) {
    input.checked = false;
    showToast('一次最多可选 20 条动态', 'warning');
    return;
  }
  if (input.checked) radar.selected.add(id);
  else radar.selected.delete(id);
  renderRadarSelection();
}

function renderRadarSelection() {
  const canImport = radar.results.some(item => radar.selected.has(Number(item.id)) && item.verification_level === 'content_verified' && !item.is_imported);
  document.getElementById('radarInboxSelection').innerHTML = radar.selected.size
    ? `<div class="radar-selection"><span>已选 <strong>${radar.selected.size}</strong> 条</span>
      <button class="workspace-btn" type="button" onclick="batchRadarAction('read',this)">标为已读</button>
      ${canImport ? '<button class="workspace-btn" type="button" onclick="batchRadarAction(\'import\',this)">入库已核验正文</button>' : ''}
      <button class="workspace-btn" type="button" onclick="batchRadarAction('ignore',this)">忽略</button></div>` : '';
}

async function radarResultAction(id, action, button) {
  button.disabled = true;
  try {
    await radarJson(`/api/knowledge-expand/radar-inbox/${id}/status`, 'POST', { action });
    radar.selected.delete(id);
    await loadRadarCenter('inbox');
  } catch (error) {
    showToast(error.message || '更新状态失败', 'error');
  } finally {
    button.disabled = false;
  }
}

async function batchRadarAction(action, button) {
  const ids = [...radar.selected];
  const resultIds = action === 'import'
    ? ids.filter(id => radar.results.some(item => Number(item.id) === id && item.verification_level === 'content_verified' && !item.is_imported))
    : ids;
  button.disabled = true;
  try {
    const data = await radarJson('/api/knowledge-expand/radar-inbox/batch', 'POST', { result_ids: resultIds, action });
    const failed = (data.results || []).filter(item => item.status === 'failed');
    const processed = new Set(resultIds);
    const failedIds = new Set(failed.map(item => Number(item.id)));
    radar.selected = new Set([...radar.selected].filter(id => !processed.has(id) || failedIds.has(id)));
    const message = action === 'import'
      ? `新增 ${data.imported || 0} 条，已有 ${data.duplicates || 0} 条${failed.length ? `，失败 ${failed.length} 条（${compactText(failed[0].message, 80)}）` : ''}`
      : `已更新 ${data.updated ?? resultIds.length} 条动态`;
    showToast(message, failed.length ? 'error' : 'success');
    await loadRadarCenter('inbox');
  } catch (error) {
    showToast(error.message || '批量处理失败', 'error');
  } finally {
    button.disabled = false;
  }
}

function markRadarInboxRead() {
  const filters = { ...radar.filters };
  delete filters.status;
  filters.task_id = Number(filters.task_id || 0);
  if (radar.newestId !== null) filters.through_result_id = radar.newestId;
  return openRadarDialog({
    title: '将筛选结果标为已读',
    body: `<p>将当前符合条件的 ${radar.total} 条未读动态标为已读。之后可在「全部」或「已读」中继续查看。</p>`,
    label: '全部标为已读',
    submit: () => radarJson('/api/knowledge-expand/radar-inbox/mark-all-read', 'POST', filters)
  }).then(data => {
    if (!data) return;
    radar.selected.clear();
    radar.offset = 0;
    updateExploreUnread(data.unread);
    showToast(`已标记 ${data.updated} 条动态`, 'success');
    return loadRadarCenter('inbox');
  });
}

function radarTaskLabel(task) {
  if (!task.enabled) return '已暂停';
  return ({ running: '检查中', failed: '检查失败', partial: '部分来源可用', idle: '待首次检查' })[task.last_status] || '关注中';
}

function renderRadarTasks() {
  const enabled = radar.tasks.filter(task => task.enabled).length;
  const rows = radar.tasks.map(task => {
    const id = Number(task.id);
    const config = task.effective_search_config || task.search_config || {};
    const enterprise = config.mode === 'finchina';
    const topics = enterprise ? config.companies || [] : config.domains || task.domains || [];
    const scope = enterprise ? topics.join('、') : config.query || topics.join('、') || '近期发布';
    const schedule = task.enabled && task.next_run_at ? '下次 ' + radarTime(task.next_run_at) : '';
    const previous = task.last_checked_at ? '上次 ' + radarTime(task.last_checked_at) : '尚未检查';
    const frequency = task.frequency_hours ? `每 ${task.frequency_hours} 小时` : '每日';
    const queryWindow = config.days ? `近 ${config.days} 天` : [config.date_from, config.date_to].filter(Boolean).join(' 至 ');
    const details = [enterprise ? '企业尽调' : '法律检索', frequency, queryWindow, previous, schedule].filter(Boolean).join(' · ');
    const error = task.last_error ? `<p class="radar-warning">${escHtml(compactText(task.last_error, 260))}</p>` : '';
    const status = task.enabled ? task.last_status : 'paused';
    return `<article class="radar-task-row">
      <div class="radar-task-copy">
        <div class="radar-task-title"><h3>${escHtml(task.name)}</h3><span class="radar-task-status" data-status="${escAttr(status)}">${radarTaskLabel(task)}</span></div>
        ${scope ? `<p class="radar-task-scope">${escHtml(scope)}</p>` : ''}
        <small>${escHtml(details)}</small>
        ${error}
      </div>
      <div class="radar-task-actions">
        <button class="workspace-btn" type="button" onclick="openRadarTaskInbox(${id},${Boolean(task.unread_count)})">${task.unread_count ? `${Number(task.unread_count)} 条未读` : '查看动态'}</button>
        <button class="workspace-btn" type="button" ${status === 'running' ? 'disabled' : ''} onclick="runRadarTask(${id},this)">立即检查</button>
        <details class="radar-task-menu">
          <summary aria-label="关注任务更多操作" class="workspace-btn">更多</summary>
          <div>
            <button type="button" onclick="this.closest('details').open=false;restoreRadarConfig(${id})">打开原条件</button>
            <button type="button" onclick="this.closest('details').open=false;toggleRadarTask(${id},${!task.enabled})">${task.enabled ? '暂停关注' : '恢复关注'}</button>
            <button type="button" class="radar-destructive" onclick="deleteRadarTask(${id},this.closest('details'))">删除任务</button>
          </div>
        </details>
      </div>
    </article>`;
  });
  document.getElementById('radarModalBody').innerHTML = rows.length
    ? `<div class="radar-list-heading"><span>${enabled} 项关注中，共 ${rows.length} 项任务</span></div><div class="radar-list">${rows.join('')}</div>`
    : radarEmpty('还没有关注任务', '完成一次法律检索或企业尽调后，可关注这组条件。', '<button class="workspace-btn primary" type="button" onclick="closeRadarCenter()">去法律检索</button>');
}

function openRadarTaskInbox(id, unread) {
  radar.filters = { status: unread ? 'unread' : 'all', task_id: String(id), domain: '', source: '', verification: '', q: '' };
  radar.offset = 0;
  radar.selected.clear();
  document.querySelector('.radar-inbox-search input').value = '';
  document.getElementById('radarFilters').open = true;
  renderRadarSelection();
  return switchRadarTab('inbox');
}

async function runRadarTask(id, button) {
  button.disabled = true;
  button.textContent = '检查中…';
  try {
    const data = await exploreRequest(`/api/knowledge-expand/radars/${id}/run`, { method: 'POST' });
    const partial = data.status === 'partial';
    showToast(`${partial ? '部分来源暂未返回' : '检查完成'}，新增 ${data.inserted || 0} 条`, partial ? 'warning' : 'success');
    await refreshRadarBadge();
  } catch (error) {
    showToast(error.message || '检查失败', 'error');
  } finally {
    button.disabled = false;
    button.textContent = '立即检查';
    await loadRadarCenter('tasks');
  }
}

async function toggleRadarTask(id, enabled) {
  try {
    await radarJson(`/api/knowledge-expand/radars/${id}`, 'PUT', { enabled });
    showToast(enabled ? '已恢复关注' : '已暂停关注', 'success');
    await loadRadarCenter('tasks');
  } catch (error) {
    showToast(error.message || '更新关注状态失败', 'error');
  }
}

function deleteRadarTask(id, menu) {
  const task = radar.tasks.find(item => Number(item.id) === id);
  if (!task) return;
  if (menu) menu.open = false;
  return openRadarDialog({
    title: '删除关注任务',
    body: `<p>删除「${escHtml(task.name)}」并停止后续检查？已发现的动态仍可在收件箱查看。</p><p>也可以返回任务列表，选择暂停关注。</p>`,
    label: '删除任务',
    destructive: true,
    returnFocus: menu?.querySelector('summary'),
    submit: () => exploreRequest(`/api/knowledge-expand/radars/${id}`, { method: 'DELETE' })
  }).then(async data => {
    if (!data) return;
    showToast('关注任务已删除', 'success');
    if (radar.filters.task_id === String(id)) radar.filters.task_id = '';
    if (radar.followedSearchId === id) {
      radar.followedSearchId = null;
      radar.followedSearch = null;
      document.getElementById('exploreFollow').textContent = '关注检索';
    }
    if (typeof forgetEnterpriseFollowedTask === 'function') forgetEnterpriseFollowedTask(id);
    await loadRadarCenter('tasks');
    await refreshRadarBadge();
  });
}

async function restoreRadarConfig(id) {
  const task = radar.tasks.find(item => Number(item.id) === id);
  const config = task?.effective_search_config || task?.search_config;
  if (!config) return;
  if (config.mode === 'finchina') {
    await openEnterpriseIntelligence();
    applyEnterpriseRadarConfig(config);
  } else {
    await restoreExploreSearchConfig(config);
  }
  showToast('已恢复关注任务的条件', 'success');
}

async function saveCurrentSearchAsRadar() {
  const config = getExploreSearchConfig();
  if (!config) {
    showToast('请先完成一次法律检索', 'warning');
    return;
  }
  if (radar.followedSearch === config) return openRadarCenter('tasks');
  const name = config.query || (config.domains || []).slice(0, 2).join('、') || '近期法律动态';
  const saved = await openRadarSetup({ name, search_config: config });
  if (saved) {
    radar.followedSearch = config;
    radar.followedSearchId = Number(saved.id);
    if (getExploreSearchConfig() === config) document.getElementById('exploreFollow').textContent = '查看关注任务';
  }
}

function openRadarSetup({ name, search_config: config }) {
  const fixedRange = config.date_from && config.date_to;
  const body = `<p>${fixedRange ? '这次检索使用了固定日期。持续关注会每天向前滚动，沿用原检索的天数。' : '每天检查一次。发现新的动态时，可以在收件箱查看。'}</p>
    <label class="radar-dialog-field">关注名称<input id="radarSetupName" name="name" type="text" maxlength="120" value="${escAttr(String(name).slice(0, 120))}" placeholder="例如：建设工程价款争议"></label>
    <label class="radar-check"><input name="feishu" type="checkbox">同时通过飞书接收简报（需已配置飞书）</label>`;
  return openRadarDialog({
    title: '开启持续关注',
    body,
    label: '确认关注',
    focus: '#radarSetupName',
    submit: form => {
      const taskName = form.elements.name.value.trim();
      if (!taskName) throw new Error('请填写关注名称');
      return radarJson('/api/knowledge-expand/radars', 'POST', {
        name: taskName,
        search_config: config,
        delivery_channels: form.elements.feishu.checked ? ['in_app', 'feishu'] : ['in_app']
      });
    }
  }).then(data => {
    if (data) showToast('已开启持续关注', 'success');
    return data;
  });
}

function openRadarDialog({ title, body, label, submit, actions = '', destructive = false, focus = '', returnFocus = document.activeElement }) {
  if (radar.dialog) closeRadarDialog();
  if (radar.dialog) return Promise.resolve(null);
  const dialog = document.getElementById('radarDialog');
  document.getElementById('radarDialogTitle').textContent = title;
  document.getElementById('radarDialogBody').innerHTML = body;
  document.getElementById('radarDialogError').hidden = true;
  document.getElementById('radarDialogActions').innerHTML = actions + (label
    ? `<button class="workspace-btn" type="button" onclick="closeRadarDialog()">取消</button><button class="workspace-btn primary ${destructive ? 'radar-destructive-action' : ''}" type="submit">${escHtml(label)}</button>`
    : '');
  dialog.classList.add('show');
  dialog.inert = false;
  dialog.setAttribute('aria-hidden', 'false');
  const workspace = document.querySelector('.workspace-shell');
  const workspaceWasInert = workspace.inert;
  const promise = new Promise(resolve => { radar.dialog = { submit, resolve, returnFocus, workspace, workspaceWasInert, busy: false }; });
  (focus && dialog.querySelector(focus) || dialog.querySelector('.modal-close')).focus();
  workspace.inert = true;
  document.body.classList.add('radar-dialog-open');
  return promise;
}

function closeRadarDialog(result = null) {
  if (!radar.dialog || radar.dialog.busy) return;
  const { resolve, returnFocus, workspace, workspaceWasInert } = radar.dialog;
  radar.dialog = null;
  const dialog = document.getElementById('radarDialog');
  workspace.inert = workspaceWasInert;
  document.body.classList.remove('radar-dialog-open');
  if (returnFocus?.isConnected) returnFocus.focus();
  else document.activeElement?.blur();
  dialog.inert = true;
  dialog.setAttribute('aria-hidden', 'true');
  dialog.classList.remove('show');
  resolve(result);
}

async function submitRadarDialog() {
  const state = radar.dialog;
  if (!state?.submit || state.busy) return;
  const dialog = document.getElementById('radarDialog');
  const form = dialog.querySelector('form');
  const button = form.querySelector('button[type="submit"]');
  const error = document.getElementById('radarDialogError');
  const label = button.textContent;
  error.hidden = true;
  state.busy = true;
  button.disabled = true;
  button.textContent = '处理中…';
  try {
    const data = await state.submit(form);
    state.busy = false;
    closeRadarDialog(data);
  } catch (failure) {
    error.textContent = failure.message || '操作未完成，请重试。';
    error.hidden = false;
  } finally {
    state.busy = false;
    button.disabled = false;
    button.textContent = label;
  }
}

document.addEventListener('keydown', event => {
  if (!radar.dialog) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    closeRadarDialog();
  } else if (event.key === 'Tab') {
    const focusable = [...document.querySelectorAll('#radarDialog button:not([disabled]), #radarDialog input:not([disabled])')]
      .filter(element => element.getClientRects().length);
    const first = focusable[0];
    const last = focusable.at(-1);
    if (event.shiftKey ? document.activeElement === first : document.activeElement === last) {
      event.preventDefault();
      (event.shiftKey ? last : first)?.focus();
    }
  }
}, true);

function radarItemById(id) {
  return radar.results.find(item => Number(item.id) === id)
    || radar.digestDetail?.results?.find(item => Number(item.id) === id);
}

function radarStructuredFields(body) {
  return String(body || '').split(/\r?\n/).map(line => line.trim()).filter(Boolean).map(line => {
    const split = line.search(/[：:]/);
    return split > 0 ? [line.slice(0, split), line.slice(split + 1).trim()] : ['记录内容', line];
  });
}

async function openRadarItem(id, button) {
  const tab = radar.tab;
  button.disabled = true;
  try {
    let item = radarItemById(id);
    if (!item || item.body_text === undefined) {
      item = await exploreRequest(`/api/knowledge-expand/radar-results/${id}`);
    }
    if (!button.isConnected || !isRadarTab(tab)) return;
    const structured = item.verification_level === 'structured_data';
    const date = radarTime(item.published_at, 10) || '发布日期待核验';
    const meta = [radarTrustLabel(item.verification_level), item.source_name, item.domain, date].filter(Boolean).join(' · ');
    const fields = structured ? radarStructuredFields(item.body_text) : [];
    const body = !structured && item.verification_level === 'content_verified'
      ? String(item.body_text || '').replace(/<\/(?:p|div|li|h[1-6])>/gi, '\n').replace(/<br\s*\/?>/gi, '\n').replace(/<[^>]*>/g, '').trim() : '';
    const preview = body ? body.slice(0, 8000) + (body.length > 8000 ? '\n\n… 完整内容请查阅原文。' : '') : item.summary;
    const actions = [
      radarOriginalAvailable(item) ? `<button class="workspace-btn" type="button" onclick="openResolvedRadarOriginal(${id})">打开原文</button>` : '',
      structured ? '' : `<button class="workspace-btn" type="button" onclick="addRadarResultToProject(${id})">加入研究项目</button>
        <button class="workspace-btn primary" type="button" onclick="importRadarResult(${id},this)" ${item.is_imported ? 'disabled' : ''}>${item.is_imported ? '已入知识库' : '加入知识库'}</button>`
    ].join('');
    openRadarDialog({
      title: item.title || '动态详情',
      returnFocus: button,
      body: `<div class="radar-preview-meta">${escHtml(meta)}</div>
        ${preview ? `<p class="radar-preview-summary">${escHtml(preview)}</p>` : ''}
        ${fields.length ? `<dl class="radar-preview-fields">${fields.map(([label, value]) => `<div><dt>${escHtml(label)}</dt><dd>${escHtml(value)}</dd></div>`).join('')}</dl>` : ''}
        ${!preview && !fields.length ? '<p>该动态暂无摘要。</p>' : ''}`,
      actions
    });
  } catch (error) {
    showToast(error.message || '详情加载失败', 'error');
  } finally {
    button.disabled = false;
  }
}

function isNativeShellRuntime() {
  try {
    return new URLSearchParams(window.top.location.search).get('native-shell') === '1';
  } catch {
    return new URLSearchParams(window.location.search).get('native-shell') === '1';
  }
}

function openNativeShellExternal(url) {
  window.location.href = 'legalkb-external://open?url=' + encodeURIComponent(url);
}

async function openResolvedRadarOriginal(id) {
  const nativeShell = isNativeShellRuntime();
  const popup = nativeShell ? null : window.open('about:blank', '_blank');
  if (popup) popup.opener = null;
  try {
    const data = await exploreRequest(`/api/knowledge-expand/original-url/${id}`);
    const target = new URL(data.url);
    if (!['http:', 'https:'].includes(target.protocol)) throw new Error('原文链接不可用');
    if (data.status === 'search_fallback') showToast(data.message || '已打开原文搜索页', 'warning');
    if (nativeShell) openNativeShellExternal(target.href);
    else if (popup) popup.location.href = target.href;
    else window.open(target.href, '_blank', 'noopener');
  } catch (error) {
    popup?.close();
    showToast(error.message || '原文链接打开失败', 'error');
  }
}

async function reloadRadarAfterFiling(id) {
  for (const items of [radar.results, radar.digestDetail?.results || []]) {
    const item = items.find(row => Number(row.id) === id);
    if (item) {
      item.is_imported = 1;
      item.is_read = 1;
    }
  }
  radar.selected.delete(id);
  if (isRadarTab('inbox')) await loadRadarCenter('inbox');
  else {
    if (isRadarTab('digests')) renderRadarDigests();
    await refreshRadarBadge();
  }
}

async function importRadarResult(id, button) {
  const dialog = radar.dialog;
  button.disabled = true;
  button.textContent = '入库中…';
  try {
    await exploreRequest(`/api/authority-watch/results/${id}/import`, { method: 'POST' });
    if (radar.dialog === dialog) closeRadarDialog();
    showToast('已加入知识库', 'success');
    await reloadRadarAfterFiling(id);
  } catch (error) {
    showToast(error.message || '加入知识库失败', 'error');
  } finally {
    button.disabled = false;
    button.textContent = '加入知识库';
  }
}

async function addRadarResultToProject(id) {
  const tab = radar.tab;
  const back = radar.dialog?.returnFocus || document.activeElement;
  closeRadarDialog();
  try {
    const { projects = [] } = await exploreRequest('/api/research-projects');
    if (radar.dialog || !isRadarTab(tab)) return;
    if (!projects.length) {
      await openRadarDialog({
        title: '暂无研究项目',
        body: '<p>先在「案件研究」创建研究项目，再将动态加入该项目。</p>',
        returnFocus: back
      });
      return;
    }
    const selection = openRadarDialog({
      title: '加入研究项目',
      body: `<p>选择一个项目，正文会同时收入知识库。</p>
        <label class="radar-dialog-field">查找研究项目<input id="radarProjectSearch" type="search"></label>
        <div class="radar-project-choices" id="radarProjectChoices"></div><p id="radarProjectHint" role="status" hidden></p>`,
      returnFocus: back,
      focus: '#radarProjectSearch',
      label: '确认加入',
      submit: form => {
        const data = new FormData(form);
        const projectId = data.get('project_id');
        if (!projectId) throw new Error('请先选择研究项目');
        const body = new FormData();
        body.append('project_id', projectId);
        return exploreRequest(`/api/authority-watch/results/${id}/add-to-project`, { method: 'POST', body });
      }
    });
    const search = document.getElementById('radarProjectSearch');
    if (!search) return;
    const choices = document.getElementById('radarProjectChoices');
    const hint = document.getElementById('radarProjectHint');
    const visibleLimit = 50;
    const renderChoices = () => {
      const query = search.value.trim().toLowerCase();
      const checked = Number(choices.querySelector('input:checked')?.value);
      const matches = projects.filter(project => String(project.name || '').toLowerCase().includes(query));
      choices.innerHTML = matches.slice(0, visibleLimit).map(project => `<label class="radar-check"><input type="radio" name="project_id" value="${Number(project.id)}" ${Number(project.id) === checked ? 'checked' : ''}>${escHtml(project.name)}</label>`).join('');
      choices.hidden = !matches.length;
      hint.hidden = matches.length > 0 && matches.length <= visibleLimit;
      hint.textContent = matches.length ? `找到 ${matches.length} 个项目，可再输入几个字缩小范围。` : '未找到匹配的研究项目。';
    };
    search.addEventListener('input', renderChoices);
    renderChoices();
    const result = await selection;
    if (result) {
      showToast('已加入研究项目和知识库', 'success');
      await reloadRadarAfterFiling(id);
    }
  } catch (error) {
    showToast(error.message || '研究项目加载失败', 'error');
  }
}

function radarDigestCount(digest) {
  return digest.result_count ?? parseJsonArray(digest.result_ids_json).length;
}

function renderRadarDigestText(markdown, hasResults) {
  const sections = [];
  let section = { heading: '概况', lines: [] };
  for (const raw of String(markdown || '').split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || /^#\s+/.test(line)) continue;
    if (/^#{2,4}\s+/.test(line)) {
      if (section.lines.length) sections.push(section);
      section = { heading: line.replace(/^#{2,4}\s+/, ''), lines: [] };
      continue;
    }
    const clean = line.replace(/\[([^\]]+)\]\(https?:\/\/[^)]+\)/g, '$1')
      .replace(/https?:\/\/\S+/g, '').replace(/\*\*|\x60/g, '');
    if (clean) section.lines.push(clean);
  }
  if (section.lines.length) sections.push(section);
  return sections
    .filter(part => !hasResults || part.heading !== '重点情报')
    .map(part => `<section class="radar-digest-section"><h4>${escHtml(part.heading)}</h4>${
      part.lines.map(line => `<p>${escHtml(line.replace(/^[-*]\s+/, '• ').trim())}</p>`).join('')
    }</section>`).join('');
}

function renderRadarDigests() {
  const host = document.getElementById('radarModalBody');
  const generate = '<button class="workspace-btn" type="button" onclick="generateRadarDigest(this)">整理今日简报</button>';
  if (!radar.digests.length) {
    host.innerHTML = radarEmpty('暂无每日简报', '关注任务出现新动态后，可在这里集中查看。', generate);
    return;
  }
  const active = radar.digestDetail;
  const content = document.getElementById('radarDigestReader');
  if (!content) {
    host.innerHTML = `<div class="radar-list-heading"><span>每日简报</span>${generate}</div>
      <div class="radar-digest-layout"><nav class="radar-digest-archive" id="radarDigestArchive" aria-label="往期简报"></nav>
        <article class="radar-digest-reader" id="radarDigestReader"></article></div>`;
  }
  document.getElementById('radarDigestArchive').innerHTML = radar.digests.map(item => `
    <button type="button" data-digest-id="${Number(item.id)}" ${item.id === radar.digestId ? 'aria-current="date"' : ''} onclick="selectRadarDigest(${Number(item.id)},{preserveFocus:true})">
      <strong>${escHtml(item.digest_date || radarTime(item.created_at, 10) || item.title || '每日简报')}</strong>
      <small>${Number(radarDigestCount(item))} 条动态${item.is_read ? '' : ' · 未读'}</small>
    </button>`).join('');
  const reader = document.getElementById('radarDigestReader');
  if (!active) {
    reader.innerHTML = '<p class="radar-loading" role="status">正在读取简报…</p>';
    return;
  }
  const results = (active.results || []).filter(item => !item.is_ignored);
  const status = ({ sent: '已发送至飞书', failed: '飞书发送失败', sending: '飞书发送状态待确认' })[active.feishu_status] || '应用内';
  reader.innerHTML = `<header><h3>${escHtml(active.title || '每日简报')}</h3><p>${
    escHtml([radarTime(active.created_at), `${results.length} 条动态`, status].filter(Boolean).join(' · '))
  }</p></header>
    ${renderRadarDigestText(active.markdown, results.length)}
    ${results.length ? `<section class="radar-digest-section radar-digest-items"><h4>本期动态</h4><div>${results.slice(0, radar.digestLimit).map(item => `
      <article><h5><button type="button" class="radar-title-button" onclick="openRadarItem(${Number(item.id)},this)">${escHtml(item.title || '未命名动态')}</button></h5>
      <p>${escHtml([item.source_name, radarTime(item.published_at, 10), radarTrustLabel(item.verification_level)].filter(Boolean).join(' · '))}</p></article>`
    ).join('')}</div>${results.length > radar.digestLimit ? '<button type="button" class="workspace-btn" onclick="showMoreRadarDigestItems()">查看更多本期动态</button>' : ''}</section>` : ''}`;
}

function showMoreRadarDigestItems() {
  radar.digestLimit += RADAR_PAGE_SIZE;
  renderRadarDigests();
}

async function selectRadarDigest(id, { preserveFocus = false } = {}) {
  const indexItem = radar.digests.find(item => item.id === id);
  if (!indexItem) return;
  radar.digestController?.abort();
  const controller = new AbortController();
  radar.digestController = controller;
  radar.digestId = id;
  radar.digestDetail = null;
  radar.digestLimit = RADAR_PAGE_SIZE;
  renderRadarDigests();
  const isCurrent = () => isRadarTab('digests') && radar.digestController === controller;
  const restoreFocus = () => {
    if (preserveFocus) document.querySelector(`[data-digest-id="${Number(id)}"]`)?.focus({ preventScroll: true });
  };
  restoreFocus();
  try {
    const detail = await exploreRequest(`/api/knowledge-expand/radar-digests/${id}?brief=1`, { signal: controller.signal });
    if (!isCurrent()) return;
    radar.digestDetail = detail;
    renderRadarDigests();
    if (document.activeElement === document.body) restoreFocus();
    if (!detail.is_read) {
      try {
        const stamp = new URLSearchParams({ through_created_at: detail.created_at || '' });
        await exploreRequest(`/api/knowledge-expand/radar-digests/${id}/read?${stamp}`, { method: 'POST' });
        indexItem.is_read = 1;
        const readLabel = document.querySelector(`[data-digest-id="${Number(id)}"] small`);
        if (readLabel) readLabel.textContent = `${Number(radarDigestCount(indexItem))} 条动态`;
      } catch (error) {
        if (isCurrent()) showToast(error.message || '简报阅读状态未更新', 'warning');
      }
    }
  } catch (error) {
    if (!controller.signal.aborted && isCurrent()) document.getElementById('radarDigestReader').innerHTML = radarEmpty(
      '简报详情加载失败', error.message,
      `<button class="workspace-btn" type="button" onclick="selectRadarDigest(${Number(id)})">重试</button>`
    );
  }
}

async function generateRadarDigest(button) {
  button.disabled = true;
  button.textContent = '整理中…';
  try {
    const digest = await exploreRequest('/api/knowledge-expand/radar-digests/generate', { method: 'POST' });
    if (digest.generated === false) {
      showToast(digest.message || '过去 24 小时暂无新增动态', 'success');
      return;
    }
    radar.digestId = digest.id || null;
    await loadRadarCenter('digests');
    showToast('今日简报已整理', 'success');
    await loadHomeSummary();
  } catch (error) {
    showToast(error.message || '简报整理失败', 'error');
  } finally {
    button.disabled = false;
    button.textContent = '整理今日简报';
  }
}
