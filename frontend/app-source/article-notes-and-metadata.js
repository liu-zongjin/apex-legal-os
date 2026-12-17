
/* ─────────────────────────────────────────────
   笔记功能
───────────────────────────────────────────── */
async function loadNotes(articleId) {
  const panel = $('notes-list');
  if (!panel) return;
  const request = panel.noteRequest = Symbol();
  const reader = $('detail-modal').articleRequest;
  const isCurrent = () => request === panel.noteRequest && reader === $('detail-modal').articleRequest
    && Number(currentArticleId) === Number(articleId);
  try {
    const notes = await apiFetch(`/api/notes/${articleId}`);
    if (!isCurrent()) return;
    const displayNotes = await renderArticleNoteAnchors(notes, null, isCurrent);
    if (isCurrent()) renderNotes(displayNotes);
  } catch (e) {
    console.error('加载笔记失败:', e);
    if (isCurrent()) renderNotes([]);
  }
}

function renderNotes(notes) {
  const container = $('notes-list');
  if (notes.length === 0) {
    container.innerHTML = '<div class="notes-empty">暂无笔记</div>';
    return;
  }

  // 使用 DocumentFragment 批量插入DOM
  const fragment = document.createDocumentFragment();

  notes.forEach((note, index) => {
    const datetime = new Date(note.created_at);
    const dateStr = datetime.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' });
    const timeStr = datetime.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
    const pdfPage = pdfPageFromNote(note);
    const hasSelectedText = note.selected_text && note.selected_text.trim() !== '';
    const hasQuote = hasSelectedText || pdfPage > 0;
    const quoteLabel = pdfPage > 0 ? pdfPageNoteQuoteLabel(note) : (note.selected_text || '');
    const noteIndex = index + 1;

    const noteEl = document.createElement('div');
    noteEl.className = `note-item ${hasQuote ? 'clickable' : ''}`;
    noteEl.dataset.noteId = String(note.id);
    noteEl.dataset.noteIndex = String(noteIndex);
    if (hasQuote) {
      noteEl.onclick = () => {
        if (!noteEl.classList.contains('editing')) jumpToNote(note.id);
      };
    }
    noteEl.innerHTML = `
      ${renderReaderNoteIndex(noteIndex, hasQuote)}
      <div class="note-content">${escapeHtml(note.content)}</div>
      ${hasQuote ? `<div class="note-selected-text">${escapeHtml(quoteLabel)}</div>` : ''}
      <div class="note-time">
        <span>${dateStr} ${timeStr}</span>
        <button class="note-edit-btn" onclick="event.stopPropagation(); startEditNote(${note.id}, event)" title="编辑笔记">
          <svg viewBox="0 0 16 16"><path d="M3 11.5l.6-2.6L10.8 1.7a1.2 1.2 0 011.7 0l1.8 1.8a1.2 1.2 0 010 1.7L7.1 12.4 4.5 13 3 11.5z" stroke="currentColor" stroke-width="1.3" fill="none" stroke-linejoin="round"/><path d="M9.8 2.8l3.4 3.4" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>
        </button>
        <button class="note-delete-btn" onclick="event.stopPropagation(); deleteNote(${note.id})" title="删除笔记">
          <svg viewBox="0 0 16 16"><path d="M2 4h12M5 4V2.5h6V4M6 7v5M10 7v5M3 4l1 9.5a1 1 0 001 1h6a1 1 0 001-1L13 4" stroke="currentColor" stroke-width="1.4" fill="none" stroke-linecap="round"/></svg>
        </button>
      </div>
    `;

    fragment.appendChild(noteEl);
  });

  container.innerHTML = '';
  container.appendChild(fragment);
}

async function renderArticleNoteAnchors(notes, activeNoteId = null, isCurrent = () => true) {
  const bodyEl = $('detail-body');
  if (!bodyEl) return notes || [];
  if (bodyEl.pdfLayersReady) await bodyEl.pdfLayersReady;
  if (!isCurrent()) return [];
  return applyArticleNoteAnchors(bodyEl, notes, {activeNoteId, onClickNote: scrollToNoteCard});
}

