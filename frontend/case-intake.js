/* Material-first case intake. Suggestions remain a draft until the user applies them. */
function intakeState() {
  if (!state.editing?.isNew) return null;
  return state.editing.intake || (state.editing.intake = { files: [], selected: [], parties: [], caseNumbers: [], questions: [] });
}
function intakeSourceHtml(source) {
  return `<div class="case-intake-source"><span>原识别依据</span><p>${esc(source || '未提供')}</p></div>`;
}
function intakeChoiceHtml(label, selected, action, key, skipped = false) {
  return `<button class="btn case-intake-choice ${selected ? (skipped ? 'is-skipped' : 'is-selected') : ''}" type="button" aria-pressed="${selected}" data-intake-choice="${key}" onclick="${action}">${selected ? '<span class="case-intake-choice-mark" aria-hidden="true">✓</span>' : ''}${label}</button>`;
}
function intakeQuestionEditorHtml(q, i) {
  let control;
  if (q.field === 'current_stage') {
    control = `<div class="case-intake-value-label"><span>诉讼阶段（选择或创建）</span>${ApexCaseStagePicker.markup(q.value, `data-intake-stage-question="${i}" aria-label="诉讼阶段"`)}</div>`;
  } else if (['court_contact','party_contact','memo'].includes(q.field)) {
    control = `<label class="case-intake-value-label">识别内容（可修改）<textarea class="input case-intake-value" maxlength="2000" oninput="updateIntakeQuestion(${i},this.value,this)">${esc(q.value)}</textarea></label>`;
  } else {
    const cause = q.field === 'case_type';
    control = `<label class="case-intake-value-label">${cause ? '案件类型（案由）' : '识别内容（可修改）'}<input class="input case-intake-value" maxlength="2000" value="${esc(q.value)}" ${cause ? 'data-apex-cause data-manager-cause placeholder="搜索或选择案由"' : q.field === 'court' ? 'data-apex-tribunal' : ''} oninput="updateIntakeQuestion(${i},this.value,this)"></label>`;
  }
  return control + (q.unmatched_value ? `<p class="case-intake-unmatched">原识别内容“${esc(q.unmatched_value)}”未能匹配目录，请选择或填写后再确认。</p>` : '');
}
// Group only complete, matching names of the same kind, before the user edits
// anything. Preserve each document's role and evidence for review and splitting.
function intakePartySuggestions(rows) {
  const groups = new Map();
  for (const row of rows) {
    const name = String(row.name || '').normalize('NFKC').trim()
      .replace(/([\u3400-\u9fff])\s+(?=[\u3400-\u9fff])/g, '$1');
    const key = !name || /[某*×□]/.test(name) ? row : JSON.stringify([row.type, name]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  return [...groups.values()].map(matches => {
    const party = {...matches[0], group:''};
    if (matches.length > 1) {
      party.matches = matches;
      party.role = matches.find(row => row.role)?.role || '';
    }
    return party;
  });
}

function intakePartyEvidence(party, index) {
  if (!party.matches) return intakeSourceHtml(party.source);
  const sources = [...new Set(party.matches.map(row => [row.role, row.source].filter(Boolean).join(' · ')))];
  return `<div class="case-intake-source"><span>合并 ${party.matches.length} 条识别结果</span>
    <div>${sources.map(source => `<p>${esc(source)}</p>`).join('')}</div>
    <button type="button" class="btn" onclick="splitIntakeParty(${index})">拆分同名当事人</button></div>`;
}

function splitIntakeParty(index) {
  const draft = intakeState(), party = draft?.parties[index];
  if (!party?.matches || draft.busy) return;
  const {matches, ...first} = party;
  draft.parties.splice(index, 1, first, ...matches.slice(1).map(row => ({...row, group:''})));
  refreshIntake();
}

function intakeResultsHtml(intake) {
  const parties = intake.parties || [], numbers = intake.caseNumbers || [], questions = intake.questions || [];
  const selectedParties = parties.filter(p => p.group).length;
  const selectedFields = numbers.filter(n => n.accepted).length + questions.filter(q => q.accepted).length;
  return `<div class="case-intake-results" aria-labelledby="caseIntakeResultsTitle">
    <header class="case-intake-results-header"><div><span class="intake-eyebrow">识别完成 · 请核对</span><h4 id="caseIntakeResultsTitle">确认要填入的案件信息</h4><p class="case-intake-help">可直接修改识别内容，请对照原件核对。未选择的内容不会填入。</p></div><div class="case-intake-result-count" aria-live="polite"><strong>${selectedParties + selectedFields}</strong><span>项已选择</span></div></header>
    ${parties.length ? `<section class="case-intake-result-section"><div class="case-intake-section-head"><div><h5>当事人 <span>${parties.length}</span></h5><p>将委托客户标为“委托人”，可同时选择多位委托人和对方。</p></div><span>已选 ${selectedParties} 位</span></div><div class="case-intake-card-list">${parties.map((p, i) => `<article class="case-intake-question case-intake-party"><div class="case-intake-card-head"><strong>当事人 ${String(i + 1).padStart(2, '0')}</strong><span>${p.type === '个人' ? '个人' : '单位'}</span></div><div class="case-intake-edit-grid"><label>当事人名称<input class="input" value="${esc(p.name)}" maxlength="500" oninput="updateIntakeParty(${i},'name',this.value,this)"></label><label>诉讼地位<input class="input" value="${esc(p.role || '')}" maxlength="200" placeholder="可补充或修改" oninput="updateIntakeParty(${i},'role',this.value,this)"></label></div>${intakePartyEvidence(p, i)}<div class="case-intake-card-footer"><div class="case-intake-choice-group" role="group" aria-label="当事人 ${i + 1} 的身份">${[['client','委托人'],['other','对方'],['','暂不录入']].map(([v,label]) => intakeChoiceHtml(label, p.group === v, `setIntakeParty(${i}, '${v}')`, `party-${i}-${v || 'skip'}`, !v)).join('')}</div><div class="case-intake-secondary-actions"><button class="btn" type="button" onclick="setIntakePartyType(${i}, '${p.type === '个人' ? '单位' : '个人'}')">${p.type === '个人' ? '个人' : '单位'} · 切换</button>${p.type !== '个人' ? `<button class="btn" type="button" onclick="lookupIntakeParty(${i})">工商查询</button>` : ''}</div></div>${p.candidates?.length ? `<div class="case-intake-candidates">${p.candidates.map((c,j) => `<button class="btn" type="button" onclick="selectIntakeCompany(${i},${j})">${esc(c.name)}</button>`).join('')}</div>` : ''}${p.profile ? `<small class="case-intake-profile">已查询：${esc(p.profile.name || p.name)} · ${esc(p.profile.identity_code || '未返回统一社会信用代码')} · ${esc(p.profile.data_source || '工商信息')}。请核对后应用。</small>` : ''}</article>`).join('')}</div></section>` : ''}
    ${numbers.length ? `<section class="case-intake-result-section case-intake-numbers"><div class="case-intake-section-head"><div><h5>案号 <span>${numbers.length}</span></h5><p>逐个确认，选中的案号将分别填入独立行。</p></div><span>已选 ${numbers.filter(n => n.accepted).length} 项</span></div><div class="case-intake-card-list">${numbers.map((n, i) => `<article class="case-intake-question case-intake-number" data-intake-number="${i}"><div class="case-intake-card-head"><strong>案号 ${String(i + 1).padStart(2, '0')}</strong></div><div class="case-intake-edit-grid case-intake-number-grid"><label>案号<input class="input" value="${esc(n.case_no || '')}" maxlength="200" oninput="updateIntakeCaseNumber(${i},'case_no',this.value)"></label><label>受理机构<input class="input" data-apex-tribunal value="${esc(n.court || '')}" maxlength="200" oninput="updateIntakeCaseNumber(${i},'court',this.value,this)"></label><div class="case-intake-value-label"><span>性质</span>${ApexCaseStagePicker.markup(n.number_type, `data-intake-stage-number="${i}" aria-label="案号 ${i + 1} 的性质"`)}</div></div>${n.court_hint ? `<p class="case-intake-unmatched" data-intake-hint="court">原识别机构“${esc(n.court_hint)}”未能确认全称，请核对后填写。</p>` : ''}${n.number_type_hint ? `<p class="case-intake-unmatched" data-intake-hint="number_type">原识别性质“${esc(n.number_type_hint)}”未能匹配阶段，请选择。</p>` : ''}${intakeSourceHtml(n.source)}<div class="case-intake-card-footer"><div class="case-intake-choice-group" role="group" aria-label="案号 ${i + 1} 的填入选择">${intakeChoiceHtml('确认填入', !!n.accepted, `setIntakeCaseNumber(${i},true)`, `number-${i}-yes`)}${intakeChoiceHtml('暂不填入', !n.accepted, `setIntakeCaseNumber(${i},false)`, `number-${i}-no`, true)}</div></div></article>`).join('')}</div></section>` : ''}
    ${questions.length ? `<section class="case-intake-result-section"><div class="case-intake-section-head"><div><h5>案件信息 <span>${questions.length}</span></h5><p>逐项核对识别内容，再选择是否填入。</p></div><span>已选 ${questions.filter(q => q.accepted).length} 项</span></div><div class="case-intake-card-list">${questions.map((q, i) => `<article class="case-intake-question case-intake-field"><div class="case-intake-card-head"><strong>${esc(q.question)}</strong></div>${intakeQuestionEditorHtml(q, i)}${intakeSourceHtml(q.source)}<div class="case-intake-card-footer"><div class="case-intake-choice-group" role="group" aria-label="案件信息 ${i + 1} 的填入选择">${intakeChoiceHtml('确认填入', !!q.accepted, `setIntakeQuestion(${i},true)`, `question-${i}-yes`)}${intakeChoiceHtml('暂不填入', !q.accepted, `setIntakeQuestion(${i},false)`, `question-${i}-no`, true)}</div></div></article>`).join('')}</div></section>` : ''}
    ${!parties.length && !questions.length && !numbers.length ? '<p class="case-intake-empty">没有识别到可确认的信息，请在下方手动填写。</p>' : `<div class="case-intake-result-footer"><span>确认委托人且信息齐全后，系统会自动生成案名并保存案件。</span><button class="btn primary" type="button" onclick="applyIntake()" ${intake.busy ? 'disabled' : ''}>填入并继续创建案件</button></div>`}
  </div>`;
}
function caseIntakeHtml() {
  const intake = intakeState();
  if (!intake) return '';
  if (!intake.folderPath) return `<div id="caseIntakePanel" class="intake-welcome"><div><span class="intake-eyebrow">AI 识别建案</span><h4>从案件材料开始</h4><p>无需先添加客户。选择起诉状、答辩状或合同等材料，识别后再确认委托人和案件信息。</p></div><button id="caseIntakeChoose" class="btn primary" ${intake.busy ? 'disabled' : ''} type="button" onclick="selectIntakeFolder(true)">选择案件材料</button></div>`;
  const files = intake.files || [];
  return `<div class="case-intake" id="caseIntakePanel">
    <fieldset class="case-intake-body" ${intake.busy ? 'disabled' : ''}>
    ${intake.recognizing ? `<div class="case-intake-progress" id="caseIntakeProgress"><div class="case-intake-progress-copy"><span class="intake-eyebrow">AI 识别中</span><h4>正在阅读案件材料</h4><p>已选择 ${intake.selected.length} 份材料，正在提取当事人、案号和案件信息。</p></div><div class="case-intake-glow" id="caseIntakeGlow"></div><p class="case-intake-progress-fallback" role="status">正在识别，请稍候…</p></div>` : `<div class="case-intake-actions"><button class="btn" type="button" onclick="toggleIntakePicker()" aria-expanded="${!!intake.pickerOpen}">${intake.pickerOpen ? '收起材料' : '选择识别材料'}</button><span>已选 ${intake.selected.length} / ${files.length} 个文件（每次最多 100 个）</span></div>
      ${intake.pickerOpen ? `<p class="case-intake-help">勾选能说明当事人和案由的材料，例如起诉状、答辩状或合同；可展开文件夹逐份选择，也可勾选整个文件夹。仅所选材料会发送给当前 AI 服务。</p>
      <div class="case-intake-actions"><button class="btn" type="button" onclick="setIntakeSelection(true)">选择全部</button><button class="btn" type="button" onclick="setIntakeSelection(false)">清空选择</button></div>
      <div class="case-intake-files apf-picker">${files.length ? intakeFileTreeHtml(intake) : '<p>文件夹中没有支持的材料。</p>'}</div><div class="intake-next"><span>已选 ${intake.selected.length} 个文件 · 每次最多 100 个</span><button class="btn primary" type="button" onclick="beginIntakeRecognition()" ${intake.selected.length ? '' : 'disabled'}>开始识别所选材料</button></div>` : ''}
    ${intake.ocr?.length ? `<div class="case-intake-notice">以下文件需要云端文字识别：${esc(intake.ocr.join('、'))}。同意后会将相关页面发送至已配置的 OCR 服务。<br><button class="btn" type="button" onclick="recognizeIntake(true)" ${intake.busy ? 'disabled' : ''}>同意并继续识别</button></div>` : ''}
    ${intake.result ? intakeResultsHtml(intake) : ''}`}
    </fieldset>
  </div>`;
}
function intakeFileTreeHtml(intake) {
  return ApexFilePicker.tree(intake.files, new Set(intake.expanded), new Set(intake.selected),
    (item, {index, expanded}) => item.is_directory ? {
      checkData: {'intake-dir': item.path}, checkLabel: item.name,
      openData: {'intake-expand': item.path}, openLabel: `${expanded ? '收起' : '展开'}文件夹 ${item.name}`,
    } : {checkData: {'intake-file-index': index}, checkLabel: item.name});
}
function refreshIntake() {
  const panel = $('caseIntakePanel');
  const scroll = panel?.querySelector('.case-intake-files')?.scrollTop || 0;
  if (panel) panel.outerHTML = caseIntakeHtml();
  const picker = $('caseIntakePanel')?.querySelector('.case-intake-files');
  if (picker) {
    ApexFilePicker.attach(picker, {
      open: toggleIntakeDirectory,
      change(path, checked, event) {
        if (event.target.hasAttribute('data-intake-dir')) toggleIntakeDirectorySelection(path, checked);
        else toggleIntakeFile(Number(event.target.dataset.intakeFileIndex), checked);
      },
    });
    picker.scrollTop = scroll;
  }
  const d=intakeState();
  const host=$('caseIntakeGlow');
  if (d?.recognizing && host && typeof startSummaryGenerationGlow === 'function') {
    if (d.recognitionGlow?.host !== host) {
      d.recognitionGlow?.glow.finish();
      host.hidden=window.ApexLifecycle?.active === false;
      d.recognitionGlow={host, glow:startSummaryGenerationGlow(host, '正在识别案件材料…', '请稍候，材料识别中…')};
      $('caseIntakeProgress')?.classList.add('has-glow');
    }
  }
}
window.ApexLifecycle?.onChange(active => {
  const host=$('caseIntakeGlow');
  if (host) host.hidden=!active;
});
function refreshIntakeChoice(key) {
  refreshIntake();
  $('caseIntakePanel')?.querySelector(`[data-intake-choice="${key}"]`)?.focus({preventScroll:true});
}
async function selectIntakeFolder(openPicker=false) {
  const editing=state.editing, d=intakeState(); if (!d || d.busy) return;
  d.busy=true; refreshIntake();
  try {
    const selected = await api('/api/case-manager/intake/folder', {method:'POST'});
    if (selected.cancelled || state.editing !== editing || editing.intake !== d) return;
    editing.intake = {session:selected.session, folderPath:selected.folder_path, files:selected.files || [], selected:[], parties:[], caseNumbers:[], questions:[],pickerOpen:!!openPicker,expanded:[]};
    renderCaseFolderUnboundPanel();
    refreshIntake();
  } catch (e) { if (state.editing === editing) toast(e.message || '选择文件夹失败'); }
  finally { d.busy=false; if (state.editing === editing && editing.intake === d) refreshIntake(); }
}
async function beginIntakeRecognition() {
  const d=intakeState(); if(!d || d.busy) return;
  if(!d.folderPath) return selectIntakeFolder(true);
  if(!d.selected.length) { d.pickerOpen=true; refreshIntake(); return toast('请选择要识别的文件或文件夹'); }
  return recognizeIntake(false);
}
function toggleIntakePicker() { const d=intakeState(); if(!d || d.busy) return; d.pickerOpen=!d.pickerOpen; refreshIntake(); }
function toggleIntakeDirectory(path) {
  const draft = intakeState();
  if (!draft || draft.busy) return;
  const expanded = new Set(draft.expanded);
  if (expanded.has(path)) expanded.delete(path);
  else expanded.add(path);
  draft.expanded = [...expanded];
  refreshIntake();
  [...$('caseIntakePanel').querySelectorAll('[data-intake-expand]')].find(el => el.dataset.intakeExpand === path)?.focus();
}
function toggleIntakeDirectorySelection(path, checked) {
  const draft = intakeState();
  if (!draft || draft.busy) return;
  const selected = new Set(draft.selected);
  for (const file of draft.files) {
    if (!file.startsWith(path + '/')) continue;
    if (checked) selected.add(file);
    else selected.delete(file);
  }
  Object.assign(draft, {selected: [...selected], result: null, ocr: [], caseNumbers: []});
  refreshIntake();
  [...$('caseIntakePanel').querySelectorAll('[data-intake-dir]')].find(el => el.dataset.intakeDir === path)?.focus();
}
function setIntakeSelection(all) { const d=intakeState(); if (!d || d.busy) return; d.selected=all ? d.files.slice() : []; d.result=null; d.ocr=[]; d.caseNumbers=[]; refreshIntake(); }
function toggleIntakeFile(index, checked) { const d=intakeState(), path=d?.files[index]; if (!path || d.busy) return; d.selected=checked ? [...new Set([...d.selected,path])] : d.selected.filter(p=>p!==path); d.result=null; d.ocr=[]; d.caseNumbers=[]; refreshIntake(); $('caseIntakePanel')?.querySelector(`[data-intake-file-index="${index}"]`)?.focus(); }
async function recognizeIntake(allowCloudOcr) {
  const d=intakeState(); if (d?.busy) return; if (!d?.selected.length) return toast('请先选择材料');
  if (d.selected.length > 100) return toast('一次最多识别 100 个文件，请缩小选择范围');
  d.busy=true; d.recognizing=true; refreshIntake();
  const progress=$('caseIntakeProgress');
  requestAnimationFrame(() => {
    if (d.recognizing && progress?.isConnected && progress.getClientRects().length) progress.scrollIntoView({block:'nearest'});
  });
  try {
    const result=await api('/api/case-manager/intake/recognize',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session:d.session,paths:d.selected,allow_cloud_ocr:allowCloudOcr})});
    if (state.editing?.intake !== d) return;
    if (result.consent_required?.length) { d.ocr=result.consent_required; d.result=null; }
    else { d.ocr=[]; d.pickerOpen=false; d.result=result; d.parties=intakePartySuggestions(result.parties || []); d.caseNumbers=(result.case_numbers||[]).map(n=>({...n,accepted:false})); d.questions=(result.questions||[]).map(q=>({...q,accepted:false})); }
  } catch(e) { if(state.editing?.intake === d) toast(e.message || '识别失败，请重试或手动填写'); }
  finally {
    d.recognizing=false;
    const glow=d.recognitionGlow?.glow; d.recognitionGlow=null;
    if (glow) await glow.finish();
    d.busy=false; if (state.editing?.intake === d) refreshIntake();
  }
}
function updateIntakeParty(index, field, value, input) {
  const d=intakeState(), p=d?.parties[index]; if(!p || d.busy || !['name','role'].includes(field)) return;
  p[field]=value;
  if(field==='name') { p.profile=null; p.candidates=[]; const row=input?.closest('.case-intake-question'); row?.querySelector('.case-intake-profile')?.remove(); row?.querySelector('.case-intake-candidates')?.remove(); }
}
function updateIntakeQuestion(index, value, input) { const d=intakeState(), q=d?.questions[index]; if(q && !d.busy) { q.value=value; if(value) { q.unmatched_value=''; input?.closest('.case-intake-field')?.querySelector('.case-intake-unmatched')?.remove(); } } }
function splitCaseNumbers(value) {
  const text=String(value || '').trim();
  if(!text) return [];
  const found=text.match(/[（(]\s*\d{4}\s*[）)][^、，,;；\n]{0,80}?号/g) || [];
  if(found.length>=2) {
    let rest=text;
    for(const part of found) rest=rest.replace(part,'');
    if(!rest.replace(/[\s、，,;；。]/g,'')) return found.map(p=>p.trim());
  }
  const parts=text.split(/[、，,;；\n]+/).map(p=>p.trim()).filter(Boolean);
  return parts.length>=2 && parts.every(p=>p.includes('号')) ? parts : [text];
}
function updateIntakeCaseNumber(index, field, value, input) {
  const d=intakeState(), n=d?.caseNumbers?.[index];
  if(n && !d.busy && ['case_no','court','number_type'].includes(field)) { n[field]=value; if(value && field==='court') n.court_hint=''; if(value && field==='number_type') n.number_type_hint=''; if(value) input?.closest('.case-intake-number')?.querySelector(`[data-intake-hint="${field}"]`)?.remove(); }
}
function setIntakeCaseNumber(index, accepted) { const d=intakeState(), n=d?.caseNumbers?.[index]; if(n && !d.busy){n.accepted=accepted;refreshIntakeChoice(`number-${index}-${accepted ? 'yes' : 'no'}`);} }
function setIntakePartyType(index, type) { const d=intakeState(), p=d?.parties[index]; if(p && !d.busy){p.type=type;p.profile=null;p.candidates=[];refreshIntake();} }
function setIntakeParty(index, group) { const d=intakeState(), p=d?.parties[index]; if(p && !d.busy){p.group=group;refreshIntakeChoice(`party-${index}-${group || 'skip'}`);} }
function setIntakeQuestion(index, accepted) { const d=intakeState(), q=d?.questions[index]; if(q && !d.busy){q.accepted=accepted;refreshIntakeChoice(`question-${index}-${accepted ? 'yes' : 'no'}`);} }
async function lookupIntakeParty(index) {
  const d=intakeState(), p=d?.parties[index]; if(!p || d.busy) return;
  d.busy=true; refreshIntake();
  try { const data=await api('/api/case-manager/clients/ai-lookup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'search',name:p.name})});
    if (state.editing?.intake !== d) return;
    p.candidates=(data.candidates||[]).filter(x=>x.name); if(!p.candidates.length) toast('未找到匹配企业');
  } catch(e){if(state.editing?.intake === d) toast(e.message || '工商查询失败');}
  finally { d.busy=false; if(state.editing?.intake === d) refreshIntake(); }
}
async function selectIntakeCompany(index, candidate) {
  const d=intakeState(), p=d?.parties[index], name=p?.candidates?.[candidate]?.name; if(!name || d.busy) return;
  d.busy=true; refreshIntake();
  try { const profile=await api('/api/case-manager/clients/ai-lookup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'profile',name})});
    if(state.editing?.intake !== d) return;
    p.profile=profile; p.name=profile.name || name; p.candidates=[];
  } catch(e){if(state.editing?.intake === d) toast(e.message || '工商信息获取失败');}
  finally { d.busy=false; if(state.editing?.intake === d) refreshIntake(); }
}
function showIntakeApplying() {
  const drawer = $('drawer');
  const overlay = document.createElement('div');
  overlay.className = 'intake-applying-overlay stella-loader-enter';
  overlay.setAttribute('role', 'status');
  overlay.setAttribute('aria-live', 'polite');
  overlay.tabIndex = -1;
  overlay.innerHTML = '<div class="intake-applying-card"><div class="intake-applying-grid" aria-hidden="true"></div><strong>正在整理案件信息</strong><p>正在保存已确认的信息，请稍候。</p></div>';
  const previousFocus = document.activeElement;
  const siblings = Array.from(drawer.children).map(element => [element, element.inert]);
  siblings.forEach(([element]) => { element.inert = true; });
  drawer.appendChild(overlay);
  overlay.addEventListener('keydown', event => {
    if (event.key === 'Tab') event.preventDefault();
  });
  overlay.focus({preventScroll:true});
  const animation = window.StellaDotGridLoader.mount(overlay.querySelector('.intake-applying-grid'));
  return async () => {
    await window.StellaDotGridLoader.fadeOut(overlay);
    const restoreFocus = document.activeElement === overlay;
    animation.destroy();
    overlay.remove();
    siblings.forEach(([element, inert]) => { element.inert = inert; });
    if (restoreFocus && drawer.classList.contains('show')) {
      const focusTarget = previousFocus?.isConnected && !previousFocus.closest('[inert]') ? previousFocus : $('drawerCloseButton');
      focusTarget?.focus({preventScroll:true});
    }
  };
}
async function applyIntake() {
  const d=intakeState(), item=state.editing?.item; if(!d || !item || d.busy) return;
  if (state.editing.inlineSection) return toast('请先保存或取消正在编辑的内容，再应用识别结果');
  const selected=d.parties.filter(p=>p.group);
  if (selected.some(p=>!String(p.name || '').trim())) return toast('请填写已选择当事人的名称');
  if (d.questions.some(q=>q.accepted && !String(q.value || '').trim())) return toast('已确认的信息不能为空，请修改后确认或选择暂不填入');
  if ((d.caseNumbers || []).some(n=>n.accepted && !String(n.case_no || '').trim())) return toast('已确认的案号不能为空，请修改后确认或选择暂不填入');
  selected.forEach(p=>{p.name=String(p.name || '').trim(); p.role=String(p.role || '').trim();});
  d.busy=true; refreshIntake();
  const hideApplying = showIntakeApplying();
  try {
    const profiles=[]; const parties=[];
    for (const p of selected) {
      const kind=p.group==='client'?'clients':'opponents';
      const matches=await api(`/api/case-manager/${kind}?q=${encodeURIComponent(p.name)}&limit=100`);
      if (state.editing?.intake !== d || state.editing?.item !== item) return;
      let existing=(matches.items||[]).find(x=>x.name===p.name);
      if (existing && p.profile) {
        existing=await api(`/api/case-manager/${kind}/${existing.id}`);
        if (state.editing?.intake !== d || state.editing?.item !== item) return;
        if ((existing.client_type || existing.opponent_type) === '个人') throw new Error(`“${p.name}”已有个人档案，请先核对主体类别`);
        if (p.profile.identity_code && existing.identity_code && p.profile.identity_code !== existing.identity_code) throw new Error(`“${p.name}”与已有档案的证件号码不一致，请先核对档案`);
        const merged={...existing}; let changed=false;
        for (const field of ['identity_code','address','legal_representative','registered_capital','establishment_date','registration_status','business_scope','enterprise_nature','industry','region','data_source','source_checked_at']) {
          if (!String(merged[field]||'').trim() && String(p.profile[field]||'').trim()) { merged[field]=p.profile[field]; changed=true; }
        }
        if (changed) existing=await api(`/api/case-manager/${kind}/${existing.id}`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(merged)});
      }
      if (!existing) {
        const profile={...(p.profile||{}),name:p.name,[p.group==='client'?'client_type':'opponent_type']:p.type==='个人'?'个人':'单位'};
        existing=await api(`/api/case-manager/${kind}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(profile)});
      }
      if (state.editing?.intake !== d || state.editing?.item !== item) return;
      if(p.group==='client') profiles.push(existing);
      parties.push({party_group:p.group,role:p.role || (p.group==='client'?'委托人':'对方当事人'),name:p.name,credit_code:existing.identity_code||''});
    }
    item.client_profiles=[...(item.client_profiles||[]),...profiles.filter(p=>!(item.client_profiles||[]).some(x=>x.name===p.name))];
    for(const party of parties) if(!(item.parties||[]).some(p=>p.party_group===party.party_group&&p.name===party.name)) item.parties.push(party);
    const numbers=[];
    const addNumber=(row)=>{
      const case_no=String(row.case_no || '').trim(), court=String(row.court || '').trim(), number_type=String(row.number_type || '').trim();
      if(!case_no && !court) return;
      const hit=case_no ? numbers.find(x=>x.case_no===case_no) : null;
      if(hit) { if(!hit.court) hit.court=court; if(!hit.number_type) hit.number_type=number_type; return; }
      numbers.push({case_no,court,number_type});
    };
    for(const n of (d.caseNumbers || []).filter(n=>n.accepted)) addNumber(n);
    const legacyParts=[], legacyCourts=[];
    for(const q of d.questions.filter(q=>q.accepted)) {
      if(q.field==='case_no') legacyParts.push(...splitCaseNumbers(q.value));
      else if(q.field==='court') legacyCourts.push(String(q.value || '').trim());
      else item[q.field]=q.value.trim();
    }
    if(legacyParts.length) {
      const court=legacyParts.length===1 ? (legacyCourts[0] || '') : '';
      for(const part of legacyParts) addNumber({case_no:part,court});
    } else if(legacyCourts.length) addNumber({court:legacyCourts[0]});
    item.case_numbers=item.case_numbers || [];
    for(const row of numbers) {
      const existing=row.case_no ? item.case_numbers.find(x=>String(x.case_no || '').trim()===row.case_no) : null;
      if(existing) { if(!String(existing.court || '').trim() && row.court) existing.court=row.court; if(!String(existing.number_type || '').trim() && row.number_type) existing.number_type=row.number_type; continue; }
      item.case_numbers.push({case_no:row.case_no,court:row.court,number_type:row.number_type || ''});
    }
    const appliedNumberCount=numbers.length, numberNote=appliedNumberCount ? `（${appliedNumberCount} 个案号已分行）` : '';
    if (appliedNumberCount && typeof saveCaseNumbersSelection === 'function') saveCaseNumbersSelection(item.id || 'new', []);
    d.result=null; d.parties=[]; d.questions=[]; d.caseNumbers=[]; d.applied=true; state.editing.inlineSection=''; renderOpenCaseDetail();
    if (hasCaseClient(item)) {
      const editor=state.editing;
      await editCaseSection('basic');
      if (state.editing !== editor || editor.inlineSection !== 'basic') return;
      autoFillCaseTitle();
      if (!document.querySelector('[data-case-inline-section="basic"] [name="title"]')?.value.trim()) {
        requestAnimationFrame(() => $('drawerBody')?.querySelector('[data-case-inline-section=basic]')?.scrollIntoView({block:'start', behavior:'smooth'}));
        return;
      }
      await saveCaseSection('basic');
      if (state.editing === editor && editor.isNew) requestAnimationFrame(() => $('drawerBody')?.querySelector('[data-case-inline-section=basic]')?.scrollIntoView({block:'start', behavior:'smooth'}));
    }
    else { requestAnimationFrame(() => $('drawerBody')?.querySelector('[data-case-inline-section=clients]')?.scrollIntoView({block:'start', behavior:'smooth'})); toast(`识别信息已填入${numberNote}；请先添加委托客户，再填写基础信息并保存创建案件`); }
  } catch(e){if(state.editing?.intake === d) toast((e.message || '应用失败') + '；已创建的当事人档案会保留，可重试');}
  finally { await hideApplying(); d.busy=false; if(state.editing?.intake === d) { refreshIntake(); if(d.applied && !state.editing.isNew) $('drawerBody').scrollTop=0; } }
}
async function bindIntakeFolder(caseId, path = state.editing?.intake?.folderPath) {
  if(!path) return;
  await api(`/api/case-manager/cases/${caseId}/folder-binding`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({folder_path:path})});
}
