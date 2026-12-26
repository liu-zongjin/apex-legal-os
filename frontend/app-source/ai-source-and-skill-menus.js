
/* ── 个人 Skill 选择 ────────────────────────────── */

function closeAskSkillMenu() {
  const menu = document.getElementById('ask-skill-menu');
  const button = document.getElementById('ask-skill-btn');
  if (menu) menu.hidden = true;
  if (button) button.setAttribute('aria-expanded', 'false');
}

async function loadAskSkillList(force = false) {
  if (askSkillListLoaded && !force) return askSkillList;
  try {
    const response = await fetch('/api/skills', { cache: 'no-store' });
    if (!response.ok) throw new Error(`读取失败（${response.status}）`);
    const data = await response.json();
    askSkillList = (data.skills || []).filter(item => item.source === 'personal' && !ASK_SKILL_EXCLUDED_IDS.has(item.id));
    askSkillListLoaded = true;
    if (askSkillId && !askSkillList.some(item=>item.id===askSkillId)) {
      askSkillId='';localStorage.removeItem('ask-skill-id');
    }
    updateAskSkillUI();
  } catch (error) {
    askSkillList = [];
    throw error;
  }
  return askSkillList;
}

function renderAskSkillMenu() {
  const list = document.getElementById('ask-skill-menu-list');
  const count = document.getElementById('ask-skill-menu-count');
  if (!list) return;
  if (count) count.textContent = `${askSkillList.length} 个`;
  if (!askSkillList.length) {
    list.innerHTML = '<div class="ask-skill-menu-empty">暂无个人 Skill，请先到 Skill 管理页创建</div>';
    return;
  }
  const reset = `<button type="button" class="ask-skill-menu-item ask-skill-menu-reset${askSkillId ? '' : ' selected'}" role="menuitemradio" data-skill-id="" aria-checked="${askSkillId ? 'false' : 'true'}" onclick="selectAskSkill('')" title="按系统默认方式回答"><span class="ask-skill-menu-check"><svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3.5 8.5 6.5 11.5 12.5 5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></span><span><strong>不使用 Skill</strong><small>按系统默认方式回答</small></span></button>`;
  const items = askSkillList.map(skill => `
    <button type="button" class="ask-skill-menu-item${askSkillId === skill.id ? ' selected' : ''}" role="menuitemradio" data-skill-id="${escapeHtml(skill.id)}" aria-checked="${askSkillId === skill.id ? 'true' : 'false'}" onclick="selectAskSkill('${escapeHtml(skill.id)}')" title="${escapeHtml(skill.display_name || skill.name)} — ${escapeHtml(skill.description || '')}">
      <span class="ask-skill-menu-check"><svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3.5 8.5 6.5 11.5 12.5 5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></span>
      <span><strong title="${escapeHtml(skill.display_name || skill.name)}">${escapeHtml(skill.display_name || skill.name)}</strong><small title="${escapeHtml(skill.description || '')}">${escapeHtml(skill.description || '')}</small></span>
      <span class="ask-skill-menu-tag">个人</span>
    </button>`).join('');
  list.innerHTML = reset + items;
}

function updateAskSkillUI() {
  if (askSkillId && ASK_SKILL_EXCLUDED_IDS.has(askSkillId)) {
    askSkillId = '';
    localStorage.removeItem('ask-skill-id');
  }
  const button = document.getElementById('ask-skill-btn');
  const label = document.getElementById('ask-skill-btn-label');
  if (!button || !label) return;
  const active = Boolean(askSkillId);
  button.classList.toggle('active', active);
  button.title = active
    ? '已选择个人 Skill，相关任务会使用；身份和记忆等通用问答不加载（点击可切换）'
    : '选择个人 Skill，用于相关任务';
  const current = askSkillList ? askSkillList.find(item => item.id === askSkillId) : null;
  label.textContent = current ? current.display_name || current.name : active ? '已选 Skill' : 'Skill';
  if (current) label.textContent = current.display_name || current.name;
}

function applyAskSkillMcpLinkage(notify) {
  if (['case_database', 'fada', 'public_web_cases'].includes(askContext?.type)) return;
  if (!notify) return;
  if (askSkillId !== ASK_SKILL_QUARK_DRIVE_ID) return;
  if (askSourceMode === 'mcp:quark_drive') return;
  if (!setSelectedAskMcpSources(['quark_drive'])) return;
  closeAskMcpMenu();
  updateAskSourceModeUI();
  if (notify) showToast('已联动：仅从夸克网盘 MCP 检索', 'success');
}

