function classifyCourtContact(value) {
  const sections = { judicial: [], enforcement: [], investigation: [], other: [] };
  const text = String(value || '').trim();
  if (!text) return sections;
  const headingTypes = {
    '审判机关与承办人员': 'judicial',
    '执行、保全与联调': 'enforcement',
    '调查取证与办事窗口': 'investigation',
    '其他机关联系信息': 'other',
  };
  const headingPattern = /【(审判机关与承办人员|执行、保全与联调|调查取证与办事窗口|其他机关联系信息)】/g;
  let explicitType = '';
  const normalized = text.replace(headingPattern, (_, heading) => `\n\n__CONTACT_SECTION_${headingTypes[heading]}__\n\n`);
  const blocks = normalized.split(/\n\s*\n|(?:—{3,}|_{3,})/).map(part => part.trim()).filter(Boolean);
  blocks.forEach(block => {
    const marker = block.match(/^__CONTACT_SECTION_(judicial|enforcement|investigation|other)__$/);
    if (marker) {
      explicitType = marker[1];
      return;
    }
    let type = explicitType || 'other';
    if (!explicitType) {
      if (/调查令|档案馆|档案窗口|自然资源/.test(block)) type = 'investigation';
      else if (/执行|执保|财产保全|财保|查封|冻结|复议|诉前联调/.test(block)) type = 'enforcement';
      else if (/法院|法官|书记员|仲裁|审判|一审|二审|中院/.test(block)) type = 'judicial';
    }
    sections[type].push(block);
  });
  return sections;
}
function contactCard(title, value, type) {
  const content = String(value || '').trim();
  const highlighted = content ? esc(content).replace(/(?<!\d)(?:1\d{2}[ -]?\d{4}[ -]?\d{4}|0\d{2,3}[ -]?\d{7,8}|\d{8})(?!\d)/g, match => `<span class="contact-phone">${match}</span>`) : '';
  return `<article class="contact-card ${type}"><div class="contact-card-title">${esc(title)}</div><div class="contact-card-content">${highlighted || '<span class="contact-empty">暂无记录</span>'}</div></article>`;
}
function contactCategoryDisplayParent(category) {
  return category.target === 'court' ? '裁判机构' : '当事人';
}
function contactCategoryDisplayLabel(category) {
  return `${contactCategoryDisplayParent(category)} · ${category.label}`;
}
function contactCategoryShortLabel(category) {
  return {
    litigation: '诉讼/仲裁',
    enforcement: '执行/异议',
    retrial: '再审审查',
    investigation: '调查取证',
    client: '委托方',
    opponent: '对方当事人',
  }[category.key] || category.label;
}
function contactCategoryColorKey(category) {
  return category.key === 'litigation' ? 'judicial' : category.key === 'client' || category.key === 'opponent' ? 'party' : category.key;
}
function contactPinIcon() {
  return '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M9.2 3.2h5.6l-.9 5.1 4.1 4.1v1.9h-5.2v5.2L12 21l-.8-1.5v-5.2H6v-1.9l4.1-4.1-.9-5.1Z" fill="currentColor"/></svg>';
}
function contactGripIcon() {
  return '<svg width="12" height="12" viewBox="0 0 12 12" fill="currentColor" aria-hidden="true"><circle cx="3.4" cy="2.8" r="1"/><circle cx="8.6" cy="2.8" r="1"/><circle cx="3.4" cy="6" r="1"/><circle cx="8.6" cy="6" r="1"/><circle cx="3.4" cy="9.2" r="1"/><circle cx="8.6" cy="9.2" r="1"/></svg>';
}
function contactSparkIcon() {
  return '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 3.6l1.55 4.9a2 2 0 0 0 1.3 1.3l4.9 1.55-4.9 1.55a2 2 0 0 0-1.3 1.3L12 19.1l-1.55-4.9a2 2 0 0 0-1.3-1.3L4.2 11.35l4.9-1.55a2 2 0 0 0 1.3-1.3L12 3.6Z" fill="currentColor"/><circle cx="18.6" cy="5.4" r="1.25" fill="currentColor"/></svg>';
}
function contactCloseIcon() {
  return '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg>';
}
function contactCaseId(item = {}) {
  const raw = item.case_id || item.id
    || (state.editing?.tab === 'cases' ? state.editing.item?.id : 0)
    || (state.editing?.tab === 'hearings' ? state.editing.item?.case_id : 0)
    || state.seriesWorkspace?.id || 0;
  return Number(raw) || 0;
}
function contactRowsFromGroups(groups = {}, mappedContacts = []) {
  const mappedSet = new Set(mappedContacts);
  const rows = [];
  CONTACT_CATEGORIES.forEach((category, categoryIndex) => {
    const categoryGroups = [...(category.key === 'litigation' ? mappedContacts : []), ...(groups[category.key] || [])];
    categoryGroups.forEach((group, index) => {
      if (!contactGroupHasData(group)) return;
      const rawOrder = group.order === null || group.order === undefined || group.order === '' ? NaN : Number(group.order);
      rows.push({
        group,
        category,
        categoryIndex,
        index,
        pinned: group.pinned === true || ['true', '1', '是'].includes(String(group.pinned || '').toLowerCase()),
        order: Number.isFinite(rawOrder) ? rawOrder : categoryIndex * 1000 + index,
        mapped: mappedSet.has(group),
      });
    });
  });
  rows.sort((a, b) => Number(b.pinned) - Number(a.pinned)
    || a.order - b.order
    || a.categoryIndex - b.categoryIndex
    || a.index - b.index);
  return rows;
}
function contactCategoryCellHtml(category) {
  const colorKey = contactCategoryColorKey(category);
  return `<span class="contact-cat-tag ${colorKey}" title="${esc(contactCategoryDisplayLabel(category))}"><span class="contact-cat-parent">${esc(contactCategoryDisplayParent(category))}</span><span class="contact-cat-name">${esc(contactCategoryShortLabel(category))}</span></span>`;
}
function contactTableToolbarHtml(total, editable = false) {
  return `<div class="contact-toolbar">
    <label class="contact-search-field">
      <svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5" stroke="currentColor" stroke-width="1.7"/><path d="m15.4 15.4 4.1 4.1" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>
      <input class="input contact-search" type="search" data-contact-search placeholder="搜索姓名、单位、电话、备注…" aria-label="搜索联系人" autocomplete="off" oninput="filterContactTable(this)" onkeydown="handleContactSearchKey(event)">
    </label>
    <span class="contact-toolbar-meta"><span class="contact-count" data-contact-count>共 ${total} 条联系记录</span><button class="contact-scroll-hint" type="button" data-contact-scroll-hint hidden onclick="scrollContactTable(this)" title="向右滚动查看后几列">横向滚动查看更多<svg width="11" height="11" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m9 5 7 7-7 7" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg></button>${!editable && total > 3 ? '<button class="contact-expand-toggle" type="button" data-contact-expand aria-expanded="false" onclick="toggleContactTable(this)">展开全部</button>' : ''}</span>
  </div>`;
}
function contactTableHeadHtml(editable = false) {
  return `<thead><tr>
    ${!editable ? '<th class="contact-col-actions" scope="col" aria-label="同步通讯录"></th>' : ''}
    <th class="contact-col-pin" scope="col" aria-label="置顶">${editable ? '排序' : ''}</th>
    <th class="contact-col-category" scope="col">分类</th>
    <th class="contact-col-name" scope="col">联系人</th>
    <th class="contact-col-phone" scope="col">电话</th>
    <th class="contact-col-dept" scope="col">审级 / 部门 / 岗位</th>
    <th class="contact-col-org" scope="col">单位</th>
    <th class="contact-col-email" scope="col">邮箱</th>
    <th class="contact-col-notes" scope="col">备注</th>
    ${editable ? '<th class="contact-col-actions" scope="col" aria-label="操作"></th>' : ''}
  </tr></thead>`;
}
function contactColgroupHtml(editable = false) {
  const columns = editable ? ['pin', 'category', 'name', 'phone', 'dept', 'org', 'email', 'notes', 'actions'] : ['actions', 'pin', 'category', 'name', 'phone', 'dept', 'org', 'email', 'notes'];
  return `<colgroup>${columns.map(column => `<col class="contact-col-${column}">`).join('')}</colgroup>`;
}
function contactTableEmptyRowHtml() {
  return `<tr class="contact-empty-row"><td colspan="9"><div class="contact-empty">暂无联系人。点击“编辑”即可添加，或粘贴整段信息让 AI 自动分列。</div></td></tr>`;
}
function contactTextCellHtml(value, className) {
  if (!value) return '';
  const preview = `<span class="${className}" title="${esc(value)}">${esc(value)}</span>`;
  const limit = className === 'contact-phone-value' ? 24 : 20;
  return value.length > limit || value.includes('\n')
    ? `<details class="contact-cell-detail"><summary aria-label="展开或收起完整内容">${preview}<span class="contact-cell-more">展开</span></summary><div class="contact-cell-full">${esc(value)}</div></details>`
    : preview;
}
function contactViewRowHtml(row) {
  const group = row.group;
  const name = String(group.name || '').trim();
  const department = String(group.department || '').trim();
  const organization = String(group.organization || '').trim();
  const phone = String(group.phone || '').trim();
  const email = String(group.email || '').trim();
  const notes = String(group.notes || '').trim();
  const encoded = encodeURIComponent(JSON.stringify(group)).replace(/'/g, '%27');
  const disabled = name ? '' : ' disabled title="请先补充姓名"';
  const textCell = contactTextCellHtml;
  return `<tr class="contact-row${row.pinned ? ' is-pinned' : ''}" data-contact-row data-contact-category="${esc(row.category.key)}" data-contact-group-id="${esc(contactGroupId(group))}" data-pinned="${row.pinned}">
    <td class="contact-col-actions"><button class="btn contact-icon-btn contact-sync-btn contact-sync-icon" type="button"${disabled} aria-label="同步通讯录" title="同步到 iCloud 通讯录" onclick="syncContactToICloud(this, '${encoded}')">${contactSyncIcon()}</button></td>
    <td class="contact-col-pin">${row.pinned ? `<span class="contact-pin-mark" role="img" aria-label="已置顶" title="已置顶">${contactPinIcon()}</span>` : ''}</td>
    <td class="contact-col-category">${contactCategoryCellHtml(row.category)}</td>
    <td class="contact-col-name"><span class="contact-name-text${name ? '' : ' is-empty'}"${name ? ` title="${esc(name)}"` : ''}>${esc(name || '未命名')}</span></td>
    <td class="contact-col-phone">${textCell(phone, 'contact-phone-value')}</td>
    <td class="contact-col-dept">${textCell(department, 'contact-dept-text')}</td>
    <td class="contact-col-org">${textCell(organization, 'contact-org-text')}</td>
    <td class="contact-col-email">${textCell(email, 'contact-email-text')}</td>
    <td class="contact-col-notes">${textCell(notes, 'contact-notes-text')}</td>
  </tr>`;
}
function contactMemoEditorHtml(item = {}) {
  const rows = Math.max(1, String(item.memo || '').split('\n').length);
  return `<article class="contact-memo-card contact-edit-memo"><div class="contact-card-title">案件备忘</div><textarea class="contact-edit-inline contact-edit-memo-input" name="memo" rows="${rows}" placeholder="暂无备注" oninput="resizeContactNote(this)">${esc(item.memo || '')}</textarea></article>`;
}
function contactDisplayMapHtml(rows, options = {}) {
  const displayColumns = options.displayColumns || [];
  if (!displayColumns.length) return '';
  const selectable = rows.filter(row => !row.mapped && contactGroupId(row.group));
  if (!selectable.length) return '';
  return `<div class="contact-display-map">
    <div class="contact-display-head"><span class="contact-display-title">主表显示列</span><span class="contact-display-hint">勾选需要在系列主表对应列展示的联系人；未勾选时不在主表显示。</span></div>
    <div class="contact-display-grid">${selectable.map(row => {
      const groupId = contactGroupId(row.group);
      const label = row.group.name || row.group.phone || row.group.email || '未命名联系人';
      return `<div class="contact-display-item"><strong>${esc(label)}</strong><div class="contact-display-options">${displayColumns.map(column => {
        const checked = contactGroupDisplayChecked(options.selection || {}, column.key, groupId, options.defaultGroupId);
        return `<label title="在主表“${esc(column.label)}”列显示本联系人"><input type="checkbox" data-contact-display-column="${esc(column.key)}" data-contact-group-id="${esc(groupId)}" ${checked ? 'checked' : ''}>${esc(column.label)}</label>`;
      }).join('')}</div></div>`;
    }).join('')}</div>
  </div>`;
}
function contactTableHtml(groups, item = {}, options = {}) {
  const editable = Boolean(options.editable);
  const includeMemo = options.includeMemo !== false;
  const mappedContacts = (options.mappedContacts || []).filter(contactGroupHasData);
  const rows = contactRowsFromGroups(groups, mappedContacts);
  const body = editable
    ? (rows.length
      ? rows.map(row => contactEditorRowHtml(row)).join('')
      : contactEditorRowHtml({ group: { ...emptyContactGroup(), groupId: newContactGroupId() }, category: CONTACT_CATEGORIES[0], pinned: false }))
    : (rows.length ? rows.map(row => contactViewRowHtml(row)).join('') : contactTableEmptyRowHtml());
  const hubClass = `contact-hub contact-table-hub${editable ? ' contact-table-editing' : ''}${options.publicEditor ? ' series-public-contact-editor' : ''}`;
  return `<div class="${hubClass}" data-contact-hub data-contact-case-id="${contactCaseId(item)}">
    ${contactTableToolbarHtml(rows.length, editable)}
    ${editable ? contactSmartAddHtml() : ''}
    <div class="contact-table-shell">
      <div class="detail-table-wrap contact-table-wrap${!editable && rows.length > 3 ? ' contact-table-collapsed' : ''}" ${!editable && rows.length > 3 ? 'tabindex="0" aria-label="联系人列表，可上下滚动"' : ''}>
        <table class="contact-table${editable ? ' contact-edit-table' : (rows.some(row => row.pinned) ? ' has-pins' : '')}">
          ${contactColgroupHtml(editable)}
          ${contactTableHeadHtml(editable)}
          <tbody data-contact-rows>${body}<tr class="contact-no-match-row" data-contact-no-match hidden><td colspan="9">没有匹配的联系人，请尝试其他关键词。</td></tr></tbody>
        </table>
      </div>
    </div>
    ${editable ? contactDisplayMapHtml(rows, options) : ''}
    ${editable ? `<div class="contact-editor-footer"><button class="btn contact-add-btn" type="button" onclick="addContactRow(this)"><span aria-hidden="true">＋</span> 添加联系人</button><span>拖动行首手柄调整顺序；置顶的联系人始终排在表格最前。</span></div>` : ''}
    ${includeMemo ? (editable ? contactMemoEditorHtml(item) : contactCard('案件备忘', item.memo, 'memo')) : ''}
  </div>`;
}
function caseContactHub(item, editable = false, options = {}) {
  const contactData = seriesPublicContactData(item);
  const groups = parseContactGroups(contactData);
  // 系列案主表映射出的联系人不是新的联系人分组；它们默认归入第一个
  // “联调/诉讼/仲裁阶段”分组，并沿用统一的联系人表格展示。
  const mappedContacts = (item._seriesDetailMappedContacts || []).filter(contactGroupHasData);
  const content = contactTableHtml(groups, contactData, { mappedContacts, includeMemo: Boolean(options.includeMemo) });
  return editable ? caseDetailSection('联系与备忘', 'contacts', item, content) : `<section class="detail-section contact-section"><h3><span>联系与备忘</span></h3>${content}</section>`;
}
async function loadHearingContactSection(item) {
  const host = $('hearingContactSection');
  if (!host) return;
  const token = host.dataset.contactToken || '';
  const fallback = () => {
    host.innerHTML = detailSection('联系方式', [
      ['裁判机关经办人联系方式', item.court_contact, true],
      ['委托方及对方联系方式', item.party_contact, true]
    ]);
    makeDetailFieldsCopyable(host);
  };
  const caseId = Number(item.case_id || 0);
  if (!caseId) { fallback(); return; }
  try {
    const caseDetail = isOfflineReadonly() ? offlineCaseById(caseId) : await api(`/api/case-manager/cases?case_id=${caseId}`);
    if (!caseDetail) throw new Error('未找到对应案件');
    let html;
    if (caseDetail.case_kind === 'series_child') {
      const seriesId = Number(caseDetail.parent_series_id || item.series_id || 0);
      if (!seriesId) throw new Error('未找到所属系列案件');
      const seriesData = isOfflineReadonly() ? offlineSeriesData(seriesId) : await api(`/api/case-manager/series/${seriesId}`);
      html = hearingContactSectionHtml(caseDetail, seriesData);
    } else if (caseDetail.case_kind === 'series') {
      const seriesData = isOfflineReadonly() ? offlineSeriesData(caseId) : await api(`/api/case-manager/series/${caseId}`);
      html = caseContactHub(seriesPublicContactData(seriesData), false, { includeMemo: true });
    } else {
      html = caseContactHub(caseDetail, false);
    }
    const current = $('hearingContactSection');
    if (!current || current.dataset.contactToken !== token) return;
    current.innerHTML = html;
    makeDetailFieldsCopyable(current);
  } catch (e) {
    fallback();
  }
}
function hearingContactSectionHtml(caseDetail, seriesData) {
  const columns = (seriesData?.profile?.table_columns?.length ? seriesData.profile.table_columns : SERIES_DEFAULT_COLUMNS).filter(column => column.hidden !== true);
  const rawChild = (seriesData?.children || []).find(item => Number(item.id) === Number(caseDetail.id));
  const child = rawChild ? applySeriesDetailMappings(rawChild, seriesData) : null;
  const contacts = child ? seriesChildContactGroups(child, columns, String(seriesData?.title || '')) : [];
  if (!contacts.length) {
    return `<section class="detail-section contact-section"><h3>联系与备忘</h3><span class="contact-empty">子案信息主表中暂无被识别为联系人的单元格</span></section>`;
  }
  const content = `<div class="contact-hub"><div class="contact-hub-grid">${contacts.map(({label, group}) => seriesChildContactCard(label, group)).join('')}</div></div>`;
  return `<section class="detail-section contact-section"><h3><span>联系与备忘</span></h3>${content}</section>`;
}
async function loadSeriesGroupChildContacts(event) {
  const seriesId = Number(event.series_id || 0);
  if (!seriesId) return;
  const entries = (event.group_items || []).filter(entry => Number(entry.case_id || 0) > 0);
  if (!entries.length) return;
  const hostBody = $('drawerBody');
  try {
    const seriesData = isOfflineReadonly() ? offlineSeriesData(seriesId) : await api(`/api/case-manager/series/${seriesId}`);
    if (!seriesData) return;
    const columns = (seriesData.profile?.table_columns?.length ? seriesData.profile.table_columns : SERIES_DEFAULT_COLUMNS).filter(column => column.hidden !== true);
    const childById = new Map((seriesData.children || []).map(child => [Number(child.id), child]));
    let filled = 0;
    entries.forEach(entry => {
      const slot = document.querySelector(`.series-group-contact-slot[data-slot-token="calendar-series-${seriesId}-${Number(entry.case_id || 0)}"]`);
      if (!slot || slot.closest('.drawer-body') !== hostBody) return;
      const rawChild = childById.get(Number(entry.case_id || 0));
      const child = rawChild ? applySeriesDetailMappings(rawChild, seriesData) : null;
      const contacts = child ? seriesChildContactGroups(child, columns, String(seriesData.title || '')) : [];
      if (!contacts.length) return;
      slot.innerHTML = `<div class="contact-hub"><div class="contact-hub-grid">${contacts.map(({label, group}) => seriesChildContactCard(label, group)).join('')}</div></div>`;
      filled += 1;
    });
    if (filled) makeDetailFieldsCopyable(hostBody);
  } catch (e) { /* 加载失败时保持汇总原状 */ }
}
function seriesChildContactGroups(child, columns, seriesTitle) {
  const contacts = [];
  (columns || []).forEach(column => {
    const raw = String(seriesCellValue(child, column.key) ?? '');
    const phone = seriesExtractPhone(raw);
    const email = seriesExtractEmail(raw);
    if (!phone && !email) return;
    const name = seriesContactNameFromCell(raw) || seriesContactNameForRow(child, columns) || phone || email;
    const caseNumber = String(seriesCellValue(child, 'case_no') || child.case_no || '').split(/\r?\n/).map(value => value.trim()).find(Boolean) || '';
    contacts.push({
      label: String(column.label || column.key || '联系人'),
      group: {
        roleType: '联系人',
        name,
        phone,
        email,
        caseNumber,
        notes: `系列案「${seriesTitle}」${column.label || ''}列`,
      },
    });
  });
  return contacts;
}
function seriesChildContactCard(label, group) {
  const encoded = encodeURIComponent(JSON.stringify(group)).replace(/'/g, '%27');
  const text = [
    group.name && `${group.roleType || '联系人'}：${group.name}`,
    group.phone && `电话：${group.phone}`,
    group.email && `邮箱：${group.email}`,
    group.caseNumber && `案号：${group.caseNumber}`,
  ].filter(Boolean).join('\n');
  const highlighted = esc(text).replace(/(?<!\d)(?:1\d{2}[ -]?\d{4}[ -]?\d{4}|0\d{2,3}[ -]?\d{7,8}|\d{8})(?!\d)/g, match => `<span class="contact-phone">${match}</span>`);
  return `<article class="contact-card"><div class="contact-card-title">${esc(label)}</div><div class="contact-detail-groups"><div class="contact-detail-group"><div class="contact-card-content">${highlighted}</div><button class="btn contact-detail-sync contact-sync-icon" type="button" aria-label="同步通讯录" title="同步到 iCloud 通讯录" onclick="syncContactToICloud(this, '${encoded}')">${contactSyncIcon()}</button></div></div></article>`;
}
function contactSyncIcon() {
  return '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"><rect x="4" y="3" width="15" height="18" rx="2" stroke="currentColor" stroke-width="1.6"/><path d="M4 8H2.5M4 12H2.5M4 16H2.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><circle cx="11.5" cy="9" r="2.2" stroke="currentColor" stroke-width="1.5"/><path d="M7.8 16c.4-1.7 1.8-2.8 3.7-2.8.9 0 1.7.25 2.3.7M17 16h4m-2-2 2 2-2 2" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';
}
function contactDetailCard(category, groups = []) {
  const filled = groups.filter(contactGroupHasData);
  const content = filled.length ? filled.map(group => {
    const encoded = encodeURIComponent(JSON.stringify(group)).replace(/'/g, '%27');
    const text = formatContactGroups([group]);
    const highlighted = esc(text).replace(/(?<!\d)(?:1\d{2}[ -]?\d{4}[ -]?\d{4}|0\d{2,3}[ -]?\d{7,8}|\d{8})(?!\d)/g, match => `<span class="contact-phone">${match}</span>`);
    const disabled = group.name ? '' : 'disabled title="请先在编辑状态补充姓名"';
    return `<div class="contact-detail-group"><div class="contact-card-content">${highlighted}</div><button class="btn contact-detail-sync contact-sync-icon" type="button" ${disabled} aria-label="同步通讯录" title="同步通讯录" onclick="syncContactToICloud(this, '${encoded}')">${contactSyncIcon()}</button></div>`;
  }).join('') : '<span class="contact-empty">暂无记录</span>';
  return `<article class="contact-card ${category.key}"><div class="contact-card-title">${esc(category.label)}</div><div class="contact-detail-groups">${content}</div></article>`;
}
function formatContactGroups(groups = []) {
  return groups.map(group => [
    group.name && `${group.roleType || '联系人'}：${group.name}`,
    group.phone && `电话：${group.phone}`,
    group.email && `邮箱：${group.email}`,
    group.notes && `备注：${group.notes}`,
  ].filter(Boolean).join('\n')).filter(Boolean).join('\n\n');
}
function auditActionLabel(action) {
  return ({
    created: '创建',
    updated: '修改',
    deleted: '删除',
    archived: '结案',
    restored: '恢复',
    imported: '导入',
    synced: '同步'
  })[action] || '变更';
}
function formatAuditValue(value) {
  const text = String(value || '').trim();
  if (!text) return '';
  if (!(text.startsWith('[') || text.startsWith('{'))) return text;
  try {
    const parsed = JSON.parse(text);
    if (!Array.isArray(parsed)) return text;
    return parsed.map(item => {
      if (!item || typeof item !== 'object') return String(item || '');
      if ('party_group' in item) {
        const group = item.party_group === 'client' ? '委托人' : '其他当事人';
        return [group, item.role, item.name, item.credit_code].filter(Boolean).join(' · ');
      }
      if ('case_no' in item) {
        const dates = [
          item.first_filing_at && `一审立案 ${item.first_filing_at}`,
          item.first_judgment_served_at && `一审送达 ${item.first_judgment_served_at}`,
          item.second_filing_at && `二审立案 ${item.second_filing_at}`,
          item.second_judgment_effective_at && `二审生效/送达 ${item.second_judgment_effective_at}`
        ].filter(Boolean).join('；');
        return [[item.number_type, item.case_no, item.court].filter(Boolean).join(' · '), dates].filter(Boolean).join('；');
      }
      return Object.values(item).filter(Boolean).join(' · ');
    }).filter(Boolean).join('\n');
  } catch (_) {
    return text;
  }
}
function auditDiffHtml(before, after) {
  if (!before && !after) return '';
  if (!before) {
    return `<div class="audit-value after"><div class="audit-diff-label">新值 · 新增</div><span class="audit-inline-added">${esc(after)}</span></div>`;
  }
  if (!after) {
    return `<div class="audit-value after"><div class="audit-diff-label">新值 · 已删除</div><span class="audit-inline-removed">${esc(before)}</span><span class="audit-delete-note">已删除</span></div>`;
  }
  const parts = auditTextDiff(before, after);
  const content = parts.map(part => {
    if (part.type === 'removed') return `<span class="audit-inline-removed">${esc(part.text)}</span>`;
    if (part.type === 'added') return `<span class="audit-inline-added">${esc(part.text)}</span>`;
    return esc(part.text);
  }).join('');
  return `<div class="audit-value diff"><div class="audit-diff-label">修改后 · 仅高亮差异</div>${content}</div>`;
}
function auditTextDiff(before, after) {
  const oldChars = Array.from(before);
  const newChars = Array.from(after);
  let prefix = 0;
  const limit = Math.min(oldChars.length, newChars.length);
  while (prefix < limit && oldChars[prefix] === newChars[prefix]) prefix += 1;
  let suffix = 0;
  while (
    suffix < oldChars.length - prefix &&
    suffix < newChars.length - prefix &&
    oldChars[oldChars.length - 1 - suffix] === newChars[newChars.length - 1 - suffix]
  ) suffix += 1;
  const oldMiddle = oldChars.slice(prefix, oldChars.length - suffix);
  const newMiddle = newChars.slice(prefix, newChars.length - suffix);
  const parts = [];
  const append = (type, chars) => {
    if (!chars.length) return;
    const text = Array.isArray(chars) ? chars.join('') : chars;
    const previous = parts[parts.length - 1];
    if (previous && previous.type === type) previous.text += text;
    else parts.push({ type, text });
  };
  append('same', oldChars.slice(0, prefix));

  // A character-level LCS keeps unchanged text visible when a user inserts or
  // removes a small fragment in the middle of a multi-line value.
  if (oldMiddle.length * newMiddle.length <= 2000000) {
    const rows = Array.from({ length: oldMiddle.length + 1 }, () => new Uint32Array(newMiddle.length + 1));
    for (let i = oldMiddle.length - 1; i >= 0; i -= 1) {
      for (let j = newMiddle.length - 1; j >= 0; j -= 1) {
        rows[i][j] = oldMiddle[i] === newMiddle[j]
          ? rows[i + 1][j + 1] + 1
          : Math.max(rows[i + 1][j], rows[i][j + 1]);
      }
    }
    let i = 0;
    let j = 0;
    while (i < oldMiddle.length && j < newMiddle.length) {
      if (oldMiddle[i] === newMiddle[j]) {
        append('same', oldMiddle[i]);
        i += 1;
        j += 1;
      } else if (rows[i + 1][j] >= rows[i][j + 1]) {
        append('removed', oldMiddle[i]);
        i += 1;
      } else {
        append('added', newMiddle[j]);
        j += 1;
      }
    }
    append('removed', oldMiddle.slice(i));
    append('added', newMiddle.slice(j));
  } else {
    // Avoid excessive memory use for exceptionally large, completely changed values.
    append('removed', oldMiddle);
    append('added', newMiddle);
  }
  if (suffix) append('same', oldChars.slice(oldChars.length - suffix));
  return parts;
}
function auditLogPanel(logs) {
  const cards = logs.map(log => {
    const changes = (log.changes || []).map(change => {
      const before = formatAuditValue(change.before);
      const after = formatAuditValue(change.after);
      return `<div class="audit-change">
        <div class="audit-field">${esc(change.label || change.field || '字段')}</div>
        ${auditDiffHtml(before, after)}
      </div>`;
    }).join('');
    return `<article class="audit-card">
      <div class="audit-meta"><span class="audit-actor">${esc(log.actor || '本机用户')}</span><span class="audit-time">${esc(fmt(log.created_at))}</span></div>
      <div class="audit-title"><div class="audit-summary">${esc(log.summary || `${log.entity_name || '记录'}发生变更`)}</div><span class="audit-action ${esc(log.action || 'updated')}">${esc(auditActionLabel(log.action))}</span></div>
      ${changes}
    </article>`;
  }).join('');
  return `<aside class="audit-panel">
    <div class="audit-panel-head"><h3>数据日志</h3><span>${logs.length} 条记录</span></div>
    <div class="audit-list">${cards || '<div class="audit-empty">暂无数据日志</div>'}</div>
  </aside>`;
}
function customerRows(item) {
  const profiles = item.client_profiles || [];
  const clients = profiles.length
    ? profiles.map(profile => [profile.name, profile.identity_code || ''])
    : (item.parties || []).filter(p => p.party_group === 'client' && p.name).map(p => [p.name, p.credit_code || '']);
  return clients.length ? clients : [];
}
function caseNoCourtRows(caseNo, court) {
  const caseNos = String(caseNo || '').split('\n').map(x => x.trim()).filter(Boolean);
  const courts = String(court || '').split('\n').map(x => x.trim()).filter(Boolean);
  const count = Math.max(caseNos.length, courts.length);
  return Array.from({ length: count }, (_, i) => [caseNos[i] || '', courts[i] || '']);
}
function formatCaseNoCourt(caseNo, court) {
  const rows = caseNoCourtRows(caseNo, court);
  return rows.map(([no, org]) => [no, org].filter(Boolean).join('　')).join('\n');
}
function miniTable(title, headers, rows) {
  if (!rows.length) return `<section class="detail-section"><h3>${esc(title)}</h3><div class="empty">暂无数据</div></section>`;
  const tableClass = title === '案号' ? 'mini-table case-number-mini' : 'mini-table';
  return `<section class="detail-section"><h3>${esc(title)}</h3><div class="detail-table-wrap"><table class="${tableClass}"><thead><tr>${headers.map(h => `<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(c => `<td>${esc(c || '')}</td>`).join('')}</tr>`).join('')}</tbody></table></div></section>`;
}
function recordList(title, records, heading, fields) {
  const toggle = `<button class="record-section-toggle" type="button" aria-expanded="false" onclick="toggleDetailRecordSection(this)"><span>${esc(title)}<span class="record-section-count">${records.length}</span></span></button>`;
  if (!records.length) return `<section class="detail-section record-section collapsed">${toggle}<div class="empty compact">暂无数据</div></section>`;
  return `<section class="detail-section record-section collapsed">${toggle}<div class="record-list">${records.map((record, index) => {
    const head = heading(record) || `${title} ${index + 1}`;
    const matterTab = {'待办事项':'todos','开庭提醒':'hearings','财产保全':'preservations','上诉/异议期':'appeals'}[title];
    const localAction = matterTab ? `<button class="btn" type="button" onclick="openMatterLocalFiles('${matterTab}',${Number(record.id)},'${encodeMobileRecord(record)}',this)">本地文件</button>` : '';
    return `<article class="record-card">
      <div class="record-card-head"><span>${index + 1}. ${esc(head)}</span>${localAction}</div>
      <dl class="record-fields">${fields.map(([label, getter, full]) => {
        const value = typeof getter === 'function' ? getter(record) : record[getter];
        const isFull = full || String(value || '').length > 90 || String(value || '').includes('\n');
        return `<dt class="${isFull ? 'full-label' : ''}">${esc(label)}</dt><dd class="${isFull ? 'full-value' : ''}">${esc(value || '')}</dd>`;
      }).join('')}</dl>
    </article>`;
  }).join('')}</div></section>`;
}
function toggleDetailRecordSection(button) {
  const section = button.closest('.record-section');
  if (!section) return;
  const collapsed = section.classList.toggle('collapsed');
  button.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
}

async function openEditor(tab, item = null) {
  caseDetailLoadSequence += 1;
  // 案件不再存在整页编辑模式：所有入口统一回到详情页的分区就地编辑。
  if (tab === 'cases') {
    if (item?.id) return openDetail('cases', item.id);
    return openNewCaseDetail();
  }
  if (isOfflineReadonly() && tab !== 'cases') {
    requireOnlineAction();
    return;
  }
  if (tab === 'appeals' && item?.reminder_status) return;
  const editor = state.editing = { tab, item, returnToDetail: false };
  $('drawerTitle').textContent = `${item ? '编辑' : '新增'}${tabMeta[tab]?.label || ''}`;
  $('drawerFoot').innerHTML = `
    <button class="btn" onclick="closeEditor()">取消</button>
    <button class="btn primary" onclick="saveEditor()">保存</button>
  `;
  if (tab === 'todos') {
  } else if (tab === 'hearings') {
    await loadCourts();
  } else if (tab === 'preservations') {
    const [, materials] = await Promise.all([
      loadPreservationTypes(),
      loadPreservationRenewalMaterials(item?.id),
    ]);
    const original = Object.fromEntries(materials.links.map(link => [link.reference_role, {
      value: link.path, name: link.name, exists: link.exists,
    }]));
    editor.renewalMaterials = { ...materials, original, selected: { ...original }, caseId: Number(item?.case_id || 0) };
  } else if (tab === 'appeals') {
    await loadCourts();
  }
  if (state.editing !== editor) return;
  $('drawerBody').innerHTML = editorHtml(tab, item || {});
  attachRelatedCasePicker();
  $('drawerMask').classList.add('show');
  $('drawer').classList.add('show');
  $('drawer').classList.remove('detail-mode');
  $('drawer').classList.add('edit-wide');
  notifyCaseManagerContext(
    item?.title || `${item ? '编辑' : '新增'}${tabMeta[tab]?.label || '记录'}`,
    currentCaseManagerPageLabel()
  );
  return editor;
}
function showIntakeClosePrompt() {
  if ($('intakeClosePrompt')) return;
  const overlay = document.createElement('div');
  overlay.id = 'intakeClosePrompt';
  overlay.className = 'intake-close-overlay';
  overlay.innerHTML = `<div class="intake-close-dialog" role="alertdialog" aria-modal="true" aria-labelledby="intakeCloseTitle" aria-describedby="intakeCloseText"><div class="intake-close-icon" aria-hidden="true">!</div><h3 id="intakeCloseTitle">案件尚未创建</h3><p id="intakeCloseText">关闭后，本次识别结果和未保存的案件信息将丢失。继续填写并保存基础信息，即可创建案件。</p><div class="intake-close-actions"><button class="btn" type="button" data-discard>放弃并关闭</button><button class="btn primary" type="button" data-continue>继续填写</button></div></div>`;
  $('drawer').appendChild(overlay);
  const dismiss = () => { overlay.remove(); $('drawerCloseButton')?.focus(); };
  overlay.querySelector('[data-continue]').onclick = dismiss;
  overlay.querySelector('[data-discard]').onclick = () => { overlay.remove(); closeEditor(true); };
  overlay.addEventListener('keydown', event => { if (event.key === 'Escape') { event.stopPropagation(); dismiss(); } if (event.key === 'Tab') { const buttons = [...overlay.querySelectorAll('button')]; if (event.shiftKey && document.activeElement === buttons[0]) { event.preventDefault(); buttons[1].focus(); } else if (!event.shiftKey && document.activeElement === buttons[1]) { event.preventDefault(); buttons[0].focus(); } } });
  overlay.querySelector('[data-continue]').focus();
}
function closeEditor(discardIntake = false) {
  if (globalThis.judicialConfirmBusy) return toast('正在处理短信，请等待完成');
  const intake = state.editing?.isNew && state.editing?.intake;
  if (!discardIntake && intake && (intake.result || intake.applied || intake.busy)) {
    if (intake.busy) return toast('正在处理识别信息，请等待完成后再关闭');
    showIntakeClosePrompt();
    return;
  }
  caseDetailLoadSequence += 1;
  hideCaseFolderMenu(false, true);
  state.editing?.renewalMaterials?.folderDialog?.close();
  if (state.editing?.renewalPoll) clearInterval(state.editing.renewalPoll);
  ApexCasePicker.closeAll();
  if (state.contractWorkspace?.caseId) {
    return returnToContractCase();
  }
  closeSeriesSide();
  closeOptionManager();
  $('drawerMask').classList.remove('show');
  $('drawer').classList.remove('show');
  $('drawer').classList.remove('detail-mode');
  $('drawer').classList.remove('edit-wide');
  $('drawer').classList.remove('case-research-active');
  setSeriesChildDetailOverlay(false);
  clearContractWorkspaceChrome();
  if (state.editing?.mode === 'detail' && state.editing?.tab === 'cases') forgetOpenCaseDetail();
  state.editing = null;
  resetCaseResearchWorkspace();
  renderCaseResearchFloatHost();
  $('drawerFoot').innerHTML = `
    <button class="btn" onclick="closeEditor()">取消</button>
    <button class="btn primary" onclick="saveEditor()">保存</button>
  `;
  notifyCaseManagerContext(currentCaseManagerPageLabel());
}

function clearContractWorkspaceChrome() {
  clearTimeout(state.contractWorkspace?.previewTimer);
  state.contractWorkspace = null;
  $('drawer')?.classList.remove('contract-workspace-mode');
  if ($('drawerHeadActions')) $('drawerHeadActions').innerHTML = '';
}

async function returnToContractCase() {
  const caseId = Number(state.contractWorkspace?.caseId || 0);
  if (!caseId) return closeEditor();
  clearContractWorkspaceChrome();
  await openDetail('cases', caseId);
}
const MANAGED_OPTION_META = {
  case_type: { label: '案件类型', unit: '个案件' },
  current_stage: { label: '当前阶段', unit: '个案件' },
  opponent: { label: '对方当事人名称', unit: '个案件' },
};
async function openOptionManager(kind) {
  if (isOfflineReadonly()) {
    requireOnlineAction();
    return;
  }
  const meta = MANAGED_OPTION_META[kind];
  if (!meta) return;
  hideLookupResults();
  state.managedOptionKind = kind;
  state.managedOptionQuery = '';
  $('optionManagerTitle').textContent = `管理${meta.label}`;
  $('optionManagerSubtitle').textContent = kind === 'opponent'
    ? '改名会同步更新相关案件；删除会移除相关案件中的该对方当事人记录'
    : '改名会同步更新相关案件；删除会清空相关案件中的该字段';
  $('optionManagerSearch').value = '';
  $('optionManagerSearch').placeholder = `搜索${meta.label}`;
  $('optionManagerList').innerHTML = '<div class="empty">加载中...</div>';
  $('optionManager').classList.add('show');
  $('optionManager').setAttribute('aria-hidden', 'false');
  try {
    const data = await api(`/api/case-manager/managed-options/${kind}`);
    state.managedOptions = data.items || [];
    renderManagedOptions();
    setTimeout(() => $('optionManagerSearch')?.focus(), 0);
  } catch (e) {
    closeOptionManager();
    toast(e.message);
  }
}
function closeOptionManager() {
  const manager = $('optionManager');
  if (!manager) return;
  manager.classList.remove('show');
  manager.setAttribute('aria-hidden', 'true');
  state.managedOptionKind = '';
  state.managedOptions = [];
  state.managedOptionQuery = '';
}
function filterManagedOptions(value) {
  state.managedOptionQuery = String(value || '').trim();
  renderManagedOptions();
}
function renderManagedOptions() {
  const q = state.managedOptionQuery;
  const items = (state.managedOptions || []).filter(item => !q || fuzzyIncludes(item.value, q));
  if (!items.length) {
    $('optionManagerList').innerHTML = `<div class="empty">${q ? '没有匹配结果' : '暂无可管理的数据'}</div>`;
    return;
  }
  $('optionManagerList').innerHTML = items.map((item, index) => `
    <div class="option-manager-row">
      <input class="input" id="managedOptionValue${index}" value="${esc(item.value)}" aria-label="名称" ${item.fixed ? 'readonly' : ''}>
      <span class="option-use-count">${item.fixed ? '固定阶段' : (item.use_count ? `已用于 ${esc(item.use_count)} 个案件` : '尚未使用')}</span>
      <div class="option-row-actions">
        ${item.fixed ? '' : `<button class="btn" type="button" onclick="saveManagedOption(${index})">保存修改</button>
        <button class="btn danger" type="button" onclick="deleteManagedOption(${index})">删除</button>`}
      </div>
    </div>`).join('');
  $('optionManagerList')._visibleItems = items;
}
function updateOpenFormManagedValue(kind, oldValue, newValue) {
  if (!$('drawer')?.classList.contains('show')) return;
  if (kind === 'case_type' || kind === 'current_stage') {
    const input = $('drawerBody')?.querySelector(`[name="${kind}"]`);
    if (input && input.value.trim() === oldValue) {
      input.value = newValue;
      const label = input.querySelector?.('[data-stage-value]');
      if (label) label.textContent = newValue || '选择或创建阶段';
    }
  } else {
    document.querySelectorAll('[data-inline-party-row]').forEach(row => {
      if (row.querySelector('[data-party-group]')?.value === 'client') return;
      const input = row.querySelector('[data-party-name]');
      if (input && input.value.trim() === oldValue) input.value = newValue;
    });
  }
}
async function reloadManagedOptionSources() {
  state.caseStages = [];
  await loadCaseStages();
}
async function saveManagedOption(index) {
  const item = $('optionManagerList')._visibleItems?.[index];
  const input = $(`managedOptionValue${index}`);
  const nextValue = input?.value.trim() || '';
  if (!item || !nextValue) {
    toast('名称不能为空');
    return;
  }
  if (nextValue === item.value) {
    toast('名称未发生变化');
    return;
  }
  const kind = state.managedOptionKind;
  const result = await api(`/api/case-manager/managed-options/${kind}`, {
    method: 'PUT', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ old_value: item.value, new_value: nextValue }),
  });
  updateOpenFormManagedValue(kind, item.value, nextValue);
  await reloadManagedOptionSources();
  toast(`已修改${result.updated ? `，同步更新 ${result.updated} 条记录` : ''}`);
  await openOptionManager(kind);
}
async function deleteManagedOption(index) {
  const item = $('optionManagerList')._visibleItems?.[index];
  if (!item) return;
  const kind = state.managedOptionKind;
  const label = MANAGED_OPTION_META[kind]?.label || '名称';
  const impact = item.use_count
    ? (kind === 'opponent'
      ? `这会从 ${item.use_count} 个案件中移除该对方当事人记录。`
      : `这会清空 ${item.use_count} 个案件中的“${label}”字段。`)
    : '这会将该名称从可选列表中移除。';
  if (!confirm(`确定删除“${item.value}”？\n${impact}\n此操作无法撤销。`)) return;
  const result = await api(`/api/case-manager/managed-options/${kind}`, {
    method: 'DELETE', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ value: item.value }),
  });
  updateOpenFormManagedValue(kind, item.value, '');
  await reloadManagedOptionSources();
  toast(`已删除${result.deleted ? `，更新 ${result.deleted} 条记录` : ''}`);
  await openOptionManager(kind);
}
function editorHtml(tab, item) {
  if (tab === 'todos') return `
    ${reminderNoticeRecognizerHtml('todos')}
    ${formSection('关联案件（可选）', '留空可保存为普通待办事项', `<div class="form-grid">${casePickerField(item)}</div>`)}
    ${formSection('待办事项', '可选择循环频率；提醒会按设定时间显示在案件日历并同步到 iCloud 日历', `<div class="form-grid">
      ${field('todo_title','待办事项', item.todo_title || '', 'full')}
      ${field('remind_at','首次提醒时间', toInputDateTime(item.remind_at), '', 'datetime-local')}
      <div class="field"><label>重复提醒</label><select class="input" name="recurrence">
        ${[['','不重复'],['weekly','每星期'],['semimonthly','每半个月'],['monthly','每月'],['bimonthly','每两个月'],['quarterly','每三个月'],['semiannual','每半年']].map(([value,label]) => `<option value="${value}" ${String(item.recurrence || '') === value ? 'selected' : ''}>${label}</option>`).join('')}
      </select></div>
      ${area('notes','备注', item.notes, 'full tall', 'tall')}
    </div>`)}
  `;
  if (tab === 'hearings') return `
    ${hearingNoticeRecognizerHtml()}
    ${formSection('关联案件', '可搜索并带入既有案件信息', `<div class="form-grid">${casePickerField(item)}</div>`)}
    ${formSection('开庭信息', '时间、地点与案号', `<div class="form-grid">
      ${hearingTypeField(item.reminder_type || '一审开庭')}
      ${field('hearing_at','开庭时间', toInputDateTime(item.hearing_at), '', 'datetime-local')}
      ${field('location','开庭地点', item.location, 'full')}
      ${field('case_no','案号', item.case_no)}
      ${courtField('court','受理机构', item.court)}
      <datalist id="hearingTypeList">${hearingTypeOptions()}</datalist>
      <datalist id="courtList">${courtOptionsHtml()}</datalist>
    </div>`)}
    ${formSection('联系方式', '裁判机关与当事人联系信息', `<div class="form-grid">
      ${area('court_contact','裁判机关经办人联系方式', item.court_contact, 'full tall', 'xlarge')}
      ${area('party_contact','委托方及对方联系方式', item.party_contact, 'full tall', 'tall')}
    </div>`)}
  `;
  if (tab === 'preservations') return `
    ${formSection('关联案件', '可搜索并带入既有案件信息', `<div class="form-grid">${casePickerField(item)}</div>`)}
    ${preservationRenewalEditorHtml(item, state.editing.renewalMaterials)}
    ${preservationNoticeRecognizerHtml()}
    ${preservationEditorGroupsHtml(item)}
  `;
  return `
    ${reminderNoticeRecognizerHtml('appeals')}
    ${formSection('关联案件', '可搜索并带入既有案件信息', `<div class="form-grid">${casePickerField(item)}</div>`)}
    ${formSection('期限信息', '上诉、异议、再审等期限', `<div class="form-grid">
      ${field('appeal_type','类型', item.appeal_type)}
      ${field('start_at','起算时间', dateOnly(item.start_at), '', 'date', `onchange="syncAppealDates('start_at')" oninput="syncAppealDates('start_at')"`) }
      ${field('period_days','期限（天）', item.period_days ?? '', '', 'number', `step="1" min="0" oninput="syncAppealDates('period_days')"`) }
      ${field('deadline_at','截止时间', dateOnly(item.deadline_at), '', 'date', `onchange="syncAppealDates('deadline_at')" oninput="syncAppealDates('deadline_at')"`) }
      ${field('case_no','案号', item.case_no)}
      ${courtField('court','受理机构', item.court)}
      <datalist id="courtList">${courtOptionsHtml()}</datalist>
    </div>`)}
    ${formSection('联系方式', '裁判机关与当事人联系信息', `<div class="form-grid">
      ${area('court_contact','裁判机关经办人联系方式', item.court_contact, 'full tall', 'xlarge')}
      ${area('party_contact','委托方及对方联系方式', item.party_contact, 'full tall', 'tall')}
    </div>`)}
  `;
}

