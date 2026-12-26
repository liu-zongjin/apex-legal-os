function childSearchText(item) { return [item.series_code,item.display_name,item.clients,item.opponents,item.case_no,item.court,item.current_stage,item.case_focus,item.other_differences,item.memo,...Object.values(item.custom_values||{})].join(' ').toLowerCase(); }
function currentSeriesColumns(){return state.seriesWorkspace?.profile?.table_columns?.length?state.seriesWorkspace.profile.table_columns:SERIES_DEFAULT_COLUMNS;}
function currentSeriesVisibleColumns(){return currentSeriesColumns().filter(column=>column.hidden!==true);}
const SERIES_EDITOR_FIXED_KEYS=new Set(['series_code','display_name','case_type','current_stage','clients','opponents','case_no','court','facts_difference','contract_difference','other_differences','case_focus','memo']);
const SERIES_EDITOR_DIRECT_DYNAMIC_KEYS=new Set(['court_contact','party_contact']);
function seriesEditorColumnLabel(key,fallback){return currentSeriesColumns().find(column=>column.key===key)?.label||fallback;}
function seriesEditorGroupLabel(keys,fallback){const labels=keys.map(key=>currentSeriesColumns().find(column=>column.key===key)?.label).filter(Boolean);return labels.length?labels.join(' / '):fallback;}
function seriesEditorTableFieldHtml(item,column,index){
  const value=String(seriesCellValue(item,column.key)??'');
  const readonly=column.field_type==='readonly'||column.source==='derived'||column.key==='source_status'||seriesDetailDisplayColumn(column.key);
  const id=`childTableField${index}${String(column.key).replace(/[^a-zA-Z0-9]/g,'')}`;
  const lookupKinds=['clients','opponents','parties','case_types','stages','courts','party_roles','number_types'];
  const cause=column.source==='case_types'?' data-apex-cause data-manager-cause autocomplete="off"':'';
  const lookup=!cause&&lookupKinds.includes(column.source)?` data-series-lookup="${esc(column.source)}" ${column.source==='courts'?'data-apex-tribunal':`list="${id}List"`} autocomplete="off"`:'';
  const target=SERIES_EDITOR_DIRECT_DYNAMIC_KEYS.has(column.key)?'direct':'custom';
  const multiline=value.includes('\n');
  const full=column.field_type==='textarea'||multiline||value.length>60?' full':'';
  if(readonly)return `<div class="${full.trim()}"><label>${esc(column.label)} <span class="tag">${seriesDetailDisplayColumn(column.key)?'详情页展示':'系统汇总'}</span></label><div class="series-editor-readonly">${formatMulti(value||'—')}</div></div>`;
  const attrs=`data-series-editor-field="${esc(column.key)}" data-series-editor-target="${target}"`;
  const hint=column.semantic_type==='amount'?` <span class="series-paste-help">${esc(column.currency||'CNY')} · 纳入顶部汇总</span>`:'';
  if(column.source==='stages')return `<div><label>${esc(column.label)}${hint}</label>${ApexCaseStagePicker.markup(value, `id="${id}" ${attrs} aria-label="${esc(column.label)}"`)}</div>`;
  if(column.field_type==='textarea'||multiline||value.length>60)return `<div class="full"><label>${esc(column.label)}${hint}</label><textarea class="input" id="${id}" ${attrs}${cause}${column.source==='courts'?' data-apex-tribunal':''}>${esc(value)}</textarea></div>`;
  return `<div><label>${esc(column.label)}${hint}</label><input class="input" id="${id}" value="${esc(value)}" ${attrs}${column.semantic_type==='amount'?' inputmode="decimal"':''}${lookup}${cause}>${lookup&&column.source!=='courts'?`<datalist id="${id}List"></datalist>`:''}</div>`;
}
function seriesEditorTableFieldsHtml(item={}){
  const columns=currentSeriesVisibleColumns().filter(column=>!SERIES_EDITOR_FIXED_KEYS.has(column.key));
  if(!columns.length)return '';
  return `<section class="series-detail-block series-editor-table-section"><h3>主表其他字段（与当前表格一致）</h3><div class="series-paste-help">这里的字段、名称和顺序直接采用当前系列主表；保存后主表与详情同步更新。</div><div class="series-form-grid">${columns.map((column,index)=>seriesEditorTableFieldHtml(item,column,index)).join('')}</div></section>`;
}
function collectSeriesEditorTableFields(){
  const direct={},custom={};
  document.querySelectorAll('#seriesSideBody [data-series-editor-field]').forEach(input=>{
    const key=input.dataset.seriesEditorField,value=input.value.trim();
    if(input.dataset.seriesEditorTarget==='direct')direct[key]=value;else custom[key]=value;
  });
  return {direct,custom};
}
function currentSeriesSettings(){const raw=state.seriesWorkspace?.profile?.table_settings||{};return {...raw,freeze_columns:Math.max(0,Number(raw.freeze_columns??2)),freeze_rows:Math.max(0,Number(raw.freeze_rows??0))};}
function seriesCellValue(item,key){
  if(item?._seriesDetailDisplayValues && Object.prototype.hasOwnProperty.call(item._seriesDetailDisplayValues,key))return item._seriesDetailDisplayValues[key]??'';
  return seriesRawCellValue(item,key);
}
function seriesRawCellValue(item,key){
  if(key==='latest_milestone')return item.latest_milestone?.title||'';
  if(key==='next_milestone')return item.next_milestone?.title||'';
  if(key==='claim_totals')return seriesMoney(item.claim_totals);
  if(key==='source_status')return SERIES_STATUS_LABELS[item.source_status]||item.source_status||'';
  if(Object.prototype.hasOwnProperty.call(item,key))return item[key]??'';
  return item.custom_values?.[key]??'';
}
function seriesDetailMappings(seriesData = state.seriesWorkspace){
  const mappings = seriesData?.profile?.detail_field_mappings;
  return Array.isArray(mappings) ? mappings : [];
}
function seriesDetailDisplayColumn(key, seriesData = state.seriesWorkspace){
  return seriesDetailMappings(seriesData).some(mapping => mapping.source_key === key && ['contacts', 'memo'].includes(mapping.target_key));
}
function seriesDetailMappingColumn(key, seriesData = state.seriesWorkspace){
  return (seriesData?.profile?.table_columns || SERIES_DEFAULT_COLUMNS).find(column => column.key === key);
}
function seriesMappedValue(child, key){
  return String(seriesRawCellValue(child, key) ?? '').trim();
}
function splitSeriesMappedValues(value){
  return String(value || '').split(/[、，,；;\n]+/).map(item => item.trim()).filter(Boolean);
}
function applySeriesDetailMappings(child, seriesData){
  const mappings = seriesDetailMappings(seriesData);
  if (!mappings.length) return {...child, detail_contact_selection: normalizeDetailContactSelection(child.detail_contact_selection || child.detail_contact_selection_json)};
  const item = {...child, parties:[...(child.parties || [])], case_numbers:[...(child.case_numbers || [])]};
  const mappedContacts = [];
  const displayValues = {};
  const detailContactGroups = CONTACT_CATEGORIES.flatMap(category => {
    const parsed = parseContactGroups(child)[category.key] || [];
    return parsed.filter(contactGroupHasData).map(group => ({...group, category: category.key}));
  });
  const selection = normalizeDetailContactSelection(child.detail_contact_selection || child.detail_contact_selection_json);
  mappings.forEach(mapping => {
    const value = seriesMappedValue(child, mapping.source_key);
    if (!value && !['contacts', 'memo'].includes(mapping.target_key)) return;
    const sourceLabel = seriesDetailMappingColumn(mapping.source_key, seriesData)?.label || mapping.source_key;
    if (mapping.target_key === 'parties.other') {
      const known = new Set(item.parties.map(party => String(party.name || '').trim()).filter(Boolean));
      splitSeriesMappedValues(value).forEach(name => {
        if (!known.has(name)) item.parties.push({party_group:'other', role:'', name, credit_code:'', source:'series_mapping'});
      });
    } else if (mapping.target_key === 'contacts') {
      const ids = selection[mapping.source_key];
      const selected = ids
        ? detailContactGroups.filter(group => ids.includes(contactGroupId(group)))
        : detailContactGroups.length === 1 ? detailContactGroups : [];
      if (selected.length) {
        displayValues[mapping.source_key] = formatContactGroups(selected);
      } else if (!Object.prototype.hasOwnProperty.call(selection, mapping.source_key) && !detailContactGroups.length && value) {
        const legacy = seriesMappedContactGroup(sourceLabel, value, mapping.source_key);
        mappedContacts.push(legacy);
        displayValues[mapping.source_key] = value;
      }
    } else if (mapping.target_key === 'memo') {
      const memo = String(child.memo || '').trim();
      if (memo) displayValues[mapping.source_key] = memo;
      else if (!Object.prototype.hasOwnProperty.call(selection, '__memo__')) {
        item.memo = value;
        displayValues[mapping.source_key] = value;
      } else displayValues[mapping.source_key] = '';
    } else if (mapping.target_key === 'case_type' || mapping.target_key === 'current_stage') {
      item[mapping.target_key] = value;
    } else if (mapping.target_key === 'case_no' || mapping.target_key === 'court') {
      if (!item.case_numbers.length) item.case_numbers.push({number_type:'',case_no:'',court:''});
      item.case_numbers[0] = {...item.case_numbers[0], [mapping.target_key]: value};
    }
  });
  item.detail_contact_selection = selection;
  item._seriesDetailDisplayValues = displayValues;
  item._seriesDetailMappedContacts = mappedContacts;
  return item;
}
function seriesMappedContactGroup(label, value, sourceKey = '') {
  const raw = String(value || '').trim();
  const name = seriesContactNameFromCell(raw);
  const phone = seriesExtractPhone(raw);
  const email = seriesExtractEmail(raw);
  const remaining = raw.split(/\r?\n/).map(line => line.trim()).filter(line => {
    if (!line || line === name || line === phone || line === email) return false;
    return !/(?:电话|手机|邮箱|email)\s*[：:]/i.test(line);
  }).join('\n');
  return { groupId: `mapped_${sourceKey || String(label || 'contact').replace(/[^a-zA-Z0-9一-龥]+/g, '_')}`, sourceKey, roleType: label || '联系人', name, phone, email, notes: remaining };
}
function decorateSeriesWorkspaceChildren(seriesData = state.seriesWorkspace) {
  if (!seriesData?.children) return seriesData;
  seriesData.children = seriesData.children.map(child => applySeriesDetailMappings(child, seriesData));
  return seriesData;
}
function seriesTextUnits(value, limit = Infinity) {
  let longest = 0;
  for (const line of String(value ?? '').split(/\r?\n/)) {
    let units = 0;
    for (const char of line) {
      units += /[\u2e80-\u9fff\uf900-\ufaff]/.test(char) ? 2 : 1;
      if (units >= limit) return limit;
    }
    longest = Math.max(longest, units);
  }
  return longest;
}
function seriesAutoColumnWidth(column,items=[]){
  if(column.manual_width)return Math.max(80,Math.min(420,Number(column.width||150)));
  let min=118,max=240;
  if(column.key==='series_code'){min=92;max=132;}
  else if(column.semantic_type==='amount'||column.field_type==='number'||column.field_type==='amount'){min=132;max=190;}
  else if(['current_stage','source_status'].includes(column.key)){min=118;max=166;}
  else if(['display_name','clients','opponents','case_type','case_no','court','other_differences','case_focus','memo'].includes(column.key)||column.field_type==='textarea'){min=158;max=280;}
  const headerWidth = Math.ceil(seriesTextUnits(column.label || '', Math.ceil((max - 76) / 6.3)) * 6.3) + 76;
  if (headerWidth >= max) return max;

  // Lengths above the width cap have the same result, so P90 needs no sort.
  const limit = Math.ceil((max - 30) / 6.2);
  const counts = new Uint32Array(limit + 1);
  let nonempty = 0;
  for (const item of items) {
    const units = seriesTextUnits(seriesCellValue(item, column.key), limit);
    if (!units) continue;
    counts[units]++;
    nonempty++;
  }
  let rank = Math.floor(nonempty * .9);
  let representative = 0;
  for (let units = 1; units <= limit; units++) {
    rank -= counts[units];
    if (rank < 0) {
      representative = units;
      break;
    }
  }
  const contentWidth = Math.ceil(representative * 6.2) + 30;
  return Math.max(min,Math.min(max,Math.max(headerWidth,contentWidth)));
}
function seriesColumnsWithSmartWidths(columns,items){return columns.map(column=>({...column,width:seriesAutoColumnWidth(column,items)}));}
function seriesShouldWrapCell(column,value){
  if(column.field_type==='textarea')return true;
  if(['display_name','case_no','other_differences','case_focus','memo'].includes(column.key))return true;
  return column.source==='custom'&&column.semantic_type!=='amount'&&String(value??'').length>18;
}
function seriesAutoGrowCell(input){if(input?.tagName!=='TEXTAREA')return;input.style.height='30px';const height=Math.min(156,Math.max(30,input.scrollHeight));input.style.height=`${height}px`;input.style.overflowY=input.scrollHeight>156?'auto':'hidden';}
