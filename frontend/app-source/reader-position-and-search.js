
/* ─────────────────────────────────────────────
   文章阅读位置持久化：强制刷新 / 关闭标签 / 服务器重启后恢复
   ───────────────────────────────────────────── */
const ARTICLE_READ_POSITION_KEY = 'legal_kb_article_read_positions';
const articleReadPositionSaveTimers = new Map();
let articleReadPositionCache = null;

function loadArticleReadPositionMap() {
  if (articleReadPositionCache) return articleReadPositionCache;
  try {
    const raw = JSON.parse(localStorage.getItem(ARTICLE_READ_POSITION_KEY) || '{}');
    articleReadPositionCache = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {};
  } catch (_) {
    articleReadPositionCache = {};
  }
  return articleReadPositionCache;
}

function saveArticleReadPositionMap(map) {
  articleReadPositionCache = map;
  try {
    localStorage.setItem(ARTICLE_READ_POSITION_KEY, JSON.stringify(map));
  } catch (_) { /* ignore */ }
}

function setSavedArticleReadPosition(articleId, top) {
  const id = Number(articleId);
  if (!id) return;
  const value = Math.max(0, Math.round(Number(top) || 0));
  const map = loadArticleReadPositionMap();
  const record = map[String(id)];
  if (record && typeof record === 'object' && Number(record.top) === value) return;
  map[String(id)] = { top: value, savedAt: Date.now() };
  saveArticleReadPositionMap(map);
}

function getSavedArticleReadPosition(articleId) {
  const id = Number(articleId);
  if (!id) return 0;
  const record = loadArticleReadPositionMap()[String(id)];
  if (!record || typeof record !== 'object') return 0;
  const top = Number(record.top);
  return Number.isFinite(top) && top > 0 ? top : 0;
}

function removeSavedArticleReadPosition(articleId) {
  const id = Number(articleId);
  if (!id) return;
  const map = loadArticleReadPositionMap();
  if (!(String(id) in map)) return;
  delete map[String(id)];
  saveArticleReadPositionMap(map);
}

function scheduleArticleReadPositionSave(articleId, scroller) {
  const id = Number(articleId);
  if (!id || !scroller) return;
  const key = String(id);
  if (articleReadPositionSaveTimers.has(key)) {
    clearTimeout(articleReadPositionSaveTimers.get(key));
  }
  articleReadPositionSaveTimers.set(key, setTimeout(() => {
    articleReadPositionSaveTimers.delete(key);
    if (scroller.isConnected && scroller.closest('.tab-page.active')) setSavedArticleReadPosition(id, scroller.scrollTop || 0);
  }, 350));
}

function flushArticleReadPositionForTab(tabId) {
  const page = document.getElementById(tabId);
  const articleId = Number(page?.dataset?.articleId || 0);
  if (!articleId || !page.classList.contains('active')) return;
  const key = String(articleId);
  clearTimeout(articleReadPositionSaveTimers.get(key));
  articleReadPositionSaveTimers.delete(key);
  const scroller = page?.querySelector('.tab-article-body');
  if (scroller) setSavedArticleReadPosition(articleId, scroller.scrollTop || 0);
}

function flushAllArticleReadPositions() {
  // Other readers already flushed before being hidden. Reading their scrollTop
  // after display:none can replace a saved position with zero.
  flushArticleReadPositionForTab(tabState.activeTabId);
}

// Keep only dimensions on the live reader. The browser owns the measured
// paragraph sizes. Never add markers to the HTML used by selection and undo.
function forgetReaderLayout(body) {
  if (!body?.readerLayout) return;
  body.readerLayout.resize.disconnect();
  body.readerLayout.changes.disconnect();
  body.readerLayout = null;
  body.classList.remove('reader-measured');
}

function checkReaderLayout(body) {
  const last = body?.readerLayout;
  if (!last) return;
  const {width, height} = body.getBoundingClientRect();
  if (width && (width !== last.width || height !== last.height)) forgetReaderLayout(body);
}

function rememberReaderLayout(tabId) {
  const body = $(`tab-detail-body-${tabId}`);
  if (!body?.classList.contains('reader-long-text') || body.readerLayout) return;
  // The sidebar animates the paper width. Measuring now forces layout and
  // leaves an intermediate size that would be discarded on the next visit.
  if ($('sidebar')?.hasAttribute('data-sidebar-motion')) return;
  const {width, height} = body.getBoundingClientRect();
  if (!width || !height) return;
  const resize = new ResizeObserver(() => checkReaderLayout(body));
  const changes = new MutationObserver(() => forgetReaderLayout(body));
  body.readerLayout = {width, height, resize, changes};
  resize.observe(body);
  changes.observe(body, {subtree:true, childList:true, characterData:true});
  body.classList.add('reader-measured');
}

