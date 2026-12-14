

/* ─────────────────────────────────────────────
   笔记列表加载
───────────────────────────────────────────── */
function loadNotesList(query, requestVersion) {
  const grid = $('article-grid');
  const isCurrent = () => requestVersion === articleListRequestVersion && state.view === 'notes' && state.q === query;

  // 显示骨架屏
  grid.innerHTML = `
    <div class="loading-grid" style="display:contents">
      ${Array(6).fill('<div class="article-card skeleton"></div>').join('')}
    </div>`;

  // 使用 requestAnimationFrame 优化渲染
  requestAnimationFrame(async () => {
    if (!isCurrent()) return;
    try {
      const data = await apiFetch(query ? `/api/notes/search?q=${encodeURIComponent(query)}` : '/api/notes/all');
      if (!isCurrent()) return;
      state.total = data.notes.length;
      if (query) {
        renderNoteSearchResults(data.notes, query);
      } else {
        renderNotesList(data.notes);
        refreshNavCounts();
      }
    } catch (e) {
      if (!isCurrent()) return;
      const label = query ? '搜索笔记失败' : '加载笔记失败';
      grid.innerHTML = `<div role="alert" style="grid-column:1/-1;text-align:center;padding:60px;color:var(--danger)">${label}：${escapeHtml(e.message)}</div>`;
    }
  });
}

function renderNotesList(notes) {
  const grid = $('article-grid');

  // 设置容器类名以支持列表视图(笔记使用列表视图)
  grid.classList.add('list-view');

  if (notes.length === 0) {
    grid.innerHTML = `<div style="grid-column:1/-1;text-align:center;padding:60px;color:#64748b">
      <svg width="64" height="64" viewBox="0 0 64 64" fill="none" stroke="#94a3b8" stroke-width="2">
        <path d="M32 8v48M8 32h48"/>
      </svg>
      <p style="margin-top:20px;font-size:16px">暂无笔记</p>
    </div>`;
    return;
  }

  grid.innerHTML = notes.map(note => `
    <div class="note-card" onclick="${note.source_type === 'fada'
      ? `openFadaNoteInTab('${escapeAttr(note.fada_id)}')`
      : `openArticleAndHighlightNote(${note.article_id}, ${note.id})`}">
      <div class="note-header">
        <div class="note-article-title">
          <svg width="14" height="14" viewBox="0 0 16 16" fill="currentColor" style="margin-right:8px">
            <path d="M2 2a1 1 0 011-1h10a1 1 0 011 1v12a1 1 0 01-1 1H3a1 1 0 01-1-1V2z"/>
            <path d="M4 5h8M4 8h8M4 11h5"/>
          </svg>
          ${escapeHtml(note.article_title)}
          ${note.source_type === 'fada' ? '<span class="note-source-badge">法答网</span>' : ''}
        </div>
        <span class="note-date">${formatDate(note.created_at)}</span>
      </div>
      <div class="note-content">
        ${note.source_type === 'fada' && note.source_title ? `<div class="note-source-title">${escapeHtml(note.source_title)}</div>` : ''}
        <p class="note-text">${escapeHtml(note.content)}</p>
        ${note.selected_text ? `
          <div class="note-selected-block">
            <span class="note-selected-label">引用</span>
            <span class="note-selected-text">${escapeHtml(note.selected_text)}</span>
          </div>
        ` : ''}
      </div>
    </div>
  `).join('');
}

/* ─────────────────────────────────────────────
   文章列表加载
───────────────────────────────────────────── */
let articleListRequestVersion = 0;

function resetLawRecommendations() {
  const host = $('authoritative-search-fallback');
  if (!host) return;
  host.hidden = true;
  host.classList.remove('is-searching');
  host.replaceChildren();
}

function focusLawSearch() {
  $('search-input').focus();
  $('search-input').select();
}

function renderLawSearchGuide() {
  const guide = $('law-search-guide');
  if (!guide) return;
  const active = state.view === 'laws';
  const input = $('search-input');
  if (active) {
    const all = state.lawBranch === 'all';
    $('law-search-range').textContent = all ? '全部法律法规' : state.lawBranch;
    $('law-search-all').hidden = all;
    const local = !['all', 'title', 'content'].includes(state.searchScope);
    $('law-search-hint').textContent = local || articleOfflineMode
      ? '当前仅搜索已收录的法规。'
      : state.searchScope === 'content'
        ? '本地正文无匹配时，自动检索国家法规库和权威官网。'
        : '本地法规名称无匹配时，自动检索国家法规库和权威官网。';
    input.placeholder = state.searchScope === 'all' ? '搜索法规名称、简称或关键词…'
      : state.searchScope === 'title' ? '搜索法规名称或简称…'
      : `搜索已收录法规的${SEARCH_SCOPE_LABELS[state.searchScope]}…`;
    input.setAttribute('aria-describedby', 'law-search-hint');
  } else {
    input.placeholder = '搜索标题、摘要、正文…';
    input.removeAttribute('aria-describedby');
  }
  guide.hidden = !active;
}

const lawSearchAliases = new Map([
  ['民诉', '民事诉讼法'], ['民诉法', '民事诉讼法'], ['刑诉', '刑事诉讼法'], ['刑诉法', '刑事诉讼法'],
  ['行诉法', '行政诉讼法'], ['民诉法解释', '关于适用《中华人民共和国民事诉讼法》的解释'],
  ['民诉解释', '关于适用《中华人民共和国民事诉讼法》的解释'], ['广仲规则', '广州仲裁委员会仲裁规则']
]);

function lawTitleQuery(raw) {
  const name = raw.replace(/\s*第[一二三四五六七八九十百千万零〇两\d]+条(?:之[一二三四五六七八九十\d]+)?(?:第[一二三四五六七八九十\d]+[款项])*$/, '')
    .trim().replace(/^[《〈](.+)[》〉]$/, '$1');
  return lawSearchAliases.get(name) || name || raw;
}

function looksLikeLawQuery(raw) {
  const name = lawTitleQuery(raw).replace(/\s/g, '').replace(/[（(](?:试行|暂行|[一二三四五六七八九十\d]+|\d{4}年?(?:修[订正])?版?)[）)]$/, '');
  if (name.length < 2 || name.length > 150 || /[?？@]|\d{7}|(?:方法|想法|做法|写法|说法|看法|(?<!预)算法)$/.test(name)) return false;
  return /(?:法典|法|法规|条例|规定|办法|细则|规则|(?:法典?|建工|制度|的)解释|指引|通则|解释[一二三四五六七八九十]|法修正案)$/.test(name)
    || /^(?:最高人民法院|最高人民检察院|国务院|全国人民代表大会).+(?:决定|通知|批复|意见)$/.test(name);
}

