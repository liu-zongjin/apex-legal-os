
// 模型选择切换处理（面板打开后绑定）
const ASK_MODEL_LABELS = {
  'deepseek-flash':               'DeepSeek V4.1 Flash',
  'deepseek-v4-flash':            'DeepSeek V4.1 Flash',
  'deepseek-v4-pro':                 'DeepSeek V4 Pro',
  'scnet:MiniMax-M2.5':              '超算·MiniMax M2.5',
  'deepseek-chat':                    'DeepSeek Chat（历史别名）',
  'deepseek-reasoner':                'DeepSeek Reasoner（历史别名）',
  'deepseek-ai/DeepSeek-V3':         '硅基·DeepSeek V3',
  'deepseek-ai/DeepSeek-V3.2':       '硅基·DeepSeek V3.2',
  'deepseek-ai/DeepSeek-R1':         '硅基·DeepSeek R1',
  'Qwen/Qwen2.5-72B-Instruct':       '通义千问 2.5（72B）',
  'Qwen/Qwen2.5-7B-Instruct':        '通义千问 2.5（7B 快速）',
  'THUDM/glm-4-9b-chat':             '智谱 GLM-4（9B）',
  'meta-llama/Meta-Llama-3.1-8B-Instruct': 'Llama 3.1（8B）',
  'Pro/MiniMaxAI/MiniMax-M2.5':      'MiniMax M2.5',
  'doubao:doubao-seed-2-1-pro-260915': '豆包·Seed 2.1 Pro（需开通）',
  'doubao:doubao-seed-2-1-lite-260915': '豆包·Seed 2.1 Lite（需开通）',
  'doubao:Doubao-Seed-2.0-pro':      '豆包·Seed 2.0 Pro（深度推理）',
  'doubao:Doubao-Seed-2.0-lite':     '豆包·Seed 2.0 Lite（均衡）',
  'doubao:Doubao-Seed-2.0-mini':     '豆包·Seed 2.0 Mini（快速）',
  'opencode:deepseek-v4-pro':        'OpenCode Go·DeepSeek V4 Pro',
  'opencode:deepseek-flash':      'OpenCode Go·DeepSeek V4.1 Flash',
  'opencode:deepseek-v4-flash':   'OpenCode Go·DeepSeek V4.1 Flash',
  'opencode:kimi-k3':                'OpenCode Go·Kimi K3',
  'opencode:kimi-k2.7-code':         'OpenCode Go·Kimi K2.7 Code',
  'opencode:kimi-k2.6':              'OpenCode Go·Kimi K2.6',
  'opencode:kimi-k2.5':              'OpenCode Go·Kimi K2.5',
  'opencode:glm-5.2':                'OpenCode Go·GLM 5.2',
  'opencode:glm-5.1':                'OpenCode Go·GLM 5.1',
  'opencode:glm-5':                  'OpenCode Go·GLM 5',
  'opencode:qwen3.8-max':            'OpenCode Go·Qwen3.8 Max',
  'opencode:qwen3.7-max':            'OpenCode Go·Qwen3.7 Max',
  'opencode:qwen3.7-plus':           'OpenCode Go·Qwen3.7 Plus',
  'opencode:qwen3.6-plus':           'OpenCode Go·Qwen3.6 Plus',
  'opencode:qwen3.5-plus':           'OpenCode Go·Qwen3.5 Plus',
  'opencode:minimax-m3':             'OpenCode Go·MiniMax M3',
  'opencode:minimax-m2.7':           'OpenCode Go·MiniMax M2.7',
  'opencode:minimax-m2.5':           'OpenCode Go·MiniMax M2.5',
  'opencode:mimo-v2.5-pro':          'OpenCode Go·MiMo V2.5 Pro',
  'opencode:mimo-v2.5':              'OpenCode Go·MiMo V2.5',
  'opencode:mimo-v2-pro':            'OpenCode Go·MiMo V2 Pro（暂不可用）',
  'opencode:mimo-v2-omni':           'OpenCode Go·MiMo V2 Omni（暂不可用）',
  'opencode:hy3':                    'OpenCode Go·Hy3',
  'opencode:hy3-preview':            'OpenCode Go·Hy3 Preview（暂不可用）',
  'opencode:gpt-5.6-luna':           'OpenCode Go·GPT-5.6 Luna（暂不可用）',
  'opencode:grok-4.5':               'OpenCode Go·Grok 4.5（暂不可用）',
  'opencode:grok-4.7':               'OpenCode Go·Grok 4.7',
};

/** 需要显示"推理模式"慢速提示的模型 */
const ASK_SLOW_MODELS = new Set(['deepseek-reasoner', 'deepseek-ai/DeepSeek-R1']);

