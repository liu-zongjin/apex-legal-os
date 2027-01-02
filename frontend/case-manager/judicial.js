
const JM_API = '/api/case-manager/judicial-messages';
const JM_AUTOMATION_API = '/api/case-manager/judicial-automation/settings';
function openManualJudicialImport() {
  if (!requireOnlineAction()) return;
  const editor = state.editing = { tab: 'judicialMessages', mode: 'import' };
  const message = formSection('短信内容', '确认后分析并建议关联案件，不会直接创建开庭或待办', `
    <div class="notice-composer">
      <textarea id="jmImportText" aria-label="短信内容" maxlength="100000" placeholder="粘贴短信原文，或从文本文件、截图中读取"></textarea>
      <div class="notice-tools">
        <input id="jmImportFile" type="file" hidden accept=".txt,.png,.jpg,.jpeg,.webp">
        <button class="btn notice-file" type="button" onclick="$('jmImportFile').click()">${caseHomeIcon('clip')}选择文件</button>
        <span id="jmImportName">TXT、PNG、JPG 或 WebP，最大 8 MB</span>
        <button class="btn notice-run" type="button" id="jmImportPreview" disabled>读取并填入${caseHomeIcon('right', 13)}</button>
      </div>
    </div>
    <p id="jmImportStatus" role="status"></p>`, 'message');
  const metadata = formSection('收件信息', '不确定时可留空', `<div class="form-grid">
    ${field('sender', '发件人', '', '', 'text', 'id="jmImportSender" maxlength="100" placeholder="号码或名称"')}
    ${field('received_at', '接收时间', '', '', 'datetime-local', 'id="jmImportReceived"')}
  </div>`, 'history');
  showMatterEditor('新增司法短信', 'message', `<div class="reminder-fields judicial-import">${message}${metadata}</div>`, '确认导入并分析', commit, {agentMenu: true});
  const commitButton = $('drawerFoot').querySelector('.primary');
  commitButton.id = 'jmImportCommit';
  const file = $('jmImportFile'), preview = $('jmImportPreview'), text = $('jmImportText'), status = $('jmImportStatus');
  const choose = file.nextElementSibling, sender = $('jmImportSender'), received = $('jmImportReceived');
  let source = 'manual-text';
  const isCurrent = () => state.editing === editor && text.isConnected;
  const canPreview = () => file.files.length > 0 && file.files[0].size <= 8 * 1024 * 1024;
  function setBusy(busy) {
    choose.disabled = text.readOnly = sender.readOnly = received.readOnly = busy;
    setRecognitionBusy(commitButton, busy);
    preview.disabled = busy || !canPreview();
  }
  file.onchange = () => {
    const selected = file.files[0];
    $('jmImportName').textContent = selected?.name || 'TXT、PNG、JPG 或 WebP，最大 8 MB';
    preview.disabled = !canPreview();
    status.textContent = selected && preview.disabled ? '文件不能超过 8 MB，请重新选择。' : '';
  };
  preview.onclick = async () => {
    if (!isCurrent() || preview.disabled || !canPreview()) return;
    const form = new FormData();
    form.append('file', file.files[0]);
    setBusy(true);
    status.textContent = '正在读取，请稍候…';
    try {
      const data = await api(JM_API + '/import-preview', { method: 'POST', body: form });
      if (!isCurrent()) return;
      text.value = data.text;
      source = data.source;
      status.textContent = '请核对并修改识别结果，确认后才会导入。';
      text.focus();
    } catch (error) {
      if (isCurrent()) status.textContent = error.message;
    } finally { setBusy(false); }
  };
  async function commit(agent = '') {
    if (!isCurrent() || commitButton.disabled) return;
    if (!text.value.trim()) return toast('请先粘贴短信或读取文件');
    const payload = { text: text.value.trim(), source, sender: sender.value, received_at: received.value, confirmed: true };
    setBusy(true);
    status.textContent = agent ? `正在导入并使用 ${recognitionAgentNames[agent]} 分析…` : '正在导入并分析…';
    try {
      const data = await api(JM_API + '/import', {
        method: 'POST', headers: {'Content-Type': 'application/json', ...recognitionHeaders(agent)},
        body: JSON.stringify(payload),
      });
      if (activeTab === 'judicialMessages') await loadJudicialMessages();
      if (!isCurrent()) return;
      closeEditor();
      await openJudicialMessage(data.id);
      toast(data.duplicate ? '该短信已导入，已打开原记录' : '已导入，请核对分析和案件关联建议');
    } catch (error) {
      if (isCurrent()) status.textContent = error.message;
    } finally { setBusy(false); }
  }
}
const JM_STATUS_LABELS = { pending:'待分类', suggested:'建议确认', confirmed:'已归类/关联', auto_written:'自动归入', ignored:'已忽略' };
const JM_DEST_LABELS = { hearing:'开庭/听证记录', todo:'待办提醒', preservation:'财产保全', ledger:'案件台账', memo:'研究备忘录' };

