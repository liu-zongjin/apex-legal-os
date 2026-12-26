// The creation draft and all pending previews belong to one opening of this workspace.
function openNewSeries() {
  if (!requireOnlineAction()) return;
  clearSeriesHash();
  state.seriesWorkspaceLoadCounter = (state.seriesWorkspaceLoadCounter || 0) + 1;
  state.seriesWorkspace = {creating:true, file:null, submitting:false};
  showSeriesWorkspace();
  $('seriesWorkspaceNav').hidden = true;
  $('seriesWorkspaceTitle').textContent = '新增系列案件';
  $('seriesWorkspaceSubtitle').textContent = '填写系列名称即可创建，其余信息可随时补充。';
  $('seriesWorkspaceActions').innerHTML = `
    <button class="btn series-close-btn" onclick="closeSeriesWorkspace()">取消</button>
    <button class="btn primary" id="seriesCreateButton" onclick="createSeriesFromForm()">创建系列</button>`;
  const root = $('seriesWorkspaceBody');
  root.innerHTML = seriesCreateFormHtml();
  root.scrollTop = 0;
  activateSeriesLookups(root);
  root.querySelectorAll('.series-create-extra > details').forEach(section=>{
    section.addEventListener('toggle',()=>{
      if (section.open) return updateContactScrollHints(section);
      const fields = section.querySelectorAll('input[name],input[data-public-claim-field],textarea');
      const filled = [...fields].some(input=>input.value.trim() && input.dataset.publicClaimField!=='currency');
      section.querySelector('summary small').textContent = filled ? '已填写' : '';
    });
  });
  notifySeriesWorkspaceContext();
  if (matchMedia('(pointer:fine)').matches) $('seriesFormTitle').focus({preventScroll:true});
}

function seriesCreatePartyRow(id, group, selector, party) {
  return `<div class="series-create-party" data-series-party-row>
    <div class="series-create-row">${selector}
      <button type="button" class="series-create-remove" aria-label="移除当事人" title="移除当事人"
        onclick="this.closest('[data-series-party-row]').remove()">${seriesIcon('trash')}</button>
    </div>
    <div class="series-form-grid">
      <div class="full"><label for="${id}Name">当事人名称</label>
        ${seriesLookupInput(id+'Name',party.name,group==='client'?'clients':'opponents','搜索已有档案，或直接输入新名称')}</div>
      <div><label for="${id}Role">诉讼地位</label>${seriesLookupInput(id+'Role',party.role,'party_roles','选择或输入诉讼地位')}</div>
      <div><label for="${id}Code">证件号码或统一社会信用代码</label>
        <input class="input" id="${id}Code" data-party-code value="${esc(party.credit_code||'')}" placeholder="选择档案后可自动填入"></div>
    </div>
  </div>`;
}

function seriesCreateSection(icon, title, contents) {
  return `<details class="series-create-section">
    <summary>${caseDetailIcon(icon)}<span>${title}</span><small></small>${seriesIcon('down')}</summary>
    <div class="series-form-grid"><div class="full">${contents}</div></div>
  </details>`;
}

