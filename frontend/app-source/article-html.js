function legacyTextToHtml(text, keepLineBreaks = false) {
  // ── 预处理 ──────────────────────────────────────────
  // 1. 统一换行：\r\n → \n，单独 \r → \n
  text = text.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  // 2. 替换不换行空格 \xa0 为普通空格
  text = text.replace(/\xa0/g, ' ');
  // 3. 只清理同一物理行内的完整图片标记。旧规则允许跨行查找右括号，
  // 当微信图片标记本身缺少“]”时，会一直吞到后文脚注的“]”，造成整段正文丢失。
  text = text.replace(/\[图片:[^\]\r\n]*\]/g, m => m.replace(/[\r\n]+/g, ' '));

  // 修正图片标记正则：支持不完整的标记（缺少右括号的情况）
  const IMAGE_FULL_RE  = /^\[图片:\s*(https?:[^\]\s]+(?:[^\]\s]*))/;
  const IMAGE_INLINE_RE = /\[图片:\s*(https?:[^\]\s]+(?:[^\]\s]*))/g;

  // ── 分段：双换行为段边界 ────────────────────────────
  const originalBlocks = text.split(/\n{2,}/);
  const blocks = [];
  originalBlocks.forEach(block => {
    const singleLines = block.split('\n').map(line => line.trim()).filter(Boolean);
    const hasTocTitle = singleLines.some(line => isArticleTocTitle(line.replace(/<[^>]+>/g, '')));
    const structuralLineCount = singleLines.filter(line => {
      const type = classifyLegacyTextBlock(line);
      return type === 'body-heading' || type === 'body-heading-secondary';
    }).length;
    // 直接粘贴的纯文本有时只有单换行。遇到明确的目录结构时保留每一行，
    // 否则继续沿用旧逻辑，将网页硬换行合并为一个自然段。
    if (hasTocTitle && structuralLineCount >= 2) blocks.push(...singleLines);
    else blocks.push(block);
  });

  const parts = blocks.map(block => {
    // 去除行首尾空白；保留非空行
    const lines = block.split('\n').map(l => l.trim()).filter(Boolean);
    if (!lines.length) return '';

    // 独立图片块
    const imgMatch = lines[0].match(IMAGE_FULL_RE);
    if (lines.length === 1 && imgMatch) {
      const url = imgMatch[1];
      const proxyUrl = getProxyImageUrl(url);
      const referrerPolicy = url.includes('mmbiz.qpic.cn') ? 'referrerPolicy="no-referrer"' : '';
      return `<p class="body-image"><img src="${escapeAttr(proxyUrl)}" data-original="${escapeAttr(url)}" alt="图片" class="body-image-img" ${referrerPolicy} onclick="event.stopPropagation();showImagePreview('${escapeAttr(url)}');return false;" style="max-width:100%;height:auto;display:block;margin:10px auto;"></p>`;
    }

    // ── 标题识别（单行段落） ────────────────────────────
    if (lines.length === 1) {
      const line = lines[0];
      const blockType = classifyLegacyTextBlock(line);
      if (blockType) {
        return `<p class="${blockType}">${inlineToHtml(line)}</p>`;
      }
    }

    // ── 普通段落：多行用空格连接（保留行间隔感） ──────────
    const rawText = lines.join(keepLineBreaks ? '\n' : ' ');
    const processed = rawText.replace(IMAGE_INLINE_RE, (_, url) => {
      const proxyUrl = getProxyImageUrl(url);
      const referrerPolicy = url.includes('mmbiz.qpic.cn') ? 'referrerPolicy="no-referrer"' : '';
      return `<img src="${escapeAttr(proxyUrl)}" data-original="${escapeAttr(url)}" alt="图片" class="inline-image" ${referrerPolicy} onclick="event.stopPropagation();showImagePreview('${escapeAttr(url)}');return false;" style="max-width:100%;height:auto;max-height:300px;display:inline-block;vertical-align:middle;">`;
    });
    const finalHtml = processTextWithInlineImages(rawText, processed);
    return `<p>${finalHtml}</p>`;
  });

  // 双换行是明确的段落边界。文本已在入库时完成一次排版，
  // 渲染层不再根据长度猜测并合并，避免同一内容被二次排版。
  return parts.filter(Boolean).join('\n');
}