function offerLawSearch(filter, total, articles = []) {
  const host = $('authoritative-search-fallback');
  if (!host || !filter.q || filter.page !== 1 || !['laws', 'all'].includes(filter.view)
      || !['all', 'title', 'content'].includes(filter.searchScope) || articleOfflineMode
      || filter.q.length < 2 || filter.q.length > 200) return;
  const laws = filter.view === 'laws';
  if (total && !laws && !looksLikeLawQuery(filter.q)) return;
  // A body reference alone does not mean the requested law is in this directory.
  const query = lawTitleQuery(filter.q);
  const missingTitle = total && laws && filter.searchScope !== 'content' &&
    !articles.some(row => matchesLawTitle(row.law_official_title || row.title, query)) &&
    !lawDirectoryItems.some(row => (filter.lawBranch === 'all' || row.branch === filter.lawBranch) &&
      matchesLawTitle(row.title, query));
  // Leave likely private identifiers and searches within personal filters under manual control.
  const manual = /@|\d{7}|https?:\/\/|[（(]\d{4}[）)]\S+号/.test(filter.q) ||
    filter.author || filter.domain || filter.customTag || filter.customCategory;
  if (!manual && (!total || missingTitle)) {
    loadAuthoritativeSearchFallback(filter.q);
  } else {
    host.hidden = false;
    host.innerHTML = `<button type="button" class="kb-tool-btn" onclick="loadAuthoritativeSearchFallback(state.q)">检索国家法规库及权威官网</button>`;
  }
}

async function refreshArticleDomainCounts(filter, total, requestVersion) {
  if (!filter.domain || filter.q || filter.author || filter.customTag || filter.customCategory ||
      filter.customCategoryTags?.length || filter.view !== 'all' || articleOfflineMode) return;
  // Classification can finish while this page is open. Refresh the catalog,
  // then use this response's total for the selected scope to avoid stale badges.
  await loadDomains();
  if (requestVersion !== articleListRequestVersion) return;
  const root = (_domainsEditorCache || []).find(row => row.domain === filter.domain);
  if (!root) return;
  const node = filter.subcategoryId
    ? (root.children || []).find(row => Number(row.id) === Number(filter.subcategoryId))
    : root;
  if (node) {
    node.count = Number(total) || 0;
    renderDomains(_domainsEditorCache);
    writeNavDirectoryCache(DOMAINS_OFFLINE_CACHE_KEY, _domainsEditorCache);
  }
}
async function loadArticles() {
  resetLawRecommendations();
  renderLawSearchGuide();
  renderKnowledgeSearchFeedback(null, '');
  const requestVersion = ++articleListRequestVersion;
  const filter = {...state, customCategoryTags: state.customCategoryTags ? [...state.customCategoryTags] : null};
  const pinScope = generateArticleListPinScope();
  // 如果是笔记视图
  if (filter.view === 'notes') {
    renderPagination(0, 1, filter.pageSize);
    loadNotesList(filter.q, requestVersion);
    return;
  }

  const grid = $('article-grid');

  // 显示骨架屏
  grid.innerHTML = `
    <div class="loading-grid" style="display:contents">
      ${Array(6).fill('<div class="article-card skeleton"></div>').join('')}
    </div>`;

  // 使用 requestAnimationFrame 优化渲染
  requestAnimationFrame(async () => {
    if (requestVersion !== articleListRequestVersion) return;
    const params = new URLSearchParams({
      page: filter.page,
      page_size: filter.pageSize,
      fuzzy: filter.fuzzy,
      semantic: filter.fuzzy,
    });
    if (filter.q) params.set('q', filter.q);
    if (filter.view === 'laws') {
      params.set('law_branch', filter.lawBranch || 'all');
      if (filter.q && ['all', 'title'].includes(filter.searchScope)) params.set('q', lawTitleQuery(filter.q));
    }
    if (filter.searchScope && filter.searchScope !== 'all') params.set('search_scope', filter.searchScope);
    if (filter.domain) params.set('domain', filter.domain);
    if (filter.subcategoryId) params.set('subcategory_id', filter.subcategoryId);
    if (filter.view === 'pending-domains') params.set('classification_status', 'needs_review');
    if (filter.author) params.set('author', filter.author);
    if (filter.customTag) params.set('custom_tag', filter.customTag);
    if (filter.currentTagGroupId) params.set('tag_group_id', filter.currentTagGroupId);
    params.set('pin_scope', pinScope);
    if (filter.customCategoryTags && filter.customCategoryTags.length > 0) {
      params.set('custom_tags', filter.customCategoryTags.join(','));
    }
    if (filter.customCategory && !filter.customCategoryTags?.length) {
      if (requestVersion !== articleListRequestVersion) return;
      state.total = 0; state.articles = []; renderArticles([]); renderPagination(0, 1, filter.pageSize);
      offerLawSearch(filter, 0);
      return;
    }
    if (filter.view === 'url') params.set('source_type', 'url');
    if (filter.view === 'file') params.set('source_type', 'file');

    try {
      const data = await apiFetch(`/api/articles?${params}`);
      if (requestVersion !== articleListRequestVersion) return;
      state.total = data.total;
      renderKnowledgeSearchFeedback(data.search_info, filter.q);
      
      // 获取文章列表并根据排序模式处理
      let articles = data.articles;
      
      // 只有在"自定义排序"模式下、无搜索词且是第一页时，才应用自定义排序
      if (filter.sortMode === 'custom' && !filter.q && filter.page === 1) {
        articles = applyArticleOrder(articles);
      }
      
      state.articles = articles;  // 保存文章列表到state
      renderArticles(articles);
      renderPagination(data.total, data.page, data.page_size);
      offerLawSearch(filter, data.total, articles);
      refreshArticleDomainCounts(filter, data.total, requestVersion).catch(() => {});
    } catch (e) {
      if (requestVersion !== articleListRequestVersion) return;
      grid.innerHTML = `<div style="grid-column:1/-1;text-align:center;padding:60px;color:#dc2626">加载失败：${escapeHtml(e.message)}</div>`;
    }
  });
}