function scrollToNoteCard(noteId) {
  const panel = $('notes-panel');
  if (panel) panel.classList.remove('hidden');
  const listEl = $('notes-list');
  const noteEl = getNoteElementById(listEl, noteId);
  if (!noteEl) return;

  listEl.querySelectorAll('.note-item.active').forEach(el => el.classList.remove('active'));
  noteEl.classList.add('active');
  scrollReaderToCenter(noteEl);
}

function scrollToBodyNoteAnchor(noteId) {
  const bodyEl = $('detail-body');
  const anchor = bodyEl?.querySelector(`.note-anchor[data-note-id="${CSS.escape(String(noteId))}"]`);
  if (!anchor) {
    showToast('未定位到对应正文片段，可能是原文格式或换行差异', 'warning');
    return;
  }

  scrollReaderToCenter(anchor);
}

async function addNote() {
  const input = $('note-input');
  const reader = $('detail-modal').articleRequest;
  if (!reader || input.savingNote === reader) return;
  const draft = input.value;
  const content = draft.trim();
  if (!content) {
    alert('请输入笔记内容');
    return;
  }

  input.savingNote = reader;
  const articleId = currentArticleId;
  const anchor = state.noteSelectionAnchor;
  try {
    const form = new FormData();
    form.append('article_id', articleId);
    form.append('content', content);
    const pendingPage = Number(state.pendingPdfPageNote) || 0;
    if (state.noteSelectedText && state.noteSelectionAnchor) {
      form.append('selected_text', state.noteSelectedText);
      form.append('selection_anchor', JSON.stringify(state.noteSelectionAnchor));
    } else if (pendingPage > 0) {
      form.append('selected_text', '');
      form.append('selection_anchor', JSON.stringify({ version: 2, pdf_page: pendingPage }));
    } else {
      form.append('selected_text', state.noteSelectedText || '');
      if (state.noteSelectionAnchor) form.append('selection_anchor', JSON.stringify(state.noteSelectionAnchor));
    }

    await apiFetch('/api/notes', { method: 'POST', body: form });

    if (reader !== $('detail-modal').articleRequest) return;
    if (input.value === draft) input.value = '';
    if (state.noteSelectionAnchor === anchor && (Number(state.pendingPdfPageNote) || 0) === pendingPage) {
      state.noteSelectedText = '';
      state.noteSelectionAnchor = null;
      state.pendingPdfPageNote = 0;
      input.placeholder = '添加笔记…';
    }
    await loadNotes(articleId);
  } catch (e) {
    alert('保存笔记失败：' + e.message);
  } finally {
    if (input.savingNote === reader) delete input.savingNote;
  }
}

