
/* 我的笔记 uses the reader's note IDs and anchors. The library query and
   selection belong to this tab, independently of the home article filters. */
function mountMyNotes(page) {
  const icons = {
    library: 'M3 5v14M7 4v15M11 5v14M15 5l3-1 4 14-3 1z',
    book: 'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5Q17 3 12 6v14',
    note: 'M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2M8 8h8m-8 4h8m-8 4h4',
    star: 'm12 2 3 6.4 7 .9-5.1 5 1.3 7-6.2-3.4-6.2 3.4 1.3-7-5.1-5 7-.9z',
    review: 'M5.5 21V5a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v16L12 16.5z',
    quote: 'M4 13h5V6H3v7q0 4 5 6m8-6h5V6h-6v7q0 4 5 6',
    article: 'M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9zm0 0v6h6M8 13h8m-8 4h5',
    fada: 'M20 16q2-2 2-5a10 8.5 0 1 0-17 6l-1 4 5-2q6 1.5 11-3M8 9h8m-8 4h5',
    search: 'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6',
    sort: 'M4 6h10M4 11h7M4 16h4M17 5v14m-4-4 4 4 4-4',
    batch: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M8 12l3 3 5-6',
    check: 'M4 12l5 5L20 6',
    prev: 'm15 5-7 7 7 7', next: 'm9 5 7 7-7 7', down: 'm6 9 6 6 6-6',
    expand: 'M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5',
    shrink: 'M4 9h5V4m6 0v5h5M4 15h5v5m6 0v-5h5',
    export: 'M12 15V3m-4 4 4-4 4 4m-9 4H4v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8h-3',
    refresh: 'M20 9a8.5 8.5 0 1 0 .2 5M20 3.5V9h-5.5',
    copy: 'M9 8h10a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2v-9a2 2 0 0 1 2-2M4 16H3V5a2 2 0 0 1 2-2h11v1',
    edit: 'M4 20l4.4-1L21 6.4 17.6 3 5 15.6zM15 6l3 3',
    new: 'M14 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8M10 14l1-3 8.5-8.5 2 2L13 13z',
    case: 'M4 7h16q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V9q0-2 2-2M8 7V5q0-2 2-2h4q2 0 2 2v2M2 12q10 4 20 0m-10 1v2',
    trash: 'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15m-8 4v7m4-7v7',
    more: 'M5 12h.2m6.7 0h.2m6.7 0h.2',
    open: 'M6 18 18 6M7 6h11v11',
    filters: 'M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2M9 4v16M5.7 8h.6m-.6 4h.6',
    shuffle: 'M3 6h2c6 0 7 12 13 12h3m-3-3 3 3-3 3m0-18 3 3-3 3m3-3h-3q-2 0-4 3M3 18h2q2 0 5-4',
    calendar: 'M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2M8 3v4m8-4v4M3 10h18',
    clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 7v5l3 2',
  };
  const icon = name => `<svg class="mn-icon mn-i-${name}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="${icons[name]}"/></svg>`;
  const button = (action, glyph, label, text = '', extra = '') => `<button type="button" data-action="${action}"
    title="${escapeAttr(label)}" aria-label="${escapeAttr(label)}" ${extra}>${glyph ? icon(glyph) : ''}${text}</button>`;
  const menu = 'aria-haspopup="true" aria-expanded="false"';
  const filters = {
    all: ['全部笔记', 'library'], star: ['星标笔记', 'star'], review: ['待复习', 'review'],
    quote: ['含摘录', 'quote'], article: ['知识库文章', 'article'], fada: ['法答网', 'fada'],
  };
  const scopes = { all: '全部', content: '笔记', quote: '摘录', title: '来源', full: '含关联正文' };
  const orders = { newest: '日期从新到旧', oldest: '日期从旧到新', title: '按来源标题' };
  const flagKey = 'stella.my-notes.flags.v1';
  const draftKey = 'stella.my-notes.draft.v1';
  const perPage = 50;
  let notes = [], results = [], currentKey = '', activeFilter = 'all', scope = 'all', order = 'newest', month = '';
  let pageIndex = 0, loading = false, failure = '', request = 0, bodyRequest = 0, bodyTimer;
  let bodyMatches = null, bodyFailure = '', sourceQuery = '', sourceLimit = 30, tagLimit = 8;
  let selection = null, popupOpener, editor, busy = false, articleTimer, articleRequest = 0;
  const savedFlags = readJsonStore(flagKey, {});
  const flags = {star: new Set(savedFlags.star), review: new Set(savedFlags.review)};
  let draft;
  try {
    draft = JSON.parse(sessionStorage.getItem(draftKey));
  } catch { showToast('无法读取暂存的笔记草稿', 'warning'); }

  const keyOf = n => n.source_type === 'fada' ? `fada:${n.fada_id}` : `article:${n.id}`;
  const sourceOf = n => n.source_type === 'fada' ? `fada:${n.fada_id}` : `source:${n.article_id}`;
  function prepare(n) {
    const tags = new Set();
    for (const match of n.content.matchAll(/【([^【】\n]{1,16})】|(?:^|\s)#([\p{L}\p{N}_-]{1,24})(?=\s|$|[，。；,;])/gu)) {
      const tag = (match[1] || match[2]).trim();
      if (tag) tags.add(tag);
    }
    return { ...n, key: keyOf(n), source: sourceOf(n), tags: [...tags], date: n.created_at?.match(/^\d{4}-\d\d-\d\d/)?.[0] || '' };
  }
  const dateOf = n => n.date ? n.date.replace(/-/g, '.') : '日期未知';
  const isFada = n => n.source_type === 'fada';
  const dateLabel = n => isFada(n) ? '发布于' : '记录于';
  const quoteLabel = n => isFada(n) ? '答问摘要' : '原文摘录';
  const sourceLabel = n => isFada(n) ? '法答网' : '知识库文章';
  const current = () => results.find(n => n.key === currentKey);
  const marked = (n, kind) => flags[kind].has(n.key);
  const bySource = new Map(), byTag = new Map();
  let railDirty = true;
  function indexNotes() {
    railDirty = true;
    bySource.clear();
    byTag.clear();
    for (const n of notes) {
      if (!isFada(n)) {
        if (!bySource.has(n.source)) bySource.set(n.source, []);
        bySource.get(n.source).push(n);
      }
      for (const tag of n.tags) byTag.set(tag, (byTag.get(tag) || 0) + 1);
    }
  }

  page.innerHTML = `<section class="mn-workspace" aria-label="我的笔记">
    <div class="mn-main">
      <header class="mn-head">
        <div class="mn-brand">
          ${button('filters', 'filters', '切换笔记目录', '', 'aria-controls="mn-rail"')}
          <h1>我的笔记</h1>
        </div>
        <div class="mn-find">
          ${icon('search')}<input id="my-notes-search" data-apex-page-search autocomplete="off" aria-label="搜索笔记" placeholder="搜索笔记、摘录和来源">
          ${button('clear', '', '清空搜索', '<i class="apex-close-icon-sm" aria-hidden="true"></i>', 'hidden')}
          ${button('scope', '', '搜索范围', `<span>全部</span>${icon('down')}`, menu)}
        </div>
        <div class="mn-head-actions">
          ${button('refresh', 'refresh', '刷新笔记')}
          ${button('export', 'export', '导出笔记', `<span>导出</span>${icon('down')}`, menu)}
          ${button('new', 'new', '新建笔记', '<span>新建笔记</span>', 'class="mn-primary"')}
        </div>
      </header>
      <div class="mn-panes">
        <button type="button" class="mn-shade" data-action="dismiss" aria-label="收起笔记目录" tabindex="-1"></button>
        <nav class="mn-rail" id="mn-rail" aria-label="笔记目录">
          <div class="mn-collections"></div>
          <div class="mn-source-head"><h3>文章来源</h3>${button('find-source','search','查找文章来源')}</div>
          <input class="mn-find-source" placeholder="输入文章标题" aria-label="查找文章来源" hidden autocomplete="off">
          <div class="mn-sources"></div>
          <div class="mn-recall">${button('random','shuffle','随机回顾当前结果', '随机回顾')}</div>
        </nav>
        <section class="mn-list" aria-label="笔记列表">
          <div class="mn-list-head"></div>
          <div class="mn-rows"></div>
          <div class="mn-pager"></div>
        </section>
        <article class="mn-reader" aria-label="笔记详情"></article>
      </div>
      <div class="mn-popup" hidden></div>
      <div class="mn-announcement" role="status"></div>
    </div>
    <div class="mn-overlay" hidden></div>
  </section>`;
  const root = page.firstElementChild;
  const find = selector => root.querySelector(selector);
  const action = name => find(`[data-action="${name}"]`);
  const search = find('#my-notes-search'), sourceSearch = find('.mn-find-source');
  const rows = find('.mn-rows'), reader = find('.mn-reader'), popup = find('.mn-popup');
  const rail = find('.mn-rail');
  const overlay = find('.mn-overlay');
  const query = () => search.value.trim();
  const bodyMode = () => scope === 'full' && query() !== '';
  const focusSearch = () => {
    if (editor) { find('.mn-editor textarea').focus(); return; }
    root.classList.remove('mn-detail', 'mn-drawer', 'mn-focus');
    search.focus();
    search.select();
  };

  function matchesFilter(n, filter) {
    if (filter === 'all') return true;
    if (filter === 'star' || filter === 'review') return marked(n, filter);
    if (filter === 'quote') return !isFada(n) && !!n.selected_text;
    if (filter.startsWith('tag:')) return n.tags.includes(filter.slice(4));
    return n.source_type === filter || n.source === filter;
  }
  function matchesText(n) {
    if (!query()) return true;
    if (bodyMode()) return bodyMatches?.has(n.key) || n.article_title.toLowerCase().includes(query().toLowerCase());
    const fields = { content: n.content, title: [n.article_title, n.source_title].join(' '), quote: n.selected_text };
    return String(fields[scope] || (scope === 'all' ? Object.values(fields).join(' ') : '')).toLowerCase().includes(query().toLowerCase());
  }
  const highlight = text => highlightText(text, query());
  const filterLabel = () => filters[activeFilter]?.[0] || bySource.get(activeFilter)?.[0].article_title || activeFilter.slice(4);
  const monthLabel = key => `${key.slice(0,4)} 年 ${Number(key.slice(5,7))} 月`;
  const empty = (glyph, title, detail, actionHtml = '') => `<div class="mn-empty">${icon(glyph)}<strong>${title}</strong><p>${escapeHtml(detail)}</p>${actionHtml}</div>`;

  function renderSources(offset = rail.scrollTop) {
    const sources = [...bySource].filter(([, group]) => group[0].article_title.toLowerCase().includes(sourceQuery))
      .sort((a, b) => b[1].length - a[1].length);
    find('.mn-sources').innerHTML = sources.slice(0, sourceLimit).map(([key, group]) => {
      const title = escapeHtml(group[0].article_title);
      return `<button type="button" data-filter="${key}" aria-pressed="${activeFilter === key}" title="${title}">
        ${icon('book')}<span>${title}</span><small>${group.length}</small></button>`;
    }).join('') + (sources.length > sourceLimit ? button('more-sources', '', '显示更多来源', '显示更多') : '')
      + (!sources.length ? `<p>${sourceQuery ? '没有匹配的文章' : '暂无文章来源'}</p>` : '');
    rail.scrollTop = offset;
  }

  function renderRail() {
    // Replacing the clicked button resets the directory scroll position in WebKit.
    if (!railDirty) {
      for (const item of rail.querySelectorAll('[data-filter]')) {
        const pressed = String(item.dataset.filter === activeFilter);
        if (item.getAttribute('aria-pressed') !== pressed) item.setAttribute('aria-pressed', pressed);
      }
      return;
    }
    railDirty = false;
    const offset = rail.scrollTop;
    const group = names => names.map(key => `<button type="button" data-filter="${key}" aria-pressed="${key === activeFilter}">
      ${icon(filters[key][1])}<span>${filters[key][0]}</span><small>${notes.filter(n => matchesFilter(n, key)).length}</small></button>`).join('');
    const tags = [...byTag].sort((a,b) => b[1] - a[1]);
    find('.mn-collections').innerHTML = `<h3>笔记库</h3>${group(['all', 'star', 'review', 'quote'])}
      <h3>来源类型</h3>${group(['article', 'fada'])}
      ${tags.length ? `<h3 title="自动识别笔记中的【标记】和 #标签">标签</h3><div class="mn-tags">
        ${tags.slice(0, tagLimit).map(([tag, count]) => `<button type="button" data-filter="tag:${escapeAttr(tag)}"
          title="${escapeAttr(tag)} · ${count} 条" aria-pressed="${activeFilter === 'tag:' + tag}">${escapeHtml(tag)}</button>`).join('')}
        ${tags.length > tagLimit ? button('more-tags', 'more', '显示更多标签') : ''}</div>` : ''}`;
    renderSources(offset);
  }

  function renderList() {
    const label = escapeHtml(filterLabel() + (month ? ' · ' + month : ''));
    const count = selection ? `已选 ${selection.size} 条` : `${results.length} 条笔记`;
    find('.mn-announcement').textContent = count;
    find('.mn-list-head').innerHTML = selection ? `
      ${button('select-all', '', '全选当前结果', selection.size === results.length ? '取消全选' : '全选')}
      <small>已选 ${selection.size}</small><i></i>
      ${button('bulk-star', 'star', '批量切换星标', '', selection.size ? '' : 'disabled')}
      ${button('bulk-review', 'review', '批量切换待复习', '', selection.size ? '' : 'disabled')}
      ${button('batch', '', '完成选择', '完成')}` :
      `<h2 title="${label}">${label}</h2><small>${results.length}</small><i></i>
      ${button('month', 'calendar', '按月份筛选', '', menu + ` aria-pressed="${!!month}"`)}
      ${button('sort', 'sort', '排序方式', '', menu)}
      ${button('batch', 'batch', '批量选择笔记', '', results.length ? '' : 'disabled')}`;
    action('export').disabled = !(selection ? selection.size : results.length);
    action('random').disabled = !results.length;
    action('clear').hidden = !search.value;
    action('scope').querySelector('span').textContent = scopes[scope];
    const start = pageIndex * perPage;
    let last = '';
    rows.innerHTML = results.slice(start, start + perPage).map(n => {
      const group = n.date ? monthLabel(n.date) : '日期未知';
      const heading = group !== last && order !== 'title' ? `<h3>${group}</h3>` : '';
      last = group;
      const selected = selection ? selection.has(n.key) : n.key === currentKey;
      const hasHit = query() && n.selected_text?.toLowerCase().includes(query().toLowerCase()) && !n.content.toLowerCase().includes(query().toLowerCase());
      const content = hasHit ? n.selected_text : n.content;
      const offset = query() ? Math.max(0, content.toLowerCase().indexOf(query().toLowerCase()) - 12) : 0;
      return `${heading}<button type="button" class="mn-row" data-key="${escapeAttr(n.key)}" aria-pressed="${selected}">
        ${selection ? `<span class="mn-tick">${selected ? icon('check') : ''}</span>` : ''}
        <span class="mn-preview">
          <strong>${hasHit ? icon('quote') : ''}${highlight((offset ? '…' : '') + content.slice(offset, offset + 160))}</strong>
          ${!hasHit && content.length < 10 && n.selected_text ? `<span class="mn-snippet">${highlight(n.selected_text.slice(0,80))}</span>` : ''}
          <span class="mn-origin" title="${escapeAttr(n.article_title)}">${icon(isFada(n) ? 'fada' : 'article')}<span>${highlight(n.article_title)}</span></span>
        </span>
        <span class="mn-row-meta"><time title="${dateLabel(n)} ${dateOf(n)}">${n.date ? n.date.slice(5).replace('-', '/') : '—'}</time>
          <span>${marked(n,'star') ? icon('star') : ''}${marked(n,'review') ? icon('review') : ''}</span>
        </span></button>`;
    }).join('');
    const error = failure || bodyFailure;
    if (!results.length) {
      if (error) rows.innerHTML = empty('refresh', '读取失败', error, button('refresh','','重新加载','重试'));
      else if (loading || (bodyMode() && !bodyMatches)) rows.innerHTML = empty('clock', '正在查找笔记…', '');
      else if (!notes.length) rows.innerHTML = empty('book','还没有笔记','在文章中选中原文并添加笔记，或在这里新建。',button('new','new','新建笔记','新建笔记'));
      else rows.innerHTML = empty('search','没有匹配的笔记',activeFilter === 'star' ? '点亮笔记上的星标，即可在这里查看。'
        : activeFilter === 'review' ? '将笔记标为待复习，方便稍后回顾。' : '试试其他关键词或分类。',button('reset','','查看全部笔记','查看全部笔记'));
    }
    const pages = Math.ceil(results.length / perPage);
    find('.mn-pager').innerHTML = pages > 1 ? `${button('page-prev','prev','上一页','',pageIndex ? '' : 'disabled')}
      <span>${pageIndex + 1} / ${pages}</span>${button('page-next','next','下一页','',pageIndex + 1 < pages ? '' : 'disabled')}` : '';
  }


  function renderReader() {
    const n = current();
    const oldKey = reader.dataset.key;
    reader.dataset.key = currentKey;
    if (!n) {
      root.classList.remove('mn-detail', 'mn-focus');
      reader.innerHTML = empty('note', '笔记详情', '选择一条笔记，在这里查看完整内容和来源。');
      return;
    }
    const index = results.indexOf(n);
    const related = (bySource.get(n.source) || []).filter(item => item.key !== n.key);
    const fada = isFada(n);
    const focused = root.classList.contains('mn-focus');
    const star = marked(n, 'star'), review = marked(n, 'review');
    const position = oldKey === n.key ? find('.mn-scroll')?.scrollTop : 0;
    reader.innerHTML = `<div class="mn-toolbar">
      ${button('back','prev','返回笔记列表','列表')}
      <div class="mn-step">
        ${button('prev','prev','上一条笔记','',index ? '' : 'disabled')}
        <small>${index + 1} / ${results.length}</small>
        ${button('next','next','下一条笔记','',index + 1 < results.length ? '' : 'disabled')}
      </div>
      <i></i>
      ${button('star', 'star', star ? '取消星标' : '添加星标', '', `aria-pressed="${star}"`)}
      ${button('review', 'review', review ? '移出待复习' : '加入待复习', '', `aria-pressed="${review}"`)}
      ${button('copy', 'copy', '复制笔记与出处')}
      ${!fada ? button('case', 'case', '关联案件') : ''}
      <b></b>
      ${button('edit','edit',fada ? '在法答网编辑' : '编辑笔记',fada ? '去编辑' : '编辑')}
      ${button('more','more','更多操作','',menu)}
      ${button('focus',focused ? 'shrink' : 'expand',focused ? '退出专注阅读' : '专注阅读')}
    </div>
    <div class="mn-scroll" tabindex="0">
      <div class="mn-page">
        <header class="mn-cover">
          ${myNotesLandscape()}
          <div class="mn-source-kind">${icon(fada ? 'fada' : 'book')}${sourceLabel(n)}</div>
          <h2>${highlight(n.article_title)}</h2>
          ${n.source_title ? `<p>${highlight(n.source_title)}</p>` : ''}
          ${button('origin','',fada ? '打开答问' : '打开原文', `${fada ? '打开答问' : '打开原文'}${icon('open')}`)}
        </header>
        <div class="mn-paper">
          <div class="mn-meta"><h3>${icon('edit')}笔记</h3><i></i>
            <time>${dateLabel(n)} ${dateOf(n)}</time></div>
          <div class="mn-content">${highlight(n.content)}</div>
          ${n.selected_text ? `<section class="mn-quote">
            <div class="mn-meta"><h3>${icon('quote')}${quoteLabel(n)}</h3><i></i>
              ${button('copy-quote','copy', '复制' + quoteLabel(n))}</div>
            <blockquote>${highlight(n.selected_text)}</blockquote>
          </section>` : ''}
          ${related.length ? `<section class="mn-related">
            <div class="mn-meta"><h3>${icon('book')}同篇笔记</h3><i></i>
              ${button('same-source','','查看该文章的所有笔记', `全部 ${related.length + 1} 条${icon('next')}`)}</div>
            ${related.slice(0, 4).map(item => `<button type="button" data-action="related" data-target="${item.key}"
              title="${escapeAttr(item.content)}"><span>${escapeHtml(item.content)}</span><time>${dateOf(item)}</time>${icon('next')}</button>`).join('')}
          </section>` : ''}
        </div>
      </div>
    </div>`;
    find('.mn-scroll').scrollTop = position || 0;
  }

  function refreshView(reset = false) {
    closePopup();
    const previous = results.indexOf(current());
    if (activeFilter.startsWith('source:') && !bySource.has(activeFilter) ||
        activeFilter.startsWith('tag:') && !byTag.has(activeFilter.slice(4))) activeFilter = 'all';
    results = bodyMode() && !bodyMatches ? [] : notes.filter(n =>
      (!month || n.date.startsWith(month)) && matchesFilter(n, activeFilter) && matchesText(n));
    if (order === 'title') results.sort((a,b) => a.article_title.localeCompare(b.article_title, 'zh-CN'));
    else results.sort((a,b) => {
      if (!a.date || !b.date) return Number(!!b.date) - Number(!!a.date);
      const delta = a.created_at.localeCompare(b.created_at) || Number(a.id) - Number(b.id);
      return order === 'oldest' ? delta : -delta;
    });
    if (reset || !current()) currentKey = results[reset ? 0 : Math.max(0, Math.min(previous, results.length - 1))]?.key || '';
    if (selection) {
      const valid = new Set(results.map(n => n.key));
      selection = new Set([...selection].filter(key => valid.has(key)));
    }
    pageIndex = Math.max(0, Math.floor(results.indexOf(current()) / perPage));
    renderRail();
    renderList();
    renderReader();
    if (reset) rows.scrollTop = 0;
  }

  function selectNote(n, keyboard = false) {
    if (!n) return;
    const before = pageIndex;
    currentKey = n.key;
    pageIndex = Math.floor(results.indexOf(n) / perPage);
    if (before !== pageIndex) renderList();
    if (!selection) rows.querySelectorAll('.mn-row').forEach(el => el.setAttribute('aria-pressed', el.dataset.key === n.key));
    const target = rows.querySelector(`[data-key="${CSS.escape(n.key)}"]`);
    target?.scrollIntoView({block: 'nearest'});
    root.classList.add('mn-detail');
    renderReader();
    if (keyboard && rows.clientWidth) target?.focus({preventScroll: true});
    else if (!rows.clientWidth) find('.mn-scroll').focus({preventScroll:true});
  }

  function setFilter(filter, clearQuery = false) {
    activeFilter = filter;
    selection = null;
    if (clearQuery) {
      clearBodySearch();
      month = search.value = '';
      scope = 'all';
    }
    root.classList.remove('mn-detail', 'mn-drawer', 'mn-focus');
    refreshView(true);
  }

  function clearBodySearch(clearMatches = true) {
    clearTimeout(bodyTimer);
    ++bodyRequest;
    bodyFailure = '';
    if (clearMatches) bodyMatches = null;
  }

  // Keep the selection and scroll position while refreshing the same
  // full-text query after a round trip to the reader.
  function searchNotes(reset = true) {
    clearBodySearch(reset);
    if (reset) {
      selection = null;
      root.classList.remove('mn-detail', 'mn-drawer', 'mn-focus');
    }
    const id = bodyRequest;
    refreshView(reset);
    if (!bodyMode()) return;
    const text = query();
    bodyTimer = setTimeout(async () => {
      try {
        const data = await apiFetch('/api/notes/search?q=' + encodeURIComponent(text));
        if (id === bodyRequest) bodyMatches = new Set(data.notes.map(keyOf));
      } catch (error) {
        if (id !== bodyRequest) return;
        bodyMatches = null;
        bodyFailure = error.message;
      }
      if (id === bodyRequest && page.isConnected) refreshView(reset);
    }, 260);
  }

  async function activate(options = {}) {
    const id = ++request;
    closePopup();
    root.classList.remove('mn-drawer');
    if (options.query != null) {
      clearBodySearch();
      search.value = options.query;
      scope = query() ? 'full' : 'all';
      month = '';
      setFilter('all');
    }
    loading = true;
    failure = '';
    action('refresh').disabled = true;
    if (!notes.length) refreshView();
    try {
      const data = await apiFetch('/api/notes/all');
      if (!page.isConnected || id !== request) return;
      notes = data.notes.map(prepare);
      indexNotes();
      setTextIfExists('nav-notes', notes.length);
    } catch (error) {
      if (id !== request) return;
      failure = error.message;
      if (notes.length) showToast('刷新失败，仍显示上次读取的笔记。' + failure, 'error');
    } finally {
      if (id === request && page.isConnected) {
        loading = false;
        action('refresh').disabled = false;
        if (bodyMode()) searchNotes(false);
        else refreshView();
        if (draft && !editor && !busy) openEditor(draft);
      }
    }
  }

  function mark(kind, keys) {
    if (!keys.length) return;
    railDirty = true;
    const set = flags[kind];
    const remove = keys.every(key => set.has(key));
    for (const key of keys) remove ? set.delete(key) : set.add(key);
    try { localStorage.setItem(flagKey, JSON.stringify({star:[...flags.star], review:[...flags.review]})); }
    catch { showToast('标记仅在当前标签页有效，本机存储不可用。', 'warning'); }
    if (selection) selection = null;
    refreshView();
    const label = kind === 'star' ? (remove ? '取消星标' : '添加星标') : (remove ? '移出待复习' : '加入待复习');
    find('.mn-announcement').textContent = `已${label}，共 ${keys.length} 条`;
  }
  function openOrigin(n) {
    if (isFada(n)) openFadaNoteInTab(n.fada_id);
    else openArticleAndHighlightNote(n.article_id, n.id);
  }
  function noteText(n, markdown = false) {
    const block = text => text.split(/\r?\n/).map(line => '> ' + line).join('\n');
    const title = [n.article_title, n.source_title].filter(Boolean).join(' · ');
    return [markdown ? '## ' + title : title, dateLabel(n) + ' ' + dateOf(n), n.content,
      n.selected_text && quoteLabel(n) + '\n' + (markdown ? block(n.selected_text) : n.selected_text)].filter(Boolean).join('\n\n');
  }
  async function exportNotes(format) {
    const items = selection ? results.filter(n => selection.has(n.key)) : results;
    if (!items.length) return;
    const text = items.map(n => noteText(n, format === 'md')).join('\n\n---\n\n');
    const url = ApexDownloads.objectURL(new Blob(['\uFEFF',text], {type:'text/plain;charset=utf-8'}));
    const name = `我的笔记-${formatDate(new Date())}.${format}`;
    try {
      const response = await ApexDownloads.fetch(url, {}, {name, category:'knowledge', source:'我的笔记'});
      if (!response.ok) throw new Error(`无法读取导出文件（HTTP ${response.status}）`);
      const file = await response.blob();
      ApexDownloads.downloadURL(ApexDownloads.objectURL(file), name);
    } catch (error) { showToast('导出失败，' + error.message, 'error'); }
    finally { URL.revokeObjectURL(url); }
  }
  function closePopup(restore = false) {
    if (!popupOpener) return;
    popupOpener.setAttribute('aria-expanded','false');
    if (restore) popupOpener.focus({preventScroll:true});
    popupOpener = null;
    popup.hidden = true;
    popup.replaceChildren();
  }
  function showPopup(opener, html) {
    const same = popupOpener === opener;
    closePopup();
    if (same) return;
    popupOpener = opener;
    opener.setAttribute('aria-expanded','true');
    popup.innerHTML = html;
    popup.hidden = false;
    const area = root.getBoundingClientRect(), rect = opener.getBoundingClientRect();
    popup.style.left = Math.max(8, Math.min(rect.right - area.left - popup.offsetWidth, area.width - popup.offsetWidth - 8)) + 'px';
    popup.style.top = Math.max(8, Math.min(rect.bottom - area.top + 6, area.height - popup.offsetHeight - 8)) + 'px';
    popup.querySelector('button')?.focus({preventScroll:true});
  }
  const choices = (options, selected, actionName) => Object.entries(options).map(([key, label]) =>
    button(actionName, '', label, label + (key === selected ? icon('check') : ''), `data-value="${key}" aria-pressed="${key === selected}"`)).join('');

  function changedArticle(articleId) {
    refreshNavCounts();
    for (const tab of tabState.tabs) {
      if (tab.type !== TAB_TYPES.ARTICLE || Number(tab.data?.articleId) !== articleId) continue;
      const list = $(`tab-notes-list-${tab.id}`);
      if (list && !list.querySelector('.note-item.editing')) loadNotesForTab(tab.id, articleId);
    }
  }
  async function checkOriginal(n) {
    const entries = await apiFetch('/api/notes/' + n.article_id);
    const saved = findNoteById(entries, n.id);
    if (!saved || saved.content !== n.content) throw new Error('这条笔记已在其他页面修改或删除。请先复制要保留的内容，再刷新笔记。');
    const tab = tabState.tabs.find(t => t.type === TAB_TYPES.ARTICLE && Number(t.data?.articleId) === n.article_id);
    if (tab && $(`tab-notes-list-${tab.id}`)?.querySelector('.note-item.editing')) throw new Error('原文页有正在编辑的笔记，请先在原文页完成编辑。');
  }
  async function removeNote(n) {
    if (busy || !await confirmArticleTrashAction('删除这条笔记？','这将永久删除笔记及其案件关联，保留来源文章。','删除',true)) return;
    if (!page.isConnected || busy) return;
    busy = true;
    try {
      await checkOriginal(n);
      await apiFetch('/api/notes/' + n.id, { method: 'DELETE' });
      ++request;
      loading = action('refresh').disabled = false;
      notes = notes.filter(item => item.key !== n.key);
      indexNotes();
      refreshView();
      changedArticle(n.article_id);
      showToast('笔记已删除');
    } catch (error) { showToast(error.message, 'error'); }
    finally { busy = false; }
  }


  // Keep one pending edit in this window. Saving never changes an excerpt,
  // PDF page or the recorded selection anchor.
  function rememberDraft() {
    const text = find('.mn-editor textarea').value;
    const changed = text !== (editor.note?.content || '');
    draft = changed ? { note: editor.note, article: editor.article, text } : null;
    let message = changed ? '草稿已保留在此窗口' : `${SHORTCUT_WINDOWS ? 'Ctrl' : '⌘'} + Enter 保存`;
    try {
      if (draft) sessionStorage.setItem(draftKey, JSON.stringify(draft));
      else sessionStorage.removeItem(draftKey);
    } catch { message = '无法暂存草稿，请及时保存'; }
    find('.mn-editor small').textContent = message;
    action('save').disabled = !editor.article || !text.trim() || busy;
  }
  function renderArticleChoice() {
    const target = find('.mn-choice');
    if (editor.article) {
      target.innerHTML = `${icon('book')}<span>${escapeHtml(editor.article.title)}</span>${editor.note ? '' : button('change-article','','更换文章','更换')}`;
    } else {
      target.innerHTML = `<label>${icon('search')}<input aria-label="搜索知识库文章" placeholder="搜索要关联的文章标题" autocomplete="off"></label>
        <div class="mn-options"></div>`;
      target.querySelector('input').focus();
      lookupArticle('');
    }
  }
  async function lookupArticle(value) {
    const id = ++articleRequest;
    const options = find('.mn-options');
    options.textContent = '正在查找文章…';
    try {
      const params = new URLSearchParams({q:value, search_scope:'title', fuzzy:'false', page:'1', page_size:'12'});
      const data = await apiFetch('/api/articles?' + params);
      if (!options.isConnected || id !== articleRequest) return;
      options.innerHTML = data.articles.map(a => button('choose-article','article', a.title,
        `<span>${escapeHtml(a.title)}</span>`, `data-id="${a.id}"`)).join('') || '未找到文章，请更换关键词或先在知识库添加文章。';
    } catch (error) {
      if (id === articleRequest) options.textContent = '读取文章失败，请重新搜索。' + error.message;
    }
  }
  function openEditor({note = null, article = null, text = ''}) {
    if (busy || editor) return;
    editor = { note, article, opener: document.activeElement };
    find('.mn-main').inert = true;
    overlay.hidden = false;
    overlay.innerHTML = `<section class="mn-editor" role="dialog" aria-modal="true" aria-labelledby="mn-edit-title">
      <header><h2 id="mn-edit-title">${note ? '编辑笔记' : '新建笔记'}</h2><i></i>${button('cancel', '', '关闭编辑', '<i class="apex-close-icon" aria-hidden="true"></i>')}</header>
      <div class="mn-choice"></div>
      ${note?.selected_text ? `<blockquote>${escapeHtml(note.selected_text)}</blockquote>` : ''}
      <textarea aria-label="笔记正文" placeholder="写下你的想法，可用 #标签 或【标记】整理…"></textarea>
      <p role="alert"></p>
      <footer><small></small><i></i>${button('discard','','取消编辑','取消')}
        ${button('save','','保存笔记','保存','class="mn-primary"')}</footer>
    </section>`;
    const area = find('.mn-editor textarea');
    area.value = text;
    renderArticleChoice();
    if (article) area.focus();
    rememberDraft();
  }
  function dismissEditor() {
    const opener = editor.opener;
    clearTimeout(articleTimer);
    editor = draft = null;
    try { sessionStorage.removeItem(draftKey); }
    catch { showToast('未能清除窗口暂存的草稿', 'warning'); }
    overlay.hidden = true;
    overlay.replaceChildren();
    find('.mn-main').inert = false;
    opener?.focus({preventScroll:true});
  }
  async function save() {
    if (!editor || busy || action('save').disabled) return;
    const {note, article} = editor;
    const area = find('.mn-editor textarea');
    const content = area.value.trim();
    busy = area.readOnly = true;
    overlay.querySelectorAll('button').forEach(b => b.disabled = true);
    find('.mn-editor p').textContent = '';
    let result;
    try {
      if (note) {
        await checkOriginal(note);
        result = await apiFetch('/api/notes/' + note.id, {
          method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify({content}),
        });
      } else {
        const body = new FormData();
        body.append('article_id', article.id);
        body.append('content', content);
        result = await apiFetch('/api/notes', {method:'POST', body});
      }
    } catch (error) {
      find('.mn-editor p').textContent = error.message;
      return;
    } finally {
      busy = area.readOnly = false;
      overlay.querySelectorAll('button').forEach(b => b.disabled = false);
    }
    dismissEditor();
    changedArticle(article.id);
    if (!page.isConnected) return;
    ++request; // An earlier activation must not put an old version back.
    loading = action('refresh').disabled = false;
    const updated = prepare({...result, article_title:article.title, article_id:article.id, source_type:'article'});
    if (note) notes = notes.map(n => n.key === note.key ? updated : n);
    else notes.unshift(updated);
    indexNotes();
    if (!matchesFilter(updated, activeFilter) || !matchesText(updated) || bodyMode() || !updated.date.startsWith(month)) {
      clearBodySearch();
      month = search.value = '';
      scope = activeFilter = 'all';
    }
    currentKey = updated.key;
    selection = null;
    refreshView();
    selectNote(current());
    showToast('笔记已保存');
  }

  async function handleAction(b) {
    const n = current(), name = b.dataset.action;
    if (!b.hasAttribute('aria-haspopup')) closePopup();
    switch (name) {
      case 'filters':
        if (root.clientWidth < 1050) root.classList.toggle('mn-drawer');
        else root.classList.toggle('mn-compact');
        break;
      case 'dismiss': root.classList.remove('mn-drawer'); action('filters').focus(); break;
      case 'refresh': await activate(); break;
      case 'find-source':
        sourceSearch.hidden = !sourceSearch.hidden;
        if (!sourceSearch.hidden) sourceSearch.focus();
        else { sourceQuery = sourceSearch.value = ''; renderSources(); }
        break;
      case 'more-sources': sourceLimit += 30; renderSources(); break;
      case 'more-tags': tagLimit += 16; railDirty = true; renderRail(); break;
      case 'scope': showPopup(b, choices(scopes,scope,'set-scope')); break;
      case 'set-scope': scope = b.dataset.value; searchNotes(); focusSearch(); break;
      case 'clear': search.value = ''; searchNotes(); focusSearch(); break;
      case 'reset': setFilter('all', true); break;
      case 'month': {
        const months = [...new Set(notes.map(item => item.date.slice(0,7)).filter(Boolean))].sort().reverse();
        const options = Object.fromEntries(months.map(key => [key, monthLabel(key)]));
        showPopup(b,choices({'':'全部月份', ...options},month,'set-month'));
        break;
      }
      case 'set-month':
        month = b.dataset.value;
        refreshView(true);
        action('month').focus();
        break;
      case 'sort': showPopup(b, choices(orders,order,'set-order') + '<small>法答网按答问发布日期排列</small>'); break;
      case 'set-order': order = b.dataset.value; refreshView(true); action('sort').focus(); break;
      case 'batch': selection = selection ? null : new Set(); renderList(); action('batch').focus(); break;
      case 'select-all':
        selection = new Set(selection.size === results.length ? [] : results.map(item => item.key));
        renderList();
        break;
      case 'bulk-star': case 'bulk-review': mark(name.slice(5), [...selection]); break;
      case 'star': case 'review': mark(name, [n.key]); action(name)?.focus({preventScroll:true}); break;
      case 'export':
        showPopup(b, `<small>导出${selection ? '已选' : '当前结果'} · ${selection ? selection.size : results.length} 条</small>` +
          choices({md:'Markdown 文档', txt:'纯文本文件'}, '', 'download'));
        break;
      case 'download': await exportNotes(b.dataset.value); break;
      case 'prev': case 'next':
        selectNote(results[results.indexOf(n) + (name === 'prev' ? -1 : 1)]);
        action(name)?.focus({preventScroll:true});
        break;
      case 'page-prev': case 'page-next': {
        pageIndex += name === 'page-prev' ? -1 : 1;
        currentKey = results[pageIndex * perPage].key;
        renderList();
        rows.scrollTop = 0;
        renderReader();
        break;
      }
      case 'back':
        root.classList.remove('mn-detail');
        rows.querySelector('.mn-row[aria-pressed=true]')?.focus({preventScroll:true});
        break;
      case 'focus': root.classList.toggle('mn-focus'); renderReader(); action('focus').focus(); break;
      case 'random': {
        const step = 1 + Math.floor(Math.random() * (results.length - 1));
        root.classList.remove('mn-drawer');
        selectNote(results[(results.indexOf(n) + step) % results.length]);
        break;
      }
      case 'origin': openOrigin(n); break;
      case 'case': openNoteCaseLinkModal(n.id); break;
      case 'copy': case 'copy-quote': case 'copy-text':
        try { await copyTextToClipboard(name === 'copy' ? noteText(n) : name === 'copy-quote' ? n.selected_text : n.content); }
        catch { showToast('未能写入剪贴板，请选择文字手动复制。', 'error'); }
        break;
      case 'same-source': case 'related': {
        const key = b.dataset.target || n.key;
        if (!results.some(item => item.key === key) || name === 'same-source') setFilter(n.source, true);
        selectNote(results.find(item => item.key === key));
        if (name === 'same-source') root.classList.remove('mn-detail', 'mn-focus');
        break;
      }
      case 'more':
        showPopup(b, button('copy-text','copy','仅复制笔记正文','仅复制笔记正文') +
          button('large','book','切换大字阅读',root.classList.contains('mn-large') ? '标准字号' : '大字阅读') +
          (!isFada(n) ? button('delete','trash','删除笔记','删除笔记') : ''));
        break;
      case 'large': root.classList.toggle('mn-large'); break;
      case 'delete': await removeNote(n); break;
      case 'edit':
        if (isFada(n)) openOrigin(n);
        else openEditor({note:n, article:{id:n.article_id,title:n.article_title},text:n.content});
        break;
      case 'new': {
        const source = bySource.get(activeFilter)?.[0];
        openEditor(draft || {article:source ? {id:source.article_id,title:source.article_title} : null});
        break;
      }
      case 'choose-article':
        editor.article = { id:Number(b.dataset.id), title:b.title };
        renderArticleChoice();
        rememberDraft();
        find('.mn-editor textarea').focus();
        break;
      case 'change-article':
        ++articleRequest;
        editor.article = null;
        renderArticleChoice();
        rememberDraft();
        break;
      case 'cancel': case 'discard':
        if (!draft || await confirmArticleTrashAction('放弃编辑？','尚未保存的内容将被清除。','放弃',true)) dismissEditor();
        break;
      case 'save': await save(); break;
    }
  }
  root.addEventListener('click', event => {
    const b = event.target.closest('button');
    if (!b || b.disabled) return;
    if (b.hasAttribute('data-filter')) {
      setFilter(b.dataset.filter);
      if (event.detail === 0) find('.mn-rail [aria-pressed=true]')?.focus({preventScroll:true});
    } else if (b.classList.contains('mn-row')) {
      const key = b.dataset.key;
      if (selection) {
        selection.has(key) ? selection.delete(key) : selection.add(key);
        renderList();
        if (!event.detail) rows.querySelector(`[data-key="${CSS.escape(key)}"]`)?.focus();
      } else selectNote(results.find(item => item.key === key), !event.detail);
    } else handleAction(b);
  });
  root.addEventListener('input', e => {
    if (e.target === search) searchNotes();
    if (e.target === sourceSearch) {
      sourceQuery = sourceSearch.value.trim().toLowerCase();
      sourceLimit = 30;
      renderSources();
    }
    if (e.target.matches('.mn-choice input')) {
      clearTimeout(articleTimer);
      ++articleRequest;
      find('.mn-options').textContent = '正在查找文章…';
      articleTimer = setTimeout(() => lookupArticle(e.target.value.trim()), 200);
    }
    if (e.target.matches('.mn-editor textarea')) rememberDraft();
  });
  root.addEventListener('keydown', e => {
    if (e.isComposing || e.keyCode === 229) return;
    if (editor) {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') action('save').click();
      else if (e.key === 'Escape') action('cancel').click();
      else if (e.key === 'Tab') {
        const controls = overlay.querySelectorAll('button:enabled, textarea, input');
        if (e.shiftKey && e.target === controls[0]) controls[controls.length - 1].focus();
        else if (!e.shiftKey && e.target === controls[controls.length - 1]) controls[0].focus();
        else return;
      } else return;
    } else if (e.key === 'Escape') {
      if (popupOpener) closePopup(true);
      else if (root.classList.contains('mn-drawer')) action('dismiss').click();
      else if (root.classList.contains('mn-focus')) action('focus').click();
      else if (e.target === search && search.value) action('clear').click();
      else if (selection) action('batch').click();
      else if (action('back')?.offsetWidth) action('back').click();
      else return;
    } else if (popupOpener && ['ArrowUp','ArrowDown'].includes(e.key)) {
      const list = [...popup.querySelectorAll('button')];
      list[(list.indexOf(e.target) + (e.key === 'ArrowUp' ? -1 : 1) + list.length) % list.length].focus();
    } else if (e.target === search && e.key === 'Enter') selectNote(current(),true);
    else if (e.target.closest('.mn-row') && ['ArrowUp','ArrowDown'].includes(e.key)) {
      const next = results.findIndex(n => n.key === e.target.dataset.key) + (e.key === 'ArrowUp' ? -1 : 1);
      selectNote(results[next], true);
    } else return;
    e.stopPropagation();
    e.preventDefault();
  });
  function outside(e) {
    if (popupOpener && !popup.contains(e.target) && !popupOpener.contains(e.target)) closePopup();
  }
  document.addEventListener('pointerdown', outside);
  root.addEventListener('focusin', outside);
  page.notesWorkspace = {
    activate, focusSearch,
    get busy() { return busy; },
    destroy() {
      ++request;
      ++bodyRequest;
      document.removeEventListener('pointerdown', outside);
      clearTimeout(articleTimer);
      clearTimeout(bodyTimer);
    },
  };
}


/* The cover is decorative, with no external image or network dependency. */
function myNotesLandscape() {
  return `<svg class="mn-landscape" aria-hidden="true" viewBox="0 0 540 200" preserveAspectRatio="xMaxYMax slice">
    <defs>
      <linearGradient id="mn-sky" x2="0" y2="1"><stop stop-color="var(--mn-air)"/><stop offset=".68" stop-color="var(--mn-haze)"/><stop offset="1" stop-color="var(--mn-water)"/></linearGradient>
      <linearGradient id="mn-ridge" x2=".15" y2="1"><stop stop-color="var(--mn-stone)"/><stop offset="1" stop-color="var(--mn-fog)"/></linearGradient>
      <radialGradient id="mn-light"><stop stop-color="var(--mn-sun)" stop-opacity=".75"/><stop offset="1" stop-color="var(--mn-sun)" stop-opacity="0"/></radialGradient>
      <path id="mn-fir" d="M0 0l-1.2 6 .8-.4-2 4.5 1.2-.5-2.7 5.8 2.4-1-3.6 6.5 2.8-1.2-4 6.2 5.6-1v4h1.4v-4l5.6 1-4-6.2 2.8 1.2-3.6-6.5 2.4 1-2.7-5.8 1.2.5-2-4.5.8.4z"/>
      <g id="mn-grove">
        <use href="#mn-fir" transform="translate(0 7) scale(.85)"/><use href="#mn-fir" transform="translate(5 3)"/>
        <use href="#mn-fir" transform="translate(12 9) scale(.72)"/><use href="#mn-fir" transform="translate(17 -2) scale(1.13)"/>
        <use href="#mn-fir" transform="translate(24 4) scale(.88)"/><use href="#mn-fir" transform="translate(29 9) scale(.7)"/>
      </g>
    </defs>
    <path fill="url(#mn-sky)" d="M0 0h540v200H0z"/>
    <ellipse cx="383" cy="72" rx="130" ry="95" fill="url(#mn-light)"/>
    <circle cx="383" cy="72" r="19" fill="var(--mn-sun)"/>
    <path fill="url(#mn-ridge)" opacity=".31" d="M0 134l81-27 34 9 54-17 23 2 42-17 14 2 34-17 28 12 13-4 36 17 35 4 31-20 30 2 51-26 34 6v85H0z"/>
    <path fill="url(#mn-ridge)" opacity=".57" d="M540 54l-16 8-10-1-28 14-10 2-5-1-24 10-8-1-25 12-10-1-11 6-13 1-20 7-24 4-34 12-28 2-46 13h312z"/>
    <path fill="url(#mn-ridge)" opacity=".78" d="M0 48l95 28 42-4 27 9 26 1 25 11 30 4 7 4 21 3 34 10 23 1 15 5 40 5 19 14H0z"/>
    <path fill="url(#mn-ridge)" opacity=".94" d="M540 84l-14-2-23 11-8-1-12 6-34 7-23 10-25 3-14 6-38 9-14 6h205z"/>
    <path fill="var(--mn-water)" opacity=".6" d="M60 139h480v61H60z"/>
    <g stroke="var(--mn-sun)" stroke-linecap="round" opacity=".85">
      <path d="M363 142h38m-29 3h22m-27 4h13m2 1h21m-45 3h33m-17 3h23m-39 2h9m17 2h20m-36 4h23m-15 3h31m-46 4h17m-3 6h24"/>
      <path opacity=".5" d="M296 148h44m-12 14h24m-100 20h78m99-30h39m-72 19h13m-23 14h50m-95-31h6"/>
    </g>
    <g fill="var(--mn-pine)">
      <path opacity=".48" d="M540 111l-47 3-18 11-30 8-29 4-14 4 61 2-29 3 106 1z"/>
      <path d="M540 119l-30 5-18 17-19 5-8 7-27 7-11 8-39 11-53 11-44 10h249z"/>
      <use href="#mn-grove" transform="translate(425 154) scale(.46)"/><use href="#mn-grove" transform="translate(441 139) scale(.78)"/>
      <use href="#mn-grove" transform="translate(463 128) scale(1.05)"/><use href="#mn-grove" transform="translate(488 108) scale(1.28)"/>
      <use href="#mn-grove" transform="translate(502 83) scale(1.75)"/>
    </g>
    <path d="M297 49q6-1 9 3 2-5 8-6m12-10q4-1 6 2 2-4 5-4m-5 26q3-1 5 1 1-3 4-3" stroke="var(--mn-pine)" stroke-linecap="round" fill="none" opacity=".8"/>
  </svg>`;
}