function seriesCreateFormHtml() {
  return `<div class="series-form-notice" id="seriesFormNotice" role="alert"></div>
  <div class="series-create" id="seriesCreateForm" oninput="clearSeriesCreateNotice()">
    <div class="series-create-main">
      <section class="series-create-card series-create-basic">
        <h2>${caseDetailIcon('folder')}系列信息</h2>
        <div class="series-form-grid">
          <div class="full">
            <label for="seriesFormTitle">系列案件名称 <span class="series-create-required">必填</span></label>
            <input class="input" id="seriesFormTitle" required autocomplete="off" placeholder="如锦园项目商品房买卖合同系列纠纷">
          </div>
          <div><label for="seriesFormCaseType">案由</label>${seriesLookupInput('seriesFormCaseType','','case_types','选择或搜索案由')}</div>
          <div><label for="seriesFormStage">系列阶段</label>${seriesLookupInput('seriesFormStage','','stages','系列阶段')}</div>
        </div>
      </section>
      <section class="series-create-card series-create-parties">
        <div class="series-create-row">
          <h2>${caseDetailIcon('parties')}共同当事人</h2>
          <button type="button" class="series-create-add" onclick="addSeriesPartyRow('seriesCreateParties');
            $('seriesCreateParties').lastElementChild.querySelector('[data-series-lookup]').focus()">${seriesIcon('add')}添加当事人</button>
        </div>
        <div id="seriesCreateParties">${seriesPartyRowHtml({party_group:'client'},'seriesCreateParties')}</div>
      </section>
      <section class="series-create-card series-create-extra" aria-label="其他共同信息">
        ${seriesCreateSection('notes','共同案情与合同条款',`<label for="seriesFormFacts">共同基本案情</label>
          <textarea class="input" id="seriesFormFacts" placeholder="各子案共有的交易背景、履约情况和争议焦点"></textarea>
          <label for="seriesFormContract">共同合同条款</label>
          <textarea class="input" id="seriesFormContract" placeholder="粘贴各子案适用的合同条款"></textarea>`)}
        ${seriesCreateSection('ledger','共同诉讼或仲裁请求',seriesPublicClaimEditorHtml([]))}
        ${seriesCreateSection('contacts','共同联系人与备忘',contactEditorHtml({}, {includeDisplayColumns:false,publicEditor:true}))}
      </section>
    </div>
    <aside class="series-create-tools" aria-label="添加子案">
      <section class="series-create-card series-create-intake">
        <div class="series-intake-art" aria-hidden="true"><i></i><b></b><span>${seriesIcon('ai')}</span></div>
        <h2>AI 快捷收案</h2>
        <p>选择通知书或传票，提取案号与当事人。核对后再生成子案。</p>
        <label class="series-create-row">
          <span>创建后打开 AI 快捷收案</span>
          <input type="checkbox" role="switch" id="seriesCreateIntake" onchange="syncSeriesCreateButton()">
        </label>
      </section>
      <section class="series-create-card series-create-batch">
        <div class="series-create-row"><h2>${seriesIcon('children')}首批子案</h2><span id="seriesCreateCount" aria-live="polite">可选</span></div>
        <p>已有子案清单时，可与系列一起创建。</p>
        <input type="file" id="seriesInitialImportFile" accept=".xlsx" hidden
          onchange="previewInitialSeriesImport(this.files[0]);this.value=''">
        <button class="series-intake-drop" type="button" id="seriesCreateExcel" onclick="$('seriesInitialImportFile').click()"
          ondragover="event.preventDefault();this.classList.add('dragging')" ondragleave="this.classList.remove('dragging')"
          ondrop="event.preventDefault();this.classList.remove('dragging');previewInitialSeriesImport(event.dataTransfer.files[0],event.dataTransfer.files.length)">
          <span>${seriesIcon('upload')}</span><strong>选择或拖入 Excel 表格</strong>
          <small>支持 .xlsx，自动识别表头和金额列</small>
        </button>
        <div id="seriesInitialImportPreview" aria-live="polite"></div>
        <details class="series-create-section" id="seriesCreatePaste">
          <summary>${caseDetailIcon('memo')}<span>从表格粘贴子案</span>${seriesIcon('down')}</summary>
          <p id="seriesCreateOrder">按以下列顺序粘贴数据行，不含表头。编号可留空，多名当事人用顿号分隔。</p>
          <ol>${['编号','子案名称','阶段','委托人','对方','案号','受理机构','侧重点','备忘'].map(name=>`<li>${name}</li>`).join('')}</ol>
          <textarea class="input" id="seriesFormChildren" rows="4" aria-label="粘贴子案" aria-describedby="seriesCreateOrder"
            placeholder="从 Excel 复制后粘贴到这里" oninput="syncSeriesCreateChildren()"></textarea>
          <p id="seriesCreatePasteStatus" aria-live="polite"></p>
        </details>
      </section>
    </aside>
  </div>`;
}

