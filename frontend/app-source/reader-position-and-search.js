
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
    if (scroller.isConnected) setSavedArticleReadPosition(id, scroller.scrollTop || 0);
  }, 350));
}

function flushArticleReadPositionForTab(tabId) {
  const page = document.getElementById(tabId);
  const articleId = Number(page?.dataset?.articleId || 0);
  const scroller = page?.querySelector('.tab-article-body');
  if (articleId && scroller) setSavedArticleReadPosition(articleId, scroller.scrollTop || 0);
}

function flushAllArticleReadPositions() {
  document.querySelectorAll('.tab-page[data-article-id]').forEach(page => {
    const articleId = Number(page.dataset.articleId || 0);
    if (!articleId) return;
    const scroller = page.querySelector('.tab-article-body');
    if (scroller) setSavedArticleReadPosition(articleId, scroller.scrollTop || 0);
  });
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

function updateArticleBackToTopVisibility(tabId) {
  const button = document.getElementById(`article-back-to-top-${tabId}`);
  if (!button) return;
  const containers = getArticleTabScrollContainers(tabId);
  const offset = Math.max(...containers.map(container => container.scrollTop || 0), 0);
  button.classList.toggle('is-visible', offset > 320);
}

function handleArticleScroll(tabId, scroller) {
  updateArticleBackToTopVisibility(tabId);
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
const tabNoteSyncState = {};

function setupTabArticleNoteSync(tabId) {
  const page = document.getElementById(tabId);
  const contentEl = page?.querySelector('.tab-article-content');
  if (!page || !contentEl || contentEl.querySelector('.note-connector-layer')) return;
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'note-connector-layer');
  svg.setAttribute('aria-hidden', 'true');
  contentEl.appendChild(svg);
  tabNoteSyncState[tabId] = { hover: false, lockUntil: 0, currentItemEl: null, raf: 0 };
  const notesEl = $(`tab-detail-notes-${tabId}`);
  const listEl = $(`tab-notes-list-${tabId}`);
  if (notesEl) {
    notesEl.addEventListener('pointerenter', () => {
      const state = tabNoteSyncState[tabId];
      if (state) state.hover = true;
    });
    notesEl.addEventListener('pointerleave', () => {
      const state = tabNoteSyncState[tabId];
      if (state) state.hover = false;
    });
    // 用户在笔记栏内滚动时短暂锁定同步，避免两个滚动源相互拉扯。
    notesEl.addEventListener('wheel', () => {
      const state = tabNoteSyncState[tabId];
      if (state) state.lockUntil = Date.now() + 700;
    }, { passive: true });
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
  if (scroller) {
    scroller.addEventListener('mouseover', e => {
      if (e.target.closest('.note-anchor-badge, .pdf-page-note-badge')) scheduleTabNoteSync(tabId);
    });
    scroller.addEventListener('mouseout', e => {
      if (e.target.closest('.note-anchor-badge, .pdf-page-note-badge')) scheduleTabNoteSync(tabId);
    });
  }
}

function scheduleTabNoteSync(tabId) {
  const state = tabNoteSyncState[tabId];
  if (!state || state.raf) return;
  state.raf = requestAnimationFrame(() => {
    state.raf = 0;
    renderTabNoteConnections(tabId);
  });
}

window.addEventListener('resize', () => {
  Object.keys(tabNoteSyncState).forEach(scheduleTabNoteSync);
});

/** 收集正文内所有笔记角标（文本锚点角标与 PDF 页角标），按文档顺序去重。
    必须用单次选择器合并两类角标，保证 querySelectorAll 返回统一的文档顺序；
    分两次查询再拼接会破坏顺序，导致 PDF 文章里“已越过中央的页角标”被排在
    文本锚点之后，同步定位失效。 */
function collectBodyNoteAnchors(bodyEl) {
  const anchors = [];
  const seen = new Set();
  bodyEl.querySelectorAll('.note-anchor .note-anchor-badge, .pdf-page-note-badge, .pdf-text-badge').forEach(el => {
    const noteId = el.closest('.note-anchor')?.dataset.noteId || el.dataset.noteId;
    if (!noteId || seen.has(noteId)) return;
    seen.add(noteId);
    anchors.push({ noteId, el, rect: el.getBoundingClientRect() });
  });
  return anchors;
}

function rectsOverlap(a, b, margin = 2) {
  return a.right + margin > b.left && a.left - margin < b.right
    && a.bottom + margin > b.top && a.top - margin < b.bottom;
}

/** 正文滚动时，把笔记栏同步滚动到当前可见位置对应的笔记。 */
function syncTabNotesListWithBody(tabId) {
  const state = tabNoteSyncState[tabId];
  const bodyEl = $(`tab-detail-body-${tabId}`);
  const listEl = $(`tab-notes-list-${tabId}`);
  const notesEl = $(`tab-detail-notes-${tabId}`);
  if (!state || !bodyEl || !listEl || !notesEl || notesEl.classList.contains('hidden')) return;
  if (state.hover || Date.now() < state.lockUntil) return;

  const anchors = collectBodyNoteAnchors(bodyEl);
  if (!anchors.length) return;
  // 参考线必须以滚动容器为准：正文纸面（tab-detail-body-*）随滚动移动，其 rect 不能作为视口参考。
  const scroller = bodyEl.closest('.tab-article-body') || bodyEl;
  const bodyRect = scroller.getBoundingClientRect();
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
  const item = getNoteElementById(listEl, current.noteId);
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
  syncTabNotesListWithBody(tabId);
  const page = document.getElementById(tabId);
  const overlay = page?.querySelector('.note-connector-layer');
  if (!overlay) return;
  const bodyEl = $(`tab-detail-body-${tabId}`);
  const listEl = $(`tab-notes-list-${tabId}`);
  const notesEl = $(`tab-detail-notes-${tabId}`);
  const origin = overlay.getBoundingClientRect();
  const paths = [];

  if (bodyEl && listEl && notesEl && !notesEl.classList.contains('hidden')) {
    // 可见性判断同样以滚动容器（.tab-article-body）为视口参考，纸面 rect 会随滚动偏移。
    const scroller = bodyEl.closest('.tab-article-body') || bodyEl;
    const bodyRect = scroller.getBoundingClientRect();
    const listRect = listEl.getBoundingClientRect();
    // 折线只在“正文纸面右缘 → 笔记栏左缘”之间的间隙内弯折，避免竖线穿过正文文字区。
    const paperEl = bodyEl.querySelector('.tab-article-body-text');
    const paperRight = (paperEl ? paperEl.getBoundingClientRect().right : bodyRect.right - 24) - origin.left;
    const gapRight = notesEl.getBoundingClientRect().left - origin.left;
    // 折点尽量靠右、贴近笔记栏一侧，竖线沿间隙右缘走，进一步远离正文纸面。
    let bendX = gapRight - 12;
    if (bendX > gapRight - 3) bendX = gapRight - 3;
    if (bendX < paperRight + 2) bendX = paperRight + 2;
    const anchors = collectBodyNoteAnchors(bodyEl);
    for (const anchor of anchors) {
      const item = getNoteElementById(listEl, anchor.noteId);
      if (!item) continue;
      const badgeRect = anchor.rect;
      const itemRect = item.getBoundingClientRect();
      if (!rectsOverlap(badgeRect, bodyRect) || !rectsOverlap(itemRect, listRect)) continue;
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
  overlay.innerHTML = '';
  paths.forEach(path => overlay.appendChild(path));
}

function setupArticleBackToTop(tabId) {
  const button = document.getElementById(`article-back-to-top-${tabId}`);
  if (!button) return;
  const containers = getArticleTabScrollContainers(tabId);
  const update = () => updateArticleBackToTopVisibility(tabId);
  containers.forEach(container => container.addEventListener('scroll', update, { passive: true }));
  requestAnimationFrame(update);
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
document.addEventListener('scroll', event => {
  const scroller = event.target instanceof Element
    ? event.target.closest('.tab-article-body')
    : null;
  const page = scroller?.closest('.tab-page');
  if (page?.id) updateArticleBackToTopVisibility(page.id);
}, true);

document.addEventListener('click', event => {
  const button = event.target.closest?.('.article-back-to-top');
  if (!button) return;
  event.preventDefault();
  const tabId = button.dataset.articleTabId || button.closest('.tab-page')?.id;
  if (tabId) scrollArticleTabToTop(tabId);
});

function shouldUseTabbedArticleReader() {
  return !!(window.matchMedia && window.matchMedia('(max-width: 760px)').matches);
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
  const pendingNoteId = state.pendingNoteId;
  const pendingOffset = state.pendingScrollOffset;
  const pendingCitationQuote = state.pendingCitationQuote;
  const pendingHighlight = state.pendingHighlight;

  if (pendingNoteId) {
    state.pendingNoteId = null;
    setTimeout(() => jumpToNoteInTab(tabId, pendingNoteId), 180);
  }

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
  const blocks = [...root.querySelectorAll('p, li, blockquote, h1, h2, h3, h4, div.body-paragraph')];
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
  while (walker.nextNode()) nodes.push(walker.currentNode);
  for (const candidate of candidates) {
    if (candidate.length < 6) continue;
    const compactCandidate = candidate.replace(/\s+/g, '');
    const match = blocks.find(block => block.textContent.replace(/\s+/g, '').includes(compactCandidate))
      || nodes.find(node => node.textContent.replace(/\s+/g, '').includes(compactCandidate));
    if (match) return match;
  }
  return null;
}

function highlightCitationTarget(targetNode, bodyEl, scroller = null) {
  if (!targetNode || !bodyEl) return;
  bodyEl.querySelectorAll('.citation-target-highlight').forEach(el => {
    el.classList.remove('citation-target-highlight');
  });
  const element = targetNode.nodeType === Node.TEXT_NODE ? targetNode.parentElement : targetNode;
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
  applyTabDetailSearch(tabId, keyword);
  setTimeout(() => scrollToTabDetailMatch(tabId), 0);
}

// 标签页摘要编辑
function openEditSummaryModalInTab(tabId) {
  if (!state.currentArticle) return;
  $('edit-summary-input').value = state.currentArticle.summary || '';
  $('edit-summary-modal').classList.add('open');
  setTimeout(() => $('edit-summary-input').focus(), 50);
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

    if (state.currentArticle?.id === articleId) state.currentArticle.summary = summary;
    const articleInList = state.articles.find(article => article.id === articleId);
    if (articleInList) articleInList.summary = summary;
    const tab = tabState.tabs.find(item => item.id === tabId);
    if (tab?.data?.article) tab.data.article.summary = summary;

    // 优先从用户刚点击的按钮定位摘要区域，避免标签页 id 或状态不同步时更新失败。
    const page = document.getElementById(tabId);
    const summaryContainer = button?.closest('.tab-article-summary')
      || page?.querySelector('.tab-article-summary');
    const summaryText = summaryContainer?.querySelector('.summary-text');
    if (summaryText) summaryText.innerHTML = renderSummaryMarkdown(summary);
    summaryContainer?.classList.add('has-content');

    const detailSummary = $('detail-summary');
    if (detailSummary && state.currentArticle?.id === articleId) {
      renderLegacyDetailSummary(detailSummary, summary);
    }
    showToast('摘要已由 AI 重新生成');
  } catch (error) {
    const aborted = error?.name === 'AbortError'
      || /fetch is aborted|aborted|aborterror/i.test(String(error?.message || ''));
    const message = aborted
      ? '生成时间超过 2 分钟，请稍后重试或检查 AI 模型服务'
      : (error.message || '请稍后重试');
    alert('AI 重新生成摘要失败：' + message);
  } finally {
    await glow.finish();
    if (button) {
      button.disabled = false;
      button.classList.remove('is-loading');
      button.innerHTML = originalHtml;
    }
  }
}

// AI 排版只重组现有文字和行内样式。
function prepareArticleLayoutSource(root, isWebArticle) {
  // A pasted formatting span may wrap whole paragraphs. Move the wrapper
  // inside each paragraph so those paragraphs can join the same outline.
  for (const wrapper of [...root.children]) {
    if (!wrapper.matches('span,font') || !wrapper.children.length
        || ![...wrapper.childNodes].every(node => node.nodeType === Node.TEXT_NODE
          ? !node.textContent.trim() : node.nodeType === Node.ELEMENT_NODE && node.matches('p,h1,h2,h3,h4,h5,h6'))) continue;
    for (const block of [...wrapper.children]) {
      const inline = wrapper.cloneNode(false);
      inline.append(...block.childNodes);
      block.appendChild(inline);
      wrapper.before(block);
    }
    wrapper.remove();
  }
  for (const block of [...root.children]) {
    if (block.matches('p:not([style])') && !block.textContent.trim()
        && [...block.querySelectorAll('*')].every(node => node.matches('br,span,font')
          && !/background|border/i.test(node.getAttribute('style') || ''))) block.remove();
  }
  if (!isWebArticle) return false;

  // Only mark the tail if several independent site-footer cues agree. The
  // original nodes and all annotations stay in the same visible text flow.
  const blocks = [...root.children];
  const texts = blocks.map(block => block.textContent.trim());
  const footerCue = /^(?:分享\s*相关报道(?=.*(?:<div|友情链接))|(?:法院相关链接|友情链接(?:开始|结束)))/;
  const start = texts.findIndex((text, i) => i > 0 && footerCue.test(text));
  if (start < 0) return false;
  const footer = texts.slice(start, start + 10).join('\n');
  const signals = [/友情链接(?:开始|结束)|法院相关链接/, /版权所有|版权(?:开始|结束)/,
    /ICP备|公网安备/, /^End Code$/im];
  if (signals.filter(pattern => pattern.test(footer)).length < 2) return false;
  const end = texts.findIndex((text, i) => i >= start && /^End Code$/i.test(text));
  blocks.slice(start).forEach(block => block.classList.add('body-ai-extra'));
  blocks[start].classList.add('body-ai-extra-start');
  if (end >= start && blocks[end + 1]) blocks[end + 1].classList.add('body-ai-extra-tail');
  return true;
}

function collectArticleLayoutRuns(root) {
  const runs = [];
  let run = [];
  const blocks = [...root.childNodes].flatMap(node => node.nodeType === Node.ELEMENT_NODE
    && node.matches('.body-web-import') ? [node, ...node.childNodes, node] : [node]);
  for (const block of blocks) {
    if (block.nodeType === Node.TEXT_NODE && !block.textContent.trim()) continue;
    if (block.nodeType !== Node.ELEMENT_NODE || !block.matches('p,h1,h2,h3,h4,h5,h6')
        || block.matches('[style], [data-web-anchor], [class*="body-toc"], .body-web-toc-entry, .body-web-toc-label, .body-centered, .body-document-meta, .body-meta-line, .body-ai-extra')
        || block.querySelector('img,input,table,figure,code,pre,mark') || !block.textContent.trim()) {
      run = [];
      continue;
    }
    if (!run.length) runs.push(run);

    // Each point is a boundary in the original HTML. BRs become candidate
    // line breaks, while the model only sees the text and numbered positions.
    const points = [[block, 0]];
    let text = '';
    const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (node.nodeType === Node.TEXT_NODE) {
        text += node.data;
        for (let offset = 1; offset <= node.length; offset++) points.push([node, offset]);
      } else if (node.tagName === 'BR') {
        text += '\n';
        points.push([node.parentNode, Array.prototype.indexOf.call(node.parentNode.childNodes, node) + 1]);
      }
    }
    points[text.length] = [block, block.childNodes.length];
    let start = 0;
    for (const match of text.matchAll(/[。！？；：!?;]+[”’」』）】]*|\.(?=\s)|\n+|\s+(?=[（(][一二三四五六七八九十百零〇\d]{1,3}[）)])/gu)) {
      const end = match.index + match[0].length;
      const point = points[end][0];
      const element = point.nodeType === Node.TEXT_NODE ? point.parentElement : point;
      if (element.closest('a') || !text.slice(start, end).trim() || !text.slice(end).trim()) continue;
      run.push({ block, from: points[start], to: points[end], text: text.slice(start, end).trim() });
      start = end;
    }
    run.push({ block, from: points[start], to: points[text.length], text: text.slice(start).trim() });
  }
  return runs;
}

function articleLayoutOrdinal(text) {
  const number = '[一二三四五六七八九十百千零〇两\\d]{1,6}';
  const major = text.match(new RegExp(`^(${number})、`));
  if (major) return { kind: 'major', number: cnArticleNumberToInt(major[1]) };
  const statute = text.match(new RegExp(`^第(${number})条(?!之)`));
  if (statute) return { kind: 'statute', number: cnArticleNumberToInt(statute[1]) };
  const item = text.match(new RegExp(`^[（(](${number})[）)]`));
  if (item && item[1].length <= 3) return { kind: 'item', number: cnArticleNumberToInt(item[1]) };
  return null;
}

function refineArticleLayout(runs, groups) {
  const roles = new Map(groups);
  const units = runs.flat();
  const ordered = units.map(unit => articleLayoutOrdinal(unit.text));
  // A numbered list of operative sentences should use one level even if the
  // model calls one of the shorter introductory clauses a heading.
  const numberedClauses = new Set();
  for (const kind of ['major', 'statute']) {
    const entries = ordered.flatMap((entry, index) => entry?.kind === kind ? [{ ...entry, index }] : []);
    for (let i = 0; i < entries.length;) {
      let end = i + 1;
      while (end < entries.length && entries[end].number === entries[end - 1].number + 1) end++;
      if (end - i >= 2) {
        const sequence = entries.slice(i, end);
        const operative = kind === 'statute' || sequence.some(({ index }) =>
          /[。；，！？]/.test(units[index].text) || units[index].text.length > 34);
        sequence.forEach(({ index }) => {
          numberedClauses.add(index + 1);
          roles.set(index + 1, operative ? 'clause' : 'h2');
        });
      }
      i = end;
    }
  }
  let id = 0;
  for (const run of runs) {
    for (const [index, unit] of run.entries()) {
      id++;
      const ordinal = ordered[id - 1];
      const previous = run[index - 1];
      if (ordinal?.kind === 'item') {
        roles.set(id, 'item');
      } else if (previous && !numberedClauses.has(id) && !ordinal && (
        /^[，、；。！？：”’」』）】]/.test(unit.text)
        || (previous.block === unit.block && /[；;]$/.test(previous.text))
      )) {
        roles.delete(id);
      }
    }
    // Check the last fragment of each proposed heading after fixing boundaries.
    for (let current = id, last = id; current > id - run.length; current--) {
      if (!roles.has(current)) continue;
      if (/^h[23]$/.test(roles.get(current)) && /[。；！？][”’」』）】]?$/.test(units[last - 1].text)) {
        roles.set(current, 'p');
      }
      last = current - 1;
    }
  }
  return roles;
}

function applyArticleLayout(source, groups) {
  const root = source.cloneNode(true);
  const runs = collectArticleLayoutRuns(root);
  const roles = refineArticleLayout(runs, groups);
  let id = 0;
  for (const run of runs) {
    const output = document.createDocumentFragment();
    let paragraph;
    let previousBlock;
    for (const { block, from, to } of run) {
      const role = roles.get(++id);
      if (role) {
        paragraph = document.createElement(role === 'item' || role === 'clause' ? 'p' : role);
        paragraph.classList.add('body-ai-layout');
        if (role === 'item') paragraph.classList.add('body-list-item');
        if (role === 'clause') paragraph.classList.add('body-ai-clause');
        output.appendChild(paragraph);
      } else if (block !== previousBlock && /[\x21-\x7e]$/.test(paragraph.textContent.trimEnd())
          && /^[\x21-\x7e]/.test(block.textContent.trimStart())) {
        paragraph.append(' ');
      }
      const range = document.createRange();
      range.setStart(...from);
      range.setEnd(...to);
      let fragment = range.cloneContents();
      fragment.querySelectorAll('br').forEach(node => node.replaceWith(' '));
      // cloneContents does not include common ancestors. Restore inline
      // formatting even when both boundaries fall inside the same highlight.
      let inline = range.commonAncestorContainer;
      if (inline.nodeType === Node.TEXT_NODE) inline = inline.parentNode;
      for (; inline !== block; inline = inline.parentNode) {
        const wrapper = inline.cloneNode(false);
        wrapper.appendChild(fragment);
        fragment = wrapper;
      }
      paragraph.appendChild(fragment);
      previousBlock = block;
    }
    run[0].block.before(output);
    for (const block of new Set(run.map(unit => unit.block))) block.remove();
  }
  return root.innerHTML;
}

function articleLayoutNoteLocations(root, notes) {
  const locator = buildNoteTextLocator(root);
  const nextByQuote = new Map();
  const positions = new Map();
  for (const note of getNotesWithSelectedText(sortNotesByArticlePosition(notes, root))) {
    const quote = normalizeNoteLocatorText(note.selected_text);
    const match = findNoteLocatorMatchForNote(locator, note, nextByQuote.get(quote) || 0, root);
    if (!match) continue;
    nextByQuote.set(quote, match.endIndex + 1);
    positions.set(note.id, match.startIndex);
  }
  return positions;
}

function openArticleLayoutPreview(tabId, trigger) {
  const tab = tabState.tabs.find(item => item.id === tabId && item.type === TAB_TYPES.ARTICLE);
  const articleId = Number(tab?.data?.articleId);
  if (!articleId || document.querySelector('#article-layout-preview') || _readerFormatSaving) return;
  _hideReaderSelectionMenu();

  const dialog = document.createElement('dialog');
  dialog.id = 'article-layout-preview';
  dialog.className = 'case-timeline-modal article-layout-preview';
  dialog.setAttribute('aria-labelledby', 'article-layout-title');
  dialog.innerHTML = `
    <header class="case-timeline-modal-header">
      <div><h2 id="article-layout-title">AI 排版预览</h2><p></p></div>
    </header>
    <div class="case-timeline-modal-body">
      <p role="status" aria-live="polite"></p>
      <div class="tab-article-body-text" tabindex="0" aria-label="排版后的正文" hidden></div>
    </div>
    <footer class="case-timeline-modal-footer">
      <button class="btn-secondary" type="button" data-cancel>取消</button>
      <button class="btn-secondary" type="button" data-retry disabled>重新排版</button>
      <button class="btn-primary" type="button" data-apply disabled>确认替换正文格式</button>
    </footer>`;
  document.body.appendChild(dialog);
  const status = dialog.querySelector('[role="status"]');
  const preview = dialog.querySelector('[aria-label="排版后的正文"]');
  const cancel = dialog.querySelector('[data-cancel]');
  const retry = dialog.querySelector('[data-retry]');
  const apply = dialog.querySelector('[data-apply]');
  let candidate;
  let saving = false;

  function checkNotes(original, rendered, notes) {
    const before = articleLayoutNoteLocations(original, notes);
    const after = articleLayoutNoteLocations(rendered, notes);
    if ([...before].some(([id, position]) => after.get(id) !== position)) {
      throw new Error('这份排版会改变已有笔记的位置，请重新排版');
    }
  }

  async function generate(isRetry) {
    candidate = null;
    retry.disabled = apply.disabled = true;
    preview.hidden = true;
    preview.replaceChildren();
    status.textContent = 'AI 正在分析正文结构…';
    try {
      const article = await apiFetch(`/api/articles/${articleId}`);
      if (!dialog.open) return;
      dialog.querySelector('header p').textContent = article.title || '';
      const base = article.content || '';
      const source = document.createElement('div');
      source.innerHTML = sanitizeBodyHtml(articleBodyBaseHtml(base, true));
      const separatedExtras = prepareArticleLayoutSource(source, article.source_type === 'url');
      const runs = collectArticleLayoutRuns(source).map(run => run.map(unit => unit.text));
      if (!runs.length) throw new Error('这篇文章没有可重新排版的文字段落');
      const { groups } = await apiFetch(`/api/articles/${articleId}/layout/preview`, {
        ...relationApiOptions({ runs, retry: isRetry }), timeoutMs: 120000,
      });
      if (!dialog.open) return;
      const content = sanitizeBodyHtml(applyArticleLayout(source, groups));
      const original = document.createElement('div');
      original.innerHTML = renderBodyContent(base, article.source_type === 'url');
      const rendered = document.createElement('div');
      rendered.innerHTML = renderBodyContent(content);
      if (normalizeNoteLocatorText(original.textContent) !== normalizeNoteLocatorText(rendered.textContent)
          || normalizeNoteLocatorText(source.textContent) !== normalizeNoteLocatorText(rendered.textContent)) {
        throw new Error('无法确认这份排版完整保留了原文');
      }
      const notes = await apiFetch(`/api/notes/${articleId}`);
      if (!dialog.open) return;
      checkNotes(original, rendered, notes);
      candidate = { base, content, original };
      applyArticleNoteAnchors(rendered, sortNotesByArticlePosition(notes, rendered));
      preview.innerHTML = rendered.innerHTML;
      // Preview marks are visual only. The live reader rebinds them on save.
      preview.querySelectorAll('[data-note-id]').forEach(node => {
        node.removeAttribute('role');
        node.removeAttribute('tabindex');
      });
      preview.querySelectorAll('a').forEach(link => link.removeAttribute('href'));
      preview.hidden = false;
      status.textContent = separatedExtras
        ? '已单独标出网页附带内容。请核对后确认，原文字、笔记和高亮均保留。'
        : '请核对段落和标题。确认后应用此格式，保留原文字、笔记和高亮。';
      apply.disabled = false;
    } catch (error) {
      status.textContent = error.name === 'AbortError' ? '排版超时，请重试' : error.message || '排版失败，请重试';
    } finally {
      retry.disabled = false;
    }
  }

  apply.onclick = async () => {
    if (!candidate || saving || _readerFormatSaving) return;
    saving = true;
    _readerFormatSaving = true;
    cancel.disabled = retry.disabled = apply.disabled = true;
    status.textContent = '正在保存排版…';
    let saved;
    try {
      const notes = await apiFetch(`/api/notes/${articleId}`);
      const cleanPreview = document.createElement('div');
      cleanPreview.innerHTML = renderBodyContent(candidate.content);
      checkNotes(candidate.original, cleanPreview, notes);
      saved = await apiFetch(`/api/articles/${articleId}/content`, {
        ...relationApiOptions({ content: candidate.content, base_content: candidate.base }), method: 'PUT', timeoutMs: 45000,
      });
      _syncReaderArticleContent(articleId, saved.content);
      _readerFormatHistory.delete(articleId);
      _readerSelectionContext = null;
      const root = $(`tab-detail-body-${tabId}`);
      if (root) {
        const result = renderBodyContentWithToc(saved.content);
        root.innerHTML = result.html;
        refreshTabSidebarToc(tabId, result.toc);
        await loadNotesForTab(tabId, articleId);
        if ($(`tab-detail-search-input-${tabId}`)?.value) onTabDetailSearchInput(tabId);
      }
      dialog.close();
      showToast('已替换正文格式');
    } catch (error) {
      if (saved) {
        dialog.close();
        showToast('排版已保存，请重新打开文章查看', 'warning');
      } else {
        status.textContent = error.message || '保存失败，请重试';
        apply.disabled = error.status === 409;
      }
    } finally {
      saving = false;
      _readerFormatSaving = false;
      cancel.disabled = retry.disabled = false;
    }
  };
  retry.onclick = () => generate(true);
  cancel.onclick = () => dialog.close();
  dialog.addEventListener('cancel', event => { if (saving) event.preventDefault(); });
  dialog.addEventListener('close', () => { dialog.remove(); trigger?.focus(); }, { once: true });
  dialog.showModal();
  generate(false);
}

// 标签页正文编辑
async function openEditBodyModalInTab(tabId) {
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
      alert('正文加载失败：' + (error.message || '请稍后重试'));
      return;
    }
    const currentTab = tabState.tabs.find(item => item.id === tabId);
    if (!currentTab || Number(currentTab.data?.articleId || 0) !== articleId) return;
    currentTab.data = { ...(currentTab.data || {}), article };
  }

  const returnContext = _createBodyEditorReturnContext('tab', tabId, articleId);
  enableEditBody(article, returnContext);
}

// 标签页文章搜索状态
const tabDetailSearch = {};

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
    parent.replaceChild(document.createTextNode(mark.textContent || ''), mark);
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
      if (parent.closest('script,style,textarea,input,button,mark.detail-search-mark,.pdf-source-text,.pdf-page-note-btn,.pdf-page-note-badge')) {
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

  const haystack = visibleText.toLocaleLowerCase();
  const needle = String(keyword).toLocaleLowerCase();
  if (!needle) return [];

  const logicalMatches = [];
  let position = haystack.indexOf(needle);
  while (position !== -1) {
    logicalMatches.push({
      start: position,
      end: position + keyword.length,
      before: visibleText.slice(Math.max(0, position - 35), position),
      after: visibleText.slice(position + keyword.length, position + keyword.length + 35),
      marks: [],
    });
    position = haystack.indexOf(needle, position + Math.max(keyword.length, 1));
  }
  if (!logicalMatches.length) return [];

  // 将每个“可见文本流”命中区间映射回一个或多个真实 Text 节点。
  for (let matchIndex = 0; matchIndex < logicalMatches.length; matchIndex++) {
    const match = logicalMatches[matchIndex];
    for (const entry of nodes) {
      if (entry.end <= match.start || entry.start >= match.end) continue;
      entry.spans.push({
        start: Math.max(match.start, entry.start) - entry.start,
        end: Math.min(match.end, entry.end) - entry.start,
        matchIndex,
      });
    }
  }

  // 每个文本节点只重建一次，避免修改 DOM 后令其余区间失效。
  for (const entry of nodes) {
    if (!entry.spans.length || !entry.node.parentNode) continue;
    const text = entry.node.nodeValue;
    const fragment = document.createDocumentFragment();
    let cursor = 0;
    entry.spans.sort((a, b) => a.start - b.start);
    for (const span of entry.spans) {
      if (span.start > cursor) fragment.appendChild(document.createTextNode(text.slice(cursor, span.start)));
      const mark = document.createElement('mark');
      mark.className = 'detail-search-mark';
      mark.textContent = text.slice(span.start, span.end);
      logicalMatches[span.matchIndex].marks.push(mark);
      fragment.appendChild(mark);
      cursor = span.end;
    }
    if (cursor < text.length) fragment.appendChild(document.createTextNode(text.slice(cursor)));
    entry.node.parentNode.replaceChild(fragment, entry.node);
  }

  return logicalMatches.map(match => {
    const representative = match.marks[0];
    if (representative) {
      representative._searchCtx = {
        before: match.before,
        after: match.after,
        section: sectionName,
      };
      representative._searchParts = match.marks;
    }
    return representative;
  }).filter(Boolean);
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
  const dropdown = document.getElementById(`tab-detail-search-dropdown-${tabId}`);
  const search = tabDetailSearch[tabId] || { matches: [] };
  const count = search.matches.length;
  const maxCount = Math.min(count, 50);

  if (e.key === 'Enter') {
    e.preventDefault();
    if (dropdown && dropdown.style.display !== 'none' && count > 0) {
      const active = search.activeDropdownItem >= 0 ? search.activeDropdownItem : 0;
      jumpToTabDetailDropdownItem(tabId, active);
    } else {
      tabDetailSearch[tabId] = tabDetailSearch[tabId] || { current: 0, matches: [], activeDropdownItem: -1 };
      tabDetailSearch[tabId].current = (tabDetailSearch[tabId].current + 1) % (count || 1);
      scrollToTabDetailMatch(tabId);
    }
  } else if (e.key === 'ArrowDown') {
    e.preventDefault();
    if (dropdown && count > 0) {
      dropdown.style.display = 'block';
      search.activeDropdownItem = Math.min((search.activeDropdownItem || -1) + 1, maxCount - 1);
      tabDetailSearch[tabId].activeDropdownItem = search.activeDropdownItem;
      updateTabDetailDropdownHighlight(tabId);
    }
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    if (dropdown && dropdown.style.display !== 'none') {
      search.activeDropdownItem = Math.max((search.activeDropdownItem || 0) - 1, 0);
      tabDetailSearch[tabId].activeDropdownItem = search.activeDropdownItem;
      updateTabDetailDropdownHighlight(tabId);
    }
  } else if (e.key === 'Escape') {
    clearTabDetailSearch(tabId);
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
function applyTabDetailSearch(tabId, keyword) {
  try {
  const bodyEl = document.getElementById(`tab-detail-body-${tabId}`);
  if (!bodyEl) return;
  
  // 清除之前的高亮
  unwrapDetailSearchMarks(bodyEl);
  
  const dropdown = document.getElementById(`tab-detail-search-dropdown-${tabId}`);
  if (dropdown) dropdown.style.display = 'none';
  tabDetailSearch[tabId] = { matches: [], current: -1, activeDropdownItem: -1 };

  if (!keyword) return;
  
  const matches = highlightVisibleText(bodyEl, keyword, '正文');
  
  tabDetailSearch[tabId] = { matches, current: -1, activeDropdownItem: -1 };
  if (matches.length > 0) {
    tabDetailSearch[tabId].current = 0;
    matches[0].classList.add('scroll-anchor');
    matches[0].scrollIntoView({ behavior: 'smooth', block: 'center' });
    // 渲染下拉列表
    renderTabDetailSearchDropdown(tabId, keyword, Math.min(matches.length, 50));
    if (dropdown) dropdown.style.display = 'block';
  } else if (dropdown) {
    dropdown.innerHTML = '<div class="detail-search-dropdown-empty">未找到匹配内容</div>';
    dropdown.style.display = 'block';
  }
  } catch(e) { console.error('[TabSearch]', e); }
}

/* 渲染标签页搜索结果下拉列表 */
function renderTabDetailSearchDropdown(tabId, keyword, maxCount) {
  const dropdown = document.getElementById(`tab-detail-search-dropdown-${tabId}`);
  if (!dropdown) return;
  const search = tabDetailSearch[tabId] || { matches: [] };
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
        `<span class="result-context">${beforeEsc}<mark>${termEsc}</mark>${afterEsc}</span>` +
        `<span class="result-section">${escapeHtml(ctx.section)}</span>` +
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
  const search = tabDetailSearch[tabId];
  if (search) {
    search.activeDropdownItem = idx;
    updateTabDetailDropdownHighlight(tabId);
  }
}

function updateTabDetailDropdownHighlight(tabId) {
  const dropdown = document.getElementById(`tab-detail-search-dropdown-${tabId}`);
  if (!dropdown) return;
  const search = tabDetailSearch[tabId];
  if (!search) return;
  dropdown.querySelectorAll('.detail-search-dropdown-item').forEach((item, i) => {
    item.classList.toggle('active', i === search.activeDropdownItem);
    if (i === search.activeDropdownItem) {
      item.scrollIntoView({ block: 'nearest' });
    }
  });
}

function jumpToTabDetailDropdownItem(tabId, idx) {
  const dropdown = document.getElementById(`tab-detail-search-dropdown-${tabId}`);
  if (dropdown) dropdown.style.display = 'none';
  const search = tabDetailSearch[tabId];
  if (!search) return;
  search.current = idx;
  search.activeDropdownItem = idx;
  if (search.matches[idx]) {
    search.matches.forEach(m => m.classList.remove('scroll-anchor'));
    search.matches[idx].classList.add('scroll-anchor');
    search.matches[idx].scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
  updateTabDetailDropdownHighlight(tabId);
}

/**
 * 滚动到当前匹配项
 */
function scrollToTabDetailMatch(tabId) {
  const search = tabDetailSearch[tabId];
  if (!search || search.current < 0 || !search.matches[search.current]) return;
  search.matches.forEach(m => m.classList.remove('scroll-anchor'));
  search.matches[search.current].classList.add('scroll-anchor');
  search.matches[search.current].scrollIntoView({ behavior: 'smooth', block: 'center' });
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
    const selectedText = selection.toString().trim();
    const noteInput = $(`tab-note-input-${tabId}`);
    if (selectedText) {
      // 保存选中文本到 state
      state.noteSelectedText = selectedText;
      state.noteSelectedTextsByTab.set(tabId, selectedText);
      state.noteSelectionAnchorsByTab.set(tabId, captureNoteSelectionAnchor(bodyEl, selection));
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
