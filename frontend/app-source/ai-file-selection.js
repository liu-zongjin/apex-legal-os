
function chooseAskLocalFiles() {
  if (askContext?.caseHub) return showToast('请从「案件文件」选择本案材料', 'warning');
  const input = document.getElementById('ask-local-file-input');
  if (input) { input.value = ''; input.click(); }
}

async function handleAskLocalFiles(fileList) {
  const files = Array.from(fileList || []);
  if (!files.length || askPendingLocalFiles.length) return;
  if (askContext?.caseHub) return showToast('请从「案件文件」选择本案材料', 'warning');
  const historyKey = getAskHistoryKey(askContext);
  const model = document.getElementById('ask-model-select')?.value || DEFAULT_AI_ASK_MODEL;
  const stillInConversation = () => getAskHistoryKey(askContext) === historyKey && !askContext?.caseHub;
  askPendingLocalFiles = files.map((file, index) => ({id: String(index), name: file.name, size: file.size, pending: true}));
  renderAskSelectedFiles();
  try {
    const buildForm = allowOcr => {
      const form = new FormData();
      files.forEach(file => form.append('files', file, file.name));
      form.append('allow_cloud_ocr', allowOcr ? 'true' : 'false');
      form.append('model', model);
      return form;
    };
    let response = await fetch('/api/ai-ask/local-files/prepare', {method: 'POST', body: buildForm(false)});
    if (response.status === 409) {
      if (!stillInConversation()) throw new Error('对话已切换，请回到原对话重新选择本地文件');
      const detail = await response.json().catch(() => ({}));
      const names = detail.detail?.files || [];
      if (!await confirmArticleTrashAction('需要云端 OCR', `以下文件需要发送到现有 OCR 服务识别：\n${names.join('\n')}\n\n是否同意并继续？`, '同意并继续')) throw new Error('已取消 OCR 识别');
      if (!stillInConversation()) throw new Error('对话已切换，请回到原对话重新选择本地文件');
      response = await fetch('/api/ai-ask/local-files/prepare', {method: 'POST', body: buildForm(true)});
    }
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(typeof data.detail === 'string' ? data.detail : '本地文件准备失败');
    }
    const data = await response.json();
    if (!stillInConversation()) throw new Error('对话已切换，请回到原对话重新选择本地文件');
    const incomingFiles = {type: 'local_attachments', sessionId: data.session_id, files: data.files || []};
    if (!applyAskFilesContext(incomingFiles)) askContext = incomingFiles;
    askPendingLocalFiles = [];
    const tab = tabState.tabs.find(item => item.type === TAB_TYPES.AI_ASK);
    if (tab) tab.data = {...(tab.data || {}), context: JSON.parse(JSON.stringify(askContext)), freshStart: true};
    syncAskSourceModeFromSources();
    startFreshAskConversation();
    _updateAskContextBar(); updateAskSourceModeUI(); renderAskSelectedFiles(); renderAskHistory();
    showToast(`已选择 ${Number(askCurrentFilesContext()?.files?.length || 0)} 个本地文件`, 'success');
  } catch (error) {
    askPendingLocalFiles = [];
    renderAskSelectedFiles();
    if (error.message !== '已取消 OCR 识别') showToast(error.message || '本地文件准备失败', 'error');
  }
}

function renderAskSelectedFiles() {
  const container = document.getElementById('ask-selected-files');
  if (!container) return;
  const fileContext = askCurrentFilesContext();
  const files = askPendingLocalFiles.length ? askPendingLocalFiles : (fileContext?.files || []);
  container.hidden = !files.length && !fileContext?.wholeCase;
  if (fileContext?.wholeCase) { container.innerHTML = '<span class="ask-selected-file"><span>整个绑定的案件文件夹（不含 Stella 办案成果）</span><button type="button" class="ask-selected-file-remove" aria-label="取消整个案件文件夹" onclick="removeAskSelectedFile(0)">×</button></span>'; document.getElementById('ask-panel')?.classList.add('has-selected-files'); return; }
  container.innerHTML = files.map((file, index) => `<span class="ask-selected-file" title="点击右侧 × 可单独取消这个文件：${escapeHtml(file.path || file.name || '')}">
    <span>${file.pending ? '正在读取… ' : ''}${escapeHtml(file.name || '文件')}</span>
    ${file.pending ? '' : `<button type="button" class="ask-selected-file-remove" title="取消这个文件" aria-label="取消 ${escapeHtml(file.name || '文件')}" onclick="removeAskSelectedFile(${index})"><svg width="11" height="11" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg></button>`}
  </span>`).join('');
  document.getElementById('ask-panel')?.classList.toggle('has-selected-files', files.length > 0);
}

