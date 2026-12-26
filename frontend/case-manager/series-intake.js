const SERIES_INTAKE_FIELDS = {case_type:'案由', current_stage:'阶段', court:'受理机构'};
const SERIES_INTAKE_FILE_LIMIT = 100;

function currentSeriesIntake() {
  const session = state.seriesSideSession;
  return session?.workspace === state.seriesWorkspace ? session.intake : null;
}

function openSeriesIntake() {
  if (!state.seriesWorkspace?.id || !requireOnlineAction()) return;
  const title = $('seriesWorkspaceTitle')?.textContent || state.seriesWorkspace.title || '当前系列案';
  showSeriesSide('快捷收案', title, '');
  $('seriesSideSubtitle').innerHTML = `<span title="${esc(title)}">${esc(title)}</span>`;
  const draft = {seriesId:state.seriesWorkspace.id, text:'', mode:'start', busy:'', error:'', index:0, items:null};
  state.seriesSideSession.intake = draft;
  renderSeriesIntake(draft, 'seriesIntakeChoose');
}

function seriesIntakeSteps(item) {
  const step = item?.receipt ? 2 : item ? 1 : 0;
  return `<ol class="series-intake-steps" aria-label="收案进度">
    ${['添加材料','核对信息','收案完成'].map((label,i) =>
      `<li ${i===step ? 'aria-current="step"' : ''} class="${i<step ? 'complete' : ''}"><span>${i<step ? seriesIcon('done') : i+1}</span>${label}</li>`).join('')}
  </ol>`;
}

function seriesIntakeInput(draft) {
  if (draft.mode === 'ai') return seriesIntakePicker(draft);
  const disabled = draft.busy ? 'disabled' : '';
  return `<section class="series-intake-hero series-intake-panel">
    <div class="series-intake-art" aria-hidden="true"><i></i><b></b><span>${seriesIcon('ai')}</span></div>
    <h3>AI 识别立案</h3>
    <p>勾选通知书、传票等材料后，点击「开始 AI 识别」。AI 会提取案号、案由和当事人。</p>
    <button type="button" class="btn primary" id="seriesIntakeChoose" ${disabled}
      onclick="${draft.files ? "switchSeriesIntakeMode('ai')" : 'pickSeriesIntakeFolder()'}">${caseDetailIcon('folder')}${draft.files ? '继续选择材料' : '选择案件文件夹'}</button>
    <small>${draft.files ? `已选 ${draft.selected.size} 份 · ` : ''}仅将勾选的文件发送给案件识别模型</small>
  </section>
  <section class="series-intake-panel series-intake-local">
    <div class="series-intake-row"><h3>本机识别</h3><span class="series-intake-meta">无需调用 AI</span></div>
    <input id="seriesIntakeUpload" hidden type="file" accept=".pdf,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff,.txt,.text" onchange="previewSeriesIntakeUpload(this.files[0])" ${disabled}>
    <button class="series-intake-drop" type="button" onclick="$('seriesIntakeUpload').click()" ${disabled}
      ondragover="event.preventDefault();this.classList.add('dragging')" ondragleave="this.classList.remove('dragging')"
      ondrop="event.preventDefault();this.classList.remove('dragging');dropSeriesIntakeFile(event.dataTransfer.files)">
      <span>${seriesIcon('upload')}</span><strong>上传 PDF、截图或 TXT</strong>
      <small>点击或拖入单份文件 · 最大 12 MB · PDF 读取前 3 页</small>
    </button>
    <div class="series-intake-row">
      <label for="seriesIntakeText">或粘贴正文</label>
      <span class="series-intake-meta" id="seriesIntakeCount">${draft.text.length.toLocaleString()} / 24,000</span>
    </div>
    <textarea class="input series-intake-text" id="seriesIntakeText" rows="4" maxlength="24000" ${disabled}
      oninput="updateSeriesIntakeText(this.value)" placeholder="粘贴含完整案号的通知、传票或文书正文…">${esc(draft.text)}</textarea>
    <div class="series-intake-row">
      <span class="series-intake-meta">一次最多核对 20 个案号</span>
      <button type="button" class="btn" id="seriesIntakeReadText" onclick="previewSeriesIntakeText()" ${draft.busy || !draft.text.trim() ? 'disabled' : ''}>识别正文${seriesIcon('next')}</button>
    </div>
  </section>
  <p class="series-intake-footnote">${seriesIcon('shield')}确认后才会新增子案，已有子案只补齐空白项。</p>`;
}

