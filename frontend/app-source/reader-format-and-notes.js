
/* ─────────────────────────────────────────────
   阅读态正文：选区快捷格式
───────────────────────────────────────────── */
let _readerSelectionContext = null;
let _readerFormatSaving = false;
// 只允许同一阅读视图撤销格式。关闭或休眠后由正文节点一起释放整篇 HTML。
const _readerFormatHistory = new WeakMap();

function _getReaderSelectionMenu() {
  let menu = $('reader-selection-menu');
  if (menu) return menu;
  menu = document.createElement('div');
  menu.id = 'reader-selection-menu';
  menu.className = 'reader-selection-menu';
  menu.hidden = true;
  menu.setAttribute('role', 'toolbar');
  menu.setAttribute('aria-label', '选中文字操作');
  menu.innerHTML = `
    <button type="button" data-reader-format="bold" title="加粗"><strong>B</strong></button>
    <button type="button" data-reader-format="highlight" title="高亮显示"><span class="reader-format-highlight">H</span></button>
    <button type="button" data-reader-format="red" title="标红"><span class="reader-format-red">A</span></button>
    <button type="button" data-reader-format="underline" title="加下划线"><u>U</u></button>
    <button type="button" data-reader-format="italic" title="倾斜"><em>I</em></button>
    <button type="button" class="aq-ask" hidden title="针对选文提问">问 AI</button>`;
  // 防止点击工具栏让浏览器清空阅读区的原始选区。
  menu.addEventListener('pointerdown', event => event.preventDefault());
  menu.addEventListener('click', event => {
    if (event.target.closest('.aq-ask')) {
      const ask = articleSelectionAction(_readerSelectionContext?.root);
      _hideReaderSelectionMenu();
      ask?.();
      return;
    }
    const button = event.target.closest('[data-reader-format]');
    if (button) _applyReaderSelectionFormat(button.dataset.readerFormat);
  });
  document.body.appendChild(menu);
  return menu;
}

function _hideReaderSelectionMenu() {
  _readerSelectionContext = null;
  const menu = $('reader-selection-menu');
  if (menu) menu.hidden = true;
}

function _readerSelectionHasColor(value, expected, property) {
  if (!value || String(value).toLowerCase() === 'transparent') return false;
  const probe = document.createElement('span');
  probe.style[property] = value;
  document.body.appendChild(probe);
  const actual = getComputedStyle(probe)[property];
  probe.style[property] = expected;
  const target = getComputedStyle(probe)[property];
  probe.remove();
  return actual === target;
}

function _readerSelectionFormatIsApplied(format) {
  if (format === 'bold' || format === 'underline' || format === 'italic') {
    return document.queryCommandState(format);
  }
  if (format === 'highlight') {
    return _readerSelectionHasColor(document.queryCommandValue('hiliteColor'), '#fff2a8', 'backgroundColor');
  }
  if (format === 'red') {
    return _readerSelectionHasColor(document.queryCommandValue('foreColor'), '#c62828', 'color');
  }
  return false;
}

function _showReaderSelectionMenu(root, context) {
  // mouseup 事件早于部分浏览器完成选区更新，延后一帧读取最终范围。
  requestAnimationFrame(() => {
    const selection = window.getSelection();
    if (!root?.isConnected || !selection?.rangeCount || selection.isCollapsed || !root.contains(selection.anchorNode)) {
      _hideReaderSelectionMenu();
      return;
    }
    const range = selection.getRangeAt(0);
    const rect = range.getBoundingClientRect();
    if (!selection.toString().trim() || !(rect.width || rect.height)) {
      _hideReaderSelectionMenu();
      return;
    }
    _readerSelectionContext = { ...context, root, range: range.cloneRange() };
    const menu = _getReaderSelectionMenu();
    const ask = menu.querySelector('.aq-ask');
    ask.hidden = !context.tabId || !root.contains(range.commonAncestorContainer) || !root.openArticleQuestion;
    if (!ask.hidden) ask.innerHTML = articleQuestionIcon('spark') + '问 AI';
    menu.hidden = false;
    requestAnimationFrame(() => {
      const margin = 10;
      const width = menu.offsetWidth || 190;
      const height = menu.offsetHeight || 38;
      const left = Math.max(margin, Math.min(window.innerWidth - width - margin, rect.left + rect.width / 2 - width / 2));
      const top = rect.top - height - 10 >= margin ? rect.top - height - 10 : rect.bottom + 10;
      menu.style.left = `${left}px`;
      menu.style.top = `${Math.min(window.innerHeight - height - margin, top)}px`;
    });
  });
}

