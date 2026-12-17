
/* ─────────────────────────────────────────────
   统计页面 postMessage 监听（接收 iframe 内嵌页面的点击事件）
───────────────────────────────────────────── */
window.addEventListener('message', function(event) {
  const data = event.data;
  if (!data || !data.type) return;

  if (event.origin === location.origin && data.type === 'scannerInboxAsk') {
    const incomingFiles = {type: 'local_attachments', sessionId: data.sessionId, files: Array.isArray(data.files) ? data.files : []};
    if (askContext?.caseHub) {
      askContext = incomingFiles;
      askSourceMode = 'local_only';
    } else if (!applyAskFilesContext(incomingFiles)) askContext = incomingFiles;
    syncAskSourceModeFromSources();
    openAskPanel();
    startFreshAskConversation();
    _updateAskContextBar(); updateAskSourceModeUI(); renderAskSelectedFiles(); renderAskHistory();
    showToast(`已将 ${askCurrentFilesContext()?.files?.length || 0} 个扫描件交给 AI 增强`, 'success');
    return;
  }
  
  if (data.type === 'filter') {
    // 统计页面的筛选请求
    const view = data.view;
    if (view === 'all' || view === 'url' || view === 'file' || view === 'notes') {
      // 关闭统计标签页，切换到主标签页并筛选
      closeStatsAndFilter(view);
    }
  } else if (data.type === 'filterByDomain') {
    // 按领域筛选
    closeStatsAndFilterByDomain(data.domain);
  } else if (data.type === 'filterByAuthor') {
    // 按作者筛选
    closeStatsAndFilterByAuthor(data.author);
  } else if (data.type === 'openArticle') {
    if (data.source === 'recommendations') {
      openArticleInTab(data.id, data.title || '文章详情');
      return;
    }
    // 打开指定文章
    closeStatsAndOpenArticle(data.id);
  } else if (data.type === 'recommendationAskArticle') {
    askContext = { type: 'article', id: data.id, title: data.title || '当前文章' };
    openAskPanel();
  } else if (data.type === 'recommendationSetStatus') {
    setArticleStatus(data.id, data.status || 'reading');
    if (homeRecommendationItems.some(item => item.id === data.id)) renderHomeRecommendations();
    showToast(data.status === 'done' ? '已整理' : '已加入待读');
  } else if (data.type === 'recommendationsUpdated') {
    loadHomeRecommendations(0);
  } else if (data.type === 'openCourtOnline') {
    openCourtOnlineService(0, { kind: data.kind || '', query: data.query || '' });
  }
});

/**
 * 关闭统计标签页并按来源筛选
 */
function closeStatsAndFilter(view) {
  // 1. 找到并关闭统计标签页
  const kbStatsTab = tabState.tabs.find(t => t.type === TAB_TYPES.KB_STATS);
  if (view === 'notes') {
    openMyNotesTab({ query: '' });
    if (kbStatsTab) closeTab(kbStatsTab.id);
    return;
  }
  if (kbStatsTab) {
    closeTab(kbStatsTab.id);
  }
  
  // 2. 切换到主标签页
  switchTab('main');
  
  // 3. 延迟执行筛选，确保视图已切换
  setTimeout(() => {
    if (view === 'all') {
      switchView(view);
    } else {
      switchView('list');
      filterBySource(view);
    }
    const labels = { all: '全部知识', url: '网页来源', file: '本地文档' };
    showToast(`已切换到：${labels[view] || '知识列表'}`);
  }, 100);
}

/**
 * 关闭统计标签页并按领域筛选
 */
function closeStatsAndFilterByDomain(domain) {
  // 1. 找到并关闭统计标签页
  const kbStatsTab = tabState.tabs.find(t => t.type === TAB_TYPES.KB_STATS);
  if (kbStatsTab) {
    closeTab(kbStatsTab.id);
  }
  
  // 2. 切换到主标签页
  switchTab('main');
  
  // 3. 延迟执行筛选
  setTimeout(() => {
    switchView('list');
    filterByDomain(domain);
    showToast(`已按领域筛选：${domain}`);
  }, 100);
}

