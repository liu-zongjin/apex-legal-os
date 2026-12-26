function closeSeriesActionsMenu(){const menu=$('seriesActionsMenu'),toggle=$('seriesActionsToggle');if(menu)menu.hidden=true;if(toggle)toggle.setAttribute('aria-expanded','false');}
function toggleSeriesActionsMenu(){const menu=$('seriesActionsMenu'),toggle=$('seriesActionsToggle');if(!menu||!toggle)return;menu.hidden=!menu.hidden;toggle.setAttribute('aria-expanded',String(!menu.hidden));if(!menu.hidden)menu.querySelector('button')?.focus();}
function handleSeriesActionsKeydown(event) {
  const items = [...event.currentTarget.querySelectorAll('button:not(:disabled)')];
  const index = items.indexOf(event.target);
  if (!items.length || !['ArrowDown','ArrowUp','Home','End'].includes(event.key)) return;
  event.preventDefault();
  if (event.key === 'Home') items[0].focus();
  else if (event.key === 'End') items.at(-1).focus();
  else items[(index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length].focus();
}
function chooseSeriesPreferredTab(tab) {
  if (!setSeriesPreferredTab(state.seriesWorkspace?.id, tab)) return toast('无法保存默认打开页面，请检查本地存储设置');
  $('seriesActionsMenu')?.querySelectorAll('[data-series-preferred-tab]').forEach(button => {
    button.setAttribute('aria-checked', String(button.dataset.seriesPreferredTab === tab));
  });
  closeSeriesActionsMenu();
  $('seriesActionsToggle')?.focus();
  toast(`下次从案件列表打开时进入${SERIES_WORKSPACE_TAB_LABELS[tab]}`);
}
document.addEventListener('pointerdown',event=>{if(!event.target.closest?.('.series-actions-wrap'))closeSeriesActionsMenu();},true);
document.addEventListener('keydown',event=>{if(event.key==='Escape'&&!$('seriesActionsMenu')?.hidden){closeSeriesActionsMenu();$('seriesActionsToggle')?.focus();}});
function renderSeriesWorkspaceActions(data,tab,readonly) {
  const overview=tab==='overview', children=tab==='children';
  const preferredTab = seriesPreferredTab(data.id);
  const preferenceActions = `<div class="series-actions-separator"></div><div role="group" aria-label="默认打开页面"><span class="series-actions-label">默认打开页面</span>${Object.entries(SERIES_WORKSPACE_TAB_LABELS).map(([key,label]) =>
    `<button role="menuitemradio" data-series-preferred-tab="${key}" aria-checked="${key === preferredTab}" onclick="chooseSeriesPreferredTab('${key}')"><span>${label}</span><span class="series-preference-check" aria-hidden="true">✓</span></button>`).join('')}</div>`;
  const childActions=overview || readonly ? '' : children
    ? `<button role="menuitem" onclick="closeSeriesActionsMenu();$('seriesImportFile').click()"><span>导入 Excel</span><small>将表格导入系列案件</small></button><button role="menuitem" onclick="closeSeriesActionsMenu();exportSeriesWorkbook()"><span>导出 Excel</span><small>下载当前系列工作簿</small></button><button role="menuitem" onclick="closeSeriesActionsMenu();openSeriesImportHistory()"><span>导入历史</span><small>查看及恢复历史版本</small></button>${state.seriesTableEditMode?'<button role="menuitem" onclick="closeSeriesActionsMenu();openSeriesBatchPanel()"><span>批量操作</span><small>批量处理所选子案</small></button>':''}`
    : (state.seriesPublicEditMode?'<button role="menuitem" onclick="closeSeriesActionsMenu();cancelSeriesPublicEdit()"><span>取消编辑</span></button><button role="menuitem" onclick="closeSeriesActionsMenu();saveSeriesTemplate()"><span>保存公共信息</span></button>':'<button role="menuitem" onclick="closeSeriesActionsMenu();openSeriesPublicFieldOrderPanel()"><span>排列字段</span></button><button role="menuitem" onclick="closeSeriesActionsMenu();editSeriesTemplate()"><span>编辑公共信息</span></button>');
  const hasPublicDraft = state.seriesPublicEditMode || state.seriesPublicInlineEditKey || state.seriesSideSession?.publicFields;
  const lifecycleActions=readonly||hasPublicDraft?'':`<div class="series-actions-separator"></div><button role="menuitem" onclick="closeSeriesActionsMenu();archiveSeries()"><span>结案归档</span><small>归档当前系列案件</small></button><button role="menuitem" class="danger" onclick="closeSeriesActionsMenu();deleteSeries(${Number(data.id)})"><span>删除系列案件</span><small>移入垃圾站</small></button>`;
  $('seriesWorkspaceActions').innerHTML = `<button class="series-back-link" type="button" onclick="closeSeriesWorkspace()" aria-label="返回案件列表">${seriesIcon('back')}<span>案件列表</span></button>${readonly?'<span class="tag">离线只读</span>':''}<div class="series-actions-wrap"><button class="series-actions-toggle" id="seriesActionsToggle" type="button" aria-haspopup="menu" aria-expanded="false" onclick="toggleSeriesActionsMenu()">系列操作${seriesIcon('down')}</button><div class="series-actions-menu" id="seriesActionsMenu" role="menu" aria-label="系列操作" onkeydown="handleSeriesActionsKeydown(event)" hidden>${childActions}${preferenceActions}${lifecycleActions}</div></div>`;
}
function renderSeriesWorkspace() {
  if(seriesPendingCellSaves.size){
    if(!renderSeriesWorkspace._waiting){
      const workspace=state.seriesWorkspace;renderSeriesWorkspace._waiting=true;
      Promise.all([...seriesPendingCellSaves]).then(results=>{delete renderSeriesWorkspace._waiting;if(!results.includes(false)&&state.seriesWorkspace===workspace)renderSeriesWorkspace();},()=>{delete renderSeriesWorkspace._waiting;});
    }
    return;
  }
  const data = state.seriesWorkspace;
  if (!data || data.creating) return;
  if (document.querySelector('#seriesChildTableHost .series-cell-rich-input[data-series-dirty]')) return toast('请先保存单元格，或按 Esc 放弃修改');
  const tab = state.seriesWorkspaceTab;
  const overview = tab === 'overview';
  const stats = (overview ? state.seriesOverview?.stats : data.stats) || {};
  const children = tab === 'children';
  const current = overview && state.seriesOverview ? state.seriesOverview : data;
  $('seriesWorkspaceTitle').textContent = current.title || '系列案件';
  $('seriesWorkspaceTitle').title = current.title || '系列案件';
  $('seriesWorkspaceSubtitle').textContent = `${current.case_type || '待补充案由'} · ${stats.total || 0} 个子案 · ${seriesStageText(stats.stage_distribution)}`;
  $('seriesWorkspaceSubtitle').title = $('seriesWorkspaceSubtitle').textContent;
  $('seriesWorkspace').classList.toggle('table-focus', children && state.seriesTableFocusMode);
  const nav = $('seriesWorkspaceNav');
  nav.hidden = false;
  if (!nav.firstElementChild) {
    nav.innerHTML = `<div class="series-view-segments">${Object.entries(SERIES_WORKSPACE_TAB_LABELS).map(([key,label]) =>
      `<button type="button" class="series-view-tab" data-series-workspace-tab="${key}" onclick="switchSeriesWorkspaceTab('${key}')">${seriesIcon(key)}${label}</button>`).join('')}</div>`;
  }
  for (const button of nav.querySelectorAll('[data-series-workspace-tab]')) {
    if (button.dataset.seriesWorkspaceTab === tab) button.setAttribute('aria-current','page');
    else button.removeAttribute('aria-current');
  }
  const readonly = isOfflineReadonly();
  renderSeriesWorkspaceActions(data,tab,readonly);
  const editing = children && state.seriesTableEditMode && !readonly;
  const status = editing ? `<footer class="series-grid-status">
    <span id="seriesSelectionSummary"></span>
    <button class="btn series-selection-batch" id="seriesSelectionBatch" type="button" onclick="openSeriesBatchPanel()"${state.seriesSelectedChildIds.size?'':' hidden'}>批量操作</button>
    <span class="series-sheet-status" id="seriesSheetStatus" role="status"></span>
    <button class="btn" id="seriesCancelClipboard" type="button" onclick="cancelSeriesTableClipboard()" hidden>取消复制</button>
  </footer>` : '';
  $('seriesWorkspaceBody').innerHTML = overview ? seriesOverviewHtml(state.seriesOverview) : children
    ? `<div class="series-tab-panel children">${seriesWorkspaceMainToolsHtml(stats)}<div id="seriesChildTableHost"></div>${status}</div>`
    : seriesPublicInfoHtml(data);
  if(state.seriesWorkspaceTab==='children'){renderSeriesChildTable();scheduleSeriesMobileLayoutSync();}
  else if (tab === 'public') {prepareSeriesPublicFieldOrder();activateSeriesLookups($('seriesWorkspaceBody'));requestAnimationFrame(()=>{document.querySelectorAll('#seriesWorkspace textarea.series-public-inline-value').forEach(resizeSeriesPublicInlineEditor);});}
}
const SERIES_ATTENTION_BUCKETS = {
  overdue: '待处理逾期',
  upcoming: '今天及未来 7 日',
  needs_review: '需核查',
  history: '历史记录',
};
const SERIES_ATTENTION_TYPES = {todo:['待办','todos'], hearing:['开庭','hearings'], preservation:['保全','preservations'], appeal:['上诉／异议','appeals']};
const SERIES_DATA_GAP_LABELS = {missing_stage:'在办子案缺阶段', missing_case_no:'在办子案缺案号'};

function renderSeriesAttentionRows(items, seriesId, today) {
  return items.map(item => {
    const type = SERIES_ATTENTION_TYPES[item.item_type]?.[0] || '事项';
    const title = String(item.label || type).trim() || type;
    const code = String(item.series_code || '').trim();
    const name = String(item.series_display_name || '').trim();
    const automaticName = !name || name === code || /^新子案\s*\d+$/.test(name)
      || (/^\d+$/.test(name) && /^\d+$/.test(code) && name.replace(/^0+/, '') === code.replace(/^0+/, ''));
    const caseLabel = Number(item.case_id) === Number(seriesId)
      ? '系列事项' : [code ? `子案 ${code}` : '子案', automaticName ? '' : name].filter(Boolean).join(' · ');
    const participant = item.case_participant
      ? [item.case_participant_role, item.case_participant].filter(Boolean).join(' ') : '';
    const caseNo = item.case_no || '';
    const hearing = item.item_type === 'hearing';
    const headline = hearing ? (participant || caseNo || caseLabel) : title;
    const date = String(item.due_at || '');
    const stamp = date.match(/^(\d{4})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])(?:[ T]([01]\d|2[0-3]):([0-5]\d))?/);
    let day = fmt(date) || date || '日期待核查';
    if (stamp) {
      const year = stamp[1] === today?.slice(0,4) ? '' : stamp[1] + '年';
      day = date.slice(0,10) === today ? '今天' : `${year}${Number(stamp[2])}月${Number(stamp[3])}日`;
    }
    const context = [...new Set([hearing ? title : type, participant, caseNo, caseLabel, item.reminder_status]
      .filter(value => value && value !== headline))];
    const time = stamp?.[4] ? `<small>${stamp[4]}:${stamp[5]}</small>` : '';
    const dateLabel = stamp
      ? `<time class="series-attention-date" datetime="${esc(date)}" title="${esc(date)}"><strong>${esc(day)}</strong>${time}</time>`
      : `<span class="series-attention-date">${esc(day)}</span>`;
    return `<li><div role="button" tabindex="0" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();this.click()}" class="series-attention-item" onclick="openSeriesAttentionItem('${esc(item.item_type)}',${Number(item.id)})">
      <span class="series-attention-item-label"><strong>${esc(headline)}</strong><span>${esc(context.join(' · '))}</span></span>
      ${dateLabel}${seriesIcon('next')}
    </div></li>`;
  }).join('');
}

