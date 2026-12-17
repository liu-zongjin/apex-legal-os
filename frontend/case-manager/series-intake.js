const SERIES_INTAKE_FIELDS = {case_type:'案由', current_stage:'阶段', court:'受理机构'};

function currentSeriesIntake() {
  const session = state.seriesSideSession;
  return session?.workspace === state.seriesWorkspace ? session.intake : null;
}

function openSeriesIntake() {
  if (!state.seriesWorkspace?.id || !requireOnlineAction()) return;
  showSeriesSide('快捷收案', '从材料识别案号，核对后新增子案或补齐空白字段', '');
  const draft = {seriesId:state.seriesWorkspace.id, text:'', mode:'local', busy:'', error:'', index:0, items:null};
  state.seriesSideSession.intake = draft;
  renderSeriesIntake(draft, 'seriesIntakeText');
}

function seriesIntakeButton(label, handler, {primary=false, disabled=false}={}) {
  return `<button class="series-intake-action${primary ? ' primary' : ''}" type="button" onclick="${handler}" ${disabled ? 'disabled' : ''}>${label}</button>`;
}

function seriesIntakeInput(draft) {
  if (draft.mode === 'local') return `
    <label class="series-intake-label" for="seriesIntakeText">通知或文书正文</label>
    <textarea class="input series-intake-text" id="seriesIntakeText" rows="7" maxlength="24000" ${draft.busy ? 'disabled' : ''} oninput="updateSeriesIntakeText(this.value)" placeholder="粘贴含案号的通知、传票或文书">${esc(draft.text)}</textarea>
    <div class="series-intake-source-actions">
      <input id="seriesIntakeUpload" class="series-intake-hidden" tabindex="-1" type="file" accept=".pdf,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff,.txt,.text" onchange="previewSeriesIntakeUpload(this.files[0])" ${draft.busy ? 'disabled' : ''}>
      ${seriesIntakeButton('上传 PDF、截图或 TXT', "$('seriesIntakeUpload').click()", {disabled:!!draft.busy})}
      ${seriesIntakeButton('用 AI 识别材料', "switchSeriesIntakeMode('ai')", {disabled:!!draft.busy})}
    </div>`;
  return `
    <p class="series-intake-note">仅识别勾选的文件，使用 Stella 已配置的案件识别模型。</p>
    <div class="series-intake-source-actions">
      ${seriesIntakeButton(draft.files ? '更换文件夹' : '选择案件文件夹', 'pickSeriesIntakeFolder()', {disabled:!!draft.busy})}
      ${seriesIntakeButton('返回本地识别', "switchSeriesIntakeMode('local')", {disabled:!!draft.busy})}
    </div>
    ${draft.files ? `<fieldset class="series-intake-files" ${draft.busy ? 'disabled' : ''}>
      <legend>选择本次要识别的材料</legend>
      <div id="seriesIntakeMaterials" class="apf-picker">${draft.files.map((path, index) =>
        ApexFilePicker.row({path, is_directory:false}, {
          checkData:{'series-intake-index':index}, checkLabel:path,
          detail:path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '',
          checked:draft.selected.has(index), disabled:!!draft.busy,
        })).join('') || '<p>文件夹中没有可识别的材料。</p>'}</div>
    </fieldset>` : ''}
    ${draft.ocr?.length ? `<div class="series-intake-notice"><p>${esc(draft.ocr.join('、'))} 需要云端 OCR。继续后，相关页面会发送到已配置的 OCR 服务。</p>
      ${seriesIntakeButton('同意云端 OCR 并继续', 'recognizeSeriesIntakeFiles(true)', {disabled:!!draft.busy})}</div>` : ''}`;
}

