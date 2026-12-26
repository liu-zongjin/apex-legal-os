// ── 检索条件 ────────────────────────────────────────
let allSources = [];
const selectedDomainKeywords = Object.create(null);

// 时间范围状态
let timeRangeType = 'days';
let timeRangeDays = 7;
let timeRangeCustomFrom = null;
let timeRangeCustomTo = null;

// 默认关键词库
const DEFAULT_KEYWORDS = {
  "建设工程": ["建设工程", "施工", "建筑", "监理", "招投标", "造价", "工程款", "施工单位", "建筑工程", "竣工", "分包", "总承包", "EPC", "PPP", "实际施工人", "发包人", "承包人", "总承包人", "工程转包", "违法分包"],
  "破产": ["破产", "重整", "清算", "债权申报", "债权人会议", "债务人", "破产程序", "管理人", "破产清算", "破产重整", "和解", "取回权", "破产债权", "破产财产", "别除权", "撤销权", "破产费用", "共益债务", "债权人委员会"],
  "财税": ["税务", "税收", "财税", "企业所得税", "个人所得税", "增值税", "消费税", "土地增值税", "税务稽查", "税务筹划", "发票", "印花税", "房产税", "土地使用税", "税务处理", "税务处罚", "偷税", "逃税", "避税"],
  "公司与股权": ["公司", "股权", "股份", "股东", "董事会", "上市公司", "公司法", "股东大会", "股权转让", "股权激励", "注册资本", "公司章程", "公司治理", "公司设立", "公司注销", "公司合并", "公司分立", "公司解散"],
  "土地与房产": ["土地", "房产", "房地产", "宅基地", "征地", "拆迁", "土地使用权", "土地出让", "商品房", "不动产", "物业管理", "租赁", "房屋买卖", "房产证", "土地承包", "农用地", "建设用地", "土地征收"],
  "城市更新": ["城市更新", "旧改", "棚改", "城中村", "改造", "拆迁安置", "三旧改造", "微改造", "集体土地", "拆迁补偿", "征拆补偿", "土地整备", "旧村庄改造", "旧厂房改造", "旧城镇改造", "村改", "留用地", "安置补偿"],
  "民事诉讼程序": ["民事", "诉讼", "立案", "审理", "判决", "执行", "仲裁", "调解", "一审", "二审", "再审", "上诉", "管辖", "证据", "送达", "保全", "会议纪要", "举证", "质证", "诉讼时效"],
  "行政诉讼程序": ["行政", "行政复议", "行政诉讼", "行政处罚", "行政许可", "行政强制", "行政赔偿", "政府信息公开", "行政行为", "行政主体", "抽象行政行为", "具体行政行为", "行政登记", "行政确认", "行政裁决", "行政收费"],
  "刑民交叉": ["刑民交叉", "刑事附带民事", "先刑后民", "先民后刑", "刑民并行", "经济犯罪", "合同诈骗", "非法吸收公众存款", "集资诈骗", "挪用资金", "职务侵占", "非法经营", "组织领导传销", "洗钱", "信用卡诈骗"]
};

// 默认检索来源（兜底）
const DEFAULT_SOURCES = [
  { id: 'spp_dxal', name: '最高检·典型案例', is_default: true },
  { id: 'spp_zdtxal', name: '最高检·指导性案例', is_default: true },
  { id: 'spp_wsfbt', name: '最高检·司法解释发布', is_default: true },
  { id: 'spp_qwfb', name: '最高检·权威发布', is_default: true },
  { id: 'court_jieshi', name: '最高法·司法解释', is_default: true },
  { id: 'court_wenjian', name: '最高法·司法文件', is_default: true },
  { id: 'court_typical_cases', name: '最高法·典型案例发布', is_default: true },
  { id: 'court_trial_updates', name: '最高法·审判业务动态', is_default: true },
  { id: 'court_gongbao_guiding', name: '最高法公报·指导性案例', is_default: true },
  { id: 'gd_dxal', name: '广东法院·典型案例', is_default: true },
  { id: 'npc', name: '全国人大网·法律草案', is_default: true },
  { id: 'spp_prosecution_business', name: '最高检·检察业务', is_default: true },
  { id: 'chinacourt', name: '中国法院网', is_default: true },
  { id: 'flk', name: '国家法律法规数据库', is_default: true },
  { id: 'chinalawinfo', name: '北大法宝·司法案例', is_default: true },
  { id: 'wechat_sogou', name: '微信公众号文章（搜狗微信）', is_default: true }
];

