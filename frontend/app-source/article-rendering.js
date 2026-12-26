
/* ─────────────────────────────────────────────
   「PDF 不解析为文本」：页面图片平铺 + 可选中文字层
───────────────────────────────────────────── */
const _pdfLayerCache = new Map();
let _pdfOverlayResizeBound = false;

const _PDF_TITLE_ABBR = new Set([
  'ppt', 'pptx', 'pdf', 'ai', 'app', 'api', 'web', 'vip', 'okr', 'kpi', 'faq',
  'hr', 'pr', 'ceo', 'cfo', 'cto', 'cio', 'coo', 'cmo', 'gdp', 'ip', 'pc', 'tv',
  '3d', '2d', 'epc', 'ppp', 'bim', 'bt', 'bot', 'tot', 'roi', 'id', 'idc', 'ui',
  'ux', 'oa', 'erp', 'crm', 'saas', 'iso', 'qc', 'qa', 'rd', 'un', 'eu', 'us',
  'uk', 'cn', 'wg', 'sql', 'csv', 'html', 'vpn', 'ipo', 'vr', 'ar', 'mr', 'git',
  'wps', 'no', 'ok', 'vs', 'new', 'top', 'db', 'bi', 'cc', 'kd', 'nb',
  'a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i', 'j', 'k', 'l', 'm', 'n', 'o',
  'p', 'q', 'r', 's', 't', 'u', 'v', 'w', 'x', 'y', 'z',
]);
const _PDF_TITLE_COMMON_WORDS = new Set([
  'about', 'after', 'again', 'against', 'among', 'before', 'between', 'case',
  'cases', 'court', 'courts', 'china', 'chinese', 'construction', 'contract',
  'contracts', 'content', 'contents', 'discussion', 'during', 'executive',
  'financial', 'general', 'having', 'however', 'introduction', 'judicial',
  'justice', 'legal', 'litigation', 'management', 'national', 'people',
  'overview', 'points', 'practice', 'summary', 'training', 'through',
  'within', 'without', 'and', 'for', 'the', 'of', 'in', 'on', 'at', 'to',
  'by', 'or', 'as', 'is', 'are', 'was', 'were', 'be', 'been', 'being', 'have',
  'has', 'had', 'will', 'would', 'could', 'should', 'shall', 'must', 'can',
  'may', 'might', 'not', 'but', 'also', 'then', 'than', 'this', 'that',
  'these', 'those', 'there', 'their', 'they', 'them', 'with', 'from', 'over',
  'under', 'your', 'you', 'our', 'which', 'what', 'when', 'where', 'why',
  'how', 'who', 'whom', 'whose', 'his', 'her', 'its',
]);

/** 识别 PDF 文字层错序产生的乱码标题（中英碎片穿插、随机字母串），与后端规则一致。 */
function pdfTitleIsNoise(title) {
  const raw = String(title || '');
  const compact = raw.replace(/\s+/g, '');
  if (!compact) return false;
  const frags = raw.match(/[A-Za-z]+/g) || [];
  if (!frags.length) return false;
  const cjk = (compact.match(/[\u4e00-\u9fff]/g) || []).length;
  if (cjk === 0) {
    return !frags.some(f => f.length >= 4 && _PDF_TITLE_COMMON_WORDS.has(f.toLowerCase()));
  }
  let score = 0;
  for (const frag of frags) {
    if (_PDF_TITLE_ABBR.has(frag.toLowerCase())) continue;
    score += 4;
  }
  if (frags.length >= 3) score += 2;
  if ((compact.match(/[\u4e00-\u9fff][A-Za-z]|[A-Za-z][\u4e00-\u9fff]/g) || []).length >= 4) score += 2;
  if (compact.length > 30) score += 1;
  if (cjk >= 4) score += 1;
  return score >= 5;
}

/** 为正文中的 PDF 页面图构建透明可选中文字层（文字仅供拖动选中作笔记）。 */
async function enhancePdfPageGalleries(rootEl) {
  if (!rootEl) return;
  const pages = Array.from(rootEl.querySelectorAll('figure.pdf-page'));
  if (!pages.length) return;
  ensurePdfOverlayResizeHandler();
  // 同一次打开文章时，正文与批注共用尚未完成的文字层加载。
  const pending = Promise.all(pages.map(figure => enhancePdfPage(figure)));
  rootEl.pdfLayersReady = pending;
  try {
    await pending;
  } finally {
    if (rootEl.pdfLayersReady === pending) delete rootEl.pdfLayersReady;
  }
}