function restoreArticleReadPositionInTab(tabId, articleId) {
  // 引用定位、笔记定位、关键词高亮等明确跳转优先于上次阅读位置恢复
  const target = getSavedArticleReadPosition(articleId);
  if (!target) return;
  const scroller = document.getElementById(tabId)?.querySelector('.tab-article-body');
  let attempts = 0;
  let lastApplied = null;
  const tryApply = () => {
    if (!scroller?.isConnected) return;
    if ($(`tab-detail-search-input-${tabId}`)?.value.trim()) return;
    // 用户已手动滚动：放弃校正，避免把用户拽回原位
    if (lastApplied !== null && Math.abs(scroller.scrollTop - lastApplied) > 2) return;
    const max = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
    if (max > 0) {
      scroller.scrollTop = Math.min(target, max);
      lastApplied = scroller.scrollTop;
      // 文档已足够高、目标位置可用，恢复完成
      if (max >= target) return;
    }
    // PDF 等逐页图片异步加载会让文档高度持续增长：反复校正，
    // 直到高度达到目标位置或用户开始手动滚动。
    attempts += 1;
    if (attempts < 120) setTimeout(tryApply, 350);
  };
  requestAnimationFrame(tryApply);
}

function updateArticleBackToTopVisibility(tabId, scroller) {
  const button = $(`article-back-to-top-${tabId}`);
  if (!button || !scroller) return;
  button.classList.toggle('is-visible', scroller.scrollTop > 320);
  const progress = button.parentElement.querySelector('.reader-progress');
  const max = scroller.scrollHeight - scroller.clientHeight;
  const label = max > 0 ? Math.min(100, Math.max(0, Math.round(100 * scroller.scrollTop / max))) + '%' : '';
  if (progress.textContent !== label) progress.textContent = label;
  const toolbar = button.closest('.tab-article-toolbar');
  if (toolbar && toolbar.style.getPropertyValue('--reading-progress') !== label) {
    toolbar.style.setProperty('--reading-progress', label);
  }
}

function handleArticleScroll(tabId, scroller) {
  scheduleTabNoteSync(tabId);
  if (!scroller) return;
  const page = scroller.closest('.tab-page');
  const articleId = Number(page?.dataset?.articleId || 0)
    || Number(tabState.tabs.find(tab => tab.id === tabId)?.data?.articleId || 0);
  if (articleId) scheduleArticleReadPositionSave(articleId, scroller);
}

/* ── 正文滚动 ↔ 右侧笔记栏同步 + 可见笔记连线 ────────────────────
   正文滚动时，笔记栏自动滚动到当前位置对应的笔记；屏幕上同时可见的
   正文笔记序号角标与笔记卡片之间，用极细的淡红色平直折线相连。 */
// 同步状态随阅读区一起释放，休眠、关闭和重新渲染不会留下旧卡片的引用。
function tabReaderSync(tabId) {
  return $(tabId)?.querySelector('.tab-article-content')?.readerSync;
}

function setupTabArticleNoteSync(tabId) {
  const page = document.getElementById(tabId);
  const contentEl = page?.querySelector('.tab-article-content');
  if (!page || !contentEl || contentEl.querySelector('.note-connector-layer')) return;
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'note-connector-layer');
  svg.setAttribute('aria-hidden', 'true');
  contentEl.appendChild(svg);
  const state = contentEl.readerSync = {hover: false, lockUntil: 0, currentItemEl: null, raf: 0, contentEl};
  const notesEl = $(`tab-detail-notes-${tabId}`);
  const listEl = $(`tab-notes-list-${tabId}`);
  if (notesEl) {
    notesEl.addEventListener('pointerenter', () => { state.hover = true; });
    notesEl.addEventListener('pointerleave', () => { state.hover = false; });
    // 用户在笔记栏内滚动时短暂锁定同步，避免两个滚动源相互拉扯。
    notesEl.addEventListener('wheel', () => { state.lockUntil = Date.now() + 700; }, {passive: true});
  }
  if (listEl) {
    listEl.addEventListener('scroll', () => scheduleTabNoteSync(tabId), { passive: true });
    // 悬停笔记卡片时实时重绘，联动高亮对应折线。
    listEl.addEventListener('mouseover', e => {
      if (e.target.closest('.note-item')) scheduleTabNoteSync(tabId);
    });
    listEl.addEventListener('mouseout', e => {
      if (e.target.closest('.note-item')) scheduleTabNoteSync(tabId);
    });
  }
  // 悬停正文笔记角标时同样实时重绘（正文纸面会整体重渲染，监听器挂在滚动容器上委托处理）。
  const scroller = contentEl.querySelector('.tab-article-body');
  state.scroller = scroller;
  scheduleTabNoteSync(tabId);
  if (scroller) {
    scroller.addEventListener('load', () => scheduleTabNoteSync(tabId), true);
    scroller.addEventListener('mouseover', e => {
      if (e.target.closest('.note-anchor-badge, .pdf-page-note-badge')) scheduleTabNoteSync(tabId);
    });
    scroller.addEventListener('mouseout', e => {
      if (e.target.closest('.note-anchor-badge, .pdf-page-note-badge')) scheduleTabNoteSync(tabId);
    });
  }
}

function scheduleTabNoteSync(tabId) {
  const state = tabReaderSync(tabId);
  if (!state || state.raf || tabId !== tabState.activeTabId) return;
  state.raf = requestAnimationFrame(() => {
    state.raf = 0;
    if (!state.contentEl.isConnected || tabId !== tabState.activeTabId) return;
    updateArticleBackToTopVisibility(tabId, state.scroller);
    syncReaderOutline($(`tab-detail-body-${tabId}`));
    renderTabNoteConnections(tabId);
  });
}

