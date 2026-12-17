
function detailHtml(tab, item) {
  if (tab === 'cases') {
    const basicLocked = !hasCaseClient(item);
    const awaitingClient = state.editing?.isNew && basicLocked;
    const manualStart = awaitingClient && !state.editing.intake?.applied && state.editing.inlineSection !== 'clients';
    const basicSection = basicLocked
      ? `<section class="detail-section case-section-locked" data-case-nav="基础信息"><h3 class="case-section-head case-section-head-locked"><span>基础信息</span><button class="case-section-edit case-section-edit-disabled" type="button" title="先完成“客户信息”添加与保存后方可编辑" disabled>${caseEditIcon()}</button></h3><div class="case-edit-note">请先在下方“客户信息”选定并保存委托客户，随后补充<b>案由</b>与<b>案件名称</b>。</div></section>`
      : caseDetailSection('基础信息', 'basic', item, detailListHtml([
        ['案件名称', item.title],
        ['案件类型', item.case_type],
        ['当前阶段', item.current_stage || '待补充'],
        ['提交时间', fmt(item.created_at)],
        ['更新时间', fmt(item.updated_at)]
      ]));
    return `
      <div class="case-detail-layout${state.editing?.isNew ? '' : ' case-detail-view'}">
      <div class="case-detail-main">
      <section class="detail-section" id="caseAutomationPanel" data-case-nav="文件夹与文书">
        <h3>${caseDetailIcon('folder')}案件文件夹与文书</h3>
        <p class="muted">正在读取案件文件夹和归档文件…</p>
      </section>
      ${awaitingClient ? '' : basicSection}
      ${manualStart ? `
        <section class="detail-section case-manual-start" id="case-detail-clients" data-case-inline-section="clients">
          <div><h3>手动录入</h3><p>也可以手动添加委托客户，再填写当事人、案由和案件名称。</p></div>
          <button class="btn" type="button" onclick="editCaseSection('clients')">添加客户</button>
        </section>` : caseMiniTable('客户信息', 'clients', item, ['客户名称','统一社会信用代码'], customerRows(item))}
      ${caseMiniTable('当事人', 'parties', item, ['类别','地位','名称','统一社会信用代码/公民身份号码'], (item.parties || []).map(p => [p.party_group === 'client' ? '委托人' : '其他当事人', p.role, p.name, p.credit_code]))}
      ${caseNumbersSectionHtml(item)}
      ${caseContactHub(item, true, { inlinePins: !state.editing?.isNew })}
      ${recordList('待办事项', item.todos || [], t => `${fmt(t.remind_at)} ${t.todo_title || ''}`, [
        ['待办事项', t => t.todo_title],
        ['提醒时间', t => fmt(t.remind_at)],
        ['状态', t => t.status],
        ['备注', t => t.notes, true],
        ['更新时间', t => fmt(t.updated_at)]
      ])}
      ${recordList('开庭提醒', item.hearings || [], h => `${fmt(h.hearing_at)} ${h.location || ''}`, [
        ['类型', h => h.reminder_type],
        ['开庭时间', h => fmt(h.hearing_at)],
        ['开庭地点', h => h.location],
        ['案号', h => h.case_no],
        ['受理机构', h => h.court],
        ['更新时间', h => fmt(h.updated_at)],
        ['委托方及对方联系方式', h => h.party_contact, true]
      ])}
      ${recordList('财产保全', item.preservations || [], p => `${dateOnly(p.deadline_at)} ${p.preservation_type || ''}`, [
        ['类型', p => p.preservation_type],
        ['起算时间', p => dateOnly(p.start_at)],
        ['截止时间', p => dateOnly(p.deadline_at)],
        ['期限（年）', p => p.period_years || ''],
        ['保全财产内容', p => p.asset_content, true],
        ['备注', p => p.notes, true],
        ['更新时间', p => fmt(p.updated_at)]
      ])}
      ${recordList('上诉/异议期', item.appeals || [], a => a.reminder_status || `${dateOnly(a.deadline_at)} ${a.appeal_type || ''}`, [
        ['类型', a => a.appeal_type],
        ['起算时间', a => a.reminder_status === '待核送达日' ? '' : dateOnly(a.start_at)],
        ['期限（天）', a => a.reminder_status ? '' : a.period_days || ''],
        ['截止时间', a => a.reminder_status ? '' : dateOnly(a.deadline_at)],
        ['案号及受理机构', a => formatCaseNoCourt(a.case_no, a.court), true],
        ['更新时间', a => fmt(a.updated_at)],
        ['裁判机关经办人联系方式', a => a.court_contact, true],
        ['委托方及对方联系方式', a => a.party_contact, true]
      ])}
      </div>
      <div class="case-detail-side" aria-label="案件同步与数据日志">
        <div class="case-detail-side-content">
          ${courtOnlineAsideHtml(item)}
          ${auditLogPanel(item.audit_logs || [])}
        </div>
      </div>
      </div>
      ${courtOnlineActivityPanel(item)}
    `;
  }
  if (tab === 'todos') {
    return detailSection('待办事项', [
      ['案件名称', item.title],
      ['待办事项', item.todo_title],
      ['首次提醒时间', fmt(item.remind_at)],
      ['重复提醒', TODO_RECURRENCE_LABELS[item.recurrence] || '不重复'],
      ['状态', item.status],
      ['备注', item.notes, true],
      ['更新时间', fmt(item.updated_at)]
    ]);
  }
  if (tab === 'hearings') {
    return `
      ${detailSection('开庭提醒', [
        ['案件名称', item.title],
        ['类型', item.reminder_type],
        ['开庭时间', fmt(item.hearing_at)],
        ['开庭地点', item.location],
        ['更新时间', fmt(item.updated_at)]
      ])}
      ${miniTable('案号及受理机构', ['案号','受理机构'], caseNoCourtRows(item.case_no, item.court))}
      <div id="hearingContactSection" data-contact-token="drawer-hearing-${Number(item.id || 0)}" data-contact-case-id="${Number(item.case_id || 0)}"><section class="detail-section contact-section"><h3>联系与备忘</h3><div class="contact-hub"><div class="contact-hub-grid"><span class="contact-empty">正在加载联系方式…</span></div></div></section></div>
    `;
  }
  if (tab === 'preservations') {
    return preservationRenewalDetailHtml(item) + detailSection('财产保全', [
      ['案件名称', item.title],
      ['类型', item.preservation_type],
      ['保全财产内容', item.asset_content],
      ['起算时间', dateOnly(item.start_at)],
      ['截止时间', dateOnly(item.deadline_at)],
      ['期限（年）', item.period_years ?? ''],
      ['原保全法院', item.renewal_court],
      ['备注', item.notes],
      ['更新时间', fmt(item.updated_at)]
    ]);
  }
  const appealDates = item.reminder_status ? [
    ['状态', item.reminder_status],
    [item.reminder_status === '待核送达日' ? '短信接收日期' : '判决送达日期', dateOnly(item.start_at)],
    ['核对说明', item.notes, true],
  ] : [
    ['起算时间', dateOnly(item.start_at)],
    ['期限（天）', item.period_days ?? ''],
    ['截止时间', dateOnly(item.deadline_at)],
  ];
  return `
    ${detailSection('上诉/异议期', [
      ['案件名称', item.title],
      ['类型', item.appeal_type],
      ...appealDates,
      ['更新时间', fmt(item.updated_at)]
    ])}
    ${miniTable('案号及受理机构', ['案号','受理机构'], caseNoCourtRows(item.case_no, item.court))}
    ${detailSection('联系方式', [
      ['裁判机关经办人联系方式', item.court_contact, true],
      ['委托方及对方联系方式', item.party_contact, true]
    ])}
  `;
}

function preservationRenewalDetailHtml(item) {
  return `<section class="preservation-renewal-detail" id="preservationRenewalDetail" aria-label="续封申请书">${preservationRenewalDetailContent(item)}</section>`;
}

function preservationRenewalFiles(item) {
  if (Array.isArray(item.renewal_files)) return item.renewal_files.filter(file => typeof file === 'string' && file);
  return item.renewal_file ? [item.renewal_file] : [];
}

