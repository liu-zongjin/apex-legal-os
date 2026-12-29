
/* ─────────────────────────────────────────────
   编辑正文功能
───────────────────────────────────────────── */
let _bodyEditorInitialHtml = '';
let _bodyEditorDirty = false;
let _bodyEditorDraftTimer = null;
let _bodyEditorArticleId = null;
let _bodyEditorRecordSession = null;
let _bodyEditorSavedRange = null;
let _bodyEditorActiveBlock = null;
let _bodyEditorReturnContext = null;
let _bodyEditorInitialTitle = '';
let _bodyEditorServerContent = '';
let _bodyEditorIsWebArticle = false;
let _bodyEditorInitialMargins = null;
let _bodyEditorEditRevision = 0;
let _bodyEditorSaving = false;
let _bodyEditorLayoutPromise = null;
const _bodyEditorSessions = new Map();
const BODY_EDITOR_PAGE_GEOMETRY = Object.freeze({ width: 794, height: 1123, gap: 14, pxPerCm: 96 / 2.54 });
const BODY_EDITOR_DEFAULT_MARGINS = Object.freeze({ top: 2.54, bottom: 2.54, left: 2.6, right: 2.6 });
let _bodyEditorPageMode = 'paged';
let _bodyEditorMargins = { ...BODY_EDITOR_DEFAULT_MARGINS };
let _bodyEditorMarginPresets = [];
let _bodyEditorPaginationFrame = 0;
let _bodyEditorPaginationTimer = null;
let _bodyEditorComposing = false;
const _bodyEditorImageUploads = new Set();

function _bodyEditorContentHtml() {
  const editor = $('body-editor');
  if (!editor) return '<p><br></p>';
  const clone = editor.cloneNode(true);
  clone.querySelectorAll('.body-editor-page-break-spacer').forEach(node => node.remove());
  return clone.innerHTML.trim() || '<p><br></p>';
}

function _bodyEditorExportHtml() {
  const clone = $('body-editor')?.cloneNode(true);
  if (!clone) return '<p><br></p>';
  if (_bodyEditorPageMode === 'paged') {
    clone.querySelectorAll('.body-editor-page-break-spacer').forEach(node => {
      // Word paginates table rows itself; a spacer row is never document data.
      if (node.closest('table')) { node.remove(); return; }
      const marker = document.createElement('span');
      marker.className = 'body-editor-export-page-break';
      node.replaceWith(marker);
    });
  } else {
    clone.querySelectorAll('.body-editor-page-break-spacer').forEach(node => node.remove());
  }
  return clone.innerHTML.trim() || '<p><br></p>';
}

function _readStoredBodyEditorPageSettings() {
  try {
    const stored = JSON.parse(localStorage.getItem('legal_kb_body_editor_page_settings') || 'null');
    if (stored?.mode === 'continuous' || stored?.mode === 'paged') _bodyEditorPageMode = stored.mode;
    for (const side of ['top', 'bottom', 'left', 'right']) {
      const value = Number(stored?.margins?.[side]);
      if (Number.isFinite(value)) _bodyEditorMargins[side] = Math.max(.5, Math.min(8, value));
    }
    if (Array.isArray(stored?.presets)) {
      _bodyEditorMarginPresets = stored.presets.slice(0, 30).map((preset, index) => ({
        id: String(preset?.id || `preset-${index}-${Date.now()}`),
        name: String(preset?.name || `方案 ${index + 1}`).trim().slice(0, 30),
        margins: Object.fromEntries(['top', 'bottom', 'left', 'right'].map(side => {
          const value = Number(preset?.margins?.[side]);
          return [side, Number.isFinite(value) ? Math.max(.5, Math.min(8, value)) : BODY_EDITOR_DEFAULT_MARGINS[side]];
        })),
      })).filter(preset => preset.name);
    }
  } catch (_) { /* ignore invalid or unavailable local settings */ }
}

function _storeBodyEditorPageSettings() {
  try {
    localStorage.setItem('legal_kb_body_editor_page_settings', JSON.stringify({
      mode: _bodyEditorPageMode, margins: _bodyEditorMargins, presets: _bodyEditorMarginPresets,
    }));
  } catch (_) { /* ignore unavailable local storage */ }
}

function _syncBodyEditorPageSettingsUi() {
  $('body-editor-view-paged')?.classList.toggle('active', _bodyEditorPageMode === 'paged');
  $('body-editor-view-continuous')?.classList.toggle('active', _bodyEditorPageMode === 'continuous');
  for (const side of ['top', 'bottom', 'left', 'right']) {
    const input = $(`body-editor-margin-${side}`);
    if (input) input.value = String(Number(_bodyEditorMargins[side].toFixed(2)));
  }
  const select = $('body-editor-margin-preset-select');
  if (select) {
    const equalMargins = (a, b) => ['top', 'bottom', 'left', 'right'].every(side => Math.abs(Number(a?.[side]) - Number(b?.[side])) < .001);
    const matching = equalMargins(_bodyEditorMargins, BODY_EDITOR_DEFAULT_MARGINS)
      ? 'default' : (_bodyEditorMarginPresets.find(preset => equalMargins(_bodyEditorMargins, preset.margins))?.id || '');
    select.innerHTML = `<option value="">选择预置方案…</option><option value="default">默认（上下 2.54，左右 2.6）</option>${_bodyEditorMarginPresets.map(preset =>
      `<option value="${escapeHtml(preset.id)}">${escapeHtml(preset.name)}（${preset.margins.top}/${preset.margins.bottom}/${preset.margins.left}/${preset.margins.right}）</option>`
    ).join('')}`;
    select.value = matching;
    const deleteButton = $('body-editor-margin-preset-delete');
    if (deleteButton) deleteButton.disabled = !matching || matching === 'default';
  }
}

function _applyBodyEditorPageGeometry() {
  const paper = document.querySelector('.body-editor-page');
  const editor = $('body-editor');
  if (!paper || !editor) return;
  const px = side => _bodyEditorMargins[side] * BODY_EDITOR_PAGE_GEOMETRY.pxPerCm;
  paper.style.setProperty('--editor-page-height', `${BODY_EDITOR_PAGE_GEOMETRY.height}px`);
  paper.style.setProperty('--editor-page-gap', `${BODY_EDITOR_PAGE_GEOMETRY.gap}px`);
  for (const side of ['top', 'bottom', 'left', 'right']) {
    paper.style.setProperty(`--editor-margin-${side}`, `${px(side)}px`);
  }
  paper.classList.toggle('continuous-mode', _bodyEditorPageMode === 'continuous');
  editor.style.padding = `${px('top')}px ${px('right')}px ${px('bottom')}px ${px('left')}px`;
  _syncBodyEditorPageSettingsUi();
  _storeBodyEditorPageSettings();
  _updateBodyEditorPagination();
}

function _bodyEditorHasChanges() {
  return _bodyEditorContentHtml() !== _bodyEditorInitialHtml
    || ($('body-editor-document-title')?.value || '') !== _bodyEditorInitialTitle
    || ['top', 'bottom', 'left', 'right'].some(side =>
      Math.abs(_bodyEditorMargins[side] - (_bodyEditorInitialMargins?.[side] ?? _bodyEditorMargins[side])) > .001);
}

function setBodyEditorPageMode(mode) {
  _bodyEditorPageMode = mode === 'continuous' ? 'continuous' : 'paged';
  _applyBodyEditorPageGeometry();
}

function changeBodyEditorMargins() {
  for (const side of ['top', 'bottom', 'left', 'right']) {
    const value = Number($(`body-editor-margin-${side}`)?.value);
    _bodyEditorMargins[side] = Number.isFinite(value) ? Math.max(.5, Math.min(8, value)) : BODY_EDITOR_DEFAULT_MARGINS[side];
  }
  _applyBodyEditorPageGeometry();
  _onBodyEditorInput();
}

function resetBodyEditorMargins() {
  _bodyEditorMargins = { ...BODY_EDITOR_DEFAULT_MARGINS };
  _applyBodyEditorPageGeometry();
  _onBodyEditorInput();
}

function applyBodyEditorMarginPreset(id) {
  if (!id) return;
  const preset = id === 'default'
    ? { margins: BODY_EDITOR_DEFAULT_MARGINS }
    : _bodyEditorMarginPresets.find(item => item.id === id);
  if (!preset) return;
  _bodyEditorMargins = { ...preset.margins };
  _applyBodyEditorPageGeometry();
  _onBodyEditorInput();
}

