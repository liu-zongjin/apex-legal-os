
const ARTICLE_TRASH_PAGE_SIZE = 100;
const articleTrashState = { items: [], total: 0, selected: new Set(), loading: false, opener: null };

function confirmArticleTrashAction(title, message, confirmLabel = '确认', danger = false, options = {}) {
  return new Promise(resolve => {
    if (options.signal?.aborted) return resolve(false);
    const previousFocus = document.activeElement;
    const overlay = document.createElement('div');
    overlay.className = 'article-trash-confirm-overlay';
    overlay.innerHTML = `
      <section class="article-trash-confirm" role="alertdialog" aria-modal="true" aria-labelledby="article-trash-confirm-title" aria-describedby="article-trash-confirm-message">
        <h3 id="article-trash-confirm-title"></h3>
        <p id="article-trash-confirm-message"></p>
        <div class="article-trash-confirm-actions">
          <button type="button" data-confirm="cancel">取消</button>
          <button type="button" class="${danger ? 'danger' : 'primary'}" data-confirm="accept"></button>
        </div>
      </section>`;
    overlay.querySelector('#article-trash-confirm-title').textContent = title;
    overlay.querySelector('#article-trash-confirm-message').textContent = message;
    if (options.multiline) {
      const text = overlay.querySelector('#article-trash-confirm-message');
      text.classList.add('multiline');
      text.tabIndex = 0;
    }
    if (options.cancelLabel) overlay.querySelector('[data-confirm="cancel"]').textContent = options.cancelLabel;
    overlay.querySelector('[data-confirm="accept"]').textContent = confirmLabel;
    const finish = accepted => {
      options.signal?.removeEventListener('abort', cancel);
      document.removeEventListener('keydown', onKey);
      overlay.remove();
      previousFocus?.focus?.({ preventScroll: true });
      resolve(accepted);
    };
    const cancel = () => finish(false);
    options.signal?.addEventListener('abort', cancel, {once:true});
    const onKey = event => {
      if (event.key === 'Escape') { event.preventDefault(); finish(false); }
      if (options.multiline && event.key === 'Tab') {
        const first = overlay.querySelector('p');
        const last = overlay.querySelector('[data-confirm="accept"]');
        if (document.activeElement === (event.shiftKey ? first : last)) {
          event.preventDefault();
          (event.shiftKey ? last : first).focus();
        }
      }
    };
    overlay.addEventListener('click', event => {
      if (event.target === overlay || event.target.closest('[data-confirm="cancel"]')) finish(false);
      else if (event.target.closest('[data-confirm="accept"]')) finish(true);
    });
    document.body.appendChild(overlay);
    document.addEventListener('keydown', onKey);
    overlay.querySelector('[data-confirm="cancel"]').focus();
  });
}

function ensureArticleTrashModal() {
  let overlay = $('article-trash-overlay');
  if (overlay) return overlay;
  overlay = document.createElement('div');
  overlay.id = 'article-trash-overlay';
  overlay.className = 'article-trash-overlay';
  overlay.hidden = true;
  overlay.innerHTML = `
    <section class="article-trash-dialog" role="dialog" aria-modal="true" aria-labelledby="article-trash-title" tabindex="-1">
      <header class="article-trash-head">
        <div><h2 id="article-trash-title">知识库回收站</h2><p>每篇文章从删除时起保留30天，到期自动清理。原始上传文件不受影响。</p></div>
        <button type="button" class="article-trash-close" data-trash-action="close" aria-label="关闭回收站"><i class="apex-close-icon" aria-hidden="true"></i></button>
      </header>
      <div class="article-trash-toolbar">
        <label class="article-trash-select-all"><input type="checkbox" id="article-trash-select-all">选择已加载</label>
        <span id="article-trash-count">正在加载…</span>
        <button type="button" data-trash-action="restore-selected" disabled>恢复所选</button>
        <button type="button" data-trash-action="purge-selected" class="danger" disabled>彻底删除所选</button>
        <button type="button" data-trash-action="clear-all" class="danger" disabled>清空回收站</button>
      </div>
      <div class="article-trash-list" id="article-trash-list"></div>
      <footer class="article-trash-footer"><span id="article-trash-footnote">删除后的文章不会出现在搜索和知识列表中。</span><button type="button" data-trash-action="more" hidden>加载更多</button></footer>
    </section>`;
  overlay.addEventListener('click', async event => {
    if (event.target === overlay) { closeArticleTrash(); return; }
    const button = event.target.closest('[data-trash-action]');
    if (!button || articleTrashState.loading) return;
    const action = button.dataset.trashAction;
    const id = Number(button.dataset.trashId || 0);
    if (action === 'close') closeArticleTrash();
    else if (action === 'more') await loadArticleTrash(false);
    else if (action === 'restore-one') await restoreArticleTrashItems([id]);
    else if (action === 'purge-one') await purgeArticleTrashItems([id]);
    else if (action === 'restore-selected') await restoreArticleTrashItems([...articleTrashState.selected]);
    else if (action === 'purge-selected') await purgeArticleTrashItems([...articleTrashState.selected]);
    else if (action === 'clear-all') await purgeArticleTrashItems(null);
  });
  overlay.addEventListener('change', event => {
    if (event.target.id === 'article-trash-select-all') {
      articleTrashState.items.forEach(item => {
        if (event.target.checked) articleTrashState.selected.add(item.id);
        else articleTrashState.selected.delete(item.id);
      });
      overlay.querySelectorAll('[data-trash-select]').forEach(input => { input.checked = event.target.checked; });
    } else if (event.target.matches('[data-trash-select]')) {
      const id = Number(event.target.dataset.trashSelect);
      if (event.target.checked) articleTrashState.selected.add(id);
      else articleTrashState.selected.delete(id);
    }
    updateArticleTrashActions();
  });
  overlay.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !document.querySelector('.article-trash-confirm-overlay')) {
      event.preventDefault();
      closeArticleTrash();
    }
  });
  document.body.appendChild(overlay);
  return overlay;
}

function formatArticleTrashDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '时间未知' : date.toLocaleString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function renderArticleTrash() {
  const overlay = $('article-trash-overlay');
  if (!overlay) return;
  const list = $('article-trash-list');
  list.innerHTML = articleTrashState.items.length ? articleTrashState.items.map(item => `
    <article class="article-trash-row">
      <label class="article-trash-check"><input type="checkbox" data-trash-select="${item.id}" aria-label="选择${escapeHtml(item.title)}" ${articleTrashState.selected.has(item.id) ? 'checked' : ''}></label>
      <div class="article-trash-main"><strong title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</strong><small>删除于 ${formatArticleTrashDate(item.deleted_at)} · ${formatArticleTrashDate(item.expires_at)} 自动清理</small></div>
      <div class="article-trash-row-actions"><button type="button" data-trash-action="restore-one" data-trash-id="${item.id}">恢复</button><button type="button" class="danger" data-trash-action="purge-one" data-trash-id="${item.id}">彻底删除</button></div>
    </article>`).join('') : '<div class="article-trash-empty">回收站是空的。误删的文章会在这里保留30天。</div>';
  $('article-trash-count').textContent = `共 ${articleTrashState.total} 篇`;
  overlay.querySelector('[data-trash-action="more"]').hidden = articleTrashState.items.length >= articleTrashState.total;
  updateArticleTrashActions();
}

function updateArticleTrashActions() {
  const overlay = $('article-trash-overlay');
  if (!overlay) return;
  const selectedCount = articleTrashState.selected.size;
  overlay.querySelector('[data-trash-action="restore-selected"]').disabled = !selectedCount || articleTrashState.loading;
  overlay.querySelector('[data-trash-action="purge-selected"]').disabled = !selectedCount || articleTrashState.loading;
  overlay.querySelector('[data-trash-action="clear-all"]').disabled = !articleTrashState.total || articleTrashState.loading;
  const selectAll = $('article-trash-select-all');
  selectAll.disabled = !articleTrashState.items.length || articleTrashState.loading;
  selectAll.checked = Boolean(articleTrashState.items.length && articleTrashState.items.every(item => articleTrashState.selected.has(item.id)));
  selectAll.indeterminate = Boolean(!selectAll.checked && articleTrashState.items.some(item => articleTrashState.selected.has(item.id)));
}