function seriesOverviewAmountHtml(stats) {
  const values = Object.entries(stats.claim_totals || {}).map(([currency, value]) => {
    const [integer, fraction] = String(value).split('.');
    const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return `<div><span>${esc(currency)}</span><strong>${esc(fraction === undefined ? grouped : `${grouped}.${fraction}`)}</strong></div>`;
  }).join('') || '<strong>—</strong>';
  const hint = stats.amount_source === 'table_columns' ? (stats.amount_columns || []).join('、') : '';
  return `<div class="series-overview-amount"><span>${stats.amount_source === 'table_columns' ? '主表金额' : '结构化请求金额'}</span>
    ${values}${hint ? `<small>${esc(hint)}</small>` : ''}</div>`;
}

function seriesOverviewHtml(data) {
  if (!data) return '<div class="empty" role="status">正在更新系列案中台…</div>';
  const stats = data.stats || {};
  const offline = isOfflineReadonly();
  const gaps = Object.entries(SERIES_DATA_GAP_LABELS).map(([key,label]) => {
    const count = Number(data.data_gaps?.[key] || 0);
    return count
      ? `<button type="button" class="series-overview-gap" onclick="openSeriesDataGap('${key}')"><span>${label}</span><strong>${count}</strong></button>`
      : `<span class="series-overview-gap"><span>${label}</span><strong>0</strong></span>`;
  }).join('');
  const groups = ['overdue','upcoming','needs_review'].map(key => {
    const label = SERIES_ATTENTION_BUCKETS[key];
    const group = data.attention?.[key] || {};
    const total = Number(group.total || 0);
    if (!total) return '';
    const items = (group.items || []).slice(0,4);
    return `<section class="series-attention-group" data-series-attention="${key}" aria-labelledby="series-attention-${key}">
      <div class="series-attention-heading">
        <h3 id="series-attention-${key}">${seriesIcon(key)}${label} <span>${total}</span></h3>
        ${total > items.length ? `<button type="button" class="series-overview-link" aria-label="查看全部${label}" onclick="openSeriesAttentionPage('${key}',1)">查看全部</button>` : ''}
      </div>
      <ul class="series-attention-list">${renderSeriesAttentionRows(items,data.id,data.today)}</ul>
    </section>`;
  }).join('');
  const history = Number(data.attention?.history?.total || 0);
  const historyRow = history
    ? `<button class="series-overview-history" type="button" onclick="openSeriesAttentionPage('history',1)"><span id="series-attention-history">历史记录 <strong>${history}</strong></span><span class="series-overview-history-action">查看全部</span></button>`
    : `<div class="series-overview-history" id="series-attention-history">历史记录 <strong>0</strong></div>`;
  const agenda = offline
    ? '<p class="series-attention-empty">离线时可查看子案主表和公共信息。联网后可查看办案事项。</p>'
    : (groups || '<p class="series-attention-empty">目前没有逾期、近期日程或待核查事项。</p>') + historyRow;
  const share = stats.total ? Math.min(100,100 * Number(stats.active || 0) / stats.total) : 0;
  return `<section class="series-tab-panel series-overview">
    <section class="series-overview-panel series-overview-inbox" aria-labelledby="series-overview-inbox-title">
      <header class="series-overview-panel-head"><h2 id="series-overview-inbox-title">${seriesIcon('agenda')}办案事项</h2>${!offline && data.today ? `<time datetime="${esc(data.today)}">${esc(data.today)}</time>` : ''}</header>
      ${agenda}
    </section>
    <div class="series-overview-sidebar">
      <section class="series-overview-panel series-overview-summary" aria-labelledby="series-overview-summary-title">
      <header class="series-overview-panel-head"><h2 id="series-overview-summary-title">${seriesIcon('summary')}子案概况</h2>
        <div class="series-overview-panel-actions">${seriesIntakeButtonHtml()}<button type="button" class="series-overview-link" onclick="switchSeriesWorkspaceTab('children')">查看主表</button></div></header>
      <dl class="series-overview-metrics" style="--series-active-share:${share}%">${[['总数',stats.total],['在办',stats.active],['已结案',stats.archived]].map(([label,value]) =>
        `<div><dt>${label}</dt><dd>${Number(value || 0)}</dd></div>`).join('')}</dl>
      ${seriesOverviewAmountHtml(stats)}
      ${offline ? '' : `<div class="series-overview-gaps" aria-label="待补信息">${gaps}</div>`}
      </section>
      ${seriesAiWorkbenchHtml(data)}
    </div>
  </section>`;
}
async function openSeriesAttentionPage(bucket, page) {
  if (!Object.hasOwn(SERIES_ATTENTION_BUCKETS,bucket) || !requireOnlineAction()) return;
  const request = beginSeriesSideRequest();
  const seriesId = request.workspace?.id;
  if (!seriesId) return;
  try {
    const result = await api(`/api/case-manager/series/${seriesId}/overview?attention_bucket=${bucket}&attention_page=${page}`);
    if (!isCurrentSeriesSideRequest(request)) return;
    const group = result.attention[bucket];
    const label = SERIES_ATTENTION_BUCKETS[bucket];
    const pages = Math.max(1,Math.ceil(group.total / group.page_size));
    const pager = pages > 1 ? `<button class="btn" type="button" onclick="openSeriesAttentionPage('${bucket}',${page-1})" ${page <= 1 ? 'disabled' : ''}>上一页</button>
      <button class="btn" type="button" onclick="openSeriesAttentionPage('${bucket}',${page+1})" ${page >= pages ? 'disabled' : ''}>下一页</button>` : '';
    const body = group.items.length
      ? `<ul class="series-attention-list">${renderSeriesAttentionRows(group.items,seriesId,result.today)}</ul>`
      : '<p class="series-attention-empty">本页暂无记录</p>';
    showSeriesSide(label,`共 ${group.total} 项${pages > 1 ? ` · 第 ${page} / ${pages} 页` : ''}`,body,
      `<button class="btn" type="button" onclick="closeSeriesSide()">关闭</button>${pager}`);
  } catch (error) { if (isCurrentSeriesSideRequest(request)) toast(error.message || '事项列表加载失败'); }
}
async function openSeriesAttentionItem(type, id) {
  const tab = SERIES_ATTENTION_TYPES[type]?.[1];
  if (!tab || !requireOnlineAction()) return;
  const request = beginSeriesSideRequest();
  const seriesId = request.workspace?.id;
  if (!seriesId) return;
  try {
    const record = await api(`/api/case-manager/series/${seriesId}/attention/${type}/${id}`);
    if (!isCurrentSeriesSideRequest(request)) return;
    closeSeriesSide();
    await openDetail(tab,id,encodeMobileRecord(record),true);
    if (Number(record.case_id) !== Number(seriesId) && Number(record.case_id) > 0) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'btn';
      button.textContent = '打开所属子案';
      button.onclick = () => openSeriesChildDetail(Number(record.case_id));
      $('drawerFoot').append(button);
    }
  } catch (error) {
    if (state.seriesWorkspace === request.workspace && state.seriesWorkspaceTab === 'overview') toast(error.message || '事项详情加载失败');
  }
}
async function openSeriesDataGap(key) {
  if (!Object.hasOwn(SERIES_DATA_GAP_LABELS,key) || !await switchSeriesWorkspaceTab('children')) return;
  state.seriesGapPreviousFilters ||= {
    seriesChildQuery: state.seriesChildQuery,
    seriesStageFilter: state.seriesStageFilter,
    seriesColumnFilters: state.seriesColumnFilters,
  };
  state.seriesGapFilter = key;
  state.seriesChildQuery = '';
  state.seriesStageFilter = '';
  state.seriesColumnFilters = {};
  state.seriesSelectedChildIds.clear();
  renderSeriesWorkspace();
  $('seriesGapClear')?.focus();
}
function clearSeriesDataGap() {
  if (state.seriesGapPreviousFilters) Object.assign(state,state.seriesGapPreviousFilters);
  state.seriesGapPreviousFilters = null;
  state.seriesGapFilter = '';
  state.seriesSelectedChildIds.clear();
  renderSeriesWorkspace();
  document.querySelector('[data-series-workspace-tab="children"]')?.focus();
}
function seriesStat(label,value,cls='',hint='') { return `<article class="series-stat ${cls}"><span>${esc(label)}</span><strong>${esc(value)}</strong>${hint?`<small class="series-paste-help">${esc(hint)}</small>`:''}</article>`; }
