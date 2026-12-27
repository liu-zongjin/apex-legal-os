function beginSeriesSideRequest() {
  const sequence = state.seriesSideLoadSequence = (state.seriesSideLoadSequence || 0) + 1;
  return { workspace: state.seriesWorkspace, sequence };
}
function isCurrentSeriesSideRequest(request) {
  return Boolean(request.workspace) && state.seriesWorkspace === request.workspace
    && state.seriesSideLoadSequence === request.sequence;
}
function closeSeriesSide(){
  const restoreActions=state.seriesSideSession?.publicFields && state.seriesSideSession.workspace===state.seriesWorkspace;
  state.seriesSideLoadSequence = (state.seriesSideLoadSequence || 0) + 1;
  state.seriesSideSession = null;
  $('seriesSide').classList.remove('show','series-child-detail-overlay');
  $('seriesSide').setAttribute('aria-hidden','true');
  if (restoreActions && $('seriesWorkspaceActions')) renderSeriesWorkspaceActions(state.seriesWorkspace,state.seriesWorkspaceTab,isOfflineReadonly());
}
function openSeriesChildLedger(childId){ const id=Number(childId||0); if(!id)return toast('当前子案无法打开案件台账'); openCaseResearchShortcut(id,'ledger'); }
function showSeriesSide(title,subtitle,body,foot=''){
  state.seriesSideLoadSequence = (state.seriesSideLoadSequence || 0) + 1;
  state.seriesSideSession = { workspace: state.seriesWorkspace, saving: false };
  const side = $('seriesSide');
  $('seriesSideTitle').textContent=title;$('seriesSideSubtitle').textContent=subtitle||'';$('seriesSideBody').innerHTML=body;$('seriesSideFoot').innerHTML=foot;
  side.classList.toggle('series-child-detail-overlay', Number(state.editing?.seriesDetailMappingSeriesId || 0) > 0);
  side.classList.add('show');side.setAttribute('aria-hidden','false');activateSeriesLookups($('seriesSideBody'));
}
async function detailMappingSeriesData(){
  const seriesId = Number(state.editing?.seriesDetailMappingSeriesId || 0);
  if (!seriesId) return null;
  if (Number(state.seriesWorkspace?.id || 0) !== seriesId && !isOfflineReadonly()) {
    state.seriesWorkspace = decorateSeriesWorkspaceChildren(await api(`/api/case-manager/series/${seriesId}`));
  }
  return state.seriesWorkspace;
}
function detailMappingTarget(key){ return SERIES_DETAIL_MAPPING_TARGETS.find(item => item.key === key); }
function renderSeriesDetailMappingPanel(){
  const series = state.seriesWorkspace;
  const draft = state.seriesDetailMappingDraft || {};
  const columns = currentSeriesColumns().filter(column => column.field_type !== 'readonly' && column.source !== 'derived');
  const mappings = seriesDetailMappings(series);
  const sourceOptions = columns.map(column => `<button class="series-detail-mapping-option ${draft.sourceKey===column.key?'selected':''}" type="button" aria-pressed="${draft.sourceKey===column.key}" onclick="selectSeriesDetailMappingSource('${esc(column.key)}')"><span>${esc(column.label)}</span><small>主表列</small></button>`).join('') || '<div class="empty">暂无可映射的主表列</div>';
  const targetOptions = SERIES_DETAIL_MAPPING_TARGETS.map(target => `<button class="series-detail-mapping-option ${draft.targetKey===target.key?'selected':''}" type="button" aria-pressed="${draft.targetKey===target.key}" onclick="selectSeriesDetailMappingTarget('${target.key}')"><span>${esc(target.label)}</span><small>${esc(target.section)}</small></button>`).join('');
  const selectedSource = seriesDetailMappingColumn(draft.sourceKey, series)?.label || '选择主表列';
  const selectedTarget = detailMappingTarget(draft.targetKey)?.label || '选择详情字段';
  const mappingRows = mappings.map(mapping => {
    const source = seriesDetailMappingColumn(mapping.source_key, series)?.label || mapping.source_key;
    const target = detailMappingTarget(mapping.target_key);
    return `<div class="series-detail-mapping-row"><strong title="${esc(source)}">${esc(source)}</strong><span class="mapping-arrow" aria-hidden="true">→</span><strong title="${esc(target?.section || '')} · ${esc(target?.label || mapping.target_key)}">${esc(target?.section || '')} · ${esc(target?.label || mapping.target_key)}</strong><button class="series-detail-mapping-remove" type="button" aria-label="删除映射" title="删除映射" onclick="removeSeriesDetailMapping('${esc(mapping.source_key)}','${esc(mapping.target_key)}')"><i class="apex-close-icon-sm" aria-hidden="true"></i></button></div>`;
  }).join('') || '<div class="empty">尚未建立映射。详情页将只显示子案本身已录入的信息。</div>';
  $('seriesSideBody').innerHTML = `<p class="series-detail-mapping-intro">依次点击左侧主表列和右侧详情字段，再建立映射。联系人组和案件备忘映射后，详情页可勾选要显示的内容，主表相应列只显示勾选结果；如果只有一组联系人，则默认显示该组。规则会应用到本系列的全部子案。</p><div class="series-detail-mapping-grid"><section class="series-detail-mapping-column"><h3>1. 选择主表列</h3><div class="series-detail-mapping-options">${sourceOptions}</div></section><section class="series-detail-mapping-column"><h3>2. 映射到详情字段</h3><div class="series-detail-mapping-options">${targetOptions}</div></section></div><div class="series-detail-mapping-cta"><strong>${esc(selectedSource)}</strong><span class="mapping-arrow" aria-hidden="true">→</span><strong>${esc(selectedTarget)}</strong><button class="btn primary" type="button" onclick="addSeriesDetailMapping()" ${draft.sourceKey&&draft.targetKey?'':'disabled'}>建立映射</button></div><section class="series-detail-block"><h3>已建立的映射</h3><div class="series-detail-mapping-list">${mappingRows}</div></section>`;
}
async function openSeriesDetailMappingPanel(){
  if (!requireOnlineAction()) return;
  showSeriesSide('主表字段映射','正在读取本系列的主表字段…','<div class="empty">正在加载字段映射设置…</div>');
  try {
    const series = await detailMappingSeriesData();
    if (!series) return toast('未找到所属系列案');
    state.seriesDetailMappingDraft = {sourceKey:'',targetKey:''};
    showSeriesSide('主表字段映射','选择一个主表列，并指定它在普通案件详情页中的显示位置。','');
    renderSeriesDetailMappingPanel();
  } catch (e) { toast(e.message || '无法读取字段映射'); }
}
function selectSeriesDetailMappingSource(key){ state.seriesDetailMappingDraft.sourceKey = key; renderSeriesDetailMappingPanel(); }
function selectSeriesDetailMappingTarget(key){ state.seriesDetailMappingDraft.targetKey = key; renderSeriesDetailMappingPanel(); }
async function persistSeriesDetailMappings(mappings){
  try {
    const seriesId = Number(state.seriesWorkspace?.id || 0);
    const data = await api(`/api/case-manager/series/${seriesId}/detail-field-mappings`, {method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({mappings})});
    state.seriesWorkspace.profile.detail_field_mappings = data.mappings || [];
    decorateSeriesWorkspaceChildren(state.seriesWorkspace);
    if (state.seriesWorkspaceTab === 'children') renderSeriesChildTable();
    await refreshSeriesMappedDetailPreview();
    return true;
  } catch (e) { toast(e.message || '字段映射保存失败'); return false; }
}
async function refreshSeriesMappedDetailPreview(){
  const item = state.editing?.item;
  const seriesId = Number(state.editing?.seriesDetailMappingSeriesId || 0);
  if (!item?.id || !seriesId || isOfflineReadonly()) return;
  const child = await api(`/api/case-manager/series/${seriesId}/children/${item.id}`);
  state.editing.item = applySeriesDetailMappings(child, state.seriesWorkspace);
  renderCaseDetailBody(state.editing.item);
  loadCaseAutomationPanel(Number(item.id));
}
async function addSeriesDetailMapping(){
  const {sourceKey,targetKey} = state.seriesDetailMappingDraft || {};
  if (!sourceKey || !targetKey) return;
  const existing = seriesDetailMappings();
  if (existing.some(item => item.source_key===sourceKey && item.target_key===targetKey)) return toast('该映射已存在');
  if (await persistSeriesDetailMappings([...existing,{source_key:sourceKey,target_key:targetKey}])) {
    state.seriesDetailMappingDraft = {sourceKey:'',targetKey:''};
    renderSeriesDetailMappingPanel();
    toast('字段映射已建立');
  }
}
async function removeSeriesDetailMapping(sourceKey,targetKey){
  const mappings = seriesDetailMappings().filter(item => item.source_key!==sourceKey || item.target_key!==targetKey);
  if (await persistSeriesDetailMappings(mappings)) { renderSeriesDetailMappingPanel(); toast('字段映射已删除'); }
}
async function openSeriesChildDetail(childId){
  if (globalThis.StellaOfflineView?.openOfflineCase(childId)) return;
  const request = beginSeriesSideRequest();
  const series = request.workspace;
  if (!series?.id) return;
  try {
    const sid = Number(series?.id || 0);
    const [child, context] = isOfflineReadonly()
      ? [(series.children || []).find(item => Number(item.id) === Number(childId)), series]
      : await Promise.all([
        api(`/api/case-manager/series/${sid}/children/${childId}`),
        series.profile ? series : readSeriesWorkspaceTab(sid,'public'),
      ]);
    if (!isCurrentSeriesSideRequest(request) || !child) return;
    closeSeriesSide();
    if (!series.profile && context?.profile) state.seriesWorkspace = context;
    openCaseDetailDrawer(applySeriesDetailMappings(child, context), sid);
  } catch(e) { if (isCurrentSeriesSideRequest(request)) toast(e.message); }
}
function seriesDetailBlock(title,text){return `<section class="series-detail-block"><h3>${esc(title)}</h3><p>${esc(text||'')}</p></section>`;}
function seriesDetailBlockHtml(title,html){return `<section class="series-detail-block"><h3>${esc(title)}</h3><div>${html||''}</div></section>`;}
function editSeriesTemplate(){return openSeriesPublicFieldEditor('all');}
function cancelSeriesPublicEdit(){cancelSeriesPublicInlineEdit();}
function saveSeriesTemplate(){return saveSeriesPublicField('all');}
const CHILD_CLAIM_MODE_LABELS={inherit:'沿用共同请求',replace:'替换共同请求',supplement:'补充共同请求',exclude:'本案不提出',add:'新增本案请求'};
const CHILD_MILESTONE_STATUS_LABELS={planned:'计划中',completed:'已完成',cancelled:'已取消'};
function childCommonClaimOptions(selected){const claims=state.seriesWorkspace?.common_claims||[];return `<option value="">不关联共同请求</option>${claims.map((claim,index)=>{const label=[claim.claim_code||`共同请求${index+1}`,claim.claim_text].filter(Boolean).join(' · ');return `<option value="${Number(claim.id)||''}" ${Number(selected)===Number(claim.id)?'selected':''}>${esc(label)}</option>`;}).join('')}`;}
function childClaimRowHtml(claim={}){const mode=claim.claim_mode||'add';return `<article class="series-subrecord" data-child-claim-row><div class="series-subrecord-toolbar"><select class="input" data-claim-mode>${Object.entries(CHILD_CLAIM_MODE_LABELS).map(([value,label])=>`<option value="${value}" ${mode===value?'selected':''}>${label}</option>`).join('')}</select><select class="input" data-claim-parent title="选择要替换、补充或排除的系列共同请求">${childCommonClaimOptions(claim.parent_claim_id)}</select><button class="btn danger" type="button" onclick="removeChildSubrecord(this,'claim')">删除</button></div><div class="series-subrecord-grid"><input class="input" data-claim-code value="${esc(claim.claim_code||'')}" placeholder="请求编号（可不填）"><input class="input" data-claim-amount value="${esc(claim.amount_text||'')}" inputmode="decimal" placeholder="请求金额（可不填）"><textarea class="input wide" data-claim-text placeholder="本案的请求内容">${esc(claim.claim_text||'')}</textarea><select class="input" data-claim-currency><option value="CNY" ${(claim.currency||'CNY')==='CNY'?'selected':''}>人民币 CNY</option><option value="USD" ${claim.currency==='USD'?'selected':''}>美元 USD</option><option value="HKD" ${claim.currency==='HKD'?'selected':''}>港币 HKD</option><option value="EUR" ${claim.currency==='EUR'?'selected':''}>欧元 EUR</option></select><input class="input" data-claim-calculation value="${esc(claim.calculation_basis||'')}" placeholder="金额计算方法"><input class="input wide" data-claim-legal value="${esc(claim.legal_basis||'')}" placeholder="法律或合同依据"><textarea class="input wide" data-claim-notes placeholder="备注（可不填）">${esc(claim.notes||'')}</textarea></div></article>`;}
function childClaimEditorHtml(items=[]){return `<section class="series-subrecord-section"><div class="series-subrecord-head"><div><h4>本案请求</h4><div class="series-paste-help">默认沿用系列的共同请求。只有这个子案需要新增、替换、补充或排除请求时，才在这里添加。</div></div><button class="btn" type="button" onclick="addChildClaimRow()">＋ 添加本案请求</button></div><div class="series-subrecord-list" id="childClaimsList">${items.length?items.map(childClaimRowHtml).join(''):'<div class="series-subrecord-empty">本案没有单独调整，当前完全沿用系列共同请求。</div>'}</div></section>`;}
function childMilestoneTypeOptions(selected){const values=['立案/受理','送达','开庭','裁判','执行','回款','结案','自定义'];const current=String(selected||'自定义');if(current&&!values.includes(current))values.unshift(current);return values.map(value=>`<option value="${esc(value)}" ${current===value?'selected':''}>${esc(value)}</option>`).join('');}
function childMilestoneRowHtml(item={}){const status=item.milestone_status||'planned';return `<article class="series-subrecord" data-child-milestone-row><div class="series-subrecord-toolbar"><select class="input" data-milestone-type>${childMilestoneTypeOptions(item.milestone_type)}</select><input class="input" data-milestone-title value="${esc(item.title||'')}" placeholder="节点标题，例如：第一次开庭"><button class="btn danger" type="button" onclick="removeChildSubrecord(this,'milestone')">删除</button></div><div class="series-subrecord-grid"><select class="input" data-milestone-status>${Object.entries(CHILD_MILESTONE_STATUS_LABELS).map(([value,label])=>`<option value="${value}" ${status===value?'selected':''}>${label}</option>`).join('')}</select><input class="input" data-milestone-date type="datetime-local" value="${esc(String(item.happened_at||'').slice(0,16))}"><textarea class="input wide" data-milestone-notes placeholder="备注（可不填）">${esc(item.notes||'')}</textarea></div></article>`;}
function childMilestoneEditorHtml(items=[]){return `<section class="series-subrecord-section"><div class="series-subrecord-head"><div><h4>案件进度</h4><div class="series-paste-help">记录本案的重要时间点，例如立案、送达、开庭、裁判、执行或回款。普通待办和开庭提醒仍可在对应页面新增。</div></div><button class="btn" type="button" onclick="addChildMilestoneRow()">＋ 添加进度</button></div><div class="series-subrecord-list" id="childMilestonesList">${items.length?items.map(childMilestoneRowHtml).join(''):'<div class="series-subrecord-empty">尚未记录关键进度。</div>'}</div></section>`;}
function addChildClaimRow(){const host=$('childClaimsList');if(!host)return;host.querySelector('.series-subrecord-empty')?.remove();host.insertAdjacentHTML('beforeend',childClaimRowHtml({claim_mode:'add',currency:'CNY'}));}
function addChildMilestoneRow(){const host=$('childMilestonesList');if(!host)return;host.querySelector('.series-subrecord-empty')?.remove();host.insertAdjacentHTML('beforeend',childMilestoneRowHtml({milestone_type:'自定义',milestone_status:'planned'}));}
function removeChildSubrecord(button,kind){button.closest(kind==='claim'?'[data-child-claim-row]':'[data-child-milestone-row]')?.remove();const host=$(kind==='claim'?'childClaimsList':'childMilestonesList');if(host&&!host.children.length)host.innerHTML=`<div class="series-subrecord-empty">${kind==='claim'?'本案没有单独调整，当前完全沿用系列共同请求。':'尚未记录关键进度。'}</div>`;}
function collectChildClaims(){return [...document.querySelectorAll('#childClaimsList [data-child-claim-row]')].map(row=>({claim_mode:row.querySelector('[data-claim-mode]').value,parent_claim_id:Number(row.querySelector('[data-claim-parent]').value)||null,claim_code:row.querySelector('[data-claim-code]').value.trim(),claim_text:row.querySelector('[data-claim-text]').value.trim(),amount_text:row.querySelector('[data-claim-amount]').value.trim(),currency:row.querySelector('[data-claim-currency]').value||'CNY',calculation_basis:row.querySelector('[data-claim-calculation]').value.trim(),legal_basis:row.querySelector('[data-claim-legal]').value.trim(),notes:row.querySelector('[data-claim-notes]').value.trim()}));}
function collectChildMilestones(){return [...document.querySelectorAll('#childMilestonesList [data-child-milestone-row]')].map(row=>({milestone_type:row.querySelector('[data-milestone-type]').value||'自定义',title:row.querySelector('[data-milestone-title]').value.trim(),milestone_status:row.querySelector('[data-milestone-status]').value||'planned',happened_at:row.querySelector('[data-milestone-date]').value,notes:row.querySelector('[data-milestone-notes]').value.trim()}));}
function seriesNumberRowHtml(item={},prefix='childNumbers'){
  const metadata = Object.fromEntries(['first_filing_at','first_judgment_served_at','second_filing_at','second_judgment_effective_at'].map(key => [key, item[key] || '']));
  const rowId=`${prefix}${++seriesEditorRowSeed}`;return `<div class="series-number-row" data-series-number-row data-number-metadata="${esc(JSON.stringify(metadata))}">${seriesLookupInput(`${rowId}Type`,item.number_type||'','number_types','案号性质')}<input class="input" data-number-case-no value="${esc(item.case_no||'')}" placeholder="案号">${seriesLookupInput(`${rowId}Court`,item.court||'','courts','法院/仲裁委') }<input class="input" data-number-contact value="${esc(item.handler_contact||'')}" placeholder="承办人/联系方式"><button class="btn danger" type="button" onclick="this.closest('[data-series-number-row]').remove()">删除</button></div>`;}