function saveBodyEditorMarginPreset() {
  const proposed = prompt('为当前页边距方案命名：', '我的页边距方案');
  const name = String(proposed || '').trim().slice(0, 30);
  if (!name) return;
  const existing = _bodyEditorMarginPresets.find(item => item.name === name);
  if (existing) {
    if (!confirm(`已存在“${name}”，是否用当前页边距覆盖？`)) return;
    existing.margins = { ..._bodyEditorMargins };
  } else {
    _bodyEditorMarginPresets.push({
      id: `margin-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      name,
      margins: { ..._bodyEditorMargins },
    });
  }
  _syncBodyEditorPageSettingsUi();
  _storeBodyEditorPageSettings();
  showToast(`页边距方案“${name}”已保存`);
}

function deleteBodyEditorMarginPreset() {
  const id = $('body-editor-margin-preset-select')?.value || '';
  const preset = _bodyEditorMarginPresets.find(item => item.id === id);
  if (!preset || !confirm(`确定删除页边距方案“${preset.name}”吗？`)) return;
  _bodyEditorMarginPresets = _bodyEditorMarginPresets.filter(item => item.id !== id);
  _syncBodyEditorPageSettingsUi();
  _storeBodyEditorPageSettings();
  showToast('页边距方案已删除');
}

function _persistActiveBodyEditorSession() {
  if (_bodyEditorRecordSession || !$('edit-body-modal')?.classList.contains('open') || !_bodyEditorArticleId) return;
  const existing = _bodyEditorSessions.get(Number(_bodyEditorArticleId)) || {};
  _bodyEditorSessions.set(Number(_bodyEditorArticleId), {
    ...existing,
    articleId: Number(_bodyEditorArticleId),
    tabId: _bodyEditorReturnContext?.tabId || existing.tabId || '',
    context: _bodyEditorReturnContext,
    editRevision: _bodyEditorEditRevision,
    isWebArticle: _bodyEditorIsWebArticle,
    html: _bodyEditorContentHtml(),
    title: $('body-editor-document-title')?.value || '未命名知识',
    initialHtml: _bodyEditorInitialHtml,
    initialTitle: _bodyEditorInitialTitle,
    serverContent: _bodyEditorServerContent,
    initialMargins: _bodyEditorInitialMargins,
    dirty: _bodyEditorDirty,
    margins: { ..._bodyEditorMargins },
  });
}

function _suspendBodyEditorForTabSwitch(targetTabId) {
  if (!$('edit-body-modal')?.classList.contains('open')) return;
  const currentTabId = _bodyEditorReturnContext?.tabId;
  if (currentTabId && currentTabId !== targetTabId) {
    if (_bodyEditorRecordSession) { closeEditBodyModal(true); return; }
    // The frame serializes the DOCX and uploads new images before saveBody
    // can take its lock. Keep the owning tab active during both phases.
    if (_bodyEditorReturnContext.word && (_bodyEditorSaving || _bodyEditorReturnContext.word.isSaving?.())) {
      showToast('正在保存文章，请稍后再切换标签');
      return false;
    }
    _persistActiveBodyEditorSession();
    _bodyEditorReturnContext.word?.visible(false);
    closeBodyEditorNoteComposer(); _hideBodyEditorSelectionMenu();
    $('edit-body-modal').classList.remove('open');
  }
}

function _resumeBodyEditorForActiveTab() {
  if (_bodyEditorSaving || $('edit-body-modal')?.classList.contains('open')) return;
  const tab = tabState.tabs.find(item => item.id === tabState.activeTabId && item.type === TAB_TYPES.ARTICLE);
  const session = tab ? _bodyEditorSessions.get(Number(tab.data?.articleId || 0))
    : [..._bodyEditorSessions.values()].find(s => s.tabId === tabState.activeTabId);
  if (!session || session.tabId !== tabState.activeTabId) return;
  _bodyEditorArticleId = session.articleId;
  _bodyEditorInitialHtml = session.initialHtml;
  _bodyEditorInitialTitle = session.initialTitle;
  _bodyEditorServerContent = session.serverContent;
  _bodyEditorInitialMargins = session.initialMargins;
  _bodyEditorEditRevision = session.editRevision;
  _bodyEditorIsWebArticle = session.isWebArticle;
  _bodyEditorLayoutPromise = session.context.layout;
  _bodyEditorDirty = session.dirty;
  // The Word save callback is bound to this exact context and edit revision.
  _bodyEditorReturnContext = session.context;
  _bodyEditorSavedRange = _bodyEditorActiveBlock = null;
  $('body-editor').innerHTML = session.html;
  _normalizeBodyEditorLists();
  _bodyEditorMargins = { ..._bodyEditorMargins, ...(session.margins || {}) };
  $('body-editor-document-title').value = session.title;
  $('edit-body-modal').classList.add('open');
  if (session.context.word) session.context.word.visible(true);
  else openArticleWordEditor(); // Switched away before the module or page margins arrived.
}

function _bodyEditorAnchorBlocks(root) {
  if (!root) return [];
  const direct = [...root.children].flatMap(element => element.matches('.body-web-import')
    ? [...element.children] : [element]).filter(element => {
    const style = window.getComputedStyle(element);
    return !element.classList.contains('body-editor-page-break-spacer') && style.display !== 'none' && element.getClientRects().length > 0;
  });
  return direct.length ? direct : [root];
}

function _bodyEditorAnchorText(element) {
  return String((element?.closest?.('.record-editor,.case-record-preview') ? element.textContent : element?.innerText) || element?.textContent || '')
    .replace(/[\u200b-\u200d\ufeff]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 320);
}

function _bodyEditorReferenceInset(scroller) {
  // 以视口上部约 28% 处作为视觉基准线，比紧贴顶部更能抵抗两种排版行高差异。
  return Math.max(76, Math.min(168, (scroller?.clientHeight || 480) * .28));
}

function _captureBodyEditorScrollAnchor(root, scroller) {
  if (!root || !scroller) return null;
  const blocks = _bodyEditorAnchorBlocks(root);
  if (!blocks.length) return null;
  const scrollerRect = scroller.getBoundingClientRect();
  const referenceY = scrollerRect.top + _bodyEditorReferenceInset(scroller);
  let index = blocks.findIndex(block => block.getBoundingClientRect().bottom > referenceY);
  if (index < 0) index = blocks.length - 1;
  const blockRect = blocks[index].getBoundingClientRect();
  const progress = Math.max(0, Math.min(1, (referenceY - blockRect.top) / Math.max(1, blockRect.height)));
  const maxScroll = Math.max(1, scroller.scrollHeight - scroller.clientHeight);
  return {
    blockIndex: index,
    blockCount: blocks.length,
    blockProgress: progress,
    blockText: _bodyEditorAnchorText(blocks[index]),
    previousText: _bodyEditorAnchorText(blocks[index - 1]),
    nextText: _bodyEditorAnchorText(blocks[index + 1]),
    scrollRatio: Math.max(0, Math.min(1, scroller.scrollTop / maxScroll)),
    atStart: scroller.scrollTop <= 2,
    atEnd: maxScroll - scroller.scrollTop <= 2,
  };
}

function _bodyEditorFindAnchorBlock(blocks, anchor) {
  if (!blocks.length) return null;
  const texts = blocks.map(_bodyEditorAnchorText);
  const sourceCount = Math.max(1, Number(anchor.blockCount) || 1);
  const sourceRatio = Math.max(0, Math.min(1, (Number(anchor.blockIndex) || 0) / Math.max(1, sourceCount - 1)));
  let bestIndex = -1;
  let bestScore = -Infinity;

  texts.forEach((text, index) => {
    let score = 0;
    if (anchor.blockText && text === anchor.blockText) score += 120;
    else if (anchor.blockText && text && (text.includes(anchor.blockText) || anchor.blockText.includes(text))) score += 78;
    else if (anchor.blockText && text && text.slice(0, 80) === anchor.blockText.slice(0, 80)) score += 58;
    if (anchor.previousText && texts[index - 1] === anchor.previousText) score += 34;
    if (anchor.nextText && texts[index + 1] === anchor.nextText) score += 34;
    const targetRatio = index / Math.max(1, texts.length - 1);
    score -= Math.abs(targetRatio - sourceRatio) * 12;
    if (score > bestScore) {
      bestScore = score;
      bestIndex = index;
    }
  });

  // 文本锚点不存在（例如编辑过程中整段被替换）时，按全文相对位置降级定位。
  if (bestScore < 45) bestIndex = Math.round(sourceRatio * Math.max(0, blocks.length - 1));
  return blocks[Math.max(0, Math.min(blocks.length - 1, bestIndex))];
}

function _restoreBodyEditorScrollAnchor(root, scroller, anchor) {
  if (!root || !scroller || !anchor) return;
  const blocks = _bodyEditorAnchorBlocks(root);
  if (!blocks.length) return;
  if (anchor.ratioOnly) { scroller.scrollTop = Math.max(0, scroller.scrollHeight-scroller.clientHeight) * anchor.scrollRatio; return; }
  if (anchor.atStart) {
    scroller.scrollTop = 0;
    return;
  }
  if (anchor.atEnd) {
    scroller.scrollTop = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
    return;
  }
  const target = _bodyEditorFindAnchorBlock(blocks, anchor);
  if (!target) return;
  const scrollerRect = scroller.getBoundingClientRect();
  const targetRect = target.getBoundingClientRect();
  const targetY = targetRect.top + targetRect.height * Math.max(0, Math.min(1, Number(anchor.blockProgress) || 0));
  const delta = targetY - (scrollerRect.top + _bodyEditorReferenceInset(scroller));
  scroller.scrollTop = Math.max(0, scroller.scrollTop + delta);
}

function _createBodyEditorReturnContext(type, tabId = '', articleId = null) {
  let root = null;
  let scroller = null;
  if (type === 'tab' && tabId) {
    const page = document.getElementById(tabId);
    root = page?.querySelector('.tab-article-body-text') || null;
    scroller = page?.querySelector('.tab-article-body') || null;
  } else {
    root = $('detail-body');
    scroller = root;
  }
  return {
    type,
    tabId,
    articleId: Number(articleId || state.currentArticle?.id || currentArticleId || 0),
    openAnchor: _captureBodyEditorScrollAnchor(root, scroller),
  };
}

function _resolveBodyEditorReadingSurface(context) {
  if (!context || context.type === 'record') return { root: null, scroller: null };
  if (context.type === 'tab') {
    const page = document.getElementById(context.tabId);
    return {
      root: page?.querySelector('.tab-article-body-text') || null,
      scroller: page?.querySelector('.tab-article-body') || null,
    };
  }
  const root = $('detail-body');
  return { root, scroller: root };
}

function _restoreEditorToOpeningReadingPosition() {
  const anchor = _bodyEditorReturnContext?.openAnchor;
  if (!anchor) return;
  const editor = $('body-editor');
  const wrapper = $('content-editor-wrapper');
  const context = _bodyEditorReturnContext;
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (_bodyEditorReturnContext !== context || !$('edit-body-modal')?.classList.contains('open')) return;
    _restoreBodyEditorScrollAnchor(editor, wrapper, anchor);
  }));
}

function _restoreReadingToClosingEditorPosition(context, editorAnchor) {
  if (!context || !editorAnchor) return;
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const { root, scroller } = _resolveBodyEditorReadingSurface(context);
    _restoreBodyEditorScrollAnchor(root, scroller, editorAnchor);
  }));
}

async function enableEditBody(article = state.currentArticle, returnContext = null, recordSession = null) {
  if (_bodyEditorSaving) { showToast('正文正在保存，请稍候'); return; }
  if (!article?.id) return;
  const modal = $('edit-body-modal');
  if (modal.classList.contains('open')) return;
  if (!recordSession && /\.xlsx?$/i.test(article.source_filename || article.source_localpath || '')) {
    const frame = [...document.querySelectorAll('iframe.article-workbook-frame')].find(item => Number(item.dataset.articleId) === Number(article.id));
    frame?.scrollIntoView({block:'center'}); frame?.focus();
    showToast('请在电子表格中编辑并点击保存修改'); return;
  }

  const existing = !recordSession && _bodyEditorSessions.get(Number(article.id));
  if (existing) {
    switchTab(existing.tabId);
    return;
  }

  const context = returnContext || _createBodyEditorReturnContext('detail', tabState.activeTabId, article.id);
  const raw = article.content || '';

  // 编辑页和阅读页使用同一条正文转换链。无论正文来自手动创建、网页抓取、
  // 文件导入还是历史纯文本，目录、章节标题和段落结构都保持一致。
  const editableSource = !recordSession && raw.trim() ? articleBodyBaseHtml(raw) : '';
  let editorHtml = recordSession ? renderCaseRecordContent(raw)
    : (/^<div\b[^>]*body-web-import/.test(editableSource) ? editableSource
      : enhanceArticleTocHtml(editableSource, article.source_type === 'url').html);
  if (!editorHtml.trim()) editorHtml = '<p><br></p>';

  // 旧版留下的本机草稿仍可直接在 Word 恢复。仅明确保存才更新原文。
  let draft;
  if (!recordSession) {
    try { draft = JSON.parse(localStorage.getItem(`legal_kb_body_draft_${article.id}`)); }
    catch (_) { /* ignore unavailable or invalid local draft */ }
    if (draft?.html && draft.html !== editorHtml) {
      const restore = await confirmArticleTrashAction('恢复本机草稿？', draft.baseContent === raw
        ? '这篇文章有未保存的本机草稿。'
        : '原文已更新。请先核对旧草稿，保存后将覆盖当前版本。', '恢复草稿', false, {cancelLabel:'打开原文'});
      if (modal.classList.contains('open') || tabState.activeTabId !== context.tabId) return;
      if (!restore) draft = null;
    } else draft = null;
  }
  _bodyEditorReturnContext = context;
  _bodyEditorRecordSession = recordSession;
  _bodyEditorArticleId = article.id;
  _bodyEditorServerContent = raw;
  _bodyEditorIsWebArticle = article.source_type === 'url';
  _bodyEditorInitialHtml = editorHtml;
  _bodyEditorInitialTitle = article.title || '未命名知识';
  _bodyEditorDirty = Boolean(draft);
  _bodyEditorEditRevision = draft ? 1 : 0;
  _readStoredBodyEditorPageSettings();
  _bodyEditorInitialMargins = { ..._bodyEditorMargins };
  if (draft?.margins) _bodyEditorMargins = { ..._bodyEditorMargins, ...draft.margins };
  modal.classList.toggle('record-editor', !!recordSession);
  modal.classList.add('open');
  $('body-editor').innerHTML = draft ? sanitizeBodyHtml(draft.html) : editorHtml;
  _normalizeBodyEditorLists();
  _ensureBodyEditorBlockStructure();
  if (!_bodyEditorDirty) _bodyEditorInitialHtml = _bodyEditorContentHtml();
  _bodyEditorSavedRange = _bodyEditorActiveBlock = null;
  $('body-editor-document-title').value = _bodyEditorInitialTitle;
  if (!recordSession) {
    context.opener = document.activeElement;
    context.layout = _bodyEditorLayoutPromise = apiFetch(`/api/articles/${article.id}/editor-layout`)
      .catch(() => null); // Without a saved layout, use the current page defaults.
    return openArticleWordEditor();
  }

  _bodyEditorLayoutPromise = Promise.resolve();
  modal.querySelector('.editor-save-btn span').textContent = '应用格式';
  modal.querySelector('.body-editor-modal')?.classList.remove('focus-mode');
  modal.querySelector('.body-editor-modal')?.classList.toggle('outline-hidden', window.innerWidth <= 760);
  syncBodyEditorViewButtons();
  const shortcuts = $('body-editor-shortcuts');
  if (shortcuts) shortcuts.hidden = true;

  // 设置段落分隔符为 <p>（确保 Enter 键插入 <p> 而非 <div>/<br>）
  document.execCommand('defaultParagraphSeparator', false, 'p');

  _bodyEditorActiveBlock = $('body-editor').querySelector('p,div,li,h1,h2,h3,h4,blockquote');
  $('body-editor').scrollTop = 0;
  if ($('content-editor-wrapper')) $('content-editor-wrapper').scrollTop = 0;
  $('body-editor').focus();

  updateBodyEditorMetrics();
  updateBodyEditorOutline();
  _applyBodyEditorPageGeometry();
  _restoreEditorToOpeningReadingPosition();

  // 关键：阻止工具栏按钮点击时编辑器失焦（保持选区）
  _setupToolbarKeepFocus();
}

/* 防止工具栏操作导致编辑器失去焦点和选区 */
let _toolbarFocusSetup = false;
function _setupToolbarKeepFocus() {
  if (_toolbarFocusSetup) return;
  _toolbarFocusSetup = true;
  const toolbar = $('format-toolbar');
  if (!toolbar) return;
  const editor = $('body-editor');
  // 按钮保持编辑选区；下拉框和颜色选择器允许正常打开，并提前记住选区。
  toolbar.addEventListener('pointerdown', _rememberBodyEditorSelection, true);
  toolbar.addEventListener('mousedown', function(e) {
    _rememberBodyEditorSelection();
    if (e.target.closest('button.format-btn')) e.preventDefault();
  });
  const releaseRecordAnchor = () => { if (_bodyEditorRecordSession) _bodyEditorRecordSession.openingAnchor = null; };
  editor.addEventListener('pointerdown', releaseRecordAnchor);
  editor.addEventListener('keydown', releaseRecordAnchor);
  $('content-editor-wrapper')?.addEventListener('pointerdown', releaseRecordAnchor);
  $('content-editor-wrapper')?.addEventListener('wheel', releaseRecordAnchor, {passive:true});
  $('content-editor-wrapper')?.addEventListener('touchstart', releaseRecordAnchor, {passive:true});
  editor.addEventListener('pointerup', _rememberBodyEditorSelection);
  editor.addEventListener('mouseup', _rememberBodyEditorSelection);
  editor.addEventListener('keyup', _rememberBodyEditorSelection);
  editor.addEventListener('beforeinput', _rememberBodyEditorSelection);
  editor.addEventListener('input', _onBodyEditorInput);
  editor.addEventListener('compositionstart', () => { _bodyEditorComposing = true; });
  editor.addEventListener('compositionend', () => {
    _bodyEditorComposing = false;
    _normalizeBodyEditorLists();
    _scheduleBodyEditorPagination();
  });
  editor.addEventListener('blur', () => _scheduleBodyEditorPagination(0));
  editor.addEventListener('load', () => _scheduleBodyEditorPagination(0), true);
  if (typeof ResizeObserver !== 'undefined') {
    let previousWidth = editor.getBoundingClientRect().width;
    const observer = new ResizeObserver(entries => {
      const width = entries[0]?.contentRect.width;
      if (Math.abs(width - previousWidth) > .5) {
        previousWidth = width; _scheduleBodyEditorPagination(0);
      }
    });
    observer.observe(editor);
  }
  document.fonts?.addEventListener('loadingdone', () => _scheduleBodyEditorPagination(0));
  editor.addEventListener('paste', _handleBodyEditorPaste);
  editor.addEventListener('copy', _rememberBodyEditorSelection);
  editor.addEventListener('cut', () => window.setTimeout(_onBodyEditorInput, 0));
  document.addEventListener('selectionchange', () => {
    _rememberBodyEditorSelection();
    _updateBodyEditorToolbarState();
  });
  document.addEventListener('keydown', _handleBodyEditorKeydown, true);
  editor.addEventListener('mouseup', _handleBodyEditorSelectionMouseup);
  editor.closest('.body-editor-page')?.addEventListener('mousedown', _guardBodyEditorMarginClick);
  editor.addEventListener('mousedown', event => {
    if (!event.metaKey && !event.ctrlKey && !event.target.closest('.body-editor-multi-selection')) _clearBodyEditorMultiSelections();
  });
  $('content-editor-wrapper')?.addEventListener('scroll', () => _hideBodyEditorSelectionMenu(), { passive: true });
}

function _bodyEditorPasteRange(editor) {
  const selection = window.getSelection();
  if (selection?.rangeCount) {
    const selected = selection.getRangeAt(0);
    if (editor.contains(selected.commonAncestorContainer)) return selected.cloneRange();
  }
  const range = document.createRange();
  range.selectNodeContents(editor);
  range.collapse(false);
  return range;
}

function _bodyEditorClipboardImageName(file, index) {
  const extension = {
    'image/png': 'png', 'image/jpeg': 'jpg',
    'image/webp': 'webp', 'image/gif': 'gif',
  }[file.type] || 'png';
  return file.name || `clipboard-${Date.now()}-${index + 1}.${extension}`;
}

function _uploadBodyEditorClipboardImage(file, image, index) {
  const articleId = Number(_bodyEditorArticleId || 0);
  const form = new FormData();
  form.append('file', file, _bodyEditorClipboardImageName(file, index));
  let uploadPromise;
  uploadPromise = apiFetch(`/api/articles/${articleId}/images`, {
    method: 'POST', body: form, timeoutMs: 45000,
  }).then(result => {
    if (!result?.url) throw new Error('图片上传结果无效');
    image.src = result.url;
    image.setAttribute('data-original', result.url);
    image.alt = file.name || '正文图片';
    image.classList.remove('body-editor-pasted-image-uploading');
    image.removeAttribute('data-uploading');
    _onBodyEditorInput();
    return true;
  }).catch(error => {
    image.remove();
    showToast(`图片粘贴失败：${error.message || '请重试'}`, 'error');
    _onBodyEditorInput();
    return false;
  }).finally(() => {
    URL.revokeObjectURL(image.dataset.previewUrl || '');
    delete image.dataset.previewUrl;
    _bodyEditorImageUploads.delete(uploadPromise);
    if (!_bodyEditorImageUploads.size && _bodyEditorDirty) {
      _updateBodyEditorSaveState('有未保存的更改', 'dirty');
    }
  });
  _bodyEditorImageUploads.add(uploadPromise);
}

function _handleBodyEditorPaste(event) {
  const editor = $('body-editor');
  const files = Array.from(event.clipboardData?.items || [])
    .filter(item => item.kind === 'file' && /^image\//i.test(item.type || ''))
    .map(item => item.getAsFile())
    .filter(Boolean);
  if (!editor || !files.length) {
    window.setTimeout(_onBodyEditorInput, 0);
    return;
  }

  event.preventDefault();
  if (_bodyEditorRecordSession) { showToast('请通过案件记录的添加文件功能保存图片'); return; }
  const accepted = files.filter(file => {
    if (file.size <= 12 * 1024 * 1024) return true;
    showToast('单张图片不能超过 12 MB', 'error');
    return false;
  });
  if (!accepted.length) return;

  const range = _bodyEditorPasteRange(editor);
  range.deleteContents();
  const fragment = document.createDocumentFragment();
  const images = accepted.map((file, index) => {
    const previewUrl = URL.createObjectURL(file);
    const image = document.createElement('img');
    image.src = previewUrl;
    image.alt = '图片上传中';
    image.className = 'body-editor-pasted-image body-editor-pasted-image-uploading';
    image.dataset.uploading = 'true';
    image.dataset.previewUrl = previewUrl;
    fragment.appendChild(image);
    if (index < accepted.length - 1) fragment.appendChild(document.createElement('br'));
    return image;
  });
  range.insertNode(fragment);
  const lastImage = images[images.length - 1];
  const selection = window.getSelection();
  const caret = document.createRange();
  caret.setStartAfter(lastImage);
  caret.collapse(true);
  selection.removeAllRanges();
  selection.addRange(caret);
  _bodyEditorSavedRange = caret.cloneRange();
  _onBodyEditorInput();
  _updateBodyEditorSaveState(`正在上传 ${accepted.length} 张图片…`, 'dirty');
  images.forEach((image, index) => _uploadBodyEditorClipboardImage(accepted[index], image, index));
}

function closeEditBodyModal(force = false) {
  if (_bodyEditorSaving && !force) { showToast('正文正在保存，请稍候'); return; }
  // Word owns its discard decision. An outer close must never commit or discard
  // the HTML used to measure the original document in place of the live draft.
  const returnContext = _bodyEditorReturnContext;
  if (returnContext?.word?.hasChanges()) { showToast('请先保存文章，或在 Word 编辑器中关闭并放弃修改。'); return; }
  returnContext?.word?.dispose();
  window.clearTimeout(_bodyEditorDraftTimer);
  window.clearTimeout(_bodyEditorPaginationTimer);
  cancelAnimationFrame(_bodyEditorPaginationFrame);
  _bodyEditorComposing = false;
  const editorAnchor = _bodyEditorRecordSession
    ? _captureBodyEditorScrollAnchor($('body-editor'), $('content-editor-wrapper')) : returnContext?.openAnchor;
  _bodyEditorSavedRange = null;
  _bodyEditorActiveBlock = null;
  _deactivateFormatPainter();
  closeBodyEditorNoteComposer(); _hideBodyEditorSelectionMenu();
  $('edit-body-modal').classList.remove('open');
  _bodyEditorSessions.delete(Number(_bodyEditorArticleId));
  _bodyEditorReturnContext = null;
  const recordSession = _bodyEditorRecordSession;
  _bodyEditorRecordSession = null;
  modalRecordCleanup(recordSession, editorAnchor);
  _restoreReadingToClosingEditorPosition(returnContext, editorAnchor);
  if (returnContext?.opener?.isConnected) returnContext.opener.focus({preventScroll:true});
}

function _getBodyEditorDraftKey() {
  if (_bodyEditorRecordSession) return `legal_kb_record_draft_${_bodyEditorRecordSession.key}`;
  return `legal_kb_body_draft_${_bodyEditorArticleId || 'unknown'}`;
}

function _restoreBodyEditorSelection() {
  const editor = $('body-editor');
  if (!editor) return false;
  let range = _bodyEditorSavedRange;
  if (!range?.commonAncestorContainer?.isConnected || !editor.contains(range.commonAncestorContainer)) {
    if (!_bodyEditorActiveBlock?.isConnected || !editor.contains(_bodyEditorActiveBlock)) return false;
    range = document.createRange();
    range.selectNodeContents(_bodyEditorActiveBlock);
    range.collapse(true);
  }
  try {
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    _bodyEditorSavedRange = range.cloneRange();
    return true;
  } catch (_) { return false; }
}

function _bodyEditorBlockFromNode(node) {
  const editor = $('body-editor');
  if (!editor || !node) return null;
  const element = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
  const block = element?.closest?.('p,div,li,h1,h2,h3,h4,blockquote');
  return block && block !== editor && editor.contains(block) ? block : null;
}

// 选区有时只落在旧正文的裸文本或内嵌格式节点中。格式刷不能因此
// 丢失段落语义，尤其不能把列表项目退化为仅带缩进的普通文本。
function _bodyEditorBlocksForRange(range) {
  const editor = $('body-editor');
  if (!editor || !range) return [];
  const selector = 'p,div,li,h1,h2,h3,h4,blockquote';
  const blocks = Array.from(editor.querySelectorAll(selector)).filter(block => {
    try { return range.intersectsNode(block); } catch (_) { return false; }
  });
  if (blocks.length) return blocks;

  const fallback = _bodyEditorBlockFromNode(range.startContainer)
    || _bodyEditorBlockFromNode(range.endContainer)
    || _bodyEditorActiveBlock;
  return fallback?.isConnected && editor.contains(fallback) ? [fallback] : [];
}

function _rememberBodyEditorSelection() {
  const editor = $('body-editor');
  const selection = window.getSelection();
  if (!editor || !selection?.rangeCount) return false;
  const range = selection.getRangeAt(0);
  if (!range.commonAncestorContainer?.isConnected || !editor.contains(range.commonAncestorContainer)) return false;
  _bodyEditorSavedRange = range.cloneRange();
  _bodyEditorActiveBlock = _bodyEditorBlockFromNode(range.startContainer)
    || _bodyEditorBlockFromNode(range.endContainer)
    || _bodyEditorActiveBlock;
  return true;
}

function _updateBodyEditorSaveState(text, mode = 'dirty') {
  if (_bodyEditorRecordSession && mode === 'dirty') text = '格式修改尚未应用';
  const el = $('body-editor-save-state');
  if (!el) return;
  el.classList.remove('saved', 'dirty');
  el.classList.add(mode);
  el.lastChild.textContent = text;
}

function _scheduleBodyEditorPagination(delay = 420) {
  window.clearTimeout(_bodyEditorPaginationTimer);
  _bodyEditorPaginationTimer = window.setTimeout(() => {
    if (!$('edit-body-modal')?.classList.contains('open')) return;
    // 分页会在 contenteditable 内增删分页占位元素。输入过程中立即执行会让
    // Chromium 丢失或重置插入点，表现为每输入一个字符便跳到下一行。
    _updateBodyEditorPagination();
  }, delay);
}

function _onBodyEditorInput(event) {
  if (!$('edit-body-modal')?.classList.contains('open')) return;
  _bodyEditorEditRevision += 1;
  // 输入法组合期间不要改写编辑器的 DOM；候选词尚未提交时改写 DOM 会破坏
  // 组合文本和光标位置。普通输入也仅更新列表标记，不创建新的列表项。
  if (!event?.isComposing) _normalizeBodyEditorLists();
  _bodyEditorDirty = _bodyEditorHasChanges();
  _updateBodyEditorSaveState(_bodyEditorDirty ? '正在保存本地草稿…' : '没有未保存的更改', _bodyEditorDirty ? 'dirty' : 'saved');
  updateBodyEditorMetrics();
  if (!event?.isComposing) _scheduleBodyEditorPagination();
  window.clearTimeout(_bodyEditorDraftTimer);
  _bodyEditorDraftTimer = window.setTimeout(() => {
    updateBodyEditorOutline();
    if (!_bodyEditorDirty || _bodyEditorRecordSession) return;
    try {
      localStorage.setItem(_getBodyEditorDraftKey(), JSON.stringify({ html: _bodyEditorContentHtml(), baseContent: _bodyEditorServerContent, margins: _bodyEditorMargins, savedAt: Date.now() }));
      _updateBodyEditorSaveState('草稿已保存在本机', 'dirty');
    } catch (_) {
      _updateBodyEditorSaveState('本地草稿保存失败', 'dirty');
    }
  }, 650);
}

function updateBodyEditorMetrics() {
  const text = ($('body-editor')?.innerText || '').replace(/\s+/g, ' ').trim();
  const noSpace = text.replace(/\s/g, '');
  const latinWords = (text.match(/[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*/g) || []).length;
  const chineseChars = (text.match(/[\u3400-\u9fff]/g) || []).length;
  const words = chineseChars + latinWords;
  const readingMinutes = Math.max(1, Math.ceil(words / 350));
  if ($('body-editor-word-count')) $('body-editor-word-count').textContent = `${words.toLocaleString()} 字`;
  if ($('body-editor-char-count')) $('body-editor-char-count').textContent = `${noSpace.length.toLocaleString()} 字符`;
  if ($('body-editor-reading-time')) $('body-editor-reading-time').textContent = `约 ${readingMinutes} 分钟阅读`;
}

function _bodyEditorHeadings(editor) {
  const headings = [];
  for (const node of editor.querySelectorAll(
    '.body-web-import, h1, h2, h3, h4, h5, h6, p.body-heading, p.body-heading-secondary, p.body-label-heading'
  )) {
    if (node.parentElement.closest('.body-web-import,.body-web-toc,.body-web-toc-entry,.body-web-toc-label')) continue;
    if (node.matches('.body-web-import')) {
      for (const entry of webOutlineEntries(node)) headings.push(entry);
      continue;
    }
    const text = node.textContent.trim();
    if (!text || node.matches('.body-web-toc,.body-web-toc-entry,.body-web-toc-label')) continue;
    const level = node.tagName === 'P' ? (node.classList.contains('body-heading') ? 1 : 2) : Number(node.tagName.slice(1));
    headings.push({ node, text, level });
  }
  return headings;
}

function updateBodyEditorOutline() {
  const editor = $('body-editor');
  const list = $('body-editor-outline-list');
  if (!editor || !list) return;
  const headings = _bodyEditorHeadings(editor);
  $('body-editor-heading-count').textContent = headings.length + ' 个标题';
  // 把定位目标留在导航按钮上。给正文写入临时序号会误触发草稿变更并污染导出。
  const fragment = document.createDocumentFragment();
  for (const { node, text, level } of headings) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'body-editor-outline-link';
    button.dataset.level = level;
    button.textContent = text;
    button.onclick = () => scrollToBodyEditorHeading(node);
    fragment.append(button);
  }
  if (!headings.length) {
    const empty = document.createElement('div');
    empty.className = 'body-editor-outline-empty';
    empty.textContent = '添加标题后，将在这里生成大纲';
    fragment.append(empty);
  }
  list.replaceChildren(fragment);
}

function scrollToBodyEditorHeading(heading) {
  const host = $('content-editor-wrapper');
  if (!host?.contains(heading)) return;
  // 一个段落可能包含多行标题。只移动正文视口，不改变当前选区或滚动外层页面。
  const range = document.createRange();
  range.selectNodeContents(heading);
  const rect = range.getClientRects()[0];
  if (!rect) return;
  host.scrollTo({
    top: host.scrollTop + rect.top - host.getBoundingClientRect().top - host.clientHeight / 3,
    behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
  });
  if (window.innerWidth <= 760) toggleBodyEditorOutline();
}

function syncBodyEditorViewButtons() {
  const modal = document.querySelector('#edit-body-modal .body-editor-modal');
  const focused = modal.classList.contains('focus-mode');
  const expanded = !focused && !modal.classList.contains('outline-hidden');
  const outline = $('body-editor-outline-toggle');
  const focus = $('body-editor-focus-toggle');
  outline.classList.toggle('active', expanded);
  outline.setAttribute('aria-expanded', String(expanded));
  focus.classList.toggle('active', focused);
  focus.setAttribute('aria-pressed', String(focused));
}

function toggleBodyEditorOutline() {
  const modal = document.querySelector('#edit-body-modal .body-editor-modal');
  if (!modal) return;
  if (modal.classList.contains('focus-mode')) modal.classList.remove('focus-mode', 'outline-hidden');
  else modal.classList.toggle('outline-hidden');
  syncBodyEditorViewButtons();
}

function toggleBodyEditorFocusMode() {
  const modal = document.querySelector('#edit-body-modal .body-editor-modal');
  if (!modal) return;
  modal.classList.toggle('focus-mode');
  syncBodyEditorViewButtons();
}

function toggleBodyEditorShortcuts() {
  const panel = $('body-editor-shortcuts');
  if (panel) panel.hidden = !panel.hidden;
}

function _updateBodyEditorToolbarState() {
  if (!$('edit-body-modal')?.classList.contains('open')) return;
  const selection = window.getSelection();
  if (!selection?.rangeCount || !$('body-editor')?.contains(selection.anchorNode)) return;
  ['bold', 'italic', 'underline', 'strikeThrough'].forEach(command => {
    const id = command === 'strikeThrough' ? 'fmt-strike' : `fmt-${command}`;
    $(id)?.classList.toggle('format-btn-active', document.queryCommandState(command));
  });
  const rawBlock = String(document.queryCommandValue('formatBlock') || 'p').toLowerCase().replace(/[<>]/g, '');
  const heading = $('heading-select');
  if (heading) heading.value = ['h1', 'h2', 'h3', 'h4', 'blockquote'].includes(rawBlock) ? rawBlock : 'p';
}

const BODY_EDITOR_LIST_MAX_LEVEL = 6;
let _bodyEditorListSeriesSeed = 0;

function _newBodyEditorListSeries() {
  _bodyEditorListSeriesSeed += 1;
  return `legal-${Date.now().toString(36)}-${_bodyEditorListSeriesSeed.toString(36)}`;
}

function _bodyEditorChineseNumber(value) {
  const number = Math.max(1, Math.floor(Number(value) || 1));
  const digits = ['零', '一', '二', '三', '四', '五', '六', '七', '八', '九'];
  if (number < 10) return digits[number];
  if (number < 20) return `十${number % 10 ? digits[number % 10] : ''}`;
  if (number < 100) return `${digits[Math.floor(number / 10)]}十${number % 10 ? digits[number % 10] : ''}`;
  return String(number);
}

function _bodyEditorAlphaNumber(value, lower = false) {
  let number = Math.max(1, Math.floor(Number(value) || 1));
  let label = '';
  while (number > 0) {
    number -= 1;
    label = String.fromCharCode(65 + (number % 26)) + label;
    number = Math.floor(number / 26);
  }
  return lower ? label.toLowerCase() : label;
}

function _refreshBodyEditorOrderedListLabels() {
  const editor = $('body-editor');
  if (!editor) return;
  const seriesCounters = new Map();
  editor.querySelectorAll('ol.legal-outline-list').forEach(list => {
    const series = list.dataset.listSeries || _newBodyEditorListSeries();
    list.dataset.listSeries = series;
    const counters = seriesCounters.get(series) || [0, 0, 0, 0, 0, 0];
    Array.from(list.children).filter(child => child.tagName === 'LI').forEach(item => {
      const level = _bodyEditorListLevel(item);
      counters[level - 1] += 1;
      for (let index = level; index < counters.length; index += 1) counters[index] = 0;
      const number = counters[level - 1];
      item.dataset.listLabel = [
        `${_bodyEditorChineseNumber(number)}、`,
        `（${_bodyEditorChineseNumber(number)}）`,
        `${number}.`,
        `（${number}）`,
        `${_bodyEditorAlphaNumber(number)}.`,
        `${_bodyEditorAlphaNumber(number, true)}.`,
      ][level - 1];
    });
    seriesCounters.set(series, counters);
  });
}

function _bodyEditorListLevel(item) {
  const value = Number(item?.dataset?.listLevel || 1);
  return Math.max(1, Math.min(BODY_EDITOR_LIST_MAX_LEVEL, Number.isFinite(value) ? Math.round(value) : 1));
}

function _normalizeBodyEditorLists() {
  const editor = $('body-editor');
  if (!editor) return;
  editor.querySelectorAll('ol:not(.body-web-native-list), ul:not(.body-web-native-list)').forEach(list => {
    list.classList.add('legal-outline-list');
    if (!list.dataset.listSeries) list.dataset.listSeries = _newBodyEditorListSeries();
    // 修复旧版 execCommand 遗留的 <ol>文字</ol> / 混合直接子节点。
    // 所有列表正文必须位于 LI 中，否则光标无法识别为列表项。
    let repairItem = null;
    Array.from(list.childNodes).forEach(node => {
      if (node.nodeType === Node.ELEMENT_NODE && node.classList.contains('body-editor-page-break-spacer')) return;
      if (node.nodeType === Node.ELEMENT_NODE && node.tagName === 'LI') {
        repairItem = null;
        return;
      }
      if (node.nodeType === Node.TEXT_NODE && !node.textContent.trim()) {
        node.remove();
        return;
      }
      if (!repairItem) {
        repairItem = document.createElement('li');
        repairItem.dataset.listLevel = '1';
        list.insertBefore(repairItem, node);
      }
      repairItem.appendChild(node);
    });
    if (!list.querySelector(':scope > li')) {
      repairItem = document.createElement('li');
      repairItem.dataset.listLevel = '1';
      repairItem.appendChild(document.createElement('br'));
      list.appendChild(repairItem);
    }
    Array.from(list.children).filter(child => child.tagName === 'LI').forEach(item => {
      if (item.hasAttribute('data-list-level')) {
        item.dataset.listLevel = String(_bodyEditorListLevel(item));
        return;
      }
      const previous = item.previousElementSibling;
      if (previous?.tagName === 'LI' && previous.hasAttribute('data-list-level')) {
        item.dataset.listLevel = String(_bodyEditorListLevel(previous));
        return;
      }
      let depth = 1;
      let ancestor = list.parentElement?.closest('ol, ul');
      while (ancestor && editor.contains(ancestor)) {
        depth += 1;
        ancestor = ancestor.parentElement?.closest('ol, ul');
      }
      item.dataset.listLevel = String(Math.min(BODY_EDITOR_LIST_MAX_LEVEL, depth));
    });
  });
  _refreshBodyEditorOrderedListLabels();
}

function _selectedBodyEditorListItems() {
  const editor = $('body-editor');
  const selection = window.getSelection();
  if (!editor) return [];
  if (!selection?.rangeCount || !editor.contains(selection.anchorNode)) {
    const fallbackItem = _bodyEditorActiveBlock?.closest?.('li');
    return fallbackItem && fallbackItem.isConnected && editor.contains(fallbackItem) ? [fallbackItem] : [];
  }
  const range = selection.getRangeAt(0);
  if (range.collapsed) {
    const node = range.startContainer.nodeType === Node.ELEMENT_NODE
      ? range.startContainer
      : range.startContainer.parentElement;
    const item = node?.closest?.('li');
    return item && editor.contains(item) ? [item] : [];
  }
  return Array.from(editor.querySelectorAll('li')).filter(item => {
    try { return range.intersectsNode(item); } catch (_) { return false; }
  });
}

function _changeBodyEditorListLevel(delta) {
  const items = _selectedBodyEditorListItems();
  if (!items.length) return false;
  items.forEach(item => {
    item.dataset.listLevel = String(Math.max(
      1,
      Math.min(BODY_EDITOR_LIST_MAX_LEVEL, _bodyEditorListLevel(item) + delta),
    ));
  });
  _normalizeBodyEditorLists();
  _onBodyEditorInput();
  return true;
}

function _handleBodyEditorListEnter() {
  const editor = $('body-editor');
  const selection = window.getSelection();
  if (!editor || !selection?.rangeCount || !editor.contains(selection.anchorNode)) return false;
  const range = selection.getRangeAt(0);
  const item = _bodyEditorBlockFromNode(range.startContainer)?.closest?.('li');
  if (!item || !editor.contains(item) || !['OL', 'UL'].includes(item.parentElement?.tagName)) return false;

  if (!item.textContent.replace(/\u200b/g, '').trim()) {
    return _toggleBodyEditorList(item.parentElement.tagName.toLowerCase());
  }

  if (!range.collapsed) range.deleteContents();
  const tail = document.createRange();
  tail.setStart(range.startContainer, range.startOffset);
  tail.setEnd(item, item.childNodes.length);
  const trailingContent = tail.extractContents();
  const nextItem = document.createElement('li');
  nextItem.dataset.listLevel = String(_bodyEditorListLevel(item));
  nextItem.appendChild(trailingContent);
  if (!nextItem.childNodes.length || !nextItem.textContent.trim()) nextItem.appendChild(document.createElement('br'));
  item.after(nextItem);
  _placeBodyEditorCaret(nextItem);
  _bodyEditorActiveBlock = nextItem;
  _normalizeBodyEditorLists();
  _onBodyEditorInput();
  return true;
}

function _restoreBodyEditorCaretMarker(marker) {
  const editor = $('body-editor');
  if (!editor || !marker?.parentNode) return;
  const parent = marker.parentNode;
  const offset = Array.prototype.indexOf.call(parent.childNodes, marker);
  marker.remove();
  const range = document.createRange();
  range.setStart(parent, Math.max(0, Math.min(offset, parent.childNodes.length)));
  range.collapse(true);
  const selection = window.getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
  _bodyEditorSavedRange = range.cloneRange();
  _bodyEditorActiveBlock = _bodyEditorBlockFromNode(parent);
  editor.focus({ preventScroll: true });
}

function _toggleBodyEditorList(listTag) {
  const editor = $('body-editor');
  if (!editor) return false;
  if (!_restoreBodyEditorSelection()) return false;
  const selection = window.getSelection();
  if (!selection?.rangeCount || !editor.contains(selection.getRangeAt(0).commonAncestorContainer)) return false;

  const tag = String(listTag || '').toLowerCase() === 'ul' ? 'ul' : 'ol';
  const sourceRange = selection.getRangeAt(0);
  const markerRange = sourceRange.cloneRange();
  markerRange.collapse(true);
  const marker = document.createElement('span');
  marker.dataset.bodyEditorCaretMarker = 'true';
  marker.setAttribute('aria-hidden', 'true');
  markerRange.insertNode(marker);

  const currentItem = marker.closest('li');
  if (currentItem) {
    const currentList = currentItem.parentElement;
    if (!currentList || !['OL', 'UL'].includes(currentList.tagName)) {
      marker.remove();
      return false;
    }

    if (currentList.tagName.toLowerCase() !== tag) {
      const replacement = document.createElement(tag);
      replacement.className = currentList.className;
      Array.from(currentList.attributes).forEach(attribute => {
        if (attribute.name !== 'class') replacement.setAttribute(attribute.name, attribute.value);
      });
      while (currentList.firstChild) replacement.appendChild(currentList.firstChild);
      currentList.replaceWith(replacement);
    } else {
      const trailingList = currentList.cloneNode(false);
      while (currentItem.nextSibling) trailingList.appendChild(currentItem.nextSibling);
      const paragraph = document.createElement('p');
      while (currentItem.firstChild) paragraph.appendChild(currentItem.firstChild);
      currentList.parentNode.insertBefore(paragraph, currentList.nextSibling);
      if (trailingList.children.length) paragraph.after(trailingList);
      currentItem.remove();
      if (!currentList.querySelector(':scope > li')) currentList.remove();
    }
  } else {
    const block = marker.closest('p, div, h1, h2, h3, h4, blockquote');
    if (!block || block === editor || !editor.contains(block)) {
      marker.remove();
      return false;
    }
    const list = document.createElement(tag);
    list.className = 'legal-outline-list';
    list.dataset.listSeries = _newBodyEditorListSeries();
    const item = document.createElement('li');
    item.dataset.listLevel = '1';
    while (block.firstChild) item.appendChild(block.firstChild);
    list.appendChild(item);
    block.replaceWith(list);
  }

  _normalizeBodyEditorLists();
  _restoreBodyEditorCaretMarker(marker);
  _onBodyEditorInput();
  _updateBodyEditorToolbarState();
  return true;
}

function _handleBodyEditorKeydown(event) {
  if (!$('edit-body-modal')?.classList.contains('open')) return;
  if (!_bodyEditorRecordSession) return;
  const mod = event.metaKey || event.ctrlKey;
  const key = String(event.key || '').toLowerCase();

  // 编辑正文时，系统剪贴板快捷键必须优先于整站快捷键。
  // 只阻止事件继续传播，不阻止浏览器执行复制、粘贴、剪切和全选的默认行为。
  if (mod && !event.shiftKey && !event.altKey && ['a', 'c', 'v', 'x'].includes(key)
      && $('body-editor')?.contains(event.target)) {
    const selection = window.getSelection();
    if (selection?.rangeCount && $('body-editor').contains(selection.getRangeAt(0).commonAncestorContainer)) {
      _bodyEditorSavedRange = selection.getRangeAt(0).cloneRange();
    }
    event.stopImmediatePropagation();
    return;
  }

  if (handleEditorTabSwitch(event)) return;

  if (event.key === 'Enter' && !mod && !event.altKey && !event.shiftKey
      && $('body-editor')?.contains(event.target)
      && _handleBodyEditorListEnter()) {
    event.preventDefault();
    event.stopImmediatePropagation();
    return;
  }

  if (key === 'tab' && !mod && !event.altKey
      && $('body-editor')?.contains(event.target)
      && _changeBodyEditorListLevel(event.shiftKey ? -1 : 1)) {
    event.preventDefault();
    event.stopImmediatePropagation();
    return;
  }

  if (event.key === 'Escape') {
    if (!$('body-editor-shortcuts')?.hidden) {
      event.preventDefault(); event.stopImmediatePropagation(); toggleBodyEditorShortcuts(); return;
    }
    event.preventDefault(); event.stopImmediatePropagation(); closeEditBodyModal(); return;
  }
  if (!mod) return;

  let handled = true;
  if (key === 's' && !event.shiftKey && !event.altKey) saveBody();
  else if (key === 'z' && !event.altKey) formatText(event.shiftKey ? 'redo' : 'undo');
  else if (key === 'y' && !event.shiftKey && !event.altKey) formatText('redo');
  else if (key === 'c' && event.shiftKey && !event.altKey) _copyBodyEditorFormat();
  else if (key === 'v' && event.shiftKey && !event.altKey) _pasteBodyEditorFormat();
  else if (key === 'x' && event.shiftKey && !event.altKey) formatText('strikeThrough');
  else if (key === '7' && event.shiftKey && !event.altKey) formatText('insertOrderedList');
  else if (key === '8' && event.shiftKey && !event.altKey) formatText('insertUnorderedList');
  else if (key === '\\' && !event.shiftKey && !event.altKey) formatText('removeFormat');
  else if (/^[0-4]$/.test(key) && event.altKey && !event.shiftKey) changeHeading(key === '0' ? 'p' : `h${key}`);
  else if (['b', 'i', 'u'].includes(key) && !event.shiftKey && !event.altKey) {
    formatText(({ b: 'bold', i: 'italic', u: 'underline' })[key]);
  } else handled = false;

  if (handled) {
    event.preventDefault();
    event.stopImmediatePropagation();
  }
}

function _captureBodyEditorFormat() {
  const editor = $('body-editor');
  const selection = window.getSelection();
  if (!editor || !selection?.rangeCount || !editor.contains(selection.anchorNode)) return null;
  let node = selection.getRangeAt(0).startContainer;
  if (node.nodeType === Node.TEXT_NODE) node = node.parentNode;
  const cs = window.getComputedStyle(node);
  const format = {
    fontWeight: cs.fontWeight,
    fontStyle: cs.fontStyle,
    textDecoration: cs.textDecorationLine || cs.textDecoration,
    fontSize: cs.fontSize,
    fontFamily: cs.fontFamily,
    color: cs.color,
    backgroundColor: cs.backgroundColor,
  };
  let blockNode = node;
  while (blockNode && blockNode !== editor) {
    if (blockNode.nodeType === Node.ELEMENT_NODE && ['P','DIV','LI','H1','H2','H3','H4','BLOCKQUOTE'].includes(blockNode.tagName)) {
      format.textIndent = blockNode.style.textIndent || '';
      format.paddingLeft = blockNode.style.paddingLeft || '';
      format.blockLineHeight = blockNode.style.lineHeight || '';
      format.textAlign = blockNode.style.textAlign || '';
      format.marginBottom = blockNode.style.marginBottom || '';
      if (blockNode.tagName === 'LI' && ['OL', 'UL'].includes(blockNode.parentElement?.tagName)) {
        format.listType = blockNode.parentElement.tagName.toLowerCase();
        format.listLevel = _bodyEditorListLevel(blockNode);
        format.listSeries = blockNode.parentElement.dataset.listSeries || _newBodyEditorListSeries();
        // 列表标记是格式的一部分。粘贴时不复用这个字面值，而是按同一
        // 系列重新计算，避免把“二、”错误地复制成另一个“二、”。
        format.listMarker = blockNode.dataset.listLabel || format.listType;
        blockNode.parentElement.dataset.listSeries = format.listSeries;
      }
      break;
    }
    blockNode = blockNode.parentNode;
  }
  return format;
}

function _copyBodyEditorFormat() {
  const format = _captureBodyEditorFormat();
  if (!format) { showToast('请先选中一段带格式的文字'); return; }
  _painterFormat = format;
  _painterActive = false;
  $('fmt-painter')?.classList.add('format-btn-active');
  showToast('格式已复制，可按 ⌘⇧V 应用');
}

function _pasteBodyEditorFormat() {
  if (!_painterFormat) { showToast('尚未复制格式，请先按 ⌘⇧C'); return; }
  _restoreBodyEditorSelection();
  const selection = window.getSelection();
  if (!selection?.rangeCount || selection.isCollapsed) { showToast('请选择要应用格式的文字'); return; }
  _painterActive = true;
  _applyPainterFormat();
}

function _deactivateFormatPainter(clearFormat = true) {
  _painterActive = false;
  if (clearFormat) _painterFormat = null;
  $('fmt-painter')?.classList.remove('format-btn-active');
  const editor = $('body-editor');
  if (editor) {
    editor.style.cursor = '';
    editor.removeEventListener('mouseup', _handleBodyEditorPainterMouseup);
  }
}

function formatText(command) {
  const editor = $('body-editor');
  if (!editor) return;

  const multi = Array.from(editor.querySelectorAll('.body-editor-multi-selection'));
  if (multi.length && ['bold', 'underline', 'italic', 'strikeThrough'].includes(command)) {
    multi.forEach(mark => {
      if (command === 'bold') mark.style.fontWeight = mark.style.fontWeight === 'bold' ? '' : 'bold';
      if (command === 'italic') mark.style.fontStyle = mark.style.fontStyle === 'italic' ? '' : 'italic';
      if (command === 'underline') mark.style.textDecoration = 'underline';
      if (command === 'strikeThrough') mark.style.textDecoration = 'line-through';
    });
    _onBodyEditorInput(); return;
  }

  if (command === 'insertOrderedList' || command === 'insertUnorderedList') {
    if (!_toggleBodyEditorList(command === 'insertOrderedList' ? 'ol' : 'ul')) {
      showToast('请先把光标放在需要设置列表的正文段落中');
    }
    return;
  }

  // 其余基础富文本格式继续交由浏览器编辑命令处理。
  _restoreBodyEditorSelection();
  document.execCommand(command, false, null);
  editor.focus();
  _onBodyEditorInput();
  _updateBodyEditorToolbarState();
}

function changeFontFamily(family) {
  if (!family) return;
  const editor = $('body-editor');
  const stacks = {
    '黑体': '"黑体", "SimHei", "Heiti SC", "STHeiti", sans-serif',
    '仿宋_GB2312': '"仿宋_GB2312", "FangSong_GB2312", "FangSong", "STFangsong", serif',
    '方正公文小标宋': '"方正公文小标宋", "FZXiaoBiaoSong-B05S", "Songti SC", serif',
    '楷体_GB2312': '"楷体_GB2312", "KaiTi_GB2312", "KaiTi", "STKaiti", serif',
  };
  const fontStack = stacks[family] || family;
  const multi = Array.from(editor.querySelectorAll('.body-editor-multi-selection'));
  if (multi.length) multi.forEach(mark => { mark.style.fontFamily = fontStack; });
  else {
    _restoreBodyEditorSelection();
    const selection = window.getSelection();
    if (selection?.rangeCount && !selection.isCollapsed && editor.contains(selection.anchorNode)) {
      const range = selection.getRangeAt(0);
      const span = document.createElement('span'); span.style.fontFamily = fontStack;
      try { range.surroundContents(span); } catch (_) { span.appendChild(range.extractContents()); range.insertNode(span); }
      const updated = document.createRange(); updated.selectNodeContents(span);
      selection.removeAllRanges(); selection.addRange(updated); _bodyEditorSavedRange = updated.cloneRange();
    } else {
      document.execCommand('fontName', false, family);
    }
  }
  editor.focus(); _onBodyEditorInput();
}

function changeFontSize(size) {
  const editor = $('body-editor');
  _restoreBodyEditorSelection();
  document.execCommand('fontSize', false, '7');
  const fontElements = editor.getElementsByTagName('font');
  for (let i = 0; i < fontElements.length; i++) {
    if (fontElements[i].size === '7') {
      fontElements[i].removeAttribute('size');
      fontElements[i].style.fontSize = size;
    }
  }
  editor.focus();
  _onBodyEditorInput();
}

function changeTextColor(color) {
  const multi = Array.from($('body-editor')?.querySelectorAll('.body-editor-multi-selection') || []);
  if (multi.length) {
    multi.forEach(mark => { mark.style.color = color; }); _onBodyEditorInput(); return;
  }
  _restoreBodyEditorSelection();
  document.execCommand('foreColor', false, color);
  $('body-editor').focus();
  _onBodyEditorInput();
}

function changeTextBgColor(color) {
  _restoreBodyEditorSelection();
  document.execCommand('hiliteColor', false, color);
  $('body-editor').focus();
  _onBodyEditorInput();
}

/* 标题级别切换 */
function changeHeading(tag) {
  const editor = $('body-editor');
  if (!editor) return;
  const multi = Array.from(editor.querySelectorAll('.body-editor-multi-selection'));
  if (multi.length) {
    const blocks = new Set();
    multi.forEach(mark => { const block = mark.closest('p,div,li,h1,h2,h3,h4,blockquote'); if (block) blocks.add(block); });
    blocks.forEach(block => {
      const replacement = document.createElement(tag === 'p' ? 'p' : tag);
      Array.from(block.attributes).forEach(attr => replacement.setAttribute(attr.name, attr.value));
      replacement.innerHTML = block.innerHTML; block.replaceWith(replacement);
    });
    _onBodyEditorInput(); updateBodyEditorOutline(); return;
  }
  _restoreBodyEditorSelection();
  if (tag === 'p') {
    document.execCommand('formatBlock', false, 'p');
  } else {
    document.execCommand('formatBlock', false, tag);
  }
  editor.focus();
  _onBodyEditorInput();
  updateBodyEditorOutline();
}

function changeParagraphSpacing(value) {
  const editor = $('body-editor');
  if (!editor) return;
  const selection = window.getSelection();
  const ranges = selection?.rangeCount ? [selection.getRangeAt(0)] : [];
  const blocks = Array.from(editor.querySelectorAll('p,div,li,h1,h2,h3,h4,blockquote')).filter(block =>
    ranges.some(range => { try { return range.intersectsNode(block); } catch (_) { return false; } })
    || block.querySelector('.body-editor-multi-selection'));
  (blocks.length ? blocks : Array.from(editor.children)).forEach(block => { block.style.marginBottom = `${Number(value) || 0}em`; });
  editor.focus(); _onBodyEditorInput();
}

function applyIndentValue(value) {
  const amount = Math.max(0, Math.min(12, Number(value) || 0));
  const editor = $('body-editor');
  if (!editor) return;
  _restoreBodyEditorSelection();
  const selection = window.getSelection();
  const range = selection?.rangeCount ? selection.getRangeAt(0) : null;
  let blocks = Array.from(editor.querySelectorAll('p,div,li,h1,h2,h3,h4,blockquote')).filter(block => {
    if (block.querySelector('.body-editor-multi-selection')) return true;
    if (!range) return false;
    try { return range.intersectsNode(block); } catch (_) { return false; }
  });
  if (!blocks.length && range) {
    let block = range.startContainer.nodeType === Node.ELEMENT_NODE ? range.startContainer : range.startContainer.parentElement;
    block = block?.closest?.('p,div,li,h1,h2,h3,h4,blockquote');
    if (block && editor.contains(block)) blocks = [block];
  }
  (blocks.length ? blocks : Array.from(editor.children)).forEach(block => {
    block.style.textIndent = `${amount}em`; block.style.paddingLeft = '';
  });
  editor.focus(); _onBodyEditorInput();
}

// Refresh the original HTML and conflict baseline only after save succeeds.
function _setBodyEditorWordContent({html, title, margins}) {
  $('body-editor').innerHTML = sanitizeBodyHtml(html);
  $('body-editor-document-title').value = title;
  _bodyEditorMargins = { ...margins };
  _bodyEditorSavedRange = _bodyEditorActiveBlock = null;
  _normalizeBodyEditorLists();
}

function _articleWordContext(tab) {
  const context = _bodyEditorReturnContext?.tabId === tab.id
    ? _bodyEditorReturnContext : _bodyEditorSessions.get(Number(tab.data?.articleId))?.context;
  return context?.type === 'tab' && context.tabId === tab.id ? context : null;
}

// Older notes may only contain a quotation. Use the reader's actual marks
// to distinguish repeats, without writing derived offsets back to the note.
async function _articleWordNotes(id, context) {
  const notes = await apiFetch('/api/notes/' + id);
  if (context.type !== 'tab' && Number(currentArticleId) !== id) return notes;
  const {root: body} = _resolveBodyEditorReadingSurface(context);
  if (!body || !notes.length) return notes;
  const starts = new Map();
  for (const span of body.querySelectorAll('.note-anchor[data-note-id]')) {
    if (!starts.has(span.dataset.noteId)) starts.set(span.dataset.noteId, span);
  }
  let locator;
  return notes.map(note => {
    const anchor = note.selection_anchor;
    const span = starts.get(String(note.id));
    if (!span || anchor?.prefix || anchor?.suffix || anchor?.word_comment) return note;
    const quote = normalizeNoteLocatorText(anchor?.quote || note.selected_text);
    if (!quote) return note;
    locator ??= buildNoteTextLocator(body);
    const start = noteBoundaryOffset(locator, span, 0);
    const end = start + quote.length;
    const text = locator.normalized;
    if (text.slice(start, end) !== quote) return note;
    return {...note, selection_anchor: {...anchor, version: 1, start, end, quote,
      prefix: text.slice(Math.max(0, start - 64), start), suffix: text.slice(end, end + 64)}};
  });
}

async function restoreDetailEditor({articleId, tabId, position}) {
  try {
    await openDetail(articleId);
    if (tabState.activeTabId !== tabId || state.currentArticle?.id !== articleId ||
        !$('detail-modal').classList.contains('open')) return;
    const context = _createBodyEditorReturnContext('detail', tabId, articleId);
    await enableEditBody(state.currentArticle, {...context, reloadPosition:position});
  } catch (error) {
    showToast('未能恢复文章编辑。' + error.message, 'warning');
  }
}

async function openArticleWordEditor() {
  const id = Number(_bodyEditorArticleId);
  const context = _bodyEditorReturnContext;
  const current = () => id && context && !_bodyEditorRecordSession && !_bodyEditorSaving
    && id === Number(_bodyEditorArticleId) && context === _bodyEditorReturnContext
    && $('edit-body-modal').classList.contains('open');
  if (!current() || context.word) return;
  const failed = message => {
    if (current()) closeEditBodyModal(true);
    else if (_bodyEditorSessions.get(id)?.context === context) _bodyEditorSessions.delete(id);
    else return;
    showToast(message, 'error');
  };
  document.querySelector('#edit-body-modal .article-word-loading button').focus({preventScroll:true});
  try {
    const [{openEditor}, layout] = await Promise.all([import('/static/document-editor-host.js'), context.layout]);
    if (!current() || context.word) return;
    if (layout?.margins) {
      _bodyEditorInitialMargins = { ...layout.margins };
      if (!_bodyEditorDirty) _bodyEditorMargins = { ...layout.margins };
    }
    if (!layout) throw Error('无法读取文档版式，请稍后重新打开，原文未变更。');
    const {html, styles, imageSources} = _articleWordSource();
    const title = $('body-editor-document-title').value;
    const margins = { ..._bodyEditorMargins };
    let revision = _bodyEditorEditRevision;
    // A title-only save must not rewrite the original article as reader HTML.
    let lastBody = !_bodyEditorDirty && _bodyEditorServerContent?.trim() ? html : null;
    context.word = openEditor({
      reloadPosition: context.reloadPosition,
      article: {
        id, title, html, styles, imageSources, margins, dirty: _bodyEditorDirty,
        package: !_bodyEditorDirty && layout.word_package, native: layout.word_native,
        revision: layout.word_revision,
        notes: () => _articleWordNotes(id, context),
        async createNote(note) {
          const form = new FormData();
          form.append('article_id', id);
          form.append('content', note.content);
          form.append('selected_text', note.selected_text || '');
          form.append('selection_anchor', JSON.stringify(note.selection_anchor || {}));
          await apiFetch('/api/notes', {method:'POST', body:form});
          context.notesChanged = true;
        },
        async editNote(noteId, content) {
          await apiFetch('/api/notes/' + noteId, {method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify({content})});
          context.notesChanged = true;
        },
        async save(word) {
          if (!current() || revision !== _bodyEditorEditRevision) {
            throw Error('文章编辑状态已变化，请先导出 DOCX 保留修改。');
          }
          word.baseWordRevision = this.revision;
          if (!await saveBody({closeAfter: false, word, keepBody: word.html === lastBody})) throw Error('正文未保存，请稍后重试。');
          if (!current()) throw Error('文章已关闭，请重新打开检查保存结果。');
          revision = _bodyEditorEditRevision;
          this.revision = word.savedWordRevision;
          lastBody = word.html;
          return _bodyEditorInitialTitle;
        },
        onKeydown: context.type === 'tab' ? handleEditorTabSwitch : null,
        disposed() {
          delete context.word;
          if (context.notesChanged) {
            if (context.type === 'tab') loadNotesForTab(context.tabId, id);
            else if (Number(currentArticleId) === id) loadNotes(id);
          }
        },
        close() { if (current()) closeEditBodyModal(true); },
      },
      onError: failed,
    });
    if (!context.word) throw Error('未能打开文章编辑器，请关闭其他编辑窗口后重试。');
    return true;
  } catch (error) {
    failed(error.message || '未能打开 Word 编辑器，请稍后重试。');
    return false;
  }
}

// Read computed values from the live page exactly once. Pair the nodes *before*
// removing spacers and reader-only elements, then send styles separately so
// theme colors and measured dimensions never become the article's source HTML.
function _articleWordSource() {
  const editor = $('body-editor');
  const copy = document.createElement('template');
  const clone = copy.content.ownerDocument.importNode(editor, true);
  const live = editor.querySelectorAll('*');
  const source = new WeakMap();
  clone.querySelectorAll('*').forEach((node, index) => source.set(node, live[index]));
  clone.querySelectorAll('.body-editor-page-break-spacer').forEach(node => node.remove());
  while (clone.firstChild) copy.content.appendChild(clone.firstChild);
  sanitizeBodyTemplate(copy, true);
  // The reader restores its click-to-zoom handler when rendering saved HTML.
  copy.content.querySelectorAll('img[onclick]').forEach(img => img.removeAttribute('onclick'));

  const levels = new Map(_bodyEditorHeadings(editor).map(({node, level}) => [node, level]));
  const base = getComputedStyle(editor);
  const measure = el => {
    if (!el) return null;
    const css = el === editor ? base : getComputedStyle(el);
    const style = {
      tag: el.localName, outline: levels.get(el), color: css.color, fontFamily: css.fontFamily,
      fontWeight: css.fontWeight, fontSize: css.fontSize, fontStyle: css.fontStyle,
      textDecorationLine: css.textDecorationLine, letterSpacing: css.letterSpacing,
      backgroundColor: css.backgroundColor,
    };
    if (el === editor || el.matches('p,h1,h2,h3,h4,h5,h6,li,pre,blockquote,figcaption,dt,dd,td,th')) {
      Object.assign(style, {
        textIndent: css.textIndent, textAlign: css.textAlign, lineHeight: css.lineHeight,
        marginTop: css.marginTop, marginBottom: css.marginBottom,
        marginLeft: css.marginLeft, marginRight: css.marginRight,
        paddingLeft: css.paddingLeft, paddingRight: css.paddingRight,
      });
    }
    return style;
  };
  const nodes = Array.from(copy.content.querySelectorAll('*'), node => measure(source.get(node)));
  // Keep decoded pictures from this article available even when its web
  // connection has dropped. The hidden editor also covers restored drafts.
  const imageSources = new Map();
  const {root} = _resolveBodyEditorReadingSurface(_bodyEditorReturnContext);
  for (const view of [editor, root]) {
    for (const img of view?.querySelectorAll('img[src]') || []) {
      const src = img.getAttribute('src');
      if (!src || src.startsWith('data:')) continue;
      if (!imageSources.has(src) || img.naturalWidth) imageSources.set(src, {url: getProxyImageUrl(src), img});
    }
  }
  return {html: copy.innerHTML.trim() || '<p><br></p>', styles: {base: measure(editor), nodes}, imageSources};
}
