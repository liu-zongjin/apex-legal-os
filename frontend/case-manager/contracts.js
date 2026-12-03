
async function openContractWorkspace(caseId) {
  const requestSequence = ++caseDetailLoadSequence;
  try {
    const [profile, contracts, presets] = await Promise.all([
      api(`/api/case-manager/cases/${caseId}/contract-profile`),
      api(`/api/case-manager/cases/${caseId}/contracts`),
      api('/api/contract-profile-presets')
    ]);
    if (requestSequence !== caseDetailLoadSequence) return;
    const template = profile.default_template;
    profile.fee_plan = profile.fee_plan || 'fixed';
    profile.fee_config = profile.fee_config || {};
    if (['fixed', 'base_risk', 'recovery_tiered'].includes(profile.fee_plan) &&
        !profile.fee_config.base_amount && profile.fee_amount) profile.fee_config.base_amount = profile.fee_amount;
    if (profile.fee_config.payment_terms) profile.payment_terms = profile.fee_config.payment_terms;
    const context = profile.context || {};
    if (!profile.entrust_type && !profile.updated_at) profile.entrust_type = context.suggested_entrust_type || '';
    clearTimeout(state.contractWorkspace?.previewTimer);
    const workspace = state.contractWorkspace = {
      caseId, profile, context, template, contracts:contracts.items || [],
      presets:presets.items || [], presetId:null, preview:null, previewState:'pending',
      previewRevision:0, focusSection:null, feePlanDrafts:{}, overrideKeys:new Set(Object.keys(profile.custom_values || {}))
    };
    setContractTemplateOptions(workspace, profile);
    const caseData = context.case || {};
    const client = context.client || {};
    const opponents = context.opponents || {};
    const feePlans = [...(context.fee_plans || [])];
    if (profile.fee_plan === 'pure_risk' && !feePlans.some(item=>item.id==='pure_risk')) {
      feePlans.push({id:'pure_risk', label:'纯风险代理', description:'沿用本案已保存的计费方式'});
    }
    const selectedLawyers = new Set((profile.lawyers||[]).map(x=>typeof x==='string'?x:(x.name||'')));
    const lawyerOptions = [...(context.lawyers || [])];
    for (const name of selectedLawyers) {
      if (name && !lawyerOptions.some(item=>item.name===name)) lawyerOptions.push({name});
    }
    const entrustTypes = context.entrust_types || [];
    const activeEntrust = entrustTypes.find(item=>item.id===profile.entrust_type) || {};
    const selectedAuthorityLines = new Set(
      profile.updated_at ? (profile.authority_lines || []) : (activeEntrust.authority_lines || [])
    );
    const firm = context.defaults?.firm || {};
    $('drawer').classList.add('detail-mode');
    $('drawer').classList.add('contract-workspace-mode');
    $('drawer').classList.remove('edit-wide');
    $('drawerTitle').textContent = '生成委托代理合同';
    $('drawerHeadActions').innerHTML = `
      <button class="btn" type="button" onclick="openCaseAuthorizationTool('power-attorney')">授权委托书</button>
      <button class="btn" type="button" onclick="openCaseAuthorizationTool('suohan')">所函</button>
      <button class="btn" type="button" onclick="openCaseAuthorizationTool('rep-identity-cert')">法定代表人证明书</button>`;
    notifyCaseManagerContext(
      caseData.title || '当前案件',
      '委托合同及授权',
      { id: caseId, title: caseData.title }
    );
    $('drawerBody').innerHTML = `<div class="contract-builder">
      <div class="contract-editor">
        <section class="contract-card">
          <div class="contract-card-head"><div><h3>合同方案库</h3><span>复用已保存的收费、代理和条款设置</span></div></div>
          <div class="contract-preset-bar">
            <div><label for="contractPresetSelect">已有方案</label><select id="contractPresetSelect"><option value="">选择已保存方案</option>${workspace.presets.map(item=>`<option value="${Number(item.id)}">${esc(item.name)}</option>`).join('')}</select></div>
            <button class="btn" id="contractApplyPreset" type="button" onclick="applyContractPreset()">套用</button>
            <div><label for="contractPresetName">当前方案名称</label><input class="input" id="contractPresetName" value="${esc(`${caseData.title||'委托代理合同'}方案`)}"></div>
            <button class="btn" id="contractSavePreset" type="button" onclick="saveCurrentContractPreset()">存入方案库</button>
          </div>
        </section>
        <section class="contract-card" data-preview-section="case">
          <div class="contract-card-head"><div><h3>合同首部与案件资料</h3><span>修改仅用于本案合同</span></div><button class="btn" type="button" id="contractResetCaseNumber" ${workspace.overrideKeys.has('case.number') ? '' : 'hidden'} onclick="resetContractCaseNumber()">恢复自动案号</button></div>
          <div class="contract-form-grid">
            <div class="contract-auto-item"><small>案件名称</small><strong data-contract-value="case.title">${esc(caseData.title || '尚未填写')}</strong></div>
            <div data-preview-section="case-number"><label for="contractCaseNumber">案号</label><input class="input" id="contractCaseNumber" data-contract-override="case.number" value="${esc(profile.custom_values?.['case.number'] ?? caseData.number ?? '')}" placeholder="自动带入当前阶段案号，可修改" oninput="contractOverrideChanged(this)"></div>
            ${context.clients?.length ? context.clients.map(item=>contractClientFieldsMarkup(item, profile)).join('') : contractClientFieldsMarkup(client, profile)}
          </div>
          <p class="contract-source-note">案件名称、委托人、对方当事人及案由取自案件信息。</p>
        </section>
        <section class="contract-card" data-preview-section="background">
          <div class="contract-card-head"><div><h3>合同订立背景</h3><span>对应“甲方因……聘请乙方律师作为……”</span></div></div>
          <div class="contract-form-grid">
            <div data-preview-section="background"><label>代理阶段</label>${ApexCaseStagePicker.markup(profile.representation_stage||activeEntrust.stage||caseData.stage||'', 'id="contractStage" aria-label="代理阶段" onchange="contractFormChanged()"')}</div>
            <div class="wide" data-preview-section="background"><label>合同背景中的纠纷／事项（“甲方因 XXX”）</label><input class="input" id="contractBackgroundMatter" value="${esc(profile.background_matter || contractDefaultBackgroundMatter(caseData.type, profile.matter_kind))}" placeholder="例如：建设工程施工合同纠纷一案" oninput="contractFormChanged()"></div>
            <div data-preview-section="background"><label>合同背景中的代理阶段（“作为 XXX 阶段”）</label>${ApexCaseStagePicker.markup(profile.background_stage||profile.representation_stage||caseData.stage||'', 'id="contractBackgroundStage" aria-label="合同背景中的代理阶段" onchange="contractFormChanged()"')}</div>
          </div>
        </section>
        <section class="contract-card" data-preview-section="matter">
          <div class="contract-card-head"><div><h3>委托代理事项</h3></div></div>
          <div class="contract-auto-grid" style="margin-bottom:10px">
            <div class="contract-auto-item"><small>1. 对方当事人</small><strong data-contract-value="opponents.names">${esc(opponents.names || '尚未填写')}</strong></div>
            <div class="contract-auto-item"><small>2. 案由</small><strong data-contract-value="case.type">${esc(caseData.type || '尚未填写')}</strong></div>
          </div>
          <div class="contract-form-grid">
            <div data-preview-section="matter-scope"><label>委托身份／程序</label><select id="contractEntrustType" onchange="contractEntrustTypeChanged()"><option value="">请选择委托身份</option>${entrustTypes.map(item=>`<option value="${esc(item.id)}" ${profile.entrust_type===item.id?'selected':''}>${esc(item.label)}</option>`).join('')}</select></div>
            <div data-preview-section="matter"><label>固定条款选择</label><select id="contractMatterKind" onchange="contractMatterKindChanged()"><option value="case" ${(profile.matter_kind||'case')==='case'?'selected':''}>案件</option><option value="matter" ${profile.matter_kind==='matter'?'selected':''}>事项</option></select></div>
            <div data-preview-section="matter-court"><label for="contractCourt">3. 审判／仲裁机构</label><input class="input" id="contractCourt" data-apex-tribunal data-contract-override="case.court" autocomplete="off" value="${esc(profile.custom_values?.['case.court'] ?? caseData.court ?? '')}" placeholder="从本案案号与机构库选择" oninput="contractOverrideChanged(this)"></div>
            <div data-preview-section="matter-subject"><label>4. 争议标的额</label><input class="input" id="contractSubjectAmount" value="${esc(profile.subject_amount||'')}" placeholder="例如：人民币500万元" oninput="contractFormChanged()"></div>
          </div>
          <div class="contract-form-grid" style="margin-top:10px"><div class="wide" data-preview-section="matter-scope"><label for="contractScope">具体委托代理事项</label><textarea id="contractScope" rows="2" placeholder="选择委托身份后自动生成，也可补充特别限制" oninput="contractFormChanged()">${esc(profile.updated_at ? (profile.engagement_scope ?? '') : (profile.engagement_scope || activeEntrust.matter || ''))}</textarea></div></div>
        </section>
        <section class="contract-card" data-preview-section="authority">
          <div class="contract-card-head"><div><h3>委托代理权限</h3><span>与授权委托书生成器共用权限选项</span></div></div>
          <div class="contract-permissions" id="contractAuthorityLines" data-preview-section="authority">${[...new Set([...(activeEntrust.authority_lines||[]), ...selectedAuthorityLines])].map(line=>`<label class="contract-permission"><input type="checkbox" name="contractAuthorityLine" value="${esc(line)}" ${selectedAuthorityLines.has(line)?'checked':''} onchange="contractAuthorityChanged()"><span>${esc(line)}</span></label>`).join('')}</div>
        </section>
        <section class="contract-card" data-preview-section="lawyer">
          <div class="contract-card-head"><div><h3>代理律师</h3></div></div>
          <div data-preview-section="lawyer"><label>代理律师（与授权委托书共用律师库）</label><div class="contract-permissions" id="contractLawyerOptions">${lawyerOptions.map(item=>`<label class="contract-permission"><input type="checkbox" name="contractLawyer" value="${esc(item.name)}" ${selectedLawyers.has(item.name)?'checked':''} onchange="contractFormChanged()"><span>${esc(item.name)}${item.phone?` · ${esc(item.phone)}`:''}</span></label>`).join('')}</div>
            <div class="contract-lawyer-add"><input class="input" id="newContractLawyerName" aria-label="新增律师姓名" placeholder="新增律师姓名"><input class="input" id="newContractLawyerPhone" aria-label="联系电话" placeholder="联系电话"><button class="btn" id="contractAddLawyer" type="button" onclick="addContractLawyer()">添加并同步律师库</button></div>
          </div>
        </section>
        <section class="contract-card" data-preview-section="fee">
          <div class="contract-card-head"><div><h3>律师代理费</h3><span id="contractFeeMappingNote"></span></div><button class="btn" type="button" onclick="contractFocusSection('fee', true)">定位收费条款</button></div>
          <div class="fee-plan-grid">${feePlans.map(item=>`<label class="fee-plan"><input type="radio" name="contractFeePlan" value="${esc(item.id)}" ${profile.fee_plan===item.id?'checked':''} onchange="contractFeePlanChanged()"><strong>${esc(item.label)}</strong><span>${esc(item.description)}</span></label>`).join('')}</div>
          <div id="contractFeeFields" style="margin-top:12px"></div>
          <div id="contractPaymentTermsHolder"></div>
        </section>
        <section class="contract-card" data-preview-section="sign">
          <div class="contract-card-head"><div><h3>合同生效与签署</h3></div></div>
          <div class="contract-form-grid">
            <div><label>签署日期</label><input class="input" type="date" id="contractSignDate" value="${esc(profile.sign_date||'')}" oninput="contractFormChanged()"></div>
            <div><label>合同份数</label><input class="input" id="contractCopies" value="${esc(profile.contract_copies||'3')}" oninput="contractFormChanged()"></div>
          </div>
          <p class="contract-source-note" id="contractFirmSummary"></p>
          <div id="contractHistory">${contractHistoryMarkup(workspace.contracts)}</div>
        </section>
      </div>
      <aside class="contract-preview-pane">
        <div class="contract-preview-toolbar">
          <div><strong>合同预览</strong><span class="contract-template-name" id="contractTemplateName"></span></div>
          <div class="contract-preview-actions">
            <details class="contract-template-picker"><summary class="btn">选用模板</summary><div id="contractTemplateChoices" class="contract-template-choices"></div></details>
            <button class="btn" type="button" onclick="openContractTemplateSettings()">上传与管理模板</button>
            <button class="btn" id="contractPagination" type="button" onclick="toggleContractPagination()" hidden>核对 Word 分页</button>
          </div>
        </div>
        <div class="contract-preview-status" id="contractPreviewStatus" role="status"></div>
        <div class="contract-paper" id="contractLivePreview"><div class="contract-preview-loading">正在生成合同预览…</div></div>
      </aside>
    </div>`;
    const editor = $('drawerBody').querySelector('.contract-editor');
    const focusEditedField = event => {
      const section = event.target.closest('[data-preview-section]')?.dataset.previewSection;
      if (section && (event.type === 'change' || workspace.focusSection !== section)) contractFocusSection(section);
      if (section && event.type === 'input' && !event.isComposing && !workspace.composing) {
        patchContractPreviewText(workspace, event.target, section);
      }
    };
    for (const event of ['focusin', 'input', 'change']) editor.addEventListener(event, focusEditedField);
    editor.addEventListener('compositionstart', () => { workspace.composing = true; });
    editor.addEventListener('compositionend', event => {
      workspace.composing = false;
      if (workspace.previewState !== 'pending') return;
      const section = event.target.closest('[data-preview-section]')?.dataset.previewSection;
      if (section) patchContractPreviewText(workspace, event.target, section);
      updateContractLivePreview(true);
    });
    renderContractFeeFields();
    renderContractSettingsSummary(workspace, firm);
    renderContractFooter();
    $('drawerMask').classList.add('show');
    $('drawer').classList.add('show');
    updateContractLivePreview(true);
    return workspace;
  } catch (e) {
    if (requestSequence === caseDetailLoadSequence) toast(e.message || '合同生成器加载失败');
  }
}

