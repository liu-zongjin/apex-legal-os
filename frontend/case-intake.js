/* Material-first case intake. Suggestions remain a draft until the user applies them. */
function showIntakeRecords(entries) {
  const audit=$('drawerBody')?.querySelector('[data-case-nav="数据日志"]');
  if (!audit) return;
  if (!entries) {
    if (audit.dataset.intakeRecords) audit.outerHTML=auditLogPanel(state.editing.item.audit_logs || []);
    return;
  }
  audit.dataset.intakeRecords='1';
  audit.querySelector('h3').textContent='识别记录';
  audit.querySelector('.audit-panel-head > span').textContent=entries.length+' 条记录';
  const records=audit.querySelector('.audit-list');
  records.setAttribute('aria-label','材料识别进度');
  records.innerHTML=entries.map(text=>`<article class="audit-card"><div class="audit-summary">${esc(text)}</div></article>`).join('');
}
function openTaskIntake() {
  openNewCaseDetail();
  const editor=state.editing;
  const panel=$('caseAutomationPanel');
  panel.parentElement.replaceChildren(panel);
  panel.innerHTML=`<h3>案件文件夹与文书</h3>
    <div class="case-intake-body">
      <div class="case-intake-progress task-monitor" id="caseIntakeProgress">
        <div class="case-intake-progress-copy" role="status">
          <span class="intake-eyebrow">AI 识别中</span>
          <h4>正在读取任务</h4><p></p>
        </div>
        <div class="case-intake-glow" id="caseIntakeGlow"></div>
      </div>
      <div id="caseTaskReview"></div>
    </div>`;
  const card=$('caseIntakeProgress'), pane=$('caseIntakeGlow');
  let glow;
  editor.taskProgress=StellaTaskProgress.watch($('caseTaskReview'),{
    reviewCase:mountTaskReview,
    update(info,task,agent) {
      card.hidden=task.state==='review';
      if (!card.hidden && editor.intake?.task) {
        editor.intake=null;
        $('confirmCaseTask')?.remove();
      }
      card.classList.toggle('task-paused',!info.busy);
      card.querySelector('.intake-eyebrow').textContent=agent+' · '+(info.busy?'AI 识别中':task.state==='review'?'识别完成':'建案任务');
      card.querySelector('h4').textContent=info.title;
      card.querySelector('p').textContent=info.text;
      if (info.busy) {
        const status=info.read<info.total ? info.counts : '等待 '+agent+' 交回草稿…';
        if (!glow) glow=startSummaryGenerationGlow(pane,status,'');
        else glow.setStatus(status);
      } else if (glow) { glow.finish(); glow=null; }
      showIntakeRecords(StellaTaskProgress.entries(info,task));
    },
    async complete(receipt) {
      if (!Number.isSafeInteger(receipt?.id) || receipt.id<1) throw new Error('请在任务中心查看建案回执。');
      await openDetail('cases',receipt.id);
      if (state.editing===editor) throw new Error('案件已保存，正在重新读取详情。');
      if (state.editing?.item?.id===receipt.id) {
        toast('已创建案件，原件未自动归档');
        void refreshAll(false);
      }
    },
    dispose() { glow?.finish(); }
  });
}

// Keep the task's extra structured fields alongside the standard intake cards.
const intakeProfileFields = {document_type:'证件类型',identity_code:'证件号码',address:'地址',legal_representative:'法定代表人',contact_person:'联系人',phone:'联系电话'};
const intakeContactFields = {name:'姓名',organization:'单位',department:'部门职务',phone:'电话',email:'邮箱',notes:'备注'};
const intakeClaimFields = {claim_code:'序号',amount_text:'金额',currency:'币种',calculation_basis:'计算依据',legal_basis:'法律依据',notes:'备注'};
const intakeTaskLabels = {case_type:'案由',current_stage:'当前阶段',memo:'案件备注'};

