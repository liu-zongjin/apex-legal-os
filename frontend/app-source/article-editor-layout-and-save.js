
function _ensureBodyEditorBlockStructure() {
  const editor = $('body-editor');
  if (!editor) return;
  if (!editor.childNodes.length) { editor.innerHTML = '<p><br></p>'; return; }
  const loose = Array.from(editor.childNodes).filter(node =>
    node.nodeType === Node.TEXT_NODE && node.textContent.trim()
  );
  loose.forEach(node => {
    const paragraph = document.createElement('p'); paragraph.textContent = node.textContent;
    node.replaceWith(paragraph);
  });
}

function _placeBodyEditorCaret(block, atEnd = false) {
  if (!block) return;
  const range = document.createRange(); range.selectNodeContents(block); range.collapse(!atEnd);
  const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
  _bodyEditorSavedRange = range.cloneRange(); $('body-editor')?.focus({ preventScroll: true });
}

function _guardBodyEditorMarginClick(event) {
  const editor = $('body-editor');
  if (!editor) return;
  const clickedBlock = event.target?.closest?.('p,div,li,h1,h2,h3,h4,blockquote');
  if (clickedBlock && clickedBlock !== editor && editor.contains(clickedBlock)) return;
  const rect = editor.getBoundingClientRect();
  const style = getComputedStyle(editor);
  const left = rect.left + parseFloat(style.paddingLeft || 0);
  const right = rect.right - parseFloat(style.paddingRight || 0);
  const top = rect.top + parseFloat(style.paddingTop || 0);
  const bottom = rect.bottom - parseFloat(style.paddingBottom || 0);
  if (event.clientX >= left && event.clientX <= right && event.clientY >= top && event.clientY <= bottom) return;
  event.preventDefault();
  _ensureBodyEditorBlockStructure();
  const blocks = Array.from(editor.children).filter(el => /^(P|DIV|LI|H[1-4]|BLOCKQUOTE)$/.test(el.tagName));
  if (!blocks.length) return;
  let nearest = blocks[0]; let distance = Infinity;
  blocks.forEach(block => {
    const r = block.getBoundingClientRect();
    const d = Math.abs(event.clientY - (r.top + r.height / 2));
    if (d < distance) { distance = d; nearest = block; }
  });
  const atEnd = event.clientY > nearest.getBoundingClientRect().bottom || event.clientX > right;
  _placeBodyEditorCaret(nearest, atEnd);
}

function _clearBodyEditorMultiSelections() {
  const editor = $('body-editor');
  editor?.querySelectorAll('.body-editor-multi-selection').forEach(mark => {
    const parent = mark.parentNode; while (mark.firstChild) parent.insertBefore(mark.firstChild, mark); mark.remove(); parent.normalize();
  });
}

function _finalizeBodyEditorMultiSelections() {
  $('body-editor')?.querySelectorAll('.body-editor-multi-selection').forEach(mark => mark.classList.remove('body-editor-multi-selection'));
}

function _hideBodyEditorSelectionMenu() {
  const menu = $('body-editor-selection-menu'); if (menu) menu.hidden = true;
}

function _handleBodyEditorSelectionMouseup(event) {
  const editor = $('body-editor');
  const selection = window.getSelection();
  if (!editor || !selection?.rangeCount || selection.isCollapsed || !editor.contains(selection.anchorNode)) {
    _hideBodyEditorSelectionMenu(); return;
  }
  const range = selection.getRangeAt(0);
  const rect = range.getBoundingClientRect();
  _bodyEditorSavedRange = range.cloneRange();
  if ((event.metaKey || event.ctrlKey) && !range.commonAncestorContainer.parentElement?.closest?.('.body-editor-multi-selection')) {
    const marker = document.createElement('span'); marker.className = 'body-editor-multi-selection';
    try { range.surroundContents(marker); } catch (_) { marker.appendChild(range.extractContents()); range.insertNode(marker); }
    selection.removeAllRanges(); _onBodyEditorInput();
  }
  const menu = $('body-editor-selection-menu');
  if (menu && rect.width + rect.height) {
    menu.hidden = false;
    requestAnimationFrame(() => {
      const paper = document.querySelector('.body-editor-page')?.getBoundingClientRect();
      const menuWidth = menu.offsetWidth || 370; const menuHeight = menu.offsetHeight || 38;
      const minLeft = (paper?.left || 0) + 12;
      const maxLeft = Math.max(minLeft, (paper?.right || window.innerWidth) - menuWidth - 12);
      menu.style.left = `${Math.max(minLeft, Math.min(maxLeft, rect.left + rect.width / 2 - menuWidth / 2))}px`;
      const above = rect.top - menuHeight - 16;
      const workspaceTop = document.querySelector('.body-editor-workspace')?.getBoundingClientRect().top || 42;
      menu.style.top = `${above >= workspaceTop + 8 ? above : rect.bottom + 16}px`;
    });
  }
}

let _bodyEditorPendingNoteText = '';
let _bodyEditorPendingNoteAnchor = null;