function openContractTemplateSettings() {
  if (window.parent !== window) {
    window.parent.postMessage({type:'apex:open-contract-template-settings'}, location.origin);
  } else {
    window.open('/?settings=contract-template', '_blank', 'noopener');
  }
}

const contractTemplateChoiceKey = 'template.selection';

function setContractTemplateOptions(workspace, profile) {
  workspace.defaultTemplate = profile.default_template;
  workspace.templates = profile.available_templates || [];
  const saved = workspace.profile.custom_values?.[contractTemplateChoiceKey];
  workspace.template = workspace.templates.find(item => String(item.id) === saved) || workspace.defaultTemplate;
  if (saved && String(workspace.template?.id) !== saved) {
    delete workspace.profile.custom_values[contractTemplateChoiceKey];
    if (isContractWorkspaceActive(workspace)) toast('本案模板已不可用，已切回默认模板');
  }
}

function chooseContractTemplate(id) {
  const workspace = state.contractWorkspace;
  if (!isContractWorkspaceActive(workspace) || workspace.writeInProgress) return;
  const custom = workspace.profile.custom_values ||= {};
  const template = workspace.templates.find(item => item.id === id);
  if (template) custom[contractTemplateChoiceKey] = String(id);
  else delete custom[contractTemplateChoiceKey];
  workspace.template = template || workspace.defaultTemplate;
  const picker = $('contractTemplateChoices').closest('details');
  picker.open = false;
  renderContractSettingsSummary(workspace, workspace.context.defaults?.firm || {});
  picker.querySelector('summary').focus();
  updateContractLivePreview(true);
}

