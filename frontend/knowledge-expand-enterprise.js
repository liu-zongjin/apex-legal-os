// ── 企业尽调 ───────────────────────────────────
const ENTERPRISE_CATEGORY_META = {
  judicial:'司法案件', dishonest:'失信执行', penalty:'监管处罚', changes:'工商变更', ownership:'股权关系',
  encumbrance:'质押抵押', guarantee:'担保风险', overdue:'票债风险', rating:'主体评级', finance:'财务指标', news:'企业舆情'
};
const ENTERPRISE_PRESETS = {
  core:['judicial','dishonest','penalty','encumbrance','overdue','news'],
  litigation:['judicial','dishonest','penalty'],
  credit:['ownership','encumbrance','guarantee','overdue','rating','finance'],
  full:Object.keys(ENTERPRISE_CATEGORY_META)
};
const ENTERPRISE_CREDIT_CODE = /^[0-9A-HJ-NPQRTUWXY]{18}$/i;
let enterpriseSelectedCompanies = new Set();
let enterpriseCompanies = [];
let enterpriseActiveCompany = -1;
let enterpriseCompanySearchTimer;
let enterpriseCompanyRequest;
let enterpriseSearchRequest;
let enterpriseLastData = null;
let enterpriseLastConfig = null;
let enterpriseFollowedTask = null;
let enterpriseView = 'all';
let enterpriseResultCategory = '';
let enterpriseSortByTime = false;
let enterpriseResultLimit = 25;

function openEnterpriseIntelligence() {
  closeEnterpriseCompanyMenu();
  updateEnterpriseScope();
  setExploreView('enterprise');
}

function enterpriseCompanyTokens() {
  return document.getElementById('enterpriseCompanySearch').value.split(/[、，,\n]/).map(value => value.trim());
}

function enterpriseCreditCode(value) {
  const normalized = String(value || '').normalize('NFKC').trim().toUpperCase();
  return ENTERPRISE_CREDIT_CODE.test(normalized) ? normalized : '';
}

function enterEnterpriseCompanyMenu() {
  document.getElementById('enterpriseCompanies').hidden = false;
  document.getElementById('enterpriseCompanySearch').setAttribute('aria-expanded', 'true');
  document.getElementById('enterpriseArchiveBtn').setAttribute('aria-expanded', 'true');
}

function closeEnterpriseCompanyMenu() {
  clearTimeout(enterpriseCompanySearchTimer);
  enterpriseCompanyRequest?.abort();
  document.getElementById('enterpriseCompanies').hidden = true;
  const field = document.getElementById('enterpriseCompanySearch');
  field.setAttribute('aria-expanded', 'false');
  field.removeAttribute('aria-activedescendant');
  document.getElementById('enterpriseArchiveBtn').setAttribute('aria-expanded', 'false');
  enterpriseActiveCompany = -1;
}

function toggleEnterpriseCompanyMenu() {
  if (!document.getElementById('enterpriseCompanies').hidden) {
    closeEnterpriseCompanyMenu();
    return;
  }
  document.getElementById('enterpriseCompanySearch').focus();
  filterEnterpriseCompanies(0);
}

async function fetchEnterpriseCompanies(keyword, signal) {
  const response = await fetch(`/api/knowledge-expand/enterprise-options?q=${encodeURIComponent(keyword)}`, {signal});
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || '企业档案读取失败');
  return data;
}