function linkifyJudicialMessageText(value, completeValue = value) {
  const text = String(value ?? '');
  const completeText = String(completeValue ?? text);
  const pattern = /https?:\/\/[^\s<>"'，。；！！？）\]】]+/gi;
  let html = '';
  let cursor = 0;
  for (const match of text.matchAll(pattern)) {
    let url = match[0].replace(/[.,;:!?]+$/g, '');
    if (!url) continue;
    html += esc(text.slice(cursor, match.index));
    const clippedInsideUrl = completeText.length > text.length
      && Number(match.index) + match[0].length === text.length
      && /[A-Za-z0-9/?#&=._%+\-]/.test(completeText.charAt(text.length));
    html += clippedInsideUrl ? esc(url) : `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer" title="在新页面打开（请先核对域名）" onclick="event.stopPropagation()">${esc(url)}</a>`;
    cursor = Number(match.index) + url.length;
  }
  return html + esc(text.slice(cursor));
}

function judicialStatusBadge(status) {
  const cls = status === 'auto_written' ? 'auto' : status === 'confirmed' ? 'confirmed' : status === 'pending' ? 'pending' : '';
  return `<span class="jm-badge ${cls}">${esc(JM_STATUS_LABELS[status] || status || '待处理')}</span>`;
}

let judicialListLoadSequence = 0;
async function loadJudicialMessages(preserveScroll = false, background = false) {
  const sequence = ++judicialListLoadSequence;
  if (state.offlineMode) {
    state.judicialMessages.statusData = null;
    if (activeTab === 'judicialMessages') renderJudicialMessages();
    return;
  }
  const jm = state.judicialMessages;
  const {page, q, status, category, dateFrom, dateTo, newOnly} = jm;
  const params = new URLSearchParams({ page:String(page), page_size:String(jm.pageSize) });
  if (q) params.set('q', q);
  if (status) params.set('status', status);
  if (category) params.set('category', category);
  if (dateFrom) params.set('date_from', dateFrom);
  if (dateTo) params.set('date_to', dateTo);
  if (newOnly) params.set('new_only', '1');
  try {
    const previousNewCount = Number(jm.statusData?.new_count || 0);
    const hadPreviousStatus = Boolean(jm.statusData);
    const [statusData, listData] = await Promise.all([api(`${JM_API}/status`), api(`${JM_API}?${params}`)]);
    if (sequence !== judicialListLoadSequence || state.offlineMode) return;
    if (background && !judicialRefreshAllowed()) {
      scheduleJudicialArrival();
      return;
    }
    jm.loadedFilters = {page, q, status, category, dateFrom, dateTo, newOnly};
    jm.statusData = statusData;
    jm.items = listData.items || [];
    jm.total = Number(listData.total || 0);
    jm.categories = listData.categories || [];
    const pending = Number(statusData.counts?.pending || 0) + Number(statusData.counts?.suggested || 0);
    const currentNewCount = Number(statusData.new_count || 0);
    const badge = $('judicialMessageBadge');
    if (badge) {
      const changed = badge.textContent !== String(pending) || badge.classList.contains('has-new') !== (currentNewCount > 0);
      badge.textContent = pending;
      badge.classList.toggle('has-new', currentNewCount > 0);
      if (changed) updateCaseNavGlass();
      badge.title = currentNewCount ? `待处理 ${pending} 条，其中新增 ${currentNewCount} 条` : `待处理 ${pending} 条`;
    }
    if (hadPreviousStatus && currentNewCount > previousNewCount) {
      toast(`新收到 ${currentNewCount - previousNewCount} 条司法短信，请及时查看`);
    }
  } catch (e) {
    if (sequence !== judicialListLoadSequence) return;
    if (background) return; // Keep current rows through a temporary outage. The next heartbeat retries.
    // If the query failed, keep the controls consistent with the rows still on screen.
    if (jm.loadedFilters) Object.assign(jm, jm.loadedFilters);
    toast(e.message || '司法短信加载失败');
  }
  if (activeTab === 'judicialMessages') renderJudicialMessages(preserveScroll);
  if (activeTab === 'home') await caseHomeRefreshSMS();
}

// The desktop changes stream contains only an invalidation. Coalesce a backlog
// and defer during edits, including if typing starts while the read is in flight.
let judicialArrivalTimer;
function judicialRefreshAllowed() {
  return activeTab === 'judicialMessages' && !document.hidden && window.ApexLifecycle?.active !== false &&
    !state.offlineMode && !state.editing && !state.judicialMessages.selectedIds?.length &&
    !document.querySelector('.jm-dd.open, .jm-page :is(input, textarea, select, [contenteditable=true]):focus');
}
function scheduleJudicialArrival() {
  if (judicialArrivalTimer || activeTab !== 'judicialMessages') return;
  const refresh = () => {
    judicialArrivalTimer = null;
    if (activeTab !== 'judicialMessages' || document.hidden || window.ApexLifecycle?.active === false) return;
    if (judicialRefreshAllowed()) void loadJudicialMessages(true, true);
    else judicialArrivalTimer = setTimeout(refresh, 1000);
  };
  judicialArrivalTimer = setTimeout(refresh, 200);
}

function setJudicialFilter(key, value) {
  const jm = state.judicialMessages;
  jm[key] = value;
  jm.page = 1;
  jm.selectedIds = [];
  loadJudicialMessages();
}

function toggleJmCategoryDropdown(event) {
  event.stopPropagation();
  const dd = event.currentTarget.closest('.jm-dd');
  if (!dd) return;
  const wasOpen = dd.classList.contains('open');
  closeJmCategoryDropdown();
  if (!wasOpen) {
    // The category control can wrap to either end of the filter row.
    dd.classList.toggle('align-end', dd.getBoundingClientRect().left > window.innerWidth / 2);
    dd.classList.add('open');
    dd.querySelector('.jm-dd-trigger')?.setAttribute('aria-expanded', 'true');
  }
}

function closeJmCategoryDropdown() {
  document.querySelectorAll('.jm-dd.open').forEach(el => {
    el.classList.remove('open');
    el.querySelector('.jm-dd-trigger')?.setAttribute('aria-expanded', 'false');
  });
  document.querySelectorAll('.list-hero-wrap.filter-menu-open').forEach(el => el.classList.remove('filter-menu-open'));
}

document.addEventListener('click', event => {
  const option = event.target.closest('.jm-dd-option');
  if (option) {
    const dd = option.closest('.jm-dd');
    closeJmCategoryDropdown();
    if (dd?.id === 'jmReviewCategory') {
      setJudicialCategory(option.dataset.value);
      $('jmCategory').focus();
    } else if (dd && dd.id === 'jmCategoryDd') {
      const value = option.getAttribute('data-value') || '';
      if (String(state.judicialMessages.category || '') !== value) setJudicialFilter('category', value);
    } else if (dd && dd.id === 'listFieldDd') {
      const value = option.getAttribute('data-value') || 'all';
      const labelEl = dd.querySelector('.jm-dd-label');
      if (labelEl) labelEl.textContent = (LIST_FIELD_OPTIONS.find(([field]) => field === value) || LIST_FIELD_OPTIONS[0])[1];
      dd.querySelectorAll('.jm-dd-option').forEach(el => el.classList.toggle('active', (el.getAttribute('data-value') || 'all') === value));
      if (state.searchField !== value) { state.searchField = value; searchList(); }
    }
    return;
  }
  if (!event.target.closest('.jm-dd')) closeJmCategoryDropdown();
});
document.addEventListener('keydown', event => {
  if (event.key !== 'Escape') return;
  if ($('jmReviewCategory')?.classList.contains('open')) {
    event.preventDefault();
    closeJmCategoryDropdown();
    $('jmCategory').focus();
    return;
  }
  closeJmCategoryDropdown();
  if (!event.defaultPrevented && !event.isComposing && state.editing?.inboxReturn && !document.querySelector('dialog[open]')) {
    event.preventDefault();
    closeEditor();
  }
});

function toggleListFieldDropdown(event) {
  event.stopPropagation();
  const dd = $('listFieldDd');
  if (!dd) return;
  const wasOpen = dd.classList.contains('open');
  closeJmCategoryDropdown();
  if (!wasOpen) {
    dd.classList.add('open');
    dd.querySelector('.jm-dd-trigger')?.setAttribute('aria-expanded', 'true');
    dd.closest('.list-hero-wrap')?.classList.add('filter-menu-open');
  }
}
function setListDue(value) {
  if (state.due === value) return;
  clearTimeout(loadTimer);
  state.due = value;
  if (value === 'overdue' && state.hideOverdue) setHideOverdue(false);
  loadList();
}

function syncJudicialSelectionControls() {
  const selected = new Set(state.judicialMessages.selectedIds || []);
  const pageIds = state.judicialMessages.items.map(item => Number(item.id));
  const count = $('jmBulkSelectedCount');
  if (count) count.textContent = `已选择 ${selected.size} 条`;
  const selectAll = $('jmSelectAllMessages');
  if (selectAll) {
    const selectedOnPage = pageIds.filter(id => selected.has(id)).length;
    selectAll.checked = pageIds.length > 0 && selectedOnPage === pageIds.length;
    selectAll.indeterminate = selectedOnPage > 0 && selectedOnPage < pageIds.length;
  }
  document.querySelectorAll('[data-jm-bulk-action]').forEach(button => { button.disabled = selected.size === 0; });
  const bulkFloat = $('jmBulkFloat');
  if (bulkFloat) bulkFloat.classList.toggle('is-visible', selected.size > 0);
}

function toggleJudicialSelection(messageId, checked, checkbox = null) {
  const selected = new Set(state.judicialMessages.selectedIds || []);
  if (checked) selected.add(Number(messageId)); else selected.delete(Number(messageId));
  state.judicialMessages.selectedIds = [...selected];
  checkbox?.closest('.jm-card')?.classList.toggle('selected', checked);
  syncJudicialSelectionControls();
}

function toggleJudicialPageSelection(checked) {
  const jm = state.judicialMessages;
  const selected = new Set(jm.selectedIds || []);
  jm.items.forEach(item => {
    if (checked) selected.add(Number(item.id)); else selected.delete(Number(item.id));
  });
  jm.selectedIds = [...selected];
  document.querySelectorAll('.jm-card-select').forEach(input => {
    input.checked = checked;
    input.closest('.jm-card')?.classList.toggle('selected', checked);
  });
  syncJudicialSelectionControls();
}

async function markJudicialMessagesRead(messageIds = [], allNew = false) {
  try {
    const result = await api(`${JM_API}/read-bulk`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message_ids:messageIds,all_new:allNew})});
    const ids = new Set((messageIds || []).map(Number));
    state.judicialMessages.items.forEach(item => { if (allNew || ids.has(Number(item.id))) item.is_new = 0; });
    if (state.judicialMessages.statusData) {
      state.judicialMessages.statusData.new_count = Math.max(0, Number(state.judicialMessages.statusData.new_count || 0) - Number(result.read_count || 0));
    }
    const badge = $('judicialMessageBadge');
    if (badge) badge.classList.toggle('has-new', Number(state.judicialMessages.statusData?.new_count || 0) > 0);
    if (allNew) {
      state.judicialMessages.newOnly = false;
      await loadJudicialMessages();
      toast(`已将 ${Number(result.read_count || 0)} 条新增短信标为已读`);
    } else if (activeTab === 'judicialMessages') {
      renderJudicialMessages(true);
    }
  } catch (e) { toast(e.message || '标记已读失败'); }
}

function setJudicialNewOnly(enabled) {
  const jm = state.judicialMessages;
  jm.newOnly = Boolean(enabled);
  jm.page = 1;
  jm.selectedIds = [];
  loadJudicialMessages();
}

async function bulkDeleteJudicialMessages(messageIds = null) {
  if (!requireOnlineAction()) return;
  const ids = messageIds || state.judicialMessages.selectedIds || [];
  if (!ids.length) return toast('请先选择需要删除的短信');
  if (!confirm(`确认从司法短信模块删除选中的 ${ids.length} 条短信？\n\n删除后无法撤销。这里只会清除本模块中的短信正文与分析数据，不会删除 Mac/iCloud“信息”中的原短信，也不会删除已经写入的开庭、待办、台账或备忘录。系统仍会保留不可逆去重指纹，防止同一条短信被重新导入。`)) return;
  try {
    const result = await api(`${JM_API}/delete-bulk`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message_ids:ids})});
    state.judicialMessages.selectedIds = [];
    closeEditor();
    const linked = Number(result.linked_count || 0);
    toast(`已删除 ${Number(result.deleted_count || 0)} 条短信${linked ? `；${linked} 条的案件记录已安全保留` : ''}`);
    await loadJudicialMessages();
    await loadDashboard();
  } catch (e) { toast(e.message || '批量删除失败'); }
}

async function bulkIgnoreJudicialMessages() {
  if (!requireOnlineAction()) return;
  const ids = state.judicialMessages.selectedIds || [];
  if (!ids.length) return toast('请先选择需要忽略的短信');
  if (!confirm(`确认忽略选中的 ${ids.length} 条短信？\n\n仅忽略这些短信，不会屏蔽相关案件、案号或发件人，也不会影响此后收到的新短信。原文将立即清除，仅保留不可逆去重指纹。`)) return;
  try {
    const result = await api(`${JM_API}/ignore-bulk`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message_ids:ids})});
    state.judicialMessages.selectedIds = [];
    toast(`已忽略 ${Number(result.ignored_count || 0)} 条短信；不影响后续新短信`);
    await loadJudicialMessages();
    await loadDashboard();
  } catch (e) { toast(e.message || '批量处理失败'); }
}

function judicialOpenPhoneInbox() {
  if (window.parent !== window && ['localhost','127.0.0.1'].includes(location.hostname)) {
    window.parent.postMessage({type:'apex:open-phone-sms',version:1}, location.origin);
  } else toast('请在电脑工作台打开「设置」中的「手机同步」。');
}

function judicialHealthHtml() {
  if(judicialManualOnly())return '<div class="jm-status-strip"><button type="button" class="btn" onclick="judicialOpenPhoneInbox()">连接手机收司法短信</button><div class="jm-status-item"><span>iPhone 用自带的「快捷指令」，安卓用短信助手。收到新通知后，列表自动刷新。</span></div></div>';
  const health = state.judicialMessages.statusData;
  if (!health) return `<div class="jm-status-strip"><div class="jm-status-item error"><i class="jm-dot"></i><span class="jm-status-label">运行状态</span><strong>${state.offlineMode ? '离线模式不可读取短信' : '正在检查…'}</strong></div></div>`;
  const source = judicialSourceStatus(health);
  const permissionText = { ready:'可以读取', empty:'暂无短信', missing:'请先打开“信息”', permission:'等待授权', unavailable:'暂时无法读取' }[source];
  const syncText = health.settings?.enabled ? `每 ${judicialInterval(health)} 分钟` : '已关闭';
  const scanText = health.settings?.last_error ? '上次未完成' : (health.settings?.last_success_at ? fmt(health.settings.last_success_at) : '尚未扫描');
  const aiText = health.settings?.ai_enabled ? (health.ai_ready ? `已就绪 · ${health.settings.ai_model_label || health.settings.ai_model}` : '已启用但模型密钥不可用') : '已关闭';
  const item = (label, value, tone, title = '') => `<div class="jm-status-item ${tone}"${title ? ` title="${esc(title)}"` : ''}><i class="jm-dot"></i><span class="jm-status-label">${esc(label)}</span><strong>${esc(value)}</strong></div>`;
  return `<div class="jm-status-strip">
    ${item('Mac 信息', permissionText, source === 'ready' ? 'ok' : 'warn')}
    <i class="jm-status-sep"></i>
    ${item('定时读取', syncText, health.settings?.enabled ? 'ok' : '')}
    <i class="jm-status-sep"></i>
    ${item('最近扫描', scanText, health.settings?.last_error ? 'warn' : (health.settings?.last_success_at ? 'ok' : ''))}
    <i class="jm-status-sep"></i>
    ${item('智能分析', aiText, health.settings?.ai_enabled && !health.ai_ready ? 'warn' : 'ok')}
  </div>`;
}

