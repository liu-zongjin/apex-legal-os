
// ── 系列案件工作台 ─────────────────────────────────────────────
function seriesWebLinks(text) {
  const links = [];
  const pattern = /(?:https?:\/\/|www\.)[^\s<>"'\\，。！？；：、【】《》“”‘’（）…]+/gi;
  for (const match of text.matchAll(pattern)) {
    const start = match.index;
    if (start && /[\w@./-]/.test(text[start-1])) continue;
    let raw = match[0].replace(/[.,;:!?]+$/, '');
    for (const [open,close] of [['(',')'],['[',']'],['{','}']]) {
      let excess = raw.split(close).length - raw.split(open).length;
      while (excess-- > 0 && raw.endsWith(close)) raw = raw.slice(0,-1);
    }
    try {
      const url = new URL(/^www\./i.test(raw) ? 'https://' + raw : raw);
      if (!/^https?:$/.test(url.protocol) || !url.hostname || url.username || url.password) continue;
      links.push({start, end:start+raw.length, href:url.href, raw});
    } catch { /* 未写完的网址仍显示为原文。 */ }
  }
  return links;
}

function seriesWebAnchor(link, label) {
  const anchor = document.createElement('a');
  anchor.className = 'series-web-link';
  anchor.href = link.href;
  anchor.title = '在浏览器打开 ' + link.raw;
  anchor.target = '_blank';
  anchor.rel = 'noopener noreferrer';
  anchor.textContent = label || link.raw;
  for (const event of ['mousedown','dblclick','keydown']) anchor.addEventListener(event, e => e.stopPropagation());
  anchor.addEventListener('click', event => {
    event.stopPropagation();
    if (/LegalKB-NativeShell/.test(navigator.userAgent)) {
      event.preventDefault();
      window.location.href = 'legalkb-external://open?url=' + encodeURIComponent(anchor.href);
    }
  });
  return anchor;
}

// 链接放在编辑器外，保持原文、富文本选区和剪贴板内容不变。
function updateSeriesWebActions(editor) {
  const next = editor.nextElementSibling;
  if (next?.classList.contains('series-web-actions')) next.remove();
  if (!/(?:https?:\/\/|www\.)/i.test(editor.value ?? editor.textContent)) return;
  const links = seriesWebLinks(editor.value ?? seriesRichEditorValue(editor));
  if (!links.length) return;
  const actions = document.createElement('span');
  actions.className = 'series-web-actions';
  links.forEach((link,i) => actions.append(seriesWebAnchor(link, links.length > 1 ? '打开链接 ' + (i+1) + ' ↗' : '打开链接 ↗')));
  editor.after(actions);
}

// 同一网址可能横跨多个富文本样式段。按原文位置从后往前包裹，保留段内样式。
function linkSeriesCell(cell) {
  const links = seriesWebLinks(cell.dataset.copy);
  if (!links.length || cell.querySelector('a')) return;
  const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  const parts = [];
  let offset = 0;
  while (walker.nextNode()) {
    const node = walker.currentNode;
    if (node.nodeName === 'BR') offset++;
    if (node.nodeType !== Node.TEXT_NODE) continue;
    parts.push({node, start:offset, end:offset+node.length});
    offset += node.length;
  }
  for (const link of links.reverse()) {
    const first = parts.find(part => part.end > link.start);
    const last = parts.find(part => part.end >= link.end);
    if (!first || !last) continue;
    const range = document.createRange();
    range.setStart(first.node, link.start-first.start);
    range.setEnd(last.node, link.end-last.start);
    if (range.toString() !== link.raw) continue;
    const anchor = seriesWebAnchor(link);
    anchor.replaceChildren(range.extractContents());
    range.insertNode(anchor);
  }
}

function linkSeriesText(node) {
  const text = node.data;
  if (!/(?:https?:\/\/|www\.)/i.test(text) ||
      node.parentElement.closest('a,button,textarea,select,script,style,[contenteditable],.series-web-actions,.series-cell-display')) return;
  const links = seriesWebLinks(text);
  if (!links.length) return;
  const content = document.createElement('span');
  let offset = 0;
  for (const link of links) {
    content.append(text.slice(offset,link.start), seriesWebAnchor(link));
    offset = link.end;
  }
  content.append(text.slice(offset));
  node.replaceWith(content);
}

function installSeriesWebLinks(root) {
  if (!root) return;
  const editors = '.series-cell-rich-input, .series-public-inline-edit input.input, .series-public-inline-edit textarea, .series-form-grid textarea, .series-form-grid input.input';
  root.addEventListener('input', event => {
    if (event.target.matches(editors)) updateSeriesWebActions(event.target);
  });
  // 主表虚拟滚动、侧栏与公共信息会分别挂载，只处理新增内容。
  const observer = new MutationObserver(records => {
    const added = new Set(records.flatMap(record => Array.from(record.addedNodes)));
    for (const node of added) {
      if (!node.isConnected) continue;
      let parent = node.parentElement;
      while (parent && parent !== root && !added.has(parent)) parent = parent.parentElement;
      if (parent !== root) continue;
      if (node.nodeType === Node.TEXT_NODE) { linkSeriesText(node); continue; }
      if (node.nodeType !== Node.ELEMENT_NODE || node.closest('a,.series-web-actions')) continue;
      const cells = '.series-cell-display[data-copy]';
      if (node.matches(cells)) linkSeriesCell(node);
      node.querySelectorAll(cells).forEach(linkSeriesCell);
      if (node.matches(editors)) updateSeriesWebActions(node);
      node.querySelectorAll(editors).forEach(updateSeriesWebActions);
      const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
      const texts = [];
      while (walker.nextNode()) texts.push(walker.currentNode);
      texts.forEach(linkSeriesText);
    }
  });
  observer.observe(root, {childList:true, subtree:true});
}
installSeriesWebLinks(document.getElementById('seriesWorkspace'));
installSeriesWebLinks(document.getElementById('seriesSide'));

const SERIES_MODE_LABELS = { inherit:'继承', supplement:'补充', replace:'替换', not_applicable:'不适用' };
const SERIES_STATUS_LABELS = { active:'在办', archived:'已结案', deleted:'已删除' };
const SERIES_DEFAULT_COLUMNS = [
  {key:'series_code',label:'编号',field_type:'text',source:'builtin',width:92},
  {key:'display_name',label:'子案名称',field_type:'text',source:'builtin',width:210},
  {key:'clients',label:'委托人',field_type:'lookup',source:'clients',width:170},
  {key:'opponents',label:'对方当事人',field_type:'lookup',source:'opponents',width:190},
  {key:'case_type',label:'案由',field_type:'lookup',source:'case_types',width:170},
  {key:'case_no',label:'案号',field_type:'text',source:'builtin',width:165},
  {key:'court',label:'法院/仲裁委',field_type:'lookup',source:'courts',width:180},
  {key:'current_stage',label:'阶段',field_type:'lookup',source:'stages',width:120},
  {key:'other_differences',label:'差异',field_type:'textarea',source:'builtin',width:190},
  {key:'case_focus',label:'侧重点',field_type:'textarea',source:'builtin',width:180},
  {key:'memo',label:'备忘',field_type:'textarea',source:'builtin',width:180}
];
const SERIES_DETAIL_MAPPING_TARGETS = [
  {key:'parties.other', section:'当事人', label:'其他当事人'},
  {key:'contacts', section:'联系与备忘', label:'联系人组（详情 → 主表列）'},
  {key:'memo', section:'联系与备忘', label:'案件备忘（详情 → 主表列）'},
  {key:'case_type', section:'基础信息', label:'案件类型'},
  {key:'current_stage', section:'基础信息', label:'当前阶段'},
  {key:'case_no', section:'案号', label:'案号'},
  {key:'court', section:'案号', label:'受理机构'},
];
const SERIES_SOURCE_LABELS = {
  builtin:'案件基础字段', derived:'系统自动汇总', custom:'本系列自定义', clients:'关联委托人库',
  opponents:'关联对方当事人库', parties:'关联全部当事人库', case_types:'关联案由库', stages:'关联阶段库',
  courts:'关联法院/仲裁委库', party_roles:'关联诉讼地位库', number_types:'关联案号性质库'
};
function seriesColumnKindLabel(column={}) {
  if(column.semantic_type==='amount')return `金额列 · 自动汇总${column.currency?`（${column.currency}）`:''}`;
  return SERIES_SOURCE_LABELS[column.source]||'普通字段';
}
function seriesParseAmount(value){const raw=String(value??'').trim();if(!raw)return NaN;const negative=/^\(.*\)$/.test(raw);const match=raw.replace(/[，,\s]/g,'').match(/[-+]?\d+(?:\.\d+)?/);if(!match)return NaN;const amount=Number(match[0]);return negative&&amount>0?-amount:amount;}
let seriesEditorRowSeed = 0;
let seriesFilterOutsideHandler = null;
const seriesLookupTimers = new WeakMap();
function seriesLookupInput(id,value,kind,placeholder='搜索或直接输入') {
  if (kind === 'stages' || kind === 'number_types') return `<div class="lookup-field series-lookup-field">${ApexCaseStagePicker.markup(value, `id="${esc(id)}" aria-label="${esc(placeholder)}"${kind === 'number_types' ? ' data-series-lookup="number_types"' : ''}`)}</div>`;
  return `<div class="lookup-field series-lookup-field"><input class="input" id="${id}" value="${esc(value||'')}" placeholder="${esc(placeholder)}" ${kind === 'case_types' ? 'data-apex-cause data-manager-cause' : `data-series-lookup="${esc(kind)}"${kind === 'courts' ? ' data-apex-tribunal' : ''}`} autocomplete="off"><div class="lookup-results"></div></div>`;
}
function activateSeriesLookups(root=document) {
  root.querySelectorAll?.('[data-series-lookup]:not(button):not([data-apex-tribunal])').forEach(input => {
    if (input.dataset.seriesLookupReady) return;
    input.dataset.seriesLookupReady = '1';
    input.addEventListener('focus',()=>loadSeriesLookupInput(input));
    input.addEventListener('input',()=>loadSeriesLookupInput(input));
    input.addEventListener('click',()=>loadSeriesLookupInput(input));
  });
}
function loadSeriesLookupInput(input) {
  clearTimeout(seriesLookupTimers.get(input));
  seriesLookupTimers.set(input,setTimeout(()=>loadSeriesLookup(input),120));
}
async function loadSeriesLookup(input) {
  const kind=input.dataset.seriesLookup; if(!kind)return;
  hideLookupResults();
  const q=String(input.value||'').split(/[、,，]/).pop().trim();
  try {
    const data=await api(`/api/case-manager/series-options?kind=${encodeURIComponent(kind)}&q=${encodeURIComponent(q)}&limit=80`);
    renderSeriesLookup(input,data.items||[],q,kind);
  } catch(e) {}
}
function renderSeriesLookup(input,items,query,kind) {
  const profileLike=kind==='clients'||kind==='opponents'||kind==='parties';
  const box=floatingLookupBox();
  box._lookupInput=input;
  if(profileLike){
    const profiles=(items||[]).filter(item=>item?.value||item?.label).slice(0,12);
    if(!profiles.length&&!query){box.classList.remove('show');box.innerHTML='';return;}
    box._profileItems=profiles;
    box._profileOnSelect=(profile,target)=>{ const row=target.closest('[data-series-party-row]'); const code=row?.querySelector('[data-party-code]'); if(code) code.value=profile.identity_code||''; };
    const optionHtml=profiles.map((profile,index)=>`<button class="lookup-option" type="button" onclick="selectProfileLookup(this,${index})"><strong>${esc(profile.label||profile.value)}</strong>${profile.meta?`<span>${esc(profile.meta)}</span>`:''}</button>`).join('');
    const createHtml=query?`<button class="lookup-option create-option" type="button" onclick="acceptLookupInput(this)"><strong>${esc('使用当前名称')}</strong><span>${esc(query)}</span></button>`:'';
    box.innerHTML=optionHtml+createHtml;
  } else {
    const values=(items||[]).map(item=>item.value||item.label||'').filter(Boolean).slice(0,12);
    if(!values.length&&!query){box.classList.remove('show');box.innerHTML='';return;}
    const optionHtml=values.map(value=>`<button class="lookup-option" type="button" onclick="selectLookupValue(this, '${encodeURIComponent(value)}')"><strong>${esc(value)}</strong></button>`).join('');
    const createHtml=query?`<button class="lookup-option create-option" type="button" onclick="acceptLookupInput(this)"><strong>${esc('使用当前输入并新建')}</strong><span>${esc(query)}</span></button>`:'';
    box.innerHTML=optionHtml+createHtml;
  }
  box.classList.add('show');
  positionFloatingLookup(input,box);
}
function seriesPartyRowHtml(party={},prefix='seriesForm') {
  const rowId=`${prefix}Party${++seriesEditorRowSeed}`; const group=party.party_group==='client'?'client':'other';
  return `<div class="series-party-row" data-series-party-row data-public-party-id="${Number(party.id)||''}">
    <div class="series-party-group" role="group" aria-label="当事人类别">
      ${[['client','委托人'],['other','其他当事人']].map(([key,label])=>`<label><input type="radio" name="${rowId}Group" data-party-group value="${key}" ${group===key?'checked':''} onchange="syncSeriesPartyLookup(this)"><span>${label}</span></label>`).join('')}
    </div>
    ${seriesLookupInput(`${rowId}Role`,party.role||'', 'party_roles','诉讼地位')}
    ${seriesLookupInput(`${rowId}Name`,party.name||'', group==='client'?'clients':'opponents','点击选择或搜索名称')}
    <input class="input" data-party-code value="${esc(party.credit_code||'')}" placeholder="证件/信用代码">
    <button class="btn danger" type="button" onclick="this.closest('[data-series-party-row]').remove()">删除</button>
  </div>`;
}
function seriesPartyEditorHtml(items=[],id='seriesFormParties', includeBlank=true) {
  const rows=(items.length||!includeBlank?items:[{party_group:'client',role:'委托人'}]).map(item=>seriesPartyRowHtml(item,id)).join('');
  return `<div class="series-party-editor" id="${id}">${rows}</div><button class="btn" type="button" style="margin-top:8px" onclick="addSeriesPartyRow('${id}')">＋ 添加当事人</button><span class="series-lookup-note">名称、诉讼地位均直接引用案件管理数据库；输入时可搜索，也可录入新名称。</span>`;
}
function addSeriesPartyRow(id,item={}) { const host=$(id);if(!host)return;host.insertAdjacentHTML('beforeend',seriesPartyRowHtml(item,id));activateSeriesLookups(host); }
function syncSeriesPartyLookup(choice) {
  const row=choice.closest('[data-series-party-row]');
  const input=row.querySelector('[data-series-lookup="clients"],[data-series-lookup="opponents"]');
  input.dataset.seriesLookup=choice.value==='client'?'clients':'opponents';
}
function collectSeriesPartyEditor(id, keepIdentity=false) {
  return [...($(id)?.querySelectorAll('[data-series-party-row]')||[])].map(row=>({
    ...(keepIdentity?{id:Number(row.dataset.publicPartyId)||null}:{}),
    party_group:row.querySelector('[data-party-group]:checked').value,
    role:row.querySelector('[data-series-lookup="party_roles"]')?.value.trim()||'',
    name:row.querySelector('[data-series-lookup="clients"],[data-series-lookup="opponents"]')?.value.trim()||'',
    credit_code:row.querySelector('[data-party-code]')?.value.trim()||'',
  })).filter(item=>item.id||item.name||item.role);
}
const SERIES_HASH_PREFIX = '#series/';
const SERIES_WORKSPACE_TAB_LABELS = {overview:'系列案中台', children:'子案信息主表', public:'系列案公共信息'};
const initialSeriesViewState = (() => {
  const params = new URLSearchParams(location.search);
  const number = key => Math.max(0, Number(params.get(key) || 0));
  return {
    bodyScrollTop: number('series_body_scroll'),
    tableScrollTop: number('series_table_scroll_top'),
    tableScrollLeft: number('series_table_scroll_left')
  };
})();
let initialSeriesViewRestored = false;
let seriesViewStateTimer = null;
function seriesHashForState() {
  const id = state.seriesWorkspace?.id;
  if (!id) return '';
  return `${SERIES_HASH_PREFIX}${Number(id)}${state.seriesWorkspaceTab === 'children' ? '' : '/' + state.seriesWorkspaceTab}`;
}
function notifyCaseManagerViewState() {
  if (!window.parent || window.parent === window) return;
  const table = document.querySelector('#seriesChildTableHost .series-table-wrap');
  window.parent.postMessage({
    type: 'caseManagerViewState',
    seriesId: Number(state.seriesWorkspace?.id || 0),
    seriesTab: state.seriesWorkspaceTab,
    bodyScrollTop: Number($('seriesWorkspaceBody')?.scrollTop || 0),
    tableScrollTop: Number(table?.scrollTop || 0),
    tableScrollLeft: Number(table?.scrollLeft || 0)
  }, location.origin);
}
function syncSeriesTableStickyOffset() {
  const table = document.querySelector('#seriesChildTableHost .series-table-wrap');
  const toolbar = document.querySelector('#seriesWorkspace .series-grid-tools-head');
  if (!table || !toolbar) return;
  const tableRect = table.getBoundingClientRect();
  const anchorBottom = toolbar.getBoundingClientRect().bottom;
  const offset = Math.max(0, Math.ceil(anchorBottom - tableRect.top));
  table.style.setProperty('--series-table-sticky-top', `${offset}px`);
}
function scheduleSeriesViewStateSync() {
  if (state.seriesWorkspaceTab === 'public') syncSeriesPublicIndex();
  else syncSeriesTableStickyOffset();
  clearTimeout(seriesViewStateTimer);
  seriesViewStateTimer = setTimeout(notifyCaseManagerViewState, 120);
}
function restoreInitialSeriesViewPosition() {
  if (initialSeriesViewRestored) return;
  initialSeriesViewRestored = true;
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const body = $('seriesWorkspaceBody');
    const table = document.querySelector('#seriesChildTableHost .series-table-wrap');
    if (body) body.scrollTop = initialSeriesViewState.bodyScrollTop;
    if (table) {
      table.scrollTop = initialSeriesViewState.tableScrollTop;
      table.scrollLeft = initialSeriesViewState.tableScrollLeft;
    }
    syncSeriesTableStickyOffset();
    notifyCaseManagerViewState();
  }));
}
function persistSeriesHash() {
  const target = seriesHashForState();
  if (!target) return clearSeriesHash();
  if (location.hash !== target) {
    history.replaceState(null, '', `${location.pathname}${location.search}${target}`);
  }
  notifyCaseManagerViewState();
}
function clearSeriesHash() {
  if (location.hash.startsWith(SERIES_HASH_PREFIX)) {
    history.replaceState(null, '', `${location.pathname}${location.search}`);
  }
  notifyCaseManagerViewState();
}
function seriesResumeTargetFromHash() {
  const match = location.hash.match(new RegExp(`^${SERIES_HASH_PREFIX.replace('#', '\\#')}(\\d+)(?:/(overview|children|public))?$`));
  if (!match) return null;
  return { id: Number(match[1]), tab: match[2] || 'children' };
}
function showSeriesWorkspace() {
  $('seriesWorkspace').classList.add('show');
  $('seriesWorkspace').setAttribute('aria-hidden', 'false');
  document.body.style.overflow = 'hidden';
}
$('seriesWorkspaceBody')?.addEventListener('scroll', scheduleSeriesViewStateSync, { passive: true });
async function closeSeriesWorkspace() {
  if(state.seriesClosing)return;
  const workspace=state.seriesWorkspace,ticket=state.seriesWorkspaceLoadCounter;
  state.seriesClosing=true;
  try{await flushSeriesTableEditors();}catch(e){toast(e.message);state.seriesClosing=false;return;}
  if (!await canLeaveSeriesPublicEditor()) { state.seriesClosing = false; return; }
  state.seriesClosing=false;
  if(ticket!==state.seriesWorkspaceLoadCounter||(state.seriesWorkspace!==workspace&&state.seriesWorkspace?.id!==workspace?.id))return;
  state.seriesWorkspaceLoadCounter=(state.seriesWorkspaceLoadCounter||0)+1;
  discardSeriesPublicEditor();
  closeSeriesFilterPopover();
  closeSeriesSide();
  cancelSeriesTableClipboard();
  $('seriesWorkspace').classList.remove('show');
  $('seriesWorkspace').classList.remove('table-focus');
  $('seriesWorkspace').setAttribute('aria-hidden', 'true');
  document.body.style.overflow = '';
  state.seriesWorkspace = null;
  state.seriesOverview = null;
  state.seriesWorkspaceNeedsReload = false;
  state.seriesWorkspacePositions = null;
  state.seriesGapFilter = '';
  state.seriesGapPreviousFilters = null;
  state.seriesStageFilter = '';
  state.seriesMobileCardLayout = null;
  state.seriesSelectedChildIds.clear();
  state.seriesCreateImportPreview = null;
  state.seriesColumnFilters = {};
  state.seriesSortKey = '';
  state.seriesSortRules = [];
  state.seriesTableEditMode = false;
  state.seriesShowHiddenRows = false;
  state.seriesTableFocusMode = false;
  state.seriesWorkspaceTab = 'children';
  state.seriesPublicEditMode = false;
  state.seriesPublicInlineEditKey = '';
  state.seriesCellSelection = null;
  state.seriesCellMultiSelection.clear();
  state.seriesSelectionDragging = false;
  state.seriesUndoStack = [];
  state.seriesRedoStack = [];
  state.seriesHistoryBusy = false;
  state.seriesDraggingRowId = 0;
  closeSeriesDeleteDialog();
  clearSeriesHash();
  notifyCaseManagerContext(currentCaseManagerPageLabel());
  // A blur save may still be in flight as the workspace closes.
  Promise.allSettled([...seriesPendingCellSaves]).then(() => loadList()).catch(error => toast(error.message));
}
function openNewSeries() {
  if (!requireOnlineAction()) return;
  clearSeriesHash();
  state.seriesWorkspace = { creating: true };
  state.seriesCreateImportPreview = null;
  showSeriesWorkspace();
  $('seriesWorkspaceNav').hidden = true;
  $('seriesWorkspaceTitle').textContent = '新增系列案件';
  $('seriesWorkspaceSubtitle').textContent = '先设置共同当事人，也可直接上传电子表格生成首批子案';
  $('seriesWorkspaceActions').innerHTML = `<button class="btn series-close-btn" onclick="closeSeriesWorkspace()">取消</button><button class="btn primary" id="seriesCreateButton" onclick="createSeriesFromForm()">创建系列</button>`;
  $('seriesWorkspaceBody').innerHTML = seriesParentFormHtml({}, true);
  activateSeriesLookups($('seriesWorkspaceBody'));
  notifySeriesWorkspaceContext();
}
function seriesParentFormHtml(data = {}, creating = false) {
  const profile = data.profile || {};
  const contactData = seriesPublicContactData(data);
  return `<div class="series-form-notice" id="seriesFormNotice" role="alert" aria-live="assertive"></div><section class="series-detail-block"><div class="series-form-grid">
    <div class="full"><label>共同当事人</label>${seriesPartyEditorHtml(data.parties||[],'seriesFormParties',creating)}</div>
    <div class="full"><label>系列案件名称 *</label><input class="input" id="seriesFormTitle" value="${esc(data.title || '')}" placeholder="例如：某公司商品房预售合同系列纠纷"></div>
    <div><label>案件类型（案由）</label>${seriesLookupInput('seriesFormCaseType',data.case_type||'','case_types','点击选择或搜索案由')}</div>
    <div><label>当前阶段（系列层）</label>${seriesLookupInput('seriesFormStage',data.current_stage||'','stages','可留空，由子案进度汇总')}</div>
    <div class="full"><label>共同基本案情</label><textarea class="input" id="seriesFormFacts">${esc(profile.common_facts || '')}</textarea></div>
    <div class="full"><label>共同合同条款</label><textarea class="input" id="seriesFormContract">${esc(profile.common_contract_terms || '')}</textarea></div>
    <div class="full"><label>共同诉讼/仲裁请求</label>${creating?'<textarea class="input" id="seriesFormClaims" placeholder="每行：请求编号 [Tab] 请求内容 [Tab] 金额 [Tab] 币种 [Tab] 计算口径 [Tab] 依据 [Tab] 备注"></textarea>':seriesPublicClaimEditorHtml(data.common_claims||[])}</div>
    <div class="full"><label>共同联系与备忘</label><div class="series-paste-help" style="margin:4px 0 9px">与普通案件使用相同的联系人分类、字段和通讯录同步能力；这里记录的是整个系列共同适用的信息。</div>${contactEditorHtml(contactData,{includeDisplayColumns:false,publicEditor:true})}</div>
    ${creating ? `<div class="full"><label>首批子案</label><div class="series-import-create"><div class="series-import-create-head"><div><strong>上传电子表格智能识别</strong><div class="series-paste-help">自动识别表头、当事人、案号、阶段、标的金额和本系列自定义列。</div></div><button class="btn primary" type="button" onclick="$('seriesInitialImportFile').click()">选择 Excel 文件</button></div><input type="file" id="seriesInitialImportFile" accept=".xlsx" hidden onchange="previewInitialSeriesImport(this.files?.[0])"><div id="seriesInitialImportPreview"></div></div><details style="margin-top:10px"><summary class="series-paste-help" style="cursor:pointer">也可以直接从表格复制后粘贴</summary><textarea class="input" id="seriesFormChildren" style="min-height:130px;margin-top:8px" placeholder="每行：子案编号 [Tab] 子案名称 [Tab] 当前阶段 [Tab] 委托人 [Tab] 对方 [Tab] 案号 [Tab] 受理机构 [Tab] 侧重点 [Tab] 备忘"></textarea><div class="series-paste-help">多名当事人可用“、”分隔。</div></details></div>` : ''}
  </div></section>`;
}
function seriesAssociatedParties(data={}) {
  if (Array.isArray(data.child_party_rollup)) return data.child_party_rollup;
  const rows=[...(data.parties||[])];
  const seen=new Set(rows.map(item=>`${item.party_group||'other'}\u0000${item.name||''}`));
  for(const child of data.children||[]){
    for(const name of String(child.clients||'').split(/[、,，]/).map(x=>x.trim()).filter(Boolean)){
      const key=`client\u0000${name}`; if(!seen.has(key)){rows.push({party_group:'client',role:'委托人',name});seen.add(key);}
    }
    for(const name of String(child.opponents||'').split(/[、,，]/).map(x=>x.trim()).filter(Boolean)){
      const key=`other\u0000${name}`; if(!seen.has(key)){rows.push({party_group:'other',role:'对方当事人',name});seen.add(key);}
    }
  }
  return rows;
}
function tabLines(value) {
  return String(value || '').split(/\r?\n/).map(line => line.trim()).filter(Boolean).map(line => line.split('\t').map(v => v.trim()));
}
function parseSeriesParties(value) {
  return tabLines(value).map(cols => ({ party_group: cols[0] === '委托人' || cols[0] === 'client' ? 'client' : 'other', role: cols[1] || '', name: cols[2] || '', credit_code: cols[3] || '' })).filter(p => p.name || p.role);
}
function parseSeriesCommonClaims(value) {
  return tabLines(value).map(cols => ({ claim_code:cols[0]||'', claim_text:cols[1]||'', amount_text:cols[2]||'', currency:cols[3]||'CNY', calculation_basis:cols[4]||'', legal_basis:cols[5]||'', notes:cols[6]||'' })).filter(c => c.claim_text || c.amount_text);
}
const SERIES_PUBLIC_CLAIM_FIELDS = {
  claim_code:'请求编号', claim_text:'请求内容', amount_text:'金额', currency:'币种',
  calculation_basis:'计算口径', legal_basis:'依据', notes:'备注',
};
function seriesPublicClaimRowHtml(item={}) {
  const fields = Object.entries(SERIES_PUBLIC_CLAIM_FIELDS).map(([key,label]) => {
    const attrs = `class="input" data-public-claim-field="${key}" aria-label="${label}" placeholder="${label}"`;
    if (key === 'claim_text' || key === 'notes') return `<textarea ${attrs}>${esc(item[key]||'')}</textarea>`;
    return `<input ${attrs} value="${esc(item[key] ?? (key==='currency'?'CNY':''))}">`;
  });
  return `<article class="series-subrecord" data-public-claim-id="${Number(item.id)||''}">
    <div class="series-subrecord-toolbar">
      <button class="btn" type="button" onclick="moveSeriesPublicClaim(this,-1)">上移</button>
      <button class="btn" type="button" onclick="moveSeriesPublicClaim(this,1)">下移</button>
      <button class="btn danger" type="button" onclick="this.closest('[data-public-claim-id]').remove()">删除</button>
    </div><div class="series-subrecord-grid">${fields.join('')}</div></article>`;
}
function seriesPublicClaimEditorHtml(items) {
  return `<div class="series-subrecord-list" id="seriesPublicClaimRows">${items.map(seriesPublicClaimRowHtml).join('')}</div>
    <button class="btn" type="button" onclick="addSeriesPublicClaim()">＋ 添加共同请求</button>
    <details><summary>从表格粘贴新请求</summary>
      <textarea class="input" id="seriesPublicClaimPaste" aria-label="粘贴新请求" placeholder="每行：请求编号 [Tab] 请求内容 [Tab] 金额 [Tab] 币种 [Tab] 计算口径 [Tab] 依据 [Tab] 备注"></textarea>
      <button class="btn" type="button" onclick="appendSeriesPublicClaims()">添加粘贴的请求</button>
    </details>`;
}
function addSeriesPublicClaim(item={}) {
  $('seriesPublicClaimRows')?.insertAdjacentHTML('beforeend',seriesPublicClaimRowHtml(item));
}
function appendSeriesPublicClaims() {
  const input = $('seriesPublicClaimPaste'), items = parseSeriesCommonClaims(input?.value);
  if (!items.length) return toast('请粘贴含请求内容或金额的数据行');
  items.forEach(addSeriesPublicClaim);
  input.value = '';
}
function moveSeriesPublicClaim(button,direction) {
  const row=button.closest('[data-public-claim-id]');
  const neighbor=direction<0?row?.previousElementSibling:row?.nextElementSibling;
  if (neighbor) direction<0?neighbor.before(row):neighbor.after(row);
  button.focus();
}
function collectSeriesPublicClaims() {
  return [...($('seriesPublicClaimRows')?.children||[])].map(row=>({
    id:Number(row.dataset.publicClaimId)||null,
    ...Object.fromEntries([...row.querySelectorAll('[data-public-claim-field]')].map(input=>[input.dataset.publicClaimField,input.value.trim()])),
  })).filter(item=>item.id||item.claim_text||item.amount_text||item.claim_code||item.notes||item.calculation_basis||item.legal_basis);
}
function seriesPublicContactData(data = {}) {
  const profile = data?.profile || {};
  const memo = String(data?.memo || '').trim() || String(profile.series_memo || '').trim();
  return {...data, memo};
}
function collectSeriesPublicContactFields(root = document) {
  const contacts = collectContactGroups(root);
  const memo = root?.querySelector?.('[name="memo"]')?.value.trim() || '';
  return {
    court_contact: serializeContactGroups(contacts, 'court'),
    party_contact: serializeContactGroups(contacts, 'party'),
    memo,
  };
}
function collectSeriesParentForm(includeChildren = false) {
  const contacts = collectSeriesPublicContactFields($('seriesWorkspaceBody') || document);
  const body = {
    title: $('seriesFormTitle')?.value.trim() || '', case_type: $('seriesFormCaseType')?.value.trim() || '', current_stage: $('seriesFormStage')?.value.trim() || '',
    court_contact: contacts.court_contact, party_contact: contacts.party_contact, memo:contacts.memo,
    profile: { common_facts:$('seriesFormFacts')?.value.trim() || '', common_contract_terms:$('seriesFormContract')?.value.trim() || '', series_memo:contacts.memo },
    parties: collectSeriesPartyEditor('seriesFormParties'), common_claims: parseSeriesCommonClaims($('seriesFormClaims')?.value)
  };
  if (includeChildren) {
    body.children = tabLines($('seriesFormChildren')?.value||'').map((cols, index) => {
      const clients = String(cols[3] || '').split(/[、,，]/).map(x => x.trim()).filter(Boolean);
      const opponents = String(cols[4] || '').split(/[、,，]/).map(x => x.trim()).filter(Boolean);
      return { series_code:cols[0] || String(index + 1).padStart(3,'0'), display_name:cols[1] || '', current_stage:cols[2] || '',
        parties:[...clients.map(name => ({party_group:'client',role:'委托人',name})), ...opponents.map(name => ({party_group:'other',role:'对方当事人',name}))],
        case_numbers:(cols[5] || cols[6]) ? [{case_no:cols[5]||'',court:cols[6]||''}] : [], case_focus:cols[7]||'', memo:cols[8]||'' };
    }).filter(c => c.display_name);
    body.initial_import_preview_id = state.seriesCreateImportPreview?.preview_id || '';
  }
  return body;
}
function renderInitialSeriesImportPreview(){const host=$('seriesInitialImportPreview');if(!host)return;const data=state.seriesCreateImportPreview;if(!data){host.innerHTML='';return;}const amountColumns=(data.columns||[]).filter(c=>c.semantic_type==='amount');const samples=(data.samples||[]).slice(0,4);const sampleColumns=(data.columns||[]).slice(0,6);host.innerHTML=`<div class="series-import-preview"><strong>已识别 ${Number(data.counts?.children||0)} 个子案、${Number(data.counts?.columns||0)} 列</strong>${amountColumns.length?`<div class="series-paste-help" style="margin-top:5px">金额汇总列：${amountColumns.map(c=>esc(c.label)).join('、')}</div>`:''}${data.errors?.length?`<div class="series-risk" style="margin-top:6px">发现 ${data.errors.length} 个错误，请修改文件后重新上传。</div>`:`<div class="series-paste-help" style="margin-top:5px">创建系列后，主表将自动采用这些列。</div>`}${samples.length?`<div style="overflow:auto;margin-top:8px"><table class="series-import-map"><thead><tr>${sampleColumns.map(c=>`<th>${esc(c.label)}</th>`).join('')}</tr></thead><tbody>${samples.map(row=>`<tr>${sampleColumns.map(c=>`<td>${esc(row[c.key]||'')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`:''}<button class="btn" type="button" style="margin-top:8px" onclick="state.seriesCreateImportPreview=null;renderInitialSeriesImportPreview()">移除该文件</button></div>`;}
async function previewInitialSeriesImport(file){if(!file)return;const form=new FormData();form.append('file',file);try{const data=await api('/api/case-manager/series-create/import-preview',{method:'POST',body:form});state.seriesCreateImportPreview=data;renderInitialSeriesImportPreview();toast(data.errors?.length?'表格存在错误，尚不能创建':'已智能识别首批子案');}catch(e){toast(e.message);}finally{if($('seriesInitialImportFile'))$('seriesInitialImportFile').value='';}}
function setSeriesFormNotice(message='') {
  const notice=$('seriesFormNotice');
  if(!notice)return;
  notice.textContent=String(message||'');
  notice.classList.toggle('show',!!message);
  if(message)$('seriesWorkspaceBody')?.scrollTo({top:0,behavior:'smooth'});
}
function setSeriesCreateBusy(busy) {
  const button=$('seriesCreateButton');
  if(!button)return;
  button.disabled=!!busy;
  button.textContent=busy?'正在创建…':'创建系列';
}
async function createSeriesFromForm() {
  const body = collectSeriesParentForm(true);
  setSeriesFormNotice('');
  if (!body.title) {
    setSeriesFormNotice('请填写系列案件名称');
    $('seriesFormTitle')?.focus();
    return toast('请填写系列案件名称');
  }
  if(state.seriesCreateImportPreview?.errors?.length){
    setSeriesFormNotice('请先修正首批子案表格中的错误');
    return toast('请先修正首批子案表格中的错误');
  }
  setSeriesCreateBusy(true);
  try {
    const data = await api('/api/case-manager/series', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    toast('系列案件已创建');
    await refreshAll();
    await openSeriesWorkspace(data.id);
  } catch (e) {
    const message=e?.message||'系列案件创建失败，请稍后重试';
    setSeriesFormNotice(message);
    toast(message);
    if(/名称|同名/.test(message)){
      $('seriesFormTitle')?.focus();
      $('seriesFormTitle')?.select();
    }
  } finally {
    setSeriesCreateBusy(false);
  }
}
function offlineSeriesData(id) {
  const item = offlineCaseById(id);
  if (!item) return null;
  const children = (item.series_children || []).map(child => ({...child, display_name:child.series_display_name || child.title, clients:(child.parties||[]).filter(p=>p.party_group==='client').map(p=>p.name).join('、'), opponents:(child.parties||[]).filter(p=>p.party_group!=='client').map(p=>p.name).join('、'), case_no:(child.case_numbers||[]).map(n=>n.case_no).filter(Boolean).join('\n'), court:(child.case_numbers||[]).map(n=>n.court).filter(Boolean).join('\n'), claim_totals:{}, reminder_stats:{overdue:0,next_7_days:0,total:0} }));
  const visibleChildren = children.filter(c => c.source_status !== 'deleted');
  const stages = {}; visibleChildren.forEach(c => { const k=String(c.current_stage||'').trim()||'待补充'; stages[k]=(stages[k]||0)+1; });
  const profile=item.profile||{};const amountColumns=(profile.table_columns||[]).filter(column=>column.semantic_type==='amount');const tableTotals={};let amountCount=0;children.filter(child=>child.source_status!=='deleted').forEach(child=>amountColumns.forEach(column=>{const amount=seriesParseAmount(child[column.key]??child.custom_values?.[column.key]);if(Number.isNaN(amount))return;amountCount+=1;const currency=column.currency||'CNY';tableTotals[currency]=(tableTotals[currency]||0)+amount;}));
  return {...item, profile, common_claims:item.common_claims||[], children, stats:{total:visibleChildren.length,active:visibleChildren.filter(c=>c.source_status==='active').length,archived:visibleChildren.filter(c=>c.source_status==='archived').length,deleted:children.filter(c=>c.source_status==='deleted').length,overdue:0,next_7_days:0,total_reminders:0,stage_distribution:stages,claim_totals:tableTotals,amount_source:amountCount?'table_columns':'structured_claims',amount_columns:amountColumns.map(column=>column.label)}};
}
async function openSeriesWorkspace(id, tab) {
  id = Number(id);
  tab = isSeriesWorkspaceTab(tab) ? tab : seriesPreferredTab(id);
  if (Number(state.seriesWorkspace?.id) === id) return switchSeriesWorkspaceTab(tab);
  caseDetailLoadSequence += 1;
  const ticket=state.seriesWorkspaceLoadCounter=(state.seriesWorkspaceLoadCounter||0)+1;
  try{await flushSeriesTableEditors();}catch(e){return toast(e.message);}
  if(ticket!==state.seriesWorkspaceLoadCounter)return;
  if (!await canLeaveSeriesPublicEditor() || ticket !== state.seriesWorkspaceLoadCounter) return;
  discardSeriesPublicEditor();
  // 通过案件 ID 直达系列案时，撤掉同一案件的详情占位层，保留子案详情。
  if (state.editing?.restoring && state.editing.item.id === id) closeEditor();
  closeSeriesSide();
  cancelSeriesTableClipboard();
  showSeriesWorkspace();
  state.seriesWorkspace = null;
  state.seriesOverview = null;
  state.seriesWorkspaceNeedsReload = false;
  state.seriesWorkspacePositions = {};
  state.seriesGapFilter = '';
  state.seriesGapPreviousFilters = null;
  state.seriesStageFilter = '';
  state.seriesChildQuery = '';
  state.seriesColumnFilters = {};
  state.seriesSortKey = '';
  state.seriesSortRules = [];
  state.seriesTableEditMode = false;
  state.seriesShowHiddenRows = false;
  state.seriesTableFocusMode = false;
  state.seriesWorkspaceTab = tab;
  state.seriesMobileCardLayout = null;
  state.seriesPublicEditMode = false;
  state.seriesPublicInlineEditKey = '';
  state.seriesCellSelection = null;
  state.seriesCellMultiSelection.clear();
  state.seriesUndoStack = [];
  state.seriesRedoStack = [];
  state.seriesHistoryBusy = false;
  $('seriesWorkspace').classList.remove('table-focus');
  $('seriesWorkspaceTitle').textContent = '系列案件';
  $('seriesWorkspaceSubtitle').textContent = '';
  $('seriesWorkspaceNav').hidden = true;
  $('seriesWorkspaceActions').innerHTML = '<button class="series-back-link" type="button" onclick="closeSeriesWorkspace()">返回案件列表</button>';
  $('seriesWorkspaceBody').innerHTML = '<div class="empty">正在加载系列案件...</div>';
  try {
    const data = await readSeriesWorkspaceTab(id, tab);
    if(ticket!==state.seriesWorkspaceLoadCounter)return;
    if (!data) throw new Error('离线缓存中未找到系列案件');
    if (tab === 'overview') state.seriesOverview = data;
    caseHomeTrack(id);
    state.seriesWorkspace = isOfflineReadonly() || tab !== 'overview' ? decorateSeriesWorkspaceChildren(data) : data;
    state.seriesSelectedChildIds.clear();
    renderSeriesWorkspace();
    restoreInitialSeriesViewPosition();
    persistSeriesHash();
    notifySeriesWorkspaceContext();
  } catch (e) { if(ticket===state.seriesWorkspaceLoadCounter){toast(e.message);await closeSeriesWorkspace();} }
}
function readSeriesWorkspaceTab(id, tab) {
  if (isOfflineReadonly()) return offlineSeriesData(id);
  const suffix = {overview:'/overview', public:'?view=public', children:''}[tab];
  return api(`/api/case-manager/series/${id}${suffix}`);
}
function invalidateSeriesOverview() {
  state.seriesOverview = null;
}
async function refreshSeriesOverview() {
  const workspace = state.seriesWorkspace;
  if (!workspace?.id || state.seriesWorkspaceTab !== 'overview' || isOfflineReadonly()) return false;
  state.seriesWorkspaceNeedsReload = true;
  const revision = state.seriesOverviewRefresh = (state.seriesOverviewRefresh || 0) + 1;
  try {
    const data = await readSeriesWorkspaceTab(workspace.id,'overview');
    if (state.seriesWorkspace !== workspace || state.seriesWorkspaceTab !== 'overview' || state.seriesOverviewRefresh !== revision) return false;
    state.seriesOverview = data;
    renderSeriesWorkspace();
    return true;
  } catch (error) {
    if (state.seriesWorkspace === workspace && state.seriesOverviewRefresh === revision) toast(error.message || '事项已保存，中台刷新失败');
    return false;
  }
}
function seriesMoney(totals = {}) {
  const parts = Object.entries(totals).map(([currency,value]) => `${currency} ${Number(value || 0).toLocaleString('zh-CN',{maximumFractionDigits:2})}`);
  return parts.join('；') || '—';
}
function seriesStageText(stages = {}) { return Object.entries(stages).map(([k,v])=>`${k} ${v}`).join(' · ') || '暂无阶段'; }
function toggleSeriesTableFocusMode(){state.seriesTableFocusMode=!state.seriesTableFocusMode;$('seriesWorkspace').classList.toggle('table-focus',state.seriesTableFocusMode);const button=$('seriesTableFocusButton');if(button)button.textContent=state.seriesTableFocusMode?'退出主表全屏':'放大主表';setTimeout(()=>prepareSeriesCellLayout($('seriesChildTableHost')),30);}
function seriesTableViewport(body, table) {
  const rect=table.getBoundingClientRect();
  const heads=[...table.querySelectorAll('thead th')].filter(cell=>cell.getBoundingClientRect().height>0);
  let top=Math.max(body.getBoundingClientRect().top,rect.top,...heads.map(cell=>cell.getBoundingClientRect().bottom));
  const frozen=[...table.querySelectorAll('tbody tr:first-child td[data-series-column-key]')].filter(cell=>getComputedStyle(cell).position==='sticky'&&cell.style.left);
  const left=Math.max(rect.left,...frozen.map(cell=>cell.getBoundingClientRect().right),table.querySelector('tbody .series-select-cell:not(.view-hidden)')?.getBoundingClientRect().right||0);
  // Frozen rows are an overlay, rather than the reading-position anchor.
  const rows=[...table.querySelectorAll('tbody tr[data-series-child-id]')];
  for(const row of rows){const cell=row.querySelector('td');if(cell?.style.top&&getComputedStyle(cell).position==='sticky')top=Math.max(top,...[...row.cells].map(cell=>cell.getBoundingClientRect().bottom));else break;}
  return {top,left};
}
function captureSeriesTablePosition() {
  const body=$('seriesWorkspaceBody'),table=document.querySelector('#seriesChildTableHost .series-table-wrap');
  if(!body||!table)return null;
  const {top,left}=seriesTableViewport(body,table);
  const row=[...table.querySelectorAll('tbody tr[data-series-child-id]')].find(item=>!item.querySelector('td')?.style.top&&item.getBoundingClientRect().bottom>top);
  const column=[...table.querySelectorAll('thead th[data-series-column-key]')].find(cell=>!cell.style.left&&cell.getBoundingClientRect().right>left);
  return {bodyTop:body.scrollTop,tableTop:table.scrollTop,left:table.scrollLeft,
    rowId:row?.dataset.seriesChildId,offset:row?row.getBoundingClientRect().top-top:0,
    columnKey:column?.dataset.seriesColumnKey,columnOffset:column?column.getBoundingClientRect().left-left:0};
}
function restoreSeriesTablePosition(position) {
  if(!position)return;
  const body=$('seriesWorkspaceBody'),table=document.querySelector('#seriesChildTableHost .series-table-wrap');
  if(!body||!table)return;
  body.scrollTop=position.bodyTop;table.scrollTop=position.tableTop;table.scrollLeft=position.left;
  table.seriesRows?.reveal(position);
  syncSeriesTableStickyOffset();
  const row=[...table.querySelectorAll('tbody tr[data-series-child-id]')].find(row=>row.dataset.seriesChildId===position.rowId);
  const column=[...table.querySelectorAll('thead th[data-series-column-key]')].find(cell=>cell.dataset.seriesColumnKey===position.columnKey);
  const {top,left}=seriesTableViewport(body,table);
  if(row){
    const delta=row.getBoundingClientRect().top-top-position.offset;
    if(table.scrollHeight>table.clientHeight+1)table.scrollTop+=delta;else body.scrollTop+=delta;
  }
  if(column)table.scrollLeft+=column.getBoundingClientRect().left-left-position.columnOffset;
  syncSeriesTableStickyOffset();
}
async function toggleSeriesTableEditMode(){
  if(isOfflineReadonly())return requireOnlineAction();
  if(state.seriesTableModeSwitching)return;
  const workspace=state.seriesWorkspace,host=$('seriesChildTableHost');
  state.seriesTableModeSwitching=true;
  try{
    try { await flushSeriesTableEditors(); } catch (error) { return toast(error.message); }
    if(state.seriesWorkspace!==workspace||$('seriesChildTableHost')!==host)return;
    const position=captureSeriesTablePosition();
    state.seriesTableEditMode=!state.seriesTableEditMode;
    if(!state.seriesTableEditMode){cancelSeriesTableClipboard();state.seriesSelectedChildIds.clear();state.seriesCellSelection=null;state.seriesCellMultiSelection.clear();state.seriesShowHiddenRows=false;}
    renderSeriesWorkspace();
    restoreSeriesTablePosition(position);
    const renderedHost=$('seriesChildTableHost');
    requestAnimationFrame(()=>{if($('seriesChildTableHost')===renderedHost)restoreSeriesTablePosition(position);});
    document.querySelector('.series-workspace-edit-toggle')?.focus({preventScroll:true});
  }finally{
    state.seriesTableModeSwitching=false;
  }
}
async function switchSeriesWorkspaceTab(tab) {
  if (!isSeriesWorkspaceTab(tab) || !state.seriesWorkspace?.id) return false;
  const ticket=state.seriesTabTicket=(state.seriesTabTicket||0)+1,loadTicket=state.seriesWorkspaceLoadCounter;
  const currentTab = state.seriesWorkspaceTab;
  if (currentTab === tab) return true;
  if(state.seriesWorkspaceTab==='children'){try{await flushSeriesTableEditors();}catch(e){return toast(e.message);}}
  if(ticket!==state.seriesTabTicket||loadTicket!==state.seriesWorkspaceLoadCounter)return;
  const workspace = state.seriesWorkspace;
  let data;
  try {
    if (tab === 'overview' || state.seriesWorkspaceNeedsReload || (tab === 'children' && !Array.isArray(workspace.children)) ||
        (tab === 'public' && !workspace.profile)) {
      data = await readSeriesWorkspaceTab(workspace.id, tab);
    }
  } catch (error) {
    if (ticket === state.seriesTabTicket && loadTicket === state.seriesWorkspaceLoadCounter) toast(error.message || '系列案件加载失败');
    return false;
  }
  if (ticket !== state.seriesTabTicket || loadTicket !== state.seriesWorkspaceLoadCounter || state.seriesWorkspace !== workspace) return false;
  if (!await canLeaveSeriesPublicEditor()) return false;
  if (ticket !== state.seriesTabTicket || loadTicket !== state.seriesWorkspaceLoadCounter || state.seriesWorkspace !== workspace) return false;
  const body = $('seriesWorkspaceBody');
  state.seriesWorkspacePositions ||= {};
  state.seriesWorkspacePositions[currentTab] = {body:body.scrollTop, table:currentTab === 'children' ? captureSeriesTablePosition() : null};
  closeSeriesFilterPopover();
  closeSeriesSide();
  state.seriesWorkspaceTab = tab;
  discardSeriesPublicEditor();
  if (tab === 'overview') state.seriesOverview = data;
  else if (data) {
    state.seriesWorkspace = decorateSeriesWorkspaceChildren(data);
    state.seriesWorkspaceNeedsReload = false;
  }
  const restoreTabFocus = document.activeElement?.matches('[data-series-workspace-tab]');
  renderSeriesWorkspace();
  const position = state.seriesWorkspacePositions[tab];
  body.scrollTop = position?.body || 0;
  if (position?.table) restoreSeriesTablePosition(position.table);
  if (restoreTabFocus) document.querySelector(`[data-series-workspace-tab="${tab}"]`)?.focus({preventScroll:true});
  persistSeriesHash();
  notifySeriesWorkspaceContext();
  return true;
}
async function flushSeriesTableEditors(){
  const workspace=state.seriesWorkspace, host=$('seriesChildTableHost');
  // A previously failed edit can be out of focus and no longer in the pending set.
  const failed=host?.querySelectorAll('.series-cell-rich-input[aria-invalid="true"]')||[];
  host?.querySelector('.series-cell-rich-input:focus')?.blur();
  for(const editor of failed){
    if (editor._seriesSavePromise) continue;
    const cell=editor.closest('td');
    saveSeriesRichCell(editor,Number(cell.dataset.seriesChildId),cell.dataset.seriesColumnKey);
  }
  while(seriesPendingCellSaves.size){
    const result=await Promise.all([...seriesPendingCellSaves]);
    if(result.includes(false))throw new Error('单元格未保存，已保留输入。请重试或按 Esc 放弃修改。');
  }
  if (state.seriesWorkspace===workspace && host?.isConnected && host.querySelector('.series-cell-rich-input[data-series-dirty]')) {
    throw new Error('请先完成当前单元格编辑');
  }
}
async function openSeriesToolsPanel(){
  if(!requireOnlineAction())return;
  try{await flushSeriesTableEditors();}catch(e){return toast(e.message);}
  state.seriesToolCells=seriesSelectedCellModels().map(model=>({childId:model.item.id,field:model.columnDef.key}));
  state.seriesFindIndex=-1;
  showSeriesSide('表格工具','默认只操作打开工具时选中的区域；查找可扩大到当前可见表格。',`
    <div class="series-tools-panel"><section class="series-detail-block"><h3>查找与替换</h3>
    <label><input id="seriesFindSelectionOnly" type="checkbox" ${state.seriesToolCells.length?'checked':''}> 仅在选区内查找</label>
    <input class="input" id="seriesFindText" placeholder="查找内容（按原文匹配）">
    <input class="input" id="seriesReplaceText" placeholder="替换为（可留空）">
    <label><input id="seriesFindCase" type="checkbox"> 区分大小写</label>
    <div class="series-context-menu-group"><button class="btn" onclick="findSeriesText(-1)">上一处</button><button class="btn" onclick="findSeriesText(1)">下一处</button><button class="btn" onclick="replaceSeriesText(false)">替换当前</button><button class="btn" onclick="replaceSeriesText(true)">替换全部</button></div>
    <p id="seriesFindFeedback" role="status"></p></section>
    <section class="series-detail-block"><h3>选择性粘贴</h3><p>使用最近一次在本表复制的内容；格式粘贴不改变文字。</p>
    <button class="btn" onclick="pasteSeriesSpecial('values')">仅粘贴值</button><button class="btn" onclick="pasteSeriesSpecial('formats')">仅粘贴格式</button><button class="btn" onclick="pasteSeriesSpecial('skip')">跳过空白</button><button class="btn" onclick="pasteSeriesSpecial('transpose')">转置粘贴</button></section>
    <section class="series-detail-block"><h3>赋值与填充</h3>
    <input class="input" id="seriesFillValue" placeholder="统一填入的文字（可留空）">
    <label><input id="seriesFillOverwrite" type="checkbox"> 允许覆盖已有内容</label>
    <div><button class="btn" onclick="fillSeriesCells('value')">统一赋值</button><button class="btn" onclick="fillSeriesCells('down')">向下复制</button><button class="btn" onclick="fillSeriesCells('right')">向右复制</button></div>
    <div><input class="input" id="seriesSequenceStart" placeholder="起始序号或 YYYY-MM-DD" value="1"><input class="input" id="seriesSequenceStep" type="number" value="1" aria-label="递增步长"><button class="btn" onclick="fillSeriesCells('sequence')">按行递增</button></div></section></div>`,
    '<button class="btn" onclick="closeSeriesSide()">关闭</button>');
}
function seriesToolModels(){
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns),selected=new Set((state.seriesToolCells||[]).map(cell=>`${cell.childId}:${cell.field}`)),models=[];
  for(let row=0;row<items.length;row++)for(let column=0;column<columns.length;column++){
    const item=items[row],columnDef=columns[column];if(selected.has(`${item.id}:${columnDef.key}`))models.push({item,columnDef,row,column,value:String(seriesCellValue(item,columnDef.key)??'')});
  }
  return models;
}
function seriesFindMatches(){
  const query=$('seriesFindText')?.value||'';if(!query)return [];
  const escaped=query.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),pattern=new RegExp(escaped,$('seriesFindCase')?.checked?'g':'gi');
  let models=seriesToolModels();
  if(!$('seriesFindSelectionOnly')?.checked){const columns=currentSeriesVisibleColumns();models=seriesFilteredItems(columns).flatMap((item,row)=>columns.map((columnDef,column)=>({item,columnDef,row,column,value:String(seriesCellValue(item,columnDef.key)??'')})));}
  const matches=[];
  for(const model of models)for(const match of model.value.matchAll(pattern)){
    if(matches.length>=10000){toast('匹配超过 10000 处，请缩小查找范围');return matches;}
    matches.push({...model,matchStart:match.index,matchEnd:match.index+match[0].length,matchText:match[0]});
  }
  return matches;
}

function findSeriesText(direction){
  const matches=seriesFindMatches(),feedback=$('seriesFindFeedback');if(!matches.length){if(feedback)feedback.textContent='没有匹配内容';return;}
  const previous=(state.seriesFindIndex??-1)<0?(direction<0?0:-1):state.seriesFindIndex;
  state.seriesFindIndex=(previous+direction+matches.length)%matches.length;
  const model=matches[state.seriesFindIndex];state.seriesCellMultiSelection.clear();state.seriesCellSelection={startRow:model.row,endRow:model.row,startColumn:model.column,endColumn:model.column};applySeriesCellSelectionStyles();
  document.querySelector(`#seriesChildTableHost td[data-series-row-index="${model.row}"][data-series-column-index="${model.column}"]`)?.scrollIntoView({block:'nearest',inline:'nearest'});
  if(feedback)feedback.textContent=`第 ${state.seriesFindIndex+1} / ${matches.length} 处 · ${seriesCellAddress(model.row,model.column)}`;
}
async function replaceSeriesText(all){
  const workspace=state.seriesWorkspace,matches=seriesFindMatches(),query=$('seriesFindText')?.value||'',replacement=$('seriesReplaceText')?.value||'';
  if(!query||!matches.length)return toast('没有可替换的匹配内容');
  const index=Math.max(0,state.seriesFindIndex??0)%matches.length,chosen=(all?matches:[matches[index]]).filter(model=>seriesCellEditable(model.columnDef)&&model.matchText!==replacement),groups=new Map();
  for(const model of chosen){const key=`${model.item.id}:${model.columnDef.key}`;if(!groups.has(key))groups.set(key,{model,edits:[]});groups.get(key).edits.push({start:model.matchStart,end:model.matchEnd,text:replacement});}
  const updates=[];
  for(const {model,edits} of groups.values()){
    if(edits.length>1000)return toast('同一单元格匹配超过 1000 处，请缩小范围后分批替换');
    let value=model.value;for(const edit of edits.slice().sort((a,b)=>b.start-a.start))value=value.slice(0,edit.start)+edit.text+value.slice(edit.end);
    updates.push({childId:model.item.id,field:model.columnDef.key,value,edits});
  }
  if(!updates.length)return toast('匹配项只读或内容相同，无需修改');
  if(state.seriesWorkspace!==workspace)return;
  try{await saveSeriesCellBatch(updates,{label:all?'替换全部匹配内容':'替换当前匹配内容'});state.seriesFindIndex=all?-1:index-1;const feedback=$('seriesFindFeedback');if(feedback)feedback.textContent=`已替换 ${chosen.length} 处，可撤销`;}catch(e){toast(e.message);}
}

function seriesSequenceValue(start,step,index){
  if(/^\d{4}-\d{2}-\d{2}$/.test(start)){
    const date=new Date(start+'T00:00:00Z');if(!Number.isFinite(date.getTime())||date.toISOString().slice(0,10)!==start)throw new Error('起始日期无效');
    if(!Number.isInteger(step))throw new Error('日期步长必须是整数天');date.setUTCDate(date.getUTCDate()+step*index);const result=date.toISOString().slice(0,10);if(!/^\d{4}-\d{2}-\d{2}$/.test(result))throw new Error('日期序列超出支持范围');return result;
  }
  if(!/^-?\d+$/.test(start)||!Number.isSafeInteger(step))throw new Error('序号起点和步长应为整数，或使用 YYYY-MM-DD 日期');
  const result=BigInt(start)+BigInt(step)*BigInt(index),width=start.startsWith('0')?start.length:0;
  return String(result).padStart(width,'0');
}
async function fillSeriesCells(mode){
  const models=seriesToolModels(),overwrite=$('seriesFillOverwrite')?.checked,updates=[];
  if(!models.length)return toast('请先选择区域，再打开表格工具');
  const rows=[...new Set(models.map(model=>model.row))].sort((a,b)=>a-b),columns=[...new Set(models.map(model=>model.column))].sort((a,b)=>a-b);
  try{
    const start=$('seriesSequenceStart')?.value||'1',step=Number($('seriesSequenceStep')?.value||1);
    for(const model of models){
      if(!seriesCellEditable(model.columnDef)||(!overwrite&&model.value.trim()))continue;
      let value=$('seriesFillValue')?.value||'';
      if(mode==='down')value=models.find(source=>source.column===model.column&&source.row===rows[0])?.value??'';
      if(mode==='right')value=models.find(source=>source.row===model.row&&source.column===columns[0])?.value??'';
      if(mode==='sequence')value=seriesSequenceValue(start,step,rows.indexOf(model.row));
      updates.push({childId:model.item.id,field:model.columnDef.key,value});
    }
    await saveSeriesCellBatch(updates,{label:'批量赋值或填充'});
  }catch(e){toast(e.message);}
}
async function pasteSeriesSpecial(mode){
  const copied=state.seriesTableClipboard,models=seriesToolModels();
  if(!copied||!models.length)return toast('请先复制内容，并选择目标区域后打开表格工具');
  if(state.seriesCut)return toast('剪切移动请使用普通粘贴');
  let matrix=copied.matrix.map(row=>row.slice()),formats=copied.formats||matrix.map(row=>row.map(()=>({})));
  if(mode==='transpose'){const width=Math.max(...matrix.map(row=>row.length));matrix=Array.from({length:width},(_,column)=>matrix.map(row=>row[column]??''));formats=Array.from({length:width},(_,column)=>formats.map(row=>row[column]||{}));}
  const rowStart=Math.min(...models.map(model=>model.row)),colStart=Math.min(...models.map(model=>model.column)),columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns);
  if(rowStart+matrix.length>items.length||colStart+Math.max(...matrix.map(row=>row.length))>columns.length)return toast('目标空间不足，请先插入足够的行列');
  const height=matrix.length,width=Math.max(...matrix.map(row=>row.length));
  if(models.length>1){
    const selected=new Set(models.map(model=>`${model.row}:${model.column}`));
    if(models.length!==height*width||matrix.some((row,r)=>row.some((_,c)=>!selected.has(`${rowStart+r}:${colStart+c}`))))return toast('复制区域与目标选区形状不一致，请选择一个起始单元格或同样大小的矩形区域');
  }
  const updates=[],formatUpdates=[];
  for(let row=0;row<matrix.length;row++)for(let col=0;col<matrix[row].length;col++){
    const item=items[rowStart+row],column=columns[colStart+col];
    if(!seriesCellEditable(column))return toast('目标包含只读字段，请调整粘贴范围');
    if(mode==='skip'&&!String(matrix[row][col]).trim())continue;
    if(mode==='formats')formatUpdates.push({childId:item.id,field:column.key,before:item.cell_formats?.[column.key]||{},format:cloneSeriesCellFormat(formats[row]?.[col])});
    else updates.push({childId:item.id,field:column.key,value:String(matrix[row][col])});
  }
  try{if(mode==='formats'){await saveSeriesCellFormatBatch(formatUpdates,{label:'仅粘贴格式'});renderSeriesChildTable();}else await saveSeriesCellBatch(updates,{label:'选择性粘贴'});}catch(e){toast(e.message);}
}

function seriesIcon(name) {
  const paths = {
    overview:'M4 4h6v7H4zM14 4h6v4h-6zM4 15h6v5H4zM14 12h6v8h-6z',
    children:'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM3 9h18M3 14.5h18M10 9v11',
    public:'M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9Zm0 0v6h6M8 12h8M8 16h6',
    back:'m14.5 5-7 7 7 7', down:'m6 9 6 6 6-6', next:'m9 5 7 7-7 7',
    edit:'m15 5 4 4M4 20l4.6-1.1L20 7.5a2.8 2.8 0 0 0-4-4L4.9 15Z',
    done:'m4 12 5 5L20 6', add:'M12 5v14M5 12h14',
    intake:'M5 7v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7M3 3h18v4H3zM12 11v6m-3-3h6',
    agenda:'M7 3v4m10-4v4M3 10h18M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM7 14h2m3 0h2m-7 3h2',
    overdue:'M12 7v5l3 2m6-2a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z',
    upcoming:'M4 4h16v16H4zM8 2v4m8-4v4M4 9h16M8.5 14l2.5 2.5 4.5-5',
    needs_review:'M3 10a7 7 0 1 1 14 0 7 7 0 0 1-14 0m12 5 6 6M10 7v3m0 3h.01',
    summary:'M12 3a9 9 0 1 0 9 9h-9V3Zm4 0v5h5a8 8 0 0 0-5-5Z',
    ai:'M10 4c1 6 2 8 8 9-6 1-7 2-8 8-1-6-2-7-8-8 6-1 7-3 8-9Zm8-2v6m-3-3h6',
    search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
    undo:'M9 5 3 11l6 6M3 11h11a6 6 0 0 1 6 6v2',
    redo:'m15 5 6 6-6 6m6-6H10a6 6 0 0 0-6 6v2',
    trash:'M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15m-8 4v7m4-7v7',
    filter:'M4 6h16M7 12h10m-7 6h4',
  };
  return `<svg class="series-icon" width="16" height="16" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
}

function seriesWorkspaceMainToolsHtml(stats={}) {
  if(state.seriesWorkspaceTab!=='children')return '';
  const hiddenCount=(state.seriesWorkspace?.children||[]).filter(item=>item.source_status!=='deleted'&&Number(item.series_row_hidden||0)===1).length;
  const editing=!isOfflineReadonly()&&state.seriesTableEditMode;
  if(!editing&&['insert','view'].includes(state.seriesRibbonTab))state.seriesRibbonTab='start';
  const active=state.seriesRibbonTab||'start';
  const gapLabel = state.seriesGapFilter && SERIES_DATA_GAP_LABELS[state.seriesGapFilter];
  const gapBanner = gapLabel ? `<div class="series-gap-banner"><strong>${gapLabel}</strong><button type="button" class="btn" id="seriesGapClear" onclick="clearSeriesDataGap()">恢复原筛选</button></div>` : '';
  const editToggle = isOfflineReadonly() ? '' : `<button class="series-workspace-edit-toggle ${editing?'active':''}" type="button" onclick="toggleSeriesTableEditMode()">${seriesIcon(editing?'done':'edit')}${editing?'完成编辑':'编辑主表'}</button>`;
  const search = `<label class="series-search">${seriesIcon('search')}<input class="input series-main-search" aria-label="搜索表格内容" placeholder="搜索表格内容" value="${esc(state.seriesChildQuery)}" oninput="filterSeriesChildren(this)"></label>`;
  const stages = ['', ...Object.keys(stats.stage_distribution||{})].map(stage =>
    `<button class="btn" type="button" data-series-stage="${esc(stage)}" aria-pressed="${stage===(state.seriesStageFilter||'')}" onclick="filterSeriesChildren(this)">${esc(stage||'全部阶段')}</button>`
  ).join('');
  return `${gapBanner}<div class="series-grid-tools-head">
    ${seriesWorkspaceRibbonTabsHtml()}
    <div class="series-ribbon" aria-label="主表工具栏">
    ${editing?'':search}
    <div class="series-ribbon-group" data-ribbon-panel="start" ${active==='start'?'':'hidden'}><div>${editing?`<button class="btn" id="seriesUndoButton" title="撤销" aria-label="撤销" onclick="undoSeriesEdit()" ${state.seriesUndoStack.length?'':'disabled'}>${seriesIcon('undo')}</button><button class="btn" id="seriesRedoButton" title="重做" aria-label="重做" onclick="redoSeriesEdit()" ${state.seriesRedoStack.length?'':'disabled'}>${seriesIcon('redo')}</button><button class="btn" onclick="seriesClipboardMenuAction('copy')">复制</button><button class="btn" onclick="seriesClipboardMenuAction('cut')">剪切</button><button class="btn" onclick="seriesClipboardMenuAction('paste')">粘贴</button>${seriesSheetBarHtml()}`:'<span class="series-ribbon-label" id="seriesBrowseCount"></span>'}</div></div>
    ${editing?`<div class="series-ribbon-group" data-ribbon-panel="insert" ${active==='insert'?'':'hidden'}><span class="series-ribbon-label">行和列</span><div><button class="btn" onclick="openSeriesInsertRowsPanel()">插入行</button><button class="btn" onclick="openSeriesInsertColumnsPanel()">插入列</button><button class="btn" onclick="openSeriesColumnManager()">管理列</button><button class="btn danger" id="seriesDeleteSelectedRows" onclick="deleteSelectedSeriesRows()" ${state.seriesSelectedChildIds.size?'':'disabled'}>删除所选行</button></div></div>`:''}
    <div class="series-ribbon-group" data-ribbon-panel="data" ${active==='data'?'':'hidden'}><div>${editing?search:''}<button class="btn" onclick="clearSeriesTableFilters()">清除筛选和排序</button>${editing?'<button class="btn" onclick="openSeriesToolsPanel()">查找与填充</button>':''}<div class="series-stages" role="group" aria-label="按阶段筛选">${stages}</div></div></div>
    ${editing?`<div class="series-ribbon-group" data-ribbon-panel="view" ${active==='view'?'':'hidden'}><span class="series-ribbon-label">视图</span><div><button class="btn" onclick="openSeriesAdvancedPanel()">视图与列设置</button><button class="btn" id="seriesHiddenRowsToggle" onclick="toggleSeriesHiddenRowsView()">${state.seriesShowHiddenRows?'收起隐藏行':'显示隐藏行'}${hiddenCount?`（${hiddenCount}）`:''}</button><button class="btn" id="seriesHideSelectedRows" onclick="setSelectedSeriesRowsHidden(${state.seriesShowHiddenRows?'false':'true'})" ${state.seriesSelectedChildIds.size?'':'disabled'}>${state.seriesShowHiddenRows?'恢复所选行':'隐藏所选行'}</button></div></div>`:''}
    </div>
    <div class="series-grid-tools-actions">${seriesIntakeButtonHtml()}${editToggle}</div>
  </div>`;
}
async function filterSeriesChildren(control) {
  const search=control.matches('input');
  // A pending blur save can reject the redraw. Keep the controls and displayed rows in sync.
  if (seriesPendingCellSaves.size) await Promise.all([...seriesPendingCellSaves]);
  if (!control.isConnected) return;
  if (document.querySelector('#seriesChildTableHost .series-cell-rich-input[data-series-dirty]')) {
    if (search) control.value=state.seriesChildQuery;
    return toast('请先保存单元格，或按 Esc 放弃修改');
  }
  if (search) state.seriesChildQuery=control.value;
  else {
    state.seriesStageFilter=control.dataset.seriesStage;
    for (const item of control.parentElement.children) item.setAttribute('aria-pressed',String(item===control));
  }
  renderSeriesChildTable();
}
function seriesIntakeButtonHtml() {
  return isOfflineReadonly() ? '' : `<button type="button" class="series-intake-entry" onclick="openSeriesIntake()">${seriesIcon('intake')}材料收案</button>`;
}
function seriesWorkspaceRibbonTabsHtml() {
  if(state.seriesWorkspaceTab!=='children')return '';
  const editing=!isOfflineReadonly()&&state.seriesTableEditMode;
  const active=state.seriesRibbonTab||'start';
  const tabs=editing?[['start','开始'],['insert','插入'],['data','数据'],['view','视图']]:[['start','浏览'],['data','数据']];
  return `<div class="series-ribbon-tabs" role="tablist" aria-label="表格工具分类" data-active="${active}">${tabs.map(([key,label])=>`<button type="button" role="tab" data-ribbon-tab="${key}" aria-selected="${active===key}" class="${active===key?'active':''}" onclick="setSeriesRibbonTab('${key}')">${label}</button>`).join('')}</div>`;
}
function setSeriesRibbonTab(tab){
  if(!['start','insert','data','view'].includes(tab))return;
  state.seriesRibbonTab=tab;
  const tabs=document.querySelector('.series-ribbon-tabs');if(tabs)tabs.dataset.active=tab;
  document.querySelectorAll('[data-ribbon-panel]').forEach(panel=>panel.hidden=panel.dataset.ribbonPanel!==tab);
  document.querySelectorAll('[data-ribbon-tab]').forEach(button=>{const active=button.dataset.ribbonTab===tab;button.classList.toggle('active',active);button.setAttribute('aria-selected',String(active));});
}
function seriesPublicInfoHtml(data) {
  if(state.seriesPublicEditMode)return `<div class="series-tab-panel public series-public-edit">
    <div class="series-public-edit-intro"><strong>编辑公共信息</strong><span>以下修改适用于整个系列。</span>
      <button type="button" class="btn" onclick="cancelSeriesPublicEdit()">取消</button>
      <button type="button" class="btn primary" onclick="saveSeriesTemplate()">保存公共信息</button>
    </div>
    ${seriesParentFormHtml(data,false)}
  </div>`;
  const stats=data.stats||{}, profile=data.profile||{}, contactData=seriesPublicContactData(data);
  const offline=isOfflineReadonly();
  const parties=data.parties||[];
  const relatedParties=parties.length?[]:(data.child_party_rollup||seriesAssociatedParties(data));
  const partyHtml=parties.map(item=>`<div class="series-public-party"><strong>${esc(item.name||'未填写名称')} <span class="tag">${esc(item.role||item.client_type||(item.party_group==='client'?'委托人':'其他当事人'))}</span></strong>${item.party_group==='client'?`<span class="series-public-party-meta">联系人：${esc(item.client_contact_person||'未录入')} · 电话：${esc(item.client_phone||'未录入')}${item.client_legal_representative?` · 法定代表人：${esc(item.client_legal_representative)}`:''}</span>`:''}<span class="series-public-party-meta">${esc([item.credit_code||item.client_identity_code,item.client_registration_status,item.client_registered_capital,item.client_address].filter(Boolean).join(' · '))}</span></div>`).join('')||'<span class="contact-empty">暂无共同当事人</span>';
  const claims=(data.common_claims||[]).map(item=>`<li><strong>${esc(item.claim_text||item.claim_code||'请求项')}</strong>${item.amount_text?` · ${esc(item.currency||'CNY')} ${esc(item.amount_text)}`:''}${item.legal_basis?`<br><span class="series-paste-help">${esc(item.legal_basis)}</span>`:''}</li>`).join('')||'<li>暂无共同请求</li>';
  const inline=state.seriesPublicInlineEditKey;
  const fieldAttrs=key=>`data-series-public-field-key="${esc(key)}"`;
  const textSection=(field,label,value,content='')=>{if(seriesPublicFieldHidden(field))return '';label=seriesPublicFieldLabel(field,label);return inline===field?`<section class="series-public-section series-public-inline-edit" ${fieldAttrs(field)}><h3>${esc(label)}</h3><textarea aria-label="${esc(label)}" class="input series-public-inline-value" id="seriesPublicInlineValue" oninput="resizeSeriesPublicInlineEditor(this)">${esc(value)}</textarea><p><button class="btn" type="button" onclick="cancelSeriesPublicInlineEdit()">取消</button><button class="btn primary" type="button" onclick="saveSeriesPublicField('${esc(field)}')">保存</button></p></section>`:`<section class="series-public-section" ${fieldAttrs(field)}><h3>${esc(label)} <button class="btn" type="button" onclick="openSeriesPublicFieldEditor('${esc(field)}')">编辑</button></h3>${content||`<p>${formatMulti(String(value||'暂无记录'))}</p>`}</section>`;};
  const customEditor=(key='',label='',value='')=>`<section class="series-public-section series-public-inline-edit" ${key?fieldAttrs(key):''}>
    <h3>${key?'编辑':'新增'}自定义字段</h3>
    <label class="series-custom-label" for="seriesCustomFieldLabel">字段名称</label>
    <input class="input" id="seriesCustomFieldLabel" value="${esc(label)}" placeholder="例如：共同争议焦点">
    <label class="series-custom-label" for="seriesCustomFieldValue">字段内容</label>
    <textarea class="input series-public-inline-value" id="seriesCustomFieldValue" oninput="resizeSeriesPublicInlineEditor(this)" placeholder="填写字段内容">${esc(value)}</textarea>
    <p><button class="btn" type="button" onclick="cancelSeriesPublicInlineEdit()">取消</button><button class="btn primary" type="button" onclick="saveSeriesPublicField(this.closest('section').dataset.seriesPublicFieldKey || 'custom:')">保存</button></p>
  </section>`;
  const customFields=(profile.custom_fields||[]).map(field=>{
    const fieldKey=`custom:${field.key}`;
    if(seriesPublicFieldHidden(fieldKey))return '';
    const label=seriesPublicFieldLabel(fieldKey,field.label);
    if(inline===fieldKey)return customEditor(fieldKey,label,field.value);
    return `<section class="series-public-section" ${fieldAttrs(fieldKey)}><h3>${esc(label)} <button class="btn" type="button" onclick="openSeriesPublicFieldEditor(this.closest('section').dataset.seriesPublicFieldKey)">编辑</button></h3><p>${formatMulti(String(field.value||'暂无记录'))}</p></section>`;
  }).join('');
  const newCustomField=offline?'':inline==='custom:'?customEditor():`<section class="series-public-section series-public-add"><button class="btn" type="button" onclick="openSeriesCustomFieldEditor()">${seriesIcon('add')}新增自定义字段</button></section>`;
  return `<div class="series-tab-panel public">
    <div class="series-stats">
      ${seriesStat('子案总数',stats.total||0)}${seriesStat('在办',stats.active||0)}${seriesStat('已结案',stats.archived||0)}
      ${seriesStat('过去日期记录',offline?'—':stats.overdue||0,'',offline?'离线时不可用':'含历史日程')}
      ${seriesStat('未来 7 日记录',offline?'—':stats.next_7_days||0,'',offline?'离线时不可用':'')}
      ${seriesOverviewAmountHtml(stats)}
    </div>
    <aside class="series-public-rail">
      <div class="series-public-index-title">公共信息${offline?'':`<button type="button" onclick="openSeriesPublicFieldOrderPanel()">排列字段</button>`}</div>
      <nav class="series-public-index" aria-label="公共信息目录"></nav>
      ${offline?'':`<button type="button" class="series-public-edit-all" onclick="editSeriesTemplate()">${seriesIcon('edit')}编辑公共信息</button>`}
    </aside>
    <div class="series-public-grid">
      ${seriesPublicFieldHidden('parties')?'':inline==='parties'?`<section class="series-public-section series-public-inline-edit full" ${fieldAttrs('parties')}><h3>${esc(seriesPublicFieldLabel('parties','共同当事人'))}</h3>${seriesPartyEditorHtml(parties,'seriesPublicParties',false)}<p><button class="btn" type="button" onclick="cancelSeriesPublicInlineEdit()">取消</button><button class="btn primary" type="button" onclick="saveSeriesPublicField('parties')">保存</button></p></section>`:`<section class="series-public-section full" ${fieldAttrs('parties')}><h3>${esc(seriesPublicFieldLabel('parties','共同当事人'))} <button class="btn" type="button" onclick="openSeriesPublicFieldEditor('parties')">编辑</button></h3><div class="series-public-parties">${partyHtml}</div>${relatedParties.length?`<p class="series-paste-help">子案涉及：${esc(relatedParties.map(item=>item.name).filter(Boolean).join('、'))}</p>`:''}</section>`}
      ${textSection('title','系列案件名称',data.title||'')}
      ${inline==='case_type'?`<section class="series-public-section series-public-inline-edit" ${fieldAttrs('case_type')}><h3>${esc(seriesPublicFieldLabel('case_type','案件类型（案由）'))}</h3>${seriesLookupInput('seriesPublicCaseType',data.case_type||'','case_types','搜索或选择案件类型')}<p><button class="btn" type="button" onclick="cancelSeriesPublicInlineEdit()">取消</button><button class="btn primary" type="button" onclick="saveSeriesPublicField('case_type')">保存</button></p></section>`:textSection('case_type','案件类型（案由）',data.case_type||'')}
      ${seriesPublicFieldHidden('current_stage')?'':inline==='current_stage'?`<section class="series-public-section series-public-inline-edit" ${fieldAttrs('current_stage')}><h3>${esc(seriesPublicFieldLabel('current_stage','当前阶段（系列层）'))}</h3>${seriesLookupInput('seriesPublicInlineValue',data.current_stage||'','stages','选择当前阶段')}<p><button class="btn" type="button" onclick="cancelSeriesPublicInlineEdit()">取消</button><button class="btn primary" type="button" onclick="saveSeriesPublicField('current_stage')">保存</button></p></section>`:textSection('current_stage','当前阶段（系列层）',data.current_stage||'')}
      ${textSection('common_facts','共同基本案情',profile.common_facts||'')}
      ${textSection('common_contract_terms','共同合同条款',profile.common_contract_terms||'')}
      ${inline==='common_claims'?`<section class="series-public-section series-public-inline-edit full" ${fieldAttrs('common_claims')}>
        <h3>${esc(seriesPublicFieldLabel('common_claims','共同诉讼／仲裁请求'))}</h3>${seriesPublicClaimEditorHtml(data.common_claims||[])}
        <p><button class="btn" type="button" onclick="cancelSeriesPublicInlineEdit()">取消</button><button class="btn primary" type="button" onclick="saveSeriesPublicField('common_claims')">保存</button></p></section>`
        :textSection('common_claims','共同诉讼／仲裁请求','',`<ol class="series-public-list">${claims}</ol>`)}
      ${seriesPublicFieldHidden('stage_distribution')?'':`<section class="series-public-section" ${fieldAttrs('stage_distribution')}><h3>${esc(seriesPublicFieldLabel('stage_distribution','子案阶段分布'))}</h3><p>${esc(seriesStageText(stats.stage_distribution))}</p></section>`}
      ${customFields}
      ${seriesPublicFieldHidden('series_memo')?'':inline==='series_memo'?`<section class="series-public-section series-public-inline-edit full series-public-contact" ${fieldAttrs('series_memo')}><h3>${esc(seriesPublicFieldLabel('series_memo','共同联系与备忘'))}</h3><div class="series-paste-help series-public-contact-help">可按类别添加多组联系人和案件备忘。</div><div class="series-form-grid series-public-inline-contact-form"><div class="full">${contactEditorHtml(contactData,{includeDisplayColumns:false,publicEditor:true})}</div></div><p><button class="btn" type="button" onclick="cancelSeriesPublicInlineEdit()">取消</button><button class="btn primary" type="button" onclick="saveSeriesPublicField('series_memo')">保存</button></p></section>`:`<section class="series-public-section full series-public-contact" ${fieldAttrs('series_memo')}><h3>${esc(seriesPublicFieldLabel('series_memo','共同联系与备忘'))} <button class="btn" type="button" onclick="openSeriesPublicFieldEditor('series_memo')">编辑联系与备忘</button></h3>${caseContactHub(contactData, false, { includeMemo: true })}</section>`}
      ${newCustomField}
    </div>
  </div>`;
}
function resizeSeriesPublicInlineEditor(input) {
  const scrollTop=input.scrollTop;
  input.style.height='auto';
  input.style.height=`${input.scrollHeight+input.offsetHeight-input.clientHeight}px`;
  input.scrollTop=scrollTop;
}
function seriesPublicFieldSettings(){return state.seriesWorkspace?.profile?.public_field_settings||[];}
function seriesPublicFieldSetting(key){return seriesPublicFieldSettings().find(item=>item.key===key)||{};}
function seriesPublicFieldLabel(key,fallback){return seriesPublicFieldSetting(key).label||fallback;}
function seriesPublicFieldHidden(key){return seriesPublicFieldSetting(key).hidden===true;}
function seriesPublicValue(data,field) {
  const profile=data.profile||{};
  const text=value=>String(value??'').trim();
  if (field==='parties') return (data.parties||[]).map(row=>({
    id:Number(row.id), party_group:row.party_group==='client'?'client':'other',
    role:text(row.role), name:text(row.name), credit_code:text(row.credit_code),
  }));
  if (field==='common_claims') return (data.common_claims||[]).map(row=>({
    id:Number(row.id),
    ...Object.fromEntries(Object.keys(SERIES_PUBLIC_CLAIM_FIELDS).map(key=>[key,text(row[key])])),
  }));
  if (field.startsWith('custom:')) {
    const row=(profile.custom_fields||[]).find(item=>item.key===field.slice(7));
    return row?{...row}:null;
  }
  if (field==='public_field_settings') return (profile[field]||[]).map(item=>({...item}));
  if (field==='public_field_order') return [...(profile[field]||[])];
  if (field==='series_memo') return seriesPublicContactData(data).memo;
  if (field==='common_facts'||field==='common_contract_terms') return text(profile[field]);
  return text(data[field]);
}
function seriesPublicChanges(workspace,next,initial,expectedValues) {
  return Object.fromEntries(Object.entries(next).flatMap(([field,value])=>{
    const expected=expectedValues?expectedValues[field]:seriesPublicValue(workspace,field);
    return JSON.stringify(value)===JSON.stringify(initial?initial[field]:expected)
      ? [] : [[field,{expected,value}]];
  }));
}
function prepareSeriesPublicFieldOrder() {
  const body = $('seriesWorkspaceBody');
  const grid = body.querySelector('.series-public-grid');
  if (!grid) return;
  const nav = body.querySelector('.series-public-index');
  const order = state.seriesWorkspace.profile?.public_field_order || [];
  const rank = new Map(order.map((key,index)=>[key,index]));
  const fields = [...grid.querySelectorAll(':scope > [data-series-public-field-key]')];
  const position = field => rank.get(field.dataset.seriesPublicFieldKey) ?? order.length;
  fields.sort((a,b)=>position(a)-position(b));
  grid.prepend(...fields);
  nav.replaceChildren();
  const offline = isOfflineReadonly();
  fields.forEach((field, i) => {
    field.id = `seriesPublicSection${i}`;
    const heading = field.querySelector('h3');
    const edit = heading.querySelector('button');
    const label = field.querySelector('#seriesCustomFieldLabel')?.value || heading.firstChild?.textContent.trim() || '未命名字段';
    if (offline) edit?.remove();
    else if (edit) {
      edit.innerHTML = seriesIcon('edit') + '编辑';
      edit.setAttribute('aria-label', '编辑' + label);
    }
    const button = document.createElement('button');
    button.type = 'button';
    const caption = document.createElement('span');
    button.title = caption.textContent = label;
    button.append(caption);
    button.setAttribute('aria-controls', field.id);
    button.onclick = () => {
      const rail = nav.parentElement;
      const inset = getComputedStyle(nav).flexDirection === 'row' ? rail.offsetHeight + 12 : 12;
      body.scrollTop += field.getBoundingClientRect().top - body.getBoundingClientRect().top - inset;
      heading.tabIndex = -1;
      heading.focus({preventScroll:true});
      syncSeriesPublicIndex(button);
    };
    nav.append(button);
  });
  requestAnimationFrame(()=>syncSeriesPublicIndex());
}

function syncSeriesPublicIndex(target) {
  const body = $('seriesWorkspaceBody');
  const nav = body.querySelector('.series-public-index');
  if (!nav?.firstElementChild) return;
  const rail = nav.parentElement;
  const narrow = getComputedStyle(nav).flexDirection === 'row';
  const top = body.getBoundingClientRect().top + (narrow ? rail.offsetHeight : 0) + 20;
  const previous = nav.querySelector('[aria-current]');
  let active = nav.firstElementChild;
  if (target?.parentElement === nav) active = target;
  else if (body.scrollTop > 0 && body.scrollTop + body.clientHeight >= body.scrollHeight - 1) {
    // Several short sections can share the last viewport.
    active = previous && $(previous.getAttribute('aria-controls')).getBoundingClientRect().top >= top - 12
      ? previous : nav.lastElementChild;
  } else {
    for (const button of nav.children) {
      if ($(button.getAttribute('aria-controls')).getBoundingClientRect().top > top) break;
      active = button;
    }
  }
  if (active === previous) return;
  previous?.removeAttribute('aria-current');
  active.setAttribute('aria-current','location');
  const viewport = nav.getBoundingClientRect(), item = active.getBoundingClientRect();
  if (item.top < viewport.top || item.bottom > viewport.bottom) nav.scrollTop += item.top - viewport.top;
  if (item.left < viewport.left || item.right > viewport.right) nav.scrollLeft += item.left - viewport.left;
}
function seriesPublicFieldDefinitions(){const custom=(state.seriesWorkspace?.profile?.custom_fields||[]).map(field=>({key:`custom:${field.key}`,label:seriesPublicFieldLabel(`custom:${field.key}`,field.label||'未命名自定义字段'),custom:true}));return [{key:'parties',label:'共同当事人'},{key:'title',label:'系列案件名称'},{key:'case_type',label:'案件类型（案由）'},{key:'current_stage',label:'当前阶段（系列层）'},{key:'common_facts',label:'共同基本案情'},{key:'common_contract_terms',label:'共同合同条款'},{key:'common_claims',label:'共同诉讼／仲裁请求'},{key:'stage_distribution',label:'子案阶段分布'},...custom,{key:'series_memo',label:'共同联系与备忘'}].map(field=>({...field,label:seriesPublicFieldLabel(field.key,field.label)}));}
function currentSeriesPublicFieldOrder(){const fields=seriesPublicFieldDefinitions(),valid=new Set(fields.map(field=>field.key)),saved=state.seriesWorkspace?.profile?.public_field_order||[];return [...saved.filter(key=>valid.has(key)),...fields.map(field=>field.key).filter(key=>!saved.includes(key))];}
function renderSeriesPublicFieldOrderPanel() {
  const host=$('seriesPublicFieldOrderList'), draft=state.seriesSideSession?.publicFields;
  if (!host||!draft) return;
  const definitions=new Map(seriesPublicFieldDefinitions().map(field=>[field.key,field]));
  host.innerHTML=draft.order.map((key,index)=>{
    const field=definitions.get(key), setting=draft.settings.find(item=>item.key===key);
    const hidden=setting?.hidden===true, label=setting?.label||field?.label||key, custom=key.startsWith('custom:');
    return `<div class="series-column-item ${hidden?'is-hidden':''}" data-series-public-field-key="${esc(key)}" draggable="true"
      ondragstart="startSeriesPublicFieldOrderDrag(event,this.dataset.seriesPublicFieldKey)" ondragover="dragOverSeriesPublicFieldOrder(event)" ondragleave="event.currentTarget.classList.remove('drag-over')"
      ondrop="dropSeriesPublicFieldOrder(event,this.dataset.seriesPublicFieldKey)" ondragend="finishSeriesPublicFieldOrderDrag()">
      <span>${index+1}</span><strong>⋮⋮</strong><input class="input" aria-label="字段名称" value="${esc(label)}" oninput="updateSeriesPublicFieldLabel(this.parentElement.dataset.seriesPublicFieldKey,this.value)">
      <button class="btn" type="button" onclick="toggleSeriesPublicFieldHidden(this.parentElement.dataset.seriesPublicFieldKey)">${hidden?'显示':'隐藏'}</button>
      ${custom?`<button class="btn danger" type="button" onclick="deleteSeriesCustomFieldFromManager(this.parentElement.dataset.seriesPublicFieldKey)">删除字段</button>`:''}</div>`;
  }).join('');
}
async function openSeriesPublicFieldOrderPanel() {
  if (!requireOnlineAction() || !await canLeaveSeriesPublicEditor()) return;
  discardSeriesPublicEditor();
  showSeriesSide('排列字段','可调整字段顺序、名称和显示状态。',
    '<div class="series-column-list" id="seriesPublicFieldOrderList"></div>',
    '<button class="btn" onclick="closeSeriesSide()">取消</button><button class="btn" onclick="resetSeriesPublicFieldOrder()">恢复默认顺序</button><button class="btn primary" onclick="saveSeriesPublicFieldOrder()">保存字段设置</button>');
  const workspace=state.seriesWorkspace;
  const order=currentSeriesPublicFieldOrder();
  state.seriesSideSession.publicFields={
    initialOrder:[...order], order, settings:seriesPublicValue(workspace,'public_field_settings'), removed:new Set(),
  };
  renderSeriesWorkspace();
  renderSeriesPublicFieldOrderPanel();
}
function updateSeriesPublicFieldLabel(key,label) {
  const draft=state.seriesSideSession?.publicFields;
  if (!draft) return;
  const entry=draft.settings.find(item=>item.key===key);
  if (entry) entry.label=label.trim();
  else draft.settings.push({key,label:label.trim(),hidden:false});
}
function toggleSeriesPublicFieldHidden(key) {
  const draft=state.seriesSideSession?.publicFields;
  if (!draft) return;
  const entry=draft.settings.find(item=>item.key===key);
  if (entry) entry.hidden=!entry.hidden;
  else draft.settings.push({key,label:'',hidden:true});
  renderSeriesPublicFieldOrderPanel();
}
async function deleteSeriesCustomFieldFromManager(key) {
  const draft=state.seriesSideSession?.publicFields;
  if (!draft || !await ApexDownloads.confirmAction('删除自定义字段','保存字段设置后会删除此字段及其内容。','确认删除')) return;
  if (state.seriesSideSession?.publicFields!==draft) return;
  draft.removed.add(key);
  draft.settings=draft.settings.filter(item=>item.key!==key);
  draft.order=draft.order.filter(item=>item!==key);
  renderSeriesPublicFieldOrderPanel();
}
function startSeriesPublicFieldOrderDrag(event,key){event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',key);event.currentTarget.classList.add('dragging');}
function dragOverSeriesPublicFieldOrder(event){event.preventDefault();event.dataTransfer.dropEffect='move';event.currentTarget.classList.add('drag-over');}
function finishSeriesPublicFieldOrderDrag(){document.querySelectorAll('#seriesPublicFieldOrderList .dragging,#seriesPublicFieldOrderList .drag-over').forEach(item=>item.classList.remove('dragging','drag-over'));}
function dropSeriesPublicFieldOrder(event,targetKey) {
  event.preventDefault();
  const sourceKey=event.dataTransfer.getData('text/plain'), draft=state.seriesSideSession?.publicFields;
  finishSeriesPublicFieldOrderDrag();
  if (!draft || sourceKey===targetKey) return;
  const from=draft.order.indexOf(sourceKey), to=draft.order.indexOf(targetKey);
  if (from<0||to<0) return;
  draft.order.splice(to,0,draft.order.splice(from,1)[0]);
  renderSeriesPublicFieldOrderPanel();
}
function resetSeriesPublicFieldOrder() {
  const draft=state.seriesSideSession?.publicFields;
  if (!draft) return;
  draft.order=seriesPublicFieldDefinitions().map(field=>field.key).filter(key=>!draft.removed.has(key));
  renderSeriesPublicFieldOrderPanel();
}
function seriesFieldOrderValues(draft) {
  const values=Object.fromEntries([...draft.removed].map(key=>[key,null]));
  if (JSON.stringify(draft.order)!==JSON.stringify(draft.initialOrder)) values.public_field_order=draft.order;
  values.public_field_settings=draft.settings;
  return values;
}
async function saveSeriesPublicFieldOrder() {
  const session=state.seriesSideSession, draft=session?.publicFields;
  if (!draft || session.workspace!==state.seriesWorkspace) return;
  const changes=seriesPublicChanges(session.workspace,seriesFieldOrderValues(draft));
  if (await persistSeriesPublicUpdate(changes,'公共字段设置已保存') && state.seriesSideSession===session) closeSeriesSide();
}
function startSeriesPublicFieldDrag(event,key){if(state.seriesPublicInlineEditKey)return;event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',key);event.currentTarget.classList.add('public-field-dragging');}
function dragOverSeriesPublicField(event){if(state.seriesPublicInlineEditKey)return;event.preventDefault();event.dataTransfer.dropEffect='move';event.currentTarget.classList.add('public-field-drop-target');}
function finishSeriesPublicFieldDrag(){document.querySelectorAll('.public-field-dragging,.public-field-drop-target').forEach(item=>item.classList.remove('public-field-dragging','public-field-drop-target'));}
async function dropSeriesPublicField(event,targetKey) {
  event.preventDefault();
  const sourceKey=event.dataTransfer.getData('text/plain');
  finishSeriesPublicFieldDrag();
  if (!sourceKey||sourceKey===targetKey||state.seriesPublicInlineEditKey) return;
  const order=currentSeriesPublicFieldOrder(), from=order.indexOf(sourceKey), to=order.indexOf(targetKey);
  if (from<0||to<0) return;
  order.splice(to,0,order.splice(from,1)[0]);
  await persistSeriesPublicUpdate(seriesPublicChanges(state.seriesWorkspace,{public_field_order:order}),'公共字段顺序已保存');
}
function collectSeriesPublicEditor(field,customKey) {
  const val=id=>$(id)?.value.trim()||'';
  if (field==='all'||field==='series_memo') {
    const contacts=collectSeriesPublicContactFields($('seriesWorkspaceBody')||document);
    const values={court_contact:contacts.court_contact,party_contact:contacts.party_contact,series_memo:contacts.memo};
    if (field==='series_memo') return values;
    return {...values,title:val('seriesFormTitle'),case_type:val('seriesFormCaseType'),current_stage:val('seriesFormStage'),
      common_facts:val('seriesFormFacts'), common_contract_terms:val('seriesFormContract'),
      parties:collectSeriesPartyEditor('seriesFormParties',true), common_claims:collectSeriesPublicClaims()};
  }
  if (field==='parties') return {parties:collectSeriesPartyEditor('seriesPublicParties',true)};
  if (field==='common_claims') return {common_claims:collectSeriesPublicClaims()};
  if (field.startsWith('custom:')) {
    const key=`custom:${customKey}`, label=val('seriesCustomFieldLabel');
    const custom={key:customKey,label,value:val('seriesCustomFieldValue')};
    const values={[key]:custom};
    // A name set in 排列字段 is an alias. Edit it without replacing the original name.
    const settings=seriesPublicValue(state.seriesWorkspace,'public_field_settings');
    const alias=settings.find(item=>item.key===key && item.label);
    if (alias) {
      custom.label=seriesPublicValue(state.seriesWorkspace,key).label;
      alias.label=label;
      values.public_field_settings=settings;
    }
    return values;
  }
  return {[field]:val(field==='case_type'?'seriesPublicCaseType':'seriesPublicInlineValue')};
}
function currentSeriesPublicEditor() {
  const editor=state.seriesPublicEditor;
  return editor && editor.workspace===state.seriesWorkspace && state.seriesWorkspaceTab==='public'
    && (state.seriesPublicEditMode||state.seriesPublicInlineEditKey===editor.field) ? editor : null;
}
function discardSeriesPublicEditor() {
  state.seriesPublicEditor=null;
  state.seriesPublicInlineEditKey='';
  state.seriesPublicEditMode=false;
}
async function canLeaveSeriesPublicEditor() {
  if (state.seriesPublicSaving===state.seriesWorkspace && state.seriesPublicSaving) {
    toast('公共信息正在保存，请稍候');
    return false;
  }
  const editor=currentSeriesPublicEditor(), side=state.seriesSideSession;
  const draft=side?.workspace===state.seriesWorkspace?side.publicFields:null;
  const changed=editor&&Object.keys(seriesPublicChanges(editor.workspace,
    collectSeriesPublicEditor(editor.field,editor.customKey),editor.initial)).length;
  const changedSettings=draft&&Object.keys(seriesPublicChanges(side.workspace,seriesFieldOrderValues(draft))).length;
  if (!changed && !changedSettings && !$('seriesPublicClaimPaste')?.value.trim()) return true;
  return ApexDownloads.confirmAction('放弃公共信息修改？','离开后将丢弃当前尚未保存的输入。','放弃修改');
}
function applySavedSeriesPublicValues(workspace,values) {
  for (const [field,value] of Object.entries(values)) {
    if (field.startsWith('custom:')) {
      const previous=workspace.profile.custom_fields||[];
      const index=previous.findIndex(item=>item.key===field.slice(7));
      if (index<0 && value) workspace.profile.custom_fields=[...previous,value];
      else if (index>=0) workspace.profile.custom_fields=previous.flatMap((item,i)=>i===index?(value?[value]:[]):[item]);
    } else if (field==='series_memo') {
      workspace.memo=value;
      workspace.profile.series_memo=value;
    } else if (['common_facts','common_contract_terms','public_field_order','public_field_settings'].includes(field)) {
      workspace.profile[field]=value;
    } else {
      workspace[field]=value;
    }
  }
  if ('title' in values || 'common_claims' in values) delete workspace.children;
}
async function persistSeriesPublicUpdate(changes,successMessage) {
  const workspace=state.seriesWorkspace;
  if (!workspace?.id||state.seriesPublicSaving) return false;
  if (!Object.keys(changes).length) {
    discardSeriesPublicEditor();
    renderSeriesWorkspace();
    return true;
  }
  state.seriesPublicSaving=workspace;
  const controls=[$('seriesWorkspaceBody'),state.seriesSideSession?.publicFields?$('seriesSide'):null]
    .filter(control=>control&&!control.inert);
  const focused=document.activeElement;
  controls.forEach(control=>{control.inert=true;});
  let saved=false;
  const update=body=>api(`/api/case-manager/series/${workspace.id}/public`,{
    method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({changes,...body}),
  });
  try {
    const claims=changes.common_claims;
    let acknowledged_override_ids;
    if (claims?.expected.some(item=>!claims.value.some(row=>row.id===item.id))) {
      const preview=await update({preview_claim_removals:true});
      if (state.seriesWorkspace!==workspace) return false;
      const impact=preview.claim_removals||[];
      if (impact.length) {
        const cases=[...new Set(impact.map(item=>[item.series_code,item.display_name].filter(Boolean).join(' ')||'未命名子案'))];
        const names=cases.slice(0,12).join('、')+(cases.length>12?`等 ${cases.length} 个子案`:'');
        if (!await ApexDownloads.confirmAction('删除共同请求及子案例外？',
          `将同时删除 ${impact.length} 项子案请求关联。涉及 ${names}。`,'确认删除')) return false;
        acknowledged_override_ids=impact.map(item=>item.override_id);
      }
    }
    if (state.seriesWorkspace!==workspace) return false;
    const data=await update({acknowledged_override_ids});
    saved=true;
    if (state.seriesWorkspace!==workspace) return false;
    applySavedSeriesPublicValues(workspace,data.values);
    if (data.stats) workspace.stats={...workspace.stats,...data.stats};
    invalidateSeriesOverview();
    discardSeriesPublicEditor();
    renderSeriesWorkspace();
    toast(successMessage);
    return true;
  } catch(error) {
    if (state.seriesWorkspace===workspace) {
      const message=error.status>=500 && error.message==='Internal Server Error'
        ? '服务器未能保存公共信息，输入已保留。请稍后重试。' : error.message;
      toast(message);
    }
    return false;
  } finally {
    state.seriesPublicSaving=null;
    controls.forEach(control=>{control.inert=false;});
    if (!saved && focused?.isConnected) focused.focus({preventScroll:true});
    if (saved) scheduleCaseOfflineSnapshot(true,3000);
  }
}
function cancelSeriesPublicInlineEdit() {
  if (state.seriesPublicSaving) return;
  discardSeriesPublicEditor();
  renderSeriesWorkspace();
}
async function openSeriesPublicFieldEditor(field) {
  const workspace=state.seriesWorkspace;
  if (!requireOnlineAction()||!await canLeaveSeriesPublicEditor()||state.seriesWorkspace!==workspace) return;
  closeSeriesSide();
  state.seriesPublicEditMode=field==='all';
  state.seriesPublicInlineEditKey=field==='all'?'':field;
  const customKey=field==='custom:'?`custom_${Date.now().toString(36)}_${++seriesEditorRowSeed}`:field.slice(7);
  renderSeriesWorkspace();
  const body=$('seriesWorkspaceBody');
  if (field==='all') body.scrollTop=0;
  else {
    const section=body.querySelector('.series-public-inline-edit');
    // Focus now so the layout pass cannot steal focus back from the next field.
    section?.querySelector('input:not([type="hidden"],[type="radio"]), textarea')?.focus({preventScroll:true});
    requestAnimationFrame(()=>{
      if (!section?.isConnected) return;
      section.scrollIntoView({block:'nearest'});
    });
  }
  const initial=collectSeriesPublicEditor(field,customKey);
  const expected=Object.fromEntries(Object.keys(initial).map(key=>[key,seriesPublicValue(workspace,key)]));
  state.seriesPublicEditor={field,customKey,workspace,initial,expected};
}
async function saveSeriesPublicField(field) {
  const editor=currentSeriesPublicEditor();
  if (editor?.field!==field) return;
  if ($('seriesPublicClaimPaste')?.value.trim()) return toast('请先添加已粘贴的共同请求，或清空粘贴框');
  const values=collectSeriesPublicEditor(field,editor.customKey);
  if ('title' in values&&!values.title) return toast('请填写系列案件名称');
  if (field.startsWith('custom:')&&!$('seriesCustomFieldLabel').value.trim()) return toast('请填写字段名称');
  await persistSeriesPublicUpdate(seriesPublicChanges(editor.workspace,values,editor.initial,editor.expected),'公共信息已保存');
}
function openSeriesCustomFieldEditor(key='') { return openSeriesPublicFieldEditor(`custom:${key}`); }
function saveSeriesCustomField(key='') { return saveSeriesPublicField(`custom:${key}`); }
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
function childSearchText(item) { return [item.series_code,item.display_name,item.clients,item.opponents,item.case_no,item.court,item.current_stage,item.case_focus,item.other_differences,item.memo,...Object.values(item.custom_values||{})].join(' ').toLowerCase(); }
function currentSeriesColumns(){return state.seriesWorkspace?.profile?.table_columns?.length?state.seriesWorkspace.profile.table_columns:SERIES_DEFAULT_COLUMNS;}
function currentSeriesVisibleColumns(){return currentSeriesColumns().filter(column=>column.hidden!==true);}
const SERIES_EDITOR_FIXED_KEYS=new Set(['series_code','display_name','case_type','current_stage','clients','opponents','case_no','court','facts_difference','contract_difference','other_differences','case_focus','memo']);
const SERIES_EDITOR_DIRECT_DYNAMIC_KEYS=new Set(['court_contact','party_contact']);
function seriesEditorColumnLabel(key,fallback){return currentSeriesColumns().find(column=>column.key===key)?.label||fallback;}
function seriesEditorGroupLabel(keys,fallback){const labels=keys.map(key=>currentSeriesColumns().find(column=>column.key===key)?.label).filter(Boolean);return labels.length?labels.join(' / '):fallback;}
function seriesEditorTableFieldHtml(item,column,index){
  const value=String(seriesCellValue(item,column.key)??'');
  const readonly=column.field_type==='readonly'||column.source==='derived'||column.key==='source_status'||seriesDetailDisplayColumn(column.key);
  const id=`childTableField${index}${String(column.key).replace(/[^a-zA-Z0-9]/g,'')}`;
  const lookupKinds=['clients','opponents','parties','case_types','stages','courts','party_roles','number_types'];
  const cause=column.source==='case_types'?' data-apex-cause data-manager-cause autocomplete="off"':'';
  const lookup=!cause&&lookupKinds.includes(column.source)?` data-series-lookup="${esc(column.source)}" ${column.source==='courts'?'data-apex-tribunal':`list="${id}List"`} autocomplete="off"`:'';
  const target=SERIES_EDITOR_DIRECT_DYNAMIC_KEYS.has(column.key)?'direct':'custom';
  const multiline=value.includes('\n');
  const full=column.field_type==='textarea'||multiline||value.length>60?' full':'';
  if(readonly)return `<div class="${full.trim()}"><label>${esc(column.label)} <span class="tag">${seriesDetailDisplayColumn(column.key)?'详情页展示':'系统汇总'}</span></label><div class="series-editor-readonly">${formatMulti(value||'—')}</div></div>`;
  const attrs=`data-series-editor-field="${esc(column.key)}" data-series-editor-target="${target}"`;
  const hint=column.semantic_type==='amount'?` <span class="series-paste-help">${esc(column.currency||'CNY')} · 纳入顶部汇总</span>`:'';
  if(column.source==='stages')return `<div><label>${esc(column.label)}${hint}</label>${ApexCaseStagePicker.markup(value, `id="${id}" ${attrs} aria-label="${esc(column.label)}"`)}</div>`;
  if(column.field_type==='textarea'||multiline||value.length>60)return `<div class="full"><label>${esc(column.label)}${hint}</label><textarea class="input" id="${id}" ${attrs}${cause}${column.source==='courts'?' data-apex-tribunal':''}>${esc(value)}</textarea></div>`;
  return `<div><label>${esc(column.label)}${hint}</label><input class="input" id="${id}" value="${esc(value)}" ${attrs}${column.semantic_type==='amount'?' inputmode="decimal"':''}${lookup}${cause}>${lookup&&column.source!=='courts'?`<datalist id="${id}List"></datalist>`:''}</div>`;
}
function seriesEditorTableFieldsHtml(item={}){
  const columns=currentSeriesVisibleColumns().filter(column=>!SERIES_EDITOR_FIXED_KEYS.has(column.key));
  if(!columns.length)return '';
  return `<section class="series-detail-block series-editor-table-section"><h3>主表其他字段（与当前表格一致）</h3><div class="series-paste-help">这里的字段、名称和顺序直接采用当前系列主表；保存后主表与详情同步更新。</div><div class="series-form-grid">${columns.map((column,index)=>seriesEditorTableFieldHtml(item,column,index)).join('')}</div></section>`;
}
function collectSeriesEditorTableFields(){
  const direct={},custom={};
  document.querySelectorAll('#seriesSideBody [data-series-editor-field]').forEach(input=>{
    const key=input.dataset.seriesEditorField,value=input.value.trim();
    if(input.dataset.seriesEditorTarget==='direct')direct[key]=value;else custom[key]=value;
  });
  return {direct,custom};
}
function currentSeriesSettings(){const raw=state.seriesWorkspace?.profile?.table_settings||{};return {...raw,freeze_columns:Math.max(0,Number(raw.freeze_columns??2)),freeze_rows:Math.max(0,Number(raw.freeze_rows??0))};}
function seriesCellValue(item,key){
  if(item?._seriesDetailDisplayValues && Object.prototype.hasOwnProperty.call(item._seriesDetailDisplayValues,key))return item._seriesDetailDisplayValues[key]??'';
  return seriesRawCellValue(item,key);
}
function seriesRawCellValue(item,key){
  if(key==='latest_milestone')return item.latest_milestone?.title||'';
  if(key==='next_milestone')return item.next_milestone?.title||'';
  if(key==='claim_totals')return seriesMoney(item.claim_totals);
  if(key==='source_status')return SERIES_STATUS_LABELS[item.source_status]||item.source_status||'';
  if(Object.prototype.hasOwnProperty.call(item,key))return item[key]??'';
  return item.custom_values?.[key]??'';
}
function seriesDetailMappings(seriesData = state.seriesWorkspace){
  const mappings = seriesData?.profile?.detail_field_mappings;
  return Array.isArray(mappings) ? mappings : [];
}
function seriesDetailDisplayColumn(key, seriesData = state.seriesWorkspace){
  return seriesDetailMappings(seriesData).some(mapping => mapping.source_key === key && ['contacts', 'memo'].includes(mapping.target_key));
}
function seriesDetailMappingColumn(key, seriesData = state.seriesWorkspace){
  return (seriesData?.profile?.table_columns || SERIES_DEFAULT_COLUMNS).find(column => column.key === key);
}
function seriesMappedValue(child, key){
  return String(seriesRawCellValue(child, key) ?? '').trim();
}
function splitSeriesMappedValues(value){
  return String(value || '').split(/[、，,；;\n]+/).map(item => item.trim()).filter(Boolean);
}
function applySeriesDetailMappings(child, seriesData){
  const mappings = seriesDetailMappings(seriesData);
  if (!mappings.length) return {...child, detail_contact_selection: normalizeDetailContactSelection(child.detail_contact_selection || child.detail_contact_selection_json)};
  const item = {...child, parties:[...(child.parties || [])], case_numbers:[...(child.case_numbers || [])]};
  const mappedContacts = [];
  const displayValues = {};
  const detailContactGroups = CONTACT_CATEGORIES.flatMap(category => {
    const parsed = parseContactGroups(child)[category.key] || [];
    return parsed.filter(contactGroupHasData).map(group => ({...group, category: category.key}));
  });
  const selection = normalizeDetailContactSelection(child.detail_contact_selection || child.detail_contact_selection_json);
  mappings.forEach(mapping => {
    const value = seriesMappedValue(child, mapping.source_key);
    if (!value && !['contacts', 'memo'].includes(mapping.target_key)) return;
    const sourceLabel = seriesDetailMappingColumn(mapping.source_key, seriesData)?.label || mapping.source_key;
    if (mapping.target_key === 'parties.other') {
      const known = new Set(item.parties.map(party => String(party.name || '').trim()).filter(Boolean));
      splitSeriesMappedValues(value).forEach(name => {
        if (!known.has(name)) item.parties.push({party_group:'other', role:'', name, credit_code:'', source:'series_mapping'});
      });
    } else if (mapping.target_key === 'contacts') {
      const ids = selection[mapping.source_key];
      const selected = ids
        ? detailContactGroups.filter(group => ids.includes(contactGroupId(group)))
        : detailContactGroups.length === 1 ? detailContactGroups : [];
      if (selected.length) {
        displayValues[mapping.source_key] = formatContactGroups(selected);
      } else if (!Object.prototype.hasOwnProperty.call(selection, mapping.source_key) && !detailContactGroups.length && value) {
        const legacy = seriesMappedContactGroup(sourceLabel, value, mapping.source_key);
        mappedContacts.push(legacy);
        displayValues[mapping.source_key] = value;
      }
    } else if (mapping.target_key === 'memo') {
      const memo = String(child.memo || '').trim();
      if (memo) displayValues[mapping.source_key] = memo;
      else if (!Object.prototype.hasOwnProperty.call(selection, '__memo__')) {
        item.memo = value;
        displayValues[mapping.source_key] = value;
      } else displayValues[mapping.source_key] = '';
    } else if (mapping.target_key === 'case_type' || mapping.target_key === 'current_stage') {
      item[mapping.target_key] = value;
    } else if (mapping.target_key === 'case_no' || mapping.target_key === 'court') {
      if (!item.case_numbers.length) item.case_numbers.push({number_type:'',case_no:'',court:''});
      item.case_numbers[0] = {...item.case_numbers[0], [mapping.target_key]: value};
    }
  });
  item.detail_contact_selection = selection;
  item._seriesDetailDisplayValues = displayValues;
  item._seriesDetailMappedContacts = mappedContacts;
  return item;
}
function seriesMappedContactGroup(label, value, sourceKey = '') {
  const raw = String(value || '').trim();
  const name = seriesContactNameFromCell(raw);
  const phone = seriesExtractPhone(raw);
  const email = seriesExtractEmail(raw);
  const remaining = raw.split(/\r?\n/).map(line => line.trim()).filter(line => {
    if (!line || line === name || line === phone || line === email) return false;
    return !/(?:电话|手机|邮箱|email)\s*[：:]/i.test(line);
  }).join('\n');
  return { groupId: `mapped_${sourceKey || String(label || 'contact').replace(/[^a-zA-Z0-9一-龥]+/g, '_')}`, sourceKey, roleType: label || '联系人', name, phone, email, notes: remaining };
}
function decorateSeriesWorkspaceChildren(seriesData = state.seriesWorkspace) {
  if (!seriesData?.children) return seriesData;
  seriesData.children = seriesData.children.map(child => applySeriesDetailMappings(child, seriesData));
  return seriesData;
}
function seriesTextUnits(value, limit = Infinity) {
  let longest = 0;
  for (const line of String(value ?? '').split(/\r?\n/)) {
    let units = 0;
    for (const char of line) {
      units += /[\u2e80-\u9fff\uf900-\ufaff]/.test(char) ? 2 : 1;
      if (units >= limit) return limit;
    }
    longest = Math.max(longest, units);
  }
  return longest;
}
function seriesAutoColumnWidth(column,items=[]){
  if(column.manual_width)return Math.max(80,Math.min(420,Number(column.width||150)));
  let min=118,max=240;
  if(column.key==='series_code'){min=92;max=132;}
  else if(column.semantic_type==='amount'||column.field_type==='number'||column.field_type==='amount'){min=132;max=190;}
  else if(['current_stage','source_status'].includes(column.key)){min=118;max=166;}
  else if(['display_name','clients','opponents','case_type','case_no','court','other_differences','case_focus','memo'].includes(column.key)||column.field_type==='textarea'){min=158;max=280;}
  const headerWidth = Math.ceil(seriesTextUnits(column.label || '', Math.ceil((max - 76) / 6.3)) * 6.3) + 76;
  if (headerWidth >= max) return max;

  // Lengths above the width cap have the same result, so P90 needs no sort.
  const limit = Math.ceil((max - 30) / 6.2);
  const counts = new Uint32Array(limit + 1);
  let nonempty = 0;
  for (const item of items) {
    const units = seriesTextUnits(seriesCellValue(item, column.key), limit);
    if (!units) continue;
    counts[units]++;
    nonempty++;
  }
  let rank = Math.floor(nonempty * .9);
  let representative = 0;
  for (let units = 1; units <= limit; units++) {
    rank -= counts[units];
    if (rank < 0) {
      representative = units;
      break;
    }
  }
  const contentWidth = Math.ceil(representative * 6.2) + 30;
  return Math.max(min,Math.min(max,Math.max(headerWidth,contentWidth)));
}
function seriesColumnsWithSmartWidths(columns,items){return columns.map(column=>({...column,width:seriesAutoColumnWidth(column,items)}));}
function seriesShouldWrapCell(column,value){
  if(column.field_type==='textarea')return true;
  if(['display_name','case_no','other_differences','case_focus','memo'].includes(column.key))return true;
  return column.source==='custom'&&column.semantic_type!=='amount'&&String(value??'').length>18;
}
function seriesAutoGrowCell(input){if(input?.tagName!=='TEXTAREA')return;input.style.height='30px';const height=Math.min(156,Math.max(30,input.scrollHeight));input.style.height=`${height}px`;input.style.overflowY=input.scrollHeight>156?'auto':'hidden';}
function seriesColumnLetters(index) {
  let value=Number(index)+1, result='';
  while(value>0){value-=1;result=String.fromCharCode(65+(value%26))+result;value=Math.floor(value/26);}
  return result;
}
function seriesCellAddress(row,column){return `${seriesColumnLetters(column)}${Number(row)+1}`;}
function seriesSelectionBounds() {
  const selection=state.seriesCellSelection;
  if(!selection)return null;
  return {rowStart:Math.min(selection.startRow,selection.endRow),rowEnd:Math.max(selection.startRow,selection.endRow),columnStart:Math.min(selection.startColumn,selection.endColumn),columnEnd:Math.max(selection.startColumn,selection.endColumn)};
}
function seriesMultiCellKey(row,column){return `${row}:${column}`;}
function seriesSelectedCellKeySet(){
  const bounds=seriesSelectionBounds(),keys=new Set();
  if(bounds)for(let row=bounds.rowStart;row<=bounds.rowEnd;row++)for(let column=bounds.columnStart;column<=bounds.columnEnd;column++)keys.add(seriesMultiCellKey(row,column));
  (state.seriesCellMultiSelection||new Set()).forEach(key=>keys.add(key));
  return keys;
}
function seriesSelectionAnchorBounds(){
  const bounds=seriesSelectionBounds();
  if(bounds)return bounds;
  const first=(state.seriesCellMultiSelection||new Set()).values().next().value;
  if(first===undefined)return null;
  const [row,column]=first.split(':').map(Number);
  return {rowStart:row,rowEnd:row,columnStart:column,columnEnd:column};
}
function seriesSelectionRangeLabel() {
  const bounds=seriesSelectionBounds();
  const extra=(state.seriesCellMultiSelection||new Set()).size;
  if(!bounds)return extra?`${extra} 个单元格`:'未选择';
  const start=seriesCellAddress(bounds.rowStart,bounds.columnStart),end=seriesCellAddress(bounds.rowEnd,bounds.columnEnd);
  const base=start===end?start:`${start}:${end}`;
  return extra?`${base} +${extra} 个单元格`:base;
}
function seriesSheetBarHtml() {
  return `<div class="series-sheet-bar">
    <span class="series-range-label" id="seriesRangeLabel">${seriesSelectionRangeLabel()}</span>
    <input class="input series-formula-input" id="seriesFormulaInput" aria-label="值或公式" placeholder="输入值或公式" title="例如 =SUM(F1:F10)" onkeydown="if(event.key==='Enter'){event.preventDefault();applySeriesFormulaBar()}">
    <button class="btn" type="button" onclick="prepareSeriesSumFormula()" title="只计算当前区域，不改动任何单元格">Σ 求和</button>
    <button class="btn" type="button" onclick="fillSeriesSelectionDown()" title="仅将第一行内容填入下方空白单元格">向下填充</button>
    <button class="btn series-fill" type="button" onclick="applySeriesFormulaBar()">填入空白格</button>
  </div>`;
}
let seriesSelectionAutoScrollFrame = 0;
let seriesSelectionPointer = null;
function seriesSelectionCellAtPoint(x,y){
  const host=document.querySelector('#seriesChildTableHost .series-table-wrap');if(!host)return null;
  const direct=document.elementFromPoint(x,y)?.closest?.('td[data-series-row-index]');
  if(direct&&host.contains(direct))return direct;
  const cells=[...host.querySelectorAll('td[data-series-row-index]')];if(!cells.length)return null;
  const rows=new Map();
  cells.forEach(cell=>{const row=Number(cell.dataset.seriesRowIndex);if(!rows.has(row))rows.set(row,[]);rows.get(row).push(cell);});
  const rowEntries=[...rows.entries()].sort((a,b)=>a[0]-b[0]);
  let selectedRow=rowEntries[0];let rowDistance=Infinity;
  rowEntries.forEach(entry=>{
    const rect=entry[1][0].getBoundingClientRect();
    const distance=y<rect.top?rect.top-y:y>rect.bottom?y-rect.bottom:0;
    if(distance<rowDistance){rowDistance=distance;selectedRow=entry;}
  });
  const rowCells=selectedRow?.[1]||[];if(!rowCells.length)return null;
  let selectedCell=rowCells[0],cellDistance=Infinity;
  rowCells.forEach(cell=>{
    const rect=cell.getBoundingClientRect();
    const distance=x<rect.left?rect.left-x:x>rect.right?x-rect.right:0;
    if(distance<cellDistance){cellDistance=distance;selectedCell=cell;}
  });
  return selectedCell;
}
function scheduleSeriesSelectionAutoScroll(){
  if(seriesSelectionAutoScrollFrame||!state.seriesSelectionDragging)return;
  seriesSelectionAutoScrollFrame=requestAnimationFrame(seriesSelectionAutoScrollStep);
}
function seriesSelectionScrollContainers(){
  const host=document.querySelector('#seriesChildTableHost .series-table-wrap');if(!host)return [];
  const containers=[];let node=host;
  while(node&&node!==document.body){
    const style=getComputedStyle(node),scrollable=['auto','scroll'].includes(style.overflowY||style.overflow);
    if(scrollable&&node.scrollHeight>node.clientHeight+1)containers.push(node);
    node=node.parentElement;
  }
  const documentScroller=document.scrollingElement;
  if(documentScroller&&documentScroller.scrollHeight>documentScroller.clientHeight+1&&!containers.includes(documentScroller))containers.push(documentScroller);
  return containers;
}
function seriesSelectionAutoScrollStep(){
  seriesSelectionAutoScrollFrame=0;
  if(!state.seriesSelectionDragging||!seriesSelectionPointer)return;
  const containers=seriesSelectionScrollContainers();
  for(const container of containers){
    const rect=container===document.scrollingElement?{top:0,bottom:window.innerHeight,height:window.innerHeight}:container.getBoundingClientRect();
    if(rect.height<=0)continue;
    const edge=Math.min(72,Math.max(30,rect.height*.18));
    let delta=0;
    if(seriesSelectionPointer.y<rect.top+edge)delta=-Math.min(32,Math.max(2,Math.ceil((rect.top+edge-seriesSelectionPointer.y)/edge*24)));
    else if(seriesSelectionPointer.y>rect.bottom-edge)delta=Math.min(32,Math.max(2,Math.ceil((seriesSelectionPointer.y-(rect.bottom-edge))/edge*24)));
    if(delta){
      const previous=container.scrollTop;
      container.scrollTop=Math.max(0,Math.min(container.scrollHeight-container.clientHeight,container.scrollTop+delta));
      if(container.scrollTop!==previous){
        const cell=seriesSelectionCellAtPoint(seriesSelectionPointer.x,seriesSelectionPointer.y);
        if(cell)extendSeriesCellSelection(Number(cell.dataset.seriesRowIndex),Number(cell.dataset.seriesColumnIndex));
        break;
      }
    }
  }
  scheduleSeriesSelectionAutoScroll();
}
function handleSeriesSelectionPointerMove(event){
  if(!state.seriesSelectionDragging)return;
  event.preventDefault();
  seriesSelectionPointer={x:event.clientX,y:event.clientY};
  const cell=seriesSelectionCellAtPoint(event.clientX,event.clientY);
  if(cell)extendSeriesCellSelection(Number(cell.dataset.seriesRowIndex),Number(cell.dataset.seriesColumnIndex));
  scheduleSeriesSelectionAutoScroll();
}
function startSeriesSelectionAutoScroll(event,listen=true){
  seriesSelectionPointer={x:event.clientX,y:event.clientY};
  if(listen)window.addEventListener('mousemove',handleSeriesSelectionPointerMove);
  scheduleSeriesSelectionAutoScroll();
}
function stopSeriesSelectionAutoScroll(){
  window.removeEventListener('mousemove',handleSeriesSelectionPointerMove);
  if(seriesSelectionAutoScrollFrame)cancelAnimationFrame(seriesSelectionAutoScrollFrame);
  seriesSelectionAutoScrollFrame=0;seriesSelectionPointer=null;
}
function startSeriesCellSelection(event,row,column) {
  if(!state.seriesTableEditMode||event.button!==0||(!event.shiftKey&&!event.metaKey&&!event.ctrlKey&&event.target.closest('input,textarea,button,select,a,[contenteditable="true"]')))return;
  event.preventDefault();
  event.currentTarget?.closest('.series-table-wrap')?.focus({preventScroll:true});
  if(event.metaKey||event.ctrlKey){
    const key=seriesMultiCellKey(row,column);
    if(state.seriesCellMultiSelection.has(key))state.seriesCellMultiSelection.delete(key);
    else state.seriesCellMultiSelection.add(key);
    state.seriesSelectionDragging=false;
    applySeriesCellSelectionStyles();
    return;
  }
  if(event.shiftKey&&state.seriesCellSelection){event.preventDefault();state.seriesCellSelection.endRow=row;state.seriesCellSelection.endColumn=column;applySeriesCellSelectionStyles();return;}
  state.seriesCellMultiSelection.clear();
  state.seriesCellSelection={startRow:row,startColumn:column,endRow:row,endColumn:column};
  state.seriesSelectionDragging=true;
  applySeriesCellSelectionStyles();
  startSeriesSelectionAutoScroll(event);
  window.addEventListener('mouseup',finishSeriesCellSelection,{once:true});
}
function beginSeriesEditorSelection(event,childId,key) {
  if(!state.seriesTableEditMode||event.button!==0)return;
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns),row=items.findIndex(item=>Number(item.id)===Number(childId)),column=columns.findIndex(item=>item.key===key);
  if(row<0||column<0)return;
  if(event.shiftKey||event.metaKey||event.ctrlKey){startSeriesCellSelection(event,row,column);return;}
  const startX=event.clientX,startY=event.clientY;
  let selecting=false;
  const move=moveEvent=>{
    if(!selecting&&Math.hypot(moveEvent.clientX-startX,moveEvent.clientY-startY)<5)return;
    const hovered=seriesSelectionCellAtPoint(moveEvent.clientX,moveEvent.clientY);
    if(!selecting&&(!hovered||(Number(hovered.dataset.seriesRowIndex)===row&&Number(hovered.dataset.seriesColumnIndex)===column)))return;
    if(!selecting){
      selecting=true;
      window.getSelection()?.removeAllRanges();
      state.seriesCellMultiSelection.clear();
      state.seriesCellSelection={startRow:row,startColumn:column,endRow:row,endColumn:column};
      state.seriesSelectionDragging=true;
    }
    moveEvent.preventDefault();
    window.getSelection()?.removeAllRanges();
    startSeriesSelectionAutoScroll(moveEvent,false);
    const cell=seriesSelectionCellAtPoint(moveEvent.clientX,moveEvent.clientY);
    if(cell)extendSeriesCellSelection(Number(cell.dataset.seriesRowIndex),Number(cell.dataset.seriesColumnIndex));
  };
  const up=()=>{window.removeEventListener('mousemove',move);if(selecting)finishSeriesCellSelection();};
  window.addEventListener('mousemove',move);
  window.addEventListener('mouseup',up,{once:true});
}
function extendSeriesCellSelection(row,column) {
  if(!state.seriesSelectionDragging||!state.seriesCellSelection)return;
  state.seriesCellSelection.endRow=row;state.seriesCellSelection.endColumn=column;
  applySeriesCellSelectionStyles();
}
function finishSeriesCellSelection(){state.seriesSelectionDragging=false;stopSeriesSelectionAutoScroll();applySeriesCellSelectionStyles();document.querySelector('#seriesChildTableHost .series-table-wrap')?.focus({preventScroll:true});}
function selectSeriesColumn(event,column) {
  if(!state.seriesTableEditMode||event.target.closest('input,button,select,textarea'))return;
  const rows=seriesFilteredItems(currentSeriesVisibleColumns()).length;
  if(!rows)return;
  event.preventDefault();
  state.seriesCellMultiSelection.clear();
  state.seriesCellSelection={startRow:0,startColumn:column,endRow:rows-1,endColumn:column};
  applySeriesCellSelectionStyles();
}
function seriesSelectedCellModels() {
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns),result=[];
  seriesSelectedCellKeySet().forEach(key=>{
    const [row,column]=key.split(':').map(Number);
    if(items[row]&&columns[column])result.push({row,column,item:items[row],columnDef:columns[column],value:seriesCellValue(items[row],columns[column].key)});
  });
  return result;
}
function applySeriesCellSelectionStyles() {
  const bounds=seriesSelectionBounds();
  const multi=state.seriesCellMultiSelection||new Set(),copied=state.seriesTableClipboard?.seriesId===state.seriesWorkspace?.id?state.seriesTableClipboard:null;
  const cancelButton=$('seriesCancelClipboard');
  if(cancelButton){
    cancelButton.hidden=!copied;
    cancelButton.textContent=state.seriesCut?'取消剪切':'取消复制';
  }
  const copyRows=new Set(copied?.source_ids?.map(Number)||[]),copyColumns=new Set(copied?.source_keys||[]),items=seriesFilteredItems(currentSeriesVisibleColumns()),columns=currentSeriesVisibleColumns();
  const isCopied=(r,c)=>!!items[r]&&!!columns[c]&&copyRows.has(Number(items[r].id))&&copyColumns.has(columns[c].key);
  document.querySelectorAll('#seriesChildTableHost td[data-series-row-index]').forEach(cell=>{
    const row=Number(cell.dataset.seriesRowIndex),column=Number(cell.dataset.seriesColumnIndex);
    const inRect=!!bounds&&row>=bounds.rowStart&&row<=bounds.rowEnd&&column>=bounds.columnStart&&column<=bounds.columnEnd;
    const inMulti=multi.has(seriesMultiCellKey(row,column));
    const selected=inRect||inMulti;
    const copiedHere=isCopied(row,column);
    for(const [edge,dr,dc] of [['top',-1,0],['bottom',1,0],['left',0,-1],['right',0,1]])cell.classList.toggle('series-copy-'+edge,copiedHere&&!isCopied(row+dr,column+dc));
    cell.classList.toggle('series-cell-selected',selected);
    cell.classList.toggle('series-cell-anchor',inRect&&row===state.seriesCellSelection.startRow&&column===state.seriesCellSelection.startColumn);
  });
  const label=$('seriesRangeLabel');if(label)label.textContent=seriesSelectionRangeLabel();
  const status=$('seriesSheetStatus');
  if(status){
    const models=seriesSelectedCellModels(),numbers=models.map(model=>seriesParseAmount(model.value)).filter(value=>!Number.isNaN(value));
    status.title=status.textContent=models.length?`已选择 ${models.length} 个单元格${numbers.length?` · 数值 ${numbers.length} 项 · 求和 ${numbers.reduce((sum,value)=>sum+value,0).toLocaleString('zh-CN',{maximumFractionDigits:8})} · 平均值 ${(numbers.reduce((sum,value)=>sum+value,0)/numbers.length).toLocaleString('zh-CN',{maximumFractionDigits:8})}`:''}`:'选择单元格后可计算或填充，默认只填空白格。';
  }
}
function seriesFormulaReferenceValue(reference) {
  const match=String(reference||'').match(/^([A-Z]+)(\d+)$/i);if(!match)return NaN;
  let column=0;for(const char of match[1].toUpperCase())column=column*26+char.charCodeAt(0)-64;column-=1;
  const row=Number(match[2])-1,columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns);
  return seriesParseAmount(items[row]?seriesCellValue(items[row],columns[column]?.key):'');
}
function seriesFormulaRangeValues(range) {
  const [start,end]=String(range).split(':');const first=String(start||'').match(/^([A-Z]+)(\d+)$/i),last=String(end||start||'').match(/^([A-Z]+)(\d+)$/i);
  if(!first||!last)return [];
  const letterIndex=value=>{let result=0;for(const char of value.toUpperCase())result=result*26+char.charCodeAt(0)-64;return result-1;};
  const rowStart=Math.min(Number(first[2]),Number(last[2]))-1,rowEnd=Math.max(Number(first[2]),Number(last[2]))-1,columnStart=Math.min(letterIndex(first[1]),letterIndex(last[1])),columnEnd=Math.max(letterIndex(first[1]),letterIndex(last[1]));
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns),values=[];
  for(let row=rowStart;row<=rowEnd;row++)for(let column=columnStart;column<=columnEnd;column++){const value=seriesParseAmount(items[row]?seriesCellValue(items[row],columns[column]?.key):'');if(!Number.isNaN(value))values.push(value);}
  return values;
}
function evaluateSeriesFormula(formula) {
  const source=String(formula||'').trim();if(!source.startsWith('='))return source;
  const functionMatch=source.match(/^=(SUM|AVERAGE|MIN|MAX)\(([A-Z]+\d+(?::[A-Z]+\d+)?)\)$/i);
  if(functionMatch){
    const values=seriesFormulaRangeValues(functionMatch[2]);if(!values.length)throw new Error('公式引用范围中没有可计算的数字');
    const operation=functionMatch[1].toUpperCase();
    if(operation==='SUM')return values.reduce((sum,value)=>sum+value,0);
    if(operation==='AVERAGE')return values.reduce((sum,value)=>sum+value,0)/values.length;
    return operation==='MIN'?Math.min(...values):Math.max(...values);
  }
  const expression=source.slice(1).replace(/[A-Z]+\d+/gi,reference=>{const value=seriesFormulaReferenceValue(reference);if(Number.isNaN(value))throw new Error(`单元格 ${reference.toUpperCase()} 不是数字`);return `(${value})`;});
  if(!/^[\d+\-*/().\s]+$/.test(expression))throw new Error('仅支持单元格引用、数字和 + - * / 四则运算');
  const result=Function(`"use strict";return (${expression})`)();
  if(!Number.isFinite(result))throw new Error('公式计算结果无效');
  return result;
}
function prepareSeriesSumFormula() {
  const bounds=seriesSelectionBounds();if(!bounds)return toast('请先拖动选择需要求和的单元格');
  const formula=`=SUM(${seriesCellAddress(bounds.rowStart,bounds.columnStart)}:${seriesCellAddress(bounds.rowEnd,bounds.columnEnd)})`;
  try{
    const result=evaluateSeriesFormula(formula);
    const input=$('seriesFormulaInput');if(input)input.value=formula;
    const status=$('seriesSheetStatus');if(status)status.textContent=`求和结果：${Number(result).toLocaleString('zh-CN',{maximumFractionDigits:8})}（仅计算，未修改表格）`;
  }catch(e){toast(e.message);}
}
function seriesCellEditable(column){return column&&column.field_type!=='readonly'&&column.source!=='derived'&&!seriesDetailDisplayColumn(column.key)&&!isOfflineReadonly();}
function updateSeriesHistoryButtons(){
  const undo=$('seriesUndoButton'),redo=$('seriesRedoButton');
  if(undo)undo.disabled=!state.seriesUndoStack.length||state.seriesHistoryBusy;
  if(redo)redo.disabled=!state.seriesRedoStack.length||state.seriesHistoryBusy;
}
function pushSeriesHistory(entry){
  if(!entry||state.seriesHistoryBusy)return;
  state.seriesUndoStack.push(entry);if(state.seriesUndoStack.length>80)state.seriesUndoStack.shift();
  state.seriesRedoStack=[];updateSeriesHistoryButtons();
}
function cancelSeriesTableClipboard(){
  if(!state.seriesTableClipboard&&!state.seriesCut)return false;
  state.seriesTableClipboard=null;
  state.seriesCut=null;
  applySeriesCellSelectionStyles();
  return true;
}
document.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&!event.isComposing&&$('seriesWorkspace')?.classList.contains('show')&&cancelSeriesTableClipboard()){
    event.preventDefault();
    event.stopPropagation();
  }
},true);
function handleSeriesWorkspaceKeydown(event){
  if(state.seriesWorkspaceTab!=='children'||!state.seriesTableEditMode||event.isComposing||event.keyCode===229)return;
  if(event.target.closest('button,a,summary,input,textarea,select,[contenteditable="true"]'))return;
  const command=event.metaKey||event.ctrlKey,key=String(event.key||'').toLowerCase();
  if(command&&key==='z'){event.preventDefault();event.shiftKey?redoSeriesEdit():undoSeriesEdit();return;}
  if(command&&key==='y'){event.preventDefault();redoSeriesEdit();return;}
  if(command&&(key==='f'||key==='h')){event.preventDefault();openSeriesToolsPanel().then(()=>$('seriesFindText')?.focus());return;}
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns);
  if(!columns.length||!items.length)return;
  if(command&&key==='a'){event.preventDefault();state.seriesCellMultiSelection.clear();state.seriesCellSelection={startRow:0,startColumn:0,endRow:items.length-1,endColumn:columns.length-1};applySeriesCellSelectionStyles();return;}
  if(key==='escape'){state.seriesCellSelection=null;state.seriesCellMultiSelection.clear();applySeriesCellSelectionStyles();return;}
  if(key==='delete'||key==='backspace'){event.preventDefault();saveSeriesCellBatch(seriesSelectedCellModels().filter(model=>seriesCellEditable(model.columnDef)).map(model=>({childId:model.item.id,field:model.columnDef.key,value:''})),{label:'清除所选内容'}).catch(()=>{});return;}
  const bounds=seriesSelectionAnchorBounds();if(!bounds)return;
  if((key===' '||key==='spacebar')&&(event.shiftKey||event.ctrlKey)){event.preventDefault();if(event.shiftKey&&event.ctrlKey){state.seriesCellMultiSelection.clear();state.seriesCellSelection={startRow:0,startColumn:0,endRow:items.length-1,endColumn:columns.length-1};applySeriesCellSelectionStyles();}else selectSeriesAxis(event,event.shiftKey?'row':'column',event.shiftKey?bounds.rowStart:bounds.columnStart);return;}
  if(key==='enter'||key==='f2'){event.preventDefault();document.querySelector(`#seriesChildTableHost td[data-series-row-index="${bounds.rowStart}"][data-series-column-index="${bounds.columnStart}"] [contenteditable]`)?.focus();return;}
  const directions={arrowup:[-1,0],arrowdown:[1,0],arrowleft:[0,-1],arrowright:[0,1],tab:[0,event.shiftKey?-1:1]};
  const delta=directions[key];if(!delta)return;
  event.preventDefault();
  const current=state.seriesCellSelection;
  let row=current?.endRow??bounds.rowStart,column=current?.endColumn??bounds.columnStart;
  row=command&&delta[0]?(delta[0]<0?0:items.length-1):Math.max(0,Math.min(items.length-1,row+delta[0]));
  column=command&&delta[1]?(delta[1]<0?0:columns.length-1):column+delta[1];
  if(key==='tab'&&column>=columns.length){column=0;row=Math.min(items.length-1,row+1);}
  if(key==='tab'&&column<0){column=columns.length-1;row=Math.max(0,row-1);}
  column=Math.max(0,Math.min(columns.length-1,column));
  state.seriesCellMultiSelection.clear();
  state.seriesCellSelection=event.shiftKey&&key!=='tab'&&current?{...current,endRow:row,endColumn:column}:{startRow:row,startColumn:column,endRow:row,endColumn:column};
  applySeriesCellSelectionStyles();document.querySelector(`#seriesChildTableHost td[data-series-row-index="${row}"][data-series-column-index="${column}"]`)?.scrollIntoView({block:'nearest',inline:'nearest'});
}

function cloneSeriesCellFormat(format={}){
  const cloned={};
  if(Array.isArray(format?.runs)&&format.runs.length)cloned.runs=format.runs.map(run=>({...run}));
  if(format?.align)cloned.align=format.align;
  if(format?.vertical_align)cloned.vertical_align=format.vertical_align;
  if(format?.cell_background)cloned.cell_background=format.cell_background;
  return cloned;
}
function seriesCellFormatHasContent(format={}){return Boolean(format?.runs?.length||format?.align||format?.vertical_align||format?.cell_background);}
function saveSeriesCellFormatBatch(...args){
  const pending=persistSeriesCellFormatBatch(...args);
  seriesPendingCellSaves.add(pending);
  pending.then(()=>seriesPendingCellSaves.delete(pending),()=>seriesPendingCellSaves.delete(pending));
  return pending;
}
async function persistSeriesCellFormatBatch(updates,{label='设置单元格格式',recordHistory=true}={}){
  if(!updates.length)return;
  const workspace=state.seriesWorkspace;
  if(!workspace?.id)return;
  const normalized=updates.map(update=>({childId:Number(update.childId??update.model?.item?.id),field:String(update.field??update.model?.columnDef?.key??''),before:cloneSeriesCellFormat(update.before),format:cloneSeriesCellFormat(update.format)})).filter(update=>update.childId&&update.field);
  if(!normalized.length)return;
  await api(`/api/case-manager/series/${workspace.id}/cells/batch`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({updates:normalized.map(({childId,field,format,before})=>({childId,field,format,expectedFormat:before}))})});
  scheduleCaseOfflineSnapshot(true,3000);
  if(state.seriesWorkspace!==workspace)return;
  const itemsById = new Map((workspace.children || []).map(item => [Number(item.id), item]));
  normalized.forEach(update=>{
    const item = itemsById.get(update.childId);
    if (!item) return;
    item.cell_formats={...(item.cell_formats||{})};
    if(seriesCellFormatHasContent(update.format))item.cell_formats[update.field]=update.format;else delete item.cell_formats[update.field];
  });
  if(recordHistory)pushSeriesHistory({type:'cell_formats',label,before:normalized.map(update=>({childId:update.childId,field:update.field,format:update.before})),after:normalized.map(update=>({childId:update.childId,field:update.field,format:update.format}))});
}
function saveSeriesCellBatch(...args){
  const pending=persistSeriesCellBatch(...args);
  seriesPendingCellSaves.add(pending);
  pending.then(()=>seriesPendingCellSaves.delete(pending),()=>seriesPendingCellSaves.delete(pending));
  return pending;
}
async function persistSeriesCellBatch(updates,{label='编辑单元格',recordHistory=true}={}) {
  if(!updates.length)return toast('所选区域没有可编辑的单元格');
  const workspace=state.seriesWorkspace;
  if(!workspace?.id)return;
  const unique=new Map();
  updates.forEach(update=>unique.set(`${Number(update.childId)}::${update.field}`,{...update,childId:Number(update.childId),value:String(update.value??'')}));
  const itemsById = new Map((workspace.children || []).map(item => [Number(item.id), item]));
  const effective = [];
  const effectiveBefore = [];
  for (const update of unique.values()) {
    const item = itemsById.get(update.childId);
    const value = String(item ? seriesCellValue(item, update.field) ?? '' : '');
    const format = cloneSeriesCellFormat(item?.cell_formats?.[update.field]);
    if (update.value === value && (!('format' in update) || JSON.stringify(update.format) === JSON.stringify(format))) continue;
    effectiveBefore.push({...update, value, format});
    effective.push({...update, expectedValue: value, expectedFormat: format});
  }
  if (!effective.length) return toast('没有需要写入的变化');
  try{
    await api(`/api/case-manager/series/${workspace.id}/cells/batch`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({updates:effective})});
    scheduleCaseOfflineSnapshot(true,3000);
    if(state.seriesWorkspace!==workspace)return;
    const refreshed=await reloadSeriesWorkspace();
    if(refreshed===false||state.seriesWorkspace?.id!==workspace.id)return;
    if (recordHistory) {
      const savedItems = new Map((state.seriesWorkspace.children || []).map(item => [Number(item.id), item]));
      const after = effective.map(({expectedValue, expectedFormat, ...update}) => ({
        ...update, format: cloneSeriesCellFormat(savedItems.get(update.childId)?.cell_formats?.[update.field]),
      }));
      pushSeriesHistory({type:'cells',label,before:effectiveBefore,after});
    }
    toast(`已更新 ${effective.length} 个单元格${recordHistory?'，可撤销':''}`);
  }catch(e){if(state.seriesWorkspace===workspace)toast(e.message);throw e;}
}
async function applySeriesFormulaBar() {
  const models=seriesSelectedCellModels();if(!models.length)return toast('请先拖动选择要编辑的单元格');
  const input=$('seriesFormulaInput'),source=input?.value??'';if(!String(source).trim())return toast('请输入要填入的内容或公式');
  try{
    const value=String(source).trim().startsWith('=')?evaluateSeriesFormula(source):source;
    const editable=models.filter(model=>seriesCellEditable(model.columnDef));
    const blank=editable.filter(model=>!String(model.value??'').trim());
    const skipped=editable.length-blank.length;
    if(!blank.length)return toast('所选区域没有空白单元格；为防止覆盖，未作修改');
    await saveSeriesCellBatch(blank.map(model=>({childId:Number(model.item.id),field:model.columnDef.key,value})),{label:'填入空白单元格'});
    if(skipped)toast(`已跳过 ${skipped} 个原有数据单元格，可撤销本次填入`);
  }catch(e){toast(e.message);}
}
async function fillSeriesSelectionDown() {
  const bounds=seriesSelectionBounds();if(!bounds||bounds.rowStart===bounds.rowEnd)return toast('请至少选择两行单元格');
  const models=seriesSelectedCellModels(),updates=[];
  for(let column=bounds.columnStart;column<=bounds.columnEnd;column++){
    const source=models.find(model=>model.row===bounds.rowStart&&model.column===column);if(!source)continue;
    models.filter(model=>model.column===column&&model.row>bounds.rowStart&&seriesCellEditable(model.columnDef)&&!String(model.value??'').trim()).forEach(model=>updates.push({childId:Number(model.item.id),field:model.columnDef.key,value:source.value}));
  }
  if(!updates.length)return toast('下方没有空白单元格；原有数据未被覆盖');
  await saveSeriesCellBatch(updates,{label:'向下填充空白单元格'});
}
async function applySeriesRowOrder(ids,{recordHistory=true,before=null}={}){
  const next=ids.map(Number);
  const previous=before||seriesBaseItemsIgnoringColumn('').map(item=>Number(item.id));
  await api(`/api/case-manager/series/${state.seriesWorkspace.id}/children/order`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({child_ids:next})});
  await reloadSeriesWorkspace();
  if(recordHistory)pushSeriesHistory({type:'row_order',label:'调整行顺序',before:previous,after:next});
}
async function applySeriesHistory(entry,direction){
  const target=direction==='undo'?'before':'after';
  if(entry.type==='paste_transaction'){
    await api(`/api/case-manager/series/${state.seriesWorkspace.id}/table/paste-replay`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:entry.token,direction})});
    await reloadSeriesWorkspace();
  }
  else if(entry.type==='cells'){
    const expected=entry[direction==='undo'?'after':'before'];
    for(const cell of expected){const item=state.seriesWorkspace.children.find(item=>Number(item.id)===Number(cell.childId));if(!item||String(seriesCellValue(item,cell.field)??'')!==String(cell.value??''))throw new Error('单元格内容已变化，无法撤销或重做，请先核对');}
    await saveSeriesCellBatch(entry[target],{label:entry.label,recordHistory:false});
  }
  else if(entry.type==='cell_formats'){await saveSeriesCellFormatBatch(entry[target],{label:entry.label,recordHistory:false});renderSeriesChildTable();}
  else if(entry.type==='row_order')await applySeriesRowOrder(entry[target],{recordHistory:false});
  else if(entry.type==='columns'){if(!await persistSeriesColumns(entry[target],[],entry[`${target}Settings`]||currentSeriesSettings(),{recordHistory:false}))throw new Error('设置保存失败');if(entry[`${target}View`]){state.seriesSortKey='';state.seriesSortRules=entry[`${target}View`].sorts;state.seriesColumnFilters=entry[`${target}View`].filters;renderSeriesChildTable();}}
  else if(entry.type==='insert_rows'){
    const operation=direction==='undo'?'delete':'restore';
    await api(`/api/case-manager/series/${state.seriesWorkspace.id}/children/bulk`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({child_ids:entry.ids,operation,payload:{}})});
    if(direction==='redo')await applySeriesRowOrder(entry.afterOrder,{recordHistory:false});
    else await reloadSeriesWorkspace();
  }
}
async function undoSeriesEdit(){
  if(state.seriesHistoryBusy||!state.seriesUndoStack.length)return;
  const entry=state.seriesUndoStack.pop();state.seriesHistoryBusy=true;updateSeriesHistoryButtons();
  try{await applySeriesHistory(entry,'undo');state.seriesRedoStack.push(entry);toast(`已撤销：${entry.label}`);}
  catch(e){state.seriesUndoStack.push(entry);toast(`撤销失败：${e.message}`);}
  finally{state.seriesHistoryBusy=false;updateSeriesHistoryButtons();}
}
async function redoSeriesEdit(){
  if(state.seriesHistoryBusy||!state.seriesRedoStack.length)return;
  const entry=state.seriesRedoStack.pop();state.seriesHistoryBusy=true;updateSeriesHistoryButtons();
  try{await applySeriesHistory(entry,'redo');state.seriesUndoStack.push(entry);toast(`已重做：${entry.label}`);}
  catch(e){state.seriesRedoStack.push(entry);toast(`重做失败：${e.message}`);}
  finally{state.seriesHistoryBusy=false;updateSeriesHistoryButtons();}
}
function seriesSelectionInsertPosition(axis){
  const bounds=seriesSelectionBounds();
  if(axis==='row'){
    const items=seriesFilteredItems(currentSeriesVisibleColumns());
    return bounds&&items[bounds.rowStart]?{index:bounds.rowStart,label:`第 ${bounds.rowStart+1} 行（${seriesCellValue(items[bounds.rowStart],currentSeriesVisibleColumns()[0]?.key)||'当前行'}）`}:{index:items.length,label:'表格末尾'};
  }
  const columns=currentSeriesVisibleColumns();
  return bounds&&columns[bounds.columnStart]?{index:bounds.columnStart,label:`“${columns[bounds.columnStart].label}”列`}:{index:columns.length,label:'最右侧'};
}
function openSeriesInsertRowsPanel(){
  if(!requireOnlineAction())return;
  const reference=seriesSelectionInsertPosition('row');
  showSeriesSide('插入行',`当前参照位置：${reference.label}`,`<section class="series-detail-block"><h3>插入位置和数量</h3><div class="series-form-grid"><div><label>位置</label><select class="input" id="seriesInsertRowSide"><option value="before">当前行之前</option><option value="after" ${reference.index>=(seriesFilteredItems(currentSeriesVisibleColumns()).length)?'selected':''}>当前行之后／表格末尾</option></select></div><div><label>插入行数</label><input class="input" id="seriesInsertRowCount" type="number" min="1" max="100" value="1"></div></div><p class="series-paste-help">先在主表选择任意单元格，即可把新行插入该行之前或之后。</p></section>`,`<button class="btn" onclick="closeSeriesSide()">取消</button><button class="btn primary" onclick="confirmInsertSeriesRows()">插入</button>`);
}
async function confirmInsertSeriesRows(){
  const reference=seriesSelectionInsertPosition('row'),count=Math.max(1,Math.min(100,Number($('seriesInsertRowCount')?.value||1))),side=$('seriesInsertRowSide')?.value||'before';
  const total=seriesFilteredItems(currentSeriesVisibleColumns()).length;
  const position=Math.min(total,reference.index+(side==='after'&&reference.index<total?1:0));
  try{
    const beforeOrder=seriesBaseItemsIgnoringColumn('').map(item=>Number(item.id));
    const data=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/children/insert`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({position,count})});
    closeSeriesSide();await reloadSeriesWorkspace();
    const afterOrder=seriesBaseItemsIgnoringColumn('').map(item=>Number(item.id));
    pushSeriesHistory({type:'insert_rows',label:`插入 ${count} 行`,ids:(data.items||[]).map(item=>Number(item.id)),beforeOrder,afterOrder});
    toast(`已插入 ${count} 行，可撤销`);
  }catch(e){toast(e.message);}
}
function openSeriesInsertColumnsPanel(){
  if(!requireOnlineAction())return;
  const reference=seriesSelectionInsertPosition('column');
  showSeriesSide('插入列',`当前参照位置：${reference.label}`,`<section class="series-detail-block"><h3>插入位置和列名</h3><div class="series-form-grid"><div><label>位置</label><select class="input" id="seriesInsertColumnSide"><option value="before">当前列之前</option><option value="after" ${reference.index>=currentSeriesVisibleColumns().length?'selected':''}>当前列之后／最右侧</option></select></div><div><label>插入列数</label><input class="input" id="seriesInsertColumnCount" type="number" min="1" max="50" value="1"></div><div class="full"><label>列名（可选，每行一个）</label><textarea class="input" id="seriesInsertColumnLabels" placeholder="例如：房号&#10;合同金额&#10;经办律师"></textarea></div></div><p class="series-paste-help">未填写的列名将自动命名为“新列 1、 新列 2……”。</p></section>`,`<button class="btn" onclick="closeSeriesSide()">取消</button><button class="btn primary" onclick="confirmInsertSeriesColumns()">插入</button>`);
}
async function confirmInsertSeriesColumns(){
  const reference=seriesSelectionInsertPosition('column'),count=Math.max(1,Math.min(50,Number($('seriesInsertColumnCount')?.value||1))),side=$('seriesInsertColumnSide')?.value||'before';
  const labels=String($('seriesInsertColumnLabels')?.value||'').split(/\r?\n/).map(value=>value.trim()).filter(Boolean);
  const before=currentSeriesColumns().map(column=>({...column})),beforeSettings={...currentSeriesSettings()};
  const visible=currentSeriesVisibleColumns(),target=visible[reference.index],rawIndex=target?before.findIndex(column=>column.key===target.key):before.length;
  const position=Math.max(0,Math.min(before.length,rawIndex+(side==='after'&&target?1:0)));
  const stamp=Date.now().toString(36);
  const additions=Array.from({length:count},(_,index)=>({key:`custom_${stamp}_${index}`,label:labels[index]||`新列 ${index+1}`,source:'custom',field_type:'text',semantic_type:'',currency:'CNY',width:160}));
  const after=[...before.slice(0,position),...additions,...before.slice(position)];
  if(await persistSeriesColumns(after,[],beforeSettings,{recordHistory:false})){
    pushSeriesHistory({type:'columns',label:`插入 ${count} 列`,before,after,beforeSettings,afterSettings:beforeSettings});
    closeSeriesSide();toast(`已插入 ${count} 列，可撤销`);
  }
}
function selectSeriesCellFromEditor(childId,key){
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns),row=items.findIndex(item=>Number(item.id)===Number(childId)),column=columns.findIndex(item=>item.key===key);
  if(row<0||column<0)return;
  state.seriesCellMultiSelection.clear();
  state.seriesCellSelection={startRow:row,startColumn:column,endRow:row,endColumn:column};applySeriesCellSelectionStyles();
}
function seriesEditorHasTextSelection(target){
  const editor=target instanceof Element?target.closest('.series-cell-rich-input'):null;
  if(editor){const selection=window.getSelection();return !!selection&&!selection.isCollapsed&&editor.contains(selection.anchorNode)&&editor.contains(selection.focusNode);}
  return (target instanceof HTMLTextAreaElement||target instanceof HTMLInputElement)&&Number.isInteger(target.selectionStart)&&target.selectionStart!==target.selectionEnd;
}
function seriesSelectedCellMatrix(){
  const keys=seriesSelectedCellKeySet();if(!keys.size)return [];
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns);
  const rows=[...new Set([...keys].map(key=>Number(key.split(':')[0])))].sort((a,b)=>a-b);
  const cols=[...new Set([...keys].map(key=>Number(key.split(':')[1])))].sort((a,b)=>a-b);
  const matrix=[];
  rows.forEach(row=>{
    if(!items[row])return;
    const values=[];
    cols.forEach(column=>values.push(keys.has(seriesMultiCellKey(row,column))?String(seriesCellValue(items[row],columns[column]?.key)??''):''));
    matrix.push(values);
  });
  return matrix;
}
function seriesClipboardTableHtml(matrix,formats=[],token=''){
  const contents=(value,format)=>seriesRichFormatSegments(value,format).map(segment=>{
    const style=segment.style||{},css=[style.bold?'font-weight:700':'',style.italic?'font-style:italic':'',style.underline?'text-decoration:underline':'',style.color?'color:#dc2626':'',style.highlight?'background-color:#fef08a':''].filter(Boolean).join(';');
    const text=esc(String(value).slice(segment.start,segment.end)).replace(/\n/g,'<br>');return css?`<span style="${css}">${text}</span>`:text;
  }).join('');
  return `<table data-stella-clipboard="${esc(token)}"><tbody>${matrix.map((row,r)=>`<tr>${row.map((value,c)=>{const format=formats[r]?.[c]||{},align=['left','center','right'].includes(format.align)?`text-align:${format.align};`:'';return `<td style="${align}${format.cell_background==='yellow'?'background-color:#fef08a;':''}">${contents(String(value),format)}</td>`}).join('')}</tr>`).join('')}</tbody></table>`;
}

function handleSeriesTableCopy(event){
  if(!state.seriesTableEditMode||seriesEditorHasTextSelection(event.target))return;
  const dirty=document.querySelector('#seriesChildTableHost .series-cell-rich-input:focus');
  if(seriesPendingCellSaves.size||(dirty&&seriesRichEditorValue(dirty)!==String(dirty.dataset.original??''))){event.preventDefault();toast('请先完成当前单元格保存，再复制表格区域');return;}
  state.seriesCut=null;
  const matrix=seriesSelectedCellMatrix();if(!matrix.length||!event.clipboardData)return;
  event.preventDefault();
  const models=seriesSelectedCellModels(),columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns),keys=seriesSelectedCellKeySet();
  const rows=[...new Set(models.map(model=>model.row))].sort((a,b)=>a-b),cols=[...new Set(models.map(model=>model.column))].sort((a,b)=>a-b);
  if(keys.size!==rows.length*cols.length){toast('选区不是完整的行列组合，请分开复制各区域，或选择完整行列');return false;}
  event.clipboardData.setData('text/plain',matrix.map(row=>row.join('\t')).join('\n'));
  const fullRows=rows.every(row=>columns.every((_,col)=>keys.has(seriesMultiCellKey(row,col))));
  const fullColumns=cols.every(col=>items.every((_,row)=>keys.has(seriesMultiCellKey(row,col))));
  const snapshotColumns=fullRows?currentSeriesColumns():cols.map(col=>columns[col]);
  const snapshotItems=fullColumns&&!fullRows?state.seriesWorkspace.children.filter(item=>item.source_status!=='deleted'):rows.map(row=>items[row]);
  const formats=rows.map(row=>cols.map(col=>cloneSeriesCellFormat(items[row].cell_formats?.[columns[col].key]))),token=Date.now().toString(36)+Math.random().toString(36).slice(2);
  event.clipboardData.setData('text/html',seriesClipboardTableHtml(matrix,formats,token));
  state.seriesTableClipboard={token,seriesId:state.seriesWorkspace.id,axis:fullRows?'row':fullColumns?'column':'cells',source_ids:rows.map(row=>items[row].id),source_keys:cols.map(col=>columns[col].key),matrix,
    formats,
    snapshot:{columns:snapshotColumns.map(column=>({...column})),rows:snapshotItems.map(item=>({id:item.id,values:Object.fromEntries(snapshotColumns.map(column=>[column.key,String(seriesCellValue(item,column.key)??'')])),formats:Object.fromEntries(snapshotColumns.map(column=>[column.key,cloneSeriesCellFormat(item.cell_formats?.[column.key])]))}))}};
  state.seriesCut=null;
  applySeriesCellSelectionStyles();
  return true;
}
async function clearSeriesSelection(mode){
  const models=seriesSelectedCellModels().filter(model=>seriesCellEditable(model.columnDef));
  try{
    if(mode==='format'){await saveSeriesCellFormatBatch(models.map(model=>({childId:model.item.id,field:model.columnDef.key,before:model.item.cell_formats?.[model.columnDef.key]||{},format:{}})),{label:'清除所选格式'});renderSeriesChildTable();}
    else await saveSeriesCellBatch(models.map(model=>({childId:model.item.id,field:model.columnDef.key,value:'',...(mode==='all'?{format:{}}:{})})),{label:mode==='all'?'清除内容和格式':'清除所选内容'});
    closeSeriesTableContextMenu();
  }catch(e){toast(e.message);}
}
async function seriesClipboardMenuAction(action){
  closeSeriesTableContextMenu();
  document.querySelector('#seriesChildTableHost .series-table-wrap')?.focus();
  try{
    await flushSeriesTableEditors();
    if(action==='paste'){
      const workspace=state.seriesWorkspace,anchor=JSON.stringify(seriesSelectionAnchorBounds()),data=new Map();
      if(navigator.clipboard.read){const items=await navigator.clipboard.read();for(const item of items)for(const type of ['text/plain','text/html'])if(item.types.includes(type))data.set(type,await (await item.getType(type)).text());}
      else data.set('text/plain',await navigator.clipboard.readText());
      if(state.seriesWorkspace!==workspace||JSON.stringify(seriesSelectionAnchorBounds())!==anchor)throw new Error('目标选区已变化');
      await handleSeriesTablePaste({clipboardData:{getData:type=>data.get(type)||''},preventDefault(){}});return;
    }
    const data=new Map();const event={defaultPrevented:false,preventDefault(){this.defaultPrevented=true;},target:document.querySelector('#seriesChildTableHost .series-table-wrap'),clipboardData:{setData:(key,value)=>data.set(key,value),getData:key=>data.get(key)||''}};
    action==='cut'?handleSeriesTableCut(event):handleSeriesTableCopy(event);
    if(!event.defaultPrevented||!data.has('text/plain'))return;
    if(navigator.clipboard.write&&window.ClipboardItem)await navigator.clipboard.write([new ClipboardItem({'text/plain':new Blob([data.get('text/plain')],{type:'text/plain'}),'text/html':new Blob([data.get('text/html')],{type:'text/html'})})]);
    else await navigator.clipboard.writeText(data.get('text/plain'));
    toast(action==='cut'?'已剪切，粘贴成功后移动源内容':'已复制所选区域');
  }catch(e){cancelSeriesTableClipboard();toast('剪贴板操作失败，请使用系统快捷键');}
}
async function insertSeriesCopiedAxis(side){
  const copied=state.seriesTableClipboard,context=state.seriesTableContext;
  if(!copied||!context||copied.seriesId!==state.seriesWorkspace.id||!['row','column'].includes(copied.axis))return toast('请先复制当前系列的完整行或列');
  if(state.seriesCut)return toast('剪切移动请使用粘贴；插入复制用于创建独立副本');
  const before=currentSeriesColumns().map(column=>({...column})),settings={...currentSeriesSettings()},beforeOrder=seriesBaseItemsIgnoringColumn('').map(item=>item.id);
  const items=seriesFilteredItems(currentSeriesVisibleColumns()),columns=currentSeriesVisibleColumns();
  const body={axis:copied.axis,side,record_history:true,source_ids:copied.source_ids,source_keys:copied.source_keys,snapshot:copied.snapshot,target_id:items[context.row]?.id,target_key:columns[context.column]?.key};
  try{
    const response=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/table/insert-copy`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    await reloadSeriesWorkspace();
    pushSeriesHistory({type:'paste_transaction',label:copied.axis==='row'?'插入复制的子案':'插入复制的列',token:response.undo_token});
    closeSeriesTableContextMenu();toast('已插入独立副本，可撤销');
  }catch(e){toast(e.message);}
}
function handleSeriesTableCut(event){
  if(!state.seriesTableEditMode||seriesEditorHasTextSelection(event.target))return;
  const copied=handleSeriesTableCopy(event);
  if(copied!==true)return;
  if($('seriesCancelClipboard'))$('seriesCancelClipboard').textContent='取消剪切';
  state.seriesCut={seriesId:state.seriesWorkspace.id,text:event.clipboardData.getData('text/plain'),sources:seriesSelectedCellModels().filter(model=>seriesCellEditable(model.columnDef)).map(model=>({childId:model.item.id,field:model.columnDef.key,value:String(model.value??''),expectedFormat:cloneSeriesCellFormat(model.item.cell_formats?.[model.columnDef.key])}))};
}
function seriesClipboardHasTable(clipboardData){
  return /<table[\s>]/i.test(String(clipboardData?.getData('text/html')||''));
}
function seriesClipboardIsGrid(clipboardData){
  return seriesClipboardHasTable(clipboardData)||String(clipboardData?.getData('text/plain')||'').includes('\t');
}
function seriesClipboardMatrix(clipboardData){
  const text=String(clipboardData?.getData('text/plain')||'');
  const html=String(clipboardData?.getData('text/html')||'');
  if(html&&/<table[\s>]/i.test(html)){
    const table=new DOMParser().parseFromString(html,'text/html').querySelector('table');
    const rows=[...(table?.rows||[])];
    if(rows.length){
      const matrix=[];
      rows.forEach((sourceRow,rowIndex)=>{
        matrix[rowIndex]??=[];
        let columnIndex=0;
        [...sourceRow.cells].forEach(cell=>{
          while(matrix[rowIndex][columnIndex]!==undefined)columnIndex++;
          const content=cell.cloneNode(true);content.querySelectorAll('br').forEach(br=>br.replaceWith('\n'));
          const value=String(content.textContent??'').replace(/\r\n?/g,'\n');
          const rowSpan=Math.max(1,Number(cell.rowSpan||1)),columnSpan=Math.max(1,Number(cell.colSpan||1));
          for(let targetRow=rowIndex;targetRow<rowIndex+rowSpan;targetRow++){
            matrix[targetRow]??=[];
            for(let targetColumn=columnIndex;targetColumn<columnIndex+columnSpan;targetColumn++)matrix[targetRow][targetColumn]=targetRow===rowIndex&&targetColumn===columnIndex?value:'';
          }
          columnIndex+=columnSpan;
        });
      });
      return matrix.map(row=>row.map(value=>value??''));
    }
  }
  return text.replace(/\r\n/g,'\n').replace(/\r/g,'\n').replace(/\n$/,'').split('\n').map(row=>row.split('\t'));
}
function handleSeriesTablePaste(...args){
  const pending=persistSeriesTablePaste(...args);
  seriesPendingCellSaves.add(pending);
  pending.then(()=>seriesPendingCellSaves.delete(pending),()=>seriesPendingCellSaves.delete(pending));
  return pending;
}
async function persistSeriesTablePaste(event){
  if(!state.seriesTableEditMode||isOfflineReadonly())return;
  // 纯文本换行属于一个单元格的内容，应交给 textarea 的原生粘贴处理。
  // 只有 HTML 表格或制表符分列的数据，才按连续单元格区域写入。
  const isGrid=seriesClipboardIsGrid(event.clipboardData);
  if(!isGrid&&event.target?.closest?.('input,textarea,[contenteditable="true"]'))return;
  if(!isGrid&&!event.clipboardData?.getData('text/plain'))return;
  event.preventDefault();
  const bounds=seriesSelectionAnchorBounds();if(!bounds)return toast('请先点击要开始粘贴的单元格');
  const matrix=isGrid?seriesClipboardMatrix(event.clipboardData):[[event.clipboardData.getData('text/plain')]];
  if(!matrix.length||!matrix.some(row=>row.length))return;
  let columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns);
  const copied=state.seriesTableClipboard;
  const internal=!!copied?.token&&String(event.clipboardData.getData('text/html')||'').includes(`data-stella-clipboard="${copied.token}"`);
  const isCut=internal&&state.seriesCut?.seriesId===state.seriesWorkspace.id&&state.seriesCut.text===event.clipboardData.getData('text/plain');
  if(isCut&&state.seriesTableClipboard?.axis==='column'){
    const sourceKeys=state.seriesTableClipboard.source_keys,target=columns[bounds.columnStart]?.key,before=currentSeriesColumns().map(column=>({...column})),settings={...currentSeriesSettings()};
    if(!target||sourceKeys.includes(target))return;
    if(sourceKeys.some(key=>!before.some(column=>column.key===key)))return toast('剪切的列已变化，请重新剪切');
    const next=before.filter(column=>!sourceKeys.includes(column.key)),position=next.findIndex(column=>column.key===target);
    next.splice(position,0,...sourceKeys.map(key=>before.find(column=>column.key===key)));
    if(await persistSeriesColumns(next,[],settings,{recordHistory:false})){
      pushSeriesHistory({type:'columns',label:'移动所选列',before,after:next,beforeSettings:settings,afterSettings:settings});state.seriesCut=null;state.seriesTableClipboard=null;applySeriesCellSelectionStyles();toast('已移动列，保留原有字段关联');
    }
    return;
  }
  if(isCut&&state.seriesTableClipboard?.axis==='row'){
    const sources=state.seriesTableClipboard.source_ids.map(Number),target=Number(items[bounds.rowStart]?.id);
    if(!target||sources.includes(target))return;
    const all=state.seriesWorkspace.children.filter(item=>item.source_status!=='deleted').map(item=>Number(item.id));
    const order=all.filter(id=>!sources.includes(id)),position=order.indexOf(target);
    order.splice(position,0,...sources);
    try{await applySeriesRowOrder(order,{before:all});state.seriesCut=null;state.seriesTableClipboard=null;applySeriesCellSelectionStyles();toast('已移动子案，保留原有文件夹和台账关联');}catch(e){toast(e.message);}return;
  }
  try{
    const workspace=state.seriesWorkspace,models=seriesSelectedCellModels();
    let values=matrix.map(row=>Array.from({length:Math.max(...matrix.map(item=>item.length))},(_,column)=>String(row[column]??''))),formats=internal?copied.formats:undefined;
    let rowIds=items.map(item=>Number(item.id)),keys=columns.map(column=>column.key),row=bounds.rowStart,column=bounds.columnStart;
    if(models.length>1){
      const rows=[...new Set(models.map(model=>model.row))].sort((a,b)=>a-b),cols=[...new Set(models.map(model=>model.column))].sort((a,b)=>a-b);
      if(rows.length*cols.length!==models.length||rows.length%values.length||cols.length%values[0].length)return toast('目标选区形状不匹配，请选择起始单元格或匹配的行列区域');
      if(isCut&&(rows.length!==values.length||cols.length!==values[0].length))return toast('剪切区域不能重复填充，请选择同样大小的目标');
      const original=values,originalFormats=formats;
      values=rows.map((_,r)=>cols.map((_,c)=>original[r%original.length][c%original[0].length]));
      if(originalFormats)formats=rows.map((_,r)=>cols.map((_,c)=>cloneSeriesCellFormat(originalFormats[r%original.length]?.[c%original[0].length])));
      rowIds=rows.map(row=>Number(items[row].id));keys=cols.map(col=>columns[col].key);row=0;column=0;
    }
    const response=await api(`/api/case-manager/series/${workspace.id}/table/paste`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({matrix:values,row_ids:rowIds,keys,row,column,...(formats?{formats}:{}),cut:isCut?state.seriesCut.sources:[]})});
    if(state.seriesWorkspace!==workspace)return;
    pushSeriesHistory({type:'paste_transaction',label:'粘贴表格区域',token:response.undo_token});
    state.seriesCut=null;if(isCut)state.seriesTableClipboard=null;
    try{await reloadSeriesWorkspace();}catch(e){toast('粘贴已保存，页面刷新失败，请重新打开系列案件');return;}
    toast('粘贴已保存，可整体撤销');
    const status=$('seriesSheetStatus');if(status)status.textContent='最近 16 次表格粘贴可在 30 分钟内整体撤销；关闭或重新打开系列后撤销列表清空。';
  }catch(e){toast(`粘贴失败：${e.message}`);}
}