async function _applyReaderSelectionFormat(format) {
  const context = _readerSelectionContext;
  const root = context?.root;
  if (_readerFormatSaving || !root?.isConnected || !context.range || !context.articleId) return;
  const beforeHtml = root.innerHTML;
  const selection = window.getSelection();
  selection.removeAllRanges();
  selection.addRange(context.range);
  // execCommand 可准确处理跨标签的文字范围；仅在执行这一瞬间开放编辑能力，
  // 阅读页面不会进入可输入状态。
  root.contentEditable = 'true';
  root.focus({ preventScroll: true });
  const wasApplied = _readerSelectionFormatIsApplied(format);
  const commands = {
    bold: ['bold', null],
    highlight: ['hiliteColor', wasApplied ? 'transparent' : '#fff2a8'],
    // 使用 inherit 而不是写死深色文字，深色模式下也能恢复为正文默认颜色。
    red: ['foreColor', wasApplied ? 'inherit' : '#c62828'],
    underline: ['underline', null],
    italic: ['italic', null],
  };
  const [command, value] = commands[format] || [];
  const applied = command && document.execCommand(command, false, value);
  root.contentEditable = 'false';
  _hideReaderSelectionMenu();
  selection.removeAllRanges();
  if (!applied) return;

  // 阅读页包含运行时生成的目录；页面保留它以免编辑后目录闪烁，保存时才移除。
  const afterHtml = root.innerHTML;
  if (afterHtml === beforeHtml) return;
  const cleanHtml = sanitizeBodyHtml(afterHtml);
  _readerFormatSaving = true;
  try {
    await _saveArticleBodyWithRetry(context.articleId, cleanHtml);
    _syncReaderArticleContent(context.articleId, cleanHtml);
    const history = _readerFormatHistory.get(root) || { undo: [], redo: [] };
    history.undo.push({ beforeHtml, afterHtml });
    history.redo = [];
    _readerFormatHistory.set(root, history);
    showToast(wasApplied ? '已取消格式并保存' : '格式已保存');
  } catch (error) {
    root.innerHTML = beforeHtml;
    showToast('格式保存失败，已恢复原文', 'error');
  } finally {
    _readerFormatSaving = false;
  }
}

function _syncReaderArticleContent(articleId, html) {
  state.bodyCache.delete(articleId);
  if (state.currentArticle && Number(state.currentArticle.id) === Number(articleId)) state.currentArticle.content = html;
  const articleTab = tabState.tabs.find(tab => tab.type === TAB_TYPES.ARTICLE && Number(tab.data?.articleId) === Number(articleId));
  if (articleTab?.data?.article) articleTab.data.article.content = html;
}

function _activeReaderSurface() {
  if ($('detail-modal')?.classList.contains('open')) {
    return { articleId: Number(currentArticleId || 0), root: $('detail-body') };
  }
  const activeTab = tabState.tabs.find(tab => tab.id === tabState.activeTabId && tab.type === TAB_TYPES.ARTICLE);
  if (!activeTab) return {articleId: 0, root: null};
  return {
    articleId: Number(activeTab.data?.articleId || 0),
    root: $(`tab-detail-body-${activeTab.id}`),
  };
}

async function _undoReaderFormat() {
  if (_readerFormatSaving) return;
  const { articleId, root } = _activeReaderSurface();
  const history = _readerFormatHistory.get(root);
  const entry = history?.undo.at(-1);
  // 阅读页被重新渲染或正文被其他入口保存后，旧记录不再能安全回放。
  if (!root || !entry || root.innerHTML !== entry.afterHtml) {
    if (history) _readerFormatHistory.delete(root);
    return;
  }
  history.undo.pop();
  root.innerHTML = entry.beforeHtml;
  _readerFormatSaving = true;
  try {
    const cleanHtml = sanitizeBodyHtml(entry.beforeHtml);
    await _saveArticleBodyWithRetry(articleId, cleanHtml);
    _syncReaderArticleContent(articleId, cleanHtml);
    history.redo.push(entry);
    showToast('已撤销格式操作');
  } catch (error) {
    root.innerHTML = entry.afterHtml;
    history.undo.push(entry);
    showToast('撤销保存失败，已恢复格式', 'error');
  } finally {
    _readerFormatSaving = false;
  }
}

/**
 * 切换标签页笔记面板显示
 */
function toggleTabNotesPanel(tabId, force, pane = 'notes') {
  const panel = $(`tab-detail-notes-${tabId}`);
  if (!panel) return;
  if (force === true) panel.showReaderPane?.(pane);
  const show = force ?? $(tabId).querySelector('.reader-notes-toggle').getAttribute('aria-expanded') !== 'true';
  if (shouldUseTabbedArticleReader()) {
    dismissReaderOverlays(tabId);
    if (show) {
      toggleTabRelationsPanel(tabId, false);
      panel.classList.add('reader-overlay-open');
      panel.querySelector('.reader-close-notes')?.focus({preventScroll: true});
    } else {
      const reader = $(tabId);
      (reader.querySelector('.mobile-reader-more') || reader.querySelector('.reader-notes-toggle'))?.focus({preventScroll: true});
    }
  } else {
    panel.classList.toggle('reader-panel-closed', !show);
  }
  syncReaderPanelButtons(tabId);
  scheduleTabNoteSync(tabId);
}

function readerEmptyNotesHtml() {
  return '<div class="notes-empty"><strong>暂无笔记</strong><span>选中正文再写笔记，可保留原文位置。</span></div>';
}

/**
 * 从标签页删除文章
 */
async function deleteArticleFromTab(tabId, articleId) {
  if (!await confirmArticleTrashAction('移入回收站？', '文章及其笔记将保留30天，期间可从侧边栏回收站恢复。', '移入回收站')) return;
  try {
    await apiFetch(`/api/articles/${articleId}`, { method: 'DELETE' });
    closeTab(tabId, true);
    loadArticles();
    loadStats();
    loadDomains();
    loadAuthors();
    showToast('文章已移入回收站，可在30天内恢复');
  } catch (e) {
    showToast('移入回收站失败：' + e.message, 'error');
  }
}