function mountTaskReview(draft, review, confirm) {
  const d = intakeState();
  d.result = draft;
  d.task = {confirm, extra:'', unassigned:false};
  d.parties = draft.parties.map(({material_role,...p}) => ({
    name:p.name, role:p.role, material_role, type:p.party_type || (p.legal_representative ? '单位' : '其他'),
    group:'', fields:{...p}
  }));
  d.caseNumbers = (draft.case_numbers || []).map(n => ({...n, accepted:false}));
  d.questions = Object.entries(intakeTaskLabels).filter(([field])=>draft[field])
    .map(([field,question])=>({field,question,value:draft[field],accepted:false}));
  for (const [i,c] of (draft.contacts || []).entries()) {
    const link=c.organization ? 'organization' : 'name';
    const party=c.category==='opponent' && d.parties.find(p=>p.name===c[link]);
    d.questions.push({field:'contact',question:'联系人 '+(i+1),fields:{...c},accepted:false,party,link});
  }
  for (const [i,c] of (draft.claims || []).entries()) {
    d.questions.push({field:'claim',question:'请求事项 '+(i+1),fields:{...c},accepted:false});
  }
  prepareIntakeReview(d);
  review.innerHTML='<div id="caseIntakePanel"></div>';
  refreshIntake();
}

function prepareIntakeReview(d) {
  d.preselected=false;
  d.titleOverride=state.editing.item.title || undefined;
  if (!d.questions.some(q=>q.field==='case_type') && (d.parties.length || d.questions.length || d.caseNumbers.length)) {
    d.questions.push({field:'case_type',value:'',accepted:false});
  }
}

function intakeSuggestedTitle(d) {
  const cause = d.questions.find(q=>q.field==='case_type');
  const extra = d.task?.extra.trim();
  const preview = !extra && !d.preselected && !d.parties.some(p=>p.group || p.chosen);
  const rows = d.parties.filter(p=>p.name.trim() && (preview || p.group));
  const groups = new Map();
  // Multiple signatories on one side remain together even if only one is our client.
  const sides = rows.map(p=>p.material_role?.match(/[甲乙丙丁戊己庚辛壬癸]方/)?.[0]);
  const contractual = sides.every(Boolean) && !rows.some(p=>p.role);
  function add(key,name,client) {
    if (!groups.has(key)) groups.set(key,{names:new Set(), clients:new Set()});
    const group=groups.get(key);
    group.names.add(name.trim());
    if (client) group.clients.add(name.trim());
  }
  rows.forEach((p,i)=>{
    const side=contractual ? sides[i] : preview ? (/^(原告|申请人|上诉人|申请执行人)/.test(p.role) ? 'first' : 'other') : p.group;
    add(side,p.name,p.group==='client');
  });
  if (extra) add('client',extra,true);
  const names = [...groups.values()].sort((a,b)=>b.clients.size-a.clients.size).map(({names,clients})=>{
    const ordered=[...new Set([...clients,...names])];
    return ordered.length>2 ? ordered[0]+'等' : ordered.join('、');
  }).join('与');
  const label = cause?.accepted || (preview && !cause?.chosen) ? cause?.value.trim() : state.editing.item.case_type;
  if (!names && !d.parties.length && !cause?.chosen && d.result?.title) return d.result.title;
  const suffix=label || '';
  return (names.slice(0,Math.max(0,200-suffix.length)) + suffix).slice(0,200);
}
function intakeTitle(d) {
  return d.titleOverride ?? intakeSuggestedTitle(d);
}
function syncIntakeTitle() {
  const d=intakeState(), input=$('intakeCaseTitle');
  if (input && d) input.value=intakeTitle(d);
}
function syncIntakeAction(d) {
  const footer=$('drawerFoot');
  if (!footer) return;
  let button=$('confirmCaseTask');
  if (!d?.result || d.recognizing || !d.task && !d.parties.length && !d.questions.length && !d.caseNumbers.length) {
    button?.remove();
    return;
  }
  if (!button) {
    button=document.createElement('button');
    button.id='confirmCaseTask';
    button.className='btn primary';
    button.type='button';
    button.onclick=applyIntake;
    footer.append(button);
  }
  const client=d.parties.some(p=>p.group==='client');
  button.textContent=d.task || client || hasCaseClient(state.editing.item) ? '确认建案' : '填入并继续';
  button.disabled=!!(d.busy || state.editing.inlineSection || (d.task && !(d.task.unassigned || d.task.extra.trim() || client)));
}

