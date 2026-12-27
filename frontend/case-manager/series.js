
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
    if (input.isConnected && input===document.activeElement && input.dataset.seriesLookup===kind && input.value.split(/[、,，]/).pop().trim()===q) {
      renderSeriesLookup(input,data.items||[],q,kind);
    }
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
  const selector=`<div class="series-party-group" role="group" aria-label="当事人类别">
      ${[['client','委托人'],['other','其他当事人']].map(([key,label])=>`<label><input type="radio" name="${rowId}Group" data-party-group value="${key}" ${group===key?'checked':''} onchange="syncSeriesPartyLookup(this)"><span>${label}</span></label>`).join('')}
    </div>`;
  if(prefix==='seriesCreateParties') return seriesCreatePartyRow(rowId,group,selector,party);
  return `<div class="series-party-row" data-series-party-row data-public-party-id="${Number(party.id)||''}">
    ${selector}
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
  if(state.seriesClosing || state.seriesWorkspace?.submitting)return;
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
function seriesParentFormHtml(data = {}) {
  const profile = data.profile || {};
  const contactData = seriesPublicContactData(data);
  return `<div class="series-form-notice" id="seriesFormNotice" role="alert" aria-live="assertive"></div><section class="series-detail-block"><div class="series-form-grid">
    <div class="full"><label>共同当事人</label>${seriesPartyEditorHtml(data.parties||[],'seriesFormParties',false)}</div>
    <div class="full"><label>系列案件名称 *</label><input class="input" id="seriesFormTitle" value="${esc(data.title || '')}" placeholder="例如：某公司商品房预售合同系列纠纷"></div>
    <div><label>案件类型（案由）</label>${seriesLookupInput('seriesFormCaseType',data.case_type||'','case_types','点击选择或搜索案由')}</div>
    <div><label>当前阶段（系列层）</label>${seriesLookupInput('seriesFormStage',data.current_stage||'','stages','可留空，由子案进度汇总')}</div>
    <div class="full"><label>共同基本案情</label><textarea class="input" id="seriesFormFacts">${esc(profile.common_facts || '')}</textarea></div>
    <div class="full"><label>共同合同条款</label><textarea class="input" id="seriesFormContract">${esc(profile.common_contract_terms || '')}</textarea></div>
    <div class="full"><label>共同诉讼/仲裁请求</label>${seriesPublicClaimEditorHtml(data.common_claims||[])}</div>
    <div class="full"><label>共同联系与备忘</label><div class="series-paste-help" style="margin:4px 0 9px">与普通案件使用相同的联系人分类、字段和通讯录同步能力；这里记录的是整个系列共同适用的信息。</div>${contactEditorHtml(contactData,{includeDisplayColumns:false,publicEditor:true})}</div>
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
  const rows = String(value||'').split(/\r?\n/).map(line=>line.split('\t').map(cell=>cell.trim()));
  return rows.map(cols => cols.length===1 ? ['',cols[0]] : cols).map(cols => ({ claim_code:cols[0]||'', claim_text:cols[1]||'', amount_text:cols[2]||'', currency:cols[3]||'CNY', calculation_basis:cols[4]||'', legal_basis:cols[5]||'', notes:cols[6]||'' })).filter(c => c.claim_text || c.amount_text);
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
      <button type="button" class="apex-reorder-grip" aria-label="拖动排序 · 共同请求${esc(item.claim_code||'')}"></button>
      <button class="btn danger" type="button" onclick="this.closest('[data-public-claim-id]').remove()">删除</button>
    </div><div class="series-subrecord-grid">${fields.join('')}</div></article>`;
}
function seriesPublicClaimEditorHtml(items) {
  return `<div class="series-subrecord-list" id="seriesPublicClaimRows" data-reorder-list>${items.map(seriesPublicClaimRowHtml).join('')}</div>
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
document.addEventListener('apex:reorder',event=>{
  if (event.target.id !== 'seriesPublicClaimRows') return;
  const {row,from,to} = event.detail;
  // Keep the original controls, including any edits that have not been saved.
  const target = event.target.children[to];
  if (from < to) target.after(row);
  else target.before(row);
  const grip = row.querySelector('.apex-reorder-grip');
  grip.focus({preventScroll:true});
  grip.scrollIntoView({block:'nearest'});
});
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
  if (globalThis.StellaOfflineView?.openOfflineCase(id)) return;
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