window.addEventListener('resize', () => {
  const id = tabState.activeTabId;
  document.querySelectorAll('.reader-measured').forEach(forgetReaderLayout);
  if (!tabReaderSync(id)) return;
  syncReaderPanelButtons(id);
  scheduleTabNoteSync(id);
});

/** 收集正文内所有笔记角标（文本锚点角标与 PDF 页角标），按文档顺序去重。
    必须用单次选择器合并两类角标，保证 querySelectorAll 返回统一的文档顺序；
    分两次查询再拼接会破坏顺序，导致 PDF 文章里“已越过中央的页角标”被排在
    文本锚点之后，同步定位失效。 */
function collectBodyNoteAnchors(bodyEl) {
  if (bodyEl.noteAnchors?.[0]?.el.isConnected) return bodyEl.noteAnchors;
  const anchors = [];
  const seen = new Set();
  bodyEl.querySelectorAll('.note-anchor .note-anchor-badge, .pdf-page-note-badge, .pdf-text-badge').forEach(el => {
    const noteId = el.closest('.note-anchor')?.dataset.noteId || el.dataset.noteId;
    if (!noteId || seen.has(noteId)) return;
    seen.add(noteId);
    anchors.push({noteId, el});
  });
  bodyEl.noteAnchors = anchors;
  return anchors;
}

function rectsOverlap(a, b, margin = 2) {
  return a.right + margin > b.left && a.left - margin < b.right
    && a.bottom + margin > b.top && a.top - margin < b.bottom;
}

/** 正文滚动时，把笔记栏同步滚动到当前可见位置对应的笔记。 */
function syncTabNotesListWithBody(state, listEl, anchors, bodyRect) {
  if (state.hover || Date.now() < state.lockUntil) return;
  // 以正文栏视口的垂直中央为参照：角标滚动到中央的笔记即为当前笔记，
  // 其卡片被滚动到笔记栏中央，并由折线相连、高亮显示。
  const refY = bodyRect.top + bodyRect.height / 2;
  let current = null;
  for (const anchor of anchors) {
    if (anchor.rect.top + anchor.rect.height / 2 <= refY) current = anchor;
    else break;
  }
  // 阅读位置尚未越过任何笔记锚点：保持笔记栏现状，不强制回滚到顶部。
  if (!current) return;
  const item = state.items.get(current.noteId);
  if (!item) return;
  const listRect = listEl.getBoundingClientRect();
  const itemRect = item.getBoundingClientRect();
  // 当前笔记滚动到笔记栏视口的中央位置；首尾笔记受列表边界约束自然停在顶部/底部。
  const target = itemRect.top - listRect.top + listEl.scrollTop - (listEl.clientHeight - itemRect.height) / 2;
  const max = Math.max(0, listEl.scrollHeight - listEl.clientHeight);
  const clamped = Math.max(0, Math.min(target, max));
  if (Math.abs(listEl.scrollTop - clamped) > 2) listEl.scrollTop = clamped;
  if (item !== state.currentItemEl) {
    listEl.querySelectorAll('.note-item.active').forEach(el => el.classList.remove('active'));
    item.classList.add('active');
    state.currentItemEl = item;
  }
}

/** 重绘正文角标与笔记卡片之间的淡红色平直折线。 */
function renderTabNoteConnections(tabId) {
  const state = tabReaderSync(tabId);
  const overlay = state?.contentEl.querySelector('.note-connector-layer');
  if (!overlay) return;
  const bodyEl = $(`tab-detail-body-${tabId}`);
  const listEl = $(`tab-notes-list-${tabId}`);
  const notesEl = $(`tab-detail-notes-${tabId}`);
  const paths = [];

  if (bodyEl && listEl?.querySelector('.note-item.clickable') && listEl.clientWidth && notesEl?.clientWidth
      && !notesEl.classList.contains('reader-overlay-open')) {
    const anchors = collectBodyNoteAnchors(bodyEl);
    if (state.firstItem !== listEl.firstElementChild) {
      state.firstItem = listEl.firstElementChild;
      state.items = new Map([...listEl.querySelectorAll('.note-item')].map(item => [item.dataset.noteId, item]));
      state.currentItemEl = null;
    }
    const bodyRect = state.scroller.getBoundingClientRect();
    for (const anchor of anchors) anchor.rect = anchor.el.getBoundingClientRect();
    syncTabNotesListWithBody(state, listEl, anchors, bodyRect);
    const origin = overlay.getBoundingClientRect();
    const listRect = listEl.getBoundingClientRect();
    const paperRight = bodyEl.getBoundingClientRect().right;
    const gapRight = notesEl.getBoundingClientRect().left;
    const bendX = Math.max(paperRight + 2, gapRight - 12) - origin.left;
    for (const anchor of anchors) {
      const badgeRect = anchor.rect;
      if (!rectsOverlap(badgeRect, bodyRect)) continue;
      const item = state.items.get(anchor.noteId);
      if (!item) continue;
      const itemRect = item.getBoundingClientRect();
      if (!rectsOverlap(itemRect, listRect)) continue;
      const chip = item.querySelector('.note-card-index');
      const chipRect = chip ? chip.getBoundingClientRect() : null;
      const x1 = badgeRect.right - origin.left;
      // 从角标上缘引出横线：上标角标高出正文行，其上方为行间隙，横线不穿过当前行文字。
      const y1 = badgeRect.top + 1 - origin.top;
      const x2 = itemRect.left - origin.left;
      const y2 = (chipRect ? chipRect.top + chipRect.height / 2 : itemRect.top + 18) - origin.top;
      const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      // 当前笔记、悬停的笔记卡片或悬停的正文角标，对应折线高亮显示。
      const highlighted = item.classList.contains('active') || item.matches(':hover') || anchor.el.matches(':hover');
      path.setAttribute('class', `note-connector-line${highlighted ? ' note-connector-line-highlight' : ''}`);
      path.setAttribute('d', `M${x1} ${y1} H${bendX} V${y2} H${x2}`);
      paths.push(path);
    }
  }
  if (paths.length || overlay.firstChild) overlay.replaceChildren(...paths);
}