function addBodyEditorSelectionNote() {
  const editor = $('body-editor');
  const multiText = Array.from(editor.querySelectorAll('.body-editor-multi-selection')).map(el => el.innerText).join('\n…\n');
  _restoreBodyEditorSelection();
  const selection = window.getSelection();
  const selectedText = multiText || (selection && !selection.isCollapsed ? selection.toString() : '');
  if (!selectedText.trim()) { showToast('请先选择要添加笔记的正文'); return; }
  _bodyEditorPendingNoteText = selectedText.trim();
  _bodyEditorPendingNoteAnchor = captureNoteSelectionAnchor(editor, selection);
  $('body-editor-note-quote').textContent = _bodyEditorPendingNoteText.length > 180
    ? `${_bodyEditorPendingNoteText.slice(0, 180)}…` : _bodyEditorPendingNoteText;
  $('body-editor-note-input').value = '';
  $('body-editor-note-composer').hidden = false;
  _hideBodyEditorSelectionMenu();
  requestAnimationFrame(() => $('body-editor-note-input').focus());
}

function closeBodyEditorNoteComposer() {
  const composer = $('body-editor-note-composer'); if (composer) composer.hidden = true;
  _bodyEditorPendingNoteText = '';
  _bodyEditorPendingNoteAnchor = null;
}

async function saveBodyEditorSelectionNote() {
  if (_bodyEditorRecordSession) return;
  const content = ($('body-editor-note-input')?.value || '').trim();
  if (!content) { showToast('请先填写笔记内容'); $('body-editor-note-input')?.focus(); return; }
  const button = $('body-editor-note-save');
  if (button) { button.disabled = true; button.textContent = '保存中…'; }
  const form = new FormData(); form.append('article_id', String(_bodyEditorArticleId));
  form.append('content', content); form.append('selected_text', _bodyEditorPendingNoteText);
  if (_bodyEditorPendingNoteAnchor) form.append('selection_anchor', JSON.stringify(_bodyEditorPendingNoteAnchor));
  try {
    await apiFetch('/api/notes', { method: 'POST', body: form });
    closeBodyEditorNoteComposer(); showToast('笔记已添加，将在阅读页与 Word 批注中显示');
  } catch (error) { showToast(error.message || '保存笔记失败', 'error'); }
  finally { if (button) { button.disabled = false; button.textContent = '保存笔记'; } }
}