// ── 初始化 ─────────────────────────────────────────
async function loadSources() {
  const selected = allSources.length ? new Set(getSelectedSourceIds()) : null;
  try {
    const { sources } = await exploreRequest('/api/knowledge-expand/sources');
    if (!Array.isArray(sources)) throw new Error('来源列表暂时不可用');
    allSources = sources;
  } catch (e) {
    if (selected) throw e;
    console.error('加载来源失败，使用默认来源:', e);
    allSources = [...DEFAULT_SOURCES];
  }
  renderSources(selected);
}

function renderSources(selected) {
  const sourceGrid = document.getElementById('sourceGrid');
  sourceGrid.innerHTML = allSources.map(s => {
    const checked = selected ? selected.has(s.id) : s.is_default;
    return `
    <label class="source-item ${checked ? 'selected' : ''}">
      <input type="checkbox" value="${escAttr(s.name)}" data-source-id="${escAttr(s.id)}" ${checked ? 'checked' : ''} onchange="toggleSourceItem(this)" />
      <span>${escHtml(s.name)}</span>
    </label>`;
  }).join('');

  renderAllSourcesList();
  updateConditionSummary();
  updateSelectAllSourcesState();
}

function openSourceModal() {
  document.getElementById('sourceName').value = '';
  document.getElementById('sourceUrl').value = '';
  renderAllSourcesList();
  showExploreDialog('sourceModal');
}

function closeSourceModal() {
  closeExploreDialog('sourceModal');
}

// 渲染弹窗中的全部来源列表（默认 + 自定义，均可编辑）
function renderAllSourcesList() {
  const container = document.getElementById('allSourcesList');
  if (!container) return;

  if (allSources.length === 0) {
    container.innerHTML = '<div style="color:var(--text-secondary);font-size:13px;text-align:center;padding:12px 0;">暂无来源</div>';
    return;
  }

  container.innerHTML = allSources.map(s => {
    const isModified = s.original_name !== undefined && (s.name !== s.original_name || s.url !== s.original_url);
    return `
      <div class="source-list-item ${s.is_default ? 'is-default' : ''}" id="source-row-${escAttr(s.id)}">
        <span class="source-badge">${s.is_default ? '系统' : '自定义'}</span>
        <div class="source-info">
          <div class="source-name">${escHtml(s.name)}</div>
          <div class="source-url" title="${escAttr(s.url)}">${escHtml(s.url)}</div>
        </div>
        ${isModified ? '<span class="source-modified-dot" title="已修改（与原始值不同）"></span>' : ''}
        <div class="source-actions">
          <button type="button" title="编辑" data-source-id="${escAttr(s.id)}" onclick="editSource(this.dataset.sourceId)">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>
          </button>
          ${!s.is_default ? `<button type="button" class="btn-del" title="删除" data-source-id="${escAttr(s.id)}" onclick="deleteSource(this.dataset.sourceId)">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>
          </button>` : ''}
        </div>
      </div>
    `;
  }).join('');
}

// 点击编辑：将该行替换为内联编辑表单
function editSource(sourceId) {
  const source = allSources.find(s => s.id === sourceId);
  if (!source) return;

  const row = document.getElementById(`source-row-${sourceId}`);
  if (!row) return;

  const resetBtn = source.is_default
    ? `<button type="button" class="btn-reset" data-source-id="${escAttr(sourceId)}" onclick="resetSourceToDefault(this.dataset.sourceId)">恢复默认</button>`
    : '';

  row.outerHTML = `
    <div class="source-edit-row" id="source-edit-${escAttr(sourceId)}">
      <div class="edit-fields">
        <input type="text" id="edit-name-${escAttr(sourceId)}" value="${escAttr(source.name)}" placeholder="来源名称" />
        <input type="text" id="edit-url-${escAttr(sourceId)}" value="${escAttr(source.url)}" placeholder="https://..." />
      </div>
      <div class="edit-btns">
        ${resetBtn}
        <button class="btn-cancel" onclick="renderAllSourcesList()">取消</button>
        <button type="button" class="btn-save" data-source-id="${escAttr(sourceId)}" onclick="saveSourceEdit(this.dataset.sourceId)">保存</button>
      </div>
    </div>
  `;

  // 自动聚焦名称输入框
  const nameInput = document.getElementById(`edit-name-${sourceId}`);
  if (nameInput) nameInput.focus();
}