function positionAskPopupMenu(button, menu, { above = false, align = 'right' } = {}) {
  const panel = document.getElementById('ask-panel');
  if (!panel || !button || !menu || menu.hidden) return;
  // Share one containing block. A viewport-wide menu anchored to a small header
  // button can otherwise start hundreds of pixels outside the visible pane.
  if (menu.parentElement !== panel) panel.appendChild(menu);
  for (const key of ['width', 'maxHeight']) menu.style[key] = '';
  const desired = getComputedStyle(menu);
  const preferredWidth = parseFloat(desired.width) || 380;
  const preferredHeight = parseFloat(desired.maxHeight) || Infinity;
  const pane = panel.getBoundingClientRect(), anchor = button.getBoundingClientRect();
  const viewport = window.visualViewport;
  const viewLeft = viewport?.offsetLeft || 0, viewTop = viewport?.offsetTop || 0;
  const isSourcePanel = menu.id === 'ask-sources-menu';
  const contextEdge = isSourcePanel ? panel.querySelector('.ask-chat-area')?.getBoundingClientRect().left : null;
  const leftEdge = Math.max(12, viewLeft - pane.left + 12, contextEdge != null ? contextEdge - pane.left + 12 : 0);
  const rightEdge = Math.min(panel.clientWidth - 12, viewLeft + (viewport?.width || innerWidth) - pane.left - 12);
  const topEdge = Math.max(8, viewTop - pane.top + 8);
  const bottomEdge = Math.min(panel.clientHeight - 8, viewTop + (viewport?.height || innerHeight) - pane.top - 8);
  const width = Math.max(0, Math.min(preferredWidth, rightEdge - leftEdge));
  menu.style.position = 'absolute';
  menu.style.right = 'auto';
  menu.style.bottom = 'auto';
  menu.style.width = `${width}px`;
  const compactDepth = menu.id === 'ask-reasoning-menu' && rightEdge - leftEdge - width < 100;
  const preferredLeft = compactDepth ? (leftEdge + rightEdge - width) / 2
    : align === 'left' ? anchor.left - pane.left : anchor.right - pane.left - width;
  menu.style.left = `${Math.max(leftEdge, Math.min(preferredLeft, rightEdge - width))}px`;
  menu.style.zIndex = '5000';
  const below = Math.max(0, bottomEdge - (anchor.bottom - pane.top + 8));
  let anchorTop = anchor.top - pane.top;
  if (menu.id === 'ask-reasoning-menu') {
    const card = button.closest('.ask-composer-card')?.getBoundingClientRect();
    // In a drawer or a narrow window, keep the draft visible when the whole
    // popover fits above the composer. Short windows keep the button anchor.
    if (card && card.width - width < 180 && card.top - pane.top - topEdge >= menu.scrollHeight + 10) {
      const prompts = panel.querySelector('#ask-case-hub-prompts:not([hidden])')?.getBoundingClientRect();
      anchorTop = prompts && prompts.top - pane.top - topEdge >= menu.scrollHeight + 10
        ? prompts.top - pane.top : card.top - pane.top;
    }
  }
  const aboveSpace = Math.max(0, anchorTop - 8 - topEdge);
  const opensAbove = above ? aboveSpace > below : below < 180 && aboveSpace > below;
  menu.style.maxHeight = `${Math.max(0, Math.min(preferredHeight, opensAbove ? aboveSpace : below))}px`;
  if (isSourcePanel) menu.dataset.dock = opensAbove ? 'above' : 'below';
  else if (menu.id !== 'ask-model-menu') menu.style.overflowY = 'auto';
  menu.style.top = `${opensAbove ? Math.max(topEdge, anchorTop - menu.offsetHeight - 8) : anchor.bottom - pane.top + 8}px`;
}

function positionAskSkillMenu(button, menu) {
  positionAskPopupMenu(button, menu, { above: true, align: 'left' });
}

const ASK_WORKSPACE_MENUS = ['options', 'sources', 'files'];

function closeAskWorkspaceMenu(name, restoreFocus = false) {
  const menu = document.getElementById(`ask-${name}-menu`);
  if (!menu || menu.hidden) return;
  menu.hidden = true;
  const button = document.getElementById(`ask-${name}-btn`);
  button?.setAttribute('aria-expanded', 'false');
  if (name === 'sources') {
    closeAskSearchMenu();
    closeAskMcpMenu();
  }
  if (restoreFocus) button?.focus({preventScroll:true});
}

function toggleAskWorkspaceMenu(name) {
  const menu = document.getElementById(`ask-${name}-menu`);
  const button = document.getElementById(`ask-${name}-btn`);
  if (!menu || !button) return;
  if (!menu.hidden) return closeAskWorkspaceMenu(name);
  ASK_WORKSPACE_MENUS.forEach(other => closeAskWorkspaceMenu(other));
  closeAskModelMenu();
  closeAskPresetMenu();
  closeAskSkillMenu();
  closeAskReasoningMenu();
  if (name === 'sources' && askSourceMode === 'public_web_cases' && askContext?.type !== 'combined') {
    return changeAskCaseSources();
  }
  menu.hidden = false;
  button.setAttribute('aria-expanded', 'true');
  positionAskPopupMenu(button, menu, {above:name !== 'options', align:name === 'options' ? 'right' : 'left'});
  menu.querySelector('button:not([disabled]):not([hidden]), input')?.focus({preventScroll:true});
}

