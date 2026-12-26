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
  return '<i class="apex-close-icon-sm" aria-hidden="true"></i>';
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
function contactTableHeadHtml(editable, inlinePins) {
  return `<thead><tr>
    ${!editable ? '<th class="contact-col-actions" scope="col" aria-label="同步通讯录"></th>' : ''}
    ${inlinePins ? '' : `<th class="contact-col-pin" scope="col" aria-label="置顶">${editable ? '排序' : ''}</th>`}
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
function contactColgroupHtml(columns) {
  return `<colgroup>${columns.map(column => `<col class="contact-col-${column}">`).join('')}</colgroup>`;
}
function contactTableEmptyRowHtml(columnCount) {
  return `<tr class="contact-empty-row"><td colspan="${columnCount}"><div class="contact-empty">暂无联系人。点击“编辑”即可添加，或粘贴整段信息让 AI 自动分列。</div></td></tr>`;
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
  const pin = row.pinned ? `<span class="${row.inlinePins ? 'contact-pin-line' : 'contact-pin-mark'}" role="img" aria-label="已置顶" title="已置顶">${row.inlinePins ? '' : contactPinIcon()}</span>` : '';
  return `<tr class="contact-row${row.pinned ? ' is-pinned' : ''}" data-contact-row data-contact-category="${esc(row.category.key)}" data-contact-group-id="${esc(contactGroupId(group))}" data-pinned="${row.pinned}">
    <td class="contact-col-actions"><button class="btn contact-icon-btn contact-sync-btn contact-sync-icon" type="button"${disabled} aria-label="同步通讯录" title="同步到 iCloud 通讯录" onclick="syncContactToICloud(this, '${encoded}')">${contactSyncIcon()}</button></td>
    ${row.inlinePins ? '' : `<td class="contact-col-pin">${pin}</td>`}
    <td class="contact-col-category">${contactCategoryCellHtml(row.category)}</td>
    <td class="contact-col-name">${row.inlinePins ? pin : ''}<span class="contact-name-text${name ? '' : ' is-empty'}"${name ? ` title="${esc(name)}"` : ''}>${esc(name || '未命名')}</span></td>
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
  const inlinePins = !editable && options.inlinePins;
  const columns = ['category', 'name', 'phone', 'dept', 'org', 'email', 'notes'];
  if (!inlinePins) columns.unshift('pin');
  if (editable) columns.push('actions');
  else columns.unshift('actions');
  const includeMemo = options.includeMemo !== false;
  const mappedContacts = (options.mappedContacts || []).filter(contactGroupHasData);
  const rows = contactRowsFromGroups(groups, mappedContacts);
  const body = editable
    ? (rows.length
      ? rows.map(row => contactEditorRowHtml(row)).join('')
      : contactEditorRowHtml({ group: { ...emptyContactGroup(), groupId: newContactGroupId() }, category: CONTACT_CATEGORIES[0], pinned: false }))
    : (rows.length ? rows.map(row => contactViewRowHtml({ ...row, inlinePins })).join('') : contactTableEmptyRowHtml(columns.length));
  const hubClass = `contact-hub contact-table-hub${editable ? ' contact-table-editing' : ''}${options.publicEditor ? ' series-public-contact-editor' : ''}`;
  return `<div class="${hubClass}" data-contact-hub data-contact-case-id="${contactCaseId(item)}">
    ${contactTableToolbarHtml(rows.length, editable)}
    ${editable ? contactSmartAddHtml() : ''}
    <div class="contact-table-shell">
      <div class="detail-table-wrap contact-table-wrap${!editable && rows.length > 3 ? ' contact-table-collapsed' : ''}" ${!editable && rows.length > 3 ? 'tabindex="0" aria-label="联系人列表，可上下滚动"' : ''}>
        <table class="contact-table${editable ? ' contact-edit-table' : (rows.some(row => row.pinned) ? ' has-pins' : '')}">
          ${contactColgroupHtml(columns)}
          ${contactTableHeadHtml(editable, inlinePins)}
          <tbody data-contact-rows>${body}<tr class="contact-no-match-row" data-contact-no-match hidden><td colspan="${columns.length}">没有匹配的联系人，请尝试其他关键词。</td></tr></tbody>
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
  const view = options.memoPreview ? {...contactData, memo: options.memoPreview} : contactData;
  const content = contactTableHtml(groups, view, { mappedContacts, inlinePins: options.inlinePins, includeMemo: Boolean(options.includeMemo || options.memoPreview) });
  return editable ? caseDetailSection('联系与备忘', 'contacts', item, content) : `<section class="detail-section contact-section"><h3><span>联系与备忘</span></h3>${content}</section>`;
}
async function loadHearingContactSection(item) {
  const host = $('hearingContactSection');
  if (!host) return;
  const token = host.dataset.contactToken || '';
  const fallback = () => {
    if (host.closest('.matter-sheet')) {
      host.innerHTML = matterContactSection(item);
      makeDetailFieldsCopyable(host);
      return;
    }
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
      html = host.closest('.matter-sheet') && contactRowsFromGroups(parseContactGroups(caseDetail)).length <= 3
        ? matterContactSection({...caseDetail, case_id: caseId}) || matterContactSection(item)
        : caseContactHub(caseDetail, false);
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
  const hostBody = $('drawerBody').querySelector('.matter-sheet');
  const slots = hostBody.querySelectorAll('.series-group-contact-slot');
  try {
    const seriesData = isOfflineReadonly() ? offlineSeriesData(seriesId) : await api(`/api/case-manager/series/${seriesId}`);
    if (!seriesData) return;
    const columns = (seriesData.profile?.table_columns?.length ? seriesData.profile.table_columns : SERIES_DEFAULT_COLUMNS).filter(column => column.hidden !== true);
    const childById = new Map((seriesData.children || []).map(child => [Number(child.id), child]));
    let filled = 0;
    if (!hostBody.isConnected) return;
    slots.forEach(slot => {
      const entry = {case_id: slot.dataset.contactCaseId};
      const rawChild = childById.get(Number(entry.case_id || 0));
      const child = rawChild ? applySeriesDetailMappings(rawChild, seriesData) : null;
      const contacts = child ? seriesChildContactGroups(child, columns, String(seriesData.title || '')) : [];
      if (!contacts.length) return;
      slot.innerHTML = `<div class="contact-hub"><div class="contact-hub-grid">${contacts.map(({label, group}) => seriesChildContactCard(label, group)).join('')}</div></div>`;
      filled += 1;
    });
    if (filled) makeDetailFieldsCopyable(hostBody);
  } catch (e) { if (hostBody.isConnected) toast(e.message || '系列案联系人加载失败'); }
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
    group.name && group.name !== group.phone && group.name !== group.email && `${group.roleType || '联系人'}：${group.name}`,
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
  const input = "this.closest('.contact-smart-field').querySelector('[data-contact-smart-input]')";
  const action = `<button class="btn primary" type="button" onclick="aiAddContactRow(${input})">AI 分列并添加</button>`;
  return `<div class="contact-smart-add">
    <span class="contact-smart-icon">${contactSparkIcon()}</span>
    <span class="contact-smart-label">智能录入</span>
    <div class="contact-smart-field">
      <textarea class="input" rows="2" data-contact-smart-input placeholder="粘贴姓名、部门、电话等信息，AI 自动整理为表格；Shift+Enter 换行" aria-label="粘贴整段联系人信息" autocomplete="off" onkeydown="handleContactSmartKey(event)"></textarea>
      ${recognitionActions(action, `aiAddContactRow(${input}, agent)`)}
    </div>
  </div>`;
}
function contactEditorRowHtml(row) {
  const split = `<button class="btn contact-icon-btn contact-ai-btn" type="button" aria-label="AI 智能分列本行信息" title="AI 智能分列本行信息" onclick="aiSplitContactRow(this)">${contactSparkIcon()}<span>AI 分列</span></button>`;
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
    <td class="contact-col-actions"><div class="contact-row-actions">
      ${recognitionActions(split, 'aiSplitContactRow(this.previousElementSibling, agent)', {refresh: false})}
      <button class="btn contact-icon-btn contact-sync-btn contact-sync-icon" type="button" aria-label="同步通讯录" title="同步到 iCloud 通讯录" onclick="syncContactToICloud(this)">${contactSyncIcon()}</button><button class="btn contact-icon-btn contact-row-remove" type="button" title="删除联系人" aria-label="删除联系人" onclick="removeContactRow(this)">${contactCloseIcon()}</button></div></td>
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
async function contactSplitRequest(text, agent = '') {
  return api('/api/case-manager/contacts/ai-split', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...recognitionHeaders(agent) },
    body: JSON.stringify({ text }),
  });
}
function contactSplitRows(result) {
  const rows = Array.isArray(result.contacts) ? result.contacts : [result.contact];
  return rows.filter(row => row && ['name', 'department', 'organization', 'phone', 'email', 'notes'].some(key => String(row[key] || '').trim()));
}
function previewContactSplit(text, initialResult, agent = '') {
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
      overlay.innerHTML = `<section class="court-link-dialog court-case-detail-dialog contact-preview-dialog"><div class="court-link-head"><strong>智能分列预览</strong></div><div class="contact-preview-source"><strong>识别原文</strong><div tabindex="0">${esc(text)}</div></div><div class="contact-preview-hint">请核对并修改识别结果，确认后才会录入。重新识别会替换当前预览修改。${result.warning ? `<p>${esc(result.warning)}</p>` : ''}</div><div class="contact-preview-results">${rows.map((row, i) => `<section class="contact-preview-row"><strong>第 ${i+1} 行</strong><div class="contact-preview-grid">${labels.map(([key,label]) => `<label class="${key === 'notes' ? 'contact-preview-notes' : ''}"><span>${label}</span><textarea class="input" rows="${key === 'notes' ? '3' : '1'}" data-preview-row="${i}" data-preview-field="${key}" aria-label="第 ${i+1} 行 ${label}">${esc(row[key] || '')}</textarea></label>`).join('')}</div></section>`).join('') || '<p>未识别到联系人，请重新识别或取消。</p>'}</div><div class="contact-preview-footer"><p data-preview-error role="status"></p><div><button class="btn" data-cancel>撤销此次分列</button><button class="btn" data-retry>${agent ? recognitionAgentNames[agent] : 'AI'} 重新识别</button><button class="btn primary" data-confirm ${rows.length ? '' : 'disabled'}>确认录入</button></div></div></section>`;
      overlay.querySelectorAll('[data-preview-field]').forEach(input => input.addEventListener('input', () => {
        rows[Number(input.dataset.previewRow)][input.dataset.previewField] = input.value;
      }));
      overlay.querySelector('[data-cancel]').onclick = () => finish(null);
      overlay.querySelector('[data-confirm]').onclick = () => finish(result);
      overlay.querySelector('[data-retry]').onclick = async () => {
        busy = true;
        overlay.querySelectorAll('button').forEach(button => button.disabled = true);
        overlay.querySelector('[data-preview-error]').textContent = '正在重新识别…';
        try { result = await contactSplitRequest(text, agent); render(); }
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
async function aiSplitContactRow(button, agent = '') {
  const row = button?.closest?.('.contact-row');
  if (!row || button.disabled) return;
  const fields = ['name', 'department', 'organization', 'phone', 'email', 'notes'];
  const labels = ['姓名', '部门', '单位', '电话', '邮箱', '备注'];
  const read = () => Object.fromEntries(fields.map(key => [key, row.querySelector(`[name=contact_${key}]`)?.value || '']));
  const before = read();
  if (!Object.values(before).some(value => value.trim())) { toast('请先填写姓名、单位、电话等信息再智能分列'); return; }
  const text = fields.map((key, index) => `${labels[index]}：${before[key]}`).join('\n');
  const oldHtml = button.innerHTML;
  setRecognitionBusy(button, true);
  button.setAttribute('aria-busy', 'true');
  button.textContent = '…';
  try {
    let result = await contactSplitRequest(text, agent);
    if (!row.isConnected) return;
    if (JSON.stringify(read()) !== JSON.stringify(before)) {
      toast('本行内容已修改，分列结果未覆盖；请重新分列');
      return;
    }
    result = await previewContactSplit(text, result, agent);
    if (!result || !row.isConnected) return;
    if (JSON.stringify(read()) !== JSON.stringify(before)) { toast('本行内容已修改，分列结果未覆盖；请重新分列'); return; }
    const contacts = contactSplitRows(result);
    if (!contacts.length) throw new Error('未识别到联系人信息，原内容已保留');
    insertSplitContactRows(row, contacts);
    toast(result.warning || `已分列为 ${contacts.length} 行，每行一个联系电话，请核对后保存`);
  } catch (e) {
    toast(e.message);
  } finally {
    setRecognitionBusy(button, false);
    button.removeAttribute('aria-busy');
    button.innerHTML = oldHtml;
  }
}
async function aiAddContactRow(input, agent = '') {
  if (!input || input.disabled) return;
  const owner = state.editing;
  const isCurrent = () => input.isConnected && state.editing === owner;
  const text = String(input.value || '').trim();
  if (!text) { toast('请先粘贴联系人整段信息'); return; }
  const button = input.closest('.contact-smart-field')?.querySelector('button');
  const oldLabel = button?.textContent;
  input.disabled = true;
  if (button) {
    setRecognitionBusy(button, true);
    button.textContent = agent ? `${recognitionAgentNames[agent]} 分列中…` : '正在分列…';
    button.setAttribute('aria-busy', 'true');
  }
  try {
    let result = await contactSplitRequest(text, agent);
    if (!isCurrent()) return;
    result = await previewContactSplit(text, result, agent);
    if (!result || !isCurrent()) return;
    const contacts = contactSplitRows(result);
    if (!contacts.length) throw new Error('未能从这段信息中识别出联系人');
    input.value = '';
    contacts.forEach(contact => addContactRow(input, contact));
    toast(result.warning || `已添加 ${contacts.length} 行，每行一个联系电话，请核对后保存`);
  } catch (e) {
    if (isCurrent()) toast(e.message);
  } finally {
    input.disabled = false;
    if (button) { setRecognitionBusy(button, false); button.textContent = oldLabel; button.removeAttribute('aria-busy'); }
    if (isCurrent()) input.focus();
  }
}
function handleContactSmartKey(event) {
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing || event.keyCode === 229 || event.repeat) return;
  event.preventDefault();
  aiAddContactRow(event.currentTarget);
}
let contactOrgTimer = null;
let contactOrgLookupSequence = 0;
let contactOrgCache = null;
function lookupContactOrganizations(input) {
  if (!input) return;
  hideLookupResults();
  clearTimeout(contactOrgTimer);
  const sequence = ++contactOrgLookupSequence;
  const readQuery = () => String(input.value || '').trim();
  const readCaseId = () => Number(input.closest('[data-contact-case-id]')?.dataset.contactCaseId
    || contactCaseId(state.editing?.item || {})) || 0;
  const query = readQuery();
  const caseId = readCaseId();
  const box = input.closest('.lookup-field')?.querySelector('.court-lookup-results');
  const isCurrent = () => sequence === contactOrgLookupSequence && input.isConnected
    && document.activeElement === input && readQuery() === query && readCaseId() === caseId;
  contactOrgTimer = setTimeout(async () => {
    if (!box || !isCurrent()) return;
    try {
      const key = `${caseId}|${query}`;
      if (contactOrgCache?.key !== key) {
        const url = `/api/case-manager/court-options?q=${encodeURIComponent(query)}&limit=220&include_contacts=1`;
        const data = await api(url + (caseId ? `&case_id=${caseId}` : ''));
        if (!isCurrent()) return;
        contactOrgCache = {key, items: data.items || []};
      }
      renderSimpleLookup(box, contactOrgCache.items, input, query, '使用当前单位并新建');
    } catch (e) {
      if (isCurrent()) toast(e.message);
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