function filterEnterpriseCompanies(delay = 160) {
  clearTimeout(enterpriseCompanySearchTimer);
  enterpriseCompanyRequest?.abort();
  const request = new AbortController();
  enterpriseCompanyRequest = request;
  const list = document.getElementById('enterpriseCompanyList');
  const message = document.getElementById('enterpriseCompanyMessage');
  const token = enterpriseCompanyTokens().at(-1);
  const keyword = enterpriseCreditCode(token) || token;
  enterpriseActiveCompany = -1;
  enterpriseCompanies = [];
  document.getElementById('enterpriseCompanySearch').removeAttribute('aria-activedescendant');
  list.replaceChildren();
  message.textContent = '正在查找企业档案…';
  enterEnterpriseCompanyMenu();
  enterpriseCompanySearchTimer = setTimeout(async () => {
    try {
      const data = await fetchEnterpriseCompanies(keyword, request.signal);
      if (request.signal.aborted) return;
      enterpriseCompanies = (data.companies || []).filter(company => !enterpriseSelectedCompanies.has(company.name));
      if (!enterpriseCompanies.length) {
        message.textContent = data.companies?.length ? '匹配的企业已选中' : keyword ? '档案内未匹配，可直接查询企业全称' : '客户和对方档案中暂无可选企业';
        return;
      }
      message.textContent = keyword ? `档案匹配 ${Number(data.total || enterpriseCompanies.length)} 家` : '最近维护的客户与对方档案';
      list.innerHTML = enterpriseCompanies.map((company, index) => `<div class="enterprise-company-option" role="option" aria-selected="false" id="enterpriseCompanyOption${index}" data-enterprise-company="${index}"><strong>${escHtml(company.name)}</strong><small>${escHtml([company.library, company.region, company.identity_code].filter(Boolean).join(' · '))}</small></div>`).join('');
    } catch (error) {
      if (!request.signal.aborted) message.textContent = '无法读取企业档案，仍可直接查询企业全称';
    }
  }, delay);
}

function chooseEnterpriseCompany(index) {
  const company = enterpriseCompanies[index];
  if (!company) return;
  const input = document.getElementById('enterpriseCompanySearch');
  const previous = enterpriseCompanyTokens().slice(0, -1).filter(Boolean);
  const companies = new Set([...enterpriseSelectedCompanies, ...previous, company.name]);
  if (companies.size > 20) {
    closeEnterpriseCompanyMenu();
    showEnterpriseFormError('一次最多查询20家企业。');
    return;
  }
  enterpriseSelectedCompanies = companies;
  input.value = '';
  closeEnterpriseCompanyMenu();
  updateEnterpriseChoices();
  input.focus();
}

function updateEnterpriseChoices() {
  const chips = document.getElementById('enterpriseSelectedChips');
  chips.innerHTML = [...enterpriseSelectedCompanies].map(name => `<span class="enterprise-company-chip"><span>${escHtml(name)}</span><button type="button" data-company="${escAttr(name)}" onclick="removeEnterpriseCompany(this.dataset.company)" aria-label="移除 ${escAttr(name)}"><i class="apex-close-icon-sm" aria-hidden="true"></i></button></span>`).join('');
}

function removeEnterpriseCompany(name) {
  enterpriseSelectedCompanies.delete(name);
  updateEnterpriseChoices();
  document.getElementById('enterpriseCompanySearch').focus();
}

function enterpriseCompanyKeys(event) {
  if (event.isComposing || event.keyCode === 229) return;
  const open = !document.getElementById('enterpriseCompanies').hidden;
  if (event.key === 'Escape' && open) {
    event.preventDefault();
    closeEnterpriseCompanyMenu();
  } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    if (!open) {
      filterEnterpriseCompanies(0);
      return;
    }
    const options = [...document.querySelectorAll('#enterpriseCompanyList [role="option"]')];
    if (!options.length) return;
    const next = enterpriseActiveCompany + (event.key === 'ArrowUp' ? -1 : 1);
    enterpriseActiveCompany = next < 0 ? options.length - 1 : next % options.length;
    options.forEach((option, index) => option.setAttribute('aria-selected', String(index === enterpriseActiveCompany)));
    const selected = options[enterpriseActiveCompany];
    event.currentTarget.setAttribute('aria-activedescendant', selected.id);
    selected.scrollIntoView({block:'nearest'});
  } else if (event.key === 'Enter' && open && enterpriseActiveCompany >= 0) {
    event.preventDefault();
    chooseEnterpriseCompany(enterpriseActiveCompany);
  }
}

