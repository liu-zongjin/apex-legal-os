
/* ─────────────────────────────────────────────
   编辑标题功能
───────────────────────────────────────────── */
function enableEditTitle() {
  if (!state.currentArticle) return;
  $('edit-title-modal').dataset.articleId = state.currentArticle.id;
  $('edit-title-modal').classList.add('open');
  $('edit-title-input').value = state.currentArticle.title || '';
  $('edit-title-input').focus();
}

function closeEditTitleModal() {
  $('edit-title-modal').classList.remove('open');
}

async function saveTitle() {
  const articleId = Number($('edit-title-modal').dataset.articleId);
  if (!articleId) return;
  const newTitle = $('edit-title-input').value.trim();
  if (!newTitle) {
    showToast('请输入标题', 'warning');
    return;
  }

  try {
    const form = new FormData();
    form.append('title', newTitle);
    const result = await apiFetch(`/api/articles/${articleId}/title`, { method: 'PUT', body: form });
    const saved = result?.title || newTitle;
    if (Number($('edit-title-modal').dataset.articleId) === articleId) closeEditTitleModal();
    if (Number(state.currentArticle?.id) === articleId) state.currentArticle.title = saved;
    if (Number(currentArticleId) === articleId && $('detail-modal')?.classList.contains('open')) {
      $('detail-title').textContent = saved;
      $('detail-modal-content').dataset.title = saved;
    }
    for (const tab of tabState.tabs) {
      if (tab.type !== TAB_TYPES.ARTICLE || Number(tab.data?.articleId) !== articleId) continue;
      tab.title = saved;
      if (tab.data.article) tab.data.article.title = saved;
      const title = $(tab.id)?.querySelector('.tab-article-title');
      if (title) title.textContent = title.title = saved;
    }
    renderTabs();
    saveTabsState();
    // 刷新文章列表
    loadLawDirectory();
    loadArticles();
  } catch (e) {
    showToast('更新标题失败：' + e.message, 'error');
  }
}

/* ─────────────────────────────────────────────
   文本选中功能
───────────────────────────────────────────── */
function setupTextSelection() {
  const detailBody = $('detail-body');
  if (!detailBody) return;

  detailBody.onmouseup = function() {
    const selection = window.getSelection();
    const anchor = captureNoteSelectionAnchor(detailBody, selection);
    const selectedText = readerSelectionText(selection, anchor);
    if (selectedText) {
      state.noteSelectedText = selectedText;
      state.noteSelectionAnchor = anchor;
      // 选中文字后，之前点击的 PDF 页面笔记锚点让位于文字锚点
      state.pendingPdfPageNote = 0;
      // 可以在笔记输入框中显示一个提示
      const noteInput = $('note-input');
      if (noteInput) {
        noteInput.placeholder = `添加笔记: "${selectedText.substring(0, 50)}${selectedText.length > 50 ? '...' : ''}"`;
      }
    } else {
      state.noteSelectedText = '';
      state.noteSelectionAnchor = null;
      const noteInput = $('note-input');
      if (noteInput) {
        noteInput.placeholder = '添加笔记...';
      }
    }
    _showReaderSelectionMenu(detailBody, { articleId: Number(currentArticleId || state.currentArticle?.id || 0) });
  };
}

document.addEventListener('mousedown', event => {
  const menu = $('reader-selection-menu');
  if (menu && !menu.hidden && !menu.contains(event.target)) _hideReaderSelectionMenu();
});
document.addEventListener('scroll', () => _hideReaderSelectionMenu(), true);
document.addEventListener('keydown', event => {
  if (event.isComposing || !event.metaKey || event.ctrlKey || event.altKey || event.shiftKey || event.key.toLowerCase() !== 'z') return;
  // 编辑器和普通输入框保留各自原生的 ⌘Z 行为。
  if ($('edit-body-modal')?.classList.contains('open') || event.target?.closest?.('input, textarea, [contenteditable="true"]')) return;
  const { root } = _activeReaderSurface();
  const entry = _readerFormatHistory.get(root)?.undo.at(-1);
  if (!root || !entry || root.innerHTML !== entry.afterHtml || _readerFormatSaving) return;
  event.preventDefault();
  _undoReaderFormat();
}, true);