function renderContractSettingsSummary(workspace, firm) {
  const template = workspace.template;
  const templateName = $('contractTemplateName');
  templateName.textContent = template?.name || '默认委托代理合同';
  templateName.title = templateName.textContent;
  const chosen = workspace.profile.custom_values?.[contractTemplateChoiceKey] || '';
  const option = (id, label) => `<button type="button" aria-pressed="${String(id || '') === chosen}" onclick="chooseContractTemplate(${id})">${esc(label)}</button>`;
  const choices = $('contractTemplateChoices');
  choices.innerHTML = option(0, `使用默认模板 · ${workspace.defaultTemplate?.name || '内置模板'}`) + workspace.templates.map(item =>
    option(Number(item.id), `${item.name}${item.version > 1 && item.kind === 'custom' ? `（第 ${item.version} 版）` : ''}`)
  ).join('');
  choices.closest('details').addEventListener('keydown', closeContractTemplateMenu);
  $('contractFirmSummary').textContent = ['律所资料来自设置', firm.name || '待填写律所名称', firm.has_logo ? '已配置 Logo' : ''].filter(Boolean).join(' · ');
  const fields = template?.fields || [];
  const isCustom = template?.kind === 'custom';
  const feeBlocks = template?.fee_blocks || [];
  const restrictFeePlans = feeBlocks.length > 0 && !template.has_generic_fee_clause;
  const feeNote = $('contractFeeMappingNote');
  feeNote.textContent = restrictFeePlans && !feeBlocks.includes(selectedContractFeePlan())
    ? '请选择此模板支持的收费方式'
    : isCustom && !feeBlocks.length && !fields.some(key=>/fee|payment|risk/.test(key))
      ? '本模板沿用原有收费文字，可在模板设置中标注收费条款' : '';
  document.querySelectorAll('input[name="contractFeePlan"]').forEach(input => {
    input.disabled = restrictFeePlans && !feeBlocks.includes(input.value);
  });
  const payment = $('contractPaymentTerms');
  const hasPayment = !isCustom || fields.some(key=>['engagement.payment_terms','engagement.fee_clause'].includes(key));
  if (hasPayment && !payment) {
    $('contractPaymentTermsHolder').innerHTML = `<div class="contract-form-grid"><div class="wide"><label for="contractPaymentTerms">付款安排</label><textarea id="contractPaymentTerms" rows="2" oninput="contractFormChanged()">${esc(workspace.profile.payment_terms || '')}</textarea></div></div>`;
  } else if (!hasPayment && payment) {
    workspace.profile.payment_terms = payment.value;
    $('contractPaymentTermsHolder').replaceChildren();
  }
}

function closeContractTemplateMenu(event) {
  if (event.key !== 'Escape') return;
  event.preventDefault();
  event.stopPropagation();
  event.currentTarget.open = false;
  event.currentTarget.querySelector('summary').focus();
}

async function refreshContractSettings() {
  const workspace = state.contractWorkspace;
  if (!isContractWorkspaceActive(workspace)) return;
  const revision = (workspace.settingsRevision || 0) + 1;
  workspace.settingsRevision = revision;
  workspace.settingsPending = true;
  updateContractLivePreview(true);
  try {
    const profile = await api(`/api/case-manager/cases/${workspace.caseId}/contract-profile`);
    if (!isContractWorkspaceActive(workspace) || workspace.settingsRevision !== revision) return;
    workspace.context.defaults = profile.context?.defaults || workspace.context.defaults;
    setContractTemplateOptions(workspace, profile);
    renderContractSettingsSummary(workspace, profile.context?.defaults?.firm || {});
  } catch (e) {
    if (isContractWorkspaceActive(workspace)) toast(e.message || '刷新合同设置失败');
  } finally {
    if (isContractWorkspaceActive(workspace) && workspace.settingsRevision === revision) {
      workspace.settingsPending = false;
      updateContractLivePreview(true);
    }
  }
}

window.addEventListener('message', event => {
  if (window.parent !== window && event.source === window.parent && event.origin === location.origin &&
      ['apex:contract-template-changed','apex:appearance-changed'].includes(event.data?.type)) refreshContractSettings();
});
window.addEventListener('storage', event => {
  if (window.parent === window && ['stella.contract-template.changed','stella.appearance.changed'].includes(event.key)) refreshContractSettings();
});

function contractHistoryMarkup(items) {
  if (!items.length) return '';
  return `<details class="contract-advanced"><summary>历史生成文件（${items.length}）</summary><ul class="contract-history">${items.map(item=>`<li>${esc(item.relative_path)} · ${esc(fmt(item.created_at))}</li>`).join('')}</ul></details>`;
}

function selectedContractFeePlan() {
  return document.querySelector('input[name="contractFeePlan"]:checked')?.value || 'fixed';
}

function legacyContractRiskMethod(plan, config) {
  return (plan === 'base_risk' || plan === 'pure_risk') ? config.risk_method || '' : '';
}

function contractRiskTierMarkup(number, tier = {}, legacy = false) {
  const range = legacy
    ? `<input class="input" data-tier-threshold value="${esc(tier.threshold??'')}" placeholder="回款金额条件" oninput="contractFormChanged()">`
    : `<input class="input" data-tier-lower value="${esc(tier.lower??'')}" placeholder="下限/万元（可空）" oninput="contractFormChanged()"><span>至</span><input class="input" data-tier-upper value="${esc(tier.upper??'')}" placeholder="上限/万元（可空）" oninput="contractFormChanged()">`;
  return `<span>第${number}档</span>${range}<span>按</span><input class="input" data-tier-rate value="${esc(tier.rate??'')}" placeholder="%" oninput="contractFormChanged()"><button class="btn" type="button" onclick="removeContractRiskTier(this)">移除</button>`;
}

function contractRiskTierEditor(tiers, legacy = false) {
  const rows = tiers.length ? tiers : [{}];
  return `<div class="wide fee-tier-editor">
    <label>分段回款风险费率（可设置一档或多档）</label>
    <div id="contractRiskTiers" ${legacy?'data-legacy-thresholds':''}>${rows.map((tier,index)=>`<div class="fee-tier-row" data-risk-tier>${contractRiskTierMarkup(index+1,tier,legacy)}</div>`).join('')}</div>
    <button class="btn" type="button" style="margin-top:8px" onclick="addContractRiskTier()">＋增加一档</button>
  </div>`;
}

function contractStageFeeRow(stage, amount = '', checked = false) {
  return `<label class="contract-stage-fee"><input type="checkbox" data-stage-fee-check data-stage="${esc(stage)}" ${checked?'checked':''} onchange="contractFormChanged()"><span>${esc(stage)}</span><input class="input" data-stage-fee-amount data-stage="${esc(stage)}" value="${esc(amount)}" placeholder="律师费/元" oninput="this.closest('label').querySelector('[data-stage-fee-check]').checked=true;contractFormChanged()"></label>`;
}

async function addContractStageFee(button) {
  const workspace = state.contractWorkspace;
  try {
    await ApexCaseStagePicker.open(button, {
      customValues: [...(state.caseStages || []), ...(workspace?.context?.stages || []).map(item => item.name || item)],
      onCustom: saveCustomCaseStage,
      onChange(value) {
        if (!value || state.contractWorkspace !== workspace) return;
        const holder = $('contractStageFees');
        if (!holder) return;
        let check = [...holder.querySelectorAll('[data-stage-fee-check]')].find(item => item.dataset.stage === value);
        if (!check) {
          holder.insertAdjacentHTML('beforeend', contractStageFeeRow(value, '', true));
          check = holder.lastElementChild?.querySelector('[data-stage-fee-check]');
        }
        if (check) check.checked = true;
        contractFormChanged();
      }
    });
  } catch (_) { toast('阶段目录暂不可用，请稍后重试'); }
}