document.getElementById('enterpriseCompanySearch').addEventListener('input', () => {
  showEnterpriseFormError('');
  filterEnterpriseCompanies();
});
document.getElementById('enterpriseCompanySearch').addEventListener('keydown', enterpriseCompanyKeys);
document.getElementById('enterpriseCompanyList').addEventListener('click', event => {
  const option = event.target.closest('[data-enterprise-company]');
  if (option) chooseEnterpriseCompany(Number(option.dataset.enterpriseCompany));
});
document.addEventListener('click', event => {
  if (!document.getElementById('enterpriseCompanies').hidden && !event.target.closest('#enterpriseLookup')) closeEnterpriseCompanyMenu();
});
document.getElementById('enterpriseLookup').addEventListener('focusout', event => {
  if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) closeEnterpriseCompanyMenu();
});

function getEnterpriseConfig() {
  return {
    mode:'finchina',
    companies:[...new Set([...enterpriseSelectedCompanies, ...enterpriseCompanyTokens().filter(Boolean)])],
    categories:[...document.querySelectorAll('input[name="enterpriseCategory"]:checked')].map(input => input.value),
    days:Number(document.querySelector('input[name="enterpriseDays"]:checked').value),
    limit_per_category:Number(document.querySelector('input[name="enterpriseLimit"]:checked').value),
    domains:['企业情报'], sources:['财汇企业预警通'], keywords:{}
  };
}

function enterpriseCategoryLabel(category) { return ENTERPRISE_CATEGORY_META[category] || '企业情报'; }
function enterpriseRangeLabel(days) { return ({365:'近1年', 1095:'近3年'})[days] || `近${days}天`; }
function enterpriseOriginalUrl(raw) {
  const url = safeExploreUrl(raw);
  if (!url) return '';
  const parsed = new URL(url);
  return parsed.username || parsed.password ? '' : url;
}
function enterpriseRiskLabel(level) { return ({critical:'重大', high:'高', medium:'中', low:'低'})[level] || '待核验'; }

function enterpriseScopeKey(config) {
  return JSON.stringify([[...config.companies].sort(), [...config.categories].sort(), config.days, config.limit_per_category]);
}

function updateEnterpriseResultActions() {
  const waiting = Boolean(enterpriseSearchRequest);
  const monitor = document.getElementById('enterpriseRadarBtn');
  monitor.disabled = waiting || !enterpriseLastConfig;
  monitor.textContent = enterpriseLastConfig && enterpriseScopeKey(enterpriseLastConfig) === enterpriseFollowedTask?.scope
    ? '查看监测任务' : '关注这些企业';
  document.getElementById('enterpriseExportBtn').disabled = waiting || !enterpriseLastData || enterpriseLastData.coverage_status === 'failed'
    || enterpriseCoverageRows(enterpriseLastData, enterpriseLastConfig).every(row => row.status === 'failed');
}

function forgetEnterpriseFollowedTask(id) {
  if (enterpriseFollowedTask?.id !== Number(id)) return;
  enterpriseFollowedTask = null;
  updateEnterpriseResultActions();
}

function updateEnterpriseScope() {
  const {categories, days} = getEnterpriseConfig();
  document.getElementById('enterpriseScopeSummary').textContent = `${enterpriseRangeLabel(days)} · ${categories.length}项`;
  document.getElementById('enterpriseWindowNote').hidden = !categories.some(value => ['ownership','finance','encumbrance','overdue'].includes(value));
  document.querySelectorAll('[data-enterprise-preset]').forEach(button => {
    const preset = ENTERPRISE_PRESETS[button.dataset.enterprisePreset];
    button.setAttribute('aria-pressed', String(preset.length === categories.length && preset.every(value => categories.includes(value))));
  });
}

function applyEnterprisePreset(type) {
  applyEnterpriseCategories(ENTERPRISE_PRESETS[type]);
  showEnterpriseFormError('');
}

function applyEnterpriseCategories(categories) {
  document.querySelectorAll('input[name="enterpriseCategory"]').forEach(input => {
    input.checked = categories.includes(input.value);
  });
  updateEnterpriseScope();
}

function selectEnterpriseScopeValue(name, value, label) {
  const choices = [...document.querySelectorAll(`input[name="${name}"]`)];
  const existing = choices.find(input => Number(input.value) === value);
  if (existing) {
    existing.checked = true;
    return;
  }
  choices.find(input => input.dataset.restored)?.parentElement.remove();
  const extra = document.createElement('label');
  const input = document.createElement('input');
  Object.assign(input, {type:'radio', name, value, checked:true});
  input.dataset.restored = 'true';
  extra.append(input, label);
  choices[0].parentElement.parentElement.append(extra);
}