function seriesNumberEditorHtml(items=[],id='childNumbers'){return `<div class="series-number-editor" id="${id}">${(items.length?items:[{}]).map(item=>seriesNumberRowHtml(item,id)).join('')}</div><button class="btn" type="button" style="margin-top:8px" onclick="addSeriesNumberRow('${id}')">＋ 添加案号</button><span class="series-lookup-note">案号性质和法院/仲裁委均从现有案件数据中搜索选择。</span>`;}
function addSeriesNumberRow(id,item={}){const host=$(id);if(!host)return;host.insertAdjacentHTML('beforeend',seriesNumberRowHtml(item,id));activateSeriesLookups(host);}
function collectSeriesNumberEditor(id){
  return [...($(id)?.querySelectorAll('[data-series-number-row]') || [])].map(row => {
    let metadata = {};
    try { metadata = JSON.parse(row.dataset.numberMetadata || '{}'); } catch (_) {}
    return {
      ...metadata,
      number_type: row.querySelector('[data-series-lookup="number_types"]')?.value.trim() || '',
      case_no: row.querySelector('[data-number-case-no]')?.value.trim() || '',
      court: row.querySelector('[data-series-lookup="courts"]')?.value.trim() || '',
      handler_contact: row.querySelector('[data-number-contact]')?.value.trim() || '',
    };
  }).filter(item => Object.values(item).some(Boolean));
}
async function openSeriesChildEditor(childId=0){
  const request = beginSeriesSideRequest();
  const workspace = request.workspace;
  if (!workspace?.id) return;
  try{const rawItem=childId?await api(`/api/case-manager/series/${workspace.id}/children/${childId}`):{};if(!isCurrentSeriesSideRequest(request))return;const item=childId?applySeriesDetailMappings(rawItem,workspace):rawItem;showSeriesSide(childId?'编辑子案':'新增子案','主表字段与当前表格完全一致；下方保留案件专项信息',`${seriesEditorTableFieldsHtml(item)}<section class="series-detail-block"><h3>案件基础与专项信息</h3><div class="series-form-grid">
    <div><label>${esc(seriesEditorColumnLabel('series_code','子案编号'))}</label><input class="input" id="childFormCode" value="${esc(item.series_code||'')}"></div><div><label>子案标识（${esc(seriesEditorColumnLabel('display_name','子案名称'))}）*</label><input class="input" id="childFormName" value="${esc(item.display_name||item.series_display_name||'')}"><span class="series-lookup-note">案件名称会根据对方当事人自动生成。</span></div>
    <div><label>${esc(seriesEditorColumnLabel('case_type','案件类型（案由）'))}</label>${seriesLookupInput('childFormType',item.case_type||state.seriesWorkspace.case_type||'','case_types','点击选择或搜索案由')}</div><div><label>${esc(seriesEditorColumnLabel('current_stage','当前阶段'))}</label>${seriesLookupInput('childFormStage',item.current_stage||'','stages','点击选择或搜索阶段')}</div>
    ${seriesModeField('案情处理方式','childFactsMode',item.facts_mode||'inherit')}<div><label>${esc(seriesEditorColumnLabel('facts_difference','案情差异/替换内容'))}</label><textarea class="input" id="childFactsDiff">${esc(item.facts_difference||'')}</textarea></div>
    ${seriesModeField('合同条款处理方式','childContractMode',item.contract_mode||'inherit')}<div><label>${esc(seriesEditorColumnLabel('contract_difference','合同条款差异/替换内容'))}</label><textarea class="input" id="childContractDiff">${esc(item.contract_difference||'')}</textarea></div>
    <div class="full"><label>${esc(seriesEditorColumnLabel('other_differences','其他差异'))}</label><textarea class="input" id="childOtherDiff">${esc(item.other_differences||'')}</textarea></div><div class="full"><label>${esc(seriesEditorColumnLabel('case_focus','案件侧重点'))}</label><textarea class="input" id="childFocus">${esc(item.case_focus||'')}</textarea></div><div class="full"><label>${esc(seriesEditorColumnLabel('memo','子案备忘'))}</label><textarea class="input" id="childMemo">${esc(item.memo||'')}</textarea></div>
    <div class="full"><label>${esc(seriesEditorGroupLabel(['clients','opponents'],'当事人'))}</label>${seriesPartyEditorHtml(item.parties||[],'childParties')}</div>
    <div class="full"><label>${esc(seriesEditorGroupLabel(['case_no','court'],'案号及受理机构'))}</label>${seriesNumberEditorHtml(item.case_numbers||[],'childNumbers')}</div>
    <div class="full">${childClaimEditorHtml(item.claims||[])}</div>
    <div class="full">${childMilestoneEditorHtml(item.milestones||[])}</div>
  </div></section>`,`<button class="btn" onclick="closeSeriesSide()">取消</button><button class="btn primary" onclick="saveSeriesChild(${Number(childId)})">保存子案</button>`);state.seriesSideSession.childId=Number(childId);}catch(e){if(isCurrentSeriesSideRequest(request))toast(e.message);}
}
function seriesModeField(label,id,value){return `<div><label>${esc(label)}</label><select class="input" id="${id}">${Object.entries(SERIES_MODE_LABELS).map(([k,v])=>`<option value="${k}" ${k===value?'selected':''}>${v}</option>`).join('')}</select></div>`;}
function collectChildForm(){const tableFields=collectSeriesEditorTableFields();return {...tableFields.direct,series_code:$('childFormCode').value.trim(),display_name:$('childFormName').value.trim(),case_type:$('childFormType').value.trim(),current_stage:$('childFormStage').value.trim(),facts_mode:$('childFactsMode').value,facts_difference:$('childFactsDiff').value.trim(),contract_mode:$('childContractMode').value,contract_difference:$('childContractDiff').value.trim(),other_differences:$('childOtherDiff').value.trim(),case_focus:$('childFocus').value.trim(),memo:$('childMemo').value.trim(),custom_values:tableFields.custom,parties:collectSeriesPartyEditor('childParties'),case_numbers:collectSeriesNumberEditor('childNumbers'),claims:collectChildClaims(),milestones:collectChildMilestones()};}
async function saveSeriesChild(childId){
  const session = state.seriesSideSession, workspace = state.seriesWorkspace;
  if (!session || session.workspace !== workspace || session.childId !== Number(childId) || session.saving) return;
  const body = collectChildForm();
  if (!body.display_name) return toast('请填写子案名称');
  session.saving = true;
  let saved = false;
  try {
    const base = `/api/case-manager/series/${workspace.id}/children`;
    await api(childId ? `${base}/${childId}` : base, { method:childId?'PUT':'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body) });
    saved = true;
    if (state.seriesSideSession !== session || state.seriesWorkspace !== workspace) return;
    closeSeriesSide();
    await reloadSeriesWorkspace();
    toast('子案已保存');
  } catch(e) { if (state.seriesSideSession === session) toast(e.message); }
  finally { session.saving = false; if (saved) scheduleCaseOfflineSnapshot(true,3000); }
}
async function reloadSeriesWorkspace() {
  const workspace = state.seriesWorkspace;
  if (!workspace?.id) return false;
  if (state.seriesWorkspaceTab === 'overview') {
    scheduleCaseOfflineSnapshot(true,3000);
    return refreshSeriesOverview();
  }
  const data = await readSeriesWorkspaceTab(workspace.id, state.seriesWorkspaceTab);
  if (state.seriesWorkspace !== workspace) return false;
  state.seriesWorkspace = decorateSeriesWorkspaceChildren(data);
  state.seriesWorkspaceNeedsReload = false;
  renderSeriesWorkspace();
  scheduleCaseOfflineSnapshot(true,3000);
  return true;
}