function scrollArticleTabToTop(tabId) {
  const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  getArticleTabScrollContainers(tabId).forEach(container => {
    if (container.scrollTop > 0) {
      container.scrollTo({ top: 0, behavior: reducedMotion ? 'auto' : 'smooth' });
    }
  });
}

// 事件委托不依赖文章详情的异步初始化；即使笔记或其他附属请求失败，按钮仍可正常工作。
document.addEventListener('click', event => {
  const button = event.target.closest?.('.article-back-to-top');
  if (!button) return;
  event.preventDefault();
  const tabId = button.dataset.articleTabId || button.closest('.tab-page')?.id;
  if (tabId) scrollArticleTabToTop(tabId);
});

function shouldUseTabbedArticleReader() {
  return !!(window.matchMedia && window.matchMedia('(max-width: 760px)').matches)
    || document.documentElement.classList.contains('stella-mobile');
}

async function refreshCurrentArticleView(articleId) {
  const id = Number(articleId || 0);
  if (!id) return;
  const activeTab = tabState.tabs.find(tab =>
    tab.id === tabState.activeTabId &&
    tab.type === TAB_TYPES.ARTICLE &&
    Number(tab.data?.articleId) === id
  );
  const articleTab = activeTab || tabState.tabs.find(tab =>
    tab.type === TAB_TYPES.ARTICLE && Number(tab.data?.articleId) === id
  );
  if (!articleTab) {
    await openDetail(id);
    return;
  }
  const page = $(articleTab.id);
  const previousScroll = {
    page: page?.scrollTop || 0,
    content: page?.querySelector('.tab-article-content')?.scrollTop || 0,
  };
  await loadArticleInTab(articleTab.id, id);
  switchTab(articleTab.id);
  const refreshedPage = $(articleTab.id);
  if (refreshedPage) refreshedPage.scrollTop = previousScroll.page;
  const refreshedContent = refreshedPage?.querySelector('.tab-article-content');
  if (refreshedContent) refreshedContent.scrollTop = previousScroll.content;
}

function handlePendingTabArticleNavigation(tabId) {
  const pendingOffset = state.pendingScrollOffset;
  const pendingCitationQuote = state.pendingCitationQuote;
  const pendingHighlight = state.pendingHighlight;

  if (pendingOffset !== null && pendingOffset !== undefined) {
    state.pendingScrollOffset = null;
    state.pendingCitationQuote = null;
    setTimeout(() => scrollTabBodyToOffset(tabId, pendingOffset, pendingCitationQuote), 180);
  }

  if (pendingHighlight) {
    state.pendingHighlight = null;
    const searchKw = normalizeArticleNavigationKeyword(pendingHighlight);
    if (searchKw) {
      setTimeout(() => highlightAndScrollInArticleTab(tabId, searchKw), 220);
    }
  }
}