function prepareSeriesCellLayout(host){
  host.querySelectorAll('textarea.series-cell-input').forEach(seriesAutoGrowCell);
  const frozenRows=currentSeriesSettings().freeze_rows;if(!frozenRows)return;
  const table=host.querySelector('.series-table'),head=table?.tHead;if(!table||!head)return;
  let top=head.getBoundingClientRect().height;
  [...table.tBodies[0].rows].slice(0,frozenRows).forEach(row=>{[...row.cells].forEach(cell=>cell.style.top=`calc(var(--series-table-sticky-top, 0px) + ${top}px)`);top+=row.getBoundingClientRect().height;});
}
function copySeriesCellText(el){
  const raw=String(el?.dataset?.copy??'');
  if(!raw.trim())return toast('该单元格暂无内容');
  const preview=raw.replace(/\s+/g,' ').slice(0,14)+(raw.length>14?'…':'');
  const done=()=>{el.classList.add('copied');toast(`已复制：${preview}`);setTimeout(()=>el.classList.remove('copied'),1200);};
  const fallback=()=>{const area=document.createElement('textarea');area.value=raw;area.style.cssText='position:fixed;top:0;left:0;opacity:0;pointer-events:none;';document.body.appendChild(area);area.focus();area.select();try{document.execCommand('copy');done();}catch(e){toast('复制失败，请手动选择文本复制');}area.remove();};
  if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(raw).then(done).catch(fallback);}
  else fallback();
}
function seriesRichFormatSegments(value,format={}){
  const text=String(value??''),length=text.length;
  const runs=(format?.runs||[]).map(run=>({
    start:Math.max(0,Math.min(length,Number(run.start)||0)),end:Math.max(0,Math.min(length,Number(run.end)||0)),
    bold:!!run.bold,italic:!!run.italic,underline:!!run.underline,color:run.color==='red'?'red':'',highlight:run.highlight==='yellow'?'yellow':''
  })).filter(run=>run.end>run.start&&(run.bold||run.italic||run.underline||run.color||run.highlight));
  const points=[0,length,...runs.flatMap(run=>[run.start,run.end])].filter((point,index,all)=>all.indexOf(point)===index).sort((a,b)=>a-b),segments=[];
  for(let index=0;index<points.length-1;index++){
    const start=points[index],end=points[index+1],style={};
    runs.filter(run=>run.start<=start&&run.end>=end).forEach(run=>{if(run.bold)style.bold=true;if(run.italic)style.italic=true;if(run.underline)style.underline=true;if(run.color)style.color=run.color;if(run.highlight)style.highlight=run.highlight;});
    segments.push({start,end,style});
  }
  return segments;
}
function seriesRichTextHtml(value,format={}){
  const text=String(value??'');if(!text)return '';
  return seriesRichFormatSegments(text,format).map(segment=>{
    const classes=[segment.style.bold?'series-rich-bold':'',segment.style.italic?'series-rich-italic':'',segment.style.underline?'series-rich-underline':'',segment.style.color==='red'?'series-rich-red':'',segment.style.highlight==='yellow'?'series-rich-highlight':''].filter(Boolean).join(' ');
    const content=esc(text.slice(segment.start,segment.end)).replace(/\n/g,'<br>');
    return classes?`<span class="${classes}">${content}</span>`:content;
  }).join('');
}
function seriesPlainTextFromFragment(node){
  let result='';
  const walk=current=>{
    if(current.nodeType===Node.TEXT_NODE){result+=current.nodeValue||'';return;}
    if(current.nodeType!==Node.ELEMENT_NODE&&current.nodeType!==Node.DOCUMENT_FRAGMENT_NODE)return;
    const tag=current.nodeType===Node.ELEMENT_NODE?current.tagName:'';
    if(tag==='BR'){result+='\n';return;}
    const isBlock=['DIV','P','LI'].includes(tag);
    // 块级分隔符要加在块“前面”：WebKit 回车后 DOM 是 `第一行<div>第二行</div>`，
    // 若只在块后面补 \n，会得到 `第一行第二行\n`，末尾 \n 又被去掉，换行就丢了。
    if(isBlock&&result&&!result.endsWith('\n'))result+='\n';
    const before=result.length;
    current.childNodes.forEach(walk);
    if(isBlock&&result.length>before&&!result.endsWith('\n'))result+='\n';
  };
  walk(node);return result.replace(/\r/g,'');
}
function seriesRichEditorValue(editor){return seriesPlainTextFromFragment(editor).replace(/\n$/,'');}
function seriesEditorSelectionOffsets(editor){
  const selection=window.getSelection();if(!selection||selection.isCollapsed||!selection.rangeCount||!editor.contains(selection.anchorNode)||!editor.contains(selection.focusNode))return null;
  const range=selection.getRangeAt(0),before=range.cloneRange();before.selectNodeContents(editor);before.setEnd(range.startContainer,range.startOffset);
  const start=seriesPlainTextFromFragment(before.cloneContents()).length,end=start+seriesPlainTextFromFragment(range.cloneContents()).length;
  return end>start?{start,end}:null;
}
function seriesFormatModelFromSegments(segments){
  const runs=[];
  segments.forEach(segment=>{
    const style=segment.style||{};if(!style.bold&&!style.italic&&!style.underline&&!style.color&&!style.highlight)return;
    const previous=runs[runs.length-1];
    const same=previous&&previous.end===segment.start&&previous.bold===!!style.bold&&previous.italic===!!style.italic&&previous.underline===!!style.underline&&(previous.color||'')===(style.color||'')&&(previous.highlight||'')===(style.highlight||'');
    if(same){previous.end=segment.end;return;}
    runs.push({start:segment.start,end:segment.end,...(style.bold?{bold:true}:{}),...(style.italic?{italic:true}:{}),...(style.underline?{underline:true}:{}),...(style.color?{color:style.color}:{}),...(style.highlight?{highlight:style.highlight}:{})});
  });
  return runs.length?{runs}:{};
}
function toggleSeriesRichFormat(value,format,start,end,key){
  const segments=seriesRichFormatSegments(value,format),affected=segments.filter(segment=>segment.end>start&&segment.start<end);
  if(!affected.length)return format||{};
  const enabled=affected.every(segment=>!!segment.style[key]);
  affected.forEach(segment=>{if(enabled)delete segment.style[key];else segment.style[key]=key==='color'?'red':key==='highlight'?'yellow':true;});
  return seriesFormatModelFromSegments(segments);
}
const seriesPendingCellSaves=new Set();
function saveSeriesRichCell(editor,childId,field){
  if(editor._seriesSavePromise){editor._seriesResaveRequested=true;return editor._seriesSavePromise;}
  const workspace=state.seriesWorkspace;
  const pending=(async()=>{
    let success;
    do{
      editor._seriesResaveRequested=false;
      success=await persistSeriesRichCell(editor,childId,field);
    }while(success&&editor._seriesResaveRequested&&state.seriesWorkspace===workspace&&editor.isConnected&&seriesRichEditorValue(editor)!==String(editor.dataset.original??''));
    if (success) {
      editor.removeAttribute('aria-invalid');
      if (seriesRichEditorValue(editor)===String(editor.dataset.original??'')) delete editor.dataset.seriesDirty;
    } else {
      editor.setAttribute('aria-invalid','true');
      editor.dataset.seriesDirty='1';
    }
    return success;
  })();
  editor._seriesSavePromise=pending;
  seriesPendingCellSaves.add(pending);
  pending.finally(()=>{seriesPendingCellSaves.delete(pending);if(editor._seriesSavePromise===pending)delete editor._seriesSavePromise;});
  return pending;
}
function handleSeriesEditorKeydown(event){
  if(event.isComposing||event.keyCode===229)return;
  const editor=event.currentTarget;
  if(event.key==='Escape'){
    event.preventDefault();event.stopPropagation();
    const cell=editor.closest('td'),item=state.seriesWorkspace?.children.find(item=>Number(item.id)===Number(cell?.dataset.seriesChildId));
    editor.innerHTML=seriesRichTextHtml(String(editor.dataset.original??''),item?.cell_formats?.[cell?.dataset.seriesColumnKey]);
    editor.blur();return;
  }
  if((event.metaKey||event.ctrlKey)&&event.key==='Enter'){event.preventDefault();editor.blur();}
}