/* ─────────────────────────────────────────────
   图片预览功能
───────────────────────────────────────────── */
function showImagePreview(imageUrl) {
  // 创建或获取图片预览modal
  let previewModal = $('image-preview-modal');
  if (!previewModal) {
    previewModal = document.createElement('div');
    previewModal.id = 'image-preview-modal';
    previewModal.className = 'image-preview-modal';
    previewModal.innerHTML = `
      <div class="image-preview-overlay" onclick="closeImagePreview()"></div>
      <div class="image-preview-content">
        <button class="image-preview-close" onclick="closeImagePreview()">
          <svg viewBox="0 0 24 24"><path d="M18 6L6 18M6 6l12 12" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
        </button>
        <img id="preview-image" src="" alt="图片预览" />
      </div>
    `;
    document.body.appendChild(previewModal);
  }

  // 设置图片源（添加时间戳避免缓存，并尝试绕过微信防盗链）
  const previewImage = previewModal.querySelector('#preview-image');
  const timestamp = new Date().getTime();

  // 检测是否是微信图片
  if (imageUrl.includes('mmbiz.qpic.cn')) {
    // 微信图片：添加 referer 和其他可能的参数
    // 注意：前端无法直接设置 referer，需要通过 img 的 referrerpolicy
    previewImage.referrerPolicy = 'no-referrer';
    previewImage.src = imageUrl + (imageUrl.includes('?') ? '&' : '?') + 't=' + timestamp;
  } else {
    previewImage.src = imageUrl + (imageUrl.includes('?') ? '&' : '?') + 't=' + timestamp;
  }

  // 图片加载错误处理
  previewImage.onerror = function() {
    // 如果加载失败，尝试使用代理或者显示错误提示
    this.style.display = 'none';
    const errorMsg = document.createElement('div');
    errorMsg.className = 'image-preview-error';
    errorMsg.innerHTML = `
      <svg width="48" height="48" viewBox="0 0 48 48" fill="none">
        <circle cx="24" cy="24" r="20" stroke="#dc2626" stroke-width="2"/>
        <path d="M18 18l12 12M30 18l-12 12" stroke="#dc2626" stroke-width="2" stroke-linecap="round"/>
      </svg>
      <p>图片加载失败</p>
      <p style="font-size:12px;color:#64748b;margin-top:8px">
        此图片可能来自外部网站，由于防盗链保护无法直接显示。<br>
        您可以<a href="${imageUrl}" target="_blank" style="color:#3b82f6">点击在新窗口打开</a>
      </p>
    `;
    this.parentNode.appendChild(errorMsg);
  };

  // 图片加载成功时移除错误提示
  previewImage.onload = function() {
    this.style.display = 'block';
    const errorMsg = this.parentNode.querySelector('.image-preview-error');
    if (errorMsg) errorMsg.remove();
  };

  // 显示modal
  previewModal.classList.add('open');
}

function closeImagePreview() {
  const previewModal = $('image-preview-modal');
  if (previewModal) {
    previewModal.classList.remove('open');
  }
}

function jumpToNote(noteId) {
  // 优先使用 state.currentArticle.id，如果为空则使用全局 currentArticleId
  const articleId = state.currentArticle ? state.currentArticle.id : currentArticleId;
  if (!articleId) {
    console.warn('jumpToNote: articleId is null, currentArticleId=', currentArticleId, 'state.currentArticle=', state.currentArticle);
    showToast('无法定位笔记，文章未加载', 'error');
    return;
  }
  
  if (activateExistingNote($('detail-body'), noteId)) {
    scrollToNoteCard(noteId);
    scrollToBodyNoteAnchor(noteId);
    return;
  }
  const isCurrent = () => Number(currentArticleId) === Number(articleId);
  // 兼容从外部入口跳转到尚未定位的笔记。
  apiFetch(`/api/notes/${articleId}`)
    .then(async notes => {
      if (!isCurrent()) return;
      const note = findNoteById(notes, noteId);
      if (!note) {
        console.warn('jumpToNote: note not found', noteId);
        showToast('笔记不存在', 'error');
        return;
      }
      const pdfPage = pdfPageFromNote(note);
      if (pdfPage > 0) {
        scrollToNoteCard(noteId);
        if (!scrollToPdfPageFigure($('detail-body'), pdfPage)) {
          showToast('未定位到对应 PDF 页面', 'warning');
        }
        return;
      }
      if (!note.selected_text || !note.selected_text.trim()) {
        console.warn('jumpToNote: note has no selected_text');
        showToast('该笔记未记录选中文本，无法跳转', 'error');
        return;
      }

      await renderArticleNoteAnchors(notes, noteId, isCurrent);
      if (isCurrent()) scrollToBodyNoteAnchor(noteId);
    })
    .catch(e => {
      console.error('Failed to load note:', e);
      showToast('加载笔记失败', 'error');
    });
}