function applyEnterpriseRadarConfig(config) {
  enterpriseSearchRequest?.abort();
  enterpriseSearchRequest = null;
  setEnterpriseQueryPending(false);
  enterpriseLastData = null;
  enterpriseLastConfig = null;
  document.getElementById('enterpriseResults').hidden = true;
  closeEnterpriseCompanyMenu();
  enterpriseSelectedCompanies = new Set(config.companies || []);
  document.getElementById('enterpriseCompanySearch').value = '';
  updateEnterpriseChoices();
  const days = Number(config.days || 7);
  const limit = Number(config.limit_per_category || 50);
  selectEnterpriseScopeValue('enterpriseDays', days, enterpriseRangeLabel(days));
  selectEnterpriseScopeValue('enterpriseLimit', limit, `${limit}条`);
  applyEnterpriseCategories(config.categories || ['judicial','penalty','news']);
  showEnterpriseFormError('');
  updateEnterpriseResultActions();
}
function refreshEnterpriseResults() {
  enterpriseResultLimit = 25;
  renderEnterpriseResultList();
}

function switchEnterpriseView(view) {
  enterpriseView = view;
  document.querySelectorAll('[data-enterprise-view]').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.enterpriseView === view));
  });
  refreshEnterpriseResults();
}

function setEnterpriseResultCategory(category) {
  enterpriseResultCategory = category;
  const menu = document.getElementById('enterpriseCategoryFilter');
  const summary = document.getElementById('enterpriseCategoryFilterLabel');
  summary.textContent = category ? enterpriseCategoryLabel(category) : '全部项目';
  menu.open = false;
  document.querySelectorAll('#enterpriseCategoryFilterOptions button').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.category === category));
  });
  refreshEnterpriseResults();
}

function toggleEnterpriseSort() {
  enterpriseSortByTime = !enterpriseSortByTime;
  document.getElementById('enterpriseSort').setAttribute('aria-pressed', String(enterpriseSortByTime));
  refreshEnterpriseResults();
}

function enterpriseCoverageRows(data, config) {
  return (data.categories || config.categories).map(category => {
    const detail = data.coverage?.[category];
    const returned = Number(detail?.returned ?? (data.results || []).filter(item => item.category === category).length);
    const total = Number(detail?.provider_total ?? data.totals?.[category] ?? returned);
    const error = data.errors?.[category] || '';
    const status = detail?.status || (error ? (returned ? 'partial' : 'failed') : 'available');
    const label = status === 'failed' ? '查询失败' : status === 'partial' ? '部分返回' : '已查询';
    return {category, returned, total, status, error, label};
  });
}

