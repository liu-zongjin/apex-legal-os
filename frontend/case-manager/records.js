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
  return `<aside class="audit-panel" data-case-nav="数据日志">
    <div class="audit-panel-head"><h3>${caseDetailIcon('history')}数据日志</h3><span>${logs.length} 条记录</span></div>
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
  const start = `<section class="detail-section record-section collapsed" data-case-nav="${esc(title)}">${toggle}`;
  if (!records.length) return `${start}<div class="empty compact">暂无数据</div></section>`;
  return `${start}<div class="record-list">${records.map((record, index) => {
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
  const editor = state.editing = { tab, item, returnToDetail: false, noticeFiles: [] };
  if (tab === 'hearings' || tab === 'appeals') {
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
  }
  if (state.editing !== editor) return;
  const title = `${item ? '编辑' : '新增'}${tabMeta[tab].label}`;
  showMatterEditor(title, REMINDER_ICONS[tab], editorHtml(tab, item || {}), '保存', saveEditor);
  attachRelatedCasePicker();
  notifyCaseManagerContext(item?.title || title, currentCaseManagerPageLabel());
  return editor;
}
function showMatterEditor(title, symbol, body, action, submit, {agentMenu = false} = {}) {
  $('drawerTitle').innerHTML = `<span class="event-symbol">${courtIcon(symbol)}</span>${esc(title)}`;
  $('drawerHeadActions').replaceChildren();
  const primary = `<button class="btn primary" type="button">${caseHomeIcon('check')}${esc(action)}</button>`;
  const foot = $('drawerFoot');
  foot.innerHTML = `
    <button class="btn" type="button" onclick="closeEditor()">取消</button>
    ${agentMenu ? recognitionActions(primary) : primary}
  `;
  foot.querySelector('.primary').onclick = () => submit();
  const toggle = foot.querySelector('.recognition-toggle');
  if (toggle) {
    toggle.title = `选择智能体，${action}`;
    toggle.setAttribute('aria-label', toggle.title);
    toggle.onclick = () => toggleRecognitionMenu(toggle, submit, action);
  }
  $('drawerBody').innerHTML = body;
  $('drawerMask').classList.add('show');
  $('drawer').classList.remove('detail-mode');
  $('drawer').classList.add('show', 'edit-wide');
  $('drawerBody').scrollTop = 0;
}
function showIntakeClosePrompt() {
  if ($('intakeClosePrompt')) return;
  const overlay = document.createElement('div');
  overlay.id = 'intakeClosePrompt';
  overlay.className = 'intake-close-overlay';
  overlay.innerHTML = `<div class="intake-close-dialog" role="alertdialog" aria-modal="true" aria-labelledby="intakeCloseTitle" aria-describedby="intakeCloseText"><div class="intake-close-icon" aria-hidden="true">!</div><h3 id="intakeCloseTitle">案件尚未创建</h3><p id="intakeCloseText">关闭后，本次识别结果和未保存的案件信息将丢失。继续填写并保存基础信息，即可创建案件。</p><div class="intake-close-actions"><button class="btn" type="button" data-discard>放弃并关闭</button><button class="btn primary" type="button" data-continue>继续填写</button></div></div>`;
  if (state.editing?.intake?.task) overlay.querySelector('#intakeCloseText').textContent =
    '关闭后会丢失本页的修改和选择。任务有效期内，仍可从任务中心重新打开原始草稿。';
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
  state.editing?.taskProgress?.stop();
  state.closeRecognitionMenu?.();
  state.editing?.hearingRecognitionGlow?.finish();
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
  const inboxReturn = state.editing?.inboxReturn;
  state.editing = null;
  resetCaseResearchWorkspace();
  renderCaseResearchFloatHost();
  $('drawerFoot').innerHTML = `
    <button class="btn" onclick="closeEditor()">取消</button>
    <button class="btn primary" onclick="saveEditor()">保存</button>
  `;
  notifyCaseManagerContext(currentCaseManagerPageLabel());
  if (inboxReturn && activeTab === 'home') caseHomeAllDeliveries(inboxReturn);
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
  const notice = noticeRecognizerHtml(tab);
  const related = formSection('关联案件', tab === 'todos' ? '可选，留空时保存为普通待办' : '', casePickerField(item), 'case');
  let fields;
  if (tab === 'todos') {
    fields = formSection('待办信息', '提醒将显示在案件日历并同步到 iCloud 日历', `<div class="form-grid todo-fields">
      ${field('todo_title', '待办事项', item.todo_title, '', 'text', 'placeholder="需要完成什么？"')}
      ${field('remind_at', '首次提醒时间', toInputDateTime(item.remind_at), '', 'datetime-local')}
      <div class="field full" role="radiogroup" aria-labelledby="repeatLabel">
        <span class="field-label" id="repeatLabel">重复提醒</span>
        <div class="reminder-repeat">${Object.entries({'': '不重复', ...TODO_RECURRENCE_LABELS}).map(([value, label]) =>
          `<label><input type="radio" name="recurrence" value="${value}" ${(item.recurrence || '') === value ? 'checked' : ''}><span>${label}</span></label>`
        ).join('')}</div>
      </div>
      ${area('notes', '备注', item.notes, 'full')}
    </div>`, 'todo');
  } else if (tab === 'preservations') {
    fields = preservationEditorGroupsHtml(item) + preservationRenewalEditorHtml(item, state.editing.renewalMaterials);
  } else {
    const hearing = tab === 'hearings';
    const schedule = hearing ? `
      ${hearingTypeField(item.reminder_type || '一审开庭')}
      ${field('hearing_at', '开庭时间', toInputDateTime(item.hearing_at), '', 'datetime-local')}
      ${field('location', '开庭地点', item.location, 'hearing-location', 'text', 'placeholder="法庭、会议室或线上地址"')}` : `
      ${field('appeal_type', '类型', item.appeal_type, '', 'text', 'placeholder="上诉、异议、再审等"')}
      ${field('start_at', '起算时间', dateOnly(item.start_at), '', 'date', `onchange="syncAppealDates('start_at')" oninput="syncAppealDates('start_at')"`)}
      ${field('period_days', '期限（天）', item.period_days, '', 'number', `step="1" min="0" oninput="syncAppealDates('period_days')"`)}
      ${field('deadline_at', '截止时间', dateOnly(item.deadline_at), '', 'date', `onchange="syncAppealDates('deadline_at')" oninput="syncAppealDates('deadline_at')"`)}`;
    fields = formSection(hearing ? '开庭信息' : '期限信息', '', `<div class="form-grid">
      <div class="form-grid full ${hearing ? 'hearing-fields' : 'period-fields'}">${schedule}</div>
      ${field('case_no', '案号', item.case_no)}
      ${courtField('court', '受理机构', item.court)}
    </div>`, hearing ? 'hearings' : 'history');
    fields += formSection('联系方式', '', `<div class="form-grid">
      ${area('court_contact', '裁判机关经办人', item.court_contact)}
      ${area('party_contact', '委托方及对方', item.party_contact)}
    </div>`, 'contacts');
  }
  return `${notice}<div class="reminder-fields">${related}${fields}</div>`;
}

function formSection(title, subtitle, body, symbol) {
  return `<section class="form-section">
    <div class="form-section-head"><h3>${courtIcon(symbol)}${esc(title)}</h3>${subtitle ? `<span>${esc(subtitle)}</span>` : ''}</div>
    <div class="form-section-body">${body}</div>
  </section>`;
}
function field(name, label, value = '', cls = '', type = 'text', attrs = '') {
  const date = type === 'date' || type === 'datetime-local';
  const icon = date ? `${caseHomeIcon('cal')}<span aria-hidden="true" class="date-prompt">${type === 'date' ? '选择日期' : '选择日期和时间'}</span>` : '';
  return `<label class="field ${cls}"><span class="field-label">${label}</span>
    <span class="reminder-input" ${date ? 'oninput="syncDatePrompt(event.target)"' : ''}>
      <input class="input" name="${name}" type="${type}" value="${esc(value ?? '')}" ${date && !value ? 'data-empty' : ''} ${attrs}>${icon}
    </span>
  </label>`;
}
function syncDatePrompt(input) {
  if (input.type === 'date' || input.type === 'datetime-local') input.toggleAttribute('data-empty', !input.value);
}
function area(name, label, value = '', cls = '') {
  return `<label class="field ${cls}"><span class="field-label">${label}</span><textarea rows="3" name="${name}">${esc(value ?? '')}</textarea></label>`;
}
function hearingTypeField(value) {
  return `<div class="field lookup-field" onkeydown="reminderTypeKey(event)">
    <label class="field-label" for="reminderHearingType">类型</label>
    <span class="reminder-input"><input id="reminderHearingType" class="input" name="reminder_type" autocomplete="off"
      value="${esc(value)}" placeholder="搜索或填写开庭类型" onfocus="lookupHearingTypes(this)" onclick="lookupHearingTypes(this)" oninput="lookupHearingTypes(this, true)">
      ${caseHomeIcon('right')}</span>
    <div class="lookup-results"></div>
  </div>`;
}
function reminderTypeKey(event) {
  const field = event.currentTarget;
  const input = field.querySelector('input');
  const results = field.querySelector('.lookup-results');
  if (event.key === 'Escape' || event.key === 'Tab') {
    if (event.key === 'Escape' && results.classList.contains('show')) {
      event.preventDefault();
      event.stopPropagation();
      input.focus({preventScroll: true});
    }
    results.classList.remove('show');
    return;
  }
  if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
  event.preventDefault();
  if (!results.classList.contains('show')) input.click();
  const options = [...results.querySelectorAll('button')];
  const index = options.indexOf(event.target);
  const next = event.key === 'ArrowDown' ? index + 1 : index < 0 ? options.length - 1 : index - 1;
  (options[next] || input).focus();
}
function lookupHearingTypes(input, filter = false) {
  hideLookupResults();
  const types = HEARING_TYPE_OPTIONS.filter(value => !filter || fuzzyIncludes(value, input.value.trim()));
  renderSimpleLookup(input.closest('.field').querySelector('.lookup-results'), types, input, '');
}

// Only the direct-recognition endpoint can opt this server into agent requests.
// Older servers ignore the header and must never display the extension menu.
const recognitionAgentNames = Object.fromEntries(
  Object.entries(window.StellaTaskCenter?.agents || {}).map(([key, agent]) => [key, agent.name])
);
let recognitionAgents = [], recognitionRevision = 0;
async function refreshRecognitionAgents() {
  const revision = ++recognitionRevision;
  state.closeRecognitionMenu?.();
  let flags;
  try {
    const response = await fetchWithTimeout('/api/ai-task-center/recognition', {cache: 'no-store'}, 5000);
    if (response.ok) flags = await response.json();
  } catch { /* Original controls stay available while offline. */ }
  if (revision !== recognitionRevision) return false;
  recognitionAgents = Object.keys(recognitionAgentNames).filter(key => flags?.[key] === true);
  document.querySelectorAll('.recognition-toggle').forEach(toggle => { toggle.hidden = !recognitionAgents.length; });
  return recognitionAgents.length > 0;
}
window.addEventListener('storage', event => {
  if (event.key === 'stella.taskState' && document.querySelector('.recognition-toggle')) refreshRecognitionAgents();
});
function recognitionActions(button, run = '', {refresh = true} = {}) {
  if (!window.StellaTaskCenter) return button;
  if (refresh) refreshRecognitionAgents();
  return `<div class="recognition-actions">${button}
    <button type="button" class="recognition-toggle" ${refresh || !recognitionAgents.length ? 'hidden' : ''} aria-haspopup="menu" aria-expanded="false"
      aria-label="选择识别方式" title="选择识别方式" ${run ? `onclick="toggleRecognitionMenu(this, agent => ${run})"` : ''}
      onkeydown="if (event.key === 'ArrowDown' || event.key === 'ArrowUp') { event.preventDefault(); this.click(); }">
      ${caseHomeIcon('right', 14)}
    </button></div>`;
}
async function toggleRecognitionMenu(toggle, run, action = '') {
  const open = toggle.getAttribute('aria-expanded') === 'true';
  state.closeRecognitionMenu?.();
  if (open || toggle.disabled || !recognitionAgents.length) return;
  // A grant can be revoked while the drawer is still open, even in another window.
  toggle.focus({preventScroll: true});
  if (!await refreshRecognitionAgents() || !toggle.isConnected || toggle.disabled || document.activeElement !== toggle) return;
  const menu = document.createElement('div');
  menu.className = 'case-folder-menu-host show recognition-menu';
  menu.setAttribute('role', 'menu');
  menu.setAttribute('aria-label', toggle.getAttribute('aria-label'));
  menu.innerHTML = recognitionAgents.map(key => `<button type="button" role="menuitem" tabindex="-1" data-recognition-agent="${key}">
    <img src="${StellaTaskCenter.agents[key].icon}" width="18" height="18" alt="">${recognitionAgentNames[key]}
  </button>`).join('');
  if (action) {
    const label = document.createElement('span');
    label.textContent = action;
    menu.prepend(label);
  }
  document.body.append(menu);
  toggle.setAttribute('aria-expanded', 'true');
  function placeMenu() {
    const rect = toggle.getBoundingClientRect();
    const gap = 6;
    menu.style.left = Math.max(gap, Math.min(innerWidth - gap, rect.right) - menu.offsetWidth) + 'px';
    menu.style.top = Math.max(gap, rect.bottom + menu.offsetHeight + gap < innerHeight
      ? rect.bottom + gap : rect.top - menu.offsetHeight - gap) + 'px';
  }
  placeMenu();
  const controller = new AbortController();
  const options = {capture: true, signal: controller.signal};
  const close = state.closeRecognitionMenu = (restoreFocus = false) => {
    controller.abort();
    visibility.disconnect();
    menu.remove();
    state.closeRecognitionMenu = null;
    toggle.setAttribute('aria-expanded', 'false');
    if (restoreFocus) toggle.focus({preventScroll: true});
  };
  const visibility = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting && !controller.signal.aborted) close();
  });
  visibility.observe(toggle);
  const outside = event => {
    if (!menu.contains(event.target) && !toggle.contains(event.target)) close();
  };
  document.addEventListener('pointerdown', outside, options);
  document.addEventListener('focusin', outside, options);
  document.addEventListener('scroll', event => { if (event.target.contains(toggle)) placeMenu(); }, options);
  window.addEventListener('resize', () => close(), options);
  window.addEventListener('blur', () => close(), {signal: controller.signal});
  const items = [...menu.querySelectorAll('button')];
  menu.onkeydown = event => {
    if (event.key === 'Tab') return close(true);
    if (!['ArrowDown','ArrowUp','Home','End','Escape'].includes(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.key === 'Escape') return close(true);
    const step = event.key === 'ArrowUp' ? -1 : 1;
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
      : (items.indexOf(event.target) + step + items.length) % items.length;
    items[next].focus();
  };
  items.forEach(item => {
    item.onclick = () => {
      close(true);
      if (toggle.isConnected && !toggle.disabled) run(item.dataset.recognitionAgent);
    };
  });
  items[0].focus({preventScroll: true});
}
function recognitionHeaders(agent) {
  return agent ? {'X-Stella-Recognition-Agent': agent} : {};
}
function setRecognitionBusy(button, busy) {
  button.disabled = busy;
  const toggle = button.nextElementSibling;
  if (toggle?.classList.contains('recognition-toggle')) toggle.disabled = busy;
}

