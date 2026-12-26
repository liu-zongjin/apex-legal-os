function seriesPublicInfoHtml(data) {
  if(state.seriesPublicEditMode)return `<div class="series-tab-panel public series-public-edit">
    <div class="series-public-edit-intro"><strong>编辑公共信息</strong><span>以下修改适用于整个系列。</span>
      <button type="button" class="btn" onclick="cancelSeriesPublicEdit()">取消</button>
      <button type="button" class="btn primary" onclick="saveSeriesTemplate()">保存公共信息</button>
    </div>
    ${seriesParentFormHtml(data)}
  </div>`;
  const stats=data.stats||{}, profile=data.profile||{}, contactData=seriesPublicContactData(data);
  const offline=isOfflineReadonly();
  const parties=data.parties||[];
  const relatedParties=parties.length?[]:(data.child_party_rollup||seriesAssociatedParties(data));
  const partyHtml=parties.map(item=>`<div class="series-public-party"><strong>${esc(item.name||'未填写名称')} <span class="tag">${esc(item.role||item.client_type||(item.party_group==='client'?'委托人':'其他当事人'))}</span></strong>${item.party_group==='client'?`<span class="series-public-party-meta">联系人：${esc(item.client_contact_person||'未录入')} · 电话：${esc(item.client_phone||'未录入')}${item.client_legal_representative?` · 法定代表人：${esc(item.client_legal_representative)}`:''}</span>`:''}<span class="series-public-party-meta">${esc([item.credit_code||item.client_identity_code,item.client_registration_status,item.client_registered_capital,item.client_address].filter(Boolean).join(' · '))}</span></div>`).join('')||'<span class="contact-empty">暂无共同当事人</span>';
  const claims=(data.common_claims||[]).map(item=>`<li><strong>${esc(item.claim_text||item.claim_code||'请求项')}</strong>${item.amount_text?` · ${esc(item.currency||'CNY')} ${esc(item.amount_text)}`:''}${item.legal_basis?`<br><span class="series-paste-help">${esc(item.legal_basis)}</span>`:''}</li>`).join('')||'<li>暂无共同请求</li>';
  const inline=state.seriesPublicInlineEditKey;
  const fieldAttrs=key=>`data-series-public-field-key="${esc(key)}"`;
  const textSection=(field,label,value,content='')=>{if(seriesPublicFieldHidden(field))return '';label=seriesPublicFieldLabel(field,label);return inline===field?`<section class="series-public-section series-public-inline-edit" ${fieldAttrs(field)}><h3>${esc(label)}</h3><textarea aria-label="${esc(label)}" class="input series-public-inline-value" id="seriesPublicInlineValue" oninput="resizeSeriesPublicInlineEditor(this)">${esc(value)}</textarea><p><button class="btn" type="button" onclick="cancelSeriesPublicInlineEdit()">取消</button><button class="btn primary" type="button" onclick="saveSeriesPublicField('${esc(field)}')">保存</button></p></section>`:`<section class="series-public-section" ${fieldAttrs(field)}><h3>${esc(label)} <button class="btn" type="button" onclick="openSeriesPublicFieldEditor('${esc(field)}')">编辑</button></h3>${content||`<p>${formatMulti(String(value||'暂无记录'))}</p>`}</section>`;};
  const customEditor=(key='',label='',value='')=>`<section class="series-public-section series-public-inline-edit" ${key?fieldAttrs(key):''}>
    <h3>${key?'编辑':'新增'}自定义字段</h3>
    <label class="series-custom-label" for="seriesCustomFieldLabel">字段名称</label>
    <input class="input" id="seriesCustomFieldLabel" value="${esc(label)}" placeholder="例如：共同争议焦点">
    <label class="series-custom-label" for="seriesCustomFieldValue">字段内容</label>
    <textarea class="input series-public-inline-value" id="seriesCustomFieldValue" oninput="resizeSeriesPublicInlineEditor(this)" placeholder="填写字段内容">${esc(value)}</textarea>
    <p><button class="btn" type="button" onclick="cancelSeriesPublicInlineEdit()">取消</button><button class="btn primary" type="button" onclick="saveSeriesPublicField(this.closest('section').dataset.seriesPublicFieldKey || 'custom:')">保存</button></p>
  </section>`;
  const customFields=(profile.custom_fields||[]).map(field=>{
    const fieldKey=`custom:${field.key}`;
    if(seriesPublicFieldHidden(fieldKey))return '';
    const label=seriesPublicFieldLabel(fieldKey,field.label);
    if(inline===fieldKey)return customEditor(fieldKey,label,field.value);
    return `<section class="series-public-section" ${fieldAttrs(fieldKey)}><h3>${esc(label)} <button class="btn" type="button" onclick="openSeriesPublicFieldEditor(this.closest('section').dataset.seriesPublicFieldKey)">编辑</button></h3><p>${formatMulti(String(field.value||'暂无记录'))}</p></section>`;
  }).join('');
  const newCustomField=offline?'':inline==='custom:'?customEditor():`<section class="series-public-section series-public-add"><button class="btn" type="button" onclick="openSeriesCustomFieldEditor()">${seriesIcon('add')}新增自定义字段</button></section>`;
  return `<div class="series-tab-panel public">
    <div class="series-stats">
      ${seriesStat('子案总数',stats.total||0)}${seriesStat('在办',stats.active||0)}${seriesStat('已结案',stats.archived||0)}
      ${seriesStat('过去日期记录',offline?'—':stats.overdue||0,'',offline?'离线时不可用':'含历史日程')}
      ${seriesStat('未来 7 日记录',offline?'—':stats.next_7_days||0,'',offline?'离线时不可用':'')}
      ${seriesOverviewAmountHtml(stats)}
    </div>
    <aside class="series-public-rail">
      <div class="series-public-index-title">公共信息${offline?'':`<button type="button" onclick="openSeriesPublicFieldOrderPanel()">排列字段</button>`}</div>
      <nav class="series-public-index" aria-label="公共信息目录"></nav>
      ${offline?'':`<button type="button" class="series-public-edit-all" onclick="editSeriesTemplate()">${seriesIcon('edit')}编辑公共信息</button>`}
    </aside>
    <div class="series-public-grid">
      ${seriesPublicFieldHidden('parties')?'':inline==='parties'?`<section class="series-public-section series-public-inline-edit full" ${fieldAttrs('parties')}><h3>${esc(seriesPublicFieldLabel('parties','共同当事人'))}</h3>${seriesPartyEditorHtml(parties,'seriesPublicParties',false)}<p><button class="btn" type="button" onclick="cancelSeriesPublicInlineEdit()">取消</button><button class="btn primary" type="button" onclick="saveSeriesPublicField('parties')">保存</button></p></section>`:`<section class="series-public-section full" ${fieldAttrs('parties')}><h3>${esc(seriesPublicFieldLabel('parties','共同当事人'))} <button class="btn" type="button" onclick="openSeriesPublicFieldEditor('parties')">编辑</button></h3><div class="series-public-parties">${partyHtml}</div>${relatedParties.length?`<p class="series-paste-help">子案涉及：${esc(relatedParties.map(item=>item.name).filter(Boolean).join('、'))}</p>`:''}</section>`}
      ${textSection('title','系列案件名称',data.title||'')}
      ${inline==='case_type'?`<section class="series-public-section series-public-inline-edit" ${fieldAttrs('case_type')}><h3>${esc(seriesPublicFieldLabel('case_type','案件类型（案由）'))}</h3>${seriesLookupInput('seriesPublicCaseType',data.case_type||'','case_types','搜索或选择案件类型')}<p><button class="btn" type="button" onclick="cancelSeriesPublicInlineEdit()">取消</button><button class="btn primary" type="button" onclick="saveSeriesPublicField('case_type')">保存</button></p></section>`:textSection('case_type','案件类型（案由）',data.case_type||'')}
      ${seriesPublicFieldHidden('current_stage')?'':inline==='current_stage'?`<section class="series-public-section series-public-inline-edit" ${fieldAttrs('current_stage')}><h3>${esc(seriesPublicFieldLabel('current_stage','当前阶段（系列层）'))}</h3>${seriesLookupInput('seriesPublicInlineValue',data.current_stage||'','stages','选择当前阶段')}<p><button class="btn" type="button" onclick="cancelSeriesPublicInlineEdit()">取消</button><button class="btn primary" type="button" onclick="saveSeriesPublicField('current_stage')">保存</button></p></section>`:textSection('current_stage','当前阶段（系列层）',data.current_stage||'')}
      ${textSection('common_facts','共同基本案情',profile.common_facts||'')}
      ${textSection('common_contract_terms','共同合同条款',profile.common_contract_terms||'')}
      ${inline==='common_claims'?`<section class="series-public-section series-public-inline-edit full" ${fieldAttrs('common_claims')}>
        <h3>${esc(seriesPublicFieldLabel('common_claims','共同诉讼／仲裁请求'))}</h3>${seriesPublicClaimEditorHtml(data.common_claims||[])}
        <p><button class="btn" type="button" onclick="cancelSeriesPublicInlineEdit()">取消</button><button class="btn primary" type="button" onclick="saveSeriesPublicField('common_claims')">保存</button></p></section>`
        :textSection('common_claims','共同诉讼／仲裁请求','',`<ol class="series-public-list">${claims}</ol>`)}
      ${seriesPublicFieldHidden('stage_distribution')?'':`<section class="series-public-section" ${fieldAttrs('stage_distribution')}><h3>${esc(seriesPublicFieldLabel('stage_distribution','子案阶段分布'))}</h3><p>${esc(seriesStageText(stats.stage_distribution))}</p></section>`}
      ${customFields}
      ${seriesPublicFieldHidden('series_memo')?'':inline==='series_memo'?`<section class="series-public-section series-public-inline-edit full series-public-contact" ${fieldAttrs('series_memo')}><h3>${esc(seriesPublicFieldLabel('series_memo','共同联系与备忘'))}</h3><div class="series-paste-help series-public-contact-help">可按类别添加多组联系人和案件备忘。</div><div class="series-form-grid series-public-inline-contact-form"><div class="full">${contactEditorHtml(contactData,{includeDisplayColumns:false,publicEditor:true})}</div></div><p><button class="btn" type="button" onclick="cancelSeriesPublicInlineEdit()">取消</button><button class="btn primary" type="button" onclick="saveSeriesPublicField('series_memo')">保存</button></p></section>`:`<section class="series-public-section full series-public-contact" ${fieldAttrs('series_memo')}><h3>${esc(seriesPublicFieldLabel('series_memo','共同联系与备忘'))} <button class="btn" type="button" onclick="openSeriesPublicFieldEditor('series_memo')">编辑联系与备忘</button></h3>${caseContactHub(contactData, false, { includeMemo: true })}</section>`}
      ${newCustomField}
    </div>
  </div>`;
}
function resizeSeriesPublicInlineEditor(input) {
  const scrollTop=input.scrollTop;
  input.style.height='auto';
  input.style.height=`${input.scrollHeight+input.offsetHeight-input.clientHeight}px`;
  input.scrollTop=scrollTop;
}
function seriesPublicFieldSettings(){return state.seriesWorkspace?.profile?.public_field_settings||[];}
function seriesPublicFieldSetting(key){return seriesPublicFieldSettings().find(item=>item.key===key)||{};}
function seriesPublicFieldLabel(key,fallback){return seriesPublicFieldSetting(key).label||fallback;}
function seriesPublicFieldHidden(key){return seriesPublicFieldSetting(key).hidden===true;}
function seriesPublicValue(data,field) {
  const profile=data.profile||{};
  const text=value=>String(value??'').trim();
  if (field==='parties') return (data.parties||[]).map(row=>({
    id:Number(row.id), party_group:row.party_group==='client'?'client':'other',
    role:text(row.role), name:text(row.name), credit_code:text(row.credit_code),
  }));
  if (field==='common_claims') return (data.common_claims||[]).map(row=>({
    id:Number(row.id),
    ...Object.fromEntries(Object.keys(SERIES_PUBLIC_CLAIM_FIELDS).map(key=>[key,text(row[key])])),
  }));
  if (field.startsWith('custom:')) {
    const row=(profile.custom_fields||[]).find(item=>item.key===field.slice(7));
    return row?{...row}:null;
  }
  if (field==='public_field_settings') return (profile[field]||[]).map(item=>({...item}));
  if (field==='public_field_order') return [...(profile[field]||[])];
  if (field==='series_memo') return seriesPublicContactData(data).memo;
  if (field==='common_facts'||field==='common_contract_terms') return text(profile[field]);
  return text(data[field]);
}
function seriesPublicChanges(workspace,next,initial,expectedValues) {
  return Object.fromEntries(Object.entries(next).flatMap(([field,value])=>{
    const expected=expectedValues?expectedValues[field]:seriesPublicValue(workspace,field);
    return JSON.stringify(value)===JSON.stringify(initial?initial[field]:expected)
      ? [] : [[field,{expected,value}]];
  }));
}
function prepareSeriesPublicFieldOrder() {
  const body = $('seriesWorkspaceBody');
  const grid = body.querySelector('.series-public-grid');
  if (!grid) return;
  const nav = body.querySelector('.series-public-index');
  const order = state.seriesWorkspace.profile?.public_field_order || [];
  const rank = new Map(order.map((key,index)=>[key,index]));
  const fields = [...grid.querySelectorAll(':scope > [data-series-public-field-key]')];
  const position = field => rank.get(field.dataset.seriesPublicFieldKey) ?? order.length;
  fields.sort((a,b)=>position(a)-position(b));
  grid.prepend(...fields);
  nav.replaceChildren();
  const offline = isOfflineReadonly();
  fields.forEach((field, i) => {
    field.id = `seriesPublicSection${i}`;
    const heading = field.querySelector('h3');
    const edit = heading.querySelector('button');
    const label = field.querySelector('#seriesCustomFieldLabel')?.value || heading.firstChild?.textContent.trim() || '未命名字段';
    if (offline) edit?.remove();
    else if (edit) {
      edit.innerHTML = seriesIcon('edit') + '编辑';
      edit.setAttribute('aria-label', '编辑' + label);
    }
    const button = document.createElement('button');
    button.type = 'button';
    const caption = document.createElement('span');
    button.title = caption.textContent = label;
    button.append(caption);
    button.setAttribute('aria-controls', field.id);
    button.onclick = () => {
      const rail = nav.parentElement;
      const inset = getComputedStyle(nav).flexDirection === 'row' ? rail.offsetHeight + 12 : 12;
      body.scrollTop += field.getBoundingClientRect().top - body.getBoundingClientRect().top - inset;
      heading.tabIndex = -1;
      heading.focus({preventScroll:true});
      syncSeriesPublicIndex(button);
    };
    nav.append(button);
  });
  requestAnimationFrame(()=>syncSeriesPublicIndex());
}