function renderContractFeeFields() {
  const holder = $('contractFeeFields'); if (!holder) return;
  const workspace = state.contractWorkspace || {};
  const config = workspace.profile?.fee_config || {};
  const plan = selectedContractFeePlan();
  const legacyMethod = legacyContractRiskMethod(plan, config);
  let specific = '';
  if (plan === 'fixed') {
    specific = `<div><label>律师服务费（元）</label><input class="input" id="feeBaseAmount" value="${esc(config.base_amount||'')}" placeholder="例如：50000" oninput="contractFormChanged()"></div>`;
  } else if (plan === 'staged_fixed') {
    const configured = (config.stage_fees||[]).length
      ? config.stage_fees.map(item=>({stage:item.stage||item.name, amount:item.amount}))
      : [
      {stage:'一审',amount:config.first_amount||''},{stage:'二审',amount:config.second_amount||''}
    ].filter(item=>item.amount);
    const stageNames = [...new Set([
      ...configured.map(item=>item.stage),
      ...(workspace.context?.stages||[]).map(item=>item.name),
      ...(workspace.context?.entrust_types||[]).map(item=>item.stage),
      '一审','仲裁','二审','再审审查','申请再审','强制执行','执行异议','执行复议','破产程序'
    ].filter(Boolean))];
    const stageMap = new Map(configured.map(item=>[item.stage,item.amount]));
    specific = `<div class="wide"><label>选择收费阶段（仅勾选的阶段写入合同）</label>
      <div class="contract-stage-fees" id="contractStageFees">${stageNames.map(stage=>contractStageFeeRow(stage, stageMap.get(stage)??'', stageMap.has(stage))).join('')}</div>
      <button class="btn" type="button" style="margin-top:8px" onclick="addContractStageFee(this)">＋ 添加收费阶段</button>
    </div>`;
  } else if (legacyMethod) {
    const methodLabel = workspace.context?.risk_methods?.find(item=>item.id===legacyMethod)?.label || legacyMethod;
    const base = plan === 'base_risk' ? `<div><label for="feeBaseAmount">基础代理费（元）</label><input class="input" id="feeBaseAmount" value="${esc(config.base_amount??'')}" oninput="contractFormChanged()"></div>` : '';
    let fields = `<div><label for="feeRiskRate">风险代理费比例（%）</label><input class="input" id="feeRiskRate" value="${esc(config.rate??'')}" oninput="contractFormChanged()"></div>`;
    if (legacyMethod === 'success_fixed') {
      fields = `<div><label for="feeLegacySuccessCondition">约定结果</label><input class="input" id="feeLegacySuccessCondition" value="${esc(config.success_condition??'')}" oninput="contractFormChanged()"></div>
        <div><label for="feeLegacySuccessAmount">成功代理费（元）</label><input class="input" id="feeLegacySuccessAmount" value="${esc(config.success_amount??'')}" oninput="contractFormChanged()"></div>`;
    } else if (legacyMethod === 'recovery_tiered') {
      fields = contractRiskTierEditor(config.tiers || [], true);
    }
    specific = `<div class="wide">计费方式 · ${esc(methodLabel)}</div>${base}${fields}`;
  } else if (plan === 'base_risk') {
    specific = `<div><label>基础代理费（元）</label><input class="input" id="feeBaseAmount" value="${esc(config.base_amount||'')}" placeholder="例如：30000" oninput="contractFormChanged()"></div>
      <div><label>风险代理费比例（%）</label><input class="input" id="feeRiskRate" value="${esc(config.rate||'')}" placeholder="例如：20" oninput="contractFormChanged()"></div>
      <div><label>生效裁判确定甲方应当</label><input class="input" id="feeLiabilityAction" value="${esc(config.liability_action||'承担付款责任')}" oninput="contractFormChanged()"></div>
      <div><label>款项支付对象</label><input class="input" id="feePayeeName" value="${esc(config.payee_name||workspace.context?.opponents?.names||'')}" oninput="contractFormChanged()"></div>
      <div><label>对方主张金额（万元）</label><input class="input" id="feeClaimAmountWan" value="${esc(config.claim_amount_wan||'')}" oninput="contractFormChanged()"></div>
      <div><label>最终承担基准金额（万元）</label><input class="input" id="feeBaselineAmountWan" value="${esc(config.baseline_amount_wan||'')}" oninput="contractFormChanged()"></div>
      <div><label>如无需承担何种责任</label><input class="input" id="feeNoLiabilityAction" value="${esc(config.no_liability_action||'就本案争议承担付款责任')}" oninput="contractFormChanged()"></div>
      <div><label>付款责任示例</label><input class="input" id="feeLiabilityExamples" value="${esc(config.liability_examples||'本金、利息及其他费用')}" oninput="contractFormChanged()"></div>
      <div><label>无需付款时风险代理费（万元）</label><input class="input" id="feeSuccessAmountWan" value="${esc(config.success_amount_wan||'')}" oninput="contractFormChanged()"></div>`;
  } else {
    const tiers = (config.tiers||[]).length ? config.tiers : [
      {lower:'',upper:config.tier1_upper_wan||'',rate:config.tier1_rate||''},
      {lower:config.tier2_lower_wan||'',upper:config.tier2_upper_wan||'',rate:config.tier2_rate||''},
      {lower:config.tier3_lower_wan||'',upper:config.tier3_upper_wan||'',rate:config.tier3_rate||''},
      {lower:config.tier4_lower_wan||'',upper:'',rate:config.tier4_rate||''}
    ].filter(item=>item.lower||item.upper||item.rate);
    const base = plan === 'recovery_tiered' ? `<div><label>基础代理费（元）</label><input class="input" id="feeBaseAmount" value="${esc(config.base_amount||'')}" placeholder="例如：30000" oninput="contractFormChanged()"></div>` : '';
    specific = `${base}
      <div><label>全额回款判断线（万元，可不填）</label><input class="input" id="feeGuaranteeThresholdWan" value="${esc(config.guarantee_threshold_wan||'')}" oninput="contractFormChanged()"></div>
      <div><label>达到判断线的固定风险费（万元，可不填）</label><input class="input" id="feeGuaranteeFeeWan" value="${esc(config.guarantee_fee_wan||'')}" oninput="contractFormChanged()"></div>
      ${contractRiskTierEditor(tiers)}`;
  }
  holder.innerHTML = `<div class="contract-form-grid">${specific}</div>`;
}

function contractFeePlanChanged() {
  const workspace = state.contractWorkspace;
  const previous = contractFeeConfigPayload(workspace.profile.fee_plan);
  workspace.feePlanDrafts[workspace.profile.fee_plan] = previous;
  workspace.profile.fee_plan = selectedContractFeePlan();
  workspace.profile.fee_config = workspace.feePlanDrafts[workspace.profile.fee_plan] || {base_amount:previous.base_amount};
  renderContractFeeFields();
  const note = $('contractFeeMappingNote');
  if (workspace.template?.fee_blocks?.length) note.textContent = '';
  contractFocusSection('fee');
  contractFormChanged();
}

function addContractRiskTier() {
  const holder = $('contractRiskTiers'); if (!holder) return;
  const row = document.createElement('div');
  row.className = 'fee-tier-row';
  row.dataset.riskTier = '';
  const number = holder.querySelectorAll('[data-risk-tier]').length + 1;
  row.innerHTML = contractRiskTierMarkup(number, {}, holder.hasAttribute('data-legacy-thresholds'));
  holder.appendChild(row);
  row.querySelector('input')?.focus();
  contractFocusSection('fee');
}

function removeContractRiskTier(button) {
  const holder = $('contractRiskTiers');
  if (!holder || holder.querySelectorAll('[data-risk-tier]').length <= 1) {
    const row = button.closest('[data-risk-tier]');
    row?.querySelectorAll('input').forEach(input=>input.value='');
  } else button.closest('[data-risk-tier]')?.remove();
  [...holder.querySelectorAll('[data-risk-tier]')].forEach((row,index)=>{
    const label = row.querySelector('span'); if (label) label.textContent = `第${index+1}档`;
  });
  contractFormChanged();
}