function seriesIntakeReview(draft) {
  if (!draft.items.length) return '<p class="series-intake-note">未识别到完整案号。请检查正文、原件或尝试用 AI 识别材料。</p>';
  const item = draft.items[draft.index];
  const match = item.match;
  const isNew = match.status === 'new';
  const fields = isNew ? Object.keys(SERIES_INTAKE_FIELDS) : match.missing?.filter(key => item[key]) || [];
  const parties = isNew ? (item.parties || []).filter(party => !draft.commonNames.includes(party.name)).slice(0,20) : [];
  const display = item.review?.name ?? (parties[0]?.name || item.case_no);
  const matchLabel = match.status === 'blocked' ? '需核对归属' : isNew ? '新增子案' : '已匹配子案';
  const choices = draft.items.length > 1 ? `<fieldset class="series-intake-files" ${draft.busy ? 'disabled' : ''}>
    <legend>核对案号</legend>
    ${draft.items.map((candidate,index) => `<label><input type="radio" id="seriesIntakeCandidate${index}" name="seriesIntakeCandidate" ${index === draft.index ? 'checked' : ''} onchange="selectSeriesIntakeCandidate(${index})"><span>${esc(candidate.case_no)} · ${candidate.match.status === 'new' ? '待建' : candidate.match.status === 'existing' ? '已登记' : '需核对'}</span></label>`).join('')}
    </fieldset>` : '';
  return `${choices}<div class="series-intake-match">
    <strong>${esc(item.case_no)}</strong><span>${matchLabel}</span>
    ${match.display_name ? `<p>子案 ${esc(match.series_code || '')} · ${esc(match.display_name)}</p>` : ''}
    ${item.evidence?.case_no ? `<p class="series-intake-evidence">${esc(item.evidence.case_no)}</p>` : ''}
    ${match.reason ? `<p>${esc(match.reason)}</p>` : ''}
  </div>
  ${match.status !== 'blocked' ? `<fieldset class="series-intake-review" ${draft.busy ? 'disabled' : ''}>
    ${isNew ? `<label class="series-intake-field">子案名称<input class="input" id="seriesIntakeName" maxlength="200" value="${esc(display)}"></label>` : ''}
    ${fields.map(key => `<label class="series-intake-field">${isNew ? '' : '补录'}${SERIES_INTAKE_FIELDS[key]}
      <input class="input" maxlength="200" data-series-intake-field="${key}" value="${esc(item.review?.values[key] ?? (item[key] || ''))}" ${key === 'case_type' && isNew && draft.seriesCaseType ? `placeholder="沿用 ${esc(draft.seriesCaseType)}"` : ''}>
      ${item.evidence?.[key] ? `<small class="series-intake-evidence">${esc(item.evidence[key])}</small>` : ''}
    </label>`).join('')}
    ${parties.length ? `<div class="series-intake-parties"><h3>补充子案当事人</h3>
      ${parties.map((party,index) => `<fieldset class="series-intake-party"><legend><strong>${esc(party.name)}</strong>${party.role ? ` · ${esc(party.role)}` : ''}</legend>
        ${party.source ? `<small class="series-intake-evidence">${esc(party.source)}</small>` : ''}
        <div class="series-intake-party-choices">${Object.entries({'':'稍后处理',other:'对方当事人',client:'委托人'}).map(([group,label]) =>
          `<label><input type="radio" name="seriesIntakeParty${index}" data-series-intake-party="${index}" value="${group}" ${(item.review?.groups[index] || '') === group ? 'checked' : ''}>${label}</label>`).join('')}</div>
        </fieldset>`).join('')}
    </div>` : ''}
  </fieldset>` : ''}`;
}

function renderSeriesIntake(draft, focusId='') {
  if (currentSeriesIntake() !== draft) return;
  const item = draft.items?.[draft.index];
  const match = item?.match;
  $('seriesSideBody').innerHTML = `<div class="series-intake-drawer">
    ${draft.items ? seriesIntakeReview(draft) : seriesIntakeInput(draft)}
    ${draft.busy ? `<p class="series-intake-note" role="status">${esc(draft.busy)}</p>` : ''}
    ${draft.error ? `<p class="series-intake-error" role="alert">${esc(draft.error)}</p>` : ''}
    ${draft.success ? `<p class="series-intake-note" role="status">${esc(draft.success)}</p>` : ''}
  </div>`;
  const picker = $('seriesIntakeMaterials');
  if (picker) ApexFilePicker.attach(picker, {
    change(path, checked, event) {
      selectSeriesIntakeFile(Number(event.target.dataset.seriesIntakeIndex), checked);
    },
  });
  const disabled = !!draft.busy;
  const back = draft.items ? seriesIntakeButton('更换材料', 'resetSeriesIntakeReview()', {disabled}) : '';
  const open = match?.status === 'existing' ? seriesIntakeButton('查看子案', `openSeriesChildDetail(${Number(match.id)})`, {disabled}) : '';
  let next = '';
  if (match?.status === 'new') next = seriesIntakeButton('确认新增子案', 'commitSeriesIntake()', {primary:true,disabled});
  if (match?.status === 'existing' && match.missing?.some(key => item[key])) next = seriesIntakeButton('确认补齐空白项', 'commitSeriesIntake()', {primary:true,disabled});
  if (!draft.items && draft.mode === 'local') next = seriesIntakeButton('识别并核对', 'previewSeriesIntakeText()', {primary:true,disabled});
  if (!draft.items && draft.mode === 'ai' && !draft.ocr?.length) next = seriesIntakeButton('开始 AI 识别', 'recognizeSeriesIntakeFiles(false)', {primary:true,disabled});
  $('seriesSideFoot').innerHTML = `<div class="series-intake-footer">${back}${open}${next}</div>`;
  if (focusId) $(focusId)?.focus();
}