function renderJudicialMessages(preserveScroll = false) {
  const content = $('content');
  if (!content) return;
  const previousScrollTop = preserveScroll ? Number(content.querySelector('.jm-list')?.scrollTop || 0) : 0;
  const jm = state.judicialMessages;
  const counts = jm.statusData?.counts || {};
  const newCount = Number(jm.statusData?.new_count || 0);
  const source = judicialSourceStatus(jm.statusData);
  const manual = judicialManualOnly();
  const settings = jm.statusData?.settings;
  const awaitingFirstScan = !manual && !state.offlineMode && source === 'ready' &&
    [1, true].includes(settings?.enabled) && !settings.last_success_at && !settings.last_error;
  const unfiltered = !jm.q && !jm.category && !jm.status && !jm.dateFrom && !jm.dateTo && !jm.newOnly;
  if (!manual && !state.offlineMode && source && !awaitingFirstScan && !jm.items.length && !jm.total && unfiltered &&
      (source !== 'ready' || !jm.statusData.settings?.last_success_at)) {
    content.innerHTML = judicialSetupWelcome();
    return;
  }
  const statusTabs = ['', 'pending', 'suggested', 'confirmed', 'auto_written'].map(status => {
    const label = status ? JM_STATUS_LABELS[status] : '全部';
    const count = status ? Number(counts[status] || 0) : Object.values(counts).reduce((sum,value)=>sum+Number(value||0),0);
    return `<button class="jm-seg-item ${jm.status === status ? 'active' : ''}" role="tab" aria-selected="${jm.status === status}" onclick="setJudicialFilter('status','${status}')">${label}<em>${count}</em></button>`;
  }).join('');
  const categories = jm.categories || jm.statusData?.settings?.categories || [];
  const selectedIds = new Set(jm.selectedIds || []);
  const selectablePageIds = jm.items.map(item => Number(item.id));
  const allPageSelected = selectablePageIds.length > 0 && selectablePageIds.every(id => selectedIds.has(id));
  const cards = jm.items.length ? jm.items.map(item => {
    const fromPhone = item.service === 'manual-iphone-shortcut' ? 'iPhone 直送'
      : item.service === 'manual-iphone-shortcut-retry' ? 'iPhone 补发' : '';
    const action = item.workflow_status === 'auto_written'
      ? `<button class="btn" onclick="event.stopPropagation(); openJudicialMessage(${item.id})">查看</button>`
      : item.workflow_status === 'pending' || item.workflow_status === 'suggested'
        ? `<button class="btn primary" onclick="event.stopPropagation(); openJudicialMessage(${item.id})">确认关联</button><button class="btn" title="仅忽略本条，不影响后续短信" onclick="event.stopPropagation(); ignoreJudicialMessage(${item.id})">忽略本条</button>`
        : `<button class="btn" onclick="event.stopPropagation(); openJudicialMessage(${item.id})">查看</button>`;
    return `<article class="jm-card ${Number(item.is_new||0) ? 'is-new' : ''} ${selectedIds.has(Number(item.id)) ? 'selected' : ''}" onclick="openJudicialMessage(${item.id})">
      <div><div class="jm-card-head"><input class="jm-card-select" type="checkbox" aria-label="选择短信" ${selectedIds.has(Number(item.id))?'checked':''} onclick="event.stopPropagation()" onchange="toggleJudicialSelection(${item.id},this.checked,this)">${Number(item.is_new||0) ? '<span class="jm-new-badge">本次新增</span>' : ''}${judicialStatusBadge(item.workflow_status)}${fromPhone ? `<span class="tag">${fromPhone}</span>` : ''}${item.category ? `<span class="tag">${esc(item.category)}</span>` : ''}<strong>${esc(item.institution || item.sender || '疑似司法机构')}</strong></div>
      <p class="jm-card-body">${linkifyJudicialMessageText(item.raw_body_preview || '正文已按隐私规则清除', item.raw_body || item.raw_body_preview || '')}</p>
      <div class="jm-card-meta"><span>收到：${(fromPhone || item.service==='manual-phone') && !item.received_at ? '原时间未知' : esc(fmt(item.received_at))}</span><span>案号：${esc((JSON.parse(item.case_numbers_json || '[]')).join('、') || '未识别')}</span><span>${item.workflow_status === 'suggested' ? '建议关联' : '关联'}：${esc(item.case_title || '待关联')}</span><span>类别/案件置信：${Number(item.category_confidence||0)}% / ${Number(item.case_confidence||0)}%</span></div></div>
      <div class="jm-actions">${action}</div>
    </article>`;
  }).join('') : `<div class="empty">${unfiltered && awaitingFirstScan
    ? '自动收件已开启。第一次检查完成后，找到的司法短信会出现在这里。'
    : unfiltered && !manual && source === 'ready'
    ? '还没有识别到司法短信。手机上有、这里没有？请打开「同步助手」。'
    : '当前筛选条件下没有司法短信'}</div>`;
  const totalPages = Math.max(1, Math.ceil(jm.total / jm.pageSize));
  const pagerHtml = totalPages > 1 ? `<div class="jm-pager"><button class="btn" ${jm.page<=1?'disabled':''} onclick="state.judicialMessages.page=${jm.page - 1};loadJudicialMessages()">上一页</button><span>第 ${jm.page}/${totalPages} 页 · 共 ${jm.total} 条</span><button class="btn" ${jm.page>=totalPages?'disabled':''} onclick="state.judicialMessages.page=${jm.page + 1};loadJudicialMessages()">下一页</button></div>` : '';
  content.innerHTML = `<section class="jm-page">
    <div class="jm-hero-wrap">
      <header class="jm-hero">
        <span class="jm-aurora" aria-hidden="true"></span>
        <div class="jm-hero-top">
          <div class="jm-hero-title"><h2>司法短信</h2><span class="jm-hero-total">共 ${jm.total} 条</span>${newCount ? `<span class="jm-hero-new">${newCount} 条新增</span>` : ''}</div>
          ${judicialHealthHtml()}
          <div class="jm-hero-actions">
            ${manual || (source && source !== 'ready') ? '' : `<button class="jm-ghost-btn" title="检查短信同步与读取权限" onclick="openJudicialPermissionGuide()">${caseHomeIcon('chat')}同步助手</button>`}
            <button class="jm-ghost-btn" title="司法短信设置" onclick="openJudicialSettings()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 7h9M19 7h1M4 17h3M13 17h7"/><circle cx="16" cy="7" r="2.4"/><circle cx="10" cy="17" r="2.4"/></svg>设置</button>
            ${!manual && source && source !== 'ready'
              ? `<button class="jm-scan-btn" onclick="openJudicialPermissionGuide()">继续设置</button>`
              : `<button class="jm-scan-btn" onclick="scanJudicialMessages(this)"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.5l1.9 4.9 4.9 1.9-4.9 1.9L12 17l-1.9-4.8-4.9-1.9 4.9-1.9L12 3.5z"/><path d="M19.2 15.6l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8.8-2z"/></svg><span class="jm-scan-label">${manual ? '导入短信' : '立即扫描'}</span></button>`}
          </div>
        </div>
        <div class="jm-filter-row">
          <div class="jm-seg" role="tablist">${statusTabs}</div>
          <label class="jm-search-field"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="6.4"/><path d="m20.3 20.3-3.9-3.9"/></svg><input placeholder="搜索正文、机构、案件或案号" value="${esc(jm.q)}" onkeydown="if(event.key==='Enter' && !event.isComposing && event.keyCode!==229)setJudicialFilter('q',this.value)" onchange="setJudicialFilter('q',this.value)"></label>
          <div class="jm-dd" id="jmCategoryDd"><button type="button" class="jm-field jm-dd-trigger" onclick="toggleJmCategoryDropdown(event)" aria-haspopup="listbox" aria-expanded="false"><span class="jm-dd-label">${jm.category ? esc(jm.category) : '全部类别'}</span><i class="jm-dd-caret"></i></button><div class="jm-dd-menu" role="listbox" aria-label="按类别筛选"><button type="button" class="jm-dd-option${jm.category ? '' : ' active'}" data-value="">全部类别</button>${categories.map(value=>`<button type="button" class="jm-dd-option${jm.category===value?' active':''}" data-value="${esc(value)}">${esc(value)}</button>`).join('')}</div></div>
          <span class="jm-field"><input type="date" value="${esc(jm.dateFrom)}" title="开始日期" onchange="setJudicialFilter('dateFrom',this.value)"></span>
          <span class="jm-field"><input type="date" value="${esc(jm.dateTo)}" title="结束日期" onchange="setJudicialFilter('dateTo',this.value)"></span>
          ${selectablePageIds.length ? `<label class="jm-select-all"><input id="jmSelectAllMessages" type="checkbox" ${allPageSelected?'checked':''} onchange="toggleJudicialPageSelection(this.checked)">全选本页</label>` : ''}
        </div>
      </header>
      ${(newCount || jm.newOnly) ? `<div class="jm-new-banner"><div><strong>${newCount ? `有 ${newCount} 条新增司法短信` : '当前没有未读新增短信'}</strong><span>${jm.statusData?.latest_new_at ? `最近导入 ${esc(fmt(jm.statusData.latest_new_at))}` : ''}</span></div><div class="jm-new-banner-actions"><button class="btn ${jm.newOnly?'primary':''}" onclick="setJudicialNewOnly(${jm.newOnly?'false':'true'})">${jm.newOnly?'查看全部':'只看新增'}</button>${newCount?'<button class="btn" onclick="markJudicialMessagesRead([],true)">全部标为已读</button>':''}</div></div>` : ''}
    </div>
    <div class="jm-list-wrap">
      <div class="jm-list">${cards}${pagerHtml}</div>
      ${selectablePageIds.length ? `<div class="jm-bulk-float${selectedIds.size ? ' is-visible' : ''}" id="jmBulkFloat"><span class="jm-bulk-count" id="jmBulkSelectedCount">已选择 ${selectedIds.size} 条</span><button class="btn" data-jm-bulk-action title="仅忽略所选的待处理短信，不影响后续短信" ${selectedIds.size?'':'disabled'} onclick="bulkIgnoreJudicialMessages()">批量忽略</button><button class="btn danger" data-jm-bulk-action ${selectedIds.size?'':'disabled'} onclick="bulkDeleteJudicialMessages()">批量删除</button></div>` : ''}
    </div>
  </section>`;
  if (preserveScroll) {
    const list = content.querySelector('.jm-list');
    if (list) list.scrollTop = previousScrollTop;
  }
}

let judicialScanBusy = false;
async function scanJudicialMessages(button, setup = false) {
  if (judicialManualOnly()) return openManualJudicialImport();
  if (judicialScanBusy) return toast('正在扫描，请稍候');
  if (!requireOnlineAction()) return;
  judicialScanBusy = true;
  const label = button?.querySelector('.jm-scan-label');
  const old = label ? label.textContent : button?.textContent;
  if (button) {
    button.disabled = true;
    if (label) label.textContent = '扫描中…'; else button.textContent = '扫描中…';
  }
  try {
    const result = await api(`${JM_API}/scan`, { method:'POST' });
    const repaired = Number(result.repaired_count || 0);
    if (!setup || !button.isConnected) toast(`扫描完成：读取 ${result.scanned || 0} 条，新增 ${result.candidates || 0} 条${repaired ? `，补全 ${repaired} 条` : ''}，自动写入 ${result.auto_written || 0} 条`);
    await loadJudicialMessages();
    await loadDashboard().catch(() => toast('扫描已完成，首页统计暂未刷新'));
    return result;
  } catch (e) {
    if (setup && button.isConnected) throw e;
    toast(e.message || '扫描失败');
  }
  finally {
    judicialScanBusy = false;
    if (button) {
      button.disabled = false;
      if (label) label.textContent = old; else button.textContent = old || '立即扫描';
    }
  }
}

let judicialDocumentGlow = null;
let judicialDetailSequence = 0;

function judicialPreservationFiles(item) {
  return (item.documents || []).filter(doc => doc.preservation_available && !doc.preservation_conflict && doc.sha256 &&
    ['waiting_confirmation','downloaded','verified','archived'].includes(doc.status));
}

function judicialPreservationGroup(item, record, index) {
  const ids = new Set(record.document_ids || []);
  const files = judicialPreservationFiles(item);
  return `<fieldset class="jm-property">
    <legend>财产保全 · 第 ${index + 1} 项</legend>
    <button type="button" class="btn" data-remove-property onclick="removeJudicialProperty(this)">移除本项</button>
    <div class="jm-terms">
      ${field('preservation_type', '保全类型', record.preservation_type, '', 'text', 'placeholder="查封、冻结或扣押"')}
      ${field('start_at', '起算日期', record.start_at, '', 'date')}
      ${field('period_years', '期限（年）', record.period_years, '', 'number', 'step="any" min="0"')}
      ${field('deadline_at', '截止日期', record.deadline_at, '', 'date')}
    </div>
    ${area('asset_content', '具体财产', formatPreservationText(record.asset_content))}
    ${field('renewal_court', '原保全法院', record.renewal_court, '', 'text', 'data-apex-tribunal="court" maxlength="120" placeholder="请核对办理保全的法院"')}
    <div class="jm-references"><strong>续封参考文书</strong>
      ${files.map(doc => `<label><input type="checkbox" name="jmReference" value="${Number(doc.id)}" ${ids.has(Number(doc.id))?'checked':''}>
        <span>${esc(doc.original_filename || doc.final_filename || doc.relative_path || '送达文书')}</span></label>`).join('')}
    </div>
  </fieldset>`;
}

function judicialPreservationEditor(item) {
  const draft = item.preservation_suggestion || {};
  const rows = draft.records?.length ? draft.records : [{document_ids:draft.document_ids?.length === 1 ? draft.document_ids : []}];
  return `<div class="jm-preservation full" id="jmPreservation" hidden>
    <p>核对财产、截止日期和对应文书后一起写入。所选文书将自动归档并关联，供到期前 45 天内生成续封申请书使用。</p>
    ${draft.warning ? `<p class="jm-caution">${esc(draft.warning)}</p>` : ''}
    <div id="jmProperties">${rows.map((row, index) => judicialPreservationGroup(item, row, index)).join('')}</div>
    <button type="button" class="btn" onclick="addJudicialProperty()">${caseHomeIcon('plus')}添加保全事项</button>
  </div>`;
}

function addJudicialProperty() {
  const box = $('jmProperties');
  if (box.childElementCount >= 100) return toast('每次最多写入 100 项');
  const item = state.judicialMessages.selected;
  const ids = item.preservation_suggestion?.document_ids || [];
  $('jmPreservation').dataset.edited = 'true';
  box.insertAdjacentHTML('beforeend', judicialPreservationGroup(item, {document_ids:ids.length === 1 ? ids : []}, box.childElementCount));
  refreshJudicialPropertySummary();
  box.lastElementChild.querySelector('input').focus();
}

function removeJudicialProperty(button) {
  const box = $('jmProperties');
  if (box.childElementCount < 2) return toast('如不写入，请取消勾选“财产保全”');
  $('jmPreservation').dataset.edited = 'true';
  button.closest('fieldset').remove();
  box.querySelectorAll('legend').forEach((el, index) => { el.textContent = `财产保全 · 第 ${index + 1} 项`; });
  refreshJudicialPropertySummary();
}

function refreshJudicialPropertySummary() {
  const jump = $('jmJumpProperties');
  if (!jump) return;
  const panel = $('jmPreservation');
  jump.hidden = !panel || panel.hidden;
  if (jump.hidden) return;
  const dates = [...panel.querySelectorAll('[name="deadline_at"]')].map(input => input.value).sort();
  const due = dates[0] ? `${dates.length > 1 ? '最早 ' : ''}${dates[0]} 到期` : '待补全截止日期';
  jump.textContent = `核对 ${dates.length} 项财产 · ${due}  ›`;
}

function judicialPreservationPayload() {
  const rows = [];
  for (const group of $('jmProperties').children) {
    const value = name => group.querySelector(`[name="${name}"]`).value.trim();
    const fields = ['preservation_type','asset_content','start_at','deadline_at','period_years','renewal_court'];
    const row = Object.fromEntries(fields.map(key => [key, value(key)]));
    row.document_ids = [...group.querySelectorAll('[name="jmReference"]:checked')].map(input => Number(input.value));
    const missing = ['preservation_type','asset_content','deadline_at'].find(key => !row[key]);
    if (missing || row.start_at > row.deadline_at || !row.document_ids.length) {
      const label = missing ? '请补全保全类型、具体财产和截止日期' :
        row.start_at > row.deadline_at ? '截止日期不能早于起算日期' : '请勾选对应的送达文书';
      toast(`第 ${rows.length + 1} 项，${label}`);
      group.querySelector(`[name="${missing || (row.start_at > row.deadline_at ? 'deadline_at' : 'jmReference')}"]`)?.focus();
      return null;
    }
    rows.push(row);
  }
  return rows;
}

async function scanJudicialPreservation(button) {
  const item = state.judicialMessages.selected;
  const panel = $('jmPreservation');
  if (panel.dataset.edited) return toast('已修改保全信息。为避免覆盖，重新打开短信后再识别。');
  const confirm = $('jmConfirmAction');
  if (confirm) confirm.disabled = true;
  button.disabled = true;
  button.textContent = '正在识别扫描件…';
  try {
    const result = await api(`${JM_API}/${item.id}/preservation-scan`, {method:'POST'});
    if (state.judicialMessages.selected !== item || !panel.isConnected || globalThis.judicialConfirmBusy) return;
    if (panel.dataset.edited) return toast('保全信息已修改，已保留当前内容');
    const draft = result.preservation_suggestion;
    if (!draft?.detected) return toast(draft?.warning || '未识别到保全事项，请核对原件');
    item.preservation_suggestion = draft;
    panel.outerHTML = judicialPreservationEditor(item);
    document.querySelector('[name="jmDestination"][value="preservation"]').checked = true;
    if ($('jmCategory') && ['', '材料或电子送达','裁判文书送达'].includes($('jmCategory').value)) setJudicialCategory('保全/执行');
    updateJudicialConfirmLabel();
    $('jmPreservation').scrollIntoView({block:'start'});
  } catch (error) { toast(error.message || '扫描件识别失败，请核对原件'); }
  finally {
    if (confirm) confirm.disabled = false;
    button.disabled = false;
    button.textContent = '识别保全扫描件';
  }
}

function setJudicialCategory(value) {
  const button = $('jmCategory');
  button.value = value;
  button.querySelector('.jm-dd-label').textContent = value;
  button.parentElement.querySelectorAll('.jm-dd-option').forEach(option => {
    option.classList.toggle('active', option.dataset.value === value);
    option.setAttribute('aria-selected', String(option.dataset.value === value));
  });
}

function judicialReview(item, selectedCase, selectedCaseTitle, destinations, autoLinked) {
  const extracted = item.extracted || {};
  const linked = (item.links || []).filter(link => link.target_type === 'preservation');
  const draft = item.preservation_suggestion;
  const local = !!draft && !linked.length;
  const hasFiles = local && judicialPreservationFiles(item).length > 0;
  const allowed = Object.entries(JM_DEST_LABELS).filter(([key]) =>
    key === 'preservation' ? local && (!autoLinked || hasFiles) : !autoLinked);
  const category = item.category || '';
  const categories = new Set([...(state.judicialMessages.categories || []), category, '保全/执行'].filter(Boolean));
  const options = [...categories].map(value => `<button class="jm-dd-option ${value===category?'active':''}" type="button" role="option" aria-selected="${value===category}" data-value="${esc(value)}">${esc(value)}</button>`).join('');
  const targets = allowed.map(([value,label]) => {
    const disabled = value === 'preservation' && !hasFiles;
    return `<label><input type="checkbox" name="jmDestination" value="${value}" ${disabled ? 'disabled' : destinations.has(value) ? 'checked' : ''} onchange="updateJudicialConfirmLabel()">${esc(label)}</label>`;
  }).join('');
  return `<section class="matter-block jm-review">
    <h3>${caseDetailIcon('case')}${autoLinked ? '自动关联结果' : '确认分类与关联'}</h3>
    <div class="jm-confirm-grid">
      ${autoLinked ? `<div class="full"><label>已关联案件</label><strong>${esc(item.case_title || selectedCaseTitle || '未找到关联案件')}</strong></div>` : `
        <div class="full case-picker jm-case-picker"><label for="jmCaseSearch">关联案件</label><input type="hidden" id="jmCaseId" value="${selectedCase || ''}"><input class="input" id="jmCaseSearch" value="${esc(selectedCaseTitle)}" placeholder="按案件名称、案号、当事人或系列子案搜索" autocomplete="off" role="combobox" aria-autocomplete="list" aria-controls="jmCaseLookupResults"><div class="lookup-results" id="jmCaseLookupResults" role="listbox"></div></div>
        <div><label for="jmCategory">事项类别</label><div class="jm-dd" id="jmReviewCategory">
          <button type="button" class="jm-field jm-dd-trigger" id="jmCategory" value="${esc(category)}" aria-haspopup="listbox" aria-expanded="false" onclick="toggleJmCategoryDropdown(event)"><span class="jm-dd-label">${esc(category || '选择事项类别')}</span><span class="jm-dd-caret"></span></button>
          <div class="jm-dd-menu" role="listbox" aria-label="事项类别">${options}</div></div></div>
        <div><label for="jmCaseNo">案号</label><input class="input" id="jmCaseNo" value="${esc((item.case_numbers || [])[0] || '')}"></div>`}
      ${linked.map(link => `<div class="full jm-written"><strong>已写入财产保全 · ${esc(link.preservation_type)} · ${esc(link.deadline_at)} 到期</strong>
        <p>${esc(formatPreservationText(link.asset_content))}</p><small>续封参考材料 ${Number(link.renewal_material_count || 0)} 份</small></div>`).join('')}
      ${targets ? `<div class="full"><label id="jmTargetsLabel">写入目标${autoLinked ? '' : '（可多选）'}</label>
        <div class="jm-destinations" role="group" aria-labelledby="jmTargetsLabel">${targets}</div>
        ${local && !hasFiles ? '<p class="jm-help">取得并核对送达原件后可写入财产保全。</p>' : ''}
      </div>` : ''}
      ${hasFiles ? judicialPreservationEditor(item) : ''}
      ${!autoLinked ? `<details class="full jm-other-fields" ${draft?.detected ? '' : 'open'}>
        <summary>事项信息${caseHomeIcon('right',14)}</summary><div class="jm-confirm-grid">
        <div><label for="jmEventType">事项类型</label><input class="input" id="jmEventType" value="${esc(extracted.event_type || category)}"></div>
        <div><label for="jmEventAt">时间 / 截止时间</label><input class="input" id="jmEventAt" type="datetime-local" value="${esc(String(extracted.event_at || '').replace(' ','T').slice(0,16))}"></div>
        <div class="full"><label for="jmLocation">地点</label><input class="input" id="jmLocation" value="${esc(extracted.location || '')}"></div>
        <div class="full"><label for="jmSummary">事项摘要</label><textarea id="jmSummary">${esc(extracted.summary || '')}</textarea></div>
        <p class="full jm-help">开庭记录同步到案件台账和日历。研究备忘录单独创建，保留案件原有备注。</p>
        </div></details>` : ''}
    </div></section>`;
}


async function openJudicialMessage(messageId, inbox = null) {
  if (!requireOnlineAction()) return;
  const editor = state.editing;
  const sequence = ++judicialDetailSequence;
  try {
    const [item, caseData] = await Promise.all([api(`${JM_API}/${messageId}`), ApexCasePicker.load('', {request: api})]);
    // A dismissed list or a closed drawer must not be reopened by a late request.
    if (inbox && (activeTab !== 'home' || !inbox.button.isConnected ||
        inbox.button.closest('dialog:not([open])') || $('drawer').classList.contains('show'))) return;
    if (sequence !== judicialDetailSequence || state.editing !== editor) return;
    state.judicialMessages.selected = item;
    let cases = ApexCasePicker.flatten(caseData);
    (item.candidate_cases || []).forEach(candidate => { if (!cases.some(row=>Number(row.id)===Number(candidate.id))) cases.push({id:candidate.id,title:candidate.title}); });
    state.judicialMessages.cases = cases;
    const selectedCase = Number(item.matched_case_id || item.suggested_case_id || 0);
    const selectedDestinations = new Set(item.default_destinations || ['ledger']);
    const autoLinked = item.workflow_status === 'auto_written';
    const selectedCaseTitle = cases.find(row=>Number(row.id)===selectedCase)?.title || '';
    const draft = item.preservation_suggestion;
    if (selectedDestinations.has('preservation') && (autoLinked || item.workflow_status === 'confirmed')) {
      selectedDestinations.clear();
      selectedDestinations.add('preservation');
    }
    const links = (item.links || []).map(link => {
      const label = link.reminder_status || JM_DEST_LABELS[link.target_type] || (link.target_type === 'appeal' ? '上诉/异议期' : link.target_type);
      return `<span class="tag">${esc(label)} #${Number(link.target_id)}</span>`;
    }).join(' ');
    const pendingService = (item.links || []).find(link => link.reminder_status === '待核送达日');
    const pendingServiceCaseId = Number(pendingService?.case_id || item.matched_case_id || 0);
    const documentStatus = {discovered:'待下载',downloading:'下载中',needs_login:'需要页面操作',waiting_confirmation:'文件已下载 · 待确认案件',downloaded:'文件已下载',verified:'文件已下载 · 已校验',archived:'文件已下载 · 已归档',failed:'下载失败',cancelled:'已取消'};
    const documentBatchActions = [];
    const documentRows = (item.documents || []).map(doc => {
      const isCourtDelivery = /zxfw\.court\.gov\.cn\/zxfw\/.*#\/pagesAjkj\/app\/wssd\/index/i.test(doc.source_url || '');
      const isGzacDelivery = ['gzac_delivery','gzac_delivery_item'].includes(doc.source_kind || '');
      const isGdemsDelivery = doc.source_kind === 'url' && /^https:\/\/sd\.gdems\.com\/v3\/dzsd\/[A-Za-z0-9_-]{4,80}\/?(?:[?#].*)?$/i.test(doc.source_url || '');
      const canDownload = ['discovered','failed','needs_login'].includes(doc.status) || ((isCourtDelivery || isGzacDelivery) && doc.status === 'archived' && ['url','gzac_delivery'].includes(doc.source_kind)) || (isCourtDelivery && doc.court_receipt_status === 'unconfirmed' && ['waiting_confirmation','downloaded','verified'].includes(doc.status));
      const isBatchDownload = (isCourtDelivery && doc.source_kind === 'url') || doc.source_kind === 'gzac_delivery';
      if (canDownload && isBatchDownload) {
        const label = doc.status === 'archived' || ['waiting_confirmation','downloaded','verified'].includes(doc.status)
          ? '重新检查并补齐文书' : (doc.status === 'failed' ? '重试获取文书' : (isCourtDelivery ? '获取全部文书' : '官网验证并获取文书'));
        documentBatchActions.push(`<button class="btn" data-jm-download="${item.id}:${doc.id}" onclick="downloadJudicialDocument(${item.id},${doc.id})">${label}</button>`);
      }
      const canArchive = ['waiting_confirmation','downloaded','verified'].includes(doc.status);
      const legacyBrowserError = /BrowserType\.|Target page, context or browser has been closed|Browser logs:/i.test(doc.last_error || '');
      const gdemsHint = isGdemsDelivery && canDownload && (!doc.last_error || doc.last_error.startsWith('链接是公开网页，需要在页面内选择并下载文书'))
        ? '点击“验证并下载”后，Stella 会用预置收件手机号后四位核验。核验可能影响法院送达状态。' : '';
      const documentHint = legacyBrowserError
        ? '上次接管窗口未正常启动或已关闭，请点击“登录接管”重试。'
        : (gdemsHint || doc.last_error || doc.relative_path || (isGzacDelivery ? '已识别广州仲裁委短信中的案件年份、编号与查询码；点击后将经官网验证并自动获取全部材料。' : ''));
      const takeoverLabel = /无需账号登录|短信验证码|手机号/.test(documentHint)
        ? '验证并下载'
        : (/页面内/.test(documentHint) ? '打开并下载' : '登录并下载');
      const downloadLabel = isGdemsDelivery ? '验证并下载' : doc.status === 'failed' ? '重试' : '下载';
      const takeoverAction = isGdemsDelivery
        ? `openJudicialVerification(${item.id},${doc.id},this)`
        : `browserJudicialDocument(${item.id},${doc.id})`;
      const receiptHint = isCourtDelivery ? ({confirmed:'已反馈签收回执',unconfirmed:'签收回执未确认',not_submitted:'尚未反馈签收回执'}[doc.court_receipt_status] || '尚未反馈签收回执') : '';
      const receiptAction = isCourtDelivery && doc.court_receipt_status === 'unconfirmed' ? '请重试或打开法院链接核实' : '';
      return `<tr><td>${caseHomeIcon('doc',17)}<span>${esc(doc.original_filename || doc.source_url || '法院文书')}</span></td><td class="jm-document-status" data-jm-download-status="${item.id}:${doc.id}"><div class="jm-document-status-lines"><span>${esc(documentStatus[doc.status] || doc.status)}</span>${receiptHint ? `<span>${esc(receiptHint)}</span>` : ''}</div></td>
        <td>${esc([documentHint, receiptAction].filter(Boolean).join('；'))}</td><td style="white-space:nowrap">
          ${canDownload&&!isBatchDownload?`<button class="btn" data-jm-download="${item.id}:${doc.id}" onclick="downloadJudicialDocument(${item.id},${doc.id})">${downloadLabel}</button>`:''}
          ${doc.status==='needs_login'&&doc.source_kind==='url'&&!isCourtDelivery?`<button class="btn" onclick="${takeoverAction}">${isGdemsDelivery?'在此验证并归档':takeoverLabel}</button>`:''}
          ${doc.status==='needs_login'?`<button class="btn" onclick="importJudicialDocument(${item.id},${doc.id})">手动导入</button>`:''}
          ${canArchive?`<button class="btn" onclick="archiveJudicialDocument(${item.id},${doc.id})">确认案件并归档</button>`:''}
          ${canArchive || doc.status==='archived'?`<button class="btn" onclick="openJudicialDocument(${item.id},${doc.id})">${canArchive ? '定位原件' : '打开文件'}</button>`:''}
        </td></tr>`;
    }).join('');
    matterTitle('chat','司法短信',item.status_label);
    if (judicialDocumentGlow) { judicialDocumentGlow.finish(); judicialDocumentGlow = null; }
    const info = [
      ['识别机构', item.institution], ['识别案号', (item.case_numbers || []).join('、')],
      ['AI 模型', item.ai_model || '未使用'], ['分析提示', item.analysis_error]
    ].filter(([,value]) => value).map(([label,value]) =>
      `<div><dt>${label}</dt><dd>${esc(value)}</dd></div>`).join('');
    const canScan = draft?.can_scan && judicialPreservationFiles(item).length;
    $('drawerBody').innerHTML = `<div class="jm-detail-view matter-sheet">
      <section class="matter-block jm-original">
        <header><h3>${courtIcon('chat')}原始短信</h3><span>${esc(item.sender)}</span><time>${esc(fmt(item.received_at))}</time></header>
        <div class="jm-raw">${linkifyJudicialMessageText(item.raw_body || '正文已按隐私规则清除')}</div>
        <dl>${info}<div><dt>已写入</dt><dd>${links || '无'}</dd></div></dl>
      </section>
      <section class="matter-block jm-delivery">
        <div class="jm-document-heading"><h3>${caseHomeIcon('doc',18)}送达文书</h3><div class="jm-document-heading-actions">
          ${canScan ? '<button type="button" class="btn" onclick="scanJudicialPreservation(this)">识别保全扫描件</button>' : ''}${documentBatchActions.join('')}
        </div></div>
        <div id="jmDownloadProgress" hidden></div>
        ${documentRows?`<div class="jm-document-glow-host"><div class="jm-document-glow-content"><div class="jm-document-table"><table class="mini-table" aria-label="送达文书及签收状态"><tbody>${documentRows}</tbody></table></div></div></div>`:'<p class="jm-help">这条短信中暂未发现文书链接或附件。</p>'}
        ${draft && judicialPreservationFiles(item).length ? `<button type="button" hidden id="jmJumpProperties" onclick="$('jmPreservation').scrollIntoView({block:'start'})"></button>` : ''}
        ${pendingService ? `<p class="jm-help">核对一张网的送达记录后，在案件的「案号」中填写相应判决的送达日期。</p>${pendingServiceCaseId ? `<button class="btn" onclick="closeEditor();switchTab('cases');openDetail('cases', ${pendingServiceCaseId})">打开关联案件</button>` : ''}` : ''}
        ${documentRows ? '<p class="jm-help">获取法院文书可能反馈签收回执并影响签收时间。未绑定案件文件夹时，文书先存入暂存区。</p>' : ''}
        ${item.documents?.some(doc => doc.preservation_conflict) ? '<p class="jm-caution">有文书与短信案号不一致，未自动选中。请核对原件及案件，单独确认归档。</p>' :
          draft?.detected && !judicialPreservationFiles(item).length ? '<p class="jm-caution">识别到财产保全。请先获取可用的送达原件，再核对财产和截止日期。</p>' : ''}
      </section>
      ${judicialReview(item, selectedCase, selectedCaseTitle || item.case_title, selectedDestinations, autoLinked)}
    </div>`;
    const controls = autoLinked
      ? `<button class="btn" onclick="closeEditor()">关闭</button><button class="btn danger" onclick="bulkDeleteJudicialMessages([${item.id}])">删除短信</button><button class="btn danger" onclick="undoJudicialMessage(${item.id})">撤销自动归入</button>${hasUnarchivedJudicialDocuments(item) || $('jmPreservation') ? `<button class="btn primary" id="jmConfirmAction" onclick="confirmJudicialMessage(${item.id}, !document.querySelector('[name=jmDestination]:checked'))">保存送达文书</button>` : ''}`
      : `<button class="btn" onclick="closeEditor()">关闭</button><button class="btn danger" onclick="bulkDeleteJudicialMessages([${item.id}])">删除短信</button>${['pending','suggested'].includes(item.workflow_status)?`<button class="btn" onclick="reanalyzeJudicialMessage(${item.id})">重新分析</button><button class="btn danger" title="仅忽略本条，不影响后续短信" onclick="ignoreJudicialMessage(${item.id})">忽略本条</button>`:''}<button class="btn primary" id="jmConfirmAction" onclick="confirmJudicialMessage(${item.id})">确认并写入</button>`;
    if (!autoLinked) ApexCasePicker.attach({ input: $('jmCaseSearch'), menu: $('jmCaseLookupResults'), request: api, value: selectedCase,
      onInput: () => { $('jmCaseId').value = ''; },
      onSelect: selected => { $('jmCaseId').value = String(selected.id); $('jmCaseSearch').value = selected.title || ''; } });
    $('drawerFoot').innerHTML = controls;
    updateJudicialConfirmLabel();
    state.editing = {tab:'judicialMessages', mode:'detail', inboxReturn:inbox?.back || editor?.inboxReturn};
    $('drawer').classList.remove('edit-wide');
    if (inbox) {
      caseHomeClosePanel();
      $('drawerBody').scrollTop = 0;
    }
    $('drawerMask').classList.add('show'); $('drawer').classList.add('show','detail-mode');
    $('drawerCloseButton').focus({preventScroll:true});
    renderJudicialDownloadProgress();
    resumeJudicialDownloadProgress();
    if (Number(item.is_new || 0)) markJudicialMessagesRead([item.id], false);
  } catch (e) { toast(e.message || '短信详情加载失败'); }
}