async function enhancePdfPage(figure) {
  const img = figure.querySelector('img.pdf-page-image');
  if (!img || figure.querySelector('.pdf-page-text-layer')) return;
  const src = img.getAttribute('src') || '';
  if (!/\/api\/article-pdf\//.test(src)) return;
  const pageMatch = src.match(/page-(\d+)\.(?:png|jpe?g)$/);
  const pageNo = pageMatch ? Number(pageMatch[1]) : 0;
  if (pageNo > 0) figure.dataset.pdfPage = String(pageNo);
  appendPdfPageNoteButton(figure, pageNo);
  appendPdfPageNumber(figure, pageNo);
  const wordsUrl = src.replace(/\.(?:png|jpe?g)$/, '.words.json');
  let layer = _pdfLayerCache.get(wordsUrl);
  if (!layer) {
    try {
      const res = await fetch(wordsUrl, { headers: { Accept: 'application/json' } });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      layer = await res.json();
      _pdfLayerCache.set(wordsUrl, layer);
    } catch (e) {
      console.warn('PDF 文字层加载失败:', wordsUrl, e);
      return;
    }
  }
  const words = Array.isArray(layer?.words) ? layer.words : [];
  const overlay = document.createElement('span');
  overlay.className = 'pdf-page-text-layer';
  words.forEach((item, index) => {
    const text = String(item[4] ?? item?.['text'] ?? '');
    if (!text) return;
    const next = words[index + 1];
    const nextText = String(next ? (next[4] ?? next?.['text'] ?? '') : '');
    const needSpace = /[A-Za-z0-9)]$/.test(text) && /^[A-Za-z0-9(]/.test(nextText);
    const span = document.createElement('span');
    span.textContent = text + (needSpace ? ' ' : '');
    span.dataset.pdfWord = JSON.stringify([Number(item[0]), Number(item[1]), Number(item[2]), Number(item[3])]);
    overlay.appendChild(span);
  });
  figure.appendChild(overlay);
  observePdfPageLayout(figure);
  if (img.complete && img.naturalWidth > 0) {
    layoutPdfPageOverlay(figure);
  } else {
    img.addEventListener('load', () => layoutPdfPageOverlay(figure), { once: true });
  }
}

/** 每页右上角悬浮「在此页添加笔记」按钮（悬停页面时出现）。 */
function appendPdfPageNoteButton(figure, pageNo) {
  if (!pageNo || figure.querySelector('.pdf-page-note-btn')) return;
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'pdf-page-note-btn';
  button.title = `在第 ${pageNo} 页添加笔记`;
  button.setAttribute('aria-label', `在第 ${pageNo} 页添加笔记`);
  button.innerHTML =
    '<svg width="13" height="13" viewBox="0 0 14 14" aria-hidden="true">' +
    '<path d="M7 1v12M1 7h12" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>' +
    '<span>笔记</span>';
  button.addEventListener('click', event => {
    event.preventDefault();
    event.stopPropagation();
    startPdfPageNote(figure, pageNo);
  });
  figure.appendChild(button);
}

/** 每页右下角显示小的页码标识。 */
function appendPdfPageNumber(figure, pageNo) {
  if (!pageNo || figure.querySelector('.pdf-page-number')) return;
  const badge = document.createElement('span');
  badge.className = 'pdf-page-number';
  badge.textContent = `第 ${pageNo} 页`;
  badge.setAttribute('aria-hidden', 'true');
  figure.appendChild(badge);
}

/** 解析笔记中的 PDF 页面锚点（selection_anchor = {version:2, pdf_page:N}）。 */
function pdfPageFromNote(note) {
  const anchor = parseNoteSelectionAnchor(note?.selection_anchor);
  const page = Number(anchor?.pdf_page);
  return Number.isInteger(page) && page > 0 ? page : 0;
}

function pdfPageNoteQuoteLabel(note) {
  const page = pdfPageFromNote(note);
  return page > 0 ? `第 ${page} 页` : '';
}

/** 点击「在此页添加笔记」：打开笔记面板并记录待保存的页面锚点。 */
function startPdfPageNote(figure, pageNo) {
  const tabPage = figure.closest('.tab-page');
  if (tabPage && tabPage.id && tabPage.id !== 'main') {
    const tabId = tabPage.id;
    if (!state.pendingPdfPageNoteByTab) state.pendingPdfPageNoteByTab = new Map();
    state.pendingPdfPageNoteByTab.set(tabId, pageNo);
    toggleTabNotesPanel(tabId, true);
    const input = $(`tab-note-input-${tabId}`);
    if (input) {
      input.placeholder = `引用: 第 ${pageNo} 页（PDF 页面笔记）`;
      input.focus();
    }
    showToast(`已定位到第 ${pageNo} 页，输入内容后点击「保存笔记」`);
  } else {
    state.pendingPdfPageNote = pageNo;
    const panel = $('notes-panel');
    if (panel) panel.classList.remove('hidden');
    const input = $('note-input');
    if (input) {
      input.placeholder = `引用: 第 ${pageNo} 页（PDF 页面笔记）`;
      input.focus();
    }
    showToast(`已定位到第 ${pageNo} 页，输入内容后点击「保存笔记」`);
  }
}

/** 滚动到指定 PDF 页面并闪烁提示。 */
function scrollToPdfPageFigure(bodyEl, pageNo) {
  const figure = bodyEl?.querySelector(`figure.pdf-page[data-pdf-page="${pageNo}"]`);
  if (!figure) return null;
  figure.scrollIntoView({ behavior: 'smooth', block: 'start' });
  figure.classList.remove('pdf-page-note-flash');
  void figure.offsetWidth;
  figure.classList.add('pdf-page-note-flash');
  setTimeout(() => figure.classList.remove('pdf-page-note-flash'), 2400);
  return figure;
}

/** 监听每个页面图的尺寸变化（标签页切换显示、侧栏开合、窗口缩放都会触发重新定位）。 */
function observePdfPageLayout(figure) {
  if (typeof ResizeObserver === 'undefined') return;
  try {
    const observer = new ResizeObserver(() => layoutPdfPageOverlay(figure));
    observer.observe(figure);
    figure._pdfResizeObserver = observer;
  } catch (_) { /* 忽略 */ }
}

/** 按图片当前显示尺寸缩放定位文字层（词坐标为全分辨率渲染图像素坐标）。 */
function layoutPdfPageOverlay(figure, attempts = 0) {
  const img = figure.querySelector('img.pdf-page-image');
  const overlay = figure.querySelector('.pdf-page-text-layer');
  if (!img || !overlay) return;
  const naturalWidth = img.naturalWidth || 1;
  const naturalHeight = img.naturalHeight || 1;
  const displayWidth = img.clientWidth || img.getBoundingClientRect().width;
  if (!naturalWidth || !displayWidth) {
    // 标签页尚未显示（display:none 时宽度为 0）：等待布局完成后重试
    if (attempts < 240) {
      requestAnimationFrame(() => layoutPdfPageOverlay(figure, attempts + 1));
    }
    return;
  }
  const scale = displayWidth / naturalWidth;
  const displayHeight = displayWidth * naturalHeight / naturalWidth;
  overlay.style.left = `${img.offsetLeft}px`;
  overlay.style.top = `${img.offsetTop}px`;
  overlay.style.width = `${displayWidth}px`;
  overlay.style.height = `${displayHeight}px`;
  overlay.querySelectorAll('span[data-pdf-word]').forEach(span => {
    let box;
    try { box = JSON.parse(span.dataset.pdfWord); } catch (_) { return; }
    const x0 = Number(box[0]), y0 = Number(box[1]), x1 = Number(box[2]), y1 = Number(box[3]);
    if (!Number.isFinite(x0) || !Number.isFinite(y0)) return;
    // 文字层框与图像墨迹框一一对应：行高框高度即词框高度，保证选中高亮与原文完全重合。
    // 外扩 padding 仅扩大可拖选热区，文字位置用负偏移补偿，不改变视觉对齐。
    const pad = 3;
    const fontSize = Math.max(4, (y1 - y0) * scale);
    span.style.left = `${(x0 * scale - pad).toFixed(1)}px`;
    span.style.top = `${(y0 * scale - pad).toFixed(1)}px`;
    span.style.fontSize = `${fontSize.toFixed(1)}px`;
    span.style.lineHeight = '1';
    span.style.padding = `${pad}px`;
    // 关键对齐：把 span 命中区与选中高亮严格限制在词框内。系统字体宽度与
    // PDF 实际字形不一致时，长句若不限制宽度会溢出词框，选中高亮盖到相邻
    // 文字甚至空白区域，造成“文字层与页面错位”。
    span.style.width = `${Math.max(1, (x1 - x0) * scale).toFixed(1)}px`;
    span.style.height = `${Math.max(1, (y1 - y0) * scale).toFixed(1)}px`;
    span.style.overflow = 'hidden';
  });
  // 词框重新定位后，同步重定位挂在本页文字层上的笔记角标。
  positionPdfTextLayerBadges(overlay);
}

function ensurePdfOverlayResizeHandler() {
  if (_pdfOverlayResizeBound) return;
  _pdfOverlayResizeBound = true;
  window.addEventListener('resize', () => {
    document.querySelectorAll('figure.pdf-page').forEach(layoutPdfPageOverlay);
  });
}

/** 保守识别 Markdown，避免改变历史纯文本文章的既有排版。 */
function isLikelyMarkdown(value) {
  const source = String(value || '').replace(/\r\n?/g, '\n');
  return /^(?: {0,3})(?:#{1,6}\s+|```|~~~|>\s?|[-*+]\s+|\d+[.)]\s+)/m.test(source)
    || /^(?: {0,3})(?:-{3,}|\*{3,}|_{3,})\s*$/m.test(source)
    || /^\s*\|?.+\|.+\n\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/m.test(source)
    || /!?\[[^\]\n]+\]\((?:https?:\/\/|mailto:|\/|#)[^)\s]+(?:\s+['"][^'"]*['"])?\)/i.test(source)
    || /(?:^|[^*])\*\*[^*\n]+\*\*|(?:^|[^_])__[^_\n]+__|~~[^~\n]+~~|`[^`\n]+`/.test(source);
}

function markdownSafeUrl(value, image = false) {
  const url = String(value || '').trim().replace(/^<|>$/g, '');
  if (image) {
    if (/^(?:https?:\/\/|\/|data:image\/(?:png|gif|jpe?g|webp);base64,|blob:)/i.test(url)) return url;
    return '';
  }
  return /^(?:https?:\/\/|mailto:|\/|#)/i.test(url) ? url : '';
}

/** 将 Markdown 行内语法转换为受控 HTML；占位符可避免代码内容被二次解析。 */
function markdownInlineToHtml(value) {
  const tokens = [];
  const stash = html => {
    const index = tokens.push(html) - 1;
    return `\u0000MD${index}\u0000`;
  };
  let source = String(value || '');

  source = source.replace(/`([^`\n]+)`/g, (_, code) => stash(`<code>${escapeHtml(code)}</code>`));
  source = source.replace(/!\[([^\]\n]*)\]\(([^\s)]+)(?:\s+['"]([^'"]*)['"])?\)/g, (_, alt, rawUrl, title) => {
    const safeUrl = markdownSafeUrl(rawUrl, true);
    if (!safeUrl) return escapeHtml(alt);
    const displayUrl = /^https?:\/\//i.test(safeUrl) ? getProxyImageUrl(safeUrl) : safeUrl;
    const titleAttr = title ? ` title="${escapeAttr(title)}"` : '';
    return stash(`<img src="${escapeAttr(displayUrl)}" data-original="${escapeAttr(safeUrl)}" alt="${escapeAttr(alt)}"${titleAttr}>`);
  });
  source = source.replace(/\[([^\]\n]+)\]\(([^\s)]+)(?:\s+['"]([^'"]*)['"])?\)/g, (_, label, rawUrl, title) => {
    const safeUrl = markdownSafeUrl(rawUrl, false);
    if (!safeUrl) return label;
    const external = /^https?:\/\//i.test(safeUrl);
    const titleAttr = title ? ` title="${escapeAttr(title)}"` : '';
    return stash(`<a href="${escapeAttr(safeUrl)}"${external ? ' target="_blank"' : ''} rel="noopener noreferrer"${titleAttr}>${escapeHtml(label)}</a>`);
  });

  source = escapeHtml(source)
    .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
    .replace(/__([^_\n]+)__/g, '<strong>$1</strong>')
    .replace(/~~([^~\n]+)~~/g, '<del>$1</del>')
    .replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>')
    .replace(/(^|[^_])_([^_\n]+)_/g, '$1<em>$2</em>');

  return source.replace(/\u0000MD(\d+)\u0000/g, (_, index) => tokens[Number(index)] || '');
}