function seriesIntakeFileRows(draft) {
  const search = draft.query.trim().toLowerCase();
  if (!search && !draft.selectedOnly) {
    return ApexFilePicker.tree(draft.files, draft.expanded, draft.selected, item => ({
      checkLabel:item.path, disabled:!!draft.busy, openDisabled:!!draft.busy,
    }));
  }
  return draft.files.filter(path => (!draft.selectedOnly || draft.selected.has(path)) && path.toLowerCase().includes(search))
    .map(path => ApexFilePicker.row({path}, {
      checkLabel:path, detail:path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '',
      checked:draft.selected.has(path), disabled:!!draft.busy,
    })).join('') || '<p class="series-intake-empty">没有符合条件的材料</p>';
}

function seriesIntakePicker(draft) {
  const count = draft.selected.size, disabled = draft.busy ? 'disabled' : '';
  const folder = draft.folderPath.split(/[\\/]/).filter(Boolean).pop() || '案件文件夹';
  return `${draft.ocr?.length ? `<section class="series-intake-notice" role="alert">
    <h3>需要云端 OCR</h3><p>同意后，以下文件的相关页面将发送到已配置的 OCR 服务。也可以取消勾选这些文件。</p>
    <ul>${draft.ocr.map(path=>`<li>${esc(path)}</li>`).join('')}</ul>
  </section>` : ''}
  <section class="series-intake-panel series-intake-picker apf-picker">
    <div class="series-intake-row">
      <h3>${seriesIcon('ai')}选择 AI 识别材料</h3>
      <button class="btn" type="button" onclick="pickSeriesIntakeFolder()" ${disabled}>更换文件夹</button>
    </div>
    <p class="series-intake-path" title="${esc(draft.folderPath)}">${caseDetailIcon('folder')}<span>${esc(folder)}</span> · ${draft.files.length} 份</p>
    ${draft.files.length ? `<label class="apf-search">${seriesIcon('search')}
      <input type="search" id="seriesIntakeSearch" placeholder="搜索文件名或路径" aria-label="搜索文件名或路径" value="${esc(draft.query)}" oninput="filterSeriesIntakeFiles(this.value)" ${disabled}>
    </label>
    <div class="series-intake-row">
      <button type="button" class="series-intake-filter" id="seriesIntakeFilter" aria-pressed="${draft.selectedOnly}" onclick="toggleSeriesIntakeSelected()" ${disabled}>${seriesIcon('done')}只看已选（${count}）</button>
      <button type="button" class="series-intake-link" onclick="clearSeriesIntakeFiles()" ${count ? disabled : 'disabled'}>清空选择</button>
    </div>
    <div id="seriesIntakeMaterials" role="group" aria-label="案件材料">${seriesIntakeFileRows(draft)}</div>`
    : '<p class="series-intake-empty">文件夹中没有可识别的材料，请更换文件夹。</p>'}
  </section>
  <p class="series-intake-footnote">${seriesIcon('shield')}仅将勾选的材料发送给案件识别模型，每次最多 ${SERIES_INTAKE_FILE_LIMIT} 份。</p>`;
}