function removeAskSelectedFile(index) {
  const fileContext = askCurrentFilesContext();
  if (!fileContext) return;
  if (fileContext.wholeCase) { fileContext.wholeCase = false; fileContext.files = []; fileContext.paths = []; }
  const files = [...(fileContext.files || [])];
  files.splice(index, 1);
  fileContext.files = files;
  if (fileContext.type === 'case_files') fileContext.paths = files.map(file => file.path);
  if (askContext?.caseHub) {
    askContext = {...askContext, files: files.length ? fileContext : {...fileContext, allowCloudOcr: false, ocrConsentUntil: 0}};
  } else if (askContext?.type === 'combined') {
    // 组合里移除文件只是退出“文件”这个来源，知识库/法答网继续保留。
    askContext = files.length
      ? {...askContext, files: fileContext}
      : {...askContext, files: null, kinds: (askContext.kinds || []).filter(kind => kind !== 'files')};
    const remaining = askEffectiveSources();
    if (remaining.kinds.size < 2) askContext = askSourcesToContext(remaining);
  } else if (!files.length) {
    askContext = null;
  }
  const tab = tabState.tabs.find(item => item.type === TAB_TYPES.AI_ASK);
  if (tab) tab.data = {...(tab.data || {}), context: askContext ? JSON.parse(JSON.stringify(askContext)) : null};
  syncAskSourceModeFromSources();
  _updateAskContextBar(); updateAskSourceModeUI(); renderAskSelectedFiles(); renderAskHistory();
}

let askCaseFilePickerState = {cases: [], caseItem: null, items: [], selected: new Map(), searchResults: [], treeChildren: new Map(), treeExpanded: new Set(), treeLoading: new Set(), folderTags: new Map()};
let askCaseFilePickerOpener = null;