/**
 * 从标签页添加笔记
 */
async function addNoteFromTab(tabId, articleId) {
  const input = $(`tab-note-input-${tabId}`);
  if (!input || !input.value.trim() || input.savingNote) return;
  const draft = input.value;
  input.savingNote = true;
  try {
    const form = new FormData();
    form.append('article_id', articleId);
    form.append('content', input.value.trim());
    const selectedText = state.noteSelectedTextsByTab.get(tabId) || '';
    const selectionAnchor = state.noteSelectionAnchorsByTab.get(tabId);
    const pendingPage = (state.pendingPdfPageNoteByTab && state.pendingPdfPageNoteByTab.get(tabId)) || 0;
    if (selectedText && selectionAnchor) {
      form.append('selected_text', selectedText);
      form.append('selection_anchor', JSON.stringify(selectionAnchor));
    } else if (pendingPage > 0) {
      // PDF 页面笔记：锚点指向具体某一页
      form.append('selected_text', '');
      form.append('selection_anchor', JSON.stringify({ version: 2, pdf_page: pendingPage }));
    } else {
      form.append('selected_text', '');
    }
    
    await apiFetch('/api/notes', {
      method: 'POST',
      body: form
    });
    if (!input.isConnected) return;
    if (input.value === draft) input.value = '';
    if (state.noteSelectionAnchorsByTab.get(tabId) === selectionAnchor &&
        (state.pendingPdfPageNoteByTab?.get(tabId) || 0) === pendingPage) {
      if (tabState.activeTabId === tabId) state.noteSelectedText = '';
      state.noteSelectedTextsByTab.delete(tabId);
      state.noteSelectionAnchorsByTab.delete(tabId);
      state.pendingPdfPageNoteByTab?.delete(tabId);
      input.placeholder = '添加笔记…';
    }
    await loadNotesForTab(tabId, articleId);
  } catch (e) {
    alert('保存笔记失败：' + e.message);
  } finally {
    input.savingNote = false;
  }
}

/**
 * 从标签页删除笔记
 */
async function deleteNoteFromTab(tabId, noteId) {
  if (!confirm('确定要删除这条笔记吗？')) return;
  const tab = tabState.tabs.find(item => item.id === tabId && item.type === TAB_TYPES.ARTICLE);
  const articleId = Number(tab?.data?.articleId || state.currentArticle?.id || currentArticleId || 0);
  try {
    await apiFetch(`/api/notes/${noteId}`, { method: 'DELETE' });
    await loadNotesForTab(tabId, articleId);
  } catch (e) {
    alert('删除笔记失败：' + e.message);
  }
}

function startEditNoteFromTab(tabId, noteId, articleId, event) {
  if (event) event.stopPropagation();
  const noteEl = event?.target?.closest('.note-item');
  if (!noteEl) return;
  const contentEl = noteEl.querySelector('.note-content');
  const currentContent = contentEl ? contentEl.textContent.trim() : '';
  noteEl.classList.add('editing');
  if (contentEl) {
    contentEl.innerHTML = `
      <textarea class="note-edit-textarea">${escapeHtml(currentContent)}</textarea>
      <div class="note-edit-actions">
        <button class="note-edit-save" onclick="saveEditedNoteFromTab('${tabId}', ${noteId}, ${articleId}, event)">保存</button>
        <button class="note-edit-cancel" onclick="cancelEditNoteFromTab('${tabId}', ${articleId}, event)">取消</button>
      </div>
    `;
    const textarea = contentEl.querySelector('.note-edit-textarea');
    if (textarea) {
      textarea.focus();
      textarea.setSelectionRange(textarea.value.length, textarea.value.length);
    }
  }
}

function cancelEditNoteFromTab(tabId, articleId, event) {
  if (event) event.stopPropagation();
  loadNotesForTab(tabId, articleId);
}