function classifyLegacyTextBlock(line) {
  return classifyArticleBlockText(line);
}

/**
 * 统一的正文块分类器。原则是保守升格：列举项默认是正文，只有明确的
 * 篇章结构、栏目名和短小完整的编号短语才作为标题。
 */
function classifyArticleBlockText(line, options = {}) {
  const plain = String(line || '')
    .replace(/<[^>]+>/g, '')
    .replace(/[\u00a0\u3000]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  if (!plain) return '';
  const compact = plain.replace(/\s+/g, '');
  const tag = String(options.sourceTag || '').toLowerCase();
  const explicit = Boolean(options.explicitHeading || /^h[1-6]$/.test(tag));
  const hasSentencePunctuation = /[，,；;。！？?!]/.test(plain);

  // 来源、发布时间、作者等元信息是辅助信息，不应被渲染成大标题。
  if (/^(?:发布时间|发布日期|来源|文章来源|作者|编辑|责任编辑|审核|审校|校对|字号|浏览次数|点击数|阅读量)\s*[：:]/.test(plain) && plain.length <= 60) {
    return 'body-meta-line';
  }

  // 裁判文书案号、法规沿革日期是文档元信息，而不是括号编号标题。
  if (/^[（(]\d{4}[）)][^。！？]{0,50}(?:法|民|刑|行|执|商|知|赔|仲)[^。！？]{0,20}号$/.test(compact)
      || /^[（(][^）)]{0,100}(?:通过|修正|修订|公布|施行|发布|批准)[^）)]{0,100}[）)]$/.test(compact)) {
    return 'body-document-meta';
  }
  if (/^(?:中华人民共和国)?(?:最高人民法院|最高人民检察院|.+人民法院|.+人民检察院)$/.test(compact)
      || /^(?:民事|刑事|行政)?(?:判决书|裁定书|决定书|调解书)$/.test(compact)) {
    return 'body-document-meta';
  }

  // 法律/案例文本中常见的结构标签。
  const label = compact.replace(/[：:]$/, '').replace(/^[【\[]|[】\]]$/g, '');
  if (/^【(?:关键词|关键字|要\s*旨|裁判要旨|基本案情|裁判理由|裁判结果|典型意义|检察履职情况|争议焦点|法院观点|律师提示|实务要点|相关法条|法条链接|案例索引)】/.test(plain)
      || /^(?:摘要|内容提要|关键词|关键字|前言|引言|序言|编者按|结语|结论|总结|作者简介|裁判要旨|法院观点|本院认为|案情|分歧|评析|基本案情|案情简介|裁判理由|裁判结果|典型意义|争议焦点|案件焦点|检察履职情况|律师提示|实务要点|相关法条|法条链接|案例索引|参考文献|致谢)$/.test(label)) {
    return 'body-label-heading';
  }

  if (/^(?:目录|目次)$/.test(compact)) return 'body-toc-heading';

  // 编、章、节、部分是跨来源最稳定的层级标记。
  const structural = plain.match(/^第[一二三四五六七八九十百千零〇两\d]+(分编|编|章|节|部分)(?:[\s\u3000　]*[^，；。！？]{0,60})?$/);
  if (structural) return /^(?:分编|编|章|部分)$/.test(structural[1]) ? 'body-heading' : 'body-heading-secondary';

  // "案例一刘某某、邹某某非国家工作人员受贿案"：顿号是案名组成部分，不能因为含顿号就降为正文。
  if (/^案例[一二三四五六七八九十百千\d]+[\u4e00-\u9fffA-Za-z0-9、，（）()《》“”""：:\s-]{4,80}(?:案|案例|纠纷|争议)$/.test(plain)) {
    return 'body-heading-secondary';
  }
  if (/^\d{1,3}[.．、]\s*.{4,145}(?:案|纠纷案|争议案)$/.test(plain)) {
    return 'body-heading-secondary';
  }

  // “一、二审”“一、二次”等是固定并列表达，不是“一、”编号标题。
  if (/^[一二三四五六七八九十百千零〇两\d]{1,3}、[一二三四五六七八九十百千零〇两\d]{1,3}(?:审|次|项|条|款|人|个|级|类|方|部分|阶段|年度|月份|方面)/.test(compact)) return '';
  if (/^第[一二三四五六七八九十百千零〇两\d]+条(?:\s|　|$)/.test(plain)) return '';

  const parenthesized = /^[（(][一二三四五六七八九十百千零〇两\d]{1,3}[）)]/.test(plain);
  const decimal = /^\d{1,3}(?:[.．、)）]|\.\d+)/.test(plain);
  const major = /^[一二三四五六七八九十百千零〇两\d]+[、.．]\s*/.test(plain);
  if (parenthesized || decimal) {
    if (explicit && plain.length <= 45 && !hasSentencePunctuation) return 'body-heading-secondary';
    return 'body-list-item';
  }
  if (major) {
    // 逗号是标题内部常见的分隔符；句末标点仍然表示普通正文。
    if (isMajorNumberedArticleHeading(plain)) return 'body-heading';
    return '';
  }

  if (explicit && plain.length <= 80 && !hasSentencePunctuation) {
    return /^(?:h4|h5|h6)$/.test(tag) ? 'body-heading-secondary' : 'body-heading';
  }
  if (options.bold && plain.length <= 45 && !hasSentencePunctuation) return 'body-heading';

  if (plain.length >= 4 && plain.length <= 28 && !hasSentencePunctuation
      && /(?:问题|规则|标准|条件|情形|关系|效力|责任|权利|义务|观点|要点|分析|认定|处理|程序|范围|主体|意见|建议|方法|路径|方案|意义|背景|焦点|争议|概述|解读|说明)$/.test(plain)) {
    return 'body-heading-secondary';
  }

  if (plain.length <= 20 && /^[\u4e00-\u9fa5A-Za-z]{2,12}[：:]$/.test(plain)) return 'body-label-heading';

  return '';
}