function ensureAskCaseFilePicker() {
  let overlay = document.getElementById('ask-case-file-picker');
  if (overlay) return overlay;
  overlay = document.createElement('div');
  overlay.id = 'ask-case-file-picker';
  overlay.className = 'case-timeline-modal-overlay ask-case-file-picker-overlay';
  overlay.onclick = event => { if (event.target === overlay) closeAskCaseFilePicker(); };
  overlay.innerHTML = `<section class="case-timeline-modal ask-case-file-picker" role="dialog" aria-modal="true" aria-labelledby="ask-case-file-picker-title">
    <header class="ask-case-file-picker-header">
      <div>
        <div class="ask-case-file-picker-heading"><h2 id="ask-case-file-picker-title">选择案件</h2><span id="ask-case-file-picker-step">第 1 步，共 2 步</span></div>
        <p id="ask-case-file-picker-intro">仅显示已绑定本地文件夹的在办案件</p>
      </div>
      <button type="button" class="case-timeline-icon-btn ask-case-file-picker-close" onclick="closeAskCaseFilePicker()" aria-label="关闭案件文件选择器"><svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg></button>
    </header>
    <div class="ask-case-file-picker-toolbar">
      <div class="ask-case-file-current" id="ask-case-file-current" hidden>
        <div class="ask-case-file-current-name"><strong id="ask-case-file-case-name"></strong><span id="ask-case-file-case-tags"></span></div>
        <button class="ask-case-file-back" type="button" onclick="askCaseFilePickerBack()"><svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="m9.5 4-4 4 4 4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>更换案件</button>
      </div>
      <label class="article-case-link-searchbox"><svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M10.5 10.5L14 14" stroke="currentColor" stroke-width="1.4"/></svg><input id="ask-case-file-search" type="search" aria-label="搜索案件名称" placeholder="搜索案件名称" oninput="filterAskCaseFilePicker(this.value)"></label>
    </div>
    <label id="ask-case-file-whole-row" hidden>
      <input type="checkbox" id="ask-case-file-whole" aria-labelledby="ask-case-file-whole-label" aria-describedby="ask-case-file-whole-description" onchange="toggleAskCaseWholeFolder(this.checked)">
      <span><strong id="ask-case-file-whole-label">使用整个案件文件夹</strong><small id="ask-case-file-whole-description">包含子文件夹，排除 Stella 办案成果</small></span>
    </label>
    <div class="ask-case-file-picker-path" id="ask-case-file-picker-path" role="status" hidden>文件列表</div>
    <div class="ask-case-file-picker-list" id="ask-case-file-picker-list"></div>
    <footer class="case-timeline-modal-footer" id="ask-case-file-picker-footer" hidden><span id="ask-case-file-picker-count" role="status">未选择文件</span><button type="button" class="case-timeline-btn" onclick="closeAskCaseFilePicker()">取消</button><button type="button" class="case-timeline-btn primary" id="ask-case-file-picker-confirm" onclick="confirmAskCaseFiles()" disabled>使用所选文件</button></footer>
  </section>`;
  overlay.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      closeAskCaseFilePicker();
      return;
    }
    if (event.key !== 'Tab') return;
    const controls = [...overlay.querySelectorAll('button:not(:disabled), input:not(:disabled)')].filter(element => element.getClientRects().length);
    const edge = event.shiftKey ? controls[0] : controls.at(-1);
    if (document.activeElement !== edge) return;
    event.preventDefault();
    (event.shiftKey ? controls.at(-1) : controls[0])?.focus();
  });
  document.body.appendChild(overlay);
  return overlay;
}

function updateAskCaseFilePickerStage(caseItem = null) {
  const inFiles = !!caseItem;
  const caseLocked = askCaseFilePickerState.caseLocked;
  const caseName = caseItem?.title || caseItem?.case_name || '当前案件';
  document.getElementById('ask-case-file-picker-title').textContent = inFiles ? '选择案件文件' : '选择案件';
  document.getElementById('ask-case-file-picker-step').hidden = caseLocked;
  document.getElementById('ask-case-file-picker-step').textContent = `第 ${inFiles ? 2 : 1} 步，共 2 步`;
  document.getElementById('ask-case-file-picker-intro').hidden = inFiles;
  document.getElementById('ask-case-file-current').hidden = !inFiles;
  document.querySelector('#ask-case-file-current .ask-case-file-back').hidden = caseLocked;
  const name = document.getElementById('ask-case-file-case-name');
  name.textContent = inFiles ? caseName : '';
  name.title = name.textContent;
  document.getElementById('ask-case-file-case-tags').replaceChildren();
  document.getElementById('ask-case-file-whole-row').hidden = !inFiles;
  const path = document.getElementById('ask-case-file-picker-path');
  path.hidden = !inFiles;
  path.textContent = '文件列表';
  document.getElementById('ask-case-file-picker-footer').hidden = !inFiles;
  const input = document.getElementById('ask-case-file-search');
  input.value = '';
  input.placeholder = inFiles ? '搜索当前案件文件' : '搜索案件名称';
  input.setAttribute('aria-label', input.placeholder);
  if (inFiles) {
    for (const attribute of ['role', 'aria-autocomplete', 'aria-expanded', 'aria-controls']) input.removeAttribute(attribute);
  }
}

