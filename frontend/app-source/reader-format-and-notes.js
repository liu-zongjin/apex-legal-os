
/* ─────────────────────────────────────────────
   阅读态正文：选区快捷格式
───────────────────────────────────────────── */
let _readerSelectionContext = null;
let _readerFormatSaving = false;
const _readerFormatHistory = new Map();

function _getReaderSelectionMenu() {
  let menu = $('reader-selection-menu');
  if (menu) return menu;
  menu = document.createElement('div');
  menu.id = 'reader-selection-menu';
  menu.className = 'reader-selection-menu';
  menu.hidden = true;
  menu.setAttribute('role', 'toolbar');
  menu.setAttribute('aria-label', '选中文字格式');
  menu.innerHTML = `
    <button type="button" data-reader-format="bold" title="加粗"><strong>B</strong></button>
    <button type="button" data-reader-format="highlight" title="高亮显示"><span class="reader-format-highlight">H</span></button>
    <button type="button" data-reader-format="red" title="标红"><span class="reader-format-red">A</span></button>
    <button type="button" data-reader-format="underline" title="加下划线"><u>U</u></button>
    <button type="button" data-reader-format="italic" title="倾斜"><em>I</em></button>`;
  // 防止点击工具栏让浏览器清空阅读区的原始选区。
  menu.addEventListener('pointerdown', event => event.preventDefault());
  menu.addEventListener('click', event => {
    const button = event.target.closest('[data-reader-format]');
    if (button) _applyReaderSelectionFormat(button.dataset.readerFormat);
  });
  document.body.appendChild(menu);
  return menu;
}