/**
 * 修复旧版已保存 HTML 中确定性的误分类和断句残片。
 * 规则只合并有明确续接信号的相邻段落，避免主观重写文章结构。
 */
function repairArticleBodyStructure(root) {
  Array.from(root.querySelectorAll('h1, h2, h3, h4, h5, h6')).forEach(node => {
    const blockClass = classifyArticleBlockText(node.textContent, {
      sourceTag: node.tagName,
      explicitHeading: true,
    });
    const paragraph = document.createElement('p');
    if (blockClass && blockClass !== 'body-toc-heading') paragraph.className = blockClass;
    while (node.firstChild) paragraph.appendChild(node.firstChild);
    node.replaceWith(paragraph);
  });

  const headingSelector = 'p.body-heading, p.body-heading-secondary, p.body-label-heading';
  Array.from(root.querySelectorAll(headingSelector)).forEach(node => {
    // root 是用于净化正文的离屏容器，节点不会连接到 document；只需确认
    // 它尚未被前一次合并移除。
    if (!root.contains(node) || node.classList.contains('body-toc-entry')) return;
    const next = node.nextElementSibling;
    if (!next || next.tagName !== 'P' || /body-(?:heading|toc|image)/.test(next.className || '')) return;

    const currentText = String(node.textContent || '').trim();
    const nextText = String(next.textContent || '').trim();
    const compound = /^[一二三四五六七八九十百千零〇两\d]{1,3}、[一二三四五六七八九十百千零〇两\d]{1,3}(?:审|次|项|条|款|人|个|级|类|方|部分|阶段|方面)/.test(currentText.replace(/\s+/g, ''));
    const punctuationContinuation = /^[，,；;。！？?!、]/.test(nextText);
    const predicateContinuation = /(?:认定|认为|指出|主张|规定|称|载明|包括|如下|权利|义务|原则)$/.test(currentText)
      && /^(?:《|“|「|被|由|并|且|而|但|故|即|系|是|未|应|可|将|其|该|本|对|存在|错误|合法|无效|有效)/.test(nextText);

    if (compound || punctuationContinuation || predicateContinuation) {
      node.textContent = `${currentText}${nextText}`;
      next.remove();
    }
  });

  // 标点被单独放到下一段，是确定性的软换行错误；不限于旧标题节点。
  Array.from(root.querySelectorAll('p')).forEach(node => {
    if (!root.contains(node) || !/^[，,；;。！？?!、]/.test(String(node.textContent || '').trim())) return;
    const previous = node.previousElementSibling;
    if (!previous || previous.tagName !== 'P' || /body-(?:toc|image)/.test(previous.className || '')) return;
    previous.textContent = `${String(previous.textContent || '').trim()}${String(node.textContent || '').trim()}`;
    node.remove();
  });

  Array.from(root.querySelectorAll('p')).forEach(node => {
    if (/body-(?:web-toc|toc|image)/.test(node.className || '')) return;
    const wasHeading = node.matches('p.body-heading')
      ? 'body-heading'
      : node.matches('p.body-heading-secondary')
        ? 'body-heading-secondary'
        : node.matches('p.body-label-heading')
          ? 'body-label-heading'
          : '';
    const blockClass = classifyArticleBlockText(node.textContent, { bold: Boolean(wasHeading) });
    node.classList.remove(
      'body-heading', 'body-heading-secondary', 'body-label-heading',
      'body-list-item', 'body-document-meta', 'body-meta-line'
    );
    if (blockClass && blockClass !== 'body-toc-heading') {
      node.classList.add(blockClass);
    } else if (wasHeading) {
      // 分类器对“第1条对照”“问题3、……的界定”等无编号标题返回空，但
      // 已保存的标题类代表此前的人工/导入确认。只有明确是句子、超长或
      // 法条列举（第X条）的才降级为正文，避免整篇标题被抹掉。
      const plain = String(node.textContent || '').replace(/[\s\u00a0\u3000]+/g, ' ').trim();
      const keepable = plain.length <= 80
        && !/[，,；;。！？?!]/.test(plain)
        && !/^第[一二三四五六七八九十百千零〇两\d]+条(?:\s|　|$)/.test(plain);
      if (keepable) node.classList.add(wasHeading);
    }
    if (blockClass === 'body-list-item') {
      node.style.textIndent = '';
      node.style.paddingLeft = '';
    }
  });
}