function intakeTaskFieldsHtml(row, labels, path) {
  const fields = Object.entries(labels).map(([key,label])=>{
    const value=esc(row[key] || '');
    const input=`data-intake-field="${path}.${key}" oninput="intakeState().${path}.${key}=this.value"`;
    return ['calculation_basis','legal_basis','claim_text','notes'].includes(key)
      ? `<label class="intake-wide">${label}<textarea class="input" rows="3" aria-label="${label}" ${input}>${value}</textarea></label>`
      : `<label>${label}<input class="input" value="${value}" ${input}></label>`;
  });
  return `<div class="case-intake-edit-grid intake-extra-fields">${fields.join('')}</div>`;
}
function intakeTaskPartyHtml(p,i) {
  const count = Object.keys(intakeProfileFields).filter(k=>p.fields[k]).length;
  return `<details class="intake-extra" ${p.expanded?'open':''} ontoggle="if(this.isConnected) intakeState().parties[${i}].expanded=this.open">
    <summary>证件和联系信息${count?' · '+count+' 项':''}</summary>
    ${intakeTaskFieldsHtml(p.fields,intakeProfileFields,`parties[${i}].fields`)}</details>`;
}
function intakeTaskQuestionHtml(q,i) {
  const path=`questions[${i}].fields`;
  if (q.field==='claim') {
    const labels=Object.fromEntries(Object.entries(intakeClaimFields).filter(([key])=>q.fields[key]));
    return intakeTaskFieldsHtml(q.fields,{claim_text:'请求正文',...labels},path);
  }
  const groups={opponent:'当事人（按委托关系归类）',litigation:'诉讼',enforcement:'执行',retrial:'再审',investigation:'调查'};
  const choice = (key,label,items)=>`<div class="case-intake-choice-group" role="group" aria-label="${label}"><span>${label}</span>
    ${Object.entries(items).map(([value,title])=>intakeChoiceHtml(title,(q.fields[key] || '联系人')===value,
      `intakeState().${path}.${key}='${value}';refreshIntakeChoice('${key}-${i}-${value}')`,`${key}-${i}-${value}`)).join('')}</div>`;
  return `<div class="case-intake-card-footer">${choice('category','联系人分类',groups)}
    ${choice('role_type','身份',{'联系人':'联系人','承办人':'承办人'})}</div>
    ${intakeTaskFieldsHtml(q.fields,intakeContactFields,path)}`;
}
function intakeTaskClientsHtml(d) {
  return `<div class="case-intake-card-footer intake-extra-client"><label class="case-intake-value-label">另填委托人
    <input class="input" maxlength="200" value="${esc(d.task.extra)}" placeholder="姓名或单位" oninput="if(!event.isComposing)updateTaskClient(this)" oncompositionend="updateTaskClient(this)"></label>
    ${intakeChoiceHtml('暂不指定委托人',d.task.unassigned,'setTaskUnassigned()','unassigned',true)}</div>`;
}
function setTaskUnassigned() {
  const d=intakeState();
  if (!d?.task || d.busy) return;
  d.task.unassigned=true;
  d.task.extra='';
  $('caseIntakePanel').querySelector('.intake-extra-client input').value='';
  for(const p of d.parties) if(p.group==='client') p.group='other';
  preselectIntake(d);
  refreshIntakeChoice('unassigned');
}
function updateTaskClient(input) {
  const d=intakeState();
  if(!d?.task || !input.isConnected) return;
  d.task.extra=input.value;
  if(input.value.trim() && (!d.preselected || d.task.unassigned)) {
    d.task.unassigned=false;
    preselectIntake(d);
    refreshIntakeChoice();
    return;
  }
  syncIntakeTitle();
  syncIntakeAction(d);
}
function preselectIntake(d) {
  if (d.preselected) return;
  d.preselected=true;
  for (const p of d.parties) if (!p.chosen && !p.group && p.name.trim()) p.group='other';
  for (const n of d.caseNumbers || []) {
    if (!n.chosen) n.accepted=!!(n.case_no?.trim() || (d.task && n.court?.trim()));
  }
  for (const q of d.questions) {
    if (q.chosen || (!d.task && state.editing.item[q.field])) continue;
    q.accepted=(!q.party || !!q.party.group) && !!(q.fields || q.value?.trim());
  }
}