async function saveEditedNoteFromTab(tabId, noteId, articleId, event) {
  if (event) event.stopPropagation();
  const noteEl = event?.target?.closest('.note-item');
  const textarea = noteEl?.querySelector('.note-edit-textarea');
  const content = textarea?.value.trim() || '';
  if (!content) {
    alert('笔记内容不能为空');
    return;
  }
  try {
    await apiFetch(`/api/notes/${noteId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content })
    });
    await loadNotesForTab(tabId, articleId);
    showToast('笔记已更新');
  } catch (e) {
    alert('保存修改失败：' + e.message);
  }
}

/**
 * 加载标签页笔记
 */
async function loadNotesForTab(tabId, articleId) {
  const listEl = $(`tab-notes-list-${tabId}`);
  if (!listEl) return;
  const request = listEl.noteRequest = Symbol();
  const isCurrent = () => listEl.isConnected && listEl.noteRequest === request;
  try {
    const notes = await apiFetch(`/api/notes/${articleId}`);
    if (!isCurrent()) return;
    const displayNotes = await renderArticleNoteAnchorsInTab(tabId, notes, null, isCurrent);
    if (!isCurrent()) return;
    const sync = tabReaderSync(tabId);
    if (sync) sync.items = sync.firstItem = sync.currentItemEl = null;
    if (!displayNotes.length) {
      listEl.innerHTML = readerEmptyNotesHtml();
      scheduleTabNoteSync(tabId);
      return;
    }
    
    listEl.innerHTML = displayNotes.map((n, index) => {
      const pdfPage = pdfPageFromNote(n);
      const hasSelectedText = n.selected_text && n.selected_text.trim() !== '';
      const hasQuote = hasSelectedText || pdfPage > 0;
      const quoteLabel = pdfPage > 0 ? pdfPageNoteQuoteLabel(n) : (n.selected_text || '');
      const clickAttr = hasQuote ? `onclick="if (!this.classList.contains('editing')) jumpToNoteInTab('${tabId}', ${n.id})"` : '';
      const noteIndex = index + 1;
      return `
        <div class="note-item ${hasQuote ? 'clickable' : ''}" data-note-id="${escapeHtml(n.id)}" data-note-index="${noteIndex}" ${clickAttr}>
          ${renderReaderNoteIndex(noteIndex, hasQuote)}
          <div class="note-content">${escapeHtml(n.content)}</div>
          ${hasQuote ? `<div class="note-selected-text">${escapeHtml(quoteLabel)}</div>` : ''}
          <div class="note-time">
            <span>${formatDate(n.created_at)}</span>
            <button class="note-edit-btn" type="button" onclick="event.stopPropagation(); openNoteCaseLinkModal(${n.id})" title="关联案件" aria-label="关联案件">
              <svg viewBox="0 0 16 16"><path d="M2 5V3h4l1.4 2H14v8H2zM8 7v4M6 9h4" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/></svg>
            </button>
            <button class="note-edit-btn" onclick="event.stopPropagation(); startEditNoteFromTab('${tabId}', ${n.id}, ${articleId}, event)" title="编辑笔记">
              <svg viewBox="0 0 16 16"><path d="M3 11.5l.6-2.6L10.8 1.7a1.2 1.2 0 011.7 0l1.8 1.8a1.2 1.2 0 010 1.7L7.1 12.4 4.5 13 3 11.5z" stroke="currentColor" stroke-width="1.3" fill="none" stroke-linejoin="round"/><path d="M9.8 2.8l3.4 3.4" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>
            </button>
            <button class="note-delete-btn" onclick="event.stopPropagation(); deleteNoteFromTab('${tabId}', ${n.id})" title="删除笔记">
              <svg viewBox="0 0 16 16"><path d="M2 4h12M5 4V2.5h6V4M6 7v5M10 7v5M3 4l1 9.5a1 1 0 001 1h6a1 1 0 001-1L13 4" stroke="currentColor" stroke-width="1.4" fill="none" stroke-linecap="round"/></svg>
            </button>
          </div>
        </div>
      `;
    }).join('');
    scheduleTabNoteSync(tabId);
  } catch (e) {
    console.error('加载笔记失败:', e);
  }
}

/**
 * 标签页中跳转笔记到正文对应位置
 */
function renderReaderNoteIndex(index, hasQuote) {
  return hasQuote
    ? `<button type="button" class="note-card-index" title="查看原文" aria-label="查看笔记 ${index} 的原文">笔记 ${index}</button>`
    : `<span class="note-card-index">笔记 ${index}</span>`;
}

function findNoteById(notes, noteId) {
  const targetId = String(noteId);
  return (notes || []).find(n => String(n.id) === targetId);
}

// 一轮定位共享正文快照，排序、批注、排版校验都使用同一次匹配。
// 无引文的普通笔记只需要保持列表顺序，不读取正文。
function locateArticleNotes(bodyEl, notes) {
  const entries = (notes || []).map(note => ({note, position: Infinity, match: null}));
  const hasPages = entries.some(({note}) => pdfPageFromNote(note) > 0);
  if (!hasPages && !entries.some(({note}) => note.selected_text?.trim())) return {entries};
  const locator = buildNoteTextLocator(bodyEl);
  const pages = new Map();
  if (hasPages) {
    for (const run of locator.runs) {
      const layer = locator.nodes[run.index].parentElement.closest('.pdf-page-text-layer');
      const page = Number(layer?.closest('figure.pdf-page')?.dataset.pdfPage);
      if (page && !pages.has(page)) pages.set(page, run.start);
    }
  }
  const nextByQuote = new Map();
  for (const entry of entries) {
    const {note} = entry;
    const quote = normalizeNoteLocatorText(note.selected_text);
    if (quote) {
      const match = findNoteLocatorMatchForNote(locator, note, nextByQuote.get(quote) || 0, bodyEl);
      if (match) {
        entry.match = match;
        entry.position = match.startIndex;
        nextByQuote.set(quote, match.endIndex + 1);
        continue;
      }
    }
    if (hasPages) entry.position = pages.get(pdfPageFromNote(note)) ?? Infinity;
  }
  entries.sort((a, b) => a.position - b.position);
  return {entries, nodes: locator.nodes};
}

function getNoteElementById(container, noteId) {
  if (!container) return null;
  return Array.from(container.querySelectorAll('.note-item'))
    .find(el => String(el.dataset.noteId) === String(noteId));
}

// 只撤下批注。保留已加载的图片、表格、来源锚点、检索和关联标记。
function clearArticleNoteAnchors(root) {
  delete root.noteAnchors;
  const parents = new Set();
  root.querySelectorAll('.note-anchor-badge,.pdf-page-note-badge').forEach(el => el.remove());
  root.querySelectorAll('span.note-anchor').forEach(span => {
    parents.add(span.parentNode);
    span.replaceWith(...span.childNodes);
  });
  parents.forEach(parent => parent.normalize());
}

function normalizeNoteLocatorText(text) {
  return String(text || '')
    .replace(/[\s\u00a0\u200b\u200c\u200d\ufeff]/g, '');
}

function buildNoteSearchCandidates(searchText) {
  const raw = String(searchText || '').trim();
  const candidates = [];
  const pushCandidate = value => {
    const normalized = normalizeNoteLocatorText(value);
    if (!normalized) return;
    if (normalized.length < 8 && normalizeNoteLocatorText(raw).length >= 8) return;
    if (!candidates.includes(normalized)) candidates.push(normalized);
  };

  pushCandidate(raw);
  pushCandidate(raw.replace(/^[\[【（(].{1,80}[\]】）)]\s*/, ''));

  const compact = normalizeNoteLocatorText(raw);
  const addWindows = value => {
    if (value.length <= 80) return;
    const windowSize = Math.min(80, Math.max(32, Math.floor(value.length / 3)));
    pushCandidate(value.slice(0, windowSize));
    const middleStart = Math.max(0, Math.floor(value.length / 2) - Math.floor(windowSize / 2));
    pushCandidate(value.slice(middleStart, middleStart + windowSize));
    pushCandidate(value.slice(-windowSize));
  };

  addWindows(compact);
  const afterBracket = normalizeNoteLocatorText(raw.replace(/^[\[【（(].{1,80}[\]】）)]\s*/, ''));
  addWindows(afterBracket);

  return candidates;
}

const NOTE_LOCATOR_EXCLUDED = '.note-anchor-badge,script,style,.pdf-source-text,.pdf-page-note-btn,.pdf-page-note-badge';

function collectNoteTextNodes(root, excluded = NOTE_LOCATOR_EXCLUDED) {
  if (!root) return [];
  const nodes = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      const parent = node.parentElement;
      if (!parent) return NodeFilter.FILTER_REJECT;
      if (parent.closest(excluded)) return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT;
    }
  });

  let node;
  while ((node = walker.nextNode())) nodes.push(node);
  return nodes;
}

// 偏移仍以去空白后的 UTF-16 代码单元计数。连续非空白文本只需一个
// 起点，按需二分还原 DOM 坐标，避免为每个字创建一个对象。
function buildNoteTextLocator(root, excluded) {
  const nodes = collectNoteTextNodes(root, excluded);
  const chunks = [], runs = [];
  let length = 0;
  nodes.forEach((node, index) => {
    for (const part of node.data.matchAll(/[^\s\u200b-\u200d\ufeff]+/g)) {
      runs.push({start: length, index, offset: part.index});
      chunks.push(part[0]);
      length += part[0].length;
    }
  });
  function pointAt(position) {
    if (position < 0 || position >= length) return null;
    let low = 0, high = runs.length;
    while (low + 1 < high) {
      const mid = (low + high) >> 1;
      if (runs[mid].start <= position) low = mid;
      else high = mid;
    }
    const run = runs[low];
    return {node: nodes[run.index], index: run.index, offset: run.offset + position - run.start};
  }
  return {normalized: chunks.join(''), nodes, runs, pointAt};
}

// 仅在旧偏移失效时，按现有 DOM 段号懒建段落范围，避免为每条批注再扫描正文。
function noteBlockRanges(root, locator) {
  const ranges = collectNoteAnchorBlocks(root).map(node => ({node}));
  let cursor = 0;
  for (let i = 0; i < locator.runs.length; i++) {
    const run = locator.runs[i];
    const node = locator.nodes[run.index];
    while (cursor < ranges.length && !ranges[cursor].node.contains(node)
           && (ranges[cursor].node.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING)) cursor++;
    const range = ranges[cursor];
    if (!range || !range.node.contains(node)) continue;
    range.start ??= run.start;
    range.end = locator.runs[i + 1]?.start ?? locator.normalized.length;
  }
  return ranges;
}

function parseNoteSelectionAnchor(value) {
  if (value && typeof value === 'object' && !Array.isArray(value)) return value;
  if (!value || typeof value !== 'string') return null;
  try {
    const parsed = JSON.parse(value);
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : null;
  } catch (_) {
    return null;
  }
}

function collectNoteAnchorBlocks(root) {
  if (!root) return [];
  const selector = 'p,li,blockquote,h1,h2,h3,h4,h5,h6,pre,th,td';
  return Array.from(root.querySelectorAll(selector)).filter(block => {
    const parentBlock = block.parentElement?.closest(selector);
    return !parentBlock || !root.contains(parentBlock);
  });
}

// 用同一个坐标系读取选区和回放批注。二分定位两个端点，避免复制选区之前的整篇 DOM。
function noteBoundaryOffset(locator, container, offset) {
  const boundary = document.createRange();
  boundary.setStart(container, offset);
  boundary.collapse(true);
  const {runs, nodes, normalized} = locator;
  let low = 0, high = runs.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    const run = runs[mid];
    if (boundary.comparePoint(nodes[run.index], run.offset) < 0) low = mid + 1;
    else high = mid;
  }
  const previous = runs[low - 1];
  const nextStart = runs[low]?.start ?? normalized.length;
  if (!previous || nodes[previous.index] !== container) return nextStart;
  return Math.min(nextStart, previous.start + offset - previous.offset);
}

function readerSelectionText(selection, anchor, excluded = NOTE_LOCATOR_EXCLUDED) {
  const text = selection.toString().trim();
  // 浏览器复制跨批注选区时可能把角标数字也包括进来。
  if (!anchor || normalizeNoteLocatorText(text) === anchor.quote) return text;
  const fragment = selection.getRangeAt(0).cloneContents();
  fragment.querySelectorAll(excluded).forEach(node => node.remove());
  return fragment.textContent.trim();
}

function captureNoteSelectionAnchor(root, selection = window.getSelection(), excluded) {
  if (!root || !selection?.rangeCount || selection.isCollapsed) return null;
  const range = selection.getRangeAt(0);
  if (!root.contains(range.commonAncestorContainer)) return null;
  const locator = buildNoteTextLocator(root, excluded);
  const indexes = {
    start: noteBoundaryOffset(locator, range.startContainer, range.startOffset),
    end: noteBoundaryOffset(locator, range.endContainer, range.endOffset),
  };
  const selectedQuote = locator.normalized.slice(indexes.start, indexes.end);
  if (!selectedQuote) return null;
  const blocks = collectNoteAnchorBlocks(root);
  const blockIndex = blocks.findIndex(block => block.contains(range.startContainer));
  const block = blocks[blockIndex];
  let blockStart = null;
  let blockEnd = null;
  if (block?.contains(range.endContainer)) {
    blockStart = indexes.start - noteBoundaryOffset(locator, block, 0);
    blockEnd = blockStart + selectedQuote.length;
  }

  const contextSize = 64;
  return {
    version: 1,
    start: indexes.start,
    end: indexes.end,
    quote: selectedQuote,
    block_index: blockIndex,
    block_start: blockStart,
    block_end: blockEnd,
    prefix: locator.normalized.slice(Math.max(0, indexes.start - contextSize), indexes.start),
    suffix: locator.normalized.slice(indexes.end, indexes.end + contextSize),
  };
}

function noteLocatorMatchFromIndexes(locator, startIndex, endIndex, expected = '') {
  const start = Number(startIndex);
  const end = Number(endIndex);
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end <= start || end > locator.normalized.length) return null;
  const actual = locator.normalized.slice(start, end);
  if (expected && actual !== expected) return null;
  const startPoint = locator.pointAt(start);
  const endPoint = locator.pointAt(end - 1);
  if (!startPoint || !endPoint) return null;
  return {
    startIndex: start,
    endIndex: end - 1,
    needle: actual,
    start: startPoint,
    end: { ...endPoint, offset: endPoint.offset + 1 },
  };
}

function findNoteLocatorMatchForNote(locator, note, startIndex = 0, root = null) {
  const anchor = parseNoteSelectionAnchor(note?.selection_anchor);
  const selected = normalizeNoteLocatorText(note?.selected_text || '');
  const expected = normalizeNoteLocatorText(anchor?.quote || '') || selected;
  if (anchor && expected) {
    const prefix = normalizeNoteLocatorText(anchor.prefix).slice(-64);
    const suffix = normalizeNoteLocatorText(anchor.suffix).slice(0, 64);
    if (noteQuoteReplaced(locator.normalized, expected, prefix, suffix, anchor.start)) return null;
    const direct = noteLocatorMatchFromIndexes(locator, anchor.start, anchor.end, expected);
    // After a move the old offset might contain another copy of the phrase.
    if (prefix || suffix) {
      const context = prefix + expected + suffix;
      if (direct && direct.startIndex >= prefix.length &&
          locator.normalized.startsWith(context, direct.startIndex - prefix.length)) return direct;
      const pos = locator.normalized.indexOf(context);
      if (pos >= 0 && locator.normalized.indexOf(context, pos + 1) < 0) {
        const start = pos + prefix.length;
        return noteLocatorMatchFromIndexes(locator, start, start + expected.length, expected);
      }
    }
    if (direct) return direct;

    const blockIndex = Number(anchor.block_index);
    if (root && Number.isInteger(blockIndex) && blockIndex >= 0) {
      locator.blocks ??= noteBlockRanges(root, locator);
      const block = locator.blocks[blockIndex];
      const start = Number(anchor.block_start), end = Number(anchor.block_end);
      if (block?.start != null && start >= 0 && end <= block.end - block.start) {
        const global = noteLocatorMatchFromIndexes(locator, block.start + start, block.start + end, expected);
        if (global) return global;
      }
    }

  }
  return findNoteLocatorMatch(locator, note?.selected_text || '', startIndex);
}

function findNoteLocatorMatch(locator, searchText, startIndex = 0) {
  if (!locator || !locator.normalized) return null;
  const candidates = buildNoteSearchCandidates(searchText);

  for (const needle of candidates) {
    let found = locator.normalized.indexOf(needle, startIndex);
    if (found === -1 && startIndex > 0) found = locator.normalized.indexOf(needle);
    // 没有有效偏移的旧笔记按引文回查，优先命中可见正文。保留原坐标系。
    while (found !== -1) {
      const match = noteLocatorMatchFromIndexes(locator, found, found + needle.length);
      if (!match?.start.node.parentElement.closest('[data-reader-source-toc]')) return match;
      found = locator.normalized.indexOf(needle, found + needle.length);
    }
  }
  return null;
}

// 先把每个命中拆成原始文本节点内的区间，后写 DOM。交叉、相同或跨标签
// 的引文在各自的边界分段，高亮可以嵌套，原文字只写一次。
function wrapArticleNoteRanges(entries, nodes, options) {
  const intervals = new Map();
  entries.forEach((entry, index) => {
    if (!entry.match) return;
    const {start, end} = entry.match;
    entry.number = index + 1;
    for (let i = start.index; i <= end.index; i++) {
      const node = nodes[i];
      const from = i === start.index ? start.offset : 0;
      const to = i === end.index ? end.offset : node.length;
      if (from >= to) continue;
      if (!intervals.has(node)) intervals.set(node, []);
      intervals.get(node).push({at: from, entry, open: true}, {at: to, entry, open: false});
    }
  });

  for (const [node, edges] of intervals) {
    const fragment = document.createDocumentFragment();
    const active = new Set();
    let offset = 0;
    for (const {at, entry, open} of edges.sort((a, b) => a.at - b.at)) {
      if (at > offset) {
        let part = document.createTextNode(node.data.slice(offset, at));
        for (const item of active) {
          const span = document.createElement('span');
          span.className = 'note-highlight note-anchor';
          if (String(item.note.id) === String(options.activeNoteId)) span.classList.add('active');
          span.dataset.noteId = String(item.note.id);
          span.dataset.noteIndex = String(item.number);
          span.title = `查看笔记 ${item.number}`;
          span.setAttribute('role', 'button');
          span.tabIndex = item.anchor ? -1 : 0;
          span.appendChild(part);
          item.anchor ??= span;
          part = span;
        }
        fragment.appendChild(part);
        offset = at;
      }
      if (open) active.add(entry);
      else active.delete(entry);
    }
    if (offset < node.length) fragment.append(node.data.slice(offset));
    node.replaceWith(fragment);
  }
}

// 正文中的高亮可能跨越多个行内元素。把操作放在阅读容器上，避免为每个
// 片段保留一份监听器，也让撤销格式、保存失败后恢复的角标和关联仍可跳转。
function activateReaderAnnotation(event) {
  if (event.type === 'keydown' && (event.isComposing || (event.key !== 'Enter' && event.key !== ' '))) return;
  const target = event.target.closest?.('.note-anchor[data-note-id],.pdf-text-badge[data-note-id],.pdf-page-note-badge[data-note-id],mark.knowledge-relation-mark[data-node-id]');
  if (!target || !event.currentTarget.contains(target)) return;
  event.preventDefault();
  event.stopPropagation();
  if (target.dataset.nodeId) openKnowledgeNode(Number(target.dataset.nodeId));
  else event.currentTarget.readerNoteClick?.(Number(target.dataset.noteId));
}

function bindReaderAnnotations(root) {
  root.addEventListener('click', activateReaderAnnotation);
  root.addEventListener('keydown', activateReaderAnnotation);
}

function applyArticleNoteAnchors(bodyEl, notes, options = {}) {
  clearArticleNoteAnchors(bodyEl);
  bodyEl.readerNoteClick = options.onClickNote;
  if (notes?.length && options.onClickNote) bindReaderAnnotations(bodyEl);
  const {entries, nodes} = locateArticleNotes(bodyEl, notes);
  wrapArticleNoteRanges(entries, nodes, options);
  const layers = new Set();
  const displayNotes = entries.map(entry => entry.note);
  for (const {anchor, note, number} of entries) {
    if (!anchor) continue;
    const badge = document.createElement('sup');
    badge.className = 'note-anchor-badge';
    badge.textContent = String(number);
    badge.dataset.noteId = String(note.id);
    badge.dataset.noteIndex = String(number);
    const textLayer = anchor.closest('.pdf-page-text-layer');
    if (textLayer) {
      // 词框会裁掉角标。放在文字层上，统一完成定位。
      badge.classList.add('pdf-text-badge');
      textLayer.appendChild(badge);
      layers.add(textLayer);
    } else {
      anchor.appendChild(badge);
    }
  }
  layers.forEach(positionPdfTextLayerBadges);
  applyPdfPageNoteBadges(bodyEl, displayNotes);
  return displayNotes;
}

/** 定位 PDF 文字层上的笔记角标：放在锚点词右上方（上标样式）。 */
function positionPdfTextLayerBadges(layer) {
  if (!layer) return;
  layer.querySelectorAll('.pdf-text-badge').forEach(badge => {
    const anchor = layer.querySelector(`.note-anchor[data-note-id="${badge.dataset.noteId}"]`);
    if (!anchor) return;
    const word = anchor.closest('span[data-pdf-word]');
    if (!word) return;
    const left = word.offsetLeft + anchor.offsetLeft + anchor.offsetWidth;
    const top = word.offsetTop + anchor.offsetTop - badge.offsetHeight + 2;
    badge.style.position = 'absolute';
    badge.style.left = `${left}px`;
    badge.style.top = `${top}px`;
  });
}

/** 为带 PDF 页面锚点的笔记在对应页面图上挂角标（点击跳转笔记卡片）。
    同一页多条笔记时，角标自右向左依次排开，各自携带独立 noteId。 */
function applyPdfPageNoteBadges(bodyEl, notes) {
  (notes || []).forEach((note, index) => {
    const pageNo = pdfPageFromNote(note);
    if (!pageNo) return;
    const figure = bodyEl?.querySelector(`figure.pdf-page[data-pdf-page="${pageNo}"]`);
    if (!figure) return;
    const existing = Array.from(figure.querySelectorAll('.pdf-page-note-badge'));
    if (existing.some(badge => String(badge.dataset.noteId) === String(note.id))) return;
    const noteIndex = index + 1;
    const badge = document.createElement('sup');
    badge.className = 'pdf-page-note-badge';
    badge.textContent = String(noteIndex);
    badge.dataset.noteId = String(note.id);
    badge.dataset.noteIndex = String(noteIndex);
    if (existing.length > 0) badge.style.right = `${96 + existing.length * 30}px`;
    badge.title = `查看第 ${pageNo} 页的笔记 ${noteIndex}`;
    badge.setAttribute('role', 'button');
    badge.tabIndex = 0;
    figure.appendChild(badge);
  });
}

async function renderArticleNoteAnchorsInTab(tabId, notes, activeNoteId = null, isCurrent = () => true) {
  const bodyEl = $(`tab-detail-body-${tabId}`);
  if (!bodyEl) return notes || [];
  if (bodyEl.pdfLayersReady) await bodyEl.pdfLayersReady;
  if (!bodyEl.isConnected || !isCurrent()) return [];
  return applyArticleNoteAnchors(bodyEl, notes, {
    activeNoteId,
    onClickNote: noteId => scrollToNoteCardInTab(tabId, noteId)
  });
}

function activateExistingNote(bodyEl, noteId) {
  if (!bodyEl || !Number.isInteger(Number(noteId))) return false;
  const anchors = bodyEl.querySelectorAll(`.note-anchor[data-note-id="${Number(noteId)}"]`);
  if (!anchors.length) return false;
  bodyEl.querySelectorAll('.note-anchor.active').forEach(node => node.classList.remove('active'));
  anchors.forEach(node => node.classList.add('active'));
  return true;
}

function scrollReaderToCenter(element) {
  const behavior = matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth';
  readerTocDestination(element, element.closest('.tab-article-body-text,.detail-body'))?.scrollIntoView({behavior, block: 'center'});
}

function scrollToNoteCardInTab(tabId, noteId, returnToBody = false) {
  if (returnToBody && matchMedia('(max-width: 760px)').matches) {
    if (dismissReaderOverlays(tabId)) $(tabId).querySelector('.tab-article-body')?.focus({preventScroll: true});
    return;
  }
  toggleTabNotesPanel(tabId, true);
  const listEl = $(`tab-notes-list-${tabId}`);
  const noteEl = getNoteElementById(listEl, noteId);
  if (!noteEl) return;

  // 程序化平滑滚动期间短暂锁定同步，避免正文驱动同步把列表拉回。
  const syncState = tabReaderSync(tabId);
  if (syncState) syncState.lockUntil = Date.now() + 900;

  listEl.querySelectorAll('.note-item.active').forEach(el => el.classList.remove('active'));
  noteEl.classList.add('active');
  if (syncState) syncState.currentItemEl = noteEl;
  scrollReaderToCenter(noteEl);
  scheduleTabNoteSync(tabId);
}

function scrollToBodyNoteAnchorInTab(tabId, noteId) {
  const bodyEl = $(`tab-detail-body-${tabId}`);
  const anchor = bodyEl?.querySelector(`.note-anchor[data-note-id="${CSS.escape(String(noteId))}"]`);
  if (!anchor) {
    showToast('未定位到对应正文片段，可能是原文格式或换行差异', 'warning');
    return;
  }

  scrollReaderToCenter(anchor);
}

async function jumpToNoteInTab(tabId, noteId) {
  const page = $(tabId);
  const articleId = Number(page?.dataset.articleId);
  if (!articleId) {
    showToast('无法定位笔记，文章未加载', 'error');
    return;
  }
  
  if (activateExistingNote($(`tab-detail-body-${tabId}`), noteId)) {
    scrollToNoteCardInTab(tabId, noteId, true);
    scrollToBodyNoteAnchorInTab(tabId, noteId);
    return;
  }
  const loadId = page.articleLoadId;
  const isCurrent = () => page.isConnected && page.articleLoadId === loadId;
  try {
    const notes = await apiFetch(`/api/notes/${articleId}`);
    if (!isCurrent()) return;
    const note = findNoteById(notes, noteId);
    if (!note) {
      if (tabState.activeTabId === tabId) showToast('笔记不存在', 'error');
      return;
    }
    scrollToNoteCardInTab(tabId, noteId, true);
    const pdfPage = pdfPageFromNote(note);
    if (pdfPage > 0) {
      const bodyEl = $(`tab-detail-body-${tabId}`);
      if (!scrollToPdfPageFigure(bodyEl, pdfPage) && tabState.activeTabId === tabId) {
        showToast('未定位到对应 PDF 页面', 'warning');
      }
    } else if (note.selected_text?.trim()) {
      await renderArticleNoteAnchorsInTab(tabId, notes, noteId);
      if (isCurrent() && tabState.activeTabId === tabId) scrollToBodyNoteAnchorInTab(tabId, noteId);
    }
  } catch (e) {
    console.error('Failed to load note:', e);
    if (isCurrent() && tabState.activeTabId === tabId) showToast('加载笔记失败', 'error');
  }
}
