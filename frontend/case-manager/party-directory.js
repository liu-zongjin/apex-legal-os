
async function openClientManager(preferredId = null) {
  if (!requireOnlineAction()) return;
  const manager = $('clientManager');
  manager.classList.add('show');
  manager.setAttribute('aria-hidden', 'false');
  state.clientEditing = false;
  notifyCaseManagerContext('委托人管理', '委托人管理');
  rememberOpenManager('client');
  bindManagerScrollRemember('client');
  await loadClients(preferredId || state.selectedClient?.id || null);
}
function closeClientManager() {
  const manager = $('clientManager');
  manager.classList.remove('show');
  manager.setAttribute('aria-hidden', 'true');
  state.clientEditing = false;
  notifyCaseManagerContext(currentCaseManagerPageLabel());
  forgetOpenManager();
}
let clientSearchTimer = null;
function debounceClientSearch(value) {
  state.clientQ = value || '';
  clearTimeout(clientSearchTimer);
  clientSearchTimer = setTimeout(() => loadClients(), 240);
}
async function loadClients(preferredId = null) {
  const params = new URLSearchParams();
  if (state.clientQ) params.set('q', state.clientQ);
  const data = await api(`/api/case-manager/clients?${params}`);
  state.clients = data.items || [];
  renderClientList();
  const targetId = preferredId || state.selectedClient?.id || state.clients[0]?.id;
  if (targetId && state.clients.some(client => Number(client.id) === Number(targetId))) {
    await selectClient(targetId);
  } else {
    state.selectedClient = null;
    state.clientEditing = false;
    renderClientDetail();
  }
}
function renderClientList() {
  const host = $('clientList');
  if (!host) return;
  if (!state.clients.length) {
    host.innerHTML = '<div class="empty">暂无委托人</div>';
    return;
  }
  host.innerHTML = state.clients.map(client => `
    <button class="client-list-item ${Number(state.selectedClient?.id) === Number(client.id) ? 'active' : ''}"
            type="button" onclick="selectClient(${client.id})">
      <span class="client-list-item-head">
        <strong>${esc(client.name || '未命名委托人')}</strong>
        <span class="client-case-count">在办${client.active_case_count || 0}</span>
      </span>
      <span class="client-list-item-meta">${esc(client.client_type || '未分类')} · 共${client.case_count || 0}案 · ${esc(client.contact_person || client.phone || '暂无联系人')}</span>
    </button>
  `).join('');
}
async function selectClient(clientId) {
  state.selectedClient = await api(`/api/case-manager/clients/${clientId}`);
  state.clientEditing = false;
  rememberOpenManager('client', { selectedId: Number(clientId) });
  renderClientList();
  renderClientDetail();
}
function clientIdentityLabel(clientType) {
  if (clientType === '单位') return '统一社会信用代码';
  if (clientType === '个人') return '公民身份号码';
  if (clientType === '境外主体') return '海外居民身份代码';
  return '证件号码';
}
function updateClientIdentityCodeLabel(clientType) {
  const label = $('clientIdentityCodeLabel');
  if (label) label.textContent = clientIdentityLabel(clientType);
  const representativeField = $('clientLegalRepresentativeField');
  if (representativeField) representativeField.style.display = clientType === '单位' ? '' : 'none';
  const representativeTitleField = $('clientLegalRepresentativeTitleField');
  if (representativeTitleField) representativeTitleField.style.display = clientType === '单位' ? '' : 'none';
  const companyProfileFields = $('clientCompanyProfileFields');
  if (companyProfileFields) companyProfileFields.style.display = clientType === '单位' ? 'contents' : 'none';
}
function clientInfoRows(client) {
  const contacts = (client.contacts || []).map((item, index) => {
    const name = item.name || `联系人 ${index + 1}`;
    return `${name}${item.phone ? `：${item.phone}` : ''}`;
  }).join('\n');
  const rows = [
    ['委托人类别', client.client_type],
    ['名称 / 姓名', client.name],
    [clientIdentityLabel(client.client_type), client.identity_code],
  ];
  if (client.client_type === '单位') rows.push(
    ['法定代表人', client.legal_representative],
    ['法定代表人职务', client.legal_representative_title],
    ['注册资本', client.registered_capital],
    ['成立日期', client.establishment_date],
    ['登记状态', client.registration_status],
    ['企业性质', client.enterprise_nature],
    ['所属行业', client.industry],
    ['所属地区', client.region],
    ['经营范围', client.business_scope],
    ['工商数据来源', client.data_source ? `${client.data_source}${client.source_checked_at ? `（查询时间：${client.source_checked_at.replace('T', ' ')}）` : ''}` : ''],
  );
  rows.push(
    ['联系地址', client.address],
    ['联系人及联系方式', contacts],
    ['开票信息', client.invoice_info],
  );
  return rows;
}
function clientCasesHtml(client) {
  const cases = client.cases || [];
  if (!cases.length) return '<div class="empty">暂无关联案件</div>';
  const activeCases = cases.filter(item => (item.source_status || 'active') !== 'archived');
  const archivedCases = cases.filter(item => item.source_status === 'archived');
  const groupHtml = (title, items) => `<section class="client-case-group">
    <div class="client-case-group-head"><span>${esc(title)}</span><span>${items.length} 件</span></div>
    ${items.length ? `<div class="client-case-list">${items.map(item => `
    <button class="client-case-card" type="button" onclick="openClientCase(${item.id})">
      <strong>${esc(item.title || '未命名案件')}</strong>
      <span class="client-case-summary">${esc(item.summary || '暂无案件综述')}</span>
    </button>
    `).join('')}</div>` : '<div class="empty compact">暂无案件</div>'}
  </section>`;
  return `${groupHtml('在办案件', activeCases)}${groupHtml('已归档案件', archivedCases)}`;
}
function clientFormHtml(client) {
  const contacts = client.contacts?.length ? client.contacts : [{ name: '', phone: '' }];
  return `<form class="client-form" id="clientInfoForm" onsubmit="event.preventDefault(); saveClient()">
    <div class="field"><label>委托人类别</label><select name="client_type" onchange="updateClientIdentityCodeLabel(this.value)">
      ${option('单位', '单位', client.client_type || '单位')}
      ${option('个人', '个人', client.client_type || '单位')}
      ${option('境外主体', '境外主体', client.client_type || '单位')}
      ${option('其他', '其他', client.client_type || '单位')}
    </select></div>
    <div class="field">
      <label>名称 / 姓名</label>
      <div class="client-ai-lookup-row">
        <input class="input" name="name" value="${esc(client.name || '')}" required>
        <div class="client-ai-lookup-actions">
          <button class="btn primary" type="button" onclick="importClientFromFinchina(this)">导入企业信息</button>
          <button class="btn" type="button" onclick="openOfficialClientLookup()">官方复核</button>
        </div>
      </div>
      <div class="client-ai-hint">财汇将按企业名称匹配并填入工商信息；保存前请核对匹配企业。重要信息可点击“官方复核”再次确认。</div>
    </div>
    <div class="field"><label>证件类型</label><input class="input" name="document_type" value="${esc(client.document_type || '')}" placeholder="居民身份证 / 统一社会信用代码"></div>
    <div class="field"><label id="clientIdentityCodeLabel">${esc(clientIdentityLabel(client.client_type || '单位'))}</label><input class="input" name="identity_code" value="${esc(client.identity_code || '')}"></div>
    <div class="field"><label>国别或地区</label><input class="input" name="nationality" value="${esc(client.nationality || '中国')}"></div>
    <div class="field"><label>性别</label><input class="input" name="gender" value="${esc(client.gender || '')}" placeholder="自然人填写"></div>
    <div class="field" id="clientLegalRepresentativeField" style="${(client.client_type || '单位') === '单位' ? '' : 'display:none'}"><label>法定代表人</label><input class="input" name="legal_representative" value="${esc(client.legal_representative || '')}"></div>
    <div class="field" id="clientLegalRepresentativeTitleField" style="${(client.client_type || '单位') === '单位' ? '' : 'display:none'}"><label>法定代表人职务（如有）</label><input class="input" name="legal_representative_title" value="${esc(client.legal_representative_title || '')}"></div>
    <div class="field" id="clientLegalRepresentativeField" style="${(client.client_type || '单位') === '单位' ? '' : 'display:none'}"><label>法定代表人证件类型</label><input class="input" name="legal_representative_document_type" value="${esc(client.legal_representative_document_type || '')}"></div>
    <div class="field" id="clientLegalRepresentativeField" style="${(client.client_type || '单位') === '单位' ? '' : 'display:none'}"><label>法定代表人证件号码</label><input class="input" name="legal_representative_document_number" value="${esc(client.legal_representative_document_number || '')}"></div>
    <div class="field" id="clientLegalRepresentativeField" style="${(client.client_type || '单位') === '单位' ? '' : 'display:none'}"><label>法定代表人联系电话</label><input class="input" name="legal_representative_mobile" value="${esc(client.legal_representative_mobile || '')}"></div>
    <div id="clientCompanyProfileFields" style="${(client.client_type || '单位') === '单位' ? 'display:contents' : 'display:none'}">
      <div class="field"><label>注册资本</label><input class="input" name="registered_capital" value="${esc(client.registered_capital || '')}"></div>
      <div class="field"><label>成立日期</label><input class="input" type="date" name="establishment_date" value="${esc(client.establishment_date || '')}"></div>
      <div class="field"><label>登记状态</label><input class="input" name="registration_status" value="${esc(client.registration_status || '')}"></div>
      <div class="field"><label>企业性质</label><input class="input" name="enterprise_nature" value="${esc(client.enterprise_nature || '')}"></div>
      <div class="field"><label>所属行业</label><input class="input" name="industry" value="${esc(client.industry || '')}"></div>
      <div class="field"><label>所属地区</label><input class="input" name="region" value="${esc(client.region || '')}"></div>
      <div class="field"><label>经营范围</label><textarea name="business_scope">${esc(client.business_scope || '')}</textarea></div>
      <input type="hidden" name="data_source" value="${esc(client.data_source || '')}">
      <input type="hidden" name="source_checked_at" value="${esc(client.source_checked_at || '')}">
    </div>
    <div class="field"><label>联系地址</label><textarea name="address">${esc(client.address || '')}</textarea></div>
    <div class="field">
      <label>联系人及联系方式</label>
      <div class="client-contact-rows" id="clientContactRows">${contacts.map(clientContactRowHtml).join('')}</div>
      <button class="btn" type="button" onclick="addClientContactRow()">新增一组联系人</button>
    </div>
    <div class="field"><label>开票信息</label><textarea name="invoice_info">${esc(client.invoice_info || '')}</textarea></div>
    <div class="client-detail-actions">
      <button class="btn primary" type="submit">保存</button>
      <button class="btn" type="button" onclick="cancelClientEdit()">取消</button>
    </div>
  </form>`;
}
function clientContactRowHtml(contact = {}) {
  return `<div class="client-contact-row">
    <input class="input" name="contact_name" value="${esc(contact.name || '')}" placeholder="联系人">
    <input class="input" name="contact_phone" value="${esc(contact.phone || '')}" placeholder="联系电话 / 邮箱 / 其他联系方式">
    <button class="btn" type="button" onclick="removeClientContactRow(this)" title="删除该联系人" aria-label="删除该联系人"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>
  </div>`;
}
function addClientContactRow() {
  $('clientContactRows')?.insertAdjacentHTML('beforeend', clientContactRowHtml());
}
function removeClientContactRow(button) {
  const rows = $('clientContactRows');
  button.closest('.client-contact-row')?.remove();
  if (rows && !rows.querySelector('.client-contact-row')) {
    rows.insertAdjacentHTML('beforeend', clientContactRowHtml());
  }
}
function openOfficialClientLookup() {
  const form = $('clientInfoForm');
  const name = form?.querySelector('[name="name"]')?.value.trim() || '';
  if (!name) return toast('请先填写委托人名称');
  navigator.clipboard?.writeText(name).catch(() => {});
  window.open('https://aiqicha.baidu.com/', '_blank', 'noopener,noreferrer');
  toast('委托人名称已复制，正在使用默认浏览器打开爱企查');
}
let finchinaCompanyCandidates = [];
let finchinaProfileTarget = 'client';
function closeFinchinaCandidateModal() {
  $('finchinaCandidateModal')?.remove();
  finchinaCompanyCandidates = [];
}
function renderFinchinaCandidateList(filterText = '') {
  const host = $('finchinaCandidateList');
  if (!host) return;
  const keyword = String(filterText || '').trim().toLowerCase();
  const visible = finchinaCompanyCandidates
    .map((item, index) => ({ ...item, index }))
    .filter(item => !keyword || String(item.name || '').toLowerCase().includes(keyword));
  host.innerHTML = visible.length ? visible.map(item => `
    <button class="finchina-candidate-item" type="button" onclick="selectFinchinaCandidate(${item.index}, this)">
      <strong>${esc(item.name || '')}</strong><span>选择</span>
    </button>`).join('') : '<div class="finchina-candidate-empty">没有符合当前筛选的企业</div>';
}
function openFinchinaCandidateModal(data, target = 'client') {
  closeFinchinaCandidateModal();
  finchinaProfileTarget = target;
  finchinaCompanyCandidates = Array.isArray(data.candidates) ? data.candidates : [];
  const returned = Number(data.returned || finchinaCompanyCandidates.length);
  const total = Number(data.total || returned);
  document.body.insertAdjacentHTML('beforeend', `
    <div class="finchina-candidate-modal" id="finchinaCandidateModal" role="dialog" aria-modal="true" aria-label="选择匹配企业">
      <section class="finchina-candidate-dialog">
        <div class="finchina-candidate-head">
          <div><strong>选择匹配企业</strong><span>“${esc(data.query || '')}”共匹配 ${total} 家企业${data.truncated ? `，当前显示前 ${returned} 家` : ''}</span></div>
          <button class="btn" type="button" onclick="closeFinchinaCandidateModal()">关闭</button>
        </div>
        <div class="finchina-candidate-toolbar">
          <input class="input" id="finchinaCandidateFilter" placeholder="在候选结果中继续筛选" oninput="renderFinchinaCandidateList(this.value)">
        </div>
        <div class="finchina-candidate-list" id="finchinaCandidateList"></div>
        <div class="finchina-candidate-foot">请选择准确的企业全称；点选后才会查询并填充工商档案，不会自动保存。</div>
      </section>
    </div>`);
  renderFinchinaCandidateList();
  setTimeout(() => $('finchinaCandidateFilter')?.focus(), 0);
}
function applyFinchinaCompanyProfile(data) {
  const form = $(finchinaProfileTarget === 'opponent' ? 'opponentInfoForm' : 'clientInfoForm');
  if (!form) return;
  const fields = [
    'name', 'identity_code', 'legal_representative', 'registered_capital',
    'establishment_date', 'registration_status', 'enterprise_nature', 'industry',
    'region', 'address', 'business_scope', 'data_source', 'source_checked_at',
  ];
  fields.forEach(field => {
    const input = form.querySelector(`[name="${field}"]`);
    if (input && data[field] !== undefined && data[field] !== null) input.value = data[field];
  });
}
async function selectFinchinaCandidate(index, button) {
  const candidate = finchinaCompanyCandidates[index];
  if (!candidate?.name) return;
  const originalText = button?.innerHTML || '';
  if (button) {
    button.disabled = true;
    button.innerHTML = `<strong>${esc(candidate.name)}</strong><span>正在导入…</span>`;
  }
  try {
    const profile = await api(`/api/case-manager/${finchinaProfileTarget === 'opponent' ? 'opponents' : 'clients'}/ai-lookup`, {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ action: 'profile', name: candidate.name }),
    });
    applyFinchinaCompanyProfile(profile);
    closeFinchinaCandidateModal();
    toast(`已导入“${profile.name || candidate.name}”的企业信息，请核对后保存`);
  } catch (error) {
    toast(error?.message || '财汇企业信息导入失败');
    if (button) {
      button.disabled = false;
      button.innerHTML = originalText;
    }
  }
}
async function importClientFromFinchina(button) {
  finchinaProfileTarget = 'client';
  const form = $('clientInfoForm');
  const clientType = form?.querySelector('[name="client_type"]')?.value || '';
  const nameInput = form?.querySelector('[name="name"]');
  const companyName = nameInput?.value.trim() || '';
  if (clientType !== '单位') return toast('财汇企业信息导入仅适用于单位客户');
  if (!companyName) return toast('请先输入法人客户名称');
  const originalText = button?.textContent || '导入企业信息';
  if (button) {
    button.disabled = true;
    button.textContent = '正在查询…';
  }
  try {
    const data = await api('/api/case-manager/clients/ai-lookup', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ action: 'search', name: companyName }),
    });
    if (!data.candidates?.length) return toast('财汇未找到匹配企业，请尝试更完整的名称');
    if (data.candidates.length === 1) {
      finchinaCompanyCandidates = data.candidates;
      await selectFinchinaCandidate(0, null);
      return;
    }
    openFinchinaCandidateModal(data, 'client');
  } catch (error) {
    toast(error?.message || '财汇企业信息导入失败');
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = originalText;
    }
  }
}
function renderClientDetail() {
  const host = $('clientDetail');
  if (!host) return;
  const client = state.selectedClient;
  if (!client) {
    host.innerHTML = '<div class="empty">请选择委托人，或点击“新增委托人”建立档案</div>';
    return;
  }
  const isNew = !client.id;
  host.innerHTML = `
    <div class="client-detail-head">
      <h2>${esc(isNew ? '新增委托人' : (client.name || '委托人详情'))}</h2>
      ${state.clientEditing ? '' : `<div class="client-detail-actions">
        <button class="btn" type="button" onclick="editClient(state.selectedClient)">修改</button>
        <button class="btn danger" type="button" onclick="deleteClient()">删除</button>
      </div>`}
    </div>
    <div class="client-detail-grid">
      <section class="client-info-card">
        <div class="client-card-title">委托人信息</div>
        ${state.clientEditing
          ? clientFormHtml(client)
          : `<dl class="client-info-list">${clientInfoRows(client).map(([label, value]) => `<dt>${esc(label)}</dt><dd>${esc(value || '-')}</dd>`).join('')}</dl>`}
      </section>
      <section class="client-cases-card">
        <div class="client-card-title">关联案件（${client.case_count || 0}）</div>
        ${clientCasesHtml(client)}
      </section>
    </div>`;
}
function editClient(client = null) {
  state.selectedClient = client
    ? { ...client }
    : { client_type: '单位', name: '', identity_code: '', address: '', legal_representative: '', registered_capital: '', establishment_date: '', registration_status: '', business_scope: '', enterprise_nature: '', industry: '', region: '', data_source: '', source_checked_at: '', contacts: [{ name: '', phone: '' }], invoice_info: '', cases: [], case_count: 0 };
  state.clientEditing = true;
  renderClientList();
  renderClientDetail();
  setTimeout(() => $('clientInfoForm')?.querySelector('[name="name"]')?.focus(), 0);
}
function cancelClientEdit() {
  const clientId = state.selectedClient?.id;
  if (clientId) selectClient(clientId);
  else loadClients();
}
async function saveClient() {
  const form = $('clientInfoForm');
  if (!form) return;
  const body = {};
  form.querySelectorAll('input,textarea,select').forEach(el => {
    if (!el.closest('.client-contact-row')) body[el.name] = el.value;
  });
  body.contacts = [...form.querySelectorAll('.client-contact-row')].map(row => ({
    name: row.querySelector('[name="contact_name"]')?.value || '',
    phone: row.querySelector('[name="contact_phone"]')?.value || '',
  })).filter(item => item.name.trim() || item.phone.trim());
  if (!String(body.name || '').trim()) return toast('请填写委托人名称或姓名');
  const existingId = state.selectedClient?.id;
  const saved = await api(
    existingId ? `/api/case-manager/clients/${existingId}` : '/api/case-manager/clients',
    { method: existingId ? 'PUT' : 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) }
  );
  state.selectedClient = saved;
  state.clientEditing = false;
  toast('委托人已保存');
  await loadClients(saved.id);
  loadList();
}
async function deleteClient() {
  const client = state.selectedClient;
  if (!client?.id) return;
  if (!confirm(`确定删除委托人“${client.name}”吗？\n\n不会删除案件，但会从 ${client.case_count || 0} 个关联案件中移除该委托人。`)) return;
  if (!confirm('请再次确认：删除委托人档案及案件关联后无法撤销。')) return;
  await api(`/api/case-manager/clients/${client.id}`, { method: 'DELETE' });
  toast('委托人已删除');
  state.selectedClient = null;
  await loadClients();
  loadList();
}
function openClientCase(caseId) {
  closeClientManager();
  openDetail('cases', caseId);
}

