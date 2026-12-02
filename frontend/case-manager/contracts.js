
async function openContractWorkspace(caseId) {
  try {
    const [templates, profile, contracts, presets] = await Promise.all([
      api('/api/contract-templates'),
      api(`/api/case-manager/cases/${caseId}/contract-profile`),
      api(`/api/case-manager/cases/${caseId}/contracts`),
      api('/api/contract-profile-presets')
    ]);
    const templateItems = (templates.items || []).filter(item => Number(item.active) === 1);
    if (!profile.template_id && templateItems.length) profile.template_id = templateItems[0].id;
    profile.fee_plan = profile.fee_plan || 'fixed';
    if (profile.fee_plan === 'pure_risk') profile.fee_plan = 'recovery_tiered';
    profile.fee_config = profile.fee_config || {};
    if (!profile.fee_config.base_amount && profile.fee_amount) profile.fee_config.base_amount = profile.fee_amount;
    const context = profile.context || {};
    if (!profile.entrust_type) {
      const stage = String(profile.representation_stage || context.case?.stage || '');
      profile.entrust_type = stage.includes('仲裁') ? 'arbApplicant'
        : stage.includes('执行异议') ? 'execObjection'
        : stage.includes('强制执行') || stage === '执行' ? 'execApplicant'
        : stage.includes('破产') ? 'bankruptcy'
        : stage === '一审' ? 'plaintiff'
        : stage === '二审' ? 'appellant' : '';
    }
    state.contractWorkspace = {
      caseId, profile, context, templates:templateItems, contracts:contracts.items || [],
      presets:presets.items || [], presetId:null, preview:null, previewCurrent:false,
      previewSeq:0, focusSection:null, userFocusedSection:false
    };
    const caseData = context.case || {};
    const client = context.client || {};
    const opponents = context.opponents || {};
    const options = templateItems.map(item =>
      `<option value="${Number(item.id)}" ${Number(profile.template_id)===Number(item.id)?'selected':''}>${esc(item.name)} · 第${Number(item.version)}版</option>`
    ).join('');
    const feePlans = context.fee_plans || [];
    const selectedLawyers = new Set((profile.lawyers||[]).map(x=>typeof x==='string'?x:(x.name||'')));
    const lawyerOptions = context.lawyers || [];
    const entrustTypes = context.entrust_types || [];
    const activeEntrust = entrustTypes.find(item=>item.id===profile.entrust_type) || {};
    const selectedAuthorityLines = new Set(
      (profile.authority_lines && profile.authority_lines.length)
        ? profile.authority_lines : (activeEntrust.authority_lines || [])
    );
    const courtOptions = [...new Set([
      caseData.court,
      ...(context.case_numbers||[]).map(x=>x.court),
      ...(context.courts||[]).map(x=>x.name)
    ].filter(Boolean))];
    const firm = profile.firm || context.defaults?.firm || {};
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
      { id: caseData.id, title: caseData.title }
    );
    $('drawerBody').innerHTML = `<div class="contract-builder">
      <div class="contract-editor">
        <section class="contract-card">
          <div class="contract-card-head"><div><h3>合同方案库</h3><span>可套用其他案件已保存的收费、代理和条款设置；本案当事人资料不会被替换</span></div></div>
          <div class="contract-preset-bar">
            <div><label>已有方案</label><select id="contractPresetSelect"><option value="">选择已保存方案</option>${(presets.items||[]).map(item=>`<option value="${Number(item.id)}">${esc(item.name)}</option>`).join('')}</select></div>
            <div><label>当前方案名称（保存时可修改）</label><input class="input" id="contractPresetName" value="${esc(`${caseData.title||'委托代理合同'}方案`)}"></div>
            <button class="btn" type="button" onclick="applyContractPreset()">套用</button>
          </div>
        </section>
        <section class="contract-card" data-preview-section="case">
          <div class="contract-card-head"><div><h3>合同首部与案件资料</h3><span>与合同首页的出现顺序一致</span></div><span>自动同步</span></div>
          <div class="contract-auto-grid">
            <div class="contract-auto-item wide"><small>案件名称</small><strong>${esc(caseData.title || '尚未填写')}</strong></div>
            <div class="contract-auto-item"><small>委托人</small><strong>${esc(client.name || '尚未填写')}</strong></div>
            <div class="contract-auto-item"><small>案号</small><strong>${esc(caseData.number || '尚未填写')}</strong></div>
            <div class="contract-auto-item"><small>法定代表人</small><strong>${esc(client.legal_representative || '尚未填写')}</strong></div>
            <div class="contract-auto-item"><small>统一社会信用代码</small><strong>${esc(client.identity_code || '尚未填写')}</strong></div>
          </div>
          <div class="contract-form-grid" style="margin-top:10px">
            <div data-preview-section="client-contact"><label>甲方送达地址</label><input class="input" id="contractClientAddress" value="${esc(profile.custom_values?.['client.address']||client.address||'')}" placeholder="合同首部甲方送达地址" oninput="contractFormChanged()"></div>
            <div data-preview-section="client-contact"><label>甲方电子邮箱</label><input class="input" id="contractClientEmail" type="email" value="${esc(profile.custom_values?.['client.email']||client.email||'')}" placeholder="合同首部甲方电子邮箱" oninput="contractFormChanged()"></div>
          </div>
          <p class="contract-source-note">委托人、对方当事人或案由有误时，请回到案件信息修改，合同会自动同步。</p>
        </section>
        <section class="contract-card" data-preview-section="background">
          <div class="contract-card-head"><div><h3>合同订立背景</h3><span>对应“甲方因……聘请乙方律师作为……”</span></div></div>
          <div class="contract-form-grid">
            <div data-preview-section="background"><label>代理阶段</label>${ApexCaseStagePicker.markup(profile.representation_stage||caseData.stage||'', 'id="contractStage" aria-label="代理阶段" onchange="contractFormChanged()"')}</div>
            <div class="wide" data-preview-section="background"><label>合同背景中的纠纷／事项（“甲方因 XXX”）</label><input class="input" id="contractBackgroundMatter" value="${esc(profile.background_matter||(caseData.type?`${caseData.type}一案`:''))}" placeholder="例如：建设工程施工合同纠纷一案" oninput="contractFormChanged()"></div>
            <div data-preview-section="background"><label>合同背景中的代理阶段（“作为 XXX 阶段”）</label>${ApexCaseStagePicker.markup(profile.background_stage||profile.representation_stage||caseData.stage||'', 'id="contractBackgroundStage" aria-label="合同背景中的代理阶段" onchange="contractFormChanged()"')}</div>
          </div>
        </section>
        <section class="contract-card" data-preview-section="matter">
          <div class="contract-card-head"><div><h3>第一条　委托代理事项</h3><span>对应合同第一条及其案件信息</span></div></div>
          <div class="contract-auto-grid" style="margin-bottom:10px">
            <div class="contract-auto-item"><small>1. 对方当事人</small><strong>${esc(opponents.names || '尚未填写')}</strong></div>
            <div class="contract-auto-item"><small>2. 案由</small><strong>${esc(caseData.type || '尚未填写')}</strong></div>
          </div>
          <div class="contract-form-grid">
            <div data-preview-section="matter"><label>委托身份／程序</label><select id="contractEntrustType" onchange="contractEntrustTypeChanged()"><option value="">按案件当前阶段</option>${entrustTypes.map(item=>`<option value="${esc(item.id)}" ${profile.entrust_type===item.id?'selected':''}>${esc(item.label)}</option>`).join('')}</select></div>
            <div data-preview-section="matter"><label>固定条款选择</label><select id="contractMatterKind" onchange="contractFormChanged()"><option value="case" ${(profile.matter_kind||'case')==='case'?'selected':''}>案件</option><option value="matter" ${profile.matter_kind==='matter'?'selected':''}>事项</option></select></div>
            <div data-preview-section="matter-court"><label>3. 审判／仲裁机构</label><input class="input" id="contractCourt" data-apex-tribunal autocomplete="off" value="${esc(profile.custom_values?.['case.court']||caseData.court||'')}" placeholder="从本案案号与机构库选择" oninput="contractFormChanged()"></div>
            <div data-preview-section="matter-subject"><label>4. 争议标的额</label><input class="input" id="contractSubjectAmount" value="${esc(profile.subject_amount||'')}" placeholder="例如：人民币500万元" oninput="contractFormChanged()"></div>
          </div>
          <div class="contract-form-grid" style="margin-top:10px"><div class="wide" data-preview-section="matter"><label>具体委托代理事项</label><textarea id="contractScope" rows="2" placeholder="选择委托身份后自动生成，也可补充特别限制" oninput="contractFormChanged()">${esc(profile.engagement_scope||'')}</textarea></div></div>
        </section>
        <section class="contract-card" data-preview-section="authority">
          <div class="contract-card-head"><div><h3>第二条　委托代理权限</h3><span>与授权委托书生成器完全共用</span></div></div>
          <div class="contract-permissions" id="contractAuthorityLines" data-preview-section="authority">${(activeEntrust.authority_lines||[]).map(line=>`<label class="contract-permission"><input type="checkbox" name="contractAuthorityLine" value="${esc(line)}" ${selectedAuthorityLines.has(line)?'checked':''} onchange="contractFormChanged()"><span>${esc(line)}</span></label>`).join('')}</div>
        </section>
        <section class="contract-card" data-preview-section="lawyer">
          <div class="contract-card-head"><div><h3>第三条　代理律师</h3><span>对应“乙方委派……律师”条款</span></div></div>
          <div data-preview-section="lawyer"><label>代理律师（与授权委托书共用律师库）</label><div class="contract-permissions" id="contractLawyerOptions">${lawyerOptions.map(item=>`<label class="contract-permission"><input type="checkbox" name="contractLawyer" value="${esc(item.name)}" ${selectedLawyers.has(item.name)?'checked':''} onchange="contractFormChanged()"><span>${esc(item.name)}${item.phone?` · ${esc(item.phone)}`:''}</span></label>`).join('')}</div>
            <div style="display:grid;grid-template-columns:minmax(120px,1fr) minmax(150px,1fr) auto;gap:8px;margin-top:8px"><input class="input" id="newContractLawyerName" placeholder="新增律师姓名"><input class="input" id="newContractLawyerPhone" placeholder="联系电话"><button class="btn" type="button" onclick="addContractLawyer()">添加并同步律师库</button></div>
          </div>
        </section>
        <section class="contract-card" data-preview-section="fee">
          <div class="contract-card-head"><div><h3>第五条　律师代理费</h3><span>只显示当前收费方案需要填写的内容</span></div></div>
          <div class="fee-plan-grid">${feePlans.map(item=>`<label class="fee-plan"><input type="radio" name="contractFeePlan" value="${esc(item.id)}" ${profile.fee_plan===item.id?'checked':''} onchange="contractFeePlanChanged()"><strong>${esc(item.label)}</strong><span>${esc(item.description)}</span></label>`).join('')}</div>
          <div id="contractFeeFields" style="margin-top:12px"></div>
        </section>
        <section class="contract-card" data-preview-section="sign">
          <div class="contract-card-head"><div><h3>第十条　合同生效与签署</h3><span>通常只需确认日期与份数</span></div></div>
          <div class="contract-form-grid">
            <div><label>签署日期</label><input class="input" type="date" id="contractSignDate" value="${esc(profile.sign_date||new Date().toISOString().slice(0,10))}" oninput="contractFormChanged()"></div>
            <div><label>合同份数</label><input class="input" id="contractCopies" value="${esc(profile.contract_copies||'3')}" oninput="contractFormChanged()"></div>
          </div>
          <details class="contract-advanced"><summary>律所资料与模板设置（一般无需修改）</summary>
            <div class="contract-form-grid" style="margin-top:10px">
              <div><label>律所名称</label><input class="input" id="contractFirmName" value="${esc(firm.name||'')}" oninput="contractFormChanged()"></div>
              <div><label>统一社会信用代码</label><input class="input" id="contractFirmCode" value="${esc(firm.credit_code||'')}" oninput="contractFormChanged()"></div>
              <div class="wide"><label>律所地址</label><input class="input" id="contractFirmAddress" value="${esc(firm.address||'')}" oninput="contractFormChanged()"></div>
              <div><label>开户银行</label><input class="input" id="contractFirmBank" value="${esc(firm.bank||'')}" oninput="contractFormChanged()"></div>
              <div><label>银行账号</label><input class="input" id="contractFirmAccount" value="${esc(firm.account||'')}" oninput="contractFormChanged()"></div>
              <div class="wide"><label>Word 模板</label><div style="display:flex;gap:8px"><select id="contractTemplateId" onchange="contractFormChanged()" style="flex:1"><option value="">请选择模板</option>${options}</select><button class="btn" type="button" onclick="uploadContractTemplate(${caseId})">上传模板</button><button class="btn" type="button" onclick="reviewSelectedTemplate()">模板识别校对</button></div></div>
            </div>
          </details>
          ${(contracts.items||[]).length ? `<details class="contract-advanced"><summary>历史生成文件（${contracts.items.length}）</summary><ul class="contract-history">${contracts.items.map(x=>`<li>${esc(x.relative_path)} · ${esc(fmt(x.created_at))}</li>`).join('')}</ul></details>` : ''}
        </section>
      </div>
      <aside class="contract-preview-pane">
        <div class="contract-preview-toolbar"><strong>实际 Word 合同预览</strong><span class="contract-preview-status" id="contractPreviewStatus">正在根据原始模板生成…</span></div>
        <div class="contract-paper" id="contractLivePreview"><div class="contract-preview-loading">正在生成与导出文件完全一致的预览…</div></div>
      </aside>
    </div>`;
    $('drawerBody').querySelector('.contract-editor')?.addEventListener('focusin', event => {
      const section = event.target.closest('[data-preview-section]')?.dataset.previewSection;
      if (section) {
        state.contractWorkspace.userFocusedSection = true;
        contractFocusSection(section);
      }
    });
    $('drawerBody').querySelector('.contract-editor')?.addEventListener('pointerdown', () => {
      const editor = $('drawerBody')?.querySelector('.contract-editor');
      state.contractWorkspace.editorScrollRevision = (state.contractWorkspace.editorScrollRevision || 0) + 1;
      state.contractWorkspace.lockedEditorScrollTop = editor?.scrollTop ?? 0;
      state.contractWorkspace.lockEditorScrollUntil = Date.now() + 1800;
    }, true);
    renderContractFeeFields();
    if (profile.entrust_type && !profile.engagement_scope) contractEntrustTypeChanged(false);
    updateContractLivePreview(true);
    setContractFooter();
    $('drawerMask').classList.add('show');
    $('drawer').classList.add('show');
    requestAnimationFrame(() => {
      const editor = $('drawerBody').querySelector('.contract-editor');
      if (editor) editor.scrollTop = 0;
    });
  } catch (e) { toast(e.message || '合同生成器加载失败'); }
}