function parseSeriesCreateChildren(text, preview) {
  const children = [];
  const used = new Set(preview?.series_codes || preview?.samples?.map(row=>row.series_code));
  const rows = text.split(/\r?\n/).map((line,i)=>({line:i+1, cols:line.split('\t').map(v=>v.trim())}))
    .filter(row=>row.cols.some(Boolean));
  if (rows.length && !preview?.series_codes && preview?.counts?.children > preview?.samples?.length) {
    return {error:'当前服务只能核对前几行编号。请重启 Stella 后混合导入，或将子案合并到一份表格。'};
  }
  // Reserve explicit codes before numbering blank cells, even when the explicit row comes last.
  for (const {line,cols} of rows) {
    const code = cols[0];
    if (!cols[1]) return {error:`第 ${line} 行缺少子案名称，请将名称放在第 2 列。`};
    if (cols.slice(9).some(Boolean)) return {error:`第 ${line} 行超过 9 列，请检查列顺序或上传 Excel。`};
    if (code && used.has(code)) return {error:`第 ${line} 行编号“${code}”重复，请修改或留空。`};
    if (code) used.add(code);
  }
  let next = 1;
  for (const {cols} of rows) {
    let code = cols[0];
    if (!code) {
      do { code = String(next++).padStart(3,'0'); } while (used.has(code));
      used.add(code);
    }
    const people = (value,party_group,role) => (value||'').split(/[、,，]/).map(v=>v.trim())
      .filter(Boolean).map(name=>({name,party_group,role}));
    children.push({
      series_code:code, display_name:cols[1], current_stage:cols[2]||'',
      parties:[...people(cols[3],'client','委托人'),...people(cols[4],'other','对方当事人')],
      case_numbers:cols[5]||cols[6] ? [{case_no:cols[5]||'',court:cols[6]||''}] : [],
      case_focus:cols[7]||'', memo:cols[8]||''
    });
  }
  return {children};
}

function syncSeriesCreateChildren() {
  const file = state.seriesWorkspace.file;
  const result = parseSeriesCreateChildren($('seriesFormChildren').value,file?.preview);
  const pasted = result.children?.length || 0;
  const count = pasted + Number(file?.preview?.counts?.children || 0);
  const status = $('seriesCreatePasteStatus');
  status.textContent = result.error || (pasted ? `已识别 ${pasted} 个子案` : '');
  status.classList.toggle('series-create-error',!!result.error);
  $('seriesFormChildren').setAttribute('aria-invalid',String(!!result.error));
  $('seriesCreateCount').textContent = file?.loading ? '正在读取…' : (file?.error || result.error)
    ? '待修正' : count ? `将创建 ${count} 个子案` : '可选';
  return result;
}

function renderInitialSeriesImportPreview() {
  const file = state.seriesWorkspace.file;
  const host = $('seriesInitialImportPreview');
  clearSeriesCreateNotice();
  syncSeriesCreateButton();
  syncSeriesCreateChildren();
  if (!file) { host.innerHTML = ''; return; }
  const data = file.preview;
  const amounts = data?.columns.filter(c=>c.semantic_type==='amount').map(c=>esc(c.label)) || [];
  host.innerHTML = `<div class="series-create-row">
    <strong title="${esc(file.name)}">${esc(file.name)}</strong>
    <button class="series-create-remove" type="button" aria-label="移除该文件" title="移除该文件"
      onclick="state.seriesWorkspace.file=null;renderInitialSeriesImportPreview();$('seriesCreateExcel').focus()">${seriesIcon('trash')}</button>
    </div>
    ${file.error ? `<p class="series-create-error">${esc(file.error)}</p>` : ''}
    ${data ? `<p>${esc(data.sheet)} · ${Number(data.counts.children)} 个子案 · ${Number(data.counts.columns)} 列</p>
      ${amounts.length ? `<p>金额汇总列　${amounts.join('、')}</p>` : ''}
      ${data.samples.length ? seriesImportSampleHtml(data,true) : ''}` : ''}`;
}

async function previewInitialSeriesImport(file, count=1) {
  const draft = state.seriesWorkspace;
  if (!draft?.creating || draft.submitting || !file) return;
  const current = draft.file = {name:file.name,loading:true};
  renderInitialSeriesImportPreview();
  try {
    if (count!==1 || !/\.xlsx$/i.test(file.name)) throw new Error('请一次选择一份 .xlsx 表格。');
    const form = new FormData();
    form.append('file',file);
    const data = await api('/api/case-manager/series-create/import-preview',{method:'POST',body:form});
    current.preview = data;
    current.error = data.errors?.map(e=>(e.row ? `第 ${e.row} 行 ` : '') + (e.message||e)).join('、')
      || (!data.counts?.children ? '未读到子案，请检查表头和数据行。' : '');
  } catch (e) {
    current.error = e.message || '表格读取失败，请重新选择文件。';
  } finally {
    current.loading = false;
    if (state.seriesWorkspace===draft && draft.file===current) renderInitialSeriesImportPreview();
  }
}