function normalizeArticleNavigationKeyword(value) {
  const cleaned = String(value || '').replace(/[…（）【】《》「」"'.,;:?!()]/g, '').trim();
  if (!cleaned) return '';
  if (cleaned.length > 40) {
    const midStart = Math.max(0, Math.floor(cleaned.length / 2) - 20);
    return cleaned.substring(midStart, midStart + 40);
  }
  return cleaned.length > 20 ? cleaned.substring(0, 20) : cleaned;
}

function scrollTabBodyToOffset(tabId, charOffset, keyword, searchTerm = '') {
  const bodyEl = document.getElementById(`tab-detail-body-${tabId}`);
  if (!bodyEl || charOffset === null || charOffset === undefined) return;

  const term = searchTerm.trim().toLowerCase();
  if (term) {
    // The stored plain-text offset may shift when the reader decodes entities
    // or adds note markers. Prefer the nearest occurrence in the rendered text.
    const text = bodyEl.textContent.toLowerCase();
    const before = text.lastIndexOf(term, charOffset);
    const after = text.indexOf(term, charOffset);
    if (before >= 0 && (after < 0 || charOffset - before <= after - charOffset)) charOffset = before;
    else if (after >= 0) charOffset = after;
  }
  const walker = document.createTreeWalker(bodyEl, NodeFilter.SHOW_TEXT, null, false);
  let accumulated = 0;
  let targetNode = null;

  while (walker.nextNode()) {
    const node = walker.currentNode;
    const len = node.textContent.length;
    if (accumulated + len > charOffset) {
      targetNode = node;
      break;
    }
    accumulated += len;
  }

  const quoteMatch = findCitationQuoteNode(bodyEl, keyword);
  if (!quoteMatch && charOffset === -1) { showToast('未能在当前文章中精确找到该依据片段，请手动核对原文。', 'warning'); return; }
  if (!quoteMatch && citationProvisionNumber(keyword) !== null) return;
  if (quoteMatch) targetNode = quoteMatch;
  if (!targetNode) return;
  highlightCitationTarget(targetNode, bodyEl, bodyEl.closest('.tab-article-body'));
}

function citationProvisionNumber(quote) {
  const label = String(quote || '').trim().match(/^(?:《[^》]+》\s*)?第\s*([0-9〇零一二两三四五六七八九十百千万]+)\s*条(?!之)/);
  return label ? cnArticleNumberToInt(label[1]) : null;
}

function findCitationQuoteNode(root, quote) {
  const normalized = String(quote || '').replace(/\s+/g, ' ').trim();
  if (!root || !normalized) return null;
  // A provision's canonical title uses Arabic digits, while the rendered law
  // may use Chinese digits and split the label across inline elements.
  const number = citationProvisionNumber(normalized);
  const blocks = [...root.querySelectorAll('p, li, blockquote, h1, h2, h3, h4, div.body-paragraph')]
    .filter(block => !block.closest('[data-reader-source-toc]'));
  if (number !== null) {
    return blocks.find(block => {
      const label = block.textContent.replace(/\s+/g, '').match(/^第([0-9〇零一二两三四五六七八九十百千万]+)条(?!之)/);
      return label && cnArticleNumberToInt(label[1]) === number;
    }) || null;
  }
  if (normalized.length < 6) return null;
  const candidates = [normalized.slice(0, 60), normalized.slice(0, 36), normalized.slice(0, 20)];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null, false);
  const nodes = [];
  while (walker.nextNode()) {
    if (!walker.currentNode.parentElement?.closest('[data-reader-source-toc]')) nodes.push(walker.currentNode);
  }
  for (const candidate of candidates) {
    if (candidate.length < 6) continue;
    const compactCandidate = candidate.replace(/\s+/g, '');
    const match = blocks.find(block => block.textContent.replace(/\s+/g, '').includes(compactCandidate))
      || nodes.find(node => node.textContent.replace(/\s+/g, '').includes(compactCandidate));
    if (match) return match;
  }
  return null;
}

// 搜索摘要与旧笔记保留原文偏移。命中隐藏目录时，跟随目录链接定位到正文。
function readerTocDestination(element, bodyEl) {
  const entry = element?.closest('[data-reader-source-toc]');
  if (!entry) return element;
  const key = entry.querySelector('[data-article-toc-target]')?.dataset.articleTocTarget;
  return key && bodyEl?.querySelector(`[data-article-toc-anchor="${CSS.escape(key)}"]`);
}

function highlightCitationTarget(targetNode, bodyEl, scroller = null) {
  if (!targetNode || !bodyEl) return;
  bodyEl.querySelectorAll('.citation-target-highlight').forEach(el => {
    el.classList.remove('citation-target-highlight');
  });
  const element = readerTocDestination(targetNode.nodeType === Node.TEXT_NODE ? targetNode.parentElement : targetNode, bodyEl);
  const block = element?.closest('p, li, blockquote, h1, h2, h3, h4, div.body-paragraph') || element;
  if (!block || block === bodyEl) return;
  block.classList.add('citation-target-highlight');
  const behavior = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth';
  if (scroller) {
    const bounds = block.getBoundingClientRect();
    const top = scroller.scrollTop + bounds.top - scroller.getBoundingClientRect().top;
    scroller.scrollTo({ top: top - Math.max(0, (scroller.clientHeight - bounds.height) / 2), behavior });
  } else {
    block.scrollIntoView({ behavior, block: 'center', inline: 'nearest' });
  }
  window.setTimeout(() => block.classList.remove('citation-target-highlight'), 8000);
}

function highlightAndScrollInArticleTab(tabId, keyword) {
  const input = document.getElementById(`tab-detail-search-input-${tabId}`);
  if (input) input.value = keyword;
  if (input) onTabDetailSearchInput(tabId);
  else applyTabDetailSearch(tabId, keyword);
}

// 标签页摘要编辑
function openEditSummaryModalInTab(tabId) {
  const article = tabState.tabs.find(tab => tab.id === tabId)?.data?.article;
  if (article) enableEditSummary(article);
}

/** 安全渲染摘要中的常用 Markdown。原文先转义，再添加受控标签。 */
function renderSummaryMarkdown(markdown) {
  const source = String(markdown || '').replace(/\r\n?/g, '\n').trim();
  if (!source) return '';

  const inline = value => escapeHtml(value)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/__(.+?)__/g, '<strong>$1</strong>')
    .replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');

  const output = [];
  let listType = '';
  const closeList = () => {
    if (listType) output.push(`</${listType}>`);
    listType = '';
  };

  source.split('\n').forEach(rawLine => {
    const line = rawLine.trim();
    if (!line) {
      closeList();
      return;
    }
    const heading = line.match(/^(#{1,3})\s+(.+)$/);
    const unordered = line.match(/^[-*+]\s+(.+)$/);
    const ordered = line.match(/^\d+[.、]\s*(.+)$/);
    if (heading) {
      closeList();
      output.push(`<h${heading[1].length}>${inline(heading[2])}</h${heading[1].length}>`);
    } else if (unordered || ordered) {
      const nextType = unordered ? 'ul' : 'ol';
      if (listType !== nextType) {
        closeList();
        listType = nextType;
        output.push(`<${listType}>`);
      }
      output.push(`<li>${inline((unordered || ordered)[1])}</li>`);
    } else {
      closeList();
      output.push(`<p>${inline(line)}</p>`);
    }
  });
  closeList();
  return output.join('');
}


async function regenerateArticleSummary(articleId, tabId, button) {
  if (!articleId || button?.disabled) return;
  const originalHtml = button ? button.innerHTML : '';
  const pane = button?.closest('.pane-summary');
  const glow = startSummaryGenerationGlow(pane);
  if (button) {
    button.disabled = true;
    button.classList.add('is-loading');
    button.textContent = '正在生成…';
  }

  try {
    // 摘要生成需要等待模型完成推理，不能使用普通写请求的 30 秒超时。
    const result = await apiFetch(`/api/articles/${articleId}/summary/regenerate`, {
      method: 'POST',
      timeoutMs: 120000,
    });
    const summary = String(result?.summary || '').trim();
    if (!summary) throw new Error('AI 未返回有效摘要');

    updateReaderSummary(articleId, summary);
    updateReaderAuthor(articleId, result.author);
    showToast('摘要已由 AI 重新生成');
  } catch (error) {
    const aborted = error?.name === 'AbortError'
      || /fetch is aborted|aborted|aborterror/i.test(String(error?.message || ''));
    const message = aborted
      ? '生成时间超过 2 分钟，请稍后重试或检查 AI 模型服务'
      : (error.message || '请稍后重试');
    showToast('AI 重新生成摘要失败：' + message, 'error');
  } finally {
    await glow.finish();
    if (button) {
      button.disabled = false;
      button.classList.remove('is-loading');
      button.innerHTML = originalHtml;
    }
  }
}

// 标签页正文编辑
async function openEditBodyModalInTab(tabId, reloadPosition) {
  const tab = tabState.tabs.find(item => item.id === tabId && item.type === TAB_TYPES.ARTICLE);
  const articleId = Number(tab?.data?.articleId || 0);
  if (!tab || !articleId) return;

  // 编辑器必须绑定到用户实际点击的标签，而不是可能被其他异步请求改写的
  // state.currentArticle。标签恢复后若尚未带回文章对象，再按该标签 ID 精确加载。
  let article = tab.data?.article;
  if (!article || Number(article.id) !== articleId) {
    try {
      article = await apiFetch(`/api/articles/${articleId}`);
    } catch (error) {
      showToast('正文加载失败：' + (error.message || '请稍后重试'), 'error');
      return;
    }
    const currentTab = tabState.tabs.find(item => item.id === tabId);
    if (!currentTab || Number(currentTab.data?.articleId || 0) !== articleId) return;
    currentTab.data = { ...(currentTab.data || {}), article };
  }

  if (tabState.activeTabId !== tabId) return false;
  const returnContext = _createBodyEditorReturnContext('tab', tabId, articleId);
  returnContext.reloadPosition = reloadPosition;
  return enableEditBody(article, returnContext);
}

// 搜索结果持有 DOM 节点，随正文销毁，避免关闭标签后仍引用整页。
function tabReaderSearch(tabId) {
  return $(`tab-detail-body-${tabId}`)?.readerSearch;
}

/**
 * 移除文章内搜索高亮，并重新合并高亮拆分出的相邻文本节点。
 * 若只把 mark 替换成文本，连续修改检索词时一个完整词语会被拆在
 * 多个 Text 节点中，后续搜索便无法命中跨节点的内容。
 */
function unwrapDetailSearchMarks(scope) {
  if (!scope) return;
  const parents = new Set();
  scope.querySelectorAll('mark.detail-search-mark').forEach(mark => {
    const parent = mark.parentNode;
    if (!parent) return;
    parents.add(parent);
    mark.replaceWith(...mark.childNodes);
  });
  parents.forEach(parent => parent.normalize());
}

/**
 * 在页面实际可见的文本流中查找并高亮关键字。
 *
 * 正文中的法条、问题等内容可能已经被知识关联包在 mark 元素中，
 * 也可能因为链接、强调等行内标签被拆成多个 Text 节点。搜索不能按
 * 单个文本节点逐一匹配，否则这些用户眼中连续可见的文字会被漏掉。
 */
function highlightVisibleText(root, keyword, sectionName = '正文') {
  if (!root || !keyword) return [];

  const nodes = [];
  let visibleText = '';
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      const parent = node.parentElement;
      if (!parent || !node.nodeValue) return NodeFilter.FILTER_REJECT;
      if (parent.isContentEditable) return NodeFilter.FILTER_REJECT;
      if (parent.closest('[data-reader-source-toc],script,style,textarea,input,button,mark.detail-search-mark,.note-anchor-badge,.pdf-source-text,.pdf-page-note-btn,.pdf-page-note-badge')) {
        return NodeFilter.FILTER_REJECT;
      }
      return NodeFilter.FILTER_ACCEPT;
    },
  });

  let node;
  while ((node = walker.nextNode())) {
    const start = visibleText.length;
    visibleText += node.nodeValue;
    nodes.push({ node, start, end: visibleText.length, spans: [] });
  }

  // 按原文偏移匹配字面量。整串转小写可能改变某些 Unicode 字符的长度。
  const literal = String(keyword).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const logicalMatches = [];
  let first = 0;
  for (const found of visibleText.matchAll(new RegExp(literal, 'giu'))) {
    const start = found.index, end = start + found[0].length;
    const matchIndex = logicalMatches.length;
    const marks = [];
    logicalMatches.push(marks);
    if (matchIndex < 50) {
      marks.context = {
        before: visibleText.slice(Math.max(0, start - 35), start),
        after: visibleText.slice(end, end + 35),
        section: sectionName,
      };
    }
    // 命中与文本节点都是有序区间，已走过的节点无需再次扫描。
    while (first < nodes.length && nodes[first].end <= start) first++;
    for (let i = first; i < nodes.length && nodes[i].start < end; i++) {
      const entry = nodes[i];
      entry.spans.push({
        start: Math.max(start, entry.start) - entry.start,
        end: Math.min(end, entry.end) - entry.start,
        matchIndex,
      });
    }
  }
  if (!logicalMatches.length) return [];

  // 每个文本节点只重建一次，避免修改 DOM 后令其余区间失效。
  for (const entry of nodes) {
    if (!entry.spans.length || !entry.node.parentNode) continue;
    const text = entry.node.nodeValue;
    const fragment = document.createDocumentFragment();
    let cursor = 0;
    for (const span of entry.spans) {
      if (span.start > cursor) fragment.appendChild(document.createTextNode(text.slice(cursor, span.start)));
      const mark = document.createElement('mark');
      mark.className = 'detail-search-mark';
      mark.textContent = text.slice(span.start, span.end);
      logicalMatches[span.matchIndex].push(mark);
      fragment.appendChild(mark);
      cursor = span.end;
    }
    if (cursor < text.length) fragment.appendChild(document.createTextNode(text.slice(cursor)));
    entry.node.parentNode.replaceChild(fragment, entry.node);
  }

  return logicalMatches.map(parts => {
    const mark = parts[0];
    if (parts.context) mark._searchCtx = parts.context;
    mark._searchParts = parts;
    return mark;
  });
}