const PRESERVATION_RENEWAL_MATERIALS = {
  preservation_notice: '财产保全情况告知书',
  initial_application: '原财产保全申请书',
};
const PRESERVATION_RENEWAL_BINDING_HINT = '绑定法院告知书或原保全申请书，可使到期前自动生成的续封申请书更准确。';

function canBindPreservationRenewalMaterials() {
  return ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname) && !isOfflineReadonly();
}

async function loadPreservationRenewalMaterials(id) {
  if (!id || !canBindPreservationRenewalMaterials()) return { links: [] };
  try {
    const data = await api(`/api/case-manager/matters/preservations/${id}/local-links`, { bypassOffline: true });
    return { links: (data.items || []).filter(link => Object.hasOwn(PRESERVATION_RENEWAL_MATERIALS, link.reference_role)) };
  } catch (error) {
    return { links: [], error: error.message || '续封参考材料读取失败' };
  }
}

function preservationRenewalEditorHtml(item, { selected = {}, error = '' } = {}) {
  const canBind = canBindPreservationRenewalMaterials();
  const hasMaterials = Object.values(selected).some(link => link.exists);
  return formSection('续封申请书', '到期前 45 天由 AI 生成，存入已绑定的案件文件夹', `
    <div class="preservation-renewal-panel">
      <div class="field">
        <label for="preservationRenewalCourt">原保全法院</label>
        <input class="input" id="preservationRenewalCourt" name="renewal_court" value="${esc(item.renewal_court || '')}" aria-describedby="preservationRenewalCourtHint" placeholder="请输入办理原财产保全的法院" maxlength="120">
        <p class="muted" id="preservationRenewalCourtHint">仲裁案件请填写办理原保全的法院。续封仍向该法院申请。</p>
      </div>
      <div class="preservation-renewal-callout" id="preservationRenewalBindingHint" data-tone="${hasMaterials ? 'neutral' : 'attention'}" role="status">
        <strong>${hasMaterials ? '已绑定续封参考材料' : '建议绑定续封参考材料'}</strong>
        <p>${PRESERVATION_RENEWAL_BINDING_HINT}</p>
      </div>
      ${error ? `<p class="muted" role="status">${esc(error)}。重新编辑可再次读取。</p>` : ''}
      ${canBind ? Object.entries(PRESERVATION_RENEWAL_MATERIALS).map(([role, label]) => {
        return `<div class="field" role="group" aria-labelledby="preservation-material-${role}-label">
          <span class="preservation-renewal-material-label" id="preservation-material-${role}-label">${label}（选填）</span>
          <p class="preservation-renewal-material-name" id="preservation-material-${role}-name" role="status">${esc(preservationRenewalMaterialName(selected[role]))}</p>
          <div class="preservation-renewal-material-actions">
            <button class="btn" type="button" id="preservation-material-${role}" aria-label="从案件文件夹选择${label}" onclick="openPreservationRenewalFilePicker('${role}', this)" ${Number(item.case_id) ? '' : 'disabled'}>从案件文件夹选择</button>
            <button class="btn" type="button" aria-label="从电脑选择${label}" onclick="selectPreservationRenewalMaterial('${role}', this)">从电脑选择</button>
            <button class="btn" type="button" id="preservation-material-${role}-remove" aria-label="移除${label}" onclick="removePreservationRenewalMaterial('${role}', this)" ${selected[role] ? '' : 'hidden'}>移除</button>
          </div>
        </div>`;
      }).join('') + `<p id="preservationRenewalCaseFolderHint" class="muted" ${Number(item.case_id) ? 'hidden' : ''}>选择已建案件后，即可从该案件文件夹挑选材料。</p>` : '<p class="muted">请在本机 Stella 中绑定续封参考材料。</p>'}
    </div>
  `);
}