// 保存编辑
async function saveSourceEdit(sourceId) {
  const nameInput = document.getElementById(`edit-name-${sourceId}`);
  const urlInput = document.getElementById(`edit-url-${sourceId}`);
  if (!nameInput || !urlInput) return;

  const name = nameInput.value.trim();
  const url = urlInput.value.trim();

  if (!name) { showToast('来源名称不能为空', 'error'); nameInput.focus(); return; }
  if (!url) { showToast('网址不能为空', 'error'); urlInput.focus(); return; }
  if (!url.startsWith('http://') && !url.startsWith('https://')) {
    showToast('网址必须以 http:// 或 https:// 开头', 'error'); urlInput.focus(); return;
  }

  try {
    const resp = await fetch(`/api/knowledge-expand/sources/${encodeURIComponent(sourceId)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, url })
    });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      throw new Error(err.detail || '保存失败');
    }

    const selected = new Set(getSelectedSourceIds());
    const source = allSources.find(s => s.id === sourceId);
    if (source) {
      source.name = name;
      source.url = url;
    }

    restoredExploreSources = null;
    renderSources(selected);
    persistWorkspaceFilters();
    showToast(`"${name}" 已更新`, 'success');
  } catch (e) {
    showToast(e.message || '保存失败', 'error');
  }
}

// 恢复默认来源
async function resetSourceToDefault(sourceId) {
  if (!(await confirmExploreAction('将该来源恢复为系统默认设置？', '恢复默认'))) return;
  try {
    await exploreRequest(`/api/knowledge-expand/sources/${encodeURIComponent(sourceId)}/reset`, {
      method: 'PUT'
    });

    restoredExploreSources = null;
    await loadSources();
    persistWorkspaceFilters();
    showToast('已恢复默认值', 'success');
  } catch (e) {
    showToast(e.message || '恢复失败', 'error');
  }
}

async function addSource() {
  const nameInput = document.getElementById('sourceName');
  const urlInput = document.getElementById('sourceUrl');

  const name = nameInput.value.trim();
  const url = urlInput.value.trim();

  if (!name || !url) {
    showToast('请输入来源名称和网址', 'error');
    return;
  }

  if (!url.startsWith('http://') && !url.startsWith('https://')) {
    showToast('网址必须以 http:// 或 https:// 开头', 'error');
    return;
  }

  try {
    const resp = await fetch('/api/knowledge-expand/sources', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, url })
    });

    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      throw new Error(err.detail || '添加失败');
    }

    const data = await resp.json();
    const selected = new Set(getSelectedSourceIds());
    selected.add(data.id);
    allSources.push(data);
    restoredExploreSources = null;

    nameInput.value = '';
    urlInput.value = '';
    renderSources(selected);
    persistWorkspaceFilters();
    showToast(`"${name}" 已添加`, 'success');
  } catch (e) {
    showToast(e.message || '添加失败', 'error');
  }
}

// 来源删除（同时刷新弹窗列表）
async function deleteSource(sourceId) {
  if (!(await confirmExploreAction('删除该自定义来源？', '删除来源'))) return;

  try {
    await exploreRequest(`/api/knowledge-expand/sources/${encodeURIComponent(sourceId)}`, {
      method: 'DELETE'
    });

    const selected = new Set(getSelectedSourceIds());
    allSources = allSources.filter(s => s.id !== sourceId);
    restoredExploreSources = null;
    renderSources(selected);
    persistWorkspaceFilters();
    showToast('已删除', 'success');
  } catch (e) {
    showToast(e.message || '删除失败', 'error');
  }
}

// ── 来源操作 ────────────────────────────────────────
function toggleSourceItem(checkbox) {
  restoredExploreSources = null;
  checkbox.closest('.source-item').classList.toggle('selected', checkbox.checked);
  updateSelectAllSourcesState();
  updateConditionSummary();
  persistWorkspaceFilters();
}

function updateSelectAllSourcesState() {
  const all = document.querySelectorAll('#sourceGrid input[type="checkbox"]');
  const checked = document.querySelectorAll('#sourceGrid input[type="checkbox"]:checked');
  document.getElementById('selectAllSources').checked = all.length === checked.length;
}

function toggleAllSources(checked) {
  restoredExploreSources = null;
  document.querySelectorAll('#sourceGrid input[type="checkbox"]').forEach(cb => {
    cb.checked = checked;
    cb.closest('.source-item').classList.toggle('selected', checked);
  });
  updateSelectAllSourcesState();
  updateConditionSummary();
  persistWorkspaceFilters();
}

function getSelectedSources() {
  return [...new Set(Array.from(document.querySelectorAll('#sourceGrid input[type="checkbox"]:checked'), cb => cb.value))];
}

function getSelectedSourceIds() {
  return Array.from(document.querySelectorAll('#sourceGrid input[type="checkbox"]:checked'), cb => cb.dataset.sourceId);
}

// ── 自定义领域操作 ──────────────────────────────────
let customDomains = [];

// 加载自定义领域
async function loadCustomDomains() {
  try {
    const resp = await fetch('/api/knowledge-expand/domains');
    if (resp.ok) {
      const data = await resp.json();
      customDomains = (data.domains || []).map(d => ({
        id: d.id,
        name: d.name,
        selected: true
      }));
      renderCustomDomains();
    }
  } catch (e) {
    console.error('加载自定义领域失败:', e);
  }
}

function renderCustomDomains() {
  const container = document.getElementById('customDomainsContainer');
  container.innerHTML = customDomains.map(d => `
    <div class="custom-domain-row">
      <label class="domain-item ${d.selected ? 'selected' : ''}">
        <input type="checkbox" value="${escAttr(d.name)}" ${d.selected ? 'checked' : ''} onchange="toggleCustomDomain(this)" />
        <span class="domain-name">${escHtml(d.name)}</span>
      </label>
      <button type="button" class="drawer-domain-delete" data-domain="${escAttr(d.name)}" aria-label="删除 ${escAttr(d.name)}" onclick="deleteCustomDomain(this.dataset.domain)"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>
    </div>
  `).join('');

  // 更新摘要
  updateKeywordsBrief();
  updateConditionSummary();
}

async function addCustomDomain() {
  const input = document.getElementById('customDomainInput');
  const name = input.value.trim();

  if (!name) {
    showToast('请输入领域名称', 'error');
    return;
  }

  // 检查是否已存在（默认领域 + 已有的自定义领域）
  const allDomains = [...document.querySelectorAll('#domainGrid input[type="checkbox"]')].map(cb => cb.value);
  if (allDomains.includes(name) || customDomains.some(d => d.name.toLowerCase() === name.toLowerCase())) {
    showToast('该领域已存在', 'error');
    return;
  }

  try {
    // 保存到数据库
    const resp = await fetch('/api/knowledge-expand/domains', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name })
    });

    if (!resp.ok) {
      const data = await resp.json();
      throw new Error(data.detail || '添加失败');
    }

    const data = await resp.json();

    // 添加到本地
    customDomains.push({ id: data.id, name, selected: true });
    // 为自定义领域初始化关键词（使用领域名本身作为默认）
    if (!selectedDomainKeywords[name]) {
      selectedDomainKeywords[name] = [name];
    }
    input.value = '';
    restoredExploreScope = null;
    renderCustomDomains();
    updateSelectAllDomainsState();
    persistWorkspaceFilters();
    showToast(`已添加领域"${name}"`, 'success');
  } catch (e) {
    showToast(e.message || '添加失败', 'error');
  }
}

function toggleCustomDomain(checkbox) {
  restoredExploreScope = null;
  const domainName = checkbox.value;
  const domain = customDomains.find(d => d.name === domainName);
  if (domain) {
    domain.selected = checkbox.checked;
  }
  checkbox.closest('.domain-item').classList.toggle('selected', checkbox.checked);
  updateSelectAllDomainsState();
  updateKeywordsBrief();
  updateConditionSummary();
  persistWorkspaceFilters();
}

async function deleteCustomDomain(name) {
  const domain = customDomains.find(d => d.name === name);
  if (!domain) return;
  if (!(await confirmExploreAction('删除「' + name + '」及其关键词？', '删除领域'))) return;

  try {
    // 从数据库删除
    if (domain.id) {
      await exploreRequest(`/api/knowledge-expand/domains/${domain.id}`, {
        method: 'DELETE'
      });
    }

    // 从本地移除
    customDomains = customDomains.filter(d => d.name !== name);
    // 同时从关键词中移除
    delete selectedDomainKeywords[name];
    restoredExploreScope = null;
    renderCustomDomains();
    updateKeywordsBrief();
  } catch (e) {
    showToast('删除失败', 'error');
  }
}

// ── 领域操作 ────────────────────────────────────────
function toggleAllDomains(checked) {
  restoredExploreScope = null;
  // 处理默认领域
  document.querySelectorAll('#domainGrid > label.domain-item input[type="checkbox"]').forEach(cb => {
    cb.checked = checked;
    cb.closest('.domain-item').classList.toggle('selected', checked);
  });
  // 处理自定义领域
  customDomains.forEach(d => d.selected = checked);
  renderCustomDomains();
  updateKeywordsBrief();
  updateSelectAllDomainsState();
  updateConditionSummary();
  persistWorkspaceFilters();
}

function updateDomainStyle(checkbox) {
  restoredExploreScope = null;
  checkbox.closest('.domain-item').classList.toggle('selected', checkbox.checked);
  updateSelectAllDomainsState();
  updateKeywordsBrief();
  updateConditionSummary();
  persistWorkspaceFilters();
}

function updateSelectAllDomainsState() {
  const defaultAll = document.querySelectorAll('#domainGrid > label.domain-item input[type="checkbox"]');
  const defaultChecked = document.querySelectorAll('#domainGrid > label.domain-item input[type="checkbox"]:checked');
  const customCount = customDomains.length;
  const customSelectedCount = customDomains.filter(d => d.selected).length;
  const all = defaultAll.length + customCount;
  const checked = defaultChecked.length + customSelectedCount;
  document.getElementById('selectAllDomains').checked = all > 0 && all === checked;
}

function getSelectedDomains() {
  // 合并默认领域和自定义领域（只选直接子 label，排除 customDomainsContainer 内的 checkbox）
  const defaultDomains = Array.from(document.querySelectorAll('#domainGrid > label.domain-item input[type="checkbox"]:checked'))
    .map(cb => cb.value);
  const customSelected = customDomains.filter(d => d.selected).map(d => d.name);
  return [...defaultDomains, ...customSelected];
}

// 从数据库加载已保存的关键词
async function loadSavedKeywords() {
  try {
    const resp = await fetch('/api/knowledge-expand/keywords');
    if (!resp.ok) return;

    const data = await resp.json();
    const savedKeywords = data.keywords || {};

    // 合并到 selectedDomainKeywords
    for (const [domain, items] of Object.entries(savedKeywords)) {
      const excluded = new Set(items.filter(item => item.source === 'excluded').map(item => item.keyword));
      selectedDomainKeywords[domain] = [...new Set([
        ...defaultKeywordsForDomain(domain), ...items.filter(item => item.source !== 'excluded').map(item => item.keyword)
      ])].filter(keyword => !excluded.has(keyword));
    }
  } catch (e) {
    console.error('加载关键词失败:', e);
  }
}

// 初始化关键词（默认关键词 + 从数据库加载的自定义关键词）
function defaultKeywordsForDomain(domain) {
  if (Object.hasOwn(DEFAULT_KEYWORDS, domain)) return DEFAULT_KEYWORDS[domain];
  return customDomains.some(item => item.name === domain) ? [domain] : [];
}

// ── 关键词管理 ──────────────────────────────────────
function updateKeywordsBrief() {
  const brief = document.getElementById('keywordsBrief');

  // 获取选中的默认领域（只选直接子 label，排除 customDomainsContainer 内的 checkbox）
  const defaultDomains = Array.from(document.querySelectorAll('#domainGrid > label.domain-item input[type="checkbox"]:checked'))
    .map(cb => cb.value);
  // 获取选中的自定义领域
  const customSelected = customDomains.filter(d => d.selected).map(d => d.name);
  const selectedDomains = [...defaultDomains, ...customSelected];

  let totalKeywords = 0;
  selectedDomains.forEach(domain => {
    if (!selectedDomainKeywords[domain]) {
      selectedDomainKeywords[domain] = [...defaultKeywordsForDomain(domain)];
    }
    totalKeywords += (selectedDomainKeywords[domain] || []).length;
  });

  brief.innerHTML = `共 <strong>${totalKeywords}</strong> 个关键词，分布在 <strong>${selectedDomains.length}</strong> 个领域`;
  updateConditionSummary();
}

// 关键词详情弹窗
function openKeywordsModal() {
  if (!getSelectedDomains().length) {
    showToast('请先选择专业领域', 'error');
    return;
  }
  renderExploreKeywords();
  showExploreDialog('keywordsModal');
}

function renderExploreKeywords() {
  const body = document.getElementById('keywordsModalBody');
  body.innerHTML = getSelectedDomains().map(domain => {
    const words = selectedDomainKeywords[domain] || [];
    const tags = words.map(word => '<span class="keyword-tag">' + escHtml(word)
      + '<button type="button" class="del" data-domain="' + escAttr(domain) + '" data-keyword="' + escAttr(word)
      + '" aria-label="删除 ' + escAttr(word) + '" onclick="removeKeywordFromDomain(this.dataset.keyword,this.dataset.domain)"><i class="apex-close-icon-sm" aria-hidden="true"></i></button></span>').join('');
    return '<div class="keywords-group"><div class="keywords-group-title">' + escHtml(domain)
      + ' <span class="count">（' + words.length + '个）</span></div><div class="keywords-group-list">'
      + (tags || '<span class="keyword-empty">暂无关键词</span>') + '</div></div>';
  }).join('');
}

function closeKeywordsModal() {
  closeExploreDialog('keywordsModal');
}

let keywordWritePending = false;
let aiKeywordRequest = 0;

async function writeExploreKeywords(method, data) {
  if (keywordWritePending) return false;
  keywordWritePending = true;
  try {
    await exploreRequest('/api/knowledge-expand/keywords', {
      method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data)
    });
    restoredExploreScope = null;
    return true;
  } catch (error) {
    showToast(error.message, 'error');
    return false;
  } finally {
    keywordWritePending = false;
  }
}

async function addKeywordFromModal() {
  const input = document.getElementById('keywordInput');
  const keyword = input.value.trim();
  if (!keyword) {
    showToast('请输入关键词', 'error');
    input.focus();
    return;
  }
  const domains = getSelectedDomains().filter(domain => !selectedDomainKeywords[domain]?.includes(keyword));
  if (!domains.length) {
    showToast('选中的领域已包含这个关键词');
    return;
  }
  const keywords = Object.fromEntries(domains.map(domain => [domain, [keyword]]));
  if (!(await writeExploreKeywords('POST', { keywords, source: 'user' }))) return;
  for (const domain of domains) selectedDomainKeywords[domain] = [...(selectedDomainKeywords[domain] || []), keyword];
  if (input.value.trim() === keyword) input.value = '';
  if (exploreDialogFocus.has('keywordsModal')) renderExploreKeywords();
  updateKeywordsBrief();
  showToast('已添加到 ' + domains.length + ' 个领域', 'success');
}

async function removeKeywordFromDomain(keyword, domain) {
  const fromDefault = defaultKeywordsForDomain(domain).includes(keyword);
  if (!(await writeExploreKeywords('DELETE', { domain, keyword, exclude_default: fromDefault }))) return;
  selectedDomainKeywords[domain] = (selectedDomainKeywords[domain] || []).filter(value => value !== keyword);
  if (exploreDialogFocus.has('keywordsModal')) renderExploreKeywords();
  updateKeywordsBrief();
}

function openAIKeywordsModal() {
  const domains = getSelectedDomains();
  if (!domains.length) {
    showToast('请先选择专业领域', 'error');
    return;
  }
  showExploreDialog('aiModal');
  void generateAIKeywords(domains);
}

async function generateAIKeywords(domains) {
  const request = ++aiKeywordRequest;
  const body = document.getElementById('aiModalBody');
  body.textContent = '正在生成关键词…';
  let keywords;
  let notice = '';
  try {
    const data = await exploreRequest('/api/knowledge-expand/ai-keywords', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ domains })
    });
    keywords = data.keywords;
    if (data.preset_domains?.length) notice = '内置词库：' + data.preset_domains.join('、');
    if (data.fallback_domains?.length) {
      notice = [notice, 'AI 暂不可用，使用备用词库：' + data.fallback_domains.join('、')].filter(Boolean).join('。');
    }
  } catch (error) {
    keywords = Object.fromEntries(domains.map(domain => [domain, defaultKeywordsForDomain(domain)]));
    notice = 'AI 生成暂不可用，以下是备用关键词。';
  }
  if (request !== aiKeywordRequest || !exploreDialogFocus.has('aiModal')) return;
  const groups = domains.map(domain => {
    const words = [...new Set((Array.isArray(keywords?.[domain]) ? keywords[domain] : [])
      .map(value => String(value).trim()).filter(Boolean))];
    if (!words.length) return '';
    return '<div class="ai-domain-group"><h4 class="ai-domain-title">' + escHtml(domain) + '</h4>'
      + '<div class="ai-keywords">' + words.map(word => '<label class="ai-keyword selected">'
        + '<input type="checkbox" data-domain="' + escAttr(domain) + '" value="' + escAttr(word)
        + '" checked onchange="toggleAIKeyword(this)">' + escHtml(word) + '</label>').join('') + '</div></div>';
  }).join('');
  body.innerHTML = (notice ? '<p class="explore-muted">' + escHtml(notice) + '</p>' : '')
    + (groups || '<div class="ai-loading-text">暂无可选关键词，可以手动添加。</div>');
}

function toggleAIKeyword(checkbox) {
  checkbox.closest('.ai-keyword').classList.toggle('selected', checkbox.checked);
}

function selectAllAIKeywords() {
  document.querySelectorAll('#aiModalBody .ai-keyword input').forEach(checkbox => {
    checkbox.checked = true;
    toggleAIKeyword(checkbox);
  });
}

async function applyAIKeywords() {
  const request = aiKeywordRequest;
  const selected = [...document.querySelectorAll('#aiModalBody input:checked')];
  if (!selected.length) {
    showToast('请至少选择一个关键词', 'error');
    return;
  }
  const keywords = Object.create(null);
  for (const input of selected) {
    const domain = input.dataset.domain;
    if (!selectedDomainKeywords[domain]?.includes(input.value)) (keywords[domain] ||= []).push(input.value);
  }
  if (Object.keys(keywords).length && !(await writeExploreKeywords('POST', { keywords, source: 'ai' }))) return;
  for (const [domain, words] of Object.entries(keywords)) {
    selectedDomainKeywords[domain] = [...(selectedDomainKeywords[domain] || []), ...words];
  }
  if (request === aiKeywordRequest) closeAIKeywordsModal();
  updateKeywordsBrief();
  const added = Object.values(keywords).flat().length;
  showToast(added ? '已添加 ' + added + ' 个关键词' : '选中的关键词已经存在', 'success');
}

function closeAIKeywordsModal() {
  aiKeywordRequest += 1;
  closeExploreDialog('aiModal');
}

function getAllKeywords() {
  const domains = getSelectedDomains();
  // 按领域分组返回关键词，而不是合并成一个数组
  const keywordsByDomain = Object.create(null);
  domains.forEach(domain => {
    keywordsByDomain[domain] = selectedDomainKeywords[domain] || [];
  });
  return keywordsByDomain;
}

// ── 时间范围 ────────────────────────────────────────
function setTimeRange(days) {
  if (days === 'custom') {
    showCustomDatePicker();
    return;
  }
  timeRangeType = 'days';
  timeRangeDays = days;
  timeRangeCustomFrom = null;
  timeRangeCustomTo = null;

  const isPreset = [3, 7, 30].includes(days);
  document.querySelectorAll('.time-preset').forEach(btn => {
    if (btn.dataset.days === 'custom') btn.textContent = isPreset ? '自定义' : '近' + days + '天 · 调整';
    const active = isPreset ? Number(btn.dataset.days) === days : btn.dataset.days === 'custom';
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-pressed', String(active));
  });

  document.getElementById('dateFrom').value = '';
  document.getElementById('dateTo').value = '';
  document.getElementById('timeCustom').style.display = 'none';

  updateSearchHint();
  persistWorkspaceFilters();
}

function showCustomDatePicker(focus = true) {
  document.querySelectorAll('.time-preset').forEach(btn => {
    const active = btn.dataset.days === 'custom';
    if (active) btn.textContent = '自定义';
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-pressed', String(active));
  });
  document.getElementById('timeCustom').style.display = 'flex';

  // 如果没有值，设置默认值为今天
  if (!document.getElementById('dateTo').value) {
    const today = nowLocalString().slice(0, 10);
    document.getElementById('dateTo').value = today;
  }
  // 焦点移到开始日期
  if (focus) document.getElementById('dateFrom').focus();
}

function setCustomTimeRange() {
  const from = document.getElementById('dateFrom').value;
  const to = document.getElementById('dateTo').value;

  if (from && to && from <= to) {
    timeRangeType = 'custom';
    timeRangeCustomFrom = from;
    timeRangeCustomTo = to;
    timeRangeDays = null;

    updateSearchHint();
    persistWorkspaceFilters();
  }
}

function updateSearchHint() {
  updateConditionSummary();
}

function getTimeRangeParams() {
  if (timeRangeType === 'days') {
    return { days: timeRangeDays };
  } else {
    return { date_from: timeRangeCustomFrom, date_to: timeRangeCustomTo };
  }
}

// ── 工作台筛选抽屉与条件持久化 ─────────────────────
const WORKSPACE_FILTERS_KEY = 'knowledgeExpandWorkspaceFilters:v2';
let lastDrawerTrigger = null;

function openFilterDrawer(pane = 'sources') {
  lastDrawerTrigger = document.activeElement;
  switchFilterPane(pane);
  document.getElementById('filterBackdrop').classList.add('show');
  document.getElementById('filterDrawer').classList.add('show');
  document.getElementById('filterDrawer').setAttribute('aria-hidden', 'false');
  document.getElementById('filterDrawer').inert = false;
  document.body.classList.add('drawer-open');
  const searchField = document.querySelector('.drawer-pane[data-pane="' + pane + '"] .drawer-search');
  (searchField || document.querySelector('.drawer-tab[data-pane="' + pane + '"]'))?.focus();
}

function closeFilterDrawer() {
  document.getElementById('filterBackdrop').classList.remove('show');
  document.getElementById('filterDrawer').classList.remove('show');
  document.getElementById('filterDrawer').setAttribute('aria-hidden', 'true');
  document.getElementById('filterDrawer').inert = true;
  if (!document.getElementById('previewDrawer').classList.contains('show')) document.body.classList.remove('drawer-open');
  updateConditionSummary();
  persistWorkspaceFilters();
  if (lastDrawerTrigger && typeof lastDrawerTrigger.focus === 'function') lastDrawerTrigger.focus();
}

function switchFilterPane(pane) {
  document.querySelectorAll('.drawer-tab').forEach(button => {
    const active = button.dataset.pane === pane;
    button.classList.toggle('active', active);
    button.setAttribute('aria-selected', String(active));
    button.tabIndex = active ? 0 : -1;
  });
  document.querySelectorAll('.drawer-pane').forEach(section => {
    const active = section.dataset.pane === pane;
    section.classList.toggle('active', active);
    section.hidden = !active;
  });
}

function handleExploreFilterKeys(event) {
  const tabs = [...event.currentTarget.querySelectorAll('.drawer-tab')];
  const index = tabs.indexOf(event.target);
  if (index < 0) return;
  const next = {
    ArrowLeft: (index + tabs.length - 1) % tabs.length,
    ArrowRight: (index + 1) % tabs.length, Home: 0, End: tabs.length - 1
  }[event.key];
  if (next === undefined) return;
  event.preventDefault();
  switchFilterPane(tabs[next].dataset.pane);
  tabs[next].focus();
}

function filterDrawerItems(gridId, query) {
  const needle = String(query || '').trim().toLowerCase();
  document.querySelectorAll(`#${gridId} label`).forEach(label => {
    const row = label.closest('.custom-domain-row') || label;
    row.hidden = Boolean(needle && !label.textContent.toLowerCase().includes(needle));
  });
}