function activateReaderMatch(search, index, css) {
  const active = search.matches[index];
  if (!active) return;
  search.activeParts?.forEach(mark => mark.classList.remove(css));
  search.activeParts = active._searchParts || [active];
  search.activeParts.forEach(mark => mark.classList.add(css));
  scrollReaderToCenter(active);
}

/**
 * 标签页文章内搜索输入
 */
function onTabDetailSearchInput(tabId) {
  const input = document.getElementById(`tab-detail-search-input-${tabId}`);
  if (!input) return;
  const kw = input.value.trim();
  const clearBtn = input.parentElement && input.parentElement.querySelector('.detail-search-clear');
  if (clearBtn) clearBtn.style.display = kw ? 'flex' : 'none';
  applyTabDetailSearch(tabId, kw);
}

/**
 * 标签页文章内搜索键盘事件
 */
function onTabDetailSearchKeydown(e, tabId) {
  if (e.isComposing || e.keyCode === 229) return;
  const dropdown = document.getElementById(`tab-detail-search-dropdown-${tabId}`);
  const search = tabReaderSearch(tabId);
  const count = search?.matches.length || 0;

  if (e.key === 'Escape') {
    e.preventDefault();
    e.stopPropagation();
    clearTabDetailSearch(tabId);
  } else if (count && e.key === 'Enter') {
    e.preventDefault();
    if (dropdown && dropdown.style.display !== 'none') {
      jumpToTabDetailDropdownItem(tabId, Math.max(0, search.activeDropdownItem));
    } else {
      search.current = (search.current + (e.shiftKey ? -1 : 1) + count) % count;
      activateReaderMatch(search, search.current, 'scroll-anchor');
    }
  } else if (count && dropdown && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
    e.preventDefault();
    dropdown.style.display = 'block';
    const next = search.activeDropdownItem + (e.key === 'ArrowDown' ? 1 : -1);
    search.activeDropdownItem = Math.max(0, Math.min(next, Math.min(count, 50) - 1));
    updateTabDetailDropdownHighlight(tabId);
  }
}