const reminderRecognitionLabels = {todos: '待办事项', appeals: '上诉/异议期'};
function noticeRecognizerHtml(tab) {
  const {prefix, label} = {
    todos: {prefix: 'reminder', label: '通知、邮件或文书'},
    appeals: {prefix: 'reminder', label: '通知、邮件或文书'},
    hearings: {prefix: 'hearing', label: '开庭短信、微信通知或传票'},
    preservations: {prefix: 'preservation', label: '财产保全情况告知书或短信'},
  }[tab];
  const id = prefix + 'Notice';
  const button = 'recognize' + prefix[0].toUpperCase() + prefix.slice(1) + 'Btn';
  const action = `<button class="btn notice-run" type="button" id="${button}" onclick="recognizeNotice('${tab}')">识别并填入${caseHomeIcon('right', 13)}</button>`;
  const hint = tab === 'todos' ? '仅有日期时默认 09:00，请核对提醒时间' : '识别结果填入下方，核对后保存';
  return `<details open class="reminder-notice">
    <summary>${contactSparkIcon()}AI 智能识别<span>${hint}</span>${caseHomeIcon('right', 14)}</summary>
    <div class="notice-composer" onpaste="pasteNoticeImages(event)">
      <textarea id="${id}Text" rows="2" aria-label="${label}文本" placeholder="粘贴${label}，也可直接粘贴截图"></textarea>
      <div class="notice-attachments" id="${id}${prefix === 'reminder' ? 'File' : 'Paste'}Status" aria-live="polite"></div>
      <div class="notice-tools">
        <input id="${id}Files" type="file" accept=".pdf,image/*,.txt" multiple hidden onchange="addNoticeFiles(this.files);this.value=''">
        <button class="btn notice-file" type="button" onclick="this.previousElementSibling.click()">${caseHomeIcon('clip')}添加文件</button>
        <span>PDF、图片、TXT · 图片在本机识别文字</span>
        <button class="btn notice-clear" type="button" title="清空识别区" onclick="clearNoticeInput()">清空</button>
        ${recognitionActions(action, `recognizeNotice('${tab}', agent)`)}
      </div>
    </div>
    <div class="notice-ai-result" id="${id}Result" role="status"></div>
  </details>`;
}
function pasteNoticeImages(event) {
  const files = [...event.clipboardData.items].filter(item => item.kind === 'file' && item.type.startsWith('image/'))
    .map(item => item.getAsFile()).filter(Boolean);
  if (!files.length) return;
  event.preventDefault();
  const label = {hearings: '传票截图', preservations: '保全告知书截图'}[state.editing.tab] || '通知截图';
  const stamp = new Date().toISOString().replace(/[-:TZ.]/g, '').slice(0, 14);
  addNoticeFiles(files.map((file, index) => {
    const extension = file.type.split('/')[1].replace('jpeg', 'jpg');
    return new File([file], `${label}-${stamp}${files.length > 1 ? '-' + (index + 1) : ''}.${extension}`, {type: file.type});
  }));
}
function addNoticeFiles(files) {
  state.editing.noticeFiles.push(...files);
  renderNoticeFiles();
}
function renderNoticeFiles() {
  const list = $('drawerBody').querySelector('.notice-attachments');
  list.innerHTML = state.editing.noticeFiles.map((file, index) =>
    `<button type="button" title="${esc(file.name)}" aria-label="移除 ${esc(file.name)}" onclick="removeNoticeFile(${index})">${caseHomeIcon('doc', 14)}<span>${esc(file.name)}</span>${contactCloseIcon()}</button>`
  ).join('');
}
function removeNoticeFile(index) {
  state.editing.noticeFiles.splice(index, 1);
  renderNoticeFiles();
  const buttons = $('drawerBody').querySelectorAll('.notice-attachments button');
  (buttons[index] || buttons[index - 1] || $('drawerBody').querySelector('.notice-file')).focus();
}
function clearNoticeInput() {
  const editor = state.editing;
  editor.hearingRecognitionGlow?.finish();
  editor.hearingRecognitionGlow = null;
  editor.noticeFiles = [];
  renderNoticeFiles();
  const panel = $('drawerBody').querySelector('.reminder-notice');
  const result = panel.querySelector('.notice-ai-result');
  result.classList.remove('show');
  result.replaceChildren();
  panel.querySelector('textarea').value = '';
  panel.querySelector('textarea').focus();
}
function noticeFormData(textId) {
  const form = new FormData();
  form.append('text', $(textId).value);
  state.editing.noticeFiles.forEach(file => form.append('files', file));
  return form;
}
function recognizeNotice(kind, agent = '') {
  if (kind === 'hearings') return recognizeHearingNotice(agent);
  if (kind === 'preservations') return recognizePreservationNotice(agent);
  return recognizeReminderNotice(kind, agent);
}
function currentNoticeDraft(owner, result) {
  const files = owner.noticeFiles.slice();
  const fields = () => [...$('drawerBody').querySelectorAll('input,textarea,select')].map(el => [el.value, el.checked]);
  const before = JSON.stringify(fields());
  return () => {
    if (owner !== state.editing || !result.isConnected || !result.classList.contains('show')) return false;
    if (files.length === owner.noticeFiles.length && files.every((file, i) => owner.noticeFiles[i] === file)
        && JSON.stringify(fields()) === before) return true;
    result.textContent = '识别期间内容已修改，已保留当前填写内容。请重新识别。';
    return false;
  };
}
async function recognizeReminderNotice(kind, agent = '') {
  if (!requireOnlineAction() || !reminderRecognitionLabels[kind]) return;
  const owner = state.editing;
  const button = $('recognizeReminderBtn'), result = $('reminderNoticeResult');
  if (!owner || owner.tab !== kind || button.disabled) return;
  const form = noticeFormData('reminderNoticeText');
  setRecognitionBusy(button, true);
  const isCurrent = currentNoticeDraft(owner, result);
  result.classList.add('show');
  result.textContent = agent ? `正在使用 ${recognitionAgentNames[agent]} 识别…` : '正在识别，请稍候…';
  try {
    const data = await api(`/api/case-manager/${kind}/recognize`, {method: 'POST', headers: recognitionHeaders(agent), body: form});
    if (!isCurrent()) return;
    const item = data.item || {};
    if (item.case_id) setNamedValue('case_id', item.case_id);
    if (item.title && (kind !== 'todos' || item.case_id)) setNamedValue('title', item.title);
    const names = kind === 'todos' ? ['todo_title','remind_at','recurrence','notes']
      : ['appeal_type','start_at','period_days','deadline_at','case_no','court','court_contact','party_contact','notes'];
    names.forEach(name => {
      if (item[name] !== undefined && item[name] !== null) setNamedValue(name, name === 'remind_at' ? toInputDateTime(item[name]) : String(item[name]));
    });
    $('caseLookupResults')?.classList.remove('show');
    result.textContent = `识别完成。${data.ai?.used ? (recognitionAgentNames[agent] || 'AI') + ' 已提取字段。' : 'AI 暂不可用，已使用本机规则识别。' + (data.ai?.error || '')} ${data.matched_case ? '已匹配案件：' + (data.matched_case.title || '') : (kind === 'todos' ? '未关联案件，将作为普通待办保存；也可选择关联案件。' : '未能唯一匹配案件，请选择或核对关联案件。')} 请核对日期、期限及其他字段后保存。`;
    if (data.default_time) result.textContent += ' 原文未明确时刻，暂设为当天 09:00，请核对。';
    const errors = (data.files || []).filter(file => file.error).map(file => `${file.filename}：${file.error}`);
    if (errors.length) result.textContent += '\n文件读取提示：' + errors.join('；');
    toast(`已识别并填入${reminderRecognitionLabels[kind]}，请核对后保存`);
  } catch (error) {
    if (isCurrent()) result.textContent = `识别失败：${error.message}`;
  } finally { setRecognitionBusy(button, false); }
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
  $('drawerBody').querySelector('.reminder-notice textarea').value = text;
  await recognizeNotice(kind);
};