function markdownTableCells(line) {
  let value = String(line || '').trim();
  if (value.startsWith('|')) value = value.slice(1);
  if (value.endsWith('|')) value = value.slice(0, -1);
  return value.split(/(?<!\\)\|/).map(cell => cell.trim().replace(/\\\|/g, '|'));
}

function markdownBodyToHtml(markdown) {
  const lines = String(markdown || '').replace(/\r\n?/g, '\n').split('\n');
  const output = [];
  const isFence = line => /^\s*(```|~~~)/.test(line);
  const isTableDivider = line => /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
  const isBlockStart = (line, index) => /^\s*(?:#{1,6}\s+|>|[-*+]\s+|\d+[.)]\s+|```|~~~)/.test(line)
    || /^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)
    || (index + 1 < lines.length && line.includes('|') && isTableDivider(lines[index + 1]));

  for (let i = 0; i < lines.length;) {
    const line = lines[i];
    if (!line.trim()) { i += 1; continue; }

    const fence = line.match(/^\s*(```|~~~)\s*([\w+-]*)\s*$/);
    if (fence) {
      const code = [];
      i += 1;
      while (i < lines.length && !new RegExp(`^\\s*${fence[1]}`).test(lines[i])) code.push(lines[i++]);
      if (i < lines.length) i += 1;
      const language = fence[2] ? ` class="language-${escapeAttr(fence[2])}"` : '';
      output.push(`<pre><code${language}>${escapeHtml(code.join('\n'))}</code></pre>`);
      continue;
    }

    const heading = line.match(/^\s*(#{1,6})\s+(.+?)\s*#*\s*$/);
    if (heading) {
      const level = heading[1].length;
      output.push(`<h${level}>${markdownInlineToHtml(heading[2])}</h${level}>`);
      i += 1;
      continue;
    }
    if (/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      output.push('<hr>');
      i += 1;
      continue;
    }

    if (i + 1 < lines.length && line.includes('|') && isTableDivider(lines[i + 1])) {
      const headers = markdownTableCells(line);
      const alignments = markdownTableCells(lines[i + 1]).map(cell => {
        const left = cell.startsWith(':');
        const right = cell.endsWith(':');
        return left && right ? 'center' : (right ? 'right' : (left ? 'left' : ''));
      });
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) rows.push(markdownTableCells(lines[i++]));
      const cells = (values, tag) => values.map((cell, index) => {
        const align = alignments[index] ? ` style="text-align:${alignments[index]}"` : '';
        return `<${tag}${align}>${markdownInlineToHtml(cell)}</${tag}>`;
      }).join('');
      output.push(`<div class="markdown-table-wrap"><table><thead><tr>${cells(headers, 'th')}</tr></thead><tbody>${rows.map(row => `<tr>${cells(row, 'td')}</tr>`).join('')}</tbody></table></div>`);
      continue;
    }

    if (/^\s*>/.test(line)) {
      const quote = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) quote.push(lines[i++].replace(/^\s*>\s?/, ''));
      output.push(`<blockquote>${markdownBodyToHtml(quote.join('\n'))}</blockquote>`);
      continue;
    }

    const listMatch = line.match(/^\s*([-*+]|\d+[.)])\s+(.+)$/);
    if (listMatch) {
      const ordered = /^\d/.test(listMatch[1]);
      const tag = ordered ? 'ol' : 'ul';
      const items = [];
      while (i < lines.length) {
        const item = lines[i].match(/^\s*([-*+]|\d+[.)])\s+(.+)$/);
        if (!item || /^\d/.test(item[1]) !== ordered) break;
        let content = item[2];
        const task = content.match(/^\[([ xX])\]\s+(.+)$/);
        if (task) content = `<input type="checkbox" disabled${task[1].toLowerCase() === 'x' ? ' checked' : ''}> ${markdownInlineToHtml(task[2])}`;
        else content = markdownInlineToHtml(content);
        // 保留原始编号，供智能目录识别“1.”层级标题。
        const numberAttr = ordered ? ` data-article-list-number="${escapeAttr(item[1].replace(/[.)]$/, ''))}"` : '';
        items.push(`<li${numberAttr}>${content}</li>`);
        i += 1;
      }
      output.push(`<${tag}>${items.join('')}</${tag}>`);
      continue;
    }

    const paragraph = [line.replace(/^\s+/, '')];
    i += 1;
    while (i < lines.length && lines[i].trim() && !isFence(lines[i]) && !isBlockStart(lines[i], i)) paragraph.push(lines[i++].replace(/^\s+/, ''));
    const paragraphHtml = paragraph.map(part => markdownInlineToHtml(part.replace(/\s{2}$/, '')))
      .map((rendered, index) => `${index ? (/\s{2}$/.test(paragraph[index - 1]) ? '<br>' : ' ') : ''}${rendered}`)
      .join('');
    output.push(`<p>${paragraphHtml}</p>`);
  }
  return output.join('\n');
}

/**
 * 将法规正文中的语义目录项与后续同名章节标题建立跳转关系。
 *
 * 同一部法规内可能多次出现“第一章 一般规定”等同名标题，因此按正文
 * 出现顺序依次匹配，而不是只查找第一个同名节点。
 *
 * 返回 { html, toc }：html 为不含“系统自动生成目录”的正文；
 * toc 为侧栏智能目录条目（含原文自带目录与系统生成的目录）。
 */
function webTocKeys(text) {
  const key = normalizeArticleHeadingText(text);
  const unnumbered = key.replace(/^(?:[一二三四五六七八九十]{1,3}[、.．]?|\d{1,3}[.．、)）]|[（(][一二三四五六七八九十\d]{1,3}[）)])/, '');
  return key === unnumbered || !unnumbered ? [key] : [key, unnumbered];
}

function fitWebArticleReaderColumn(article) {
  // Publishers often place the entire article inside one or more wrappers
  // sized for their own page. Leave independent content blocks at source size.
  const media = 'img,hr,table,figure';
  let container = article;
  while (true) {
    const content = [...container.childNodes].filter(node =>
      /[^\s\u200b-\u200d\ufeff]/.test(node.textContent || '')
      || (node.nodeType === Node.ELEMENT_NODE && (node.matches(media) || node.querySelector(media))));
    const wrapper = content[0];
    if (content.length !== 1 || wrapper.nodeType !== Node.ELEMENT_NODE
        || !wrapper.matches('div.body-web-block:not(.body-web-toc,.body-web-table)')) return;
    if (wrapper.style.width || wrapper.style.maxWidth) wrapper.classList.add('body-web-reader-column');
    container = wrapper;
  }
}

function restoreLegacyWebScrollPanels(article) {
  const cueText = /^(?:上下|向上|向下)滑动(?:查看|阅读)更多[。！!…]*$/;
  const compactText = node => node.textContent.replace(/[\s\u200b-\u200d\ufeff]/g, '');
  const contentMarker = 'a,img,table,figure,pre,[data-web-anchor]';
  const wrapper = 'div.body-web-block:not(.body-web-table,.body-web-toc),p';
  const fixedSize = /^(?:\d+(?:\.\d+)?)(?:px|em|rem|ch|pt|%)$/;

  // Older imports lost overflow-y in sanitization, but kept the panel's
  // height. A standalone cue after the panel identifies the legacy layout.
  for (const paragraph of article.querySelectorAll('p,h1,h2,h3,h4,h5,h6')) {
    const text = compactText(paragraph);
    if (!cueText.test(text)) continue;
    for (let cue = paragraph; cue !== article && compactText(cue) === text; cue = cue.parentElement) {
      if (cue.matches(contentMarker) || cue.querySelector(contentMarker)) break;
      const preceding = cue.previousElementSibling;
      if (!preceding?.matches(wrapper) || compactText(preceding).length < 40) continue;

      const constrained = [];
      for (let panel = preceding; panel?.matches(wrapper);) {
        if ([panel.style.height, panel.style.maxHeight].some(size => fixedSize.test(size) && parseFloat(size) > 0)) {
          constrained.push(panel);
        }
        const content = [...panel.children].filter(child => compactText(child)
          || child.matches(contentMarker) || child.querySelector(contentMarker));
        // Follow layout-only wrappers. A fixed size on an independent child
        // such as a nearby table, image or badge belongs to that child.
        panel = content.length === 1 && compactText(panel) === compactText(content[0]) ? content[0] : null;
      }
      if (!constrained.length) continue;
      constrained.forEach(panel => panel.classList.add('body-web-legacy-scroll'));
      // Retain historical characters for saved notes and citation offsets.
      cue.classList.add('body-web-legacy-scroll-cue');
      break;
    }
  }
}

function restoreWebScrollHeadingColors(article) {
  const hasBackground = node => Boolean(node.style.backgroundImage && node.style.backgroundImage !== 'none')
    || Boolean(node.style.backgroundColor && !/^(?:transparent|rgba\(\d+, \d+, \d+, 0\))$/.test(node.style.backgroundColor));
  for (const panel of article.querySelectorAll('.body-web-expanded-scroll,.body-web-legacy-scroll')) {
    for (const heading of panel.querySelectorAll('h1,h2,h3,h4,h5,h6')) {
      const inline = [heading, ...heading.querySelectorAll('[style]')];
      const ancestors = [];
      for (let node = heading.parentElement; node; node = node.parentElement) {
        ancestors.push(node);
        if (node === article) break;
      }
      if ([...inline, ...ancestors].some(hasBackground)) continue;
      // Some imported badges lost their decorative background. Recover the
      // foreground only on the heading and its own wrappers.
      const text = heading.textContent.trim();
      for (const node of [...inline, ...ancestors.filter(node => node.textContent.trim() === text)]) {
        if (/^(?:white|rgb\(255, 255, 255\))$/.test(node.style.color)) node.classList.add('body-web-scroll-heading-color');
      }
    }
  }
}

// 限于阅读目录和编辑大纲。正文、段号和来源锚点均保留。
function isWebOutlineNoise(value) {
  if (value.length > 180) return false;
  const text = value.replace(/[\s\u200b-\u200d\ufeff]/g, '');
  return /^(?:(?:来源|文章来源|稿源|转自|转载自|源|作者|编辑|责任编辑|审核|审校|校对|责编|初审|复审|终审|排版)[:：]|[【\[]?(?:[一二终初]审|再审|执行|原审)?案号[】\]：:]|点击.{0,20}关注(?:我们|公众号)?$|(?:长按|扫码|扫描二维码).{0,20}关注|(?:欢迎关注|往期推荐|相关推荐|阅读原文|版权声明|投稿方式|作者简介)$)/.test(text);
}

// 旧版导入把文末推广也标成标题。仅在正文后半段且有明确推广提示时截断候选范围。
function webOutlineBlocks(blocks) {
  for (let i = Math.floor(blocks.length / 2); i < blocks.length; i++) {
    const node = blocks[i];
    const text = node.textContent.trim();
    if (text.length >= 55) continue;
    // 原生列表不会成为目录候选，但其中的宣传语仍可用来辨别前一个栏目。
    if (/^(?:[👇🏻\s]*点击(?:下方|上方)卡片[，, ]*(?:了解详情|报名)|往期推荐|新书推荐[:：])/.test(text)
        || (/^建议您[:：]$/.test(text) && [node.nextElementSibling, blocks[i + 1]].some(n =>
          n && /收藏[+、与和 ]?转发|转发.{0,10}(?:本文|朋友)|关注(?:本|我|「|公众号)/.test(n.textContent)))) {
      return blocks.slice(0, i);
    }
  }
  return blocks;
}

function webCaseTocEntries(rows) {
  const bracketedCaseTitle = /^【案例[一二三四五六七八九十百零〇两\d]{1,6}】\s*\S/;
  const numbered = /^(?:案例[一二三四五六七八九十百零〇两\d]{1,6}[、：:]|[一二三四五六七八九十百零〇两]{1,6}[、．.]|\d{1,3}[、．.](?!\d))/;
  const caseEnd = /(?:案|案例|纠纷|争议)$/;
  const caseSection = /^[【\[（(]?(?:基本案情|案情简介|裁判要旨|裁判结果|裁判理由|典型意义)[】\]）)]?[：:]?$/;
  const candidates = [];
  rows.forEach(({node, text}, index) => {
    if (text.length > 180 || /[。；]/.test(text)) return;
    if (bracketedCaseTitle.test(text)) {
      candidates.push({node, text, index, end: index, level: 1});
      return;
    }
    if (!numbered.test(text) || /[！？]/.test(text)) return;
    if (node.tagName === 'P' && node.style.textAlign !== 'center'
        && !node.querySelector('strong,b') && !(parseFloat(node.style.fontSize) >= 18)) return;
    let end = index;
    const next = rows[index + 1];
    if (!caseEnd.test(text) && next && node.nextElementSibling === next.node
        && next.node.tagName === node.tagName && next.node.style.fontSize === node.style.fontSize
        && next.node.style.textAlign === node.style.textAlign && (node.tagName !== 'P' || node.style.fontSize)
        && next.text.length <= 45 && !numbered.test(next.text) && !/[。；！？]/.test(next.text)
        && caseEnd.test(next.text)) {
      text += next.text;
      end += 1;
    }
    if (caseEnd.test(text)) candidates.push({node, text, index, end, level: 1});
  });
  // The repeating case sections distinguish a compilation from an article
  // that merely cites several numbered cases. Keep its sidebar at case level.
  const cases = candidates.filter(({end}, i) =>
    rows.slice(end + 1, Math.min(end + 17, candidates[i + 1]?.index ?? rows.length))
      .some(({text}) => caseSection.test(normalizeArticleHeadingText(text))));
  return cases.length >= 2 ? cases : [];
}

// 一些导入页以空行或成排的空装饰框开头。仅收起正文前的空节点，遇到
// 文字、图片、分隔线或来源锚点即停止。正文段号和原始 HTML 不随显示改变。
function compactWebArticleLead(article) {
  const boxes = [];
  const walker = document.createTreeWalker(article, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (n.nodeType === Node.TEXT_NODE) {
      if (n.data.trim()) break;
      continue;
    }
    if (n.matches('img,hr,figure,table,input,a,pre,[data-web-anchor]')) break;
    if (n.tagName !== 'P' || n.textContent.trim() || n.querySelector('img,hr,input,a,[data-web-anchor]')) continue;
    const style = n.style;
    if (!n.childElementCount && style.display === 'inline-block'
        && parseFloat(style.width) <= 32 && parseFloat(style.height) <= 32) boxes.push(n);
    else if (n.querySelector('br') && !/background|border|height:.*px|padding/i.test(style.cssText)) n.dataset.readerSpacer = '';
  }
  if (boxes.length >= 3) boxes.forEach(box => { box.dataset.readerSpacer = ''; });
}

// 公众号常用一个 p 加几十个 br 表示整篇文章。只按真实换行取完整的一行，
// 不能把句中加粗、表格文字或跨行的长段落误当作标题。
function webParagraphHeadings(node, text, decorate, lineLevels = null) {
  const headings = [];
  const multiline = node.querySelector('br');
  if (!multiline && text.length > 80) return headings;
  const walker = document.createTreeWalker(node, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
  const limit = lineLevels ? 180 : 100;
  let parts = [], length = 0, afterHeading = false, line = 0;
  function flush() {
    const level = lineLevels?.get(line++);
    if ((lineLevels && !level) || !parts.length || length > limit) return;
    const title = parts.map(t => t.data).join('').replace(/[\u200b-\u200d\ufeff]/g, '').replace(/\s+/g, ' ').trim();
    if (!title || (!level && (title.length > 80 || /[。；;]/.test(title) || isWebOutlineNoise(title)))) return;
    const label = /^(?:【[^】]{1,12}】|\[[^\]]{1,12}\]|[\u4e00-\u9fff]{2,10})[:：]?$/.test(title)
      && classifyArticleBlockText(title) === 'body-label-heading';
    const numbered = /^[一二三四五六七八九十百千零〇两]{1,3}[、.．]\s*\S/.test(title)
      && isMajorNumberedArticleHeading(title.replace(/[？?]$/, ''));
    const minor = /^[（(][一二三四五六七八九十百千零〇两]{1,3}[）)]\s*\S/.test(title);
    const structured = /^第[一二三四五六七八九十百千零〇两\d]+(?:分编|编|章|节|部分)/.test(title) && !/[，,！？?!]/.test(title);
    // 独立的字号、字重可以分别设在祖先和子元素上。每个片段都须满足，
    // 避免把加粗的导语连同后面的普通文字带进目录。
    if (!level && !label && !(numbered && !/[？?]$/.test(title)) && !structured && !parts.every(part => {
      let bold, size;
      for (let el = part.parentElement; el; el = el.parentElement) {
        const weight = el.style.fontWeight;
        if (bold == null && (weight || el.matches('strong,b'))) bold = !weight || weight === 'bold' || Number(weight) >= 600;
        if (size == null && el.style.fontSize) size = el.style.fontSize.endsWith('px') ? parseFloat(el.style.fontSize) : 0;
        if (el === node || (bold != null && size != null)) break;
      }
      return bold && (numbered || minor || size >= 18);
    })) return;
    let target = node;
    if (multiline) {
      target = parts[0].parentElement;
      if (target === node || target.querySelector('br')) {
        // 编辑器直接按文本定位，不能往 contenteditable 中写入阅读锚点。
        target = parts[0];
        if (decorate) {
          target = document.createElement('span');
          target.dataset.readerLineAnchor = '';
          parts[0].before(target);
          target.appendChild(parts[0]);
        }
      }
      if (decorate) {
        afterHeading = true;
        target.dataset.readerLineTitle = '';
      }
    }
    headings.push({node: target, text: title, level: level || (minor || (structured && /^第.+?节/.test(title)) ? 2 : 1)});
  }
  for (let item = walker.nextNode(); item; item = walker.nextNode()) {
    if (item.nodeName === 'BR') {
      if (afterHeading && !length) item.dataset.readerSpacer = '';
      afterHeading = false;
      flush();
      parts = [];
      length = 0;
    } else if (item.nodeType === Node.TEXT_NODE && /[^\s\u200b-\u200d\ufeff]/.test(item.data)) {
      length += item.length;
      if (length <= limit) parts.push(item);
    }
  }
  flush();
  return headings;
}

function webOutlineEntries(article, { decorate = false } = {}) {
  const blocks = [...article.querySelectorAll('h1,h2,h3,h4,h5,h6,p')].filter(node =>
    !node.closest('.body-web-toc,.body-web-toc-entry,.body-web-toc-label,.body-web-legacy-scroll-cue,blockquote,figure,table,li,pre'));
  const rows = webOutlineBlocks(blocks).map(node => {
    const raw = articleTocText(node);
    return {node, text: raw.length > 180 ? raw : raw.replace(/[\u200b-\u200d\ufeff]/g, '').replace(/\s+/g, ' ').trim()};
  }).filter(row => row.text);
  const cases = webCaseTocEntries(rows);
  if (cases.length) return cases;
  const entries = [];
  let firstLevel = 6;
  for (const {node, text} of rows) {
    if (node.tagName === 'P') {
      for (const entry of webParagraphHeadings(node, text, decorate)) entries.push(entry);
    } else if (text.length <= 180 && !isWebOutlineNoise(text)) {
      const rank = Number(node.tagName.slice(1));
      firstLevel = Math.min(firstLevel, rank);
      entries.push({node, text, rank});
    }
  }
  for (const entry of entries) {
    if (entry.rank) entry.level = Math.min(4, entry.rank - firstLevel + 1);
  }
  return groupWebOutlineLevels(entries);
}

// 新旧网页都可能把评析下的论点和“案情 / 分歧 / 评析”标为同一级。
function groupWebOutlineLevels(entries) {
  let inAnalysis = false;
  entries.forEach((entry, index) => {
    const {text} = entry;
    const numbered = /^[一二三四五六七八九十百千零〇两]{1,3}[、.．]/.test(text);
    if (index && entry.level === 1 && /[：:]$/.test(text)) entry.level = 2;
    if (numbered && inAnalysis) entry.level = Math.max(2, entry.level);
    if (inAnalysis && /^[（(][一二三四五六七八九十百千零〇两]{1,3}[）)]/.test(text)) entry.level = Math.max(3, entry.level);
    if (!numbered && entry.level === 1) inAnalysis = /^[【\[]?(?:评析|分析|案例评析|裁判理由|法院观点)[】\]]?$/.test(normalizeArticleHeadingText(text));
  });
  return entries;
}

function renderWebArticleToc(root, imports, storedEntries) {
  const toc = [];
  const targetsByText = new Map();
  for (const [articleIndex, article] of imports.entries()) {
    compactWebArticleLead(article);
    fitWebArticleReaderColumn(article);
    restoreLegacyWebScrollPanels(article);
    restoreWebScrollHeadingColors(article);
    const prefix = `web-import-${articleIndex}-`;
    const entries = storedEntries || webOutlineEntries(article, { decorate: true });
    const sourceEntries = article.querySelectorAll('.body-web-toc-entry');
    if (entries.length && sourceEntries.length) markReaderSourceToc(article);
    const targetsBySource = new Map();
    article.querySelectorAll('[data-web-anchor]').forEach(node => {
      targetsBySource.set(node.dataset.webAnchor, node);
      node.dataset.articleTocAnchor = prefix + node.dataset.webAnchor;
    });
    entries.forEach(({node: heading, text, level}, index) => {
      const targetKey = prefix + (heading.dataset.webAnchor || `heading-${index}`);
      heading.dataset.articleTocAnchor = targetKey;
      toc.push({ text, level, targetKey });
      if (!sourceEntries.length) return;
      for (const key of webTocKeys(text)) {
        if (!targetsByText.has(key)) targetsByText.set(key, []);
        targetsByText.get(key).push({ heading, targetKey, index });
      }
    });
    const bind = (link, key) => {
      link.dataset.articleTocTarget = key;
      link.setAttribute('onclick', 'return jumpToArticleToc(this);');
    };
    article.querySelectorAll('a[href^="#web-source-"]').forEach(link => {
      const key = link.getAttribute('href').slice(1);
      if (targetsBySource.has(key)) bind(link, prefix + key);
    });
    let lastMatchedIndex = -1;
    sourceEntries.forEach(entry => {
      if (entry.querySelector('a') || entry.closest('a')) return;
      const match = webTocKeys(entry.textContent)
        .map(key => (targetsByText.get(key) || []).find(({heading, index}) =>
          index > lastMatchedIndex && (entry.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING)))
        .find(Boolean);
      if (!match) return;
      lastMatchedIndex = match.index;
      const link = document.createElement('a');
      link.className = 'body-web-toc-link';
      link.href = '#';
      link.append(...entry.childNodes);
      bind(link, match.targetKey);
      entry.appendChild(link);
    });
    targetsByText.clear();
  }
  return toc;
}

/** Recover an outline from older flattened web imports when its rows match
 * several later headings in order. Keep the recovery in the reading view. */
function markLegacyWebToc(root) {
  const blocks = [...root.children];
  const titleIndex = blocks.slice(0, 30).findIndex(node =>
    node.matches('p,h1,h2,h3,h4,h5,h6') && isArticleTocTitle(node.textContent));
  if (titleIndex < 0) return;
  const matched = [];
  const keys = new Set();
  for (let i = titleIndex + 1; i < Math.min(blocks.length, titleIndex + 61); i += 1) {
    const row = blocks[i];
    const text = row.textContent.trim();
    if (!text && !row.querySelector('img')) continue;
    const rowKeys = webTocKeys(text);
    if (!row.matches('p,h1,h2,h3,h4,h5,h6') || !text || text.length > 95
        || /[。；;]$|^[·•.・…\s]+$/.test(text) || rowKeys.some(key => keys.has(key))) break;
    const match = blocks.slice(i + 1).find(heading =>
      heading.matches('p.body-heading,p.body-heading-secondary,h1,h2,h3,h4,h5,h6')
      && webTocKeys(heading.textContent).some(key => rowKeys.includes(key)));
    if (!match) break;
    rowKeys.forEach(key => keys.add(key));
    matched.push(row);
  }
  if (matched.length < 2) return;
  const title = blocks[titleIndex];
  for (const row of [title, ...matched]) {
    const paragraph = row.matches('p') ? row : document.createElement('p');
    if (paragraph !== row) {
      paragraph.style.cssText = row.style.cssText;
      paragraph.append(...row.childNodes);
      row.replaceWith(paragraph);
    }
    paragraph.classList.remove('body-heading', 'body-heading-secondary', 'body-label-heading', 'body-toc-entry');
    paragraph.classList.add(row === title ? 'body-web-toc-label' : 'body-web-toc-entry');
  }
}

// 原目录保留在 DOM 中，笔记、引文偏移和编辑器仍以完整原文为准。
// 只有阅读视图隐藏这些节点，保存正文时净化器会移除临时属性。
function markReaderSourceToc(root) {
  // 有些旧文只给条目标了目录样式，标题仍是普通段落。
  const label = root.querySelector('.body-toc-entry,.body-web-toc-entry')?.previousElementSibling;
  if (label && isArticleTocTitle(label.textContent)) label.dataset.readerSourceToc = '';
  root.querySelectorAll('.body-toc-heading,.body-toc-entry,.body-web-toc,.body-web-toc-label,.body-web-toc-entry')
    .forEach(node => { node.dataset.readerSourceToc = ''; });
}

function enhanceArticleTocHtml(html, isWebArticle = false) {
  const template = document.createElement('template');
  template.innerHTML = html;
  const toc = prepareArticleTocDom(template.content, isWebArticle);
  return {html: template.innerHTML, toc};
}

// WorkBuddy selects source headings and levels. Labels always come from the
// matching article revision, never from generated HTML or an inserted TOC.
function storedOutlineEntries(root, positions) {
  if (!positions?.length) return null;
  const blocks = root.querySelectorAll('p,h1,h2,h3,h4,h5,h6');
  const entries = [];
  for (let i = 0; i < positions.length; i++) {
    const [index, level, line] = positions[i];
    const node = blocks[index];
    if (!node) return null;
    if (line == null) {
      entries.push({node, text: articleTocText(node), level});
    } else {
      const levels = new Map([[line, level]]);
      while (positions[i + 1]?.[0] === index) {
        const [, nextLevel, nextLine] = positions[++i];
        levels.set(nextLine, nextLevel);
      }
      entries.push(...webParagraphHeadings(node, node.textContent, true, levels));
    }
  }
  return entries.length === positions.length ? entries : null;
}

function prepareArticleTocDom(root, isWebArticle, positions) {
  const stored = storedOutlineEntries(root, positions);
  const imports = [...root.querySelectorAll('.body-web-import')].filter(el => el.parentNode === root);
  if (imports.length) return renderWebArticleToc(root, imports, stored);
  if (stored) return stored.map(({node, text, level}, index) => {
    const targetKey = 'stored-heading-' + index;
    node.dataset.articleTocAnchor = targetKey;
    return {text, level, targetKey};
  });
  const explicitLayout = root.querySelector('.body-ai-layout');

  // 兼容历史入库数据：旧版会把法条列举项、案号和裁判文书中的句子残片
  // 标成标题。只在显示层修复明确错误，不改写数据库中的原始正文。
  if (!explicitLayout) {
    if (isWebArticle && !root.querySelector('p.body-toc-entry')) markLegacyWebToc(root);
    repairExistingArticleTocEntries(root);
    repairArticleBodyStructure(root);
    const generated = prepareArticleTocStructure(root, isWebArticle);
    if (generated) {
      if (root.querySelector('.body-web-toc-entry')) markReaderSourceToc(root);
      return generated;
    }
  }

  const tocEntries = Array.from(root.querySelectorAll('p.body-toc-entry, li.body-toc-entry'));
  const toc = [];
  if (explicitLayout && !tocEntries.length) {
    root.querySelectorAll('h1,h2,h3,h4,h5,h6,p.body-heading,p.body-heading-secondary,p.body-ai-clause').forEach((heading, index) => {
      if (heading.closest('.body-ai-extra')) return;
      const targetKey = `ai-heading-${index}`;
      heading.setAttribute('data-article-toc-anchor', targetKey);
      const text = articleTocText(heading);
      toc.push({ text: heading.matches('.body-ai-clause') ? truncate(text, 30) : text,
        level: heading.matches('h3,.body-heading-secondary') ? 2 : 1, targetKey });
    });
  }

  if (tocEntries.length) {
    const lastTocEntry = tocEntries[tocEntries.length - 1];
    const headingCandidates = Array.from(root.querySelectorAll(
      'p.body-heading, p.body-heading-secondary, p.body-centered, li.body-heading, li.body-heading-secondary, h1, h2, h3, h4, h5, h6'
    )).filter(node => (
      lastTocEntry.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING
    ));

    if (!explicitLayout && !isWebArticle) restoreWordHeadingNumbers(tocEntries, headingCandidates);
    const headingsByText = new Map();
    headingCandidates.forEach(heading => {
      const key = normalizeArticleHeadingText(articleTocText(heading));
      if (!key) return;
      if (!headingsByText.has(key)) headingsByText.set(key, []);
      headingsByText.get(key).push(heading);
    });

    let anchorIndex = 0;
    tocEntries.forEach(entry => {
      const entryText = articleTocText(entry);
      const key = normalizeArticleHeadingText(entryText);
      // 条文目录等生成器在条目上预置了 data-article-toc-target 锚点，
      // 直接沿用，无需再与同名标题匹配。
      const presetTarget = entry.getAttribute ? entry.getAttribute('data-article-toc-target') : null;
      const matches = presetTarget ? null : headingsByText.get(key);
      let targetKey = null;

      if (presetTarget) {
        targetKey = presetTarget;
      } else if (matches && matches.length) {
        const target = matches.shift();
        targetKey = String(anchorIndex++);
        target.setAttribute('data-article-toc-anchor', targetKey);

        const link = document.createElement('a');
        link.className = 'body-toc-link';
        link.href = '#';
        link.setAttribute('data-article-toc-target', targetKey);
        link.setAttribute('aria-label', `跳转到${entryText}`);
        link.setAttribute('title', '点击跳转到正文');
        link.setAttribute('onclick', 'return jumpToArticleToc(this);');
        while (entry.firstChild) link.appendChild(entry.firstChild);
        entry.appendChild(link);
      }

      // 空文本条目（如图片构成的目录行）不进入侧栏智能目录
      if (!entryText) return;
      // 层级优先按当前文本重新识别（编-章-节、一-（一）-1-（1）），
      // 历史入库数据没有层级属性或属性过旧时以此为准。预置锚点的条文
      // 目录条目固定按自身层级属性显示。
      const entryLevel = presetTarget
        ? (Number(entry.getAttribute('data-article-toc-level')) || 2)
        : (articleTocLevel(entry)
          || Number(entry.getAttribute('data-article-toc-level'))
          || 1);
      toc.push({
        text: entryText,
        level: entryLevel,
        targetKey,
      });
    });
  }

  // 「PDF 不解析为文本」页面版：按页生成智能目录（页面N：页面左上角小标题）。
  // 条目由后端以隐藏段落 pdf-page-toc-entry 存入正文，渲染时转为侧栏目录，
  // 点击滚动到对应页面图片并短暂高亮；隐藏段落不显示在正文中。
  const pdfTocEntries = Array.from(root.querySelectorAll('p.pdf-page-toc-entry'));
  if (pdfTocEntries.length) {
    const figureByPage = new Map();
    root.querySelectorAll('figure.pdf-page').forEach(figure => {
      const imgSrc = figure.querySelector('img.pdf-page-image')?.getAttribute('src') || '';
      const match = imgSrc.match(/page-(\d{3,4})\.(?:png|jpe?g)$/);
      if (match) figureByPage.set(Number(match[1]), figure);
    });
    pdfTocEntries.forEach(entry => {
      const text = String(entry.textContent || '').trim();
      const match = text.match(/^页面(\d{1,4})[：:]\s*(.*)$/);
      const pageNo = match ? Number(match[1]) : 0;
      const pageTitle = match ? String(match[2] || '').trim() : '';
      const figure = figureByPage.get(pageNo);
      if (!figure) return;
      const targetKey = `pdf-page-${pageNo}`;
      figure.setAttribute('data-article-toc-anchor', targetKey);
      const cleanTitle = pdfTitleIsNoise(pageTitle) ? '' : pageTitle;
      toc.push({
        text: cleanTitle ? `页面${pageNo}：${cleanTitle}` : `页面${pageNo}`,
        level: 2,
        targetKey,
      });
    });
    pdfTocEntries.forEach(entry => entry.remove());
  }

  // 仅移除临时生成的段落。未能定位正文的原目录仍可在阅读页查看。
  root.querySelectorAll('p.body-toc-generated').forEach(node => node.remove());
  if (toc.some(item => item.targetKey) && root.querySelector('.body-toc-entry,.body-web-toc-entry')) {
    markReaderSourceToc(root);
  }

  return toc;
}