/**
 * 清除标签页文章搜索
 */
function clearTabDetailSearch(tabId) {
  const input = document.getElementById(`tab-detail-search-input-${tabId}`);
  if (input) input.value = '';
  const clearBtn = document.querySelector(`#${tabId} .detail-search-clear`);
  if (clearBtn) clearBtn.style.display = 'none';
  const dropdown = document.getElementById(`tab-detail-search-dropdown-${tabId}`);
  if (dropdown) dropdown.style.display = 'none';
  applyTabDetailSearch(tabId, '');
}

/**
 * 应用标签页搜索
 */
function applyTabDetailSearch(tabId, keyword, navigate = true) {
  const body = $(`tab-detail-body-${tabId}`);
  if (!body) return;
  unwrapDetailSearchMarks(body);
  const dropdown = $(`tab-detail-search-dropdown-${tabId}`);
  if (dropdown) dropdown.style.display = 'none';
  delete body.readerSearch;
  if (!keyword) return;

  const matches = highlightVisibleText(body, keyword, '正文');
  body.readerSearch = {matches, current: matches.length ? 0 : -1, activeDropdownItem: -1};
  if (matches.length) {
    if (navigate) activateReaderMatch(body.readerSearch, 0, 'scroll-anchor');
    renderTabDetailSearchDropdown(tabId, keyword, Math.min(matches.length, 50));
  } else if (dropdown) {
    dropdown.innerHTML = '<div class="detail-search-dropdown-empty">未找到匹配内容</div>';
  }
  if (navigate && dropdown) dropdown.style.display = 'block';
}