function preservationRenewalMaterialName(material) {
  if (!material) return '尚未选择文件';
  return material.exists ? material.name : `${material.name}（原文件无法访问，请重新选择）`;
}

function refreshPreservationRenewalMaterials() {
  const draft = state.editing?.renewalMaterials;
  const hint = $('preservationRenewalBindingHint');
  if (!draft || !hint) return;
  const available = Object.entries(draft.selected).filter(([, material]) => material.exists);
  const saved = available.length && available.every(([role, material]) => material === draft.original[role]);
  const title = saved ? '已绑定续封参考材料' : available.length ? '已选择续封参考材料' : '建议绑定续封参考材料';
  hint.dataset.tone = available.length ? 'neutral' : 'attention';
  const heading = hint.querySelector('strong');
  if (heading.textContent !== title) heading.textContent = title;
  const folderHint = $('preservationRenewalCaseFolderHint');
  if (folderHint) folderHint.hidden = Boolean(draft.caseId);
  for (const role of Object.keys(PRESERVATION_RENEWAL_MATERIALS)) {
    const name = $(`preservation-material-${role}-name`);
    if (!name) continue;
    const text = preservationRenewalMaterialName(draft.selected[role]);
    if (name.textContent !== text) name.textContent = text;
    $(`preservation-material-${role}`).disabled = !draft.caseId;
    $(`preservation-material-${role}-remove`).hidden = !draft.selected[role];
  }
}

function syncPreservationRenewalCase(caseId) {
  const editor = state.editing, draft = editor?.renewalMaterials;
  const nextId = Number(caseId || 0);
  if (!draft || nextId === draft.caseId) return;
  draft.folderDialog?.close();
  draft.nativeChoice = null;
  if (nextId && nextId === Number(editor.item?.case_id)) {
    draft.selected = { ...draft.original };
    $('preservationRenewalCourt').value = editor.item.renewal_court || '';
  } else if (draft.caseId) {
    draft.selected = {};
    $('preservationRenewalCourt').value = '';
  }
  draft.caseId = nextId;
  refreshPreservationRenewalMaterials();
}

function removePreservationRenewalMaterial(role, button) {
  const draft = state.editing?.renewalMaterials;
  if (!draft) return;
  delete draft.selected[role];
  refreshPreservationRenewalMaterials();
  const folderButton = $(`preservation-material-${role}`);
  (folderButton.disabled ? button.previousElementSibling : folderButton).focus();
}

async function selectPreservationRenewalMaterial(role, button) {
  const editor = state.editing, draft = editor?.renewalMaterials;
  if (!draft || draft.nativeChoice || editor.saving) return;
  const choice = {};
  draft.nativeChoice = choice;
  button.disabled = true;
  try {
    const selected = await api('/api/case-manager/preservations/renewal-materials/select', { method: 'POST' });
    if (state.editing === editor && draft.nativeChoice === choice && !selected.cancelled && selected.path) {
      draft.selected[role] = { value: selected.path, name: selected.name || selected.path.split(/[\\/]/).at(-1), exists: true };
      refreshPreservationRenewalMaterials();
    }
  } catch (error) {
    if (state.editing === editor && draft.nativeChoice === choice) toast(error.message || '无法选择电脑文件');
  } finally {
    if (draft.nativeChoice === choice) draft.nativeChoice = null;
    button.disabled = false;
  }
}

function openPreservationRenewalFilePicker(role, button) {
  const editor = state.editing, draft = editor?.renewalMaterials;
  const caseId = draft?.caseId;
  if (!caseId || draft.folderDialog || draft.nativeChoice || editor.saving) return;
  const dialog = document.createElement('dialog');
  dialog.className = 'preservation-renewal-picker';
  dialog.setAttribute('aria-labelledby', 'preservationRenewalPickerTitle');
  dialog.innerHTML = `<div class="preservation-renewal-picker-content">
    <header><h2 id="preservationRenewalPickerTitle">选择${PRESERVATION_RENEWAL_MATERIALS[role]}</h2><button class="btn" type="button" autofocus>取消</button></header>
    <p class="preservation-renewal-picker-error" role="alert" hidden></p>
    <iframe title="浏览案件文件夹"></iframe>
  </div>`;
  const frame = dialog.querySelector('iframe'), feedback = dialog.querySelector('[role="alert"]');
  const post = data => frame.contentWindow?.postMessage({ version: 1, caseId, ...data }, location.origin);
  const sameCase = () => state.editing === editor && draft.caseId === caseId;
  const syncVisibility = () => post({ type: 'apex:workflow-visibility', active: dialog.open && window.ApexLifecycle?.active !== false });
  const stopVisibility = window.ApexLifecycle?.onChange(syncVisibility);
  const receive = event => {
    const data = event.data;
    if (!dialog.open || !sameCase() || event.origin !== location.origin || event.source !== frame.contentWindow ||
        data?.version !== 1 || Number(data.caseId) !== caseId) return;
    if (data.type === 'apex:workflow-picker-ready') {
      post({ type: 'apex:workflow-status', statuses: {}, categories: [{ code: role, name: '关联所选材料' }], allowFolders: false, allowMultiple: false, singleSelection: true, eventSource: true });
      post({ type: 'theme', dark: document.documentElement.classList.contains('dark-mode') });
      syncVisibility();
      return;
    }
    if (data.type !== 'apex:workflow-assign' || data.itemCode !== role || !Array.isArray(data.paths)) return;
    const path = data.paths[0];
    if (data.paths.length !== 1 || typeof path !== 'string' || data.items?.some(item => item.is_directory) ||
        !/\.(docx?|pdf|txt|png|jpe?g|webp)$/i.test(path)) {
      feedback.textContent = '请选择一份 Word、PDF、文本或图片文件。';
      feedback.hidden = false;
      return;
    }
    draft.selected[role] = { value: { case_relative_path: path }, name: path.split(/[\\/]/).at(-1), exists: true };
    refreshPreservationRenewalMaterials();
    dialog.close();
  };
  window.addEventListener('message', receive);
  dialog.addEventListener('close', () => {
    window.removeEventListener('message', receive);
    stopVisibility?.();
    dialog.remove();
    if (draft.folderDialog === dialog) draft.folderDialog = null;
    if (sameCase() && button.isConnected) button.focus({ preventScroll: true });
  }, { once: true });
  dialog.querySelector('button').onclick = () => dialog.close();
  draft.folderDialog = dialog;
  document.body.append(dialog);
  dialog.showModal();
  frame.src = `/case-files?case_id=${caseId}&workflow_picker=1`;
}