function preservationRenewalDetailContent(item) {
  const labels = { generated: '续封申请书已生成', failed: '续封申请书生成待处理', processing: '正在生成续封申请书' };
  const label = Object.hasOwn(labels, item.renewal_status) ? labels[item.renewal_status] : '';
  const needsMaterials = !Number(item.renewal_material_count);
  const generated = item.renewal_status === 'generated';
  const processing = item.renewal_status === 'processing';
  const local = canBindPreservationRenewalMaterials();
  const files = preservationRenewalFiles(item);
  const canGenerate = local && (!needsMaterials || files.length) && Boolean(dateOnly(item.deadline_at)) &&
    !/解除|^(行为|证据)保全$/.test(item.preservation_type || '');
  const message = item.renewal_message || (generated ? '请核对申请书，及时签字并邮寄。' : '');
  return `
    ${label ? `<div class="preservation-renewal-callout" data-tone="${generated ? 'success' : item.renewal_status === 'failed' ? 'attention' : 'neutral'}">
      <div role="status" id="preservationRenewalDetailStatus" tabindex="-1"><strong>${label}</strong>${message ? `<p>${esc(message)}</p>` : ''}</div>
      ${files.map(file => `<p class="preservation-renewal-file">案件文件夹 / ${esc(file)}</p>`).join('')}
      ${local && files.length ? '<button class="btn" type="button" onclick="openPreservationRenewalFolder()">打开文件夹</button>' : ''}
    </div>` : ''}
    ${needsMaterials && !generated ? `<div class="preservation-renewal-callout" data-tone="attention">
      <strong>建议绑定续封参考材料</strong>
      <p>${PRESERVATION_RENEWAL_BINDING_HINT}</p>
      ${local ? '<button class="btn" type="button" onclick="editPreservationRenewalMaterials()">绑定参考材料</button>' : ''}
    </div>` : ''}
    ${canGenerate && !processing ? `<div class="preservation-renewal-detail-actions"><button class="btn" type="button" onclick="generatePreservationRenewal()">${files.length ? '重新生成续封申请书' : '立即生成续封申请书'}</button></div>` : ''}`;
}

async function editPreservationRenewalMaterials() {
  const editor = await openEditor('preservations', state.editing?.item);
  if (editor && state.editing === editor) {
    const folderButton = $('preservation-material-preservation_notice');
    (folderButton?.disabled ? folderButton.nextElementSibling : folderButton)?.focus();
  }
}

function applyPreservationRenewalStatus(editor, result, focus = false) {
  const item = editor.item;
  const updates = { renewal_status: result.renewal_status, renewal_message: result.renewal_message, renewal_file: result.renewal_file, renewal_files: result.renewal_files };
  Object.assign(item, updates);
  const listed = (state.items.preservations || []).find(record => Number(record.id) === Number(item.id) &&
    Number(record.case_id) === Number(item.case_id) && dateOnly(record.deadline_at) === dateOnly(item.deadline_at));
  if (listed) Object.assign(listed, updates);
  const host = $('preservationRenewalDetail');
  if (state.editing === editor && host) {
    host.innerHTML = preservationRenewalDetailContent(item);
    if (focus) $('preservationRenewalDetailStatus')?.focus({ preventScroll: true });
  }
}

function pollPreservationRenewal(editor) {
  if (editor.renewalPoll || editor.item.renewal_status !== 'processing') return;
  const item = editor.item;
  const params = new URLSearchParams({ case_id: item.case_id, deadline: dateOnly(item.deadline_at) });
  let failures = 0;
  const stopPoll = () => { clearInterval(editor.renewalPoll); editor.renewalPoll = null; };
  const poll = async () => {
    if (state.editing !== editor) { stopPoll(); return; }
    try {
      const result = await api(`/api/case-manager/preservations/${Number(item.id)}/renewal?${params}`, { bypassOffline: true });
      failures = 0;
      if (result.renewal_status !== 'processing') {
        stopPoll();
        applyPreservationRenewalStatus(editor, result, document.activeElement === $('preservationRenewalDetailStatus'));
      }
    } catch (error) {
      failures += 1;
      if (failures >= 3 || error.status === 409 || error.status === 404) {
        stopPoll();
        if (state.editing === editor) toast(error.message || '无法更新续封申请书生成状态');
      }
    }
  };
  editor.renewalPoll = (window.ApexLifecycle?.interval || window.setInterval)(poll, 2500);
}

async function generatePreservationRenewal() {
  const editor = state.editing, item = editor?.item;
  if (!item?.id || (!item.renewal_material_count && !preservationRenewalFiles(item).length) || item.renewal_status === 'processing') return;
  const regenerate = preservationRenewalFiles(item).length > 0;
  const previous = { renewal_status: item.renewal_status, renewal_message: item.renewal_message, renewal_file: item.renewal_file, renewal_files: item.renewal_files };
  applyPreservationRenewalStatus(editor, { ...previous, renewal_status: 'processing', renewal_message: '' }, true);
  try {
    const result = await api(`/api/case-manager/preservations/${Number(item.id)}/renewal/generate`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ case_id: item.case_id, deadline: dateOnly(item.deadline_at), regenerate }),
    });
    applyPreservationRenewalStatus(editor, result, state.editing === editor && document.activeElement === $('preservationRenewalDetailStatus'));
    if (state.editing === editor) pollPreservationRenewal(editor);
  } catch (error) {
    applyPreservationRenewalStatus(editor, previous);
    if (state.editing === editor) toast(error.message || '无法启动续封申请书生成');
  }
}

async function openPreservationRenewalFolder() {
  const item = state.editing?.item;
  if (!item?.id || !preservationRenewalFiles(item).length) return;
  try {
    await api(`/api/case-manager/preservations/${Number(item.id)}/renewal/open-folder`, { method: 'POST' });
  } catch (error) {
    toast(error.message || '无法打开续封文件夹');
  }
}