function selectedContractFeePlan() {
  return document.querySelector('input[name="contractFeePlan"]:checked')?.value || 'fixed';
}

function contractStageFeeRow(stage, amount = '', checked = false) {
  return `<label class="contract-stage-fee"><input type="checkbox" data-stage-fee-check data-stage="${esc(stage)}" ${checked?'checked':''} onchange="contractFormChanged()"><span>${esc(stage)}</span><input class="input" data-stage-fee-amount data-stage="${esc(stage)}" value="${esc(amount)}" placeholder="律师费/元" oninput="this.closest('label').querySelector('[data-stage-fee-check]').checked=true;contractFormChanged()"></label>`;
}

async function addContractStageFee(button) {
  try {
    await ApexCaseStagePicker.open(button, {
      customValues: [...(state.caseStages || []), ...(state.contractWorkspace?.context?.stages || []).map(item => item.name || item)],
      onCustom: saveCustomCaseStage,
      onChange(value) {
        if (!value) return;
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
  let specific = '';
  if (plan === 'fixed') {
    specific = `<div><label>律师服务费（元）</label><input class="input" id="feeBaseAmount" value="${esc(config.base_amount||'')}" placeholder="例如：50000" oninput="contractFormChanged()"></div>`;
  } else if (plan === 'staged_fixed') {
    const configured = (config.stage_fees||[]).length ? config.stage_fees : [
      {stage:'一审',amount:config.first_amount||''},{stage:'二审',amount:config.second_amount||''}
    ];
    const stageNames = [...new Set([
      ...configured.map(item=>item.stage),
      ...(workspace.context?.stages||[]).map(item=>item.name),
      ...(workspace.context?.entrust_types||[]).map(item=>item.stage),
      '一审','仲裁','二审','再审审查','申请再审','强制执行','执行异议','执行复议','破产程序'
    ].filter(Boolean))];
    const stageMap = new Map(configured.map(item=>[item.stage,item.amount]));
    specific = `<div class="wide"><label>选择收费阶段（仅勾选的阶段写入合同）</label>
      <div class="contract-stage-fees" id="contractStageFees">${stageNames.map(stage=>contractStageFeeRow(stage, stageMap.get(stage)||'', stageMap.has(stage))).join('')}</div>
      <button class="btn" type="button" style="margin-top:8px" onclick="addContractStageFee(this)">＋ 添加收费阶段</button>
    </div>`;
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
    if (!tiers.length) tiers.push({lower:'',upper:'',rate:''});
    specific = `<div><label>基础代理费（元）</label><input class="input" id="feeBaseAmount" value="${esc(config.base_amount||'')}" placeholder="例如：30000" oninput="contractFormChanged()"></div>
      <div><label>全额回款判断线（万元，可不填）</label><input class="input" id="feeGuaranteeThresholdWan" value="${esc(config.guarantee_threshold_wan||'')}" oninput="contractFormChanged()"></div>
      <div><label>达到判断线的固定风险费（万元，可不填）</label><input class="input" id="feeGuaranteeFeeWan" value="${esc(config.guarantee_fee_wan||'')}" oninput="contractFormChanged()"></div>
      <div class="wide fee-tier-editor">
        <label>分段回款风险费率（可设置一档或多档）</label>
        <div id="contractRiskTiers">${tiers.map((tier,index)=>`<div class="fee-tier-row" data-risk-tier><span>第${index+1}档</span><input class="input" data-tier-lower value="${esc(tier.lower||'')}" placeholder="下限/万元（可空）" oninput="contractFormChanged()"><span>至</span><input class="input" data-tier-upper value="${esc(tier.upper||'')}" placeholder="上限/万元（可空）" oninput="contractFormChanged()"><span>按</span><input class="input" data-tier-rate value="${esc(tier.rate||'')}" placeholder="%" oninput="contractFormChanged()"><button class="btn" type="button" onclick="removeContractRiskTier(this)">移除</button></div>`).join('')}</div>
        <button class="btn" type="button" style="margin-top:8px" onclick="addContractRiskTier()">＋增加一档</button>
      </div>`;
  }
  holder.innerHTML = `<div class="contract-form-grid">${specific}</div><p class="contract-source-note">付款期限、风险费触发条件及条款结构均沿用你上传模板的原文，不再由系统改写。</p>`;
}

function contractFeePlanChanged() {
  state.contractWorkspace.profile.fee_plan = selectedContractFeePlan();
  renderContractFeeFields();
  contractFocusSection('fee');
  contractFormChanged();
}

function addContractRiskTier() {
  const holder = $('contractRiskTiers'); if (!holder) return;
  const row = document.createElement('div');
  row.className = 'fee-tier-row';
  row.dataset.riskTier = '';
  const number = holder.querySelectorAll('[data-risk-tier]').length + 1;
  row.innerHTML = `<span>第${number}档</span><input class="input" data-tier-lower placeholder="下限/万元（可空）" oninput="contractFormChanged()"><span>至</span><input class="input" data-tier-upper placeholder="上限/万元（可空）" oninput="contractFormChanged()"><span>按</span><input class="input" data-tier-rate placeholder="%" oninput="contractFormChanged()"><button class="btn" type="button" onclick="removeContractRiskTier(this)">移除</button>`;
  holder.appendChild(row);
  row.querySelector('[data-tier-lower]')?.focus();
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
  const name = $('newContractLawyerName')?.value.trim() || '';
  const phone = $('newContractLawyerPhone')?.value.trim() || '';
  if (!name) return toast('请填写律师姓名');
  try {
    await api('/api/suohan/options', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({type:'lawyer',name,phone})});
    const workspace = state.contractWorkspace;
    workspace.context.lawyers = [...(workspace.context.lawyers||[]).filter(item=>item.name!==name),{name,phone}];
    const holder = $('contractLawyerOptions');
    holder.insertAdjacentHTML('beforeend', `<label class="contract-permission"><input type="checkbox" name="contractLawyer" value="${esc(name)}" checked onchange="contractFormChanged()"><span>${esc(name)}${phone?` · ${esc(phone)}`:''}</span></label>`);
    $('newContractLawyerName').value = ''; $('newContractLawyerPhone').value = '';
    toast('律师已加入共用律师库并选中');
    contractFormChanged();
  } catch (e) { toast(e.message || '添加律师失败'); }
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

function contractEntrustTypeChanged(refresh=true) {
  const workspace = state.contractWorkspace;
  if (!workspace) return;
  const typeId = $('contractEntrustType')?.value || '';
  const rule = (workspace.context?.entrust_types || []).find(item => item.id === typeId);
  if (rule) {
    if ($('contractStage')) ApexCaseStagePicker.setValue($('contractStage'), rule.stage || '');
    if ($('contractScope')) $('contractScope').value = rule.matter || '';
    const holder = $('contractAuthorityLines');
    if (holder) holder.innerHTML = (rule.authority_lines || []).map(line =>
      `<label class="contract-permission"><input type="checkbox" name="contractAuthorityLine" value="${esc(line)}" checked onchange="contractFormChanged()"><span>${esc(line)}</span></label>`
    ).join('');
  }
  if (refresh) contractFocusSection('matter');
  if (refresh) contractFormChanged();
}

function contractFeeConfigPayload() {
  const stageFees = [...document.querySelectorAll('[data-stage-fee-check]:checked')].map(check => {
    const stage = check.dataset.stage || '';
    const amount = document.querySelector(`[data-stage-fee-amount][data-stage="${CSS.escape(stage)}"]`)?.value || '';
    return {stage, amount};
  }).filter(item=>item.stage && item.amount);
  const tiers = [...document.querySelectorAll('[data-risk-tier]')].map(row=>({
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

function contractProfilePayload() {
  const lawyers = [...document.querySelectorAll('input[name="contractLawyer"]:checked')]
    .map(input => ({name:input.value}));
  const feePlan = selectedContractFeePlan();
  const feeConfig = contractFeeConfigPayload();
  const planLabel = state.contractWorkspace?.context?.fee_plans?.find(x=>x.id===feePlan)?.label || '';
  return {
    template_id:Number($('contractTemplateId')?.value||0)||null, lawyers,
    entrust_type:$('contractEntrustType')?.value||'',
    representation_stage:$('contractStage')?.value||'', engagement_scope:$('contractScope')?.value||'',
    background_matter:$('contractBackgroundMatter')?.value||'',
    background_stage:$('contractBackgroundStage')?.value||'',
    matter_kind:$('contractMatterKind')?.value||'case',
    fee_plan:feePlan, fee_config:feeConfig, fee_type:planLabel,
    fee_amount:feeConfig.base_amount||feeConfig.stage_fees?.[0]?.amount||'',
    payment_terms:'', contract_copies:$('contractCopies')?.value||'3',
    sign_date:$('contractSignDate')?.value||'', subject_amount:$('contractSubjectAmount')?.value||'',
    authority_lines:[...document.querySelectorAll('input[name="contractAuthorityLine"]:checked')].map(x=>x.value),
    authorizations:[],
    custom_values:{
      'case.court':$('contractCourt')?.value||'',
      'client.address':$('contractClientAddress')?.value||'',
      'client.email':$('contractClientEmail')?.value||''
    },
    firm:{name:$('contractFirmName')?.value||'',address:$('contractFirmAddress')?.value||'',credit_code:$('contractFirmCode')?.value||'',bank:$('contractFirmBank')?.value||'',account:$('contractFirmAccount')?.value||''}
  };
}

function contractFormChanged() {
  if (!state.contractWorkspace) return;
  const workspace = state.contractWorkspace;
  const scrollRevision = workspace.editorScrollRevision;
  const editor = $('drawerBody')?.querySelector('.contract-editor');
  const locked = state.contractWorkspace.lockEditorScrollUntil > Date.now()
    ? state.contractWorkspace.lockedEditorScrollTop : null;
  state.contractWorkspace.editorScrollTop = Number.isFinite(locked)
    ? locked : (editor?.scrollTop ?? 0);
  if (Number.isFinite(locked)) {
    const restore = () => {
      if (editor && state.contractWorkspace === workspace && workspace.editorScrollRevision === scrollRevision) editor.scrollTop = locked;
    };
    requestAnimationFrame(restore);
    setTimeout(restore, 120);
  }
  state.contractWorkspace.previewCurrent = false;
  state.contractWorkspace.profile = {...state.contractWorkspace.profile,...contractProfilePayload()};
  if ($('contractPreviewStatus')) $('contractPreviewStatus').textContent = '内容已变化，正在更新实际 Word 预览…';
  updateContractLivePreview();
  setContractFooter();
}

function contractFocusSection(section) {
  const workspace = state.contractWorkspace;
  if (!workspace || !section) return;
  workspace.focusSection = section;
  const focusRevision = workspace.focusRevision = (workspace.focusRevision || 0) + 1;
  const editor = $('drawerBody')?.querySelector('.contract-editor');
  const editorTop = editor?.scrollTop;
  const frame = $('contractLivePreview')?.querySelector('iframe');
  if (frame?.contentWindow) {
    frame.contentWindow.postMessage({type:'contract-focus', section}, '*');
  }
  const restore = () => {
    if (editor && Number.isFinite(editorTop) && state.contractWorkspace === workspace && workspace.focusRevision === focusRevision) editor.scrollTop = editorTop;
  };
  requestAnimationFrame(restore);
  setTimeout(restore, 180);
}

function previewValue(value, label='待填写') {
  return value ? esc(value) : `<span class="preview-empty">${esc(label)}</span>`;
}

function formatContractFeePreview(profile) {
  const config = profile.fee_config || {};
  const money = value => value ? (/^[\d,.]+$/.test(value)?`${value}元`:value) : '【待填写】';
  const payment = config.payment_terms || '【待填写付款安排】';
  if (profile.fee_plan === 'fixed') return `本案采用固定收费方式，律师服务费共计${money(config.base_amount)}；${payment}。`;
  if (profile.fee_plan === 'staged_fixed') return `本案按阶段固定收费：一审或仲裁阶段${money(config.first_amount)}，二审阶段${money(config.second_amount)}；${payment}。`;
  const prefix = profile.fee_plan === 'base_risk' ? `本案采用基础费加风险代理费方式，基础律师服务费为${money(config.base_amount)}；` : '本案采用纯风险代理方式，不预先收取基础律师服务费；';
  let risk = '';
  if (config.risk_method === 'reduction_rate') risk = `以对方主张金额与最终承担金额之差额为基数，按${config.rate||'【待填写】'}%计收风险代理费`;
  else if (config.risk_method === 'success_fixed') risk = `如实现“${config.success_condition||'约定结果'}”，收取成功代理费${money(config.success_amount)}`;
  else if (config.risk_method === 'recovery_tiered') risk = (config.tiers||[]).filter(x=>x.threshold&&x.rate).map(x=>`实际回款${x.threshold}按${x.rate}%计收`).join('；') || '【待填写分段回款费率】';
  else risk = `以实际收回款项为基数，按${config.rate||'【待填写】'}%计收风险代理费`;
  return `${prefix}${risk}；${payment}。`;
}

function updateContractLivePreview(immediate=false) {
  const workspace = state.contractWorkspace;
  if (!workspace || !$('contractLivePreview')) return;
  clearTimeout(workspace.previewTimer);
  workspace.previewTimer = setTimeout(() => generateContractLivePreview(), immediate ? 0 : 850);
}

async function generateContractLivePreview() {
  const workspace = state.contractWorkspace;
  if (!workspace || !$('contractLivePreview')) return null;
  const profile = contractProfilePayload();
  const templateId = Number(profile.template_id || 0);
  if (!templateId) {
    $('contractPreviewStatus').textContent = '请先选择 Word 模板';
    $('contractLivePreview').innerHTML = '<div class="contract-preview-loading">请在左侧选择 Word 模板</div>';
    return null;
  }
  const caseId = workspace.caseId;
  const seq = ++workspace.previewSeq;
  workspace.profile = {...workspace.profile, ...profile};
  workspace.previewCurrent = false;
  $('contractPreviewStatus').textContent = '正在生成实际 Word 预览…';
  setContractFooter();
  try {
    const preview = await api(`/api/case-manager/cases/${caseId}/contracts/preview`, {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({
        template_id:templateId,
        profile,
        supersedes_token:workspace.preview?.preview_token || ''
      })
    });
    if (state.contractWorkspace !== workspace || workspace.caseId !== caseId || seq !== workspace.previewSeq) return null;
    workspace.preview = preview;
    workspace.previewCurrent = true;
    const missing = preview.missing || [];
    $('contractPreviewStatus').innerHTML = missing.length
      ? `<span class="danger">当前版本还缺：${esc(missing.join('、'))}</span>`
      : '预览与待导出的 Word 为同一版本';
    $('contractLivePreview').innerHTML = `<iframe class="contract-pdf-frame" title="委托代理合同实际预览" src="${esc(preview.html_url)}"></iframe>`;
    const frame = $('contractLivePreview').querySelector('iframe');
    frame.addEventListener('load', () => {
      const editor = $('drawerBody')?.querySelector('.contract-editor');
      const restoreTop = workspace.editorScrollTop;
      if (workspace.userFocusedSection && workspace.focusSection) {
        contractFocusSection(workspace.focusSection);
      }
      requestAnimationFrame(() => {
        if (editor && Number.isFinite(restoreTop)) editor.scrollTop = restoreTop;
      });
      setTimeout(() => {
        if (editor && Number.isFinite(restoreTop)) editor.scrollTop = restoreTop;
      }, 220);
    });
    setContractFooter();
    return preview;
  } catch (e) {
    if (state.contractWorkspace === workspace && seq === workspace.previewSeq) {
      workspace.previewCurrent = false;
      $('contractPreviewStatus').innerHTML = `<span class="danger">${esc(e.message || '预览生成失败')}</span>`;
      $('contractLivePreview').innerHTML = `<div class="contract-preview-loading danger">${esc(e.message || '预览生成失败')}</div>`;
      setContractFooter();
    }
    return null;
  }
}

function setContractFooter() {
  const workspace = state.contractWorkspace; if (!workspace) return;
  const preview = workspace.preview;
  const current = Boolean(preview && workspace.previewCurrent);
  $('drawerFoot').innerHTML = `<span class="contract-footer-hint">${current?'右侧与待导出的 Word 完全一致':'正在生成当前版本，旧版本不能导出'}</span>
    <button class="btn" onclick="returnToContractCase()">返回案件</button>
    <button class="btn" onclick="saveContractProfile(${workspace.caseId})">保存</button>
    ${current?`<button class="btn" onclick="downloadContractPreview('${preview.download_url}')">打开当前 Word</button><button class="btn primary" ${preview.can_export?'':'disabled'} onclick="exportContract(${workspace.caseId})">确认并归档当前版本</button>`:`<button class="btn primary" disabled>预览更新中…</button>`}`;
}

function downloadContractPreview(url) {
  const link = document.createElement('a');
  link.href = url;
  link.download = '委托代理合同_预览.docx';
  link.style.display = 'none';
  document.body.appendChild(link);
  link.click();
  setTimeout(() => link.remove(), 1000);
}

async function saveContractProfile(caseId, notify=true, savePreset=true) {
  const payload = contractProfilePayload();
  await api(`/api/case-manager/cases/${caseId}/contract-profile`, {method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
  const workspace = state.contractWorkspace;
  if (!savePreset) {
    if (notify) toast('委托合同信息已保存');
    return payload;
  }
  const presetName = $('contractPresetName')?.value.trim() || `${workspace?.context?.case?.title||'委托代理合同'}方案`;
  const preset = await api('/api/contract-profile-presets', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({
      id:workspace?.presetId || null,
      name:presetName,
      source_case_id:caseId,
      profile:payload
    })
  });
  if (workspace) {
    workspace.presetId = preset.id;
    const existing = (workspace.presets||[]).find(item=>Number(item.id)===Number(preset.id));
    if (existing) Object.assign(existing,preset);
    else workspace.presets = [preset,...(workspace.presets||[])];
    const select = $('contractPresetSelect');
    if (select && ![...select.options].some(option=>Number(option.value)===Number(preset.id))) {
      select.insertAdjacentHTML('beforeend', `<option value="${Number(preset.id)}">${esc(preset.name)}</option>`);
    }
    if (select) select.value = String(preset.id);
  }
  if (notify) toast('合同已保存，并存入合同方案库');
  return payload;
}

async function applyContractPreset() {
  const workspace = state.contractWorkspace;
  const presetId = Number($('contractPresetSelect')?.value || 0);
  const preset = (workspace?.presets||[]).find(item=>Number(item.id)===presetId);
  if (!workspace || !preset) return toast('请先选择合同方案');
  const imported = JSON.parse(JSON.stringify(preset.profile || {}));
  const current = workspace.profile || {};
  imported.custom_values = {
    ...(imported.custom_values||{}),
    'case.court':current.custom_values?.['case.court'] || workspace.context?.case?.court || '',
    'client.address':current.custom_values?.['client.address'] || workspace.context?.client?.address || '',
    'client.email':current.custom_values?.['client.email'] || workspace.context?.client?.email || ''
  };
  imported.subject_amount = current.subject_amount || '';
  const merged = {...current,...imported};
  await api(`/api/case-manager/cases/${workspace.caseId}/contract-profile`, {
    method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify(merged)
  });
  workspace.presetId = presetId;
  await openContractWorkspace(workspace.caseId);
  state.contractWorkspace.presetId = presetId;
  if ($('contractPresetSelect')) $('contractPresetSelect').value = String(presetId);
  if ($('contractPresetName')) $('contractPresetName').value = preset.name || '';
  toast('已套用合同方案；本案委托人和对方当事人保持不变');
}

async function uploadContractTemplate(caseId) {
  const input = document.createElement('input');
  input.type = 'file'; input.accept = '.docx';
  input.onchange = async () => {
    const file = input.files?.[0]; if (!file) return;
    const name = prompt('请输入模板名称', file.name.replace(/\.docx$/i,'')); if (!name) return;
    const form = new FormData(); form.append('file', file);
    try {
      const template = await api(`/api/contract-templates?name=${encodeURIComponent(name)}`, {method:'POST',body:form});
      await api(`/api/contract-templates/${template.id}/analyze`, {method:'POST'});
      toast('模板已上传并完成识别');
      await saveContractProfile(caseId, false, false);
      await openContractWorkspace(caseId);
      if ($('contractTemplateId')) {
        $('contractTemplateId').value = String(template.id);
        contractFormChanged();
      }
    } catch (e) { toast(e.message || '模板上传失败'); }
  };
  input.click();
}

function reviewSelectedTemplate() {
  const templateId = Number($('contractTemplateId')?.value||0);
  const caseId = Number(state.editing?.item?.id||0);
  if (!templateId) return toast('请先选择模板');
  openTemplateMappings(templateId, caseId);
}

async function openTemplateMappings(templateId, caseId) {
  try {
    const data = await api(`/api/contract-templates/${templateId}/mappings`);
    const fields = Object.entries(data.semantic_fields || {});
    $('drawerTitle').textContent = '审核模板字段映射';
    $('drawerBody').innerHTML = `<section class="detail-section"><h3>逐项确认填充位置</h3>
      <p class="jm-help">系统只提供语义建议。收费、身份、付款与代理范围均由你确认，不会由 AI 自行决定。</p>
      <div id="templateMappingRows">${(data.items||[]).map((item,index)=>`
        <div class="contact-group" data-map-index="${index}" style="margin:10px 0;padding:12px;border:1px solid var(--border)">
          <div><label>模板内容</label><code>${esc(item.token_text || item.label || '空白位置')}</code></div>
          <div><label>对应字段</label><select class="mapping-key">${fields.map(([key,info])=>`<option value="${esc(key)}" ${key===item.semantic_key?'selected':''}>${esc(info.label)}（${esc(key)}）</option>`).join('')}</select></div>
          <label><input type="checkbox" class="mapping-required" ${item.required?'checked':''}> 正式导出前必须填写</label>
          <input type="hidden" class="mapping-data" value="${esc(encodeURIComponent(JSON.stringify(item)))}">
        </div>`).join('') || '<p class="danger">未识别到可稳定填充的位置。请先在模板中加入 {{案件名称}} 等明确占位符后重新上传。</p>'}</div>
    </section>`;
    $('drawerFoot').innerHTML = `<button class="btn" onclick="openContractWorkspace(${caseId})">取消</button><button class="btn primary" onclick="saveTemplateMappings(${templateId},${caseId})">确认并保存映射</button>`;
  } catch (e) { toast(e.message || '读取映射失败'); }
}

async function saveTemplateMappings(templateId, caseId) {
  const items = [...document.querySelectorAll('#templateMappingRows [data-map-index]')].map(row => {
    const item = JSON.parse(decodeURIComponent(row.querySelector('.mapping-data').value));
    item.semantic_key = row.querySelector('.mapping-key').value;
    item.required = row.querySelector('.mapping-required').checked;
    return item;
  });
  if (!items.length) return toast('模板中没有可确认的字段');
  try {
    await api(`/api/contract-templates/${templateId}/mappings`, {method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({items})});
    toast('字段映射已确认');
    await openContractWorkspace(caseId);
    if ($('contractTemplateId')) $('contractTemplateId').value = String(templateId);
  } catch (e) { toast(e.message || '保存映射失败'); }
}

async function previewContract(caseId) {
  const preview = await generateContractLivePreview();
  if (preview) downloadContractPreview(preview.download_url);
}

async function exportContract(caseId) {
  try {
    const workspace = state.contractWorkspace;
    const preview = workspace?.preview;
    if (!workspace || workspace.caseId !== caseId || !workspace.previewCurrent || !preview) {
      return toast('请等待右侧当前版本预览完成');
    }
    const profile = await saveContractProfile(caseId, false, false);
    const item = await api(`/api/case-manager/cases/${caseId}/contracts/export`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({preview_token:preview.preview_token,profile})});
    toast(`已保存到 ${item.relative_path}`);
    await openContractWorkspace(caseId);
  } catch (e) { toast(e.message || '正式导出失败'); }
}