function _updateBodyEditorPagination() {
  const editor = $('body-editor'); const container = $('body-editor-page-numbers');
  if (!editor || !container) return;
  cancelAnimationFrame(_bodyEditorPaginationFrame);
  _bodyEditorPaginationFrame = requestAnimationFrame(() => {
    if (_bodyEditorComposing || !editor.getClientRects().length) return;
    // Pagination is optional presentation work. A difficult block must never
    // monopolize the UI thread; fall back to the same editable continuous canvas.
    const deadline = performance.now() + 180;
    const budgetExceeded = {};
    const checkBudget = () => { if (performance.now() > deadline) throw budgetExceeded; };
    const selection = window.getSelection();
    const savedRange = selection?.rangeCount && editor.contains(selection.anchorNode)
      && editor.contains(selection.focusNode) ? selection.getRangeAt(0).cloneRange() : null;
    const scrollHost = $('content-editor-wrapper');
    const scrollTop = scrollHost?.scrollTop;
    // Text offsets survive splitting text nodes and removing temporary spacers.
    const offsetOf = (node, offset) => {
      const element = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
      const scope = element.closest('p,li,h1,h2,h3,h4,h5,h6,blockquote,pre,td,th') || editor;
      const range = document.createRange(); range.selectNodeContents(scope);
      range.setEnd(node, offset);
      return { scope, offset: range.toString().length, emptyOffset: node === scope ? offset : 0 };
    };
    const bookmark = savedRange ? {
      anchor: offsetOf(selection.anchorNode, selection.anchorOffset),
      focus: offsetOf(selection.focusNode, selection.focusOffset),
    } : null;
    editor.querySelectorAll('.body-editor-page-break-spacer').forEach(node => node.remove());
    // Join text nodes split by previous pagination. Without this, every pass
    // leaves more fragments and makes long articles increasingly expensive.
    editor.normalize();
    const { height: pageHeight, gap } = BODY_EDITOR_PAGE_GEOMETRY;
    const cycle = pageHeight + gap;
    const marginPx = side => _bodyEditorMargins[side] * BODY_EDITOR_PAGE_GEOMETRY.pxPerCm;
    const usableHeight = pageHeight - marginPx('top') - marginPx('bottom');
    editor.style.minHeight = _bodyEditorPageMode === 'continuous' ? '720px' : `${pageHeight}px`;
    container.innerHTML = '';
    // The browser may anchor-scroll the editable viewport while spacers are
    // removed/inserted. Never subtract a viewport origin cached before a reflow.
    const editorTop = () => editor.getBoundingClientRect().top;
    const topOf = node => node.getBoundingClientRect().top - editorTop();
    const bottomOf = node => node.getBoundingClientRect().bottom - editorTop();
    const pageFor = top => Math.max(0, Math.floor(top / cycle));
    const contentTop = page => page * cycle + marginPx('top');
    const contentBottom = page => page * cycle + pageHeight - marginPx('bottom');
    const makeSpacer = (tag = 'span') => {
      const spacer = document.createElement(tag);
      spacer.className = 'body-editor-page-break-spacer';
      spacer.contentEditable = 'false'; spacer.setAttribute('aria-hidden', 'true');
      return spacer;
    };
    const moveBlock = (block, targetTop) => {
      const height = targetTop - topOf(block);
      if (height <= 1) return;
      let spacer;
      if (block.tagName === 'TR') {
        spacer = makeSpacer('tr');
        spacer.classList.add('body-editor-table-page-break');
        const cell = document.createElement('td');
        cell.colSpan = Math.max(1, Array.from(block.cells).reduce((sum, cell) => sum + cell.colSpan, 0));
        spacer.appendChild(cell);
      } else spacer = makeSpacer();
      spacer.style.height = `${height}px`;
      block.parentNode.insertBefore(spacer, block);
      // Inserting a block changes collapsed paragraph margins. Measure the
      // result rather than assuming that spacer height equals displacement.
      spacer.style.height = `${Math.max(0, height + targetTop - topOf(block))}px`;
    };
    const charRect = (node, offset) => {
      checkBudget();
      const range = document.createRange();
      range.setStart(node, offset); range.setEnd(node, offset + 1);
      return range.getBoundingClientRect();
    };
    const paginateLines = block => {
      // Work in document order. Finish this paragraph before measuring any
      // following paragraph; long paragraphs must never invalidate later gaps.
      let breaks = 0;
      let previousSplit = null;
      while (breaks < 2000) {
        checkBudget();
        const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
        let node; let split = null;
        while ((node = walker.nextNode())) {
          checkBudget();
          if (node.nodeType === Node.ELEMENT_NODE) {
            if (node.tagName !== 'IMG') continue;
            const top = topOf(node); const page = pageFor(top);
            if (top < contentTop(page) - .5 || bottomOf(node) > contentBottom(page) + .5) {
              split = { image: node, top, target: contentTop(top < contentTop(page) - .5 ? page : page + 1) };
              break;
            }
            continue;
          }
          if (!node.textContent?.trim()) continue;
          const first = charRect(node, 0);
          if (!first.height) continue;
          const page = pageFor(first.top - editorTop());
          const limit = contentBottom(page);
          const last = charRect(node, node.textContent.length - 1);
          if (first.top - editorTop() >= contentTop(page) - .5
              && last.bottom - editorTop() <= limit + .5) continue;
          let low = 0; let high = node.textContent.length - 1;
          if (first.top - editorTop() >= contentTop(page) - .5) {
            while (low < high) {
              const mid = Math.floor((low + high) / 2);
              if (charRect(node, mid).bottom - editorTop() > limit + .5) high = mid;
              else low = mid + 1;
            }
          }
          const rect = charRect(node, low);
          const y = rect.top - editorTop();
          const nextPage = y < contentTop(page) - .5 ? page : page + 1;
          split = { node, offset: low, top: y, target: contentTop(nextPage) };
          break;
        }
        if (!split) break;
        if (previousSplit && Math.abs(previousSplit.top-split.top)<.5 && Math.abs(previousSplit.target-split.target)<.5) throw budgetExceeded;
        previousSplit = {top:split.top,target:split.target};
        const spacer = makeSpacer();
        spacer.classList.add('body-editor-inline-page-break');
        const height = Math.max(0, split.target - split.top);
        spacer.style.height = `${height}px`;
        if (split.image) split.image.before(spacer);
        else {
          const range = document.createRange();
          range.setStart(split.node, split.offset); range.collapse(true); range.insertNode(spacer);
        }
        const tail = split.image || spacer.nextSibling;
        // A block inside an inline formatting span also ends the current line.
        // Account for that line box so the next line starts at the actual margin.
        if (split.image || (tail?.nodeType === Node.TEXT_NODE && tail.textContent.length)) {
          const correction = split.target - (split.image ? topOf(tail) : charRect(tail, 0).top - editorTop());
          spacer.style.height = `${Math.max(0, height + correction)}px`;
        }
        breaks += 1;
      }
    };
    try {
    if (_bodyEditorPageMode === 'paged') {
      const blocks = [];
      const collect = node => {
        checkBudget();
        if (node.nodeType !== Node.ELEMENT_NODE) return;
        if (node.tagName === 'TABLE') {
          blocks.push(...Array.from(node.rows)); return;
        }
        if (node.tagName === 'LI') { blocks.push(node); return; }
        if (!node.querySelector('p,div,h1,h2,h3,h4,h5,h6,blockquote,pre,ul,ol,table')) {
          blocks.push(node); return;
        }
        Array.from(node.children).forEach(collect);
      };
      Array.from(editor.children).forEach(collect);
      blocks.forEach(block => {
        checkBudget();
        const top = topOf(block); const bottom = bottomOf(block);
        const page = pageFor(top);
        if (top < contentTop(page) - .5) moveBlock(block, contentTop(page));
        else if (bottom > contentBottom(page) + .5 && bottom - top <= usableHeight
            && top > contentTop(page) + 1) moveBlock(block, contentTop(page + 1));
        // Ordinary rows stay together; an oversized row continues each cell's
        // text across pages. Word handles table pagination independently.
        if (block.tagName === 'TR') {
          if (bottomOf(block) - topOf(block) > usableHeight) {
            Array.from(block.cells).forEach(paginateLines);
          }
        } else paginateLines(block);
      });
      let maxBottom = marginPx('top');
      Array.from(editor.children).forEach(node => { checkBudget(); maxBottom = Math.max(maxBottom, bottomOf(node)); });
      const pages = Math.max(1, Math.ceil((maxBottom + marginPx('bottom') + gap - .5) / cycle));
      if (pages > 500) throw budgetExceeded;
      editor.style.minHeight = `${pages * cycle - gap}px`;
      container.innerHTML = Array.from({ length: pages }, (_, index) => {
        const top = index * cycle;
        return `<div class="body-editor-page-guide" style="top:${top}px"><i class="tl"></i><i class="tr"></i><i class="bl"></i><i class="br"></i></div>
          <span style="top:${top + pageHeight - 45}px">第 ${index + 1} 页</span>`;
      }).join('');
    }
    } catch (error) {
      if (error !== budgetExceeded) throw error;
      editor.querySelectorAll('.body-editor-page-break-spacer').forEach(node => node.remove());
      editor.normalize();
      _bodyEditorPageMode = 'continuous';
      editor.style.minHeight = '720px';
      container.replaceChildren();
      editor.closest('.body-editor-page')?.classList.add('continuous-mode');
      _syncBodyEditorPageSettingsUi();
      if (typeof showToast === 'function') showToast('已切换连续显示，正文可继续编辑');
    }
    if (bookmark) {
      const pointAt = point => {
        const scope = point.scope.isConnected ? point.scope : editor;
        let offset = point.offset;
        const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
        let node; let last = null;
        while ((node = walker.nextNode())) {
          last = node;
          if (offset <= node.textContent.length) return [node, offset];
          offset -= node.textContent.length;
        }
        return last ? [last, last.textContent.length] : [scope, Math.min(point.emptyOffset, scope.childNodes.length)];
      };
      const anchor = pointAt(bookmark.anchor); const focus = pointAt(bookmark.focus);
      selection.setBaseAndExtent(...anchor, ...focus);
      _bodyEditorSavedRange = selection.getRangeAt(0).cloneRange();
    }
    if (scrollHost && scrollTop !== undefined) scrollHost.scrollTop = scrollTop;
    if (_bodyEditorRecordSession?.openingAnchor) _restoreBodyEditorScrollAnchor(editor, scrollHost, _bodyEditorRecordSession.openingAnchor);
  });
}

