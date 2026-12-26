const SERIES_BATCH_OPERATIONS = {
  set_fields:'修改业务字段', add_milestone:'增加关键节点', add_todo:'创建待办',
  add_hearing:'创建开庭', archive:'结案归档', restore:'恢复在办', delete:'移入垃圾站',
};
const SERIES_BATCH_FIELDS = {
  current_stage:'当前阶段', case_focus:'案件侧重点', other_differences:'其他差异', memo:'备忘',
  court_contact:'裁判机关联系方式', party_contact:'当事人联系方式', facts_difference:'案情差异', contract_difference:'合同差异',
  parties_append:'追加当事人', parties_replace:'替换当事人', parties_remove:'移除当事人',
  case_numbers_append:'追加案号', case_numbers_replace:'替换案号', case_numbers_remove:'移除案号',
  claims_append:'追加请求项', claims_replace:'替换请求项', claims_remove:'移除请求项',
};
const SERIES_BATCH_STATUSES = {completed:'已完成', planned:'计划中', cancelled:'已取消'};
function seriesBatchChoiceHtml(id, label, items) {
  const [key, name] = Object.entries(items)[0];
  return `<div class="series-batch-control"><span id="${id}Label">${label}</span>
    <details class="series-batch-choice" onkeydown="if(event.key==='Escape'&&this.open){event.preventDefault();event.stopPropagation();this.open=false;this.querySelector('summary').focus()}">
      <summary class="input" aria-labelledby="${id}Label ${id}Name"><span id="${id}Name">${name}</span><span aria-hidden="true">⌄</span></summary>
      <input id="${id}" type="hidden" value="${key}">
      <div class="series-batch-choice-list">${Object.entries(items).map(([value, text]) =>
        `<button type="button" class="btn" aria-pressed="${key===value}" data-batch-choice="${value}" onclick="selectSeriesBatchChoice(this)">${text}</button>`).join('')}</div>
    </details></div>`;
}
function selectSeriesBatchChoice(button) {
  const picker = button.closest('details');
  const input = picker.querySelector('input');
  input.value = button.dataset.batchChoice;
  $(`${input.id}Name`).textContent = button.textContent;
  picker.querySelectorAll('[data-batch-choice]').forEach(option => option.setAttribute('aria-pressed', String(option===button)));
  picker.open = false;
  picker.querySelector('summary').focus();
  if (input.id === 'seriesBatchOperation') renderSeriesBatchFields();
  if (input.id === 'seriesBatchField') toggleSeriesBatchStage();
}
function openSeriesBatchPanel() {
  if (!requireOnlineAction()) return;
  const ids = [...state.seriesSelectedChildIds];
  if (!ids.length) return toast('请先勾选子案');
  showSeriesSide('批量操作', `已选择 ${ids.length} 个子案`, `
    <form id="seriesBatchForm" class="series-batch-form" onsubmit="event.preventDefault();runSeriesBatch()">
      ${seriesBatchChoiceHtml('seriesBatchOperation','操作',SERIES_BATCH_OPERATIONS)}
      <div id="seriesBatchFields"></div>
    </form>
    <p id="seriesBatchNotice" class="series-batch-notice" role="status" hidden></p>
    <section id="seriesBatchPreview" class="series-batch-preview" hidden></section>`);
  state.seriesSideSession.batch = {ids, preview:null, page:0};
  renderSeriesBatchFields();
  renderSeriesBatchFooter();
  $('seriesBatchForm').querySelector('summary')?.focus();
}
function renderSeriesBatchFields() {
  const op = $('seriesBatchOperation')?.value;
  const host = $('seriesBatchFields');
  if (!host) return;
  const input = (id,label,type='text') => `<label class="series-batch-control">${label}<input class="input" id="${id}" type="${type}"></label>`;
  const notes = '<label class="series-batch-control full">备注<textarea class="input" id="seriesBatchNotes" rows="3"></textarea></label>';
  if (op === 'set_fields') {
    host.innerHTML = `<div class="series-batch-form">${seriesBatchChoiceHtml('seriesBatchField','要修改的项目',SERIES_BATCH_FIELDS)}
      <div id="seriesBatchStageWrap" class="series-batch-control"><label for="seriesBatchStage">新阶段</label>${seriesLookupInput('seriesBatchStage','','stages','选择当前阶段')}</div>
      <label class="series-batch-control" id="seriesBatchValueWrap" hidden>新内容<textarea class="input" id="seriesBatchValue" rows="4" aria-describedby="seriesBatchValueHint"></textarea><span id="seriesBatchValueHint" class="series-paste-help" hidden></span></label></div>`;
  } else if (op === 'add_milestone') {
    host.innerHTML = `<div class="series-form-grid">${input('seriesBatchType','节点类型')}${input('seriesBatchTitle','节点标题')}
      ${seriesBatchChoiceHtml('seriesBatchStatus','节点状态',SERIES_BATCH_STATUSES)}${input('seriesBatchDate','节点时间','datetime-local')}${notes}
      <label class="full"><input type="checkbox" id="seriesBatchSyncStage" onchange="toggleSeriesBatchStage()"> 同时更新当前阶段</label>
      <div id="seriesBatchStageWrap" class="series-batch-control full" hidden><label for="seriesBatchStage">新阶段</label>${seriesLookupInput('seriesBatchStage','','stages','选择当前阶段')}</div></div>`;
  } else if (op === 'add_todo') {
    host.innerHTML = `<div class="series-form-grid">${input('seriesBatchTitle','待办事项')}${input('seriesBatchDate','提醒时间','datetime-local')}${notes}</div>`;
  } else if (op === 'add_hearing') {
    host.innerHTML = `<div class="series-form-grid">${input('seriesBatchType','开庭类型')}${input('seriesBatchDate','开庭时间','datetime-local')}
      ${input('seriesBatchLocation','地点')}${input('seriesBatchCourt','受理机构')}${notes}</div>`;
  } else {
    host.innerHTML = '';
  }
  activateSeriesLookups(host);
}
function toggleSeriesBatchStage() {
  const stage = $('seriesBatchStageWrap'), value = $('seriesBatchValueWrap');
  const field = $('seriesBatchField')?.value || '';
  const show = $('seriesBatchOperation')?.value === 'set_fields' ? field === 'current_stage' : $('seriesBatchSyncStage')?.checked;
  if (stage) stage.hidden = !show;
  if (value) value.hidden = show;
  const hint = $('seriesBatchValueHint');
  if (!hint) return;
  const guide = {
    parties:'每行一条，按 Tab 分隔类别、角色、姓名、证件号码。',
    case_numbers:'每行一条，按 Tab 分隔类型、案号、受理机构、经办人。',
    claims:'每行一条，按 Tab 分隔继承方式、共同请求 ID、编号、请求内容、金额、币种。',
  };
  const text = guide[field.replace(/_(append|replace|remove)$/, '')] || '';
  hint.textContent = text;
  hint.hidden = !text;
}
function seriesBatchDraft(ids) {
  const op = $('seriesBatchOperation').value;
  let payload = {};
  if (op === 'set_fields') {
    const field = $('seriesBatchField').value;
    const value = field === 'current_stage' ? $('seriesBatchStage').value : $('seriesBatchValue').value;
    const [, kind, operation] = field.match(/^(.*)_(append|replace|remove)$/) || [];
    if (kind === 'parties') payload = { parties:parseSeriesParties(value), party_operation:operation };
    else if (kind === 'case_numbers') payload = { case_numbers:tabLines(value).map(c=>({number_type:c[0]||'',case_no:c[1]||'',court:c[2]||'',handler_contact:c[3]||''})), number_operation:operation };
    else if (kind === 'claims') payload = { claims:tabLines(value).map(c=>({claim_mode:c[0]||'add',parent_claim_id:Number(c[1])||null,claim_code:c[2]||'',claim_text:c[3]||'',amount_text:c[4]||'',currency:c[5]||'CNY'})), claim_operation:operation };
    else payload = {[field]:value};
  } else if (op === 'add_milestone') {
    if ($('seriesBatchSyncStage').checked && !$('seriesBatchStage').value) throw new Error('请选择要同步的当前阶段');
    payload = {milestone:{milestone_type:$('seriesBatchType').value||'自定义',title:$('seriesBatchTitle').value,milestone_status:$('seriesBatchStatus').value,happened_at:$('seriesBatchDate').value,notes:$('seriesBatchNotes').value},sync_stage:$('seriesBatchSyncStage').checked,current_stage:$('seriesBatchStage').value};
  }
  else if (op === 'add_todo') payload = {todo_title:$('seriesBatchTitle').value,remind_at:$('seriesBatchDate').value,notes:$('seriesBatchNotes').value};
  else if (op === 'add_hearing') payload = {reminder_type:$('seriesBatchType').value||'开庭',hearing_at:$('seriesBatchDate').value,location:$('seriesBatchLocation').value,court:$('seriesBatchCourt').value,notes:$('seriesBatchNotes').value};
  return {child_ids:ids, operation:op, payload};
}
function seriesBatchNotice(message='') {
  const notice = $('seriesBatchNotice');
  notice.textContent = message;
  notice.hidden = !message;
  if (message) notice.scrollIntoView({block:'nearest'});
}
function seriesBatchHasChanges(preview) {
  return Boolean(preview.changed_count || preview.series_changes?.length);
}
function renderSeriesBatchFooter() {
  const session = state.seriesSideSession, batch = session?.batch;
  if (!batch) return;
  const preview = batch.preview?.data;
  const disabled = session.saving ? ' disabled' : '';
  const form = $('seriesBatchForm');
  form.inert = session.saving;
  form.setAttribute('aria-busy', String(session.saving));
  const foot = $('seriesSideFoot');
  const label = preview?.operation==='delete'?'确认移入垃圾站':'确认执行';
  const confirmLabel = session.saving?'正在提交…':batch.retry?'重试本次提交':label;
  foot.innerHTML = preview
    ? `<button class="btn" type="button" onclick="editSeriesBatch()"${batch.retry?' disabled':disabled}>返回修改</button>${seriesBatchHasChanges(preview)
      ? `<button class="btn primary ${preview.operation==='delete'?'danger':''}" id="seriesBatchConfirm" type="button" onclick="confirmSeriesBatch()"${disabled}>${confirmLabel}</button>` : ''}`
    : `<button class="btn" type="button" onclick="closeSeriesSide()">取消</button><button class="btn primary" id="seriesBatchReview" type="submit" form="seriesBatchForm"${disabled}>${session.saving?'正在生成预览…':'预览变更'}</button>`;
}
function renderSeriesBatchPreview() {
  const batch = state.seriesSideSession.batch;
  const data = batch.preview.data;
  const pageSize = 40, first = batch.page * pageSize;
  const rows = data.rows.slice(first,first+pageSize);
  const changes = list => list.length ? `<dl class="series-batch-diff">${list.map(change =>
    `<div><dt>${esc(change.label || change.field)}</dt><dd><span><small>原内容</small>${esc(change.before || '—')}</span><span><small>执行后</small>${esc(change.after || '—')}</span></dd></div>`).join('')}</dl>`
    : '<p class="series-batch-unchanged">无变化</p>';
  const seriesChanges = data.series_changes || [];
  const noChanges = !seriesBatchHasChanges(data);
  const title = SERIES_BATCH_OPERATIONS[data.operation] || '确认批量操作';
  $('seriesBatchPreview').innerHTML = `<h3 id="seriesBatchPreviewTitle" tabindex="-1">${title}预览</h3>
    <p class="series-batch-summary">已选择 ${Number(data.count)} 案 <span>有变化 ${Number(data.changed_count)} 案</span></p>
    ${noChanges?'<p class="series-batch-unchanged">当前内容与拟修改内容一致。</p>':''}
    ${seriesChanges.length?`<section class="series-batch-result"><h4>系列案</h4>${changes(seriesChanges)}</section>`:''}
    <ul class="series-batch-result-list">${rows.map(row => `<li class="series-batch-result" data-batch-case="${Number(row.id)}"><h4>${row.series_code?`<span>${esc(row.series_code)}</span>`:''}${esc(row.display_name || '未命名子案')}</h4>${changes(row.changes)}</li>`).join('')}</ul>
    ${data.rows.length>pageSize?`<nav class="series-batch-pages" aria-label="预览分页">
      <button class="btn" type="button" onclick="moveSeriesBatchPage(-1)" ${first===0?'disabled':''}>上一页</button>
      <span>第 ${first+1}–${first+rows.length} 案 · 共 ${data.rows.length} 案</span>
      <button class="btn" type="button" onclick="moveSeriesBatchPage(1)" ${first+pageSize>=data.rows.length?'disabled':''}>下一页</button></nav>`:''}`;
  $('seriesBatchForm').hidden = true;
  $('seriesBatchPreview').hidden = false;
  $('seriesSideBody').scrollTop = 0;
  $('seriesBatchPreviewTitle').focus();
  renderSeriesBatchFooter();
}
function moveSeriesBatchPage(delta) {
  const session = state.seriesSideSession, batch = session?.batch;
  if (!batch?.preview || session.saving) return;
  batch.page += delta;
  renderSeriesBatchPreview();
}
function editSeriesBatch() {
  const session = state.seriesSideSession, batch = session?.batch;
  if (!batch || session.saving || batch.retry) return;
  batch.preview = null;
  batch.retry = false;
  $('seriesBatchPreview').hidden = true;
  $('seriesBatchPreview').replaceChildren();
  $('seriesBatchForm').hidden = false;
  seriesBatchNotice();
  renderSeriesBatchFooter();
  $('seriesBatchReview').focus();
}
async function runSeriesBatch() {
  const session = state.seriesSideSession, workspace = state.seriesWorkspace;
  const batch = session?.batch;
  if (!batch || session.workspace !== workspace || session.saving || batch.preview) return;
  const current = () => state.seriesSideSession === session && state.seriesWorkspace === workspace;
  session.saving = true;
  seriesBatchNotice();
  renderSeriesBatchFooter();
  try {
    const body = seriesBatchDraft(batch.ids);
    const data = await api(`/api/case-manager/series/${workspace.id}/children/bulk-preview`,{
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body),
    });
    if (!current()) return;
    const selected = new Set(batch.ids.map(Number));
    if (!data.preview_token || !Array.isArray(data.rows) || data.rows.length !== batch.ids.length
      || new Set(data.rows.map(row=>Number(row.id))).size !== batch.ids.length
      || data.rows.some(row=>!selected.has(Number(row.id))) || data.operation !== body.operation) {
      throw new Error('预览范围与已选择的子案不一致，请重新预览');
    }
    batch.preview = {data,body};
    batch.page = 0;
  } catch (error) { if (current()) seriesBatchNotice(error.message); }
  finally {
    session.saving = false;
    if (current()) {
      if (batch.preview) renderSeriesBatchPreview();
      else {
        renderSeriesBatchFooter();
        $('seriesBatchReview').focus();
      }
    }
  }
}
async function confirmSeriesBatch() {
  const session = state.seriesSideSession, workspace = state.seriesWorkspace;
  const batch = session?.batch, preview = batch?.preview;
  if (!preview || session.workspace !== workspace || session.saving || !seriesBatchHasChanges(preview.data)) return;
  const current = () => state.seriesSideSession === session && state.seriesWorkspace === workspace;
  session.saving = true;
  seriesBatchNotice();
  renderSeriesBatchFooter();
  let saved = false;
  try {
    const result = await api(`/api/case-manager/series/${workspace.id}/children/bulk`,{
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({...preview.body,preview_token:preview.data.preview_token}),
    });
    if (result.ok !== true) throw new Error('服务器未确认提交结果');
    saved = true;
    if (!current()) return;
    closeSeriesSide();
    batch.ids.forEach(id=>state.seriesSelectedChildIds.delete(id));
    await reloadSeriesWorkspace();
    await refreshAll();
    toast('批量操作已完成');
  } catch (error) {
    if (saved) toast('批量操作已完成，列表未能刷新');
    else if (current()) {
      session.saving = false;
      if (error.status === 409) {
        batch.retry = false;
        editSeriesBatch();
        seriesBatchNotice(error.message || '子案信息已变化，请重新预览');
      } else {
        batch.retry = !error.status || error.status >= 500;
        seriesBatchNotice(batch.retry ? '尚未确认提交结果。可重试同一次提交。' : error.message);
      }
    }
  } finally {
    session.saving = false;
    if (current() && batch.preview) {
      renderSeriesBatchFooter();
      $('seriesBatchConfirm')?.focus();
    }
    if (saved) scheduleCaseOfflineSnapshot(true,3000);
  }
}
function seriesImportCountsText(data){const counts=data?.counts||{};return [['Excel数据行',counts.children],['识别字段列',counts.columns]].filter(([,value])=>value!==undefined&&value!==null).map(([label,value])=>`${label} ${esc(String(Number(value)||0))}`).join(' · ');}
function seriesImportRecognizedLabel(column={}){const labels={series_code:'子案编号',display_name:'子案名称',clients:'委托人',opponents:'对方当事人',case_type:'案由',case_no:'案号',court:'法院/仲裁委',current_stage:'当前阶段',latest_milestone:'最近节点',next_milestone:'下一节点',claim_totals:'请求金额',other_differences:'其他差异',case_focus:'侧重点',memo:'备忘'};const key=String(column.key||'').trim(),recognized=String(column.recognized_as||'').trim();return labels[recognized]||labels[key]||recognized||(/^[a-z][a-z0-9_]*$/i.test(key)?'自定义列':key)||'自定义列';}
function seriesImportHasStableKey(data){if(Object.prototype.hasOwnProperty.call(data||{},'has_stable_key'))return Boolean(data.has_stable_key);return (data?.columns||[]).some(column=>String(column.key||'')==='series_code'||['编号','序号','子案编号','案件编号','序列号'].includes(String(column.label||'').replace(/\s+/g,'')));}
function seriesImportCompletenessHtml(data){
  const diff=data?.diff,summary=diff?.summary||{},counts=data?.counts||{};
  const activeChildren=(state.seriesWorkspace?.children||[]).filter(item=>item.source_status!=='deleted'),hasDiff=Boolean(diff&&diff.summary),before=Number(summary.before??activeChildren.length),after=Number(summary.after??counts.children??0),added=Number(summary.added||0),updated=Number(summary.updated||0),deleted=Number(summary.deleted||0),unchanged=Number(summary.unchanged||0),columns=Number(counts.columns??data?.columns?.length??0),missingRows=data?.missing_stable_key_rows||[];
  const hasStableKey=seriesImportHasStableKey(data),balanced=hasDiff&&after===Math.max(0,before-deleted+added),hasErrors=Boolean(data?.errors?.length);
  const status=hasErrors?['danger','不可导入']:!hasDiff?['warn','待系统对比']:!balanced?['danger','行数不闭合']:deleted?['warn','需确认删除']:['ok','结构完整'];
  const check=(title,value,note,cls='')=>`<div class="series-import-check ${cls}"><strong>${title}：${value}</strong><small>${note}</small></div>`;
  const rowFormula=hasDiff?`${before} - ${deleted} + ${added} = ${after}`:`当前 ${before} 个子案 ↔ Excel ${after} 行`;
  return `<section class="series-import-completeness"><div class="series-import-completeness-head"><h3>导入完整性检查</h3><span class="series-import-status ${status[0]==='ok'?'':status[0]}">${status[1]}</span></div><div class="series-import-check-grid">${check('Excel数据行',`${after} 行`,`当前系统有 ${before} 个子案，导入后预计保留 ${Math.max(0,before-deleted+added)} 个子案`)}${check('数量核对',rowFormula,hasDiff?(balanced?'数量可以闭合：当前子案扣除删除项，再加上新增项。':'数量无法闭合，请先修正 Excel。'):'当前服务尚未返回逐行差异，暂不能判断增删。',hasDiff&&!balanced?'is-danger':!hasDiff?'is-warn':'')}${check('编号匹配',hasStableKey?'已识别编号列':'未识别编号列',hasStableKey?(missingRows.length?`第 ${missingRows.slice(0,8).join('、')} 行缺少编号，请补齐后再导入。`:'编号将用于逐行匹配、识别修改和判断删除。'):'已有子案时必须保留“编号/序号/子案编号”列。',!hasStableKey||missingRows.length?'is-danger':'')}${check('字段完整',`${columns} 列`,`下方内容预览将展示全部 ${columns} 列，可横向滚动查看。`)}</div>${hasDiff?`<p class="series-paste-help" style="margin:9px 0 0">分类合计：新增 ${added} · 修改 ${updated} · 保持不变 ${unchanged} · Excel共 ${after} 行。</p>`:''}</section>`;
}
function seriesImportDiffValue(value){const raw=String(value??'');return raw?esc(raw).replace(/\n/g,'<br>'):'<span class="before">—</span>';}
function seriesImportDiffFields(change){
  if(change.type==='deleted')return '<span class="before">整行将移入垃圾站，可从导入历史回退</span>';
  const fields=change.fields||[];
  if(!fields.length)return '<span class="before">无字段变化</span>';
  return fields.map(field=>`<div><strong>${esc(field.label||field.key)}</strong><div><span class="before">${seriesImportDiffValue(field.before)}</span><span class="arrow">→</span><span class="after">${seriesImportDiffValue(field.after)}</span></div></div>`).join('');
}
function seriesImportDiffHtml(diff){
  if(!diff)return '';
  const summary=diff.summary||{},changes=diff.changes||[];
  const stat=(label,key,cls)=>`<div class="series-import-stat ${cls}"><span>${label}</span><strong>${Number(summary[key]||0)}</strong></div>`;
  const rows=changes.map(change=>`<tr><td><span class="series-import-change-badge ${esc(change.type||'')}">${change.type==='added'?'新增':change.type==='updated'?'修改':'删除'}</span></td><td><strong>${esc(change.code||'—')}</strong><br><span class="series-paste-help">${esc(change.name||'未命名子案')}</span></td><td>${seriesImportDiffFields(change)}</td></tr>`).join('');
  return `<section class="series-detail-block"><h3>写入前差异预览</h3><div class="series-import-summary">${stat('新增行','added','added')}${stat('修改行','updated','updated')}${stat('删除行','deleted','deleted')}${stat('保持不变','unchanged','')}</div>${summary.deleted?`<div class="series-import-safety is-danger"><strong>注意：${Number(summary.deleted)} 行在 Excel 中已不存在。</strong><br>确认后将先移入案件垃圾站，不会立即物理删除；需要时可从“导入历史”一键回退。</div>`:''}${!diff.deletions_enabled?'<div class="series-import-safety"><strong>当前文件没有可识别的编号列。</strong><br>为避免误更新，已有系列要求保留“编号/序号/子案编号”列。</div>':''}${rows?`<div class="series-import-diff"><table><thead><tr><th>动作</th><th>编号 / 子案</th><th>字段变化（当前值 → 导入值）</th></tr></thead><tbody>${rows}</tbody></table></div>${diff.truncated?'<p class="series-paste-help">变化较多，仅展示前 300 条；统计数字仍为完整结果。</p>':''}`:'<p class="series-paste-help">没有检测到字段变化，确认后仍会保存一个可回退版本。</p>'}</section>`;
}
function seriesImportSampleHtml(data,compact=false){
  const samples=data?.samples||[],columns=data?.columns||[];
  if(!samples.length)return '<section class="series-detail-block"><h3>内容预览</h3><p class="series-paste-help">没有读取到有效数据行。</p></section>';
  const tableWidth=compact ? 0 : Math.max(760,62+columns.reduce((sum,column)=>sum+Math.max(120,Math.min(260,Number(column.width)||150)),0));
  const headers=columns.map(column=>`<th>${esc(column.label||column.key)}</th>`).join('');
  const rows=samples.map(row=>`<tr><td class="series-import-row-head">第 ${Number(row._row)||'—'} 行</td>${columns.map(column=>`<td>${seriesImportDiffValue(row[column.key]??'')}</td>`).join('')}</tr>`).join('');
  return `<section class="series-detail-block"><h3>内容预览（前 ${samples.length} 行 / 全部 ${columns.length} 列）</h3><div class="series-import-sample"><div class="series-import-sample-note">已读取 Excel 第 ${Number(samples[0]._row)||'—'} 至第 ${Number(samples[samples.length-1]._row)||'—'} 行；下方保留全部字段，横向滚动可查看右侧列。</div><table${compact ? '' : ` style="min-width:${tableWidth}px"`}><thead><tr><th class="series-import-row-head">Excel行</th>${headers}</tr></thead><tbody>${rows}</tbody></table></div></section>`;
}
function seriesImportHistoryOperationLabel(operation){return operation==='history_restore'?'回退前版本':'Excel 导入前版本';}
function seriesImportHistorySummary(item){const summary=item.summary||{};return `新增 ${Number(summary.added||0)} · 修改 ${Number(summary.updated||0)} · 删除 ${Number(summary.deleted||0)}${summary.restored_history_id?` · 回退版本 #${Number(summary.restored_history_id)}`:''}`;}
function seriesImportHistoryItemHtml(item,pending){
  const id=Number(item.history_id||0),confirming=pending===id;
  const action=confirming
    ? `<div class="series-import-safety is-danger" style="margin:0"><strong>确认回退到这个版本？</strong><div style="margin-top:7px;display:flex;gap:7px"><button class="btn" type="button" onclick="state.seriesHistoryPendingId=0;renderSeriesImportHistoryPanel()">取消</button><button class="btn danger" type="button" onclick="restoreSeriesImportHistory(${id})">确认回退</button></div></div>`
    : `<button class="btn" type="button" onclick="requestRestoreSeriesHistory(${id})">回退到此版本</button>`;
  return `<article class="series-import-history-item"><div class="series-import-history-item-main"><strong>#${id} · ${esc(seriesImportHistoryOperationLabel(item.operation))}</strong><span>${esc(String(item.created_at||'').replace('T',' '))}<br>${esc(seriesImportHistorySummary(item))}</span></div>${action}</article>`;
}
function renderSeriesImportHistoryPanel(){
  const data=state.seriesImportHistory||{},items=data.items||[],pending=Number(state.seriesHistoryPendingId||0);
  const body=items.length?`<div class="series-import-history-list">${items.map(item=>seriesImportHistoryItemHtml(item,pending)).join('')}</div>`:'<div class="empty">暂无 Excel 导入历史。完成一次导入后，这里会保留最多 10 个可回退版本。</div>';
  $('seriesSideBody').innerHTML=`<div class="series-import-safety"><strong>最多保留 ${Number(data.limit||10)} 个版本。</strong><br>每个版本保存导入前的子表、列设置、当事人、案号、请求项和进度节点；回退也会生成新的保护版本。</div>${body}`;
  activateSeriesLookups($('seriesSideBody'));
}
async function openSeriesImportHistory(){
  if(!requireOnlineAction())return;
  try{state.seriesHistoryPendingId=0;state.seriesImportHistory=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/history`);showSeriesSide('Excel 导入历史','最近 10 个可回退的表单版本','');renderSeriesImportHistoryPanel();}catch(e){toast(e.message);}
}
function requestRestoreSeriesHistory(historyId){state.seriesHistoryPendingId=Number(historyId||0);renderSeriesImportHistoryPanel();}
async function restoreSeriesImportHistory(historyId){
  if(!requireOnlineAction())return;
  try{await api(`/api/case-manager/series/${state.seriesWorkspace.id}/history/${Number(historyId)}/restore`,{method:'POST'});state.seriesHistoryPendingId=0;closeSeriesSide();await reloadSeriesWorkspace();await refreshAll();toast(`已回退到历史版本 #${Number(historyId)}`);}catch(e){toast(e.message);}
}
async function previewSeriesImport(file){
  if(!file)return;
  const form=new FormData();form.append('file',file);
  try{
    const data=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/import-preview`,{method:'POST',body:form});
    state.seriesImportPreview=data;
    const counts=seriesImportCountsText(data);
    let body=seriesDetailBlockHtml('识别结果',`${data.sheet?`工作表：${esc(data.sheet)}；表头位于第 ${Number(data.header_row)||'—'} 行；`:''}${esc(counts)}<div class="series-paste-help" style="margin-top:5px">数据库尚未写入，以下内容只是预览。</div>`);
    if(data.mode==='smart_table'){
      body+=seriesImportCompletenessHtml(data);
      body+=seriesImportDiffHtml(data.diff);
      body+=`<section class="series-detail-block"><h3>智能列映射</h3><div class="series-import-table-scroll"><table class="series-import-map"><thead><tr><th>原表列名</th><th>系统识别</th><th>字段性质</th></tr></thead><tbody>${(data.columns||[]).map(c=>`<tr><td>${esc(c.label)}</td><td>${esc(seriesImportRecognizedLabel(c))}</td><td>${esc(seriesColumnKindLabel(c))}</td></tr>`).join('')}</tbody></table></div><p class="series-paste-help">未识别的列会自动成为本系列的自定义列；金额列会自动纳入顶部汇总。确认导入后，主表会按这些列重新排列。</p></section>`;
      body+=seriesImportSampleHtml(data);
    }
    if(data.mode==='smart_table'&&!data.diff)body+='<div class="series-import-safety is-danger"><strong>当前服务没有返回逐行差异对比。</strong><br>为避免把整张表误写入，请刷新或重启 Stella 后重新上传；数据库尚未写入。</div>';
    if(data.errors?.length)body+=data.errors.map(e=>seriesDetailBlock(`${e.sheet} 第${e.row||'-'}行`,e.message)).join('');
    if(data.errors?.length){
      showSeriesSide('电子表格导入检查',`发现 ${data.errors.length} 个错误，数据库尚未写入`,body,'<button class="btn" onclick="closeSeriesSide()">关闭并修改文件</button>');
    }else if(data.mode==='smart_table'&&!data.diff){
      showSeriesSide('电子表格导入检查','未完成安全对比，数据库尚未写入',body,'<button class="btn" onclick="closeSeriesSide()">关闭并重新上传</button>');
    }else if(data.mode==='smart_table'){
      const deleted=Number(data.diff?.summary?.deleted||0);
      showSeriesSide('确认智能导入',deleted?`发现 ${deleted} 行将移入垃圾站，请核对后确认`:'请核对写入前差异，确认后才会更新子表',body,`<button class="btn" onclick="closeSeriesSide()">取消</button><button class="btn primary" onclick="commitSeriesImport()">${deleted?`确认导入并处理 ${deleted} 行删除`:'确认导入'}</button>`);
    }else{
      showSeriesSide('确认 Excel 导入','标准六表工作簿检查通过，提交后将整批写入',body,'<button class="btn" onclick="closeSeriesSide()">取消</button><button class="btn primary" onclick="commitSeriesImport()">确认导入</button>');
    }
  }catch(e){toast(e.message);}finally{$('seriesImportFile').value='';}
}
async function commitSeriesImport(){try{const result=await api(`/api/case-manager/series/${state.seriesWorkspace.id}/import-commit`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({preview_id:state.seriesImportPreview.preview_id})});closeSeriesSide();await reloadSeriesWorkspace();await refreshAll();toast(`Excel 已导入；已保存导入前版本 #${Number(result.history_id||0)}`);}catch(e){toast(e.message);}}
function exportSeriesWorkbook(){if(isOfflineReadonly())return requireOnlineAction();ApexDownloads.downloadURL(`/api/case-manager/series/${state.seriesWorkspace.id}/export`,'',{category:'case',source:'系列案件'});}
function archiveSeries(){
  const series = state.seriesWorkspace;
  const id = Number(series?.id);
  if (!id || !requireOnlineAction()) return;
  openCaseActionDialog('series_archive', [id],
    `确认将「${series.title || '系列案件'}」结案并归档？仍在办的子案也将一并结案归档。`);
}
async function openSeriesForArchive(seriesId){ await openSeriesWorkspace(seriesId); if(state.seriesWorkspace?.id===seriesId) await archiveSeries(); }
async function deleteSeries(seriesId){openCaseActionDialog('series_delete',[Number(seriesId)],'确定删除该系列及全部子案？删除后进入垃圾站并保留原状态。');}
