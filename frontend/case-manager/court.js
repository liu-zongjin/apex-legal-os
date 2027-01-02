
// ── 智能立案（仅本地准备与官网辅助填写） ───────────────────────────────
const FILING_API = '/api/case-manager/filing-drafts';
async function loadFilingDrafts() {
  if (state.offlineMode) { state.filing.items = []; state.filing.current = null; renderFilingWorkspace(); return; }
  state.filing.loading = true;
  try {
    const data = await api(FILING_API);
    state.filing.items = data.items || [];
    const selectedId = Number(state.filing.current?.id || 0);
    const selected = state.filing.items.find(item => Number(item.id) === selectedId) || state.filing.items[0];
    if (selected) {
      state.filing.current = await api(`${FILING_API}/${Number(selected.id)}`);
      state.filing.validation = await api(`${FILING_API}/${Number(selected.id)}/validate`, { method:'POST' });
    } else { state.filing.current = null; state.filing.validation = null; }
  } catch (e) { toast(e.message || '预立案草稿加载失败'); }
  finally { state.filing.loading = false; if (activeTab === 'filing') renderFilingWorkspace(); }
}
async function selectFilingDraft(id) {
  try {
    state.filing.current = await api(`${FILING_API}/${Number(id)}`);
    state.filing.validation = await api(`${FILING_API}/${Number(id)}/validate`, { method:'POST' });
    renderFilingWorkspace();
  } catch (e) { toast(e.message || '草稿读取失败'); }
}
function filingValidationHtml(validation) {
  if (!validation) return '<div class="filing-alert warnings">正在检查材料与字段…</div>';
  const blockers = validation.blockers || [], warnings = validation.warnings || [];
  return `${blockers.length ? `<div class="filing-alert blockers"><strong>尚不能生成提交包</strong><br>${blockers.map(esc).join('；')}</div>` : '<div class="filing-alert warnings">校验通过。生成提交包后，材料版本将被锁定。</div>'}${warnings.length ? `<div class="filing-alert warnings">${warnings.map(esc).join('；')}</div>` : ''}`;
}
function renderFilingWorkspace() {
  const drafts = state.filing.items || [], current = state.filing.current;
  const list = drafts.length ? drafts.map(item => `<button class="filing-draft-row ${Number(item.id)===Number(current?.id)?'active':''}" type="button" onclick="selectFilingDraft(${Number(item.id)})"><strong>${esc(item.case_title || '未命名案件')}</strong><span>${esc(item.court_name || '未确认法院')} · ${esc(item.status_label || '')}${(item.blockers || []).length ? ` · 缺 ${item.blockers.length} 项` : ''}</span></button>`).join('') : '<div class="empty">暂无预立案草稿。请从案件详情的“智能立案”区创建。</div>';
  const detail = !current ? '<div class="filing-detail"><div class="filing-body"><h2>从本地案件开始</h2><p class="muted">创建草稿后，系统会集中核验立案要素与材料；通过一次总核对后再进入人民法院在线服务。</p></div></div>' : filingDetailHtml(current, state.filing.validation);
  $('content').innerHTML = `<div class="toolbar"><div class="filters"><strong>智能立案</strong><span class="muted">民商事一审 · 专业快通道 · 最终提交须律师在官网确认</span></div><div class="jm-actions"><button class="btn" type="button" onclick="loadFilingDrafts()">刷新状态</button></div></div><div class="filing-workspace"><aside class="filing-draft-list">${list}</aside>${detail}</div>`;
}
function filingDetailHtml(draft, validation) {
  const materials = (draft.materials || []).map(item => `<div class="filing-material"><div><strong>${esc(item.label || '材料')}</strong>${item.filename ? `<small>${esc(item.filename)}</small>` : '<small>尚未关联案件文件</small>'}</div><span class="filing-status">${item.exists ? (item.locked ? '已锁定' : '可读取') : '待补充'}</span></div>`).join('') || '<div class="muted">暂无材料</div>';
  const logs = (draft.logs || []).slice(0, 5).map(log => `<li>${esc(fmt(log.created_at) || '')}　${esc(log.summary || log.action)}</li>`).join('') || '<li>暂无操作记录</li>';
  const isReady = draft.status === 'ready', isSubmitted = draft.status === 'submitted';
  const mode = draft.representation_mode || 'lawyer_agent';
  return `<section class="filing-detail"><div class="filing-head"><div><h2>${esc(draft.case_title || '预立案')}</h2><p>一次性总核对后再进入官网。验证码、身份验证、签名和最终提交均由律师完成。</p></div><span class="filing-status">${esc(draft.status_label || '')}</span></div><div class="filing-body">${filingValidationHtml(validation)}<div class="filing-grid"><label>受诉法院<input class="input" id="filingCourt" value="${esc(draft.court_name)}" placeholder="例如：广州市中级人民法院"></label><label>案由<input class="input" id="filingCause" value="${esc(draft.cause)}" placeholder="例如：买卖合同纠纷"></label><label>立案身份<select class="input" id="filingRepresentationMode"><option value="lawyer_agent" ${mode==='lawyer_agent'?'selected':''}>律师代理</option><option value="legal_representative" ${mode==='legal_representative'?'selected':''}>法定代表人出庭</option><option value="employee_agent" ${mode==='employee_agent'?'selected':''}>公司员工代理</option><option value="self" ${mode==='self'?'selected':''}>当事人自行立案</option></select></label><label>标的额<input class="input" id="filingAmount" value="${esc(draft.claim_amount)}" placeholder="非金钱给付可留空"></label><label class="filing-check"><input id="filingCourtConfirmed" type="checkbox" ${draft.court_confirmed?'checked':''}> 已核对管辖及受诉法院</label><label class="wide">诉讼请求<textarea class="input" id="filingRequest" placeholder="请粘贴经律师确认的诉讼请求">${esc(draft.lawsuit_request)}</textarea></label><label class="filing-check wide"><input id="filingAuthorityConfirmed" type="checkbox" ${draft.authority_confirmed?'checked':''}> 已核验本次立案身份、代理权限及对应材料</label></div><div class="filing-section"><h3>提交材料</h3>${materials}<p class="muted">按立案身份集中校验起诉状、证据目录及证据、主体材料、送达地址与代理材料；来源均为案件文件。生成提交包后将记录文件哈希和版本。</p></div><div class="filing-actions"><button class="btn" type="button" onclick="saveFilingDraft()">保存并校验</button><button class="btn" type="button" onclick="refreshFilingMaterials()">刷新案件文件</button><button class="btn primary" type="button" onclick="packageFilingDraft()" ${validation?.blockers?.length ? 'disabled' : ''}>锁定提交包</button><button class="btn" type="button" onclick="openOfficialFiling()" ${isReady || isSubmitted ? '' : 'disabled'}>进入官网立案</button>${isReady ? '<button class="btn primary" type="button" onclick="markFilingSubmitted()">已在官网提交</button>' : ''}${draft.status==='supplement' || draft.status==='failed' ? '<button class="btn" type="button" onclick="reopenFilingDraft()">按补正重新准备</button>' : ''}</div><div class="filing-section"><h3>操作留痕</h3><ul class="muted">${logs}</ul></div></div></section>`;
}
function filingDraftBody() {
  return { court_name:$('filingCourt')?.value || '', cause:$('filingCause')?.value || '', claim_amount:$('filingAmount')?.value || '', lawsuit_request:$('filingRequest')?.value || '', representation_mode:$('filingRepresentationMode')?.value || 'lawyer_agent', court_confirmed:$('filingCourtConfirmed')?.checked || false, authority_confirmed:$('filingAuthorityConfirmed')?.checked || false };
}
async function saveFilingDraft() {
  const draft = state.filing.current; if (!draft) return;
  try { await api(`/api/case-manager/cases/${Number(draft.case_id)}/filing-draft`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(filingDraftBody())}); toast('已保存并重新校验'); await loadFilingDrafts(); } catch(e) { toast(e.message || '保存失败'); }
}
async function refreshFilingMaterials() { await saveFilingDraft(); }
async function packageFilingDraft() {
  const draft = state.filing.current; if (!draft) return;
  try { await saveFilingDraft(); const result = await api(`${FILING_API}/${Number(draft.id)}/package`, {method:'POST'}); toast(`已锁定 ${result.package.materials.length} 份提交材料`); await loadFilingDrafts(); } catch(e) { toast(e.message || '无法生成提交包'); }
}
function openOfficialFiling() {
  window.open('https://zxfw.court.gov.cn/zxfw/index.html', '_blank', 'noopener');
  toast('已打开官网。请按本页锁定清单完成填写、身份验证、材料复核与最终提交。');
}
async function markFilingSubmitted() {
  const draft = state.filing.current; if (!draft) return;
  if (!confirm('请确认：您已在人民法院在线服务官网完成最终提交。该操作只记录本地状态，不会向法院发送任何数据。')) return;
  const reference = window.prompt('可选：填写官网申请编号或备注，用于后续核对', '') || '';
  try { await api(`${FILING_API}/${Number(draft.id)}/mark-submitted`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({reference})}); toast('已记录提交，后续审核意见将随一张网同步回写'); await loadFilingDrafts(); } catch(e) { toast(e.message || '状态记录失败'); }
}
async function reopenFilingDraft() { const draft = state.filing.current; if (!draft) return; try { await api(`${FILING_API}/${Number(draft.id)}/reopen`, {method:'POST'}); toast('材料已解锁，请补正后重新确认'); await loadFilingDrafts(); } catch(e) { toast(e.message || '无法重新准备'); } }
async function openFilingFromCase(caseId) {
  try { const draft = await api(`/api/case-manager/cases/${Number(caseId)}/filing-draft`, {method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}); state.filing.current = draft; state.filing.validation = null; switchTab('filing'); } catch(e) { toast(e.message || '无法创建预立案草稿'); }
}