async function openAskCaseFilePicker() {
  const overlay = ensureAskCaseFilePicker();
  askCaseFilePickerOpener = document.activeElement;
  // 重新打开时保留已选文件，用户可以只勾掉其中几个，而不必全部重选。
  const current = askCurrentFilesContext();
  const reuseCase = current?.type === 'case_files' ? Number(current.caseId) || 0 : 0;
  const caseLocked = Boolean(askContext?.caseHub && reuseCase);
  const preselected = new Map((reuseCase ? (current.files || []) : [])
    .filter(file => file.path)
    .map(file => [file.path, {path: file.path, name: file.name || file.path, ai_supported: true}]));
  askCaseFilePickerState = {cases: [], caseItem: null, caseLocked, items: [], selected: preselected, wholeCase:!!(reuseCase && current?.wholeCase), searchResults: [], treeChildren: new Map(), treeExpanded: new Set(), treeLoading: new Set(), folderTags: new Map()};
  overlay.classList.add('open');
  if (reuseCase) {
    askCaseFilePickerState.cases = [{id: reuseCase, title: current.caseTitle || '当前案件', folder_bound: true}];
    return selectAskCaseForFiles(reuseCase, {keepSelection: true});
  }
  return renderAskCaseChoices();
}

function closeAskCaseFilePicker() {
  clearTimeout(askCaseFileSearchTimer);
  askCaseFilePickerState.preparation = null;
  askCaseFilePickerState.caseItem = null;
  document.getElementById('ask-case-file-picker')?.classList.remove('open');
  ApexCasePicker.get(document.getElementById('ask-case-file-search'))?.close();
  askCaseFilePickerOpener?.focus({preventScroll:true});
  askCaseFilePickerOpener = null;
}

async function renderAskCaseChoices() {
  const input = document.getElementById('ask-case-file-search');
  const list = document.getElementById('ask-case-file-picker-list');
  if (!input || !list) return;
  updateAskCaseFilePickerStage();
  const picker = ApexCasePicker.attach({ input, menu: list, inline: true,
    items: async query => {
      const rows = ApexCasePicker.flatten(await ApexCasePicker.load(query)).filter(item => item.folder_bound);
      return rows;
    }, onSelect: item => {
      askCaseFilePickerState.cases = [item];
      selectAskCaseForFiles(Number(item.id));
    } });
  const opened = picker.open(true);
  input.focus({preventScroll:true});
  await opened;
}

async function selectAskCaseForFiles(caseId, options) {
  const picker = ApexCasePicker.get(document.getElementById('ask-case-file-search'));
  picker?.destroy();
  const host = document.getElementById('ask-case-file-picker-list');
  host.classList.remove('apex-case-picker-menu', 'apex-case-picker-inline', 'is-open'); host.hidden = false;
  const item = askCaseFilePickerState.cases.find(entry => Number(entry.id) === Number(caseId));
  if (!item) return;
  const state = askCaseFilePickerState;
  state.caseItem = item;
  if (!options?.keepSelection) { state.selected.clear(); state.wholeCase = false; }
  updateAskCaseFilePickerStage(item);
  document.getElementById('ask-case-file-whole').checked = !!state.wholeCase;
  state.searchResults = [];
  state.treeChildren = new Map();
  state.treeExpanded = new Set();
  state.treeLoading = new Set();
  state.folderTags = new Map();
  const input = document.getElementById('ask-case-file-search');
  host.scrollTop = 0;
  host.innerHTML = '<div class="article-case-link-empty" role="status">正在读取案件文件…</div>';
  input.focus({preventScroll:true});
  updateAskCaseFilePickerCount();
  await loadAskTreeChildren('');
  if (state === askCaseFilePickerState && state.caseItem === item && state.treeChildren.has('') && !input.value.trim()) renderAskCaseFileTree();
}