/**
 * 关闭统计标签页并按作者筛选
 */
function closeStatsAndFilterByAuthor(author) {
  const kbStatsTab = tabState.tabs.find(t => t.type === TAB_TYPES.KB_STATS);
  if (kbStatsTab) {
    closeTab(kbStatsTab.id);
  }

  switchTab('main');

  setTimeout(() => {
    filterByAuthor(author);
    showToast(`已按作者筛选：${author}`);
  }, 100);
}

/**
 * 关闭统计标签页并打开文章
 */
function closeStatsAndOpenArticle(articleId) {
  // 1. 找到并关闭统计标签页
  const kbStatsTab = tabState.tabs.find(t => t.type === TAB_TYPES.KB_STATS);
  if (kbStatsTab) {
    closeTab(kbStatsTab.id);
  }
  
  // 2. 切换到主标签页并延迟打开文章
  setTimeout(() => {
    openArticleInTab(articleId, '文章详情');
  }, 100);
}

/**
 * 按来源类型筛选（url/file）
 */
function filterBySource(view) {
  // 清除其他筛选条件
  state.q = '';
  state.domain = '';
  state.author = '';
  state.customTag = '';
  state.currentTagGroupId = null;
  state.customCategoryTags = [];
  
  // 设置来源筛选
  if (view === 'url' || view === 'file') {
    state.view = view;
  } else {
    state.view = 'list';
  }
  
  state.page = 1;
  loadArticles();
}

/**
 * 按领域筛选
 */
function filterByDomain(domain) {
  // 清除其他筛选条件
  state.q = '';
  state.author = '';
  state.customTag = '';
  state.currentTagGroupId = null;
  state.customCategoryTags = [];
  state.view = 'list';
  
  // 设置领域筛选
  state.domain = domain;
  state.page = 1;
  loadArticles();
}

/**
 * 按作者筛选
 */
function filterByAuthor(author) {
  state.q = '';
  state.domain = null;
  state.subcategoryId = null;
  state.customTag = null;
  state.currentTagGroupId = null;
  state.customCategory = null;
  state.customCategoryTags = null;
  state.view = 'all';
  state.author = author || '';
  state.page = 1;

  document.querySelectorAll('.nav-item').forEach(e => e.classList.remove('active'));
  document.querySelectorAll('#domain-list .domain-item').forEach(e => e.classList.remove('active'));
  document.querySelectorAll('#tag-groups-container .tag-group-item').forEach(e => e.classList.remove('active'));
  document.querySelectorAll('#author-list .domain-item').forEach(e => {
    const text = e.textContent.trim();
    e.classList.toggle('active', !!author && (text === author || text.includes(author)));
  });

  const title = author ? `作者：${author}` : '全部知识';
  $('page-title').textContent = title;
  loadArticles();
}

/* ─────────────────────────────────────────────
   工具函数
───────────────────────────────────────────── */
const $ = id => document.getElementById(id);