async function exportBodyAsWord() {
  if (_bodyEditorRecordSession) return;
  const articleId = Number(_bodyEditorArticleId || 0);
  if (!articleId) return;
  const button = document.querySelector('.editor-export-btn');
  try {
    if (button) { button.disabled = true; button.textContent = '正在导出…'; }
    await _bodyEditorLayoutPromise;
    while (_bodyEditorImageUploads.size) await Promise.all(Array.from(_bodyEditorImageUploads));
    if (_bodyEditorPageMode === 'paged') {
      _updateBodyEditorPagination();
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    }
    _finalizeBodyEditorMultiSelections();
    const response = await fetch(`/api/articles/${articleId}/export.docx`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: $('body-editor-document-title')?.value,
        content: sanitizeBodyHtml(_bodyEditorExportHtml()),
        margins: { ..._bodyEditorMargins },
      })
    });
    if (!response.ok) throw new Error((await response.json().catch(() => ({}))).detail || '导出失败');
    const blob = await response.blob(); const url = ApexDownloads.objectURL(blob);
    const link = document.createElement('a'); link.href = url;
    link.download = `${($('body-editor-document-title')?.value || '未命名知识').replace(/[\\/:*?\"<>|]/g, '_')}.docx`;
    link.click(); recordApexDownload(link.download, 'export', '知识库文档编辑'); setTimeout(() => URL.revokeObjectURL(url), 1000); showToast('Word 文档已导出');
  } catch (error) { alert(`导出 Word 失败：${error.message}`); }
  finally { if (button) { button.disabled = false; button.textContent = '导出 Word'; } }
}