function renderKnowledgeSearchFeedback(info, query) {
  const node = $('knowledge-search-feedback');
  if (!node) return;
  node.hidden = !query;
  node.textContent = !query ? '' : [info?.method === 'bm25+dense_rrf' ? '关键词与语义检索 · 相似内容需核对适用条件' : '文字检索', info?.notice || ''].filter(Boolean).join(' · ');
}

function renderArticles(articles) {
  const grid = $('article-grid');
  const activeHealthFilter = state.healthFilter || null;
  const sourceArticles = articles || [];
  articles = activeHealthFilter
    ? sourceArticles.filter(a => articleMatchesHealthFilter(a, activeHealthFilter))
    : sourceArticles;
  
  // 调试：检查是否有重复的文章ID
  const articleIds = articles.map(a => a.id);
  const uniqueIds = [...new Set(articleIds)];
  if (articleIds.length !== uniqueIds.length) {
    console.warn('发现重复的文章ID！', {
      total: articleIds.length,
      unique: uniqueIds.length,
      duplicates: articleIds.filter((id, index) => articleIds.indexOf(id) !== index),
      articles: articles.map(a => ({ id: a.id, title: a.title }))
    });
  }

  // 永远只显示列表视图，并清掉上一次视图可能残留的布局类
  grid.className = 'article-grid list-view';

  if (articles.length === 0) {
    if (activeHealthFilter) {
      const labels = { missingSummary: '缺摘要文章', uncategorized: '未分类文章', todo: '待处理文章' };
      grid.innerHTML = `
        <div class="empty-state">
          <p>当前页暂无${labels[activeHealthFilter] || '匹配文章'}</p>
          <span>该筛选只针对当前列表结果</span>
          <button class="kb-tool-btn" onclick="clearHealthFilter()" style="margin-top:14px">显示全部当前结果</button>
        </div>`;
      renderBulkActionBar();
      return;
    }
    const messages = {
      all: state.q ? '未找到匹配文章' : '暂无文章',
      laws: state.q ? '未找到匹配的本地法规' : '这里还没有收录法规',
      url: '暂无网页来源文章',
      file: '暂无文档来源文章'
    };
    const hints = {
      all: state.q ? '试试调整搜索词，或开启智能搜索查找相近表述' : '点击「添加知识」导入网页或文档',
      laws: state.q ? '可换用法规全称或关键词' : '在顶部搜索法规，点击「一键添加」即可收录',
      url: '点击「添加知识」导入网页',
      file: '点击「添加知识」上传文档'
    };
    grid.innerHTML = `
      <div class="empty-state">
        <svg width="64" height="64" viewBox="0 0 64 64" fill="none">
          <circle cx="32" cy="32" r="30" stroke="#cbd5e0" stroke-width="2"/>
          <path d="M20 24h24M20 32h16M20 40h12" stroke="#cbd5e0" stroke-width="2" stroke-linecap="round"/>
        </svg>
        <p>${messages[state.view] || '暂无文章'}</p>
        <span>${hints[state.view] || hints.all}</span>
      </div>`;
    renderHealthStrip();
    renderBulkActionBar();
    return;
  }

  // 使用 DocumentFragment 批量插入DOM
  const fragment = document.createDocumentFragment();

  articles.forEach(a => {
    const isUrl = a.source_type === 'url';

    const domains = renderArticleDomainTags(a);
    const insightBadges = buildArticleInsightBadges(a, articles);
    const status = getArticleStatus(a.id);

    // 根据搜索范围决定高亮哪些字段
    const scope = state.searchScope || 'all';
    const hlTitle = (scope === 'all' || scope === 'title') ? highlightText(a.title || '', state.q, true) : escapeHtml(a.title || '');
    const hlSummary = (scope === 'all' || scope === 'summary') ? highlightText(truncate(a.summary, 120), state.q, true) : escapeHtml(truncate(a.summary, 120));

    // 搜索范围为"标签"或"全部"时，将命中标签内联到 domains 行（高亮显示）
    let matchedTagsInline = '';
    if (state.q && (scope === 'all' || scope === 'tags')) {
      const qLower = state.q.toLowerCase();
      const allTags = (a.tags || []).filter(t => !t.startsWith('作者:'));
      const matched = allTags.filter(t => t.toLowerCase().includes(qLower));
      if (matched.length > 0) {
        matchedTagsInline = matched.map(t =>
          renderArticleListTag('custom', t, t, '', '', 'card-matched-tag', true)
        ).join('');
      }
    }
    const sourceName = isUrl
      ? (a.source_url ? new URL(a.source_url).hostname.replace('www.', '') : '网页')
      : (a.source_filename || '文档');

    const pinIcon = a.pinned
      ? `<svg width="14" height="14" viewBox="0 0 14 14" style="fill:#ec4899;stroke:#ec4899;"><path d="M7 1c.5 0 1 .5 1 1v.5l2.5.5c.5.1.8.6.7 1.1-.1.3-.3.5-.6.6l-.6.1-.5 3.5c-.1.5-.5.9-1 1l-1.5.5v2c0 .3-.2.5-.5.5s-.5-.2-.5-.5v-2l-1.5-.5c-.5-.1-.9-.5-1-1l-.5-3.5-.6-.1c-.3-.1-.5-.3-.6-.6-.1-.5.2-1 .7-1.1l2.5-.5v-.5c0-.5.5-1 1-1z"/></svg>`
      : `<svg width="14" height="14" viewBox="0 0 14 14" style="fill:none;stroke:currentColor;"><path d="M7 1c.5 0 1 .5 1 1v.5l2.5.5c.5.1.8.6.7 1.1-.1.3-.3.5-.6.6l-.6.1-.5 3.5c-.1.5-.5.9-1 1l-1.5.5v2c0 .3-.2.5-.5.5s-.5-.2-.5-.5v-2l-1.5-.5c-.5-.1-.9-.5-1-1l-.5-3.5-.6-.1c-.3-.1-.5-.3-.6-.6-.1-.5.2-1 .7-1.1l2.5-.5v-.5c0-.5.5-1 1-1z"/></svg>`;

    const card = document.createElement('div');
    card.className = 'article-card';
    card.setAttribute('data-article-id', a.id);
    // 只有在自定义排序模式下才允许拖拽
    if (state.sortMode === 'custom') {
      card.setAttribute('draggable', 'true');
    }

    // 生成正文命中上下文片段 HTML（仅在有搜索词且正文命中时）
    const snippets = (a.content_snippets || []);
    const snippetsHtml = snippets.length > 0
      ? `<div class="card-content-snippets">${snippets.map((s, index) =>
          `<div class="card-content-snippet" data-search-snippet-index="${index}">${highlightText(s.text, state.q, true)}</div>`
        ).join('')}</div>`
      : '';
    const match = a.search_match;
    const semanticMatchHtml = match && !snippets.length
      ? `<div class="card-content-snippets"><div class="card-content-snippet" data-search-evidence><b>${escapeHtml(match.label || '命中内容')}：</b>${escapeHtml(match.text || '')}</div></div>`
      : '';

    // 拖拽手柄HTML（仅在自定义排序模式下显示）
    const dragHandleHtml = state.sortMode === 'custom'
      ? `<div class="article-drag-handle" title="拖拽排序" onmousedown="event.stopPropagation()">
      <svg width="14" height="14" viewBox="0 0 24 24">
        <path d="M8 7h2v2H8V7zm0 4h2v2H8v-2zm0 4h2v2H8v-2zm6-8h2v2h-2V7zm0 4h2v2h-2v-2zm0 4h2v2h-2v-2z" 
              fill="currentColor" fill-rule="evenodd"/>
      </svg>
    </div>`
      : '';

    // 所有卡片都使用列表视图
    card.className = 'article-card article-card-list';
    card.onclick = (e) => {
      // 如果正在拖拽，不触发点击事件
      if (!articleIsDragging) {
        recordRecentArticle(a);
        const snippet = e.target.closest('[data-search-snippet-index]');
        if (snippet) {
          const match = snippets[Number(snippet.dataset.searchSnippetIndex)];
          if (match) return openDetailAtOffset(a.id, match.offset, '', a.title, state.q);
        }
        // 在标签页中打开文章详情
        openArticleInTab(a.id, a.title);
      }
    };
    card.innerHTML = `
      ${dragHandleHtml}
      <div class="card-list-left">
        <div class="card-list-content">
          <div class="card-title">${hlTitle}</div>
          <div class="card-insights">${insightBadges}</div>
          <div class="card-summary">${hlSummary || '<span style="color:#94a3b8">暂无摘要</span>'}</div>
          ${snippetsHtml}
          ${semanticMatchHtml}
        </div>
      </div>
      <div class="card-list-right">
        <div class="card-list-meta">
          <span class="card-actions">
            <label class="article-select article-select-inline" onclick="event.stopPropagation()" title="选择文章">
              <input type="checkbox" ${state.selectedArticleIds.has(a.id) ? 'checked' : ''}
                     onchange="toggleArticleSelection(${a.id}, this.checked)">
            </label>
            <span class="card-pin" onclick="event.stopPropagation();addArticleToResearchProject(${a.id})" title="关联案件">
              <svg width="14" height="14" viewBox="0 0 14 14" style="fill:none;stroke:currentColor;"><path d="M1.8 3h3.6l1 1.2h5.8v7.3H1.8z" stroke-width="1.2"/><path d="M7 6.2v3.5M5.25 8h3.5" stroke-width="1.2" stroke-linecap="round"/></svg>
            </span>
            <span class="card-pin" onclick="event.stopPropagation();togglePinned(${a.id}, ${a.pinned ? 0 : 1})" title="${a.pinned ? '取消置顶' : '置顶'}">${pinIcon}</span>
          </span>
        </div>
        <select class="card-status-select" onclick="event.stopPropagation()" onchange="setArticleStatus(${a.id}, this.value)" title="处理状态">
          <option value="new" ${status === 'new' ? 'selected' : ''}>未读</option>
          <option value="reading" ${status === 'reading' ? 'selected' : ''}>待读</option>
          <option value="todo" ${status === 'todo' ? 'selected' : ''}>待整理</option>
          <option value="done" ${status === 'done' ? 'selected' : ''}>已整理</option>
        </select>
      </div>
      <div class="card-domains">${renderArticleReaderMeta(domains + matchedTagsInline + (a.tags || [])
        .filter(t => !t.startsWith('作者:') && !(state.q && (scope === 'all' || scope === 'tags') && t.toLowerCase().includes(state.q.toLowerCase())))
        .map(t => renderArticleListTag('custom', t)).join(''), renderArticleListProvenance(a, sourceName))}</div>
    `;
    if (match) card.querySelector('[data-search-evidence]')?.addEventListener('click', event => {
      event.stopPropagation();
      recordRecentArticle(a);
      if (match.field === 'content') openDetailAtOffset(a.id, Number(match.offset) || 0, match.text || '', a.title);
      else openArticleInTab(a.id, a.title);
    });

    // 添加拖拽事件监听器
    card.addEventListener('dragstart', (e) => handleArticleDragStart(e, a.id));
    card.addEventListener('dragend', handleArticleDragEnd);
    card.addEventListener('dragover', handleArticleDragOver);
    card.addEventListener('dragleave', handleArticleDragLeave);
    card.addEventListener('drop', handleArticleDrop);

    fragment.appendChild(card);
  });

  grid.innerHTML = '';
  grid.appendChild(fragment);
  setupArticleTagRows(grid);

  // 绑定卡片标题悬停滚动
  bindCardTitleScroll(grid);

  // 更新排序模式按钮
  renderSortModeToggle();
  renderSavedViews();
  renderHealthStrip();
  renderBulkActionBar();
}