/** 读取某个文件夹的子项并写入树缓存；path 为空表示案件根目录。 */
async function loadAskTreeChildren(path) {
  const state = askCaseFilePickerState;
  const caseItem = state.caseItem;
  if (!caseItem) return [];
  try {
    const response = await fetch(`/api/case-manager/cases/${caseItem.id}/local-files/list?path=${encodeURIComponent(path)}`);
    if (!response.ok) { const data = await response.json().catch(() => ({})); throw new Error(data.detail || '文件读取失败'); }
    const data = await response.json();
    if (state !== askCaseFilePickerState || state.caseItem !== caseItem) return [];
    const items = data.items || [];
    state.treeChildren.set(path, items);
    state.folderTags.set(path, data.folder_finder_tags || []);
    // A previously attached file may have moved or become unsupported since this picker was last opened.
    const supported = new Set(items.filter(item => item.ai_supported).map(item => item.path));
    for (const selectedPath of state.selected.keys()) {
      const folder = selectedPath.slice(0, Math.max(0, selectedPath.lastIndexOf('/')));
      if (folder === path && !supported.has(selectedPath)) state.selected.delete(selectedPath);
    }
    if (!path) state.items = items;
    return items;
  } catch (error) {
    if (state !== askCaseFilePickerState || state.caseItem !== caseItem) return [];
    if (!path) document.getElementById('ask-case-file-picker-list').innerHTML = `<div class="article-case-link-empty error">${escapeHtml(error.message || '文件读取失败')}</div>`;
    else showToast(error.message || '文件夹读取失败', 'error');
    return [];
  }
}

/** 树形渲染：展开的文件夹递归展示子项，逐级缩进区分层级。 */
function renderAskCaseFileTree() {
  const state = askCaseFilePickerState;
  const list = document.getElementById('ask-case-file-picker-list');
  if (!list || !state.caseItem) return;
  document.getElementById('ask-case-file-picker-path').textContent = '文件列表';
  document.getElementById('ask-case-file-case-tags').innerHTML = renderFinderTagDots(state.folderTags.get(''));
  const rows = [];
  const walk = (items, depth) => (items || []).forEach(item => {
    rows.push(askTreeRow(item, depth));
    if (item.is_directory && state.treeExpanded.has(item.path)) walk(state.treeChildren.get(item.path), depth + 1);
  });
  walk(state.items, 0);
  list.innerHTML = rows.join('') || '<div class="article-case-link-empty" role="status">此文件夹中没有项目</div>';
  updateAskCaseFilePickerCount();
}

function askTreeRow(item, depth) {
  const state = askCaseFilePickerState;
  const levelClass = `depth-${Math.min(depth, 6)}`;
  const indent = Math.min(depth, 8);
  if (item.is_directory) {
    const expanded = state.treeExpanded.has(item.path);
    const loading = state.treeLoading.has(item.path);
    const children = state.treeChildren.get(item.path);
    const count = children ? `<small>${children.length} 项</small>` : '<small></small>';
    const finderTags = renderFinderTagDots(item.finder_tags);
    return `<button type="button" class="ask-file-picker-row folder ${levelClass} ${expanded ? 'expanded' : ''}" data-path="${escapeHtml(item.path)}" style="--depth:${indent}" title="${escapeHtml(item.name)}" aria-expanded="${expanded ? 'true' : 'false'}" onclick="toggleAskTreeFolder(this.dataset.path, event)">
      <span class="ask-tree-chevron${loading ? ' loading' : ''}"></span><span class="ask-tree-icon">${renderFinderFolderIcon(item.finder_tags)}</span><span class="ask-tree-name">${escapeHtml(item.name)}</span><span class="ask-tree-tail">${finderTags}${count}</span>
    </button>`;
  }
  const supported = !!item.ai_supported, checked = state.selected.has(item.path);
  const finderTags = renderFinderTagDots(item.finder_tags);
  return `<label class="ask-file-picker-row file ${levelClass} ${checked ? 'selected' : ''} ${supported ? '' : 'disabled'}" data-path="${escapeHtml(item.path)}" style="--depth:${indent}" title="${escapeHtml(item.path)}">
    <input type="checkbox" ${checked ? 'checked' : ''} ${supported ? '' : 'disabled'} onchange="toggleAskCaseFile(this.closest('label').dataset.path, this.checked)"><span class="ask-tree-icon"><svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M9 1.8H4.5A1.5 1.5 0 0 0 3 3.3v9.4a1.5 1.5 0 0 0 1.5 1.5h7A1.5 1.5 0 0 0 13 12.7V5.8z" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/><path d="M9 1.8v4h4" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/></svg></span><span class="ask-tree-name">${escapeHtml(item.name)}</span><span class="ask-tree-tail">${finderTags}<small>${supported ? escapeHtml(item.kind || item.extension || '文件') : '暂不支持问答'}</small></span>
  </label>`;
}