function updateSeriesIntakeText(text) {
  const draft = currentSeriesIntake();
  if (draft) draft.text = text;
}

function switchSeriesIntakeMode(mode) {
  const draft = currentSeriesIntake();
  if (!draft || draft.busy) return;
  Object.assign(draft, {mode, error:'', success:''});
  renderSeriesIntake(draft, mode === 'local' ? 'seriesIntakeText' : '');
}

function resetSeriesIntakeReview() {
  const draft = currentSeriesIntake();
  if (!draft || draft.busy) return;
  Object.assign(draft, {items:null, index:0, error:'', success:''});
  renderSeriesIntake(draft, draft.mode === 'local' ? 'seriesIntakeText' : '');
}

function selectSeriesIntakeCandidate(index) {
  const draft = currentSeriesIntake();
  if (!draft?.items?.[index] || draft.busy) return;
  captureSeriesIntakeReview(draft.items[draft.index]);
  Object.assign(draft, {index, error:'', success:''});
  renderSeriesIntake(draft, `seriesIntakeCandidate${index}`);
}

function seriesIntakeRequest(draft, path, body) {
  return api(`/api/case-manager/series/${draft.seriesId}/intake-${path}`, {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body),
  });
}

function setSeriesIntakePreview(draft, result) {
  Object.assign(draft, {items:result.items, commonNames:result.common_names || [], seriesCaseType:result.series_case_type, index:0});
}

async function runSeriesIntakeAction(note, handler) {
  const draft = currentSeriesIntake();
  if (!draft || draft.busy) return;
  Object.assign(draft, {busy:note, error:'', success:''});
  renderSeriesIntake(draft);
  try {
    await handler(draft);
  } catch (error) {
    draft.error = error.message;
  } finally {
    draft.busy = '';
    renderSeriesIntake(draft);
  }
}

function previewSeriesIntakeText() {
  return runSeriesIntakeAction('正在核对正文与案号…', async draft => {
    if (!draft.text.trim()) throw new Error('请粘贴含案号的通知或文书正文。');
    setSeriesIntakePreview(draft, await seriesIntakeRequest(draft, 'preview', {text:draft.text}));
  });
}

function previewSeriesIntakeUpload(file) {
  if (!file) return;
  return runSeriesIntakeAction('正在本机识别文件…', async draft => {
    if (file.size > 12 * 1024 * 1024) throw new Error('请选择 12 MB 以内的文件。');
    const data = new FormData();
    data.append('file', file);
    setSeriesIntakePreview(draft, await api(`/api/case-manager/series/${draft.seriesId}/intake-upload`, {method:'POST',body:data}));
  });
}

function pickSeriesIntakeFolder() {
  return runSeriesIntakeAction('正在选择文件夹…', async draft => {
    const result = await api('/api/case-manager/intake/folder', {method:'POST'});
    if (result.cancelled) return;
    Object.assign(draft, {token:result.session, files:result.files || [], selected:new Set(), ocr:[]});
  });
}

function selectSeriesIntakeFile(index, selected) {
  const draft = currentSeriesIntake();
  if (!draft || draft.busy) return;
  if (selected) draft.selected.add(index);
  else draft.selected.delete(index);
  if (draft.ocr?.length) {
    draft.ocr = [];
    renderSeriesIntake(draft);
  }
}