function updateConditionSummary() {
  const sourceCount = getSelectedSources().length;
  const domainCount = getSelectedDomains().length;
  document.getElementById('exploreFilterSummary').textContent = sourceCount + ' 个来源 · ' + domainCount + ' 个浏览领域';
  document.getElementById('sourceSelectionCount').textContent = '已选 ' + sourceCount + ' / ' + allSources.length + ' 个';
  document.getElementById('domainSelectionCount').textContent = '已选 ' + domainCount + ' 个';
  const sourceNames = new Set(allSources.map(source => source.name));
  const unavailable = restoredExploreSources?.filter(name => !sourceNames.has(name)) || [];
  const scopedDomains = restoredExploreScope?.query ? restoredExploreScope.domains || [] : [];
  const note = document.getElementById('exploreScopeNote');
  const details = [];
  if (unavailable.length) details.push('历史条件含 ' + unavailable.length + ' 个当前不可用的来源');
  if (scopedDomains.length) details.push('当前历史主题限于 ' + scopedDomains.join('、'));
  note.textContent = details.join('。');
  note.hidden = !details.length;
}

function persistWorkspaceFilters() {
  try {
    localStorage.setItem(WORKSPACE_FILTERS_KEY, JSON.stringify({
      sources: getSelectedSources(), sourceIds: getSelectedSourceIds(), domains: getSelectedDomains(),
      timeRangeType, timeRangeDays, timeRangeCustomFrom, timeRangeCustomTo
    }));
  } catch (e) { console.warn('保存检索条件失败:', e); }
}