async function toggleAskTreeFolder(path, event) {
  if (event) event.stopPropagation();
  const state = askCaseFilePickerState;
  const caseItem = state.caseItem;
  const restoreFocus = event?.currentTarget === document.activeElement;
  const refresh = () => {
    renderAskCaseFileTree();
    if (restoreFocus) document.querySelector(`#ask-case-file-picker-list button[data-path="${CSS.escape(path)}"]`)?.focus({preventScroll:true});
  };
  if (state.treeExpanded.has(path)) {
    state.treeExpanded.delete(path);
    return refresh();
  }
  state.treeExpanded.add(path);
  if (!state.treeChildren.has(path)) {
    state.treeLoading.add(path);
    refresh();
    await loadAskTreeChildren(path);
    if (state !== askCaseFilePickerState || state.caseItem !== caseItem) return;
    state.treeLoading.delete(path);
    if (document.getElementById('ask-case-file-search').value.trim()) return;
  }
  refresh();
}

/** 搜索结果：按所在路径深度缩进展示，文件夹可定位回树。 */
function renderAskCaseSearchResults(items) {
  const state = askCaseFilePickerState;
  const list = document.getElementById('ask-case-file-picker-list');
  if (!list) return;
  document.getElementById('ask-case-file-picker-path').textContent = `搜索结果 · ${items.length} 项`;
  const rows = items.map(item => {
    const depth = Math.min(item.path.split('/').length - 1, 6);
    if (item.is_directory) {
      const finderTags = renderFinderTagDots(item.finder_tags);
      return `<button type="button" class="ask-file-picker-row folder depth-${depth}" data-path="${escapeHtml(item.path)}" style="--depth:${Math.min(depth, 8)}" title="定位到 ${escapeHtml(item.path)}" onclick="locateAskTreeFolder(this.dataset.path)">
        <span class="ask-tree-chevron"></span><span class="ask-tree-icon">${renderFinderFolderIcon(item.finder_tags)}</span><span class="ask-tree-name">${escapeHtml(item.name)}</span><span class="ask-tree-tail">${finderTags}<small>定位到文件夹</small></span>
      </button>`;
    }
    const supported = !!item.ai_supported, checked = state.selected.has(item.path);
    const finderTags = renderFinderTagDots(item.finder_tags);
    return `<label class="ask-file-picker-row file depth-${depth} ${checked ? 'selected' : ''} ${supported ? '' : 'disabled'}" data-path="${escapeHtml(item.path)}" style="--depth:${Math.min(depth, 8)}" title="${escapeHtml(item.path)}">
      <input type="checkbox" ${checked ? 'checked' : ''} ${supported ? '' : 'disabled'} onchange="toggleAskCaseFile(this.closest('label').dataset.path, this.checked)"><span class="ask-tree-icon"><svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M9 1.8H4.5A1.5 1.5 0 0 0 3 3.3v9.4a1.5 1.5 0 0 0 1.5 1.5h7A1.5 1.5 0 0 0 13 12.7V5.8z" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/><path d="M9 1.8v4h4" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/></svg></span><span class="ask-tree-name">${escapeHtml(item.name)}</span><span class="ask-tree-tail">${finderTags}<small>${supported ? escapeHtml(item.path) : '暂不支持问答'}</small></span>
    </label>`;
  }).join('');
  list.innerHTML = rows || '<div class="article-case-link-empty" role="status">没有找到匹配项</div>';
  updateAskCaseFilePickerCount();
}