function renderAuthoritativeResultCard(item, type) {
  if (type === 'national-law') {
    const saved = lawDirectoryItems.find(row => row.bbbs === item.bbbs);
    return `<article class="authoritative-result-card">
      <div class="authoritative-result-main">
        <div class="authoritative-result-title">${escapeHtml(item.title)}</div>
        <div class="authoritative-result-meta">
          <span class="authoritative-source-badge national">国家法规库 MCP</span>
          ${nationalLawMeta(item)}
        </div>
      </div>
      <div class="authoritative-result-actions">
        ${nationalLawSource(item)}
        ${saved ? collectedArticleButton(saved.id) : `<button type="button" class="btn-primary" data-bbbs="${escapeAttr(item.bbbs)}" onclick="importNationalLaw(this.dataset.bbbs, this)">一键添加</button>`}
      </div>
    </article>`;
  }
  const encoded = encodeURIComponent(JSON.stringify(item));
  return `<article class="authoritative-result-card">
    <div class="authoritative-result-main">
      <div class="authoritative-result-title">${escapeHtml(item.title)}</div>
      ${item.snippet ? `<p class="authoritative-result-snippet">${escapeHtml(item.snippet)}</p>` : ''}
      <div class="authoritative-result-meta"><span class="authoritative-source-badge">权威官网</span><span>${escapeHtml(item.source || item.host || '')}</span></div>
    </div>
    <div class="authoritative-result-actions">
      <a class="btn-secondary" href="${escapeAttr(item.url)}" target="_blank" rel="noopener noreferrer">查看原网站</a>
      <button type="button" class="btn-primary" data-authoritative-item="${encoded}" onclick="importAuthoritativeWebResult(this)">一键添加</button>
    </div>
  </article>`;
}