async function addContractLawyer() {
  const workspace = state.contractWorkspace;
  const name = $('newContractLawyerName')?.value.trim() || '';
  const phone = $('newContractLawyerPhone')?.value.trim() || '';
  if (!name) return toast('请填写律师姓名');
  const existing = [...$('contractLawyerOptions').querySelectorAll('input')].find(input=>input.value===name);
  if (existing) {
    existing.checked = true;
    contractFormChanged();
    return toast('已选中律师库中的律师');
  }
  const button = $('contractAddLawyer');
  if (button.disabled) return;
  button.disabled = true;
  try {
    await api('/api/suohan/options', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({type:'lawyer',name,phone})});
    if (!isContractWorkspaceActive(workspace)) return;
    workspace.context.lawyers = [...(workspace.context.lawyers||[]).filter(item=>item.name!==name),{name,phone}];
    const holder = $('contractLawyerOptions');
    holder.insertAdjacentHTML('beforeend', `<label class="contract-permission"><input type="checkbox" name="contractLawyer" value="${esc(name)}" checked onchange="contractFormChanged()"><span>${esc(name)}${phone?` · ${esc(phone)}`:''}</span></label>`);
    $('newContractLawyerName').value = ''; $('newContractLawyerPhone').value = '';
    toast('律师已加入共用律师库并选中');
    contractFormChanged();
  } catch (e) { toast(e.message || '添加律师失败'); }
  finally { button.disabled = false; }
}

function openCaseAuthorizationTool(tool) {
  const caseId = Number(state.contractWorkspace?.caseId || 0);
  if (!caseId) return;
  if (window.parent && window.parent !== window) {
    window.parent.postMessage({type:'openCaseAuthorizationTool',tool,caseId}, location.origin);
  }
}

// 在主窗口新标签页打开文书合集生成工具，并携带案件 id 自动关联已录入案号。
function openCaseDocumentBundleTool(caseId) {
  const id = Number(caseId || 0);
  if (!id) return toast('请先保存案件后再打开文书合集');
  if (window.parent && window.parent !== window) {
    window.parent.postMessage({type:'openCaseAuthorizationTool',tool:'document-bundle',caseId:id}, location.origin);
    return;
  }
  location.href = `/document-bundle-generator?v=2026090402&case_id=${id}`;
}

function contractEntrustTypeChanged() {
  const workspace = state.contractWorkspace;
  if (!workspace) return;
  const typeId = $('contractEntrustType')?.value || '';
  const rule = (workspace.context?.entrust_types || []).find(item => item.id === typeId);
  if (rule) {
    const stage = $('contractStage');
    const background = $('contractBackgroundStage');
    if (background && (!background.value || background.value === stage?.value)) {
      ApexCaseStagePicker.setValue(background, rule.stage || '');
    }
    if (stage) ApexCaseStagePicker.setValue(stage, rule.stage || '');
    if ($('contractScope')) $('contractScope').value = rule.matter || '';
  }
  const holder = $('contractAuthorityLines');
  if (holder) holder.innerHTML = (rule?.authority_lines || []).map(line =>
    `<label class="contract-permission"><input type="checkbox" name="contractAuthorityLine" value="${esc(line)}" checked onchange="contractAuthorityChanged()"><span>${esc(line)}</span></label>`
  ).join('');
  contractFocusSection('matter-scope');
  contractAuthorityChanged();
}

function contractDefaultBackgroundMatter(caseType, matterKind) {
  return caseType && matterKind !== 'matter' ? `${caseType}一案` : (caseType || '');
}

function contractMatterKindChanged() {
  const workspace = state.contractWorkspace;
  if (!workspace) return;
  const background = $('contractBackgroundMatter');
  const caseType = workspace.context.case?.type;
  if (background.value === contractDefaultBackgroundMatter(caseType, workspace.profile.matter_kind)) {
    background.value = contractDefaultBackgroundMatter(caseType, $('contractMatterKind').value);
  }
  contractFormChanged();
}

function contractFeeConfigPayload(plan) {
  const saved = state.contractWorkspace.profile.fee_config || {};
  const legacyMethod = legacyContractRiskMethod(plan, saved);
  const tierRows = [...document.querySelectorAll('#contractRiskTiers [data-risk-tier]')];
  if (legacyMethod) {
    const config = {...saved};
    // Payment terms are edited through the profile input, including for legacy fees.
    delete config.payment_terms;
    if (plan === 'base_risk') config.base_amount = $('feeBaseAmount').value;
    if (legacyMethod === 'success_fixed') {
      config.success_condition = $('feeLegacySuccessCondition').value;
      config.success_amount = $('feeLegacySuccessAmount').value;
    } else if (legacyMethod === 'recovery_tiered') {
      config.tiers = tierRows.map(row=>({
        threshold:row.querySelector('[data-tier-threshold]').value,
        rate:row.querySelector('[data-tier-rate]').value
      })).filter(item=>item.threshold||item.rate);
    } else {
      config.rate = $('feeRiskRate').value;
    }
    return config;
  }
  const stageFees = [...document.querySelectorAll('[data-stage-fee-check]:checked')].map(check => {
    const stage = check.dataset.stage || '';
    const amount = document.querySelector(`[data-stage-fee-amount][data-stage="${CSS.escape(stage)}"]`)?.value || '';
    return {stage, amount};
  }).filter(item=>item.stage);
  const tiers = tierRows.map(row=>({
    lower:row.querySelector('[data-tier-lower]')?.value||'',
    upper:row.querySelector('[data-tier-upper]')?.value||'',
    rate:row.querySelector('[data-tier-rate]')?.value||''
  })).filter(item=>item.lower||item.upper||item.rate);
  const config = {
    base_amount:$('feeBaseAmount')?.value||'',
    stage_fees:stageFees,
    rate:$('feeRiskRate')?.value||'',
    liability_action:$('feeLiabilityAction')?.value||'',
    payee_name:$('feePayeeName')?.value||'',
    claim_amount_wan:$('feeClaimAmountWan')?.value||'',
    baseline_amount_wan:$('feeBaselineAmountWan')?.value||'',
    no_liability_action:$('feeNoLiabilityAction')?.value||'',
    liability_examples:$('feeLiabilityExamples')?.value||'',
    success_amount_wan:$('feeSuccessAmountWan')?.value||'',
    guarantee_threshold_wan:$('feeGuaranteeThresholdWan')?.value||'',
    guarantee_fee_wan:$('feeGuaranteeFeeWan')?.value||'',
    tiers
  };
  return config;
}

function contractClientFieldsMarkup(client, profile) {
  const id = Number(client.id) || '';
  const prefix = client.override_prefix || 'client';
  const isCompany = !client.type || client.type === '单位';
  const identityLabel = isCompany ? '统一社会信用代码' : clientIdentityLabel(client.type);
  const fields = [
    ['identity_code', 'IdentityCode', identityLabel, 'text', 'client-id'],
    ...(isCompany ? [
      ['legal_representative', 'Representative', '法定代表人', 'text', 'client-representative'],
      ['legal_representative_title', 'RepresentativeTitle', '法定代表人职务', 'text', 'client-representative-title'],
    ] : []),
    ['address', 'Address', '甲方送达地址', 'text', 'client-contact'],
    ['email', 'Email', '甲方电子邮箱', 'email', 'client-email'],
    ['contact_person', 'Contact', '甲方联系人', 'text', 'client-contact-name'],
    ['phone', 'Phone', '甲方联系电话', 'tel', 'client-phone'],
  ];
  return `<div class="wide" data-contract-client>
    <div class="contract-card-head">
      <div><span>委托人</span><div><strong>${esc(client.name || '尚未填写')}</strong></div></div>
      ${client.name && isCompany ? `<button class="btn" type="button" data-contract-company="${esc(client.name)}" onclick="importContractCompany(this)">导入工商信息</button>` : ''}
    </div>
    <div class="contract-form-grid">${fields.map(([key, suffix, label, type, section]) => {
      const name = `${prefix}.${key}`;
      const inputId = `contractClient${suffix}${id}`;
      return `<div data-preview-section="${section}"><label for="${inputId}">${label}</label>
        <input class="input" id="${inputId}" type="${type}" data-contract-override="${esc(name)}" data-client-field="${key}"
          value="${esc(profile.custom_values?.[name] ?? client[key] ?? '')}" oninput="contractOverrideChanged(this)"></div>`;
    }).join('')}</div>
  </div>`;
}

