
function chooseAskLocalFiles() {
  if (askContext?.caseHub) return showToast('请从「案件文件」选择本案材料', 'warning');
  const input = document.getElementById('ask-local-file-input');
  if (input) { input.value = ''; input.click(); }
}

async function handleAskLocalFiles(fileList) {
  const files = Array.from(fileList || []);
  if (!files.length) return;
  if (askContext?.caseHub) return showToast('请从「案件文件」选择本案材料', 'warning');
  const historyKey = getAskHistoryKey(askContext);
  if (askPendingLocalFiles.some(file => file.historyKey === historyKey)) {
    return showToast('正在读取本地文件，请稍候再添加。', 'warning');
  }
  const originalTab = tabState.activeTabId;
  const model = document.getElementById('ask-model-select')?.value || DEFAULT_AI_ASK_MODEL;
  const stillInConversation = () => tabState.activeTabId === originalTab &&
    getAskHistoryKey(askContext) === historyKey && !askContext?.caseHub;
  // A different conversation can start a preparation while this one is waiting for OCR.
  askPendingLocalFiles.push(...files.map((file, index) => ({
    id: String(index), name: file.name, size: file.size, pending: true, historyKey,
  })));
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
    const tab = tabState.tabs.find(item => item.id === originalTab && item.type === TAB_TYPES.AI_ASK);
    if (tab?.data) tab.data.freshStart = false;
    syncAskSourceModeFromSources();
    startFreshAskConversation();
    _updateAskContextBar(); updateAskSourceModeUI(); renderAskHistory();
    showToast(`已选择 ${Number(askCurrentFilesContext()?.files?.length || 0)} 个本地文件`, 'success');
  } catch (error) {
    if (error.message !== '已取消 OCR 识别') showToast(error.message || '本地文件准备失败', 'error');
  } finally {
    askPendingLocalFiles = askPendingLocalFiles.filter(file => file.historyKey !== historyKey);
    renderAskSelectedFiles();
  }
}

function renderAskSelectedFiles() {
  const container = document.getElementById('ask-selected-files');
  if (!container) return;
  const fileContext = askCurrentFilesContext();
  const historyKey = askPendingLocalFiles.length ? getAskHistoryKey(askContext) : '';
  const pending = askPendingLocalFiles.filter(file => !file.historyKey || file.historyKey === historyKey);
  const files = pending.length ? pending : (fileContext?.files || []);
  const folderLabel = !pending.length && askCaseScopeLabel(fileContext);
  const boundCase = !pending.length && fileContext?.type === 'case_files' && Number(fileContext.caseId) > 0;
  const whole = folderLabel && fileContext.paths[0] === '__CASE_ROOT__';
  container.hidden = !files.length && !boundCase;
  document.getElementById('ask-panel')?.classList.toggle('has-selected-files', !container.hidden);
  if (whole) {
    container.innerHTML = `<span class="ask-selected-file">
      <button type="button" id="ask-edit-case-files" class="ask-case-scope" title="选择子文件夹、文件或更改阅读方式" onclick="openAskCaseFilePicker()">${folderLabel} ▾</button>
      <button type="button" class="ask-selected-file-remove" aria-label="取消整个案件文件夹" onclick="removeAskSelectedFile(0)">×</button>
    </span>`;
    return;
  }
  const shortcuts = boundCase ? `<span class="ask-selected-file ask-case-shortcuts">
    <button type="button" class="ask-case-scope" id="ask-use-whole-case" title="直接切换到整个案件文件夹 · 智能检索，包含子文件夹，排除 Stella 办案成果" onclick="openAskCaseFilePicker({wholeCase:true})">切换到整案</button>
    <button type="button" class="ask-case-scope" id="ask-edit-case-files" title="选择文件夹、文件或更改阅读方式" onclick="openAskCaseFilePicker()">${folderLabel || '选择材料'} ▾</button>
  </span>` : '';
  container.innerHTML = shortcuts + files.map((file, index) => `<span class="ask-selected-file" title="${escapeHtml(file.path || file.name || '')}">
    ${file.is_directory ? '<span class="ask-tree-icon" aria-label="文件夹">' + renderFinderFolderIcon([]) + '</span>' : ''}
    <span>${file.pending ? '正在读取… ' : ''}${escapeHtml(file.is_directory ? file.path.slice(0, -1) : file.name || '文件')}</span>
    ${file.pending ? '' : `<button type="button" class="ask-selected-file-remove" title="取消选择" aria-label="取消 ${escapeHtml(file.name || '文件')}" onclick="removeAskSelectedFile(${index})"><svg width="11" height="11" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg></button>`}
  </span>`).join('');
}