async function persistSeriesRichCell(editor,childId,field){
  const original=String(editor.dataset.original??''),next=seriesRichEditorValue(editor);if(original===next)return true;
  const workspace=state.seriesWorkspace;
  if(!workspace?.id)return false;
  const seriesId=workspace.id;
  const originalFormat=JSON.parse(JSON.stringify((workspace.children||[]).find(item=>Number(item.id)===Number(childId))?.cell_formats?.[field]||{}));
  editor.classList.add('saving');
  try{
    const updated=await api(`/api/case-manager/series/${seriesId}/children/${childId}/cell`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({field,value:next,preserve_format:true,expected_value:original})});
    if(state.seriesWorkspace!==workspace)return true;
    const index=(state.seriesWorkspace.children||[]).findIndex(item=>Number(item.id)===Number(childId));
    if(index>=0)state.seriesWorkspace.children[index]={...state.seriesWorkspace.children[index],...updated,cell_formats:{...(updated.cell_formats||{})}};
    const item=state.seriesWorkspace.children[index];
    const saved=String(item?seriesCellValue(item,field)??next:next);
    if(editor.isConnected&&document.activeElement!==editor&&seriesRichEditorValue(editor)===next)editor.innerHTML=seriesRichTextHtml(saved,item?.cell_formats?.[field]);
    editor.dataset.original=saved;editor.classList.remove('saving');editor.classList.add('saved');
    pushSeriesHistory({type:'cells',label:'编辑单元格',before:[{childId:Number(childId),field,value:original,format:originalFormat}],after:[{childId:Number(childId),field,value:saved,format:item?.cell_formats?.[field]||{}}]});
    setTimeout(()=>editor.classList.remove('saved'),700);
    return true;
  }catch(e){editor.classList.remove('saving');toast(e.message);return false;}
}
function closeSeriesTableContextMenu(){
  $('seriesTableContextMenu')?.classList.remove('show');state.seriesTableContext=null;
}
function selectSeriesAxis(event,axis,index){
  if(!state.seriesTableEditMode)return;
  event.preventDefault();event.stopPropagation();
  const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns);
  const anchor=state.seriesAxisAnchor;
  const first=event.shiftKey&&anchor?.axis===axis?anchor.index:index;
  if(!(event.metaKey||event.ctrlKey))state.seriesCellMultiSelection.clear();
  else seriesSelectedCellKeySet().forEach(key=>state.seriesCellMultiSelection.add(key));
  state.seriesCellSelection=null;
  const low=Math.min(first,index),high=Math.max(first,index);
  const keys=[];
  for(let row=0;row<items.length;row++)for(let col=0;col<columns.length;col++)if((axis==='row'?row:col)>=low&&(axis==='row'?row:col)<=high)keys.push(seriesMultiCellKey(row,col));
  const remove=(event.metaKey||event.ctrlKey)&&keys.every(key=>state.seriesCellMultiSelection.has(key));
  keys.forEach(key=>remove?state.seriesCellMultiSelection.delete(key):state.seriesCellMultiSelection.add(key));
  if(!event.shiftKey)state.seriesAxisAnchor={axis,index};
  if(axis==='row'){
    state.seriesSelectedChildIds.clear();
    items.forEach((item,row)=>{if(columns.every((_,col)=>state.seriesCellMultiSelection.has(seriesMultiCellKey(row,col))))state.seriesSelectedChildIds.add(Number(item.id));});
    document.querySelectorAll('#seriesChildTableHost tr[data-series-child-id] input[type="checkbox"]').forEach(box=>box.checked=state.seriesSelectedChildIds.has(Number(box.closest('tr').dataset.seriesChildId)));
  }
  applySeriesCellSelectionStyles();updateSeriesSelectionSummary();
}
function startSeriesAxisDrag(event,axis,index){
  if(!state.seriesTableEditMode||event.button!==0||event.altKey)return;
  event.preventDefault();event.stopPropagation();
  selectSeriesAxis(event,axis,index);
  const start=index, base=(event.metaKey||event.ctrlKey)?new Set(seriesSelectedCellKeySet()):new Set();
  let moved=false;
  const move=e=>{
    const target=document.elementFromPoint(e.clientX,e.clientY);
    const marker=axis==='row'?target?.closest('tr[data-series-child-id]'):target?.closest('th[data-series-column-index]');
    if(!marker)return;
    const next=Number(axis==='row'?marker.dataset.seriesRowIndex:marker.dataset.seriesColumnIndex);
    if(!Number.isInteger(next))return;
    if(next!==start)moved=true;
    if(!moved)return;
    e.preventDefault();window.getSelection()?.removeAllRanges();
    const columns=currentSeriesVisibleColumns(),items=seriesFilteredItems(columns),lo=Math.min(start,next),hi=Math.max(start,next);
    state.seriesCellSelection=null;state.seriesCellMultiSelection=new Set(base);
    for(let r=0;r<items.length;r++)for(let c=0;c<columns.length;c++)if((axis==='row'?r:c)>=lo&&(axis==='row'?r:c)<=hi)state.seriesCellMultiSelection.add(seriesMultiCellKey(r,c));
    state.seriesSelectedChildIds.clear();
    items.forEach((item,r)=>{if(columns.every((_,c)=>state.seriesCellMultiSelection.has(seriesMultiCellKey(r,c))))state.seriesSelectedChildIds.add(Number(item.id));});
    document.querySelectorAll('#seriesChildTableHost tr[data-series-child-id] input[type="checkbox"]').forEach(box=>box.checked=state.seriesSelectedChildIds.has(Number(box.closest('tr').dataset.seriesChildId)));
    applySeriesCellSelectionStyles();updateSeriesSelectionSummary();
  };
  const up=()=>{window.removeEventListener('mousemove',move);window.removeEventListener('mouseup',up);document.querySelector('#seriesChildTableHost .series-table-wrap')?.focus({preventScroll:true});};
  window.addEventListener('mousemove',move);window.addEventListener('mouseup',up,{once:true});
}
function selectSeriesRow(row){
  const columns=currentSeriesVisibleColumns();if(!columns.length)return;
  state.seriesCellMultiSelection.clear();
  state.seriesCellSelection={startRow:row,startColumn:0,endRow:row,endColumn:columns.length-1};applySeriesCellSelectionStyles();
}
function selectSeriesColumnIndex(column){
  const rows=seriesFilteredItems(currentSeriesVisibleColumns()).length;if(!rows)return;
  state.seriesCellMultiSelection.clear();
  state.seriesCellSelection={startRow:0,startColumn:column,endRow:rows-1,endColumn:column};applySeriesCellSelectionStyles();
}
function seriesExtractPhone(text){
  const match=String(text||'').match(/(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d{9}(?!\d)|(?<!\d)0\d{2,3}[-\s]?\d{7,8}(?!\d)/);
  return match?match[0].trim():'';
}
function seriesExtractEmail(text){
  const match=String(text||'').match(/[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}/);
  return match?match[0].trim():'';
}
function seriesContactNameForRow(item, columns){
  if(!item)return '';
  const cols = Array.isArray(columns) && columns.length ? columns : currentSeriesColumns();
  const nameColumns=cols.filter(column=>/姓名|联系人|负责人|名称/.test(String(column.label||'')));
  for(const column of nameColumns){
    const value=String(seriesCellValue(item,column.key)||'').trim();
    if(value&&!/[\d@]/.test(value))return value;
  }
  for(const key of ['display_name','clients','opponents']){
    const value=String(seriesCellValue(item,key)||'').trim();
    if(value&&!/[\d@]/.test(value))return value;
  }
  const party=Array.isArray(item.parties)?item.parties.find(entry=>String(entry?.name||'').trim()):null;
  if(party)return String(party.name).trim();
  return '';
}
function seriesContactNameFromCell(raw){
  const excluded=/公司|集团|事务所|法院|银行|合作社|委员会|中心|机构/;
  const lines=String(raw||'').split(/\r?\n/).map(line=>line.trim()).filter(Boolean);
  for(const line of lines){
    if(/电话|手机|邮箱|email|@/i.test(line))continue;
    const candidate=line.replace(/^(?:联系人|承办人|经办人|立案人|姓名|秘书)\s*[：:]\s*/,'').split(/[，,；;]/)[0].trim();
    if(candidate.length<2||excluded.test(candidate)||/[\d]/.test(candidate))continue;
    if(/[\u4e00-\u9fff]/.test(candidate))return candidate;
  }
  return '';
}
function seriesCellContactSyncHtml(context){
  if(context.scope!=='cell')return '';
  const columns=currentSeriesVisibleColumns();
  const items=seriesFilteredItems(columns);
  const item=items[context.row];
  const column=columns[context.column];
  if(!item||!column)return '';
  const raw=String(seriesCellValue(item,column.key)||'');
  const phone=seriesExtractPhone(raw),email=seriesExtractEmail(raw);
  if(!phone&&!email)return '';
  const name=seriesContactNameFromCell(raw)||seriesContactNameForRow(item)||phone||email;
  const caseNumber=String(seriesCellValue(item,'case_no')||item.case_no||'').split(/\r?\n/).map(value=>value.trim()).find(Boolean)||'';
  const contact={roleType:'联系人',name,phone,email,caseNumber,notes:`系列案「${String(state.seriesWorkspace?.title||'')}」${column.label||''}列`};
  const encoded=encodeURIComponent(JSON.stringify(contact));
  return `<button type="button" class="series-context-menu-item" onclick="closeSeriesTableContextMenu();syncContactToICloud(this,'${encoded}')">${contactSyncIcon()} 同步到 iCloud 通讯录</button>`;
}
function seriesContextMenuTitle(context){
  if(context.scope==='text')return '已选文字';
  if(context.scope==='row')return `第 ${context.row+1} 行`;
  if(context.scope==='column')return `${seriesColumnLetters(context.column)} 列`;
  return seriesCellAddress(context.row,context.column);
}
function openSeriesTableContextMenu(event,context){
  if(isOfflineReadonly())return;
  event.preventDefault();event.stopPropagation();
  state.seriesTableContext=context;
  const menu=$('seriesTableContextMenu');if(!menu)return;
  if(!state.seriesTableEditMode){
    // 非编辑模式：仅当单元格包含电话或邮箱时，提供“同步到 iCloud 通讯录”。
    const syncEntry=seriesCellContactSyncHtml(context);
    if(!syncEntry)return;
    menu.innerHTML=`<div class="series-context-menu-title">${esc(seriesContextMenuTitle(context))}</div><div class="series-context-menu-group">${syncEntry}</div>`;
    menu.classList.add('show');
    const width=226,height=menu.offsetHeight||276,left=Math.max(8,Math.min(event.clientX,window.innerWidth-width-8)),top=Math.max(8,Math.min(event.clientY,window.innerHeight-height-8));
    menu.style.left=`${left}px`;menu.style.top=`${top}px`;
    return;
  }
  const insertRows=context.scope!=='text'&&context.scope!=='column';
  const insertColumns=context.scope!=='text'&&context.scope!=='row';
  const formats=`<div class="series-context-menu-group"><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextTextFormat('bold')"><strong>B</strong> 加粗</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextTextFormat('highlight')"><strong>▇</strong> 文字高亮</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextTextFormat('color')"><strong style="color:#dc2626">A</strong> 标红</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextTextFormat('underline')"><strong><u>U</u></strong> 下划线</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextTextFormat('italic')"><strong><i>I</i></strong> 倾斜</button></div>`;
  const cellBackground=context.scope==='text'?'':`<div class="series-context-menu-group"><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextCellBackground('yellow')"><strong style="background:#fde68a">▇</strong> 高亮单元格</button></div>`;
  const alignments=context.scope==='text'?'':`<div class="series-context-menu-group"><div class="series-context-menu-label">水平对齐</div><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextAlign('left')"><strong>⯇</strong> 左对齐</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextAlign('center')"><strong>≡</strong> 居中</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextAlign('right')"><strong>⯈</strong> 右对齐</button></div>`;
  const verticalAlignments=context.scope==='text'?'':`<div class="series-context-menu-group"><div class="series-context-menu-label">垂直对齐</div><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextVerticalAlign('top')"><strong>↥</strong> 上对齐</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextVerticalAlign('center')"><strong>↕</strong> 居中</button><button type="button" class="series-context-menu-item" onmousedown="event.preventDefault()" onclick="applySeriesContextVerticalAlign('bottom')"><strong>↧</strong> 下对齐</button></div>`;
  const clipboardTools=context.scope==='text'?'':`<div class="series-context-menu-group"><button type="button" class="series-context-menu-item" onclick="seriesClipboardMenuAction('copy')">复制</button><button type="button" class="series-context-menu-item" onclick="seriesClipboardMenuAction('cut')">剪切</button><button type="button" class="series-context-menu-item" onclick="seriesClipboardMenuAction('paste')">粘贴</button><button type="button" class="series-context-menu-item" onclick="clearSeriesSelection('content')">清除内容</button><button type="button" class="series-context-menu-item" onclick="clearSeriesSelection('format')">清除格式</button><button type="button" class="series-context-menu-item" onclick="clearSeriesSelection('all')">清除内容和格式</button>${state.seriesTableClipboard?.axis==='row'||state.seriesTableClipboard?.axis==='column'?`<button type="button" class="series-context-menu-item" onclick="insertSeriesCopiedAxis('before')">在${state.seriesTableClipboard.axis==='row'?'上方':'左侧'}插入复制的${state.seriesTableClipboard.axis==='row'?'行':'列'}</button><button type="button" class="series-context-menu-item" onclick="insertSeriesCopiedAxis('after')">在${state.seriesTableClipboard.axis==='row'?'下方':'右侧'}插入复制的${state.seriesTableClipboard.axis==='row'?'行':'列'}</button>`:''}</div>`;
  menu.innerHTML=`<div class="series-context-menu-title">${esc(seriesContextMenuTitle(context))}</div>${clipboardTools}${insertRows?`<div class="series-context-menu-group"><button type="button" class="series-context-menu-item" onclick="insertSeriesContextRows('before')">在上方插入行</button><button type="button" class="series-context-menu-item" onclick="insertSeriesContextRows('after')">在下方插入行</button></div>`:''}${insertColumns?`<div class="series-context-menu-group"><button type="button" class="series-context-menu-item" onclick="insertSeriesContextColumns('before')">在左侧插入列</button><button type="button" class="series-context-menu-item" onclick="insertSeriesContextColumns('after')">在右侧插入列</button></div>`:''}${formats}${cellBackground}${alignments}${verticalAlignments}`;
  menu.classList.add('show');
  const width=226,height=menu.offsetHeight||276,left=Math.max(8,Math.min(event.clientX,window.innerWidth-width-8)),top=Math.max(8,Math.min(event.clientY,window.innerHeight-height-8));
  menu.style.left=`${left}px`;menu.style.top=`${top}px`;
}
function openSeriesCellContextMenu(event,row,column){
  const editor=event.target instanceof Element?event.target.closest('.series-cell-rich-input'):null;
  const offsets=editor?seriesEditorSelectionOffsets(editor):null;
  if(offsets){
    selectSeriesCellFromEditor(Number(editor.closest('td')?.dataset.seriesChildId||0),editor.closest('td')?.dataset.seriesColumnKey||'');
    return openSeriesTableContextMenu(event,{scope:'text',row,column,start:offsets.start,end:offsets.end});
  }
  const inside=seriesSelectedCellKeySet().has(seriesMultiCellKey(row,column));
  if(!inside){state.seriesCellMultiSelection.clear();state.seriesCellSelection={startRow:row,startColumn:column,endRow:row,endColumn:column};applySeriesCellSelectionStyles();}
  openSeriesTableContextMenu(event,{scope:'cell',row,column});
}
function openSeriesRowContextMenu(event,row){if(!currentSeriesVisibleColumns().every((_,col)=>seriesSelectedCellKeySet().has(seriesMultiCellKey(row,col))))selectSeriesRow(row);openSeriesTableContextMenu(event,{scope:'row',row,column:0});}
function openSeriesColumnContextMenu(event,column){if(!seriesFilteredItems(currentSeriesVisibleColumns()).every((_,row)=>seriesSelectedCellKeySet().has(seriesMultiCellKey(row,column))))selectSeriesColumnIndex(column);openSeriesTableContextMenu(event,{scope:'column',row:0,column});}
async function insertSeriesContextRows(side){
  const context=state.seriesTableContext;if(!context)return;
  const items=seriesFilteredItems(currentSeriesVisibleColumns()),position=Math.min(items.length,Math.max(0,context.row+(side==='after'?1:0)));
  try{
    const beforeOrder=seriesBaseItemsIgnoringColumn('').map(item=>Number(item.id));
    const data=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/children/insert`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({position,count:1})});
    await reloadSeriesWorkspace();const afterOrder=seriesBaseItemsIgnoringColumn('').map(item=>Number(item.id));
    pushSeriesHistory({type:'insert_rows',label:`在${side==='before'?'上方':'下方'}插入行`,ids:(data.items||[]).map(item=>Number(item.id)),beforeOrder,afterOrder});
    closeSeriesTableContextMenu();toast('已插入一行，可直接编辑');
  }catch(e){toast(e.message);}
}
async function insertSeriesContextColumns(side){
  const context=state.seriesTableContext;if(!context)return;
  const before=currentSeriesColumns().map(column=>({...column})),visible=currentSeriesVisibleColumns(),target=visible[context.column];
  const rawIndex=target?before.findIndex(column=>column.key===target.key):before.length,position=Math.max(0,Math.min(before.length,rawIndex+(side==='after'&&target?1:0))),stamp=Date.now().toString(36);
  const addition={key:`custom_${stamp}`,label:'新列',source:'custom',field_type:'text',semantic_type:'',currency:'CNY',width:160};
  const after=[...before.slice(0,position),addition,...before.slice(position)];
  if(await persistSeriesColumns(after,[],{...currentSeriesSettings()},{recordHistory:false})){
    pushSeriesHistory({type:'columns',label:`在${side==='before'?'左侧':'右侧'}插入列`,before,after,beforeSettings:{...currentSeriesSettings()},afterSettings:{...currentSeriesSettings()}});
    closeSeriesTableContextMenu();toast('已插入“新列”，可直接修改列名');
  }
}
async function applySeriesContextTextFormat(key){
  const context=state.seriesTableContext;if(!context)return;
  const models=context.scope==='text'
    ? seriesSelectedCellModels().filter(model=>model.row===context.row&&model.column===context.column)
    : seriesSelectedCellModels();
  const updates=models.map(model=>{
    const value=String(model.value??'');if(!value)return null;
    const start=context.scope==='text'?context.start:0,end=context.scope==='text'?context.end:value.length;
    const existing=model.item.cell_formats?.[model.columnDef.key]||{};
    return {model,before:cloneSeriesCellFormat(existing),format:{...toggleSeriesRichFormat(value,existing,start,end,key),...(existing.align?{align:existing.align}:{}),...(existing.vertical_align?{vertical_align:existing.vertical_align}:{}),...(existing.cell_background?{cell_background:existing.cell_background}:{})}};
  }).filter(Boolean);
  if(!updates.length){closeSeriesTableContextMenu();return toast('所选单元格没有可设置格式的文字');}
  try{
    await saveSeriesCellFormatBatch(updates.map(({model,before,format})=>({model,before,format})),{label:`设置${key==='highlight'?'文字高亮':key==='bold'?'加粗':key==='color'?'标红':key==='underline'?'下划线':'倾斜'}`});
    closeSeriesTableContextMenu();renderSeriesChildTable();
    const names={bold:'加粗',highlight:'文字高亮',color:'标红',underline:'下划线',italic:'倾斜'};toast(`已${names[key]||'设置格式'} ${updates.length} 个单元格；再次点击同一选项可取消`);
  }catch(e){toast(`设置格式失败：${e.message}`);}
}
async function applySeriesContextCellBackground(value='yellow'){
  const context=state.seriesTableContext;if(!context||context.scope==='text')return;
  const models=seriesSelectedCellModels();if(!models.length){closeSeriesTableContextMenu();return toast('请先选择需要高亮的单元格');}
  const allEnabled=models.every(model=>model.item.cell_formats?.[model.columnDef.key]?.cell_background===value);
  const updates=models.map(model=>{
    const existing=model.item.cell_formats?.[model.columnDef.key]||{};
    const format={...(existing.runs?.length?{runs:existing.runs}:{}),...(existing.align?{align:existing.align}:{}),...(existing.vertical_align?{vertical_align:existing.vertical_align}:{}),...(allEnabled?{}:{cell_background:value})};
    return {model,before:cloneSeriesCellFormat(existing),format};
  });
  try{
    await saveSeriesCellFormatBatch(updates,{label:`${allEnabled?'取消':'设置'}单元格高亮`});
    closeSeriesTableContextMenu();renderSeriesChildTable();
    toast(`${allEnabled?'已取消':'已设置'}单元格高亮 ${updates.length} 个单元格；再次点击可${allEnabled?'重新设置':'取消'}`);
  }catch(e){toast(`设置单元格底色失败：${e.message}`);}
}
async function applySeriesContextAlign(value){
  const context=state.seriesTableContext;if(!context||context.scope==='text')return;
  const models=seriesSelectedCellModels();if(!models.length){closeSeriesTableContextMenu();return;}
  // 对齐是幂等设置：已是该对齐的单元格保持原状，不做切换或清除。
  const updates=models.map(model=>{
    const existing=model.item.cell_formats?.[model.columnDef.key]||{};
    if(existing.align===value)return null;
    return {model,before:cloneSeriesCellFormat(existing),format:{...(existing.runs?.length?{runs:existing.runs}:{}),...(existing.vertical_align?{vertical_align:existing.vertical_align}:{}),...(existing.cell_background?{cell_background:existing.cell_background}:{}),align:value}};
  }).filter(Boolean);
  if(!updates.length){closeSeriesTableContextMenu();return toast('所选单元格已是该对齐方式，保持原状');}
  try{
    await saveSeriesCellFormatBatch(updates,{label:`设置${value==='left'?'左对齐':value==='center'?'居中':'右对齐'}`});
    closeSeriesTableContextMenu();renderSeriesChildTable();
    const names={left:'左对齐',center:'居中',right:'右对齐'};toast(`已设置${names[value]} ${updates.length} 个单元格`);
  }catch(e){toast(`设置对齐失败：${e.message}`);}
}
async function applySeriesContextVerticalAlign(value){
  const context=state.seriesTableContext;if(!context||context.scope==='text')return;
  const models=seriesSelectedCellModels();if(!models.length){closeSeriesTableContextMenu();return;}
  const updates=models.map(model=>{
    const existing=model.item.cell_formats?.[model.columnDef.key]||{};
    if(existing.vertical_align===value)return null;
    return {model,before:cloneSeriesCellFormat(existing),format:{...(existing.runs?.length?{runs:existing.runs}:{}),...(existing.align?{align:existing.align}:{}),...(existing.cell_background?{cell_background:existing.cell_background}:{}),vertical_align:value}};
  }).filter(Boolean);
  if(!updates.length){closeSeriesTableContextMenu();return toast('所选单元格已是该垂直对齐方式，保持原状');}
  try{
    await saveSeriesCellFormatBatch(updates,{label:`设置${value==='top'?'上对齐':value==='center'?'垂直居中':'下对齐'}`});
    closeSeriesTableContextMenu();renderSeriesChildTable();
    const names={top:'上对齐',center:'垂直居中',bottom:'下对齐'};toast(`已设置${names[value]} ${updates.length} 个单元格`);
  }catch(e){toast(`设置垂直对齐失败：${e.message}`);}
}
function chooseSeriesCellCause(button, childId, field) {
  const editor = button.parentElement.querySelector('[contenteditable]');
  if (!editor) return;
  window.ApexCausePicker?.choose(button, {
    value: seriesRichEditorValue(editor),
    items: caseCauseOptions,
    onChange(value) {
      if (!editor.isConnected || value === seriesRichEditorValue(editor)) return;
      editor.textContent = value;
      saveSeriesRichCell(editor, childId, field);
    }
  });
}
async function chooseSeriesCellStage(button, childId, field) {
  const editor = button.parentElement.querySelector('[contenteditable]');
  if (!editor) return;
  try {
    await ApexCaseStagePicker.open(button, {
      value: seriesRichEditorValue(editor), customValues: state.caseStages || [],
      onCustom: saveCustomCaseStage,
      onChange(value) {
        if (!editor.isConnected || value === seriesRichEditorValue(editor)) return;
        editor.textContent = value;
        saveSeriesRichCell(editor, childId, field);
      }
    });
  } catch (_) { toast('阶段目录暂不可用，请稍后重试'); }
}
async function chooseSeriesCellTribunal(button, childId, field) {
  const editor = button.parentElement.querySelector('[contenteditable]');
  if (!editor) return;
  await ApexTribunalPicker.open(button, {value:seriesRichEditorValue(editor), onChange(value) {
    if (!editor.isConnected || value === seriesRichEditorValue(editor)) return;
    editor.textContent = value;
    saveSeriesRichCell(editor, childId, field);
  }});
}
document.addEventListener('pointerdown',event=>{const menu=$('seriesTableContextMenu');if(menu?.classList.contains('show')&&!menu.contains(event.target))closeSeriesTableContextMenu();});
document.addEventListener('keydown',event=>{if(event.key==='Escape')closeSeriesTableContextMenu();});
function seriesCellHtml(item,column){
  const value=seriesCellValue(item,column.key),format=item.cell_formats?.[column.key]||{};const readonly=!seriesCellEditable(column);
  const alignStyle=format.align?`text-align:${format.align};`:'';
  if(readonly||!state.seriesTableEditMode)return `<div class="series-cell-display series-cell-copyable" style="${alignStyle}" data-copy="${esc(String(value||''))}" title="单击复制单元格内容" onclick="copySeriesCellText(this)">${value?seriesRichTextHtml(String(value),format):'—'}</div>`;
  const id=`seriesCell${Number(item.id)}${String(column.key).replace(/[^a-zA-Z0-9]/g,'')}`;
  const causePicker = column.source === 'case_types' && column.validation?.type !== 'choice'
    ? `<button class="series-choice-button btn" type="button" onclick="event.stopPropagation();chooseSeriesCellCause(this,${Number(item.id)},'${esc(column.key)}')">选择案由</button>` : '';
  const stagePicker = column.source === 'stages' && column.validation?.type !== 'choice'
    ? `<button class="series-choice-button btn" type="button" aria-label="选择${esc(column.label)}" onclick="event.stopPropagation();chooseSeriesCellStage(this,${Number(item.id)},'${esc(column.key)}')">选择阶段</button>` : '';
  const tribunalPicker = column.source === 'courts' && column.validation?.type !== 'choice' ? `<button class="series-choice-button btn" type="button" onclick="event.stopPropagation();chooseSeriesCellTribunal(this,${Number(item.id)},'${esc(column.key)}')">选择机构</button>` : '';
  return `${causePicker}${stagePicker}${tribunalPicker}${column.validation?.type==='choice'?`<button class="series-choice-button btn" type="button" aria-label="选择${esc(column.label)}候选值" onclick="event.stopPropagation();openSeriesChoicePanel(${Number(item.id)},'${esc(column.key)}')">选择候选值</button>`:''}<div class="series-cell-rich-input" id="${id}" contenteditable="true" role="textbox" aria-multiline="true" spellcheck="true" style="${alignStyle}" data-original="${esc(String(value??''))}" title="直接编辑；选中文字后右键可设置格式；从单元格拖动可多选" onclick="event.stopPropagation()" onmousedown="beginSeriesEditorSelection(event,${Number(item.id)},'${esc(column.key)}')" onfocus="selectSeriesCellFromEditor(${Number(item.id)},'${esc(column.key)}')" oninput="this.dataset.seriesDirty='1'" onblur="saveSeriesRichCell(this,${Number(item.id)},'${esc(column.key)}')" onkeydown="handleSeriesEditorKeydown(event)">${seriesRichTextHtml(String(value??''),format)}</div>`;
}
function seriesCellVerticalAlignStyle(item,column){
  const value=item.cell_formats?.[column.key]?.vertical_align;
  return value?`vertical-align:${value==='center'?'middle':value};`:'';
}
function seriesCellBackgroundClass(item,column){
  return (item.cell_formats?.[column.key]?.cell_background==='yellow'?' series-cell-background-yellow':'')+(window.StellaSeriesAdvanced?.cellClass(item,column)||'');
}
function seriesMobileChildCardHtml(item){
  // 子案标识可能是纯数字；移动端卡片标题应优先显示案件正式名称。
  const title=String(item.title||'').trim()||seriesCellValue(item,'display_name')||item.series_display_name||'未命名子案';
  const code=seriesCellValue(item,'series_code');
  const stage=seriesCellValue(item,'current_stage')||'待补充';
  const caseNo=String(seriesCellValue(item,'case_no')||'').replace(/\s*\n\s*/g,'、');
  const court=String(seriesCellValue(item,'court')||'').replace(/\s*\n\s*/g,'、');
  const subline=[caseNo,court].filter(Boolean).join(' · ')||seriesCellValue(item,'opponents')||seriesCellValue(item,'clients')||'';
  const archived=item.source_status==='archived';
  const detailLabel=`查看子案详情：${String(title)}`;
  return `<article class="mobile-record-card mobile-record-cases series-mobile-child-card${archived?' archived':''}" role="button" tabindex="0" aria-label="${esc(detailLabel)}" onclick="openSeriesChildDetail(${Number(item.id)})" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();openSeriesChildDetail(${Number(item.id)})}">
    <div class="mobile-card-content">
      <div class="mobile-card-title-row"><strong class="mobile-card-title">${esc(title)}</strong></div>
      <div class="mobile-card-meta"><span class="tag stage-tag">${esc(stage)}</span>${archived?'<span class="tag">已结案</span>':''}<span>编号 <strong>${esc(code||'待补充')}</strong></span><span>更新 <strong>${esc(compactRecordDate(item.updated_at))}</strong></span></div>
      ${subline?`<div class="mobile-card-subline">${esc(subline)}</div>`:''}
    </div>
  </article>`;
}
function seriesMobileChildListHtml(items){
  if(!items.length)return `<div class="empty series-mobile-child-empty">没有匹配的子案</div>`;
  return `<div class="mobile-record-list series-mobile-child-list">${items.map(seriesMobileChildCardHtml).join('')}</div>`;
}
function seriesStickyColumnStyle(columnIndex,columns,header=false){const freeze=currentSeriesSettings().freeze_columns;if(columnIndex<0)return `position:sticky;left:0;z-index:${header?20:5};width:62px;min-width:62px;max-width:62px;`;if(columnIndex>=freeze)return '';const base=state.seriesTableEditMode?62:0;const left=base+columns.slice(0,columnIndex).reduce((sum,column)=>sum+Number(column.width||150),0);return `position:sticky;left:${left}px;z-index:${header?15:5};`;}
function seriesFrozenRowStyle(rowIndex,columnIndex=null){const count=currentSeriesSettings().freeze_rows;if(rowIndex>=count)return '';const zIndex=columnIndex==='actions'?8:(columnIndex===-1||Number(columnIndex)<currentSeriesSettings().freeze_columns?6:4);return `position:sticky;top:${70+rowIndex*48}px;z-index:${zIndex};`;}
function seriesFilterValue(item,key){const value=seriesCellValue(item,key);return value===null||value===undefined?'':String(value);}
function seriesMatchesColumnFilter(item,key,filter){
  const value=seriesFilterValue(item,key);
  if(filter&&typeof filter==='object')return (!Array.isArray(filter.values)||filter.values.includes(value))&&(!filter.condition||!window.StellaSeriesAdvanced||window.StellaSeriesAdvanced.conditionMatches(value,filter.condition));
  const query=String(filter||'').trim().toLowerCase();
  return !query||value.toLowerCase().includes(query);
}
function seriesBaseItemsIgnoringColumn(ignoreKey=''){
  const gap = state.seriesGapFilter;
  const q=String(state.seriesChildQuery||'').trim().toLowerCase(),stage=state.seriesStageFilter||'';
  const items = (state.seriesWorkspace?.children || []).filter(item => {
    if (item.source_status === 'deleted') return false;
    if (gap && !seriesChildMatchesGap(item,gap)) return false;
    if (!gap && !state.seriesShowHiddenRows && Number(item.series_row_hidden || 0) === 1) return false;
    return (!q || childSearchText(item).includes(q)) && (!stage || (String(item.current_stage||'').trim() || '待补充') === stage);
  });
  return items.filter(item=>Object.entries(state.seriesColumnFilters||{}).every(([key,filter])=>key===ignoreKey||seriesMatchesColumnFilter(item,key,filter)));
}
function seriesChildMatchesGap(item, gap) {
  if (item.source_status !== 'active') return false;
  if (gap === 'missing_case_no') return !String(item.case_no || '').trim();
  const stage = String(item.current_stage || '').trim();
  return !stage || stage === '待补充';
}
function seriesColumnValueOptions(key){
  const counts=new Map();
  seriesBaseItemsIgnoringColumn(key).forEach(item=>{const value=seriesFilterValue(item,key);counts.set(value,(counts.get(value)||0)+1);});
  return [...counts.entries()].map(([value,count])=>({value,count})).sort((a,b)=>String(a.value).localeCompare(String(b.value),'zh-CN',{numeric:true}));
}
function ensureSeriesFilterPopover(){
  let host=$('seriesFilterPopover');
  if(host)return host;
  host=document.createElement('div');host.id='seriesFilterPopover';host.className='series-filter-popover';host.setAttribute('role','dialog');host.setAttribute('aria-modal','false');host.onclick=event=>event.stopPropagation();document.body.appendChild(host);
  return host;
}
function closeSeriesFilterPopover(){
  const host=$('seriesFilterPopover');if(host){host.classList.remove('show');host.innerHTML='';}
  state.seriesFilterDraft=null;state.seriesFilterComposing=false;
  if(seriesFilterOutsideHandler){document.removeEventListener('pointerdown',seriesFilterOutsideHandler);seriesFilterOutsideHandler=null;}
}
function openSeriesColumnFilter(event,key){
  event.preventDefault();event.stopPropagation();
  const column=currentSeriesColumns().find(item=>item.key===key);if(!column)return;
  const options=seriesColumnValueOptions(key),current=state.seriesColumnFilters?.[key];
  const currentValues=current&&typeof current==='object'&&Array.isArray(current.values)?current.values:options.map(item=>item.value);
  state.seriesFilterDraft={key,column,options,selected:new Set(currentValues),query:''};
  const host=ensureSeriesFilterPopover();
  host.innerHTML=`<div class="series-filter-head"><strong>${esc(column.label)} · 筛选</strong><button class="btn" type="button" onclick="closeSeriesFilterPopover()">关闭</button></div><div class="series-filter-sort-actions"><button class="btn ${state.seriesSortKey===key&&state.seriesSortDirection==='asc'?'primary':''}" type="button" onclick="applySeriesFilterSort('asc')">A→Z 升序</button><button class="btn ${state.seriesSortKey===key&&state.seriesSortDirection==='desc'?'primary':''}" type="button" onclick="applySeriesFilterSort('desc')">Z→A 降序</button><button class="btn" type="button" onclick="clearCurrentSeriesColumnFilter()">清除本列筛选</button></div><input class="input series-filter-search" id="seriesFilterSearch" placeholder="搜索候选内容，支持中文输入" oncompositionstart="state.seriesFilterComposing=true" oncompositionend="state.seriesFilterComposing=false;updateSeriesFilterSearch(this.value)" oninput="if(!state.seriesFilterComposing)updateSeriesFilterSearch(this.value)"><div class="series-filter-quick"><button type="button" onclick="selectSeriesFilterValues('all')">全选</button><button type="button" onclick="selectSeriesFilterValues('invert')">反选</button><button type="button" onclick="selectSeriesFilterValues('matching')">仅选匹配项</button></div><div class="series-filter-options" id="seriesFilterOptions"></div><div class="series-filter-foot"><span class="series-paste-help" id="seriesFilterCount"></span><button class="btn" type="button" onclick="closeSeriesFilterPopover()">取消</button><button class="btn primary" type="button" onclick="confirmSeriesColumnFilter()">确定</button></div>`;
  host.onkeydown=keyEvent=>{if(keyEvent.key==='Escape'){keyEvent.preventDefault();closeSeriesFilterPopover();}else if(keyEvent.key==='Enter'&&keyEvent.target?.id==='seriesFilterSearch'&&!state.seriesFilterComposing){keyEvent.preventDefault();selectSeriesFilterValues('matching');confirmSeriesColumnFilter();}};
  const rect=event.currentTarget.getBoundingClientRect(),width=Math.min(380,window.innerWidth-24),left=Math.max(12,Math.min(rect.left,window.innerWidth-width-12)),top=Math.max(12,Math.min(rect.bottom+6,window.innerHeight-Math.min(650,window.innerHeight-24)-12));
  host.style.left=`${left}px`;host.style.top=`${top}px`;host.classList.add('show');renderSeriesFilterOptions();
  const outsideHandler=outsideEvent=>{if(!host.contains(outsideEvent.target))closeSeriesFilterPopover();};seriesFilterOutsideHandler=outsideHandler;setTimeout(()=>{if(seriesFilterOutsideHandler===outsideHandler)document.addEventListener('pointerdown',outsideHandler);},0);
  $('seriesFilterSearch')?.focus();
}
function visibleSeriesFilterOptions(){const draft=state.seriesFilterDraft;if(!draft)return[];const query=String(draft.query||'').trim().toLowerCase();return draft.options.filter(item=>!query||String(item.value).toLowerCase().includes(query));}
function renderSeriesFilterOptions(){
  const draft=state.seriesFilterDraft,host=$('seriesFilterOptions');if(!draft||!host)return;
  const visible=visibleSeriesFilterOptions();
  host.innerHTML=visible.length?visible.slice(0,500).map(item=>{const index=draft.options.indexOf(item),label=item.value||'(空白)';return `<label class="series-filter-option"><input type="checkbox" ${draft.selected.has(item.value)?'checked':''} onchange="toggleSeriesFilterValue(${index},this.checked)"><span>${esc(label)}</span><small>(${item.count})</small></label>`;}).join(''):`<div class="series-filter-empty">没有匹配的候选内容</div>`;
  const count=$('seriesFilterCount');if(count)count.textContent=`已选 ${draft.selected.size}/${draft.options.length} 项${visible.length>500?' · 仅显示前500项':''}`;
}
function updateSeriesFilterSearch(value){if(!state.seriesFilterDraft)return;state.seriesFilterDraft.query=value;renderSeriesFilterOptions();}
function toggleSeriesFilterValue(index,checked){const draft=state.seriesFilterDraft,item=draft?.options?.[index];if(!item)return;if(checked)draft.selected.add(item.value);else draft.selected.delete(item.value);renderSeriesFilterOptions();}
function selectSeriesFilterValues(mode){
  const draft=state.seriesFilterDraft;if(!draft)return;const visible=visibleSeriesFilterOptions();
  if(mode==='all')visible.forEach(item=>draft.selected.add(item.value));
  else if(mode==='invert')visible.forEach(item=>draft.selected.has(item.value)?draft.selected.delete(item.value):draft.selected.add(item.value));
  else if(mode==='matching'){draft.selected.clear();visible.forEach(item=>draft.selected.add(item.value));}
  renderSeriesFilterOptions();
}
function confirmSeriesColumnFilter(){const draft=state.seriesFilterDraft;if(!draft)return;const next={...(state.seriesColumnFilters[draft.key]||{})};if(draft.selected.size===draft.options.length)delete next.values;else next.values=[...draft.selected];if(Object.keys(next).length)state.seriesColumnFilters[draft.key]=next;else delete state.seriesColumnFilters[draft.key];closeSeriesFilterPopover();renderSeriesChildTable();}
function clearCurrentSeriesColumnFilter(){const key=state.seriesFilterDraft?.key;if(!key)return;delete state.seriesColumnFilters[key];closeSeriesFilterPopover();renderSeriesChildTable();}
function applySeriesFilterSort(direction){const key=state.seriesFilterDraft?.key;if(!key)return;state.seriesSortRules=[];state.seriesSortKey=key;state.seriesSortDirection=direction;closeSeriesFilterPopover();renderSeriesChildTable();}
function toggleSeriesColumnSort(key){closeSeriesFilterPopover();state.seriesSortRules=[];if(state.seriesSortKey===key)state.seriesSortDirection=state.seriesSortDirection==='asc'?'desc':'asc';else{state.seriesSortKey=key;state.seriesSortDirection='asc';}renderSeriesChildTable();}
function clearSeriesTableFilters(){closeSeriesFilterPopover();state.seriesColumnFilters={};state.seriesSortRules=[];state.seriesSortKey='';state.seriesSortDirection='asc';state.seriesChildQuery='';state.seriesStageFilter='';renderSeriesWorkspace();}
function seriesFilteredItems(columns){let items=seriesBaseItemsIgnoringColumn('');if(window.StellaSeriesAdvanced)return window.StellaSeriesAdvanced.sortItems(items,columns);if(state.seriesSortKey){const column=columns.find(item=>item.key===state.seriesSortKey)||{};const direction=state.seriesSortDirection==='desc'?-1:1;items=[...items].sort((a,b)=>{const av=seriesCellValue(a,state.seriesSortKey),bv=seriesCellValue(b,state.seriesSortKey);if(column.semantic_type==='amount'||column.field_type==='number'){const an=seriesParseAmount(av),bn=seriesParseAmount(bv);if(!Number.isNaN(an)||!Number.isNaN(bn))return ((Number.isNaN(an)?-Infinity:an)-(Number.isNaN(bn)?-Infinity:bn))*direction;}return String(av||'').localeCompare(String(bv||''),'zh-CN',{numeric:true})*direction;});}return items;}
function seriesColumnDragStart(event,key){state.seriesDraggingColumnKey=key;event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',key);event.currentTarget.classList.add('dragging');}
function seriesColumnDragOver(event){event.preventDefault();event.dataTransfer.dropEffect='move';event.currentTarget.classList.add('drag-over');}
function seriesColumnDragLeave(event){event.currentTarget.classList.remove('drag-over');}
function seriesColumnDragEnd(event){event.currentTarget.classList.remove('dragging');document.querySelectorAll('.series-column-head.drag-over').forEach(el=>el.classList.remove('drag-over'));state.seriesDraggingColumnKey='';}
async function seriesColumnDrop(event,targetKey){event.preventDefault();const workspace=state.seriesWorkspace;if(!workspace?.id)return;event.currentTarget.classList.remove('drag-over');const sourceKey=event.dataTransfer.getData('text/plain')||state.seriesDraggingColumnKey;if(!sourceKey||sourceKey===targetKey)return;const before=currentSeriesColumns().map(column=>({...column})),columns=before.map(column=>({...column}));const from=columns.findIndex(item=>item.key===sourceKey),to=columns.findIndex(item=>item.key===targetKey);if(from<0||to<0)return;const [moved]=columns.splice(from,1);columns.splice(to,0,moved);const settings=currentSeriesSettings();const previousColumns=state.seriesWorkspace?.profile?.table_columns;state.seriesWorkspace.profile.table_columns=columns;renderSeriesChildTable();const committedHead=Array.from(document.querySelectorAll('.series-column-head')).find(head=>head.closest('th')?.dataset.seriesColumnKey===sourceKey);if(committedHead)markApexReorderCommitted(committedHead);const accepted=await persistSeriesColumns(columns,[],settings,{recordHistory:false,skipRender:true});if(state.seriesWorkspace!==workspace)return;if(accepted)pushSeriesHistory({type:'columns',label:'调整列顺序',before,after:columns,beforeSettings:settings,afterSettings:settings});else{state.seriesWorkspace.profile.table_columns=previousColumns;renderSeriesChildTable();}}
function seriesRowDragStart(event,childId){
  if(state.seriesGapFilter||state.seriesChildQuery||state.seriesSortKey||state.seriesSortRules?.length||Object.keys(state.seriesColumnFilters||{}).length||state.seriesStageFilter){event.preventDefault();return toast('请先清除搜索、筛选和排序，再拖动排列行');}
  state.seriesDraggingRowId=Number(childId);event.currentTarget.closest('tr')?.classList.add('dragging');event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',String(childId));
}
function seriesRowDragOver(event){if(!state.seriesDraggingRowId)return;event.preventDefault();event.currentTarget.classList.add('series-row-drop-target');}
function seriesRowDragLeave(event){event.currentTarget.classList.remove('series-row-drop-target');}
function seriesRowDragEnd(){state.seriesDraggingRowId=0;document.querySelectorAll('.series-row-drop-target').forEach(row=>row.classList.remove('series-row-drop-target'));document.querySelectorAll('#seriesChildTableHost tr.dragging').forEach(row=>row.classList.remove('dragging'));}
async function seriesRowDrop(event,targetId){
  event.preventDefault();seriesRowDragLeave(event);
  const sourceId=Number(event.dataTransfer.getData('text/plain')||state.seriesDraggingRowId);if(!sourceId||sourceId===Number(targetId))return seriesRowDragEnd();
  const before=seriesBaseItemsIgnoringColumn('').map(item=>Number(item.id)),next=[...before],from=next.indexOf(sourceId),to=next.indexOf(Number(targetId));if(from<0||to<0)return seriesRowDragEnd();
  const sourceRow=document.querySelector(`#seriesChildTableHost tr[data-series-child-id="${sourceId}"]`),targetRow=event.currentTarget,tbody=targetRow?.parentElement;
  const [moved]=next.splice(from,1);next.splice(to,0,moved);seriesRowDragEnd();
  if(sourceRow&&targetRow&&tbody){const beforeRects=captureApexReorderRects(tbody,':scope > tr[data-series-child-id]'),reference=from<to?targetRow.nextElementSibling:targetRow;if(reference!==sourceRow&&sourceRow.nextElementSibling!==reference){tbody.insertBefore(sourceRow,reference);animateApexReorder(tbody,beforeRects,{skip:sourceRow});markApexReorderCommitted(sourceRow);}}
  try{await applySeriesRowOrder(next,{before});toast('行顺序已保存，可撤销');}catch(e){await reloadSeriesWorkspace();toast(e.message);}
}
function startSeriesColumnResize(event,key){
  if(!state.seriesTableEditMode)return;event.preventDefault();event.stopPropagation();
  const raw=currentSeriesColumns(),column=raw.find(item=>item.key===key);if(!column)return;
  const startX=event.clientX,startWidth=document.querySelector(`th[data-series-column-key="${CSS.escape(key)}"]`)?.getBoundingClientRect().width||column.width||150;
  const handle=event.currentTarget;handle.classList.add('resizing');
  const move=moveEvent=>{const width=Math.max(80,Math.min(420,Math.round(startWidth+moveEvent.clientX-startX)));document.querySelectorAll(`[data-series-column-key="${CSS.escape(key)}"]`).forEach(cell=>{cell.style.width=`${width}px`;cell.style.minWidth=`${width}px`;cell.style.maxWidth=`${width}px`;});};
  const up=async upEvent=>{window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',up);handle.classList.remove('resizing');const width=Math.max(80,Math.min(420,Math.round(startWidth+upEvent.clientX-startX)));await persistSeriesColumns(raw.map(item=>item.key===key?{...item,width,manual_width:true}:item));};
  window.addEventListener('pointermove',move);window.addEventListener('pointerup',up,{once:true});
}
async function resetSeriesColumnWidth(event,key){event.preventDefault();event.stopPropagation();const next=currentSeriesColumns().map(item=>item.key===key?{...item,manual_width:false}:item);await persistSeriesColumns(next);toast('已恢复按内容智能调整列宽');}
let seriesMobileLayoutTimer = null;
function isSeriesMobileCardMode(){
  const host=$('seriesChildTableHost'),width=host?.getBoundingClientRect?.().width||document.documentElement.clientWidth||window.innerWidth||0;
  return width>0?width<=900:isMobileCaseCardMode();
}
function syncSeriesMobileLayout(){
  if(!state.seriesWorkspace||state.seriesWorkspaceTab!=='children'||!$('seriesChildTableHost'))return;
  const next=isSeriesMobileCardMode();
  if(state.seriesMobileCardLayout===next){
    document.querySelector('#seriesChildTableHost .series-table-wrap')?.seriesRows?.update();
    return;
  }
  state.seriesMobileCardLayout=next;
  renderSeriesChildTable();
}
function scheduleSeriesMobileLayoutSync(){
  clearTimeout(seriesMobileLayoutTimer);
  seriesMobileLayoutTimer=setTimeout(()=>requestAnimationFrame(syncSeriesMobileLayout),40);
}
function toggleSeriesCompleteBrowse(button){
  const id=state.seriesWorkspace?.id;
  if(!id||state.seriesTableEditMode)return;
  state.seriesCompleteBrowseId=state.seriesCompleteBrowseId===id?null:id;
  renderSeriesChildTable();
  if(button&&!button.isConnected)$('seriesCompleteBrowse')?.focus({preventScroll:true});
}
function mountSeriesBrowseRows(wrap, rowIds, frozenCount, renderRows) {
  const top=wrap.querySelector('[data-series-spacer="top"]');
  const bottom=wrap.querySelector('[data-series-spacer="bottom"]');
  const rowCount=rowIds.length;
  const viewportBuffer=480;
  const ids=new Map(rowIds.map((id,index)=>[String(id),index]));
  const heights=new Float64Array(rowCount).fill(64);
  const offsets=new Float64Array(rowCount+1);
  const buildOffsets=(start=0)=>{
    for(let row=start;row<rowCount;row++)offsets[row+1]=offsets[row]+heights[row];
  };
  const measureRows=(rows)=>{
    let changed=rowCount;
    for(const row of rows){
      const index=Number(row.dataset.seriesRowIndex);
      const height=row.getBoundingClientRect().height;
      if(height>0&&Math.abs(heights[index]-height)>.1){
        heights[index]=height;
        changed=Math.min(changed,index);
      }
    }
    if(changed<rowCount)buildOffsets(changed);
  };
  buildOffsets();
  measureRows(wrap.querySelectorAll('tr[data-series-row-index]'));
  const rowAt=offset=>{
    let start=frozenCount,end=rowCount-1;
    while(start<end){
      const mid=Math.floor((start+end)/2);
      if(offsets[mid+1]<=offset)start=mid+1;
      else end=mid;
    }
    return start;
  };
  const spacer=(row,height)=>{
    row.hidden=height<=0;
    row.cells[0].style.height=`${Math.max(height,0)}px`;
  };
  let start=frozenCount,end=frozenCount,frame=null,scrollTop=NaN;
  const render=(requestedTop=wrap.scrollTop)=>{
    const origin=offsets[frozenCount];
    const visible=Math.max(0,requestedTop)+origin;
    const first=rowAt(Math.max(origin,visible-viewportBuffer));
    const last=rowAt(visible+wrap.clientHeight+viewportBuffer)+1;
    if(first===start&&last===end&&requestedTop===wrap.scrollTop){
      scrollTop=wrap.scrollTop;
      return;
    }
    const anchor=rowAt(visible);
    const previousAnchor=offsets[anchor];
    start=first;end=last;
    let row=top.nextElementSibling;
    while(row!==bottom){
      const next=row.nextElementSibling;
      const index=Number(row.dataset.seriesRowIndex);
      if(index<start||index>=end){
        if(row.contains(document.activeElement))wrap.focus({preventScroll:true});
        row.remove();
      }
      row=next;
    }
    if(top.nextElementSibling===bottom)bottom.insertAdjacentHTML('beforebegin',renderRows(start,end));
    else{
      const firstMounted=Number(top.nextElementSibling.dataset.seriesRowIndex);
      const lastMounted=Number(bottom.previousElementSibling.dataset.seriesRowIndex)+1;
      if(start<firstMounted)top.insertAdjacentHTML('afterend',renderRows(start,firstMounted));
      if(lastMounted<end)bottom.insertAdjacentHTML('beforebegin',renderRows(lastMounted,end));
    }
    const mounted=[];
    for(let row=top.nextElementSibling;row!==bottom;row=row.nextElementSibling)mounted.push(row);
    measureRows(mounted);
    spacer(top,offsets[start]-offsets[frozenCount]);
    spacer(bottom,offsets[rowCount]-offsets[end]);
    // Compensate for newly measured multiline rows above the visible anchor.
    wrap.scrollTop=requestedTop+offsets[anchor]-previousAnchor;
    scrollTop=wrap.scrollTop;
    if(state.seriesCellSelection||state.seriesCellMultiSelection?.size||state.seriesTableClipboard){
      applySeriesCellSelectionStyles();
    }
  };
  wrap.addEventListener('scroll',()=>{
    if(frame!==null||scrollTop===wrap.scrollTop)return;
    frame=requestAnimationFrame(()=>{
      frame=null;
      if(wrap.isConnected)render();
    });
  },{passive:true});
  // When Tab reaches the edge of the mounted rows, load the next row in order.
  wrap.addEventListener('keydown',event=>{
    if(event.key!=='Tab')return;
    const row=event.target.closest('tr[data-series-row-index]');
    if(!row)return;
    const buttons=[...row.querySelectorAll('.series-actions-cell button:not(:disabled)')];
    const index=Number(row.dataset.seriesRowIndex);
    let next;
    if(event.shiftKey&&event.target===buttons[0]&&index===start&&start>frozenCount)next=index-1;
    else if(!event.shiftKey&&event.target===buttons.at(-1)&&index+1===end&&end<rowCount)next=index+1;
    if(next===undefined)return;
    render(offsets[next]-offsets[frozenCount]);
    const actions=wrap.querySelectorAll(`tr[data-series-row-index="${next}"] .series-actions-cell button:not(:disabled)`);
    if(!actions.length)return;
    event.preventDefault();
    (event.shiftKey?actions[actions.length-1]:actions[0]).focus();
  });
  wrap.seriesRows={
    update:()=>render(),
    reveal(position){
      const index=ids.get(position.rowId);
      render(index>=frozenCount?Math.max(0,offsets[index]-offsets[frozenCount]-(position.offset||0)):wrap.scrollTop);
    }
  };
  render();
}
function renderSeriesChildTable() {
  if(seriesPendingCellSaves.size){
    if(!renderSeriesChildTable._waiting){
      const workspace=state.seriesWorkspace;
      renderSeriesChildTable._waiting=true;
      Promise.all([...seriesPendingCellSaves]).then(results=>{delete renderSeriesChildTable._waiting;if(!results.includes(false)&&state.seriesWorkspace===workspace)renderSeriesChildTable();},()=>{delete renderSeriesChildTable._waiting;});
    }
    return;
  }
  const host = $('seriesChildTableHost'); if (!host) return;
  if (host.querySelector('.series-cell-rich-input[data-series-dirty]')) return toast('请先保存单元格，或按 Esc 放弃修改');
  const position=captureSeriesTablePosition();
  const sourceColumns=currentSeriesVisibleColumns();
  const items = seriesFilteredItems(sourceColumns);
  const count=$('seriesBrowseCount');
  if(count) count.textContent=`显示 ${items.length} 个子案 · ${sourceColumns.length} 列`;
  const rowIds=items.map(item=>Number(item.id));
  if (state.seriesSelectedChildIds.size) {
    const visible=new Set(rowIds);
    for (const id of state.seriesSelectedChildIds) if (!visible.has(id)) state.seriesSelectedChildIds.delete(id);
  }
  const signature=JSON.stringify([rowIds,sourceColumns.map(column=>column.key)]);
  if(state.seriesGridSignature&&state.seriesGridSignature!==signature){state.seriesCellSelection=null;state.seriesCellMultiSelection.clear();state.seriesAxisAnchor=null;}
  state.seriesGridSignature=signature;
  const mobileCards=isSeriesMobileCardMode();
  state.seriesMobileCardLayout=mobileCards;
  if(mobileCards&&!state.seriesTableEditMode){
    host.classList.remove('series-browse-table');
    host.innerHTML=seriesMobileChildListHtml(items);
    updateSeriesSelectionSummary();
    return;
  }
  const widthSourceItems=(state.seriesWorkspace?.children||[]).filter(item=>item.source_status!=='deleted');
  const columns=seriesColumnsWithSmartWidths(sourceColumns,widthSourceItems);
  const browseLarge = !state.seriesTableEditMode && items.length>=240;
  const windowed = browseLarge && state.seriesCompleteBrowseId!==state.seriesWorkspace?.id;
  const frozenRows = windowed?Math.min(currentSeriesSettings().freeze_rows,items.length-1):0;
  host.classList.toggle('series-browse-table',browseLarge);
  const actionWidth=state.seriesTableEditMode?202:124;
  const frozenEdge=currentSeriesSettings().freeze_columns-1;
  const folderIcon=caseDetailIcon('folder'), ledgerIcon=caseDetailIcon('ledger'), trashIcon=seriesIcon('trash');
  const renderRows = (start,end) => items.slice(start,end).map((item,index) => {
    const rowIndex=start+index;
    return `<tr class="${Number(item.series_row_hidden||0)===1?'series-row-hidden':''}" data-series-row-index="${rowIndex}" data-series-child-id="${Number(item.id)}" ${windowed?`aria-rowindex="${rowIndex+2}"`:''} ${state.seriesTableEditMode?`ondragover="seriesRowDragOver(event)" ondragleave="seriesRowDragLeave(event)" ondrop="seriesRowDrop(event,${Number(item.id)})"`:''}>
    <td class="series-select-cell ${state.seriesTableEditMode?'':'view-hidden'}" style="${seriesStickyColumnStyle(-1,columns)}${seriesFrozenRowStyle(rowIndex,-1)}" onclick="event.stopPropagation()" oncontextmenu="openSeriesRowContextMenu(event,${rowIndex})" ondblclick="openSeriesRowContextMenu(event,${rowIndex})"><button class="series-row-drag" type="button" draggable="true" title="拖动选择多行；按住 Option 拖动可排列行" aria-label="选择行" onmousedown="startSeriesAxisDrag(event,'row',${rowIndex})" onclick="event.stopPropagation();if(event.detail===0)selectSeriesAxis(event,'row',${rowIndex})" ondragstart="seriesRowDragStart(event,${Number(item.id)})" ondragend="seriesRowDragEnd()">⋮⋮</button><input type="checkbox" aria-label="选择第 ${rowIndex+1} 行" ${state.seriesSelectedChildIds.has(Number(item.id))?'checked':''} onchange="toggleSeriesChildSelection(${Number(item.id)},this.checked)"></td>
    ${columns.map((column,columnIndex)=>`<td class="${state.seriesTableEditMode&&seriesCellEditable(column)?'series-cell-editing':''}${seriesCellBackgroundClass(item,column)}${columnIndex===frozenEdge?' series-frozen-edge':''}" data-series-column-key="${esc(column.key)}" data-series-mobile-label="${esc(column.label)}" data-series-row-index="${rowIndex}" data-series-column-index="${columnIndex}" data-series-child-id="${Number(item.id)}" style="width:${Number(column.width||150)}px;min-width:${Number(column.width||150)}px;max-width:${Number(column.width||150)}px;${window.StellaSeriesAdvanced?.rowHeightStyle(item)||''}${seriesCellVerticalAlignStyle(item,column)}${seriesStickyColumnStyle(columnIndex,columns)}${seriesFrozenRowStyle(rowIndex,columnIndex)}" onmousedown="startSeriesCellSelection(event,${rowIndex},${columnIndex})" onmouseenter="extendSeriesCellSelection(${rowIndex},${columnIndex})" oncontextmenu="openSeriesCellContextMenu(event,${rowIndex},${columnIndex})" ondblclick="openSeriesCellContextMenu(event,${rowIndex},${columnIndex})">${seriesCellHtml(item,column)}</td>`).join('')}
    <td class="series-actions-cell" style="${seriesFrozenRowStyle(rowIndex,'actions')}" onclick="event.stopPropagation()"><div class="series-row-actions">${Number(item.series_row_hidden||0)===1?'<span class="series-row-hidden-label">已隐藏</span>':''}<button class="btn" type="button" aria-label="文件夹" title="文件夹" onclick="openSeriesChildFolder(${Number(item.id)})">${folderIcon}</button><button class="btn" type="button" onclick="openSeriesChildDetail(${Number(item.id)})">详情</button><button class="btn" type="button" aria-label="台账" title="台账" onclick="openSeriesChildLedger(${Number(item.id)})">${ledgerIcon}</button>${!isOfflineReadonly()&&state.seriesTableEditMode?`<button class="btn" type="button" onclick="setSeriesChildStatus(${Number(item.id)},'${item.source_status==='archived'?'restore':'archive'}')">${item.source_status==='archived'?'恢复在办':'结案'}</button><button class="btn danger" type="button" aria-label="删除行" title="删除行" onclick="deleteSeriesInlineRow(${Number(item.id)})">${trashIcon}</button>`:''}</div></td></tr>`;
  }).join('');
  const spacer=side=>`<tr aria-hidden="true" data-series-spacer="${side}" hidden><td colspan="${columns.length+1}"></td></tr>`;
  const rows=windowed?`${renderRows(0,frozenRows)}${spacer('top')}${spacer('bottom')}`:renderRows(0,items.length);
  const filterIcon=seriesIcon('filter');
  const heads=columns.map((column,columnIndex)=>`<th data-series-column-index="${columnIndex}" data-series-column-key="${esc(column.key)}" class="${state.seriesTableEditMode?'series-cell-editing':''}" style="width:${Number(column.width||150)}px;min-width:${Number(column.width||150)}px;max-width:${Number(column.width||150)}px;${seriesStickyColumnStyle(columnIndex,columns,true)}" oncontextmenu="openSeriesColumnContextMenu(event,${columnIndex})" ondblclick="openSeriesColumnContextMenu(event,${columnIndex})"><div class="series-column-head" draggable="${state.seriesTableEditMode&&!isOfflineReadonly()?'true':'false'}" ${state.seriesTableEditMode?`ondragstart="seriesColumnDragStart(event,'${esc(column.key)}')" ondragover="seriesColumnDragOver(event)" ondragleave="seriesColumnDragLeave(event)" ondragend="seriesColumnDragEnd(event)" ondrop="seriesColumnDrop(event,'${esc(column.key)}')"`:''}>${state.seriesTableEditMode?`<span class="series-column-drag-handle" onmousedown="startSeriesAxisDrag(event,'column',${columnIndex})" onclick="event.stopPropagation()" title="拖动选择多列；按住 Option 拖动可排列列">⋮⋮</span><input class="series-column-title-input" value="${esc(column.label)}" aria-label="编辑列标题${esc(column.label)}" title="直接编辑列标题" onmousedown="event.stopPropagation()" onclick="event.stopPropagation()" onkeydown="if(event.key==='Enter'){event.preventDefault();this.blur();}" onblur="saveSeriesColumnLabel('${esc(column.key)}',this.value)">`:`<span class="series-column-title" title="${esc(column.label)}">${esc(column.label)}</span>`}<button class="series-sort-btn ${state.seriesSortKey===column.key?'active':''}" type="button" aria-label="排序${esc(column.label)}" title="按本列排序" onclick="event.stopPropagation();toggleSeriesColumnSort('${esc(column.key)}')">${window.StellaSeriesAdvanced?.sortSymbol(column.key)||(state.seriesSortKey===column.key?(state.seriesSortDirection==='asc'?'↑':'↓'):'↕')}</button><button class="series-filter-btn ${state.seriesColumnFilters[column.key]?'active':''}" type="button" aria-label="筛选${esc(column.label)}" title="筛选本列" onclick="openSeriesColumnFilter(event,'${esc(column.key)}')">${filterIcon}</button>${state.seriesTableEditMode?`<button class="series-column-remove" title="删除此列" onclick="event.stopPropagation();removeSeriesColumn('${esc(column.key)}')" aria-label="删除此列"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>`:''}</div>${state.seriesTableEditMode?`<span class="series-column-resizer" title="拖动调整列宽；双击恢复智能列宽" onpointerdown="startSeriesColumnResize(event,'${esc(column.key)}')" ondblclick="resetSeriesColumnWidth(event,'${esc(column.key)}')"></span>`:''}</th>`).join('');
  const browseControls=browseLarge?`<div class="series-browse-controls"><span>${items.length} 个子案</span><button class="btn" id="seriesCompleteBrowse" type="button" onclick="toggleSeriesCompleteBrowse(this)">${windowed?'显示完整主表':'返回快速浏览'}</button></div>`:'';
  host.innerHTML = `${browseControls}<div class="series-table-wrap" data-series-edit-mode="${state.seriesTableEditMode?'true':'false'}" ${windowed?'data-series-windowed':''} tabindex="0" aria-label="系列案件主表" oncopy="handleSeriesTableCopy(event)" oncut="handleSeriesTableCut(event)" onpaste="handleSeriesTablePaste(event)" onscroll="scheduleSeriesViewStateSync()"><table class="series-table" ${windowed?`aria-rowcount="${items.length+1}"`:''} style="min-width:${Math.max(900,columns.reduce((sum,c)=>sum+Number(c.width||150),0)+actionWidth+(state.seriesTableEditMode?62:0))}px"><thead><tr ${windowed?'aria-rowindex="1"':''}><th class="series-select-cell ${state.seriesTableEditMode?'':'view-hidden'}" style="${seriesStickyColumnStyle(-1,columns,true)}"><input aria-label="选择所有子案" data-row-count="${items.length}" type="checkbox" onchange="toggleAllSeriesChildren(this.checked)"></th>${heads}<th class="series-actions-cell" style="width:${actionWidth}px;min-width:${actionWidth}px;max-width:${actionWidth}px">操作</th></tr></thead><tbody>${rows||`<tr><td colspan="${columns.length+2}"><div class="empty">没有匹配的子案${state.seriesTableEditMode?'，点击“插入行”即可直接录入':''}</div></td></tr>`}</tbody></table></div>`;
  if(windowed)mountSeriesBrowseRows(host.querySelector('.series-table-wrap'),items.map(item=>item.id),frozenRows,renderRows);
  syncSeriesTableStickyOffset();
  activateSeriesLookups(host);
  prepareSeriesCellLayout(host);
  restoreSeriesTablePosition(position);
  requestAnimationFrame(()=>{prepareSeriesCellLayout(host);syncSeriesTableStickyOffset();restoreSeriesTablePosition(position);});
  requestAnimationFrame(applySeriesCellSelectionStyles);
  updateSeriesSelectionSummary();
}
async function saveSeriesInlineCell(input,childId,field){
  const workspace = state.seriesWorkspace;
  const original = input.defaultValue, next = input.value;
  if (!workspace?.id || String(original) === String(next)) return;
  input.classList.add('saving');
  let saved = false;
  try {
    const updated = await api(`/api/case-manager/series/${workspace.id}/children/${childId}/cell`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({field,value:next})});
    saved = true;
    if (state.seriesWorkspace !== workspace) return;
    const index = (workspace.children || []).findIndex(x=>Number(x.id)===Number(childId));
    if (index >= 0) workspace.children[index] = {...workspace.children[index],...updated};
    input.defaultValue = next;
    input.classList.add('saved');
    pushSeriesHistory({type:'cells',label:'编辑单元格',before:[{childId:Number(childId),field,value:original}],after:[{childId:Number(childId),field,value:next}]});
    const column = currentSeriesColumns().find(item=>item.key===field);
    if (column?.semantic_type === 'amount') await reloadSeriesWorkspace();
    else setTimeout(()=>input.classList.remove('saved'),700);
  } catch(e) {
    if (state.seriesWorkspace === workspace) { input.value = original; toast(e.message); }
  } finally {
    input.classList.remove('saving');
    if (saved) scheduleCaseOfflineSnapshot(true,3000);
  }
}
async function addSeriesInlineRow(){
  if (!requireOnlineAction()) return;
  const workspace = state.seriesWorkspace;
  if (!workspace?.id) return;
  const count = (workspace.children || []).length + 1;
  let saved = false;
  try {
    const item = await api(`/api/case-manager/series/${workspace.id}/children`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({display_name:`新子案 ${count}`})});
    saved = true;
    if (state.seriesWorkspace !== workspace) return;
    workspace.children.push(applySeriesDetailMappings(item, workspace));
    workspace.stats.total = Number(workspace.stats.total || 0) + 1;
    workspace.stats.active = Number(workspace.stats.active || 0) + 1;
    renderSeriesWorkspace();
    setTimeout(()=>{if(state.seriesWorkspace===workspace)document.querySelector(`#seriesChildTableHost .series-cell-rich-input[id^="seriesCell${item.id}"]`)?.focus();},0);
    toast('已新增一行，可直接在表格中填写');
  } catch(e) { if (state.seriesWorkspace === workspace) toast(e.message); }
  finally { if (saved) scheduleCaseOfflineSnapshot(true,3000); }
}
async function setSeriesChildStatus(childId,operation,skipConfirm=false){const archive=operation==='archive';if(!skipConfirm){openCaseActionDialog(archive?'series_child_archive':'series_child_restore',[Number(childId)],archive?'确认将这个子案单独结案？':'确认恢复这个子案为在办状态？');return;}try{await api(`/api/case-manager/series/${state.seriesWorkspace.id}/children/bulk`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({child_ids:[Number(childId)],operation,payload:{}})});await reloadSeriesWorkspace();toast(archive?'该子案已单独结案':'该子案已恢复在办');if(archive&&Number(state.seriesWorkspace?.stats?.active||0)===0)await archiveSeries();}catch(e){toast(e.message);}}
function openSeriesDeleteDialog(ids){
  if(!requireOnlineAction())return;
  const normalized=[...new Set((ids||[]).map(Number).filter(Boolean))];
  if(!normalized.length)return toast('请先勾选需要删除的行');
  state.seriesPendingDeleteIds=normalized;
  $('seriesDeleteDialogTitle').textContent=normalized.length===1?'删除这一行？':`删除所选的 ${normalized.length} 行？`;
  $('seriesDeleteDialogDescription').textContent=`对应的 ${normalized.length} 个子案将移入垃圾站，可在垃圾站中恢复。`;
  const button=$('confirmSeriesDeleteRowsButton');button.disabled=false;button.textContent='确认删除';
  $('seriesDeleteDialogMask').classList.add('show');
  setTimeout(()=>button.focus(),0);
}
function closeSeriesDeleteDialog(){
  $('seriesDeleteDialogMask')?.classList.remove('show');
  state.seriesPendingDeleteIds=[];
}
function deleteSeriesInlineRow(childId){openSeriesDeleteDialog([childId]);}
function deleteSelectedSeriesRows(){openSeriesDeleteDialog([...state.seriesSelectedChildIds]);}
async function confirmDeleteSeriesRows(){
  const ids=[...(state.seriesPendingDeleteIds||[])];
  if(!ids.length)return closeSeriesDeleteDialog();
  const button=$('confirmSeriesDeleteRowsButton');button.disabled=true;button.textContent='删除中…';
  try{
    await flushSeriesTableEditors();
    const result=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/table/delete`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({axis:'row',ids})});
    pushSeriesHistory({type:'paste_transaction',label:`删除 ${ids.length} 行`,token:result.undo_token});
    closeSeriesDeleteDialog();
    state.seriesSelectedChildIds.clear();
    await reloadSeriesWorkspace();
    await refreshAll();
    toast(`已将 ${ids.length} 行移入垃圾站，可撤销`);
  }catch(e){
    button.disabled=false;button.textContent='确认删除';
    toast(e.message);
  }
}
async function persistSeriesColumns(columns,deletedKeys=[],settings=currentSeriesSettings(),options={}){
  const workspace = state.seriesWorkspace;
  if (!workspace?.id) return false;
  let saved = false;
  try {
    const data = await api(`/api/case-manager/series/${workspace.id}/columns`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({columns,deleted_keys:deletedKeys,settings})});
    saved = true;
    if (state.seriesWorkspace !== workspace) return false;
    workspace.profile.table_columns = data.items;
    workspace.profile.table_settings = data.settings || settings;
    if (!options.skipRender) renderSeriesWorkspace();
    return true;
  } catch(e) { if (state.seriesWorkspace === workspace) toast(e.message); return false; }
  finally { if (saved) scheduleCaseOfflineSnapshot(true,3000); }
}
async function saveSeriesColumnLabel(key,value){const column=currentSeriesColumns().find(item=>item.key===key);const label=String(value||'').trim();if(!column)return;if(!label){toast('列标题不能为空');renderSeriesWorkspace();return;}if(label===column.label)return;const next=currentSeriesColumns().map(item=>item.key===key?{...item,label}:item);if(await persistSeriesColumns(next))toast(`已更新列标题：${label}`);}
async function removeSeriesColumn(key){
  const column=currentSeriesColumns().find(column=>column.key===key);if(!column)return;
  state.seriesPendingDeleteColumnKeys=[key];
  showSeriesSide('删除主表列',column.label,`<p>${key.startsWith('custom_')?'该列内容会一并删除，可通过撤销恢复。':'案件原始数据会保留，只从主表移除此列。'}</p><p>主表至少保留一列显示。</p>`,'<button class="btn" onclick="closeSeriesSide()">取消</button><button class="btn danger" onclick="confirmDeleteSeriesColumns()">确认删除列</button>');
}
async function confirmDeleteSeriesColumns(){
  const keys=state.seriesPendingDeleteColumnKeys||[];if(!keys.length)return;
  try{
    await flushSeriesTableEditors();
    const result=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/table/delete`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({axis:'column',keys})});
    await reloadSeriesWorkspace();pushSeriesHistory({type:'paste_transaction',label:'删除主表列',token:result.undo_token});closeSeriesSide();toast('已删除列，可撤销恢复内容与格式');
  }catch(e){toast(e.message);}
}