/** 旧 Word 导入可能把正文开头的连续章、节，甚至条文也标成目录项。 */
function repairExistingArticleTocEntries(root) {
  const entries = [];
  let cursor = root.querySelector('p.body-toc-entry');
  while (cursor && cursor.matches('p.body-toc-entry')) {
    entries.push(cursor);
    cursor = cursor.nextElementSibling;
  }
  if (entries.length < 3) return;

  let validCount = 0;
  let firstHeading = '';
  const bodyStart = entries.findIndex(entry => {
    const predicted = classifyArticleBlockText(entry.textContent);
    const structural = predicted === 'body-heading'
      || predicted === 'body-heading-secondary'
      || predicted === 'body-label-heading';
    if (structural && String(entry.textContent || '').trim().length <= 100) {
      // 只比较目录的起始标题。不同章的同名节仍分别保留。
      const key = normalizeArticleHeadingText(entry.textContent);
      if (validCount >= 2 && key === firstHeading) return true;
      firstHeading ||= key;
      validCount += 1;
      return false;
    }
    return validCount >= 2;
  });
  if (bodyStart < 0) return;

  entries.slice(bodyStart).forEach(entry => {
    entry.classList.remove('body-toc-entry');
    entry.removeAttribute('data-article-toc-level');
  });
}

/**
 * 处理混有内联图片的文本段：转义普通文字，保留图片链接和 b/i/u 标签。
 */
function processTextWithInlineImages(rawText, processedText) {
  // 如果没有图片标记，直接转义并恢复格式标签
  if (!rawText.includes('[图片:')) return inlineToHtml(rawText);
  // 已经处理过图片，直接返回
  return processedText;
}

/**
 * 将行内的 <b>/<i>/<u> 标记与纯文字混合内容转为安全 HTML。
 */
function inlineToHtml(text) {
  // 按 <b>/<i>/<u> 及其闭合标签分割，分别处理文字节点
  const INLINE_TAG = /(<\/?(?:b|i|u)>)/gi;
  return text.split(INLINE_TAG).map((seg, idx) => {
    // 奇数段是标签本身（原样保留），偶数段是纯文字（需转义）
    if (INLINE_TAG.test(seg)) return seg;
    INLINE_TAG.lastIndex = 0;
    return escapeHtml(seg);
  }).join('');
}