function preservationEditorItems(item = {}) {
  const groups = Array.isArray(item.items) && item.items.length ? item.items
    : Array.isArray(item.preservations) && item.preservations.length ? item.preservations
      : [item];
  return groups.map(group => ({...group}));
}
function preservationEditorGroupsHtml(item = {}) {
  const groups = preservationEditorItems(item);
  return formSection('财产保全信息', '每项银行账户、房产、股权等保全财产分别记录，可继续添加', `
    <div id="preservationGroups" class="preservation-groups">
      ${groups.map((group, index) => preservationGroupHtml(group, index)).join('')}
    </div>
    <button class="btn preservation-add-group" type="button" onclick="addPreservationGroup()">＋ 添加一组保全信息</button>
  `);
}
function preservationGroupHtml(group = {}, index = 0) {
  return `<article class="preservation-group-card" data-preservation-group>
    <div class="preservation-group-head"><strong>第 ${index + 1} 组保全信息</strong><button class="btn preservation-remove-group" type="button" onclick="removePreservationGroup(this)">移除本组</button></div>
    <div class="form-grid">
      ${preservationTypeField(group.preservation_type || '')}
      ${field('start_at','起算时间', dateOnly(group.start_at), '', 'date', `onchange="syncPreservationGroupDates('start_at', this)" oninput="syncPreservationGroupDates('start_at', this)"`) }
      ${field('deadline_at','截止时间', dateOnly(group.deadline_at), '', 'date', `onchange="syncPreservationGroupDates('deadline_at', this)" oninput="syncPreservationGroupDates('deadline_at', this)"`) }
      ${field('period_years','期限（年）', group.period_years ?? '', '', 'number', `step="0.01" min="0" oninput="syncPreservationGroupDates('period_years', this)"`) }
      ${area('asset_content','保全财产内容', group.asset_content, 'full tall', 'tall')}
      ${area('notes','保全情况 / 备注', group.notes, 'full tall', 'tall')}
    </div>
  </article>`;
}
function refreshPreservationGroupHeadings() {
  document.querySelectorAll('[data-preservation-group]').forEach((group, index) => {
    const title = group.querySelector('.preservation-group-head strong');
    if (title) title.textContent = `第 ${index + 1} 组保全信息`;
  });
}
function addPreservationGroup(group = {}) {
  const box = $('preservationGroups');
  if (!box) return;
  box.insertAdjacentHTML('beforeend', preservationGroupHtml(group, box.querySelectorAll('[data-preservation-group]').length));
  refreshPreservationGroupHeadings();
}
function removePreservationGroup(button) {
  const box = $('preservationGroups');
  const groups = box?.querySelectorAll('[data-preservation-group]') || [];
  if (groups.length <= 1) return toast('至少保留一组财产保全信息');
  button.closest('[data-preservation-group]')?.remove();
  refreshPreservationGroupHeadings();
}
function collectPreservationGroups() {
  return [...document.querySelectorAll('[data-preservation-group]')].map(group => {
    const value = name => group.querySelector(`[name="${name}"]`)?.value?.trim() || '';
    const years = value('period_years');
    return {
      preservation_type: value('preservation_type'),
      start_at: value('start_at'),
      deadline_at: value('deadline_at'),
      period_years: years === '' ? null : Number(years),
      asset_content: value('asset_content'),
      notes: value('notes'),
    };
  }).filter(group => Object.values(group).some(value => value !== '' && value !== null));
}
function contactEditorHtml(item, options = {}) {
  const groups = parseContactGroups(item);
  const displayColumns = options.includeDisplayColumns === false ? [] : seriesDetailContactDisplayColumns();
  const selection = normalizeDetailContactSelection(item.detail_contact_selection);
  // Legacy main-table contacts are visible in the detail view too. Import them
  // into this editor only; the existing save path persists rows and selections.
  const mappedContacts = (item._seriesDetailMappedContacts || []).filter(contactGroupHasData);
  groups.litigation = [...mappedContacts, ...(groups.litigation || [])];
  mappedContacts.forEach(group => {
    if (displayColumns.some(column => column.key === group.sourceKey)
      && !Object.prototype.hasOwnProperty.call(selection, group.sourceKey)) {
      selection[group.sourceKey] = [contactGroupId(group)];
    }
  });
  const contactGroups = Object.values(groups).flat().filter(contactGroupHasData);
  const defaultGroupId = contactGroups.length === 1 ? contactGroupId(contactGroups[0]) : '';
  return contactTableHtml(groups, item, {
    editable: true,
    includeMemo: options.includeMemo !== false,
    displayColumns,
    selection,
    defaultGroupId,
    publicEditor: Boolean(options.publicEditor),
  });
}
const CONTACT_CATEGORIES = [
  { key: 'litigation', label: '联调/诉讼/仲裁阶段', target: 'court' },
  { key: 'enforcement', label: '执行及执异阶段', target: 'court' },
  { key: 'retrial', label: '再审审查及再审阶段', target: 'court' },
  { key: 'investigation', label: '调查取证及其他', target: 'court' },
  { key: 'client', label: '委托方', target: 'party' },
  { key: 'opponent', label: '对方及其他方当事人', target: 'party' },
];
function emptyContactGroup(notes = '') {
  return { groupId: '', roleType: '联系人', name: '', department: '', organization: '', phone: '', email: '', notes, pinned: false, order: null };
}
function newContactGroupId() {
  const random = Math.random().toString(36).slice(2, 9);
  return `contact_${Date.now().toString(36)}_${random}`;
}
function contactGroupId(group = {}) {
  return String(group.groupId || group.id || '').trim();
}
function fallbackContactGroupId(categoryKey, index, group = {}) {
  const source = [categoryKey, index, group.roleType, group.name, group.phone, group.email, group.notes].join('|');
  let hash = 0;
  for (const char of source) hash = ((hash << 5) - hash + char.charCodeAt(0)) | 0;
  return `contact_${categoryKey}_${Math.abs(hash).toString(36)}`;
}
function contactGroupHasData(group = {}) {
  return ['name', 'department', 'organization', 'phone', 'email', 'notes'].some(key => String(group[key] || '').trim());
}
function parseStructuredContactText(value, allowedKeys) {
  const result = Object.fromEntries(allowedKeys.map(key => [key, []]));
  const labelToKey = {
    ...Object.fromEntries(CONTACT_CATEGORIES.map(category => [category.label, category.key])),
    '执行执异阶段': 'enforcement',
    '执行异议阶段': 'enforcement',
  };
  const headingPattern = /【(联调\/诉讼\/仲裁阶段|执行及执异阶段|执行执异阶段|执行异议阶段|再审审查及再审阶段|调查取证及其他|委托方|对方及其他方当事人)】/g;
  const text = String(value || '');
  const matches = [...text.matchAll(headingPattern)];
  matches.forEach((match, index) => {
    const key = labelToKey[match[1]];
    if (!result[key]) return;
    const start = match.index + match[0].length;
    const end = matches[index + 1]?.index ?? text.length;
    const section = text.slice(start, end).trim();
    const chunks = section.split(/\n?【联系人组】\n?/).map(part => part.trim()).filter(Boolean);
    result[key] = chunks.map(chunk => {
      const fields = emptyContactGroup();
      const lines = chunk.split('\n');
      const loose = [];
      let legacyContact = '';
      let legacyHandler = '';
      lines.forEach(line => {
        const field = line.match(/^(组ID|身份|姓名|联系人|承办人姓名|电话|邮箱|备注|部门职务|部门\/职务|单位|置顶|排序)：(.*)$/);
        if (!field) { if (line.trim()) loose.push(line.trim()); return; }
        const value = field[2].trim();
        if (field[1] === '组ID') fields.groupId = value;
        else if (field[1] === '身份') fields.roleType = value === '承办人' ? '承办人' : '联系人';
        else if (field[1] === '姓名') fields.name = value;
        else if (field[1] === '联系人') legacyContact = value;
        else if (field[1] === '承办人姓名') legacyHandler = value;
        else if (field[1] === '部门职务' || field[1] === '部门/职务') fields.department = value;
        else if (field[1] === '单位') fields.organization = value;
        else if (field[1] === '置顶') fields.pinned = ['是', '1', 'true', 'yes'].includes(value.toLowerCase());
        else if (field[1] === '排序') { const order = Number(value); if (Number.isFinite(order)) fields.order = order; }
        else fields[{ '电话': 'phone', '邮箱': 'email', '备注': 'notes' }[field[1]]] = value;
      });
      if (!fields.name) {
        fields.roleType = legacyHandler ? '承办人' : '联系人';
        fields.name = legacyHandler || legacyContact;
        if (legacyHandler && legacyContact) loose.unshift(`联系人：${legacyContact}`);
      }
      if (loose.length) fields.notes = [fields.notes, ...loose].filter(Boolean).join('\n');
      return fields;
    });
  });
  return result;
}
function parseContactGroups(item) {
  const court = parseStructuredContactText(item.court_contact, ['litigation', 'enforcement', 'retrial', 'investigation']);
  const party = parseStructuredContactText(item.party_contact, ['client', 'opponent']);
  const hasStructuredCourt = Object.values(court).some(items => items.length);
  const hasStructuredParty = Object.values(party).some(items => items.length);
  if (!hasStructuredCourt && String(item.court_contact || '').trim()) {
    const legacy = classifyCourtContact(item.court_contact);
    court.litigation = [emptyContactGroup(legacy.judicial.join('\n\n'))];
    court.enforcement = [emptyContactGroup(legacy.enforcement.join('\n\n'))];
    court.investigation = [emptyContactGroup([...legacy.investigation, ...legacy.other].join('\n\n'))];
  }
  if (!hasStructuredParty && String(item.party_contact || '').trim()) party.client = [emptyContactGroup(item.party_contact.trim())];
  const merged = { ...court, ...party };
  CONTACT_CATEGORIES.forEach(category => {
    merged[category.key] = (merged[category.key] || []).filter(contactGroupHasData).map((group, index) => ({
      ...group,
      groupId: contactGroupId(group) || fallbackContactGroupId(category.key, index, group),
    }));
    if (!merged[category.key].length) merged[category.key] = [emptyContactGroup()];
  });
  return merged;
}
function normalizeDetailContactSelection(value) {
  if (typeof value === 'string') {
    try { value = JSON.parse(value || '{}'); } catch (_) { value = {}; }
  }
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
  return Object.fromEntries(Object.entries(value).map(([key, ids]) => {
    const values = Array.isArray(ids) ? ids : [ids];
    return [key, values.map(item => String(item || '').trim()).filter(Boolean)];
  }).filter(([key]) => String(key || '').trim()));
}
function seriesDetailContactDisplayColumns(seriesData = state.seriesWorkspace) {
  if (!Number(state.editing?.seriesDetailMappingSeriesId || 0)) return [];
  return seriesDetailMappings(seriesData).filter(mapping => mapping.target_key === 'contacts').map(mapping => {
    const column = seriesDetailMappingColumn(mapping.source_key, seriesData);
    return { key: mapping.source_key, label: column?.label || mapping.source_key };
  });
}
function contactGroupDisplayChecked(selection, columnKey, groupId, defaultGroupId) {
  const ids = selection[columnKey];
  return ids ? ids.includes(groupId) : groupId === defaultGroupId;
}
function contactDisplayOptionsHtml(group, options = {}) {
  const displayColumns = options.displayColumns || [];
  if (!displayColumns.length || (!contactGroupHasData(group) && !group.showDisplayOptions)) return '';
  const groupId = contactGroupId(group) || newContactGroupId();
  return `<div class="contact-display-options"><span>主表显示：</span>${displayColumns.map(column => {
    const checked = contactGroupDisplayChecked(options.selection || {}, column.key, groupId, options.defaultGroupId);
    return `<label title="在主表“${esc(column.label)}”列显示本联系人组"><input type="checkbox" data-contact-display-column="${esc(column.key)}" data-contact-group-id="${esc(groupId)}" ${checked ? 'checked' : ''}>${esc(column.label)}</label>`;
  }).join('')}</div>`;
}
function contactSmartAddHtml() {
  return `<div class="contact-smart-add">
    <span class="contact-smart-icon">${contactSparkIcon()}</span>
    <span class="contact-smart-label">智能录入</span>
    <div class="contact-smart-field">
      <textarea class="input" rows="2" data-contact-smart-input placeholder="粘贴姓名、部门、电话等信息，AI 自动整理为表格；Shift+Enter 换行" aria-label="粘贴整段联系人信息" autocomplete="off" onkeydown="handleContactSmartKey(event)"></textarea>
      <button class="btn primary" type="button" onclick="aiAddContactRow(this.closest('.contact-smart-field').querySelector('[data-contact-smart-input]'))">AI 分列并添加</button>
    </div>
  </div>`;
}
function contactEditorRowHtml(row) {
  const group = row.group || {};
  const category = row.category || CONTACT_CATEGORIES[0];
  const groupId = contactGroupId(group) || newContactGroupId();
  const pinned = Boolean(row.pinned);
  const notesRows = Math.max(1, String(group.notes || '').split('\n').length);
  return `<tr class="contact-row contact-edit-row${pinned ? ' is-pinned' : ''}" data-contact-row data-contact-category="${esc(category.key)}" data-contact-group-id="${esc(groupId)}" data-pinned="${pinned}">
    <td class="contact-col-pin"><div class="contact-row-tools"><button class="btn contact-edit-drag-handle" type="button" draggable="false" aria-label="拖动排序" title="按住并拖动调整顺序" onpointerdown="contactRowPointerDown(event)">${contactGripIcon()}</button><button class="btn contact-pin-btn${pinned ? ' is-pinned' : ''}" type="button" aria-pressed="${pinned}" aria-label="${pinned ? '取消置顶' : '置顶联系人'}" title="${pinned ? '取消置顶' : '置顶联系人'}" onclick="toggleContactPin(this)">${contactPinIcon()}</button></div></td>
    <td class="contact-col-category"><select class="input contact-category-select" name="contact_category" aria-label="联系方式分类" title="${esc(contactCategoryDisplayLabel(category))}" onchange="changeContactRowCategory(this)">${CONTACT_CATEGORIES.map(item => `<option value="${item.key}"${item.key === category.key ? ' selected' : ''}>${esc(item.label)}</option>`).join('')}</select></td>
    <td class="contact-col-name"><div class="contact-name-cell"><select class="input contact-role-select" name="contact_role_type" aria-label="身份"><option value="联系人"${group.roleType !== '承办人' ? ' selected' : ''}>联系人</option><option value="承办人"${group.roleType === '承办人' ? ' selected' : ''}>承办人</option></select><input class="input" name="contact_name" value="${esc(group.name || '')}" placeholder="姓名" aria-label="联系人姓名" autocomplete="off"></div></td>
    <td class="contact-col-phone"><input class="input" name="contact_phone" type="tel" value="${esc(group.phone || '')}" placeholder="电话" aria-label="电话" autocomplete="off"></td>
    <td class="contact-col-dept"><input class="input" name="contact_department" value="${esc(group.department || '')}" placeholder="审级 / 部门 / 岗位" aria-label="审级、程序、部门或岗位" autocomplete="off"></td>
    <td class="contact-col-org"><div class="lookup-field"><input class="input contact-org-input" name="contact_organization" value="${esc(group.organization || '')}" placeholder="搜索或输入单位" aria-label="单位" autocomplete="off" oninput="lookupContactOrganizations(this)" onfocus="lookupContactOrganizations(this)"><div class="lookup-results court-lookup-results"></div></div></td>
    <td class="contact-col-email"><input class="input" name="contact_email" type="email" value="${esc(group.email || '')}" placeholder="邮箱" aria-label="邮箱" autocomplete="off"></td>
    <td class="contact-col-notes"><textarea class="input contact-edit-inline contact-notes-input" name="contact_notes" rows="${notesRows}" placeholder="备注" aria-label="备注" title="${esc(group.notes || '')}" oninput="resizeContactNote(this)">${esc(group.notes || '')}</textarea></td>
    <td class="contact-col-actions"><div class="contact-row-actions"><button class="btn contact-icon-btn contact-ai-btn" type="button" aria-label="AI 智能分列本行信息" title="AI 智能分列本行信息" onclick="aiSplitContactRow(this)">${contactSparkIcon()}<span>AI 分列</span></button><button class="btn contact-icon-btn contact-sync-btn contact-sync-icon" type="button" aria-label="同步通讯录" title="同步到 iCloud 通讯录" onclick="syncContactToICloud(this)">${contactSyncIcon()}</button><button class="btn contact-icon-btn contact-row-remove" type="button" title="删除联系人" aria-label="删除联系人" onclick="removeContactRow(this)">${contactCloseIcon()}</button></div></td>
  </tr>`;
}
function resizeContactNote(textarea) {
  textarea.style.height = 'auto';
  const cap = Infinity;
  const height = Math.min(cap, Math.max(22, textarea.scrollHeight));
  textarea.style.setProperty('height', `${height}px`, 'important');
}
function contactEditorRows(hub) {
  return [...(hub?.querySelectorAll('[data-contact-rows] > .contact-row') || [])];
}
function contactRowIsBlank(row) {
  return [...row.querySelectorAll('input[name], textarea[name]')]
    .filter(input => !['contact_category', 'contact_role_type'].includes(input.name))
    .every(input => !String(input.value || '').trim());
}
function contactEditorBlankRow() {
  return contactEditorRowHtml({ group: { ...emptyContactGroup(), groupId: newContactGroupId() }, category: CONTACT_CATEGORIES[0], pinned: false });
}
function updateContactTableCount(hub) {
  if (!hub) return;
  const rows = contactEditorRows(hub);
  const search = hub.querySelector('[data-contact-search]');
  const query = String(search?.value || '').trim();
  const visible = rows.filter(row => !row.classList.contains('is-filtered-out')).length;
  const count = hub.querySelector('[data-contact-count]');
  if (count) count.textContent = query ? `显示 ${visible} / 共 ${rows.length} 条联系记录` : `共 ${rows.length} 条联系记录`;
  const noMatch = hub.querySelector('[data-contact-no-match]');
  if (noMatch) noMatch.hidden = !query || visible > 0;
  hub.classList.toggle('is-filtering', Boolean(query));
}
function scrollContactTable(button) {
  const hub = button?.closest?.('[data-contact-hub]');
  const wrap = hub?.querySelector('.contact-table-wrap');
  if (!wrap) return;
  wrap.scrollBy({ left: Math.max(240, Math.round(wrap.clientWidth * .72)), behavior: 'smooth' });
}
function updateContactTableHeight(hub) {
  const wrap = hub?.querySelector('.contact-table-wrap');
  const toggle = hub?.querySelector('[data-contact-expand]');
  if (!wrap || !toggle) return;
  const rows = contactEditorRows(hub).filter(row => !row.classList.contains('is-filtered-out'));
  toggle.hidden = rows.length <= 3;
  const collapsed = rows.length > 3 && toggle.getAttribute('aria-expanded') !== 'true';
  wrap.classList.toggle('contact-table-collapsed', collapsed);
  if (collapsed && rows[2].getBoundingClientRect().height) {
    const chrome = Math.max(2, wrap.offsetHeight - wrap.clientHeight);
    const height = Math.ceil(rows[2].getBoundingClientRect().bottom - wrap.getBoundingClientRect().top + wrap.scrollTop + chrome);
    wrap.style.maxHeight = `${height}px`;
  } else wrap.style.removeProperty('max-height');
}
function toggleContactTable(button) {
  const expanded = button.getAttribute('aria-expanded') !== 'true';
  button.setAttribute('aria-expanded', String(expanded));
  button.textContent = expanded ? '收起列表' : '展开全部';
  updateContactTableHeight(button.closest('[data-contact-hub]'));
}
function updateContactScrollHints(root = document) {
  root?.querySelectorAll?.('[data-contact-hub]').forEach(hub => {
    const wrap = hub.querySelector('.contact-table-wrap');
    const hint = hub.querySelector('[data-contact-scroll-hint]');
    if (!wrap || !hint) return;
    updateContactTableHeight(hub);
    const atEnd = wrap.scrollWidth <= wrap.clientWidth + 2 || wrap.scrollLeft + wrap.clientWidth >= wrap.scrollWidth - 2;
    hint.hidden = atEnd;
    wrap.classList.toggle('is-at-end', atEnd);
  });
}
if (!window.__contactScrollHintBound) {
  window.__contactScrollHintBound = true;
  let contactHintTimer = 0;
  document.addEventListener('scroll', event => {
    const wrap = event.target?.closest?.('.contact-table-wrap');
    if (!wrap) return;
    const hint = wrap.closest('[data-contact-hub]')?.querySelector('[data-contact-scroll-hint]');
    const atEnd = wrap.scrollWidth <= wrap.clientWidth + 2 || wrap.scrollLeft + wrap.clientWidth >= wrap.scrollWidth - 2;
    if (hint) hint.hidden = atEnd;
    wrap.classList.toggle('is-at-end', atEnd);
  }, true);
  document.addEventListener('toggle', event => {
    const hub = event.target?.closest?.('[data-contact-hub]');
    if (hub) requestAnimationFrame(() => updateContactTableHeight(hub));
  }, true);
  window.addEventListener('resize', () => {
    clearTimeout(contactHintTimer);
    contactHintTimer = setTimeout(() => updateContactScrollHints(document), 160);
  });
  if (window.MutationObserver) {
    const contactHintObserver = new MutationObserver(() => {
      clearTimeout(contactHintTimer);
      contactHintTimer = setTimeout(() => updateContactScrollHints(document), 120);
    });
    contactHintObserver.observe(document.body, { childList: true, subtree: true });
  }
}
function filterContactTable(input) {
  const hub = input?.closest?.('[data-contact-hub]');
  if (!hub) return;
  const query = String(input.value || '').trim().toLowerCase();
  const rows = contactEditorRows(hub);
  let visible = 0;
  rows.forEach(row => {
    const editableText = row.classList.contains('contact-edit-row')
      ? [...row.querySelectorAll('input[name], textarea[name], select[name]')].map(field => field.value).join(' ')
      : '';
    const text = `${row.innerText || row.textContent || ''} ${editableText}`.toLowerCase();
    const matched = !query || text.includes(query);
    row.classList.toggle('is-filtered-out', !matched);
    if (matched) visible += 1;
  });
  const count = hub.querySelector('[data-contact-count]');
  if (count) count.textContent = query ? `显示 ${visible} / 共 ${rows.length} 条联系记录` : `共 ${rows.length} 条联系记录`;
  const noMatch = hub.querySelector('[data-contact-no-match]');
  if (noMatch) noMatch.hidden = !query || visible > 0;
  hub.classList.toggle('is-filtering', Boolean(query));
  updateContactTableHeight(hub);
}
function handleContactSearchKey(event) {
  if (event.key !== 'Escape') return;
  event.preventDefault();
  event.currentTarget.value = '';
  filterContactTable(event.currentTarget);
  event.currentTarget.blur();
}
function changeContactRowCategory(select) {
  const row = select.closest('.contact-row');
  if (row) row.dataset.contactCategory = select.value;
}
function appendContactEditorRow(tbody, html) {
  const template = document.createElement('tbody');
  template.innerHTML = html;
  const row = template.firstElementChild;
  if (!row) return null;
  const noMatch = tbody.querySelector('[data-contact-no-match]');
  tbody.insertBefore(row, noMatch || null);
  return row;
}
function fillContactRow(row, contact = {}, replace = false) {
  if (!row) return;
  const fields = {
    contact_name: contact.name,
    contact_department: contact.department,
    contact_organization: contact.organization,
    contact_phone: contact.phone,
    contact_email: contact.email,
    contact_notes: contact.notes,
  };
  Object.entries(fields).forEach(([name, value]) => {
    const text = String(value || '').trim();
    if (!text && !replace) return;
    const input = row.querySelector(`[name=${name}]`);
    if (!input) return;
    input.value = text;
    if (input.tagName === 'TEXTAREA') resizeContactNote(input);
  });
  if (contact.roleType === '承办人' || contact.roleType === '联系人') {
    const role = row.querySelector('[name=contact_role_type]');
    if (role) role.value = contact.roleType;
  }
}
function addContactRow(trigger, prefill = null, categoryKey = 'litigation') {
  const hub = trigger?.closest?.('[data-contact-hub]') || document.querySelector('[data-contact-hub]');
  const tbody = hub?.querySelector('[data-contact-rows]');
  if (!tbody) return;
  contactEditorRows(hub).forEach(row => { if (contactRowIsBlank(row)) row.remove(); });
  const category = CONTACT_CATEGORIES.find(item => item.key === categoryKey) || CONTACT_CATEGORIES[0];
  const group = { ...emptyContactGroup(), groupId: newContactGroupId(), ...(prefill || {}) };
  group.groupId = contactGroupId(prefill || {}) || group.groupId;
  const row = appendContactEditorRow(tbody, contactEditorRowHtml({ group, category, pinned: false }));
  if (!row) return;
  if (prefill) fillContactRow(row, prefill);
  const search = hub.querySelector('[data-contact-search]');
  if (search?.value) { search.value = ''; filterContactTable(search); }
  else updateContactTableCount(hub);
  row.querySelector('[name=contact_name]')?.focus();
  row.scrollIntoView({ block: 'nearest' });
}
function removeContactRow(button) {
  const row = button?.closest?.('.contact-row');
  const hub = row?.closest?.('[data-contact-hub]');
  const tbody = row?.parentElement;
  if (!row || !hub || !tbody) return;
  row.remove();
  if (!contactEditorRows(hub).length) appendContactEditorRow(tbody, contactEditorBlankRow());
  const search = hub.querySelector('[data-contact-search]');
  if (search?.value) filterContactTable(search);
  else updateContactTableCount(hub);
}
function moveContactRowElement(row, beforeNode) {
  const tbody = row.parentElement;
  if (!tbody || beforeNode === row) return;
  const before = captureApexReorderRects(tbody, ':scope > .contact-row');
  tbody.insertBefore(row, beforeNode);
  animateApexReorder(tbody, before);
}
function toggleContactPin(button) {
  const row = button?.closest?.('.contact-row');
  const tbody = row?.parentElement;
  if (!row || !tbody) return;
  const nextPinned = row.dataset.pinned !== 'true';
  const rows = contactEditorRows(row.closest('[data-contact-hub]'));
  if (nextPinned) {
    const first = rows.find(item => item !== row);
    moveContactRowElement(row, first || null);
  } else {
    const firstUnpinned = rows.find(item => item !== row && item.dataset.pinned !== 'true');
    moveContactRowElement(row, firstUnpinned || null);
  }
  row.dataset.pinned = String(nextPinned);
  row.classList.toggle('is-pinned', nextPinned);
  button.setAttribute('aria-pressed', String(nextPinned));
  button.classList.toggle('is-pinned', nextPinned);
  const label = nextPinned ? '取消置顶' : '置顶联系人';
  button.title = label;
  button.setAttribute('aria-label', label);
  markApexReorderCommitted(row);
}
let contactRowDrag = null;
function contactRowPointerDown(event) {
  if (event.button !== 0 || contactRowDrag) return;
  const handle = event.currentTarget;
  const row = handle?.closest?.('.contact-row');
  if (!row) return;
  event.preventDefault();
  event.stopPropagation();
  const pointerId = event.pointerId;
  const startX = event.clientX;
  const startY = event.clientY;
  const hub = row.closest('[data-contact-hub]');
  const drag = { handle, row, pointerId, startX, startY, active: false, moved: false };
  contactRowDrag = drag;
  const finish = endEvent => {
    if (!contactRowDrag || endEvent.pointerId !== pointerId) return;
    document.removeEventListener('pointermove', move, true);
    document.removeEventListener('pointerup', finish, true);
    document.removeEventListener('pointercancel', finish, true);
    const moved = drag.moved;
    row.classList.remove('dragging');
    hub?.querySelector('.contact-table')?.classList.remove('contact-row-dragging');
    if (moved) markApexReorderCommitted(row);
    contactRowDrag = null;
  };
  const move = moveEvent => {
    if (!contactRowDrag || moveEvent.pointerId !== pointerId) return;
    const distance = Math.hypot(moveEvent.clientX - startX, moveEvent.clientY - startY);
    if (!drag.active) {
      if (distance < 4) return;
      if (hub?.querySelector('.contact-row.is-filtered-out')) { toast('请先清空搜索再调整联系人顺序'); finish(moveEvent); return; }
      drag.active = true;
      row.classList.add('dragging');
      hub?.querySelector('.contact-table')?.classList.add('contact-row-dragging');
    }
    moveEvent.preventDefault();
    const tbody = row.parentElement;
    const pinned = row.dataset.pinned === 'true';
    const candidates = contactEditorRows(hub).filter(item => item !== row && (item.dataset.pinned === 'true') === pinned);
    if (!candidates.length) return;
    const y = moveEvent.clientY;
    let target = null;
    let insertBefore = false;
    let best = Infinity;
    candidates.forEach(item => {
      const box = item.getBoundingClientRect();
      const middle = box.top + box.height / 2;
      const distanceToMiddle = Math.abs(y - middle);
      if (distanceToMiddle < best) { best = distanceToMiddle; target = item; insertBefore = y < middle; }
    });
    if (!target) return;
    const firstBox = candidates[0].getBoundingClientRect();
    const lastBox = candidates[candidates.length - 1].getBoundingClientRect();
    if (y < firstBox.top) { target = candidates[0]; insertBefore = true; }
    else if (y > lastBox.bottom) { target = candidates[candidates.length - 1]; insertBefore = false; }
    const reference = insertBefore ? target : target.nextElementSibling;
    if (reference === row || row.nextElementSibling === reference) return;
    moveContactRowElement(row, reference);
    drag.moved = true;
  };
  document.addEventListener('pointermove', move, true);
  document.addEventListener('pointerup', finish, true);
  document.addEventListener('pointercancel', finish, true);
  handle.setPointerCapture?.(pointerId);
}
async function contactSplitRequest(text) {
  return api('/api/case-manager/contacts/ai-split', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  });
}
function contactSplitRows(result) {
  const rows = Array.isArray(result.contacts) ? result.contacts : [result.contact];
  return rows.filter(row => row && ['name', 'department', 'organization', 'phone', 'email', 'notes'].some(key => String(row[key] || '').trim()));
}
function previewContactSplit(text, initialResult) {
  return new Promise(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'court-link-modal contact-split-modal show';
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.setAttribute('aria-label', '智能分列预览');
    document.body.appendChild(overlay);
    let result = initialResult, busy = false;
    const finish = value => { document.removeEventListener('keydown', onKey); overlay.remove(); resolve(value); };
    const onKey = event => { if (event.key === 'Escape' && !busy) finish(null); };
    document.addEventListener('keydown', onKey);
    const render = () => {
      const rows = contactSplitRows(result).map(row => ({...row}));
      result = {...result, contacts: rows};
      const labels = [['name','联系人'],['phone','电话'],['department','审级 / 部门 / 岗位'],['organization','单位'],['email','邮箱'],['notes','备注']];
      overlay.innerHTML = `<section class="court-link-dialog court-case-detail-dialog contact-preview-dialog"><div class="court-link-head"><strong>智能分列预览</strong></div><div class="contact-preview-source"><strong>识别原文</strong><div tabindex="0">${esc(text)}</div></div><div class="contact-preview-hint">请核对并修改识别结果，确认后才会录入。重新识别会替换当前预览修改。${result.warning ? `<p>${esc(result.warning)}</p>` : ''}</div><div class="contact-preview-results">${rows.map((row, i) => `<section class="contact-preview-row"><strong>第 ${i+1} 行</strong><div class="contact-preview-grid">${labels.map(([key,label]) => `<label class="${key === 'notes' ? 'contact-preview-notes' : ''}"><span>${label}</span><textarea class="input" rows="${key === 'notes' ? '3' : '1'}" data-preview-row="${i}" data-preview-field="${key}" aria-label="第 ${i+1} 行 ${label}">${esc(row[key] || '')}</textarea></label>`).join('')}</div></section>`).join('') || '<p>未识别到联系人，请重新识别或取消。</p>'}</div><div class="contact-preview-footer"><p data-preview-error role="status"></p><div><button class="btn" data-cancel>撤销此次分列</button><button class="btn" data-retry>AI 重新识别</button><button class="btn primary" data-confirm ${rows.length ? '' : 'disabled'}>确认录入</button></div></div></section>`;
      overlay.querySelectorAll('[data-preview-field]').forEach(input => input.addEventListener('input', () => {
        rows[Number(input.dataset.previewRow)][input.dataset.previewField] = input.value;
      }));
      overlay.querySelector('[data-cancel]').onclick = () => finish(null);
      overlay.querySelector('[data-confirm]').onclick = () => finish(result);
      overlay.querySelector('[data-retry]').onclick = async () => {
        busy = true;
        overlay.querySelectorAll('button').forEach(button => button.disabled = true);
        overlay.querySelector('[data-preview-error]').textContent = '正在重新识别…';
        try { result = await contactSplitRequest(text); render(); }
        catch (error) { render(); overlay.querySelector('[data-preview-error]').textContent = error.message || '重新识别失败，请重试'; }
        finally { busy = false; }
      };
    };
    render();
    overlay.querySelector('[data-cancel]').focus();
  });
}
function insertSplitContactRows(row, contacts) {
  // Preserve the edited row's identity, category, pin and position; new rows follow it.
  fillContactRow(row, contacts[0], true);
  const hub = row.closest('[data-contact-hub]');
  const category = CONTACT_CATEGORIES.find(item => item.key === row.querySelector('[name=contact_category]')?.value) || CONTACT_CATEGORIES[0];
  const pinned = row.dataset.pinned === 'true';
  const roleType = row.querySelector('[name=contact_role_type]')?.value || '联系人';
  let previous = row;
  contacts.slice(1).forEach(contact => {
    const group = {...emptyContactGroup(), ...contact, groupId: newContactGroupId(), roleType, pinned};
    const next = appendContactEditorRow(row.parentElement, contactEditorRowHtml({group, category, pinned}));
    previous.after(next);
    previous = next;
  });
  const search = hub?.querySelector('[data-contact-search]');
  if (search) filterContactTable(search);
  else updateContactTableCount(hub);
}
async function aiSplitContactRow(button) {
  const row = button?.closest?.('.contact-row');
  if (!row || button.disabled) return;
  const fields = ['name', 'department', 'organization', 'phone', 'email', 'notes'];
  const labels = ['姓名', '部门', '单位', '电话', '邮箱', '备注'];
  const read = () => Object.fromEntries(fields.map(key => [key, row.querySelector(`[name=contact_${key}]`)?.value || '']));
  const before = read();
  if (!Object.values(before).some(value => value.trim())) { toast('请先填写姓名、单位、电话等信息再智能分列'); return; }
  const text = fields.map((key, index) => `${labels[index]}：${before[key]}`).join('\n');
  const oldHtml = button.innerHTML;
  button.disabled = true;
  button.setAttribute('aria-busy', 'true');
  button.textContent = '…';
  try {
    let result = await contactSplitRequest(text);
    if (!row.isConnected) return;
    if (JSON.stringify(read()) !== JSON.stringify(before)) {
      toast('本行内容已修改，分列结果未覆盖；请重新分列');
      return;
    }
    result = await previewContactSplit(text, result);
    if (!result || !row.isConnected) return;
    if (JSON.stringify(read()) !== JSON.stringify(before)) { toast('本行内容已修改，分列结果未覆盖；请重新分列'); return; }
    const contacts = contactSplitRows(result);
    if (!contacts.length) throw new Error('未识别到联系人信息，原内容已保留');
    insertSplitContactRows(row, contacts);
    toast(result.warning || `已分列为 ${contacts.length} 行，每行一个联系电话，请核对后保存`);
  } catch (e) {
    toast(e.message);
  } finally {
    button.disabled = false;
    button.removeAttribute('aria-busy');
    button.innerHTML = oldHtml;
  }
}
async function aiAddContactRow(input) {
  if (!input || input.disabled) return;
  const text = String(input.value || '').trim();
  if (!text) { toast('请先粘贴联系人整段信息'); return; }
  const button = input.closest('.contact-smart-field')?.querySelector('button');
  const oldLabel = button?.textContent;
  input.disabled = true;
  if (button) { button.disabled = true; button.textContent = '正在分列…'; button.setAttribute('aria-busy', 'true'); }
  try {
    let result = await contactSplitRequest(text);
    if (!input.isConnected) return;
    result = await previewContactSplit(text, result);
    if (!result || !input.isConnected) return;
    const contacts = contactSplitRows(result);
    if (!contacts.length) throw new Error('未能从这段信息中识别出联系人');
    input.value = '';
    contacts.forEach(contact => addContactRow(input, contact));
    toast(result.warning || `已添加 ${contacts.length} 行，每行一个联系电话，请核对后保存`);
  } catch (e) {
    toast(e.message);
  } finally {
    input.disabled = false;
    if (button) { button.disabled = false; button.textContent = oldLabel; button.removeAttribute('aria-busy'); }
    if (input.isConnected) input.focus();
  }
}
function handleContactSmartKey(event) {
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing || event.keyCode === 229 || event.repeat) return;
  event.preventDefault();
  aiAddContactRow(event.currentTarget);
}
let contactOrgTimer = null;
async function loadContactOrganizations(query = '', caseId = 0) {
  const cacheKey = `${caseId}|${query}`;
  if (state.contactOrgQuery === cacheKey && Array.isArray(state.contactOrganizations)) return;
  const data = await api(`/api/case-manager/court-options?q=${encodeURIComponent(query)}&limit=220&include_contacts=1${caseId ? `&case_id=${caseId}` : ''}`);
  state.contactOrganizations = data.items || [];
  state.contactOrgQuery = cacheKey;
}
function lookupContactOrganizations(input) {
  if (!input) return;
  hideLookupResults();
  clearTimeout(contactOrgTimer);
  const query = String(input.value || '').trim();
  const box = input.closest('.lookup-field')?.querySelector('.court-lookup-results');
  const caseId = Number(input.closest('[data-contact-case-id]')?.dataset.contactCaseId || contactCaseId(state.editing?.item || {}));
  contactOrgTimer = setTimeout(async () => {
    if (!input.isConnected || !box) return;
    try {
      await loadContactOrganizations(query, caseId);
      renderSimpleLookup(box, state.contactOrganizations || [], input, query, '使用当前单位并新建');
    } catch (e) {
      toast(e.message);
    }
  }, 160);
}
async function syncContactToICloud(button, encodedGroup = '') {
  if (!requireOnlineAction()) return;
  const group = button.closest('.contact-group, .contact-row');
  let body;
  if (encodedGroup) {
    const saved = JSON.parse(decodeURIComponent(encodedGroup));
    body = { role_type: saved.roleType || '联系人', name: saved.name || '', phone: saved.phone || '', email: saved.email || '', notes: saved.notes || '', case_number: saved.caseNumber || '' };
  } else {
    body = {
      role_type: group?.querySelector('[name=contact_role_type]')?.value || '联系人',
      name: group?.querySelector('[name=contact_name]')?.value.trim() || '',
      phone: group?.querySelector('[name=contact_phone]')?.value.trim() || '',
      email: group?.querySelector('[name=contact_email]')?.value.trim() || '',
      notes: group?.querySelector('[name=contact_notes]')?.value.trim() || '',
    };
  }
  if (!body.name) { toast('请先填写联系人或承办人姓名'); return; }
  body.case_id = Number(
    button.closest('[data-contact-case-id]')?.dataset.contactCaseId
      || (state.editing?.tab === 'cases' ? state.editing.item?.id
        : state.editing?.tab === 'hearings' ? state.editing.item?.case_id
          : state.seriesWorkspace?.id)
  ) || 0;
  const oldHtml = button.innerHTML;
  button.disabled = true;
  button.setAttribute('aria-busy', 'true');
  button.innerHTML = '<svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M8 2.2a5.8 5.8 0 1 1-4.1 1.7" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path d="M2.2 2.5v3.1h3.1" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  try {
    const result = await api('/api/case-manager/contacts/sync', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) });
    toast(result.action === 'created' ? '已新增到 iCloud 通讯录' : '已更新 iCloud 通讯录联系人');
  } catch (e) {
    toast(e.message);
  } finally {
    button.disabled = false;
    button.removeAttribute('aria-busy');
    button.innerHTML = oldHtml;
  }
}
function formSection(title, subtitle, body) {
  return `<section class="form-section">
    <div class="form-section-head"><h3>${esc(title)}</h3>${subtitle ? `<span>${esc(subtitle)}</span>` : ''}</div>
    <div class="form-section-body">${body}</div>
  </section>`;
}
function field(name, label, value = '', cls = '', type = 'text', attrs = '') {
  return `<div class="field ${cls}"><label>${label}</label><input class="input" name="${name}" type="${type}" value="${esc(value ?? '')}" ${attrs}></div>`;
}
function area(name, label, value = '', cls = '', textareaCls = '') {
  return `<div class="field ${cls}"><label>${label}</label><textarea class="${textareaCls}" name="${name}">${esc(value ?? '')}</textarea></div>`;
}
function hearingTypeOptions() {
  return HEARING_TYPE_OPTIONS.map(type => `<option value="${esc(type)}"></option>`).join('');
}
function hearingTypeField(value = '') {
  return `<div class="field"><label>类型</label>
    <input class="input" name="reminder_type" list="hearingTypeList" value="${esc(value || '')}" placeholder="搜索或选择开庭类型">
  </div>`;
}
const reminderRecognitionLabels = {todos: '待办事项', appeals: '上诉/异议期'};
let reminderRecognitionFiles = [];
function reminderNoticeRecognizerHtml(kind) {
  reminderRecognitionFiles = [];
  return formSection('AI 智能识别', `识别并预填${reminderRecognitionLabels[kind]}，核对后保存`, `
    <div class="notice-ai-grid" onpaste="pasteReminderNotice(event)">
      <div class="field"><label>通知 / 文书文本</label>
        <textarea class="input tall" id="reminderNoticeText" placeholder="粘贴需要识别的通知、邮件或文书内容"></textarea>
        <div class="notice-ai-actions">
          <button class="btn primary" type="button" id="recognizeReminderBtn" onclick="recognizeReminderNotice('${kind}')">识别并填入</button>
          <button class="btn" type="button" onclick="clearReminderNotice()">清空识别区</button>
        </div>
      </div>
      <div class="notice-ai-file" tabindex="0" aria-label="粘贴或选择通知文件">
        <label>通知 PDF / 截图</label>
        <input id="reminderNoticeFiles" type="file" accept=".pdf,image/*,.txt" multiple onchange="updateReminderNoticeFiles()">
        <div class="form-hint">可粘贴截图或选择文件；图片沿用本机 OCR，再由 AI 提取字段。待办仅有日期时默认 09:00，请核对。</div>
        <div class="notice-paste-status" id="reminderNoticeFileStatus">尚未添加文件</div>
      </div>
    </div><div class="notice-ai-result" id="reminderNoticeResult"></div>`);
}
function pasteReminderNotice(event) {
  const files = [...(event.clipboardData?.items || [])].filter(item => item.kind === 'file' && item.type.startsWith('image/')).map(item => item.getAsFile()).filter(Boolean);
  if (!files.length) return;
  event.preventDefault();
  reminderRecognitionFiles.push(...files);
  updateReminderNoticeFiles();
}
function updateReminderNoticeFiles() {
  const files = [...($('reminderNoticeFiles')?.files || []), ...reminderRecognitionFiles];
  const status = $('reminderNoticeFileStatus');
  if (status) status.textContent = files.length ? `已添加 ${files.length} 个文件：${files.map(file => file.name).join('、')}` : '尚未添加文件';
}
function clearReminderNotice() {
  reminderRecognitionFiles = [];
  $('reminderNoticeText').value = '';
  $('reminderNoticeFiles').value = '';
  $('reminderNoticeResult').classList.remove('show');
  updateReminderNoticeFiles();
}
async function recognizeReminderNotice(kind) {
  if (!requireOnlineAction() || !reminderRecognitionLabels[kind]) return;
  const owner = state.editing;
  const button = $('recognizeReminderBtn'), result = $('reminderNoticeResult');
  if (!owner || owner.tab !== kind || button.disabled) return;
  const form = new FormData();
  form.append('text', $('reminderNoticeText').value);
  [...($('reminderNoticeFiles')?.files || []), ...reminderRecognitionFiles].forEach(file => form.append('files', file));
  button.disabled = true;
  result.classList.add('show');
  result.textContent = '正在识别，请稍候…';
  try {
    const data = await api(`/api/case-manager/${kind}/recognize`, {method: 'POST', body: form});
    if (state.editing !== owner || !result.isConnected) return;
    const item = data.item || {};
    if (item.case_id) setNamedValue('case_id', item.case_id);
    if (item.title && (kind !== 'todos' || item.case_id)) setNamedValue('title', item.title);
    const names = kind === 'todos' ? ['todo_title','remind_at','recurrence','notes']
      : ['appeal_type','start_at','period_days','deadline_at','case_no','court','court_contact','party_contact','notes'];
    names.forEach(name => {
      if (item[name] !== undefined && item[name] !== null) setNamedValue(name, name === 'remind_at' ? toInputDateTime(item[name]) : String(item[name]));
    });
    $('caseLookupResults')?.classList.remove('show');
    result.textContent = `识别完成。${data.ai?.used ? 'AI 已提取字段。' : 'AI 暂不可用，已使用本机规则识别。' + (data.ai?.error || '')} ${data.matched_case ? '已匹配案件：' + (data.matched_case.title || '') : (kind === 'todos' ? '未关联案件，将作为普通待办保存；也可选择关联案件。' : '未能唯一匹配案件，请选择或核对关联案件。')} 请核对日期、期限及其他字段后保存。`;
    if (data.default_time) result.textContent += ' 原文未明确时刻，暂设为当天 09:00，请核对。';
    const errors = (data.files || []).filter(file => file.error).map(file => `${file.filename}：${file.error}`);
    if (errors.length) result.textContent += '\n文件读取提示：' + errors.join('；');
    toast(`已识别并填入${reminderRecognitionLabels[kind]}，请核对后保存`);
  } catch (error) {
    if (state.editing === owner && result.isConnected) result.textContent = `识别失败：${error.message}`;
  } finally { button.disabled = false; }
}