function renderEnterpriseResults(data, config) {
  enterpriseLastData = data;
  enterpriseLastConfig = config;
  const results = data.results || [];
  const counts = data.risk_counts || {};
  const priority = Number(counts.critical || 0) + Number(counts.high || 0);
  const companies = data.companies || config.companies;
  document.getElementById('enterpriseResultHint').textContent = `${companies.join('、')} · ${enterpriseRangeLabel(data.days || config.days)} · ${data.data_source || '财汇企业预警通'}`;
  const coverage = enterpriseCoverageRows(data, config);
  const affected = coverage.filter(row => row.status !== 'available').length;
  const status = data.coverage_status || (affected ? (affected === coverage.length && !results.length ? 'failed' : 'partial') : 'available');
  const incompleteText = status === 'failed' ? '数据源查询失败，暂时无法判断这些项目是否有线索。' : `有 ${affected} 个项目查询失败或仅部分返回。`;
  const windows = (data.undated_categories || []).map(enterpriseCategoryLabel);
  document.getElementById('enterpriseCoverage').innerHTML = `
    <div class="enterprise-coverage-heading"><strong>${status === 'failed' ? '未能完成查询' : `找到 ${results.length} 条线索`}</strong>${priority ? `<span>${priority} 条建议优先核验</span>` : ''}</div>
    ${status !== 'available' ? `<p class="enterprise-coverage-alert">${escHtml(incompleteText)}</p>` : ''}
    <details class="enterprise-coverage-details" ${status === 'failed' ? 'open' : ''}>
      <summary>查询覆盖 · ${coverage.filter(row => row.status === 'available').length}/${coverage.length} 项查询完成</summary>
      <ul>${coverage.map(row => `<li><strong>${escHtml(enterpriseCategoryLabel(row.category))}</strong><span>${row.label}${row.status === 'failed' ? '' : ` · 返回 ${row.returned} 条`}</span>${row.total > row.returned ? `<small>数据源报告匹配 ${row.total} 条</small>` : ''}${row.error ? `<small>${escHtml(row.error)}</small>` : ''}</li>`).join('')}</ul>
      ${windows.length ? `<p>${escHtml(windows.join('、'))}中的部分记录使用数据可用期间。</p>` : ''}
    </details>`;
  const activeCategories = [...new Set(results.map(item => item.category))];
  document.getElementById('enterpriseCategoryFilterOptions').innerHTML = ['', ...activeCategories].map(category => `<button type="button" data-category="${escAttr(category)}" onclick="setEnterpriseResultCategory(this.dataset.category);document.getElementById('enterpriseCategoryFilterLabel').focus()">${escHtml(category ? enterpriseCategoryLabel(category) : '全部项目')}</button>`).join('');
  updateEnterpriseResultActions();
  document.getElementById('enterpriseResultTools').hidden = !results.length;
  document.querySelector('[data-enterprise-view="company"]').hidden = companies.length < 2;
  document.getElementById('enterpriseResultSearch').value = '';
  enterpriseSortByTime = false;
  document.getElementById('enterpriseSort').setAttribute('aria-pressed', 'false');
  setEnterpriseResultCategory('');
  switchEnterpriseView('all');
  document.getElementById('enterpriseResults').hidden = false;
}

function enterpriseResultOrder(a, b) {
  const date = String(b.published_at || '').localeCompare(String(a.published_at || ''));
  return enterpriseSortByTime ? date : Number(b.risk_score || 0) - Number(a.risk_score || 0) || date;
}

function enterpriseFilteredResults() {
  const query = document.getElementById('enterpriseResultSearch').value.trim().toLowerCase();
  return (enterpriseLastData?.results || []).filter(item => {
    return (!enterpriseResultCategory || item.category === enterpriseResultCategory)
      && (enterpriseView !== 'risk' || ['critical','high'].includes(item.risk_level))
      && (!query || [item.title,item.company,item.summary,item.body_text].some(value => String(value || '').toLowerCase().includes(query)));
  }).sort(enterpriseResultOrder);
}

function openEnterpriseOriginal(event, anchor) {
  if (!isNativeShellRuntime()) return;
  event.preventDefault();
  openNativeShellExternal(anchor.href);
}

function enterpriseEventHtml(item) {
  const original = enterpriseOriginalUrl(item.url);
  const priority = ['critical','high'].includes(item.risk_level);
  return `<article class="enterprise-result-row">
    <div class="enterprise-result-row-main">
      <div class="enterprise-result-meta"><span>${escHtml(item.subtype || enterpriseCategoryLabel(item.category))}</span><span>${escHtml(item.company || '企业待核验')}</span><span>${escHtml(item.published_at || '日期待核验')}</span></div>
      <h4>${escHtml(item.title || '企业线索')}</h4>
      ${item.summary ? `<p>${escHtml(compactText(item.summary, 280))}</p>` : ''}
      ${item.body_text ? `<details><summary>查看记录字段</summary><div>${escHtml(item.body_text)}</div></details>` : ''}
    </div>
    <div class="enterprise-result-row-side">
      ${priority ? `<span class="enterprise-priority">${enterpriseRiskLabel(item.risk_level)}风险线索</span>` : ''}
      ${original ? `<a href="${escAttr(original)}" target="_blank" rel="noopener" onclick="openEnterpriseOriginal(event,this)">查看原始来源 ↗</a>` : '<small>暂无原文链接</small>'}
    </div>
  </article>`;
}