function matchesLawTitle(title, query) {
  // The national database can split even an exact query into unrelated words.
  const normalize = text => text.replace(/[《》〈〉\s（）()，,。；;：:·—_-]/g, '').toLowerCase();
  const key = normalize(title);
  const terms = query.split(/\s+/).map(normalize).filter(Boolean);
  return terms.length && terms.every(term => key.includes(term));
}

async function loadAuthoritativeSearchFallback(raw) {
  const host = $('authoritative-search-fallback');
  const version = articleListRequestVersion;
  const current = () => version === articleListRequestVersion && state.q === raw && !host.hidden;
  const fulltext = state.searchScope === 'content';
  const query = fulltext ? raw : lawTitleQuery(raw);
  const local = state.total ? '继续查找相关法规' : '当前范围未找到本地结果';
  const pending = (label, hint) => {
    host.innerHTML = `<div class="authoritative-search-loading"><span class="authoritative-spinner"></span><div><strong>${label}</strong><small>${escapeHtml(hint)}</small></div></div>`;
  };
  const post = (url, payload) => apiFetch(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, ...payload })
  });
  host.hidden = false;
  host.classList.add('is-searching');
  hideSearchSuggestions();
  pending('正在检索国家法规库 MCP', `${local} · ${query}`);
  const area = $('tab-content-area');
  const header = $('tab-page-main').querySelector('.topbar');
  if (host.getBoundingClientRect().top < header.getBoundingClientRect().bottom ||
      host.getBoundingClientRect().top > area.getBoundingClientRect().bottom - 220) {
    area.scrollTop += host.getBoundingClientRect().top - header.getBoundingClientRect().bottom - 12;
  }
  let rows = [], source = 'national-law';
  const errors = [];
  try {
    const data = await post('/api/national-laws/search', {
      search_scope: fulltext ? 'fulltext' : 'title', exact: true, statuses: [3, 4], limit: 20
    });
    rows = data.results.filter(item => item.bbbs && item.title && (fulltext || matchesLawTitle(item.title, query))).slice(0, 8);
  } catch (error) {
    errors.push('国家法规库暂不可用');
  }
  if (!current()) return;
  const reason = errors[0] || '国家法规库未找到匹配法规';
  if (!rows.length) {
    source = 'official-web';
    pending('正在检索权威官网', `${reason} · ${query}`);
    try {
      const data = await post('/api/authoritative-legal-search', { limit: 8 });
      rows = data.results.filter(item => item.title && /^https?:\/\//i.test(item.url));
    } catch (error) {
      errors.push('官网检索暂不可用');
    }
  }
  if (!current()) return;
  const retry = '<button type="button" class="kb-tool-btn" onclick="loadAuthoritativeSearchFallback(state.q)">重新检索</button>';
  if (!rows.length) {
    const message = errors.length ? errors.join('，') : '国家法规库和权威官网均未找到匹配法规';
    host.innerHTML = `<div class="authoritative-search-empty"><strong>${message}</strong>
      <span>${escapeHtml(query)} · 可尝试法规全称或更短的关键词。</span>${retry}</div>`;
    return;
  }
  const web = source === 'official-web';
  const context = web ? `${reason}，以下官网结果可能包含历史版本，请核对原文`
    : `${local} · ${fulltext ? '正文' : '标题'}匹配 · 有效或尚未生效`;
  host.innerHTML = `
    <div class="authoritative-search-head">
      <div><strong>${web ? '权威官网' : '国家法规库推荐'} · ${escapeHtml(query)}</strong><small>${context}</small></div>
      <span>${rows.length} 条</span>
    </div>
    <div class="authoritative-result-list">${rows.map(item => renderAuthoritativeResultCard(item, source)).join('')}</div>`;
}

async function importAuthoritativeWebResult(button) {
  let item;
  try { item = JSON.parse(decodeURIComponent(button.dataset.authoritativeItem || '')); }
  catch (_) { showToast('结果信息无效，请重新搜索', 'error'); return; }
  const originalText = button.textContent;
  button.disabled = true;
  button.textContent = '添加中…';
  try {
    const data = await apiFetch('/api/submit/url', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        url: item.url, fetch_url: item.import_url || item.url,
        title: /(?:\.\.\.|…)$/.test(item.title) ? '' : item.title,
        source: item.source || item.host || '权威官网', explore_result: true,
      }),
    });
    if (!data.id) throw new Error(data.message || '未收到收录的文章编号');
    button.outerHTML = collectedArticleButton(data.id);
    showToast(data.duplicate ? '该内容已在知识库中' : '已收录到知识库');
    loadStats(); loadDomains(); loadAuthors();
  } catch (e) {
    button.disabled = false;
    button.textContent = originalText;
    showToast(e.message || '添加失败', 'error');
  }
}

/**
 * 为容器内所有 .card-title 绑定：
 * mouseenter → 若文字超出宽度，则匀速向左滚动直到末尾
 * mouseleave → 立即复位
 * 滚动速度：60px/s（约1行字符/秒）
 */
function bindCardTitleScroll(container) {
  const titles = container.querySelectorAll('.card-title');
  titles.forEach(el => {
    // 避免重复绑定
    if (el._scrollBound) return;
    el._scrollBound = true;

    el.addEventListener('mouseenter', () => {
      // 先恢复原始文字（首次执行时包裹 span）
      if (!el.dataset.originalText) {
        el.dataset.originalText = el.textContent;
      }
      // 计算溢出距离
      const containerW = el.offsetWidth;
      // 临时展开全文测量真实宽度
      const tempSpan = document.createElement('span');
      tempSpan.style.cssText = 'position:absolute;visibility:hidden;white-space:nowrap;font-size:inherit;font-weight:inherit;letter-spacing:inherit;';
      tempSpan.textContent = el.dataset.originalText;
      document.body.appendChild(tempSpan);
      const fullW = tempSpan.offsetWidth;
      document.body.removeChild(tempSpan);

      const overflow = fullW - containerW + 40; // 40 = padding-right
      if (overflow <= 0) return; // 不溢出，无需滚动

      const duration = overflow / 60; // 60px/s 匀速

      el.classList.add('scrolling');
      el.innerHTML = `<span style="animation-duration:${duration}s">${escapeHtml(el.dataset.originalText)}</span>`;
      el.querySelector('span').style.setProperty('--scroll-dist', `-${overflow}px`);
    });

    el.addEventListener('mouseleave', () => {
      if (!el.classList.contains('scrolling')) return;
      el.classList.remove('scrolling');
      // 恢复纯文字（省略号状态由CSS控制）
      el.textContent = el.dataset.originalText || el.textContent;
    });
  });
}