function _hideReaderSelectionMenu() {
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
    if (!root || !selection?.rangeCount || selection.isCollapsed || !root.contains(selection.anchorNode)) {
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
  if (!applied || root.innerHTML === beforeHtml) return;

  // 阅读页包含运行时生成的目录；页面保留它以免编辑后目录闪烁，保存时才移除。
  const afterHtml = root.innerHTML;
  const cleanHtml = sanitizeBodyHtml(afterHtml);
  _readerSelectionContext = null;
  _readerFormatSaving = true;
  try {
    await _saveArticleBodyWithRetry(context.articleId, cleanHtml);
    _syncReaderArticleContent(context.articleId, cleanHtml);
    const history = _readerFormatHistory.get(context.articleId) || { undo: [], redo: [] };
    history.undo.push({ beforeHtml, afterHtml });
    history.redo = [];
    _readerFormatHistory.set(context.articleId, history);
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
  const activeTab = tabState.tabs.find(tab => tab.id === tabState.activeTabId && tab.type === TAB_TYPES.ARTICLE);
  if (activeTab) {
    return {
      articleId: Number(activeTab.data?.articleId || 0),
      root: $(`tab-detail-body-${activeTab.id}`),
    };
  }
  const detailBody = $('detail-body');
  if (detailBody?.offsetParent) {
    return { articleId: Number(currentArticleId || state.currentArticle?.id || 0), root: detailBody };
  }
  return { articleId: 0, root: null };
}

async function _undoReaderFormat() {
  if (_readerFormatSaving) return;
  const { articleId, root } = _activeReaderSurface();
  const history = _readerFormatHistory.get(articleId);
  const entry = history?.undo.at(-1);
  // 阅读页被重新渲染或正文被其他入口保存后，旧记录不再能安全回放。
  if (!root || !entry || root.innerHTML !== entry.afterHtml) {
    if (history) _readerFormatHistory.delete(articleId);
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
function toggleTabNotesPanel(tabId) {
  const notesEl = $(`tab-detail-notes-${tabId}`);
  if (notesEl) {
    notesEl.classList.toggle('hidden');
    scheduleTabNoteSync(tabId);
  }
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
  if (!input || !input.value.trim()) return;
  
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
    input.value = '';
    state.noteSelectedText = '';
    state.noteSelectedTextsByTab.delete(tabId);
    state.noteSelectionAnchorsByTab.delete(tabId);
    if (state.pendingPdfPageNoteByTab) state.pendingPdfPageNoteByTab.delete(tabId);
    // 重置 placeholder
    if (input) {
      input.placeholder = '添加笔记...';
    }
    await loadNotesForTab(tabId, articleId);
  } catch (e) {
    alert('保存笔记失败：' + e.message);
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
  try {
    const notes = await apiFetch(`/api/notes/${articleId}`);
    const listEl = $(`tab-notes-list-${tabId}`);
    if (!listEl) return;
    const displayNotes = (await renderArticleNoteAnchorsInTab(tabId, notes)) || notes || [];
    
    if (!displayNotes || displayNotes.length === 0) {
      listEl.innerHTML = '<div class="notes-empty">暂无笔记</div>';
      scheduleTabNoteSync(tabId);
      return;
    }
    
    listEl.innerHTML = displayNotes.map((n, index) => {
      const pdfPage = pdfPageFromNote(n);
      const hasSelectedText = n.selected_text && n.selected_text.trim() !== '';
      const hasQuote = hasSelectedText || pdfPage > 0;
      const quoteLabel = pdfPage > 0 ? pdfPageNoteQuoteLabel(n) : (n.selected_text || '');
      const clickAttr = hasQuote ? `onclick="jumpToNoteInTab('${tabId}', ${n.id})"` : '';
      const noteIndex = index + 1;
      return `
        <div class="note-item ${hasQuote ? 'clickable' : ''}" data-note-id="${escapeHtml(n.id)}" data-note-index="${noteIndex}" ${clickAttr}>
          <div class="note-card-index">笔记 ${noteIndex}</div>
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
function findNoteById(notes, noteId) {
  const targetId = String(noteId);
  return (notes || []).find(n => String(n.id) === targetId);
}

function getNotesWithSelectedText(notes) {
  return (notes || []).filter(note => note.selected_text && note.selected_text.trim());
}

function sortNotesByArticlePosition(notes, bodyEl) {
  const sourceNotes = notes || [];
  const locator = buildNoteTextLocator(bodyEl);
  const nextSearchStartByText = new Map();
  const missingPosition = Number.MAX_SAFE_INTEGER;
  const pdfPagePositions = collectPdfPageTextPositions(bodyEl, locator);

  return sourceNotes
    .map((note, originalIndex) => {
      const selectedText = (note.selected_text || '').trim();
      let position = missingPosition;
      let hasPosition = false;

      if (selectedText && locator.normalized) {
        const key = normalizeNoteLocatorText(selectedText);
        const start = nextSearchStartByText.get(key) || 0;
        const match = findNoteLocatorMatchForNote(locator, note, start, bodyEl);
        if (match) {
          position = match.startIndex;
          hasPosition = true;
          nextSearchStartByText.set(key, match.startIndex + Math.max(1, match.needle.length));
        }
      }

      const pdfPage = pdfPageFromNote(note);
      if (!hasPosition && pdfPage > 0) {
        const pagePosition = pdfPagePositions.get(pdfPage);
        if (pagePosition != null) {
          position = pagePosition;
          hasPosition = true;
        }
      }

      return { note, originalIndex, position, hasPosition };
    })
    .sort((a, b) => {
      if (a.hasPosition !== b.hasPosition) return a.hasPosition ? -1 : 1;
      if (a.position !== b.position) return a.position - b.position;
      return a.originalIndex - b.originalIndex;
    })
    .map(item => item.note);
}

/** 计算每个 PDF 页面对应的正文字符位置（取该页文字层第一个字符），用于笔记按页排序。 */
function collectPdfPageTextPositions(bodyEl, locator) {
  const positions = new Map();
  if (!bodyEl) return positions;
  const nodeIndex = new Map();
  (locator.map || []).forEach((entry, index) => {
    if (entry && entry.node && !nodeIndex.has(entry.node)) nodeIndex.set(entry.node, index);
  });
  bodyEl.querySelectorAll('figure.pdf-page').forEach(figure => {
    const pageNo = Number(figure.dataset.pdfPage);
    if (!pageNo || positions.has(pageNo)) return;
    const walker = document.createTreeWalker(figure, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      if (node.parentElement && node.parentElement.closest('.pdf-page-text-layer')) {
        const index = nodeIndex.get(node);
        if (index != null) {
          positions.set(pageNo, index);
          break;
        }
      }
    }
  });
  return positions;
}

function getNoteElementById(container, noteId) {
  if (!container) return null;
  return Array.from(container.querySelectorAll('.note-item'))
    .find(el => String(el.dataset.noteId) === String(noteId));
}

function resetArticleBodyElement(bodyEl, article = state.currentArticle) {
  if (!bodyEl || !article) return false;
  if (!bodyEl.querySelector('.article-pdf-recovery')) bodyEl.innerHTML = renderStoredArticleBody(article).html;
  return true;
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

function collectNoteTextNodes(root) {
  if (!root) return [];
  const nodes = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      const parent = node.parentElement;
      if (!parent) return NodeFilter.FILTER_REJECT;
      if (parent.closest('.note-anchor-badge, mark, script, style, .pdf-source-text, .pdf-page-note-btn, .pdf-page-note-badge')) return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT;
    }
  });

  let node;
  while ((node = walker.nextNode())) nodes.push(node);
  return nodes;
}

function buildNoteTextLocator(root) {
  const nodes = collectNoteTextNodes(root);
  const chars = [];
  const map = [];

  nodes.forEach(node => {
    const text = node.textContent || '';
    for (let offset = 0; offset < text.length; offset++) {
      const normalized = normalizeNoteLocatorText(text[offset]);
      if (!normalized) continue;
      chars.push(normalized);
      map.push({ node, offset });
    }
  });

  return { normalized: chars.join(''), map };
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

function normalizedNoteRangeContents(range) {
  if (!range) return '';
  const fragment = range.cloneContents();
  fragment.querySelectorAll?.('.note-anchor-badge, mark, script, style, .pdf-page-note-btn, .pdf-page-note-badge').forEach(node => node.remove());
  return normalizeNoteLocatorText(fragment.textContent || '');
}

/** 保存全文偏移、段落内偏移和左右上下文，精确区分重复关键词。 */
function captureNoteSelectionAnchor(root, selection = window.getSelection()) {
  if (!root || !selection?.rangeCount || selection.isCollapsed) return null;
  const range = selection.getRangeAt(0);
  if (!root.contains(range.commonAncestorContainer)) return null;
  const locator = buildNoteTextLocator(root);
  const beforeSelection = document.createRange();
  beforeSelection.selectNodeContents(root);
  try {
    beforeSelection.setEnd(range.startContainer, range.startOffset);
  } catch (_) {
    return null;
  }
  const selectedQuote = normalizedNoteRangeContents(range);
  const startIndex = normalizedNoteRangeContents(beforeSelection).length;
  const indexes = { start: startIndex, end: startIndex + selectedQuote.length };
  if (!selectedQuote || indexes.end > locator.map.length) return null;

  const startEntry = locator.map[indexes.start];
  const startElement = startEntry?.node?.parentElement;
  const blocks = collectNoteAnchorBlocks(root);
  const block = startElement?.closest('p,li,blockquote,h1,h2,h3,h4,h5,h6,pre,th,td');
  const blockIndex = block ? blocks.indexOf(block) : -1;
  let blockStart = null;
  let blockEnd = null;
  if (blockIndex >= 0 && block.contains(range.startContainer) && block.contains(range.endContainer)) {
    const beforeInBlock = document.createRange();
    beforeInBlock.selectNodeContents(block);
    beforeInBlock.setEnd(range.startContainer, range.startOffset);
    blockStart = normalizedNoteRangeContents(beforeInBlock).length;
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
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end <= start || end > locator.map.length) return null;
  const actual = locator.normalized.slice(start, end);
  if (expected && actual !== expected) return null;
  const startPoint = locator.map[start];
  const endPoint = locator.map[end - 1];
  if (!startPoint || !endPoint) return null;
  return {
    startIndex: start,
    endIndex: end - 1,
    needle: actual,
    start: { node: startPoint.node, offset: startPoint.offset },
    end: { node: endPoint.node, offset: endPoint.offset + 1 },
  };
}

function findNoteLocatorMatchForNote(locator, note, startIndex = 0, root = null) {
  const anchor = parseNoteSelectionAnchor(note?.selection_anchor);
  const selected = normalizeNoteLocatorText(note?.selected_text || '');
  const expected = normalizeNoteLocatorText(anchor?.quote || '') || selected;
  if (anchor && expected) {
    const direct = noteLocatorMatchFromIndexes(locator, anchor.start, anchor.end, expected);
    if (direct) return direct;

    const blockIndex = Number(anchor.block_index);
    if (root && Number.isInteger(blockIndex) && blockIndex >= 0) {
      const block = collectNoteAnchorBlocks(root)[blockIndex];
      const blockLocator = buildNoteTextLocator(block);
      const local = noteLocatorMatchFromIndexes(blockLocator, anchor.block_start, anchor.block_end, expected);
      if (local) {
        const globalStart = locator.map.findIndex(point => point.node === local.start.node && point.offset === local.start.offset);
        const globalEndPoint = locator.map.findIndex(point => point.node === local.end.node && point.offset === local.end.offset - 1);
        const global = noteLocatorMatchFromIndexes(locator, globalStart, globalEndPoint + 1, expected);
        if (global) return global;
      }
    }

    const prefix = normalizeNoteLocatorText(anchor.prefix || '');
    const suffix = normalizeNoteLocatorText(anchor.suffix || '');
    const contextNeedle = `${prefix}${expected}${suffix}`;
    if (contextNeedle) {
      const contextStart = locator.normalized.indexOf(contextNeedle);
      if (contextStart >= 0) {
        const contextual = noteLocatorMatchFromIndexes(
          locator,
          contextStart + prefix.length,
          contextStart + prefix.length + expected.length,
          expected,
        );
        if (contextual) return contextual;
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
    if (found === -1) continue;

    const start = locator.map[found];
    const end = locator.map[found + needle.length - 1];
    if (!start || !end) continue;
    return {
      startIndex: found,
      endIndex: found + needle.length - 1,
      needle,
      start: { node: start.node, offset: start.offset },
      end: { node: end.node, offset: end.offset + 1 }
    };
  }

  return null;
}

function wrapNoteLocatorMatch(root, match, className) {
  if (!root || !match) return null;
  if (!match) return null;

  const nodes = collectNoteTextNodes(root);
  const rangeNodes = [];
  let collecting = false;

  for (const node of nodes) {
    if (node === match.start.node) collecting = true;
    if (collecting) rangeNodes.push(node);
    if (node === match.end.node) break;
  }

  let firstSpan = null;
  const spans = [];
  for (const node of rangeNodes) {
    if (!node.parentNode) continue;
    const text = node.textContent || '';
    const startOffset = node === match.start.node ? match.start.offset : 0;
    const endOffset = node === match.end.node ? match.end.offset : text.length;
    if (startOffset >= endOffset) continue;

    const frag = document.createDocumentFragment();
    const before = text.slice(0, startOffset);
    const matched = text.slice(startOffset, endOffset);
    const after = text.slice(endOffset);

    if (before) frag.appendChild(document.createTextNode(before));
    const span = document.createElement('span');
    span.className = className;
    span.textContent = matched;
    if (!firstSpan) firstSpan = span;
    spans.push(span);
    frag.appendChild(span);
    if (after) frag.appendChild(document.createTextNode(after));

    node.parentNode.replaceChild(frag, node);
  }

  return firstSpan ? { anchor: firstSpan, spans, match } : null;
}

function wrapFirstTextOccurrence(root, searchText, className, startIndex = 0) {
  if (!root || !searchText) return null;
  const locator = buildNoteTextLocator(root);
  return wrapNoteLocatorMatch(root, findNoteLocatorMatch(locator, searchText, startIndex), className);
}

function wrapNoteTextOccurrence(root, note, className, startIndex = 0) {
  if (!root || !note?.selected_text) return null;
  const locator = buildNoteTextLocator(root);
  return wrapNoteLocatorMatch(root, findNoteLocatorMatchForNote(locator, note, startIndex, root), className);
}

function applyArticleNoteAnchors(bodyEl, notes, options = {}) {
  const noteEntries = getNotesWithSelectedText(notes);
  const activeNoteId = options.activeNoteId;
  const onClickNote = options.onClickNote;
  const nextSearchStartByText = new Map();

  noteEntries.forEach(note => {
    const noteIndex = (notes || []).findIndex(n => String(n.id) === String(note.id)) + 1;
    const className = `note-highlight note-anchor${String(note.id) === String(activeNoteId) ? ' active' : ''}`;
    const key = normalizeNoteLocatorText(note.selected_text);
    const startIndex = nextSearchStartByText.get(key) || 0;
    const wrapped = wrapNoteTextOccurrence(bodyEl, note, className, startIndex);
    const anchor = wrapped && wrapped.anchor;
    if (!anchor) return;
    if (wrapped.match) {
      nextSearchStartByText.set(key, wrapped.match.startIndex + Math.max(1, wrapped.match.needle.length));
    }

    const activate = (event) => {
      event.preventDefault();
      event.stopPropagation();
      if (typeof onClickNote === 'function') onClickNote(note.id);
    };

    wrapped.spans.forEach(span => {
      span.dataset.noteId = String(note.id);
      span.dataset.noteIndex = String(noteIndex);
      span.setAttribute('role', 'button');
      span.setAttribute('tabindex', '0');
      span.setAttribute('title', `查看笔记 ${noteIndex}`);
      span.addEventListener('click', activate);
      span.addEventListener('keydown', event => {
        if (event.key === 'Enter' || event.key === ' ') activate(event);
      });
    });

    const badge = document.createElement('sup');
    badge.className = 'note-anchor-badge';
    badge.textContent = String(noteIndex);
    badge.dataset.noteId = String(note.id);
    badge.dataset.noteIndex = String(noteIndex);
    const textLayer = anchor.closest('.pdf-page-text-layer');
    if (textLayer) {
      // PDF 文字层词框带 overflow:hidden 且按词裁切，角标放进词框会被裁掉。
      // 改为挂到文字层上，绝对定位到锚点词右上方，随文字层布局一起重定位。
      badge.classList.add('pdf-text-badge');
      badge.addEventListener('click', activate);
      textLayer.appendChild(badge);
      positionPdfTextLayerBadges(textLayer);
    } else {
      anchor.appendChild(badge);
    }
  });

  applyPdfPageNoteBadges(bodyEl, notes, options);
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
function applyPdfPageNoteBadges(bodyEl, notes, options = {}) {
  const onClickNote = options.onClickNote;
  (notes || []).forEach(note => {
    const pageNo = pdfPageFromNote(note);
    if (!pageNo) return;
    const figure = bodyEl?.querySelector(`figure.pdf-page[data-pdf-page="${pageNo}"]`);
    if (!figure) return;
    const existing = Array.from(figure.querySelectorAll('.pdf-page-note-badge'));
    if (existing.some(badge => String(badge.dataset.noteId) === String(note.id))) return;
    const noteIndex = (notes || []).findIndex(n => String(n.id) === String(note.id)) + 1;
    const badge = document.createElement('sup');
    badge.className = 'pdf-page-note-badge';
    badge.textContent = String(noteIndex);
    badge.dataset.noteId = String(note.id);
    badge.dataset.noteIndex = String(noteIndex);
    if (existing.length > 0) badge.style.right = `${96 + existing.length * 30}px`;
    badge.title = `查看第 ${pageNo} 页的笔记 ${noteIndex}`;
    badge.setAttribute('role', 'button');
    badge.tabIndex = 0;
    const activate = (event) => {
      event.preventDefault();
      event.stopPropagation();
      if (typeof onClickNote === 'function') onClickNote(note.id);
    };
    badge.addEventListener('click', activate);
    badge.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') activate(event);
    });
    figure.appendChild(badge);
  });
}

async function renderArticleNoteAnchorsInTab(tabId, notes, activeNoteId = null) {
  const bodyEl = $(`tab-detail-body-${tabId}`);
  const article = tabState.tabs.find(tab => tab.id === tabId)?.data?.article;
  if (!article || !resetArticleBodyElement(bodyEl, article)) return notes || [];
  await enhancePdfPageGalleries(bodyEl);
  const displayNotes = sortNotesByArticlePosition(notes, bodyEl);
  applyArticleNoteAnchors(bodyEl, displayNotes, {
    activeNoteId,
    onClickNote: noteId => scrollToNoteCardInTab(tabId, noteId)
  });
  return displayNotes;
}

function scrollToNoteCardInTab(tabId, noteId) {
  const notesPanel = $(`tab-detail-notes-${tabId}`);
  if (notesPanel) notesPanel.classList.remove('hidden');
  const listEl = $(`tab-notes-list-${tabId}`);
  const noteEl = getNoteElementById(listEl, noteId);
  if (!noteEl) return;

  // 程序化平滑滚动期间短暂锁定同步，避免正文驱动同步把列表拉回。
  const syncState = tabNoteSyncState[tabId];
  if (syncState) syncState.lockUntil = Date.now() + 900;

  listEl.querySelectorAll('.note-item.active').forEach(el => el.classList.remove('active'));
  noteEl.classList.add('active');
  if (syncState) syncState.currentItemEl = noteEl;
  noteEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
  scheduleTabNoteSync(tabId);
}

function scrollToBodyNoteAnchorInTab(tabId, noteId) {
  const bodyEl = $(`tab-detail-body-${tabId}`);
  const anchor = bodyEl && Array.from(bodyEl.querySelectorAll('.note-anchor'))
    .find(el => String(el.dataset.noteId) === String(noteId));
  if (!anchor) {
    showToast('未定位到对应正文片段，可能是原文格式或换行差异', 'warning');
    return;
  }

  anchor.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

async function jumpToNoteInTab(tabId, noteId) {
  const page = $(tabId);
  const articleId = Number(page?.dataset.articleId);
  if (!articleId) {
    showToast('无法定位笔记，文章未加载', 'error');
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
    scrollToNoteCardInTab(tabId, noteId);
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