async function loadArticleTrash(reset = true) {
  if (articleTrashState.loading) return;
  articleTrashState.loading = true;
  if (reset) {
    articleTrashState.items = [];
    articleTrashState.selected.clear();
    $('article-trash-list').innerHTML = '<div class="article-trash-empty">正在读取回收站…</div>';
  }
  updateArticleTrashActions();
  try {
    const offset = reset ? 0 : articleTrashState.items.length;
    const result = await apiFetch(`/api/articles/trash?limit=${ARTICLE_TRASH_PAGE_SIZE}&offset=${offset}`);
    articleTrashState.items = reset ? result.items : articleTrashState.items.concat(result.items || []);
    articleTrashState.total = Number(result.total || 0);
    renderArticleTrash();
  } catch (error) {
    $('article-trash-list').innerHTML = `<div class="article-trash-empty">${escapeHtml(error.message || '加载失败')}</div>`;
  } finally {
    articleTrashState.loading = false;
    updateArticleTrashActions();
  }
}

function openArticleTrash() {
  const overlay = ensureArticleTrashModal();
  articleTrashState.opener = document.activeElement;
  overlay.hidden = false;
  overlay.querySelector('.article-trash-dialog').focus();
  loadArticleTrash(true);
}

function closeArticleTrash() {
  const overlay = $('article-trash-overlay');
  if (!overlay) return;
  overlay.hidden = true;
  articleTrashState.opener?.focus?.({ preventScroll: true });
}

async function restoreArticleTrashItems(ids) {
  if (!ids.length) return;
  if (ids.length > 500) { showToast('每次最多恢复500篇文章', 'warning'); return; }
  articleTrashState.loading = true;
  updateArticleTrashActions();
  try {
    const result = await apiFetch('/api/articles/trash/restore', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ trash_ids: ids })
    });
    showToast(result.restored_count
      ? `已恢复 ${result.restored_count} 篇文章${result.skipped_related_rows ? `；${result.skipped_related_rows} 条失效关联未恢复` : ''}`
      : '所选文章已到期或不在回收站中', result.restored_count ? 'success' : 'warning');
    await Promise.allSettled([loadArticles(), loadStats(), loadDomains(), loadAuthors(), loadCustomTags()]);
  } catch (error) {
    showToast(error.message || '恢复失败', 'error');
  } finally {
    articleTrashState.loading = false;
    await loadArticleTrash(true);
  }
}

async function purgeArticleTrashItems(ids) {
  const count = ids === null ? articleTrashState.total : ids.length;
  if (!count) return;
  if (ids && ids.length > 500) { showToast('每次最多彻底删除500篇文章，也可清空整个回收站', 'warning'); return; }
  const accepted = await confirmArticleTrashAction('彻底删除回收站文章？', `将永久删除 ${count} 篇文章的恢复快照，此操作无法撤销。原始上传文件不受影响。`, '彻底删除', true);
  if (!accepted) return;
  articleTrashState.loading = true;
  updateArticleTrashActions();
  try {
    const result = await apiFetch('/api/articles/trash', {
      method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(ids === null ? { clear_all: true } : { trash_ids: ids })
    });
    showToast(`已彻底删除 ${result.deleted_count} 篇文章`);
  } catch (error) {
    showToast(error.message || '彻底删除失败', 'error');
  } finally {
    articleTrashState.loading = false;
    await loadArticleTrash(true);
  }
}

