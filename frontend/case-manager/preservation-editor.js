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
    return { judicialCount: data.items.filter(link => link.reference_role === 'judicial_preservation' && link.exists).length,
      links: data.items.filter(link => Object.hasOwn(PRESERVATION_RENEWAL_MATERIALS, link.reference_role)) };
  } catch (error) {
    return { links: [], error: error.message || '续封参考材料读取失败' };
  }
}

function preservationRenewalEditorHtml(item, { selected = {}, error = '', judicialCount = 0 } = {}) {
  const canBind = canBindPreservationRenewalMaterials();
  const hasMaterials = judicialCount || Object.values(selected).some(link => link.exists);
  return formSection('续封申请书', '到期前 45 天由 AI 生成，存入已绑定的案件文件夹', `
    <div class="preservation-renewal-panel">
      <div class="field">
        <label class="field-label" for="preservationRenewalCourt">原保全法院</label>
        <input class="input" id="preservationRenewalCourt" name="renewal_court" data-apex-tribunal="court" value="${esc(item.renewal_court || '')}" aria-describedby="preservationRenewalCourtHint" placeholder="搜索或填写原保全法院" maxlength="120">
        <p class="muted" id="preservationRenewalCourtHint">仲裁案件请填写办理保全的法院，续封仍向该法院申请。</p>
      </div>
      <div class="preservation-renewal-callout" id="preservationRenewalBindingHint" data-tone="${hasMaterials ? 'neutral' : 'attention'}" role="status">
        <strong>${hasMaterials ? '已绑定续封参考材料' : '建议绑定续封参考材料'}</strong>
        <p>${judicialCount ? `已关联 ${judicialCount} 份司法送达文书，在财产保全详情中管理。` : PRESERVATION_RENEWAL_BINDING_HINT}</p>
      </div>
      ${error ? `<p class="muted" role="status">${esc(error)}。重新编辑可再次读取。</p>` : ''}
      ${canBind ? Object.entries(PRESERVATION_RENEWAL_MATERIALS).map(([role, label]) => {
        return `<div class="field renewal-material" role="group" aria-labelledby="preservation-material-${role}-label">
          <span class="preservation-renewal-material-label" id="preservation-material-${role}-label">${caseHomeIcon('doc')}${label}<small>选填</small></span>
          <p class="preservation-renewal-material-name" id="preservation-material-${role}-name" role="status">${esc(preservationRenewalMaterialName(selected[role]))}</p>
          <div class="preservation-renewal-material-actions">
            <button class="btn" type="button" id="preservation-material-${role}" aria-label="从案件文件夹选择${label}" onclick="openPreservationRenewalFilePicker('${role}', this)" ${Number(item.case_id) ? '' : 'disabled'}>${courtIcon('folder')}案件文件夹</button>
            <button class="btn" type="button" aria-label="从电脑选择${label}" onclick="selectPreservationRenewalMaterial('${role}', this)">${caseHomeIcon('clip')}从电脑选择</button>
            <button class="btn" type="button" id="preservation-material-${role}-remove" aria-label="移除${label}" onclick="removePreservationRenewalMaterial('${role}', this)" ${selected[role] ? '' : 'hidden'}>移除</button>
          </div>
        </div>`;
      }).join('') + `<p id="preservationRenewalCaseFolderHint" class="muted" ${Number(item.case_id) ? 'hidden' : ''}>选择已建案件后，即可从该案件文件夹挑选材料。</p>` : '<p class="muted">请在本机 Stella 中绑定续封参考材料。</p>'}
    </div>
  `, 'sync');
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
  const judicialCount = draft.caseId === Number(state.editing.item?.case_id) && draft.judicialCount;
  hint.querySelector('p').textContent = judicialCount ? `已关联 ${judicialCount} 份司法送达文书，在财产保全详情中管理。` : PRESERVATION_RENEWAL_BINDING_HINT;
  const title = saved || (judicialCount && !available.length) ? '已绑定续封参考材料' : available.length ? '已选择续封参考材料' : '建议绑定续封参考材料';
  hint.dataset.tone = available.length || judicialCount ? 'neutral' : 'attention';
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
  return formSection('财产保全信息', '银行账户、房产、股权等可分组记录', `
    <div id="preservationGroups" class="preservation-groups">
      ${groups.map((group, index) => preservationGroupHtml(group, index)).join('')}
    </div>
    <button class="btn preservation-add-group" type="button" onclick="addPreservationGroup()">${caseHomeIcon('plus')}添加一组保全信息</button>
  `, 'archive');
}
function preservationGroupHtml(group = {}, index = 0) {
  return `<article class="preservation-group-card" data-preservation-group>
    <div class="preservation-group-head"><strong>第 ${index + 1} 组保全信息</strong><button class="btn preservation-remove-group" type="button" onclick="removePreservationGroup(this)">移除本组</button></div>
    <div class="form-grid">
      <div class="form-grid full period-fields">
        ${preservationTypeField(group.preservation_type || '')}
        ${field('start_at','起算时间', dateOnly(group.start_at), '', 'date', `onchange="syncPreservationGroupDates('start_at', this)" oninput="syncPreservationGroupDates('start_at', this)"`)}
        ${field('period_years','期限（年）', group.period_years, '', 'number', `step="0.01" min="0" oninput="syncPreservationGroupDates('period_years', this)"`)}
        ${field('deadline_at','截止时间', dateOnly(group.deadline_at), '', 'date', `onchange="syncPreservationGroupDates('deadline_at', this)" oninput="syncPreservationGroupDates('deadline_at', this)"`)}
      </div>
      ${area('asset_content','保全财产内容', group.asset_content)}
      ${area('notes','保全情况 / 备注', group.notes)}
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
async function savePreservationEditor(editor, endpoint, body) {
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
  const itemId = editor.item?.id || 0;
  const items = groups.map((group, index) => {
    const payload = { ...common, ...group };
    const changes = itemId && index === 0
      ? Object.keys(PRESERVATION_RENEWAL_MATERIALS).filter(role => draft.selected[role] !== draft.original[role])
        .map(role => [role, draft.selected[role]?.value || ''])
      : selected.map(([role, material]) => [role, material.value]);
    if (changes.length) payload.renewal_materials = Object.fromEntries(changes);
    return payload;
  });
  const { ids } = await api(`${endpoint}/batch`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ item_id: itemId, items }),
  });
  const savedCount = new Set(ids).size;
  if (savedCount < items.length) toast(`已保存 ${savedCount} 组财产保全信息，相同记录已合并`);
  else toast(savedCount > 1 ? `已保存 ${savedCount} 组财产保全信息` : '已保存');
  await Promise.all([refreshAll(), refreshSeriesOverview()]);
  if (state.editing === editor) {
    const firstWithMaterials = items.findIndex(item => Object.values(item.renewal_materials || {}).some(Boolean));
    closeEditor();
    if (ids[firstWithMaterials]) await openDetail('preservations', ids[firstWithMaterials]);
  }
}