/** 从搜索结果定位文件夹：清空搜索，逐级展开祖先目录并滚动到目标。 */
async function locateAskTreeFolder(target) {
  const state = askCaseFilePickerState;
  const caseItem = state.caseItem;
  const input = document.getElementById('ask-case-file-search');
  input.value = '';
  state.searchResults = [];
  if (!state.treeChildren.has('')) await loadAskTreeChildren('');
  const segments = target.split('/').filter(Boolean);
  let current = '';
  for (const segment of segments) {
    if (state !== askCaseFilePickerState || state.caseItem !== caseItem || input.value.trim()) return;
    current = current ? `${current}/${segment}` : segment;
    state.treeExpanded.add(current);
    if (!state.treeChildren.has(current)) await loadAskTreeChildren(current);
  }
  if (state !== askCaseFilePickerState || state.caseItem !== caseItem || input.value.trim()) return;
  renderAskCaseFileTree();
  requestAnimationFrame(() => {
    const rows = document.querySelectorAll('#ask-case-file-picker-list .ask-file-picker-row');
    for (const row of rows) {
      if (row.getAttribute('data-path') === target) {
        row.classList.add('located');
        row.scrollIntoView({ block: 'center', behavior: 'smooth' });
        break;
      }
    }
  });
}

function findAskTreeItem(path) {
  const state = askCaseFilePickerState;
  const direct = [...state.items, ...state.searchResults].find(item => item.path === path);
  if (direct) return direct;
  for (const children of state.treeChildren.values()) {
    const found = children.find(item => item.path === path);
    if (found) return found;
  }
  return null;
}

function toggleAskCaseFile(path, checked) {
  const item = findAskTreeItem(path);
  if (checked && askCaseFilePickerState.wholeCase) { askCaseFilePickerState.wholeCase=false; document.getElementById('ask-case-file-whole').checked=false; }
  if (checked && item) askCaseFilePickerState.selected.set(path, item); else askCaseFilePickerState.selected.delete(path);
  document.querySelector(`#ask-case-file-picker-list label[data-path="${CSS.escape(path)}"]`)?.classList.toggle('selected', checked);
  updateAskCaseFilePickerCount();
}

function toggleAskCaseWholeFolder(checked) {
  askCaseFilePickerState.wholeCase = checked;
  if (checked) {
    askCaseFilePickerState.selected.clear();
    document.querySelectorAll('#ask-case-file-picker-list label.selected').forEach(row => {
      row.classList.remove('selected');
      row.querySelector('input').checked = false;
    });
  }
  updateAskCaseFilePickerCount();
}

let askCaseFileSearchTimer = null;
function filterAskCaseFilePicker(query) {
  const state = askCaseFilePickerState;
  const caseItem = state.caseItem;
  if (!caseItem) return;
  clearTimeout(askCaseFileSearchTimer);
  askCaseFileSearchTimer = setTimeout(async () => {
    const needle = query.trim();
    if (!needle) { state.searchResults = []; return renderAskCaseFileTree(); }
    const isCurrent = () => state === askCaseFilePickerState && state.caseItem === caseItem && document.getElementById('ask-case-file-search').value.trim() === needle;
    try {
      const response = await fetch(`/api/case-manager/cases/${caseItem.id}/local-files/search?q=${encodeURIComponent(needle)}&fuzzy=true`);
      if (!response.ok) throw new Error('文件搜索失败，请重试');
      const data = await response.json();
      if (!isCurrent()) return;
      state.searchResults = data.items || [];
      renderAskCaseSearchResults(state.searchResults);
    } catch (error) {
      if (isCurrent()) showToast(error.message || '文件搜索失败', 'error');
    }
  }, 220);
}

function askCaseFilePickerBack() {
  const state = askCaseFilePickerState;
  if (state.caseLocked) return;
  clearTimeout(askCaseFileSearchTimer);
  state.preparation = null;
  state.caseItem = null; state.selected.clear(); state.wholeCase = false; state.searchResults = [];
  state.treeChildren = new Map(); state.treeExpanded = new Set(); state.treeLoading = new Set();
  renderAskCaseChoices(); updateAskCaseFilePickerCount();
}

