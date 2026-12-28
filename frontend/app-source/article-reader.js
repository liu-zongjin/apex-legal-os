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
    await renderArticleDetailInTab(tabId, a, !hasPendingNavigation);
    if (!isCurrentLoad()) return;
    if (searchMatch?.noteId) {
      await jumpToNoteInTab(tabId, searchMatch.noteId);
    } else if (searchMatch) {
      scrollTabBodyToOffset(tabId, searchMatch.offset, searchMatch.quote, searchMatch.term);
    }
    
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
  return `<div class="article-tag-row"><div class="article-tag-viewport"><div class="article-tag-items">${tags}</div></div><button type="button" class="article-tag-toggle" aria-expanded="false" onclick="toggleArticleTags(event, this)" onpointerdown="event.stopPropagation()" ondragstart="event.preventDefault(); event.stopPropagation()">展开标签</button></div>`;
}

// Keep provenance outside the collapsible classification labels in both readers.
function renderArticleReaderMeta(tags, metadata) {
  return `<div class="article-metadata-bar">${renderArticleTagRow(tags)}<div class="article-reader-provenance">${metadata}</div></div>`;
}

let articleTagResizeObserver;
function updateArticleTagOverflow(rows) {
  // Measure the whole page in phases so each card doesn't force another layout.
  const visible = [];
  for (const row of rows) {
    const width = row.clientWidth;
    if (!width) continue;
    const items = row.querySelector('.article-tag-items');
    const button = row.querySelector('.article-tag-toggle');
    if (items && button) visible.push({row, width, items, button});
  }
  // Measure with the full row available. Toggling [hidden] on every button
  // makes WebKit re-evaluate page-wide :has() rules and can drop focus.
  for (const {row, button} of visible) {
    if (row.classList.contains('has-overflow')) button.style.position = 'absolute';
  }
  for (const entry of visible) {
    const {items} = entry;
    entry.lineHeight = Math.ceil(Math.max(0, ...Array.from(items.children || [], label => {
      const style = getComputedStyle(label);
      return (parseFloat(style.lineHeight) || 18) + parseFloat(style.paddingTop) +
        parseFloat(style.paddingBottom) + parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth);
    }))) || 26;
    entry.overflow = items.scrollHeight > entry.lineHeight + 1;
  }
  // A visible disclosure takes space away from the labels and can add a line.
  for (const {row, button, overflow} of visible) {
    if (button.style.position) button.style.position = '';
    row.classList.toggle('has-overflow', overflow);
  }
  for (const entry of visible) entry.expandedHeight = entry.items.scrollHeight;
  for (const {row, width, lineHeight, expandedHeight} of visible) {
    row.style.setProperty('--article-tags-line-height', `${lineHeight}px`);
    row.style.setProperty('--article-tags-expanded-height', `${expandedHeight}px`);
    row.dataset.measuredWidth = String(width);
    syncArticleTagExpansion(row);
  }
}

function setupArticleTagRows(root) {
  if (!articleTagResizeObserver && typeof ResizeObserver !== 'undefined') {
    const sidebar = document.getElementById('sidebar');
    const grid = document.getElementById('article-grid');
    let pending = false;
    // A reversal or the final resize can occur before the motion marker
    // clears. Read the current list once at rest, even if it was replaced.
    function settleList() {
      if (sidebar.hasAttribute('data-sidebar-motion')) {
        requestAnimationFrame(settleList);
        return;
      }
      pending = false;
      const rows = [...grid.querySelectorAll('.article-tag-row')].filter(row =>
        row.clientWidth && row.clientWidth !== Number(row.dataset.measuredWidth));
      if (rows.length) updateArticleTagOverflow(rows);
    }
    articleTagResizeObserver = new ResizeObserver(entries => {
      const changed = [];
      const moving = sidebar?.hasAttribute('data-sidebar-motion');
      entries.forEach(entry => {
        if (!entry.target.isConnected) articleTagResizeObserver.unobserve(entry.target);
        else if ((moving || pending) && grid?.contains(entry.target)) {
          if (!pending) requestAnimationFrame(settleList);
          pending = true;
        }
        else if (Number(entry.target.dataset.measuredWidth) !== entry.target.clientWidth) changed.push(entry.target);
      });
      if (changed.length) updateArticleTagOverflow(changed);
    });
  }
  const rows = root.querySelectorAll('.article-tag-row');
  rows.forEach(row => {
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
    articleTagResizeObserver?.observe(row);
  });
  updateArticleTagOverflow(rows);
}