/* 缩进：首行缩进 / 悬挂缩进 / 清除缩进 */
function applyIndent(type) {
  const editor = $('body-editor');
  if (!editor) return;

  // 获取当前选区内所有段落元素
  const sel = window.getSelection();
  let paras = [];

  if (sel && sel.rangeCount > 0) {
    const range = sel.getRangeAt(0);
    // 如果选区折叠（无选中文字），只处理当前段落
    if (range.collapsed) {
      let node = range.startContainer;
      while (node && node !== editor) {
        if (node.nodeType === 1 && ['P','DIV','LI','H1','H2','H3','H4'].includes(node.tagName)) {
          paras.push(node);
          break;
        }
        node = node.parentNode;
      }
    } else {
      // 有选中，找范围内所有块级元素
      const walker = document.createTreeWalker(editor, NodeFilter.SHOW_ELEMENT);
      let el = walker.nextNode();
      while (el) {
        if (['P','DIV','LI','H1','H2','H3','H4'].includes(el.tagName) &&
            range.intersectsNode(el)) {
          paras.push(el);
        }
        el = walker.nextNode();
      }
    }
  }

  // 若没找到，尝试处理编辑器所有直接子块
  if (paras.length === 0) {
    paras = Array.from(editor.children).filter(el =>
      ['P','DIV','H1','H2','H3','H4'].includes(el.tagName)
    );
  }

  paras.forEach(p => {
    if (type === 'first') {
      const amount = Math.max(0, Math.min(12, Number($('first-line-indent-value')?.value) || 2));
      p.style.textIndent = `${amount}em`;
      p.style.paddingLeft = '';
    } else if (type === 'hanging') {
      p.style.textIndent = '-2em';
      p.style.paddingLeft = '2em';
    } else {
      p.style.textIndent = '0';
      p.style.paddingLeft = '';
    }
  });

  editor.focus();
  _onBodyEditorInput();
}

/* 行距调整：对选区内所有段落设置 line-height */
function changeLineHeight(value) {
  const editor = $('body-editor');
  if (!editor || !value) return;

  const sel = window.getSelection();
  let paras = [];

  if (sel && sel.rangeCount > 0) {
    const range = sel.getRangeAt(0);
    if (range.collapsed) {
      let node = range.startContainer;
      while (node && node !== editor) {
        if (node.nodeType === 1 && ['P','DIV','LI','H1','H2','H3','H4'].includes(node.tagName)) {
          paras.push(node);
          break;
        }
        node = node.parentNode;
      }
    } else {
      const walker = document.createTreeWalker(editor, NodeFilter.SHOW_ELEMENT);
      let el = walker.nextNode();
      while (el) {
        if (['P','DIV','LI','H1','H2','H3','H4'].includes(el.tagName) &&
            range.intersectsNode(el)) {
          paras.push(el);
        }
        el = walker.nextNode();
      }
    }
  }

  if (paras.length === 0) {
    // 未选中时，全部段落应用
    paras = Array.from(editor.querySelectorAll('p, div, li, h1, h2, h3, h4'));
    if (paras.length === 0) paras = [editor];
  }

  paras.forEach(p => { p.style.lineHeight = value; });
  editor.focus();
  _onBodyEditorInput();
  // 重置行距下拉
  setTimeout(() => { $('line-height-select').value = ''; }, 50);
}

/* ── 格式刷 ── */
let _painterFormat = null; // 存储复制的格式
let _painterActive = false;

function toggleFormatPainter() {
  const btn = $('fmt-painter');
  const editor = $('body-editor');
  if (!editor) return;

  if (_painterActive) {
    _deactivateFormatPainter();
    return;
  }

  _restoreBodyEditorSelection();
  _painterFormat = _captureBodyEditorFormat();
  if (!_painterFormat) { showToast('请先把光标放在源文字中，或选中带格式的文字'); return; }

  _painterActive = true;
  btn.classList.add('format-btn-active');
  editor.style.cursor = 'crosshair';
  editor.addEventListener('mouseup', _handleBodyEditorPainterMouseup);
  showToast('格式刷已激活，请选中要应用格式的文字');
}

function _handleBodyEditorPainterMouseup() {
  // 等浏览器完成本次拖选后再读取选区。
  window.setTimeout(() => _applyPainterFormat(), 0);
}

function _unwrapBodyEditorFormatElement(element) {
  const parent = element?.parentNode;
  if (!parent) return;
  while (element.firstChild) parent.insertBefore(element.firstChild, element);
  element.remove();
}

function _replaceBodyEditorListType(list, tag) {
  if (!list || list.tagName.toLowerCase() === tag) return list;
  const replacement = document.createElement(tag);
  Array.from(list.attributes).forEach(attribute => replacement.setAttribute(attribute.name, attribute.value));
  while (list.firstChild) replacement.appendChild(list.firstChild);
  list.replaceWith(replacement);
  return replacement;
}

function _mergeAdjacentBodyEditorLists(list) {
  if (!list) return list;
  let previous = list.previousElementSibling;
  if (previous?.tagName === list.tagName
      && previous.classList.contains('legal-outline-list')
      && previous.dataset.listSeries === list.dataset.listSeries) {
    while (list.firstChild) previous.appendChild(list.firstChild);
    list.remove();
    list = previous;
  }
  const next = list.nextElementSibling;
  if (next?.tagName === list.tagName
      && next.classList.contains('legal-outline-list')
      && next.dataset.listSeries === list.dataset.listSeries) {
    while (next.firstChild) list.appendChild(next.firstChild);
    next.remove();
  }
  return list;
}