function syncSeriesCreateButton() {
  const {submitting,file} = state.seriesWorkspace;
  const button = $('seriesCreateButton');
  button.disabled = submitting || !!file?.loading;
  button.textContent = submitting ? '正在创建…' : file?.loading ? '读取表格中…'
    : $('seriesCreateIntake').checked ? '创建并收案' : '创建系列';
  $('seriesWorkspaceActions').querySelector('.series-close-btn').disabled = submitting;
  $('seriesCreateForm').inert = submitting;
}

function clearSeriesCreateNotice() {
  $('seriesFormNotice').classList.remove('show');
  $('seriesFormTitle').removeAttribute('aria-invalid');
}

function seriesCreateError(message, input) {
  const notice = $('seriesFormNotice');
  notice.textContent = message;
  notice.classList.add('show');
  for (let el=input; el; el=el.parentElement) {
    if (el.tagName==='DETAILS') el.open = true;
  }
  input?.focus({preventScroll:true});
  if (input && input!==$('seriesFormTitle')) input.scrollIntoView({block:'center'});
  else $('seriesWorkspaceBody').scrollTop = 0;
  if (input===$('seriesFormTitle')) input.setAttribute('aria-invalid','true');
}

async function createSeriesFromForm() {
  const draft = state.seriesWorkspace;
  if (!draft?.creating || draft.submitting || draft.file?.loading) return;
  clearSeriesCreateNotice();
  const title = $('seriesFormTitle').value.trim();
  if (!title) return seriesCreateError('请填写系列案件名称。',$('seriesFormTitle'));
  if (draft.file?.error) return seriesCreateError('请修正或移除首批子案表格。',$('seriesCreateExcel'));
  const {children,error} = syncSeriesCreateChildren();
  if (error) return seriesCreateError(error,$('seriesFormChildren'));
  for (const row of $('seriesCreateParties').children) {
    const name = row.querySelector('[data-series-lookup="clients"],[data-series-lookup="opponents"]');
    if (!name.value.trim() && (row.querySelector('[data-party-code]').value.trim() || row.querySelector('[data-series-lookup="party_roles"]').value.trim()))
      return seriesCreateError('请补充当事人名称，或移除这一行。',name);
  }
  if ($('seriesPublicClaimPaste').value.trim())
    return seriesCreateError('还有未添加的共同请求，请先点击「添加粘贴的请求」或清空粘贴框。',$('seriesPublicClaimPaste'));
  const pendingContact = $('seriesCreateForm').querySelector('[data-contact-smart-input]');
  if (pendingContact?.value.trim())
    return seriesCreateError('还有未整理的联系人信息，请先添加到联系人表格或清空输入框。',pendingContact);
  const contacts = collectSeriesPublicContactFields($('seriesCreateForm'));
  const intake = $('seriesCreateIntake').checked;
  const body = {
    title, case_type:$('seriesFormCaseType').value.trim(), current_stage:$('seriesFormStage').value.trim(),
    ...contacts, profile:{common_facts:$('seriesFormFacts').value.trim(), common_contract_terms:$('seriesFormContract').value.trim(), series_memo:contacts.memo},
    parties:collectSeriesPartyEditor('seriesCreateParties').map(p=>({...p,role:p.role || (p.party_group==='client' ? '委托人' : '对方当事人')})),
    common_claims:collectSeriesPublicClaims(), children, initial_import_preview_id:draft.file?.preview?.preview_id || ''
  };
  draft.submitting = true;
  syncSeriesCreateButton();
  let data;
  try {
    data = await api('/api/case-manager/series',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  } catch (e) {
    if (state.seriesWorkspace!==draft) return;
    draft.submitting = false;
    syncSeriesCreateButton();
    const message = e.message || '系列案件创建失败，请稍后重试。';
    return seriesCreateError(message,/同名|系列案件名称/.test(message) ? $('seriesFormTitle') : null);
  }
  // Once the POST succeeded a refresh failure must never offer to submit the draft again.
  toast('系列案件已创建');
  try { await refreshAll(); } catch { toast('系列已创建，案件列表稍后可刷新。'); }
  if (state.seriesWorkspace!==draft) return;
  await openSeriesWorkspace(data.id, intake ? 'overview' : undefined);
  if (intake && Number(state.seriesWorkspace?.id)===Number(data.id)) openSeriesIntake();
}