function openSeriesColumnManager(){const columns=currentSeriesColumns(),visibleColumns=currentSeriesVisibleColumns(),settings=currentSeriesSettings();const rows=columns.map((column,index)=>`<div class="series-column-item ${column.hidden===true?'is-hidden':''}"><span>${index+1}</span><strong>${esc(column.label)}${column.hidden===true?' <span class="tag">已隐藏</span>':''}</strong><span class="tag">${esc(seriesColumnKindLabel(column))}</span><button class="btn series-column-visibility ${column.hidden===true?'primary':''}" type="button" aria-pressed="${column.hidden===true?'false':'true'}" onclick="toggleSeriesColumnVisibility('${esc(column.key)}')">${column.hidden===true?'显示':'隐藏'}</button>${column.source==='derived'?'<span></span>':`<button class="btn" onclick="toggleSeriesAmountColumn('${esc(column.key)}')">${column.semantic_type==='amount'?'取消金额汇总':'设为金额列'}</button>`}<button class="btn danger" onclick="removeSeriesColumn('${esc(column.key)}')">删除</button></div>`).join('');const freezeOptions=[`<option value="0" ${settings.freeze_columns===0?'selected':''}>不冻结数据列</option>`,...visibleColumns.map((column,index)=>`<option value="${index+1}" ${settings.freeze_columns===index+1?'selected':''}>冻结至：${esc(column.label)}</option>`)].join('');showSeriesSide('管理主表列',`选择列的显示状态；已显示 ${visibleColumns.length} 列，共 ${columns.length} 列。隐藏不会删除任何数据。`,`<div style="display:flex;justify-content:flex-end;margin-bottom:10px"><button class="btn" type="button" onclick="showAllSeriesColumns()" ${visibleColumns.length===columns.length?'disabled':''}>全部显示</button></div><div class="series-column-list">${rows||'<div class="empty">暂无列</div>'}</div><section class="series-detail-block"><h3>冻结行列</h3><div class="series-freeze-controls"><div><label>冻结到某一列</label><select class="input" id="seriesFreezeColumns">${freezeOptions}</select></div><div><label>冻结前几行子案</label><input class="input" id="seriesFreezeRows" type="number" min="0" max="20" value="${Number(settings.freeze_rows||0)}"></div></div><p class="series-paste-help">表头始终冻结；冻结列只计算当前显示的列，冻结行从第一条子案向下计算。</p></section><section class="series-detail-block"><h3>新增列</h3><div class="series-form-grid"><div class="full"><label>列名称</label><input class="input" id="seriesNewColumnLabel" placeholder="例如：房号、合同金额、经办律师"></div><div><label>关联案件字段</label><select class="input" id="seriesNewColumnBinding" onchange="syncSeriesNewColumnSource()"><option value="custom">自定义字段</option><option value="series_code">子案编号</option><option value="display_name">子案名称</option><option value="clients">委托人</option><option value="opponents">对方当事人</option><option value="case_type">案由</option><option value="case_no">案号</option><option value="court">法院/仲裁委</option><option value="current_stage">阶段</option><option value="other_differences">案件差异</option><option value="case_focus">侧重点</option><option value="memo">备忘</option></select></div><div><label>列类型</label><select class="input" id="seriesNewColumnType"><option value="text">普通文本</option><option value="amount">金额（纳入顶部汇总）</option></select></div><div><label>候选数据来源</label><select class="input" id="seriesNewColumnSource"><option value="custom">普通文本</option><option value="parties">全部当事人库</option><option value="clients">委托人库</option><option value="opponents">对方当事人库</option><option value="case_types">案由库</option><option value="stages">阶段库</option><option value="courts">法院/仲裁委库</option><option value="party_roles">诉讼地位库</option><option value="number_types">案号性质库</option></select></div><div><label>默认币种</label><select class="input" id="seriesNewColumnCurrency"><option value="CNY">人民币 CNY</option><option value="USD">美元 USD</option><option value="HKD">港币 HKD</option><option value="EUR">欧元 EUR</option></select></div></div></section>`,`<button class="btn" onclick="closeSeriesSide()">关闭</button><button class="btn" onclick="saveSeriesFreezeSettings()">保存冻结设置</button><button class="btn primary" onclick="addSeriesColumnFromPanel()">新增列</button>`);}
async function toggleSeriesColumnVisibility(key){const columns=currentSeriesColumns(),column=columns.find(item=>item.key===key);if(!column)return;const visibleCount=columns.filter(item=>item.hidden!==true).length;if(column.hidden!==true&&visibleCount<=1)return toast('主表至少保留一列显示');delete state.seriesColumnFilters[key];state.seriesSortRules=(state.seriesSortRules||[]).filter(rule=>rule.key!==key);if(state.seriesSortKey===key){state.seriesSortKey='';state.seriesSortDirection='asc';}const next=columns.map(item=>item.key===key?{...item,hidden:item.hidden!==true}:item);if(await persistSeriesColumns(next)){openSeriesColumnManager();toast(column.hidden===true?`已显示“${column.label}”列`:`已隐藏“${column.label}”列，数据仍完整保留`);}}
async function showAllSeriesColumns(){const columns=currentSeriesColumns();if(columns.every(column=>column.hidden!==true))return;const next=columns.map(column=>({...column,hidden:false}));if(await persistSeriesColumns(next)){openSeriesColumnManager();toast('已显示全部列');}}
function syncSeriesNewColumnSource(){const binding=$('seriesNewColumnBinding').value;const map={clients:'clients',opponents:'opponents',case_type:'case_types',current_stage:'stages',court:'courts'};if(map[binding])$('seriesNewColumnSource').value=map[binding];}
async function toggleSeriesAmountColumn(key){const lookupSources=['clients','opponents','parties','case_types','stages','courts','party_roles','number_types'];const next=currentSeriesColumns().map(column=>column.key===key?{...column,semantic_type:column.semantic_type==='amount'?'':'amount',field_type:column.semantic_type==='amount'?(lookupSources.includes(column.source)?'lookup':'text'):'amount',currency:column.currency||'CNY'}:column);if(await persistSeriesColumns(next)){openSeriesColumnManager();toast(next.find(item=>item.key===key)?.semantic_type==='amount'?'已纳入顶部金额汇总':'已取消金额汇总');}}
async function saveSeriesFreezeSettings(){const settings={freeze_columns:Number($('seriesFreezeColumns')?.value||0),freeze_rows:Number($('seriesFreezeRows')?.value||0)};if(await persistSeriesColumns(currentSeriesColumns(),[],settings)){closeSeriesSide();toast('冻结设置已保存');}}
async function addSeriesColumnFromPanel(){const label=$('seriesNewColumnLabel').value.trim();const binding=$('seriesNewColumnBinding').value;const source=$('seriesNewColumnSource').value;const semantic=$('seriesNewColumnType').value==='amount'?'amount':'';const currency=$('seriesNewColumnCurrency').value||'CNY';if(!label)return toast('请填写列名称');if(binding!=='custom'&&currentSeriesColumns().some(x=>x.key===binding))return toast('该案件字段已经显示在主表中');const key=binding==='custom'?`custom_${Date.now().toString(36)}`:binding;const fieldType=semantic==='amount'?'amount':(source==='custom'?'text':'lookup');const linkedSource={clients:'clients',opponents:'opponents',case_type:'case_types',current_stage:'stages',court:'courts'}[binding]||'builtin';const next=[...currentSeriesColumns(),{key,label,source:binding==='custom'?source:linkedSource,field_type:binding==='custom'?fieldType:(semantic==='amount'?'amount':(linkedSource==='builtin'?'text':'lookup')),semantic_type:semantic,currency,width:160}];if(await persistSeriesColumns(next)){closeSeriesSide();toast('新列已添加，可直接填写');}}
function toggleSeriesHiddenRowsView(){if(!state.seriesTableEditMode)return;state.seriesShowHiddenRows=!state.seriesShowHiddenRows;state.seriesSelectedChildIds.clear();renderSeriesChildTable();}
async function setSelectedSeriesRowsHidden(hidden){if(!requireOnlineAction())return;const ids=[...state.seriesSelectedChildIds].map(Number).filter(Boolean);if(!ids.length)return toast(hidden?'请先勾选需要隐藏的行':'请先勾选需要恢复显示的行');try{await api(`/api/case-manager/series/${state.seriesWorkspace.id}/children/bulk`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({child_ids:ids,operation:hidden?'hide':'unhide',payload:{}})});state.seriesSelectedChildIds.clear();await reloadSeriesWorkspace();await refreshAll();toast(hidden?`已隐藏 ${ids.length} 行，数据仍保留`:`已恢复显示 ${ids.length} 行`);}catch(e){toast(e.message);}}
function toggleSeriesChildSelection(id,checked){ if(checked)state.seriesSelectedChildIds.add(id);else state.seriesSelectedChildIds.delete(id); updateSeriesSelectionSummary(); }
function toggleAllSeriesChildren(checked){
  state.seriesSelectedChildIds.clear();
  for (const box of document.querySelectorAll('#seriesChildTableHost tbody .series-select-cell input')) {
    box.checked=checked;
    if (checked) state.seriesSelectedChildIds.add(Number(box.closest('tr').dataset.seriesChildId));
  }
  updateSeriesSelectionSummary();
}
function updateSeriesSelectionSummary(){
  const size = state.seriesSelectedChildIds.size;
  const all = document.querySelector('#seriesChildTableHost thead .series-select-cell input');
  if (all) {
    const count = Number(all.dataset.rowCount);
    all.checked = size>0 && size===count;
    all.indeterminate = size>0 && size<count;
    all.disabled = !count;
  }
  const summary = $('seriesSelectionSummary');
  if (summary) summary.textContent = size ? `已选择 ${size} 个子案` : '编辑模式';
  const deleteButton = $('seriesDeleteSelectedRows');
  if (deleteButton) deleteButton.disabled = !size;
  const hiddenButton = $('seriesHideSelectedRows');
  if (hiddenButton) hiddenButton.disabled = !size;
  const batchButton = $('seriesSelectionBatch');
  if (batchButton) batchButton.hidden = !size;
}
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
const SERIES_BATCH_OPERATIONS = {
  set_fields:'修改业务字段', add_milestone:'增加关键节点', add_todo:'创建待办',
  add_hearing:'创建开庭', archive:'结案归档', restore:'恢复在办', delete:'移入垃圾站',
};
const SERIES_BATCH_FIELDS = {
  current_stage:'当前阶段', case_focus:'案件侧重点', other_differences:'其他差异', memo:'备忘',
  court_contact:'裁判机关联系方式', party_contact:'当事人联系方式', facts_difference:'案情差异', contract_difference:'合同差异',
  parties_append:'追加当事人', parties_replace:'替换当事人', parties_remove:'移除当事人',
  case_numbers_append:'追加案号', case_numbers_replace:'替换案号', case_numbers_remove:'移除案号',
  claims_append:'追加请求项', claims_replace:'替换请求项', claims_remove:'移除请求项',
};
const SERIES_BATCH_STATUSES = {completed:'已完成', planned:'计划中', cancelled:'已取消'};
function seriesBatchChoiceHtml(id, label, items) {
  const [key, name] = Object.entries(items)[0];
  return `<div class="series-batch-control"><span id="${id}Label">${label}</span>
    <details class="series-batch-choice" onkeydown="if(event.key==='Escape'&&this.open){event.preventDefault();event.stopPropagation();this.open=false;this.querySelector('summary').focus()}">
      <summary class="input" aria-labelledby="${id}Label ${id}Name"><span id="${id}Name">${name}</span><span aria-hidden="true">⌄</span></summary>
      <input id="${id}" type="hidden" value="${key}">
      <div class="series-batch-choice-list">${Object.entries(items).map(([value, text]) =>
        `<button type="button" class="btn" aria-pressed="${key===value}" data-batch-choice="${value}" onclick="selectSeriesBatchChoice(this)">${text}</button>`).join('')}</div>
    </details></div>`;
}
function selectSeriesBatchChoice(button) {
  const picker = button.closest('details');
  const input = picker.querySelector('input');
  input.value = button.dataset.batchChoice;
  $(`${input.id}Name`).textContent = button.textContent;
  picker.querySelectorAll('[data-batch-choice]').forEach(option => option.setAttribute('aria-pressed', String(option===button)));
  picker.open = false;
  picker.querySelector('summary').focus();
  if (input.id === 'seriesBatchOperation') renderSeriesBatchFields();
  if (input.id === 'seriesBatchField') toggleSeriesBatchStage();
}
function openSeriesBatchPanel() {
  if (!requireOnlineAction()) return;
  const ids = [...state.seriesSelectedChildIds];
  if (!ids.length) return toast('请先勾选子案');
  showSeriesSide('批量操作', `已选择 ${ids.length} 个子案`, `
    <form id="seriesBatchForm" class="series-batch-form" onsubmit="event.preventDefault();runSeriesBatch()">
      ${seriesBatchChoiceHtml('seriesBatchOperation','操作',SERIES_BATCH_OPERATIONS)}
      <div id="seriesBatchFields"></div>
    </form>
    <p id="seriesBatchNotice" class="series-batch-notice" role="status" hidden></p>
    <section id="seriesBatchPreview" class="series-batch-preview" hidden></section>`);
  state.seriesSideSession.batch = {ids, preview:null, page:0};
  renderSeriesBatchFields();
  renderSeriesBatchFooter();
  $('seriesBatchForm').querySelector('summary')?.focus();
}
function renderSeriesBatchFields() {
  const op = $('seriesBatchOperation')?.value;
  const host = $('seriesBatchFields');
  if (!host) return;
  const input = (id,label,type='text') => `<label class="series-batch-control">${label}<input class="input" id="${id}" type="${type}"></label>`;
  const notes = '<label class="series-batch-control full">备注<textarea class="input" id="seriesBatchNotes" rows="3"></textarea></label>';
  if (op === 'set_fields') {
    host.innerHTML = `<div class="series-batch-form">${seriesBatchChoiceHtml('seriesBatchField','要修改的项目',SERIES_BATCH_FIELDS)}
      <div id="seriesBatchStageWrap" class="series-batch-control"><label for="seriesBatchStage">新阶段</label>${seriesLookupInput('seriesBatchStage','','stages','选择当前阶段')}</div>
      <label class="series-batch-control" id="seriesBatchValueWrap" hidden>新内容<textarea class="input" id="seriesBatchValue" rows="4" aria-describedby="seriesBatchValueHint"></textarea><span id="seriesBatchValueHint" class="series-paste-help" hidden></span></label></div>`;
  } else if (op === 'add_milestone') {
    host.innerHTML = `<div class="series-form-grid">${input('seriesBatchType','节点类型')}${input('seriesBatchTitle','节点标题')}
      ${seriesBatchChoiceHtml('seriesBatchStatus','节点状态',SERIES_BATCH_STATUSES)}${input('seriesBatchDate','节点时间','datetime-local')}${notes}
      <label class="full"><input type="checkbox" id="seriesBatchSyncStage" onchange="toggleSeriesBatchStage()"> 同时更新当前阶段</label>
      <div id="seriesBatchStageWrap" class="series-batch-control full" hidden><label for="seriesBatchStage">新阶段</label>${seriesLookupInput('seriesBatchStage','','stages','选择当前阶段')}</div></div>`;
  } else if (op === 'add_todo') {
    host.innerHTML = `<div class="series-form-grid">${input('seriesBatchTitle','待办事项')}${input('seriesBatchDate','提醒时间','datetime-local')}${notes}</div>`;
  } else if (op === 'add_hearing') {
    host.innerHTML = `<div class="series-form-grid">${input('seriesBatchType','开庭类型')}${input('seriesBatchDate','开庭时间','datetime-local')}
      ${input('seriesBatchLocation','地点')}${input('seriesBatchCourt','受理机构')}${notes}</div>`;
  } else {
    host.innerHTML = '';
  }
  activateSeriesLookups(host);
}
function toggleSeriesBatchStage() {
  const stage = $('seriesBatchStageWrap'), value = $('seriesBatchValueWrap');
  const field = $('seriesBatchField')?.value || '';
  const show = $('seriesBatchOperation')?.value === 'set_fields' ? field === 'current_stage' : $('seriesBatchSyncStage')?.checked;
  if (stage) stage.hidden = !show;
  if (value) value.hidden = show;
  const hint = $('seriesBatchValueHint');
  if (!hint) return;
  const guide = {
    parties:'每行一条，按 Tab 分隔类别、角色、姓名、证件号码。',
    case_numbers:'每行一条，按 Tab 分隔类型、案号、受理机构、经办人。',
    claims:'每行一条，按 Tab 分隔继承方式、共同请求 ID、编号、请求内容、金额、币种。',
  };
  const text = guide[field.replace(/_(append|replace|remove)$/, '')] || '';
  hint.textContent = text;
  hint.hidden = !text;
}
function seriesBatchDraft(ids) {
  const op = $('seriesBatchOperation').value;
  let payload = {};
  if (op === 'set_fields') {
    const field = $('seriesBatchField').value;
    const value = field === 'current_stage' ? $('seriesBatchStage').value : $('seriesBatchValue').value;
    const [, kind, operation] = field.match(/^(.*)_(append|replace|remove)$/) || [];
    if (kind === 'parties') payload = { parties:parseSeriesParties(value), party_operation:operation };
    else if (kind === 'case_numbers') payload = { case_numbers:tabLines(value).map(c=>({number_type:c[0]||'',case_no:c[1]||'',court:c[2]||'',handler_contact:c[3]||''})), number_operation:operation };
    else if (kind === 'claims') payload = { claims:tabLines(value).map(c=>({claim_mode:c[0]||'add',parent_claim_id:Number(c[1])||null,claim_code:c[2]||'',claim_text:c[3]||'',amount_text:c[4]||'',currency:c[5]||'CNY'})), claim_operation:operation };
    else payload = {[field]:value};
  } else if (op === 'add_milestone') {
    if ($('seriesBatchSyncStage').checked && !$('seriesBatchStage').value) throw new Error('请选择要同步的当前阶段');
    payload = {milestone:{milestone_type:$('seriesBatchType').value||'自定义',title:$('seriesBatchTitle').value,milestone_status:$('seriesBatchStatus').value,happened_at:$('seriesBatchDate').value,notes:$('seriesBatchNotes').value},sync_stage:$('seriesBatchSyncStage').checked,current_stage:$('seriesBatchStage').value};
  }
  else if (op === 'add_todo') payload = {todo_title:$('seriesBatchTitle').value,remind_at:$('seriesBatchDate').value,notes:$('seriesBatchNotes').value};
  else if (op === 'add_hearing') payload = {reminder_type:$('seriesBatchType').value||'开庭',hearing_at:$('seriesBatchDate').value,location:$('seriesBatchLocation').value,court:$('seriesBatchCourt').value,notes:$('seriesBatchNotes').value};
  return {child_ids:ids, operation:op, payload};
}
function seriesBatchNotice(message='') {
  const notice = $('seriesBatchNotice');
  notice.textContent = message;
  notice.hidden = !message;
  if (message) notice.scrollIntoView({block:'nearest'});
}
function seriesBatchHasChanges(preview) {
  return Boolean(preview.changed_count || preview.series_changes?.length);
}
function renderSeriesBatchFooter() {
  const session = state.seriesSideSession, batch = session?.batch;
  if (!batch) return;
  const preview = batch.preview?.data;
  const disabled = session.saving ? ' disabled' : '';
  const form = $('seriesBatchForm');
  form.inert = session.saving;
  form.setAttribute('aria-busy', String(session.saving));
  const foot = $('seriesSideFoot');
  const label = preview?.operation==='delete'?'确认移入垃圾站':'确认执行';
  const confirmLabel = session.saving?'正在提交…':batch.retry?'重试本次提交':label;
  foot.innerHTML = preview
    ? `<button class="btn" type="button" onclick="editSeriesBatch()"${batch.retry?' disabled':disabled}>返回修改</button>${seriesBatchHasChanges(preview)
      ? `<button class="btn primary ${preview.operation==='delete'?'danger':''}" id="seriesBatchConfirm" type="button" onclick="confirmSeriesBatch()"${disabled}>${confirmLabel}</button>` : ''}`
    : `<button class="btn" type="button" onclick="closeSeriesSide()">取消</button><button class="btn primary" id="seriesBatchReview" type="submit" form="seriesBatchForm"${disabled}>${session.saving?'正在生成预览…':'预览变更'}</button>`;
}
function renderSeriesBatchPreview() {
  const batch = state.seriesSideSession.batch;
  const data = batch.preview.data;
  const pageSize = 40, first = batch.page * pageSize;
  const rows = data.rows.slice(first,first+pageSize);
  const changes = list => list.length ? `<dl class="series-batch-diff">${list.map(change =>
    `<div><dt>${esc(change.label || change.field)}</dt><dd><span><small>原内容</small>${esc(change.before || '—')}</span><span><small>执行后</small>${esc(change.after || '—')}</span></dd></div>`).join('')}</dl>`
    : '<p class="series-batch-unchanged">无变化</p>';
  const seriesChanges = data.series_changes || [];
  const noChanges = !seriesBatchHasChanges(data);
  const title = SERIES_BATCH_OPERATIONS[data.operation] || '确认批量操作';
  $('seriesBatchPreview').innerHTML = `<h3 id="seriesBatchPreviewTitle" tabindex="-1">${title}预览</h3>
    <p class="series-batch-summary">已选择 ${Number(data.count)} 案 <span>有变化 ${Number(data.changed_count)} 案</span></p>
    ${noChanges?'<p class="series-batch-unchanged">当前内容与拟修改内容一致。</p>':''}
    ${seriesChanges.length?`<section class="series-batch-result"><h4>系列案</h4>${changes(seriesChanges)}</section>`:''}
    <ul class="series-batch-result-list">${rows.map(row => `<li class="series-batch-result" data-batch-case="${Number(row.id)}"><h4>${row.series_code?`<span>${esc(row.series_code)}</span>`:''}${esc(row.display_name || '未命名子案')}</h4>${changes(row.changes)}</li>`).join('')}</ul>
    ${data.rows.length>pageSize?`<nav class="series-batch-pages" aria-label="预览分页">
      <button class="btn" type="button" onclick="moveSeriesBatchPage(-1)" ${first===0?'disabled':''}>上一页</button>
      <span>第 ${first+1}–${first+rows.length} 案 · 共 ${data.rows.length} 案</span>
      <button class="btn" type="button" onclick="moveSeriesBatchPage(1)" ${first+pageSize>=data.rows.length?'disabled':''}>下一页</button></nav>`:''}`;
  $('seriesBatchForm').hidden = true;
  $('seriesBatchPreview').hidden = false;
  $('seriesSideBody').scrollTop = 0;
  $('seriesBatchPreviewTitle').focus();
  renderSeriesBatchFooter();
}
function moveSeriesBatchPage(delta) {
  const session = state.seriesSideSession, batch = session?.batch;
  if (!batch?.preview || session.saving) return;
  batch.page += delta;
  renderSeriesBatchPreview();
}
function editSeriesBatch() {
  const session = state.seriesSideSession, batch = session?.batch;
  if (!batch || session.saving || batch.retry) return;
  batch.preview = null;
  batch.retry = false;
  $('seriesBatchPreview').hidden = true;
  $('seriesBatchPreview').replaceChildren();
  $('seriesBatchForm').hidden = false;
  seriesBatchNotice();
  renderSeriesBatchFooter();
  $('seriesBatchReview').focus();
}
async function runSeriesBatch() {
  const session = state.seriesSideSession, workspace = state.seriesWorkspace;
  const batch = session?.batch;
  if (!batch || session.workspace !== workspace || session.saving || batch.preview) return;
  const current = () => state.seriesSideSession === session && state.seriesWorkspace === workspace;
  session.saving = true;
  seriesBatchNotice();
  renderSeriesBatchFooter();
  try {
    const body = seriesBatchDraft(batch.ids);
    const data = await api(`/api/case-manager/series/${workspace.id}/children/bulk-preview`,{
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body),
    });
    if (!current()) return;
    const selected = new Set(batch.ids.map(Number));
    if (!data.preview_token || !Array.isArray(data.rows) || data.rows.length !== batch.ids.length
      || new Set(data.rows.map(row=>Number(row.id))).size !== batch.ids.length
      || data.rows.some(row=>!selected.has(Number(row.id))) || data.operation !== body.operation) {
      throw new Error('预览范围与已选择的子案不一致，请重新预览');
    }
    batch.preview = {data,body};
    batch.page = 0;
  } catch (error) { if (current()) seriesBatchNotice(error.message); }
  finally {
    session.saving = false;
    if (current()) {
      if (batch.preview) renderSeriesBatchPreview();
      else {
        renderSeriesBatchFooter();
        $('seriesBatchReview').focus();
      }
    }
  }
}
async function confirmSeriesBatch() {
  const session = state.seriesSideSession, workspace = state.seriesWorkspace;
  const batch = session?.batch, preview = batch?.preview;
  if (!preview || session.workspace !== workspace || session.saving || !seriesBatchHasChanges(preview.data)) return;
  const current = () => state.seriesSideSession === session && state.seriesWorkspace === workspace;
  session.saving = true;
  seriesBatchNotice();
  renderSeriesBatchFooter();
  let saved = false;
  try {
    const result = await api(`/api/case-manager/series/${workspace.id}/children/bulk`,{
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({...preview.body,preview_token:preview.data.preview_token}),
    });
    if (result.ok !== true) throw new Error('服务器未确认提交结果');
    saved = true;
    if (!current()) return;
    closeSeriesSide();
    batch.ids.forEach(id=>state.seriesSelectedChildIds.delete(id));
    await reloadSeriesWorkspace();
    await refreshAll();
    toast('批量操作已完成');
  } catch (error) {
    if (saved) toast('批量操作已完成，列表未能刷新');
    else if (current()) {
      session.saving = false;
      if (error.status === 409) {
        batch.retry = false;
        editSeriesBatch();
        seriesBatchNotice(error.message || '子案信息已变化，请重新预览');
      } else {
        batch.retry = !error.status || error.status >= 500;
        seriesBatchNotice(batch.retry ? '尚未确认提交结果。可重试同一次提交。' : error.message);
      }
    }
  } finally {
    session.saving = false;
    if (current() && batch.preview) {
      renderSeriesBatchFooter();
      $('seriesBatchConfirm')?.focus();
    }
    if (saved) scheduleCaseOfflineSnapshot(true,3000);
  }
}
function seriesImportCountsText(data){const counts=data?.counts||{};return [['Excel数据行',counts.children],['识别字段列',counts.columns]].filter(([,value])=>value!==undefined&&value!==null).map(([label,value])=>`${label} ${esc(String(Number(value)||0))}`).join(' · ');}
function seriesImportRecognizedLabel(column={}){const labels={series_code:'子案编号',display_name:'子案名称',clients:'委托人',opponents:'对方当事人',case_type:'案由',case_no:'案号',court:'法院/仲裁委',current_stage:'当前阶段',latest_milestone:'最近节点',next_milestone:'下一节点',claim_totals:'请求金额',other_differences:'其他差异',case_focus:'侧重点',memo:'备忘'};const key=String(column.key||'').trim(),recognized=String(column.recognized_as||'').trim();return labels[recognized]||labels[key]||recognized||(/^[a-z][a-z0-9_]*$/i.test(key)?'自定义列':key)||'自定义列';}
function seriesImportHasStableKey(data){if(Object.prototype.hasOwnProperty.call(data||{},'has_stable_key'))return Boolean(data.has_stable_key);return (data?.columns||[]).some(column=>String(column.key||'')==='series_code'||['编号','序号','子案编号','案件编号','序列号'].includes(String(column.label||'').replace(/\s+/g,'')));}
function seriesImportCompletenessHtml(data){
  const diff=data?.diff,summary=diff?.summary||{},counts=data?.counts||{};
  const activeChildren=(state.seriesWorkspace?.children||[]).filter(item=>item.source_status!=='deleted'),hasDiff=Boolean(diff&&diff.summary),before=Number(summary.before??activeChildren.length),after=Number(summary.after??counts.children??0),added=Number(summary.added||0),updated=Number(summary.updated||0),deleted=Number(summary.deleted||0),unchanged=Number(summary.unchanged||0),columns=Number(counts.columns??data?.columns?.length??0),missingRows=data?.missing_stable_key_rows||[];
  const hasStableKey=seriesImportHasStableKey(data),balanced=hasDiff&&after===Math.max(0,before-deleted+added),hasErrors=Boolean(data?.errors?.length);
  const status=hasErrors?['danger','不可导入']:!hasDiff?['warn','待系统对比']:!balanced?['danger','行数不闭合']:deleted?['warn','需确认删除']:['ok','结构完整'];
  const check=(title,value,note,cls='')=>`<div class="series-import-check ${cls}"><strong>${title}：${value}</strong><small>${note}</small></div>`;
  const rowFormula=hasDiff?`${before} - ${deleted} + ${added} = ${after}`:`当前 ${before} 个子案 ↔ Excel ${after} 行`;
  return `<section class="series-import-completeness"><div class="series-import-completeness-head"><h3>导入完整性检查</h3><span class="series-import-status ${status[0]==='ok'?'':status[0]}">${status[1]}</span></div><div class="series-import-check-grid">${check('Excel数据行',`${after} 行`,`当前系统有 ${before} 个子案，导入后预计保留 ${Math.max(0,before-deleted+added)} 个子案`)}${check('数量核对',rowFormula,hasDiff?(balanced?'数量可以闭合：当前子案扣除删除项，再加上新增项。':'数量无法闭合，请先修正 Excel。'):'当前服务尚未返回逐行差异，暂不能判断增删。',hasDiff&&!balanced?'is-danger':!hasDiff?'is-warn':'')}${check('编号匹配',hasStableKey?'已识别编号列':'未识别编号列',hasStableKey?(missingRows.length?`第 ${missingRows.slice(0,8).join('、')} 行缺少编号，请补齐后再导入。`:'编号将用于逐行匹配、识别修改和判断删除。'):'已有子案时必须保留“编号/序号/子案编号”列。',!hasStableKey||missingRows.length?'is-danger':'')}${check('字段完整',`${columns} 列`,`下方内容预览将展示全部 ${columns} 列，可横向滚动查看。`)}</div>${hasDiff?`<p class="series-paste-help" style="margin:9px 0 0">分类合计：新增 ${added} · 修改 ${updated} · 保持不变 ${unchanged} · Excel共 ${after} 行。</p>`:''}</section>`;
}
function seriesImportDiffValue(value){const raw=String(value??'');return raw?esc(raw).replace(/\n/g,'<br>'):'<span class="before">—</span>';}
function seriesImportDiffFields(change){
  if(change.type==='deleted')return '<span class="before">整行将移入垃圾站，可从导入历史回退</span>';
  const fields=change.fields||[];
  if(!fields.length)return '<span class="before">无字段变化</span>';
  return fields.map(field=>`<div><strong>${esc(field.label||field.key)}</strong><div><span class="before">${seriesImportDiffValue(field.before)}</span><span class="arrow">→</span><span class="after">${seriesImportDiffValue(field.after)}</span></div></div>`).join('');
}
function seriesImportDiffHtml(diff){
  if(!diff)return '';
  const summary=diff.summary||{},changes=diff.changes||[];
  const stat=(label,key,cls)=>`<div class="series-import-stat ${cls}"><span>${label}</span><strong>${Number(summary[key]||0)}</strong></div>`;
  const rows=changes.map(change=>`<tr><td><span class="series-import-change-badge ${esc(change.type||'')}">${change.type==='added'?'新增':change.type==='updated'?'修改':'删除'}</span></td><td><strong>${esc(change.code||'—')}</strong><br><span class="series-paste-help">${esc(change.name||'未命名子案')}</span></td><td>${seriesImportDiffFields(change)}</td></tr>`).join('');
  return `<section class="series-detail-block"><h3>写入前差异预览</h3><div class="series-import-summary">${stat('新增行','added','added')}${stat('修改行','updated','updated')}${stat('删除行','deleted','deleted')}${stat('保持不变','unchanged','')}</div>${summary.deleted?`<div class="series-import-safety is-danger"><strong>注意：${Number(summary.deleted)} 行在 Excel 中已不存在。</strong><br>确认后将先移入案件垃圾站，不会立即物理删除；需要时可从“导入历史”一键回退。</div>`:''}${!diff.deletions_enabled?'<div class="series-import-safety"><strong>当前文件没有可识别的编号列。</strong><br>为避免误更新，已有系列要求保留“编号/序号/子案编号”列。</div>':''}${rows?`<div class="series-import-diff"><table><thead><tr><th>动作</th><th>编号 / 子案</th><th>字段变化（当前值 → 导入值）</th></tr></thead><tbody>${rows}</tbody></table></div>${diff.truncated?'<p class="series-paste-help">变化较多，仅展示前 300 条；统计数字仍为完整结果。</p>':''}`:'<p class="series-paste-help">没有检测到字段变化，确认后仍会保存一个可回退版本。</p>'}</section>`;
}
function seriesImportSampleHtml(data){
  const samples=data?.samples||[],columns=data?.columns||[];
  if(!samples.length)return '<section class="series-detail-block"><h3>内容预览</h3><p class="series-paste-help">没有读取到有效数据行。</p></section>';
  const tableWidth=Math.max(760,62+columns.reduce((sum,column)=>sum+Math.max(120,Math.min(260,Number(column.width)||150)),0));
  const headers=columns.map(column=>`<th>${esc(column.label||column.key)}</th>`).join('');
  const rows=samples.map(row=>`<tr><td class="series-import-row-head">第 ${Number(row._row)||'—'} 行</td>${columns.map(column=>`<td>${seriesImportDiffValue(row[column.key]??'')}</td>`).join('')}</tr>`).join('');
  return `<section class="series-detail-block"><h3>内容预览（前 ${samples.length} 行 / 全部 ${columns.length} 列）</h3><div class="series-import-sample"><div class="series-import-sample-note">已读取 Excel 第 ${Number(samples[0]._row)||'—'} 至第 ${Number(samples[samples.length-1]._row)||'—'} 行；下方保留全部字段，横向滚动可查看右侧列。</div><table style="min-width:${tableWidth}px"><thead><tr><th class="series-import-row-head">Excel行</th>${headers}</tr></thead><tbody>${rows}</tbody></table></div></section>`;
}
function seriesImportHistoryOperationLabel(operation){return operation==='history_restore'?'回退前版本':'Excel 导入前版本';}
function seriesImportHistorySummary(item){const summary=item.summary||{};return `新增 ${Number(summary.added||0)} · 修改 ${Number(summary.updated||0)} · 删除 ${Number(summary.deleted||0)}${summary.restored_history_id?` · 回退版本 #${Number(summary.restored_history_id)}`:''}`;}
function seriesImportHistoryItemHtml(item,pending){
  const id=Number(item.history_id||0),confirming=pending===id;
  const action=confirming
    ? `<div class="series-import-safety is-danger" style="margin:0"><strong>确认回退到这个版本？</strong><div style="margin-top:7px;display:flex;gap:7px"><button class="btn" type="button" onclick="state.seriesHistoryPendingId=0;renderSeriesImportHistoryPanel()">取消</button><button class="btn danger" type="button" onclick="restoreSeriesImportHistory(${id})">确认回退</button></div></div>`
    : `<button class="btn" type="button" onclick="requestRestoreSeriesHistory(${id})">回退到此版本</button>`;
  return `<article class="series-import-history-item"><div class="series-import-history-item-main"><strong>#${id} · ${esc(seriesImportHistoryOperationLabel(item.operation))}</strong><span>${esc(String(item.created_at||'').replace('T',' '))}<br>${esc(seriesImportHistorySummary(item))}</span></div>${action}</article>`;
}
function renderSeriesImportHistoryPanel(){
  const data=state.seriesImportHistory||{},items=data.items||[],pending=Number(state.seriesHistoryPendingId||0);
  const body=items.length?`<div class="series-import-history-list">${items.map(item=>seriesImportHistoryItemHtml(item,pending)).join('')}</div>`:'<div class="empty">暂无 Excel 导入历史。完成一次导入后，这里会保留最多 10 个可回退版本。</div>';
  $('seriesSideBody').innerHTML=`<div class="series-import-safety"><strong>最多保留 ${Number(data.limit||10)} 个版本。</strong><br>每个版本保存导入前的子表、列设置、当事人、案号、请求项和进度节点；回退也会生成新的保护版本。</div>${body}`;
  activateSeriesLookups($('seriesSideBody'));
}
async function openSeriesImportHistory(){
  if(!requireOnlineAction())return;
  try{state.seriesHistoryPendingId=0;state.seriesImportHistory=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/history`);showSeriesSide('Excel 导入历史','最近 10 个可回退的表单版本','');renderSeriesImportHistoryPanel();}catch(e){toast(e.message);}
}
function requestRestoreSeriesHistory(historyId){state.seriesHistoryPendingId=Number(historyId||0);renderSeriesImportHistoryPanel();}
async function restoreSeriesImportHistory(historyId){
  if(!requireOnlineAction())return;
  try{await api(`/api/case-manager/series/${state.seriesWorkspace.id}/history/${Number(historyId)}/restore`,{method:'POST'});state.seriesHistoryPendingId=0;closeSeriesSide();await reloadSeriesWorkspace();await refreshAll();toast(`已回退到历史版本 #${Number(historyId)}`);}catch(e){toast(e.message);}
}
async function previewSeriesImport(file){
  if(!file)return;
  const form=new FormData();form.append('file',file);
  try{
    const data=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/import-preview`,{method:'POST',body:form});
    state.seriesImportPreview=data;
    const counts=seriesImportCountsText(data);
    let body=seriesDetailBlockHtml('识别结果',`${data.sheet?`工作表：${esc(data.sheet)}；表头位于第 ${Number(data.header_row)||'—'} 行；`:''}${esc(counts)}<div class="series-paste-help" style="margin-top:5px">数据库尚未写入，以下内容只是预览。</div>`);
    if(data.mode==='smart_table'){
      body+=seriesImportCompletenessHtml(data);
      body+=seriesImportDiffHtml(data.diff);
      body+=`<section class="series-detail-block"><h3>智能列映射</h3><div class="series-import-table-scroll"><table class="series-import-map"><thead><tr><th>原表列名</th><th>系统识别</th><th>字段性质</th></tr></thead><tbody>${(data.columns||[]).map(c=>`<tr><td>${esc(c.label)}</td><td>${esc(seriesImportRecognizedLabel(c))}</td><td>${esc(seriesColumnKindLabel(c))}</td></tr>`).join('')}</tbody></table></div><p class="series-paste-help">未识别的列会自动成为本系列的自定义列；金额列会自动纳入顶部汇总。确认导入后，主表会按这些列重新排列。</p></section>`;
      body+=seriesImportSampleHtml(data);
    }
    if(data.mode==='smart_table'&&!data.diff)body+='<div class="series-import-safety is-danger"><strong>当前服务没有返回逐行差异对比。</strong><br>为避免把整张表误写入，请刷新或重启 Stella 后重新上传；数据库尚未写入。</div>';
    if(data.errors?.length)body+=data.errors.map(e=>seriesDetailBlock(`${e.sheet} 第${e.row||'-'}行`,e.message)).join('');
    if(data.errors?.length){
      showSeriesSide('电子表格导入检查',`发现 ${data.errors.length} 个错误，数据库尚未写入`,body,'<button class="btn" onclick="closeSeriesSide()">关闭并修改文件</button>');
    }else if(data.mode==='smart_table'&&!data.diff){
      showSeriesSide('电子表格导入检查','未完成安全对比，数据库尚未写入',body,'<button class="btn" onclick="closeSeriesSide()">关闭并重新上传</button>');
    }else if(data.mode==='smart_table'){
      const deleted=Number(data.diff?.summary?.deleted||0);
      showSeriesSide('确认智能导入',deleted?`发现 ${deleted} 行将移入垃圾站，请核对后确认`:'请核对写入前差异，确认后才会更新子表',body,`<button class="btn" onclick="closeSeriesSide()">取消</button><button class="btn primary" onclick="commitSeriesImport()">${deleted?`确认导入并处理 ${deleted} 行删除`:'确认导入'}</button>`);
    }else{
      showSeriesSide('确认 Excel 导入','标准六表工作簿检查通过，提交后将整批写入',body,'<button class="btn" onclick="closeSeriesSide()">取消</button><button class="btn primary" onclick="commitSeriesImport()">确认导入</button>');
    }
  }catch(e){toast(e.message);}finally{$('seriesImportFile').value='';}
}
async function commitSeriesImport(){try{const result=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/import-commit`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({preview_id:state.seriesImportPreview.preview_id})});closeSeriesSide();await reloadSeriesWorkspace();await refreshAll();toast(`Excel 已导入；已保存导入前版本 #${Number(result.history_id||0)}`);}catch(e){toast(e.message);}}
function exportSeriesWorkbook(){if(isOfflineReadonly())return requireOnlineAction();ApexDownloads.downloadURL(`/api/case-manager/series/${state.seriesWorkspace.id}/export`,'',{category:'case',source:'系列案件'});}
function archiveSeries(){
  const series = state.seriesWorkspace;
  const id = Number(series?.id);
  if (!id || !requireOnlineAction()) return;
  openCaseActionDialog('series_archive', [id],
    `确认将「${series.title || '系列案件'}」结案并归档？仍在办的子案也将一并结案归档。`);
}
async function openSeriesForArchive(seriesId){ await openSeriesWorkspace(seriesId); if(state.seriesWorkspace?.id===seriesId) await archiveSeries(); }
async function deleteSeries(seriesId){openCaseActionDialog('series_delete',[Number(seriesId)],'确定删除该系列及全部子案？删除后进入垃圾站并保留原状态。');}