async function openOpponentManager(preferredId = null) {
  if (!requireOnlineAction()) return;
  const manager = $('opponentManager');
  manager.classList.add('show');
  manager.setAttribute('aria-hidden', 'false');
  state.opponentEditing = false;
  notifyCaseManagerContext('对方管理', '对方管理');
  rememberOpenManager('opponent');
  bindManagerScrollRemember('opponent');
  await loadOpponents(preferredId || state.selectedOpponent?.id || null);
}
function closeOpponentManager() {
  const manager = $('opponentManager');
  manager.classList.remove('show');
  manager.setAttribute('aria-hidden', 'true');
  state.opponentEditing = false;
  notifyCaseManagerContext(currentCaseManagerPageLabel());
  forgetOpenManager();
}
let opponentSearchTimer = null;
function debounceOpponentSearch(value) {
  state.opponentQ = value || '';
  clearTimeout(opponentSearchTimer);
  opponentSearchTimer = setTimeout(() => loadOpponents(), 240);
}
async function loadOpponents(preferredId = null) {
  const params = new URLSearchParams();
  if (state.opponentQ) params.set('q', state.opponentQ);
  const data = await api(`/api/case-manager/opponents?${params}`);
  state.opponents = data.items || [];
  renderOpponentList();
  const targetId = preferredId || state.selectedOpponent?.id || state.opponents[0]?.id;
  if (targetId && state.opponents.some(item => Number(item.id) === Number(targetId))) {
    await selectOpponent(targetId);
  } else {
    state.selectedOpponent = null;
    state.opponentEditing = false;
    renderOpponentDetail();
  }
}
function renderOpponentList() {
  const host = $('opponentList');
  if (!host) return;
  if (!state.opponents.length) {
    host.innerHTML = '<div class="empty">暂无对方</div>';
    return;
  }
  host.innerHTML = state.opponents.map(item => `
    <button class="client-list-item ${Number(state.selectedOpponent?.id) === Number(item.id) ? 'active' : ''}"
            type="button" onclick="selectOpponent(${item.id})">
      <span class="client-list-item-head">
        <strong>${esc(item.name || '未命名对方')}</strong>
        <span class="client-case-count">在办${item.active_case_count || 0}</span>
      </span>
      <span class="client-list-item-meta">${esc(item.opponent_type || '未分类')} · 共${item.case_count || 0}案 · ${esc(item.contact_person || item.phone || '暂无联系人')}</span>
    </button>
  `).join('');
}
async function selectOpponent(opponentId) {
  state.selectedOpponent = await api(`/api/case-manager/opponents/${opponentId}`);
  state.opponentEditing = false;
  rememberOpenManager('opponent', { selectedId: Number(opponentId) });
  renderOpponentList();
  renderOpponentDetail();
}
function updateOpponentIdentityCodeLabel(opponentType) {
  const label = $('opponentIdentityCodeLabel');
  if (label) label.textContent = clientIdentityLabel(opponentType);
  const representativeField = $('opponentLegalRepresentativeField');
  if (representativeField) representativeField.style.display = opponentType === '单位' ? '' : 'none';
  const companyProfileFields = $('opponentCompanyProfileFields');
  if (companyProfileFields) companyProfileFields.style.display = opponentType === '单位' ? 'contents' : 'none';
}
function opponentInfoRows(item) {
  const contacts = (item.contacts || []).map((contact, index) => {
    const name = contact.name || `联系人 ${index + 1}`;
    return `${name}${contact.phone ? `：${contact.phone}` : ''}`;
  }).join('\n');
  const rows = [
    ['对方类别', item.opponent_type],
    ['名称 / 姓名', item.name],
    [clientIdentityLabel(item.opponent_type), item.identity_code],
  ];
  if (item.opponent_type === '单位') rows.push(
    ['法定代表人', item.legal_representative],
    ['注册资本', item.registered_capital],
    ['成立日期', item.establishment_date],
    ['登记状态', item.registration_status],
    ['企业性质', item.enterprise_nature],
    ['所属行业', item.industry],
    ['所属地区', item.region],
    ['经营范围', item.business_scope],
    ['工商数据来源', item.data_source ? `${item.data_source}${item.source_checked_at ? `（查询时间：${item.source_checked_at.replace('T', ' ')}）` : ''}` : ''],
  );
  rows.push(
    ['联系地址', item.address],
    ['联系人及联系方式', contacts],
    ['备注', item.notes],
  );
  return rows;
}
function opponentCasesHtml(item) {
  const cases = item.cases || [];
  if (!cases.length) return '<div class="empty">暂无关联案件</div>';
  const activeCases = cases.filter(entry => (entry.source_status || 'active') !== 'archived');
  const archivedCases = cases.filter(entry => entry.source_status === 'archived');
  const groupHtml = (title, items) => `<section class="client-case-group">
    <div class="client-case-group-head"><span>${esc(title)}</span><span>${items.length} 件</span></div>
    ${items.length ? `<div class="client-case-list">${items.map(entry => `
      <button class="client-case-card" type="button" onclick="openOpponentCase(${entry.id})">
        <strong>${esc(entry.title || '未命名案件')}</strong>
        <span class="client-case-summary">${esc(entry.summary || '暂无案件综述')}</span>
      </button>`).join('')}</div>` : '<div class="empty compact">暂无案件</div>'}
  </section>`;
  return `${groupHtml('在办案件', activeCases)}${groupHtml('已归档案件', archivedCases)}`;
}
function opponentContactRowHtml(contact = {}) {
  return `<div class="client-contact-row">
    <input class="input" name="opponent_contact_name" value="${esc(contact.name || '')}" placeholder="联系人">
    <input class="input" name="opponent_contact_phone" value="${esc(contact.phone || '')}" placeholder="联系电话 / 邮箱 / 其他联系方式">
    <button class="btn" type="button" onclick="removeOpponentContactRow(this)" title="删除该联系人" aria-label="删除该联系人"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>
  </div>`;
}
function opponentFormHtml(item) {
  opponentProfilePastedFiles = [];
  const contacts = item.contacts?.length ? item.contacts : [{ name: '', phone: '' }];
  const type = item.opponent_type || '单位';
  return `<form class="client-form" id="opponentInfoForm" onsubmit="event.preventDefault(); saveOpponent()" onpaste="pasteOpponentProfileScreenshot(event)">
    <div class="opponent-ai-recognizer">
      <div class="opponent-ai-copy">
        <strong>截图智能填充</strong>
        <span>粘贴用户信息截图，自动识别单位或自然人并填入下方字段</span>
      </div>
      <div class="notice-ai-actions">
        <button class="btn primary" type="button" id="recognizeOpponentBtn" onclick="recognizeOpponentProfile()">粘贴截图识别</button>
        <label class="btn opponent-file-button">选择图片<input id="opponentProfileFiles" type="file" accept=".pdf,image/*,.txt" multiple onchange="updateOpponentProfilePasteStatus()"></label>
        <button class="btn" type="button" onclick="clearOpponentProfileRecognition()">清空</button>
      </div>
      <div class="notice-paste-status" id="opponentProfilePasteStatus">可在表单任意位置按 ⌘V 粘贴截图</div>
      <div class="notice-ai-result" id="opponentProfileResult"></div>
    </div>
    <div class="field"><label>对方类别</label><select name="opponent_type" onchange="updateOpponentIdentityCodeLabel(this.value)">
      ${option('单位', '单位', type)}${option('个人', '个人', type)}${option('境外主体', '境外主体', type)}${option('其他', '其他', type)}
    </select></div>
    <div class="field">
      <label>名称 / 姓名</label>
      <div class="client-ai-lookup-row">
        <input class="input" name="name" value="${esc(item.name || '')}" required>
        <div class="client-ai-lookup-actions">
          <button class="btn primary" type="button" onclick="importOpponentFromFinchina(this)">导入企业信息</button>
          <button class="btn" type="button" onclick="openOfficialOpponentLookup()">官方复核</button>
        </div>
      </div>
      <div class="client-ai-hint">财汇将按企业名称匹配并填入工商信息；保存前请核对匹配企业。重要信息可点击“官方复核”再次确认。</div>
    </div>
    <div class="field"><label>证件类型</label><input class="input" name="document_type" value="${esc(item.document_type || '')}" placeholder="居民身份证 / 统一社会信用代码"></div>
    <div class="field"><label id="opponentIdentityCodeLabel">${esc(clientIdentityLabel(type))}</label><input class="input" name="identity_code" value="${esc(item.identity_code || '')}"></div>
    <div class="field"><label>国别或地区</label><input class="input" name="nationality" value="${esc(item.nationality || '中国')}"></div>
    <div class="field"><label>性别</label><input class="input" name="gender" value="${esc(item.gender || '')}" placeholder="自然人填写"></div>
    <div class="field" id="opponentLegalRepresentativeField" style="${type === '单位' ? '' : 'display:none'}"><label>法定代表人</label><input class="input" name="legal_representative" value="${esc(item.legal_representative || '')}"></div>
    <div class="field" id="opponentLegalRepresentativeField" style="${type === '单位' ? '' : 'display:none'}"><label>法定代表人证件类型</label><input class="input" name="legal_representative_document_type" value="${esc(item.legal_representative_document_type || '')}"></div>
    <div class="field" id="opponentLegalRepresentativeField" style="${type === '单位' ? '' : 'display:none'}"><label>法定代表人证件号码</label><input class="input" name="legal_representative_document_number" value="${esc(item.legal_representative_document_number || '')}"></div>
    <div class="field" id="opponentLegalRepresentativeField" style="${type === '单位' ? '' : 'display:none'}"><label>法定代表人联系电话</label><input class="input" name="legal_representative_mobile" value="${esc(item.legal_representative_mobile || '')}"></div>
    <div id="opponentCompanyProfileFields" style="${type === '单位' ? 'display:contents' : 'display:none'}">
      <div class="field"><label>注册资本</label><input class="input" name="registered_capital" value="${esc(item.registered_capital || '')}"></div>
      <div class="field"><label>成立日期</label><input class="input" type="date" name="establishment_date" value="${esc(item.establishment_date || '')}"></div>
      <div class="field"><label>登记状态</label><input class="input" name="registration_status" value="${esc(item.registration_status || '')}"></div>
      <div class="field"><label>企业性质</label><input class="input" name="enterprise_nature" value="${esc(item.enterprise_nature || '')}"></div>
      <div class="field"><label>所属行业</label><input class="input" name="industry" value="${esc(item.industry || '')}"></div>
      <div class="field"><label>所属地区</label><input class="input" name="region" value="${esc(item.region || '')}"></div>
      <div class="field"><label>经营范围</label><textarea name="business_scope">${esc(item.business_scope || '')}</textarea></div>
      <input type="hidden" name="data_source" value="${esc(item.data_source || '')}">
      <input type="hidden" name="source_checked_at" value="${esc(item.source_checked_at || '')}">
    </div>
    <div class="field"><label>联系地址</label><textarea name="address">${esc(item.address || '')}</textarea></div>
    <div class="field">
      <label>联系人及联系方式</label>
      <div class="client-contact-rows" id="opponentContactRows">${contacts.map(opponentContactRowHtml).join('')}</div>
      <button class="btn" type="button" onclick="addOpponentContactRow()">新增一组联系人</button>
    </div>
    <div class="field"><label>备注</label><textarea name="notes">${esc(item.notes || '')}</textarea></div>
    <div class="client-detail-actions">
      <button class="btn primary" type="submit">保存</button>
      <button class="btn" type="button" onclick="cancelOpponentEdit()">取消</button>
    </div>
  </form>`;
}
let opponentProfilePastedFiles = [];
function pasteOpponentProfileScreenshot(event) {
  const imageFiles = [...(event.clipboardData?.items || [])]
    .filter(item => item.kind === 'file' && (item.type || '').startsWith('image/'))
    .map(item => item.getAsFile())
    .filter(Boolean);
  if (!imageFiles.length) return;
  event.preventDefault();
  const stamp = new Date().toISOString().replace(/[-:TZ.]/g, '').slice(0, 14);
  const renamed = imageFiles.map((file, index) => {
    const extension = (file.type || '').split('/')[1]?.replace('jpeg', 'jpg') || 'png';
    return new File([file], `对方资料-${stamp}${imageFiles.length > 1 ? `-${index + 1}` : ''}.${extension}`, {
      type: file.type || 'image/png',
      lastModified: Date.now(),
    });
  });
  opponentProfilePastedFiles.push(...renamed);
  updateOpponentProfilePasteStatus();
  toast(`已粘贴 ${renamed.length} 张用户信息截图`);
  recognizeOpponentProfile();
}
function opponentProfileFiles() {
  return [...($('opponentProfileFiles')?.files || []), ...opponentProfilePastedFiles];
}
function updateOpponentProfilePasteStatus() {
  const status = $('opponentProfilePasteStatus');
  if (!status) return;
  const files = opponentProfileFiles();
  status.classList.toggle('has-files', files.length > 0);
  status.textContent = files.length
    ? `已添加 ${files.length} 个文件：${files.map(file => file.name).join('、')}`
    : '可在表单任意位置按 ⌘V 粘贴截图';
}
function clearOpponentProfileRecognition() {
  opponentProfilePastedFiles = [];
  if ($('opponentProfileFiles')) $('opponentProfileFiles').value = '';
  updateOpponentProfilePasteStatus();
  const result = $('opponentProfileResult');
  if (result) {
    result.classList.remove('show');
    result.innerHTML = '';
  }
}
function applyOpponentRecognition(data) {
  const form = $('opponentInfoForm');
  const item = data.item || {};
  if (!form) return;
  const type = ['单位', '个人', '境外主体', '其他'].includes(item.opponent_type) ? item.opponent_type : '';
  if (type) {
    const typeSelect = form.querySelector('[name="opponent_type"]');
    if (typeSelect) typeSelect.value = type;
    updateOpponentIdentityCodeLabel(type);
  }
  [
    'name', 'identity_code', 'address', 'legal_representative', 'registered_capital',
    'establishment_date', 'registration_status', 'business_scope', 'enterprise_nature',
    'industry', 'region', 'notes',
  ].forEach(name => {
    const input = form.querySelector(`[name="${name}"]`);
    if (input && item[name]) input.value = item[name];
  });
  if (Array.isArray(item.contacts) && item.contacts.length) {
    const rows = $('opponentContactRows');
    if (rows) rows.innerHTML = item.contacts.map(opponentContactRowHtml).join('');
  }
}
function opponentRecognitionSummary(data) {
  const item = data.item || {};
  const ai = data.ai || {};
  const typeLabel = item.opponent_type === '个人' ? '自然人' : (item.opponent_type || '未确定');
  const aiStatus = ai.used
    ? `AI 增强：${esc(['deepseek-flash', 'deepseek-v4-flash'].includes(ai.model) ? 'DeepSeek V4.1 Flash' : ai.model || '已启用')}`
    : `AI 增强：<span style="color:#9a3412">暂不可用，已使用本机规则识别${ai.error ? `（${esc(ai.error)}）` : ''}</span>`;
  return `<strong>识别完成，请核对后保存</strong>
    <br>主体类型：${esc(typeLabel)}　置信度：${esc(data.confidence || 0)}%
    <br>名称 / 姓名：${esc(item.name || '-')}
    <br>证件号码：${esc(item.identity_code || '-')}
    <br>${aiStatus}`;
}
async function recognizeOpponentProfile() {
  if (!requireOnlineAction()) return;
  const files = opponentProfileFiles();
  if (!files.length) return toast('请先在表单中按 ⌘V 粘贴用户信息截图，或选择图片');
  if (files.length > 8) return toast('单次最多识别 8 张截图或文件');
  const button = $('recognizeOpponentBtn');
  const result = $('opponentProfileResult');
  const form = new FormData();
  files.forEach(file => form.append('files', file));
  if (button) {
    button.disabled = true;
    button.textContent = '正在识别…';
  }
  if (result) {
    result.classList.add('show');
    result.textContent = '正在使用本机 OCR 与 DeepSeek V4.1 Flash 识别对方资料…';
  }
  try {
    const data = await api('/api/case-manager/opponents/recognize', { method: 'POST', body: form });
    applyOpponentRecognition(data);
    if (result) result.innerHTML = opponentRecognitionSummary(data);
    toast('已自动区分主体并填入对方信息，请核对后保存');
  } catch (error) {
    if (result) result.innerHTML = `<strong>识别失败</strong><br>${esc(error?.message || '请稍后重试')}`;
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = '重新识别';
    }
  }
}
function addOpponentContactRow() {
  $('opponentContactRows')?.insertAdjacentHTML('beforeend', opponentContactRowHtml());
}
function removeOpponentContactRow(button) {
  const rows = $('opponentContactRows');
  button.closest('.client-contact-row')?.remove();
  if (rows && !rows.querySelector('.client-contact-row')) rows.insertAdjacentHTML('beforeend', opponentContactRowHtml());
}
function openOfficialOpponentLookup() {
  const form = $('opponentInfoForm');
  const name = form?.querySelector('[name="name"]')?.value.trim() || '';
  if (!name) return toast('请先填写对方名称');
  navigator.clipboard?.writeText(name).catch(() => {});
  window.open('https://aiqicha.baidu.com/', '_blank', 'noopener,noreferrer');
  toast('对方名称已复制，正在使用默认浏览器打开爱企查');
}
async function importOpponentFromFinchina(button) {
  finchinaProfileTarget = 'opponent';
  const form = $('opponentInfoForm');
  const opponentType = form?.querySelector('[name="opponent_type"]')?.value || '';
  const companyName = form?.querySelector('[name="name"]')?.value.trim() || '';
  if (opponentType !== '单位') return toast('财汇企业信息导入仅适用于单位对方');
  if (!companyName) return toast('请先输入对方单位名称');
  const originalText = button?.textContent || '导入企业信息';
  if (button) {
    button.disabled = true;
    button.textContent = '正在查询…';
  }
  try {
    const data = await api('/api/case-manager/opponents/ai-lookup', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ action: 'search', name: companyName }),
    });
    if (!data.candidates?.length) return toast('财汇未找到匹配企业，请尝试更完整的名称');
    if (data.candidates.length === 1) {
      finchinaCompanyCandidates = data.candidates;
      await selectFinchinaCandidate(0, null);
      return;
    }
    openFinchinaCandidateModal(data, 'opponent');
  } catch (error) {
    toast(error?.message || '财汇企业信息导入失败');
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = originalText;
    }
  }
}
function renderOpponentDetail() {
  const host = $('opponentDetail');
  if (!host) return;
  const item = state.selectedOpponent;
  if (!item) {
    host.innerHTML = '<div class="empty">请选择对方，或点击“新增对方”建立档案</div>';
    return;
  }
  const isNew = !item.id;
  host.innerHTML = `
    <div class="client-detail-head">
      <h2>${esc(isNew ? '新增对方' : (item.name || '对方详情'))}</h2>
      ${state.opponentEditing ? '' : `<div class="client-detail-actions">
        <button class="btn" type="button" onclick="editOpponent(state.selectedOpponent)">修改</button>
        <button class="btn danger" type="button" onclick="deleteOpponent()">删除</button>
      </div>`}
    </div>
    <div class="client-detail-grid">
      <section class="client-info-card">
        <div class="client-card-title">对方信息</div>
        ${state.opponentEditing ? opponentFormHtml(item) : `<dl class="client-info-list">${opponentInfoRows(item).map(([label, value]) => `<dt>${esc(label)}</dt><dd>${esc(value || '-')}</dd>`).join('')}</dl>`}
      </section>
      <section class="client-cases-card">
        <div class="client-card-title">关联案件（${item.case_count || 0}）</div>
        ${opponentCasesHtml(item)}
      </section>
    </div>`;
}
function editOpponent(item = null) {
  state.selectedOpponent = item ? { ...item } : {
    opponent_type: '单位', name: '', identity_code: '', address: '', legal_representative: '',
    registered_capital: '', establishment_date: '', registration_status: '', business_scope: '',
    enterprise_nature: '', industry: '', region: '', data_source: '', source_checked_at: '',
    contacts: [{ name: '', phone: '' }], notes: '', cases: [], case_count: 0,
  };
  state.opponentEditing = true;
  renderOpponentList();
  renderOpponentDetail();
  setTimeout(() => $('opponentInfoForm')?.querySelector('[name="name"]')?.focus(), 0);
}
function cancelOpponentEdit() {
  const opponentId = state.selectedOpponent?.id;
  if (opponentId) selectOpponent(opponentId);
  else loadOpponents();
}
async function saveOpponent() {
  const form = $('opponentInfoForm');
  if (!form) return;
  const body = {};
  form.querySelectorAll('input,textarea,select').forEach(el => {
    if (!el.closest('.client-contact-row')) body[el.name] = el.value;
  });
  body.contacts = [...form.querySelectorAll('.client-contact-row')].map(row => ({
    name: row.querySelector('[name="opponent_contact_name"]')?.value || '',
    phone: row.querySelector('[name="opponent_contact_phone"]')?.value || '',
  })).filter(contact => contact.name.trim() || contact.phone.trim());
  if (!String(body.name || '').trim()) return toast('请填写对方名称或姓名');
  const existingId = state.selectedOpponent?.id;
  const saved = await api(
    existingId ? `/api/case-manager/opponents/${existingId}` : '/api/case-manager/opponents',
    { method: existingId ? 'PUT' : 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) }
  );
  state.selectedOpponent = saved;
  state.opponentEditing = false;
  toast('对方已保存');
  await loadOpponents(saved.id);
  loadList();
}
async function deleteOpponent() {
  const item = state.selectedOpponent;
  if (!item?.id) return;
  if (!confirm(`确定删除对方“${item.name}”吗？\n\n不会删除案件，但会从 ${item.case_count || 0} 个关联案件中移除该对方。`)) return;
  if (!confirm('请再次确认：删除对方档案及案件关联后无法撤销。')) return;
  await api(`/api/case-manager/opponents/${item.id}`, { method: 'DELETE' });
  toast('对方已删除');
  state.selectedOpponent = null;
  await loadOpponents();
  loadList();
}
function openOpponentCase(caseId) {
  closeOpponentManager();
  openDetail('cases', caseId);
}

function option(value, label, selected, menuLabel = '') {
  return `<option value="${esc(value)}" ${menuLabel ? `label="${esc(menuLabel)}"` : ''} ${value === selected ? 'selected' : ''}>${esc(label)}</option>`;
}