/** 大模型自定义选择列表：单模型描述 */
const ASK_MODEL_DESCRIPTIONS = {
  'deepseek-flash': '快速响应，适合日常问答与轻量任务',
  'deepseek-v4-pro': '推理更强，适合复杂法律分析与长文本',
  'deepseek-chat': '历史兼容标识，建议使用当前官方模型',
  'deepseek-reasoner': '深度推理，回答更全面但耗时较长',
  'scnet:MiniMax-M2.5': '超算平台高性能大模型',
  'scnet:DeepSeek-V3.1': '超算平台 DeepSeek V3.1',
  'scnet:DeepSeek-R1': '超算平台深度推理模型',
  'scnet:Qwen3-Coder': '超算平台代码能力模型',
  'scnet:Qwen3-235B-A22B': '超算平台千问旗舰',
  'deepseek-ai/DeepSeek-V3': '硅基托管 DeepSeek V3',
  'deepseek-ai/DeepSeek-V3.2': '硅基托管 DeepSeek V3.2，推理更强',
  'deepseek-ai/DeepSeek-R1': '硅基托管深度推理模型',
  'Qwen/Qwen2.5-72B-Instruct': '通义千问 2.5 旗舰',
  'Qwen/Qwen2.5-32B-Instruct': '通义千问 2.5 均衡',
  'Qwen/Qwen2.5-14B-Instruct': '通义千问 2.5 轻量',
  'Qwen/Qwen2.5-7B-Instruct': '通义千问 2.5 快速',
  'THUDM/glm-4-9b-chat': '智谱 GLM-4 轻量快速',
  'meta-llama/Meta-Llama-3.1-8B-Instruct': 'Llama 3.1 开源轻量模型',
  'Pro/MiniMaxAI/MiniMax-M2.5': 'MiniMax M2.5 高性能模型',
  'doubao:doubao-seed-2-1-pro-260915': '0915 新版；需在火山方舟控制台开通服务',
  'doubao:doubao-seed-2-1-lite-260915': '0915 新版；需在火山方舟控制台开通服务',
  'doubao:Doubao-Seed-2.0-pro': '深度推理旗舰',
  'doubao:Doubao-Seed-2.0-lite': '性能与速度均衡',
  'doubao:Doubao-Seed-2.0-mini': '轻量快速',
  'opencode:deepseek-v4-pro': '深度求索旗舰',
  'opencode:deepseek-flash': '深度求索快速响应',
  'opencode:kimi-k3': '月之暗面最新旗舰',
  'opencode:kimi-k2.7-code': '月之暗面代码能力优化',
  'opencode:kimi-k2.6': '月之暗面稳定版本',
  'opencode:kimi-k2.5': '月之暗面稳定版本',
  'opencode:glm-5.2': '智谱 GLM 5.2 旗舰',
  'opencode:glm-5.1': '智谱 GLM 5.1',
  'opencode:glm-5': '智谱 GLM 5',
  'opencode:qwen3.8-max': '通义千问 3.8 Max',
  'opencode:qwen3.7-max': '通义千问 3.7 Max',
  'opencode:qwen3.7-plus': '通义千问 3.7 Plus',
  'opencode:qwen3.6-plus': '通义千问 3.6 Plus',
  'opencode:qwen3.5-plus': '通义千问 3.5 Plus',
  'opencode:minimax-m3': 'MiniMax M3',
  'opencode:minimax-m2.7': 'MiniMax M2.7',
  'opencode:minimax-m2.5': 'MiniMax M2.5',
  'opencode:mimo-v2.5-pro': '小米 MiMo V2.5 Pro',
  'opencode:mimo-v2.5': '小米 MiMo V2.5',
  'opencode:mimo-v2-pro': '小米 MiMo V2 Pro',
  'opencode:mimo-v2-omni': '小米 MiMo V2 Omni',
  'opencode:hy3': '幻方 Hy3',
  'opencode:hy3-preview': '幻方 Hy3 预览版',
  'opencode:gpt-5.6-luna': 'OpenAI GPT-5.6 Luna',
  'opencode:grok-4.5': 'xAI Grok 4.5',
  'opencode:grok-4.7': 'xAI Grok 4.7 · OpenCode Go',
};

/** 大模型自定义选择列表：分组说明（按分组名） */
const ASK_MODEL_GROUP_DESCRIPTIONS = {
  'DeepSeek': '深度求索官方模型',
  '千问 AI 平台': '千问官方模型',
  '超算互联网': '超算互联网算力平台',
  '硅基流动': '硅基流动开放平台',
  '豆包（火山引擎）': '火山引擎方舟平台',
  'OpenCode Go': 'OpenCode Go 通用网关',
};

/** AI 增强模型目录缓存（与 AI API 管理页共享后端配置，短时缓存避免频繁请求） */
let askModelCatalogCache = null;
let askCatalogRevision = 0;
let nextAskModelSync = 0;
const ASK_MODEL_CATALOG_TTL = 20000;

async function loadAskModelCatalog(force = false) {
  if (!force && askModelCatalogCache && (Date.now() - askModelCatalogCache.at) < ASK_MODEL_CATALOG_TTL) {
    return askModelCatalogCache.data;
  }
  try {
    const revision = askCatalogRevision;
    const response = await fetch('/api/ai-ask-models', { cache: 'no-store', headers: { 'Content-Type': 'application/json' } });
    if (!response.ok) return null;
    const data = await response.json();
    if (revision !== askCatalogRevision || !data || !Array.isArray(data.groups)) return null;
    askModelCatalogCache = { at: Date.now(), data };
    return data;
  } catch (_) {
    return null;
  }
}