function renderEnterpriseResultList() {
  if (!enterpriseLastData) return;
  const host = document.getElementById('enterpriseResultList');
  const rows = enterpriseFilteredResults();
  const visible = rows.slice(0, enterpriseResultLimit);
  const more = document.getElementById('enterpriseMoreResults');
  more.hidden = rows.length <= enterpriseResultLimit;
  more.textContent = `查看更多（余 ${Math.max(0,rows.length - enterpriseResultLimit)} 条）`;
  if (!rows.length) {
    const hasResults = enterpriseLastData.results?.length;
    const failed = enterpriseLastData.coverage_status === 'failed' || enterpriseCoverageRows(enterpriseLastData, enterpriseLastConfig).every(row => row.status === 'failed');
    host.innerHTML = failed ? '' : `<p class="enterprise-list-empty">${hasResults ? '当前筛选下没有线索。' : '本次返回的数据中没有可展示的线索。可扩大时间范围再查。'}</p>`;
    return;
  }
  if (enterpriseView === 'company') {
    const counts = new Map();
    for (const row of rows) counts.set(row.company, (counts.get(row.company) || 0) + 1);
    const groups = new Map((enterpriseLastData.companies || enterpriseLastConfig.companies).map(name => [name, []]));
    for (const row of visible) {
      if (!groups.has(row.company)) groups.set(row.company, []);
      groups.get(row.company).push(row);
    }
    host.innerHTML = [...groups].map(([company, items]) => `<section class="enterprise-result-group"><h4>${escHtml(company || '企业待核验')} <small>${counts.get(company) || 0} 条</small></h4>${items.map(enterpriseEventHtml).join('')}</section>`).join('');
    return;
  }
  host.innerHTML = visible.map(enterpriseEventHtml).join('');
}