function renderPagination(total, page, pageSize) {
  const totalPages = Math.ceil(total / pageSize);

  const fpEl   = document.getElementById('floating-pagination');
  const fpPrev = document.getElementById('fp-prev');
  const fpNext = document.getElementById('fp-next');
  const fpPages = document.getElementById('fp-pages');
  const fpPageSize = document.getElementById('fp-page-size-select');

  if (!fpEl) return;

  if (totalPages <= 1) {
    fpEl.style.display = 'none';
    return;
  }

  fpEl.style.display = 'flex';
  window._fpPage  = page;
  window._fpTotal = totalPages;
  window._fpPageSize = pageSize;
  if (fpPageSize) fpPageSize.value = String(pageSize);
  fpPrev.disabled = page <= 1;
  fpNext.disabled = page >= totalPages;

  // 超过2页时渲染可点击页码
  if (!fpPages) return;
  if (totalPages <= 2) {
    // 只有2页：显示 "1 / 2" 纯文本
    fpPages.innerHTML = `<span class="fp-info-text">${page} / ${totalPages}</span>`;
    return;
  }

  // 3页以上：渲染页码按钮（最多展示7个槽位）
  const nums = getFpPageNumbers(page, totalPages);
  let html = '';
  for (const n of nums) {
    if (n === '...') {
      html += `<span class="fp-ellipsis">…</span>`;
    } else {
      html += `<button class="fp-page-btn${n === page ? ' active' : ''}" onclick="goPage(${n})">${n}</button>`;
    }
  }
  fpPages.innerHTML = html;
}

/** 生成页码序列（最多7个槽位，含省略号） */
function getFpPageNumbers(current, total) {
  const mobile = window.matchMedia && window.matchMedia('(max-width: 760px)').matches;
  if (mobile) {
    if (total <= 5) return Array.from({ length: total }, (_, i) => i + 1);
    if (current <= 2) return [1, 2, 3, '...', total];
    if (current >= total - 1) return [1, '...', total - 2, total - 1, total];
    return [1, '...', current, '...', total];
  }
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1);
  if (current <= 4) return [1, 2, 3, 4, 5, '...', total];
  if (current >= total - 3) return [1, '...', total - 4, total - 3, total - 2, total - 1, total];
  return [1, '...', current - 1, current, current + 1, '...', total];
}


function goPage(p) {
  state.page = p;
  loadArticles();
  document.querySelector('.main').scrollTop = 0;
}

const ARTICLE_PAGE_SIZE_KEY = 'legal_kb_article_page_size';
const ARTICLE_PAGE_SIZE_OPTIONS = new Set([10, 20, 50]);

function loadArticlePageSizePreference() {
  try {
    const saved = Number(localStorage.getItem(ARTICLE_PAGE_SIZE_KEY));
    return ARTICLE_PAGE_SIZE_OPTIONS.has(saved) ? saved : 10;
  } catch (e) {
    return 10;
  }
}

function saveArticlePageSizePreference(pageSize) {
  try {
    localStorage.setItem(ARTICLE_PAGE_SIZE_KEY, String(pageSize));
  } catch (e) { /* ignore */ }
}

function changeArticlePageSize(value) {
  const next = Number(value);
  if (!ARTICLE_PAGE_SIZE_OPTIONS.has(next) || next === state.pageSize) return;
  state.pageSize = next;
  state.page = 1;
  state.selectedArticleIds.clear();
  renderBulkActionBar();
  saveArticlePageSizePreference(next);
  loadArticles();
  document.querySelector('.main')?.scrollTo({ top: 0, behavior: 'smooth' });
  showToast(`每页显示 ${next} 篇`);
}

/* ─────────────────────────────────────────────
   排序模式切换（时间排序 vs 自定义拖拽排序）
───────────────────────────────────────────── */

/**
 * 读取当前视图/筛选的排序模式偏好
 * 键格式与 generateArticleOrderKey() 保持一致，以便区分不同分类
 */
function getSortModeKey() {
  const k = generateArticleOrderKey();
  return `sortMode_${k}`;
}

function loadSortModePreference() {
  try {
    return localStorage.getItem(getSortModeKey()) || 'time';
  } catch (e) {
    return 'time';
  }
}

function saveSortModePreference(mode) {
  try {
    localStorage.setItem(getSortModeKey(), mode);
  } catch (e) { /* ignore */ }
}

function generateArticleListPinScope() {
  if (state.view === 'laws') return `law:${state.lawBranch || 'all'}`;
  const filters = [];
  const currentView = state.view || 'all';

  if (state.domain) filters.push(`domain:${state.domain}`);
  if (state.subcategoryId) filters.push(`subcategory:${state.subcategoryId}`);
  if (state.author) filters.push(`author:${state.author}`);
  if (state.currentTagGroupId) filters.push(`tag_group:${state.currentTagGroupId}`);
  else if (state.customTag) filters.push(`tag:${state.customTag}`);
  if (state.customCategory) filters.push(`category:${state.customCategory}`);
  if (state.view === 'url') filters.push('source:url');
  if (state.view === 'file') filters.push('source:file');

  if (filters.length === 0) {
    return `view:${currentView === 'list' ? 'all' : currentView}`;
  }
  return filters.join('|');
}

/** 切换排序模式 */
function toggleSortMode() {
  const newMode = state.sortMode === 'time' ? 'custom' : 'time';
  state.sortMode = newMode;
  saveSortModePreference(newMode);
  renderSortModeToggle();

  // 重新加载文章列表以应用新排序
  state.page = 1;
  loadArticles();

  // 给用户提示
  const label = newMode === 'custom' ? '已切换为自定义排序，可拖拽卡片调整顺序' : '已切换为按上传时间排序';
  showToast(label);
}