// Render cached choices immediately. A send during discovery waits for the
// selected version so the very first request cannot bypass confirmation.
function syncAskModelCatalog() {
  const sel = document.getElementById('ask-model-select');
  if (!sel || !askBalanceIsVisible()) return;
  if (sel.catalogSync || Date.now() < nextAskModelSync) return sel.catalogSync;
  const revision = askCatalogRevision;
  nextAskModelSync = Date.now() + 30 * 60 * 1000;
  sel.catalogSync = fetch('/api/ai-providers/sync-models?ask=true', {method:'POST'})
    .then(response => {
      if (!response.ok) throw new Error('模型列表未更新');
      return response.json();
    })
    .then(data => {
      if (revision !== askCatalogRevision || !Array.isArray(data?.groups)) return;
      const previous = askModelCatalogCache?.data;
      askModelCatalogCache = {at:Date.now(), data};
      if (JSON.stringify(previous) === JSON.stringify(data)) return;
      const focused = document.activeElement?.dataset?.modelValue;
      buildAskModelSelect(data);
      if (focused) {
        document.querySelector(`#ask-model-menu [data-model-value="${CSS.escape(focused)}"]`)?.focus({preventScroll:true});
      }
    }).catch(() => {
      // A failed background check leaves the last successful list available.
      nextAskModelSync = Date.now() + 5 * 60 * 1000;
    }).finally(() => { sel.catalogSync = null; });
  return sel.catalogSync;
}

async function confirmAskModelUse(select) {
  const option = select.selectedOptions[0];
  const version = option?.dataset.version;
  if (!version) return true;
  const key = 'stella-ai-confirmed:' + JSON.stringify([option.dataset.provider, option.value, version]);
  if (localStorage.getItem(key) === '1') return true;
  if (select.confirmingModel) return false;
  select.confirmingModel = true;
  try {
    const provider = cleanAskModelGroupLabel(option.parentElement.label);
    const accepted = await confirmArticleTrashAction('首次使用这个模型版本？',
      `服务商  ${provider}\n模型  ${version}\n\n确认后将把本次问题和所选材料交给该模型处理。此版本只需确认一次。`, '确认并发送');
    if (!accepted) return false;
    if (select.value !== option.value || select.selectedOptions[0]?.dataset.version !== version) {
      showToast('模型已更改，请核对后重新发送。', 'warning');
      return false;
    }
    localStorage.setItem(key, '1');
    return true;
  } finally {
    select.confirmingModel = false;
  }
}

window.addEventListener('apex:ai-models-changed', () => {
  askCatalogRevision++;
  clearAskModelCatalogCache();
  if (askBalanceIsVisible()) initAskModelSelect();
});

function clearAskModelCatalogCache() {
  askModelCatalogCache = null;
  resetCaseHubVisionCheck();
  updateCaseHubOcrControl();
}

// 管理页修改默认模型/可见性后，回到本页面时立即重新读取，保证实时生效
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) clearAskModelCatalogCache();
});
window.addEventListener('focus', clearAskModelCatalogCache);

function buildAskModelSelect(catalog) {
  const sel = document.getElementById('ask-model-select');
  if (!sel || !catalog) return;
  populateAskModelOptions(sel, catalog);
  renderAskModelMenu();
  updateAskModelMenuUI();
  return sel.value;
}

function populateAskModelOptions(sel, catalog) {
  sel.innerHTML = catalog.groups.map(group => {
    const options = group.models.map(model => {
      ASK_MODEL_LABELS[model.value] = model.label;
      const isDefault = model.value === catalog.default_model;
      const levels = model.reasoning_levels;
      const reasoning = Array.isArray(levels)
        ? ` data-levels="${escapeAttr(levels.join(','))}" data-effort="${escapeAttr(model.reasoning_default || '')}"` : '';
      return `<option${reasoning} data-provider="${escapeAttr(group.provider)}" data-version="${escapeAttr(model.confirmation_version || '')}" value="${escapeAttr(model.value)}">${escapeHtml(model.label)}${isDefault ? '【默认】' : ''}</option>`;
    }).join('');
    return `<optgroup label="── ${escapeHtml(group.label)} ──">${options}</optgroup>`;
  }).join('') || '<option value="">暂无可选模型</option>';

  // 优先沿用用户曾选择的模型（仍可见时），否则回退到管理页设置的默认模型
  const savedModelRaw = localStorage.getItem('ask-default-model');
  const available = new Set(Array.from(sel.options, option => option.value));
  const savedModel = available.has(savedModelRaw) ? savedModelRaw : LEGACY_AI_ASK_MODEL_MAP[savedModelRaw];
  if (savedModel && available.has(savedModel)) sel.value = savedModel;
  else if (catalog.default_model && available.has(catalog.default_model)) {
    sel.value = catalog.default_model;
  } else {
    sel.value = sel.options[0].value;
  }
}

// Balance belongs to the API account, not to the model's brand name.
let askBalanceTimer = null;
let askBalanceController = null;
let askBalanceProvider = '';
let askBalanceUpdatedAt = 0;
const ASK_BALANCE_INTERVAL = 30000;