/* 渲染标签页搜索结果下拉列表 */
function renderTabDetailSearchDropdown(tabId, keyword, maxCount) {
  const dropdown = document.getElementById(`tab-detail-search-dropdown-${tabId}`);
  if (!dropdown) return;
  const search = tabReaderSearch(tabId) || { matches: [] };
  const total = search.matches.length;
  const items = [];

  for (let i = 0; i < maxCount; i++) {
    const mk = search.matches[i];
    const ctx = mk._searchCtx || { before: '…', after: '…', section: '正文' };
    const beforeEsc = escapeHtml(ctx.before || '');
    const afterEsc = escapeHtml(ctx.after || '');
    const termEsc = escapeHtml(keyword);
    items.push(
      `<div class="detail-search-dropdown-item" data-idx="${i}" onclick="onTabDetailDropdownClick('${tabId}', ${i})" onmouseenter="onTabDetailDropdownHover('${tabId}', ${i})">` +
        `<span class="result-index">${i + 1}.</span>` +
        `<span class="result-context"><span class="result-before"><bdi>${beforeEsc}</bdi></span><mark>${termEsc}</mark><span class="result-after">${afterEsc}</span></span>` +
      `</div>`
    );
  }

  let html = items.join('');
  if (total > maxCount) {
    html += `<div class="detail-search-dropdown-footer">共 ${total} 条结果，已显示前 ${maxCount} 条</div>`;
  }
  dropdown.innerHTML = html;
  dropdown.scrollTop = 0;
}

function onTabDetailDropdownClick(tabId, idx) {
  jumpToTabDetailDropdownItem(tabId, idx);
}

function onTabDetailDropdownHover(tabId, idx) {
  const search = tabReaderSearch(tabId);
  if (search) {
    search.activeDropdownItem = idx;
    updateTabDetailDropdownHighlight(tabId);
  }
}

function updateTabDetailDropdownHighlight(tabId) {
  const dropdown = document.getElementById(`tab-detail-search-dropdown-${tabId}`);
  if (!dropdown) return;
  const search = tabReaderSearch(tabId);
  if (!search) return;
  dropdown.querySelectorAll('.detail-search-dropdown-item').forEach((item, i) => {
    item.classList.toggle('active', i === search.activeDropdownItem);
    if (i === search.activeDropdownItem) {
      item.scrollIntoView({ block: 'nearest' });
    }
  });
}

function jumpToTabDetailDropdownItem(tabId, idx) {
  const dropdown = $(`tab-detail-search-dropdown-${tabId}`);
  if (dropdown) dropdown.style.display = 'none';
  const search = tabReaderSearch(tabId);
  if (!search) return;
  search.current = search.activeDropdownItem = idx;
  activateReaderMatch(search, idx, 'scroll-anchor');
  updateTabDetailDropdownHighlight(tabId);
}

/**
 * 设置标签页文本选中功能
 */
function setupTabTextSelection(tabId) {
  const bodyEl = $(`tab-detail-body-${tabId}`);
  if (!bodyEl) return;
  
  // 清除旧的监听器
  bodyEl.onmouseup = null;
  
  bodyEl.onmouseup = () => {
    const selection = window.getSelection();
    const anchor = captureNoteSelectionAnchor(bodyEl, selection);
    const selectedText = readerSelectionText(selection, anchor);
    const noteInput = $(`tab-note-input-${tabId}`);
    if (selectedText) {
      // 保存选中文本到 state
      state.noteSelectedText = selectedText;
      state.noteSelectedTextsByTab.set(tabId, selectedText);
      state.noteSelectionAnchorsByTab.set(tabId, anchor);
      // 选中文字后，之前点击的 PDF 页面笔记锚点让位于文字锚点
      if (state.pendingPdfPageNoteByTab) state.pendingPdfPageNoteByTab.delete(tabId);
      if (noteInput) {
        noteInput.placeholder = `引用: "${selectedText.substring(0, 50)}${selectedText.length > 50 ? '...' : ''}"`;
      }
    } else {
      state.noteSelectedText = '';
      state.noteSelectedTextsByTab.delete(tabId);
      state.noteSelectionAnchorsByTab.delete(tabId);
      if (noteInput) {
        noteInput.placeholder = '添加笔记...';
      }
    }
    _showReaderSelectionMenu(bodyEl, { articleId: Number(tabState.tabs.find(tab => tab.id === tabId)?.data?.articleId || 0), tabId });
  };
}
