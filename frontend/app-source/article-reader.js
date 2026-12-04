async function loadArticleInTab(tabId, articleId, searchMatch = null) {
  const pageEl = $(tabId);
  if (!pageEl) {
    console.error('Tab page element not found:', tabId);
    return;
  }
  
  // 重新渲染前先落盘当前位置，避免“先滚动再立刻重载”时丢失最新位置
  flushArticleReadPositionForTab(tabId);
  // 引用/笔记/关键词等明确跳转优先于上次阅读位置；渲染前先记录，渲染过程中这些标记会被消费
  const hasPendingNavigation = Boolean(
    searchMatch ||
    (state.pendingScrollOffset !== null && state.pendingScrollOffset !== undefined) ||
    state.pendingHighlight
  );
  
  const loadId = Symbol();
  pageEl.articleLoadId = loadId;
  const isCurrentLoad = () => pageEl.isConnected && pageEl.articleLoadId === loadId;
  try {
    // 显示加载状态
    pageEl.innerHTML = `
      <div class="tab-article-loading">
        <div class="spinner"></div>
        <span>加载中...</span>
      </div>
    `;
    
    // 获取文章数据
    const a = await apiFetch(`/api/articles/${articleId}`);
    if (!isCurrentLoad()) return;
    
    // 更新标签标题
    const tab = tabState.tabs.find(t => t.id === tabId);
    if (tab) {
      tab.title = a.title;
      tab.data = { ...(tab.data || {}), article: a };
      renderTabs();
    }
    
    // 渲染完整文章详情
    await renderArticleDetailInTab(tabId, a);
    if (!isCurrentLoad()) return;
    if (searchMatch?.noteId) {
      await jumpToNoteInTab(tabId, searchMatch.noteId);
    } else if (searchMatch) {
      scrollTabBodyToOffset(tabId, searchMatch.offset, searchMatch.quote, searchMatch.term);
    }
    
    // 恢复上次阅读位置（强制刷新 / 关闭标签 / 服务器重启后再次打开时自动定位）
    if (!hasPendingNavigation) restoreArticleReadPositionInTab(tabId, a.id);
    
  } catch (e) {
    if (!isCurrentLoad()) return;
    const stackText = String((e && e.stack) || e || '');
    pageEl.innerHTML = `<div class="tab-error">加载失败: ${e.message}<pre style="margin-top:12px;white-space:pre-wrap;word-break:break-all;font-size:11px;line-height:1.6;color:#64748b">${stackText}</pre></div>`;
  }
}

/**
 * 在标签页中渲染完整文章详情
 */