function seriesIntakeReview(draft) {
  const item = draft.items[draft.index];
  const match = item.match;
  const isNew = match.status === 'new';
  const fields = isNew ? Object.keys(SERIES_INTAKE_FIELDS) : match.missing?.filter(key => item[key]) || [];
  const parties = isNew ? (item.parties || []).filter(party => !draft.commonNames.includes(party.name)).slice(0,20) : [];
  const display = item.review?.name ?? (parties[0]?.name || item.case_no);
  const matchLabel = match.status === 'blocked' ? '需核对归属' : isNew ? '待新增子案' : fields.length ? '待补齐空白项' : '已登记';
  const choices = draft.items.length > 1 ? `<fieldset class="series-intake-candidates" ${draft.busy ? 'disabled' : ''}>
    <legend>逐一核对案号 · ${draft.index+1} / ${draft.items.length}</legend>
    <div>${draft.items.map((candidate,index) => `<label><input type="radio" id="seriesIntakeCandidate${index}" name="seriesIntakeCandidate" ${index === draft.index ? 'checked' : ''} onchange="selectSeriesIntakeCandidate(${index})">
      <span>${esc(candidate.case_no)}</span><small>${candidate.receipt || (candidate.match.status === 'new' ? '待新增' : candidate.match.status === 'existing' ? '已登记' : '需核对')}</small></label>`).join('')}</div>
  </fieldset>` : '';
  return `${choices}<section class="series-intake-panel series-intake-match">
    <div class="series-intake-row"><span class="series-intake-meta">${esc(draft.source)}${item.number_type ? ` · ${esc(item.number_type)}` : ''}</span>
      <strong class="series-intake-badge ${item.receipt ? 'saved' : ''}" role="status">${item.receipt || matchLabel}</strong></div>
    <h3>${esc(item.case_no)}</h3>
    ${match.display_name ? `<p>子案 ${esc(match.series_code || '')} · ${esc(match.display_name)}</p>` : ''}
    ${item.evidence?.case_no ? `<div class="case-intake-source"><span>识别依据</span><p>${esc(item.evidence.case_no)}</p></div>` : ''}
    ${match.reason ? `<p class="series-intake-error">${esc(match.reason)}</p>` : ''}
    ${!item.receipt && match.status === 'existing' ? `<p class="series-intake-meta">${fields.length ? '仅补录下方空白项，已有内容保持不变。' : '本次没有可补录的空白项。'}</p>` : ''}
  </section>
  ${isNew || fields.length ? `<fieldset class="series-intake-panel series-intake-review" ${draft.busy ? 'disabled' : ''}>
    ${isNew ? `<label class="series-intake-field">子案名称<input class="input" id="seriesIntakeName" maxlength="200" required value="${esc(display)}"></label>` : ''}
    ${fields.map(key => `<label class="series-intake-field">${isNew ? '' : '补录'}${SERIES_INTAKE_FIELDS[key]}
      <input class="input" maxlength="200" data-series-intake-field="${key}" value="${esc(item.review?.values[key] ?? (item[key] || ''))}"
        ${key === 'case_type' ? 'data-apex-cause data-manager-cause' : key === 'court' ? 'data-apex-tribunal' : ''}
        placeholder="${key === 'case_type' && isNew && draft.seriesCaseType ? `沿用 ${esc(draft.seriesCaseType)}` : '可补充'}">
      ${item.evidence?.[key] && item.evidence[key] !== item.evidence.case_no ? `<small>${esc(item.evidence[key])}</small>` : ''}
    </label>`).join('')}
    ${parties.length ? `<div class="series-intake-parties"><h3>子案当事人</h3>
      ${parties.map((party,index) => `<fieldset class="series-intake-party"><legend><strong>${esc(party.name)}</strong>${party.role ? ` · ${esc(party.role)}` : ''}</legend>
        ${party.source ? `<small>${esc(party.source)}</small>` : ''}
        <div class="series-intake-party-choices">${Object.entries({'':'暂不录入',other:'对方当事人',client:'委托人'}).map(([group,label]) =>
          `<label><input type="radio" name="seriesIntakeParty${index}" data-series-intake-party="${index}" value="${group}" ${(item.review?.groups[index] || '') === group ? 'checked' : ''}>${label}</label>`).join('')}</div>
        </fieldset>`).join('')}
    </div>` : ''}
  </fieldset>` : ''}`;
}

function seriesIntakeFooter(draft, item) {
  const disabled = draft.busy ? 'disabled' : '';
  if (!item && draft.mode !== 'ai') return '';
  if (!item) {
    const count = draft.selected.size, consent = !!draft.ocr?.length;
    return `<div class="series-intake-footer">
      <button type="button" class="series-intake-link" onclick="switchSeriesIntakeMode('start')" ${disabled}>${seriesIcon('back')}返回</button>
      <span class="series-intake-meta" role="status">已选 ${count} 份</span>
      <button class="btn primary" type="button" onclick="recognizeSeriesIntakeFiles(${consent})" ${count ? disabled : 'disabled'}>
        ${seriesIcon('ai')}${consent ? '同意云端 OCR 并继续' : '开始 AI 识别'}</button>
    </div>`;
  }
  const match = item.match;
  const add = match.status === 'new';
  const fill = match.status === 'existing' && match.missing?.some(key => item[key]);
  return `<div class="series-intake-footer">
    <button type="button" class="series-intake-link" onclick="resetSeriesIntakeReview()" ${disabled}>${seriesIcon('back')}更换材料</button>
    ${match.status === 'existing' ? `<button type="button" class="btn ${fill ? '' : 'primary'}" onclick="openSeriesChildDetail(${Number(match.id)})" ${disabled}>查看子案</button>` : ''}
    ${add || fill ? `<button class="btn primary" type="button" onclick="commitSeriesIntake()" ${disabled}>${seriesIcon('done')}${add ? '确认新增子案' : '确认补齐空白项'}</button>` : ''}
  </div>`;
}