function exportEnterpriseBrief() {
  if (document.getElementById('enterpriseExportBtn').disabled || !enterpriseLastData) return;
  const data = enterpriseLastData;
  const rows = [...(data.results || [])].sort((a,b) => Number(b.risk_score || 0) - Number(a.risk_score || 0));
  const coverage = enterpriseCoverageRows(data, enterpriseLastConfig);
  const inline = (value, limit) => compactText(value, limit).replace(/[\\\x60*_[\]<>]/g, '\\$&');
  const lines = [
    '# 企业尽调简报', '',
    '查询企业：' + (data.companies || enterpriseLastConfig.companies).map(name => inline(name, 120)).join('、'),
    '观察时间：' + enterpriseRangeLabel(data.days || enterpriseLastConfig.days),
    '数据来源：' + inline(data.data_source || '财汇企业预警通', 80),
    '返回线索：' + rows.length + ' 条', '',
    '## 查询覆盖', '',
    ...coverage.map(row => '- ' + enterpriseCategoryLabel(row.category) + '：' + row.label
      + (row.status === 'failed' ? '' : '，返回 ' + row.returned + ' 条')
      + (row.total > row.returned ? '，数据源报告匹配 ' + row.total + ' 条' : '')
      + (row.error ? '（' + inline(row.error, 300) + '）' : '')),
    ...(data.undated_categories?.length ? ['- ' + data.undated_categories.map(enterpriseCategoryLabel).join('、') + '中的部分记录使用数据可用期间。'] : []), '',
    '## 优先核验线索（最多12条）', '',
    ...rows.slice(0, 12).flatMap((item, index) => {
      const original = enterpriseOriginalUrl(item.url);
      return [
        (index + 1) + '. ' + inline(item.title || '企业线索', 160),
        '   - ' + inline(item.company || '企业待核验', 120) + '｜' + inline(item.published_at || '日期待核验', 40),
        '   - ' + inline(item.summary || item.body_text || '暂无摘要', 260),
        ...(original ? ['   - 原始来源：<' + original + '>'] : [])
      ];
    }),
    '', '> 重要的涉诉结果、金额和主体关系请结合原始文书或官方登记核验。'
  ];
  const blob = new Blob([lines.join('\n')], {type:'text/markdown;charset=utf-8'});
  const url = URL.createObjectURL(blob);
  const name = '企业尽调简报-' + nowLocalString().slice(0,10) + '.md';
  window.ApexDownloads.downloadURL(url, name, {category:'export', source:'企业尽调'});
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function showEnterpriseFormError(text) {
  const message = document.getElementById('enterpriseFormError');
  message.textContent = text;
  message.hidden = !text;
}

async function resolveEnterpriseCreditCodes(companies, signal) {
  const names = await Promise.all(companies.map(async value => {
    const code = enterpriseCreditCode(value);
    if (!code) return value;
    const data = await fetchEnterpriseCompanies(code, signal);
    const matches = (data.companies || []).filter(company => enterpriseCreditCode(company.identity_code) === code);
    if (matches.length === 1) return matches[0].name;
    if (matches.length > 1) throw new Error('档案中有多家企业使用同一信用代码，请选定企业名称后再查。');
    throw new Error('档案中未找到该信用代码，请输入企业全称。');
  }));
  return [...new Set(names)];
}

function setEnterpriseQueryPending(pending, message = '') {
  const status = document.getElementById('enterpriseQueryStatus');
  status.hidden = !pending;
  status.textContent = message;
  const button = document.getElementById('enterpriseSearchBtn');
  button.disabled = pending;
  button.textContent = pending ? '查询中…' : '查询企业';
  document.getElementById('enterpriseResults').setAttribute('aria-busy', String(pending));
  updateEnterpriseResultActions();
}

async function runEnterpriseSearch() {
  if (enterpriseSearchRequest) return;
  const config = getEnterpriseConfig();
  const input = document.getElementById('enterpriseCompanySearch');
  closeEnterpriseCompanyMenu();
  if (!config.companies.length || config.companies.length > 20) {
    showEnterpriseFormError(config.companies.length ? '一次最多查询20家企业。' : '请输入企业全称，或从档案选取。');
    input.focus();
    return;
  }
  if (config.companies.some(company => company.length > 120)) {
    showEnterpriseFormError('企业名称最多120个字符。');
    input.focus();
    return;
  }
  if (!config.categories.length) {
    showEnterpriseFormError('请至少选择一个查询项目。');
    document.getElementById('enterpriseScope').open = true;
    document.querySelector('input[name="enterpriseCategory"]').focus();
    return;
  }
  showEnterpriseFormError('');
  const request = new AbortController();
  enterpriseSearchRequest = request;
  const previousResult = enterpriseLastData ? '下方为上次查询结果。' : '';
  setEnterpriseQueryPending(true, '正在查询 ' + config.companies.length + ' 家企业的 '
    + config.categories.length + ' 个项目。' + previousResult);
  try {
    config.companies = await resolveEnterpriseCreditCodes(config.companies, request.signal);
    if (request.signal.aborted) return;
    const data = await exploreRequest('/api/knowledge-expand/enterprise-intelligence', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(config), signal:request.signal
    });
    if (enterpriseSearchRequest !== request) return;
    renderEnterpriseResults(data, config);
    if (!document.getElementById('enterpriseModal').hidden) {
      const heading = document.getElementById('enterpriseResultTitle');
      heading.focus({preventScroll:true});
      heading.scrollIntoView({block:'nearest'});
    }
  } catch (error) {
    if (enterpriseSearchRequest === request) showEnterpriseFormError((error.message || '企业查询失败，请重试。') + ' ' + previousResult);
  } finally {
    if (enterpriseSearchRequest === request) {
      enterpriseSearchRequest = null;
      setEnterpriseQueryPending(false);
    }
  }
}

async function saveEnterpriseRadar() {
  if (document.getElementById('enterpriseRadarBtn').disabled || !enterpriseLastConfig) return;
  const config = enterpriseLastConfig;
  const scope = enterpriseScopeKey(config);
  if (scope === enterpriseFollowedTask?.scope) {
    openRadarCenter('tasks');
    return;
  }
  const name = config.companies.slice(0,2).join('、') + (config.companies.length > 2 ? '等企业' : '') + '风险监测';
  const saved = await openRadarSetup({name, search_config:config});
  if (saved) {
    enterpriseFollowedTask = { id: Number(saved.id), scope };
    updateEnterpriseResultActions();
  }
}