function currentAskBalanceProvider() {
  const select = document.getElementById('ask-model-select');
  return select?.options[select.selectedIndex]?.dataset.provider || '';
}

function askBalanceIsVisible() {
  const panel = document.getElementById('ask-panel');
  return !document.hidden && !!panel?.classList.contains('open') && panel.getClientRects().length > 0;
}

function syncAskAccountBalance(force = false) {
  clearTimeout(askBalanceTimer);
  askBalanceTimer = null;
  const badge = document.getElementById('ask-account-balance');
  if (!badge) return;
  const provider = currentAskBalanceProvider();
  const changed = provider !== askBalanceProvider;
  if (changed || !askBalanceIsVisible()) {
    askBalanceController?.abort();
    askBalanceController = null;
  }
  if (changed) {
    askBalanceProvider = provider;
    askBalanceUpdatedAt = 0;
    badge.hidden = true;
    badge.textContent = '';
  }
  if (!['deepseek', 'siliconflow'].includes(provider)) {
    badge.hidden = true;
    return;
  }
  if (!askBalanceIsVisible()) return;
  if (!askBalanceController && (force || Date.now() - askBalanceUpdatedAt >= ASK_BALANCE_INTERVAL)) {
    refreshAskAccountBalance(provider);
  } else if (!askBalanceController) {
    askBalanceTimer = setTimeout(syncAskAccountBalance, Math.max(1, ASK_BALANCE_INTERVAL - (Date.now() - askBalanceUpdatedAt)));
  }
}