/** 更新视图切换按钮图标和 title */
function renderListViewToggle() {
  const toggleBtn = document.getElementById('view-toggle-btn');
  if (!toggleBtn) return;

  const icon = state.listViewMode === 'grid'
    ? `<svg width="16" height="16" viewBox="0 0 16 16"><path d="M2 3h12M2 7h12M2 11h12" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>`
    : `<svg width="16" height="16" viewBox="0 0 16 16"><rect x="2" y="2" width="5" height="5" rx="1" stroke="currentColor" stroke-width="1.4" fill="none"/><rect x="9" y="2" width="5" height="5" rx="1" stroke="currentColor" stroke-width="1.4" fill="none"/><rect x="2" y="9" width="5" height="5" rx="1" stroke="currentColor" stroke-width="1.4" fill="none"/><rect x="9" y="9" width="5" height="5" rx="1" stroke="currentColor" stroke-width="1.4" fill="none"/></svg>`;

  const title = state.listViewMode === 'grid' ? '列表视图' : '网格视图';
  toggleBtn.innerHTML = `${icon}`;
  toggleBtn.title = title;
}

/** 更新排序按钮图标和 title */
function renderSortModeToggle() {
  const btn = document.getElementById('sort-toggle-btn');
  if (!btn) return;

  if (state.sortMode === 'custom') {
    btn.title = '当前：自定义排序（点击切换为时间排序）';
    btn.classList.add('sort-mode-custom');
    btn.innerHTML = `<svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <path d="M3 4h10M3 8h6M3 12h3" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
      <path d="M12 7v6M10 11l2 2 2-2" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>`;
  } else {
    btn.title = '当前：按上传时间排序（点击切换为自定义排序）';
    btn.classList.remove('sort-mode-custom');
    btn.innerHTML = `<svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <path d="M3 4h10M3 8h7M3 12h4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
      <path d="M12 9V3M10 5l2-2 2 2" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>`;
  }
}

/* ─────────────────────────────────────────────
   文章列表密度
───────────────────────────────────────────── */
const ARTICLE_DENSITY_KEY = 'legal_kb_article_density';
const ARTICLE_DENSITY_OPTIONS = new Set(['compact', 'standard', 'comfortable']);
const ARTICLE_DENSITY_LABELS = { compact: '紧凑', standard: '标准', comfortable: '舒适' };

const SEARCH_SCOPE_KEY = 'legal_kb_search_scope';
const SEARCH_SCOPE_DIRTY_KEY = 'legal_kb_search_scope_dirty';
const SEARCH_SCOPE_API = '/api/preferences/default-search-scope';
const SEARCH_SCOPE_OPTIONS = new Set(['all', 'title', 'summary', 'content', 'tags', 'notes', 'author']);
const SEARCH_SCOPE_LABELS = { all: '全部', title: '标题', summary: '摘要', content: '正文', tags: '标签', notes: '笔记', author: '作者' };
// The default is independent of a saved view's temporary state.searchScope.
let searchScopePreference = null;
let searchScopeWriting = false;
let searchScopeRetryNeeded = false;

function loadSearchScopePreference() {
  if (searchScopePreference) return searchScopePreference.scope;
  // A session copy only exists when the persistent store rejected a newer choice.
  for (const key of ['sessionStorage', 'localStorage']) {
    try {
      const storage = window[key];
      const saved = storage.getItem(SEARCH_SCOPE_KEY);
      let pending = storage.getItem(SEARCH_SCOPE_DIRTY_KEY);
      if (pending === '1') pending = saved; // Older versions stored only a flag.
      const dirty = SEARCH_SCOPE_OPTIONS.has(pending);
      if (dirty || SEARCH_SCOPE_OPTIONS.has(saved)) {
        searchScopePreference = { scope: dirty ? pending : saved, dirty };
        return searchScopePreference.scope;
      }
    } catch { /* Storage may be disabled. */ }
  }
  searchScopePreference = { scope: 'all', dirty: false };
  return searchScopePreference.scope;
}

function cacheSearchScopePreference(scope, dirty) {
  searchScopePreference = { scope, dirty };
  function store(storage) {
    // Save the pending choice atomically, even if the second write hits quota.
    if (dirty) storage.setItem(SEARCH_SCOPE_DIRTY_KEY, scope);
    else storage.removeItem(SEARCH_SCOPE_DIRTY_KEY);
    storage.setItem(SEARCH_SCOPE_KEY, scope);
  }
  try {
    store(localStorage);
  } catch {
    try { store(sessionStorage); } catch { /* Retry from memory. */ }
    return;
  }
  try {
    sessionStorage.removeItem(SEARCH_SCOPE_DIRTY_KEY);
    sessionStorage.removeItem(SEARCH_SCOPE_KEY);
  } catch { /* Storage unavailable. */ }
}

function saveSearchScopePreference(scope) {
  cacheSearchScopePreference(scope, true);
  return pushSearchScopeToServer();
}

async function pushSearchScopeToServer() {
  if (searchScopeWriting) return;
  searchScopeWriting = true;
  try {
    // Serialize writes and collapse changes made while a request is in flight.
    while (searchScopePreference.dirty) {
      const choice = searchScopePreference;
      searchScopeRetryNeeded = false;
      try {
        const response = await fetchWithTimeout(SEARCH_SCOPE_API, {
          method: 'PUT', keepalive: true,
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ scope: choice.scope })
        }, 10000);
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        if (!data.success || data.scope !== choice.scope) throw new Error('服务端未确认搜索范围');
        if (choice === searchScopePreference) cacheSearchScopePreference(choice.scope, false);
      } catch (error) {
        if (choice !== searchScopePreference) continue;
        searchScopeRetryNeeded = true;
        console.warn('默认搜索范围同步失败，连接恢复后重试:', error);
        return;
      }
    }
  } finally {
    searchScopeWriting = false;
  }
}