function contractOverrideInputs() {
  return $('drawerBody').querySelectorAll('[data-contract-override]');
}

function contractOverrideChanged(input) {
  const key = input.dataset.contractOverride;
  state.contractWorkspace?.overrideKeys.add(key);
  if (key === 'case.number') $('contractResetCaseNumber').hidden = false;
  contractFormChanged();
}

function resetContractCaseNumber() {
  state.contractWorkspace?.overrideKeys.delete('case.number');
  $('contractResetCaseNumber').hidden = true;
  $('contractCaseNumber').value = '';
  contractFocusSection('case-number');
  contractFormChanged();
}

async function importContractCompany(button) {
  const workspace = state.contractWorkspace;
  const name = button.dataset.contractCompany;
  if (!name || !isContractWorkspaceActive(workspace)) return;
  const clientGroup = button.closest('[data-contract-client]');
  const fields = ['identity_code', 'legal_representative', 'legal_representative_title', 'address']
    .map(key => [key, clientGroup.querySelector(`[data-client-field="${key}"]`)]);
  const initialValues = new Map(fields.map(([, input]) => [input, input?.value]));
  button.disabled = true;
  button.textContent = '正在查询…';
  try {
    const data = await api('/api/case-manager/clients/ai-lookup', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action:'profile', name}),
    });
    if (!isContractWorkspaceActive(workspace) || !button.isConnected) return;
    const normalizeName = value => String(value || '').normalize('NFKC').replace(/\s+/g, '');
    const matchedName = data.matched_name || data.name;
    if (!matchedName || normalizeName(matchedName) !== normalizeName(name)) {
      toast('工商查询未匹配委托人全称，请核对案件中的企业名称。');
      return;
    }
    const currentCode = fields[0][1]?.value.trim();
    if (currentCode && data.identity_code && normalizeName(currentCode).toUpperCase() !== normalizeName(data.identity_code).toUpperCase()) {
      toast('工商查询的信用代码与当前填写的代码不同，请核对后再导入。');
      return;
    }
    let changed = false;
    for (const [key, input] of fields) {
      const value = String(data[key] || '').trim();
      if (!input || !value || input.value !== initialValues.get(input) || (key === 'address' && input.value.trim())) continue;
      input.value = value;
      workspace.overrideKeys.add(input.dataset.contractOverride);
      changed = true;
    }
    if (!changed) return toast('未导入新字段，请核对当前资料。');
    contractFormChanged();
    toast(`已导入工商信息${data.data_source ? `（${data.data_source}）` : ''}，请核对后保存。`);
  } catch (error) {
    if (isContractWorkspaceActive(workspace)) toast(error.message || '工商信息查询失败');
  } finally {
    button.disabled = false;
    button.textContent = '导入工商信息';
  }
}

function contractAuthorityChanged() {
  state.contractWorkspace.profile.authorizations = [];
  contractFormChanged();
}

function contractProfilePayload() {
  const workspace = state.contractWorkspace;
  const lawyers = [...document.querySelectorAll('input[name="contractLawyer"]:checked')]
    .map(input => ({name:input.value}));
  const feePlan = selectedContractFeePlan();
  const feeConfig = contractFeeConfigPayload(feePlan);
  const planLabel = workspace.context?.fee_plans?.find(x=>x.id===feePlan)?.label || (feePlan==='pure_risk' ? '纯风险代理' : '');
  const customValues = {...workspace.profile.custom_values};
  for (const input of contractOverrideInputs()) {
    const key = input.dataset.contractOverride;
    if (workspace.overrideKeys.has(key)) customValues[key] = input.value.trim();
    else delete customValues[key];
  }
  return {
    lawyers,
    entrust_type:$('contractEntrustType')?.value||'',
    representation_stage:$('contractStage')?.value||'', engagement_scope:$('contractScope')?.value||'',
    background_matter:$('contractBackgroundMatter')?.value||'',
    background_stage:$('contractBackgroundStage')?.value||'',
    matter_kind:$('contractMatterKind')?.value||'case',
    fee_plan:feePlan, fee_config:feeConfig, fee_type:planLabel,
    fee_amount:feePlan==='staged_fixed'||feePlan==='pure_risk' ? '' : (feeConfig.base_amount||''),
    payment_terms:$('contractPaymentTerms')?.value ?? workspace.profile.payment_terms ?? '',
    contract_copies:$('contractCopies')?.value||'3',
    sign_date:$('contractSignDate')?.value||'', subject_amount:$('contractSubjectAmount')?.value||'',
    authority_lines:[...document.querySelectorAll('input[name="contractAuthorityLine"]:checked')].map(x=>x.value),
    authorizations:workspace.profile.authorizations || [], custom_values:customValues
  };
}

function isContractWorkspaceActive(workspace) {
  return Boolean(workspace && state.contractWorkspace === workspace && $('contractLivePreview'));
}

function contractFormChanged() {
  const workspace = state.contractWorkspace;
  if (!isContractWorkspaceActive(workspace)) return;
  workspace.profile = {...workspace.profile, ...contractProfilePayload()};
  updateContractLivePreview();
}

function contractFocusSection(section, scrollPane=false) {
  const workspace = state.contractWorkspace;
  if (!isContractWorkspaceActive(workspace) || !section) return;
  workspace.focusSection = section;
  visibleContractPreviewFrame()?.contentWindow?.postMessage(
    {type:'contract-focus', section}, location.origin
  );
  if (scrollPane && window.matchMedia('(max-width:900px)').matches) {
    $('contractLivePreview').closest('.contract-preview-pane').scrollIntoView({block:'start'});
  }
}

function visibleContractPreviewFrame() {
  return $('contractLivePreview')?.querySelector('iframe:not([hidden])');
}

function contractPreviewAnchor(frame, section) {
  return section && /^[a-z-]+$/.test(section)
    ? frame?.contentDocument?.querySelector(`[data-contract-section~="${section}"]`)
    : null;
}

const liveContractTextFields = {
  contractScope:'engagement.scope', contractSubjectAmount:'case.subject_amount',
  contractCaseNumber:'case.number', contractCourt:'case.court',
  contractClientAddress:'client.address', contractClientEmail:'client.email',
  contractClientIdentityCode:'client.identity_code', contractClientRepresentative:'client.legal_representative',
  contractClientRepresentativeTitle:'client.legal_representative_title',
  contractClientContact:'client.contact_person', contractClientPhone:'client.phone',
};

function patchContractPreviewText(workspace, input, section) {
  const key = liveContractTextFields[input.id];
  const preview = workspace.preview;
  const template = workspace.template;
  if (!key || !preview?.values || template?.kind !== 'builtin' || preview.template_id !== template.id ||
      (input.dataset.contractOverride && input.dataset.contractOverride !== key)) return;
  const frame = visibleContractPreviewFrame();
  if (frame?.dataset.paginated !== 'false') return;
  const value = input.value.trim();
  const previous = frame.contractDraftText?.[key] ?? preview.values[key];
  if (!previous || previous.length < 2 || previous === value || !value || /[\r\n]/.test(previous + value)) return;
  const anchor = contractPreviewAnchor(frame, section);
  if (!anchor) return;
  const document = anchor.ownerDocument;
  const walker = document.createTreeWalker(anchor, NodeFilter.SHOW_TEXT);
  let match;
  let offset;
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const index = node.data.indexOf(previous);
    if (index < 0) continue;
    if (match || node.data.indexOf(previous, index + 1) >= 0) return;
    match = node;
    offset = index;
  }
  if (!match) return;
  match.replaceData(offset, previous.length, value);
  (frame.contractDraftText ||= {})[key] = value;
}