function reviewedCaseSelection(d) {
  const reviewed = {title:intakeTitle(d).trim(),parties:[],case_numbers:[],contacts:[],claims:[]};
  const clients=[];
  for (const p of d.parties) {
    if (!p.group) continue;
    if (p.group==='client') clients.push(reviewed.parties.length);
    const party={...p.fields,name:p.name.trim(),role:(p.role||'').trim(),party_type:p.type};
    // The save service also derives contacts from party fields. Do not recreate an
    // explicitly skipped duplicate from the same original name and phone number.
    for (const q of d.questions) {
      if (q.party!==p || q.accepted) continue;
      if (party.phone && party.phone===q.fields.phone) delete party.phone;
      if (party.contact_person && party.contact_person===q.fields.name) delete party.contact_person;
    }
    reviewed.parties.push(party);
  }
  for (const n of d.caseNumbers.filter(row=>row.accepted)) {
    const {case_no,court,number_type,handler_contact}=n;
    reviewed.case_numbers.push({case_no,court,number_type,handler_contact});
  }
  for (const q of d.questions.filter(row=>row.accepted)) {
    if (q.field==='contact') reviewed.contacts.push({...q.fields});
    else if (q.field==='claim') reviewed.claims.push({...q.fields});
    else reviewed[q.field]=q.value.trim();
  }
  return {clients,unassigned:d.task.unassigned,extra:d.task.extra.trim(),reviewed_draft:reviewed};
}

async function applyTaskIntake(d) {
  const fields=reviewedCaseSelection(d);
  if (!fields.reviewed_draft.title) return toast('请填写案件名称');
  if (!fields.clients.length && !fields.extra && !fields.unassigned) return toast('请先选择我方委托人，或明确选择暂不指定');
  if (fields.reviewed_draft.claims.some(c=>!c.claim_text?.trim())) return toast('请填写已选择的请求正文');
  d.busy=true;
  syncIntakeAction(d);
  const hide=showIntakeApplying();
  try { await d.task.confirm(fields); }
  finally {
    await hide();
    d.busy=false;
    if (state.editing?.intake===d && d.task) syncIntakeAction(d);
  }
}