function updateAskCaseFilePickerCount() {
  const {selected, wholeCase: whole, preparation} = askCaseFilePickerState;
  const count = selected.size;
  document.getElementById('ask-case-file-picker-count').textContent = whole ? '已选择整个案件文件夹' : count ? `已选择 ${count} 个文件` : '未选择文件';
  const button = document.getElementById('ask-case-file-picker-confirm');
  button.disabled = !!preparation || (!whole && !count);
  button.textContent = preparation ? '正在准备…' : '使用所选文件';
}

async function confirmAskCaseFiles() {
  const state = askCaseFilePickerState;
  const caseItem = state.caseItem;
  if (!caseItem || (!state.selected.size && !state.wholeCase) || state.preparation) return;
  const preparation = {};
  state.preparation = preparation;
  updateAskCaseFilePickerCount();
  const wholeCase = !!state.wholeCase;
  const paths = wholeCase ? ['__CASE_ROOT__'] : [...state.selected.keys()];
  const selectedModel = document.getElementById('ask-model-select')?.value || DEFAULT_AI_ASK_MODEL;
  const isCurrent = () => state === askCaseFilePickerState && state.caseItem === caseItem &&
    state.preparation === preparation && !!state.wholeCase === wholeCase &&
    (wholeCase || (paths.length === state.selected.size && paths.every(path => state.selected.has(path))));
  let cloudOcrConsent = false;
  try {
    let response = await fetch(`/api/case-manager/cases/${caseItem.id}/local-files/ai/prepare`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({paths, allow_cloud_ocr:false, model:selectedModel})});
    let data = await response.json();
    if (!isCurrent()) return;
    if (data.consent_required?.length) {
      if (!await confirmArticleTrashAction('需要云端 OCR', `以下文件需要发送到现有 OCR 服务识别：\n${data.consent_required.map(item => item.name).join('\n')}\n\n是否同意并继续？`, '同意并继续')) return;
      if (!isCurrent()) return;
      cloudOcrConsent = true;
      response = await fetch(`/api/case-manager/cases/${caseItem.id}/local-files/ai/prepare`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({paths, allow_cloud_ocr:true, model:selectedModel})}); data = await response.json();
    }
    if (!isCurrent()) return;
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '文件准备失败');
    if (data.consent_required?.length) throw new Error('部分文件仍需要 OCR，请检查 OCR 服务后重试');
    const files = data.files || [];
    const readyPaths = files.map(file => file.path);
    if (!wholeCase && (readyPaths.length !== paths.length || paths.some(path => !readyPaths.includes(path)))) {
      throw new Error(data.truncated ? '所选文件超过处理上限，请减少文件后重试' : '部分所选文件已变更或无法读取，请缩小范围后重试');
    }
    const incomingFiles = {type:'case_files', caseId:Number(caseItem.id), caseTitle:caseItem.title || caseItem.case_name || '当前案件', wholeCase, paths:wholeCase ? paths : readyPaths, files:wholeCase ? [] : files, includeAuthoritative:false, includePublicWeb:false, allowCloudOcr:cloudOcrConsent, ocrConsentUntil:cloudOcrConsent ? Date.now()+3600000 : 0};
    if (!applyAskFilesContext(incomingFiles)) askContext = incomingFiles;
    const tab = tabState.tabs.find(item => item.type === TAB_TYPES.AI_ASK); if (tab) tab.data = {...(tab.data || {}), context:JSON.parse(JSON.stringify(askContext)), freshStart:true};
    syncAskSourceModeFromSources(); startFreshAskConversation(); closeAskCaseFilePicker(); _updateAskContextBar(); updateAskSourceModeUI(); renderAskSelectedFiles(); renderAskHistory();
    showToast(wholeCase ? '已选择整个案件文件夹' : `已选择 ${Number(askCurrentFilesContext()?.files?.length || 0)} 个案件文件`, 'success');
  } catch (error) {
    if (isCurrent()) showToast(error.message || '文件准备失败', 'error');
  } finally {
    if (state.preparation === preparation) {
      state.preparation = null;
      if (state === askCaseFilePickerState) updateAskCaseFilePickerCount();
    }
  }
}