const ARTICLE_META_PERSON_ICON = `<svg class="meta-tag-icon" width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="5" r="2.5" fill="none" stroke="currentColor" stroke-width="1.35"/><path d="M3.5 13c.35-2.55 2-4 4.5-4s4.15 1.45 4.5 4" fill="none" stroke="currentColor" stroke-width="1.35" stroke-linecap="round"/></svg>`;
const ARTICLE_META_TAG_ICON = `<svg class="meta-tag-icon" width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 3h5.1l5.9 5.9-4.6 4.6L3 7.6V3z" fill="none" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round"/><circle cx="5.5" cy="5.5" r=".9" fill="currentColor"/></svg>`;
const ARTICLE_META_EDIT_ICON = `<svg class="meta-action-icon" width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 11.5V14h2.5L13 6.5 9.5 3 2 10.5l1 1z" fill="none" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round"/><path d="M8.8 3.7l3.5 3.5" fill="none" stroke="currentColor" stroke-width="1.35"/></svg>`;
const ARTICLE_META_FILE_ICON = `<svg class="meta-tag-icon" width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.5h5l3 3V13a.8.8 0 01-.8.8H4.8A.8.8 0 014 13V2.5z" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/><path d="M9 2.7V6h3.1M6 8.5h4M6 11h3" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

function renderArticleDomainTags(article, detail = false) {
  const css = detail ? 'meta-tag domain' : 'domain-tag';
  const roots = article.domains || [];
  const ids = new Set((article.subcategory_ids || []).map(Number));
  // Current names travel with online articles; older offline snapshots resolve cached IDs.
  const children = Array.isArray(article.subcategories) ? article.subcategories
    : (_domainsEditorCache || []).flatMap(root => (root.children || [])
      .filter(child => ids.has(Number(child.id)))
      .map(child => ({...child, domain: root.domain})));
  const seen = new Set();
  const tags = roots.map(name => detail ? `<span class="${css}">${escapeHtml(name)}</span>`
    : renderArticleListTag('domain', name, name));
  children.forEach(child => {
    if (!ids.has(Number(child.id)) || seen.has(Number(child.id))) return;
    seen.add(Number(child.id));
    const label = `${child.domain} · ${child.name}`;
    tags.push(detail ? `<span class="${css} article-subcategory-tag">${escapeHtml(label)}</span>`
      : renderArticleListTag('subcategory', child.name, label, child.id, child.domain, 'domain-tag article-subcategory-tag'));
  });
  return tags.join('');
}

// Buttons retain exact tag identities rather than inferring them from display text.
function renderArticleListTag(kind, name, label = name, id = '', domain = '', css = 'domain-tag', highlighted = false) {
  return `<button type="button" class="${css} article-list-tag" data-tag-kind="${kind}" data-tag-name="${escapeHtml(name)}" data-tag-id="${Number(id) || ''}" data-tag-domain="${escapeHtml(domain)}" title="查看所有带「${escapeHtml(label)}」标签的文章" onclick="filterArticleListTag(event, this)" onpointerdown="event.stopPropagation()" ondragstart="event.preventDefault(); event.stopPropagation()">${highlighted ? highlightText(label, state.q, true) : escapeHtml(label)}</button>`;
}

function filterArticleListTag(event, button) {
  event.preventDefault();
  event.stopPropagation();
  clearTimeout(state.searchTimer);
  clearDirectoryArticleSearch();
  state.healthFilter = null;
  const {tagKind, tagName, tagId, tagDomain} = button.dataset;
  const fields = tagKind === 'domain' ? {domain: tagName}
    : tagKind === 'subcategory' ? {domain: tagDomain, subcategoryId: Number(tagId)}
    : {customTag: tagName};
  const title = tagKind === 'subcategory' ? `${tagDomain} · ${tagName}` : tagName;
  chooseDirectoryFilter(fields, title);
}

// Share the same one-line disclosure in list cards and both article readers.
function renderArticleTagRow(tags) {
  return `<div class="article-tag-row"><div class="article-tag-viewport"><div class="article-tag-items">${tags}</div></div><button type="button" class="article-tag-toggle" hidden aria-expanded="false" onclick="toggleArticleTags(event, this)" onpointerdown="event.stopPropagation()" ondragstart="event.preventDefault(); event.stopPropagation()">展开标签</button></div>`;
}

// Keep provenance outside the collapsible classification labels in both readers.
function renderArticleReaderMeta(tags, metadata) {
  return `<div class="article-metadata-bar">${renderArticleTagRow(tags)}<div class="article-reader-provenance">${metadata}</div></div>`;
}

let articleTagResizeObserver;
const observedArticleTagRows = new Set();
function updateArticleTagOverflow(row) {
  const items = row.querySelector('.article-tag-items');
  const button = row.querySelector('.article-tag-toggle');
  if (!items || !button || !row.clientWidth) return;
  // Measure wrapped labels at the current width, including long individual labels.
  button.hidden = true;
  const lineHeight = Math.ceil(Math.max(0, ...Array.from(items.children || []).map(label => {
    const style = getComputedStyle(label);
    return (parseFloat(style.lineHeight) || 18) + parseFloat(style.paddingTop) +
      parseFloat(style.paddingBottom) + parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth);
  }))) || 26;
  const overflow = items.scrollHeight > lineHeight + 1;
  button.hidden = !overflow;
  row.style.setProperty('--article-tags-line-height', `${lineHeight}px`);
  row.style.setProperty('--article-tags-expanded-height', `${items.scrollHeight}px`);
  row.classList.toggle('has-overflow', overflow);
  row.dataset.measuredWidth = String(row.clientWidth);
  syncArticleTagExpansion(row);
}

function setupArticleTagRows(root) {
  if (!articleTagResizeObserver && typeof ResizeObserver !== 'undefined') {
    articleTagResizeObserver = new ResizeObserver(entries => {
      entries.forEach(entry => {
        if (Number(entry.target.dataset.measuredWidth) !== entry.target.clientWidth) updateArticleTagOverflow(entry.target);
      });
    });
  }
  for (const row of observedArticleTagRows) {
    if (!row.isConnected) {
      articleTagResizeObserver?.unobserve(row);
      observedArticleTagRows.delete(row);
    }
  }
  root.querySelectorAll('.article-tag-row').forEach(row => {
    if (!row.dataset.disclosureReady) {
      row.dataset.disclosureReady = 'true';
      row.addEventListener('pointerenter', event => {
        if (event.pointerType === 'touch') return;
        row.dataset.hovered = 'true';
        syncArticleTagExpansion(row);
      });
      row.addEventListener('pointerleave', () => {
        delete row.dataset.hovered;
        syncArticleTagExpansion(row);
      });
      row.addEventListener('focusin', event => {
        if (!event.target.closest('.article-list-tag')) return;
        row.dataset.focused = 'true';
        syncArticleTagExpansion(row);
        row.querySelector('.article-tag-viewport').scrollTop = 0;
      });
      row.addEventListener('focusout', event => {
        if (row.contains(event.relatedTarget)) return;
        delete row.dataset.focused;
        syncArticleTagExpansion(row);
      });
      row.addEventListener('keydown', event => {
        if (event.key !== 'Escape') return;
        event.stopPropagation();
        delete row.dataset.pinned;
        delete row.dataset.hovered;
        delete row.dataset.focused;
        row.querySelector('.article-tag-toggle').focus();
        syncArticleTagExpansion(row);
      });
    }
    updateArticleTagOverflow(row);
    if (articleTagResizeObserver && !observedArticleTagRows.has(row)) {
      observedArticleTagRows.add(row);
      articleTagResizeObserver.observe(row);
    }
  });
}

function syncArticleTagExpansion(row) {
  const expanded = row.classList.contains('has-overflow') &&
    (row.dataset.pinned === 'true' || row.dataset.hovered === 'true' || row.dataset.focused === 'true');
  row.classList.toggle('is-expanded', expanded);
  const button = row.querySelector('.article-tag-toggle');
  button.setAttribute('aria-expanded', String(Boolean(expanded)));
  button.textContent = row.dataset.pinned === 'true' ? '收起标签' : '展开标签';
}

function toggleArticleTags(event, button) {
  event.preventDefault();
  event.stopPropagation();
  const row = button.closest('.article-tag-row');
  if (row.dataset.pinned === 'true') {
    delete row.dataset.pinned;
    delete row.dataset.hovered;
  } else {
    row.dataset.pinned = 'true';
  }
  syncArticleTagExpansion(row);
}

function renderArticleListProvenance(article, sourceName) {
  const authors = (article.tags || []).filter(t => t.startsWith('作者:'))
    .map(t => t.slice(3)).join('、') || '未知';
  const author = `<span class="meta-tag author" title="作者：${escapeHtml(authors)}">${ARTICLE_META_PERSON_ICON}<span>${escapeHtml(authors)}</span></span>`;
  const date = `<span class="meta-tag date">${formatDate(article.created_at)}</span>`;
  const label = escapeHtml(String(sourceName).replace(/^[0-9a-f]{32}--(?=.*\.xlsx?$)/i, ''));
  const source = article.source_url
    ? `<a class="meta-link" title="${escapeHtml(article.source_url)}" href="${escapeHtml(article.source_url)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">${label}</a>`
    : `<button type="button" class="meta-link" title="${escapeHtml(article.source_localpath || article.source_filename || sourceName)}" onclick="event.stopPropagation();openArticleListSource(event, ${Number(article.id)})">${label}</button>`;
  return author + date + source;
}

function openArticleListSource(event, articleId) {
  const article = state.articles.find(item => Number(item.id) === articleId);
  if (article?.source_localpath) openLocalPath(article.source_localpath);
  else if (article?.source_filename) openLocalFile(article.source_filename);
}

function renderArticleReaderSource(article) {
  if (article.source_url) {
    return `<a class="meta-link" href="${escapeHtml(article.source_url)}" target="_blank" rel="noopener">${escapeHtml(truncate(article.source_url, 60))}</a>`;
  }
  if (article.source_localpath) {
    const path = escapeHtml(article.source_localpath);
    return `<button type="button" class="meta-localpath" title="${path}" data-path="${path}" onclick="openLocalPath(this.dataset.path)">${ARTICLE_META_FILE_ICON}<span>${path}</span></button>`;
  }
  if (article.source_filename) {
    const label = article.source_filename.replace(/^[0-9a-f]{32}--(?=.*\.xlsx?$)/i, '');
    return `<button type="button" class="meta-link" title="${escapeHtml(label)}" data-filename="${escapeHtml(article.source_filename)}" onclick="openLocalFile(this.dataset.filename)">${escapeHtml(label)}</button>`;
  }
  return '';
}

async function renderArticleDetailInTab(tabId, a) {
  if (document.getElementById(tabId)?.querySelector('iframe.article-workbook-frame')?.contentWindow?.ApexWorkbook?.hasChanges()) return;
  const pageEl = $(tabId);
  if (!pageEl) return;
  
  const domains = renderArticleDomainTags(a, true);

  const sourceTag = `<span class="meta-tag source">${
    a.source_type === 'url' ? '网页' : (a.source_type === 'manual' ? '手动创建' : '本地文件')
  }</span>`;
  const dateTag = `<span class="meta-tag date">${formatDate(a.created_at)}</span>`;

  // 提取作者标签
  const tags = a.tags || [];
  const authorTag = tags
    .filter(t => t.startsWith('作者:'))
    .map(t => {
      const author = t.replace('作者:', '');
      return `<button type="button" class="meta-tag author" data-author="${escapeHtml(author)}" onclick="openEditAuthorModal(this.dataset.author)">${ARTICLE_META_PERSON_ICON}<span>${escapeHtml(author)}</span></button>`;
    })
    .join('');

  // 提取非作者标签
  const customTags = tags
    .filter(t => !t.startsWith('作者:'))
    .map(t => `<span class="meta-tag tag">${ARTICLE_META_TAG_ICON}<span>${escapeHtml(t)}</span></span>`)
    .join('');

  // 编辑标签按钮
  const editTagsBtn = `<button class="btn-secondary article-meta-edit-btn" title="编辑标签" aria-label="编辑标签" onclick="openEditTagsModal()">${ARTICLE_META_EDIT_ICON}<span>编辑标签</span></button>`;

  const sourceLink = renderArticleReaderSource(a);

  const isWorkbook = /\.xlsx?$/i.test(a.source_filename || a.source_localpath || '');
  // 正文与智能目录一起渲染：系统生成的目录不再插入正文，改由左侧侧栏展示
  const renderedBody = isWorkbook ? {html: escapeHtml(a.content || ''), toc: []} : renderStoredArticleBody(a);
  const sidebarHasToc = Array.isArray(renderedBody.toc) && renderedBody.toc.length > 0;

  pageEl.innerHTML = `
    <div class="tab-article-detail">
      <!-- 顶部工具栏 -->
      <div class="tab-article-toolbar">
        <div class="tab-article-toolbar-left">
          <span class="tab-article-title">${escapeHtml(a.title)}</span>
          <span class="article-law-info" aria-live="polite"></span>
          <button class="btn-icon article-title-edit-btn" title="编辑标题" aria-label="编辑标题" onclick="enableEditTitle()">
            <svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 11.5V14h2.5L13 6.5 9.5 3 2 10.5l1 1z" fill="none" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round"/><path d="M8.8 3.7l3.5 3.5" fill="none" stroke="currentColor" stroke-width="1.35"/></svg>
          </button>
        </div>
        <div class="tab-article-toolbar-right">
          <!-- 文章内搜索栏（带下拉列表） -->
          <div style="position:relative;display:flex;flex:1;gap:4px;align-items:center">
            <div class="detail-search-bar" style="flex:1">
              <svg class="detail-search-icon" width="14" height="14" viewBox="0 0 16 16"><circle cx="6.5" cy="6.5" r="5" stroke="currentColor" stroke-width="1.5" fill="none"/><path d="M10.5 10.5L14 14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>
              <input type="text" id="tab-detail-search-input-${tabId}" class="detail-search-input" placeholder="搜索…" oninput="onTabDetailSearchInput('${tabId}')" onkeydown="onTabDetailSearchKeydown(event, '${tabId}')" />
              <button class="detail-search-clear" onclick="clearTabDetailSearch('${tabId}')" style="display:none">
                <svg width="12" height="12" viewBox="0 0 12 12"><path d="M2 2l8 8M10 2L2 10" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>
              </button>
            </div>
            <!-- 搜索结果下拉列表 -->
            <div id="tab-detail-search-dropdown-${tabId}" class="detail-search-dropdown" style="display:none;position:absolute;top:100%;left:0;right:0;z-index:9999;max-height:320px;overflow-y:auto;background:var(--bg-card);border:1px solid var(--border);border-radius:6px;box-shadow:0 4px 16px rgba(0,0,0,0.12);margin-top:4px"></div>
          </div>
          <button class="btn-icon btn-article-ask" title="针对本文AI增强" onclick="openArticleAskPanel(${a.id})">
            <span class="ai-wordmark" aria-hidden="true">AI</span>
          </button>
      <button class="btn-icon" title="关联案件" onclick="addArticleToResearchProject(${a.id})">
            <svg width="16" height="16" viewBox="0 0 16 16"><path d="M2 3h4l1 1.4h7v8.6H2z" stroke="currentColor" stroke-width="1.4" fill="none"/><path d="M8 7v4M6 9h4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>
          </button>
          <button class="btn-icon" title="显示/隐藏知识关联" onclick="toggleTabRelationsPanel('${tabId}')">
            <svg width="16" height="16" viewBox="0 0 16 16"><circle cx="4" cy="8" r="2" fill="none" stroke="currentColor" stroke-width="1.3"/><circle cx="12" cy="4" r="2" fill="none" stroke="currentColor" stroke-width="1.3"/><circle cx="12" cy="12" r="2" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M5.8 7.1l4.3-2.2M5.8 8.9l4.3 2.2" stroke="currentColor" stroke-width="1.3"/></svg>
          </button>
          <button class="btn-icon" title="显示/隐藏笔记" onclick="toggleTabNotesPanel('${tabId}')">
            <svg width="16" height="16" viewBox="0 0 16 16"><path d="M3 3h10v8l-4 2-4-2V3z" stroke="currentColor" stroke-width="1.4" fill="none"/><path d="M5 5.5h6M5 8h4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>
          </button>
          <button class="btn-icon btn-delete" title="删除" onclick="deleteArticleFromTab('${tabId}', ${a.id})">
            <svg width="16" height="16" viewBox="0 0 16 16"><path d="M2 4h12M5 4V2.5h6V4M6 7v5M10 7v5M3 4l1 9.5a1 1 0 001 1h6a1 1 0 001-1L13 4" stroke="currentColor" stroke-width="1.4" fill="none" stroke-linecap="round"/></svg>
          </button>
          <button class="btn-icon" title="关闭" onclick="closeTab('${tabId}')">
            <svg width="16" height="16" viewBox="0 0 18 18"><path d="M2 2l14 14M16 2L2 16" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
          </button>
        </div>
      </div>
      <!-- 元信息 -->
      <div class="tab-article-meta">${renderArticleReaderMeta(domains + customTags, sourceTag + authorTag + dateTag + sourceLink + editTagsBtn)}</div>
      <!-- 内容区域 -->
      <div class="tab-article-content">
        <div class="tab-article-summary ${a.summary ? 'has-content' : ''}">
          <div class="sidebar-panes" data-toc-empty="${sidebarHasToc ? 'false' : 'true'}">
            <section class="sidebar-pane pane-toc"
              onmouseenter="if(this.parentNode.dataset.tocEmpty!=='true') this.parentNode.dataset.expand='toc'"
              onmouseleave="if(this.parentNode.dataset.tocEmpty!=='true'&&this.parentNode.dataset.expand==='toc') delete this.parentNode.dataset.expand">
              <header class="sidebar-pane-header"><span class="sidebar-pane-title">智能目录</span></header>
              <div class="sidebar-pane-body sidebar-toc-list">${renderSidebarTocHtml(renderedBody.toc, `tab-detail-body-${tabId}`)}</div>
            </section>
            <section class="sidebar-pane pane-summary"
              onmouseenter="if(this.parentNode.dataset.tocEmpty!=='true') this.parentNode.dataset.expand='summary'"
              onmouseleave="if(this.parentNode.dataset.tocEmpty!=='true'&&this.parentNode.dataset.expand==='summary') delete this.parentNode.dataset.expand">
              <header class="sidebar-pane-header"><span class="sidebar-pane-title">摘要</span></header>
              <div class="sidebar-pane-body">
                <div class="summary-text markdown-summary">${renderSummaryMarkdown(a.summary || '暂无摘要')}</div>
                <div class="tab-summary-actions">
                  <button class="tab-summary-ai-btn" onclick="regenerateArticleSummary(${a.id}, '${tabId}', this)" title="根据正文重新生成摘要">
                    <span class="summary-ai-icon">✦</span> AI 重新生成
                  </button>
                  <button class="tab-summary-edit-btn" onclick="openEditSummaryModalInTab('${tabId}')">
                    <svg width="13" height="13" viewBox="0 0 14 14"><path d="M3 10l8-8 3 3-8 8z" stroke="currentColor" stroke-width="1.4" fill="none"/><path d="M11 2v3M11 5h3" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>
                    编辑
                  </button>
                </div>
              </div>
            </section>
          </div>
        </div>
        <div class="tab-article-body" onscroll="handleArticleScroll('${tabId}', this)">
          <div class="article-knowledge-panel" id="article-knowledge-${tabId}">
            <div class="article-knowledge-header">
              <div class="article-knowledge-title"><strong>关联知识</strong><span class="article-knowledge-meta" aria-live="polite"></span></div>
              <button type="button" class="article-knowledge-refresh" aria-label="AI 重新提取" title="AI 重新提取" onclick="extractKnowledgeFromArticle(${a.id}, '${tabId}', this)">
                <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13.25 3.5v3.75H9.5m3.65 0a5.25 5.25 0 1 0-.55 3.25"/></svg>
              </button>
            </div>
            <div class="article-knowledge-content">正在加载…</div>
          </div>
          ${isWorkbook ? `<div class="article-workbook-host"><iframe class="article-workbook-frame" data-article-id="${Number(a.id)}" title="文章电子表格" src="/article-spreadsheet?article_id=${Number(a.id)}"></iframe></div>` : ''}
          <div class="tab-article-body-text" id="tab-detail-body-${tabId}" ${isWorkbook ? 'hidden' : ''}>${renderedBody.html}</div>
        </div>
        <aside class="tab-relations-panel hidden" id="article-relations-${tabId}">
          <div class="relations-panel-header">
            <div class="relations-panel-title">
              <span class="relations-panel-mark" aria-hidden="true"></span>
              <span class="relations-panel-eyebrow">知识网络</span>
              <strong>知识关联</strong>
              <small>已确认关系、候选提及与反向引用</small>
            </div>
            <div class="relations-panel-actions">
              <button type="button" class="btn-icon" title="重新识别关联" onclick="scanArticleRelations(${a.id}, '${tabId}', false)">↻</button>
              <button type="button" class="btn-icon" title="关闭知识关联" onclick="toggleTabRelationsPanel('${tabId}', false)">✕</button>
            </div>
          </div>
          <div class="relations-panel-content"><div class="relations-empty">正在加载关联…</div></div>
        </aside>
        <div class="tab-article-notes" id="tab-detail-notes-${tabId}">
          <div class="notes-header">
            <h3>阅读笔记</h3>
          </div>
          <div class="notes-list" id="tab-notes-list-${tabId}">
            <div class="notes-empty">暂无笔记</div>
          </div>
          <div class="notes-input-area">
            <textarea id="tab-note-input-${tabId}" class="note-textarea" placeholder="添加笔记..."></textarea>
            <div class="notes-actions">
              <button class="btn-primary btn-add-note" onclick="addNoteFromTab('${tabId}', ${a.id})">
                <svg width="14" height="14" viewBox="0 0 14 14"><path d="M7 1v12M1 7h12" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
                保存笔记
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
    <div class="article-reading-actions" aria-label="文章阅读操作">
      ${!isWorkbook && !renderedBody.html.includes('pdf-page-gallery') && !renderedBody.html.includes('article-pdf-recovery') ? `<button class="article-reading-action" type="button" onclick="openArticleLayoutPreview('${tabId}', this)">
        <span aria-hidden="true">✦</span><span>AI 排版</span>
      </button>` : ''}
      <button class="article-reading-action article-edit-action" type="button"
              onclick="openEditBodyModalInTab('${tabId}')" title="编辑正文">
        <svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 11.5V14h2.5L13 6.5 9.5 3 2 10.5l1 1z" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linejoin="round"/><path d="M8.8 3.7l3.5 3.5" fill="none" stroke="currentColor" stroke-width="1.45"/></svg>
        <span>编辑正文</span>
      </button>
      <button class="article-reading-action article-back-to-top" id="article-back-to-top-${tabId}"
              type="button" aria-label="返回文章顶部" title="返回文章顶部"
              data-article-tab-id="${tabId}">
        <svg width="15" height="15" viewBox="0 0 18 18" aria-hidden="true">
          <path d="M4 7l5-5 5 5M9 2v13" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        <span>一键置顶</span>
      </button>
    </div>
  `;
  
  setupArticleTagRows(pageEl);

  // 文章可能在后台异步加载完成。只有它仍是当前激活标签时，才允许更新
  // 全局“当前文章”；否则较慢返回的其他标签会污染当前标签的编辑/标签等操作。
  if (tabState.activeTabId === tabId) {
    currentArticleId = a.id;
    state.currentArticle = a;
  }
  
  // 保存当前文章ID到标签页元素
  pageEl.dataset.articleId = a.id;
  loadArticleLawInfo(pageEl, a.id);

  // 正文和笔记都是异步加载的；先绑定返回顶部按钮，避免笔记请求异常时跳过初始化。
  setupArticleBackToTop(tabId);
  setupTabArticleNoteSync(tabId);
  
  // 设置文本选中功能
  setupTabTextSelection(tabId);

  // PDF 页面图片版正文：构建可选中文字层（loadNotesForTab 会重渲染并再次增强）
  enhancePdfPageGalleries($(`tab-detail-body-${tabId}`));
  
  // 记录真正打开正文；这一步只执行本地规则识别，超长文章不会调用 AI。
  const relationOpen = registerArticleRelationOpen(a.id, tabId);

  // 加载笔记
  await Promise.all([
    loadNotesForTab(tabId, a.id),
    loadArticleKnowledge(tabId, a.id),
    relationOpen,
  ]);
  await loadArticleRelations(a.id, tabId);

  handlePendingTabArticleNavigation(tabId);
}