function formatDate(iso) {
  const d = new Date(iso);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${dd}`;
}

function escapeHtml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

const FINDER_TAG_COLORS = new Set(['red', 'orange', 'blue', 'yellow', 'green', 'purple', 'gray']);

function renderFinderTagDots(tags) {
  const list = Array.isArray(tags)
    ? tags.map(tag => ({ color: String(tag?.color || ''), name: String(tag?.name || '') }))
      .filter(tag => FINDER_TAG_COLORS.has(tag.color))
    : [];
  if (!list.length) return '';
  const label = list.map(tag => tag.name).filter(Boolean).join('、');
  const accessible = label ? ` title="访达标签：${escapeHtml(label)}" aria-label="访达标签：${escapeHtml(label)}"` : '';
  return `<span class="finder-tags"${accessible}>${list.map(tag => `<span class="finder-tag-dot ${tag.color}" aria-hidden="true"></span>`).join('')}</span>`;
}

const FINDER_FOLDER_ICON_COLORS = {
  red: '#ff3b30', orange: '#ff9500', blue: '#0a84ff', yellow: '#ffcc00',
  green: '#34c759', purple: '#af52de', gray: '#8e8e93',
};

function renderFinderFolderIcon(tags) {
  const color = Array.isArray(tags)
    ? tags.map(tag => FINDER_FOLDER_ICON_COLORS[String(tag?.color || '')]).find(Boolean)
    : '';
  const fill = color || '#52a9ff';
  return `<svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M1.5 4A1.5 1.5 0 0 1 3 2.5h3.1c.4 0 .78.16 1.06.44L8.2 4H13a1.5 1.5 0 0 1 1.5 1.5v6A1.5 1.5 0 0 1 13 13H3a1.5 1.5 0 0 1-1.5-1.5z" fill="${fill}" stroke="${fill}" stroke-width="1.3" stroke-linejoin="round"/><path d="M2 5.4h12" stroke="#fff" stroke-opacity=".48" stroke-width=".8"/></svg>`;
}


function truncate(str, len) {
  if (!str) return '';
  return str.length > len ? str.slice(0, len) + '…' : str;
}

/**
 * 将图片URL转换为代理URL，绕过防盗链
 */
function getProxyImageUrl(url) {
  if (!url) return url;
  let originalUrl = String(url).trim();
  // 历史数据中可能已经保存了一层或多层本地代理地址。先逐层解开，
  // 再按当前规则只包装一次，避免 /proxy/image?url=/proxy/image?...。
  for (let depth = 0; depth < 5; depth += 1) {
    const match = originalUrl.match(/(?:^|\/proxy\/image\?)url=([^&]+)/i);
    if (!match) break;
    try {
      const decoded = decodeURIComponent(match[1]);
      if (!decoded || decoded === originalUrl) break;
      originalUrl = decoded;
    } catch (e) {
      break;
    }
  }
  if (originalUrl.startsWith('data:') || originalUrl.startsWith('blob:')) return originalUrl;
  // 微信图片，使用代理
  if (originalUrl.includes('mmbiz.qpic.cn')) {
    return `${API_BASE}/proxy/image?url=${encodeURIComponent(originalUrl)}`;
  }
  // 今日头条图片，使用代理（带正确Referer）
  if (originalUrl.includes('toutiaoimg.com') || originalUrl.includes('byteimg.com') || originalUrl.includes('p3-sign.toutiaoimg') || originalUrl.includes('p6-sign.toutiaoimg') || originalUrl.includes('p9-sign.toutiaoimg')) {
    return `${API_BASE}/proxy/image?url=${encodeURIComponent(originalUrl)}`;
  }
  if (/^https?:\/\//i.test(originalUrl) && !originalUrl.startsWith(location.origin)) {
    return `${API_BASE}/proxy/image?url=${encodeURIComponent(originalUrl)}`;
  }
  // 其他图片直接返回原URL
  return originalUrl;
}

/**
 * 正文内容渲染函数 —— 统一 HTML 存储格式。
 *
 * 存储格式分三类：
 *  A) 新格式：以 "<" 开头的 HTML 字符串，直接净化后渲染。
 *  B) Markdown：识别常用块级/行内语法，转换并净化后渲染。
 *  C) 旧格式：纯文本（\n 分段，<b>/<i>/<u> 内联标记），自动升级为 HTML。
 *
 * 升级规则（仅旧格式）：
 *  - 双空行分段 → <p>…</p>
 *  - 单行且符合标题特征 → <p class="body-heading"> 或 body-heading-secondary
 *  - [图片: URL] → 图片链接
 *  - <b>/<i>/<u> 行内标记保留
 */
function renderBodyContent(raw, isWebArticle = false) {
  return renderBodyContentWithToc(raw, isWebArticle).html;
}