// ── 人民法院在线服务 ──────────────────────────────────────────────────
const CO_API = '/api/case-manager/court-online';
const CO_AUTOMATION_API = '/api/case-manager/judicial-automation/settings';
function courtIsEntityKind() { return state.courtOnline.kind === 'cases' || state.courtOnline.kind === 'layy' || state.courtOnline.kind === 'hearings' || state.courtOnline.kind === 'readings'; }
let courtOnlineLoadSequence = 0;
async function loadCourtOnline() {
  const requestSequence = ++courtOnlineLoadSequence;
  const co = state.courtOnline;
  const searchInput = $('courtSearch');
  const restoreSearch = searchInput && document.activeElement === searchInput
    ? { start: searchInput.selectionStart, end: searchInput.selectionEnd } : null;
  const isEntityKind = courtIsEntityKind();
  const params = new URLSearchParams({ page: String(co.page), page_size: String(co.pageSize) });
  if (co.q) params.set('q', co.q);
  if (!isEntityKind) {
    if (co.kind) params.set('kind', co.kind);
    if (co.unread) params.set('unread', 'true');
  }
  const adv = co.advSearch || {};
  if (adv.case_no) params.set('case_no', adv.case_no);
  if (adv.court) params.set('court', adv.court);
  if (adv.party) params.set('party', adv.party);
  if (co.kind === 'cases' && co.caseAjlb) params.set('ajlb', co.caseAjlb);
  if (co.kind === 'layy' && co.layyAjlb) params.set('ajlb', co.layyAjlb);
  if (co.kind === 'readings' && co.readingStatus) params.set('status', co.readingStatus);
  if (co.kind === 'readings' && co.readingRefresh) { params.set('refresh','true'); co.readingRefresh=false; }
  const endpoint = isEntityKind ? `${CO_API}/${co.kind}` : `${CO_API}/records`;
  try {
    const recordsRequest = api(`${endpoint}?${params}`);
    // Fetch the unfiltered reading count on entry, without requiring its tab to open.
    // Reuse the list request when it already carries the complete total.
    const readingCountRequest = co.kind === 'readings' && !co.q && !co.readingStatus
      ? recordsRequest
      : api(`${CO_API}/readings?page_size=1`).catch(() => null);
    const [status, records, readingCounts] = await Promise.all([
      api(`${CO_API}/status`), recordsRequest, readingCountRequest,
    ]);
    if (requestSequence !== courtOnlineLoadSequence) return;
    if (co.status?.active_account_id !== status.active_account_id) courtAdvOptions = null;
    co.status = status; co.items = records.items || []; co.total = Number(records.total || 0); co.readingWarning = records.warning || '';
    // 实体列表（案件、预约、开庭）不返回普通记录的 kind_counts；保留最近一次
    // 已知计数，避免切换标签时把待办、消息、电子送达误显示为 0。
    co.counts = { ...(co.counts || {}), ...(records.kind_counts || {}), ...(readingCounts ? {readings:Number(readingCounts.total || 0)} : {}) };
    courtUpdateStatusButton();
    const badge = $('courtOnlineBadge');
    if (badge) { badge.textContent = String(status.unread_count || 0); badge.classList.toggle('has-new', Number(status.unread_count || 0) > 0); }
    if (activeTab === 'courtOnline') {
      renderCourtOnline();
      courtUpdateStatusButton();
      courtObserveSync();
      if (restoreSearch) requestAnimationFrame(() => {
        const input = $('courtSearch'); if (!input) return;
        input.focus(); input.setSelectionRange(restoreSearch.start, restoreSearch.end);
      });
    }
  } catch (e) {
    if (requestSequence === courtOnlineLoadSequence && activeTab === 'courtOnline') {
      $('content').innerHTML = `<div class="empty">${esc(e.message || '一张网加载失败')}</div>`;
    }
  }
}
// 一张网子标签页配置：未来新增类型只需在此追加并保持后端 ALLOWED_KINDS 一致。
const courtKindTabs = [
  { value: '', label: '全部' },
  { value: 'todo', label: '待办' },
  { value: 'message', label: '消息' },
  { value: 'delivery', label: '电子送达' },
  { value: 'cases', label: '我的案件' },
  { value: 'layy', label: '立案预约' },
  { value: 'hearings', label: '开庭扫描' },
  { value: 'readings', label: '在线阅卷' },
];
const courtIcons = {
  all: 'M3 13 5.5 5h13l2.5 8v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Zm0 0h5l1.5 3h5l1.5-3h5',
  todo: 'M20 12a8.5 8.5 0 1 1-5-7.75M8 11l4 4 9-10',
  message: 'M5 5h14q2.5 0 2.5 2.5v9q0 2.5-2.5 2.5H5q-2.5 0-2.5-2.5v-9Q2.5 5 5 5ZM3 7l8 6q1 .75 2 0l8-6',
  delivery: 'M14 2.5H6.5a2 2 0 0 0-2 2v15a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V8ZM14 3v5h5M8.5 12h7m-7 4H13',
  hearings: 'M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2Zm2-2v4m10-4v4M3 10h18M7 14h2m3 0h1m3 0h1M7 17h2m3 0h1',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
  filter: 'M3 7h3m5 0h10M3 17h10m5 0h3M11 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Zm7 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z',
  settings: 'M10 2.5h4l.65 2.3 2.1 1.2 2.3-.55 2 3.5-1.65 1.7v2.7l1.65 1.7-2 3.5-2.3-.55-2.1 1.2-.65 2.3h-4l-.65-2.3-2.1-1.2-2.3.55-2-3.5 1.65-1.7v-2.7l-1.65-1.7 2-3.5 2.3.55 2.1-1.2ZM15.4 12a3.4 3.4 0 1 1-6.8 0 3.4 3.4 0 1 1 6.8 0Z',
  link: 'M9 14l6-6M7.5 10 5 12.5a4.6 4.6 0 1 0 6.5 6.5l2.5-2.5M16.5 14l2.5-2.5A4.6 4.6 0 1 0 12.5 5L10 7.5',
  external: 'M14 4h6v6m0-6-9 9m-1-8H6a2 2 0 0 0-2 2v11q0 2 2 2h11q2 0 2-2v-4',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v3q0 2 2 2h12q2 0 2-2v-3',
  archive: 'M3 4h18v5H3zM5 9v10q0 1 1 1h12q1 0 1-1V9m-9 4h4',
  read: 'M3 12l5 5L19 6',
  chat: 'M6 4h12a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3h-8l-5 3v-3a3 3 0 0 1-2-3V7a3 3 0 0 1 3-3Zm2 6h8m-8 4h5',
  detail: 'M12 21a9 9 0 1 0 0-18 9 9 0 1 0 0 18Zm0-10v5m0-9v.5',
};
function courtIcon(name) {
  const path = courtIcons[name] || CASE_DETAIL_ICONS[name];
  return `<svg class="court-icon" aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="${path}"/></svg>`;
}
function courtKindIcon(kind) {
  const names = { cases: 'case', layy: 'memo', readings: 'notes', hearings: 'hearings', todo: 'todo', message: 'message', delivery: 'delivery' };
  return courtIcon(Object.hasOwn(names, kind) ? names[kind] : 'all');
}
function courtCardSymbol(kind, unread = false) {
  return `<div class="court-symbol court-kind-badge kind-${esc(kind)}">${courtKindIcon(kind)}${unread ? '<span class="court-unread-dot" role="img" aria-label="未读" title="未读"></span>' : ''}</div>`;
}
function courtCounts(co, status) {
  return {
    ...(co.counts || {}),
    total: Number(status.record_count ?? co.counts?.total ?? 0),
    todo: Number(status.todo_count ?? co.counts?.todo ?? 0),
    message: Number(status.message_count ?? co.counts?.message ?? 0),
    delivery: Number(status.delivery_count ?? co.counts?.delivery ?? 0),
    cases: Number(status.case_count || 0),
    layy: Number(status.layy_count || 0),
    hearings: Number(status.hearing_count || 0),
  };
}
function courtNavigation(co, status, counts) {
  const tabs = courtKindTabs.map(({value, label}) => {
    const selected = co.kind === value;
    const id = value === 'cases' ? 'courtCaseAjlbMenu' : value === 'layy' ? 'courtLayyAjlbMenu' : '';
    const button = `<button type="button" class="tab ${selected ? 'active' : ''}" data-kind="${value}" aria-pressed="${selected}" ${id ? `aria-controls="${id}" aria-expanded="false"` : ''} onclick="courtSelectKind('${value}')">${courtKindIcon(value)}${label}<span class="tab-count">${Number(counts[value || 'total'] || 0)}</span></button>`;
    if (!id) return button;
    const menu = courtAjlbMenuHtml(co, status, value);
    return `<span class="court-kind-tab-wrap">${button}<div class="court-kind-hover-menu" id="${id}">${menu}</div></span>`;
  }).join('');
  return `<nav class="court-kind-tabs" id="courtKindTabs" aria-label="一张网分类">${tabs}</nav>`;
}
function courtSearchControls(co, placeholder, reading = false) {
  return `<div class="court-search-controls">
    <div class="court-query">${courtIcon('search')}<input class="input search" id="courtSearch" value="${esc(co.q)}" aria-label="${placeholder}" title="${placeholder}" placeholder="${placeholder}" autocomplete="off" oninput="courtSearchInput(this)"></div>
    ${reading ? '' : `<label class="court-unread-filter" ${courtIsEntityKind() ? 'hidden' : ''}><input type="checkbox" id="courtUnreadOnly" onchange="courtToggleUnread(this)" ${co.unread?'checked':''}>仅未读</label>
    <button class="btn court-adv-toggle" id="courtAdvToggle" aria-controls="courtAdvancedSearch" aria-expanded="false" type="button" onclick="courtToggleAdvancedSearch()">${courtIcon('filter')}高级搜索</button>`}
    <span id="courtTotalCount" class="court-result-count">共 ${esc(co.total)} 条</span>
  </div>`;
}
function courtEmpty(text) {
  return `<div class="empty court-empty">${courtIcon('all')}<span>${text}</span></div>`;
}
let courtCaseDetailId = 0;
function openCourtCaseDetail(id) {
  const old = $('courtCaseDetailModal'); if (old) old.remove();
  const modal = document.createElement('div');
  modal.className = 'court-link-modal';
  modal.id = 'courtCaseDetailModal';
  modal.setAttribute('role', 'dialog');
  modal.setAttribute('aria-modal', 'true');
  modal.setAttribute('aria-label', '官网案件详情');
  modal.innerHTML = `<section class="court-link-dialog court-case-detail-dialog">
    <div class="court-link-head">
      <div><strong>官网案件详情</strong><span>数据来源：人民法院在线服务 · “我的案件”</span></div>
      <button class="btn" type="button" onclick="closeCourtCaseDetail()">关闭</button>
    </div>
    <div class="court-dialog-body court-case-detail-body" id="courtCaseDetailBody"><div class="court-link-empty">正在加载详情…</div></div>
    <div class="court-dialog-foot">
      <span class="court-foot-hint">单击字段可复制 · 信息以人民法院在线服务官网为准</span>
      <button class="btn" type="button" id="courtCaseDetailLocalBtn" onclick="courtCaseDetailOpenLocal()" hidden>打开本地案件</button>
      <button class="btn primary" type="button" id="courtCaseDetailLinkBtn" onclick="courtCaseDetailLink()">关联案件</button>
    </div>
  </section>`;
  document.body.appendChild(modal);
  revealCourtModal();
  renderCourtCaseDetail(Number(id));
}
async function renderCourtCaseDetail(id) {
  courtCaseDetailId = Number(id);
  const body = $('courtCaseDetailBody'); if (!body) return;
  try {
    const d = await api(`${CO_API}/cases/${courtCaseDetailId}/detail`);
    if (courtCaseDetailId !== Number(d.id || 0) || !$('courtCaseDetailBody')) return;
    body.innerHTML = courtCaseDetailHtml(d);
    makeDetailFieldsCopyable(body);
    const linked = Number(d.linked_case_id || 0);
    const localBtn = $('courtCaseDetailLocalBtn');
    if (localBtn) { localBtn.hidden = !linked; localBtn.dataset.caseId = String(linked); }
    const linkBtn = $('courtCaseDetailLinkBtn');
    if (linkBtn) { linkBtn.textContent = linked ? '重新关联' : '关联案件'; linkBtn.dataset.linkedCaseId = String(linked); }
  } catch (e) {
    body.innerHTML = `<div class="court-link-empty">${esc(e.message || '详情读取失败')}</div>`;
  }
}
function courtCaseDetailHtml(d) {
  const caseRows = [
    ['案件编号', d.case_identifier],
    ['案件标识', d.case_mark],
    ['案件类别', d.case_category],
    ['业务类型', d.business_type],
    ['审理程序', d.procedure],
    ['原审案号', d.original_number],
    ['立案标的额', d.amount],
    ['开庭时间', d.hearing_at],
  ].filter(([, v]) => String(v || '').trim());
  const orgRows = [
    ['承办法院', d.current_court],
    ['移送法院', d.transfer_court],
    ['承办部门', d.department],
    ['承办法官', d.judge],
  ].filter(([, v]) => String(v || '').trim());
  const adjRows = [
    ['裁判方式', d.adjudication],
    ['立案日期', d.filing_date],
    ['结案日期', d.judgment_date],
    ['送达日期', d.served_date],
  ].filter(([, v]) => String(v || '').trim());
  const syncRows = [
    ['官网账号', d.account],
    ['官网记录时间', d.record_time],
    ['数据更新时间', d.update_date],
    ['首次同步', d.first_seen],
  ].filter(([, v]) => String(v || '').trim());
  const linked = Number(d.linked_case_id || 0);
  const linkedBanner = linked ? `<div class="court-linked-banner"><strong>已关联本地案件</strong><span>${esc(d.linked_case_title || '案件')}</span></div>` : '';
  const parties = String(d.parties || '').trim();
  const partyItems = parties ? parties.split(/[，,、;；\n]+/).map(s => s.trim()).filter(Boolean) : [];
  const partyHtml = partyItems.length ? `<section class="detail-section"><h3>当事人</h3><div class="court-party-list">${partyItems.map((p, i) => `<div class="court-party-item"><span class="court-party-index">${i + 1}</span><span>${esc(p)}</span></div>`).join('')}</div></section>` : '';
  const rawFields = d.raw_fields || [];
  const rawHtml = rawFields.length ? `<details class="court-raw-collapse"><summary><span>官网原始数据</span><span>${rawFields.length} 项</span></summary><div class="court-raw-grid">${rawFields.map(f => `<div class="court-raw-row"><dt>${esc(f.key)}</dt><dd>${esc(f.value)}</dd></div>`).join('')}</div></details>` : '';
  const main = [
    caseRows.length ? detailSection('案件信息', caseRows) : '',
    orgRows.length ? detailSection('审理组织', orgRows) : '',
    adjRows.length ? detailSection('审理与裁判', adjRows) : '',
  ].join('');
  const side = [
    linkedBanner,
    partyHtml,
    syncRows.length ? detailSection('同步信息', syncRows) : '',
  ].join('');
  const hero = `<div class="court-case-hero">
    <div class="court-case-hero-badges"><span class="court-kind-badge kind-cases">${esc(d.business_type || courtCaseAjlbLabel(d.ajlb))}</span>${courtStageBadge(d.stage)}</div>
    <div class="court-case-hero-title">${esc(d.case_name || '未命名案件')}</div>
    <div class="court-case-hero-number"><span class="court-hero-no">${esc(d.case_number || '—')}</span></div>
    ${d.cause ? `<div class="court-case-hero-cause"><span class="court-meta-label">案由</span><span>${esc(d.cause)}</span></div>` : ''}
  </div>`;
  return `${hero}<div class="court-case-detail-grid"><div class="court-case-detail-main">${main}</div><div class="court-case-detail-side">${side}</div></div>${rawHtml}`;
}
function courtCaseDetailLink() {
  const linked = Number($('courtCaseDetailLinkBtn')?.dataset?.linkedCaseId || 0);
  closeCourtCaseDetail();
  courtLinkCase(courtCaseDetailId, linked);
}
function courtCaseDetailOpenLocal() {
  const caseId = Number($('courtCaseDetailLocalBtn')?.dataset?.caseId || 0);
  if (!caseId) return;
  closeCourtCaseDetail();
  openDetail('cases', caseId);
}
function closeCourtCaseDetail() {
  const modal = $('courtCaseDetailModal');
  if (modal) modal.remove();
  courtCaseDetailId = 0;
}
let courtSyncState = null;
async function openCourtSyncPlan(caseId, courtRowId) {
  if (isOfflineReadonly() && Number(caseId)) {
    toast('同步一张网信息需要联网，请联网后重试');
    return;
  }
  const old = $('courtSyncModal'); if (old) old.remove();
  const modal = document.createElement('div');
  modal.className = 'court-link-modal';
  modal.id = 'courtSyncModal';
  modal.setAttribute('role', 'dialog');
  modal.setAttribute('aria-modal', 'true');
  modal.setAttribute('aria-label', '同步一张网信息到案件');
  modal.innerHTML = `<section class="court-link-dialog court-sync-dialog">
    <div class="court-link-head">
      <div><strong>同步一张网信息到案件</strong><span>智能检测官网案件信息，勾选后写入本地案件对应字段，请确认后再执行</span></div>
      <button class="btn" type="button" onclick="closeCourtSyncPlan()">关闭</button>
    </div>
    <div class="court-dialog-body court-sync-body" id="courtSyncBody"><div class="court-link-empty">正在智能检测可同步字段…</div></div>
    <div class="court-dialog-foot">
      <span class="court-foot-hint">信息以人民法院在线服务官网为准，确认后写入案件对应字段</span>
      <button class="btn" type="button" onclick="toggleCourtSyncAll(true)">全选</button>
      <button class="btn" type="button" onclick="toggleCourtSyncAll(false)">全不选</button>
      <button class="btn primary" type="button" id="courtSyncConfirmBtn" onclick="confirmCourtSync()">确认同步</button>
    </div>
  </section>`;
  document.body.appendChild(modal);
  revealCourtModal();
  courtSyncState = { caseId: Number(caseId), courtRowId: Number(courtRowId), plan: null };
  try {
    const plan = await api(`${CO_API}/cases/${courtRowId}/sync-plan?case_id=${caseId}`, { bypassOffline: true });
    if (!modal.isConnected) return;
    courtSyncState.plan = plan;
    renderCourtSyncPlan(plan);
  } catch (e) {
    if (modal.isConnected) {
      const body = $('courtSyncBody');
      if (body) body.innerHTML = `<div class="court-link-empty">${esc(e.message || '智能检测失败')}</div>`;
      const btn = $('courtSyncConfirmBtn');
      if (btn) btn.disabled = true;
    }
  }
}
function courtSyncActionBadge(action) {
  return {
    new: '<span class="court-sync-badge new">新增</span>',
    overwrite: '<span class="court-sync-badge overwrite">覆盖</span>',
    append: '<span class="court-sync-badge append">追加</span>',
    same: '<span class="court-sync-badge same">已一致</span>',
  }[action] || '';
}
function courtSyncDisplayText(value) {
  const text = String(value || '').trim();
  if (!text) return '';
  return text.split(/\n+/).map(s => s.trim()).filter(Boolean).join(' / ');
}
function courtSyncCurValue(f) {
  const text = courtSyncDisplayText(f.current_value);
  if (!text) return '<span class="court-sync-empty">（空）</span>';
  const raw = String(f.current_value || '');
  const long = raw.length > 56 || raw.includes('\n');
  const title = long ? ` title="${esc(raw)}"` : '';
  return `<span${title} class="court-sync-val${long ? ' court-sync-clamp' : ''}">${esc(text)}</span>`;
}
function renderCourtSyncPlan(plan) {
  const body = $('courtSyncBody'); if (!body) return;
  const cc = plan.court_case || {};
  const target = plan.target || {};
  const fields = plan.fields || [];
  const selectable = fields.filter(f => f.action !== 'same');
  const cards = fields.map(f => {
    const same = f.action === 'same';
    const checked = !same;
    const srcText = courtSyncDisplayText(f.source_value);
    return `<label class="court-sync-card${same ? ' court-sync-card-same' : ''}">
      <span class="court-sync-checkbox">${same ? '' : `<input type="checkbox" data-court-sync-field="${esc(f.key)}" ${checked ? 'checked' : ''}>`}</span>
      <span class="court-sync-card-main">
        <span class="court-sync-card-head">
          <span class="court-sync-card-title">${esc(f.label)}</span>
          ${courtSyncActionBadge(f.action)}
        </span>
        <span class="court-sync-card-pos">写入：${esc(f.target_label || '案件信息')}</span>
        <span class="court-sync-card-row"><span class="court-sync-lbl">一张网</span><span class="court-sync-val">${esc(f.source_label || '')} ${esc(srcText)}</span></span>
        <span class="court-sync-card-row"><span class="court-sync-lbl">当前值</span>${courtSyncCurValue(f)}</span>
        ${f.reason ? `<span class="court-sync-reason">${esc(f.reason)}</span>` : ''}
      </span>
    </label>`;
  }).join('');
  const targetNote = target.create_new
    ? `<div class="court-sync-target-note">本地暂无匹配案号，将为官网案号 <strong>${esc(cc.case_number || '—')}</strong> 新建一条案号记录（性质：${esc(cc.instance_label || '一审')}）</div>`
    : `<div class="court-sync-target-note">同步到案号记录：<strong>${esc([target.number_type, target.case_no].filter(Boolean).join(' · ') || '本地案号')}</strong>${target.matched_case_no ? '' : `（未精确匹配案号，使用本地${esc(cc.instance_label || '')}案号记录）`}</div>`;
  const hero = `<div class="court-case-hero">
    <div class="court-case-hero-badges"><span class="court-kind-badge kind-cases">官网案件</span><span class="court-stage-badge stage-active">判定为${esc(cc.instance_label || '一审')}案件</span></div>
    <div class="court-case-hero-title">${esc(cc.case_name || '未命名案件')}</div>
    <div class="court-case-hero-number"><span class="court-hero-no">${esc(cc.case_number || '—')}</span>${cc.procedure ? `<span class="court-meta-label">审理程序：${esc(cc.procedure)}</span>` : ''}</div>
  </div>`;
  body.innerHTML = hero + targetNote +
    `<div class="court-sync-fields">${cards || '<div class="court-link-empty">无可同步字段</div>'}</div>
    <div class="court-sync-total">共检测到 ${fields.length} 个字段，其中 <strong>${selectable.length}</strong> 个可同步，勾选后请确认</div>`;
}
function toggleCourtSyncAll(checked) {
  document.querySelectorAll('#courtSyncBody [data-court-sync-field]').forEach(el => { el.checked = checked; });
}
async function confirmCourtSync() {
  if (!courtSyncState?.plan) return;
  const fields = [...document.querySelectorAll('#courtSyncBody [data-court-sync-field]:checked')].map(el => el.dataset.courtSyncField);
  if (!fields.length) return toast('请先勾选要同步的字段');
  if (!confirm(`确定将所选 ${fields.length} 个字段从一张网同步到本地案件？\n\n${fields.map(key => {
    const field = (courtSyncState.plan.fields || []).find(f => f.key === key);
    return field ? `${field.label}：${field.source_value}` : key;
  }).join('\n')}`)) return;
  const btn = $('courtSyncConfirmBtn');
  if (btn) { btn.disabled = true; btn.textContent = '正在同步…'; }
  try {
    const result = await api(`${CO_API}/cases/${courtSyncState.courtRowId}/sync`, {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ case_id: courtSyncState.caseId, fields })
    });
    const count = Number(result.synced?.length || 0);
    toast(count ? `已同步 ${count} 个字段到案件` : '没有字段需要同步');
    const caseId = courtSyncState.caseId;
    closeCourtSyncPlan();
    if (Number(caseId)) openDetail('cases', caseId);
  } catch (e) {
    toast(e.message || '同步失败');
    if (btn) { btn.disabled = false; btn.textContent = '确认同步'; }
  }
}
function closeCourtSyncPlan() {
  const modal = $('courtSyncModal');
  if (modal) modal.remove();
  courtSyncState = null;
}
function courtStageBadge(stage) {
  const text = String(stage || '').trim();
  let cls = 'stage-default', label = text || '—';
  if (text.includes('审理')) { cls = 'stage-active'; label = '审理中'; }
  else if (text.includes('结案')) { cls = 'stage-closed'; label = '已结案'; }
  else if (text.includes('归档')) { cls = 'stage-archived'; label = '已归档'; }
  else if (text.includes('立案')) { cls = 'stage-pending'; label = '立案阶段'; }
  return `<span class="court-stage-badge ${cls}">${esc(label)}</span>`;
}
function courtDetailRow(label, value) {
  const text = String(value || '').trim();
  if (!text) return '';
  return `<span><span class="court-meta-label">${esc(label)}</span><span title="${esc(text)}">${esc(text)}</span></span>`;
}
function courtCaseCard(item) {
  const linked = Number(item.linked_case_id || 0);
  const time = fmt(item.update_date || item.filing_date) || '—';
  const title = item.case_name || item.case_number || '未命名案件';
  const metaParts = [
    `<span class="court-meta-case">${esc(item.case_number || '—')}</span>`,
    item.court_name ? `<span>${esc(item.court_name)}</span>` : '',
    item.judge ? `<span>承办 ${esc(item.judge)}</span>` : '',
    courtStageBadge(item.stage),
  ].filter(Boolean);
  const detailParts = [courtDetailRow('案由', item.cause), courtDetailRow('当事人', item.parties)].join('');
  return `<article class="court-card court-card-clickable" onclick="openCourtCaseDetail(${Number(item.id)})" title="点击查看官网案件详情">
    ${courtCardSymbol('cases')}
    <header class="court-card-head">
      <div class="court-card-title">
        <span class="court-kind-badge kind-cases">${esc(item.business_type || courtCaseAjlbLabel(item.ajlb))}</span>
        <strong title="${esc(title)}">${esc(title)}</strong>
      </div>
      <time class="court-card-time">${esc(time)}</time>
    </header>
    <div class="court-card-meta">${metaParts.join('')}</div>
    <div class="court-card-foot">
      ${detailParts ? `<div class="court-card-detail">${detailParts}</div>` : ''}
      <div class="court-card-actions">
        <button class="court-action" type="button" onclick="event.stopPropagation();openCourtCaseDetail(${Number(item.id)})">${courtIcon('detail')}查看详情</button>
        ${linked ? `<button class="court-action emphasized" onclick="event.stopPropagation();openDetail('cases', ${linked})">${courtIcon('case')}打开本地案件</button>` : ''}<button class="court-action ${linked ? '' : 'emphasized'}" onclick="event.stopPropagation();courtLinkCase(${Number(item.id)}, ${linked})">${courtIcon('link')}${linked ? '重新关联' : '关联案件'}</button></div>
    </div>
  </article>`;
}
function courtHearingCardsHtml(items) {
  const cutoff = new Date();
  cutoff.setMonth(cutoff.getMonth() - 2);
  const recent = [];
  const old = [];
  for (const item of items || []) {
    const atDate = parseDateLoose(String(item.hearing_at || ''));
    (atDate && atDate < cutoff ? old : recent).push(item);
  }
  const recentHtml = recent.map(courtHearingCard).join('');
  if (!old.length) return recentHtml;
  return `${recentHtml}
    <details class="court-hearing-collapse">
      <summary>已过去 2 个月以上的开庭（${old.length} 条）<span class="court-hearing-collapse-caret" aria-hidden="true"></span></summary>
      <div class="court-hearing-collapse-body">${old.map(courtHearingCard).join('')}</div>
    </details>`;
}
const LAYY_STATUS_TEXT = {
  '11800007-1': '待提交',
  '11800007-2': '审查合格',
  '11800007-3': '审查不通过',
  '11800007-4': '已立案',
  '11800007-5': '待审核',
  '11800007-6': '退回补充材料',
  '11800007-31': '不予立案',
  '11800007-100': '待补充材料',
  '11800007-101': '提交失败',
  '11800007-255': '申请失效',
  '11800007-500': '已撤回',
};
function courtLayyStatusText(status) {
  const s = String(status || '').trim();
  if (!s) return '';
  return LAYY_STATUS_TEXT[s] || s;
}
function courtLayyStatusClass(status) {
  const t = courtLayyStatusText(status);
  if (/^审查合格|^审查通过|^已立案/.test(t)) return 'ok';
  if (/^审查不通过|^不予立案|^申请失效|^提交失败/.test(t)) return 'err';
  if (/^待提交|^待法院审核|^待审核|^退回补充材料|^待补充材料/.test(t)) return 'pending';
  return '';
}
function courtLayyLatestAudit(item) {
  const audits = Array.isArray(item.audits) ? item.audits : [];
  return audits.length ? audits[audits.length - 1] : null;
}
function courtLayyReviewStatusText(item) {
  const latestAudit = courtLayyLatestAudit(item);
  if (latestAudit?.shjg_text || latestAudit?.shjg) return latestAudit.shjg_text || latestAudit.shjg;
  const processStatus = courtLayyStatusText(item.status);
  // “待提交”是官网申请流程码；只要已经有提交时间，它不能代表法院尚未收到材料。
  if (processStatus === '待提交' && item.submit_time) return '待法院审核';
  if (processStatus === '待审核') return '待法院审核';
  return processStatus || (item.submit_time ? '待法院审核' : '尚未提交');
}
function courtLayyDisplayTitle(item) {
  return item.case_name || item.cause || item.parties || '立案预约';
}
function courtLayyCard(item) {
  const linked = Number(item.linked_case_id || 0);
  const time = fmt(item.update_date || item.filed_date) || '—';
  const title = courtLayyDisplayTitle(item);
  const statusText = courtLayyReviewStatusText(item);
  const statusRaw = String(item.status || '').trim();
  const statusTitle = `法院审核状态：${statusText || '未知'}${statusRaw ? `；官网流程状态码 ${statusRaw}` : ''}`;
  const metaParts = [
    item.court_name ? `<span>${esc(item.court_name)}</span>` : '',
    item.case_type ? `<span>${esc(item.case_type)}</span>` : '',
    statusText ? `<span class="court-meta-status ${courtLayyStatusClass(statusText)}" title="${esc(statusTitle)}">${esc(statusText)}</span>` : '',
  ].filter(Boolean);
  const detailParts = [courtDetailRow('当事人', item.parties), courtDetailRow('案由', item.cause), courtDetailRow('审核意见', item.review_comment)].join('');
  return `<article class="court-card court-card-clickable" onclick="openCourtLayyDetail(${Number(item.id)})" title="点击查看立案预约详情">
    ${courtCardSymbol('layy')}
    <header class="court-card-head">
      <div class="court-card-title">
        <span class="court-kind-badge kind-layy">立案预约</span>
        <strong title="${esc(title)}">${esc(title)}</strong>
      </div>
      <time class="court-card-time">${esc(time)}</time>
    </header>
    <div class="court-card-meta">${metaParts.join('')}</div>
    <div class="court-card-foot">
      ${detailParts ? `<div class="court-card-detail">${detailParts}</div>` : ''}
      <div class="court-card-actions">
        <button class="court-action" type="button" onclick="event.stopPropagation();openCourtLayyDetail(${Number(item.id)})">${courtIcon('detail')}查看详情</button>
        ${linked ? `<button class="court-action emphasized" onclick="event.stopPropagation();openDetail('cases', ${linked})">${courtIcon('case')}打开本地案件</button>` : ''}<button class="court-action ${linked ? '' : 'emphasized'}" onclick="event.stopPropagation();courtLinkCase(${Number(item.id)}, ${linked})">${courtIcon('link')}${linked ? '重新关联' : '关联案件'}</button></div>
    </div>
  </article>`;
}
let courtLayyDetailId = 0;
function openCourtLayyDetail(id) {
  const item = state.courtOnline.items.find(row => Number(row.id) === Number(id));
  if (!item) return;
  courtLayyDetailId = Number(id);
  const old = $('courtLayyDetailModal'); if (old) old.remove();
  const modal = document.createElement('div');
  modal.className = 'court-link-modal';
  modal.id = 'courtLayyDetailModal';
  modal.setAttribute('role', 'dialog');
  modal.setAttribute('aria-modal', 'true');
  modal.setAttribute('aria-label', '立案预约详情');
  modal.innerHTML = `<section class="court-link-dialog court-layy-detail-dialog">
    <div class="court-link-head">
      <div><strong>立案预约详情</strong><span>数据来源：人民法院在线服务 · “我的立案”</span></div>
      <button class="btn" type="button" onclick="closeCourtLayyDetail()">关闭</button>
    </div>
    <div class="court-dialog-body court-layy-detail-body" id="courtLayyDetailBody"></div>
    <div class="court-dialog-foot">
      <span class="court-foot-hint">单击字段可复制 · 信息以人民法院在线服务官网为准</span>
      <button class="btn" type="button" id="courtLayyDetailLocalBtn" onclick="courtLayyDetailOpenLocal()" hidden>打开本地案件</button>
      <button class="btn primary" type="button" id="courtLayyDetailLinkBtn" onclick="courtLayyDetailLink()">关联案件</button>
    </div>
  </section>`;
  document.body.appendChild(modal);
  revealCourtModal();
  const body = $('courtLayyDetailBody');
  if (body) { body.innerHTML = courtLayyDetailHtml(item); makeDetailFieldsCopyable(body); }
  const linked = Number(item.linked_case_id || 0);
  const localBtn = $('courtLayyDetailLocalBtn');
  if (localBtn) { localBtn.hidden = !linked; localBtn.dataset.caseId = String(linked); }
  const linkBtn = $('courtLayyDetailLinkBtn');
  if (linkBtn) { linkBtn.textContent = linked ? '重新关联' : '关联案件'; linkBtn.dataset.linkedCaseId = String(linked); }
}
function courtLayyDetailHtml(item) {
  const statusText = courtLayyReviewStatusText(item);
  const processStatusText = courtLayyStatusText(item.status);
  const statusRaw = String(item.status || '').trim();
  const statusLabel = statusText || '—';
  const processStatusLabel = statusRaw && processStatusText !== statusRaw ? `${processStatusText}（${statusRaw}）` : processStatusText || '—';
  const baseRows = [
    ['法院', item.court_name],
    ['案件类型', item.case_type],
    ['案由', item.cause],
    ['立案方式', item.filing_method ? (String(item.filing_method) === '2' ? '网上立案' : String(item.filing_method) === '1' ? '现场立案' : String(item.filing_method)) : ''],
    ['案号', item.case_number],
    ['申请标的额', item.claim_amount],
  ].filter(([, v]) => String(v || '').trim());
  const applyRows = [
    ['申请人', item.applicant],
    ['申请时间', item.apply_time || item.filed_date],
    ['提交时间', item.submit_time],
    ['承办人', item.judge],
    ['补充材料次数', item.material_count ? `${item.material_count} 次` : ''],
    ['补充材料时间', item.material_time],
    ['撤回时间', item.withdraw_time],
    ['数据更新时间', item.update_date],
  ].filter(([, v]) => String(v || '').trim());
  const syncRows = [
    ['法院审核状态', statusLabel],
    ['官网流程状态', processStatusLabel],
    ['首次同步', item.first_seen],
  ].filter(([, v]) => String(v || '').trim());
  const requestRows = [
    ['诉讼请求', item.lawsuit_request, true],
    ['审核意见', item.review_comment, true],
  ].filter(([, v]) => String(v || '').trim());
  const audits = item.audits || [];
  const auditHtml = audits.length ? `<section class="detail-section court-layy-audits"><h3>审核记录（${audits.length} 次）</h3>${audits.map(a => {
    const rows = [
      ['审核结果', [a.shjg_text, a.shjg && a.shjg_text !== a.shjg ? `（${a.shjg}）` : ''].filter(Boolean).join(' ') || '—'],
      ['审核人', a.reviewer],
      ['审核时间', a.review_time],
      ['备注期限', a.remark_term],
      ['驳回原因', a.reject_reason],
      ['审核意见', a.review_comment, true],
    ].filter(([, v]) => String(v || '').trim());
    return `<div class="court-layy-audit">${detailListHtml(rows)}</div>`;
  }).join('')}</section>` : '';
  const linked = Number(item.linked_case_id || 0);
  const linkedBanner = linked ? `<div class="court-linked-banner"><strong>已关联本地案件</strong><span>${esc(item.linked_case_title || '案件')}</span></div>` : '';
  const hero = `<div class="court-case-hero">
    <div class="court-case-hero-badges"><span class="court-kind-badge kind-layy">立案预约</span><span class="court-kind-badge kind-cases">${esc(courtCaseAjlbLabel(item.category))}</span><span class="court-meta-status ${courtLayyStatusClass(statusText)}" title="法院审核状态">${esc(statusText || '—')}</span></div>
    <div class="court-case-hero-title">${esc(courtLayyDisplayTitle(item))}</div>
    <div class="court-case-hero-cause"><span class="court-meta-label">当事人</span><span>${esc(item.parties || '—')}</span></div>
  </div>`;
  return `${hero}${linkedBanner}
    <div class="court-case-detail-grid"><div class="court-case-detail-main">
      ${baseRows.length ? detailSection('基本信息', baseRows) : ''}
      ${applyRows.length ? detailSection('申请与办理', applyRows) : ''}
      ${requestRows.length ? detailSection('申请内容', requestRows) : ''}
      ${auditHtml}
    </div><div class="court-case-detail-side">
      ${syncRows.length ? detailSection('同步信息', syncRows) : ''}
    </div></div>`;
}
function courtLayyDetailLink() {
  const linked = Number($('courtLayyDetailLinkBtn')?.dataset?.linkedCaseId || 0);
  closeCourtLayyDetail();
  courtLinkCase(courtLayyDetailId, linked);
}
function courtLayyDetailOpenLocal() {
  const caseId = Number($('courtLayyDetailLocalBtn')?.dataset?.caseId || 0);
  if (!caseId) return;
  closeCourtLayyDetail();
  openDetail('cases', caseId);
}
function closeCourtLayyDetail() {
  const modal = $('courtLayyDetailModal');
  if (modal) modal.remove();
  courtLayyDetailId = 0;
}
function courtHearingStampHtml(at) {
  const atDate = parseDateLoose(at);
  if (!atDate) return '<span class="court-hearing-stamp is-empty">—</span>';
  const now = new Date();
  const isToday = atDate.toDateString() === now.toDateString();
  const past = atDate < now;
  const weekday = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][atDate.getDay()];
  const dateLabel = isToday ? '今天' : `${atDate.getMonth() + 1}月${atDate.getDate()}日`;
  const clock = `${String(atDate.getHours()).padStart(2, '0')}:${String(atDate.getMinutes()).padStart(2, '0')}`;
  const cls = isToday ? 'is-today' : past ? 'is-past' : '';
  return `<time class="court-hearing-stamp ${cls}" datetime="${esc(at)}" title="开庭时间：${esc(fmt(at))}">
    <span class="court-hearing-stamp-date">${esc(dateLabel)} · ${esc(weekday)}</span>
    <span class="court-hearing-stamp-clock">${esc(clock)}</span>
  </time>`;
}
function courtHearingCard(item) {
  const linked = Number(item.linked_case_id || 0);
  const added = !!Number(item.added || 0);
  const at = String(item.hearing_at || '');
  const atDate = parseDateLoose(at);
  const past = !!atDate && atDate < new Date();
  const title = item.case_name || item.case_number || '开庭通知';
  const metaParts = [
    item.case_number ? `<span class="court-meta-case">${esc(item.case_number)}</span>` : '',
    item.court_name ? `<span>${esc(item.court_name)}</span>` : '',
    item.hearing_type ? `<span>${esc(item.hearing_type)}</span>` : '',
    linked ? `<span class="court-meta-hearing-link" title="已关联 · ${esc(item.linked_case_title || '本地案件')}">已关联：${esc(item.linked_case_title || '本地案件')}</span>` : '',
    !linked && item.suggested_case_id ? `<span>建议关联：${esc(item.suggested_case_title)}</span>` : '',
  ].filter(Boolean);
  const detailParts = [courtDetailRow('开庭地点', item.location), courtDetailRow('承办人', item.judge), courtDetailRow('状态', item.status)].join('');
  const actions = [
    `<button class="court-action" type="button" onclick="event.stopPropagation();openCourtHearingDetail(${Number(item.id)})">${courtIcon('detail')}查看详情</button>`,
    linked ? `<button class="court-action emphasized" type="button" onclick="event.stopPropagation();openDetail('cases', ${linked})">${courtIcon('case')}打开本地案件</button>` : '',
    `<button class="court-action ${linked || item.suggested_case_id ? '' : 'emphasized'}" type="button" onclick="event.stopPropagation();courtLinkCase(${Number(item.id)}, ${linked})">${courtIcon('link')}${linked ? '重新关联' : '关联案件'}</button>`,
    added
      ? `<button class="court-action court-action-added" type="button" onclick="event.stopPropagation();switchTab('hearings')">已添加到开庭提醒</button>`
      : courtHearingReminderButton(item),
  ].join('');
  return `<article class="court-card court-card-clickable court-hearing-card ${past ? 'is-past' : ''}" onclick="openCourtHearingDetail(${Number(item.id)})" title="点击查看开庭扫描详情">
    ${courtCardSymbol('hearings')}
    <header class="court-card-head">
      <div class="court-card-title">
        <span class="court-kind-badge kind-hearings">开庭扫描</span>
        <strong title="${esc(title)}">${esc(title)}</strong>
      </div>
      ${courtHearingStampHtml(at)}
    </header>
    ${metaParts.length ? `<div class="court-card-meta">${metaParts.join('')}</div>` : ''}
    <div class="court-card-detail court-hearing-detail">
      <div class="court-hearing-details">${detailParts}</div>
      <div class="court-card-actions court-hearing-actions">${actions}</div>
    </div>
  </article>`;
}
function courtHearingReminderButton(item, buttonClass = 'court-action') {
  const linked = Number(item.linked_case_id || 0);
  const suggested = Number(item.suggested_case_id || 0);
  if (item.added || (!linked && !suggested)) return '';
  const emphasis = buttonClass === 'btn' ? 'primary' : 'emphasized';
  return `<button class="${buttonClass} ${linked ? '' : emphasis}" type="button" onclick="event.stopPropagation();courtAddHearingReminder(${Number(item.id)}, ${linked || suggested}, this)">${buttonClass === 'btn' ? '' : courtIcon('hearings')}${linked ? '添加到开庭提醒' : '确认关联并添加开庭'}</button>`;
}
function courtDeliveryArchiveButton(item, buttonClass = 'court-action') {
  const linked = Number(item.linked_case_id || 0);
  const suggested = Number(item.suggested_case_id || 0);
  if (item.kind !== 'delivery' || (!linked && !suggested) || (item.attachments?.length || 0) <= Number(item.case_archive_count || 0)) return '';
  return `<button class="${buttonClass} ${buttonClass === 'btn' ? 'primary' : 'emphasized'}" type="button" onclick="event.stopPropagation();courtConfirmDeliveryArchive(${Number(item.id)}, ${linked || suggested}, this)">${buttonClass === 'btn' ? '' : courtIcon('archive')}${linked ? '归档全部文书' : '确认关联并归档'}</button>`;
}
function courtCaseAjlbLabel(ajlb) {
  return ajlb === 'zx' ? '执行案件' : ajlb === 'pc' ? '破产案件' : '审判案件';
}
function courtAjlbCounts(co, status, kind) {
  if (kind === 'cases') {
    return {
      sp: Number(status.case_trial_count || 0),
      zx: Number(status.execute_case_count || 0),
      pc: Number(status.bankruptcy_case_count || 0),
    };
  }
  const counts = {
    sp: Number(status.layy_trial_count || 0),
    zx: Number(status.layy_execute_count || 0),
    pc: Number(status.layy_bankruptcy_count || 0),
  };
  if (co.kind === 'layy' && !Object.values(counts).some(Boolean)) {
    for (const item of co.items) counts[item.category === 'zx' || item.category === 'pc' ? item.category : 'sp']++;
  }
  return counts;
}
function courtAjlbMenuHtml(co, status, kind) {
  const selected = kind === 'cases' ? co.caseAjlb : co.layyAjlb;
  const select = kind === 'cases' ? 'courtSelectCaseAjlb' : 'courtSelectLayyAjlb';
  return Object.entries(courtAjlbCounts(co, status, kind)).map(([value, count]) =>
    `<button class="court-case-ajlb-item ${selected === value ? 'active' : ''}" type="button" data-ajlb="${value}" onclick="${select}('${value}')"><span>${courtCaseAjlbLabel(value)}</span><b>${count}</b></button>`).join('');
}
function courtUpdateAjlbMenu(menu, co, status) {
  const kind = menu.id === 'courtCaseAjlbMenu' ? 'cases' : 'layy';
  const selected = kind === 'cases' ? co.caseAjlb : co.layyAjlb;
  const counts = courtAjlbCounts(co, status, kind);
  for (const entry of menu.querySelectorAll('[data-ajlb]')) {
    entry.classList.toggle('active', entry.dataset.ajlb === selected);
    entry.querySelector('b').textContent = String(counts[entry.dataset.ajlb]);
  }
}
function courtSelectCaseAjlb(ajlb) {
  state.courtOnline.caseAjlb = ajlb;
  courtSelectKind('cases');
}
function courtSyncBannerHtml(sync = state.courtOnline.sync) {
  if (!sync || sync.phase === 'idle') return '';
  const phase = sync.phase === 'running' ? 'running' : sync.phase === 'success' ? 'success' : 'error';
  const title = phase === 'running' ? '正在同步一张网' : phase === 'success' ? '同步完成' : '同步失败';
  return `<div class="court-sync-banner is-${phase}" role="status" aria-live="polite"><span class="court-sync-indicator"></span><div class="court-sync-copy"><strong>${title}</strong><span>${esc(sync.message || '')}</span></div><span class="court-sync-progress" aria-hidden="true"><i></i></span></div>`;
}
function courtUpdateSyncBanner() {
  const host = $('courtSyncBanner');
  if (host) host.innerHTML = courtSyncBannerHtml();
  const syncing = state.courtOnline.sync?.phase === 'running';
  document.querySelectorAll('[data-court-sync]').forEach(button => {
    button.disabled = syncing;
    button.setAttribute('aria-busy', syncing ? 'true' : 'false');
  });
}
function courtSetSyncFeedback(phase, message) {
  state.courtOnline.sync = { phase, message };
  courtUpdateSyncBanner();
}
function courtSelectLayyAjlb(ajlb) {
  state.courtOnline.layyAjlb = ajlb;
  courtSelectKind('layy');
}
function courtRefreshZeroMenuCounts(wrap) {
  const menu = wrap && wrap.querySelector('.court-kind-hover-menu');
  if (!menu || state.offlineMode) return;
  const badges = menu.querySelectorAll('.court-case-ajlb-item b');
  if (!badges.length) return;
  const zero = Array.from(badges).every(b => b.textContent === '0');
  if (!zero) return;
  const st = state.courtOnline.status || {};
  if (!Number(menu.id === 'courtCaseAjlbMenu' ? st.case_count : st.layy_count)) return;
  // 补取子分类计数时保留已展开的菜单和焦点，不重建阅卷列表。
  const sequence = courtOnlineLoadSequence;
  api(`${CO_API}/status`, { bypassOffline: true })
    .then(status => {
      if (menu.isConnected && sequence === courtOnlineLoadSequence) courtUpdateAjlbMenu(menu, state.courtOnline, status);
    })
    .catch(() => { /* 保留现有计数，下次打开菜单再尝试。 */ });
}
function positionCourtKindHoverMenu(menu) {
  if (!menu) return;
  menu.style.left = '0px';
  const maxRight = menu.closest('.court-filter-toolbar').getBoundingClientRect().right - 8;
  const overflow = menu.getBoundingClientRect().right - maxRight;
  if (overflow > 0) menu.style.left = '-' + Math.ceil(overflow) + 'px';
}
window.addEventListener('resize', () => {
  document.querySelectorAll('#courtKindTabs .menu-open .court-kind-hover-menu')
    .forEach(positionCourtKindHoverMenu);
}, { passive: true });