function updateContractLivePreview(immediate=false) {
  const workspace = state.contractWorkspace;
  if (!isContractWorkspaceActive(workspace)) return;
  workspace.previewRevision += 1;
  workspace.paginationRequest = null;
  workspace.paginationError = '';
  returnToLiveContractPreview();
  $('contractLivePreview').querySelector('iframe[data-loading]')?.remove();
  workspace.previewState = 'pending';
  workspace.previewMessage = '正在更新合同预览…';
  if (immediate) {
    clearTimeout(workspace.previewTimer);
    workspace.previewTimer = null;
  }
  if (!workspace.previewTimer) {
    workspace.previewTimer = setTimeout(() => {
      workspace.previewTimer = null;
      generateContractLivePreview(workspace, workspace.previewRevision);
    }, immediate ? 0 : 80);
  }
  setContractFooter(workspace);
}

async function generateContractLivePreview(workspace, revision) {
  if (!isContractWorkspaceActive(workspace) || revision !== workspace.previewRevision || workspace.previewRequest ||
      workspace.settingsPending || workspace.composing ||
      workspace.writeInProgress === 'export' || workspace.writeInProgress === 'apply') return;
  const profile = contractProfilePayload();
  workspace.previewRequest = true;
  workspace.previewState = 'running';
  setContractFooter(workspace);
  try {
    const preview = await api(`/api/case-manager/cases/${workspace.caseId}/contracts/preview`, {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({profile, preview_mode:'live', supersedes_token:workspace.previewToken || ''})
    });
    if (!isContractWorkspaceActive(workspace)) return;
    workspace.previewToken = preview.preview_token;
    if (revision !== workspace.previewRevision) return;
    if (!preview.html_url || !preview.preview_token || !preview.download_url) throw new Error('预览结果不完整，请重新生成');
    showContractPreviewFrame(workspace, preview.html_url, {
      paginated: preview.renderer === 'exact',
      onReady: () => applyContractPreview(workspace, preview),
      onError: () => failContractLivePreview(workspace, '合同预览页面加载失败')
    });
  } catch (e) {
    if (isContractWorkspaceActive(workspace) && revision === workspace.previewRevision) {
      failContractLivePreview(workspace, e.message || '预览生成失败');
    }
  } finally {
    workspace.previewRequest = false;
    if (isContractWorkspaceActive(workspace)) {
      setContractFooter(workspace);
      if (revision !== workspace.previewRevision && !workspace.previewTimer) {
        generateContractLivePreview(workspace, workspace.previewRevision);
      }
    }
  }
}

function applyContractPreview(workspace, preview) {
  workspace.preview = preview;
  workspace.previewState = 'ready';
  if (preview.template_name) {
    $('contractTemplateName').textContent = preview.template_name;
    $('contractTemplateName').title = preview.template_name;
  }
  if (preview.values) {
    $('drawerBody').querySelectorAll('[data-contract-value]').forEach(node => {
      const value = preview.values[node.dataset.contractValue];
      if (typeof value === 'string') node.textContent = value || '尚未填写';
    });
    for (const input of contractOverrideInputs()) {
      const key = input.dataset.contractOverride;
      if (input !== document.activeElement && !workspace.overrideKeys.has(key) && typeof preview.values[key] === 'string') {
        input.value = preview.values[key];
      }
    }
  }
  setContractFooter(workspace);
}

function failContractLivePreview(workspace, message) {
  workspace.previewState = 'error';
  workspace.previewMessage = message;
  const notice = $('contractLivePreview').querySelector('.contract-preview-loading');
  if (notice) notice.textContent = message;
  setContractFooter(workspace);
}

function showContractPreviewFrame(workspace, url, {paginated, onReady, onError, keepLive=false}) {
  const revision = workspace.previewRevision;
  const holder = $('contractLivePreview');
  const frame = document.createElement('iframe');
  frame.className = 'contract-pdf-frame';
  frame.title = '委托代理合同预览';
  frame.dataset.paginated = String(paginated);
  frame.dataset.loading = '';
  frame.hidden = true;
  frame.style.display = 'none';
  frame.addEventListener('load', () => {
    if (!isContractWorkspaceActive(workspace) || revision !== workspace.previewRevision || !frame.isConnected) {
      frame.remove();
      return;
    }
    if (!frame.contentDocument?.querySelector(paginated ? '.contract-rendered-page' : 'main')) {
      frame.remove();
      onError();
      return;
    }
    delete frame.dataset.loading;
    const previous = visibleContractPreviewFrame();
    const scrollY = previous?.contentWindow?.scrollY;
    const sameView = previous?.dataset.paginated === frame.dataset.paginated;
    const section = workspace.focusSection;
    const keepFocusPosition = sameView && contractPreviewAnchor(previous, section)?.classList.contains('contract-focus');
    if (keepLive && previous?.dataset.paginated === 'false') {
      previous.contractScrollY = scrollY;
      previous.hidden = true;
      previous.style.display = 'none';
    } else {
      for (const child of [...holder.children]) if (child !== frame) child.remove();
    }
    frame.hidden = false;
    frame.style.display = '';
    const anchor = contractPreviewAnchor(frame, section);
    if (keepFocusPosition && anchor) anchor.classList.add('contract-focus');
    if (section && !keepFocusPosition) contractFocusSection(section);
    else if (Number.isFinite(scrollY) && sameView) frame.contentWindow?.scrollTo(0, scrollY);
    onReady();
  }, {once:true});
  frame.src = url;
  holder.append(frame);
}

function returnToLiveContractPreview() {
  const paginated = visibleContractPreviewFrame();
  const live = $('contractLivePreview')?.querySelector('iframe[data-paginated="false"]:not([data-loading])');
  if (paginated?.dataset.paginated !== 'true' || !live) return;
  paginated.remove();
  live.hidden = false;
  live.style.display = '';
  const section = state.contractWorkspace.focusSection;
  const anchor = contractPreviewAnchor(live, section);
  if (anchor && !anchor.classList.contains('contract-focus')) contractFocusSection(section);
  else if (Number.isFinite(live.contractScrollY)) live.contentWindow?.scrollTo(0, live.contractScrollY);
}

async function toggleContractPagination() {
  const workspace = state.contractWorkspace;
  if (!isContractWorkspaceActive(workspace) || workspace.previewState !== 'ready' || workspace.paginationRequest) return;
  if (visibleContractPreviewFrame()?.dataset.paginated === 'true') {
    returnToLiveContractPreview();
    setContractFooter(workspace);
    return;
  }
  const url = workspace.preview?.pagination_url;
  if (!url) return;
  const request = {};
  workspace.paginationRequest = request;
  workspace.paginationError = '';
  setContractFooter(workspace);
  const isCurrent = () => isContractWorkspaceActive(workspace) && workspace.paginationRequest === request;
  const settle = (message='') => {
    if (!isCurrent()) return;
    workspace.paginationRequest = null;
    workspace.paginationError = message;
    setContractFooter(workspace);
  };
  try {
    const pages = await api(url, {method:'POST'});
    if (!isCurrent()) return;
    if (!pages.html_url) throw new Error('Word 分页预览结果不完整');
    showContractPreviewFrame(workspace, pages.html_url, {
      paginated:true, keepLive:true, onReady: () => settle(),
      onError: () => settle('Word 分页页面加载失败')
    });
  } catch (e) {
    settle(e.message || '暂时无法生成 Word 分页');
  }
}

function renderContractFooter() {
  $('drawerFoot').innerHTML = `<span class="contract-footer-hint" id="contractFooterHint"></span>
    <button class="btn" type="button" onclick="returnToContractCase()">返回案件</button>
    <button class="btn" id="contractSave" type="button" onclick="saveContractProfile()">保存本案合同</button>
    <button class="btn" id="contractOpenWord" type="button" onclick="openContractPreviewWord()">下载当前 Word</button>
    <button class="btn" id="contractRetry" type="button" onclick="updateContractLivePreview(true)">重新生成预览</button>
    <button class="btn primary" id="contractExport" type="button" onclick="exportContract()">确认并归档当前版本</button>`;
}