function syncSeriesPublicIndex(target) {
  const body = $('seriesWorkspaceBody');
  const nav = body.querySelector('.series-public-index');
  if (!nav?.firstElementChild) return;
  const rail = nav.parentElement;
  const narrow = getComputedStyle(nav).flexDirection === 'row';
  const top = body.getBoundingClientRect().top + (narrow ? rail.offsetHeight : 0) + 20;
  const previous = nav.querySelector('[aria-current]');
  let active = nav.firstElementChild;
  if (target?.parentElement === nav) active = target;
  else if (body.scrollTop > 0 && body.scrollTop + body.clientHeight >= body.scrollHeight - 1) {
    // Several short sections can share the last viewport.
    active = previous && $(previous.getAttribute('aria-controls')).getBoundingClientRect().top >= top - 12
      ? previous : nav.lastElementChild;
  } else {
    for (const button of nav.children) {
      if ($(button.getAttribute('aria-controls')).getBoundingClientRect().top > top) break;
      active = button;
    }
  }
  if (active === previous) return;
  previous?.removeAttribute('aria-current');
  active.setAttribute('aria-current','location');
  const viewport = nav.getBoundingClientRect(), item = active.getBoundingClientRect();
  if (item.top < viewport.top || item.bottom > viewport.bottom) nav.scrollTop += item.top - viewport.top;
  if (item.left < viewport.left || item.right > viewport.right) nav.scrollLeft += item.left - viewport.left;
}
function seriesPublicFieldDefinitions(){const custom=(state.seriesWorkspace?.profile?.custom_fields||[]).map(field=>({key:`custom:${field.key}`,label:seriesPublicFieldLabel(`custom:${field.key}`,field.label||'未命名自定义字段'),custom:true}));return [{key:'parties',label:'共同当事人'},{key:'title',label:'系列案件名称'},{key:'case_type',label:'案件类型（案由）'},{key:'current_stage',label:'当前阶段（系列层）'},{key:'common_facts',label:'共同基本案情'},{key:'common_contract_terms',label:'共同合同条款'},{key:'common_claims',label:'共同诉讼／仲裁请求'},{key:'stage_distribution',label:'子案阶段分布'},...custom,{key:'series_memo',label:'共同联系与备忘'}].map(field=>({...field,label:seriesPublicFieldLabel(field.key,field.label)}));}
function currentSeriesPublicFieldOrder(){const fields=seriesPublicFieldDefinitions(),valid=new Set(fields.map(field=>field.key)),saved=state.seriesWorkspace?.profile?.public_field_order||[];return [...saved.filter(key=>valid.has(key)),...fields.map(field=>field.key).filter(key=>!saved.includes(key))];}
function renderSeriesPublicFieldOrderPanel() {
  const host=$('seriesPublicFieldOrderList'), draft=state.seriesSideSession?.publicFields;
  if (!host||!draft) return;
  const definitions=new Map(seriesPublicFieldDefinitions().map(field=>[field.key,field]));
  host.innerHTML=draft.order.map((key,index)=>{
    const field=definitions.get(key), setting=draft.settings.find(item=>item.key===key);
    const hidden=setting?.hidden===true, label=setting?.label||field?.label||key, custom=key.startsWith('custom:');
    return `<div class="series-column-item ${hidden?'is-hidden':''}" data-series-public-field-key="${esc(key)}" draggable="true"
      ondragstart="startSeriesPublicFieldOrderDrag(event,this.dataset.seriesPublicFieldKey)" ondragover="dragOverSeriesPublicFieldOrder(event)" ondragleave="event.currentTarget.classList.remove('drag-over')"
      ondrop="dropSeriesPublicFieldOrder(event,this.dataset.seriesPublicFieldKey)" ondragend="finishSeriesPublicFieldOrderDrag()">
      <span>${index+1}</span><strong>⋮⋮</strong><input class="input" aria-label="字段名称" value="${esc(label)}" oninput="updateSeriesPublicFieldLabel(this.parentElement.dataset.seriesPublicFieldKey,this.value)">
      <button class="btn" type="button" onclick="toggleSeriesPublicFieldHidden(this.parentElement.dataset.seriesPublicFieldKey)">${hidden?'显示':'隐藏'}</button>
      ${custom?`<button class="btn danger" type="button" onclick="deleteSeriesCustomFieldFromManager(this.parentElement.dataset.seriesPublicFieldKey)">删除字段</button>`:''}</div>`;
  }).join('');
}
async function openSeriesPublicFieldOrderPanel() {
  if (!requireOnlineAction() || !await canLeaveSeriesPublicEditor()) return;
  discardSeriesPublicEditor();
  showSeriesSide('排列字段','可调整字段顺序、名称和显示状态。',
    '<div class="series-column-list" id="seriesPublicFieldOrderList"></div>',
    '<button class="btn" onclick="closeSeriesSide()">取消</button><button class="btn" onclick="resetSeriesPublicFieldOrder()">恢复默认顺序</button><button class="btn primary" onclick="saveSeriesPublicFieldOrder()">保存字段设置</button>');
  const workspace=state.seriesWorkspace;
  const order=currentSeriesPublicFieldOrder();
  state.seriesSideSession.publicFields={
    initialOrder:[...order], order, settings:seriesPublicValue(workspace,'public_field_settings'), removed:new Set(),
  };
  renderSeriesWorkspace();
  renderSeriesPublicFieldOrderPanel();
}
function updateSeriesPublicFieldLabel(key,label) {
  const draft=state.seriesSideSession?.publicFields;
  if (!draft) return;
  const entry=draft.settings.find(item=>item.key===key);
  if (entry) entry.label=label.trim();
  else draft.settings.push({key,label:label.trim(),hidden:false});
}
function toggleSeriesPublicFieldHidden(key) {
  const draft=state.seriesSideSession?.publicFields;
  if (!draft) return;
  const entry=draft.settings.find(item=>item.key===key);
  if (entry) entry.hidden=!entry.hidden;
  else draft.settings.push({key,label:'',hidden:true});
  renderSeriesPublicFieldOrderPanel();
}
async function deleteSeriesCustomFieldFromManager(key) {
  const draft=state.seriesSideSession?.publicFields;
  if (!draft || !await ApexDownloads.confirmAction('删除自定义字段','保存字段设置后会删除此字段及其内容。','确认删除')) return;
  if (state.seriesSideSession?.publicFields!==draft) return;
  draft.removed.add(key);
  draft.settings=draft.settings.filter(item=>item.key!==key);
  draft.order=draft.order.filter(item=>item!==key);
  renderSeriesPublicFieldOrderPanel();
}
function startSeriesPublicFieldOrderDrag(event,key){event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',key);event.currentTarget.classList.add('dragging');}
function dragOverSeriesPublicFieldOrder(event){event.preventDefault();event.dataTransfer.dropEffect='move';event.currentTarget.classList.add('drag-over');}
function finishSeriesPublicFieldOrderDrag(){document.querySelectorAll('#seriesPublicFieldOrderList .dragging,#seriesPublicFieldOrderList .drag-over').forEach(item=>item.classList.remove('dragging','drag-over'));}
function dropSeriesPublicFieldOrder(event,targetKey) {
  event.preventDefault();
  const sourceKey=event.dataTransfer.getData('text/plain'), draft=state.seriesSideSession?.publicFields;
  finishSeriesPublicFieldOrderDrag();
  if (!draft || sourceKey===targetKey) return;
  const from=draft.order.indexOf(sourceKey), to=draft.order.indexOf(targetKey);
  if (from<0||to<0) return;
  draft.order.splice(to,0,draft.order.splice(from,1)[0]);
  renderSeriesPublicFieldOrderPanel();
}
function resetSeriesPublicFieldOrder() {
  const draft=state.seriesSideSession?.publicFields;
  if (!draft) return;
  draft.order=seriesPublicFieldDefinitions().map(field=>field.key).filter(key=>!draft.removed.has(key));
  renderSeriesPublicFieldOrderPanel();
}
function seriesFieldOrderValues(draft) {
  const values=Object.fromEntries([...draft.removed].map(key=>[key,null]));
  if (JSON.stringify(draft.order)!==JSON.stringify(draft.initialOrder)) values.public_field_order=draft.order;
  values.public_field_settings=draft.settings;
  return values;
}
async function saveSeriesPublicFieldOrder() {
  const session=state.seriesSideSession, draft=session?.publicFields;
  if (!draft || session.workspace!==state.seriesWorkspace) return;
  const changes=seriesPublicChanges(session.workspace,seriesFieldOrderValues(draft));
  if (await persistSeriesPublicUpdate(changes,'公共字段设置已保存') && state.seriesSideSession===session) closeSeriesSide();
}
function startSeriesPublicFieldDrag(event,key){if(state.seriesPublicInlineEditKey)return;event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('text/plain',key);event.currentTarget.classList.add('public-field-dragging');}
function dragOverSeriesPublicField(event){if(state.seriesPublicInlineEditKey)return;event.preventDefault();event.dataTransfer.dropEffect='move';event.currentTarget.classList.add('public-field-drop-target');}
function finishSeriesPublicFieldDrag(){document.querySelectorAll('.public-field-dragging,.public-field-drop-target').forEach(item=>item.classList.remove('public-field-dragging','public-field-drop-target'));}
async function dropSeriesPublicField(event,targetKey) {
  event.preventDefault();
  const sourceKey=event.dataTransfer.getData('text/plain');
  finishSeriesPublicFieldDrag();
  if (!sourceKey||sourceKey===targetKey||state.seriesPublicInlineEditKey) return;
  const order=currentSeriesPublicFieldOrder(), from=order.indexOf(sourceKey), to=order.indexOf(targetKey);
  if (from<0||to<0) return;
  order.splice(to,0,order.splice(from,1)[0]);
  await persistSeriesPublicUpdate(seriesPublicChanges(state.seriesWorkspace,{public_field_order:order}),'公共字段顺序已保存');
}
function collectSeriesPublicEditor(field,customKey) {
  const val=id=>$(id)?.value.trim()||'';
  if (field==='all'||field==='series_memo') {
    const contacts=collectSeriesPublicContactFields($('seriesWorkspaceBody')||document);
    const values={court_contact:contacts.court_contact,party_contact:contacts.party_contact,series_memo:contacts.memo};
    if (field==='series_memo') return values;
    return {...values,title:val('seriesFormTitle'),case_type:val('seriesFormCaseType'),current_stage:val('seriesFormStage'),
      common_facts:val('seriesFormFacts'), common_contract_terms:val('seriesFormContract'),
      parties:collectSeriesPartyEditor('seriesFormParties',true), common_claims:collectSeriesPublicClaims()};
  }
  if (field==='parties') return {parties:collectSeriesPartyEditor('seriesPublicParties',true)};
  if (field==='common_claims') return {common_claims:collectSeriesPublicClaims()};
  if (field.startsWith('custom:')) {
    const key=`custom:${customKey}`, label=val('seriesCustomFieldLabel');
    const custom={key:customKey,label,value:val('seriesCustomFieldValue')};
    const values={[key]:custom};
    // A name set in 排列字段 is an alias. Edit it without replacing the original name.
    const settings=seriesPublicValue(state.seriesWorkspace,'public_field_settings');
    const alias=settings.find(item=>item.key===key && item.label);
    if (alias) {
      custom.label=seriesPublicValue(state.seriesWorkspace,key).label;
      alias.label=label;
      values.public_field_settings=settings;
    }
    return values;
  }
  return {[field]:val(field==='case_type'?'seriesPublicCaseType':'seriesPublicInlineValue')};
}
function currentSeriesPublicEditor() {
  const editor=state.seriesPublicEditor;
  return editor && editor.workspace===state.seriesWorkspace && state.seriesWorkspaceTab==='public'
    && (state.seriesPublicEditMode||state.seriesPublicInlineEditKey===editor.field) ? editor : null;
}
function discardSeriesPublicEditor() {
  state.seriesPublicEditor=null;
  state.seriesPublicInlineEditKey='';
  state.seriesPublicEditMode=false;
}
async function canLeaveSeriesPublicEditor() {
  if (state.seriesPublicSaving===state.seriesWorkspace && state.seriesPublicSaving) {
    toast('公共信息正在保存，请稍候');
    return false;
  }
  const editor=currentSeriesPublicEditor(), side=state.seriesSideSession;
  const draft=side?.workspace===state.seriesWorkspace?side.publicFields:null;
  const changed=editor&&Object.keys(seriesPublicChanges(editor.workspace,
    collectSeriesPublicEditor(editor.field,editor.customKey),editor.initial)).length;
  const changedSettings=draft&&Object.keys(seriesPublicChanges(side.workspace,seriesFieldOrderValues(draft))).length;
  if (!changed && !changedSettings && !$('seriesPublicClaimPaste')?.value.trim()) return true;
  return ApexDownloads.confirmAction('放弃公共信息修改？','离开后将丢弃当前尚未保存的输入。','放弃修改');
}
function applySavedSeriesPublicValues(workspace,values) {
  for (const [field,value] of Object.entries(values)) {
    if (field.startsWith('custom:')) {
      const previous=workspace.profile.custom_fields||[];
      const index=previous.findIndex(item=>item.key===field.slice(7));
      if (index<0 && value) workspace.profile.custom_fields=[...previous,value];
      else if (index>=0) workspace.profile.custom_fields=previous.flatMap((item,i)=>i===index?(value?[value]:[]):[item]);
    } else if (field==='series_memo') {
      workspace.memo=value;
      workspace.profile.series_memo=value;
    } else if (['common_facts','common_contract_terms','public_field_order','public_field_settings'].includes(field)) {
      workspace.profile[field]=value;
    } else {
      workspace[field]=value;
    }
  }
  if ('title' in values || 'common_claims' in values) delete workspace.children;
}
async function persistSeriesPublicUpdate(changes,successMessage) {
  const workspace=state.seriesWorkspace;
  if (!workspace?.id||state.seriesPublicSaving) return false;
  if (!Object.keys(changes).length) {
    discardSeriesPublicEditor();
    renderSeriesWorkspace();
    return true;
  }
  state.seriesPublicSaving=workspace;
  const controls=[$('seriesWorkspaceBody'),state.seriesSideSession?.publicFields?$('seriesSide'):null]
    .filter(control=>control&&!control.inert);
  const focused=document.activeElement;
  controls.forEach(control=>{control.inert=true;});
  let saved=false;
  const update=body=>api(`/api/case-manager/series/${workspace.id}/public`,{
    method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({changes,...body}),
  });
  try {
    const claims=changes.common_claims;
    let acknowledged_override_ids;
    if (claims?.expected.some(item=>!claims.value.some(row=>row.id===item.id))) {
      const preview=await update({preview_claim_removals:true});
      if (state.seriesWorkspace!==workspace) return false;
      const impact=preview.claim_removals||[];
      if (impact.length) {
        const cases=[...new Set(impact.map(item=>[item.series_code,item.display_name].filter(Boolean).join(' ')||'未命名子案'))];
        const names=cases.slice(0,12).join('、')+(cases.length>12?`等 ${cases.length} 个子案`:'');
        if (!await ApexDownloads.confirmAction('删除共同请求及子案例外？',
          `将同时删除 ${impact.length} 项子案请求关联。涉及 ${names}。`,'确认删除')) return false;
        acknowledged_override_ids=impact.map(item=>item.override_id);
      }
    }
    if (state.seriesWorkspace!==workspace) return false;
    const data=await update({acknowledged_override_ids});
    saved=true;
    if (state.seriesWorkspace!==workspace) return false;
    applySavedSeriesPublicValues(workspace,data.values);
    if (data.stats) workspace.stats={...workspace.stats,...data.stats};
    invalidateSeriesOverview();
    discardSeriesPublicEditor();
    renderSeriesWorkspace();
    toast(successMessage);
    return true;
  } catch(error) {
    if (state.seriesWorkspace===workspace) {
      const message=error.status>=500 && error.message==='Internal Server Error'
        ? '服务器未能保存公共信息，输入已保留。请稍后重试。' : error.message;
      toast(message);
    }
    return false;
  } finally {
    state.seriesPublicSaving=null;
    controls.forEach(control=>{control.inert=false;});
    if (!saved && focused?.isConnected) focused.focus({preventScroll:true});
    if (saved) scheduleCaseOfflineSnapshot(true,3000);
  }
}
function cancelSeriesPublicInlineEdit() {
  if (state.seriesPublicSaving) return;
  discardSeriesPublicEditor();
  renderSeriesWorkspace();
}
async function openSeriesPublicFieldEditor(field) {
  const workspace=state.seriesWorkspace;
  if (!requireOnlineAction()||!await canLeaveSeriesPublicEditor()||state.seriesWorkspace!==workspace) return;
  closeSeriesSide();
  state.seriesPublicEditMode=field==='all';
  state.seriesPublicInlineEditKey=field==='all'?'':field;
  const customKey=field==='custom:'?`custom_${Date.now().toString(36)}_${++seriesEditorRowSeed}`:field.slice(7);
  renderSeriesWorkspace();
  const body=$('seriesWorkspaceBody');
  if (field==='all') body.scrollTop=0;
  else {
    const section=body.querySelector('.series-public-inline-edit');
    // Focus now so the layout pass cannot steal focus back from the next field.
    section?.querySelector('input:not([type="hidden"],[type="radio"]), textarea')?.focus({preventScroll:true});
    requestAnimationFrame(()=>{
      if (!section?.isConnected) return;
      section.scrollIntoView({block:'nearest'});
    });
  }
  const initial=collectSeriesPublicEditor(field,customKey);
  const expected=Object.fromEntries(Object.keys(initial).map(key=>[key,seriesPublicValue(workspace,key)]));
  state.seriesPublicEditor={field,customKey,workspace,initial,expected};
}
async function saveSeriesPublicField(field) {
  const editor=currentSeriesPublicEditor();
  if (editor?.field!==field) return;
  if ($('seriesPublicClaimPaste')?.value.trim()) return toast('请先添加已粘贴的共同请求，或清空粘贴框');
  const values=collectSeriesPublicEditor(field,editor.customKey);
  if ('title' in values&&!values.title) return toast('请填写系列案件名称');
  if (field.startsWith('custom:')&&!$('seriesCustomFieldLabel').value.trim()) return toast('请填写字段名称');
  await persistSeriesPublicUpdate(seriesPublicChanges(editor.workspace,values,editor.initial,editor.expected),'公共信息已保存');
}
function openSeriesCustomFieldEditor(key='') { return openSeriesPublicFieldEditor(`custom:${key}`); }
function saveSeriesCustomField(key='') { return saveSeriesPublicField(`custom:${key}`); }