async function refreshAskAccountBalance(provider) {
  const controller = new AbortController();
  askBalanceController = controller;
  const timeout = setTimeout(() => controller.abort(), 12000);
  const badge = document.getElementById('ask-account-balance');
  try {
    const response = await fetch(`/api/ai-providers/${encodeURIComponent(provider)}/balance`, {
      signal: controller.signal, cache: 'no-store',
    });
    const result = response.ok ? await response.json() : null;
    if (askBalanceController !== controller || provider !== currentAskBalanceProvider()) return;
    const value = result?.balance;
    if (!result?.ok || result.unsupported || value === null || value === undefined || value === '' || !Number.isFinite(Number(value))) {
      badge.hidden = true;
      return;
    }
    const currency = String(result.currency || 'CNY');
    const amount = Number(value).toLocaleString('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 4});
    badge.textContent = `余额 ${currency === 'CNY' ? '¥' : currency + ' '}${amount}`;
    badge.title = `${provider === 'deepseek' ? 'DeepSeek 官方' : '硅基流动'}账户余额 · ${new Date().toLocaleTimeString('zh-CN')}更新 · 点击刷新`;
    badge.hidden = false;
  } catch (_) {
    if (askBalanceController === controller) badge.hidden = true;
  } finally {
    clearTimeout(timeout);
    if (askBalanceController === controller) {
      askBalanceController = null;
      askBalanceUpdatedAt = Date.now();
      if (askBalanceIsVisible()) askBalanceTimer = setTimeout(syncAskAccountBalance, ASK_BALANCE_INTERVAL);
    }
  }
}

document.addEventListener('visibilitychange', () => syncAskAccountBalance(true));
window.addEventListener('focus', () => syncAskAccountBalance(true));

/** 清理分组标签上的装饰横线 */
function cleanAskModelGroupLabel(label) {
  return String(label || '其他').replace(/^[\s─]+|[\s─]+$/g, '').trim() || '其他';
}

/** 依据隐藏原生选择框渲染自定义大模型选择列表（分组分栏，参照 MCP 扩展菜单） */
function renderAskModelMenu() {
  const columns = document.getElementById('ask-model-menu-columns');
  const countEl = document.getElementById('ask-model-menu-count');
  const sel = document.getElementById('ask-model-select');
  if (!columns || !sel) return;

  const groups = [];
  const seenValues = new Set();
  for (const option of sel.options) {
    const groupLabel = option.parentElement && option.parentElement.tagName === 'OPTGROUP' ? option.parentElement.label : '';
    let group = groups.find(item => item.rawLabel === groupLabel);
    if (!group) {
      group = { rawLabel: groupLabel, label: cleanAskModelGroupLabel(groupLabel), models: [] };
      groups.push(group);
    }
    if (!option.value || seenValues.has(option.value)) continue;
    seenValues.add(option.value);
    const rawLabel = option.textContent.replace('【默认】', '').trim();
    const unavailable = rawLabel.includes('暂不可用');
    const isDefault = option.textContent.includes('【默认】');
    group.models.push({
      value: option.value,
      label: unavailable ? rawLabel.replace('（暂不可用）', '').trim() : rawLabel,
      unavailable,
      isDefault,
    });
  }
  const visibleGroups = groups.filter(group => group.models.length);

  if (countEl) countEl.textContent = `共 ${seenValues.size} 个模型`;
  columns.innerHTML = visibleGroups.map(group => `
    <div class="ask-model-menu-column">
      <div class="ask-model-menu-col-title">${escapeHtml(group.label)}</div>
      ${group.models.map(model => `
        <button type="button" role="menuitemradio" data-model-value="${escapeAttr(model.value)}" aria-checked="false">
          <span class="ask-model-menu-check"><svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3.5 8.5 6.5 11.5 12.5 5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></span>
          <span>
            <strong><span class="ask-model-menu-name">${escapeHtml(model.label)}</span>${model.isDefault ? '<em class="ask-model-menu-badge ask-model-menu-badge-default">默认</em>' : ''}${model.unavailable ? '<em class="ask-model-menu-badge ask-model-menu-badge-off">暂不可用</em>' : ''}</strong>
            <small>${escapeHtml(ASK_MODEL_DESCRIPTIONS[model.value] || ASK_MODEL_GROUP_DESCRIPTIONS[group.label] || '通用问答模型')}</small>
          </span>
        </button>`).join('')}
    </div>`).join('');
}

function toggleAskModelMenu(event) {
  if (event) event.stopPropagation();
  const menu = document.getElementById('ask-model-menu');
  const button = document.getElementById('ask-model-picker-btn');
  if (!menu || !button) return;
  const willOpen = menu.hidden;
  if (willOpen) {
    ASK_WORKSPACE_MENUS.forEach(name => closeAskWorkspaceMenu(name));
    closeAskSkillMenu();
    closeAskPresetMenu();
    closeAskReasoningMenu();
    closeAskSearchMenu();
    const columns = document.getElementById('ask-model-menu-columns');
    if (columns && !columns.children.length) renderAskModelMenu();
    closeAskMcpMenu();
  }
  menu.hidden = !willOpen;
  button.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
  if (willOpen) {
    syncAskModelCatalog();
    updateAskModelMenuUI();
    positionAskPopupMenu(button, menu);
    const selected = menu.querySelector('.selected') || menu.querySelector('button');
    setTimeout(() => {
      if (menu.hidden || !selected) return;
      selected.focus({preventScroll:true});
      selected.scrollIntoView({block: 'nearest'});
    }, 0);
  }
}

function closeAskModelMenu() {
  const menu = document.getElementById('ask-model-menu');
  const button = document.getElementById('ask-model-picker-btn');
  if (menu) menu.hidden = true;
  if (button) button.setAttribute('aria-expanded', 'false');
}

const ASK_REASONING_LABELS = {'':'默认', fast:'快速', minimal:'极轻', low:'轻度', medium:'均衡', high:'深度', xhigh:'超深', max:'最深'};
let askReasoningSlider = null;
let askReasoningAnchor = null;
function askReasoningOptions(model) {
  const select = document.getElementById('ask-model-select');
  const option = Array.from(select?.options || []).find(item => item.value === model);
  if (!option) return [];
  // Static offline options and older servers lack the capability projection.
  if (option.dataset.levels == null) {
    return ['deepseek-flash', 'deepseek-v4-pro'].includes(model) ? ['fast','low','high','max'] : [];
  }
  const levels = option.dataset.levels.split(',').filter(key => key && Object.hasOwn(ASK_REASONING_LABELS, key));
  if (levels.length && !option.dataset.effort) levels.unshift('');
  return levels;
}
function askReasoningForModel(model, options = askReasoningOptions(model)) {
  if (!options.length) return '';
  const saved = localStorage.getItem('ask-reasoning-' + model);
  if (options.includes(saved)) return saved;
  const select = document.getElementById('ask-model-select');
  const option = Array.from(select?.options || []).find(item => item.value === model);
  const fallback = option?.dataset.effort ?? (model === 'deepseek-v4-pro' ? 'high' : 'fast');
  return options.includes(fallback) ? fallback : options[0];
}
function closeAskReasoningMenu() {
  const menu = document.getElementById('ask-reasoning-menu');
  if (menu) menu.hidden = true;
  askReasoningAnchor?.disconnect();
  askReasoningSlider?.stop();
  document.getElementById('ask-reasoning-btn')?.setAttribute('aria-expanded', 'false');
}
function updateAskReasoningUI() {
  const model = document.getElementById('ask-model-select')?.value || '';
  const options = askReasoningOptions(model);
  const picker = document.getElementById('ask-reasoning-picker');
  if (!picker) return;
  if (picker.dataset.model !== model) closeAskReasoningMenu();
  picker.dataset.model = model;
  picker.hidden = options.length < 2;
  if (picker.hidden) return closeAskReasoningMenu();
  const effort = askReasoningForModel(model, options);
  const button = document.getElementById('ask-reasoning-btn');
  button.title = askSourceMode === 'public_web_cases' && askContext?.type !== 'combined'
    ? '调节案例检索中的问题分析与案例核验思考深度' : '调节当前模型的思考深度';
  button.setAttribute('aria-label', '思考深度，' + ASK_REASONING_LABELS[effort]);
  document.getElementById('ask-reasoning-label').textContent = ASK_REASONING_LABELS[effort];
  const active = Math.round(3 * options.indexOf(effort) / (options.length - 1));
  button.querySelectorAll('.ask-depth-meter i').forEach((bar, index) => bar.classList.toggle('filled', index <= active));
  askReasoningSlider?.setValue(effort, options, ASK_REASONING_LABELS);
}
function toggleAskReasoningMenu(event) {
  event?.stopPropagation();
  const menu = document.getElementById('ask-reasoning-menu');
  const button = document.getElementById('ask-reasoning-btn');
  if (!menu || !button) return;
  if (!menu.hidden) return closeAskReasoningMenu();
  ASK_WORKSPACE_MENUS.forEach(name => closeAskWorkspaceMenu(name));
  closeAskSkillMenu();
  closeAskPresetMenu();
  closeAskSearchMenu(); closeAskModelMenu(); closeAskMcpMenu();
  askReasoningSlider ??= window.StellaReasoningSlider.mount(menu, selectAskReasoning);
  updateAskReasoningUI();
  menu.hidden = false;
  button.setAttribute('aria-expanded', 'true');
  const position = () => positionAskPopupMenu(button, menu, {above:true});
  position();
  // History and attachment changes can move the anchor without resizing the window.
  askReasoningAnchor ??= new ResizeObserver(position);
  askReasoningAnchor.observe(button.closest('.ask-composer-card'));
  askReasoningAnchor.observe(menu.querySelector('.ask-brain-content'));
  menu.querySelector('#ask-brain-control').focus({preventScroll:true});
}
function selectAskReasoning(effort) {
  const model = document.getElementById('ask-model-select')?.value || '';
  if (!askReasoningOptions(model).includes(effort)) return;
  localStorage.setItem('ask-reasoning-' + model, effort);
  updateAskReasoningUI();
}

let askPresetItems = [];
function closeAskPresetMenu() {
  const menu = document.getElementById('ask-preset-menu');
  if (menu) menu.hidden = true;
  document.getElementById('ask-preset-btn')?.setAttribute('aria-expanded', 'false');
}
function askPresetSourcesLabel(item) {
  const manual = {'aluris_only':['aluris'], 'national_law_only':['national_law'], 'mcp_both':['aluris','national_law']};
  const mcp = item.source_mode.startsWith('mcp:') ? item.source_mode.slice(4).split(',') : manual[item.source_mode];
  if (mcp) return mcp.map(source => ASK_MCP_SOURCE_LABELS[source] || source).join(' + ');
  if (item.source_mode === 'hybrid') return '知识库 + 自动 MCP';
  if (item.source_mode === 'direct_ai') return '直接问 AI';
  if (item.source_mode === 'direct_ai_web') return '直接问 AI + 联网';
  if (!Array.isArray(item.sources)) return item.source_mode === 'public_web_cases' ? '公开案例' : '按当前本地范围';
  const labels = item.sources.map(source => ASK_COMBINED_LABELS[source]).filter(Boolean);
  labels.push(...(item.case_mcp_sources || []).map(source => ASK_MCP_SOURCE_LABELS[source] || source));
  return labels.join(' + ') || '当前所选文件';
}

function renderAskPresets() {
  const list = document.getElementById('ask-preset-list');
  if (!list) return;
  list.innerHTML = askPresetItems.length ? askPresetItems.map(item => `
    <div class="ask-preset-row">
      <button type="button" class="ask-preset-apply" data-preset-id="${escapeHtml(item.id)}" onclick="applyAskPreset(this.dataset.presetId)">
        <strong>${escapeHtml(item.name)}</strong>
        <small>${escapeHtml(askPresetSourcesLabel(item))}</small>
        <small>${escapeHtml(ASK_MODEL_LABELS[item.model] || item.model)} · ${item.skill_id ? '已选 Skill' : '不使用 Skill'}${item.reasoning_effort ? ' · 思考：' + escapeHtml(ASK_REASONING_LABELS[item.reasoning_effort] || item.reasoning_effort) : ''}</small>
      </button>
      <button type="button" class="ask-preset-delete" data-preset-id="${escapeHtml(item.id)}" onclick="deleteAskPreset(this.dataset.presetId)" aria-label="删除 ${escapeHtml(item.name)}" title="删除固定搭配"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>
    </div>`).join('') : '<p class="ask-preset-empty">还没有固定搭配，设置好后可在上方保存。</p>';
  positionAskPopupMenu(document.getElementById('ask-preset-btn'), document.getElementById('ask-preset-menu'), {above:true});
}
async function toggleAskPresetMenu(event) {
  event?.stopPropagation();
  const menu = document.getElementById('ask-preset-menu'), button = document.getElementById('ask-preset-btn');
  if (!menu || !button) return;
  if (!menu.hidden) return closeAskPresetMenu();
  ASK_WORKSPACE_MENUS.forEach(name => closeAskWorkspaceMenu(name));
  closeAskSearchMenu(); closeAskModelMenu(); closeAskReasoningMenu(); closeAskMcpMenu(); closeAskSkillMenu();
  menu.hidden = false; button.setAttribute('aria-expanded','true');
  const list = document.getElementById('ask-preset-list');
  if (list) list.textContent = '正在读取固定搭配…';
  positionAskPopupMenu(button, menu, {above:true});
  document.getElementById('ask-preset-name')?.focus({preventScroll:true});
  try {
    const response = await fetch('/api/ai-ask/presets', {cache:'no-store'});
    const data = await response.json();
    if (!response.ok || !Array.isArray(data.presets)) throw new Error(data.detail || '读取失败');
    askPresetItems = data.presets;
    if (menu.hidden) return;
    renderAskPresets();
  } catch (error) {
    if (list) list.textContent = error.message || '读取失败，请稍后重试';
    positionAskPopupMenu(button, menu, {above:true});
  }
}
async function saveAskPreset(event) {
  event?.preventDefault();
  const input = document.getElementById('ask-preset-name');
  const name = input?.value.trim() || '';
  if (!name || name.length > 40) return showToast('请输入 1 至 40 字的搭配名称','warning');
  if (askContext?.type === 'case_database') return showToast('请在 AI 增强中保存问答搭配','warning');
  const model = document.getElementById('ask-model-select')?.value || '';
  const snapshot = {name, model, source_mode:askSourceMode, skill_id:askSkillId || '', reasoning_effort:askReasoningForModel(model)};
  if (askSourceMode === 'local_only' || (askSourceMode === 'public_web_cases' && askContext?.type === 'combined')) {
    snapshot.sources = [...askEffectiveSources().kinds].filter(source => source !== 'files');
    if (askContext?.caseHub) snapshot.case_mcp_sources = getSelectedAskMcpSources();
  }
  const button = event?.submitter;
  if (button?.disabled) return;
  if (button) button.disabled = true;
  try {
    const current = await fetch('/api/preferences/case-search-source', {cache:'no-store'});
    const preference = await current.json();
    if (!current.ok || !CASE_SEARCH_SOURCE_DEFAULTS[preference.value]) throw new Error('无法读取案例检索默认来源，请稍后重试');
    const payload = {...snapshot, case_source:preference.value};
    const response = await fetch('/api/ai-ask/presets', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || '保存失败');
    askPresetItems.push(data.preset); renderAskPresets(); input.value = '';
    showToast('固定搭配已保存','success');
  } catch (error) { showToast(error.message || '保存固定搭配失败','error'); }
  finally { if (button) button.disabled = false; }
}
function askPresetScope(preset) {
  const current = askEffectiveSources();
  const fixedKnowledge = !!current.kb;
  const fixedFada = Array.isArray(current.fada?.ids);
  const combineMode = ['local_only', 'public_web_cases'].includes(preset.source_mode);
  if (!combineMode) {
    if (fixedKnowledge || fixedFada || current.files || askContext?.caseHub) {
      throw new Error('此搭配会切换问答方式，请先退出当前文章、答问或案件文件范围');
    }
    return null;
  }
  if (!Array.isArray(preset.sources) && preset.source_mode === 'public_web_cases' && (!askContext || askContext.type === 'public_web_cases')) return {type:'public_web_cases'};

  // Legacy presets recorded only the mode. Keep their current local scopes.
  const kinds = Array.isArray(preset.sources) ? new Set(preset.sources) :
    new Set([...current.kinds].filter(source => ['knowledge', 'fada', 'files'].includes(source)));
  if (current.files) kinds.add('files');
  if (preset.source_mode === 'public_web_cases') kinds.add('publicweb');
  if (!kinds.size && !Array.isArray(preset.sources)) kinds.add('knowledge');
  if (!kinds.size) throw new Error('此搭配需要文件，请先选择文件再应用');
  if ((fixedKnowledge && !kinds.has('knowledge')) || (fixedFada && !kinds.has('fada'))) {
    throw new Error('此搭配的检索来源不匹配当前文章或答问范围，请先退出当前范围');
  }
  if (!askContext?.caseHub && preset.case_mcp_sources?.length) {
    throw new Error('此搭配包含案件专业库，请在本案研究中应用');
  }
  return {...current, kinds};
}

async function applyAskPreset(id) {
  const preset = askPresetItems.find(item => item.id === id);
  if (!preset) return showToast('固定搭配不存在，请重新打开列表','warning');
  if (askIsLoading) return showToast('当前回答仍在生成，请完成后再切换设置','warning');
  if (askContext?.type === 'case_database') return showToast('请在 AI 增强中调用问答搭配','warning');
  const select = document.getElementById('ask-model-select');
  if (!select || !Array.from(select.options).some(option => option.value === preset.model)) return showToast('搭配中的模型当前不可用，请先在 AI API 管理中启用','warning');
  if (preset.reasoning_effort && !askReasoningOptions(preset.model).includes(preset.reasoning_effort)) {
    return showToast('搭配中的思考档位已不可用，请重新选择后保存','warning');
  }
  const oldModes = {'aluris_only':'mcp:aluris', 'national_law_only':'mcp:national_law', 'mcp_both':'mcp:aluris,national_law'};
  const mode = oldModes[preset.source_mode] || preset.source_mode;
  const mcp = mode.startsWith('mcp:') ? mode.slice(4).split(',') : preset.case_mcp_sources || [];
  if (mcp.length && mcp.some(source => !getSelectableAskMcpSources().includes(source))) {
    return showToast('搭配中的 MCP 来源当前不可用','warning');
  }
  try {
    const originalContext = askContext;
    const scope = askPresetScope(preset);
    if (preset.skill_id && !askSkillListLoaded) await loadAskSkillList();
    if (askContext !== originalContext) return;
    if (preset.skill_id && !askSkillList?.some(skill => skill.id === preset.skill_id)) throw new Error('搭配中的 Skill 已不可用，请重新选择后保存');
    const response = await fetch('/api/preferences/case-search-source', {method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({value:preset.case_source})});
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || '案例来源设置失败');
    if (askContext !== originalContext) return;
    applyCaseSearchSourceDefault(data.value);
    askSkillId = preset.skill_id || '';
    localStorage.setItem('ask-skill-id', askSkillId);
    if (preset.reasoning_effort != null) localStorage.setItem('ask-reasoning-' + preset.model, preset.reasoning_effort);
    selectAskModel(preset.model);
    if (scope) {
      askLocalSourceMemory = null;
      if (askContext?.caseHub && Array.isArray(preset.case_mcp_sources)) {
        askContext = {...askContext, mcpSources:[...preset.case_mcp_sources]};
      }
      setAskCombinedSources(scope);
    } else {
      setAskSourceMode(mode);
    }
    syncAskContextToActiveTab();
    updateAskSkillUI();
    updateAskSourceModeUI();
    closeAskPresetMenu();
    document.getElementById('ask-input')?.focus({preventScroll:true});
    showToast(`已应用固定搭配：${preset.name}`,'success');
  } catch (error) { showToast(error.message || '应用固定搭配失败','error'); }
}
async function deleteAskPreset(id) {
  const item = askPresetItems.find(entry => entry.id === id);
  if (!item) return;
  const button = document.querySelector(`.ask-preset-delete[data-preset-id="${id}"]`);
  if (button && button.dataset.confirm !== 'yes') {
    button.dataset.confirm = 'yes'; button.textContent = '确认删除'; button.title = '再次点击删除'; return;
  }
  try {
    const response = await fetch('/api/ai-ask/presets/' + encodeURIComponent(id), {method:'DELETE'});
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || '删除失败');
    askPresetItems = askPresetItems.filter(entry => entry.id !== id); renderAskPresets(); showToast('固定搭配已删除','success');
  } catch (error) { showToast(error.message || '删除失败','error'); }
}