/** 转义 HTML 属性中的特殊字符 */
function escapeAttr(str) {
  return String(str || '').replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/'/g,'&#039;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

/**
 * 净化编辑器输出的 HTML，只保留安全的内联/块级格式标签。
 * 去除 script/style/事件属性等危险内容。
 */
function sanitizeBodyHtml(html, {asTemplate = false} = {}) {
  const inert = document.createElement('template');
  inert.innerHTML = html;
  return sanitizeBodyTemplate(inert, asTemplate);
}

function sanitizeBodyTemplate(inert, asTemplate) {
  const tmp = inert.content;
  const readerClasses = ['body-web-reader-column', 'body-web-legacy-scroll', 'body-web-legacy-scroll-cue', 'body-web-scroll-heading-color'];
  tmp.querySelectorAll(readerClasses.map(name => `.${name}`).join(',')).forEach(node => node.classList.remove(...readerClasses));

  // 阅读页的笔记高亮、序号角标和连线都只是运行时 UI，绝不能随正文保存。
  // 过去这里将不在白名单中的 <sup> 仅“脱标签”处理，导致角标数字留在
  // .note-anchor 内；再次打开文章后又生成一枚角标，于是显示为重复序号。
  // 先完整移除角标/连线，再拆掉高亮包装，既保留原文，也避免任何笔记 UI 回写。
  tmp.querySelectorAll('.note-anchor-badge, .pdf-page-note-badge, .pdf-text-badge, .note-connector-layer')
    .forEach(node => node.remove());
  tmp.querySelectorAll('.note-anchor, .note-highlight, span[data-reader-line-anchor], mark.detail-search-mark, mark.knowledge-relation-mark').forEach(node => {
    const parent = node.parentNode;
    if (!parent) return;
    while (node.firstChild) parent.insertBefore(node.firstChild, node);
    node.remove();
  });

  // 清理目录占位残留：历史上会把“系统生成目录”连文带段存进正文，或只剩
  // 文字已删空的目录段落。这类残留会阻止智能目录自动生成，这里统一剔除，
  // 渲染时会按当前标题重新生成目录。原文自带的目录（有文字、无
  // body-toc-generated 类）不受影响。
  Array.from(tmp.querySelectorAll('p.body-toc-heading, p.body-toc-entry')).forEach(node => {
    const empty = !String(node.textContent || '').replace(/[\s\u00a0\u3000]/g, '');
    if (empty || node.classList.contains('body-toc-generated')) node.remove();
  });

  // 允许的标签白名单
  const ALLOWED_TAGS = new Set(['p','b','strong','i','em','u','s','del','br','span','font','a','ul','ol','li','blockquote','h1','h2','h3','h4','h5','h6','img','pre','code','hr','table','thead','tbody','tr','th','td','input','figure','figcaption','caption','colgroup','col','tfoot','sub','sup','small','mark','dl','dt','dd']);
  // 允许的属性白名单
  const ALLOWED_ATTRS = {
    font: ['face','color'],
    a: ['href','target','rel','class','onclick','title'],
    img: ['src','alt','class','style','onclick','referrerPolicy','data-original','title','width','height'],
    input: ['type','checked','disabled'],
    code: ['class'],
    ol: ['class','data-list-series','start','reversed','type'],
    ul: ['class','data-list-series'],
    li: ['data-list-level','data-list-label','data-article-list-number','value'],
    col: ['span'],
    colgroup: ['span'],
    th: ['style','rowspan','colspan'],
    td: ['style','rowspan','colspan'],
  };

  const discard = /^(?:script|style|iframe|object|embed|svg|math|template|form|link|base|meta|noscript)$/;

  function clean(node, insideWeb = false) {
    const toRemove = [];
    Array.from(node.childNodes).forEach(child => {
      // 处理文本节点: 转换[图片: URL]标记
      if (child.nodeType === Node.TEXT_NODE) {
        if (insideWeb) return;
        const text = child.textContent;
        // 修正正则：支持不完整的标记（缺少右括号的情况）
        const imgRegex = /\[图片:\s*(https?:[^\]\s]+(?:[^\]\s]*))/g;
        const matches = [...text.matchAll(imgRegex)];
        if (matches.length > 0) {
          // 将文本节点分割为多个片段
          let lastIndex = 0;
          const fragments = [];
          for (const match of matches) {
            const [fullMatch, url] = match;
            const beforeText = text.slice(lastIndex, match.index);
            if (beforeText) {
              fragments.push(document.createTextNode(beforeText));
            }
            // 创建img标签
            const img = document.createElement('img');
            img.src = url;
            img.alt = '图片';
            img.className = 'body-image-img';
            const referrerPolicy = url.includes('mmbiz.qpic.cn') ? 'no-referrer' : '';
            if (referrerPolicy) img.referrerPolicy = referrerPolicy;
            img.style.cssText = 'max-width:100%;height:auto;display:block;margin:10px auto;cursor:pointer;';
            const escapedUrl = url.replace(/'/g, "\\'");
            img.onclick = function(e) {
              e.stopPropagation();
              showImagePreview(escapedUrl);
              return false;
            };
            fragments.push(img);
            lastIndex = match.index + fullMatch.length;
          }
          // 添加剩余文本
          const afterText = text.slice(lastIndex);
          if (afterText) {
            fragments.push(document.createTextNode(afterText));
          }
          // 替换原文本节点
          if (fragments.length > 0) {
            const frag = document.createDocumentFragment();
            fragments.forEach(f => frag.appendChild(f));
            toRemove.push({ node: child, frag, replaceWith: frag });
          }
        }
        return;
      }

      if (child.nodeType === Node.ELEMENT_NODE) {
        const tag = child.tagName.toLowerCase();
        if (discard.test(tag)) {
          toRemove.push({ node: child });
          return;
        }
        const sourceWeb = insideWeb || child.classList.contains('body-web-import');
        let allowedStructuralDiv = tag === 'div' && sourceWeb
          && child.matches('.body-web-import,.body-web-block');
        if (tag === 'div' && !allowedStructuralDiv) {
          const hasBlockChildren = Array.from(child.children).some(el => (
            /^(P|DIV|H[1-6]|UL|OL|BLOCKQUOTE|FIGURE)$/.test(el.tagName)
          ));
          if (!hasBlockChildren) {
            // Safari/Chromium 把粘贴到 contenteditable 的每一行保存成 div。
            // 将叶子 div 转为语义段落，保留目录和章节之间的行边界。
            const paragraph = document.createElement('p');
            if (child.className) paragraph.className = child.className;
            if (child.getAttribute('style')) paragraph.setAttribute('style', child.getAttribute('style'));
            child.childNodes.forEach(c => paragraph.appendChild(c.cloneNode(true)));
            clean(paragraph, sourceWeb);
            toRemove.push({ node: child, frag: null, replaceWith: paragraph });
            return;
          }
          allowedStructuralDiv = child.classList.contains('markdown-table-wrap')
            || child.classList.contains('pdf-page-gallery');
          if (allowedStructuralDiv) {
            if (child.classList.contains('markdown-table-wrap')) {
              child.className = 'markdown-table-wrap';
              child.removeAttribute('style');
            } else {
              child.className = 'pdf-page-gallery';
            }
          }
        }
        if (!ALLOWED_TAGS.has(tag) && !allowedStructuralDiv) {
          // 保留文字内容，移除标签包装
          const frag = document.createDocumentFragment();
          clean(child, sourceWeb);
          frag.append(...child.childNodes);
          toRemove.push({ node: child, frag });
          return;
        }
        // 移除不允许的属性（按标签类型分别处理）
        const attrs = Array.from(child.attributes);
        const globalAllowed = ['class', 'style'];
        const tagAllowed = ALLOWED_ATTRS[tag] || [];
        attrs.forEach(attr => {
          const name = attr.name.toLowerCase();
          if (sourceWeb && name === 'data-web-anchor' && /^web-source-\d+$/.test(attr.value)) return;
          if (/^on/i.test(name) || (!globalAllowed.includes(name) && !tagAllowed.includes(name))) {
            child.removeAttribute(attr.name);
          }
        });
        const inlineStyle = child.getAttribute('style');
        if (inlineStyle) {
          const cleanStyle = inlineStyle.split(';').filter(declaration => {
            const [property] = declaration.split(':', 1);
            if (/\\|\/\*|(?:url|image-set|expression|attr|paint)\s*\(/i.test(declaration)) return false;
            return !sourceWeb || /^(?:color|background(?:-color)?|font(?:-size|-style|-weight|-family)?|line-height|letter-spacing|text-(?:align|indent|decoration)|white-space|display|flex-(?:direction|wrap|shrink)|(?:align-items|justify-content|vertical-align)|(?:margin|padding)(?:-(?:top|right|bottom|left))?|(?:max-)?(?:width|height)|(?:row-|column-)?gap|border(?:-(?:left|right|top|bottom|radius|collapse|color|width|style))*(?:-(?:color|width|style))?|list-style-(?:type|position))$/i.test(property.trim());
          }).join(';');
          if (cleanStyle.trim()) child.setAttribute('style', cleanStyle);
          else child.removeAttribute('style');
        }
        // 将旧的图片链接转换为img标签
        if (tag === 'a' && child.classList.contains('image-link')) {
          const href = markdownSafeUrl(child.getAttribute('href'), true);
          if (href) {
            const img = document.createElement('img');
            img.src = href;
            img.alt = '图片';
            img.className = 'body-image-img';
            const referrerPolicy = href.includes('mmbiz.qpic.cn') ? 'no-referrer' : '';
            if (referrerPolicy) img.referrerPolicy = referrerPolicy;
            img.style.cssText = 'max-width:100%;height:auto;display:block;margin:10px auto;cursor:pointer;';
            const escapedHref = href.replace(/'/g, "\\'");
            img.onclick = function(e) {
              e.stopPropagation();
              showImagePreview(escapedHref);
              return false;
            };
            toRemove.push({ node: child, frag: null, replaceWith: img });
            return;
          }
        }
        // 限制 a 标签的 onclick 只能调用 showImagePreview
        if (tag === 'a') {
          child.removeAttribute('onclick');
          const href = child.getAttribute('href') || '';
          if (href && !markdownSafeUrl(href, false)) child.removeAttribute('href');
          child.setAttribute('rel', sourceWeb ? 'noopener noreferrer' : 'noopener');
        }
        // 为微信图片添加 referrerPolicy 并使用代理URL
        if (tag === 'img') {
          const src = child.getAttribute('src') || '';
          if (src && !markdownSafeUrl(src, true)) {
            toRemove.push({ node: child });
            return;
          }
          // 如果是微信图片，使用代理URL
          if (src.includes('mmbiz.qpic.cn')) {
            const proxyUrl = getProxyImageUrl(src);
            child.setAttribute('src', proxyUrl);
            // 二次净化时保留首次导入的原图地址，避免用代理地址覆盖它。
            const original = child.getAttribute('data-original');
            if (!original || getProxyImageUrl(original) !== proxyUrl) child.setAttribute('data-original', src);
            if (!child.hasAttribute('referrerPolicy')) {
              child.setAttribute('referrerPolicy', 'no-referrer');
            }
          }
          // 添加默认样式
          if (!child.hasAttribute('style')) {
            child.setAttribute('style', 'max-width:100%;height:auto;display:block;margin:10px auto;');
          }
          // 添加点击预览功能；不复用正文中已有的事件属性。
          const original = child.getAttribute('data-original') || '';
          const previewSrc = markdownSafeUrl(original, true) || src;
          child.setAttribute('data-original', previewSrc);
          child.setAttribute('onclick', `event.stopPropagation();showImagePreview(${JSON.stringify(previewSrc)});return false;`);
          child.style.cursor = 'pointer';
        }
        if (tag === 'input') {
          if (child.getAttribute('type') !== 'checkbox') {
            toRemove.push({ node: child });
            return;
          }
          child.setAttribute('disabled', '');
        }
        clean(child, sourceWeb);
      } else {
        toRemove.push({ node: child, frag: null });
      }
    });
    toRemove.forEach(({ node: n, frag, replaceWith }) => {
      if (replaceWith) {
        n.parentNode.replaceChild(replaceWith, n);
      } else if (frag) {
        n.parentNode.replaceChild(frag, n);
      } else {
        n.parentNode.removeChild(n);
      }
    });
  }

  clean(tmp);
  // 阅读视图直接使用这棵已净化的树，保存及导出仍只返回 HTML。
  return asTemplate ? inert : inert.innerHTML;
}