function bindCourtKindHoverMenus() {
  document.querySelectorAll('#courtKindTabs .court-kind-tab-wrap').forEach(wrap => {
    if (wrap.dataset.hoverBound) return;
    wrap.dataset.hoverBound = '1';
    const menu = wrap.querySelector('.court-kind-hover-menu');
    const tab = wrap.querySelector('.tab');
    let timer = null;
    const show = () => {
      clearTimeout(timer);
      if (wrap.classList.contains('menu-open')) return;
      wrap.classList.add('menu-open');
      tab.setAttribute('aria-expanded', 'true');
      positionCourtKindHoverMenu(menu);
      courtRefreshZeroMenuCounts(wrap);
    };
    const hide = () => {
      clearTimeout(timer);
      wrap.classList.remove('menu-open');
      tab.setAttribute('aria-expanded', 'false');
    };
    wrap.addEventListener('keydown', event => {
      if (event.key === 'Escape') { tab.focus(); hide(); }
      if (event.key === 'ArrowDown' && event.target === tab) {
        event.preventDefault();
        show();
        menu.querySelector('button')?.focus();
      }
    });
    const scheduleHide = () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (!wrap.matches(':hover') && !menu.contains(document.activeElement)) hide();
      }, 180);
    };
    wrap.addEventListener('mouseenter', show);
    wrap.addEventListener('mouseleave', scheduleHide);
    wrap.addEventListener('focusin', show);
    wrap.addEventListener('focusout', event => {
      if (!wrap.contains(event.relatedTarget)) hide();
    });
    menu.addEventListener('click', hide);
  });
}
let courtOnlineDetailState = null;
function courtRecordFileExt(file) {
  return (file.extension || String(file.filename || '').split('.').pop() || 'file').toLowerCase().slice(0, 5);
}
function courtRecordFilesHtml(attachments, linked = 0) {
  return (attachments || []).map(file => {
    const ext = esc(courtRecordFileExt(file));
    return `<span class="court-file">
    <button class="court-file-name" type="button" aria-haspopup="dialog" aria-label="预览 ${esc(file.filename || '附件')}" title="点击预览 · ${esc(file.filename || '附件')}" onclick="event.stopPropagation();courtPreview(${Number(file.id)}, this)">
      <span class="court-file-ext" aria-hidden="true" data-ext="${ext}">${ext}</span>
      <span class="court-file-label">${esc(file.filename || '附件')}</span>
    </button>
    <button class="court-file-btn" type="button" title="下载 · ${esc(file.filename || '附件')}" aria-label="下载 ${esc(file.filename || '附件')}" onclick="event.stopPropagation();courtDownload(${Number(file.id)})">${courtIcon('download')}<span>下载</span></button>
    ${linked ? `<button class="court-file-btn" type="button" title="归档 · ${esc(file.filename || '附件')}" aria-label="归档 ${esc(file.filename || '附件')}" onclick="event.stopPropagation();courtArchive(${Number(file.id)},${Number(linked)})">${courtIcon('archive')}<span>归档</span></button>` : ''}
  </span>`;
  }).join('');
}
function courtRecordStatusHtml(item) {
  if (item.kind !== 'delivery') return item.unread ? '<span class="court-meta-pending">未读</span>' : '';
  if (item.delivery_status === '1') return '<span class="court-meta-pending">待签收</span>';
  if (item.delivery_status === '2') return '<span class="court-meta-done">已签收</span>';
  return '';
}
function openCourtRecordDetail(id) {
  const item = state.courtOnline.items.find(row => Number(row.id) === Number(id));
  if (!item) return;
  courtOnlineDetailState = { type: 'record', item };
  renderCourtOnlineDetail();
}
function openCourtHearingDetail(id) {
  const item = state.courtOnline.items.find(row => Number(row.id) === Number(id));
  if (!item) return;
  courtOnlineDetailState = { type: 'hearing', item };
  renderCourtOnlineDetail();
}
function closeCourtOnlineDetail() {
  $('courtOnlineDetailModal')?.remove();
  courtOnlineDetailState = null;
}
function courtOnlineDetailOpenLocal() {
  const linked = Number(courtOnlineDetailState?.item?.linked_case_id || 0);
  if (!linked) return;
  closeCourtOnlineDetail();
  openDetail('cases', linked);
}
function courtOnlineDetailLink() {
  const state = courtOnlineDetailState;
  if (!state) return;
  const linked = Number(state.item.linked_case_id || 0);
  const id = Number(state.item.id || 0);
  closeCourtOnlineDetail();
  courtLinkCase(id, linked);
}
function courtOnlineDetailMarkRead() {
  const id = Number(courtOnlineDetailState?.item?.id || 0);
  closeCourtOnlineDetail();
  if (id) courtMarkRead(id);
}
function courtRecordDetailHtml(item) {
  const kindName = { todo: '待办', message: '消息', delivery: '电子送达' }[item.kind] || '法院通知';
  const linked = Number(item.linked_case_id || 0);
  const attachments = item.attachments || [];
  const status = courtRecordStatusHtml(item);
  const infoRows = [
    ['案件', item.case_number || item.case_name],
    ['法院', item.court_name],
    ['送达状态', item.kind === 'delivery' ? (item.delivery_status === '1' ? '待签收' : item.delivery_status === '2' ? '已签收' : '') : ''],
    ['送达时间', fmt(item.published_at)],
    ['文书数量', attachments.length ? `${attachments.length} 份` : ''],
  ].filter(([, value]) => String(value || '').trim());
  const syncRows = [
    ['记录类型', kindName],
    ['最近更新', fmt(item.updated_at)],
    ['本地状态', item.unread ? '未读' : '已读'],
  ].filter(([, value]) => String(value || '').trim());
  const linkedBanner = linked ? `<div class="court-linked-banner"><strong>已关联本地案件</strong><span>${esc(item.linked_case_title || '案件')}</span></div>` : '';
  const body = String(item.content || '').trim();
  return `<div class="court-case-hero">
    <div class="court-case-hero-badges"><span class="court-kind-badge kind-${esc(item.kind || 'default')}">${esc(kindName)}</span>${status}</div>
    <div class="court-case-hero-title">${esc(item.title || kindName)}</div>
    <div class="court-case-hero-number"><span class="court-hero-no">${esc(item.case_number || item.case_name || '未标注案号')}</span></div>
    ${item.court_name ? `<div class="court-case-hero-cause"><span class="court-meta-label">受理法院</span><span>${esc(item.court_name)}</span></div>` : ''}
  </div>${linkedBanner}
  <div class="court-case-detail-grid"><div class="court-case-detail-main">
    <section class="detail-section"><h3>通知内容</h3><div class="court-record-detail-content">${esc(body || '本条记录未返回可展示的正文内容。')}</div></section>
    ${attachments.length ? `<section class="detail-section court-record-detail-files"><h3>附件（${attachments.length}）</h3><div class="court-card-files">${courtRecordFilesHtml(attachments, linked)}</div></section>` : ''}
  </div><div class="court-case-detail-side">
    ${infoRows.length ? detailSection('基本信息', infoRows) : ''}
    ${syncRows.length ? detailSection('同步信息', syncRows) : ''}
  </div></div>`;
}
function courtHearingDetailHtml(item) {
  const linked = Number(item.linked_case_id || 0);
  const infoRows = [
    ['案号', item.case_number], ['法院', item.court_name], ['开庭类型', item.hearing_type],
    ['开庭时间', fmt(item.hearing_at)], ['开庭地点', item.location], ['承办人', item.judge], ['状态', item.status],
  ].filter(([, value]) => String(value || '').trim());
  const syncRows = [['最近更新', fmt(item.updated_at)], ['本地开庭提醒', Number(item.added || 0) ? '已添加' : '未添加']]
    .filter(([, value]) => String(value || '').trim());
  const linkedBanner = linked ? `<div class="court-linked-banner"><strong>已关联本地案件</strong><span>${esc(item.linked_case_title || '案件')}</span></div>` : '';
  return `<div class="court-case-hero">
    <div class="court-case-hero-badges"><span class="court-kind-badge kind-hearings">开庭扫描</span></div>
    <div class="court-case-hero-title">${esc(item.case_name || item.case_number || '开庭通知')}</div>
    <div class="court-case-hero-number"><span class="court-hero-no">${esc(fmt(item.hearing_at) || '待补充开庭时间')}</span></div>
    ${item.location ? `<div class="court-case-hero-cause"><span class="court-meta-label">开庭地点</span><span>${esc(item.location)}</span></div>` : ''}
  </div>${linkedBanner}
  <div class="court-case-detail-grid"><div class="court-case-detail-main">${infoRows.length ? detailSection('开庭信息', infoRows) : ''}</div><div class="court-case-detail-side">${syncRows.length ? detailSection('同步信息', syncRows) : ''}</div></div>`;
}
function renderCourtOnlineDetail() {
  const state = courtOnlineDetailState;
  if (!state) return;
  const item = state.item;
  const isHearing = state.type === 'hearing';
  const linked = Number(item.linked_case_id || 0);
  const old = $('courtOnlineDetailModal'); if (old) old.remove();
  const modal = document.createElement('div');
  modal.className = 'court-link-modal'; modal.id = 'courtOnlineDetailModal';
  modal.setAttribute('role', 'dialog'); modal.setAttribute('aria-modal', 'true');
  modal.setAttribute('aria-label', isHearing ? '开庭扫描详情' : '法院记录详情');
  modal.innerHTML = `<section class="court-link-dialog court-case-detail-dialog court-record-detail-dialog">
    <div class="court-link-head"><div><strong>${isHearing ? '开庭扫描详情' : '法院记录详情'}</strong><span>数据来源：人民法院在线服务</span></div><button class="btn" type="button" onclick="closeCourtOnlineDetail()">关闭</button></div>
    <div class="court-dialog-body court-case-detail-body">${isHearing ? courtHearingDetailHtml(item) : courtRecordDetailHtml(item)}</div>
    <div class="court-dialog-foot"><span class="court-foot-hint">信息以人民法院在线服务官网为准</span>
      ${!isHearing && item.unread ? `<button class="btn" type="button" onclick="courtOnlineDetailMarkRead()">标为已读</button>` : ''}
      ${item.chat_available && !isHearing ? `<button class="btn" type="button" onclick="closeCourtOnlineDetail();courtLoadChat(${Number(item.id)})">查看私信</button>` : ''}
      ${linked ? `<button class="btn" type="button" onclick="courtOnlineDetailOpenLocal()">打开本地案件</button>` : ''}
      ${!linked && item.suggested_case_id ? `<span class="court-foot-hint">建议关联：${esc(item.suggested_case_title)}</span>` : ''}
      ${isHearing ? courtHearingReminderButton(item, 'btn') : courtDeliveryArchiveButton(item, 'btn')}
      <button class="btn ${linked || item.suggested_case_id ? '' : 'primary'}" type="button" onclick="courtOnlineDetailLink()">${linked ? '重新关联' : '关联案件'}</button>
    </div></section>`;
  document.body.appendChild(modal);
  revealCourtModal();
}
function renderCourtOnline() {
  const co = state.courtOnline, status = co.status || {};
  if (co.kind === 'readings') { renderCourtReadings(co, status); return; }
  const isEntityKind = courtIsEntityKind();
  const kindLabel = { todo: '待办', message: '消息', delivery: '电子送达' };
  const counts = courtCounts(co, status);
  const records = !co.items.length
    ? courtEmpty(co.q || (!isEntityKind && co.unread) || Object.values(co.advSearch || {}).some(Boolean) ? '未找到符合筛选条件的记录' : '暂无记录，登录后可点击「同步」。')
    : co.kind === 'hearings' ? courtHearingCardsHtml(co.items)
    : co.kind === 'cases' ? co.items.map(courtCaseCard).join('')
    : co.kind === 'layy' ? co.items.map(courtLayyCard).join('')
    : co.items.map(courtRecordCard).join('');
  function courtRecordCard(item) {
    const attachments = item.attachments || [];
    const bodyText = item.content || (attachments.length ? '' : '暂无可展示的内容');
    const title = item.title || (item.kind === 'delivery' ? '电子送达' : '法院通知');
    const caseText = item.case_number || item.case_name || '';
    const linked = Number(item.linked_case_id || 0);
    const kindName = kindLabel[item.kind] || '法院通知';
    const deliveryPending = item.kind === 'delivery' && item.delivery_status === '1';
    const deliveryDone = item.kind === 'delivery' && item.delivery_status === '2';
    const metaParts = [];
    if (caseText) metaParts.push(`<span class="court-meta-case">${esc(caseText)}</span>`);
    if (item.court_name) metaParts.push(`<span>${esc(item.court_name)}</span>`);
    if (linked) metaParts.push(`<button class="court-meta-link" title="已关联 · ${esc(item.linked_case_title || '案件')}" onclick="event.stopPropagation();openDetail('cases', ${linked})">${courtIcon('link')}<span>已关联：${esc(item.linked_case_title || '案件')}</span></button>`);
    if (!linked && item.suggested_case_id) metaParts.push(`<span>建议关联：${esc(item.suggested_case_title)}</span>`);
    const metaLine = metaParts.length ? `<div class="court-card-meta">${metaParts.join('')}</div>` : '';
    const actionsHtml = [
      `<button class="court-action" type="button" onclick="event.stopPropagation();openCourtRecordDetail(${Number(item.id)})">${courtIcon('detail')}查看详情</button>`,
      item.unread ? `<button class="court-action" type="button" onclick="event.stopPropagation();courtMarkRead(${Number(item.id)})">${courtIcon('read')}标为已读</button>` : '',
      item.case_space_url ? `<button class="court-action" type="button" onclick="event.stopPropagation();courtOpenSpace(${Number(item.id)})">${courtIcon('external')}打开案件空间</button>` : '',
      item.chat_available ? `<button class="court-action" type="button" onclick="event.stopPropagation();courtLoadChat(${Number(item.id)})">${courtIcon('chat')}查看私信</button>` : '',
      `<button class="court-action ${linked || item.suggested_case_id ? '' : 'emphasized'}" type="button" onclick="event.stopPropagation();courtLinkCase(${Number(item.id)}, ${linked})">${courtIcon('link')}${linked ? '重新关联' : '关联案件'}</button>`,
      courtDeliveryArchiveButton(item),
      attachments.length ? `<button class="court-action" type="button" onclick="event.stopPropagation();courtDownloadAll(${Number(item.id)})">${courtIcon('download')}下载全部（${attachments.length}）</button>` : '',
    ].join('');
    return `<article id="court-record-${Number(item.id)}" class="court-card court-card-clickable court-record-card ${item.unread ? 'is-new' : ''}" onclick="openCourtRecordDetail(${Number(item.id)})" title="点击查看详情">
      ${courtCardSymbol(item.kind || 'default', item.unread)}
      <header class="court-card-head">
        <div class="court-card-title">
          <strong title="${esc(title)}">${esc(title)}</strong>
          <span class="court-kind-badge kind-${esc(item.kind || 'default')}">${esc(kindName)}</span>
          ${deliveryPending ? '<span class="court-meta-pending">待签收</span>' : ''}
          ${deliveryDone ? '<span class="court-meta-done">已签收</span>' : ''}
          ${item.case_archive_count ? `<span class="court-meta-linked">已归档 ${Number(item.case_archive_count)} 份</span>` : ''}
        </div>
        <time class="court-card-time">${esc(fmt(item.published_at) || '—')}</time>
      </header>
      ${bodyText ? `<p class="court-card-body" title="${esc(bodyText)}">${esc(bodyText)}</p>` : ''}
      ${attachments.length ? `<div class="court-card-files">${courtRecordFilesHtml(attachments, linked)}</div>` : ''}
      <div class="court-card-foot">${metaLine}<div class="court-card-actions">${actionsHtml}</div></div>
    </article>`;
  }
  const searchPlaceholder = co.kind === 'cases' ? '搜索案号、案件名称、法院、法官或当事人'
    : co.kind === 'layy' ? '搜索法院、案件类型、当事人、案由或审核意见'
    : co.kind === 'hearings' ? '搜索案号、案件名称、法院、开庭类型或地点'
    : '搜索案件名称、案号、法院或内容';
  const listHost = $('courtOnlineListHost');
  if (!listHost) {
    $('content').innerHTML = `<div class="toolbar court-filter-toolbar">
      ${courtNavigation(co, status, counts)}
      <div class="court-service-toolbar">
        ${courtSearchControls(co, searchPlaceholder)}
        <div class="court-status-actions">
          <div class="court-status-wrap" id="courtStatusWrap" onkeydown="if(event.key==='Escape'){closeCourtStatusMenu();$('courtStatusBtn').focus()}"><button class="court-status-btn" id="courtStatusBtn" type="button" aria-controls="courtStatusMenu" onclick="courtToggleStatusMenu(event)" aria-haspopup="true" aria-expanded="false"><span class="court-status-dot" id="courtStatusDot"></span><span id="courtStatusBtnText">正在读取状态…</span><svg class="court-status-caret" width="10" height="10" viewBox="0 0 16 16" aria-hidden="true"><path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></button>
          <div class="court-status-menu" id="courtStatusMenu" role="menu" aria-label="法院在线状态" hidden><div class="court-status-menu-head"><strong>法院在线状态</strong><span class="court-status-menu-detail" id="csStatusDetail">—</span></div>
            <dl class="court-status-rows"><dt id="csComponentsTitle" hidden>本机组件</dt><dd id="csComponents" hidden></dd><dt>登录会话</dt><dd id="csSession">—</dd><dt>最近同步</dt><dd id="csLastSync">—</dd><dt>未读 / 待签收</dt><dd id="csUnread">—</dd><dt>同步间隔</dt><dd id="csInterval">—</dd></dl>
            <div class="court-status-menu-actions"><button class="btn" type="button" data-court-sync onclick="closeCourtStatusMenu();courtSync()">立即同步</button><button class="btn" type="button" onclick="closeCourtStatusMenu();courtLogout()">退出登录</button><button class="btn primary" type="button" onclick="closeCourtStatusMenu();openCourtSettings()">设置</button></div></div></div>
          <button class="btn court-open-service-btn" id="courtOpenServiceBtn" title="打开法院诉讼服务网" aria-label="打开法院诉讼服务网" onclick="courtLogin()">${courtIcon('external')}<span>法院诉讼服务网</span></button>
        </div>
        <div class="court-tools">
          <button class="btn" title="自动关联" aria-label="自动关联" onclick="courtAutoLink()">${courtIcon('link')}<span>自动关联</span></button>
          <button class="btn" title="打开文书文件夹" aria-label="打开文书文件夹" onclick="courtOpenDownloadDirectory()">${courtIcon('folder')}<span>文书文件夹</span></button>
          <button class="btn" title="设置" aria-label="设置" onclick="openCourtSettings()">${courtIcon('settings')}<span>设置</span></button>
          <button class="btn" title="日志" aria-label="日志" onclick="openCourtLogs()">${courtIcon('history')}<span>日志</span></button>
          <button class="btn primary" data-court-sync onclick="courtSync()" title="立即同步" aria-label="立即同步">${courtIcon('sync')}<span>同步</span></button>
        </div>
      </div>
      <div class="court-adv-panel" id="courtAdvancedSearch" inert><div class="court-adv-panel-inner">
        <span class="court-as-field"><input class="input" id="coAsCaseNo" value="${esc(co.advSearch?.case_no || '')}" placeholder="案号，如（2023）京01民初1号" autocomplete="off" onfocus="courtAdvDropOpen('case_no', this)" oninput="courtAdvDropFilter('case_no', this)" onkeydown="courtAdvDropKey(event, 'case_no')"><div class="court-as-drop" id="coAsCaseNoDrop" hidden></div></span>
        <span class="court-as-field"><input class="input" id="coAsCourt" value="${esc(co.advSearch?.court || '')}" placeholder="法院名称，如北京市第一中级人民法院" autocomplete="off" onfocus="courtAdvDropOpen('court', this)" oninput="courtAdvDropFilter('court', this)" onkeydown="courtAdvDropKey(event, 'court')"><div class="court-as-drop" id="coAsCourtDrop" hidden></div></span>
        <span class="court-as-field"><input class="input" id="coAsParty" value="${esc(co.advSearch?.party || '')}" placeholder="当事人名称" autocomplete="off" onfocus="courtAdvDropOpen('party', this)" oninput="courtAdvDropFilter('party', this)" onkeydown="courtAdvDropKey(event, 'party')"><div class="court-as-drop" id="coAsPartyDrop" hidden></div></span>
        <button class="btn primary" type="button" onclick="courtApplyAdvancedSearch()">查询</button><button class="btn" type="button" onclick="courtResetAdvancedSearch()">重置</button></div></div>
    </div>
    <div class="court-sync-banner-wrap" id="courtSyncBanner">${courtSyncBannerHtml()}</div>
    <div class="record-list court-online-list" id="courtOnlineListHost" data-kind="${esc(co.kind)}">${records}</div>`;
  } else {
    const total = $('courtTotalCount'); if (total) total.textContent = `共 ${co.total} 条`;
    document.querySelectorAll('#courtKindTabs .tab').forEach(btn => {
      const value = btn.dataset.kind || '';
      btn.classList.toggle('active', value === co.kind);
      btn.setAttribute('aria-pressed', String(value === co.kind));
      const badge = btn.querySelector('.tab-count');
      if (badge) badge.textContent = String(counts[value === '' ? 'total' : value] ?? 0);
    });
    document.querySelectorAll('#courtKindTabs .court-kind-hover-menu').forEach(menu => courtUpdateAjlbMenu(menu, co, status));
    const searchBox = $('courtSearch');
    if (searchBox) {
      searchBox.placeholder = searchBox.title = searchPlaceholder;
      searchBox.setAttribute('aria-label', searchPlaceholder);
    }
    const unreadBox = $('courtUnreadOnly'); if (unreadBox && unreadBox.checked !== co.unread) unreadBox.checked = co.unread;
    if (unreadBox) unreadBox.closest('label')?.toggleAttribute('hidden', isEntityKind);
    if (listHost.dataset.kind !== co.kind) listHost.scrollTop = 0;
    listHost.dataset.kind = co.kind;
    listHost.innerHTML = records;
  }
  bindCourtKindHoverMenus();
  courtUpdateSyncBanner();
  if (co.focusRecordId) {
    const target = $(`court-record-${Number(co.focusRecordId)}`);
    if (target) { target.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth', block: 'center' }); target.classList.add('is-new'); co.focusRecordId = 0; }
  }
}
function courtSelectKind(kind) { state.courtOnline.kind = kind; state.courtOnline.page = 1; loadCourtOnline(); }
function courtStatusPlain(status) {
  if (!status) return '';
  if (status.needs_personal_verification) return '需要本人验证';
  if (status.login_in_progress) return '正在登录法院官网…';
  if (status.session_active) return status.session_logged_in_at ? `已登录 · ${fmt(status.session_logged_in_at)}` : '已登录';
  return status.credentials_configured ? '未登录' : '尚未配置登录';
}
function courtStatusDotClass(status) {
  if (!status) return '';
  if (status.login_in_progress) return 'pending';
  if (status.session_active) return 'active';
  return 'error';
}
function courtUpdateStatusButton() {
  const btn = $('courtStatusBtn'); if (!btn) return;
  const status = state.courtOnline.status || {};
  const dot = $('courtStatusDot'); if (dot) dot.className = `court-status-dot ${courtStatusDotClass(status)}`;
  const text = $('courtStatusBtnText');
  if (text) {
    btn.title = courtStatusPlain(status) || '正在读取状态…';
    text.textContent = status.session_active && !status.login_in_progress ? '已登录' : btn.title;
  }
  const detail = $('csStatusDetail'); if (detail) detail.textContent = courtStatusPlain(status) || '—';
  const set = (id, v) => { const el = $(id); if (el) el.textContent = v; };
  const showComponents = typeof status.components_ready === 'boolean';
  for (const id of ['csComponentsTitle','csComponents']) if ($(id)) $(id).hidden = !showComponents;
  if (showComponents) set('csComponents', status.components_ready ? '组件就绪' : '请在工作台查看准备进度或点击「修复一张网」');
  set('csSession', status.needs_personal_verification ? '需要本人验证' : status.login_in_progress ? '正在登录' : status.session_active
    ? `已登录${status.session_logged_in_at ? ` · ${fmt(status.session_logged_in_at)}` : ''}`
    : (status.credentials_configured ? '未登录，请打开法院诉讼服务网' : '尚未配置登录信息'));
  set('csLastSync', status.last_sync_at ? fmt(status.last_sync_at) : '尚未同步');
  set('csUnread', String(status.unread_count ?? 0));
  set('csInterval', status.sync_interval_minutes ? `${status.sync_interval_minutes} 分钟` : '—');
  const rows = document.querySelector('#courtStatusMenu .court-status-rows');
  const accounts = Array.isArray(status.accounts) ? status.accounts : [];
  const activeAccount = accounts.find(item => item.active) || null;
  if (rows && !$('csAccount')) {
    rows.insertAdjacentHTML('afterbegin', '<dt>当前账号</dt><dd id="csAccount">—</dd>');
  }
  set('csAccount', activeAccount?.label || status.account || '尚未配置');
  const actions = document.querySelector('#courtStatusMenu .court-status-menu-actions');
  if (actions && !$('courtSwitchAccountBtn')) {
    const button = document.createElement('button');
    button.className = 'btn'; button.type = 'button'; button.id = 'courtSwitchAccountBtn';
    button.textContent = '切换账号'; button.onclick = () => courtToggleAccountPicker();
    button.setAttribute('aria-controls', 'courtAccountPicker');
    button.setAttribute('aria-expanded', 'false');
    actions.prepend(button);
    const picker = document.createElement('div');
    picker.className = 'court-account-picker'; picker.id = 'courtAccountPicker'; picker.hidden = true;
    actions.parentElement.insertBefore(picker, actions);
  }
  const picker = $('courtAccountPicker');
  if (picker && !picker.contains(document.activeElement)) {
    picker.innerHTML = `<button class="court-account-option court-add-account" type="button" onclick="openCourtSettings(true)">＋ 新增账号</button>${courtAccountOptions(accounts)}`;
  }
  // 显示用户已发起的登录过程。手动收起后，本轮登录期间保持收起。
  if (status.login_in_progress) {
    if (!$('courtLoginFloat') && !courtLoginController.suppressed) courtOpenLoginFloat();
  } else {
    courtLoginController.suppressed = false;
  }
}
function courtToggleStatusMenu(event) {
  event.stopPropagation();
  const menu = $('courtStatusMenu'); const btn = $('courtStatusBtn');
  if (!menu) return;
  const open = menu.hidden;
  menu.hidden = !open;
  btn?.setAttribute('aria-expanded', String(open));
  if (open) courtRefreshLoginStatus();
}
async function courtRefreshLoginStatus() {
  if (activeTab !== 'courtOnline' || state.offlineMode || !$('courtStatusBtn')) return;
  const sequence = courtOnlineLoadSequence;
  const previous = state.courtOnline.status;
  try {
    const status = await api(`${CO_API}/status`, {bypassOffline:true});
    if (sequence !== courtOnlineLoadSequence || previous !== state.courtOnline.status || activeTab !== 'courtOnline') return;
    if (previous?.active_account_id && status.active_account_id !== previous.active_account_id) {
      courtResetAccountView(status);
      await loadCourtOnline();
      return;
    }
    state.courtOnline.status = status;
    courtUpdateStatusButton();
  } catch (e) {
    if (sequence === courtOnlineLoadSequence && previous === state.courtOnline.status && $('courtStatusBtnText')) {
      $('courtStatusBtnText').textContent = '状态待确认';
      $('courtStatusDot').className = 'court-status-dot';
      $('csStatusDetail').textContent = $('csSession').textContent = '暂时无法确认登录状态';
    }
  }
}
window.addEventListener('focus', () => {
  if (document.visibilityState === 'visible') courtRefreshLoginStatus();
});
function closeCourtStatusMenu() {
  const menu = $('courtStatusMenu'); const btn = $('courtStatusBtn');
  if (menu) menu.hidden = true;
  if ($('courtAccountPicker')) $('courtAccountPicker').hidden = true;
  $('courtSwitchAccountBtn')?.setAttribute('aria-expanded', 'false');
  btn?.setAttribute('aria-expanded', 'false');
}
function courtAccountOptions(accounts) {
  return accounts.map(item => `<button class="court-account-option ${item.active ? 'active' : ''}" type="button"
    data-account-id="${esc(item.id)}" ${item.active ? 'disabled' : ''} onclick="courtSwitchAccount(this.dataset.accountId)">
    <span>${esc(item.label)}</span><small>${item.active ? '当前使用' : (item.credentials_configured ? '切换至此账号' : '未配置密码')}</small></button>`).join('');
}
function courtToggleAccountPicker(id = 'courtAccountPicker') {
  const picker = $(id);
  if (!picker) return;
  picker.hidden = !picker.hidden;
  document.querySelector(`[aria-controls="${id}"]`)?.setAttribute('aria-expanded', String(!picker.hidden));
}
function courtResetAccountView(status) {
  ++courtOnlineLoadSequence;
  clearTimeout(window._courtSearchTimer);
  courtAdvOptions = null;
  courtCloseLoginFloat();
  closeCourtStatusMenu();
  closeCourtSettings();
  Object.assign(state.courtOnline, {
    status, page: 1, q: '', advSearch: {case_no:'', court:'', party:''}, counts: {}, items: [], total: 0,
    focusRecordId: 0, sync: { phase: 'idle', message: '' },
  });
  // Rebuild the toolbar too, so the previous account's search and records disappear together.
  if (activeTab === 'courtOnline') $('content').replaceChildren();
}
async function courtSwitchAccount(accountId) {
  if (!accountId || accountId === state.courtOnline.status?.active_account_id) return;
  const modal = $('courtSettingsModal');
  if (modal && [...modal.querySelectorAll('input')].some(el => el.type === 'checkbox'
      ? el.checked !== el.defaultChecked : el.value !== el.defaultValue)
      && !await ApexDownloads.confirmAction('切换账号？', '尚未保存的设置会丢失。', '继续切换')) return;
  try {
    const result = await api(`${CO_API}/accounts/switch`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({account_id:accountId})});
    courtResetAccountView(result);
    toast(`已切换至 ${result.account || '所选账号'}`);
    await loadCourtOnline();
  } catch (e) { toast(e.message || '账号切换失败'); }
}
document.addEventListener('click', (event) => {
  const wrap = $('courtStatusWrap');
  if (wrap && !wrap.contains(event.target)) closeCourtStatusMenu();
});
function courtSearchInput(input) {
  state.courtOnline.q = input.value;
  state.courtOnline.page = 1;
  clearTimeout(window._courtSearchTimer);
  window._courtSearchTimer = setTimeout(loadCourtOnline, 350);
}
function courtToggleUnread(checkbox) { state.courtOnline.unread = checkbox.checked; state.courtOnline.page = 1; loadCourtOnline(); }
function courtToggleAdvancedSearch() {
  const panel = $('courtAdvancedSearch');
  if (!panel) return;
  const open = !panel.classList.contains('open');
  panel.classList.toggle('open', open);
  panel.inert = !open;
  $('courtAdvToggle')?.setAttribute('aria-expanded', String(open));
  $('courtAdvToggle')?.classList.toggle('active', open);
  if (open) $('coAsCaseNo')?.focus({ preventScroll: true });
  else courtAdvDropCloseAll();
}
function courtApplyAdvancedSearch() {
  state.courtOnline.advSearch = {
    case_no: ($('coAsCaseNo')?.value || '').trim(),
    court: ($('coAsCourt')?.value || '').trim(),
    party: ($('coAsParty')?.value || '').trim(),
  };
  state.courtOnline.page = 1;
  loadCourtOnline();
}
function courtResetAdvancedSearch() {
  state.courtOnline.advSearch = { case_no: '', court: '', party: '' };
  ['coAsCaseNo', 'coAsCourt', 'coAsParty'].forEach(id => { const el = $(id); if (el) el.value = ''; });
  state.courtOnline.page = 1;
  loadCourtOnline();
}
const courtAsDropMap = { case_no: 'coAsCaseNoDrop', court: 'coAsCourtDrop', party: 'coAsPartyDrop' };
let courtAdvOptions = null;
let courtAdvDropIndex = -1;
async function courtLoadAdvOptions(force) {
  if (courtAdvOptions && !force) return courtAdvOptions;
  const accountId = state.courtOnline.status?.active_account_id;
  const options = await api(`${CO_API}/search-options`).catch(() => ({ case_no: [], court: [], party: [] }));
  if (accountId !== state.courtOnline.status?.active_account_id) return null;
  courtAdvOptions = options;
  return courtAdvOptions;
}
function courtAdvDropEl(field) { return $(courtAsDropMap[field]); }
function courtAdvDropClose(field) { const el = courtAdvDropEl(field); if (el) el.hidden = true; }
function courtAdvDropCloseAll() { Object.values(courtAsDropMap).forEach(id => { const el = $(id); if (el) el.hidden = true; }); courtAdvDropIndex = -1; }
function courtAdvDropOpen(field, input) {
  if (!$('courtAdvancedSearch')?.classList.contains('open')) return;
  courtAdvDropCloseAll();
  courtLoadAdvOptions().then(() => {
    if (document.activeElement === input) courtAdvDropRender(field, input);
  });
}
function courtAdvDropRender(field, input) {
  const list = courtAdvOptions?.[field] || [];
  const kw = (input.value || '').trim().toLowerCase();
  const matched = kw ? list.filter(v => v.toLowerCase().includes(kw)) : list;
  const drop = courtAdvDropEl(field);
  if (!drop) return;
  courtAdvDropIndex = -1;
  if (!matched.length) {
    drop.innerHTML = '<div class="court-as-empty">无匹配项，可直接输入后点击查询</div>';
    drop.hidden = false;
    return;
  }
  const shown = matched.slice(0, 60);
  drop.innerHTML = shown.map(v => `<div class="court-as-item" data-v="${esc(v)}" onmousedown="event.preventDefault();courtAdvDropPick('${field}', this.dataset.v)">${esc(v)}</div>`).join('')
    + (matched.length > shown.length ? `<div class="court-as-more">共 ${matched.length} 项，输入关键字进一步筛选</div>` : '');
  drop.hidden = false;
}
function courtAdvDropFilter(field, input) { courtAdvDropRender(field, input); }
function courtAdvDropPick(field, value) {
  const input = $(courtAsDropMap[field].replace('Drop', ''));
  if (input) { input.value = value; input.focus(); }
  courtAdvDropClose(field);
}
function courtAdvDropKey(event, field) {
  if (event.key === 'Escape') { courtAdvDropClose(field); return; }
  const drop = courtAdvDropEl(field);
  if (!drop || drop.hidden) {
    if (event.key === 'Enter') { event.preventDefault(); courtApplyAdvancedSearch(); }
    return;
  }
  const items = drop.querySelectorAll('.court-as-item');
  if (event.key === 'Enter') {
    event.preventDefault();
    if (items[courtAdvDropIndex]) courtAdvDropPick(field, items[courtAdvDropIndex].dataset.v);
    else courtApplyAdvancedSearch();
    return;
  }
  if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
  event.preventDefault();
  items.forEach((el, i) => el.classList.toggle('hover', i === courtAdvDropIndex));
  const dir = event.key === 'ArrowDown' ? 1 : -1;
  courtAdvDropIndex = courtAdvDropIndex < 0 ? (dir > 0 ? 0 : items.length - 1) : (courtAdvDropIndex + dir + items.length) % items.length;
  items[courtAdvDropIndex]?.scrollIntoView({ block: 'nearest' });
  items.forEach((el, i) => el.classList.toggle('hover', i === courtAdvDropIndex));
}
document.addEventListener('mousedown', (event) => {
  if (!event.target.closest('.court-as-field')) courtAdvDropCloseAll();
});
async function courtAutoLink() { try { const r = await api(`${CO_API}/auto-link`, {method:'POST'}); toast(r.linked ? `已按案号自动关联 ${r.linked} 条法院记录` : '未发现可自动关联的记录'); await loadCourtOnline(); } catch(e) { toast(e.message || '自动关联失败'); } }
let courtSyncObserver = null;
async function courtObserveSync(initial = null) {
  if (courtSyncObserver || activeTab !== 'courtOnline' || state.offlineMode) return;
  courtSyncObserver = (async () => {
    try {
      let status = initial || await api(`${CO_API}/sync/status`, { bypassOffline: true });
      if (!status.running && !initial && state.courtOnline.sync?.phase !== 'running') return;
      while (status.running && activeTab === 'courtOnline') {
        courtSetSyncFeedback('running', status.stage || '正在同步一张网…');
        await new Promise(resolve => window.setTimeout(resolve, 1500));
        if (activeTab !== 'courtOnline') return;
        status = await api(`${CO_API}/sync/status`, { bypassOffline: true });
      }
      if (status.running) return;
      const result = status.result || {};
      const message = result.message || (result.needs_login ? '会话不存在，请打开法院诉讼服务网登录' : `已完成${result.added ? `，发现 ${result.added} 条新记录` : ''}${result.removed ? `，移除 ${result.removed} 条已删除记录` : ''}`);
      courtSetSyncFeedback(result.ok === false ? 'error' : 'success', message);
      toast(result.ok === false ? message : `同步完成：${message}`);
      await loadCourtOnline();
      window.setTimeout(() => {
        if (state.courtOnline.sync?.message === message) courtSetSyncFeedback('idle', '');
      }, 5200);
    } catch (e) {
      courtSetSyncFeedback('error', e.message || '无法查询同步进度');
    } finally {
      courtSyncObserver = null;
    }
  })();
  await courtSyncObserver;
}
async function courtSync() {
  if (state.courtOnline.sync?.phase === 'running') return;
  courtSetSyncFeedback('running', '正在启动同步…');
  try {
    const status = await api(`${CO_API}/sync/start`, {method:'POST'});
    await courtObserveSync(status);
  } catch (e) {
    const message = e.message || '同步失败，请稍后重试';
    courtSetSyncFeedback('error', message);
    toast(message);
  }
}
// The shared login component is also used by automated filing.
const courtLoginController = window.StellaCourtLogin.create({
  api, toast, escapeHtml: esc, getStatus: () => state.courtOnline.status,
  onSuccess: () => loadCourtOnline()
});
function courtOpenLoginFloat() { return courtLoginController.open(); }
function courtCloseLoginFloat(manual) { return courtLoginController.close(manual); }
function courtRevealLoginWindow() { return courtLoginController.reveal(); }
function courtLoginRetry() { return courtLoginController.retry(); }
async function courtLogin() {
  await courtRefreshLoginStatus();
  return courtLoginController.login();
}
async function courtLogout() {
  if (!confirm('确定退出法院官网登录吗？\n已保存的账号密码会保留，仅结束当前登录会话；需要时重新登录即可。')) return;
  try {
    await api(`${CO_API}/logout`, { method: 'POST' });
    toast('已退出法院官网登录');
  } catch (e) { toast(e.message || '退出登录失败'); }
  await loadCourtOnline();
}
async function courtMarkRead(id) { try { await api(`${CO_API}/records/${id}/read`, {method:'POST'}); await loadCourtOnline(); } catch(e) { toast(e.message || '操作失败'); } }
function courtSetAddingAccount(adding) {
  const modal = $('courtSettingsModal');
  const account = $('coAccount'), password = $('coPassword');
  const current = account.defaultValue;
  modal.dataset.adding = adding ? '1' : '0';
  account.readOnly = Boolean(current) && !adding;
  account.value = adding ? '' : current;
  account.placeholder = adding ? '输入新账号' : '输入法院账号';
  password.value = '';
  password.placeholder = adding || !current ? '输入法院密码' : '留空则不修改';
  $('coAccountTitle').textContent = adding ? '新增法院账号' : current ? `已保存 ${modal.dataset.count} 个账号` : '添加首个法院账号';
  $('coAddAccount').textContent = adding ? '返回当前账号' : '＋ 新增账号';
  $('coSwitchAccount').hidden = adding || Number(modal.dataset.count) < 2;
  $('coSwitchAccount').setAttribute('aria-expanded', 'false');
  $('coAccounts').hidden = true;
  $('coClearAccount').hidden = adding || !current;
  $('coSaveSettings').textContent = adding ? '保存并切换' : '保存设置';
  $('coAccountHint').textContent = adding ? '保留原账号。切换时将暂停原账号的阅卷下载，结束当前登录和同步任务。' : '各账号共用同步、下载和 OCR 设置';
  if (adding) account.focus();
}
async function courtSaveSettings() {
  const modal = $('courtSettingsModal');
  const account = $('coAccount').readOnly ? '' : $('coAccount').value.trim(), password = $('coPassword').value.trim();
  const save = $('coSaveSettings');
  const adding = modal.dataset.adding === '1' || (!$('coAccount').readOnly && !!(account || password));
  if (adding) {
    if (!account || !password) {
      $('coAccountHint').textContent = '请填写法院账号和密码';
      $(account ? 'coPassword' : 'coAccount').focus();
      return;
    }
    if (state.courtOnline.status?.accounts?.some(item => item.label === account)) {
      $('coAccountHint').textContent = '该账号已保存，请返回后切换账号';
      $('coAccount').select();
      return;
    }
  }
  const automation = $('coAutomationOptions');
  const updated = {};
  for (const input of automation?.querySelectorAll('input[data-automation-key]') || []) {
    if (!input.disabled && input.checked !== input.defaultChecked) updated[input.dataset.automationKey] = input.checked;
  }
  save.disabled = true;
  try {
    const result = await api(`${CO_API}/settings`, {method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify({
      expected_account_id: modal.dataset.activeId, account, password, add_account: adding,
      baidu_api_key: $('coBaiduKey').value, baidu_secret_key: $('coBaiduSecret').value,
      sync_interval_minutes: Number($('coInterval').value || 5), ocr_enabled: $('coOcr').checked, enabled: true,
    })});
    const changed = result.active_account_id !== modal.dataset.activeId;
    if (changed) courtResetAccountView(result);
    else closeCourtSettings();
    let message = changed ? '已保存并切换账号，请打开法院诉讼服务网登录' : '设置已保存';
    if (Object.keys(updated).length) {
      try {
        await api(CO_AUTOMATION_API, {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify(updated)});
      } catch (e) { message += '。案件自动化设置保存失败，请重试'; }
    }
    toast(message);
    await loadCourtOnline();
  } catch(e) {
    if (modal.isConnected) $('coAccountHint').textContent = e.message || '保存失败';
    else toast(e.message || '保存失败');
  } finally { save.disabled = false; }
}
async function courtChooseDownloadDirectory() { try { const r = await api(`${CO_API}/download-directory/select`, {method:'POST'}); if (r.cancelled) return; toast('已更新文书下载目录'); await loadCourtOnline(); } catch(e) { toast(e.message || '选择目录失败'); } }
async function courtOpenDownloadDirectory() { try { await api(`${CO_API}/download-directory/open`, {method:'POST'}); } catch(e) { toast(e.message || '无法打开文件夹'); } }
async function courtClearCredentials() {
  const modal = $('courtSettingsModal');
  const detail = Number(modal.dataset.count) > 1 ? '其他账号和共用的 OCR 密钥会保留。' : '这是最后一个账号，已保存的 OCR 密钥也会清除。';
  if (!await ApexDownloads.confirmAction('清除当前账号的凭据和会话？', detail, '确认清除')) return;
  try {
    await api(`${CO_API}/credentials?expected_account_id=${encodeURIComponent(modal.dataset.activeId)}`, {method:'DELETE'});
    courtResetAccountView(null);
    toast('已清除当前账号凭据');
    await loadCourtOnline();
  } catch(e) { toast(e.message || '清除失败'); }
}
function openCourtSettings(adding = false) {
  const status = state.courtOnline.status || {};
  const accounts = status.accounts || [];
  closeCourtStatusMenu(); closeCourtSettings(); closeCourtLogs();
  document.body.insertAdjacentHTML('beforeend', `
    <div class="court-link-modal" id="courtSettingsModal" data-count="${accounts.length}" data-active-id="${esc(status.active_account_id || 'legacy')}" role="dialog" aria-modal="true" aria-label="登录、同步与下载设置">
      <section class="court-link-dialog court-settings-dialog">
        <div class="court-link-head">
          <div><strong>登录、同步与下载设置</strong><span>账号、密码与 OCR 密钥仅加密保存在本机</span></div>
          <button class="btn" type="button" onclick="closeCourtSettings()">关闭</button>
        </div>
        <div class="court-dialog-body">
          <div class="court-account-bar">
            <strong id="coAccountTitle"></strong>
            <button class="btn" id="coSwitchAccount" type="button" aria-controls="coAccounts" aria-expanded="false" onclick="courtToggleAccountPicker('coAccounts')">切换账号</button>
            <button class="btn court-add-account" id="coAddAccount" type="button" onclick="courtSetAddingAccount($('courtSettingsModal').dataset.adding !== '1')" ${status.account ? '' : 'hidden'}></button>
          </div>
          <div id="coAccounts" class="court-account-picker" hidden>${courtAccountOptions(accounts)}</div>
          <div class="court-settings-grid">
            <label>法院账号<input class="input" id="coAccount" autocomplete="username" value="${esc(status.account || '')}"></label>
            <label>法院密码<input class="input" id="coPassword" type="password" autocomplete="current-password"></label>
          </div>
          <div class="court-settings-note">登录时优先在本机识别验证码。若识别失败且已配置百度密钥，将使用百度 OCR。会话过期后，请点「法院诉讼服务网」重新登录。</div>
          <div class="court-settings-grid">
            <label>百度 API Key（可选兜底）<input class="input" id="coBaiduKey" placeholder="留空则仅用本机识别"></label>
            <label>百度 Secret Key（可选兜底）<input class="input" id="coBaiduSecret" type="password" placeholder="留空则仅用本机识别"></label>
            <label>同步间隔（分钟）<input class="input" id="coInterval" type="number" min="1" max="1440" value="${Number(status.sync_interval_minutes || 5)}"></label>
            <label>文书下载目录<div class="jm-actions"><input class="input" id="coDownloadDir" value="${esc(status.download_directory || 'Stella 默认法院文书目录')}" readonly><button class="btn" onclick="courtChooseDownloadDirectory()">选择目录</button><button class="btn" onclick="courtOpenDownloadDirectory()">打开文件夹</button></div></label>
            <label class="court-settings-check"><input type="checkbox" id="coOcr" ${status.ocr_enabled?'checked':''}> 自动 OCR 验证码</label>
          </div>
          <div class="court-settings-note" id="coAutomationOptions" aria-live="polite">正在读取案件自动化设置…</div>
        </div>
        <div class="court-dialog-foot">
          <span class="court-foot-hint" id="coAccountHint" role="status"></span>
          <button class="btn danger" type="button" id="coClearAccount" onclick="courtClearCredentials()">清除当前账号</button>
          <button class="btn" type="button" onclick="closeCourtSettings()">取消</button>
          <button class="btn primary" type="button" id="coSaveSettings" onclick="courtSaveSettings()">保存设置</button>
        </div>
      </section>
    </div>`);
  courtSetAddingAccount(adding && !!status.account);
  revealCourtModal($('coAccount').readOnly ? 'coAddAccount' : 'coAccount');
  const options = $('coAutomationOptions');
  api(CO_AUTOMATION_API, {bypassOffline:true}).then(settings => {
    if (!options?.isConnected) return;
    options.innerHTML = `<div class="court-settings-grid">
      <label class="court-settings-check"><input type="checkbox" data-automation-key="court_hearings" ${settings.court_hearings ? 'checked' : ''}> 自动关联案件并添加开庭提醒</label>
      <label class="court-settings-check"><input type="checkbox" data-automation-key="court_deliveries" ${settings.court_deliveries ? 'checked' : ''}> 自动关联案件并下载归档电子送达</label>
    </div><span>关闭后仍会推荐关联案件，可在记录上确认并添加或归档。</span>`;
  }).catch(() => { if (options?.isConnected) options.textContent = '暂时无法读取案件自动化设置'; });
}