// Parent calls only after this frame's load event. Source text is transient:
// it never enters a URL, tab persistence or localStorage.
window.openSelectedTextRecognition = async function(kind, text) {
  if (!['todos','appeals','hearings','preservations'].includes(kind) || typeof text !== 'string' || !text.trim()) return;
  const until = Date.now() + 15000;
  while ((!window.__apexCaseManagerInteractive || state.serverOnline !== true) && Date.now() < until) {
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  if (!requireOnlineAction()) return;
  switchTab(kind);
  const editor = await openEditor(kind);
  if (!editor || state.editing !== editor) return;
  const config = {
    hearings: ['hearingNoticeText', recognizeHearingNotice],
    preservations: ['preservationNoticeText', recognizePreservationNotice],
    todos: ['reminderNoticeText', () => recognizeReminderNotice('todos')],
    appeals: ['reminderNoticeText', () => recognizeReminderNotice('appeals')],
  }[kind];
  $(config[0]).value = text;
  await config[1]();
};

let hearingNoticePastedFiles = [];
function hearingNoticeRecognizerHtml() {
  hearingNoticePastedFiles = [];
  return formSection('AI 智能识别', '使用 DeepSeek V4.1 Flash 识别并预填开庭信息', `
    <div class="notice-ai-grid" onpaste="pasteHearingNoticeScreenshot(event)">
      <div class="field">
        <label>开庭通知短信文本</label>
        <textarea class="input tall" id="hearingNoticeText" placeholder="粘贴法院或仲裁委短信、微信通知文本"></textarea>
        <div class="notice-ai-actions">
          <button class="btn primary" type="button" id="recognizeHearingBtn" onclick="recognizeHearingNotice()">识别并填入</button>
          <button class="btn" type="button" onclick="clearHearingNoticeRecognition()">清空识别区</button>
        </div>
      </div>
      <div class="notice-ai-file" tabindex="0" role="button" aria-label="粘贴或选择传票截图">
        <label>传票 PDF / 截图</label>
        <input id="hearingNoticeFiles" type="file" accept=".pdf,image/*,.txt" multiple onchange="updateHearingNoticePasteStatus()">
        <div class="form-hint">可在此区域或左侧文本框直接按 ⌘V 粘贴截图；也可选择文件。图片先用本机 OCR，再由 DeepSeek V4.1 Flash 校正并提取字段。</div>
        <div class="notice-paste-status" id="hearingNoticePasteStatus">尚未添加传票截图</div>
      </div>
    </div>
    <div class="notice-ai-result" id="hearingNoticeResult"></div>
  `);
}
function pasteHearingNoticeScreenshot(event) {
  const imageFiles = [...(event.clipboardData?.items || [])]
    .filter(item => item.kind === 'file' && (item.type || '').startsWith('image/'))
    .map(item => item.getAsFile())
    .filter(Boolean);
  if (!imageFiles.length) return;
  event.preventDefault();
  const stamp = new Date().toISOString().replace(/[-:TZ.]/g, '').slice(0, 14);
  const renamed = imageFiles.map((file, index) => {
    const extension = (file.type || '').split('/')[1]?.replace('jpeg', 'jpg') || 'png';
    return new File([file], `传票截图-${stamp}${imageFiles.length > 1 ? `-${index + 1}` : ''}.${extension}`, {
      type: file.type || 'image/png',
      lastModified: Date.now(),
    });
  });
  hearingNoticePastedFiles.push(...renamed);
  updateHearingNoticePasteStatus();
  toast(`已粘贴 ${renamed.length} 张传票截图`);
}
function updateHearingNoticePasteStatus() {
  const status = $('hearingNoticePasteStatus');
  if (!status) return;
  const selected = [...($('hearingNoticeFiles')?.files || [])];
  const files = [...selected, ...hearingNoticePastedFiles];
  status.classList.toggle('has-files', files.length > 0);
  status.textContent = files.length
    ? `已添加 ${files.length} 个文件：${files.map(file => file.name).join('、')}`
    : '尚未添加传票截图';
}
function clearHearingNoticeRecognition() {
  const text = $('hearingNoticeText');
  const files = $('hearingNoticeFiles');
  const result = $('hearingNoticeResult');
  hearingNoticePastedFiles = [];
  if (text) text.value = '';
  if (files) files.value = '';
  updateHearingNoticePasteStatus();
  if (result) {
    result.classList.remove('show');
    result.innerHTML = '';
  }
}
async function recognizeHearingNotice() {
  if (!requireOnlineAction()) return;
  const owner = state.editing;
  const button = $('recognizeHearingBtn');
  if (button?.disabled) return;
  const result = $('hearingNoticeResult');
  const form = new FormData();
  form.append('text', $('hearingNoticeText')?.value || '');
  [...($('hearingNoticeFiles')?.files || [])].forEach(file => form.append('files', file));
  hearingNoticePastedFiles.forEach(file => form.append('files', file));
  if (button) button.disabled = true;
  if (result) {
    result.classList.add('show');
    result.textContent = '正在使用 DeepSeek V4.1 Flash 识别开庭通知...';
  }
  try {
    const data = await api('/api/case-manager/hearings/recognize', { method: 'POST', body: form });
    if (state.editing !== owner || !result?.isConnected) return;
    applyHearingRecognition(data);
    if (result) result.innerHTML = hearingRecognitionSummary(data);
    toast('已识别并填入开庭信息，请核对后保存');
  } catch (e) {
    if (result) result.innerHTML = `<strong>识别失败</strong><br>${esc(e.message)}`;
  } finally {
    if (button) button.disabled = false;
  }
}
function applyHearingRecognition(data) {
  const item = data.item || {};
  if (item.case_id) {
    setNamedValue('case_id', item.case_id);
    setNamedValue('title', item.title || '');
  } else if (item.title) {
    setNamedValue('title', item.title, false);
  }
  if (item.reminder_type) setNamedValue('reminder_type', item.reminder_type);
  if (item.hearing_at) setNamedValue('hearing_at', toInputDateTime(item.hearing_at));
  if (item.location) setNamedValue('location', item.location);
  if (item.case_no) setNamedValue('case_no', item.case_no);
  if (item.court) setNamedValue('court', item.court);
  if (item.court_contact) setNamedValue('court_contact', item.court_contact);
  if (item.party_contact) setNamedValue('party_contact', item.party_contact, false);
  const caseLookupBox = $('caseLookupResults');
  if (caseLookupBox) caseLookupBox.classList.remove('show');
}
function hearingRecognitionSummary(data) {
  const item = data.item || {};
  const files = (data.files || []).filter(f => f.filename).map(f => `${esc(f.filename)}${f.error ? `：${esc(f.error)}` : ''}`).join('<br>');
  const ai = data.ai || {};
  const aiStatus = ai.used
    ? `AI 增强：${esc(['deepseek-flash', 'deepseek-v4-flash'].includes(ai.model) ? 'DeepSeek V4.1 Flash' : ai.model || '已启用')}`
    : `AI 增强：<span style="color:#9a3412">暂不可用，已使用本机规则识别${ai.error ? `（${esc(ai.error)}）` : ''}</span>`;
  return `<strong>识别完成</strong>　置信度 ${esc(data.confidence || 0)}%
    <br>${aiStatus}
    <br>匹配案件：${data.matched_case ? esc(data.matched_case.title || '') : '<span style="color:#9a3412">未能唯一匹配既有案件，请手动选择</span>'}
    <br>案号：${esc(item.case_no || '-')}
    <br>时间：${esc(fmt(item.hearing_at || '') || '-')}
    <br>地点：${esc(item.location || '-')}
    <br>机构：${esc(item.court || '-')}
    ${files ? `<br>文件：${files}` : ''}`;
}
let preservationNoticePastedFiles = [];
function preservationNoticeRecognizerHtml() {
  preservationNoticePastedFiles = [];
  return formSection('AI 智能识别', '使用 DeepSeek V4.1 Flash 识别并预填财产保全信息', `
    <div class="notice-ai-grid" onpaste="pastePreservationNoticeScreenshot(event)">
      <div class="field">
        <label>财产保全情况告知书 / 短信文本</label>
        <textarea class="input tall" id="preservationNoticeText" placeholder="粘贴法院财产保全情况告知书或告知短信文本"></textarea>
        <div class="notice-ai-actions">
          <button class="btn primary" type="button" id="recognizePreservationBtn" onclick="recognizePreservationNotice()">识别并填入</button>
          <button class="btn" type="button" onclick="clearPreservationNoticeRecognition()">清空识别区</button>
        </div>
      </div>
      <div class="notice-ai-file" tabindex="0" role="button" aria-label="粘贴或选择财产保全告知书截图">
        <label>告知书 PDF / 截图</label>
        <input id="preservationNoticeFiles" type="file" accept=".pdf,image/*,.txt" multiple onchange="updatePreservationNoticePasteStatus()">
        <div class="form-hint">可在此区域或左侧文本框直接按 ⌘V 粘贴截图；也可选择文件。图片先用本机 OCR，再由 DeepSeek V4.1 Flash 校正并提取字段。</div>
        <div class="notice-paste-status" id="preservationNoticePasteStatus">尚未添加保全告知书截图</div>
      </div>
    </div>
    <div class="notice-ai-result" id="preservationNoticeResult"></div>
  `);
}
function pastePreservationNoticeScreenshot(event) {
  const imageFiles = [...(event.clipboardData?.items || [])]
    .filter(item => item.kind === 'file' && (item.type || '').startsWith('image/'))
    .map(item => item.getAsFile())
    .filter(Boolean);
  if (!imageFiles.length) return;
  event.preventDefault();
  const stamp = new Date().toISOString().replace(/[-:TZ.]/g, '').slice(0, 14);
  const renamed = imageFiles.map((file, index) => {
    const extension = (file.type || '').split('/')[1]?.replace('jpeg', 'jpg') || 'png';
    return new File([file], `保全告知书截图-${stamp}${imageFiles.length > 1 ? `-${index + 1}` : ''}.${extension}`, {
      type: file.type || 'image/png',
      lastModified: Date.now(),
    });
  });
  preservationNoticePastedFiles.push(...renamed);
  updatePreservationNoticePasteStatus();
  toast(`已粘贴 ${renamed.length} 张保全告知书截图`);
}
function updatePreservationNoticePasteStatus() {
  const status = $('preservationNoticePasteStatus');
  if (!status) return;
  const selected = [...($('preservationNoticeFiles')?.files || [])];
  const files = [...selected, ...preservationNoticePastedFiles];
  status.classList.toggle('has-files', files.length > 0);
  status.textContent = files.length
    ? `已添加 ${files.length} 个文件：${files.map(file => file.name).join('、')}`
    : '尚未添加保全告知书截图';
}
function clearPreservationNoticeRecognition() {
  const text = $('preservationNoticeText');
  const files = $('preservationNoticeFiles');
  const result = $('preservationNoticeResult');
  preservationNoticePastedFiles = [];
  if (text) text.value = '';
  if (files) files.value = '';
  updatePreservationNoticePasteStatus();
  if (result) {
    result.classList.remove('show');
    result.innerHTML = '';
  }
}
async function recognizePreservationNotice() {
  if (!requireOnlineAction()) return;
  const owner = state.editing;
  const button = $('recognizePreservationBtn');
  if (button?.disabled) return;
  const result = $('preservationNoticeResult');
  const form = new FormData();
  form.append('text', $('preservationNoticeText')?.value || '');
  [...($('preservationNoticeFiles')?.files || [])].forEach(file => form.append('files', file));
  preservationNoticePastedFiles.forEach(file => form.append('files', file));
  if (button) button.disabled = true;
  if (result) {
    result.classList.add('show');
    result.textContent = '正在使用 DeepSeek V4.1 Flash 识别财产保全告知信息...';
  }
  try {
    const data = await api('/api/case-manager/preservations/recognize', { method: 'POST', body: form });
    if (state.editing !== owner || !result?.isConnected) return;
    applyPreservationRecognition(data);
    if (result) result.innerHTML = preservationRecognitionSummary(data);
    toast('已识别并填入财产保全信息，请核对后保存');
  } catch (e) {
    if (result) result.innerHTML = `<strong>识别失败</strong><br>${esc(e.message)}`;
  } finally {
    if (button) button.disabled = false;
  }
}
function applyPreservationRecognition(data) {
  const item = data.item || {};
  if (item.case_id) {
    setNamedValue('case_id', item.case_id);
    setNamedValue('title', item.title || '');
  } else if (item.title) {
    setNamedValue('title', item.title, false);
  }
  const groups = Array.isArray(data.items) && data.items.length ? data.items : [item];
  const box = $('preservationGroups');
  if (box) {
    box.innerHTML = groups.map((group, index) => preservationGroupHtml(group, index)).join('');
    refreshPreservationGroupHeadings();
  } else {
    if (item.preservation_type) setNamedValue('preservation_type', item.preservation_type);
    if (item.start_at) setNamedValue('start_at', dateOnly(item.start_at));
    if (item.deadline_at) setNamedValue('deadline_at', dateOnly(item.deadline_at));
    if (item.period_years !== undefined && item.period_years !== null && item.period_years !== '') setNamedValue('period_years', item.period_years);
    if (item.asset_content) setNamedValue('asset_content', item.asset_content);
    if (item.notes) setNamedValue('notes', item.notes, false);
  }
  const caseLookupBox = $('caseLookupResults');
  if (caseLookupBox) caseLookupBox.classList.remove('show');
}
function preservationRecognitionSummary(data) {
  const item = data.item || {};
  const groups = Array.isArray(data.items) && data.items.length ? data.items : [item];
  const files = (data.files || []).filter(f => f.filename).map(f => `${esc(f.filename)}${f.error ? `：${esc(f.error)}` : ''}`).join('<br>');
  const ai = data.ai || {};
  const aiStatus = ai.used
    ? `AI 增强：${esc(['deepseek-flash', 'deepseek-v4-flash'].includes(ai.model) ? 'DeepSeek V4.1 Flash' : ai.model || '已启用')}`
    : `AI 增强：<span style="color:#9a3412">暂不可用，已使用本机规则识别${ai.error ? `（${esc(ai.error)}）` : ''}</span>`;
  return `<strong>识别完成</strong>　置信度 ${esc(data.confidence || 0)}%
    <br>${aiStatus}
    <br>匹配案件：${data.matched_case ? `${esc(data.matched_case.title || '')}（${data.match_method === 'party' ? '按当事人匹配' : '按案号匹配'}）` : '<span style="color:#9a3412">暂未匹配既有案件，可手动选择</span>'}
    <br>识别到 ${groups.length} 组保全信息：
    ${groups.map((group, index) => `<div class="preservation-recognition-item"><strong>第${index + 1}组：${esc(group.preservation_type || '财产保全')}</strong>　截止 ${esc(dateOnly(group.deadline_at) || '-')}　期限 ${esc(group.period_years ?? '-')} 年<br>${esc(group.asset_content || '未识别到财产内容')}</div>`).join('')}
    ${files ? `<br>文件：${files}` : ''}`;
}
async function caseCauseOptions(query = '') {
  const data = await api(`/api/case-manager/case-types?q=${encodeURIComponent(query)}&limit=180`);
  return data.items || [];
}
document.addEventListener('focusin', event => {
  if (event.target.matches('[data-manager-cause]')) {
    hideLookupResults();
    window.ApexCausePicker?.attach(event.target, { items: caseCauseOptions });
  }
}, true);
async function loadCaseStages() {
  const data = await api('/api/case-manager/case-stages?limit=300');
  state.caseStages = data.items || [];
}
function saveCustomCaseStage(value) {
  ApexCaseStagePicker.saveCustom(value).catch(error => toast(`阶段已选中，备选库保存失败：${error.message}`));
}
async function openCaseStagePicker(button) {
  try {
    if (!state.caseStages.length) await loadCaseStages();
    if ((button.name === 'number_type' || button.dataset.seriesLookup === 'number_types') && !state.caseNumberTypes.length) await loadCaseNumberTypes();
  } catch (_) { /* Fixed stages are also available from the cached catalog. */ }
  if (!button.isConnected) return;
  try {
    await ApexCaseStagePicker.open(button, {
      value:button.value, customValues:[...state.caseStages,
        ...((button.name === 'number_type' || button.dataset.seriesLookup === 'number_types') ? state.caseNumberTypes : []),
        ...(state.contractWorkspace?.context?.stages || []).map(item => item.name || item),
        ...(state.contractWorkspace?.context?.entrust_types || []).map(item => item.stage).filter(Boolean)],
      searchCustom:async query => (await api(`/api/case-manager/case-stages?q=${encodeURIComponent(query)}&limit=300`)).items || [],
      onCustom:saveCustomCaseStage,
      onChange(value) {
        if (!button.isConnected) return;
        ApexCaseStagePicker.setValue(button, value);
        if (button.dataset.intakeStageQuestion !== undefined) updateIntakeQuestion(Number(button.dataset.intakeStageQuestion), value, button);
        if (button.dataset.intakeStageNumber !== undefined) updateIntakeCaseNumber(Number(button.dataset.intakeStageNumber), 'number_type', value, button);
        button.dispatchEvent(new Event('change', {bubbles:true}));
      }
    });
  } catch (_) { toast('阶段目录暂不可用，请稍后重试'); }
}
function currentStageField(value = '') {
  return `<div class="field lookup-field"><label class="field-label-actions"><span>当前阶段</span><button class="field-manage-button" type="button" onclick="openOptionManager('current_stage')">管理</button></label>
    ${ApexCaseStagePicker.markup(value, 'name="current_stage" aria-label="当前阶段"')}
  </div>`;
}
function lookupCaseStages(input) {
  hideLookupResults();
  const q = input.value.trim();
  const box = input.closest('.lookup-field')?.querySelector('.stage-lookup-results');
  const values = (state.caseStages || []).filter(stage => !q || stage.includes(q) || fuzzyIncludes(stage, q));
  renderSimpleLookup(box, values, input, q, '使用当前阶段并新建');
}
async function loadCaseNumberTypes() {
  if (state.caseNumberTypes.length) return;
  const data = await api('/api/case-manager/case-number-types?limit=220');
  state.caseNumberTypes = data.items || [];
}
function caseNumberTypeOptions() {
  return state.caseNumberTypes.map(type => `<option value="${esc(type)}"></option>`).join('');
}
function lookupCaseNumberTypes(input) {
  hideLookupResults();
  const q = input.value.trim();
  const box = input.closest('.lookup-cell')?.querySelector('.number-type-lookup-results');
  const values = (state.caseNumberTypes || []).filter(type => !q || type.includes(q) || fuzzyIncludes(type, q));
  renderSimpleLookup(box, values, input, q, '使用当前性质/阶段并新建');
}
async function loadPreservationTypes() {
  if (state.preservationTypes.length) return;
  const data = await api('/api/case-manager/preservation-types?limit=180');
  state.preservationTypes = data.items || [];
}
function preservationTypeField(value = '') {
  return `<div class="field preservation-type-picker"><label>类型</label>
    <input class="input" name="preservation_type" value="${esc(value || '')}" autocomplete="off" placeholder="搜索或选择保全类型" oninput="lookupPreservationTypes(this)" onfocus="lookupPreservationTypes(this)" onclick="lookupPreservationTypes(this)">
    <div class="lookup-results preservation-type-results"></div>
  </div>`;
}
function lookupPreservationTypes(input) {
  hideLookupResults();
  const q = input.value.trim();
  const box = input.closest('.preservation-type-picker')?.querySelector('.preservation-type-results');
  const values = (state.preservationTypes || []).filter(type => !q || fuzzyIncludes(type, q));
  renderSimpleLookup(box, values, input, q, '使用当前保全类型');
}
async function loadCourts(q = '') {
  const query = q || '';
  if (state.courts.length && state.courtQuery === query) return;
  const data = await api(`/api/case-manager/court-options?q=${encodeURIComponent(query)}&limit=220`);
  state.courts = data.items || [];
  state.courtQuery = query;
}
let courtTimer = null;
function refreshCourtOptions(value) {
  clearTimeout(courtTimer);
  courtTimer = setTimeout(async () => {
    try {
      await loadCourts(value);
      document.querySelectorAll('#courtList').forEach(list => { list.innerHTML = courtOptionsHtml(); });
    } catch (e) {
      toast(e.message);
    }
  }, 220);
}
function lookupCourts(input) {
  hideLookupResults();
  clearTimeout(courtTimer);
  const q = input.value.trim();
  const field = input.closest('.lookup-field, .subrow, .case-number-card, .lookup-cell');
  const box = field?.querySelector('.court-lookup-results');
  courtTimer = setTimeout(async () => {
    try {
      await loadCourts(q);
      document.querySelectorAll('#courtList').forEach(list => { list.innerHTML = courtOptionsHtml(); });
      renderSimpleLookup(box, state.courts, input, q, '使用当前机构并新建');
    } catch (e) {
      toast(e.message);
    }
  }, 160);
}
function courtOptionsHtml() {
  return state.courts.map(court => `<option value="${esc(court)}"></option>`).join('');
}
function courtField(name, label, value = '', cls = '') {
  return `<div class="field ${cls} lookup-field"><label>${label}</label>
    <input class="input" name="${name}" value="${esc(value || '')}" data-apex-tribunal autocomplete="off" placeholder="搜索法院或仲裁机构">
    <div class="lookup-results court-lookup-results"></div>
  </div>`;
}
function fuzzyIncludes(text, query) {
  const source = String(text || '').replace(/\s+/g, '');
  const q = String(query || '').replace(/\s+/g, '');
  if (!q) return true;
  if (source.includes(q)) return true;
  let pos = 0;
  for (const ch of q) {
    const found = source.indexOf(ch, pos);
    if (found < 0) return false;
    pos = found + 1;
  }
  return true;
}
function floatingLookupBox() {
  let box = $('floatingLookupResults');
  if (!box) {
    box = document.createElement('div');
    box.id = 'floatingLookupResults';
    box.className = 'lookup-results floating';
    document.body.appendChild(box);
  }
  return box;
}
function lookupAnchorForInput(input) {
  return input?.closest('.detail-edit-list dd, .detail-edit-table td, .contact-edit-table td') || input;
}
function positionFloatingLookup(input, box) {
  const rect = lookupAnchorForInput(input).getBoundingClientRect();
  const width = Math.min(rect.width, window.innerWidth - 24);
  const left = Math.min(Math.max(12, rect.left), window.innerWidth - width - 12);
  const dropdownHeight = Math.min(box.scrollHeight || 0, 260);
  const roomBelow = window.innerHeight - rect.bottom - 12;
  const roomAbove = rect.top - 12;
  const openAbove = roomBelow < Math.min(dropdownHeight, 120) && roomAbove > roomBelow;
  const maxHeight = Math.max(72, Math.min(260, (openAbove ? roomAbove : roomBelow)));
  box.style.width = `${width}px`;
  box.style.left = `${left}px`;
  box.style.maxHeight = `${maxHeight}px`;
  box.style.top = `${openAbove ? Math.max(12, rect.top - Math.min(dropdownHeight, maxHeight) - 4) : rect.bottom + 4}px`;
}
function lookupBoxForInput(box, input) {
  if (input?.closest('.case-section-editor')) {
    if (box) {
      box.classList.remove('show');
      box.innerHTML = '';
    }
    return floatingLookupBox();
  }
  return box;
}
function hideLookupResults() {
  document.querySelectorAll('.lookup-results.show').forEach(box => {
    box.classList.remove('show');
    box.innerHTML = '';
  });
}
function renderSimpleLookup(box, items, input, query, createLabel, afterSelect = null) {
  box = lookupBoxForInput(box, input);
  if (!box) return;
  const values = (items || []).filter(Boolean).slice(0, 12);
  if (!values.length && !query) {
    box.classList.remove('show');
    box.innerHTML = '';
    return;
  }
  const optionHtml = values.map(value => `<button class="lookup-option" type="button" onclick="selectLookupValue(this, '${encodeURIComponent(value)}')"><strong>${esc(value)}</strong></button>`).join('');
  const createHtml = query
    ? `<button class="lookup-option create-option" type="button" onclick="acceptLookupInput(this)"><strong>${esc(createLabel || '使用当前输入并新建')}</strong><span>${esc(query)}</span></button>`
    : '';
  box.innerHTML = optionHtml + createHtml;
  box.classList.add('show');
  box._lookupInput = input;
  box._afterSelect = afterSelect;
  if (box.classList.contains('floating')) positionFloatingLookup(input, box);
}
function selectLookupValue(button, encodedValue) {
  const box = button.closest('.lookup-results');
  const input = box?._lookupInput || button.closest('.lookup-field, .subrow')?.querySelector('input.input');
  if (input) {
    input.value = decodeURIComponent(encodedValue);
    input.dispatchEvent(new Event('change', { bubbles: true }));
  }
  if (box?._afterSelect) box._afterSelect(input);
  if (box) box.classList.remove('show');
}
function acceptLookupInput(button) {
  const box = button.closest('.lookup-results');
  const input = box?._lookupInput || button.closest('.lookup-field, .subrow')?.querySelector('input.input');
  if (input) {
    input.value = input.value.trim();
    input.dispatchEvent(new Event('change', { bubbles: true }));
  }
  if (box?._afterSelect) box._afterSelect(input);
  if (box) box.classList.remove('show');
  toast('已使用当前输入，保存后会加入本地数据库');
}
function casePickerField(item = {}) {
  return `<div class="field full case-picker">
    <label>案件名称</label>
    <input type="hidden" name="case_id" value="${esc(item.case_id || '')}">
    <input class="input" name="title" value="${esc(item.title || '')}" autocomplete="new-related-case" placeholder="输入案件名称搜索既有案件">
    <div class="lookup-results" id="caseLookupResults"></div>
  </div>`;
}
function attachRelatedCasePicker() {
  const input = document.querySelector('#drawerBody .case-picker [name="title"]');
  if (!input) return;
  const hidden = input.closest('.case-picker').querySelector('[name=case_id]');
  ApexCasePicker.attach({ input, menu: $('caseLookupResults'), request: api, value: hidden.value,
    onInput: () => { hidden.value = ''; syncPreservationRenewalCase(0); },
    onSelect: item => selectExistingCase(Number(item.id)).catch(error => toast(error.message)) });
}
function setNamedValue(name, value, overwrite = true) {
  const el = $('drawerBody').querySelector(`[name="${name}"]`);
  if (!el) return;
  if (overwrite || !el.value) {
    el.value = value || '';
    if (name === 'case_id') syncPreservationRenewalCase(el.value);
  }
}
async function selectExistingCase(caseId) {
  const input = document.querySelector('#drawerBody .case-picker [name=title]');
  const item = await api(`/api/case-manager/cases?case_id=${caseId}`);
  if (!input?.isConnected || !ApexCasePicker.get(input)?.selected.has(Number(caseId))) return;
  setNamedValue('case_id', item.id);
  setNamedValue('title', item.title);
  const caseNos = (item.case_numbers || []).map(n => n.case_no).filter(Boolean).join('\n');
  const courts = (item.case_numbers || []).map(n => n.court).filter(Boolean).join('\n');
  setNamedValue('case_no', caseNos);
  setNamedValue('court', courts);
  setNamedValue('court_contact', item.court_contact || '');
  setNamedValue('party_contact', item.party_contact || '');
  const box = $('caseLookupResults');
  if (box) box.classList.remove('show');
  toast('已填入既有案件信息');
}
async function loadPartyRoles() {
  if (state.partyRoles.length) return;
  const data = await api('/api/case-manager/party-roles?limit=160');
  state.partyRoles = data.items || [];
}
function partyRoleOptions() {
  return state.partyRoles.map(role => `<option value="${esc(role)}"></option>`).join('');
}
function lookupPartyRoles(input) {
  hideLookupResults();
  const q = input.value.trim();
  const box = input.closest('.lookup-field')?.querySelector('.lookup-results');
  renderSimpleLookup(box, state.partyRoles || [], input, q, '使用当前地位');
}
function caseNumberEditorHtml(item) {
  const rows = item.case_numbers?.length ? item.case_numbers : [{}];
  const selection = new Set(readCaseNumbersSelection(item.id || 'new', rows.map(caseNumberDisplayKey)));
  return `<p class="case-edit-note" id="judgmentServiceDateHelp">请核对一张网显示的送达时间和司法短信接收时间，再填写对应的判决送达日期。</p>
  <div class="detail-table-wrap"><table class="mini-table case-number-mini detail-edit-table"><thead><tr><th class="case-no-drag-head" title="按住拖动可调整案号顺序"></th><th class="case-no-col-show" title="勾选后该案号在详情页常驻展示，未勾选的默认折叠（可在详情页点击“展开全部”临时查看）">展示</th><th>性质</th><th>案号</th><th>受理机构</th><th>一审立案时间</th><th>一审判决送达日期</th><th>二审立案时间</th><th>二审判决送达日期</th><th></th></tr></thead><tbody id="caseNoRows">${rows.map(c => caseNoRow(c, selection)).join('')}</tbody></table></div>
  <button class="btn case-inline-add" onclick="addCaseNoRow()" type="button">添加案号</button>`;
}
function caseNoRow(c = {}, selection = new Set()) {
  const key = caseNumberDisplayKey(c);
  return `<tr data-case-number-row ondragover="caseNoDragOver(event)" ondragleave="caseNoDragLeave(event)" ondrop="caseNoDrop(event)">
    <td class="case-no-drag-cell"><button class="btn case-no-drag-handle" type="button" draggable="true" aria-label="拖动排序" title="按住并拖动排序" ondragstart="caseNoDragStart(event)" ondragend="caseNoDragEnd(event)">⋮⋮</button></td>
    <td class="case-no-show-cell"><input type="checkbox" class="case-no-show-toggle" data-case-no-show${selection.has(key) ? ' checked' : ''} title="勾选后在详情页展示该案号"></td>
      <td>${ApexCaseStagePicker.markup(c.number_type || '', 'name="number_type" aria-label="案号性质或阶段"')}</td>
    <td><input class="input" name="case_no" placeholder="案号" value="${esc(c.case_no || '')}"></td>
    <td><input class="input" name="court" placeholder="受理机构" value="${esc(c.court || '')}" data-apex-tribunal autocomplete="off"></td>
    <td><input class="input" name="first_filing_at" type="date" value="${esc(dateOnly(c.first_filing_at))}"></td>
    <td><input class="input" name="first_judgment_served_at" type="date" aria-label="一审判决送达日期" aria-describedby="judgmentServiceDateHelp" value="${esc(dateOnly(c.first_judgment_served_at))}"></td>
    <td><input class="input" name="second_filing_at" type="date" value="${esc(dateOnly(c.second_filing_at))}"></td>
    <td><input class="input" name="second_judgment_effective_at" type="date" aria-label="二审判决送达日期" aria-describedby="judgmentServiceDateHelp" value="${esc(dateOnly(c.second_judgment_effective_at))}"></td>
    <td class="detail-edit-remove"><button class="btn" onclick="this.closest('tr').remove()" type="button">×</button></td>
  </tr>`;
}
function addCaseNoRow() { $('caseNoRows').insertAdjacentHTML('afterbegin', caseNoRow()); }
let draggingCaseNoRow = null;
let caseNoDragMoved = false;
function clearCaseNoDragIndicators() {
  document.querySelectorAll('tr[data-case-number-row].drag-over, tr[data-case-number-row].drag-insert-before, tr[data-case-number-row].drag-insert-after')
    .forEach(row => row.classList.remove('drag-over', 'drag-insert-before', 'drag-insert-after'));
}
function caseNoDragStart(event) {
  const row = event.target.closest('tr[data-case-number-row]');
  if (!row) return;
  draggingCaseNoRow = row;
  caseNoDragMoved = false;
  row.classList.add('dragging');
  row.parentElement?.classList.add('case-no-dragging');
  event.dataTransfer.effectAllowed = 'move';
  event.dataTransfer.setData('text/plain', 'case-number-row');
  try { event.dataTransfer.setDragImage(row, 30, 18); } catch (_) {}
}
function caseNoDragOver(event) {
  const target = event.currentTarget;
  if (!draggingCaseNoRow || target === draggingCaseNoRow || target.parentElement !== draggingCaseNoRow.parentElement) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = 'move';
  const box = target.getBoundingClientRect();
  const insertBefore = event.clientY < box.top + box.height / 2;
  clearCaseNoDragIndicators();
  target.classList.add('drag-over', insertBefore ? 'drag-insert-before' : 'drag-insert-after');
  if ((insertBefore && draggingCaseNoRow.nextElementSibling === target) || (!insertBefore && target.nextElementSibling === draggingCaseNoRow)) return;
  const container = target.parentElement;
  const beforeRects = captureApexReorderRects(container, ':scope > tr[data-case-number-row]');
  container.insertBefore(draggingCaseNoRow, insertBefore ? target : target.nextSibling);
  caseNoDragMoved = true;
  animateApexReorder(container, beforeRects, { skip: draggingCaseNoRow });
}
function caseNoDragLeave(event) {
  if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.classList.remove('drag-over', 'drag-insert-before', 'drag-insert-after');
}
function caseNoDrop(event) {
  event.preventDefault();
  clearCaseNoDragIndicators();
}
function caseNoDragEnd() {
  const committedRow = draggingCaseNoRow;
  const committed = caseNoDragMoved;
  clearCaseNoDragIndicators();
  document.querySelectorAll('tbody.case-no-dragging').forEach(box => box.classList.remove('case-no-dragging'));
  committedRow?.classList.remove('dragging');
  if (committed) markApexReorderCommitted(committedRow);
  draggingCaseNoRow = null;
  caseNoDragMoved = false;
}
function toInputDateTime(v) { return v ? String(v).replace(' ', 'T').slice(0,16) : ''; }
function parseDateInput(value) {
  if (!value) return null;
  const date = new Date(`${value}T00:00:00`);
  return Number.isNaN(date.getTime()) ? null : date;
}
function formatDateInput(date) {
  if (!date || Number.isNaN(date.getTime())) return '';
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}
function addDays(date, days) {
  const next = new Date(date);
  next.setDate(next.getDate() + Number(days || 0));
  return next;
}
function addYears(date, years) {
  const next = new Date(date);
  const value = Number(years || 0);
  const whole = value < 0 ? Math.ceil(value) : Math.floor(value);
  const fraction = value - whole;
  next.setFullYear(next.getFullYear() + whole);
  if (fraction) next.setDate(next.getDate() + Math.round(fraction * 365));
  return next;
}
function dateDiffDays(start, end) {
  const a = Date.UTC(start.getFullYear(), start.getMonth(), start.getDate());
  const b = Date.UTC(end.getFullYear(), end.getMonth(), end.getDate());
  return Math.round((b - a) / 86400000);
}
function readNamedDate(name) {
  return parseDateInput($('drawerBody')?.querySelector(`[name="${name}"]`)?.value || '');
}
function setNamedInput(name, value) {
  const el = $('drawerBody')?.querySelector(`[name="${name}"]`);
  if (el) el.value = value ?? '';
}
function syncPreservationGroupDates(changed, input) {
  if (state.editing?.tab !== 'preservations') return;
  const group = input?.closest('[data-preservation-group]');
  if (!group) return;
  const read = name => parseDateInput(group.querySelector(`[name="${name}"]`)?.value || '');
  const set = (name, value) => {
    const el = group.querySelector(`[name="${name}"]`);
    if (el) el.value = value ?? '';
  };
  const start = read('start_at');
  const deadline = read('deadline_at');
  const years = parseFloat(group.querySelector('[name="period_years"]')?.value || '');
  if (changed === 'start_at') {
    if (start && !Number.isNaN(years)) set('deadline_at', formatDateInput(addYears(start, years)));
    else if (start && deadline) set('period_years', (dateDiffDays(start, deadline) / 365).toFixed(2).replace(/\.?0+$/, ''));
  } else if (changed === 'deadline_at') {
    if (start && deadline) set('period_years', (dateDiffDays(start, deadline) / 365).toFixed(2).replace(/\.?0+$/, ''));
    else if (deadline && !Number.isNaN(years)) set('start_at', formatDateInput(addYears(deadline, -years)));
  } else if (changed === 'period_years') {
    if (!Number.isNaN(years) && start) set('deadline_at', formatDateInput(addYears(start, years)));
    else if (!Number.isNaN(years) && deadline) set('start_at', formatDateInput(addYears(deadline, -years)));
  }
}
function syncPreservationDates(changed) {
  if (state.editing?.tab !== 'preservations') return;
  const start = readNamedDate('start_at');
  const deadline = readNamedDate('deadline_at');
  const years = parseFloat($('drawerBody')?.querySelector('[name="period_years"]')?.value || '');
  if (changed === 'start_at') {
    if (start && !Number.isNaN(years)) setNamedInput('deadline_at', formatDateInput(addYears(start, years)));
    else if (start && deadline) setNamedInput('period_years', (dateDiffDays(start, deadline) / 365).toFixed(2).replace(/\.?0+$/, ''));
  } else if (changed === 'deadline_at') {
    if (start && deadline) setNamedInput('period_years', (dateDiffDays(start, deadline) / 365).toFixed(2).replace(/\.?0+$/, ''));
    else if (deadline && !Number.isNaN(years)) setNamedInput('start_at', formatDateInput(addYears(deadline, -years)));
  } else if (changed === 'period_years') {
    if (!Number.isNaN(years) && start) setNamedInput('deadline_at', formatDateInput(addYears(start, years)));
    else if (!Number.isNaN(years) && deadline) setNamedInput('start_at', formatDateInput(addYears(deadline, -years)));
  }
}
function syncAppealDates(changed) {
  if (state.editing?.tab !== 'appeals') return;
  const start = readNamedDate('start_at');
  const deadline = readNamedDate('deadline_at');
  const days = parseInt($('drawerBody')?.querySelector('[name="period_days"]')?.value || '', 10);
  if (changed === 'start_at') {
    if (start && !Number.isNaN(days)) setNamedInput('deadline_at', formatDateInput(addDays(start, days)));
    else if (start && deadline) setNamedInput('period_days', dateDiffDays(start, deadline));
  } else if (changed === 'deadline_at') {
    if (start && deadline) setNamedInput('period_days', dateDiffDays(start, deadline));
    else if (deadline && !Number.isNaN(days)) setNamedInput('start_at', formatDateInput(addDays(deadline, -days)));
  } else if (changed === 'period_days') {
    if (!Number.isNaN(days) && start) setNamedInput('deadline_at', formatDateInput(addDays(start, days)));
    else if (!Number.isNaN(days) && deadline) setNamedInput('start_at', formatDateInput(addDays(deadline, -days)));
  }
}
function collectForm() {
  const body = {};
  $('drawerBody').querySelectorAll('input, textarea, select').forEach(el => {
    if (!el.closest('.subrow, .contact-group, .contact-row')) body[el.name] = el.value;
  });
  return body;
}
function collectContactGroups(root = document) {
  const result = {};
  root.querySelectorAll('[data-contact-row]').forEach((row, index) => {
    const categoryKey = row.querySelector('[name=contact_category]')?.value || row.dataset.contactCategory || 'litigation';
    const key = CONTACT_CATEGORIES.some(category => category.key === categoryKey) ? categoryKey : 'litigation';
    const value = name => row.querySelector(`[name=${name}]`)?.value.trim() || '';
    const group = {
      groupId: row.dataset.contactGroupId || value('contact_group_id') || newContactGroupId(),
      roleType: row.querySelector('[name=contact_role_type]')?.value === '承办人' ? '承办人' : '联系人',
      name: value('contact_name'),
      department: value('contact_department'),
      organization: value('contact_organization'),
      phone: value('contact_phone'),
      email: value('contact_email'),
      notes: value('contact_notes'),
      pinned: row.dataset.pinned === 'true',
      order: index,
    };
    if (!contactGroupHasData(group)) return;
    (result[key] ||= []).push(group);
  });
  return result;
}
function readContactDisplaySelections() {
  const result = {};
  seriesDetailContactDisplayColumns().forEach(column => { result[column.key] = []; });
  if (seriesDetailMappings().some(mapping => mapping.target_key === 'memo')) result.__memo__ = ['initialized'];
  document.querySelectorAll('[data-contact-display-column]:checked').forEach(input => {
    const columnKey = input.dataset.contactDisplayColumn || '';
    const groupId = input.dataset.contactGroupId || '';
    if (!columnKey || !groupId) return;
    if (!result[columnKey]) result[columnKey] = [];
    if (!result[columnKey].includes(groupId)) result[columnKey].push(groupId);
  });
  return result;
}
function serializeContactGroups(groups, target) {
  return CONTACT_CATEGORIES.filter(category => category.target === target).map(category => {
    const items = groups[category.key] || [];
    if (!items.length) return '';
    const content = items.map(item => {
      const lines = [
        '【联系人组】',
        `组ID：${item.groupId || newContactGroupId()}`,
        `身份：${item.roleType || '联系人'}`,
        `姓名：${item.name || ''}`,
      ];
      if (String(item.department || '').trim()) lines.push(`部门职务：${String(item.department).trim()}`);
      if (String(item.organization || '').trim()) lines.push(`单位：${String(item.organization).trim()}`);
      lines.push(`电话：${item.phone || ''}`, `邮箱：${item.email || ''}`, `备注：${item.notes || ''}`);
      if (item.pinned) lines.push('置顶：是');
      if (Number.isFinite(Number(item.order))) lines.push(`排序：${Number(item.order)}`);
      return lines.join('\n');
    }).join('\n\n');
    return `【${category.label}】\n${content}`;
  }).filter(Boolean).join('\n\n');
}
async function saveEditor() {
  const editor = state.editing;
  if (!editor || editor.saving) return;
  editor.saving = true;
  try {
    const { tab, item } = editor;
    if (isOfflineReadonly()) {
      requireOnlineAction();
      return;
    }
    const meta = tabMeta[tab];
    const body = collectForm();
    if (tab === 'preservations') {
      const groups = collectPreservationGroups();
      if (!groups.length) {
        toast('请至少填写一组财产保全信息');
        return;
      }
      const draft = editor.renewalMaterials;
      if (draft.nativeChoice) {
        toast('请先完成电脑文件选择');
        return;
      }
      const selected = Object.entries(draft.selected);
      const paths = selected.map(([, material]) => JSON.stringify(material.value));
      if (new Set(paths).size < paths.length) {
        toast('请为两种续封参考材料分别选择文件');
        return;
      }
      const common = { case_id: body.case_id || '', title: body.title || '', renewal_court: body.renewal_court || '' };
      let savedWithMaterials;
      for (let index = 0; index < groups.length; index += 1) {
        const payload = {...common, ...groups[index]};
        const isExisting = Boolean(item?.id) && index === 0;
        const changes = isExisting
          ? Object.keys(PRESERVATION_RENEWAL_MATERIALS).filter(role => draft.selected[role] !== draft.original[role])
            .map(role => [role, draft.selected[role]?.value || ''])
          : selected.map(([role, material]) => [role, material.value]);
        if (changes.length) payload.renewal_materials = Object.fromEntries(changes);
        const url = isExisting ? `${meta.endpoint}/${item.id}` : meta.endpoint;
        const result = await api(url, {
          method: isExisting ? 'PUT' : 'POST',
          headers: {'Content-Type':'application/json'},
          body: JSON.stringify(payload),
        });
        if (changes.some(([, value]) => value)) savedWithMaterials ||= Number(result.id);
      }
      toast(groups.length > 1 ? `已保存 ${groups.length} 组财产保全信息` : '已保存');
      await refreshAll();
      if (state.editing === editor) {
        closeEditor();
        if (savedWithMaterials) await openDetail('preservations', savedWithMaterials);
      }
      return;
    }
    if (tab === 'todos' && !body.remind_at) {
      toast('请先设置待办提醒时间');
      return;
    }
    const url = item?.id ? `${meta.endpoint}/${item.id}` : meta.endpoint;
    await api(url, { method: item?.id ? 'PUT' : 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) });
    toast('已保存');
    await refreshAll();
    if (state.editing === editor) closeEditor();
  } catch (error) {
    if (state.editing === editor) toast(error.message || '保存失败，请重试');
  } finally { editor.saving = false; }
}