function _applyBodyEditorPainterListFormat(blocks, format) {
  if (!format.listType || !['ol', 'ul'].includes(format.listType)) return blocks;
  const editor = $('body-editor');
  const level = Math.max(1, Math.min(BODY_EDITOR_LIST_MAX_LEVEL, Number(format.listLevel) || 1));
  const series = format.listSeries || _newBodyEditorListSeries();
  const results = [];

  blocks.forEach(block => {
    if (!block?.isConnected || !editor.contains(block)) return;
    if (block.tagName === 'LI' && ['OL', 'UL'].includes(block.parentElement?.tagName)) {
      const list = _replaceBodyEditorListType(block.parentElement, format.listType);
      list.dataset.listSeries = series;
      block.dataset.listLevel = String(level);
      _mergeAdjacentBodyEditorLists(list);
      results.push(block);
      return;
    }

    if (!['P', 'DIV', 'H1', 'H2', 'H3', 'H4', 'BLOCKQUOTE'].includes(block.tagName)) return;
    const item = document.createElement('li');
    item.dataset.listLevel = String(level);
    while (block.firstChild) item.appendChild(block.firstChild);

    let list = block.previousElementSibling;
    if (list?.tagName.toLowerCase() !== format.listType
        || !list.classList.contains('legal-outline-list')
        || list.dataset.listSeries !== series) {
      list = document.createElement(format.listType);
      list.className = 'legal-outline-list';
      list.dataset.listSeries = series;
      block.before(list);
    }
    list.appendChild(item);
    block.remove();
    _mergeAdjacentBodyEditorLists(list);
    results.push(item);
  });

  _normalizeBodyEditorLists();
  return results.length ? results : blocks;
}

function _applyPainterFormat() {
  if (!_painterActive || !_painterFormat) return;

  const editor = $('body-editor');
  const sel = window.getSelection();
  if (!editor || !sel?.rangeCount || sel.isCollapsed || !editor.contains(sel.anchorNode)) return;

  const fmt = _painterFormat;
  const range = sel.getRangeAt(0).cloneRange();
  const blocks = _bodyEditorBlocksForRange(range);

  const fragment = range.extractContents();
  fragment.querySelectorAll('b,strong,i,em,u,s,del,font').forEach(_unwrapBodyEditorFormatElement);
  fragment.querySelectorAll('span').forEach(span => {
    span.removeAttribute('style');
    if (!span.attributes.length) _unwrapBodyEditorFormatElement(span);
  });

  const wrapper = document.createElement('span');
  wrapper.className = 'body-editor-painted-format';
  wrapper.style.fontWeight = fmt.fontWeight || '';
  wrapper.style.fontStyle = fmt.fontStyle || '';
  wrapper.style.textDecoration = fmt.textDecoration || 'none';
  wrapper.style.fontSize = fmt.fontSize || '';
  wrapper.style.fontFamily = fmt.fontFamily || '';
  wrapper.style.color = fmt.color || '';
  wrapper.style.backgroundColor = fmt.backgroundColor || 'transparent';
  wrapper.appendChild(fragment);
  range.insertNode(wrapper);

  const formattedBlocks = _applyBodyEditorPainterListFormat(blocks, fmt);
  formattedBlocks.forEach(block => {
    block.style.textIndent = fmt.textIndent || '';
    block.style.paddingLeft = fmt.paddingLeft || '';
    block.style.lineHeight = fmt.blockLineHeight || '';
    block.style.textAlign = fmt.textAlign || '';
    block.style.marginBottom = fmt.marginBottom || '';
  });

  const updated = document.createRange();
  updated.selectNodeContents(wrapper);
  sel.removeAllRanges();
  sel.addRange(updated);
  _bodyEditorSavedRange = updated.cloneRange();
  _onBodyEditorInput();
  // 保留已复制的格式，支持一次复制后连续使用 ⌘⇧V 粘贴到多个位置。
  // 只关闭本次鼠标格式刷的选择状态，避免后续点击误触发应用。
  _deactivateFormatPainter(false);
  showToast('格式已应用，可继续粘贴格式');
}

/* 通过计算后的 px 值设置字号（用于格式刷） */
function changeFontSizeByComputed(pxSize) {
  if (!pxSize) return;
  const editor = $('body-editor');
  document.execCommand('fontSize', false, '7');
  const fontElements = editor.getElementsByTagName('font');
  for (let i = 0; i < fontElements.length; i++) {
    if (fontElements[i].size === '7') {
      fontElements[i].removeAttribute('size');
      fontElements[i].style.fontSize = pxSize;
    }
  }
}