async function recognizeHearingNotice(agent = '') {
  if (!requireOnlineAction()) return;
  const owner = state.editing;
  const button = $('recognizeHearingBtn');
  const result = $('hearingNoticeResult');
  if (owner?.tab !== 'hearings' || !button || button.disabled || !result) return;
  const form = noticeFormData('hearingNoticeText');
  setRecognitionBusy(button, true);
  result.replaceChildren();
  result.classList.add('show');
  const isCurrent = currentNoticeDraft(owner, result);
  const label = agent ? `正在使用 ${recognitionAgentNames[agent]} 识别开庭通知…` : '正在识别开庭通知…';
  const glow = startSummaryGenerationGlow(result, label, '正在提取开庭信息，请稍候…');
  owner.hearingRecognitionGlow = glow;
  try {
    const data = await api('/api/case-manager/hearings/recognize', { method: 'POST', headers: recognitionHeaders(agent), body: form });
    await glow.finish();
    if (!isCurrent()) return;
    applyHearingRecognition(data, owner);
    result.innerHTML = hearingRecognitionSummary(data);
    toast('已识别并填入开庭信息，请核对后保存');
  } catch (e) {
    await glow.finish();
    if (isCurrent()) result.innerHTML = `<strong>识别失败</strong><br>${esc(e.message)}`;
  } finally {
    if (owner.hearingRecognitionGlow === glow) owner.hearingRecognitionGlow = null;
    setRecognitionBusy(button, false);
  }
}
function applyHearingRecognition(data, owner) {
  const item = data.item || {};
  const previous = owner.hearingRecognitionMatch;
  if (previous && !item.case_id) {
    const picker = $('drawerBody').querySelector('.case-picker');
    if (picker?.querySelector('[name="case_id"]')?.value === String(previous.case_id)) {
      setNamedValue('case_id', '');
      if (picker.querySelector('[name="title"]')?.value === previous.title) setNamedValue('title', '');
    }
  }
  owner.hearingRecognitionMatch = data.matched_case;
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
    : `AI 增强：<span class="recognition-warning">暂不可用，已使用本机规则识别${ai.error ? `（${esc(ai.error)}）` : ''}</span>`;
  return `<strong>识别完成</strong>　置信度 ${esc(data.confidence || 0)}%
    <br>${aiStatus}
    <br>匹配案件：${data.matched_case ? esc(data.matched_case.title || '') : '<span class="recognition-warning">没有唯一对应案号，请手动选择或核对关联案件</span>'}
    <br>案号：${esc(item.case_no || '-')}
    <br>时间：${esc(fmt(item.hearing_at || '') || '-')}
    <br>地点：${esc(item.location || '-')}
    <br>机构：${esc(item.court || '-')}
    ${files ? `<br>文件：${files}` : ''}`;
}
async function recognizePreservationNotice(agent = '') {
  if (!requireOnlineAction()) return;
  const owner = state.editing;
  const button = $('recognizePreservationBtn');
  const result = $('preservationNoticeResult');
  if (owner?.tab !== 'preservations' || !button || button.disabled || !result) return;
  const form = noticeFormData('preservationNoticeText');
  setRecognitionBusy(button, true);
  const isCurrent = currentNoticeDraft(owner, result);
  result.classList.add('show');
  result.textContent = `正在使用 ${recognitionAgentNames[agent] || 'DeepSeek V4.1 Flash'} 识别财产保全告知信息…`;
  try {
    const data = await api('/api/case-manager/preservations/recognize', { method: 'POST', headers: recognitionHeaders(agent), body: form });
    if (!isCurrent()) return;
    for (const draft of [data.item, ...(data.items || [])]) {
      if (!draft) continue;
      draft.asset_content = formatPreservationText(draft.asset_content);
      draft.notes = formatPreservationText(draft.notes);
    }
    applyPreservationRecognition(data);
    result.innerHTML = preservationRecognitionSummary(data);
    toast('已识别并填入财产保全信息，请核对后保存');
  } catch (e) {
    if (isCurrent()) result.innerHTML = `<strong>识别失败</strong><br>${esc(e.message)}`;
  } finally {
    setRecognitionBusy(button, false);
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
    : `AI 增强：<span class="recognition-warning">暂不可用，已使用本机规则识别${ai.error ? `（${esc(ai.error)}）` : ''}</span>`;
  return `<strong>识别完成</strong>　置信度 ${esc(data.confidence || 0)}%
    <br>${aiStatus}
    <br>匹配案件：${data.matched_case ? `${esc(data.matched_case.title || '')}（${data.match_method === 'party' ? '按当事人匹配' : '按案号匹配'}）` : '<span class="recognition-warning">暂未匹配既有案件，可手动选择</span>'}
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
  renderSimpleLookup(box, values, input, q, '使用当前阶段并新建');
}
async function loadPreservationTypes() {
  if (state.preservationTypes.length) return;
  const data = await api('/api/case-manager/preservation-types?limit=180');
  state.preservationTypes = data.items || [];
}
function preservationTypeField(value = '') {
  return `<div class="field lookup-field preservation-type-picker" onkeydown="reminderTypeKey(event)"><span class="field-label">类型</span>
    <span class="reminder-input"><input class="input" aria-label="保全类型" name="preservation_type" value="${esc(value || '')}" autocomplete="off" placeholder="搜索或选择保全类型" oninput="lookupPreservationTypes(this)" onfocus="lookupPreservationTypes(this)" onclick="lookupPreservationTypes(this)">${caseHomeIcon('right')}</span>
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
  return `<div class="field ${cls} lookup-field"><label class="field-label" for="reminderCourt">${label}</label>
    <input class="input" name="${name}" id="reminderCourt" value="${esc(value || '')}" data-apex-tribunal autocomplete="off" placeholder="搜索法院或仲裁机构">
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
    ${caseHomeIcon('find', 17)}
    <input type="hidden" name="case_id" value="${esc(item.case_id || '')}">
    <input class="input" name="title" value="${esc(item.title || '')}" aria-label="案件名称" autocomplete="new-related-case" placeholder="搜索案件名称、案号或当事人">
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
    if (name === 'recurrence') {
      $('drawerBody').querySelectorAll('[name=recurrence]').forEach(option => { option.checked = option.value === value; });
      return;
    }
    el.value = value ?? '';
    syncDatePrompt(el);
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
  const selected = caseNumberDisplayRows(item, rows);
  return `<p class="case-edit-note" id="judgmentServiceDateHelp">请核对一张网显示的送达时间和司法短信接收时间，再填写对应的判决送达日期。</p>
  <div class="detail-table-wrap"><table class="mini-table case-number-mini detail-edit-table"><thead><tr><th class="case-no-drag-head" title="按住拖动可调整案号顺序"></th><th class="case-no-col-show" title="勾选后该案号在详情页常驻展示，未勾选的默认折叠（可在详情页点击“展开全部”临时查看）">展示</th><th>阶段</th><th>案号</th><th>受理机构</th><th>一审立案时间</th><th>一审判决送达日期</th><th>二审立案时间</th><th>二审判决送达日期</th><th></th></tr></thead><tbody id="caseNoRows">${rows.map(c => caseNoRow(c, selected.has(c))).join('')}</tbody></table></div>
  <button class="btn case-inline-add" onclick="addCaseNoRow()" type="button">添加案号</button>`;
}
function caseNoRow(c = {}, show = false) {
  return `<tr data-case-number-row data-handler-contact="${esc(c.handler_contact || '')}" ondragover="caseNoDragOver(event)" ondragleave="caseNoDragLeave(event)" ondrop="caseNoDrop(event)">
    <td class="case-no-drag-cell"><button class="btn case-no-drag-handle" type="button" draggable="true" aria-label="拖动排序" title="按住并拖动排序" ondragstart="caseNoDragStart(event)" ondragend="caseNoDragEnd(event)">⋮⋮</button></td>
    <td class="case-no-show-cell"><input type="checkbox" class="case-no-show-toggle" data-case-no-show${show ? ' checked' : ''} aria-label="在详情中展示该案号" title="勾选后在详情页展示该案号"></td>
      <td>${ApexCaseStagePicker.markup(c.number_type || '', 'name="number_type" aria-label="案号阶段"')}</td>
    <td><input class="input" name="case_no" placeholder="案号" value="${esc(c.case_no || '')}"></td>
    <td><input class="input" name="court" placeholder="受理机构" value="${esc(c.court || '')}" data-apex-tribunal autocomplete="off"></td>
    <td><input class="input" name="first_filing_at" type="date" value="${esc(dateOnly(c.first_filing_at))}"></td>
    <td><input class="input" name="first_judgment_served_at" type="date" aria-label="一审判决送达日期" aria-describedby="judgmentServiceDateHelp" value="${esc(dateOnly(c.first_judgment_served_at))}"></td>
    <td><input class="input" name="second_filing_at" type="date" value="${esc(dateOnly(c.second_filing_at))}"></td>
    <td><input class="input" name="second_judgment_effective_at" type="date" aria-label="二审判决送达日期" aria-describedby="judgmentServiceDateHelp" value="${esc(dateOnly(c.second_judgment_effective_at))}"></td>
    <td class="detail-edit-remove"><button class="btn" onclick="this.closest('tr').remove()" type="button" aria-label="删除此行"><i class="apex-close-icon-sm" aria-hidden="true"></i></button></td>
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
  if (el) { el.value = value ?? ''; syncDatePrompt(el); }
}
function syncPreservationGroupDates(changed, input) {
  if (state.editing?.tab !== 'preservations') return;
  const group = input?.closest('[data-preservation-group]');
  if (!group) return;
  const read = name => parseDateInput(group.querySelector(`[name="${name}"]`)?.value || '');
  const set = (name, value) => {
    const el = group.querySelector(`[name="${name}"]`);
    if (el) { el.value = value ?? ''; syncDatePrompt(el); }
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
    if (!el.name || (el.type === 'radio' && !el.checked)) return;
    if (!el.closest('.subrow, .contact-group, .contact-row')) body[el.name] = el.value;
  });
  return body;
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
      await savePreservationEditor(editor, meta.endpoint, body);
      return;
    }
    if (tab === 'todos' && !body.remind_at) {
      toast('请先设置待办提醒时间');
      return;
    }
    const url = item?.id ? `${meta.endpoint}/${item.id}` : meta.endpoint;
    await api(url, { method: item?.id ? 'PUT' : 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) });
    toast('已保存');
    await Promise.all([refreshAll(), refreshSeriesOverview()]);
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
  await Promise.all([refreshAll(), refreshSeriesOverview()]);
  } catch (e) {
    toast(e.message || (action === 'series_archive' ? '系列案件归档失败，请重试' : '删除失败'));
  } finally {
    if (button) {
      button.disabled = false;
      if (!state.pendingCaseDelete || state.pendingCaseDelete === pending) button.textContent = confirmLabel;
    }
  }
}