async function openCourtLoginSetup() {
  if (!state.courtOnline.status) state.courtOnline.status = await api(`${CO_API}/status`);
  openCourtSettings();
}
function closeCourtSettings() { $('courtSettingsModal')?.remove(); }
function openCourtLogs() {
  closeCourtLogs(); closeCourtSettings();
  document.body.insertAdjacentHTML('beforeend', `
    <div class="court-link-modal" id="courtLogsModal" role="dialog" aria-modal="true" aria-label="同步日志">
      <section class="court-link-dialog court-logs-dialog">
        <div class="court-link-head">
          <div><strong>同步日志</strong><span>最近一次的法院官网同步与文书下载记录</span></div>
          <button class="btn" type="button" onclick="closeCourtLogs()">关闭</button>
        </div>
        <div class="court-dialog-body court-dialog-list" id="courtLogs"><div class="court-link-empty">正在加载…</div></div>
        <div class="court-dialog-foot">
          <span class="court-foot-hint">仅保留最近若干条记录</span>
          <button class="btn" type="button" onclick="courtLoadLogs()">刷新</button>
          <button class="btn primary" type="button" onclick="closeCourtLogs()">关闭</button>
        </div>
      </section>
    </div>`);
  courtLoadLogs();
  revealCourtModal();
}
function closeCourtLogs() { $('courtLogsModal')?.remove(); }
async function courtLoadLogs() { try { const r = await api(`${CO_API}/logs`); const host = $('courtLogs'); if (host) { host.innerHTML = (r.items || []).length ? (r.items || []).map(item => { const level = esc(String(item.level || 'info').toLowerCase()); return `<div class="court-log-item"><div class="court-log-head"><span class="court-log-level ${level}">${level === 'error' ? '错误' : level === 'warn' || level === 'warning' ? '警告' : '信息'}</span><span class="court-log-time">${esc(fmt(item.created_at) || '')}</span></div><div class="court-log-msg">${esc(item.message || '')}</div></div>`; }).join('') : '<div class="court-link-empty">暂无日志</div>'; void host.offsetWidth; } } catch(e) { const host = $('courtLogs'); if (host) { host.innerHTML = `<div class="court-link-empty">${esc(e.message || '日志读取失败')}</div>`; void host.offsetWidth; } } }
async function courtDownload(id) { try { await ApexDownloads.court({kind:'attachment',id}); toast('下载已开始，可查看右下角实时进度'); } catch(e) { toast(e.message || '下载未开始'); } }
async function courtDownloadAll(id) { try { await ApexDownloads.court({kind:'record',id}); toast('全部附件下载已开始，可在下载中心查看逐个文件和案件'); } catch(e) { toast(e.message || '下载未开始'); } }
function courtPreview(id, trigger) {
  ApexAttachmentPreview.open({
    trigger, name: trigger.querySelector('.court-file-label').textContent,
    url: `${CO_API}/attachments/${id}/preview`, download: () => courtDownload(id)
  });
}
async function courtArchive(id, caseId) { try { const r = await api(`${CO_API}/attachments/${id}/archive`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({case_id:caseId})}); toast(`已归档至 ${r.path}`); } catch(e) { toast(e.message || '归档失败'); } }
function courtLinkTarget() {
  const kind = state.courtOnline.kind;
  if (kind === 'cases') return 'cases';
  if (kind === 'hearings') return 'hearings';
  if (kind === 'readings') return 'readings';
  return 'records';
}
async function courtLinkCase(recordId, current) {
  closeCourtLinkModal();
  state.courtOnline.linkingRecordId = Number(recordId); state.courtOnline.linkCaseQuery = '';
  const targetLabel = courtLinkTarget() === 'hearings' ? '开庭扫描记录' : '官网记录';
  document.body.insertAdjacentHTML('beforeend', `
    <div class="court-link-modal" id="courtLinkModal" role="dialog" aria-modal="true" aria-label="关联案件">
      <section class="court-link-dialog">
        <div class="court-link-head">
          <div><strong>关联案件</strong><span>为${targetLabel}匹配案件管理系统中的对应案件</span></div>
          <button class="btn" type="button" onclick="closeCourtLinkModal()">关闭</button>
        </div>
        <div class="court-link-search">
          <input class="input" id="courtLinkCaseSearch" placeholder="输入案件名称、案号或当事人搜索" autocomplete="off">
        </div>
        <div class="court-link-list" id="courtLinkCaseResults" role="listbox"></div>
        <div class="court-link-foot">支持定向检索：案号:（2023）京01民初1号 · 法院:北京 · 当事人:示七某；从待选案件中选择一条完成关联。</div>
      </section>
    </div>`);
  revealCourtModal();
  setTimeout(() => $('courtLinkCaseSearch')?.focus(), 0);
  const picker = ApexCasePicker.attach({ input: $('courtLinkCaseSearch'), menu: $('courtLinkCaseResults'), request: api, inline: true, value: current,
    onSelect: item => courtConfirmCaseLink(Number(item.id)) });
  await picker.open();
}
function revealCourtModal(focusId) {
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const modal = document.querySelector('.court-link-modal:not(.show)');
    if (modal) {
      modal.classList.add('show');
      if (focusId) modal.querySelector('#' + focusId)?.focus();
    }
  }));
}
function closeCourtLinkModal() {
  const modal = $('courtLinkModal');
  if (modal) modal.remove();
  state.courtOnline.linkingRecordId = 0;
}
async function courtConfirmCaseLink(caseId) {
  try {
    const target = courtLinkTarget();
    await api(`${CO_API}/${target}/${state.courtOnline.linkingRecordId}/case`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({case_id:Number(caseId)})});
    closeCourtLinkModal(); toast('已关联案件'); await loadCourtOnline();
  } catch(e) { toast(e.message || '关联失败'); }
}
async function courtAddHearingReminder(id, caseId, button) {
  if (button) button.disabled = true;
  try {
    const result = await api(`${CO_API}/hearings/${id}/reminder`, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({case_id:caseId}),
    });
    closeCourtOnlineDetail();
    toast(result.created ? '已添加到开庭提醒' : '开庭提醒已存在');
    await loadCourtOnline();
  } catch(e) { toast(e.message || '添加失败'); }
  finally { if (button) button.disabled = false; }
}
const courtDeliveryArchives = new Set();
async function courtConfirmDeliveryArchive(id, caseId, button) {
  if (courtDeliveryArchives.has(id)) return;
  courtDeliveryArchives.add(id);
  const label = button.textContent;
  button.disabled = true;
  button.textContent = '正在归档…';
  try {
    const result = await api(`${CO_API}/records/${id}/archive-all`, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({case_id:caseId}),
    });
    closeCourtOnlineDetail();
    const error = result.results?.find(item => !item.ok)?.error;
    toast(result.failed ? `已归档 ${result.saved} 份，${result.failed} 份待处理${error ? `。${error}` : ''}` : `已归档 ${result.saved} 份送达文书`);
  } catch(e) { toast(e.message || '归档失败'); }
  finally {
    courtDeliveryArchives.delete(id);
    button.disabled = false;
    button.textContent = label;
    if (activeTab === 'courtOnline') await loadCourtOnline();
  }
}
function courtOpenSpace(id) { const item = state.courtOnline.items.find(row => Number(row.id)===Number(id)); if (item?.case_space_url) window.open(item.case_space_url, '_blank', 'noopener'); }
async function courtLoadChat(id) { try { const r = await api(`${CO_API}/records/${id}/chat`, {method:'POST'}); const lines = (r.items || []).map(item => { if(typeof item==='string') return esc(item); const text=esc(item.content||item.msg||item.text||JSON.stringify(item)); const fileUrl=item.url||item.fileUrl||item.previewUrl||item.downloadUrl||''; const fileName=esc(item.fileName||item.filename||item.name||'预览附件'); return `${text}${fileUrl?`<div><a class="btn" target="_blank" rel="noopener" href="${CO_API}/chat-file-preview?url=${encodeURIComponent(fileUrl)}">${fileName}</a></div>`:''}`; }).join('<hr>') || esc(r.message || '暂无可读取的私信'); $('drawerTitle').textContent='法院私信'; $('drawerBody').innerHTML=`<section class="detail-section"><div class="full-value">${lines}</div></section>`; $('drawerFoot').innerHTML='<button class="btn" onclick="closeEditor()">关闭</button>'; $('drawerMask').classList.add('show');$('drawer').classList.add('show','detail-mode'); } catch(e) { toast(e.message || '私信读取失败'); } }