function intakeState() {
  if (!state.editing?.isNew) return null;
  return state.editing.intake || (state.editing.intake = { files: [], selected: [], parties: [], caseNumbers: [], questions: [] });
}
function intakeSourceHtml(source, label='原识别依据') {
  return `<div class="case-intake-source"><span>${label}</span><p>${esc(source || '未提供')}</p></div>`;
}
function intakeChoiceHtml(label, selected, action, key, skipped = false) {
  return `<button class="btn case-intake-choice${skipped?' is-skip':''}" type="button" aria-pressed="${selected}" data-intake-choice="${key}" onclick="${action}"><span class="case-intake-choice-mark" aria-hidden="true">✓</span>${label}</button>`;
}
function intakeQuestionEditorHtml(q, i) {
  if (q.fields) return intakeTaskQuestionHtml(q,i);
  let control;
  if (q.field === 'current_stage') {
    control = `<div class="case-intake-value-label"><span>诉讼阶段（选择或创建）</span>${ApexCaseStagePicker.markup(q.value, `data-intake-stage-question="${i}" aria-label="诉讼阶段"`)}</div>`;
  } else if (['court_contact','party_contact','memo'].includes(q.field)) {
    control = `<label class="case-intake-value-label">识别内容（可修改）<textarea class="input case-intake-value" maxlength="${q.field==='memo' && intakeState()?.task ? 10000 : 2000}" oninput="updateIntakeQuestion(${i},this.value,this)">${esc(q.value)}</textarea></label>`;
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
      party.material_role = [...new Set(matches.map(row=>row.material_role).filter(Boolean))].join('、');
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

function intakeQuestionCard(q,i) {
  const cause=q.field==='case_type';
  const basis=cause && intakeState().result.case_type_basis;
  return `<article class="case-intake-question case-intake-field${cause?' intake-cause':''}">
    ${cause?'':`<div class="case-intake-card-head"><strong>${esc(q.question)}</strong></div>`}
    ${intakeQuestionEditorHtml(q,i)}
    ${q.source ? intakeSourceHtml(q.source) : basis ? intakeSourceHtml(basis,'案由依据 · 请核对') : ''}
    <div class="case-intake-card-footer">
      <div class="case-intake-choice-group" role="group" aria-label="${cause?'案由':'案件信息 '+(i+1)}的填入选择">
        ${intakeChoiceHtml('确认填入',!!q.accepted,`setIntakeQuestion(${i},true)`,`question-${i}-yes`)}
        ${intakeChoiceHtml('暂不填入',!q.accepted,`setIntakeQuestion(${i},false)`,`question-${i}-no`,true)}
      </div>
      ${cause?'<span class="intake-cause-note">建议案由，可修改</span>':''}
    </div></article>`;
}

function intakePartyCard(p,i,task) {
  const types=task ? ['单位','个人','境外主体','其他'] : ['单位','个人'];
  const type=types.includes(p.type)?p.type:'单位';
  return `<article class="case-intake-question case-intake-party">
    <div class="case-intake-card-head">
      <strong><span class="intake-card-index">${String(i+1).padStart(2,'0')}</span>当事人${p.material_role?`<span class="intake-material-role">材料称谓 · ${esc(p.material_role)}</span>`:''}</strong>
      <div class="case-intake-choice-group intake-types" role="group" aria-label="当事人 ${i+1} 的类型">
        ${types.map((kind,j)=>intakeChoiceHtml(kind,type===kind,`setIntakePartyType(${i},'${kind}',${j})`,`type-${i}-${j}`)).join('')}
      </div>
    </div>
    <div class="case-intake-edit-grid">
      <label>当事人名称<input class="input" value="${esc(p.name)}" maxlength="${task?200:500}" oninput="updateIntakeParty(${i},'name',this.value,this)"></label>
      <label>诉讼地位<input class="input" value="${esc(p.role || '')}" maxlength="${task?100:200}" placeholder="未明确可留空" oninput="updateIntakeParty(${i},'role',this.value,this)"></label>
    </div>
    ${task ? intakeTaskPartyHtml(p,i) : intakePartyEvidence(p,i)}
    <div class="case-intake-card-footer">
      <div class="case-intake-choice-group" role="group" aria-label="当事人 ${i+1} 的身份">
        ${[['client','委托人'],['other','对方'],['','暂不录入']].map(([v,label])=>intakeChoiceHtml(label,p.group===v,`setIntakeParty(${i},'${v}')`,`party-${i}-${v || 'skip'}`,!v)).join('')}
      </div>
      ${!task && type==='单位'?`<button class="btn" type="button" onclick="lookupIntakeParty(${i})">工商查询</button>`:''}
    </div>
    ${p.candidates?.length ? `<div class="case-intake-candidates">${p.candidates.map((c,j) => `<button class="btn" type="button" onclick="selectIntakeCompany(${i},${j})">${esc(c.name)}</button>`).join('')}</div>` : ''}
    ${p.profile ? `<small class="case-intake-profile">已查询：${esc(p.profile.name || p.name)} · ${esc(p.profile.identity_code || '未返回统一社会信用代码')} · ${esc(p.profile.data_source || '工商信息')}。请核对后应用。</small>` : ''}
  </article>`;
}

function intakeResultsHtml(intake) {
  const parties = intake.parties || [], numbers = intake.caseNumbers || [], questions = intake.questions || [];
  const task=intake.task;
  const causeIndex=questions.findIndex(q=>q.field==='case_type');
  const groups=new Map();
  for (const [i,q] of questions.entries()) {
    if (q.field==='case_type') continue;
    const name=({claim:'请求事项',contact:'联系人',party_contact:'联系人',court_contact:'联系人'})[q.field] || '其他信息';
    if (!groups.has(name)) groups.set(name,[]);
    groups.get(name).push(intakeQuestionCard(q,i));
  }
  if (!task && !parties.length && !numbers.length && !questions.length) return '<p class="case-intake-empty">没有识别到可确认的信息，请在下方手动填写。</p>';
  return `<div class="case-intake-results" aria-labelledby="caseIntakeResultsTitle">
    <div class="intake-overview" id="intakeOverview" data-intake-section="案名与案由">
      <div class="intake-title-row">
        <label for="intakeCaseTitle">案件名称</label>
        <button class="btn" type="button" onclick="intakeState().titleOverride=undefined;syncIntakeTitle()">自动生成</button>
        <input id="intakeCaseTitle" class="input" maxlength="200" placeholder="根据当事人和案由生成" value="${esc(intakeTitle(intake))}" oninput="intakeState().titleOverride=this.value">
      </div>
      ${causeIndex<0?'':intakeQuestionCard(questions[causeIndex],causeIndex)}
    </div>
    ${parties.length ? `<section class="case-intake-result-section" id="intakeParties" data-intake-section="当事人">
      <div class="case-intake-section-head"><div><h5>当事人 <span>${parties.length}</span></h5><p>选择委托人后，其余当事人预选为“对方”，其他信息自动勾选，可逐项调整。</p></div><span>已选 <span data-intake-count></span> 位</span></div>
      <div class="case-intake-card-list">${parties.map((p,i)=>intakePartyCard(p,i,task)).join('')}</div>
      ${task ? intakeTaskClientsHtml(intake) : ''}
    </section>` : task ? intakeTaskClientsHtml(intake) : ''}
    ${numbers.length ? `<section class="case-intake-result-section case-intake-numbers" id="intakeNumbers" data-intake-section="案号"><div class="case-intake-section-head"><div><h5>案号 <span>${numbers.length}</span></h5><p>选中的案号将分别填入独立行。</p></div><span>已选 <span data-intake-count></span> 项</span></div><div class="case-intake-card-list">${numbers.map((n, i) => `<article class="case-intake-question case-intake-number" data-intake-number="${i}"><div class="case-intake-card-head"><strong><span class="intake-card-index">${String(i + 1).padStart(2, '0')}</span>案号</strong></div><div class="case-intake-edit-grid case-intake-number-grid"><label>案号<input class="input" value="${esc(n.case_no || '')}" maxlength="200" oninput="updateIntakeCaseNumber(${i},'case_no',this.value)"></label><label>受理机构<input class="input" data-apex-tribunal value="${esc(n.court || '')}" maxlength="200" oninput="updateIntakeCaseNumber(${i},'court',this.value,this)"></label><div class="case-intake-value-label"><span>性质</span>${ApexCaseStagePicker.markup(n.number_type, `data-intake-stage-number="${i}" aria-label="案号 ${i + 1} 的性质"`)}</div></div>${n.court_hint ? `<p class="case-intake-unmatched" data-intake-hint="court">原识别机构“${esc(n.court_hint)}”未能确认全称，请核对后填写。</p>` : ''}${n.number_type_hint ? `<p class="case-intake-unmatched" data-intake-hint="number_type">原识别性质“${esc(n.number_type_hint)}”未能匹配阶段，请选择。</p>` : ''}${task ? (n.handler_contact ? `<label class="case-intake-value-label">承办人<input class="input" value="${esc(n.handler_contact)}" maxlength="500" oninput="intakeState().caseNumbers[${i}].handler_contact=this.value"></label>` : '') : intakeSourceHtml(n.source)}<div class="case-intake-card-footer"><div class="case-intake-choice-group" role="group" aria-label="案号 ${i + 1} 的填入选择">${intakeChoiceHtml('确认填入', !!n.accepted, `setIntakeCaseNumber(${i},true)`, `number-${i}-yes`)}${intakeChoiceHtml('暂不填入', !n.accepted, `setIntakeCaseNumber(${i},false)`, `number-${i}-no`, true)}</div></div></article>`).join('')}</div></section>` : ''}
    ${[...groups].map(([name,cards],i)=>`<section class="case-intake-result-section" id="intakeFields${i}" data-intake-section="${name}">
      <div class="case-intake-section-head"><h5>${name} <span>${cards.length}</span></h5><span>已选 <span data-intake-count></span> 项</span></div>
      <div class="case-intake-card-list">${cards.join('')}</div>
    </section>`).join('')}
    <div class="case-intake-result-footer"><span>${task?'仅保存选中的信息，材料原件需另行归档。':'仅填入选中的信息。案件保存后将绑定所选文件夹。'}</span></div>
  </div>`;
}
function caseIntakeHtml() {
  const intake = intakeState();
  if (!intake) return '';
  if (intake.task) return `<div class="case-intake" id="caseIntakePanel"><fieldset class="case-intake-body">${intakeResultsHtml(intake)}</fieldset></div>`;
  if (!intake.folderPath) return `<div id="caseIntakePanel" class="case-intake-entry intake-welcome">
    <span class="intake-material-icon" aria-hidden="true">
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
        <path d="M12 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-6M8 9h3m-3 4h7m-7 4h5"/>
        <path d="M18 2q.6 4.4 4.5 4.5Q18.6 7 18 11q-.6-4-4.5-4.5Q17.4 6 18 2Z" fill="currentColor" stroke-width="1"/>
      </svg>
    </span>
    <div>
      <h3>AI 识别建案</h3>
      <p>无需先添加客户。选择起诉状、答辩状或合同，识别后核对委托人和案件信息。</p>
    </div>
    <button id="caseIntakeChoose" class="btn primary" ${intake.busy ? 'disabled' : ''} type="button" onclick="selectIntakeFolder(true)">选择案件材料</button>
  </div>`;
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
  syncIntakeAction(state.editing?.intake);
  mountIntakeNav();
  if (state.editing?.intake?.task) return;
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
  if (d && state.editing.isNew) {
    const files=d.result?.files || d.selected;
    const entries=d.result ? ['请核对建案草稿', ...files.slice(0,10).map(name=>'已识别 · '+name), '已选择 '+files.length+' 份材料'] : null;
    showIntakeRecords(entries);
  }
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
function syncIntakeCounts(panel) {
  const selected='[aria-pressed="true"]:not(.is-skip):is([data-intake-choice^="party-"],[data-intake-choice^="question-"],[data-intake-choice^="number-"])';
  const total=document.querySelector('.case-intake-result-count strong');
  const value=String(panel.querySelectorAll(selected).length);
  if (total && total.textContent!==value) total.textContent=value;
  for (const count of panel.querySelectorAll('[data-intake-count]')) {
    count.textContent=count.closest('[data-intake-section]').querySelectorAll(selected).length;
  }
}

// Leave the focused control, open details, picker inputs and scroll anchor in place.
function refreshIntakeChoice(key) {
  const d=intakeState(), panel=$('caseIntakePanel');
  const selected=new Set();
  d.parties.forEach((p,i)=>selected.add(`party-${i}-${p.group || 'skip'}`));
  d.caseNumbers?.forEach((n,i)=>selected.add(`number-${i}-${n.accepted?'yes':'no'}`));
  d.questions.forEach((q,i)=>{
    selected.add(`question-${i}-${q.accepted?'yes':'no'}`);
    if (q.field==='contact') {
      selected.add(`category-${i}-${q.fields.category}`);
      selected.add(`role_type-${i}-${q.fields.role_type || '联系人'}`);
    }
  });
  if (d.task?.unassigned) selected.add('unassigned');
  for (const button of panel.querySelectorAll('[data-intake-choice]:not([data-intake-choice^="type-"])')) {
    const pressed=String(selected.has(button.dataset.intakeChoice));
    if (button.getAttribute('aria-pressed')!==pressed) button.setAttribute('aria-pressed',pressed);
  }
  syncIntakeCounts(panel);
  syncIntakeTitle();
  syncIntakeAction(d);
  if (key) panel.querySelector(`[data-intake-choice="${key}"]`)?.focus({preventScroll:true});
}

function mountIntakeNav() {
  const nav=$('caseIntakeNav'), body=$('drawerBody');
  if (!nav) return;
  const panel=$('caseIntakePanel')?.querySelector('.case-intake-results');
  nav.replaceChildren();
  if (!panel) return;
  syncIntakeCounts(panel);
  for (const section of [$('caseAutomationPanel'), ...panel.querySelectorAll('[data-intake-section]')]) {
    const button=document.createElement('button');
    button.type='button';
    button.textContent=section.dataset.intakeSection || '案件材料';
    button.setAttribute('aria-controls',section.id);
    button.onclick=()=>{
      const stop=caseSectionStops(nav).find(s=>s.button===button);
      body.scrollTo({top:stop.top,behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
    };
    nav.append(button);
  }
  body.addEventListener('scroll',scheduleIntakeNav,{passive:true});
  new ResizeObserver(scheduleIntakeNav).observe(panel);
  scheduleIntakeNav();
}

let intakeNavFrame=0;
function scheduleIntakeNav() {
  if (intakeNavFrame || !$('intakeOverview')) return;
  intakeNavFrame=requestAnimationFrame(()=>{
    intakeNavFrame=0;
    if (!$('intakeOverview')) return;
    const nav=$('caseIntakeNav'), top=Math.round($('drawerBody').scrollTop);
    const stops=caseSectionStops(nav);
    if (!stops.length) return;
    const active=activeCaseSection(stops,top).button;
    const previous=nav.querySelector('[aria-current]');
    if (previous===active) return;
    previous?.removeAttribute('aria-current');
    active.setAttribute('aria-current','location');
  });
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
    else { d.ocr=[]; d.pickerOpen=false; d.result=result; d.parties=intakePartySuggestions(result.parties || []); d.caseNumbers=(result.case_numbers||[]).map(n=>({...n,accepted:false})); d.questions=(result.questions||[]).map(q=>({...q,accepted:false})); prepareIntakeReview(d); }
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
  if (d.task && field==='name') {
    for (const [i,q] of d.questions.entries()) {
      if(q.party!==p || q.fields[q.link]!==p.name) continue;
      q.fields[q.link]=value;
      const linked=$('caseIntakePanel').querySelector(`[data-intake-field="questions[${i}].fields.${q.link}"]`);
      if (linked) linked.value=value;
    }
  }
  p[field]=value;
  syncIntakeTitle();
  if(field==='name') { p.profile=null; p.candidates=[]; const row=input?.closest('.case-intake-question'); row?.querySelector('.case-intake-profile')?.remove(); row?.querySelector('.case-intake-candidates')?.remove(); }
}
function updateIntakeQuestion(index, value, input) { const d=intakeState(), q=d?.questions[index]; if(q && !d.busy) { q.value=value; if(q.field==='case_type') syncIntakeTitle(); if(value) { q.unmatched_value=''; input?.closest('.case-intake-field')?.querySelector('.case-intake-unmatched')?.remove(); } } }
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
function setIntakeCaseNumber(index, accepted) { const d=intakeState(), n=d?.caseNumbers?.[index]; if(n && !d.busy){n.chosen=true;n.accepted=accepted;refreshIntakeChoice(`number-${index}-${accepted ? 'yes' : 'no'}`);} }
function setIntakePartyType(index,type,choice) {
  const d=intakeState(), p=d?.parties[index];
  if(!p || d.busy || p.type===type) return;
  p.type=type; p.profile=null; p.candidates=[];
  const card=$('caseIntakePanel').querySelector(`[data-intake-choice="type-${index}-${choice}"]`).closest('.case-intake-party');
  card.outerHTML=intakePartyCard(p,index,d.task);
  $('caseIntakePanel').querySelector(`[data-intake-choice="type-${index}-${choice}"]`).focus({preventScroll:true});
}
function setIntakeParty(index, group) {
  const d=intakeState(), p=d?.parties[index];
  if (!p || d.busy) return;
  p.group=group;
  p.chosen=true;
  if (d.task) {
    for(const q of d.questions) {
      if (q.party===p && !q.chosen && q.fields[q.link]===p.name) q.accepted=!!group;
    }
    if (group==='client') d.task.unassigned=false;
  }
  if (group==='client') preselectIntake(d);
  refreshIntakeChoice(`party-${index}-${group || 'skip'}`);
}
function setIntakeQuestion(index, accepted) { const d=intakeState(), q=d?.questions[index]; if(q && !d.busy){q.chosen=true;q.accepted=accepted;refreshIntakeChoice(`question-${index}-${accepted ? 'yes' : 'no'}`);} }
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
  if (d.questions.some(q=>q.accepted && !q.fields && !String(q.value || '').trim())) return toast('已确认的信息不能为空，请修改后确认或选择暂不填入');
  if ((d.caseNumbers || []).some(n=>n.accepted && !String(n.case_no || '').trim() && !(d.task && n.court?.trim()))) return toast('已确认的案号不能为空，请修改后确认或选择暂不填入');
  if(d.task) return applyTaskIntake(d);
  const title=intakeTitle(d).trim();
  if (d.titleOverride!==undefined && !title) return toast('请填写案件名称或点击自动生成');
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
      parties.push({party_group:p.group,role:p.role,name:p.name,credit_code:existing.identity_code||''});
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
    if (title && (d.titleOverride!==undefined || selected.length)) item.title=title;
    d.result=null; d.parties=[]; d.questions=[]; d.caseNumbers=[]; d.applied=true; state.editing.inlineSection=''; renderOpenCaseDetail();
    if (hasCaseClient(item)) {
      const editor=state.editing;
      await editCaseSection('basic');
      if (state.editing !== editor || editor.inlineSection !== 'basic') return;
      if (!item.title) autoFillCaseTitle();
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
