let loadTimer = null;
function searchList() {
  clearTimeout(loadTimer);
  return loadList({ searchOnly: true });
}
function updateListSearch(input, event) {
  clearTimeout(loadTimer);
  // 组合输入开始后，旧请求即使在防抖期间返回也不能覆盖当前输入。
  caseListLoadSequence++;
  if (event.type !== 'compositionend' && event.isComposing) return;
  state.q = input.value;
  loadTimer = setTimeout(searchList, 260);
}
function listSearchKey(input, event) {
  if (event.isComposing || event.keyCode === 229) return;
  if (event.key === 'Escape' && input.value) {
    event.preventDefault();
    event.stopPropagation();
    clearListSearch(input);
  } else if (event.key === 'Enter' && !event.repeat) {
    event.preventDefault();
    state.q = input.value;
    searchList();
  }
}
function clearListSearch(input) {
  input.value = state.q = '';
  input.focus();
  searchList();
}
document.addEventListener('compositionend', event => {
  const input = event.target;
  if (input.matches?.('.jm-search-field input, .mobile-filter-search')) updateListSearch(input, event);
});
function installAxisLockScroller(el) {
  if (!el || el.dataset.axisLockReady === '1') return;
  el.dataset.axisLockReady = '1';
  let startX = 0;
  let startY = 0;
  let startLeft = 0;
  let axis = '';
  let raf = 0;
  const threshold = 8;
  const reset = () => {
    axis = '';
    el.style.overflowX = '';
    if (raf) cancelAnimationFrame(raf);
    raf = 0;
  };
  el.addEventListener('touchstart', event => {
    if (event.touches.length !== 1) return;
    const touch = event.touches[0];
    startX = touch.clientX;
    startY = touch.clientY;
    startLeft = el.scrollLeft;
    axis = '';
    el.style.overflowX = '';
  }, { passive: true });
  el.addEventListener('touchmove', event => {
    if (event.touches.length !== 1) return;
    const touch = event.touches[0];
    const dx = touch.clientX - startX;
    const dy = touch.clientY - startY;
    const ax = Math.abs(dx);
    const ay = Math.abs(dy);
    if (!axis && Math.max(ax, ay) >= threshold) {
      axis = ay >= ax * 1.15 ? 'y' : ax >= ay * 1.15 ? 'x' : '';
    }
    if (axis === 'y') {
      el.style.overflowX = 'hidden';
      if (!raf && el.scrollLeft !== startLeft) {
        raf = requestAnimationFrame(() => {
          el.scrollLeft = startLeft;
          raf = 0;
        });
      }
    }
  }, { passive: true });
  el.addEventListener('touchend', reset, { passive: true });
  el.addEventListener('touchcancel', reset, { passive: true });
}
async function loadCaseCollections(requestSequence) {
  const searchSequence = archivedSearchSequence;
  const archiveQuery = state.archivedQ ? `&q=${encodeURIComponent(state.archivedQ)}` : '';
  const [archived, trash] = await Promise.all([
    api(`/api/case-manager/cases?status=archived&limit=500${archiveQuery}`),
    api('/api/case-manager/cases?status=trash&limit=500'),
  ]);
  if (requestSequence !== caseListLoadSequence || activeTab !== 'cases') return;
  if (searchSequence === archivedSearchSequence) state.archivedCases = archived.items || [];
  state.trashCases = trash.items || [];
  state.caseCollectionsReady = true;
}
let archivedLoadTimer = null;
let archivedSearchSequence = 0;
function startArchivedComposition() {
  clearTimeout(archivedLoadTimer);
  archivedSearchSequence++;
}
function updateArchivedSearch(input) {
  state.archivedQ = input.value;
  debounceLoadArchivedCases();
}
function debounceLoadArchivedCases() {
  clearTimeout(archivedLoadTimer);
  const sequence = ++archivedSearchSequence;
  const query = state.archivedQ;
  archivedLoadTimer = setTimeout(async () => {
    try {
      const params = query ? `&q=${encodeURIComponent(query)}` : '';
      const result = await api(`/api/case-manager/cases?status=archived&limit=500${params}`);
      if (sequence !== archivedSearchSequence || activeTab !== 'cases') return;
      state.archivedCases = result.items || [];
      const section = document.querySelector('.collapsed-list[data-collection="archived"]');
      if (!section) return;
      const button = section.querySelector('.collapsed-title-btn');
      button.querySelector('span:last-child').textContent = `${state.archivedCases.length} 件`;
      setCollectionOpen(section, !!query || section.classList.contains('open'));
    } catch (error) {
      if (sequence === archivedSearchSequence) toast(error.message || '归档案件搜索失败');
    }
  }, 260);
}
function toggleCaseSelection(id, checked) {
  if (checked) state.selectedCaseIds.add(id);
  else state.selectedCaseIds.delete(id);
  syncCaseSelectAll();
}
function syncCaseSelectAll() {
  const checkbox = document.querySelector('.table-cases thead .case-select-cell input');
  if (!checkbox) return;
  const items = state.items.cases || [];
  const selected = items.filter(item => state.selectedCaseIds.has(item.id)).length;
  checkbox.checked = selected === items.length;
  checkbox.indeterminate = selected > 0 && !checkbox.checked;
}
function toggleAllCases(checked) {
  (state.items.cases || []).forEach(item => checked ? state.selectedCaseIds.add(item.id) : state.selectedCaseIds.delete(item.id));
  document.querySelectorAll('.table-cases tbody .case-select-cell input').forEach(input => { input.checked = checked; });
}
function selectedCaseIds() {
  return [...state.selectedCaseIds];
}
function toggleCaseListEditing() {
  const content = $('content');
  const actions = content.querySelector('.list-hero .jm-hero-actions');
  const desktopEditHadFocus = document.activeElement === actions?.querySelector('.jm-scan-btn');
  state.caseListEditing = !state.caseListEditing;
  if (!state.caseListEditing) state.selectedCaseIds.clear();
  if (actions) actions.outerHTML = listHeroActionsHtml('cases');
  const mobileEdit = $('mobileFilters')?.querySelector('.mobile-edit-btn');
  if (mobileEdit) {
    mobileEdit.classList.toggle('active', state.caseListEditing);
    mobileEdit.textContent = state.caseListEditing ? '完成' : '编辑';
  }
  renderTable({ keepCaseAnchor: true });
  if (desktopEditHadFocus) content.querySelector('.list-hero .jm-scan-btn')?.focus({ preventScroll: true });
}
async function bulkDeleteCases() {
  if (!requireOnlineAction()) return;
  const ids = selectedCaseIds();
  if (!ids.length) return toast('请先勾选案件');
  openCaseActionDialog('delete', ids, `确定删除选中的 ${ids.length} 个案件？删除后会进入垃圾站，关联提醒也会从列表和日历中移除。`);
}
async function bulkArchiveCases() {
  if (!requireOnlineAction()) return;
  const ids = selectedCaseIds();
  if (!ids.length) return toast('请先勾选案件');
  openCaseActionDialog('archive', ids, `确认选中的 ${ids.length} 个案件均已结案并归档？归档后将不纳入搜索和提醒。`);
}
async function executeBulkArchiveCases(ids) {
  const seriesIds = ids.filter(id => (state.items.cases || []).find(item => Number(item.id) === Number(id))?.case_kind === 'series');
  const ordinaryIds = ids.filter(id => !seriesIds.includes(id));
  if (ordinaryIds.length) await api('/api/case-manager/cases/bulk-archive', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ ids: ordinaryIds }) });
  for (const seriesId of seriesIds) {
    const series = await api(`/api/case-manager/series/${seriesId}`);
    const childIds = (series.children || []).filter(child => child.source_status === 'active').map(child => Number(child.id));
    if (childIds.length) await api('/api/case-manager/cases/bulk-archive', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ ids: childIds }) });
    await api(`/api/case-manager/series/${seriesId}/archive`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({force:true}) });
  }
  toast('已归档');
  await refreshAll();
}
async function archiveCase(id) {
  if (!requireOnlineAction()) return;
  const item = (state.items.cases || []).find(entry => Number(entry.id) === Number(id));
  if (item?.case_kind === 'series') return openSeriesForArchive(id);
  openCaseActionDialog('archive', [Number(id)], '确认该案件已结案并归档？关联提醒将同步移出在办列表和案件日历。');
}
async function toggleCasePinned(id, pinned) {
  if (!requireOnlineAction()) return;
  try {
    await api(`/api/case-manager/cases/${id}/pinned`, {
      method: 'PUT',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ pinned: !!pinned })
    });
    setLocalCasePinned(id, pinned);
    toast(pinned ? '已置顶' : '已取消置顶');
    await loadList();
    scheduleCaseOfflineSnapshot(true, 5000);
  } catch (e) {
    if (/not found|404/i.test(String(e?.message || ''))) {
      setLocalCasePinned(id, pinned);
      state.items.cases = sortCasesForList(applyLocalCasePins((state.items.cases || []).map(item => (
        Number(item.id) === Number(id) ? { ...item, pinned: !!pinned } : item
      ))));
      renderTable();
      toast(pinned ? '已本地置顶' : '已取消本地置顶');
      return;
    }
    toast(e.message || '置顶操作失败');
  }
}
async function restoreCase(id) {
  if (!requireOnlineAction()) return;
  await api(`/api/case-manager/cases/${id}/restore`, { method: 'POST' });
  toast('已恢复到在办案件');
  await refreshAll();
}
async function purgeCase(id) {
  if (!requireOnlineAction()) return;
  openCaseActionDialog('purge', [Number(id)], '确定彻底删除该案件？此操作无法恢复。');
}
function toggleCollapsedList(button) {
  const section = button.closest('.collapsed-list');
  setCollectionOpen(section, !section.classList.contains('open'));
}
function renderCaseCollections() {
  const archived = state.archivedCases || [];
  const trash = state.trashCases || [];
  return `
    ${caseCollectionBlock('归档案件列表', archived, 'archived')}
    ${caseCollectionBlock('垃圾站（7天后自动清理）', trash, 'trash')}
  `;
}
function caseCollectionBlock(title, items, mode) {
  const openCls = mode === 'archived' && state.archivedQ ? ' open' : '';
  const head = mode === 'archived'
    ? `<div class="collapsed-head">
        <button class="collapsed-title-btn" type="button" aria-expanded="${!!openCls}" onclick="toggleCollapsedList(this)"><span>${esc(title)}</span><span>${items.length} 件</span></button>
        <input class="input collapsed-search" aria-label="搜索归档案件" placeholder="搜索归档案件" value="${esc(state.archivedQ)}" onclick="event.stopPropagation()" oncompositionstart="startArchivedComposition()" oncompositionend="updateArchivedSearch(this)" oninput="updateArchivedSearch(this)">
      </div>`
    : `<button class="collapsed-head" type="button" aria-expanded="${!!openCls}" onclick="toggleCollapsedList(this)"><span>${esc(title)}</span><span>${items.length} 件</span></button>`;
  return `<section class="collapsed-list${openCls}" data-collection="${mode}">
    ${head}
    <div class="collapsed-body">${openCls ? caseCollectionContent(items, mode) : ''}</div>
  </section>`;
}
// Keep the input and focus in place. Only expanded collections need row nodes.
function setCollectionOpen(section, open) {
  const mode = section.dataset.collection;
  section.classList.toggle('open', open);
  section.querySelector('button[aria-expanded]').setAttribute('aria-expanded', String(open));
  const items = mode === 'archived' ? state.archivedCases : state.trashCases;
  section.querySelector('.collapsed-body').innerHTML = open ? caseCollectionContent(items, mode) : '';
}
function caseCollectionContent(items, mode) {
  if (isMobileCaseCardMode()) {
    const cards = items.length
      ? items.map(item => mobileCollectionCard(item, mode)).join('')
      : '<div class="empty">暂无数据</div>';
    return `<div class="mobile-record-list mobile-collection-list">${cards}</div>`;
  }
  const rows = items.length ? items.map(item => `
    <tr onclick="openDetail('cases', ${item.id})">
      <td class="title-cell"><div class="row-title" title="${esc(item.title)}">${esc(item.title)}</div></td>
      <td><span class="tag stage-tag">${esc(item.current_stage || '待补充')}</span></td>
      <td>${dateBlock(mode === 'trash' ? item.deleted_at : item.archived_at)}</td>
      <td class="action-cell">
        <div class="actions">
          ${isOfflineReadonly() ? '' : `<button class="btn" onclick="event.stopPropagation(); restoreCase(${item.id})">恢复</button>`}
          ${mode === 'trash' && !isOfflineReadonly() ? `<button class="btn danger" onclick="event.stopPropagation(); purgeCase(${item.id})">彻底删除</button>` : ''}
        </div>
      </td>
    </tr>`).join('') : `<tr><td colspan="4"><div class="empty">暂无数据</div></td></tr>`;
  return `<table class="data-table"><colgroup><col style="width:48%"><col style="width:24%"><col style="width:14%"><col style="width:14%"></colgroup>
      <thead><tr><th>案件名称</th><th>当前阶段</th><th>${mode === 'trash' ? '删除时间' : '归档时间'}</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function captureCaseListPosition(wrap, keepCaseAnchor) {
  const scroller = wrap.querySelector('.table-x-scroll') || wrap;
  const { scrollTop, scrollLeft } = scroller;
  const openCollections = Array.from(wrap.querySelectorAll('.collapsed-list'), section => section.classList.contains('open'));
  const getCaseRows = () => wrap.querySelectorAll('.table-cases > tbody > tr[data-stella-case-id], .mobile-record-cases[data-mobile-case-id]');
  const rowId = row => row.dataset.stellaCaseId || row.dataset.mobileCaseId;
  const top = scroller.getBoundingClientRect().top;
  const headerHeight = scroller.querySelector('.table-cases > thead')?.offsetHeight || 0;
  const anchor = keepCaseAnchor && scrollTop > 0
    ? Array.from(getCaseRows()).find(row => row.getBoundingClientRect().bottom > top + headerHeight)
    : null;
  const anchorOffset = anchor?.getBoundingClientRect().top - top;

  return () => {
    const updatedScroller = wrap.querySelector('.table-x-scroll') || wrap;
    wrap.querySelectorAll('.collapsed-list').forEach((section, index) => {
      if (index < openCollections.length && openCollections[index] !== section.classList.contains('open')) setCollectionOpen(section, openCollections[index]);
    });
    updatedScroller.scrollLeft = scrollLeft;
    updatedScroller.scrollTop = scrollTop;
    if (!anchor) return;
    const updatedAnchor = Array.from(getCaseRows()).find(row => rowId(row) === rowId(anchor));
    if (updatedAnchor) {
      updatedScroller.scrollTop += updatedAnchor.getBoundingClientRect().top - updatedScroller.getBoundingClientRect().top - anchorOffset;
    }
  };
}

function renderTable({ keepCaseAnchor = false } = {}) {
  if (!['cases','todos','hearings','preservations','appeals'].includes(activeTab)) return;
  const items = state.items[activeTab] || [];
  updateListHeroMeta();
  const wrap = document.querySelector('.table-wrap');
  if (!wrap) return;
  const restorePosition = activeTab === 'cases' && (keepCaseAnchor || state.caseListEditing)
    ? captureCaseListPosition(wrap, keepCaseAnchor)
    : null;
  const empty = `<div class="empty">${state.q ? '未找到匹配的记录，请检查关键词或筛选字段' : '暂无数据'}</div>`;
  if (isMobileCaseCardMode()) {
    const activeCards = items.length
      ? renderMobileRecordList(activeTab, items)
      : empty;
    wrap.innerHTML = `${activeCards}${activeTab === 'cases' ? renderCaseCollections() : ''}`;
    restorePosition?.();
    return;
  }
  if (!items.length) {
    wrap.innerHTML = activeTab === 'cases'
      ? `<div class="table-x-scroll">${empty}${renderCaseCollections()}</div>`
      : empty;
    restorePosition?.();
    return;
  }
  const columns = {
    cases: state.caseListEditing ? ['','案件名称','当前阶段','开庭','保全','上诉/异议','更新时间','操作'] : ['案件名称','当前阶段','开庭','保全','上诉/异议','更新时间','操作'],
    todos: ['案件名称','待办事项','提醒时间','剩余时间','备注','操作'],
    hearings: ['案件名称','类型','开庭时间','剩余时间','开庭地点','受理机构','操作'],
    preservations: ['案件名称','类型','保全财产内容','起算时间','截止时间','剩余时间','操作'],
    appeals: ['案件名称','类型','起算时间','期限（天）','截止时间','剩余时间','操作'],
  }[activeTab];
  const bodyHtml = activeTab === 'cases' ? items.map(rowHtml).join('') : reminderRowsHtml(items, columns.length);
  const caseCountColumnStart = activeTab === 'cases' ? (state.caseListEditing ? 3 : 2) : -1;
  const headHtml = columns.map((c, index) => {
    if (c === '') return `<th class="case-select-cell"><input type="checkbox" aria-label="选择全部案件" onchange="toggleAllCases(this.checked)"></th>`;
    if (c === '剩余时间') return '<th aria-sort="ascending" title="按日期从早到晚排列；已过期记录在前，同日按具体时间排列">剩余时间 ↑</th>';
    const isCaseCountColumn = caseCountColumnStart >= 0 && index >= caseCountColumnStart && index < caseCountColumnStart + 3;
    const alignment = isCaseCountColumn ? ' class="count-cell"' : activeTab === 'cases' && c === '操作' ? ' class="action-cell"' : '';
    return `<th${alignment}>${c}</th>`;
  }).join('');
  const tableClass = activeTab === 'cases' ? `data-table table-cases ${state.caseListEditing ? 'case-editing' : 'case-readonly'}` : `data-table table-${activeTab}`;
  wrap.innerHTML = `<div class="table-x-scroll"><table class="${tableClass}">${tableColGroup(activeTab)}<thead><tr>${headHtml}</tr></thead><tbody>${bodyHtml}</tbody></table>${activeTab === 'cases' ? renderCaseCollections() : ''}</div>`;
  installAxisLockScroller(wrap.querySelector('.table-x-scroll'));
  if (activeTab === 'cases' && state.caseListEditing) syncCaseSelectAll();
  restorePosition?.();
}

function isMobileCaseCardMode() {
  return !!(window.matchMedia && window.matchMedia('(max-width: 900px)').matches);
}

function encodeMobileRecord(item) {
  return encodeURIComponent(JSON.stringify(item || {})).replace(/'/g, '%27');
}

function mobileDetailClick(tab, item) {
  if (item.series_group) return `openSeriesReminderGroup(JSON.parse(decodeURIComponent('${encodeMobileRecord(item)}')))`;
  return tab === 'cases'
    ? `openDetail('cases', ${Number(item.id)})`
    : `openDetail('${tab}', ${Number(item.id)}, '${encodeMobileRecord(item)}')`;
}

function compactRecordDate(value) {
  return dateOnly(value) || '待补充';
}

function mobileMoreIcon() {
  return `<svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><circle cx="5" cy="10" r="1.35"/><circle cx="10" cy="10" r="1.35"/><circle cx="15" cy="10" r="1.35"/></svg>`;
}

function messageSourceBadge(item) {
  if (!item?.source_message_id) return '';
  const label = item.message_created_mode === 'auto' ? '短信自动创建' : '来自司法短信';
  return `<span class="jm-source-badge" onclick="event.stopPropagation(); switchTab('judicialMessages'); setTimeout(()=>openJudicialMessage(${Number(item.source_message_id)}),80)">${label}</span>`;
}
function seriesReminderSummary(item) {
  if (!item?.series_id) return '';
  const label = [item.series_code || '', item.series_title || (item.child_display_name || '')].filter(Boolean).join(' · ');
  return label ? `<div class="series-row-summary">系列案件 · ${esc(label)}</div>` : '';
}

function mobileRecordCard(tab, item, archived = false) {
  const encoded = encodeMobileRecord(item);
  const detailClick = mobileDetailClick(tab, item);
  const editing = tab === 'cases' && state.caseListEditing;
  let tag = '';
  let meta = '';
  let subline = '';

  if (tab === 'cases') {
    const stage = item.current_stage || '待补充';
    tag = item.case_kind === 'series'
      ? `<span class="series-badge">系列案件 · ${Number(item.series_child_count || 0)}案</span><span class="tag stage-tag">${Number(item.series_active_count || 0)}案在办</span>`
      : `<span class="tag stage-tag" title="${esc(stage)}">${esc(stage)}</span>`;
    meta = `<span>更新 <strong>${esc(compactRecordDate(item.updated_at))}</strong></span>
      <span class="mobile-card-counts">${[['开庭', item.hearing_count], ['保全', item.preservation_count], ['上诉', item.appeal_count]].map(([label, count]) => `<span>${label} ${caseListCount(count)}</span>`).join('')}</span>`;
  } else if (tab === 'todos') {
    const recurrence = TODO_RECURRENCE_LABELS[item.recurrence] || '';
    tag = `<span class="tag">${esc(item.todo_title || '待办')}</span>${recurrence ? `<span class="tag">${recurrence}</span>` : ''}${messageSourceBadge(item)}`;
    meta = `<span class="${dueClass(item.remind_at) ? 'deadline-danger' : ''}">提醒 <strong>${esc(compactRecordDate(item.remind_at))}</strong></span>`;
    subline = item.notes || '';
  } else if (tab === 'hearings') {
    tag = `<span class="tag">${esc(item.reminder_type || '开庭')}</span>${messageSourceBadge(item)}`;
    meta = `<span class="${dueClass(item.hearing_at) ? 'deadline-danger' : ''}">时间 <strong>${esc(fmt(item.hearing_at) || '待补充')}</strong></span>`;
    subline = [item.location, item.court].filter(Boolean).join(' · ');
  } else if (tab === 'preservations') {
    tag = `<span class="tag">${esc(item.preservation_type || '保全')}</span>`;
    meta = `<span class="${dueClass(item.deadline_at) ? 'deadline-danger' : ''}">截止 <strong>${esc(compactRecordDate(item.deadline_at))}</strong></span>`;
    subline = formatPreservationText(item.asset_content);
  } else {
    tag = `<span class="tag">${esc(item.reminder_status || item.appeal_type || '上诉/异议')}</span>${messageSourceBadge(item)}`;
    if (!item.reminder_status) {
      meta = `<span class="${dueClass(item.deadline_at) ? 'deadline-danger' : ''}">截止 <strong>${esc(compactRecordDate(item.deadline_at))}</strong></span>${item.period_days != null ? `<span>期限 ${esc(item.period_days)} 天</span>` : ''}`;
    }
    subline = [item.case_no, item.court].filter(Boolean).join(' · ');
  }

  return `<article class="mobile-record-card mobile-record-${tab}${item.pinned ? ' pinned' : ''}${editing ? ' editing' : ''}${archived ? ' archived' : ''}"${tab === 'cases' ? ` data-mobile-case-id="${Number(item.id)}"` : ''} onclick="${detailClick}">
    ${editing ? `<input class="mobile-card-select" type="checkbox" aria-label="选择案件" ${state.selectedCaseIds.has(item.id) ? 'checked' : ''} onclick="event.stopPropagation()" onchange="toggleCaseSelection(${Number(item.id)}, this.checked)">` : ''}
    <div class="mobile-card-content">
      <div class="mobile-card-title-row"><strong class="mobile-card-title"${tab === 'cases' ? ` title="${esc(item.title || '未命名案件')}"` : ''}>${esc(item.title || (tab === 'todos' ? '普通待办' : '未命名案件'))}</strong></div>
      <div class="mobile-card-meta">${tag}${meta}</div>
      ${tab === 'cases' && item.pinned ? pinnedCaseDetails(item, true) : ''}
      ${seriesReminderSummary(item)}
      ${subline ? `<div class="mobile-card-subline">${esc(subline)}</div>` : ''}
    </div>
    <button class="mobile-card-more" type="button" aria-label="更多操作" onclick="openMobileRecordActions(event, '${tab}', '${encoded}')">${mobileMoreIcon()}</button>
  </article>`;
}

function mobileCollectionCard(item, mode) {
  const encoded = encodeMobileRecord(item);
  const dateValue = mode === 'trash' ? item.deleted_at : item.archived_at;
  return `<article class="mobile-record-card mobile-record-collection" onclick="openDetail('cases', ${Number(item.id)})">
    <div class="mobile-card-content">
      <div class="mobile-card-title-row"><strong class="mobile-card-title">${esc(item.title || '未命名案件')}</strong></div>
      <div class="mobile-card-meta"><span class="tag stage-tag">${esc(item.current_stage || '待补充')}</span><span>${mode === 'trash' ? '删除' : '归档'} <strong>${esc(compactRecordDate(dateValue))}</strong></span></div>
    </div>
    <button class="mobile-card-more" type="button" aria-label="更多操作" onclick="openMobileCollectionActions(event, '${mode}', '${encoded}')">${mobileMoreIcon()}</button>
  </article>`;
}

function renderMobileRecordList(tab, items) {
  if (tab === 'cases') {
    return `<div class="mobile-record-list">${items.map(item => mobileRecordCard(tab, item)).join('')}</div>`;
  }
  if (state.hideOverdue) items = items.filter(item => !isItemOverdue(item));
  // 手机上的开庭等记录必须完整呈现；只有用户主动勾选“隐藏已过期”时才过滤。
  if (!items.length) return '<div class="empty">暂无符合条件的记录</div>';
  return `<div class="mobile-record-list">${items.map(item => mobileRecordCard(tab, item)).join('')}</div>`;
}

function openMobileRecordActions(event, tab, encodedItem) {
  event?.preventDefault();
  event?.stopPropagation();
  const item = JSON.parse(decodeURIComponent(encodedItem));
  state.mobileRecordAction = { tab, item, collectionMode: '' };
  $('mobileRecordActionTitle').textContent = item.title || tabMeta[tab]?.label || '记录操作';
  const canEdit = !isOfflineReadonly() || (tab === 'cases' && canOfflineEditCase());
  const buttons = [
    tab === 'cases' && item.case_kind === 'series' ? '<button class="btn" type="button" onclick="runMobileRecordAction(\'series-overview\')">系列案中台</button>' : '',
    tab === 'cases' ? `<button class="btn primary" type="button" onclick="runMobileRecordAction('files')">案件文件</button>` : `<button class="btn" type="button" onclick="runMobileRecordAction('view')">查看详情</button>`,
    tab === 'cases' ? `<button class="btn" type="button" onclick="runMobileRecordAction('view')">查看详情</button>` : '',
    tab !== 'cases' && canEdit ? `<button class="btn" type="button" onclick="runMobileRecordAction('local-files')">本地文件</button>` : '',
    canEdit && !(tab === 'appeals' && item.reminder_status) ? `<button class="btn" type="button" onclick="runMobileRecordAction('edit')">编辑</button>` : '',
    tab === 'cases' && canEdit ? `<button class="btn" type="button" onclick="runMobileRecordAction('pin')">${item.pinned ? '取消置顶' : '置顶案件'}</button>` : '',
    tab === 'todos' && !isOfflineReadonly() ? `<button class="btn complete" type="button" onclick="runMobileRecordAction('complete')">完成待办</button>` : '',
    tab !== 'cases' && canEdit ? `<button class="btn danger" type="button" onclick="runMobileRecordAction('delete')">删除</button>` : '',
  ].filter(Boolean);
  $('mobileRecordActionButtons').innerHTML = buttons.join('');
  $('mobileRecordActionMask').classList.add('show');
}

function openMobileCollectionActions(event, mode, encodedItem) {
  event?.preventDefault();
  event?.stopPropagation();
  const item = JSON.parse(decodeURIComponent(encodedItem));
  state.mobileRecordAction = { tab: 'cases', item, collectionMode: mode };
  $('mobileRecordActionTitle').textContent = item.title || '案件操作';
  $('mobileRecordActionButtons').innerHTML = `
    <button class="btn" type="button" onclick="runMobileRecordAction('view')">查看详情</button>
    ${isOfflineReadonly() ? '' : `<button class="btn" type="button" onclick="runMobileRecordAction('restore')">恢复案件</button>`}
    ${mode === 'trash' && !isOfflineReadonly() ? `<button class="btn danger" type="button" onclick="runMobileRecordAction('purge')">彻底删除</button>` : ''}`;
  $('mobileRecordActionMask').classList.add('show');
}

function closeMobileRecordActions() {
  $('mobileRecordActionMask')?.classList.remove('show');
}

function runMobileRecordAction(action) {
  const context = state.mobileRecordAction;
  if (!context?.item) return;
  const { tab, item } = context;
  closeMobileRecordActions();
  if (action === 'local-files') return openMatterLocalFiles(tab, item.id, encodeMobileRecord(item));
  if (action === 'files') return openCaseFiles(item.id, item.title || '案件');
  if (action === 'series-overview') return openSeriesWorkspace(item.id,'overview');
  if (action === 'view') return openDetail(tab, item.id, tab === 'cases' ? '' : encodeMobileRecord(item));
  if (action === 'edit') return openEditor(tab, item);
  if (action === 'pin') return toggleCasePinned(item.id, !item.pinned);
  if (action === 'complete') return openCompleteTodoDialog(item);
  if (action === 'archive') return archiveCase(item.id);
  if (action === 'delete') return deleteItem(tab, item.id);
  if (action === 'restore') return restoreCase(item.id);
  if (action === 'purge') return purgeCase(item.id);
}
function tableColGroup(tab) {
  if (tab === 'cases') {
    return '<colgroup>' + (state.caseListEditing ? '<col class="col-select">' : '') +
      '<col class="col-title"><col class="col-type"><col class="col-count"><col class="col-count">' +
      '<col class="col-count col-appeal"><col class="col-updated"><col class="col-actions"></colgroup>';
  }
  // Fixed-layout tables in WebKit ignore mixed px/% calc() on columns.
  // Leave the title flexible and size the action column to its controls.
  const widths = {
    todos: [15, 12, 11, 14],
    hearings: [8, 12, 11, 14, 12],
    preservations: [8, 16, 12, 12, 11],
    appeals: [9, 12, 9, 12, 11],
  }[tab];
  return `<colgroup><col>${widths.map(width => `<col style="width:${width}%">`).join('')}<col class="col-actions"></colgroup>`;
}
function reminderRowsHtml(items, columnCount) {
  if (state.hideOverdue) items = items.filter(item => !isItemOverdue(item));
  const sorted = groupSeriesReminderItems(items, activeTab);
  const archivedCount = sorted.filter(item => isOldOverdue(getDueValue(item))).length;
  // Keep historical rows in chronological positions even while collapsed.
  const rows = sorted.map(item => rowHtml(item, isOldOverdue(getDueValue(item)))).join('');
  if (!archivedCount) return rows || `<tr><td colspan="${columnCount}"><div class="empty">暂无符合条件的记录</div></td></tr>`;
  return `
    <tr class="archive-toggle-row">
      <td colspan="${columnCount}">
        <button type="button" aria-expanded="false" onclick="toggleArchivedOverdue(this)">展开 ${archivedCount} 条超过15天的已过期记录</button>
      </td>
    </tr>
    ${rows}
  `;
}
function formatMulti(value) {
  return esc(value || '').replace(/\n/g, '<br>');
}
function dateBlock(value) {
  const text = fmt(value);
  if (!text) return '';
  const [date, time] = text.split(' ');
  return `<div class="date-main">${esc(date || '')}</div>${time ? `<div class="date-muted">${esc(time)}</div>` : ''}`;
}
function pinnedClientNames(item) {
  const supplied = Array.isArray(item.list_client_names) ? item.list_client_names : [];
  const parties = Array.isArray(item.parties)
    ? item.parties.filter(p => p.party_group === 'client').map(p => p.name)
    : [];
  return [...new Set([...supplied, ...parties].map(value => String(value || '').trim()).filter(Boolean))].slice(0, 3);
}
function pinnedCaseNumbers(item) {
  const supplied = Array.isArray(item.list_case_numbers) ? item.list_case_numbers : [];
  const stored = Array.isArray(item.case_numbers) ? [...item.case_numbers].reverse() : [];
  const seen = new Set();
  return [...supplied, ...stored].filter(number => {
    const text = String(number?.case_no || '').trim();
    if (!text || seen.has(text)) return false;
    seen.add(text);
    return true;
  }).slice(0, 2);
}
function pinnedCaseDetails(item, mobile = false) {
  const clients = pinnedClientNames(item);
  const numbers = pinnedCaseNumbers(item);
  const clientText = clients.join('、');
  const numberText = numbers.map(number => number.case_no).join('、');
  const primary = [
    clientText ? `<span class="case-pin-detail" title="${esc(clientText)}"><span class="case-pin-detail-label">委托人</span>${esc(clientText)}</span>` : '',
    item.case_type ? `<span class="case-pin-detail" title="${esc(item.case_type)}"><span class="case-pin-detail-label">案件类型</span>${esc(item.case_type)}</span>` : '',
  ].filter(Boolean).join('');
  let secondary = '';
  if (numberText) {
    const label = '<span class="case-pin-detail-label">近期案号</span>';
    if (mobile) {
      secondary = `<div class="case-pin-detail-line"><span class="case-pin-detail" title="${esc(numberText)}">${label}${esc(numberText)}</span></div>`;
    } else {
      const numberSpans = numbers.map(number => {
        const value = String(number.case_no).trim();
        const indent = value.startsWith('（') ? ' class="fullwidth-start"' : '';
        return `<span${indent}>${esc(value)}</span>`;
      }).join(' ');
      secondary = `<div class="case-pin-detail-line case-pin-numbers">${label}<span class="case-pin-number-list">${numberSpans}</span></div>`;
    }
  }
  if (!primary && !secondary) return '';
  return `<div class="${mobile ? 'mobile-pinned-details' : 'case-pin-details'}">${primary ? `<div class="case-pin-detail-line">${primary}</div>` : ''}${secondary}</div>`;
}
function caseListCount(value) {
  const count = Number(value || 0);
  return `<span class="case-list-count${count > 0 ? ' is-positive' : ''}">${count}</span>`;
}
function dueTag(value) {
  return `<span class="tag ${dueClass(value)}">${esc(dateOnly(value))}</span>`;
}
function remainingDaysHtml(value) {
  const due = parseDateLoose(value);
  if (!due) return '<span class="remaining-days remaining-days-empty">—</span>';
  due.setHours(0, 0, 0, 0);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const days = Math.round((due - today) / 86400000);
  if (days < 0) {
    return `<span class="remaining-days remaining-days-overdue" title="记录日期已过 ${Math.abs(days)} 日，不代表事项尚未完成"><span class="remaining-days-number">已过期 ${Math.abs(days)}</span>日</span>`;
  }
  if (days === 0) {
    return '<span class="remaining-days remaining-days-urgent" title="今日截止"><span class="remaining-days-number">今日</span>截止</span>';
  }
  const urgencyClass = days <= 3 ? ' remaining-days-urgent' : days <= 14 ? ' remaining-days-soon' : '';
  return `<span class="remaining-days${urgencyClass}" title="距截止时间还有 ${days} 日"><span class="remaining-days-number">${days}</span> 日</span>`;
}
function actionButtons(tab, item, encoded) {
  if (tab === 'cases') {
    const action = item.case_kind === 'series'
      ? `openSeriesWorkspace(${Number(item.id)}, 'overview')`
      : `openCaseWorkflows(${Number(item.id)}, ${esc(JSON.stringify(item.title || '案件'))})`;
    return `<div class="actions">
      <button class="btn case-workflows-action" type="button" onclick="event.stopPropagation(); ${action}">${item.case_kind === 'series' ? '系列案中台' : '案件中台'} <span aria-hidden="true">↗</span></button>
    </div>`;
  }
  if (isOfflineReadonly()) {
    return `<div class="actions">
      <button class="btn" onclick="event.stopPropagation(); openDetail('${tab}', ${item.id}, '${encoded}')">查看</button>
    </div>`;
  }
  const itemValue = `JSON.parse(decodeURIComponent('${encoded}'))`;
  return `<div class="actions matter-row-actions">
    <button class="btn matter-local-trigger" type="button" onclick="event.stopPropagation(); openMatterLocalFiles('${tab}', ${Number(item.id)}, '${encoded}', this)">本地文件</button>
    <button class="btn" onclick="event.stopPropagation(); openDetail('${tab}', ${item.id}, '${encoded}')">查看</button>
    ${tab === 'appeals' && item.reminder_status ? '' : `<button class="btn" onclick="event.stopPropagation(); openEditor('${tab}', ${itemValue})">编辑</button>`}
    ${tab === 'todos' ? `<button class="btn complete" onclick="event.stopPropagation(); openCompleteTodoDialog(${itemValue})">完成</button>` : ''}
    <button class="btn danger" onclick="event.stopPropagation(); deleteItem('${tab}', ${item.id})">删除</button>
  </div>`;
}

function openCompleteTodoDialog(item) {
  if (!requireOnlineAction()) return;
  state.completingTodo = item;
  $('completeDialogTitle').textContent = `完成：${item.todo_title || '待办事项'}`;
  $('completeDialogDescription').textContent = item.case_id ? `完成后将自动录入“${item.title || '对应案件'}”的案件台账。` : '完成后将移出待办列表。';
  $('todoCompletedAt').value = formatDateInput(new Date());
  $('completeDialogMask').classList.add('show');
  $('todoCompletedAt').focus();
}

function closeCompleteTodoDialog() {
  $('completeDialogMask').classList.remove('show');
  state.completingTodo = null;
}

async function confirmCompleteTodo() {
  const item = state.completingTodo;
  const completedAt = $('todoCompletedAt').value;
  if (!item) return;
  if (!completedAt) return toast('请选择完成日期');
  const button = $('confirmCompleteTodoBtn');
  button.disabled = true;
  button.textContent = '正在完成…';
  try {
    await api(`/api/case-manager/todos/${item.id}/complete`, {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ completed_at: completedAt }),
    });
    closeCompleteTodoDialog();
    toast(item.case_id ? '待办已完成，并已录入案件台账' : '待办已完成');
    await Promise.all([refreshAll(), refreshSeriesOverview()]);
  } catch (e) {
    toast(e.message || '完成操作失败');
  } finally {
    button.disabled = false;
    button.textContent = '确定完成';
  }
}
function rowHtml(item, archived = false) {
  const encoded = activeTab === 'cases' ? '' : encodeMobileRecord(item);
  const actions = actionButtons(activeTab, item, encoded);
  const rowCls = archived ? ' class="archived-overdue"' : '';
  if (item.series_group) {
    const columnCount = {todos:6,hearings:7,preservations:7,appeals:7}[activeTab] || 5;
    return `<tr${rowCls} onclick="openSeriesReminderGroup(JSON.parse(decodeURIComponent('${encoded}')))"><td colspan="${columnCount}"><div class="row-title"><span class="series-badge">系列汇总 · ${Number(item.group_count||0)}项</span>${esc(item.series_title||item.title||'')}</div><div class="series-row-summary">${esc(item.group_date||'')} · 涉及 ${esc((item.group_items||[]).map(x=>`${x.series_code||''} ${x.child_display_name||''}`).join('、'))}</div></td></tr>`;
  }
  if (activeTab === 'cases') {
    const isSeries = item.case_kind === 'series';
    const stage = isSeries ? `${Number(item.series_active_count || 0)}案在办` : (item.current_stage || '待补充');
    return `<tr class="${item.pinned ? 'case-row-pinned' : ''}" data-stella-case-id="${Number(item.id)}" data-stella-case-title="${esc(item.title)}" onclick="openDetail('cases', ${item.id})">
      ${state.caseListEditing ? `<td class="case-select-cell" onclick="event.stopPropagation()"><input type="checkbox" aria-label="选择案件：${esc(item.title)}" ${state.selectedCaseIds.has(item.id) ? 'checked' : ''} onchange="toggleCaseSelection(${item.id}, this.checked)"></td>` : ''}
      <td class="title-cell">
        <div class="case-title-inline">
          ${state.caseListEditing ? `<button class="pin-case-btn ${item.pinned ? 'pinned' : ''}" type="button" ${isOfflineReadonly() ? 'disabled' : ''} onclick="event.stopPropagation(); toggleCasePinned(${item.id}, ${item.pinned ? 'false' : 'true'})">${item.pinned ? '取消置顶' : '置顶'}</button>` : ''}
          <div class="case-title-content">
            <div class="case-title-heading">
              <div class="row-title case-list-title" role="button" tabindex="0"${item.pinned ? ' aria-description="已置顶"' : ''} title="${esc(item.title)}" onclick="event.stopPropagation(); openDetail('cases', ${item.id})" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();if(!event.repeat)this.click()}">${esc(item.title)}</div>
              ${isSeries ? `<span class="series-badge">系列案件 · ${Number(item.series_child_count || 0)}案</span>` : ''}
            </div>
            ${isSeries ? `<div class="series-row-summary">已结 ${Number(item.series_archived_count || 0)}/${Number(item.series_child_count || 0)} · ${esc(seriesStageText(item.series_stage_summary || {}))}</div>` : ''}
            ${item.pinned ? pinnedCaseDetails(item) : ''}
          </div>
        </div>
      </td>
      <td><span class="tag stage-tag${!isSeries && !item.current_stage ? ' is-missing' : ''}" title="${esc(stage)}">${esc(stage)}</span></td>
      <td class="count-cell">${caseListCount(item.hearing_count)}</td>
      <td class="count-cell">${caseListCount(item.preservation_count)}</td>
      <td class="count-cell">${caseListCount(item.appeal_count)}</td>
      <td>${dateBlock(item.updated_at)}</td>
      <td class="action-cell">${actions}</td>
    </tr>`;
  }
  if (activeTab === 'todos') {
    return `<tr${rowCls} onclick="openDetail('todos', ${item.id}, '${encoded}')">
      <td class="title-cell"><div class="row-title" title="${esc(item.title)}">${esc(item.title || '普通待办')}${messageSourceBadge(item)}</div>${seriesReminderSummary(item)}</td>
      <td class="todo-cell"><div class="todo-tags"><span class="tag todo-tag">${esc(item.todo_title || '待办事项')}</span>${TODO_RECURRENCE_LABELS[item.recurrence] ? `<span class="tag todo-tag">${TODO_RECURRENCE_LABELS[item.recurrence]}</span>` : ''}</div></td>
      <td>${dateBlock(item.remind_at)}</td>
      <td>${remainingDaysHtml(item.remind_at)}</td>
      <td><div class="multi-text">${formatMulti(item.notes)}</div></td>
      <td class="action-cell">${actions}</td>
    </tr>`;
  }
  if (activeTab === 'hearings') {
    return `<tr${rowCls} onclick="openDetail('hearings', ${item.id}, '${encoded}')">
      <td class="title-cell"><div class="row-title" title="${esc(item.title)}">${esc(item.title)}${messageSourceBadge(item)}</div>${seriesReminderSummary(item)}</td>
      <td><span class="tag">${esc(item.reminder_type)}</span></td>
      <td>${dateBlock(item.hearing_at)}</td>
      <td>${remainingDaysHtml(item.hearing_at)}</td>
      <td><div class="multi-text">${formatMulti(item.location)}</div></td>
      <td><div class="multi-text">${formatMulti(item.court)}</div></td>
      <td class="action-cell">${actions}</td>
    </tr>`;
  }
  if (activeTab === 'preservations') {
    return `<tr${rowCls} onclick="openDetail('preservations', ${item.id}, '${encoded}')">
      <td class="title-cell"><div class="row-title" title="${esc(item.title)}">${esc(item.title)}</div>${seriesReminderSummary(item)}</td>
      <td><span class="tag">${esc(item.preservation_type || '保全')}</span></td>
      <td><div class="multi-text">${formatMulti(formatPreservationText(item.asset_content))}</div></td>
      <td>${dateBlock(item.start_at)}</td>
      <td>${dueTag(item.deadline_at)}</td>
      <td>${remainingDaysHtml(item.deadline_at)}</td>
      <td class="action-cell">${actions}</td>
    </tr>`;
  }
  return `<tr${rowCls} onclick="openDetail('appeals', ${item.id}, '${encoded}')">
    <td class="title-cell"><div class="row-title" title="${esc(item.title)}">${esc(item.title)}${messageSourceBadge(item)}</div>${seriesReminderSummary(item)}</td>
    <td><span class="tag">${esc(item.reminder_status || item.appeal_type)}</span></td>
    <td>${item.reminder_status === '待核送达日' ? '' : dateBlock(item.start_at)}</td>
    <td><strong>${esc(item.reminder_status ? '' : item.period_days ?? '')}</strong></td>
    <td>${item.reminder_status ? '' : dueTag(item.deadline_at)}</td>
    <td>${item.reminder_status ? '' : remainingDaysHtml(item.deadline_at)}</td>
    <td class="action-cell">${actions}</td>
  </tr>`;
}
function getDueValue(item, tab = activeTab) {
  return item.series_group ? item.group_date : getReminderSortValue(item, tab);
}
function reminderDaysLeft(value) {
  const due = parseDateLoose(value);
  if (!due) return null;
  const today = new Date();
  return Math.round((Date.UTC(due.getFullYear(), due.getMonth(), due.getDate()) -
    Date.UTC(today.getFullYear(), today.getMonth(), today.getDate())) / 86400000);
}
function isItemOverdue(item, tab = activeTab) {
  const days = reminderDaysLeft(getDueValue(item, tab));
  return days !== null && days < 0;
}
function isEventOverdue(event) {
  if (event.reminder_status) return false;
  const due = parseDateLoose(event.due_at);
  if (!due) return false;
  const today = new Date(); today.setHours(0,0,0,0);
  due.setHours(0,0,0,0);
  return due < today;
}
function setHideOverdue(value) {
  state.hideOverdue = !!value;
  if (state.hideOverdue && state.due === 'overdue') {
    state.due = '';
    loadList();
  }
  try { localStorage.setItem('cm_hide_overdue', state.hideOverdue ? '1' : '0'); } catch (e) {}
  document.querySelectorAll('[data-hide-overdue-toggle]').forEach(el => el.classList.toggle('active', state.hideOverdue));
  if (activeTab === 'caseCalendar') loadCaseCalendar();
  else if (['todos','hearings','preservations','appeals'].includes(activeTab)) renderTable();
  renderMobileFilters();
}
function hideOverdueToggle() {
  return `<label class="check-pill hide-overdue-toggle${state.hideOverdue ? ' active' : ''}" data-hide-overdue-toggle title="${state.hideOverdue ? '显示已过期事项' : '隐藏已过期事项'}"><input type="checkbox" ${state.hideOverdue ? 'checked' : ''} onchange="setHideOverdue(this.checked)">隐藏已过期</label>`;
}
function isOldOverdue(value) {
  const days = reminderDaysLeft(value);
  return days !== null && days < -15;
}
function toggleArchivedOverdue(btn) {
  const rows = btn.closest('tbody').querySelectorAll('tr.archived-overdue');
  const show = btn.getAttribute('aria-expanded') !== 'true';
  rows.forEach(row => row.classList.toggle('show', show));
  btn.setAttribute('aria-expanded', String(show));
  btn.textContent = show ? '收起超过15天的已过期记录' : `展开 ${rows.length} 条超过15天的已过期记录`;
}
function dueClass(value) {
  const days = reminderDaysLeft(value);
  return days !== null && days < 0 ? 'danger' : '';
}