function hasUnarchivedJudicialDocuments(item) {
  return (item?.documents || []).some(doc => !['archived', 'cancelled'].includes(doc.status));
}

function updateJudicialConfirmLabel() {
  const button = $('jmConfirmAction');
  if (!button) return;
  const item = state.judicialMessages.selected;
  const hearing = Boolean(document.querySelector('input[name="jmDestination"][value="hearing"]:checked'));
  const documents = hasUnarchivedJudicialDocuments(item);
  const preservation = document.querySelector('[name="jmDestination"][value="preservation"]:checked');
  const panel = $('jmPreservation');
  if (panel) {
    panel.hidden = !preservation;
    panel.oninput = panel.onchange = event => {
      panel.dataset.edited = 'true';
      if (event.target.name === 'deadline_at') refreshJudicialPropertySummary();
    };
    refreshJudicialPropertySummary();
  }
  const auto = item?.workflow_status === 'auto_written';
  button.hidden = auto && !preservation && !documents;
  if (preservation) button.textContent = '写入财产保全并绑定文书';
  else if (auto) button.textContent = '保存送达文书';
  else if (hearing && documents) button.textContent = '确认开庭并处理文书';
  else if (hearing) button.textContent = '确认并添加开庭';
  else if (documents) button.textContent = '确认并归档文书';
  else button.textContent = item?.workflow_status === 'confirmed' ? '补充写入' : '确认并写入';
}