function selectAskModel(value) {
  const sel = document.getElementById('ask-model-select');
  if (!sel || !value) return;
  const fromMenu = document.getElementById('ask-model-menu')?.hidden === false;
  if (sel.value !== value) {
    sel.value = value;
    sel.dispatchEvent(new Event('change', { bubbles: true }));
  }
  updateAskModelMenuUI();
  closeAskModelMenu();
  if (fromMenu) document.getElementById('ask-model-picker-btn')?.focus({preventScroll:true});
}

/** 同步自定义列表的选中态与选择器按钮文案 */
function updateAskModelMenuUI() {
  const sel = document.getElementById('ask-model-select');
  const current = sel?.value;
  updateAskReasoningUI();
  document.querySelectorAll('#ask-model-menu [data-model-value]').forEach(item => {
    const selected = item.dataset.modelValue === current;
    item.classList.toggle('selected', selected);
    item.setAttribute('aria-checked', selected ? 'true' : 'false');
  });
  const buttonLabel = document.getElementById('ask-model-picker-label');
  if (buttonLabel && sel) {
    const option = Array.from(sel.options).find(opt => opt.value === current);
    buttonLabel.textContent = option
      ? option.textContent.replace('【默认】', '').trim()
      : (ASK_MODEL_LABELS[current] || current);
  }
}