function setContractFooter(workspace) {
  if (!isContractWorkspaceActive(workspace)) return;
  const current = workspace.previewState === 'ready';
  const failed = workspace.previewState === 'error';
  const missing = Boolean(workspace.preview?.missing?.length);
  const status = $('contractPreviewStatus');
  const paginated = visibleContractPreviewFrame()?.dataset.paginated === 'true';
  status.textContent = current ? [
    paginated ? '按当前 Word 文件分页预览' : '实时预览',
    workspace.paginationError || '',
    missing ? `待核对项 ${workspace.preview.missing.join('、')}` : ''
  ].filter(Boolean).join(' · ') : workspace.previewMessage || '';
  status.classList.toggle('danger', failed || (current && missing));
  $('contractFooterHint').textContent = current
    ? (missing ? '核对标记项后即可归档' : '')
    : failed ? '可重新生成预览' : '当前版本生成中';
  $('contractSave').disabled = Boolean(workspace.writeInProgress);
  $('contractSavePreset').disabled = Boolean(workspace.writeInProgress);
  $('contractApplyPreset').disabled = Boolean(workspace.writeInProgress);
  $('contractOpenWord').hidden = !current;
  const pagination = $('contractPagination');
  pagination.hidden = !current || !workspace.preview?.pagination_url;
  pagination.disabled = Boolean(workspace.paginationRequest);
  pagination.setAttribute('aria-pressed', String(paginated));
  pagination.textContent = paginated ? '返回实时预览'
    : workspace.paginationRequest ? '正在生成 Word 分页…'
    : workspace.paginationError ? '重试 Word 分页' : '核对 Word 分页';
  $('contractRetry').hidden = !failed;
  $('contractExport').disabled = !current || !workspace.preview?.can_export || Boolean(workspace.writeInProgress);
  $('contractExport').textContent = workspace.writeInProgress === 'export' ? '正在归档…' : '确认并归档当前版本';
}

function openContractPreviewWord() {
  const workspace = state.contractWorkspace;
  if (!isContractWorkspaceActive(workspace) || workspace.previewState !== 'ready') return;
  const link = document.createElement('a');
  link.href = workspace.preview.download_url;
  link.download = '委托代理合同_预览.docx';
  document.body.appendChild(link);
  link.click();
  link.remove();
}

function writeContractProfile(caseId, payload) {
  return api(`/api/case-manager/cases/${caseId}/contract-profile`, {
    method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)
  });
}

function contractPresetProfile(profile) {
  const fields = ['lawyers','entrust_type','representation_stage','engagement_scope','background_stage','matter_kind',
    'fee_plan','fee_config','fee_type','fee_amount','payment_terms','contract_copies','authority_lines','authorizations'];
  const result = Object.fromEntries(fields.filter(key=>Object.hasOwn(profile,key)).map(key=>[key,profile[key]]));
  result.fee_config = {...result.fee_config};
  delete result.fee_config.payee_name;
  return result;
}

async function saveContractProfile() {
  const workspace = state.contractWorkspace;
  if (!isContractWorkspaceActive(workspace) || workspace.writeInProgress) return;
  workspace.writeInProgress = 'save';
  setContractFooter(workspace);
  try {
    await writeContractProfile(workspace.caseId, contractProfilePayload());
    if (isContractWorkspaceActive(workspace)) toast('本案合同已保存');
  } catch (e) {
    if (isContractWorkspaceActive(workspace)) toast(e.message || '保存委托合同失败');
  } finally {
    workspace.writeInProgress = null;
    setContractFooter(workspace);
  }
}

async function saveCurrentContractPreset() {
  const workspace = state.contractWorkspace;
  if (!isContractWorkspaceActive(workspace) || workspace.writeInProgress) return;
  const payload = contractProfilePayload();
  const presetName = $('contractPresetName').value.trim() || `${workspace.context.case?.title || '委托代理合同'}方案`;
  workspace.writeInProgress = 'save';
  setContractFooter(workspace);
  try {
    const sameNamedPreset = workspace.presets.find(item=>Number(item.source_case_id)===workspace.caseId && item.name===presetName);
    const preset = await api('/api/contract-profile-presets', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({
        id:workspace.presetId || sameNamedPreset?.id || null,
        name:presetName,
        source_case_id:workspace.caseId,
        profile:contractPresetProfile(payload)
      })
    });
    if (!isContractWorkspaceActive(workspace)) return;
    workspace.presetId = preset.id;
    workspace.presets = [preset, ...workspace.presets.filter(item=>Number(item.id)!==Number(preset.id))];
    const select = $('contractPresetSelect');
    let option = [...select.options].find(item=>Number(item.value)===Number(preset.id));
    if (!option) {
      option = document.createElement('option');
      option.value = String(preset.id);
      select.appendChild(option);
    }
    option.textContent = preset.name;
    select.value = option.value;
    toast('已存入合同方案库');
  } catch (e) {
    if (isContractWorkspaceActive(workspace)) toast(e.message || '保存合同方案失败');
  } finally {
    workspace.writeInProgress = null;
    setContractFooter(workspace);
  }
}

async function applyContractPreset() {
  const workspace = state.contractWorkspace;
  if (!isContractWorkspaceActive(workspace) || workspace.writeInProgress) return;
  const presetId = Number($('contractPresetSelect').value);
  const preset = workspace.presets.find(item=>Number(item.id)===presetId);
  if (!preset) return toast('请先选择合同方案');
  const current = contractProfilePayload();
  const imported = contractPresetProfile(preset.profile || {});
  const merged = {...current, ...imported, fee_config:{
    ...(imported.fee_config || {}), payee_name:current.fee_config.payee_name || ''
  }};
  workspace.writeInProgress = 'apply';
  const editor = $('drawerBody').querySelector('.contract-editor');
  editor.inert = true;
  setContractFooter(workspace);
  try {
    await writeContractProfile(workspace.caseId, merged);
    if (!isContractWorkspaceActive(workspace)) return;
    const next = await openContractWorkspace(workspace.caseId);
    if (!next || !isContractWorkspaceActive(next)) return;
    $('contractPresetSelect').value = String(presetId);
    toast('已套用合同方案');
  } catch (e) {
    if (isContractWorkspaceActive(workspace)) toast(e.message || '套用合同方案失败');
  } finally {
    editor.inert = false;
    workspace.writeInProgress = null;
    setContractFooter(workspace);
    if (workspace.previewState === 'pending' && !workspace.previewTimer) {
      generateContractLivePreview(workspace, workspace.previewRevision);
    }
  }
}

async function exportContract() {
  const workspace = state.contractWorkspace;
  if (!isContractWorkspaceActive(workspace) || workspace.writeInProgress || workspace.previewState !== 'ready' || !workspace.preview?.can_export) return;
  const profile = contractProfilePayload();
  const token = workspace.preview.preview_token;
  const editor = $('drawerBody').querySelector('.contract-editor');
  workspace.writeInProgress = 'export';
  editor.inert = true;
  setContractFooter(workspace);
  try {
    await writeContractProfile(workspace.caseId, profile);
    if (!isContractWorkspaceActive(workspace)) return;
    const item = await api(`/api/case-manager/cases/${workspace.caseId}/contracts/export`, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({preview_token:token, profile})
    });
    if (!isContractWorkspaceActive(workspace)) return;
    toast(`已保存到 ${item.relative_path}`);
    workspace.contracts = [item, ...workspace.contracts];
    $('contractHistory').innerHTML = contractHistoryMarkup(workspace.contracts);
    $('contractHistory').querySelector('details').open = true;
    workspace.previewToken = '';
    updateContractLivePreview(true);
  } catch (e) {
    if (!isContractWorkspaceActive(workspace)) return;
    toast(e.message || '正式导出失败');
    if (e.status === 404 || e.status === 409) refreshContractSettings();
  } finally {
    editor.inert = false;
    workspace.writeInProgress = null;
    setContractFooter(workspace);
    if (workspace.previewState === 'pending' && !workspace.previewTimer) {
      generateContractLivePreview(workspace, workspace.previewRevision);
    }
  }
}