function renderSeriesIntake(draft, focusId='') {
  if (currentSeriesIntake() !== draft) return;
  const item = draft.items?.[draft.index];
  const body = $('seriesSideBody');
  body.innerHTML = `<div class="series-intake-drawer" id="seriesIntakeContent" tabindex="-1">
    ${seriesIntakeSteps(item)}
    ${draft.busy ? `<p class="series-intake-notice" role="status">${esc(draft.busy)}</p>` : ''}
    ${draft.error ? `<p class="series-intake-notice series-intake-error" role="alert">${esc(draft.error)}</p>` : ''}
    ${item ? seriesIntakeReview(draft) : seriesIntakeInput(draft)}
  </div>`;
  $('seriesSideFoot').innerHTML = seriesIntakeFooter(draft, item);
  const picker = $('seriesIntakeMaterials');
  if (picker) ApexFilePicker.attach(picker, {
    open(path) {
      if (draft.expanded.has(path)) draft.expanded.delete(path);
      else draft.expanded.add(path);
      refreshSeriesIntakeFiles(draft, path, '.apf-open');
    },
    change(path, checked, event, row) {
      const directory = row.classList.contains('apf-folder');
      const files = directory ? draft.files.filter(file => file.startsWith(path + '/')) : [path];
      selectSeriesIntakeFiles(files, checked, path);
    },
  });
  body.scrollTop = 0;
  if (focusId) $(focusId)?.focus({preventScroll:focusId === 'seriesIntakeContent'});
}

function focusSeriesIntakeFile(path, target, top) {
  const picker = $('seriesIntakeMaterials');
  picker.scrollTop = top;
  const row = [...picker.children].find(row => row.dataset.path === path);
  (row?.querySelector(target) || $('seriesIntakeFilter')).focus({preventScroll:true});
}

function refreshSeriesIntakeFiles(draft, path, target) {
  const picker = $('seriesIntakeMaterials');
  const top = picker.scrollTop;
  picker.innerHTML = seriesIntakeFileRows(draft);
  ApexFilePicker.sync(picker);
  if (path) focusSeriesIntakeFile(path, target, top);
  else picker.scrollTop = 0;
}

function filterSeriesIntakeFiles(query) {
  const draft = currentSeriesIntake();
  if (!draft || draft.busy) return;
  draft.query = query;
  refreshSeriesIntakeFiles(draft);
}

function toggleSeriesIntakeSelected() {
  const draft = currentSeriesIntake();
  if (!draft || draft.busy) return;
  draft.selectedOnly = !draft.selectedOnly;
  draft.query = '';
  renderSeriesIntake(draft, 'seriesIntakeFilter');
}

function selectSeriesIntakeFiles(paths, checked, path) {
  const draft = currentSeriesIntake();
  if (!draft || draft.busy) return;
  const selected = new Set(draft.selected);
  for (const file of paths) {
    if (checked) selected.add(file);
    else selected.delete(file);
  }
  const overflow = selected.size > SERIES_INTAKE_FILE_LIMIT;
  if (!overflow) {
    draft.selected = selected;
    draft.ocr = [];
    if (!selected.size) draft.selectedOnly = false;
  }
  draft.error = overflow ? `每次最多识别 ${SERIES_INTAKE_FILE_LIMIT} 份材料。本次勾选未生效，请缩小选择范围。` : '';
  const picker = $('seriesIntakeMaterials');
  const top = picker?.scrollTop;
  const scroll = $('seriesSideBody').scrollTop;
  renderSeriesIntake(draft);
  if (!picker) return;
  if (!overflow) $('seriesSideBody').scrollTop = scroll;
  focusSeriesIntakeFile(path, '.apf-check', top);
}

function clearSeriesIntakeFiles() {
  const draft = currentSeriesIntake();
  if (!draft || draft.busy) return;
  selectSeriesIntakeFiles(draft.selected, false);
}

function updateSeriesIntakeText(text) {
  const draft = currentSeriesIntake();
  if (!draft || draft.busy) return;
  draft.text = text;
  $('seriesIntakeCount').textContent = `${text.length.toLocaleString()} / 24,000`;
  $('seriesIntakeReadText').disabled = !text.trim();
}

function switchSeriesIntakeMode(mode) {
  const draft = currentSeriesIntake();
  if (!draft || draft.busy) return;
  Object.assign(draft, {mode, error:'', ocr:[]});
  renderSeriesIntake(draft, mode === 'ai' ? 'seriesIntakeFilter' : 'seriesIntakeChoose');
}