function detailSection(title, rows) {
  return `<section class="detail-section"><h3>${esc(title)}</h3>${detailListHtml(rows)}</section>`;
}
function detailListHtml(rows) {
  return `<dl class="detail-list">${rows.map(([k, v, wide]) => {
    const value = v || '';
    const isWide = wide || String(value).length > 100 || String(value).includes('\n');
    return `<dt class="${isWide ? 'wide-label' : ''}">${esc(k)}</dt><dd class="${isWide ? 'wide-value' : ''}">${esc(value)}</dd>`;
  }).join('')}</dl>`;
}
function caseEditIcon() {
  return `<svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="m10.9 2.2 2.9 2.9M3 13l2.2-.5 8.2-8.2a1.15 1.15 0 0 0-1.6-1.6L3.6 10.8 3 13Z" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
}
function courtOnlineAsideHtml(item) {
  const co = item.court_online || { cases: [], layy: [] };
  const metaPartsHtml = parts => parts.filter(Boolean)
    .map(part => `<span class="co-link-meta-part">${esc(part)}</span>`).join('');
  const caseCards = (co.cases || []).map(c => {
    const updatedAt = fmt(c.update_date || c.filing_date) || '';
    return `
    <div class="co-link-row co-link-expandable" onclick="if (!event.target.closest('.co-link-expand')) toggleCourtOnlineCard(this,'cases',${Number(c.id)})">
      <button class="co-link-head" type="button" aria-expanded="false" aria-label="官网案件详情 ${esc(c.case_number || c.case_name || '')}">
        <span class="co-link-badges">
          <span class="co-link-caret" aria-hidden="true"></span>
          <span class="court-kind-badge kind-cases">${esc(c.business_type || '案件')}</span>
          ${courtStageBadge(c.stage)}
        </span>
        <span class="co-link-date" title="更新时间：${esc(updatedAt || '—')}">${esc(dateOnly(c.update_date || c.filing_date) || '—')}</span>
      </button>
      <div class="co-link-title" title="${esc(c.case_name || '')}">${esc(c.case_name || c.case_number || '官网案件')}</div>
      <div class="co-link-meta">${metaPartsHtml([c.case_number, c.court_name, c.judge ? `承办 ${c.judge}` : ''])}</div>
      <div class="co-link-foot">
        <div class="co-link-actions">
          <button class="court-action co-link-secondary" type="button" data-query="${esc(c.case_number || '')}" onclick="event.stopPropagation();courtJumpToKind('cases', this.dataset.query)">在一张网中查看</button>
          <button class="court-action co-link-sync" type="button" onclick="event.stopPropagation();openCourtSyncPlan(${Number(item.id)}, ${Number(c.id)})" title="智能检测官网案件信息并同步到本案对应字段">同步到案件</button>
        </div>
      </div>
      <div class="co-link-expand" inert><div class="co-link-expand-inner"></div></div>
    </div>`;
  }).join('');
  const layyCards = (co.layy || []).map(l => {
    const updatedAt = fmt(l.update_date || l.filed_date) || '';
    const layyRows = [
      ['法院', l.court_name], ['案件类型', l.case_type],
      ['案由', l.cause], ['法院审核状态', courtLayyReviewStatusText(l)],
      ['官网流程状态', courtLayyStatusText(l.status)],
      ['申请人', l.applicant], ['申请时间', fmt(l.apply_time || l.filed_date)],
      ['提交时间', fmt(l.submit_time)], ['承办人', l.judge],
      ['当事人', l.parties], ['审核意见', l.review_comment],
      ['登记日期', fmt(l.filed_date)], ['更新时间', fmt(l.update_date)],
    ].filter(([, v]) => String(v || '').trim());
    return `
    <div class="co-link-row co-link-expandable" onclick="if (!event.target.closest('.co-link-expand')) toggleCourtOnlineCard(this,'layy',0)">
      <button class="co-link-head" type="button" aria-expanded="false" aria-label="立案预约详情 ${esc(l.case_name || l.cause || '')}">
        <span class="co-link-badges">
          <span class="co-link-caret" aria-hidden="true"></span>
          <span class="court-kind-badge kind-layy">立案预约</span>
        </span>
        <span class="co-link-date" title="更新时间：${esc(updatedAt || '—')}">${esc(dateOnly(l.update_date || l.filed_date) || '—')}</span>
      </button>
      <div class="co-link-title" title="${esc(l.case_name || '')}">${esc(l.case_name || l.cause || '立案预约')}</div>
      <div class="co-link-meta">${metaPartsHtml([l.court_name, l.case_type, courtLayyReviewStatusText(l)])}</div>
      <div class="co-link-foot">
        <div class="co-link-actions">
          <button class="court-action co-link-secondary" type="button" data-query="${esc(l.case_name || l.cause || '')}" onclick="event.stopPropagation();courtJumpToKind('layy', this.dataset.query)">在一张网中查看</button>
        </div>
      </div>
      <div class="co-link-expand" inert><div class="co-link-expand-inner">${layyRows.length ? `<div class="co-expand-grid">${courtInlineFieldRows(layyRows)}</div>` : '<div class="co-link-loading">暂无更多信息</div>'}</div></div>
    </div>`;
  }).join('');
  const cards = (caseCards ? `<div class="co-link-group">${caseCards}</div>` : '') + (layyCards ? `<div class="co-link-group">${layyCards}</div>` : '');
  if (!cards) return '';
  return `<aside class="audit-panel co-online-panel" data-case-nav="一张网同步">
    <div class="audit-panel-head"><h3>${caseDetailIcon('sync')}一张网同步</h3><span>${(co.cases || []).length + (co.layy || []).length} 条记录</span></div>
    <div class="audit-list">${cards}</div>
  </aside>`;
}
function courtOnlineActivityPanel(item) {
  const co = item.court_online || {};
  const records = co.records || [];
  const hearings = co.hearings || [];
  const kindLabel = { todo: '待办', message: '消息', delivery: '电子送达' };
  const deliveryPending = records.filter(row => row.kind === 'delivery' && row.delivery_status === '1').length;
  const unread = records.filter(row => row.unread).length;
  const countPills = [
    records.filter(row => row.kind === 'delivery').length ? `电子送达 ${records.filter(row => row.kind === 'delivery').length}` : '',
    records.filter(row => row.kind === 'message').length ? `消息 ${records.filter(row => row.kind === 'message').length}` : '',
    hearings.length ? `开庭 ${hearings.length}` : '',
  ].filter(Boolean);
  const recordCards = records.map(row => {
    const title = row.title || (row.kind === 'delivery' ? '电子送达' : '法院通知');
    const desc = row.content || [row.case_number || row.case_name, row.court_name].filter(Boolean).join(' · ') || '暂无摘要';
    const status = row.kind === 'delivery'
      ? (row.delivery_status === '1' ? '待签收' : row.delivery_status === '2' ? '已签收' : '')
      : row.unread ? '未读' : '';
    const meta = [row.case_number || row.case_name, row.court_name, status].filter(Boolean).join(' · ');
    const query = row.case_number || row.case_name || title;
    return `<button class="court-activity-item" type="button" data-court-kind="${esc(row.kind || '')}" data-court-query="${esc(query)}" onclick="courtJumpToKindFromElement(this)" title="在一张网中查看">
      <div class="court-activity-item-top"><span class="court-kind-badge kind-${esc(row.kind || 'default')}">${esc(kindLabel[row.kind] || '法院通知')}</span><time>${esc(fmt(row.published_at || row.updated_at) || '—')}</time></div>
      <div class="court-activity-item-title">${esc(title)}</div>
      <div class="court-activity-item-desc">${esc(desc)}</div>
      ${meta ? `<div class="court-activity-item-meta">${esc(meta)}</div>` : ''}
    </button>`;
  });
  const hearingCards = hearings.map(row => {
    const title = row.hearing_type || '开庭提醒';
    const desc = [row.case_name || row.case_number, row.location].filter(Boolean).join(' · ') || '暂无地点信息';
    const meta = [row.court_name, row.judge ? `承办 ${row.judge}` : '', row.status].filter(Boolean).join(' · ');
    const query = row.case_number || row.case_name || '';
    return `<button class="court-activity-item" type="button" data-court-kind="hearings" data-court-query="${esc(query)}" onclick="courtJumpToKindFromElement(this)" title="在一张网中查看">
      <div class="court-activity-item-top"><span class="court-kind-badge kind-hearings">开庭提醒</span><time>${esc(fmt(row.hearing_at || row.updated_at) || '—')}</time></div>
      <div class="court-activity-item-title">${esc(title)}</div>
      <div class="court-activity-item-desc">${esc(desc)}</div>
      ${meta ? `<div class="court-activity-item-meta">${esc(meta)}</div>` : ''}
    </button>`;
  });
  // 卡片保持简要浏览：优先展示最近的送达/消息和最多三条开庭提醒，完整记录仍可在一张网中查看。
  const cards = [...recordCards.slice(0, 5), ...hearingCards.slice(0, 3)];
  return `<section class="court-activity-panel" aria-label="一张网关联动态" data-case-nav="一张网动态">
    <div class="court-activity-head">
      <div class="court-activity-title"><h3>一张网关联动态</h3><span class="court-activity-source">送达、消息、开庭提醒</span></div>
      <div class="court-activity-summary"><span class="court-activity-count">共 ${records.length + hearings.length} 条</span>${countPills.map(label => `<span class="court-activity-count">${esc(label)}</span>`).join('')}${unread || deliveryPending ? `<span class="court-activity-count has-unread">${deliveryPending ? `待签收 ${deliveryPending}` : `未读 ${unread}`}</span>` : ''}</div>
    </div>
    ${cards.length ? `<div class="court-activity-list">${cards.join('')}</div>` : '<div class="court-activity-empty">暂无关联的一张网送达、消息或开庭提醒。</div>'}
  </section>`;
}
function courtJumpToKindFromElement(element) {
  courtJumpToKind(element?.dataset?.courtKind || '', element?.dataset?.courtQuery || '');
}
function courtInlineFieldRows(rows) {
  return rows.map(([label, value]) => {
    const text = String(value || '');
    const full = text.length > 16 || /[\n，,、]/.test(text);
    return `<div class="co-expand-field${full ? ' co-expand-full' : ''}"><dt>${esc(label)}</dt><dd>${esc(text)}</dd></div>`;
  }).join('');
}
function courtInlineCaseHtml(d) {
  const rows = [
    ['案由', d.cause],
    ['案件类别', d.case_category], ['审理程序', d.procedure],
    ['原审案号', d.original_number], ['承办法院', d.current_court],
    ['移送法院', d.transfer_court], ['承办部门', d.department],
    ['承办法官', d.judge], ['裁判方式', d.adjudication],
    ['立案日期', d.filing_date], ['结案日期', d.judgment_date],
    ['送达日期', d.served_date], ['开庭时间', d.hearing_at],
    ['立案标的额', d.amount], ['官网账号', d.account],
  ].filter(([, v]) => String(v || '').trim());
  const linked = Number(d.linked_case_id || 0);
  const footer = linked
    ? `<div class="co-expand-foot"><span>已关联本地案件</span><button class="court-action primary" type="button" onclick="event.stopPropagation();openDetail('cases', ${linked})">打开本地案件</button></div>`
    : '';
  return `<div class="co-expand-grid">${courtInlineFieldRows(rows)}</div>${footer}`;
}
async function toggleCourtOnlineCard(row, kind, id) {
  if (!row) return;
  const expanding = !row.classList.contains('expanded');
  row.classList.toggle('expanded', expanding);
  row.querySelector('.co-link-head').setAttribute('aria-expanded', String(expanding));
  row.querySelector('.co-link-expand').inert = !expanding;
  if (!expanding || kind !== 'cases') return;
  const inner = row.querySelector('.co-link-expand-inner');
  if (!inner) return;
  try {
    inner.innerHTML = '<div class="co-link-loading">正在加载官网详情…</div>';
    const d = await api(`${CO_API}/cases/${Number(id)}/detail`);
    if (!row.isConnected || !row.classList.contains('expanded')) return;
    inner.innerHTML = courtInlineCaseHtml(d);
    makeDetailFieldsCopyable(inner);
    row.dataset.loaded = '1';
  } catch (e) {
    if (row.isConnected && row.classList.contains('expanded')) {
      inner.innerHTML = `<div class="co-link-loading">${esc(e.message || '详情加载失败')}</div>`;
    }
  }
}
function courtJumpToKind(kind, query) {
  if (window.parent && window.parent !== window) {
    window.parent.postMessage({ type: 'openCourtOnline', kind, query: String(query || '').trim() }, location.origin);
    return;
  }
  if (activeTab !== 'courtOnline') switchTab('courtOnline');
  state.courtOnline.kind = kind;
  state.courtOnline.q = String(query || '').trim();
  state.courtOnline.page = 1;
  state.courtOnline.unread = false;
  loadCourtOnline();
}
function hasCaseClient(item) {
  const it = item || state.editing?.item;
  if (!it) return false;
  return ((it.client_profiles || []).length) > 0 || ((it.parties || []).some(p => p.party_group === 'client'));
}
function caseSectionHead(title, section, accessory = '') {
  const titleText = esc(title);
  const editing = state.editing?.inlineSection === section;
  const locked = section !== 'clients' && !hasCaseClient();
  const tools = editing
    ? `<span class="case-section-tools"><button class="btn" type="button" onclick="cancelCaseSectionEdit()">取消</button><button class="btn primary" type="button" onclick="saveCaseSection('${section}')">保存</button></span>`
    : locked
      ? `<button class="case-section-edit case-section-edit-disabled" type="button" aria-label="编辑${titleText}" title="确认委托客户后可编辑" disabled>${caseEditIcon()}</button>`
      : `<button class="case-section-edit" type="button" onclick="editCaseSection('${section}')" aria-label="编辑${titleText}" title="编辑${titleText}">${caseEditIcon()}</button>`;
  return `<h3 class="case-section-head${locked ? ' case-section-head-locked' : ''}"><span>${caseDetailIcon(section)}${titleText}</span>${editing ? '' : accessory}${tools}</h3>`;
}
function caseDetailSection(title, section, item, content, accessory = '') {
  const editing = state.editing?.inlineSection === section;
  const locked = section !== 'clients' && !hasCaseClient();
  return `<section class="detail-section case-editable-section${locked ? ' case-section-locked' : ''}" id="case-detail-${section}" data-case-inline-section="${section}" data-case-nav="${esc(title)}">${caseSectionHead(title, section, accessory)}${editing ? caseSectionEditorHtml(section, item) : content}</section>`;
}
// A compact row shows the same column labels beside its values. Keep them out of the copied text.
function caseReadOnlyTable(headers, rows, tableClass = '') {
  return `<table class="mini-table ${tableClass}">
    <thead><tr>${headers.map(h => `<th scope="col">${esc(h)}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(row => `<tr>${row.map((value, i) => `<td data-label="${esc(headers[i])}">${esc(value || '')}</td>`).join('')}</tr>`).join('')}</tbody>
  </table>`;
}
function caseMiniTable(title, section, item, headers, rows) {
  const content = rows.length
    ? `<div class="detail-table-wrap">${caseReadOnlyTable(headers, rows)}</div>`
    : section === 'clients'
      ? `<div class="case-add-client-empty"><button class="case-add-client-btn" type="button" onclick="editCaseSection('clients')">添加客户</button></div>`
      : '<div class="empty">暂无数据</div>';
  return caseDetailSection(title, section, item, content);
}
function caseNumberDisplayValues(number) {
  return [number.number_type, number.case_no, number.court].map(value => String(value ?? '').trim());
}
function readLegacyCaseNumberDisplay(caseId) {
  if (!caseId) return new Set();
  try {
    const stored = JSON.parse(localStorage.getItem(`cm_case_numbers_display:${caseId}`) || '[]');
    return new Set(Array.isArray(stored) ? stored : []);
  } catch (_) {
    return new Set();
  }
}
function caseNumberDisplayRows(item, rows) {
  const selection = item.case_number_display_selection;
  if (!Array.isArray(selection)) {
    const legacy = readLegacyCaseNumberDisplay(item.id);
    return new Set(rows.filter(row => legacy.has(caseNumberDisplayValues(row).join('||'))));
  }
  const normalizeNumber = number => number.replace(/\s+/g, '').replace(/\(/g, '（').replace(/\)/g, '）');
  const byFields = new Map();
  const byCaseNumber = new Map();
  for (const row of rows) {
    const values = caseNumberDisplayValues(row);
    byFields.set(JSON.stringify(values), row);
    const number = normalizeNumber(values[1]);
    if (number) byCaseNumber.set(number, byCaseNumber.has(number) ? null : row);
  }
  const selected = new Set();
  for (const [type, number, court] of selection) {
    const exact = byFields.get(JSON.stringify([type, number, court]));
    if (exact) {
      selected.add(exact);
      continue;
    }
    // A court sync can fill in the stage or institution for an existing number.
    const match = byCaseNumber.get(normalizeNumber(number));
    if (match && (!type || type === match.number_type) && (!court || court === match.court)) {
      selected.add(match);
    }
  }
  return selected;
}
function caseNumbersSectionHtml(item) {
  const rows = item.case_numbers || [];
  const content = rows.length ? caseNumberViewTableHtml(item, rows) : '<div class="empty">暂无数据</div>';
  const dates = rows.length && !state.editing?.isNew
    ? `<button type="button" class="case-number-step" aria-controls="caseNumberScroll" title="左右滑动或点击切换案号与日期" onclick="stepCaseNumberTable(this)">查看日期</button>` : '';
  return caseDetailSection('案号', 'numbers', item, content, dates);
}
// 概览与日期共用表格，手势和按钮都以同一组列边界定位。窄窗按审级分两次查看。
function caseNumberNextStep(wrap) {
  const cells = wrap.querySelector('thead tr').cells;
  const end = wrap.scrollWidth - wrap.clientWidth;
  const first = cells[0].offsetWidth + cells[2].offsetWidth;
  const split = first < end - 2;
  if (wrap.scrollLeft >= end - 2) return { left: 0, label: '返回概览' };
  if (!split || wrap.scrollLeft < first - 2) return { left: split ? first : end, label: '查看日期' };
  return { left: end, label: '二审日期' };
}
function syncCaseNumberStep(wrap) {
  const button = wrap.parentElement.querySelector('.case-number-step');
  if (!button) return;
  const { left, label } = caseNumberNextStep(wrap);
  if (button.textContent !== label) button.textContent = label;
  button.classList.toggle('is-back', left === 0);
}
function stepCaseNumberTable(button) {
  const wrap = $(button.getAttribute('aria-controls'));
  const { left } = caseNumberNextStep(wrap);
  wrap.scrollTo({ left, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' });
}
function caseNumberViewTableHtml(item, rows) {
  const selected = caseNumberDisplayRows(item, rows);
  const expanded = state.editing?.caseNumbersExpanded === true;
  const hasSelection = selected.size > 0 && selected.size < rows.length;
  const showAll = !hasSelection || expanded;
  const visibleRows = showAll ? rows : rows.filter(row => selected.has(row));
  const table = caseReadOnlyTable(
    ['阶段', '案号', '受理机构', '一审立案时间', '一审判决送达日期', '二审立案时间', '二审判决送达日期'],
    visibleRows.map(n => [n.number_type, n.case_no, n.court, dateOnly(n.first_filing_at), dateOnly(n.first_judgment_served_at), dateOnly(n.second_filing_at), dateOnly(n.second_judgment_effective_at)]),
    'case-number-mini'
  );
  const bar = !hasSelection ? '' : `<div class="case-no-collapse-bar">${showAll
    ? `<span class="case-no-collapse-text">已展示全部 ${rows.length} 个案号</span><button class="btn" type="button" onclick="toggleCaseNumbersExpand()">收起</button>`
    : `<span class="case-no-collapse-text">已展示 ${visibleRows.length} 个案号，其余 ${rows.length - visibleRows.length} 个已折叠（编辑中可调整展示的案号）</span><button class="btn" type="button" onclick="toggleCaseNumbersExpand()">展开全部</button>`}</div>`;
  const attrs = state.editing?.isNew ? '' : 'id="caseNumberScroll" tabindex="0" role="region" aria-label="案号，左右滑动查看立案和判决送达日期" onscroll="syncCaseNumberStep(this)"';
  return `<div class="detail-table-wrap" ${attrs}>${table}</div>${bar}`;
}
function rerenderCaseNumbersSection() {
  const item = state.editing?.item;
  if (!item || state.editing?.tab !== 'cases') return;
  const section = document.querySelector('[data-case-inline-section="numbers"]');
  if (!section) return renderOpenCaseDetail();
  section.outerHTML = caseNumbersSectionHtml(item);
  makeDetailFieldsCopyable(document.querySelector('[data-case-inline-section="numbers"]'));
}
function toggleCaseNumbersExpand() {
  if (!state.editing) return;
  state.editing.caseNumbersExpanded = !state.editing.caseNumbersExpanded;
  rerenderCaseNumbersSection();
}
function inlinePartyRow(p = {}, section = 'parties') {
  const clientOnly = section === 'clients';
  const group = clientOnly ? 'client' : (p.party_group || 'client');
  return `<tr data-inline-party-row>
    <td><select class="input" data-party-group onchange="syncInlinePartyGroupLookup(this)" ${clientOnly ? 'disabled' : ''}><option value="client" ${group === 'client' ? 'selected' : ''}>委托人</option><option value="other" ${group === 'other' ? 'selected' : ''}>其他当事人</option></select></td>
    <td><input class="input" data-party-role value="${esc(p.role || '')}" placeholder="地位" autocomplete="off" oninput="lookupPartyRoles(this)" onfocus="lookupPartyRoles(this)"></td>
    <td><div class="lookup-field"><input class="input" data-party-name value="${esc(p.name || '')}" placeholder="点击选择或搜索名称" autocomplete="off" oninput="lookupPartyName(this)" onfocus="lookupPartyName(this)"><div class="lookup-results"></div></div></td>
    <td><input class="input" data-party-credit-code value="${esc(p.credit_code || '')}" placeholder="统一社会信用代码或身份证号"></td>
    <td class="detail-edit-remove"><button class="btn" type="button" onclick="this.closest('tr').remove()" title="删除">×</button></td>
  </tr>`;
}
async function lookupPartyName(input) {
  hideLookupResults();
  const row = input.closest('[data-inline-party-row]');
  const group = row?.querySelector('[data-party-group]')?.value === 'client' ? 'clients' : 'opponents';
  const q = input.value.trim();
  try {
    const items = group === 'clients' && window.ApexAPI
      ? (await ApexAPI.searchClients(q, 12)).map(client => ({
          id: client.id, value: client.name, label: client.name,
          identity_code: client.identity_code,
          meta: [client.client_type, client.identity_code].filter(Boolean).join(' · '),
        }))
      : (await api(`/api/case-manager/series-options?kind=${encodeURIComponent(group)}&q=${encodeURIComponent(q)}&limit=12`)).items || [];
    renderProfileLookup(input, items, q, '使用当前名称', (profile, target) => {
      const code = target.closest('[data-inline-party-row]')?.querySelector('[data-party-credit-code]');
      if (code) code.value = profile.identity_code || '';
    });
  } catch (e) {}
}
let mountedClientPickers = [];
function destroyMountedClientPickers() {
  mountedClientPickers.forEach(picker => { try { picker.destroy(); } catch (_) { /* 已销毁则忽略 */ } });
  mountedClientPickers = [];
}
function mountMasterClientPickers(root) {
  if (!window.ApexClientPicker) return;
  (root || document).querySelectorAll('[data-client-table-row]').forEach(row => {
    const input = row.querySelector('[data-client-name]');
    const menu = row.querySelector('.lookup-results');
    if (!input || !menu || ApexClientPicker.forInput(input)) return;
    mountedClientPickers.push(ApexClientPicker.attach({
      input,
      menu,
      mode: 'single',
      onInput() { renderMasterClientSyncHint(); },
      onSelect(item) {
        row.dataset.clientId = String(Number(item.id || 0));
        const code = row.querySelector('[data-client-code]');
        if (code) code.value = item.identity_code || '';
        syncMasterClientToParties({ id: Number(item.id || 0), name: item.name, identity_code: item.identity_code || '' });
        renderMasterClientSyncHint();
        toast('客户已同步到“当事人·委托人”，可在“当事人”卡片设置委托人地位');
      },
    }));
  });
}
function renderProfileLookup(input, items, query, createLabel, onSelect) {
  const box = lookupBoxForInput(null, input);
  if (!box) return;
  const profiles = (items || []).filter(item => item?.value || item?.label).slice(0, 12);
  if (!profiles.length && !query) { box.classList.remove('show'); box.innerHTML = ''; return; }
  box._lookupInput = input;
  box._profileItems = profiles;
  box._profileOnSelect = onSelect;
  const optionHtml = profiles.map((profile, index) => `<button class="lookup-option" type="button" onclick="selectProfileLookup(this,${index})"><strong>${esc(profile.label || profile.value)}</strong>${profile.meta ? `<span>${esc(profile.meta)}</span>` : ''}</button>`).join('');
  const createHtml = query ? `<button class="lookup-option create-option" type="button" onclick="acceptLookupInput(this)"><strong>${esc(createLabel || '使用当前输入')}</strong><span>${esc(query)}</span></button>` : '';
  box.innerHTML = optionHtml + createHtml;
  box.classList.add('show');
  if (box.classList.contains('floating')) positionFloatingLookup(input, box);
}
function selectProfileLookup(button, index) {
  const box = button.closest('.lookup-results');
  const input = box?._lookupInput;
  const profile = box?._profileItems?.[Number(index)];
  if (input && profile) {
    input.value = profile.value || profile.label || '';
    input.dispatchEvent(new Event('change', { bubbles: true }));
    box?._profileOnSelect?.(profile, input);
  }
  if (box) box.classList.remove('show');
}
function syncInlinePartyGroupLookup(select) {
  const row = select.closest('[data-inline-party-row]');
  const input = row?.querySelector('[data-party-name]');
  if (input) lookupPartyName(input);
}
function inlinePartyEditorHtml(section, item) {
  const rows = (item.parties || []).filter(p => section !== 'clients' || p.party_group === 'client');
  return `<p class="case-edit-note">委托人由<b>客户信息</b>自动带出；点“添加当事人”录入<b>对方当事人</b>。“地位”可填写或选择<b>委托人地位</b>。</p><div class="detail-table-wrap"><table class="mini-table detail-edit-table"><thead><tr><th>类别</th><th>地位</th><th>名称</th><th>统一社会信用代码/公民身份号码</th><th></th></tr></thead>
    <tbody data-inline-party-list="${section}">${(rows.length ? rows : [{ party_group: 'client', role: '' }]).map(p => inlinePartyRow(p, section)).join('')}</tbody></table></div>
    <button class="btn case-inline-add" type="button" onclick="addInlinePartyRow('${section}')">添加当事人</button>`;
}
function clientMasterEditorHtml(item) {
  const profiles = item.client_profiles || [];
  const parties = (item.parties || []).filter(p => p.party_group === 'client');
  const sources = profiles.length ? profiles : parties.map(party => ({ id: party.client_id || 0, name: party.name, identity_code: party.credit_code || '' }));
  return `<p class="case-edit-note">先选定或录入<b>客户</b>，选定后会同步到下方<b>当事人</b>卡片的“委托人”记录；保存后请到“当事人”卡片设置其<b>委托人地位</b>。</p>
    <div class="detail-table-wrap"><table class="mini-table detail-edit-table"><thead><tr><th>客户名称</th><th>统一社会信用代码</th><th></th></tr></thead>
    <tbody class="case-client-table-body">${(sources.length ? sources : [{}]).map(clientTableRow).join('')}</tbody></table></div>
    <div class="client-sync-hint" id="clientSyncHint"></div>
    <button class="btn case-inline-add" type="button" onclick="addMasterClient()">添加客户</button>`;
}
function clientTableRow(client = {}) {
  return `<tr data-client-table-row data-client-id="${Number(client.id || 0)}"><td><div class="lookup-field"><input class="input" data-client-name value="${esc(client.name || '')}" placeholder="点击选择或搜索客户名称" autocomplete="off"><div class="lookup-results"></div></div></td><td><input class="input" data-client-code value="${esc(client.identity_code || '')}" placeholder="统一社会信用代码"></td><td class="detail-edit-remove"><button class="btn" type="button" onclick="this.closest('tr').remove()">×</button></td></tr>`;
}
function addMasterClient() {
  document.querySelector('.case-client-table-body')?.insertAdjacentHTML('beforeend', clientTableRow());
  mountMasterClientPickers(document);
}
function addInlinePartyRow(section) {
  const host = document.querySelector(`[data-inline-party-list="${section}"]`);
  if (host) host.insertAdjacentHTML('beforeend', inlinePartyRow({ party_group: section === 'clients' ? 'client' : 'client', role: section === 'clients' ? '委托人' : '' }, section));
}
function caseSectionEditorHtml(section, item) {
  let body = '';
  if (section === 'basic') {
    body = `<p class="case-edit-note">建议先填好<b>客户信息</b>与<b>当事人</b>（委托人、对方），再选择<b>案由</b>，案件名称会根据当事人与案由自动生成，可直接修改。</p>
    <dl class="detail-list detail-edit-list">
      <dt>案件名称</dt><dd class="case-name-cell" style="display:flex;gap:6px;align-items:center"><input class="input" name="title" value="${esc(item.title || '')}" placeholder="可自动生成（委托人、对方当事人、案由）" oninput="onCaseTitleInput(this)"><button class="btn case-name-gov" type="button" onclick="autoFillCaseTitle()" title="根据当事人与案由自动生成案件名称">自动生成</button></dd>
      <dt>案件类型（案由）</dt><dd><div class="lookup-field detail-edit-lookup"><input class="input" name="case_type" value="${esc(item.case_type || '')}" placeholder="搜索或输入案件类型" autocomplete="off" data-apex-cause data-manager-cause oninput="caseTypeChanged()"></div></dd>
      <dt>当前阶段</dt><dd><div class="lookup-field detail-edit-lookup">${ApexCaseStagePicker.markup(item.current_stage, 'name="current_stage" aria-label="当前阶段"')}</div></dd>
      <dt>提交时间</dt><dd>${esc(fmt(item.created_at))}</dd>
      <dt>更新时间</dt><dd>${esc(fmt(item.updated_at))}</dd>
    </dl>`;
  } else if (section === 'clients') {
    body = clientMasterEditorHtml(item);
  } else if (section === 'parties') {
    body = inlinePartyEditorHtml(section, item);
  } else if (section === 'numbers') {
    body = caseNumberEditorHtml(item);
  } else if (section === 'contacts') {
    body = contactEditorHtml(item, { includeMemo: false });
  }
  return `<div class="case-section-editor">${body}</div>`;
}
function buildCaseNameSuggestion(caseType) {
  const item = state.editing?.item || {};
  const cause = String(caseType !== undefined ? caseType : (document.querySelector('[data-case-inline-section="basic"] [name="case_type"]')?.value.trim() || '') || item.case_type || '');
  const parties = item.parties || [];
  const clientNames = [...new Set(parties.filter(p => p.party_group === 'client' && p.name).map(p => p.name))];
  const opponentNames = [...new Set(parties.filter(p => p.party_group !== 'client' && p.name).map(p => p.name))];
  const parts = [];
  if (clientNames.length) parts.push(clientNames.join('、'));
  if (opponentNames.length) parts.push(opponentNames.join('、'));
  return parts.join('、') + cause;
}
function onCaseTitleInput(input) {
  if (!state.editing) return;
  const val = input.value.trim();
  const last = state.editing.lastSuggestedTitle || '';
  if (val && val !== last) state.editing.titleTouched = true;
}
function caseTypeChanged() {
  const causeInput = document.querySelector('[data-case-inline-section="basic"] [name="case_type"]');
  if (state.editing?.item) state.editing.item.case_type = causeInput?.value.trim() || '';
  maybeAutoFillCaseTitle();
}
function maybeAutoFillCaseTitle() {
  const input = document.querySelector('[data-case-inline-section="basic"] [name="title"]');
  if (!input) return;
  const suggestion = buildCaseNameSuggestion();
  if (!suggestion) return;
  const current = input.value.trim();
  const last = state.editing?.lastSuggestedTitle || '';
  if (current && current !== last) return;
  input.value = suggestion;
  if (state.editing) { state.editing.lastSuggestedTitle = suggestion; state.editing.titleTouched = false; }
}
function autoFillCaseTitle() {
  const input = document.querySelector('[data-case-inline-section="basic"] [name="title"]');
  if (!input) return;
  const suggestion = buildCaseNameSuggestion();
  if (!suggestion) return toast('请先在“当事人”填写委托人／对方当事人，并选择案由，即可自动生成名称');
  input.value = suggestion;
  if (state.editing) { state.editing.lastSuggestedTitle = suggestion; state.editing.titleTouched = false; }
}
function syncMasterClientToParties(client) {
  const item = state.editing?.item;
  if (!item) return;
  const name = String(client.name || '').trim();
  if (!name) return;
  const id = Number(client.id || 0);
  if (!item.client_profiles) item.client_profiles = [];
  const profile = item.client_profiles.find(p => (id && Number(p.id) === id) || p.name === name);
  if (profile) Object.assign(profile, { id: id || profile.id, name, identity_code: client.identity_code || profile.identity_code || '' });
  else item.client_profiles.push({ id, name, identity_code: client.identity_code || '' });
  if (!item.parties) item.parties = [];
  const party = item.parties.find(p => p.party_group === 'client' && ((id && Number(p.client_id) === id) || p.name === name));
  if (party) {
    party.name = name;
    party.credit_code = client.identity_code || party.credit_code || '';
    party.role = party.role || '委托人';
  } else {
    item.parties.push({ party_group: 'client', role: '委托人', name, credit_code: client.identity_code || '' });
  }
}
function renderMasterClientSyncHint() {
  const box = $('clientSyncHint');
  if (!box) return;
  const clients = readMasterClients().filter(c => c.name);
  box.innerHTML = clients.length
    ? `<span class="client-sync-label">将同步到<b>当事人</b>：</span>` + clients.map(c => `<span class="tag case-client-sync-tag">委托人·${esc(c.name)}</span>`).join('')
    : '';
}
async function prepareCaseSection(section) {
  if (section === 'basic') await loadCaseStages();
  if (section === 'clients') {
    const parties = (state.editing?.item?.parties || []).filter(party => party.party_group === 'client' && party.name);
    const profiles = await Promise.all(parties.map(async party => {
      const result = await api(`/api/case-manager/clients?q=${encodeURIComponent(party.name)}&limit=20`);
      const profile = (result.items || []).find(entry => entry.name === party.name);
      return profile?.id ? api(`/api/case-manager/clients/${profile.id}`) : null;
    }));
    state.editing.item.client_profiles = profiles.filter(Boolean);
  }
  if (section === 'parties') await loadPartyRoles();
  if (section === 'numbers') await Promise.all([loadCaseNumberTypes(), loadCourts()]);
}
function renderOpenCaseDetail(section = '') {
  const item = state.editing?.item;
  if (!item || state.editing?.tab !== 'cases') return;
  const anchor = section && !state.editing.isNew && $('case-detail-' + section);
  const body = $('drawerBody');
  const pinned = anchor && anchor.hasAttribute('data-case-current') && state.editing.caseNavTop === Math.round(body.scrollTop);
  const offset = pinned ? state.editing.caseSectionOffset
    : anchor ? anchor.getBoundingClientRect().top - body.getBoundingClientRect().top : null;
  const folder = anchor ? $('caseAutomationPanel') : null;
  hideCaseFolderMenu(false, true);
  destroyMountedClientPickers();
  setCaseDrawerTitle(item.title || (state.editing.isNew ? '新建案件' : '案件详情'));
  renderCaseDetailBody(item, folder);
  const editingContacts = state.editing?.inlineSection === 'contacts';
  $('drawer')?.classList.toggle('contact-editing', editingContacts);
  $('drawerBody')?.querySelector('.case-detail-layout')?.classList.toggle('contact-editing', editingContacts);
  mountMasterClientPickers($('drawerBody'));
  if (anchor) {
    const stop = caseSectionStops().find(entry => entry.section.id === anchor.id);
    if (stop) positionCaseSection(stop, offset);
  }
  requestAnimationFrame(() => {
    $('drawerBody')?.querySelectorAll('.contact-notes-input, .contact-edit-memo-input').forEach(resizeContactNote);
    updateContactScrollHints($('drawerBody'));
    if (window.ResizeObserver) {
      $('drawerBody')?.querySelectorAll('.contact-table-wrap').forEach(wrap => {
        const observer = new ResizeObserver(() => updateContactScrollHints($('drawerBody')));
        observer.observe(wrap);
      });
    }
  });
  if (!item.id) renderCaseFolderUnboundPanel();
  else if (!folder) loadCaseAutomationPanel(Number(item.id));
}
async function editCaseSection(section) {
  // Case fields use the existing durable pending-operation queue while offline.
  // Master-client records remain server-backed and are the only section blocked.
  if (isOfflineReadonly() && section === 'clients') return requireOnlineAction();
  const editor = state.editing;
  const item = editor?.item;
  if (!item || editor.tab !== 'cases') return;
  if (editor.saving) return toast('正在保存，请稍候');
  const requestSequence = editor.sectionLoadSequence = (editor.sectionLoadSequence || 0) + 1;
  if (section !== 'clients' && !hasCaseClient()) return toast('确认委托客户后可编辑该字段');
  try {
    await prepareCaseSection(section);
    if (state.editing !== editor || editor.sectionLoadSequence !== requestSequence || editor.saving) return;
    if (section === 'basic') { state.editing.titleTouched = false; state.editing.lastSuggestedTitle = ''; }
    state.editing.inlineSection = section;
    renderOpenCaseDetail(section);
  } catch (e) { toast(e.message || '无法打开编辑区'); }
}
function cancelCaseSectionEdit() {
  if (!state.editing?.item) return;
  if (state.editing.saving) return toast('正在保存，请稍候');
  state.editing.sectionLoadSequence = (state.editing.sectionLoadSequence || 0) + 1;
  const section = state.editing.inlineSection;
  state.editing.inlineSection = '';
  renderOpenCaseDetail(section);
}
function readInlineParties(section) {
  const changed = [...document.querySelectorAll('[data-inline-party-row]')].map(row => ({
    party_group: /^(委托人|client)$/i.test(row.querySelector('[data-party-group]')?.value.trim() || '') ? 'client' : 'other',
    role: row.querySelector('[data-party-role]')?.value.trim() || '',
    name: row.querySelector('[data-party-name]')?.value.trim() || '',
    credit_code: row.querySelector('[data-party-credit-code]')?.value.trim() || '',
  })).filter(p => p.role || p.name || p.credit_code);
  return changed;
}
function readMasterClients() {
  return [...document.querySelectorAll('[data-client-table-row]')].map(row => ({
    id: Number(row.dataset.clientId || 0),
    name: row.querySelector('[data-client-name]')?.value.trim() || '',
    identity_code: row.querySelector('[data-client-code]')?.value.trim() || '',
  })).filter(client => client.name);
}
function readInlineCaseNumberRows() {
  const rows = document.querySelectorAll('#caseNoRows > tr[data-case-number-row]');
  return [...rows].map(row => ({
    number: {
      number_type: row.querySelector('[name=number_type]')?.value.trim() || '',
      case_no: row.querySelector('[name=case_no]')?.value.trim() || '',
      court: row.querySelector('[name=court]')?.value.trim() || '',
      handler_contact: row.dataset.handlerContact || '',
      first_filing_at: row.querySelector('[name=first_filing_at]')?.value || '',
      first_judgment_served_at: row.querySelector('[name=first_judgment_served_at]')?.value || '',
      second_filing_at: row.querySelector('[name=second_filing_at]')?.value || '',
      second_judgment_effective_at: row.querySelector('[name=second_judgment_effective_at]')?.value || '',
    },
    show: row.querySelector('[data-case-no-show]').checked,
  })).filter(({number}) => Object.values(number).some(Boolean));
}
function updatedCaseFromSection(section) {
  const item = state.editing.item;
  const next = { ...item, parties: [...(item.parties || [])], case_numbers: [...(item.case_numbers || [])] };
  const root = document.querySelector(`[data-case-inline-section="${section}"]`);
  if (section === 'basic') {
    next.title = root?.querySelector('[name=title]')?.value.trim() || '';
    next.case_type = root?.querySelector('[name=case_type]')?.value.trim() || '';
    next.current_stage = root?.querySelector('[name=current_stage]')?.value.trim() || '';
    if (!next.title) {
      const suggestion = buildCaseNameSuggestion(next.case_type);
      if (suggestion) next.title = suggestion;
    }
  } else if (section === 'parties') next.parties = readInlineParties(section);
  else if (section === 'numbers') {
    const rows = readInlineCaseNumberRows();
    next.case_numbers = rows.map(row => row.number);
    next.case_number_display_selection = rows.filter(row => row.show).map(row => caseNumberDisplayValues(row.number));
    if (!state.editing.isNew && !String(next.current_stage || '').trim()) {
      next.current_stage = next.case_numbers.find(n => n.number_type)?.number_type || '';
    }
  } else if (section === 'contacts') {
    const contacts = collectContactGroups();
    next.court_contact = serializeContactGroups(contacts, 'court');
    next.party_contact = serializeContactGroups(contacts, 'party');
    const memoInput = root?.querySelector('[name=memo]');
    if (memoInput) next.memo = memoInput.value.trim();
    if (Number(state.editing?.seriesDetailMappingSeriesId || 0)) next.detail_contact_selection = readContactDisplaySelections();
  }
  return next;
}
function caseSavePayload(item, editor = state.editing) {
  const payload = {
    title: item.title || '未命名案件', case_type: item.case_type || '', current_stage: item.current_stage || '',
    require_new_case: Boolean(editor?.isNew && editor?.intake?.folderPath),
    stage_selection_explicit: Boolean(editor?.isNew),
    court_contact: item.court_contact || '', party_contact: item.party_contact || '', memo: item.memo || '',
    parties: item.parties || [], case_numbers: item.case_numbers || []
  };
  if ((editor?.inlineSection === 'numbers' || !item.id) && Array.isArray(item.case_number_display_selection)) {
    payload.case_number_display_selection = item.case_number_display_selection;
  }
  if (Number(editor?.seriesDetailMappingSeriesId || 0)) {
    payload.series_code = item.series_code || '';
    payload.display_name = item.display_name || item.series_display_name || item.title || '';
    payload.detail_contact_selection = normalizeDetailContactSelection(item.detail_contact_selection);
  }
  return payload;
}
function caseDetailSaveUrl(caseId, editor = state.editing) {
  const seriesId = Number(editor?.seriesDetailMappingSeriesId || 0);
  return seriesId
    ? `/api/case-manager/series/${seriesId}/children/${Number(caseId)}`
    : `/api/case-manager/cases/${Number(caseId)}`;
}
async function saveCaseSection(section) {
  const editor = state.editing;
  if (!editor || editor.saving) return;
  const next = updatedCaseFromSection(section);
  const original = editor.item;
  if (section === 'basic' && !next.title) return toast('请先在“客户信息/当事人”填写当事人并选择案由，或直接填写案件名称');
  editor.saving = true;
  let savedRemotely = false;
  try {
    if (section === 'clients') {
      const clients = readMasterClients();
      const profiles = [];
      for (const client of clients) {
        const existing = (original.client_profiles || []).find(profile => Number(profile.id) === Number(client.id));
        const firstContact = client.contacts?.[0] || existing?.contacts?.[0] || {};
        const full = {
          ...(existing || {}), ...client,
          contacts: [firstContact, ...((existing?.contacts || []).slice(1))]
            .filter(contact => contact?.name || contact?.phone)
        };
        const savedClient = await api(client.id ? `/api/case-manager/clients/${client.id}` : '/api/case-manager/clients', {
          method: client.id ? 'PUT' : 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(full)
        });
        profiles.push(savedClient);
      }
      if (!profiles.length) return toast('请先填写客户名称后再保存');
      next.client_profiles = profiles;
      const savedClientParties = (original.parties || []).filter(p => p.party_group === 'client');
      next.parties = [
        ...profiles.map(profile => {
          const prev = savedClientParties.find(p => p.name === profile.name);
          return { party_group: 'client', role: prev?.role || '委托人', name: profile.name, credit_code: profile.identity_code || '' };
        }),
        ...(original.parties || []).filter(party => party.party_group !== 'client')
      ];
      if (original.id) {
        const payload = caseSavePayload(next, editor);
        const saved = await api(caseDetailSaveUrl(original.id, editor), {
          method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify(payload)
        });
        savedRemotely = true;
        if (state.editing !== editor) return;
        const seriesId = Number(state.editing?.seriesDetailMappingSeriesId || 0);
        state.editing.item = seriesId ? applySeriesDetailMappings(saved, state.seriesWorkspace) : saved;
        toast('已保存');
        if (saved.id) {
          caseHomeTrack(saved.id, 'edit');
          rememberOpenCaseDetail(state.editing.item, seriesId);
        }
        state.editing.inlineSection = '';
        renderOpenCaseDetail(section);
        if (seriesId) await reloadSeriesWorkspace(); else await refreshAll(false);
      } else {
        if (state.editing !== editor) return;
        state.editing.item = next;
        state.editing.inlineSection = '';
        renderOpenCaseDetail();
        toast('客户已保存；请到“基础信息”填写案由，案件名称会自动生成');
      }
      return;
    }
    if (!original.id && !next.title) {
      state.editing.item = next;
      state.editing.inlineSection = '';
      if (section === 'numbers') editor.caseNumbersExpanded = false;
      renderOpenCaseDetail();
      return;
    }
    const payload = caseSavePayload(next, editor);
    let saved;
    if (isOfflineReadonly()) {
      if (!original.id && state.editing?.intake?.folderPath) throw new Error('请联网后保存案件，以便同时绑定已选择的文件夹');
      const id = original.id || makeTempCaseId();
      enqueueCaseOp({ action: 'upsert', id, payload });
      saved = { ...next, id };
      toast('案件已离线保存，联网后自动同步');
    } else {
      saved = await api(original.id ? caseDetailSaveUrl(original.id, editor) : '/api/case-manager/cases', {
        method: original.id ? 'PUT' : 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(payload)
      });
      savedRemotely = true;
      if (Array.isArray(payload.case_number_display_selection) && !Array.isArray(saved.case_number_display_selection)) {
        throw new Error('案号已保存，展示设置未能确认，请重新连接本机服务后重试');
      }
      toast('已保存');
    }
    if (!original.id && saved.id && editor.intake?.folderPath) {
      try {
        await bindIntakeFolder(saved.id, editor.intake.folderPath);
        // Start once after the case and the folder are both committed. The
        // workbench reuses this durable task or offers evidence selection.
        startCaseTimelineDiscovery(saved.id);
      } catch (e) { toast(`案件已保存，但文件夹绑定失败：${e.message}。请在案件文件夹处重新绑定`); }
    }
    if (state.editing !== editor) return;
    const seriesId = Number(editor.seriesDetailMappingSeriesId || 0);
    state.editing.item = seriesId ? applySeriesDetailMappings(saved, state.seriesWorkspace) : saved;
    state.editing.isNew = false;
    state.editing.inlineSection = '';
    if (section === 'numbers') editor.caseNumbersExpanded = false;
    if (saved.id) {
      caseHomeTrack(saved.id, 'edit');
      rememberOpenCaseDetail(state.editing.item, seriesId);
    }
    renderOpenCaseDetail(original.id ? section : '');
    if (!original.id) $('drawerBody').scrollTop = 0;
    if (seriesId) await reloadSeriesWorkspace(); else await refreshAll(false);
  } catch (e) { if (state.editing === editor) toast(e.message || '保存失败'); }
  finally {
    editor.saving = false;
    if (savedRemotely) scheduleCaseOfflineSnapshot(true, 3000);
  }
}

// 所有案件详情视图共用这一套字段标记，确保复制内容为浏览器可见的纯文本。
const DETAIL_COPYABLE_SELECTOR = [
  '.detail-list dd',
  '.record-fields dd',
  '.detail-table-wrap td',
  '.mini-table-wrap td',
  '.contact-card-content',
  '.audit-value',
  '.case-folder-name',
  '.case-folder-status',
  '.case-folder-path code',
  '.co-expand-field dd'
].join(',');

function makeDetailFieldsCopyable(root) {
  if (!root) return;
  root.querySelectorAll(DETAIL_COPYABLE_SELECTOR).forEach(field => {
    if (field.closest('button, a, input, textarea, select, .contact-col-actions, .contact-col-pin, [data-case-number-row]')) return;
    if (field.querySelector('input, textarea, select, button, [contenteditable="true"]')) return;
    field.dataset.copyField = 'true';
    field.tabIndex = 0;
    field.setAttribute('role', 'button');
    field.setAttribute('aria-label', '复制字段内容');
    if (!field.title) field.title = '单击复制';
  });
}

function plainTextFromDetailField(field) {
  return String(field?.innerText || field?.textContent || '')
    .replace(/\u00a0/g, ' ')
    .replace(/\r\n/g, '\n')
    .trim();
}

async function copyPlainText(text) {
  if (!text) return false;
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch (_) {}
  const input = document.createElement('textarea');
  input.value = text;
  input.setAttribute('readonly', '');
  input.style.cssText = 'position:fixed;opacity:0;pointer-events:none';
  document.body.appendChild(input);
  input.select();
  const copied = document.execCommand('copy');
  input.remove();
  return copied;
}

function copyDetailField(field) {
  const selectedText = window.getSelection?.().toString();
  if (selectedText) return;
  const text = plainTextFromDetailField(field);
  if (!text) return;
  copyPlainText(text).then(copied => {
    if (!copied) return toast('复制失败，请检查浏览器权限');
    field.classList.add('copied');
    window.setTimeout(() => field.classList.remove('copied'), 700);
    toast('已复制');
  });
}