function closeAskWorkspacePopupOnEscape() {
  const quarkOverlay = document.getElementById('ask-quark-scope-overlay');
  if (quarkOverlay && !quarkOverlay.hidden) { closeAskQuarkScopeModal(); return true; }
  if (document.getElementById('ask-mcp-source-menu')?.hidden === false) {
    closeAskMcpMenu(true);
    return true;
  }
  const popup = [
    ['ask-search-menu', 'ask-web-search-btn', closeAskSearchMenu],
    ['ask-model-menu', 'ask-model-picker-btn', closeAskModelMenu],
    ['ask-reasoning-menu', 'ask-reasoning-btn', closeAskReasoningMenu],
    ['ask-preset-menu', 'ask-preset-btn', closeAskPresetMenu],
    ['ask-skill-menu', 'ask-skill-btn', closeAskSkillMenu],
  ].find(([id]) => document.getElementById(id)?.hidden === false);
  if (popup) {
    popup[2]();
    document.getElementById(popup[1])?.focus({preventScroll:true});
    return true;
  }
  const name = ASK_WORKSPACE_MENUS.find(item => document.getElementById(`ask-${item}-menu`)?.hidden === false);
  if (!name) return false;
  closeAskWorkspaceMenu(name, true);
  return true;
}

function repositionAskPopupMenus() {
  for (const name of ASK_WORKSPACE_MENUS) {
    positionAskPopupMenu(document.getElementById(`ask-${name}-btn`), document.getElementById(`ask-${name}-menu`), {
      above:name !== 'options', align:name === 'options' ? 'right' : 'left'
    });
  }
  for (const [menuId, buttonId] of [['ask-model-menu', 'ask-model-picker-btn'], ['ask-reasoning-menu', 'ask-reasoning-btn'], ['ask-preset-menu', 'ask-preset-btn'], ['ask-skill-menu', 'ask-skill-btn'], ['ask-search-menu', 'ask-web-search-btn']]) {
    const menu = document.getElementById(menuId);
    if (menu && !menu.hidden) positionAskPopupMenu(document.getElementById(buttonId), menu, { above: ['ask-skill-menu','ask-reasoning-menu','ask-preset-menu','ask-search-menu'].includes(menuId), align: ['ask-skill-menu','ask-search-menu'].includes(menuId) ? 'left' : 'right' });
  }
}
window.addEventListener('resize', repositionAskPopupMenus);
window.visualViewport?.addEventListener('resize', repositionAskPopupMenus);

async function toggleAskSkillMenu(event) {
  event?.stopPropagation();
  const menu = document.getElementById('ask-skill-menu');
  const button = document.getElementById('ask-skill-btn');
  if (!menu || !button) return;
  const opening = menu.hidden;
  menu.hidden = !opening;
  button.setAttribute('aria-expanded', opening ? 'true' : 'false');
  if (opening) {
    ASK_WORKSPACE_MENUS.forEach(name => closeAskWorkspaceMenu(name));
    closeAskPresetMenu();
    closeAskReasoningMenu();
    // 打开期间先保持不可见，待列表渲染并定位完成后再显示，避免菜单在
    // 未定位的 static 位置闪一下再跳到目标位置。
    menu.style.visibility = 'hidden';
    closeAskSearchMenu();
    closeAskModelMenu();
    closeAskMcpMenu();
    try {
      if (!askSkillListLoaded) {
        const listEl = document.getElementById('ask-skill-menu-list');
        if (listEl) listEl.innerHTML = '<div class="ask-skill-menu-empty">正在读取个人 Skill…</div>';
        await loadAskSkillList();
      }
      renderAskSkillMenu();
    } catch (error) {
      const listEl2 = document.getElementById('ask-skill-menu-list');
      if (listEl2) listEl2.innerHTML = `<div class="ask-skill-menu-empty">${escapeHtml(error.message || '读取失败')}，请稍后重试</div>`;
    }
    positionAskSkillMenu(button, menu);
    menu.style.visibility = 'visible';
    const selected = menu.querySelector('.selected') || menu.querySelector('button');
    setTimeout(() => selected?.focus(), 0);
  }
}

function selectAskSkill(id) {
  const previous = askSkillId;
  askSkillId = id || '';
  localStorage.setItem('ask-skill-id', askSkillId);
  // 从 Quark Drive 官方 Skill 切走时，若仍停留在联动状态则恢复综合问答
  if (previous === ASK_SKILL_QUARK_DRIVE_ID && askSkillId !== ASK_SKILL_QUARK_DRIVE_ID && askSourceMode === 'mcp:quark_drive') {
    setSelectedAskMcpSources([]);
    closeAskMcpMenu();
    updateAskSourceModeUI();
  }
  updateAskSkillUI();
  applyAskSkillMcpLinkage(true);
  renderAskSkillMenu();
  closeAskSkillMenu();
  const input = document.getElementById('ask-input');
  if (input) input.focus();
}

// 弹窗只持有本次选择的草稿。搜索和浏览均归属打开它的对话。
let askQuarkPicker = null;

function isCurrentAskQuarkPicker(picker) {
  return !!picker && picker === askQuarkPicker && picker.key === getAskHistoryKey(askContext);
}

// 同一文件夹在不同搜索结果中的前缀会变化。仅用尾串比较，选中和提交均保留完整 FID。
function quarkFidKey(fid = '') {
  return fid.slice(fid.lastIndexOf('|') + 1) || fid;
}

function hasAskQuarkScope(fid) {
  const key = quarkFidKey(fid);
  return askQuarkPicker.items.some(item => quarkFidKey(item.fid) === key);
}