function seriesIntakeAICandidates(result) {
  const numbers = result.case_numbers || [];
  const byNumber = new Map();
  for (const number of numbers) {
    const key = String(number.case_no || '').replace(/[\s|｜]/g,'').replace(/[（(﹙]/g,'（').replace(/[）)﹚]/g,'）');
    if (key && !byNumber.has(key)) byNumber.set(key, number);
  }
  return byNumber;
}

function recognizeSeriesIntakeFiles(allowCloudOcr) {
  return runSeriesIntakeAction('正在识别所选材料…', async draft => {
    const paths = [...(draft.selected || [])].map(index => draft.files[index]);
    if (!paths.length) throw new Error('请先选择要识别的材料。');
    const result = await api('/api/case-manager/intake/recognize', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({session:draft.token,paths,allow_cloud_ocr:allowCloudOcr}),
    });
    if (currentSeriesIntake() !== draft) return;
    draft.ocr = result.consent_required || [];
    if (draft.ocr.length) return;
    const candidates = seriesIntakeAICandidates(result);
    const preview = await seriesIntakeRequest(draft, 'preview', {case_numbers:[...candidates.keys()]});
    for (const item of preview.items) {
      const number = candidates.get(item.case_no);
      if (!number) continue;
      Object.assign(item, {court:number.court, number_type:number.number_type, evidence:{case_no:number.source, court:number.source}});
      if (candidates.size !== 1) continue;
      item.parties = result.parties || [];
      for (const question of result.questions || []) {
        if (!['case_type','current_stage'].includes(question.field) || !question.value) continue;
        item[question.field] = question.value;
        item.evidence[question.field] = question.source;
      }
    }
    setSeriesIntakePreview(draft, preview);
  });
}

function captureSeriesIntakeReview(item) {
  const values = Object.fromEntries([...$('seriesSideBody').querySelectorAll('[data-series-intake-field]')]
    .map(input => [input.dataset.seriesIntakeField,input.value.trim()]));
  const groups = Object.fromEntries([...$('seriesSideBody').querySelectorAll('[data-series-intake-party]:checked')]
    .map(input => [input.dataset.seriesIntakeParty,input.value]));
  return item.review = {values,groups,name:$('seriesIntakeName')?.value.trim()};
}

function commitSeriesIntake() {
  const draft = currentSeriesIntake();
  const item = draft?.items?.[draft.index];
  if (!item || draft.busy || item.match.status === 'blocked') return;
  const {values,groups,name} = captureSeriesIntakeReview(item);
  const parties = (item.parties || []).filter(party => !draft.commonNames.includes(party.name));
  const accepted = Object.entries(groups).filter(([,group]) => group)
    .map(([index,group]) => ({...parties[Number(index)],party_group:group}));
  if (item.match.status === 'new' && !name) {
    draft.error = '请核对子案名称。';
    renderSeriesIntake(draft, 'seriesIntakeName');
    return;
  }
  const body = {case_no:item.case_no, number_type:item.number_type, display_name:name,
    expected_case_id:item.match.id, parties:accepted, ...values};
  const requestedNew = item.match.status === 'new';
  return runSeriesIntakeAction('正在保存…', async draft => {
    const session = state.seriesSideSession;
    const result = await seriesIntakeRequest(draft, 'commit', body);
    item.match = {...item.match,status:'existing',id:result.child_id,missing:[],
      series_code:result.series_code,display_name:result.display_name};
    draft.success = result.status === 'created' ? '子案已新增' : result.status === 'updated' ? '空白字段已补齐' : '该案号已登记';
    if (result.status === 'existing' && !requestedNew) return;
    if (state.seriesWorkspace?.id !== draft.seriesId) {
      scheduleCaseOfflineSnapshot(true,3000);
      return;
    }
    try {
      await reloadSeriesWorkspace();
    } catch (error) {
      draft.error = `子案已保存，刷新失败。${error.message}`;
    }
    if (state.seriesSideSession === session && state.seriesWorkspace?.id === draft.seriesId) {
      session.workspace = state.seriesWorkspace;
    }
  });
}