async function initAskModelSelect() {
  const sel = document.getElementById('ask-model-select');
  if (!sel) return;

  // 从后端读取（受 AI API 管理页控制）的可见模型列表并重建选项
  const ready = sel.catalogReady = loadAskModelCatalog();
  const catalog = await ready;
  if (sel.catalogReady !== ready) return;
  sel.catalogReady = null;
  if (catalog) buildAskModelSelect(catalog);
  syncAskModelCatalog();

  // 更新标签 + 保存到 localStorage（仅绑定一次）
  const updateModelLabel = function() {
    const val = this.value || sel.value;
    const hintEl  = document.getElementById('ask-model-hint-reasoner');
    const option = sel.options[sel.selectedIndex];
    const display = option ? option.textContent.replace('【默认】', '').trim() : (ASK_MODEL_LABELS[val] || val);
    const pickerLabel = document.getElementById('ask-model-picker-label');
    if (pickerLabel) pickerLabel.textContent = display;
    if (hintEl)  hintEl.style.display = ASK_SLOW_MODELS.has(val) ? 'block' : 'none';
    // 持久化保存
    if (val) localStorage.setItem('ask-default-model', val);
    updateAskModelMenuUI();
    updateAskSourceModeUI();
    syncAskAccountBalance(true);
  };

  if (!sel._bound) {
    sel._bound = true;
    sel.addEventListener('change', updateModelLabel);
  }

  // 立即更新一次
  updateModelLabel.call(sel);
}