async function saveBody(options = {}) {
  if (_bodyEditorSaving) return false;
  if (_bodyEditorReturnContext?.layout && !options.word) return false;
  if (_bodyEditorRecordSession) {
    _finalizeBodyEditorMultiSelections();
    const session = _bodyEditorRecordSession;
    const content = sanitizeBodyHtml(_bodyEditorContentHtml());
    const title = $('body-editor-document-title')?.value.trim() || '';
    if (!session.apply({content, title})) { showToast('原记录已关闭，请重新打开后编辑'); return false; }
    _bodyEditorDirty = false;
    closeEditBodyModal(true);
    return true;
  }
  _bodyEditorSaving = true;
  const lockedArticleId = Number(_bodyEditorArticleId || 0);
  const returnContext = _bodyEditorReturnContext;
  const closeAfter = options.closeAfter !== false;
  const editor = $('body-editor');
  const saveBtn = document.querySelector('#edit-body-modal .editor-save-btn');
  const saveBtnLabel = saveBtn?.querySelector('span');
  _finalizeBodyEditorMultiSelections();

  try { await _bodyEditorLayoutPromise; } catch (_) { /* use current layout */ }
  if (Number(_bodyEditorArticleId || 0) !== lockedArticleId) {
    _bodyEditorSaving = false;
    return false;
  }

  if (_bodyEditorImageUploads.size) {
    if (saveBtn) saveBtn.disabled = true;
    if (saveBtnLabel) saveBtnLabel.textContent = '正在上传图片…';
    let uploadsOk = true;
    while (_bodyEditorImageUploads.size) {
      const results = await Promise.all(Array.from(_bodyEditorImageUploads));
      uploadsOk = uploadsOk && results.every(Boolean);
    }
    if (!uploadsOk) showToast('部分图片未能粘贴，已从正文中移除', 'error');
  }
  if (options.word && (returnContext !== _bodyEditorReturnContext || lockedArticleId !== Number(_bodyEditorArticleId))) {
    _bodyEditorSaving = false;
    return false;
  }
  const rawHtml = options.word?.html ?? _bodyEditorContentHtml();
  const savedRevision = _bodyEditorEditRevision;
  const savedMargins = { ...(options.word?.margins || _bodyEditorMargins) };
  const baseContent = _bodyEditorServerContent;
  const baseTitle = _bodyEditorInitialTitle;

  // 空内容检查：去掉全空 <p><br></p> 的情况
  const textOnly = editor.innerText.trim();
  const titleInput = $('body-editor-document-title');
  const rawTitle = options.word?.title ?? (titleInput?.value || '');
  const editedTitle = rawTitle.trim() || '未命名知识';

  // 保存目标在打开编辑器时已经锁定，不能再从会随标签/异步加载变化的
  // 全局“当前文章”推断，否则可能把正文写入另一篇文章。
  const articleId = Number(_bodyEditorArticleId || 0);
  if (!articleId) {
    alert('无法获取文章信息，请重试');
    _bodyEditorSaving = false;
    return;
  }

  let committed = false;
  try {
    if (saveBtn) {
      saveBtn.disabled = true;
      if (saveBtnLabel) saveBtnLabel.textContent = '保存中…';
    }
    // 净化 HTML 后直接保存（统一 HTML 存储格式）
    const cleanHtml = options.word && options.keepBody ? baseContent : sanitizeBodyHtml(rawHtml);

    const saved = await apiFetch(`/api/articles/${articleId}/editor`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: editedTitle, content: cleanHtml, margins: savedMargins, base_content: baseContent, base_title: baseTitle,
        word_reading_html: options.word?.readingHtml ? sanitizeBodyHtml(options.word.readingHtml) : undefined,
        word_package: options.word?.package, word_native: options.word?.native, base_word_revision: options.word?.baseWordRevision }),
      timeoutMs: 45000,
    });
    committed = true;
    if (options.word && (returnContext !== _bodyEditorReturnContext || articleId !== Number(_bodyEditorArticleId))) {
      state.bodyCache.delete(articleId);
      return true;
    }
    const savedTitle = saved.title;
    if (savedTitle !== baseTitle) {
      loadLawDirectory();
      if (state.view === 'laws') loadArticles();
    }
    const savedContent = saved.content;
    const readerContent = saved.word_reading_html ?? savedContent;
    if (options.word) options.word.savedWordRevision = saved.word_revision;

    // 清除缓存（内容已更新）
    state.bodyCache.delete(articleId);

    _bodyEditorServerContent = saved.content;
    if (options.word) {
      _setBodyEditorWordContent({html: options.keepBody ? rawHtml : savedContent, title: savedTitle, margins: savedMargins});
    }
    _bodyEditorInitialHtml = options.word ? _bodyEditorContentHtml() : rawHtml;
    _bodyEditorInitialTitle = savedTitle;
    // The service normalizes titles. Keep its acknowledged value as the next
    // conflict baseline, without replacing edits made while the save was pending.
    if (titleInput && titleInput.value === rawTitle) titleInput.value = savedTitle;
    _bodyEditorInitialMargins = savedMargins;
    _bodyEditorDirty = savedRevision !== _bodyEditorEditRevision || _bodyEditorHasChanges();
    if (!_bodyEditorDirty) {
      try { localStorage.removeItem(_getBodyEditorDraftKey()); } catch (_) { /* ignore */ }
      _updateBodyEditorSaveState('已保存至知识库', 'saved');
      _bodyEditorSessions.delete(Number(articleId));
      if (closeAfter) closeEditBodyModal(true);
    } else {
      _updateBodyEditorSaveState('保存期间有新修改，请再次保存', 'dirty');
      try { localStorage.setItem(_getBodyEditorDraftKey(), JSON.stringify({ html: _bodyEditorContentHtml(), baseContent: _bodyEditorServerContent, margins: _bodyEditorMargins, savedAt: Date.now() })); } catch (_) { /* ignore */ }
    }

    // 更新状态
    if (state.currentArticle && Number(state.currentArticle.id) === articleId) {
      state.currentArticle.content = savedContent;
      state.currentArticle.word_reading_html = saved.word_reading_html;
      state.currentArticle.title = savedTitle;
    }

    // 根据当前模式更新页面显示
    const detailBody = $('detail-body');
    if (detailBody && returnContext?.type === 'detail' && Number(currentArticleId) === articleId) {
      // 弹窗模式
      const renderedBody = renderBodyContentWithToc(readerContent, _bodyEditorIsWebArticle);
      detailBody.innerHTML = renderedBody.html;
      if ($('detail-title')) $('detail-title').textContent = savedTitle;
      $('detail-modal-content')?.setAttribute('data-title', savedTitle);
      refreshModalSidebarToc(renderedBody.toc);
      enhancePdfPageGalleries(detailBody);
      // 重新设置文本选中功能
      setupTextSelection();
      await loadNotes(articleId);
    } else {
      // 标签页模式：查找标签页中的正文元素
      const owningTab = tabState.tabs.find(tab => tab.type === TAB_TYPES.ARTICLE && Number(tab.data?.articleId) === Number(articleId));
      const tabBody = owningTab ? document.querySelector(`#${CSS.escape(owningTab.id)} .tab-article-body-text`) : null;
      if (tabBody) {
        const renderedBody = renderBodyContentWithToc(readerContent, _bodyEditorIsWebArticle);
        tabBody.innerHTML = renderedBody.html;
        refreshTabSidebarToc(owningTab.id, renderedBody.toc);
        enhancePdfPageGalleries(tabBody);
        // 重新设置文本选中功能（标签页）
        const activeTabId = owningTab?.id;
        if (activeTabId && activeTabId !== 'main') {
          setupTabTextSelection(activeTabId);
          await loadNotesForTab(activeTabId, articleId);
        }
      }
    }

    const articleTab = tabState.tabs.find(tab => tab.type === TAB_TYPES.ARTICLE && Number(tab.data?.articleId) === Number(articleId));
    if (articleTab) {
      articleTab.title = savedTitle;
      const title = $(articleTab.id)?.querySelector('.tab-article-title');
      if (title) title.textContent = title.title = savedTitle;
      if (articleTab.data?.article) {
        articleTab.data.article.content = savedContent;
        articleTab.data.article.word_reading_html = saved.word_reading_html;
        articleTab.data.article.title = savedTitle;
      }
    }
    renderTabs(); saveTabsState();
    showToast('文章已保存');
    return true;
  } catch (e) {
    if (committed) {
      showToast(`正文已保存，但阅读页刷新失败：${e.message || '请重新打开文章'}`, 'error');
      return true;
    }
    if (options.word) throw e; // Keep the unsaved Word session open, including on HTTP 409.
    // 任何失败都立即落一份草稿；即使服务暂时不可用，用户的编辑也不会丢失。
    try { localStorage.setItem(_getBodyEditorDraftKey(), JSON.stringify({ html: _bodyEditorContentHtml(), baseContent: _bodyEditorServerContent, margins: _bodyEditorMargins, savedAt: Date.now() })); } catch (_) { /* ignore */ }
    _bodyEditorDirty = true;
    _updateBodyEditorSaveState('保存未完成，草稿已保存在本机', 'dirty');
    const message = _isBodySaveNetworkError(e)
      ? '暂时无法连接知识库服务。正文已安全保存在本机草稿中，请稍后再次点击“保存正文”。'
      : `正文保存失败：${e.message || '未知错误'}\n\n正文已保存在本机草稿中。`;
    alert(message);
    return false;
  } finally {
    _bodyEditorSaving = false;
    if (saveBtn) {
      saveBtn.disabled = false;
      if (saveBtnLabel) saveBtnLabel.textContent = '保存正文';
    }
  }
}