function removeAskSelectedFile(index) {
  const fileContext = askCurrentFilesContext();
  if (!fileContext) return;
  const wasFolder = askCaseReadMode(fileContext);
  const files = [...(fileContext.files || [])];
  files.splice(index, 1);
  fileContext.files = files;
  if (fileContext.type === 'case_files') fileContext.paths = files.map(file => file.path);
  if (wasFolder) {
    fileContext.wholeCase = false;
    fileContext.allowCloudOcr = false;
    fileContext.ocrConsentUntil = 0;
    if (!askCaseReadMode(fileContext)) delete fileContext.caseReadMode;
  }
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
  syncAskSourceModeFromSources();
  if (wasFolder) startFreshAskConversation();
  else syncAskContextToActiveTab();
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
  overlay.innerHTML = `<section class="case-timeline-modal ask-case-file-picker apf-picker" role="dialog" aria-modal="true" aria-labelledby="ask-case-file-picker-title">
    <header class="ask-case-file-picker-header">
      <span class="ask-case-file-emblem" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linejoin="round" stroke-linecap="round"><path d="M2.5 17.5V6.25A2.25 2.25 0 0 1 4.75 4h4.5l2.5 2.5H19a2 2 0 0 1 2 2V10"/><path d="M2.5 17.5 4.4 11a1.5 1.5 0 0 1 1.45-1.1h15a1.25 1.25 0 0 1 1.2 1.6l-1.85 6.9A2.1 2.1 0 0 1 18.15 20H4.5a2 2 0 0 1-2-2.5Z"/></svg></span>
      <div class="ask-case-file-titles">
        <div class="ask-case-file-picker-heading"><h2 id="ask-case-file-picker-title">选择案件</h2><span id="ask-case-file-picker-step">第 1 步，共 2 步</span></div>
        <p id="ask-case-file-picker-intro">已绑定本地文件夹的在办案件</p>
        <div class="ask-case-file-current" id="ask-case-file-current" hidden>
          <div class="ask-case-file-current-name"><strong id="ask-case-file-case-name"></strong><span id="ask-case-file-case-tags"></span></div>
          <button class="ask-case-file-back" type="button" onclick="askCaseFilePickerBack()"><svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="m9.5 4-4 4 4 4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>更换案件</button>
        </div>
      </div>
      <button type="button" class="case-timeline-icon-btn ask-case-file-picker-close" onclick="closeAskCaseFilePicker()" aria-label="关闭案件文件选择器"><svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg></button>
    </header>
    <div class="ask-case-file-picker-toolbar">
      <label class="apf-search"><svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M10.5 10.5L14 14" stroke="currentColor" stroke-width="1.4"/></svg><input id="ask-case-file-search" type="search" aria-label="搜索案件名称" placeholder="搜索案件名称" oninput="filterAskCaseFilePicker(this.value)"></label>
    </div>
    <div class="ask-case-file-scope">
      <label id="ask-case-file-whole-row" hidden>
        <input type="checkbox" class="apf-check" id="ask-case-file-whole" aria-labelledby="ask-case-file-whole-label" aria-describedby="ask-case-file-whole-description" onchange="toggleAskCaseWholeFolder(this.checked)">
        <span><strong id="ask-case-file-whole-label">使用整个案件文件夹</strong><small id="ask-case-file-whole-description">包含子文件夹，排除 Stella 办案成果</small></span>
      </label>
      <div id="ask-case-read-mode" hidden>
        <div role="group" aria-label="案件文件阅读方式" aria-describedby="ask-case-read-hint">
          <button type="button" data-case-read-mode="smart" onclick="setAskCaseReadMode('smart')">智能检索</button>
          <button type="button" data-case-read-mode="full" onclick="setAskCaseReadMode('full')">全卷审阅</button>
        </div>
        <small id="ask-case-read-hint" role="status"></small>
      </div>
    </div>
    <div class="ask-case-file-picker-path" id="ask-case-file-picker-path" role="status" hidden>文件列表</div>
    <div class="ask-case-file-picker-list" id="ask-case-file-picker-list"></div>
    <footer class="case-timeline-modal-footer" id="ask-case-file-picker-footer" hidden>
      <span id="ask-case-file-picker-count" role="status">未选择文件</span>
      <button type="button" id="ask-case-file-picker-clear" onclick="clearAskCaseSelection()">清空选择</button>
      <button type="button" class="case-timeline-btn" onclick="closeAskCaseFilePicker()">取消</button>
      <button type="button" class="case-timeline-btn primary" id="ask-case-file-picker-confirm" onclick="confirmAskCaseFiles()" disabled>使用所选文件</button>
    </footer>
  </section>`;
  ApexFilePicker.attach(overlay.querySelector('#ask-case-file-picker-list'), {
    change: toggleAskCaseFile,
    open: (path, event, row) => row.dataset.search ? locateAskTreeFolder(path) : toggleAskTreeFolder(path, event),
  });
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
  const quick = askCaseFilePickerState.quickWhole;
  document.getElementById('ask-case-file-picker-title').textContent = quick ? '选择整个案件文件夹' : inFiles ? '选择案件文件' : '选择案件';
  document.getElementById('ask-case-file-picker-step').hidden = caseLocked || quick;
  document.getElementById('ask-case-file-picker-intro').textContent = quick ? '选择案件后直接启用智能检索，包含子文件夹，排除 Stella 办案成果' : '已绑定本地文件夹的在办案件';
  document.getElementById('ask-case-file-picker-step').textContent = `第 ${inFiles ? 2 : 1} 步，共 2 步`;
  document.getElementById('ask-case-file-picker-intro').hidden = inFiles;
  document.getElementById('ask-case-file-current').hidden = !inFiles;
  document.querySelector('#ask-case-file-current .ask-case-file-back').hidden = caseLocked;
  const name = document.getElementById('ask-case-file-case-name');
  name.textContent = inFiles ? caseName : '';
  name.title = name.textContent;
  document.getElementById('ask-case-file-case-tags').replaceChildren();
  document.getElementById('ask-case-file-whole-row').hidden = !inFiles;
  document.getElementById('ask-case-read-mode').hidden = !inFiles || !askCaseFilePickerState.wholeCase;
  const path = document.getElementById('ask-case-file-picker-path');
  path.hidden = !inFiles;
  path.textContent = '文件列表';
  document.getElementById('ask-case-file-picker-footer').hidden = !inFiles;
  const input = document.getElementById('ask-case-file-search');
  input.value = '';
  input.placeholder = inFiles ? '搜索当前案件文件' : '搜索案件名称、案号或当事人';
  input.setAttribute('aria-label', input.placeholder);
  if (inFiles) {
    for (const attribute of ['role', 'aria-autocomplete', 'aria-expanded', 'aria-controls']) input.removeAttribute(attribute);
  }
}