function restoreWorkspaceFilters() {
  try {
    const saved = JSON.parse(localStorage.getItem(WORKSPACE_FILTERS_KEY) || 'null');
    if (!saved) return;
    const sourceIds = Array.isArray(saved.sourceIds) ? new Set(saved.sourceIds) : null;
    const sourceNames = new Set(saved.sources || []);
    document.querySelectorAll('#sourceGrid input[type="checkbox"]').forEach(cb => {
      cb.checked = sourceIds ? sourceIds.has(cb.dataset.sourceId) : sourceNames.has(cb.value);
      cb.closest('.source-item').classList.toggle('selected', cb.checked);
    });
    const domainSet = new Set(saved.domains || []);
    document.querySelectorAll('#domainGrid > label.domain-item input[type="checkbox"]').forEach(cb => { cb.checked = domainSet.has(cb.value); cb.closest('.domain-item').classList.toggle('selected', cb.checked); });
    customDomains.forEach(d => d.selected = domainSet.has(d.name));
    renderCustomDomains();
    if (saved.timeRangeType === 'custom' && saved.timeRangeCustomFrom && saved.timeRangeCustomTo) {
      timeRangeCustomFrom = saved.timeRangeCustomFrom; timeRangeCustomTo = saved.timeRangeCustomTo;
      document.getElementById('dateFrom').value = timeRangeCustomFrom; document.getElementById('dateTo').value = timeRangeCustomTo;
      showCustomDatePicker(false);
      setCustomTimeRange();
    } else if (Number(saved.timeRangeDays) > 0) setTimeRange(Number(saved.timeRangeDays));
  } catch (e) { console.warn('恢复检索条件失败:', e); }
}