async function deleteItem(tab, id) {
  if (isOfflineReadonly() && tab !== 'cases') {
    requireOnlineAction();
    return;
  }
  const message = tab === 'cases'
    ? '确定删除该案件？删除后会进入垃圾站，关联开庭、财产保全、上诉/异议期也会从在办列表和日历中移除。'
    : '确定删除该记录？此操作会同步删除对应的日历事件。';
  openCaseActionDialog('delete', [Number(id)], message, tab);
}
function openCaseActionDialog(action, ids, message, tab='cases') {
  state.pendingCaseDelete = {action, tab, ids: (Array.isArray(ids) ? ids : [ids]).map(Number)};
  const title = $('caseDeleteDialogTitle'), description = $('caseDeleteDialogDescription');
  if (title) title.textContent = action === 'archive' || action === 'series_archive'
    ? '结案并归档？'
    : action === 'series_delete' ? '删除系列案件？'
    : action === 'series_child_archive' ? '结案子案？'
    : action === 'series_child_restore' ? '恢复子案？'
    : action === 'purge' ? '彻底删除案件？' : (tab === 'cases' ? '删除案件？' : '删除记录？');
  if (description) description.textContent = message;
  const confirmButton = $('confirmCaseDeleteButton');
  if (confirmButton) confirmButton.textContent = action === 'archive' || action === 'series_archive' || action === 'series_child_archive' ? '确认结案' : action === 'series_child_restore' ? '确认恢复' : '确认删除';
  $('caseDeleteDialogMask')?.classList.add('show');
  setTimeout(() => $('confirmCaseDeleteButton')?.focus(), 0);
}
function closeCaseDeleteDialog() {
  $('caseDeleteDialogMask')?.classList.remove('show');
  state.pendingCaseDelete = null;
}
async function confirmCaseDelete() {
  const pending = state.pendingCaseDelete;
  if (!pending) return closeCaseDeleteDialog();
  const button = $('confirmCaseDeleteButton');
  if (button?.disabled) return;
  const confirmLabel = button?.textContent;
  if (button) { button.disabled = true; button.textContent = '处理中…'; }
  const {action, tab, ids} = pending;
  try {
  if (action === 'archive') {
    closeCaseDeleteDialog();
    await executeBulkArchiveCases(ids);
    return;
  }
  if (action === 'series_archive') {
    const [seriesId] = ids;
    if (Number(state.seriesWorkspace?.id) === seriesId) await flushSeriesTableEditors();
    await api(`/api/case-manager/series/${seriesId}/archive`, {
      method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({force:true}),
    });
    if (state.pendingCaseDelete === pending) closeCaseDeleteDialog();
    if (Number(state.seriesWorkspace?.id) === seriesId) await closeSeriesWorkspace();
    try {
      await refreshAll();
      toast('系列案件已归档');
    } catch {
      toast('系列案件已归档，列表刷新失败，请手动刷新');
    }
    return;
  }
  if (action === 'series_delete') {
    await api(`/api/case-manager/series/${ids[0]}`, {method:'DELETE'});
    closeCaseDeleteDialog();
    closeSeriesWorkspace();
    await refreshAll();
    toast('系列案件已移入垃圾站');
    return;
  }
  if (action === 'series_child_archive' || action === 'series_child_restore') {
    closeCaseDeleteDialog();
    await setSeriesChildStatus(ids[0], action === 'series_child_archive' ? 'archive' : 'restore', true);
    return;
  }
  if (action === 'purge') {
    await api(`/api/case-manager/cases/${ids[0]}/purge`, {method:'POST'});
    closeCaseDeleteDialog();
    toast('已彻底删除');
    await refreshAll();
    return;
  }
  if (isOfflineReadonly() && tab === 'cases') {
    if (ids.length > 1) ids.forEach(id => enqueueCaseOp({ action: 'delete', id, payload: {} }));
    else enqueueCaseOp({ action: 'delete', id: ids[0], payload: {} });
    closeCaseDeleteDialog();
    toast('案件已离线删除，联网后自动同步');
    await refreshAll(false);
    return;
  }
  if (ids.length > 1 && tab === 'cases') await api('/api/case-manager/cases/bulk-delete', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ ids }) });
  else await api(`${tabMeta[tab].endpoint}/${ids[0]}`, { method: 'DELETE' });
  closeCaseDeleteDialog();
  toast(tab === 'cases' ? (ids.length > 1 ? `已将 ${ids.length} 个案件移入垃圾站` : '已移入垃圾站') : '已删除');
  await refreshAll();
  } catch (e) {
    toast(e.message || (action === 'series_archive' ? '系列案件归档失败，请重试' : '删除失败'));
  } finally {
    if (button) {
      button.disabled = false;
      if (!state.pendingCaseDelete || state.pendingCaseDelete === pending) button.textContent = confirmLabel;
    }
  }
}