async function openAskCaseFilePicker(options = {}) {
  const overlay = ensureAskCaseFilePicker();
  const quickWhole = options.wholeCase === true;
  if (quickWhole && askCaseFilePickerState?.preparation) return;
  clearTimeout(askCaseFileSearchTimer);
  askCaseFilePickerOpener = document.activeElement;
  // 重新打开时保留已选文件，用户可以只勾掉其中几个，而不必全部重选。
  const current = askCurrentFilesContext();
  const articleCase = askContext?.kb?.type === 'case_articles' ? Number(askContext.kb.caseId) : 0;
  const reuseCase = articleCase || (current?.type === 'case_files' ? Number(current.caseId) || 0 : 0);
  const caseLocked = Boolean((askContext?.caseHub || articleCase) && reuseCase);
  const reuseSelection = current?.type === 'case_files' && reuseCase === Number(current.caseId);
  const paths = reuseSelection ? current.paths || current.files?.map(file => file.path) || [] : [];
  const wholeCase = quickWhole || (paths.length === 1 && paths[0] === '__CASE_ROOT__');
  const preselected = new Map((wholeCase ? [] : paths).filter(Boolean).map(path => [path, {
    path, name:path.replace(/\/$/, '').split('/').pop(), is_directory:path.endsWith('/'),
  }]));
  const mode = !quickWhole && reuseSelection && askCaseReadMode(current);
  askCaseFilePickerState = {cases: [], caseItem: null, caseLocked, quickWhole, items: [], selected: preselected, wholeCase, caseReadMode:mode || 'smart', searchResults: [], treeChildren: new Map(), treeExpanded: new Set(), treeLoading: new Set(), folderTags: new Map()};
  if (!quickWhole || !reuseCase) overlay.classList.add('open');
  if (reuseCase) {
    askCaseFilePickerState.cases = [{id: reuseCase, title: reuseSelection && current.caseTitle || '当前案件', folder_bound: true}];
    if (quickWhole) {
      askCaseFilePickerState.caseItem = askCaseFilePickerState.cases[0];
      return confirmAskCaseFiles();
    }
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
  const opener = askCaseFilePickerOpener?.getClientRects().length && askCaseFilePickerOpener !== document.body
    ? askCaseFilePickerOpener : document.getElementById('ask-files-btn');
  opener?.focus({preventScroll:true});
  askCaseFilePickerOpener = null;
}

async function renderAskCaseChoices() {
  const input = document.getElementById('ask-case-file-search');
  const list = document.getElementById('ask-case-file-picker-list');
  if (!input || !list) return;
  updateAskCaseFilePickerStage();
  const picker = ApexCasePicker.attach({ input, menu: list, inline: true, detailed: true,
    filter: item => item.folder_bound, onSelect: item => {
      if (askCaseFilePickerState.preparation) return;
      askCaseFilePickerState.cases = [item];
      if (askCaseFilePickerState.quickWhole) {
        askCaseFilePickerState.caseItem = item;
        return confirmAskCaseFiles();
      }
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
  if (!options?.keepSelection) { state.selected.clear(); state.wholeCase = false; state.caseReadMode = 'smart'; }
  updateAskCaseFilePickerStage(item);
  document.getElementById('ask-case-file-whole').checked = !!state.wholeCase;
  state.searchResults = [];
  state.items = [];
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
    if (!path) state.items = items;
    return items;
  } catch (error) {
    if (state !== askCaseFilePickerState || state.caseItem !== caseItem) return [];
    if (!path && document.getElementById('ask-case-file-search').value.trim()) return [];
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
  const active = document.activeElement;
  const focusPath = list.contains(active) && active.closest('.apf-row')?.dataset.path;
  const scroll = list.scrollTop;
  document.getElementById('ask-case-file-case-tags').innerHTML = renderFinderTagDots(state.folderTags.get(''));
  const rows = [];
  const walk = (items, depth) => (items || []).forEach(item => {
    rows.push(askTreeRow(item, depth));
    if (item.is_directory && state.treeExpanded.has(item.path)) walk(state.treeChildren.get(item.path), depth + 1);
  });
  walk(state.items, 0);
  document.getElementById('ask-case-file-picker-path').textContent = '文件列表 · ' + rows.length + ' 项';
  list.innerHTML = rows.join('') || '<div class="article-case-link-empty" role="status">此文件夹中没有项目</div>';
  updateAskCaseFilePickerCount();
  list.scrollTop = scroll;
  if (focusPath) {
    const row = list.querySelector('.apf-row[data-path="' + CSS.escape(focusPath) + '"]');
    row?.querySelector(active.matches('.apf-open') ? '.apf-open' : '.apf-check')?.focus({preventScroll:true});
  }
}

function askTreeRow(item, depth, search = false) {
  const state = askCaseFilePickerState;
  const folder = item.is_directory;
  const unavailable = folder ? item.ai_excluded : !item.ai_supported;
  const expanded = folder && !search ? state.treeExpanded.has(item.path) : undefined;
  const children = state.treeChildren.get(item.path);
  const parent = item.path.split('/').slice(0, -1).join(' / ');
  const kind = (item.kind || item.extension || '文件').replace(/^Microsoft /, '').replace(/ 文稿$/, '');
  const meta = folder ? (unavailable ? '不纳入检索' : children ? children.length + ' 项' : '')
    : unavailable ? '暂不支持问答' : kind;
  return ApexFilePicker.row(item, {
    rowClass: 'ask-file-picker-row ' + (folder ? 'folder' : 'file') + (expanded ? ' expanded' : ''),
    depth: search ? 0 : depth, meta, expanded, loading: !search && state.treeLoading.has(item.path),
    data: {search: search ? 'true' : null}, detail: search ? parent || '案件根目录' : '',
    disabled: unavailable, checkData: {unavailable: unavailable ? '' : null, excluded: !folder && item.ai_excluded ? '' : null},
    checkLabel: (folder ? '选择文件夹 ' : '选择文件 ') + item.path + (unavailable ? '，' + meta : ''),
    checkTitle: folder ? (unavailable ? '此目录不纳入检索' : '包含此文件夹及所有子文件夹') : item.path,
    openClass: 'ask-folder-open', openLabel: (search ? '定位到 ' : '') + item.name,
    title: (folder && search ? '定位到 ' : '') + item.path,
    iconHtml: folder ? renderFinderFolderIcon(item.finder_tags) : '',
    extraHtml: renderFinderTagDots(item.finder_tags),
  });
}

async function toggleAskTreeFolder(path, event) {
  event?.stopPropagation();
  const state = askCaseFilePickerState;
  const caseItem = state.caseItem;
  if (state.treeExpanded.has(path)) {
    state.treeExpanded.delete(path);
    return renderAskCaseFileTree();
  }
  state.treeExpanded.add(path);
  if (!state.treeChildren.has(path) && !state.treeLoading.has(path)) {
    state.treeLoading.add(path);
    renderAskCaseFileTree();
    await loadAskTreeChildren(path);
    if (state !== askCaseFilePickerState || state.caseItem !== caseItem) return;
    state.treeLoading.delete(path);
    if (!state.treeChildren.has(path)) state.treeExpanded.delete(path);
    if (document.getElementById('ask-case-file-search').value.trim()) return;
  }
  renderAskCaseFileTree();
}

/** 搜索结果：并列展示父路径，文件夹可定位回树。 */
function renderAskCaseSearchResults(items) {
  const list = document.getElementById('ask-case-file-picker-list');
  if (!list) return;
  document.getElementById('ask-case-file-picker-path').textContent = `搜索结果 · ${items.length} 项`;
  list.scrollTop = 0;
  const rows = items.map(item => askTreeRow(item, 0, true)).join('');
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
        row.querySelector('.apf-open')?.focus({preventScroll:true});
        row.scrollIntoView({block:'center', behavior:matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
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
  const state = askCaseFilePickerState;
  const item = findAskTreeItem(path);
  if (!item || state.preparation || (item.is_directory ? item.ai_excluded : !item.ai_supported)) return;
  const key = item.is_directory ? path + '/' : path;
  if (checked) {
    state.wholeCase = false;
    if (item.is_directory) {
      for (const child of state.selected.keys()) {
        if (child.startsWith(key)) state.selected.delete(child);
      }
    }
    state.selected.set(key, item);
  } else {
    state.selected.delete(key);
  }
  updateAskCaseFilePickerCount();
}

function toggleAskCaseWholeFolder(checked) {
  askCaseFilePickerState.wholeCase = checked;
  if (checked) askCaseFilePickerState.selected.clear();
  updateAskCaseFilePickerCount();
}

function clearAskCaseSelection() {
  askCaseFilePickerState.selected.clear();
  askCaseFilePickerState.caseReadMode = 'smart';
  toggleAskCaseWholeFolder(false);
}

let askCaseFileSearchTimer = null;
function filterAskCaseFilePicker(query) {
  const state = askCaseFilePickerState;
  const caseItem = state.caseItem;
  if (!caseItem) return;
  clearTimeout(askCaseFileSearchTimer);
  const needle = query.trim();
  if (!needle) { state.searchResults = []; return renderAskCaseFileTree(); }
  askCaseFileSearchTimer = setTimeout(async () => {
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

function setAskCaseReadMode(mode) {
  if (askCaseFilePickerState.preparation) return;
  askCaseFilePickerState.caseReadMode = mode;
  updateAskCaseFilePickerCount();
}

function updateAskCaseFilePickerCount() {
  const {selected, wholeCase: whole, caseReadMode, preparation, quickWhole} = askCaseFilePickerState;
  const shortcut = document.getElementById('ask-use-whole-case');
  if (shortcut) shortcut.disabled = !!preparation;
  if (quickWhole) return;
  const root = document.getElementById('ask-case-file-whole');
  root.checked = !!whole;
  root.disabled = !!preparation;
  const parents = new Set();
  let folders = 0;
  for (const path of selected.keys()) {
    if (path.endsWith('/')) folders++;
    for (let i = path.indexOf('/'); i !== -1 && i < path.length - 1; i = path.indexOf('/', i + 1)) {
      parents.add(path.slice(0, i));
    }
  }
  // Reflect coverage using only visible rows. Never load a directory just to select it.
  for (const row of document.querySelectorAll('#ask-case-file-picker-list .ask-file-picker-row[data-path]')) {
    const box = row.querySelector('input');
    const path = row.dataset.path;
    const folder = row.classList.contains('folder');
    const unavailable = box.hasAttribute('data-unavailable') || (folders > 0 && box.hasAttribute('data-excluded'));
    let covered = false;
    for (let i = path.indexOf('/'); i !== -1; i = path.indexOf('/', i + 1)) {
      if (selected.has(path.slice(0, i + 1))) { covered = true; break; }
    }
    box.checked = selected.has(folder ? path + '/' : path) || (covered && !unavailable);
    box.indeterminate = folder && !box.checked && parents.has(path);
    box.disabled = !!preparation || covered || (unavailable && !box.checked);
    row.classList.toggle('selected', box.checked);
    row.classList.toggle('covered', covered && box.checked);
    if (covered && box.checked) row.title = '已包含在所选文件夹中，请先取消上级文件夹';
    else if (folders && box.hasAttribute('data-excluded')) row.title = '办案成果不能与文件夹混选';
    else row.title = path;
  }
  const modes = document.getElementById('ask-case-read-mode');
  modes.hidden = !whole && !folders;
  if (!modes.hidden) {
    for (const option of modes.querySelectorAll('[data-case-read-mode]')) {
      option.disabled = !!preparation;
      option.setAttribute('aria-pressed', String(option.dataset.caseReadMode === caseReadMode));
    }
    document.getElementById('ask-case-read-hint').textContent = caseReadMode === 'full'
      ? '仅审阅所选范围，材料将分批发送给所选模型，可能耗时较长并产生较高费用。'
      : '将候选文件的相对路径和相关片段发送给所选模型，按需查阅。';
  }
  const singles = selected.size - folders;
  const summary = [folders && `${folders} 个文件夹`, singles && `${singles} 个文件`].filter(Boolean).join('、');
  const count = document.getElementById('ask-case-file-picker-count');
  count.textContent = whole ? '已选择整个案件文件夹' : summary ? `已选择 ${summary}` : '未选择文件';
  count.title = [...selected.keys()].join('\n');
  document.getElementById('ask-case-file-picker-clear').disabled = !!preparation || (!whole && !selected.size);
  const button = document.getElementById('ask-case-file-picker-confirm');
  button.disabled = !!preparation || (!whole && !selected.size);
  button.textContent = preparation ? '正在准备…' : folders || whole ? '使用所选范围' : '使用所选文件';
}

async function confirmAskCaseFiles() {
  const state = askCaseFilePickerState;
  const caseItem = state.caseItem;
  if (!caseItem || (!state.selected.size && !state.wholeCase) || state.preparation) return;
  const preparation = {historyKey:getAskHistoryKey(askContext)};
  state.preparation = preparation;
  updateAskCaseFilePickerCount();
  const wholeCase = !!state.wholeCase;
  const paths = wholeCase ? ['__CASE_ROOT__'] : [...state.selected.keys()];
  const deferred = wholeCase || paths.some(path => path.endsWith('/'));
  const selectedModel = document.getElementById('ask-model-select')?.value || DEFAULT_AI_ASK_MODEL;
  const originalContext = askContext;
  const originalTab = tabState.activeTabId;
  const isCurrent = () => askContext === originalContext && tabState.activeTabId === originalTab &&
    getAskHistoryKey(askContext) === preparation.historyKey &&
    state === askCaseFilePickerState && state.caseItem === caseItem &&
    state.preparation === preparation && !!state.wholeCase === wholeCase &&
    (wholeCase || (paths.length === state.selected.size && paths.every(path => state.selected.has(path))));
  let cloudOcrConsent = false;
  try {
    let response = await fetch(`/api/case-manager/cases/${caseItem.id}/local-files/ai/prepare`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({paths, allow_cloud_ocr:false, model:selectedModel})});
    let data = await response.json();
    if (!isCurrent()) return;
    if (!deferred && data.consent_required?.length) {
      if (!await confirmArticleTrashAction('需要云端 OCR', `以下文件需要发送到现有 OCR 服务识别：\n${data.consent_required.map(item => item.name).join('\n')}\n\n是否同意并继续？`, '同意并继续')) return;
      if (!isCurrent()) return;
      cloudOcrConsent = true;
      response = await fetch(`/api/case-manager/cases/${caseItem.id}/local-files/ai/prepare`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({paths, allow_cloud_ocr:true, model:selectedModel})}); data = await response.json();
    }
    if (!isCurrent()) return;
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '文件准备失败');
    if (data.consent_required?.length) throw new Error('部分文件仍需要 OCR，请检查 OCR 服务后重试');
    const scopePaths = new Set(Array.isArray(data.paths) ? data.paths : []);
    if (deferred && !wholeCase && (!data.deferred || data.whole_case ||
        scopePaths.size !== paths.length || paths.some(path => !scopePaths.has(path)))) {
      throw new Error('所选目录范围已变更，请重新选择文件夹');
    }
    const files = wholeCase ? [] : deferred ? paths.map(path => ({
      path, name:state.selected.get(path).name, is_directory:path.endsWith('/'),
    })) : data.files || [];
    const readyPaths = files.map(file => file.path);
    if (!deferred && (readyPaths.length !== paths.length || paths.some(path => !readyPaths.includes(path)))) {
      throw new Error(data.truncated ? '所选文件超过处理上限，请减少文件后重试' : '部分所选文件已变更或无法读取，请缩小范围后重试');
    }
    const incomingFiles = {type:'case_files', caseId:Number(caseItem.id), caseTitle:caseItem.title || caseItem.case_name || '当前案件', wholeCase, paths:deferred ? paths : readyPaths, files, includeAuthoritative:false, includePublicWeb:false, allowCloudOcr:cloudOcrConsent, ocrConsentUntil:cloudOcrConsent ? Date.now()+3600000 : 0};
    if (deferred) incomingFiles.caseReadMode = state.caseReadMode;
    if (!applyAskFilesContext(incomingFiles)) askContext = incomingFiles;
    // startFreshAskConversation persists this selection and key to the active tab now.
    const tab = tabState.tabs.find(item => item.id === originalTab && item.type === TAB_TYPES.AI_ASK);
    if (tab?.data) tab.data.freshStart = false;
    syncAskSourceModeFromSources(); startFreshAskConversation(); closeAskCaseFilePicker(); _updateAskContextBar(); updateAskSourceModeUI(); renderAskSelectedFiles(); renderAskHistory();
    if (state.quickWhole) document.getElementById('ask-input')?.focus({preventScroll:true});
    showToast(wholeCase ? '已选择整个案件文件夹' : deferred ? `已选择 ${askCaseScopeLabel(incomingFiles)}` : `已选择 ${files.length} 个案件文件`, 'success');
  } catch (error) {
    if (isCurrent()) showToast(error.message || '文件准备失败', 'error');
  } finally {
    if (state.preparation === preparation) {
      state.preparation = null;
      if (state === askCaseFilePickerState) updateAskCaseFilePickerCount();
    }
  }
}