function syncArticleTagExpansion(row) {
  const expanded = row.classList.contains('has-overflow') &&
    (row.dataset.pinned === 'true' || row.dataset.hovered === 'true' || row.dataset.focused === 'true');
  row.classList.toggle('is-expanded', expanded);
  const button = row.querySelector('.article-tag-toggle');
  button.setAttribute('aria-expanded', String(Boolean(expanded)));
  const label = row.dataset.pinned === 'true' ? '收起标签' : '展开标签';
  if (button.textContent !== label) button.textContent = label;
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

function renderArticleDetailMeta(a) {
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
      return `<button type="button" class="meta-tag author" title="作者：${escapeHtml(author)}" data-author="${escapeHtml(author)}" onclick="openEditAuthorModal(this.dataset.author)">${ARTICLE_META_PERSON_ICON}<span>${escapeHtml(author)}</span></button>`;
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

  return renderArticleReaderMeta(domains + customTags, sourceTag + authorTag + dateTag + sourceLink + editTagsBtn);
}

function renderArticleReaderSource(article) {
  if (article.source_url) {
    return `<a class="meta-link reader-source-url" title="${escapeHtml(article.source_url)}" href="${escapeHtml(article.source_url)}" target="_blank" rel="noopener"><span>${escapeHtml(truncate(article.source_url, 60))}</span><span>原文↗</span></a>`;
  }
  if (article.source_localpath) {
    const path = escapeHtml(article.source_localpath);
    const name = escapeHtml(article.source_localpath.split(/[\\/]/).pop() || article.source_localpath);
    return `<button type="button" class="meta-localpath" title="${path}" data-path="${path}" onclick="openLocalPath(this.dataset.path)">${ARTICLE_META_FILE_ICON}<span>${name}</span></button>`;
  }
  if (article.source_filename) {
    const label = article.source_filename.replace(/^[0-9a-f]{32}--(?=.*\.xlsx?$)/i, '');
    return `<button type="button" class="meta-link" title="${escapeHtml(label)}" data-filename="${escapeHtml(article.source_filename)}" onclick="openLocalFile(this.dataset.filename)">${escapeHtml(label)}</button>`;
  }
  return '';
}

// 宽屏侧栏独立收起。窄屏借用阅读区临时展示，返回正文后仍是原来的阅读位置。
function syncReaderPanelButtons(tabId) {
  const page = $(tabId);
  if (!page) return;
  for (const button of page.querySelectorAll('.reader-sidebar-toggle,.reader-notes-toggle')) {
    const panel = $(button.getAttribute('aria-controls'));
    if (!panel) continue;
    const toc = button.classList.contains('reader-sidebar-toggle');
    const overlay = toc ? matchMedia('(max-width: 1100px)').matches : shouldUseTabbedArticleReader();
    if (!overlay) panel.classList.remove('reader-overlay-open');
    const visible = overlay ? panel.classList.contains('reader-overlay-open')
      : !panel.classList.contains('reader-panel-closed');
    button.setAttribute('aria-expanded', String(visible));
  }
}

function dismissReaderOverlays(tabId) {
  const page = $(tabId);
  const open = page?.querySelector('.reader-overlay-open');
  if (!open) return false;
  open.classList.remove('reader-overlay-open');
  syncReaderPanelButtons(tabId);
  return true;
}

function toggleReaderSidebar(tabId) {
  const sidebar = $(`reader-sidebar-${tabId}`);
  if (!sidebar) return;
  if (matchMedia('(max-width: 1100px)').matches) {
    const show = !sidebar.classList.contains('reader-overlay-open');
    dismissReaderOverlays(tabId);
    if (show) {
      toggleTabRelationsPanel(tabId, false);
      sidebar.classList.add('reader-overlay-open');
      syncReaderOutline($(`tab-detail-body-${tabId}`));
      const current = sidebar.querySelector('[aria-current="location"]') || sidebar.querySelector('.sidebar-toc-link');
      const focus = current?.getClientRects().length ? current : sidebar.querySelector('.reader-close-sidebar');
      focus?.focus({preventScroll: true});
      focus?.scrollIntoView({block: 'nearest'});
    } else {
      $(tabId).querySelector('.reader-sidebar-toggle')?.focus({preventScroll: true});
    }
  } else {
    sidebar.classList.toggle('reader-panel-closed');
  }
  syncReaderPanelButtons(tabId);
  scheduleTabNoteSync(tabId);
}

function setupReaderSidebars(tabId) {
  const page = $(tabId);
  const detail = page.querySelector('.tab-article-detail');
  setupReaderPanes(detail);
  detail.addEventListener('keydown', event => {
    if (event.defaultPrevented || event.isComposing || event.key !== 'Escape') return;
    const open = detail.querySelector('.reader-overlay-open,.tab-relations-panel:not(.hidden)');
    if (!open) return;
    event.preventDefault();
    event.stopPropagation();
    if (!dismissReaderOverlays(tabId)) toggleTabRelationsPanel(tabId, false);
    detail.querySelector(`[aria-controls="${CSS.escape(open.id)}"]`)?.focus({preventScroll: true});
  });
  detail.addEventListener('pointerdown', event => {
    if (matchMedia('(max-width: 1100px)').matches && !event.target.closest('.reader-overlay-open,.reader-sidebar-toggle,.reader-notes-toggle')) {
      dismissReaderOverlays(tabId);
    }
  });
  syncReaderPanelButtons(tabId);
}

async function renderArticleDetailInTab(tabId, a, restorePosition = false) {
  if (document.getElementById(tabId)?.querySelector('iframe.article-workbook-frame')?.contentWindow?.ApexWorkbook?.hasChanges()) return;
  const pageEl = $(tabId);
  if (!pageEl) return;

  const isWorkbook = /\.xlsx?$/i.test(a.source_filename || a.source_localpath || '');
  // 正文与智能目录一起渲染：系统生成的目录不再插入正文，改由左侧侧栏展示
  const renderedBody = isWorkbook ? {toc: []} : renderStoredArticleBody(a);
  const sidebarHasToc = Array.isArray(renderedBody.toc) && renderedBody.toc.length > 0;

  pageEl.innerHTML = `
    <div class="tab-article-detail">
      <!-- 顶部工具栏 -->
      <div class="tab-article-toolbar">
        <div class="tab-article-toolbar-left">
          <button type="button" class="btn-icon reader-close-article" aria-label="关闭文章" title="关闭当前文章" onclick="closeTab('${tabId}')"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>
          <h2 class="tab-article-title" title="${escapeHtml(a.title)}">${escapeHtml(a.title)}</h2>
          <button class="btn-icon article-title-edit-btn" title="编辑标题" aria-label="编辑标题" onclick="enableEditTitle()">
            <svg class="reader-icon" width="17" height="17" aria-hidden="true" focusable="false"><use href="#reader-icon-edit"/></svg>
          </button>
          <span class="article-law-info" aria-live="polite"></span>
        </div>
        <div class="tab-article-toolbar-right">
          <!-- 文章内搜索栏（带下拉列表） -->
          <div class="reader-search" role="search" aria-label="文章内搜索">
            <div class="detail-search-bar">
              <svg class="reader-icon detail-search-icon" width="16" height="16" aria-hidden="true" focusable="false"><use href="#reader-icon-search"/></svg>
              <input type="text" id="tab-detail-search-input-${tabId}" class="detail-search-input" placeholder="搜索正文" aria-label="搜索正文" />
              <button class="detail-search-clear" aria-label="清除搜索" onclick="clearTabDetailSearch('${tabId}')" style="display:none"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>
            </div>
            <!-- 搜索结果下拉列表 -->
            <div id="tab-detail-search-dropdown-${tabId}" class="detail-search-dropdown" style="display:none"></div>
          </div>
          <div class="reader-tools" role="group" aria-label="文章操作">
            <button class="btn-icon btn-article-ask" aria-label="针对本文 AI 增强" title="针对本文 AI 增强" onclick="openArticleAskPanel(${a.id})">
              <svg class="reader-icon" width="21" height="21" aria-hidden="true" focusable="false"><use href="#reader-icon-ai"/></svg>
            </button>
            <button class="btn-icon" aria-label="关联案件" title="关联案件" onclick="addArticleToResearchProject(${a.id})">
              <svg class="reader-icon" width="19" height="19" aria-hidden="true" focusable="false"><use href="#reader-icon-case"/></svg>
            </button>
            <button class="btn-icon btn-delete" aria-label="删除文章" title="移入回收站" onclick="deleteArticleFromTab('${tabId}', ${a.id})">
              <svg class="reader-icon" width="19" height="19" aria-hidden="true" focusable="false"><use href="#reader-icon-trash"/></svg>
            </button>
          </div>
          <div class="reader-tools" role="group" aria-label="阅读侧栏">
            <button class="btn-icon reader-relations-toggle" aria-label="知识关联" aria-expanded="false" aria-controls="article-relations-${tabId}" title="显示/隐藏知识关联" onclick="toggleTabRelationsPanel('${tabId}')">
              <svg class="reader-icon" width="19" height="19" aria-hidden="true" focusable="false"><use href="#reader-icon-relations"/></svg>
            </button>
            <button class="btn-icon reader-notes-toggle" title="显示/隐藏阅读笔记与 AI 问答" aria-label="阅读笔记与 AI 问答" aria-controls="tab-detail-notes-${tabId}" onclick="toggleTabNotesPanel('${tabId}')">
              <svg class="reader-icon" width="19" height="19" aria-hidden="true" focusable="false"><use href="#reader-icon-notes"/></svg>
            </button>
          </div>
        </div>
      </div>
      <!-- 元信息 -->
      <div class="tab-article-meta">${renderArticleDetailMeta(a)}</div>
      <!-- 内容区域 -->
      <div class="tab-article-content">
        <div id="reader-sidebar-${tabId}" class="tab-article-summary ${a.summary ? 'has-content' : ''}">
          <div class="sidebar-panes" data-toc-empty="${sidebarHasToc ? 'false' : 'true'}">
            ${renderReaderTocPane(renderedBody.toc, `tab-detail-body-${tabId}`, tabId)}
            <section class="sidebar-pane pane-summary">
              <header class="sidebar-pane-header">${readerPaneButton('summary', '摘要')}</header>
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
        <div class="tab-article-center">
          <div class="tab-article-body" tabindex="0" role="region" aria-label="文章正文" onscroll="handleArticleScroll('${tabId}', this)">
            <div class="article-knowledge-panel" id="article-knowledge-${tabId}">
              <div class="article-knowledge-header">
                <div class="article-knowledge-title"><strong>关联知识</strong><span class="article-knowledge-meta" aria-live="polite"></span></div>
                <button type="button" class="article-knowledge-toggle" hidden aria-controls="article-knowledge-list-${tabId}" aria-expanded="false" aria-label="展开关联知识">
                  <span>展开全部</span>
                  <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="m3.5 5 3.5 3.5L10.5 5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>
                </button>
                <button type="button" class="article-knowledge-refresh" aria-label="AI 重新提取" title="AI 重新提取" onclick="extractKnowledgeFromArticle(${a.id}, '${tabId}', this)">
                  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13.25 3.5v3.75H9.5m3.65 0a5.25 5.25 0 1 0-.55 3.25"/></svg>
                </button>
              </div>
              <div class="article-knowledge-content"><div class="article-knowledge-empty" role="status">正在加载…</div></div>
            </div>
            ${isWorkbook ? `<div class="article-workbook-host"><iframe class="article-workbook-frame" data-article-id="${Number(a.id)}" title="文章电子表格" src="/article-spreadsheet?article_id=${Number(a.id)}"></iframe></div>` : ''}
            <div class="tab-article-body-text" id="tab-detail-body-${tabId}" ${isWorkbook ? 'hidden' : ''}></div>
          </div>
          <div class="article-reading-actions" role="group" aria-label="文章阅读操作">
            <button class="article-reading-action reader-sidebar-toggle" type="button" title="目录与摘要" aria-label="目录与摘要" aria-controls="reader-sidebar-${tabId}" onclick="toggleReaderSidebar('${tabId}')">
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><rect x="1.5" y="2.5" width="13" height="11" rx="2"/><path d="M6 3v10M3.5 5.5H4m-.5 2H4m-.5 2H4"/></svg>
              <span>目录<span class="reader-summary-label">与摘要</span></span>
            </button>
            <span class="reader-progress" title="阅读进度"></span>
            ${!isWorkbook && !renderedBody.fragment.querySelector('.pdf-page-gallery,.article-pdf-recovery') ? `<button class="article-reading-action" type="button" onclick="openArticleLayoutPreview('${tabId}', this)">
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
              <button type="button" class="btn-icon" title="关闭知识关联" onclick="toggleTabRelationsPanel('${tabId}', false)" aria-label="关闭知识关联"><i class="apex-close-icon" aria-hidden="true"></i></button>
            </div>
          </div>
          <div class="relations-panel-content"><div class="relations-empty">正在加载关联…</div></div>
        </aside>
        <div class="tab-article-notes" id="tab-detail-notes-${tabId}">
          <div class="notes-header">
            <h3>阅读笔记</h3>
            ${readerCloseButton('notes', '收起阅读侧栏', `toggleTabNotesPanel('${tabId}', false)`)}
          </div>
          <div class="notes-list" id="tab-notes-list-${tabId}">
            ${readerEmptyNotesHtml()}
          </div>
          <div class="notes-input-area">
            <textarea id="tab-note-input-${tabId}" class="note-textarea" aria-label="添加阅读笔记" placeholder="添加笔记…"></textarea>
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

  `;
  
  const body = $(`tab-detail-body-${tabId}`);
  if (isWorkbook) body.textContent = a.content || '';
  else body.replaceChildren(renderedBody.fragment);
  if (document.documentElement.classList.contains('native-shell') &&
      a.content?.length >= 24000 && body.childElementCount >= 16 &&
      CSS.supports('content-visibility', 'auto') && CSS.supports('contain-intrinsic-block-size', 'auto none') &&
      !body.querySelector('img, video, audio, iframe, canvas, table, .pdf-page-gallery')) {
    body.classList.add('reader-long-text');
  }
  const searchInput = $(`tab-detail-search-input-${tabId}`);
  searchInput.addEventListener('input', event => {
    if (!event.isComposing) onTabDetailSearchInput(tabId);
  });
  searchInput.addEventListener('compositionend', () => onTabDetailSearchInput(tabId));
  searchInput.addEventListener('keydown', event => onTabDetailSearchKeydown(event, tabId));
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

  // 在异步请求前绑定导航和滚动同步，笔记请求失败也可正常阅读。
  setupReaderSidebars(tabId);
  window.setupMobileArticleReader?.(pageEl.querySelector('.tab-article-detail'));
  setupTabArticleNoteSync(tabId);
  
  // 设置文本选中功能
  setupTabTextSelection(tabId);
  if (!isWorkbook) setupArticleQuestions(tabId, a.id);

  // 不等待笔记等附属请求，避免其完成后覆盖用户刚刚执行的正文定位。
  if (restorePosition) restoreArticleReadPositionInTab(tabId, a.id);

  // PDF 页面图片版正文：构建可选中文字层，批注复用相同的页面节点
  enhancePdfPageGalleries(body);
  
  // 记录真正打开正文；这一步只执行本地规则识别，超长文章不会调用 AI。
  const reader = pageEl.querySelector('.tab-article-detail');
  const relationOpen = registerArticleRelationOpen(a.id, tabId);

  // 加载笔记
  await Promise.all([
    loadNotesForTab(tabId, a.id),
    loadArticleKnowledge(tabId, a.id),
    relationOpen,
  ]);
  if (!reader.isConnected) return;
  await loadArticleRelations(a.id, tabId);
  if (reader.isConnected && tabState.activeTabId === tabId) handlePendingTabArticleNavigation(tabId);
}