function startEditNote(noteId, event) {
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
        <button class="note-edit-save" onclick="saveEditedNote(${noteId}, event)">保存</button>
        <button class="note-edit-cancel" onclick="cancelEditNote(event)">取消</button>
      </div>
    `;
    const textarea = contentEl.querySelector('.note-edit-textarea');
    if (textarea) {
      textarea.focus();
      textarea.setSelectionRange(textarea.value.length, textarea.value.length);
    }
  }
}

function cancelEditNote(event) {
  if (event) event.stopPropagation();
  loadNotes(currentArticleId);
}

async function saveEditedNote(noteId, event) {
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
    await loadNotes(currentArticleId);
    showToast('笔记已更新');
  } catch (e) {
    alert('保存修改失败：' + e.message);
  }
}

async function deleteNote(noteId) {
  if (!confirm('确定要删除这条笔记吗？')) return;

  try {
    await apiFetch(`/api/notes/${noteId}`, { method: 'DELETE' });
    await loadNotes(currentArticleId);
  } catch (e) {
    alert('删除笔记失败：' + e.message);
  }
}

function toggleNotesPanel() {
  notesVisible = !notesVisible;
  const panel = $('notes-panel');
  if (notesVisible) {
    panel.classList.remove('hidden');
  } else {
    panel.classList.add('hidden');
  }
}

/* ─────────────────────────────────────────────
   置顶功能
───────────────────────────────────────────── */
async function togglePinned(articleId, pinned) {
  try {
    const form = new FormData();
    form.append('pinned', pinned);
    const params = new URLSearchParams({ pin_scope: generateArticleListPinScope() });
    let url = `/api/articles/${articleId}/pinned?${params}`;
    await apiFetch(url, { method: 'PUT', body: form });
    loadArticles();
  } catch (e) {
    alert('更新置顶状态失败：' + e.message);
  }
}

/* ─────────────────────────────────────────────
   编辑作者功能
───────────────────────────────────────────── */

// 缓存所有作者列表（弹窗打开时加载一次）
let _allAuthors = null;
let _authorSuggestHighlight = -1; // 键盘高亮索引

async function openEditAuthorModal(currentAuthor) {
  $('edit-author-modal').classList.add('open');
  $('edit-author-input').value = currentAuthor || '';
  hideAuthorDropdown();

  // 加载作者列表（只加载一次，缓存复用）
  if (!_allAuthors) {
    try {
      _allAuthors = await apiFetch('/api/authors');
    } catch (e) {
      _allAuthors = [];
    }
  }

  // 渲染 Top5 常用作者备选
  const bar = $('author-suggestions-bar');
  const list = $('author-suggestions-list');
  const top5 = (_allAuthors || []).slice(0, 5);
  if (top5.length > 0) {
    list.innerHTML = top5.map(a =>
      `<button type="button" class="author-suggest-chip" data-name="${escapeHtml(a.author)}" onclick="selectAuthorSuggestion(this.dataset.name)">
        <svg width="12" height="12" viewBox="0 0 16 16"><path d="M8 2.5l1.5 3 3.5.5-2.5 2.5.5 3.5-3-1.5-3 1.5.5-3.5-2.5-2.5 3.5-.5z" fill="currentColor"/></svg>
        ${escapeHtml(a.author)}<span class="chip-count">${a.count}</span>
      </button>`
    ).join('');
    bar.style.display = 'block';
  } else {
    bar.style.display = 'none';
  }

  setTimeout(() => $('edit-author-input').focus(), 50);
}

function closeEditAuthorModal() {
  $('edit-author-modal').classList.remove('open');
  hideAuthorDropdown();
}

// 选中备选作者（直接填入输入框）
function selectAuthorSuggestion(name) {
  $('edit-author-input').value = name;
  hideAuthorDropdown();
  $('edit-author-input').focus();
}

// 隐藏下拉列表
function hideAuthorDropdown() {
  const dd = $('author-dropdown');
  if (dd) { dd.style.display = 'none'; dd.innerHTML = ''; }
  _authorSuggestHighlight = -1;
}

// 输入时实时过滤
function filterAuthorSuggestions(q) {
  const dd = $('author-dropdown');
  if (!q.trim() || !_allAuthors) { hideAuthorDropdown(); return; }
  const kw = q.trim();
  const matched = (_allAuthors || []).filter(a => a.author.includes(kw)).slice(0, 10);
  if (matched.length === 0) { hideAuthorDropdown(); return; }
  _authorSuggestHighlight = -1;
  dd.innerHTML = matched.map((a, i) =>
    `<div class="author-dropdown-item" data-idx="${i}" data-name="${escapeHtml(a.author)}" onmousedown="selectAuthorSuggestion(this.dataset.name)">${escapeHtml(a.author)}<span style="float:right;color:#aaa;font-size:12px;">${a.count}篇</span></div>`
  ).join('');
  dd.style.display = 'block';
}

// 键盘上下方向键 + 回车选中
function handleAuthorKeydown(e) {
  const dd = $('author-dropdown');
  const items = dd ? dd.querySelectorAll('.author-dropdown-item') : [];
  if (dd && dd.style.display !== 'none' && items.length > 0) {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      _authorSuggestHighlight = Math.min(_authorSuggestHighlight + 1, items.length - 1);
      items.forEach((el, i) => el.classList.toggle('highlighted', i === _authorSuggestHighlight));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      _authorSuggestHighlight = Math.max(_authorSuggestHighlight - 1, 0);
      items.forEach((el, i) => el.classList.toggle('highlighted', i === _authorSuggestHighlight));
    } else if (e.key === 'Enter' && _authorSuggestHighlight >= 0) {
      e.preventDefault();
      selectAuthorSuggestion(items[_authorSuggestHighlight].dataset.name || items[_authorSuggestHighlight].textContent.split('\n')[0].trim());
    } else if (e.key === 'Escape') {
      hideAuthorDropdown();
    }
  } else if (e.key === 'Enter') {
    saveAuthor();
  }
}

function updateReaderAuthor(articleId, author) {
  if (!author) return;
  const owns = article => Number(article?.id) === Number(articleId);
  const tabs = tabState.tabs.filter(tab => tab.type === TAB_TYPES.ARTICLE && owns(tab.data?.article));
  const listed = state.articles?.find(owns);
  const articles = [listed, state.currentArticle, ...tabs.map(tab => tab.data.article)].filter(owns);
  const tag = '作者:' + author;
  if (articles.length && articles.every(a => a.tags?.includes(tag))) return;
  for (const article of articles) {
    article.tags = [tag, ...(article.tags || []).filter(t => !t.startsWith('作者:'))];
  }
  function refreshMeta(element, article) {
    if (!element) return;
    element.innerHTML = renderArticleDetailMeta(article);
    setupArticleTagRows(element);
  }
  for (const tab of tabs) refreshMeta($(tab.id)?.querySelector('.tab-article-meta'), tab.data.article);
  if (owns(state.currentArticle) && $('detail-modal')?.classList.contains('open')) {
    refreshMeta($('detail-meta'), state.currentArticle);
  }
  if (state.author || (state.q && state.searchScope === 'author')) {
    loadArticles();
  } else if (listed) {
    const badge = $('article-grid')?.querySelector('.article-card[data-article-id="' + Number(articleId) + '"] .meta-tag.author');
    if (badge) {
      badge.title = '作者：' + author;
      badge.querySelector('span').textContent = author;
    }
  }
  _allAuthors = null;
  loadAuthors();
}

async function saveAuthor() {
  const articleId = currentArticleId;
  const newAuthor = $('edit-author-input').value.trim();
  if (!newAuthor) {
    alert('请输入作者名称');
    return;
  }

  try {
    const form = new FormData();
    form.append('author', newAuthor);
    await apiFetch(`/api/articles/${articleId}/author`, { method: 'PUT', body: form });

    closeEditAuthorModal();
    updateReaderAuthor(articleId, newAuthor);
  } catch (e) {
    alert('更新作者失败：' + e.message);
  }
}

/* ─────────────────────────────────────────────
   编辑摘要功能
───────────────────────────────────────────── */
function enableEditSummary(article = state.currentArticle) {
  if (!article?.id) return;
  $('edit-summary-modal').dataset.articleId = article.id;
  $('edit-summary-modal').classList.add('open');
  $('edit-summary-input').value = article.summary || '';
  $('edit-summary-input').focus();
}

function updateReaderSummary(articleId, summary) {
  const owns = article => Number(article?.id) === Number(articleId);
  if (owns(state.currentArticle)) state.currentArticle.summary = summary;
  const listed = state.articles?.find(owns);
  if (listed) {
    listed.summary = summary;
    const card = $('article-grid')?.querySelector(`.article-card[data-article-id="${Number(articleId)}"] .card-summary`);
    if (card) card.innerHTML = renderArticleListSummary(listed, state.searchScope || 'all');
  }
  for (const tab of tabState.tabs) {
    if (tab.type !== TAB_TYPES.ARTICLE || Number(tab.data?.articleId) !== Number(articleId)) continue;
    if (tab.data.article) tab.data.article.summary = summary;
    const container = $(tab.id)?.querySelector('.tab-article-summary');
    const text = container?.querySelector('.summary-text');
    if (text) text.innerHTML = renderSummaryMarkdown(summary);
    container?.classList.add('has-content');
  }
  if (Number(currentArticleId) === Number(articleId) && $('detail-modal')?.classList.contains('open')) {
    renderLegacyDetailSummary($('detail-summary'), summary);
  }
}

function closeEditSummaryModal() {
  $('edit-summary-modal').classList.remove('open');
}

async function saveSummary() {
  const newSummary = $('edit-summary-input').value.trim();
  if (!newSummary) {
    showToast('请输入摘要内容', 'warning');
    return;
  }

  const articleId = Number($('edit-summary-modal').dataset.articleId);
  if (!articleId) {
    showToast('无法获取文章信息，请重试', 'warning');
    return;
  }

  try {
    const form = new FormData();
    form.append('summary', newSummary);
    await apiFetch(`/api/articles/${articleId}/summary`, { method: 'PUT', body: form });

    if (Number($('edit-summary-modal').dataset.articleId) === articleId) closeEditSummaryModal();
    updateReaderSummary(articleId, newSummary);
  } catch (e) {
    showToast('更新摘要失败：' + e.message, 'error');
  }
}