function showRecentWorkspace() {
  const recent = readJsonStore(RECENT_WORKSPACE_KEY, []);
  const modal = $('recent-workspace-modal');
  const body = $('recent-workspace-body');
  if (!modal || !body) return;
  if (!recent.length) {
    body.innerHTML = `
      <div class="recent-empty">
        <span class="recent-empty-mark" aria-hidden="true">⌁</span>
        <strong>暂时没有阅读记录</strong>
        <span>打开一篇知识库文章后，会自动保留在这里。</span>
      </div>`;
  } else {
    const statusCount = recent.reduce((counts, item) => {
      const status = getArticleStatus(item.id);
      counts[status] = (counts[status] || 0) + 1;
      return counts;
    }, {});
    body.innerHTML = `
      <div class="recent-summary">
        <div class="recent-summary-copy">
          <span class="recent-summary-label">最近 ${recent.length} 篇</span>
          <span>点击文章即可继续阅读</span>
        </div>
        <div class="recent-summary-stats" aria-label="阅读状态汇总">
          ${statusCount.reading ? `<span><b>${statusCount.reading}</b> 待读</span>` : ''}
          ${statusCount.todo ? `<span><b>${statusCount.todo}</b> 待整理</span>` : ''}
          ${statusCount.done ? `<span><b>${statusCount.done}</b> 已整理</span>` : ''}
          ${!statusCount.reading && !statusCount.todo && !statusCount.done ? '<span>均为未读</span>' : ''}
        </div>
      </div>
      <div class="recent-list">
        ${recent.map(item => {
          const status = getArticleStatus(item.id);
          const id = JSON.stringify(item.id);
          return `
          <article class="recent-item status-${status}">
            <button type="button" class="recent-main" onclick="openRecentArticle(${id})" title="继续阅读：${escapeHtml(item.title)}">
              <div class="recent-item-topline">
                <div class="recent-title">${escapeHtml(item.title)}</div>
                <span class="recent-status-pill ${status}">${getStatusLabel(status)}</span>
              </div>
              <div class="recent-meta">
                <span class="recent-source">${escapeHtml(formatRecentSource(item.source))}</span>
                <span>${formatRecentTime(item.ts)}</span>
              </div>
              <div class="recent-summary-text">${escapeHtml(truncate(item.summary || '暂无摘要', 150))}</div>
            </button>
            <div class="recent-actions">
              <button type="button" class="recent-status-action ${status === 'reading' ? 'is-active' : ''}" aria-pressed="${status === 'reading'}" onclick="setRecentArticleStatus(${id}, 'reading')">待读</button>
              <button type="button" class="recent-status-action done ${status === 'done' ? 'is-active' : ''}" aria-pressed="${status === 'done'}" onclick="setRecentArticleStatus(${id}, 'done')">已整理</button>
              <button type="button" class="recent-remove" onclick="removeRecentArticle(${id})" aria-label="从最近阅读中移除">移除</button>
            </div>
          </article>`;
        }).join('')}
      </div>`;
  }
  modal.classList.add('open');
}

function closeRecentWorkspace() {
  const modal = $('recent-workspace-modal');
  if (modal) modal.classList.remove('open');
}

function refreshRecentWorkspace() {
  showRecentWorkspace();
}

function setRecentArticleStatus(id, status) {
  setArticleStatus(id, status);
  refreshRecentWorkspace();
}

function formatRecentTime(ts) {
  if (!ts) return '未知时间';
  const diff = Date.now() - ts;
  if (diff < 60_000) return '刚刚';
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`;
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`;
  return `${Math.floor(diff / 86_400_000)} 天前`;
}

function formatRecentSource(source) {
  const value = String(source || '').trim();
  if (!value) return '知识库文章';
  try {
    const url = new URL(value);
    return url.hostname.replace(/^www\./, '') || '网页来源';
  } catch (e) {
    const filename = value.split(/[\\/]/).pop() || value;
    return truncate(filename, 42);
  }
}

function openRecentArticle(id) {
  closeRecentWorkspace();
  const recent = readJsonStore(RECENT_WORKSPACE_KEY, []);
  const item = recent.find(r => r.id === id);
  openArticleInTab(id, item ? item.title : '文章详情');
}

function removeRecentArticle(id) {
  const next = readJsonStore(RECENT_WORKSPACE_KEY, []).filter(item => item.id !== id);
  writeJsonStore(RECENT_WORKSPACE_KEY, next);
  showRecentWorkspace();
}

function clearRecentWorkspace() {
  writeJsonStore(RECENT_WORKSPACE_KEY, []);
  showRecentWorkspace();
}

function getCurrentResultsAskTitle() {
  if (state.activeSavedViewName) return state.activeSavedViewName;
  if (state.domain) return state.domain;
  if (state.author) return state.author;
  if (state.customTag) return state.customTag;

  if (state.customCategory) {
    const cat = _tagCategoriesCache.find(item => item.id === state.customCategory);
    if (cat?.name) return cat.name;
    const catEl = document.querySelector(`.tag-category[data-cat-id="${state.customCategory}"]`);
    if (catEl?.dataset?.catName) return catEl.dataset.catName;
  }

  const viewTitles = { all: '全部知识', url: '网页来源', file: '本地文档' };
  const baseTitle = $('page-title')?.textContent?.trim() || viewTitles[state.view] || '当前结果';
  if (state.q) return `${baseTitle} · 搜索「${state.q}」`;
  return baseTitle;
}

function openCurrentResultsAskPanel() {
  const articles = (state.articles || []).slice(0, 10);
  if (!articles.length) {
    showToast('当前结果为空，无法发起问答', 'warning');
    return;
  }
  askContext = {
    type: 'results',
    title: getCurrentResultsAskTitle(),
    ids: articles.map(a => a.id),
    titles: articles.map(a => a.title)
  };
  openAskPanel();
}