function _isBodySaveNetworkError(error) {
  const name = String(error?.name || '').toLowerCase();
  const message = String(error?.message || error || '').toLowerCase();
  return name === 'aborterror'
    || /load failed|failed to fetch|network|网络|连接|offline|abort|timeout|超时/.test(message);
}

function _waitForBodySaveRetry(delayMs) {
  return new Promise(resolve => window.setTimeout(resolve, delayMs));
}

async function _saveArticleBodyWithRetry(articleId, cleanHtml) {
  const request = () => apiFetch(`/api/articles/${articleId}/content`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content: cleanHtml }),
    timeoutMs: 45000,
  });

  let lastError = null;
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      return await request();
    } catch (error) {
      lastError = error;
      if (!_isBodySaveNetworkError(error) || attempt === 2) throw error;
      _updateBodyEditorSaveState(attempt === 0 ? '连接中断，正在等待服务恢复…' : '正在重新尝试保存…', 'dirty');

      // 服务更新/重启通常只持续数秒；轮询恢复状态后再执行幂等 PUT。
      let reachable = false;
      for (let probe = 0; probe < 6; probe += 1) {
        await _waitForBodySaveRetry(probe === 0 ? 450 : 800);
        if (await isServerReachable(1800)) {
          reachable = true;
          break;
        }
      }
      if (!reachable && attempt === 1) throw lastError;
    }
  }
  throw lastError || new Error('正文保存失败');
}