/**
 * 渲染正文并返回 { html, toc }，toc 供左侧智能目录栏使用。
 * 系统自动生成的目录不会出现在 html 中。
 */
function renderBodyContentWithToc(raw, isWebArticle = false) {
  const template = articleBodyTemplate(raw);
  const toc = prepareArticleTocDom(template.content, isWebArticle);
  return {html: template.innerHTML, toc};
}

// 标签页和弹窗都直接挂载净化后的片段，避免在文章、目录和纸面之间
// 反复将整篇正文转回字符串并重新解析。仅在需要导出时生成 HTML。
function renderStoredArticleBody(article) {
  const template = articleBodyTemplate(article.content);
  const fragment = template.content;
  const toc = prepareArticleTocDom(fragment, article.source_type === 'url');
  if (!/\.pdf$/i.test(article.source_filename || '') || !Number(article.id)) return {fragment, toc};
  fragment.querySelector('.body-empty')?.remove();
  if (fragment.textContent.replace(/[\s\u200b\ufeff]/g, '') ||
      fragment.querySelector('img,table,iframe,video')) return {fragment, toc};
  template.innerHTML = `<section class="article-pdf-recovery" data-pdf-id="${Number(article.id)}">
    <div class="article-pdf-controls"><strong>原始 PDF</strong>
      <button type="button" class="btn-secondary" onclick="loadOriginalPdf(this, 0)">在正文预览</button>
      <button type="button" class="btn-secondary" onclick="openLocalFile(this.dataset.filename)" data-filename="${escapeHtml(article.source_filename)}">打开原文件</button>
      <span class="article-pdf-message" role="status"></span>
    </div><div class="article-pdf-preview"></div>
  </section>`;
  return {fragment: template.content, toc: []};
}

async function loadOriginalPdf(button, offset) {
  const reader = button.closest('.article-pdf-recovery');
  const message = reader.querySelector('.article-pdf-message');
  const url = `/api/articles/${Number(reader.dataset.pdfId)}/pdf-preview`;
  button.disabled = true;
  try {
    const pages = Number(reader.dataset.pages) || Number((await apiFetch(url)).pages);
    const page = Math.max(1, Math.min(pages, Number(reader.dataset.page || 1) + offset));
    reader.dataset.pages = pages;
    reader.dataset.page = page;
    message.textContent = `第 ${page} / ${pages} 页`;
    const preview = reader.querySelector('.article-pdf-preview');
    preview.innerHTML = `<div class="article-pdf-controls">
      <button type="button" class="btn-secondary" onclick="loadOriginalPdf(this, -1)" ${page === 1 ? 'disabled' : ''}>上一页</button>
      <button type="button" class="btn-secondary" onclick="loadOriginalPdf(this, 1)" ${page === pages ? 'disabled' : ''}>下一页</button>
    </div><img alt="PDF 第 ${page} 页" src="${url}?page=${page}">`;
    preview.querySelector('img').onerror = () => { message.textContent = '此页无法预览，请尝试打开原文件。'; };
  } catch (error) {
    message.textContent = error.message || '原始 PDF 暂无法预览';
  } finally {
    button.disabled = false;
  }
}

function articleBodyBaseHtml(raw, keepLineBreaks = false) {
  return articleBodyTemplate(raw, keepLineBreaks).innerHTML;
}

function articleBodyTemplate(raw, keepLineBreaks = false) {
  const source = String(raw);
  const isHtml = /^\s*<(p|div|h[1-6]|ul|ol|blockquote|pre|table|hr|br)\b/i.test(source.trimStart());
  if (raw && (isHtml || isLikelyMarkdown(source))) {
    return sanitizeBodyHtml(isHtml ? source : markdownBodyToHtml(source), {asTemplate:true});
  }
  const template = document.createElement('template');
  template.innerHTML = raw ? legacyTextToHtml(source, keepLineBreaks) : '<p class="body-empty">暂无正文</p>';
  return template;
}