function resetSeriesIntakeReview() {
  const draft = currentSeriesIntake();
  if (!draft || draft.busy) return;
  Object.assign(draft, {items:null, index:0, error:''});
  renderSeriesIntake(draft, draft.mode === 'ai' ? 'seriesIntakeFilter' : 'seriesIntakeChoose');
}

function selectSeriesIntakeCandidate(index) {
  const draft = currentSeriesIntake();
  if (!draft?.items?.[index] || draft.busy) return;
  captureSeriesIntakeReview(draft.items[draft.index]);
  Object.assign(draft, {index, error:''});
  renderSeriesIntake(draft, `seriesIntakeCandidate${index}`);
}

function seriesIntakeRequest(draft, path, body) {
  return api(`/api/case-manager/series/${draft.seriesId}/intake-${path}`, {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body),
  });
}

function setSeriesIntakePreview(draft, result, source) {
  if (!result.items.length) {
    draft.error = draft.mode === 'ai' ? '未识别到完整案号，请改选含案号的材料，或返回粘贴正文。'
      : '未识别到完整案号，请检查原文，或选择上方的 AI 识别立案。';
    return;
  }
  Object.assign(draft, {items:result.items, commonNames:result.common_names || [], seriesCaseType:result.series_case_type, index:0, source});
}

async function runSeriesIntakeAction(note, handler) {
  const draft = currentSeriesIntake();
  if (!draft || draft.busy) return;
  Object.assign(draft, {busy:note, error:''});
  renderSeriesIntake(draft, 'seriesIntakeContent');
  try {
    await handler(draft);
  } catch (error) {
    draft.error = error.message;
  } finally {
    draft.busy = '';
    renderSeriesIntake(draft, 'seriesIntakeContent');
  }
}

function previewSeriesIntakeText() {
  return runSeriesIntakeAction('正在核对正文与案号…', async draft => {
    if (!draft.text.trim()) throw new Error('请粘贴含案号的通知或文书正文。');
    setSeriesIntakePreview(draft, await seriesIntakeRequest(draft, 'preview', {text:draft.text}), '本机识别 · 正文');
  });
}

function dropSeriesIntakeFile(files) {
  if (files.length === 1) return previewSeriesIntakeUpload(files[0]);
  const draft = currentSeriesIntake();
  if (!draft || draft.busy) return;
  draft.error = '请一次拖入一份文件。多份材料可使用 AI 识别立案。';
  renderSeriesIntake(draft);
}

function previewSeriesIntakeUpload(file) {
  if (!file) return;
  return runSeriesIntakeAction(`正在本机识别 ${file.name}…`, async draft => {
    if (!file.size || file.size > 12 * 1024 * 1024) throw new Error('请选择 12 MB 以内的非空文件。');
    if (!/\.(pdf|png|jpe?g|webp|bmp|tiff?|te?xt)$/i.test(file.name)) throw new Error('请选择 PDF、截图或 TXT 文件。');
    const data = new FormData();
    data.append('file', file);
    const result = await api(`/api/case-manager/series/${draft.seriesId}/intake-upload`, {method:'POST',body:data});
    setSeriesIntakePreview(draft, result, `本机识别 · ${file.name}`);
  });
}

function pickSeriesIntakeFolder() {
  return runSeriesIntakeAction('正在选择文件夹…', async draft => {
    const result = await api('/api/case-manager/intake/folder', {method:'POST'});
    if (result.cancelled) return;
    Object.assign(draft, {mode:'ai', token:result.session, folderPath:result.folder_path || '', files:result.files || [],
      selected:new Set(), expanded:new Set(), query:'', selectedOnly:false, ocr:[]});
  });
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
  const draft = currentSeriesIntake();
  if (!draft?.selected?.size || draft.mode !== 'ai' || draft.items || allowCloudOcr !== !!draft.ocr.length) return;
  const paths = [...draft.selected];
  return runSeriesIntakeAction(`AI 正在阅读 ${paths.length} 份材料，提取案号和案件信息…`, async draft => {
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
    setSeriesIntakePreview(draft, preview, `AI 识别 · ${paths.length} 份材料${result.model ? ` · ${result.model}` : ''}`);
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
    item.receipt = result.status === 'created' ? '子案已新增' : result.status === 'updated' ? '空白字段已补齐' : '该案号已登记';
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