async function syncSearchScopeFromServer() {
  const localScope = loadSearchScopePreference();
  const initial = searchScopePreference;
  if (initial.dirty) return pushSearchScopeToServer();
  searchScopeRetryNeeded = false;
  let data;
  try {
    const response = await fetchWithTimeout(`${SEARCH_SCOPE_API}?_=${Date.now()}`, {
      cache: 'no-store'
    }, 10000);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    data = await response.json();
    if (!SEARCH_SCOPE_OPTIONS.has(data.scope)) throw new Error('搜索范围无效');
  } catch (error) {
    if (initial !== searchScopePreference) return;
    searchScopeRetryNeeded = true;
    console.warn('读取默认搜索范围失败，继续使用本地设置:', error);
    return;
  }
  // Never let a slow startup GET replace a selection made since it began.
  if (initial !== searchScopePreference) return;
  if (!data.updated_at) {
    if (localScope !== 'all') return saveSearchScopePreference(localScope);
    return;
  }
  cacheSearchScopePreference(data.scope, false);
  if (state.activeSavedViewId) return renderSearchScopeSetting();
  const changed = state.searchScope !== data.scope;
  applySearchScopePreference();
  if (changed && state.q) onSearchInput();
  else if (changed && state.view === 'laws') renderLawSearchGuide();
}

function applySearchScopePreference() {
  const scope = loadSearchScopePreference();
  state.searchScope = scope;
  renderSearchScopeControl(scope);
  renderSearchScopeSetting();
}

function renderSearchScopeControl(scope) {
  const trigger = $('search-scope');
  const label = SEARCH_SCOPE_LABELS[scope];
  if (!trigger || !label) return;
  trigger.value = scope;
  trigger.querySelector('span').textContent = label;
  trigger.setAttribute('aria-label', `搜索范围，当前为${label}`);
  $('search-scope-menu').querySelectorAll('[role="menuitemradio"]').forEach(option => {
    option.setAttribute('aria-checked', String(option.value === scope));
  });
}

function initSearchScopeMenu() {
  const trigger = $('search-scope');
  const menu = $('search-scope-menu');
  const control = trigger.parentElement;
  menu.innerHTML = Object.entries(SEARCH_SCOPE_LABELS).map(([scope, label]) => `
    <button type="button" role="menuitemradio" tabindex="-1" value="${scope}" aria-checked="false">
      <span>${label}</span>
      <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true"><path d="m3 7 2.5 2.5L11 4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>
    </button>`).join('');
  const options = Array.from(menu.querySelectorAll('button'));

  function close(restoreFocus = false) {
    if (menu.hidden) return;
    menu.hidden = true;
    trigger.setAttribute('aria-expanded', 'false');
    if (restoreFocus) trigger.focus({ preventScroll: true });
  }

  function open() {
    hideSearchSuggestions();
    renderSearchScopeControl(trigger.value);
    menu.hidden = false;
    trigger.setAttribute('aria-expanded', 'true');
    (options.find(option => option.value === trigger.value) || options[0]).focus({ preventScroll: true });
  }

  trigger.addEventListener('click', () => {
    if (menu.hidden) open();
    else close(true);
  });
  menu.addEventListener('click', event => {
    const option = event.target.closest('button');
    if (!option) return;
    renderSearchScopeControl(option.value);
    onSearchScopeChanged();
    renderSearchScopeSetting();
    close(true);
  });
  control.addEventListener('keydown', event => {
    const { key } = event;
    if (menu.hidden) {
      if (key !== 'ArrowDown' && key !== 'ArrowUp') return;
      event.preventDefault();
      open();
      return;
    }
    if (key === 'Tab') {
      close(true);
      return;
    }
    if (key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      close(true);
      return;
    }
    const index = options.indexOf(document.activeElement);
    const last = options.length - 1;
    const next = { ArrowDown: (index + 1) % options.length, ArrowUp: index <= 0 ? last : index - 1, Home: 0, End: last }[key];
    if (next === undefined) return;
    event.preventDefault();
    options[next].focus();
  });
  control.addEventListener('focusout', event => {
    if (!control.contains(event.relatedTarget)) close();
  });
  document.addEventListener('pointerdown', event => {
    if (!control.contains(event.target)) close();
  });
}

function renderSearchScopeSetting() {
  const settingSelect = $('settings-search-scope-select');
  if (settingSelect) settingSelect.value = loadSearchScopePreference();
}

function setSearchScopePreference(scope) {
  if (!SEARCH_SCOPE_OPTIONS.has(scope)) return;
  saveSearchScopePreference(scope);
  applySearchScopePreference();
  showToast(`默认搜索范围：${SEARCH_SCOPE_LABELS[scope]}`);
  onSearchInput();
}

function loadArticleDensityPreference() {
  try {
    const saved = localStorage.getItem(ARTICLE_DENSITY_KEY);
    return ARTICLE_DENSITY_OPTIONS.has(saved) ? saved : 'standard';
  } catch (e) {
    return 'standard';
  }
}

function saveArticleDensityPreference(mode) {
  try {
    localStorage.setItem(ARTICLE_DENSITY_KEY, mode);
  } catch (e) { /* ignore */ }
}

function applyArticleDensity() {
  const mode = ARTICLE_DENSITY_OPTIONS.has(state.articleDensity) ? state.articleDensity : 'standard';
  document.body.classList.remove('density-compact', 'density-standard', 'density-comfortable');
  document.body.classList.add(`density-${mode}`);
  renderArticleDensityControl();
}

function setArticleDensity(mode) {
  if (!ARTICLE_DENSITY_OPTIONS.has(mode)) return;
  state.articleDensity = mode;
  applyArticleDensity();
  saveArticleDensityPreference(mode);
  closeDensityMenu();

  showToast(`文章列表密度：${ARTICLE_DENSITY_LABELS[mode]}`);
}

function renderArticleDensityControl() {
  const mode = ARTICLE_DENSITY_OPTIONS.has(state.articleDensity) ? state.articleDensity : 'standard';
  const currentLabel = $('density-current-label');
  if (currentLabel) currentLabel.textContent = ARTICLE_DENSITY_LABELS[mode] || '标准';

  document.querySelectorAll('.density-option').forEach(btn => {
    const active = btn.dataset.density === mode;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-pressed', active ? 'true' : 'false');
  });
}

function toggleDensityMenu(event) {
  if (event) event.stopPropagation();
  const menu = $('density-menu');
  const trigger = $('density-trigger');
  if (!menu) return;
  const willOpen = !menu.classList.contains('open');
  menu.classList.toggle('open', willOpen);
  if (trigger) trigger.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
}

function closeDensityMenu() {
  const menu = $('density-menu');
  const trigger = $('density-trigger');
  if (!menu) return;
  menu.classList.remove('open');
  if (trigger) trigger.setAttribute('aria-expanded', 'false');
}

document.addEventListener('click', (event) => {
  const menu = $('density-menu');
  if (menu && !menu.contains(event.target)) closeDensityMenu();
});

document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') closeDensityMenu();
});