function askQuarkScopeBytes(size) {
  const value = Number(size) || 0;
  if (value <= 0) return '—';
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 * 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`;
  return `${(value / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

function askQuarkScopeTime(ms) {
  const value = Number(ms) || 0;
  if (!value) return '';
  const date = new Date(value);
  const pad = n => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function askQuarkScopeMeta(item) {
  const parts = [item.category_label || (item.is_folder ? '文件夹' : '文件')];
  if (item.is_folder && item.item_count) parts.push(`${item.item_count} 项`);
  if (!item.is_folder) parts.push(askQuarkScopeBytes(item.size));
  return parts.join(' · ');
}

function askQuarkScopeRow(item, context) {
  const {fid, name, is_folder: folder} = item;
  const detail = [askQuarkScopeMeta(item), item.location].filter(Boolean).join(' · ');
  const meta = askQuarkScopeTime(item.updated_at);
  return ApexFilePicker.row({path: fid, name, is_directory: folder}, {
    rowClass: 'ask-quark-scope-row', nameClass: 'ask-quark-scope-row-name',
    data: {fid, name, folder, context}, column: true, detail, meta,
    title: [name, detail, meta].filter(Boolean).join('\n'),
    checked: hasAskQuarkScope(fid), selectable: fid !== '0',
    checkLabel: `选择${folder ? '文件夹' : '文件'} ${name}`, openLabel: `浏览 ${name}`,
  });
}

function attachAskQuarkPicker(host) {
  host.classList.add('apf-picker');
  ApexFilePicker.attach(host, {
    change(fid, checked, event, row) {
      if (checked) addAskQuarkScope(fid, row.dataset.name, row.dataset.folder === 'true');
      else removeAskQuarkScope(fid);
    },
    open(fid, event, row) {
      event.stopPropagation();
      if (!isCurrentAskQuarkPicker(askQuarkPicker)) return;
      if (row.dataset.context === 'search') askQuarkPicker.stack.length = 1;
      askQuarkPicker.stack.push({fid, name: row.dataset.name});
      setAskQuarkScopeTab('browse');
      document.querySelector('#ask-quark-scope-modal-crumb .current')?.focus();
    },
  });
}

function askQuarkItemCounts(items) {
  const folders = items.filter(item => item.is_folder).length;
  const files = items.length - folders;
  return [folders && `${folders} 个文件夹`, files && `${files} 个文件`].filter(Boolean).join('、');
}

function renderAskQuarkScopeSummary() {
  if (askQuarkPicker && !isCurrentAskQuarkPicker(askQuarkPicker)) closeAskQuarkScopeModal();
  const summary = document.getElementById('ask-quark-scope-summary');
  if (!summary) return;
  const items = readAskQuarkItems();
  summary.textContent = items.length ? `本对话 · ${askQuarkItemCounts(items)}` : '未指定材料时按问题检索网盘';
}

async function refreshAskQuarkFolderScopes() {
  renderAskQuarkScopeSummary();
}

function renderAskQuarkScopes() {
  const {items, hadItems} = askQuarkPicker;
  const summary = document.getElementById('ask-quark-scope-modal-summary');
  summary.textContent = items.length ? `已选 ${askQuarkItemCounts(items)}` : '可多选文件和文件夹';
  const apply = document.getElementById('ask-quark-scope-apply');
  apply.disabled = !items.length && !hadItems;
  apply.textContent = !items.length && hadItems ? '移除全部材料' : '用于当前对话';
  document.getElementById('ask-quark-scope-modal-hint').textContent = !items.length && hadItems
    ? '移除后，本对话将停用夸克网盘。' : '仅在当前对话使用所选材料，后续追问沿用。';
  const host = document.getElementById('ask-quark-scope-modal-selected');
  const fileIcon = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.25" stroke-linejoin="round" aria-hidden="true"><path d="M3 1.5h6l4 4v9H3zM9 1.5v4h4M5.5 8.5h5M5.5 11h4"/></svg>';
  host.innerHTML = items.map(item => `<span class="ask-quark-scope-chip">${item.is_folder ? ApexFilePicker.folderIcon : fileIcon}<span class="ask-quark-scope-chip-name" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</span><button type="button" title="移除" aria-label="移除 ${escapeHtml(item.name)}" data-quark-action="remove" data-fid="${escapeHtml(item.fid)}"><i class="apex-close-icon-sm" aria-hidden="true"></i></button></span>`).join('');
  // Keep focused rows and scroll position while updating both tabs.
  const selected = new Set(items.map(item => quarkFidKey(item.fid)));
  document.querySelectorAll('#ask-quark-scope-overlay .apf-check').forEach(box => {
    box.checked = selected.has(quarkFidKey(box.closest('.apf-row').dataset.path));
  });
  updateAskQuarkScopeAddCurrent();
}

function openAskQuarkScopeModal(event) {
  event?.stopPropagation();
  const overlay = document.getElementById('ask-quark-scope-overlay');
  if (!overlay) return;
  const opener = event?.currentTarget?.id === 'ask-quark-files-btn'
    ? document.getElementById('ask-files-btn') : event?.currentTarget || document.activeElement;
  closeAskWorkspaceMenu('files');
  const items = readAskQuarkItems().slice();
  askQuarkPicker = {
    key: getAskHistoryKey(askContext), opener, items, hadItems: !!items.length,
    filter: 'all', searchId: 0, browseId: 0, stack: [{fid: '0', name: '我的网盘'}],
  };
  overlay.hidden = false;
  document.body.classList.add('ask-quark-scope-open');
  for (const host of overlay.querySelectorAll('.ask-quark-scope-results, .ask-quark-scope-contents')) attachAskQuarkPicker(host);
  setAskQuarkScopeTab('search');
  setAskQuarkScopeFilter('all');
  renderAskQuarkScopes();
  const keyword = document.getElementById('ask-quark-scope-modal-keyword');
  keyword.value = '';
  keyword.focus();
}

function closeAskQuarkScopeModal(event) {
  if (event?.target?.closest('.ask-quark-scope-modal')) return;
  const overlay = document.getElementById('ask-quark-scope-overlay');
  if (!overlay || overlay.hidden) return;
  const opener = isCurrentAskQuarkPicker(askQuarkPicker) && askQuarkPicker.opener;
  askQuarkPicker = null;
  overlay.hidden = true;
  document.body.classList.remove('ask-quark-scope-open');
  for (const host of overlay.querySelectorAll('.ask-quark-scope-selected, .ask-quark-scope-results, .ask-quark-scope-contents, .ask-quark-scope-crumb')) host.replaceChildren();
  if (opener && opener.getClientRects().length) opener.focus({preventScroll:true});
}

function openAskQuarkSetup(event) {
  event?.stopPropagation();
  closeAskQuarkScopeModal();
  closeAskWorkspaceMenu('sources');
  openMcpManagerTab('quark_drive');
}

function setAskQuarkScopeTab(tab) {
  if (!askQuarkPicker || !['search', 'browse'].includes(tab)) return;
  askQuarkPicker.tab = tab;
  document.querySelectorAll('#ask-quark-scope-overlay [data-quark-scope-tab]').forEach(btn => {
    const active = btn.dataset.quarkScopeTab === tab;
    btn.classList.toggle('active', active);
    btn.setAttribute('role', 'tab');
    btn.setAttribute('aria-controls', 'ask-quark-scope-pane-' + btn.dataset.quarkScopeTab);
    btn.setAttribute('aria-selected', String(active));
    btn.tabIndex = active ? 0 : -1;
  });
  document.getElementById('ask-quark-scope-pane-search').hidden = tab !== 'search';
  document.getElementById('ask-quark-scope-pane-browse').hidden = tab !== 'browse';
  if (tab === 'browse' && askQuarkPicker.current !== askQuarkPicker.stack.at(-1)) renderAskQuarkScopeBrowse();
}

function setAskQuarkScopeFilter(filter) {
  askQuarkPicker.filter = filter === 'folder' ? 'folder' : 'all';
  document.querySelectorAll('#ask-quark-scope-overlay [data-quark-scope-filter]').forEach(item => {
    const active = item.dataset.quarkScopeFilter === askQuarkPicker.filter;
    item.classList.toggle('active', active);
    item.setAttribute('aria-pressed', String(active));
  });
  renderAskQuarkScopeResults();
}

function askQuarkListing(data, context, emptyText) {
  const items = data.folders || data.items || [];
  const note = data.truncated ? `<div class="ask-quark-scope-browse-note">共 ${Number(data.total_matched)} 项，显示前 ${items.length} 项。可输入更具体的关键词查找。</div>` : '';
  const notice = data.notice ? `<div class="ask-quark-scope-browse-note">${escapeHtml(data.notice)}</div>` : '';
  return notice + note + (items.length
    ? items.map(item => askQuarkScopeRow(item, context)).join('')
    : `<div class="ask-quark-scope-empty">${emptyText}</div>`);
}

function askQuarkPickerError(error) {
  return `<div class="ask-quark-scope-empty" role="alert">${escapeHtml(error.message)}<br><button type="button" class="ask-quark-scope-setup" onclick="openAskQuarkSetup(event)">检查夸克网盘连接</button></div>`;
}

async function searchAskQuarkScopeItems(event) {
  event?.stopPropagation();
  const picker = askQuarkPicker;
  if (!isCurrentAskQuarkPicker(picker)) return;
  const input = document.getElementById('ask-quark-scope-modal-keyword');
  const keyword = input.value.trim();
  if (!keyword) return showToast('请输入要查找的名称关键词', 'warning');
  const requestId = ++picker.searchId;
  const results = document.getElementById('ask-quark-scope-modal-results');
  const category = picker.filter === 'folder' ? 0 : null;
  picker.results = null;
  results.innerHTML = '<div class="ask-quark-scope-empty">正在查找…</div>';
  try {
    const response = await fetch('/api/quark-drive/folders/search', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ keyword, category }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || '查找失败');
    if (!isCurrentAskQuarkPicker(picker) || requestId !== picker.searchId) return;
    picker.results = {...data, category};
    renderAskQuarkScopeResults();
  } catch (error) {
    if (!isCurrentAskQuarkPicker(picker) || requestId !== picker.searchId) return;
    results.innerHTML = askQuarkPickerError(error);
  }
}

function renderAskQuarkScopeResults() {
  const results = document.getElementById('ask-quark-scope-modal-results');
  const {results: data, filter} = askQuarkPicker;
  if (!data || (filter === 'all' && data.category === 0)) {
    results.innerHTML = '<div class="ask-quark-scope-empty">输入名称查找材料，或切换到“浏览文件夹”逐级选择。</div>';
    return;
  }
  const folders = data.folders.filter(item => filter !== 'folder' || item.is_folder);
  results.innerHTML = askQuarkListing({...data, folders}, 'search', '没有找到匹配内容，可调整关键词后再试。');
}

function updateAskQuarkScopeAddCurrent() {
  const button = document.getElementById('ask-quark-scope-add-current');
  const current = askQuarkPicker.stack.at(-1);
  button.hidden = current.fid === '0';
  button.disabled = hasAskQuarkScope(current.fid);
  button.innerHTML = button.disabled ? '已添加当前文件夹' : '<svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M8 3.5v9M3.5 8h9" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg> 添加当前文件夹';
}

function renderAskQuarkScopeBrowse() {
  const crumb = document.getElementById('ask-quark-scope-modal-crumb');
  const picker = askQuarkPicker;
  picker.current = picker.stack.at(-1);
  crumb.innerHTML = picker.stack.map((node, index) =>
    `<button type="button" ${node === picker.current ? 'class="current" aria-current="location"' : ''} data-quark-action="crumb" data-index="${index}" title="${escapeHtml(node.name)}">${escapeHtml(node.name)}</button>`
  ).join('<span class="ask-quark-scope-crumb-sep">/</span>');
  crumb.scrollLeft = crumb.scrollWidth;
  updateAskQuarkScopeAddCurrent();
  document.getElementById('ask-quark-scope-browse-locate').value = '';
  document.querySelector('#ask-quark-scope-overlay .ask-quark-scope-body').scrollTop = 0;
  loadAskQuarkScopeBrowse();
}

async function loadAskQuarkScopeBrowse(keyword = '') {
  const picker = askQuarkPicker;
  if (!isCurrentAskQuarkPicker(picker)) return;
  const contents = document.getElementById('ask-quark-scope-modal-contents');
  const requestId = ++picker.browseId;
  picker.browseKeyword = keyword;
  contents.innerHTML = '<div class="ask-quark-scope-empty">正在读取…</div>';
  const {fid, name} = picker.current;
  const payload = keyword ? {keyword, category: null, parent_fid: fid} : {fid, name};
  try {
    const response = await fetch(`/api/quark-drive/folders/${keyword ? 'search' : 'browse'}`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || '读取文件夹内容失败');
    if (!isCurrentAskQuarkPicker(picker) || requestId !== picker.browseId) return;
    contents.innerHTML = askQuarkListing(data, 'browse', keyword ? '此目录内没有匹配内容。' : '此目录为空。');
  } catch (error) {
    if (!isCurrentAskQuarkPicker(picker) || requestId !== picker.browseId) return;
    contents.innerHTML = askQuarkPickerError(error);
  }
}

function resetAskQuarkBrowseSearch() {
  if (askQuarkPicker?.browseKeyword) loadAskQuarkScopeBrowse();
}

async function locateAskQuarkScopeFolder(event) {
  event?.stopPropagation();
  const keyword = document.getElementById('ask-quark-scope-browse-locate').value.trim();
  if (!keyword) return resetAskQuarkBrowseSearch();
  await loadAskQuarkScopeBrowse(keyword);
}

function addAskQuarkScope(fid, name, is_folder) {
  if (!fid || fid === '0' || hasAskQuarkScope(fid)) return;
  if (askQuarkPicker.items.length >= 100) {
    renderAskQuarkScopes();
    return showToast('一次最多选择 100 项，请减少文件或文件夹。', 'warning');
  }
  askQuarkPicker.items.push({fid, name, is_folder});
  renderAskQuarkScopes();
}

function removeAskQuarkScope(fid) {
  const key = quarkFidKey(fid);
  askQuarkPicker.items = askQuarkPicker.items.filter(item => quarkFidKey(item.fid) !== key);
  renderAskQuarkScopes();
}

function addCurrentAskQuarkScope(event) {
  event?.stopPropagation();
  const current = askQuarkPicker.stack.at(-1);
  addAskQuarkScope(current.fid, current.name, true);
}

async function saveAskQuarkScopes(event) {
  event?.stopPropagation();
  const picker = askQuarkPicker;
  if (!isCurrentAskQuarkPicker(picker)) return closeAskQuarkScopeModal();
  if (!picker.items.length && !picker.hadItems) return;
  if (!applyAskQuarkItems(picker.items.slice())) return;
  closeAskQuarkScopeModal();
  closeAskWorkspaceMenu('sources');
  renderAskQuarkScopeSummary();
  document.getElementById('ask-input')?.focus({preventScroll:true});
}

// Reopening an existing workspace through openAskPanel would start a fresh conversation.
function resumeAskFromSetup() {
  const tab = tabState.tabs.find(tab => tab.type === TAB_TYPES.AI_ASK);
  if (tab) switchTab(tab.id);
  else { askContext = null; openAskPanel(); }
  return currentAskWorkspaceTab()?.type === TAB_TYPES.AI_ASK;
}

function openAskFromMcpSetup(serverId) {
  if (!resumeAskFromSetup()) return false;
  if (askSourceMode === 'public_web_cases' && askContext?.type !== 'combined') {
    showToast('当前是类案检索。退出类案检索后，可在“检索来源”中选择 MCP。', 'info');
    return true;
  }
  if (document.getElementById('ask-sources-menu').hidden) toggleAskWorkspaceMenu('sources');
  selectAskSourcesView('mcp');
  const panel = document.getElementById('ask-mcp-source-menu');
  panel.querySelector('[data-setup-target]')?.removeAttribute('data-setup-target');
  const source = serverId === 'qcc_regulation' ? 'qcc_law' : serverId;
  const item = Array.from(panel.querySelectorAll('[data-mcp-source]')).find(node => node.dataset.mcpSource === source);
  if (item?.getClientRects().length) {
    // Routing may still be loading. Locate the row without changing its checked or disabled state.
    item.setAttribute('data-setup-target', '');
    item.scrollIntoView({block:'nearest', inline:'nearest'});
  } else if (item) {
    showToast('当前对话范围不支持该来源，请在普通 AI 增强对话中选择。', 'info');
  }
  return true;
}

function selectAskSourcesView(view, restoreFocus = true) {
  const menu = document.getElementById('ask-sources-menu');
  const mcp = document.getElementById('ask-mcp-source-menu');
  if (!menu || !mcp) return;

  const showMcp = view === 'mcp';
  const active = document.getElementById(showMcp ? 'ask-mcp-source-btn' : 'ask-sources-overview-btn');
  if (mcp.hidden === showMcp) {
    closeAskSearchMenu();
    mcp.hidden = !showMcp;
    if (!showMcp) mcp.querySelector('[data-setup-target]')?.removeAttribute('data-setup-target');
    document.getElementById('ask-sources-overview').hidden = showMcp;
    menu.querySelectorAll('[role="tab"]').forEach(tab => {
      tab.setAttribute('aria-selected', String(tab === active));
      tab.tabIndex = tab === active ? 0 : -1;
    });
    menu.querySelector('.ask-sources-content').scrollTop = 0;
    positionAskSourcesMenu();
    if (showMcp) {
      updateAskSourceModeUI();
      void refreshAskMcpRoutingSources();
      void loadCaseSearchSourceDefault();
      void refreshAskQuarkFolderScopes();
    }
  }
  if (restoreFocus) active?.focus({preventScroll:true});
}

function handleAskSourcesTabsKeydown(event) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
  event.preventDefault();
  event.stopPropagation();
  const selectMcp = event.key === 'End' ||
    (event.key !== 'Home' && event.target.id !== 'ask-mcp-source-btn');
  selectAskSourcesView(selectMcp ? 'mcp' : 'overview');
}

const CASE_SEARCH_SOURCE_DEFAULTS = {mcp: 'mcp', public_web: 'public_web', both: 'both'};

async function loadCaseSearchSourceDefault() {
  try {
    const response = await fetch('/api/preferences/case-search-source');
    const data = await response.json();
    if (!response.ok) return;
    applyCaseSearchSourceDefault(data.value || 'mcp');
  } catch (_) { /* 读取失败时保持上次显示 */ }
}

function applyCaseSearchSourceDefault(value) {
  const picked = CASE_SEARCH_SOURCE_DEFAULTS[value] || 'mcp';
  document.querySelectorAll('#ask-mcp-source-menu [data-case-default]').forEach(item => {
    const selected = item.dataset.caseDefault === picked;
    item.classList.toggle('selected', selected);
    item.setAttribute('aria-checked', selected ? 'true' : 'false');
  });
}

async function setCaseSearchSourceDefault(value) {
  if (!CASE_SEARCH_SOURCE_DEFAULTS[value]) return;
  try {
    const response = await fetch('/api/preferences/case-search-source', {
      method: 'PUT',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({value}),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || '保存失败');
    applyCaseSearchSourceDefault(data.value || value);
    const labels = {mcp: '法随 MCP', public_web: '公开裁判文书', both: '法随 MCP + 公开裁判文书'};
    showToast(`案例检索默认来源已设为：${labels[value]}`, 'success');
  } catch (error) {
    showToast(error.message || '保存默认来源失败', 'error');
  }
}

function setAskSourceMode(mode) {
  if (askContext?.type === 'case_database') return;
  if (askIsLoading) {
    showToast('当前回答仍在生成，请完成后再切换检索来源', 'warning');
    return;
  }
  // 「自动选择 MCP」(hybrid) 只能由用户显式开启，默认仍是仅本地知识库。
  const allowed = ['local_only', 'public_web_cases', 'direct_ai', 'direct_ai_web', 'hybrid',
    'aluris_only', 'national_law_only', 'mcp_both'];
  if (!allowed.includes(mode) && !String(mode || '').startsWith('mcp:')) mode = 'local_only';
  askSourceMode = mode;
  if (!askContext && mode === 'local_only') syncAskQuarkMode();
  if (askSourceMode.startsWith('direct_ai')) {
    askLocalSourceMemory = null;
    askContext = {type: 'direct_ai', webSearch: askSourceMode === 'direct_ai_web'};
    syncAskContextToActiveTab();
    _updateAskContextBar();
    renderAskHistory();
    renderAskHistoryIndex();
  } else if (askSourceMode.startsWith('mcp:') || askSourceMode === 'public_web_cases' || askSourceMode === 'hybrid') {
    stashAskLocalScope();
    askContext = null;
    syncAskQuarkMode();
    syncAskContextToActiveTab();
    _updateAskContextBar();
    renderAskHistory();
    renderAskHistoryIndex();
  }
  closeAskMcpMenu();
  renderAskSelectedFiles();
  updateAskSourceModeUI();
  const input = document.getElementById('ask-input');
  if (input) input.focus();
}

function toggleAskMcpSource(source) {
  if (askIsLoading) {
    showToast('当前回答仍在生成，请完成后再切换检索来源', 'warning');
    return;
  }
  if (!Object.hasOwn(ASK_MCP_SOURCE_LABELS, source)) return;
  const selected = getSelectedAskMcpSources();
  const next = selected.includes(source)
    ? selected.filter(item => item !== source)
    : [...selected, source];
  setSelectedAskMcpSources(next);
}

function toggleAllAskMcpSources(event) {
  event?.stopPropagation();
  if (askIsLoading) {
    showToast('当前回答仍在生成，请完成后再切换检索来源', 'warning');
    return;
  }
  const allSources = getSelectableAskMcpSources();
  const selectedSources = getSelectedAskMcpSources();
  const allSelected = allSources.every(source => selectedSources.includes(source));
  setSelectedAskMcpSources(allSelected ? [] : allSources);
}

document.addEventListener('click', event => {
  const quarkAction = event.target.closest('#ask-quark-scope-overlay [data-quark-action]');
  if (quarkAction) {
    event.stopPropagation();
    const action = quarkAction.dataset.quarkAction;
    const fid = quarkAction.dataset.fid || '';
    if (action === 'remove') removeAskQuarkScope(fid);
    else if (action === 'crumb') {
      askQuarkPicker.stack.length = Number(quarkAction.dataset.index) + 1;
      renderAskQuarkScopeBrowse();
      document.querySelector('#ask-quark-scope-modal-crumb .current')?.focus();
    }
    return;
  }
  const sourceItem = event.target.closest('#ask-mcp-source-menu [data-mcp-source]');
  if (sourceItem) {
    event.stopPropagation();
    toggleAskMcpSource(sourceItem.dataset.mcpSource);
    return;
  }
  const modelItem = event.target.closest('#ask-model-menu [data-model-value]');
  if (modelItem) {
    event.stopPropagation();
    selectAskModel(modelItem.dataset.modelValue);
    return;
  }
  const skillItem = event.target.closest('#ask-skill-menu [data-skill-id]');
  if (skillItem) {
    event.stopPropagation();
    selectAskSkill(skillItem.dataset.skillId);
    return;
  }
  for (const name of ASK_WORKSPACE_MENUS) {
    if (event.target.closest(`#ask-${name}-btn, #ask-${name}-menu`)) continue;
    if (name === 'sources' && event.target.closest('#ask-search-menu, #ask-quark-scope-overlay')) continue;
    closeAskWorkspaceMenu(name);
  }
  if (!event.target.closest('#ask-model-picker, #ask-model-menu')) closeAskModelMenu();
  if (!event.target.closest('#ask-reasoning-picker, #ask-reasoning-menu')) closeAskReasoningMenu();
  if (!event.target.closest('#ask-preset-picker, #ask-preset-menu')) closeAskPresetMenu();
  if (!event.target.closest('#ask-skill-picker') && !event.target.closest('#ask-skill-menu')) closeAskSkillMenu();
  if (!event.target.closest('#ask-web-search-btn, #ask-search-menu')) closeAskSearchMenu();
});

document.addEventListener('keydown', event => {
  if (event.isComposing) return;
  if (event.target?.matches('[data-quark-scope-tab]') && ['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) {
    event.preventDefault();
    const tab = event.key === 'Home' ? 'search' : event.key === 'End' ? 'browse' : askQuarkPicker.tab === 'search' ? 'browse' : 'search';
    setAskQuarkScopeTab(tab);
    document.querySelector(`[data-quark-scope-tab="${tab}"]`)?.focus();
    return;
  }
  if (event.key === 'Enter' && event.target?.id === 'ask-quark-scope-modal-keyword') {
    event.preventDefault();
    searchAskQuarkScopeItems(event);
    return;
  }
  if (event.key === 'Enter' && event.target?.id === 'ask-quark-scope-browse-locate') {
    event.preventDefault();
    locateAskQuarkScopeFolder(event);
    return;
  }
  if (event.key === 'Escape' && !event.defaultPrevented && closeAskWorkspacePopupOnEscape()) event.preventDefault();
});

document.addEventListener('keydown', event => {
  if (event.key !== 'Tab') return;
  const scope = document.querySelector('#ask-quark-scope-overlay:not([hidden])');
  const panel = scope || document.getElementById('ask-panel');
  if (!scope && (!panel?.classList.contains('open') || panel.classList.contains('ask-tabbed'))) return;
  const focusable = Array.from(panel.querySelectorAll(
    'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'
  )).filter(element => !element.hidden && (!scope || element.tabIndex >= 0) && element.getClientRects().length);
  if (!focusable.length) {
    event.preventDefault();
    panel.focus();
    return;
  }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
});