const judicialDownloads = new Map();

function judicialDownloadSize(bytes) {
  const value = Math.max(0, Number(bytes) || 0);
  return value < 1024 * 1024 ? `${(value / 1024).toFixed(1)} KB` : `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

function judicialDownloadProgressHtml(progress) {
  const completed = Number(progress.completed_files) || 0;
  const failed = Number(progress.failed_files) || 0;
  const total = Number(progress.total_files) || 0;
  const received = Number(progress.received_bytes) || 0;
  const size = Number(progress.total_bytes) || 0;
  const running = progress.status === 'running';
  const known = total > 0 && size > 0;
  const fraction = Math.min(1, received / (size || 1));
  const percent = progress.status === 'completed' ? 100 : Math.min(99, Math.floor(100 * (completed + failed + fraction) / (total || 1)));
  const label = {completed:'文书获取完成', partial:'部分文书获取失败', failed:'文书获取失败', needs_action:'需要完成页面验证'}[progress.status]
    || {preparing:'正在读取文书清单…', downloading:'正在下载文书…', saving:'正在校验并保存…'}[progress.phase] || '正在获取文书…';
  const counts = total ? `已完成 ${completed} / ${total} 份${failed ? ` · 失败 ${failed} 份` : ''}` : '正在确认文件数量';
  const bytes = received || size ? `已下载 ${judicialDownloadSize(received)}${size ? ` / ${judicialDownloadSize(size)}` : ' · 文件总大小未知'}` : '';
  const indeterminate = !known && progress.status !== 'completed';
  const valueText = indeterminate ? (running ? '处理中' : '') : `${percent}%`;
  return `<div class="jm-download-progress ${indeterminate?'is-indeterminate':''} ${['failed','partial','needs_action'].includes(progress.status)?'has-error':''}">
    <div class="jm-download-head"><strong role="status">${esc(label)}</strong><span>${valueText}</span></div>
    ${indeterminate ? '' : `<div class="jm-download-track" role="progressbar" aria-label="文书获取进度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${percent}" aria-valuetext="${esc(`${label}，${counts}，${bytes}`)}"><i style="width:${percent}%"></i></div>`}
    <div class="jm-download-meta"><span>${esc(counts)}</span><span>${esc(bytes)}</span></div>
    ${progress.filename?`<div class="jm-download-file">${esc(progress.filename)}</div>`:''}
    ${progress.error?`<div class="jm-download-error">${esc(progress.error)}</div>`:''}
  </div>`;
}

function renderJudicialDownloadProgress() {
  const host = $('jmDownloadProgress');
  if (!host) return;
  const messageId = Number(state.judicialMessages.selected?.id);
  const entries = [...judicialDownloads.values()].filter(entry=>entry.messageId === messageId);
  host.hidden = entries.length === 0;
  host.innerHTML = entries.map(entry=>judicialDownloadProgressHtml(entry.progress)).join('');
  const active = entries.find(entry => entry.pending && entry.progress.status === 'running');
  const glowHost = document.querySelector('.jm-document-glow-host');
  if (active && glowHost) {
    if (!judicialDocumentGlow) judicialDocumentGlow = startJudicialDocumentGlow(glowHost);
    judicialDocumentGlow.update(({preparing:'正在读取文书清单…', downloading:'正在下载文书…', saving:'正在校验并保存…'})[active.progress.phase] || '正在获取文书…');
  }

  document.querySelectorAll('[data-jm-download]').forEach(button => {
    const entry = judicialDownloads.get(button.dataset.jmDownload);
    button.disabled = Boolean(entry?.pending || entry?.progress.status === 'running');
    if (button.disabled) {
      button.textContent = '正在获取…';
      const status = document.querySelector(`[data-jm-download-status="${button.dataset.jmDownload}"]`);
      if (status) status.textContent = '下载中';
    }
  });
}

function judicialDownloadVisible(entry) {
  return !document.hidden && window.ApexLifecycle?.active !== false
    && Number(state.judicialMessages.selected?.id) === entry.messageId
    && $('drawer')?.classList.contains('show') && Boolean($('jmDownloadProgress'));
}

async function pollJudicialDownloadProgress(entry) {
  if (entry.polling || !entry.pending || !judicialDownloadVisible(entry)) return;
  entry.polling = true;
  try {
    const progress = await api(`${JM_API}/${entry.messageId}/documents/${entry.documentId}/download-progress`, {bypassOffline:true});
    if (entry.pending && progress.status !== 'idle') {
      entry.progress = progress;
      entry.connectionError = '';
    }
  } catch (_) {
    entry.connectionError = '进度暂时无法更新，正在重连…';
  } finally {
    entry.polling = false;
    if (judicialDownloadVisible(entry)) {
      renderJudicialDownloadProgress();
      if (entry.connectionError) {
        const host = $('jmDownloadProgress');
        const hint = document.createElement('div');
        hint.className = 'jm-download-error'; hint.textContent = entry.connectionError;
        host?.appendChild(hint);
      }
    }
    if (entry.pending && judicialDownloadVisible(entry)) {
      entry.timer = setTimeout(()=>{ entry.timer = null; pollJudicialDownloadProgress(entry); }, 600);
    }
  }
}

function resumeJudicialDownloadProgress() {
  judicialDownloads.forEach(entry => {
    if (!judicialDownloadVisible(entry)) { clearTimeout(entry.timer); entry.timer = null; }
    else if (entry.pending && !entry.timer) pollJudicialDownloadProgress(entry);
  });
}
document.addEventListener('visibilitychange', resumeJudicialDownloadProgress);
window.addEventListener('apex:page-visibility', resumeJudicialDownloadProgress);

async function downloadJudicialDocument(messageId, documentId, caseId = 0) {
  const key = `${messageId}:${documentId}`;
  if (judicialDownloads.get(key)?.pending) return;
  while (judicialDownloads.size >= 64) {
    const oldest = [...judicialDownloads].find(([,entry])=>!entry.pending);
    if (!oldest) { toast('下载任务较多，请稍后重试'); return; }
    judicialDownloads.delete(oldest[0]);
  }
  const entry = {messageId:Number(messageId), documentId:Number(documentId), pending:true,
    progress:{status:'running', phase:'preparing'}, timer:null, polling:false};
  judicialDownloads.set(key, entry);
  renderJudicialDownloadProgress();
  $('jmDownloadProgress')?.scrollIntoView({block:'nearest'});
  // Start the request before polling, so a retry cannot display a prior result.
  const body = caseId ? {case_id:Number(caseId)} : {};
  const request = api(`${JM_API}/${messageId}/documents/${documentId}/download`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  entry.timer = setTimeout(()=>{ entry.timer = null; pollJudicialDownloadProgress(entry); }, 200);
  try {
    const result = await request;
    entry.progress = result.progress || {status:'completed', total_files:1, completed_files:1};
    toast(entry.progress.status === 'partial' ? '部分文书获取失败，请查看进度与文件状态'
      : entry.progress.status === 'needs_action' ? (result.document.last_error || '请完成页面验证')
      : result.document.court_receipt_status === 'confirmed' ? '文书已获取；已反馈签收回执'
      : result.document.court_receipt_status === 'unconfirmed' ? '文书已获取；签收回执未确认，请核实'
      : '文书已获取；请查看文件归档状态');
  } catch (e) {
    entry.progress = {...entry.progress, status:'failed', error:e.message || '文书下载失败'};
    toast(entry.progress.error);
  } finally {
    entry.pending = false;
    clearTimeout(entry.timer); entry.timer = null;
    if (judicialDownloadVisible(entry)) {
      renderJudicialDownloadProgress();
      if (judicialDocumentGlow && ![...judicialDownloads.values()].some(other => other.messageId === entry.messageId && other.pending)) {
        const glow = judicialDocumentGlow; judicialDocumentGlow = null; await glow.finish();
      }
      if (judicialDownloadVisible(entry)) await openJudicialMessage(messageId);
    }
  }
}

async function browserJudicialDocument(messageId, documentId) {
  toast('正在打开送达页；如页面要求，请完成收件验证并点击文书下载');
  try {
    await api(`${JM_API}/${messageId}/documents/${documentId}/browser-download`, {method:'POST'});
    toast('页面中的文书已获取，请确认司法短信后归档');
  } catch (e) { toast(e.message || '浏览器接管未完成'); }
  await openJudicialMessage(messageId);
}

async function openJudicialVerification(messageId, documentId, button) {
  const caseId = Number($('jmCaseId')?.value || state.judicialMessages.selected?.matched_case_id || state.judicialMessages.selected?.suggested_case_id || 0);
  if (button) button.disabled = true;
  try {
    const data = await api(`${JM_API}/${messageId}/documents/${documentId}/verification/start`, {method:'POST'});
    if (button && (!button.isConnected || !$('drawer')?.classList.contains('show'))) return;
    if (data.mode === 'phone_suffix') {
      if (!$('jmDownloadProgress')) await openJudicialMessage(messageId);
      return await downloadJudicialDocument(messageId, documentId, caseId);
    }
    const settings = await api(`${JM_API}/settings`);
    if (button && (!button.isConnected || !$('drawer')?.classList.contains('show'))) return;
    const phones = settings.recipient_phones || [];
    const phoneOptions = phones.map(phone=>`<option value="${esc(phone)}">${esc(phone)}</option>`).join('');
    $('drawerTitle').textContent = '司法短信 · 收件验证';
    $('drawerBody').innerHTML = `<section class="detail-section jm-detail-section"><h3>电子送达收件验证</h3><div class="jm-section-content">
      <p class="jm-help">该平台无需账号登录，但法院要求核验收件手机号。手机号、图形码和短信码仅用于本次送达，不会保存。</p>
      <div class="jm-confirm-grid">
        <div class="full"><label>收件手机号</label><div class="jm-phone-row"><select id="jmDeliveryPhonePreset" onchange="$('jmDeliveryPhone').value=this.value"><option value="">选择预置手机号</option>${phoneOptions}</select><input class="input" id="jmDeliveryPhone" inputmode="numeric" autocomplete="tel" maxlength="11" value="${esc(phones[0]||'')}" placeholder="也可输入其他手机号"><button class="btn" onclick="saveJudicialRecipientPhone()">设为预置</button></div><p class="jm-help">预置手机号同步用于所有需要收件验证的司法短信，可在“司法短信设置”统一增删。</p></div>
        <div><label>图形验证码</label><input class="input" id="jmDeliveryCaptcha" autocomplete="off" maxlength="8" placeholder="输入图片字符"></div>
        <div><label>验证码图片</label><div style="display:flex;align-items:center;gap:10px;min-height:42px"><img src="${data.captcha}" alt="图形验证码" style="max-width:150px;max-height:46px;border:1px solid var(--border);border-radius:6px"><button class="btn" onclick="openJudicialVerification(${messageId},${documentId},this)">换一张</button></div></div>
        <div class="full"><button class="btn" id="jmSendDeliveryCode" onclick="sendJudicialVerificationCode(${messageId},${documentId})">发送短信验证码</button></div>
        <div class="full"><label>短信验证码</label><input class="input" id="jmDeliverySmsCode" inputmode="numeric" autocomplete="one-time-code" maxlength="8" placeholder="请输入收到的短信验证码"></div>
      </div>
      <p class="jm-help" id="jmDeliveryVerificationHint">验证通过后，系统会继续下载全部文书；${caseId?'并直接归档到当前关联案件的本地绑定文件夹。':'请先返回短信选择关联案件，文书下载后将保存在暂存区。'}</p>
    </div></section>`;
    $('drawerFoot').innerHTML = `<button class="btn" onclick="openJudicialMessage(${messageId})">取消并返回</button><button class="btn primary" onclick="completeJudicialVerification(${messageId},${documentId},${caseId})">验证、下载并${caseId?'归档':'暂存'}</button>`;
  } catch (e) {
    toast(e.message || '送达页验证方式识别失败');
  } finally {
    if (button) button.disabled = false;
  }
}

async function sendJudicialVerificationCode(messageId, documentId) {
  const button = $('jmSendDeliveryCode');
  const phone = ($('jmDeliveryPhone')?.value || '').replace(/\D/g,'');
  const captcha = ($('jmDeliveryCaptcha')?.value || '').trim();
  if (!/^1\d{10}$/.test(phone)) return toast('请输入正确的 11 位收件手机号');
  if (!captcha) return toast('请输入图形验证码');
  try {
    button.disabled = true;
    await api(`${JM_API}/${messageId}/documents/${documentId}/verification/send-code`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({phone,captcha})});
    toast('短信验证码已发送');
    let remain = 120;
    const timer = setInterval(() => {
      const current = $('jmSendDeliveryCode');
      if (!current) return clearInterval(timer);
      remain -= 1;
      current.textContent = remain > 0 ? `${remain} 秒后可重发` : '重新发送短信验证码';
      current.disabled = remain > 0;
      if (remain <= 0) clearInterval(timer);
    }, 1000);
  } catch (e) {
    button.disabled = false;
    toast(e.message || '验证码发送失败');
  }
}

async function saveJudicialRecipientPhone() {
  const phone = ($('jmDeliveryPhone')?.value || '').replace(/\D/g,'');
  if (!/^1\d{10}$/.test(phone)) return toast('请输入正确的 11 位手机号');
  try {
    const settings = await api(`${JM_API}/settings`);
    const recipient_phones = [...new Set([...(settings.recipient_phones||[]), phone])];
    await api(`${JM_API}/settings`, {method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({...settings,recipient_phones})});
    const preset = $('jmDeliveryPhonePreset');
    if (preset && ![...preset.options].some(item=>item.value===phone)) preset.add(new Option(phone,phone));
    if (preset) preset.value=phone;
    toast('已加入全局预置收件手机号');
  } catch (e) { toast(e.message || '保存预置手机号失败'); }
}

async function completeJudicialVerification(messageId, documentId, caseId) {
  const code = ($('jmDeliverySmsCode')?.value || '').trim();
  if (!code) return toast('请输入短信验证码');
  const primary = $('drawerFoot')?.querySelector('.btn.primary');
  try {
    if (primary) { primary.disabled = true; primary.textContent = '正在验证并下载…'; }
    const result = await api(`${JM_API}/${messageId}/documents/${documentId}/verification/complete`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code,case_id:Number(caseId)||0})});
    toast(`已下载 ${Number(result.downloaded_count||0)} 份文书${result.archived?'并归档到案件文件夹':'到暂存区'}`);
    await openJudicialMessage(messageId);
  } catch (e) {
    const verified = /验证已通过/.test(e.message || '');
    if (primary) {
      primary.disabled = false;
      primary.textContent = verified ? '重试自动下载并归档' : `验证、下载并${caseId?'归档':'暂存'}`;
      if (verified) primary.setAttribute('onclick',`retryJudicialVerifiedDownload(${messageId},${documentId},${Number(caseId)||0})`);
    }
    toast(e.message || '验证或文书下载失败');
  }
}

async function retryJudicialVerifiedDownload(messageId, documentId, caseId) {
  const primary = $('drawerFoot')?.querySelector('.btn.primary');
  try {
    if (primary) { primary.disabled=true; primary.textContent='正在重试自动下载…'; }
    const result = await api(`${JM_API}/${messageId}/documents/${documentId}/verification/complete`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code:'',case_id:Number(caseId)||0})});
    toast(`已下载 ${Number(result.downloaded_count||0)} 份文书并归档`);
    await openJudicialMessage(messageId);
  } catch(e) {
    if (primary) { primary.disabled=false; primary.textContent='重试自动下载并归档'; }
    toast(e.message||'重试下载失败');
  }
}

function importJudicialDocument(messageId, documentId) {
  const input = document.createElement('input');
  input.type='file'; input.accept='.pdf,.docx,.jpg,.jpeg,.png,.tif,.tiff';
  input.onchange = async () => {
    const file=input.files?.[0]; if(!file) return;
    const form=new FormData(); form.append('file',file);
    try {
      await api(`${JM_API}/${messageId}/documents/${documentId}/import`, {method:'POST',body:form});
      toast('文书已导入暂存区');
      await openJudicialMessage(messageId);
    } catch(e) { toast(e.message||'导入失败'); }
  };
  input.click();
}

async function archiveJudicialDocument(messageId, documentId) {
  const caseId = Number($('jmCaseId')?.value ?? state.judicialMessages.selected?.matched_case_id ?? 0);
  if(!caseId) return toast('请先选择关联案件');
  try {
    await api(`${JM_API}/${messageId}/documents/${documentId}/archive`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({case_id:caseId})});
    toast('法院文书已归档');
    await openJudicialMessage(messageId);
  } catch(e) { toast(e.message||'归档失败'); }
}

async function openJudicialDocument(messageId, documentId) {
  try { await api(`${JM_API}/${messageId}/documents/${documentId}/open`, {method:'POST'}); }
  catch(e) { toast(e.message||'文件当前不可用'); }
}

async function confirmJudicialMessage(messageId, archiveOnly = false) {
  if (globalThis.judicialConfirmBusy) return;
  const selected = state.judicialMessages.selected;
  const destinations = archiveOnly ? [] : [...document.querySelectorAll('input[name="jmDestination"]:checked')].map(input=>input.value);
  const auto = selected?.workflow_status === 'auto_written';
  const payload = {
    case_id:Number((archiveOnly || auto ? selected?.matched_case_id : $('jmCaseId')?.value) || 0), category:(archiveOnly || auto ? selected?.category : $('jmCategory')?.value) || '', destinations,
    fields:{ case_no:$('jmCaseNo')?.value || '', event_type:$('jmEventType')?.value || '', event_at:$('jmEventAt')?.value || '', location:$('jmLocation')?.value || '', summary:$('jmSummary')?.value || '' }
  };
  if (!payload.case_id || (!archiveOnly && (!payload.category || !destinations.length))) return toast('请选择案件、类别和至少一个写入目标');
  const preservation = destinations.includes('preservation');
  if (preservation) {
    payload.preservation_records = judicialPreservationPayload();
    if (!payload.preservation_records) return;
    payload.preservation_document_hashes = Object.fromEntries(judicialPreservationFiles(selected).map(doc => [doc.id, doc.sha256]));
  }
  globalThis.judicialConfirmBusy = true;
  const host = $('drawerBody');
  host.classList.add('jm-document-glow-host', 'jm-confirm-progress-host');
  const controls = [...$('drawer').querySelectorAll('button, input, select, textarea')];
  const disabled = controls.map(control => control.disabled);
  controls.forEach(control => { control.disabled = true; });
  const glow = startJudicialDocumentGlow(host);
  glow.update(archiveOnly ? '正在准备归档文书…' : '正在写入案件信息…');
  const progress = document.createElement('div');
  progress.className = 'jm-confirm-progress';
  progress.innerHTML = '<progress aria-label="司法短信处理进度"></progress><span></span>';
  host.querySelector('.summary-generation-glow').appendChild(progress);
  const bar = progress.querySelector('progress'), detail = progress.querySelector('span');
  let completion = null;
  try {
    const response = await fetch(`${JM_API}/${messageId}/confirm?stream=1`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload) });
    if (!response.ok) await parseApiResponse(response);
    if (!response.body) throw new Error('无法启动处理，请重试');
    const reader = response.body.getReader(), decoder = new TextDecoder();
    let buffer = '';
    while (true) {
      const chunk = await reader.read();
      buffer += decoder.decode(chunk.value || new Uint8Array(), {stream: !chunk.done});
      const lines = buffer.split('\n'); buffer = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const event = JSON.parse(line);
        if (event.stage === 'error') throw new Error(event.message);
        if (event.stage === 'syncing' && !archiveOnly) glow.update('案件信息已写入，正在同步…');
        if (event.stage === 'documents') {
          glow.update(event.total ? '正在处理关联文书…' : '正在完成处理…');
          if (event.total) { bar.max = event.total; bar.value = event.completed; detail.textContent = `已处理 ${event.completed} / ${event.total} 份文书`; }
        }
        if (event.stage === 'done') completion = event;
      }
      if (chunk.done) break;
    }
    if (!completion) throw new Error('连接中断，请查看短信状态后再操作');
    const failure = completion.document_failures?.[0];
    const pendingDocuments = Boolean(failure) || hasUnarchivedJudicialDocuments(completion.message);
    glow.update(pendingDocuments ? '仍有文书待处理' : '处理完成');
    await glow.finish();
    globalThis.judicialConfirmBusy = false;
    if (preservation) {
      const count = (completion.message?.links || []).filter(link => link.target_type === 'preservation').length;
      if (!count) throw new Error('未收到保全记录，请刷新短信核对');
      await openJudicialMessage(messageId);
      toast(`已写入 ${count} 项财产保全并绑定文书${pendingDocuments ? '，其余文书待处理' : ''}`);
    } else if (completion.message?.preservation_suggestion?.detected && completion.message.preservation_suggestion.document_ids?.length) {
      await openJudicialMessage(messageId);
      toast('送达文书包含保全事项，请核对后写入财产保全');
    } else if (pendingDocuments || archiveOnly) {
      await openJudicialMessage(messageId);
      toast(pendingDocuments ? (failure?.error || '仍有文书待处理，请查看送达文书状态') : '送达文书已归档');
    } else {
      closeEditor();
      toast('司法短信已处理');
    }
    await loadJudicialMessages();
    await loadDashboard();
  } catch (e) {
    await glow.finish();
    toast(e.message || '确认失败，请查看短信状态后重试');
  } finally {
    globalThis.judicialConfirmBusy = false;
    controls.forEach((control, index) => { control.disabled = disabled[index]; });
    host.classList.remove('jm-confirm-progress-host', 'jm-document-glow-host');
  }
}

async function reanalyzeJudicialMessage(messageId) {
  const editor = state.editing;
  try {
    await api(`${JM_API}/${messageId}/reanalyze`, {method:'POST'});
    toast('重新分析完成');
    if (!editor?.inboxReturn) closeEditor();
    await loadJudicialMessages();
    if (!editor?.inboxReturn || state.editing === editor) await openJudicialMessage(messageId);
  }
  catch (e) { toast(e.message || '分析失败'); }
}

async function ignoreJudicialMessage(messageId) {
  if (!confirm('确认仅忽略本条短信？\n\n这不会屏蔽相关案件、案号或发件人，也不会影响此后收到的新短信。原文将立即清除，仅保留不可逆去重指纹。')) return;
  try { await api(`${JM_API}/${messageId}/ignore`, {method:'POST'}); closeEditor(); toast('已忽略本条短信；不影响后续新短信'); await loadJudicialMessages(); }
  catch (e) { toast(e.message || '操作失败'); }
}

async function undoJudicialMessage(messageId) {
  if (!confirm('确认撤销该短信自动创建的案件记录？已被人工修改的记录不会被撤销。')) return;
  try { await api(`${JM_API}/${messageId}/undo`, {method:'POST'}); closeEditor(); toast('自动写入已撤销'); await loadJudicialMessages(); await loadDashboard(); }
  catch (e) { toast(e.message || '无法撤销'); }
}
