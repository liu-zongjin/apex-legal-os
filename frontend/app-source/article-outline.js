
function normalizeArticleHeadingText(value) {
  return String(value || '')
    .replace(/[\s\u00a0\u3000]+/g, '')
    .replace(/[：:]+$/g, '')
    .trim();
}

function isMajorNumberedArticleHeading(value) {
  const text = String(value || '').replace(/[\s\u00a0\u3000]+/g, '').trim();
  if (text.length > 50 || !/^[一二三四五六七八九十百千零〇两\d]{1,3}[、.．]/.test(text)) return false;
  // 仅允许逗号作为标题内部的分隔符；分号、句号和问叹号仍表示正文。
  if (/[；;。！？?!]/.test(text)) return false;
  // “一、二审”“一、二次”等是固定并列表达，不是章节标题。
  return !/^[一二三四五六七八九十百千零〇两\d]{1,3}、[一二三四五六七八九十百千零〇两\d]{1,3}(?:审|次|项|条|款|人|个|级|类|方|部分|阶段|年度|月份|方面)/.test(text);
}

function articleHeadingLevel(node) {
  const text = String(node && node.textContent || '').replace(/[\s\u00a0\u3000]+/g, ' ').trim();
  if (!text || text.length > 100) return 0;

  const tag = String(node.tagName || '').toLowerCase();
  // 编辑器生成的有序提纲列表项（带编号标签），是用户明确设置的提纲层级，
  // 句末句号不影响其标题身份。
  if (tag === 'li' && node.getAttribute && node.getAttribute('data-list-label')) {
    const liLevel = Number(node.getAttribute('data-list-level')) || 1;
    return Math.min(3, liLevel);
  }
  if (/[。！？?!]$/.test(text)) return 0;

  if (/^h[1-6]$/.test(tag)) return Math.min(parseInt(tag.slice(1), 10), 3);
  // 网页和 Word 转换结果经常会丢失“章/节”后的空格，例如“第三章管理人”。
  if (/^第[一二三四五六七八九十百千零〇两\d]+(?:编|部分)/.test(text)) return 1;
  if (/^第[一二三四五六七八九十百千零〇两\d]+章/.test(text)) return 1;
  if (/^(?:第[一二三四五六七八九十百千零〇两\d]+节|附则|附录)/.test(text)) return 2;

  if (isMajorNumberedArticleHeading(text)) return 1;

  // 培训讲义、PPT 等文章用（一）/1、/问题N 作提纲编号。这类编号在法条和
  // 判决中通常是正文列举，只有短小且无句读的才按提纲层级纳入目录：
  // （一）→ 二级，1、→ 三级，问题N → 二级。
  const outlineLike = text.length <= 50 && !/[，,；;。！？?!]/.test(text);
  if (outlineLike && /^[（(][一二三四五六七八九十百千零〇两\d]{1,3}[）)]/.test(text)) return 2;
  if (outlineLike && /^\d{1,3}[、.．)）]/.test(text)) return 3;
  if (outlineLike && /^问题[一二三四五六七八九十百千零〇两\d]{1,3}[、.．:：]?/.test(text)) return 2;

  // 非法规文章（案例汇编、专业文章）没有“章/节”编号，使用已经过
  // 保守分类器确认的语义标题层级生成目录。
  if (node.classList && node.classList.contains('body-heading')) return 1;
  if (node.classList && (
    node.classList.contains('body-heading-secondary')
    || node.classList.contains('body-label-heading')
  )) return 2;
  return 0;
}

/**
 * 目录条目展示文本。Markdown 有序列表会把“1.”编号剥进
 * data-article-list-number，这里还原出“1. 标题”形式的完整文本。
 */
function articleTocText(node) {
  if (!node) return '';
  const text = String(node.textContent || '').trim();
  const number = node.getAttribute ? node.getAttribute('data-article-list-number') : null;
  if (number) return `${number}. ${text}`;
  const label = node.getAttribute ? node.getAttribute('data-list-label') : null;
  if (label) return `${label} ${text}`;
  return text;
}

/**
 * 智能目录用细粒度层级（1-4）。与 articleHeadingLevel 不同，这里把
 * “编-章-节”区分开（1/2/3），并识别“一、（一）1.（1）”多级编号
 * （1/2/3/4），供侧栏目录按字号/颜色区分等级。
 */
function articleTocLevel(node) {
  const text = String(node && node.textContent || '').replace(/[\s\u00a0\u3000]+/g, ' ').trim();
  if (!text || text.length > 100) return 0;

  const compact = text.replace(/\s+/g, '');
  const tag = String(node.tagName || '').toLowerCase();
  // 编辑器有序提纲列表项：按列表层级（1-3）显示。
  if (tag === 'li' && node.getAttribute && node.getAttribute('data-list-label')) {
    return Math.min(4, Number(node.getAttribute('data-list-level')) || 1);
  }
  if (/[。！？?!]$/.test(text)) return 0;

  if (/^h[1-4]$/.test(tag)) return parseInt(tag.slice(1), 10);
  if (/^h[5-6]$/.test(tag)) return 4;

  // 编-章-节：民法典等法规的稳定层级。
  if (/^第[一二三四五六七八九十百千零〇两\d]+(?:分编|编|部分)/.test(compact)) return 1;
  if (/^第[一二三四五六七八九十百千零〇两\d]+章/.test(compact)) return 2;
  if (/^第[一二三四五六七八九十百千零〇两\d]+节/.test(compact)) return 3;
  if (/^(?:附则|附录)/.test(compact)) return 2;

  // 一、（一）1.（1）多级编号标题。含句子标点或过长的行视为正文列举。
  if (!/[，,；;。！？?!]/.test(text)) {
    if (/^[（(][一二三四五六七八九十百千零〇两]{1,3}[）)]/.test(compact)) return 2;
    if (/^[（(]\d{1,3}[）)]/.test(compact)) return 4;
    if (/^\d{1,3}[.．、)）]/.test(compact) && !/^\d{1,3}[.．]\d/.test(compact)) return 3;
    if (/^[一二三四五六七八九十百千零〇两]{1,3}[、.．]/.test(compact)) return 1;
    if (/^问题[一二三四五六七八九十百千零〇两\d]{1,3}[、.．:：]?/.test(compact)) return 2;
  }
  if (isMajorNumberedArticleHeading(text)) return 1;

  // Markdown 有序列表项（编号剥入 data-article-list-number）。
  if (tag === 'li' && /^\d{1,3}$/.test(node.getAttribute('data-article-list-number') || '')) return 3;

  // 语义标题类作为兜底。
  if (node.classList && node.classList.contains('body-heading')) return 1;
  if (node.classList && (
    node.classList.contains('body-heading-secondary')
    || node.classList.contains('body-label-heading')
  )) return 2;
  return 0;
}

/** 深层编号标题（（一）/1./（1））层级，供“一、（一）1.（1）”体例文章使用。 */
function minorNumberedHeadingLevel(node) {
  const text = String(node && node.textContent || '').replace(/[\s\u00a0\u3000]+/g, ' ').trim();
  if (!text || text.length > 30 || /[，,；;。！？?!]/.test(text)) return 0;
  const compact = text.replace(/\s+/g, '');
  if (/^[（(][一二三四五六七八九十百千零〇两]{1,3}[）)]/.test(compact)) return 2;
  if (/^[（(]\d{1,3}[）)]/.test(compact)) return 4;
  if (/^\d{1,3}[.．、)）]/.test(compact) && !/^\d{1,3}[.．]\d/.test(compact)) return 3;
  if (String(node.tagName || '').toLowerCase() === 'li'
      && /^\d{1,3}$/.test(node.getAttribute('data-article-list-number') || '')) return 3;
  return 0;
}

/**
 * 修复法规来源中常见的两个粘连排版问题：
 *  1. “目　录第一章　总则”被放在同一段；
 *  2. “第三章　管理人第二十二条……”的章节标题与首条正文粘在同一段。
 *
 * 这里只拆分明确的法律结构标记，不对普通自然段做主观断句。
 */
function splitMergedLegalStructureBlocks(root) {
  const cnNumber = '[一二三四五六七八九十百千零〇两\\d]+';
  const blocks = Array.from(root.querySelectorAll('p, h1, h2, h3, h4, h5, h6'));

  blocks.forEach(node => {
    const rawText = String(node.textContent || '').trim();
    const tocMatch = rawText.match(/^目[\s\u00a0\u3000]*录[\s\u00a0\u3000]*(.+)$/);
    if (!tocMatch) return;

    const remainder = tocMatch[1].trim();
    const probe = document.createElement('p');
    probe.textContent = remainder;
    if (!articleHeadingLevel(probe)) return;

    const tocHeading = document.createElement('p');
    tocHeading.className = 'body-toc-heading';
    tocHeading.textContent = '目录';
    node.parentNode.insertBefore(tocHeading, node);
    node.textContent = remainder;
  });

  Array.from(root.querySelectorAll('p')).forEach(node => {
    if (node.classList.contains('body-toc-heading')) return;
    const rawText = String(node.textContent || '').trim();
    const mergedHeading = rawText.match(new RegExp(
      `^((?:第${cnNumber}章|第${cnNumber}节)[\\s\\u00a0\\u3000]*[\\u4e00-\\u9fffA-Za-z0-9、·]{1,30}?)(?=第${cnNumber}条)`
    ));
    if (!mergedHeading) return;

    const headingText = mergedHeading[1].trim();
    const bodyText = rawText.slice(mergedHeading[1].length).trim();
    if (!bodyText) return;

    const headingProbe = document.createElement('p');
    headingProbe.textContent = headingText;
    const heading = document.createElement('p');
    heading.className = articleHeadingLevel(headingProbe) === 1
      ? 'body-heading'
      : 'body-heading-secondary';
    heading.textContent = headingText;
    node.parentNode.insertBefore(heading, node);
    node.classList.remove('body-heading', 'body-heading-secondary');
    node.textContent = bodyText;
  });
}

/**
 * 为网页抓取、直接粘贴和旧纯文本恢复/生成正文目录结构。
 * 仅在至少两个目录项能与后文同名标题配对时认定为目录，避免把普通列表
 * 误识别为导航；自动生成目录时要求至少三个结构标题。
 */
function prepareArticleTocStructure(root) {
  // 「PDF 不解析为文本」页面版正文由逐页图片 + 隐藏文字层组成，目录
  // 由专门的 pdf-page-toc-entry 规则按页面顺序生成。跳过通用标题识别，
  // 避免隐藏文字层中的零散标题混入目录、打乱页面顺序。
  if (root.querySelector('.pdf-page-gallery')) return;

  splitMergedLegalStructureBlocks(root);

  // 兼容历史入库数据：空目录占位段（段落还在、文字已删空）和存进正文的
  // “系统生成目录”都会让下方判定提前退出，先清理再决定是否生成目录。
  Array.from(root.querySelectorAll('p.body-toc-heading, p.body-toc-entry')).forEach(node => {
    const empty = !String(node.textContent || '').replace(/[\s\u00a0\u3000]/g, '');
    if (empty || node.classList.contains('body-toc-generated')) node.remove();
  });

  const blocks = Array.from(root.querySelectorAll('p, h1, h2, h3, h4, h5, h6, li'));
  if (!blocks.length || root.querySelector('p.body-toc-entry')) return;

  // 典型案例汇编常把目录写成“案例一：案名”，正文却拆为
  // “案例一（入库编号：…）”和下一段案名。按正文案例边界建立锚点，
  // 避免把开头的目录行当作正文标题，且让每个案例的同名栏目分别跳转。
  const caseHeaders = blocks.map((node, index) => ({ node, index })).filter(({ node }) => (
    /^案例[一二三四五六七八九十百千零〇两\d]+[（(]入库编号[：:]/
      .test(String(node.textContent || '').replace(/[\s\u00a0\u3000]+/g, ''))
  ));
  if (caseHeaders.length >= 2) {
    const fragment = document.createDocumentFragment();
    const tocHeading = document.createElement('p');
    tocHeading.className = 'body-toc-heading body-toc-generated';
    tocHeading.textContent = '目录';
    fragment.appendChild(tocHeading);
    let anchorIndex = 0;
    const addEntry = (label, target, level) => {
      const key = `case-${anchorIndex++}`;
      target.setAttribute('data-article-toc-anchor', key);
      const entry = document.createElement('p');
      entry.className = 'body-toc-entry body-toc-generated';
      entry.setAttribute('data-article-toc-level', String(level));
      entry.setAttribute('data-article-toc-target', key);
      entry.textContent = label;
      fragment.appendChild(entry);
    };
    caseHeaders.forEach(({ node, index }, caseIndex) => {
      const number = String(node.textContent || '').match(/案例[一二三四五六七八九十百千零〇两\d]+/)[0];
      const next = blocks[index + 1];
      const title = next && String(next.textContent || '').replace(/[\s\u00a0\u3000]+/g, ' ').trim();
      addEntry(title && title.length <= 150 ? `${number}：${title}` : number, node, 1);
      const end = caseHeaders[caseIndex + 1]?.index ?? blocks.length;
      for (let i = index + 1; i < end; i += 1) {
        const section = String(blocks[i].textContent || '').replace(/[\s\u00a0\u3000]+/g, '');
        if (/^【(?:基本案情|调解过程及结果|典型意义)】$/.test(section)) {
          addEntry(section, blocks[i], 2);
        }
      }
    });
    let anchor = caseHeaders[0].node;
    while (anchor.parentNode && anchor.parentNode !== root) anchor = anchor.parentNode;
    root.insertBefore(fragment, anchor);
    return;
  }

  const tocTitleIndex = blocks.findIndex(node => (
    /^目录(?:[：:]|$)/.test(normalizeArticleHeadingText(node.textContent))
  ));
  if (tocTitleIndex >= 0 && !root.querySelector('.body-web-toc-entry')) {
    const tocTitle = blocks[tocTitleIndex];
    const possibleEntries = [];
    const seen = new Set();

    for (let i = tocTitleIndex + 1; i < blocks.length; i += 1) {
      const node = blocks[i];
      const text = String(node.textContent || '').trim();
      if (!text) continue;
      const key = normalizeArticleHeadingText(text);
      const level = articleHeadingLevel(node);

      // 目录后的首个重复标题通常就是正文开始处。
      if (possibleEntries.length && seen.has(key)) break;
      // 目录条目可含编/章/节等多级结构（“第一编 总则 / 第一章 / 第一节”），
      // 只要是标题就继续收集，直到正文开始；条目显示层级由 articleTocLevel
      // 细分，培训提纲等（一）/1、编号项组成的目录同样保留三级结构。
      // 目录页内偶有排版残片（换行拆断的标题残段）与目录后的正文段落，
      // 一律跳过而非终止收集，避免第三编之后的章节条目全部丢失。
      if (level <= 0) continue;
      possibleEntries.push({ node, key, level, index: i });
      seen.add(key);
    }

    const matchedEntries = [];
    possibleEntries.forEach(entry => {
      const target = blocks.slice(entry.index + 1).find(node => (
        normalizeArticleHeadingText(articleTocText(node)) === entry.key
      ));
      if (target) matchedEntries.push({ ...entry, target });
    });

    // 目录页条目须与正文标题高度对应（≥75%）才视为完整的原文目录；
    // 否则回退自动生成，避免 PPT 等“目录页只列部分内容”的文章只得到
    // 残缺目录（此前只凭 >=2 条即采用，曾把培训 PPT 目录截断）。
    if (matchedEntries.length >= 2
        && matchedEntries.length * 4 >= possibleEntries.length * 3) {
      tocTitle.classList.add('body-toc-heading');
      matchedEntries.forEach(({ node, target, level }) => {
        node.classList.add('body-toc-entry');
        node.setAttribute('data-article-toc-level', String(level));
        if (!target.matches('h1, h2, h3, h4, h5, h6')) {
          target.classList.add(level === 1 ? 'body-heading' : 'body-heading-secondary');
        }
      });
      return;
    }
  }

  // 没有现成目录时，根据明确的章/节标题或 HTML 标题自动生成。
  let headingCandidates = blocks.filter(node => {
    if (node.closest('.body-toc-heading, .body-toc-entry, .body-web-toc-entry')) return false;
    return articleHeadingLevel(node) > 0;
  });
  // 同一标题常同时出现在文章开头的提纲与正文中，目录只保留同一大标题
  // 下的首次出现项。案例汇编会在每个大标题下重复“裁判要旨 / 基本案情 /
  // 裁判结果”等栏目名，不能再用全局去重，否则第二部分起的小标题会全部丢失。
  {
    const seenHeadingKeys = new Set();
    let currentMajorKey = '';
    headingCandidates = headingCandidates.filter(node => {
      const key = normalizeArticleHeadingText(String(node.textContent || ''));
      if (!key) return false;
      if (articleTocLevel(node) === 1) currentMajorKey = key;
      const scopedKey = `${currentMajorKey}\u0000${key}`;
      if (seenHeadingKeys.has(scopedKey)) return false;
      seenHeadingKeys.add(scopedKey);
      return true;
    });
  }
  // “一、（一）1.（1）”多级编号：只有文章确实采用“一、二、”这种大标题
  // 编号体系时，才把深层编号行作为子标题纳入目录，避免普通列举项误入目录。
  const majorNumberedCount = headingCandidates.filter(node => (
    /^[一二三四五六七八九十百千零〇两]{1,3}[、.．]/
      .test(String(node.textContent || '').replace(/[\s\u00a0\u3000]+/g, ''))
  )).length;
  if (majorNumberedCount >= 2) {
    const usedMinorKeys = new Set(headingCandidates.map(node => (
      normalizeArticleHeadingText(String(node.textContent || ''))
    )));
    const minorBlocks = blocks.filter(node => {
      if (headingCandidates.includes(node)) return false;
      if (node.closest && node.closest('.body-toc-heading, .body-toc-entry, .body-web-toc-entry')) return false;
      if (minorNumberedHeadingLevel(node) <= 0) return false;
      const key = normalizeArticleHeadingText(String(node.textContent || ''));
      if (!key || usedMinorKeys.has(key)) return false;
      usedMinorKeys.add(key);
      return true;
    });
    if (minorBlocks.length) {
      headingCandidates = headingCandidates.concat(minorBlocks)
        .sort((a, b) => blocks.indexOf(a) - blocks.indexOf(b));
    }
  }
  // 超大型汇编若把数百个小标题全部铺进目录，反而无法使用。此时只保留
  // “编/章/部分”顶层结构；没有足够顶层结构则不自动生成目录。
  if (headingCandidates.length > 150) {
    headingCandidates = headingCandidates.filter(node => (
      /^第[一二三四五六七八九十百千零〇两\d]+(?:分编|编|章|部分)/
        .test(String(node.textContent || '').replace(/[\s\u00a0\u3000]+/g, ''))
    ));
  }
  if (headingCandidates.length > 120) headingCandidates = [];
  if (headingCandidates.length < 3) {
    // 未分章节的法律法规（全文只有具体条款、没有任何编/章/节或提纲
    // 标题）按“条文序号 + 该条文前十字 + 省略号”生成条文目录。
    buildUnchaptersedStatuteToc(root, blocks);
    return;
  }

  const tocHeading = document.createElement('p');
  tocHeading.className = 'body-toc-heading body-toc-generated';
  tocHeading.textContent = '目录';
  const fragment = document.createDocumentFragment();
  fragment.appendChild(tocHeading);

  headingCandidates.forEach(heading => {
    const level = articleTocLevel(heading);
    const entry = document.createElement('p');
    entry.className = 'body-toc-entry body-toc-generated';
    entry.setAttribute('data-article-toc-level', String(level));
    entry.textContent = articleTocText(heading);
    fragment.appendChild(entry);

    // 文章开头提纲页的条目在正文中通常有同名段落：跳转目标指向正文那一处，
    // 提纲页本身保持原样；没有同名段落时以条目自身为目标。
    const entryKey = normalizeArticleHeadingText(articleTocText(heading));
    const headingIndex = blocks.indexOf(heading);
    const target = headingIndex >= 0
      ? blocks.slice(headingIndex + 1).find(node => (
        normalizeArticleHeadingText(articleTocText(node)) === entryKey
      ))
      : null;
    const anchorNode = target || heading;
    if (anchorNode && !anchorNode.matches('h1, h2, h3, h4, h5, h6')) {
      anchorNode.classList.add(level === 1 ? 'body-heading' : 'body-heading-secondary');
    }
  });

  let tocAnchor = headingCandidates[0];
  while (tocAnchor && tocAnchor.parentNode && tocAnchor.parentNode !== root) tocAnchor = tocAnchor.parentNode;
  if (tocAnchor && tocAnchor.parentNode === root) root.insertBefore(fragment, tocAnchor);
  else root.appendChild(fragment);
}

/**
 * 中文条文序号转数值（“二十一”→21，“一〇三”→103），纯数字直接返回。
 * 无法解析时返回 null。
 */
function cnArticleNumberToInt(raw) {
  const s = String(raw || '').replace(/[\s\u00a0\u3000]+/g, '');
  if (!s) return null;
  if (/^\d+$/.test(s)) return Number(s);
  const DIGIT = { 零: 0, 〇: 0, 一: 1, 二: 2, 两: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9 };
  let total = 0;
  let section = 0;
  let number = 0;
  for (const ch of s) {
    if (ch === '十' || ch === '百' || ch === '千') {
      const base = ch === '十' ? 10 : ch === '百' ? 100 : 1000;
      section += (number || 1) * base;
      number = 0;
    } else if (ch === '万' || ch === '亿') {
      total = (total + section + number) * (ch === '万' ? 10000 : 100000000);
      section = 0;
      number = 0;
    } else {
      const digit = DIGIT[ch];
      if (digit === undefined) return null;
      number = digit;
    }
  }
  return total + section + number;
}

/**
 * 未分章节的法律法规智能目录：条文序号 + 该条文前十字 + 省略号。
 *
 * 支持“第X条”与“1.”两种条文编号（含序号独占一段、正文紧随其后的
 * 排版）；仅当全文没有任何编/章/节结构标题、条文数不少于 3 条、序号
 * 严格递增且条文覆盖正文主体时生成，避免普通文章中的法条引用和
 * “1.”列举被误生成为目录。
 */
function buildUnchaptersedStatuteToc(root, blocks) {
  // 有编/章/节/附则/附录结构标题的文章不适用条文目录规则。
  const hasStructuralHeading = blocks.some(node => {
    const compact = String(node.textContent || '').replace(/[\s\u00a0\u3000]+/g, '');
    return /^第[一二三四五六七八九十百千零〇两\d]+(?:分编|编|章|节|部分)/.test(compact)
      || /^(?:附则|附录)/.test(compact);
  });
  if (hasStructuralHeading) return false;

  const CN_SEQ_RE = /^第([一二三四五六七八九十百千零〇两\d]+)条([\s\u00a0\u3000]*)([\s\S]*)$/;
  const NUM_SEQ_RE = /^(\d{1,3})[.．]([\s\u00a0\u3000]*)([\s\S]*)$/;

  const findNextBodyBlock = from => {
    for (let j = from + 1; j < blocks.length; j += 1) {
      const cand = blocks[j];
      const cls = String(cand.className || '');
      if (cls.includes('body-toc') || cls.includes('body-image') || cls.includes('pdf-source-text')) continue;
      const t = String(cand.textContent || '').replace(/[\s\u00a0\u3000]+/g, '');
      if (!t) continue;
      if (CN_SEQ_RE.test(t) || NUM_SEQ_RE.test(t)) continue;
      return cand;
    }
    return null;
  };

  const items = [];
  blocks.forEach((node, index) => {
    const cls = String(node.className || '');
    if (cls.includes('body-toc') || cls.includes('body-image') || cls.includes('pdf-source-text')) return;
    const fullText = String(node.textContent || '').replace(/[\s\u00a0\u3000]+/g, ' ').trim();
    if (!fullText) return;

    const cnMatch = fullText.match(CN_SEQ_RE);
    if (cnMatch) {
      const number = cnArticleNumberToInt(cnMatch[1]);
      if (number === null) return;
      let bodyNode = node;
      let bodyText = String(cnMatch[3] || '').replace(/[\s\u00a0\u3000]+/g, '');
      if (!bodyText) {
        const next = findNextBodyBlock(index);
        if (!next) return;
        bodyNode = next;
        bodyText = String(next.textContent || '').replace(/[\s\u00a0\u3000]+/g, '');
      }
      items.push({ node, seqText: `第${cnMatch[1]}条`, number, bodyNode, bodyText, style: 'cn' });
      return;
    }

    if (/^\d{1,3}[.．]\d/.test(fullText)) return;
    const numMatch = fullText.match(NUM_SEQ_RE);
    if (numMatch) {
      let bodyNode = node;
      let bodyText = String(numMatch[3] || '').replace(/[\s\u00a0\u3000]+/g, '');
      if (!bodyText) {
        const next = findNextBodyBlock(index);
        if (!next) return;
        bodyNode = next;
        bodyText = String(next.textContent || '').replace(/[\s\u00a0\u3000]+/g, '');
      }
      items.push({ node, seqText: `${numMatch[1]}.`, number: Number(numMatch[1]), bodyNode, bodyText, style: 'num' });
    }
  });

  if (items.length < 3) return false;
  // 同一篇法规只使用一种条文编号，混用两种编号视为普通文章。
  const cnCount = items.filter(item => item.style === 'cn').length;
  if (cnCount > 0 && cnCount < items.length) return false;

  // 条文序号必须严格递增；正文不足 8 字的块不是有效条文。
  let prevNumber = null;
  const validItems = [];
  items.forEach(item => {
    if (item.bodyText.length < 8) return;
    if (prevNumber !== null && item.number <= prevNumber) return;
    prevNumber = item.number;
    validItems.push(item);
  });
  if (validItems.length < 3) return false;
  // “1.”条文编号必须从 1 开始；“第X条”允许从任意一条开始（节选）。
  if (validItems[0].style === 'num' && validItems[0].number !== 1) return false;

  // 条文序列（序号块 + 条文正文）至少覆盖正文三成，才认定全文由条款构成。
  const meaningfulBlocks = blocks.filter(node => {
    const cls = String(node.className || '');
    if (cls.includes('body-toc') || cls.includes('body-image') || cls.includes('pdf-source-text')) return false;
    return Boolean(String(node.textContent || '').replace(/[\s\u00a0\u3000]+/g, ''));
  }).length;
  if (meaningfulBlocks > 0 && validItems.length * 2 < meaningfulBlocks * 0.3) return false;

  const tocHeading = document.createElement('p');
  tocHeading.className = 'body-toc-heading body-toc-generated';
  tocHeading.textContent = '目录';
  const fragment = document.createDocumentFragment();
  fragment.appendChild(tocHeading);

  validItems.forEach((item, index) => {
    const excerpt = item.bodyText.slice(0, 10);
    const entry = document.createElement('p');
    entry.className = 'body-toc-entry body-toc-generated';
    entry.setAttribute('data-article-toc-level', '2');
    const targetKey = `statute-${index}`;
    entry.setAttribute('data-article-toc-target', targetKey);
    entry.textContent = `${item.seqText}${item.style === 'cn' ? ' ' : ''}${excerpt}${excerpt ? '…' : ''}`;
    fragment.appendChild(entry);
    item.node.setAttribute('data-article-toc-anchor', targetKey);
  });

  let tocAnchor = blocks[0];
  while (tocAnchor && tocAnchor.parentNode && tocAnchor.parentNode !== root) tocAnchor = tocAnchor.parentNode;
  if (tocAnchor && tocAnchor.parentNode === root) root.insertBefore(fragment, tocAnchor);
  else root.appendChild(fragment);
  return true;
}

/** 点击法规目录项后，在当前文章内滚动到对应章节并短暂高亮。 */
function jumpToArticleToc(link) {
  const articleRoot = link && link.closest('.tab-article-body-text, .detail-body, .tab-page-body');
  if (!articleRoot) return false;

  const targetKey = link.getAttribute('data-article-toc-target');
  if (targetKey === null) return false;
  const target = articleRoot.querySelector(`[data-article-toc-anchor="${targetKey}"]`);
  if (!target) return false;

  const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  target.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });

  if (target._articleTocHighlightTimer) clearTimeout(target._articleTocHighlightTimer);
  target.classList.remove('body-toc-target-flash');
  void target.offsetWidth;
  target.classList.add('body-toc-target-flash');
  target._articleTocHighlightTimer = setTimeout(() => {
    target.classList.remove('body-toc-target-flash');
    target._articleTocHighlightTimer = null;
  }, 1800);

  return false;
}

/**
 * 渲染左侧智能目录栏的目录项。targetKey 存在时可点击跳转到正文。
 * bodyElId 为目标正文容器（detail-body 或 tab-detail-body-*）的 id。
 */
function renderSidebarTocHtml(toc, bodyElId) {
  if (!Array.isArray(toc) || !toc.length) {
    return '<div class="sidebar-toc-empty">本文暂无目录</div>';
  }
  // 只有一个层级时，目录是平铺的章节列表，不需要用一级标题样式强调。
  // “前言/引言”等文章前置标题有时会被语义分类器标成二级，但在目录结构中
  // 与“一、二、三……”同属顶层，不能因此把平铺目录误判为多层目录。
  const tocLevels = new Set(toc.map(item => {
    const level = Number(item && item.level) || 1;
    const normalizedText = String(item && item.text || '').replace(/[\s\u00a0\u3000]+/g, '');
    return level > 1 && /^(?:前言|引言|序言|导言)$/.test(normalizedText) ? 1 : level;
  }));
  const isSingleLevel = tocLevels.size === 1;
  return toc.map(item => {
    const text = escapeHtml(String(item.text || ''));
    const level = Number(item.level) || 1;
    const levelCls = level >= 4 ? 'level-4' : (level === 3 ? 'level-3' : (level === 2 ? 'level-2' : 'level-1'));
    const singleLevelCls = isSingleLevel ? ' single-level' : '';
    if (item.targetKey !== null && item.targetKey !== undefined && item.targetKey !== '') {
      return `<a class="sidebar-toc-link ${levelCls}${singleLevelCls}" href="#" data-article-toc-target="${escapeHtml(String(item.targetKey))}"
        onclick="return jumpToSidebarToc(this, '${escapeHtml(String(bodyElId))}')" title="点击跳转到正文">${text}</a>`;
    }
    return `<span class="sidebar-toc-item ${levelCls}${singleLevelCls}">${text}</span>`;
  }).join('');
}

/** 点击侧栏智能目录项后，在正文容器内滚动到对应章节并短暂高亮。 */
function jumpToSidebarToc(link, bodyElId) {
  const targetKey = link && link.getAttribute('data-article-toc-target');
  if (targetKey === null) return false;

  let body = null;
  if (bodyElId) body = document.getElementById(bodyElId);
  if (!body) {
    const modalRoot = link && link.closest('.modal-detail');
    body = modalRoot ? modalRoot.querySelector('.detail-body') : null;
  }
  if (!body) return false;

  const target = body.querySelector(`[data-article-toc-anchor="${targetKey}"]`);
  if (!target) return false;

  const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  target.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });

  if (target._articleTocHighlightTimer) clearTimeout(target._articleTocHighlightTimer);
  target.classList.remove('body-toc-target-flash');
  void target.offsetWidth;
  target.classList.add('body-toc-target-flash');
  target._articleTocHighlightTimer = setTimeout(() => {
    target.classList.remove('body-toc-target-flash');
    target._articleTocHighlightTimer = null;
  }, 1800);

  return false;
}

/**
 * 渲染弹窗模式下左侧摘要栏（上半：摘要，下半：智能目录）。
 * 鼠标悬停某一区域时该区域自动展开占满整个侧栏。
 */
function renderModalDetailSidebar(summary, toc) {
  const el = $('detail-summary');
  if (!el) return;

  const hasSummary = Boolean(String(summary || '').trim());
  const hasToc = Array.isArray(toc) && toc.length > 0;
  el.classList.toggle('has-content', hasSummary || hasToc);

  el.innerHTML = `
    <div class="sidebar-panes" data-toc-empty="${hasToc ? 'false' : 'true'}">
      <section class="sidebar-pane pane-toc"
        onmouseenter="if(this.parentNode.dataset.tocEmpty!=='true') this.parentNode.dataset.expand='toc'"
        onmouseleave="if(this.parentNode.dataset.tocEmpty!=='true'&&this.parentNode.dataset.expand==='toc') delete this.parentNode.dataset.expand">
        <header class="sidebar-pane-header"><span class="sidebar-pane-title">智能目录</span></header>
        <div class="sidebar-pane-body sidebar-toc-list">${renderSidebarTocHtml(toc, 'detail-body')}</div>
      </section>
      <section class="sidebar-pane pane-summary"
        onmouseenter="if(this.parentNode.dataset.tocEmpty!=='true') this.parentNode.dataset.expand='summary'"
        onmouseleave="if(this.parentNode.dataset.tocEmpty!=='true'&&this.parentNode.dataset.expand==='summary') delete this.parentNode.dataset.expand">
        <header class="sidebar-pane-header">
          <span class="sidebar-pane-title">摘要</span>
          <button class="btn-edit-summary sidebar-summary-edit" id="summary-edit-btn" type="button" title="编辑摘要" onclick="enableEditSummary()">
            <svg width="13" height="13" viewBox="0 0 14 14"><path d="M3 10l8-8 3 3-8 8z" stroke="currentColor" stroke-width="1.4" fill="none"/><path d="M11 2v3M11 5h3" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>
            编辑
          </button>
        </header>
        <div class="sidebar-pane-body markdown-summary detail-summary-text">${
          hasSummary ? renderSummaryMarkdown(summary) : '<p class="sidebar-empty-hint">暂无摘要</p>'
        }</div>
      </section>
    </div>
  `;
}

/** 目录是否为空发生变化时复位悬停展开状态，并同步折叠标记。 */
function setSidebarTocEmptyState(panes, hasToc) {
  if (!panes) return;
  const isEmpty = !hasToc;
  if ((panes.dataset.tocEmpty === 'true') !== isEmpty) delete panes.dataset.expand;
  panes.dataset.tocEmpty = isEmpty ? 'true' : 'false';
}

/** 更新弹窗模式侧栏中的摘要区，保留智能目录与展开状态。 */
function renderLegacyDetailSummary(element, summary) {
  if (!element) return;
  const textEl = element.querySelector('.detail-summary-text');
  const hasSummary = Boolean(String(summary || '').trim());
  if (textEl) {
    textEl.innerHTML = hasSummary ? renderSummaryMarkdown(summary) : '<p class="sidebar-empty-hint">暂无摘要</p>';
  } else {
    element.innerHTML = `<div class="markdown-summary">${renderSummaryMarkdown(summary)}</div>`;
  }
  const hasToc = Boolean(element.querySelector('.sidebar-toc-link, .sidebar-toc-item'));
  element.classList.toggle('has-content', hasSummary || hasToc);
  setSidebarTocEmptyState(element.querySelector('.sidebar-panes'), hasToc);
}

/** 正文保存/更新后，仅刷新弹窗模式侧栏的智能目录，保留摘要与展开状态。 */
function refreshModalSidebarToc(toc) {
  const el = $('detail-summary');
  if (!el) return;
  const tocList = el.querySelector('.sidebar-toc-list');
  if (!tocList) return;
  tocList.innerHTML = renderSidebarTocHtml(toc, 'detail-body');
  setSidebarTocEmptyState(el.querySelector('.sidebar-panes'), Array.isArray(toc) && toc.length > 0);
  const hasSummary = Boolean(String(state.currentArticle?.summary || '').trim());
  el.classList.toggle('has-content', hasSummary || (Array.isArray(toc) && toc.length > 0));
}

/** 正文保存/更新后，仅刷新标签页侧栏的智能目录，保留摘要与展开状态。 */
function refreshTabSidebarToc(tabId, toc) {
  if (!tabId) return;
  const pageEl = document.getElementById(tabId);
  const tocList = pageEl?.querySelector('.sidebar-toc-list');
  if (!tocList) return;
  tocList.innerHTML = renderSidebarTocHtml(toc, `tab-detail-body-${tabId}`);
  setSidebarTocEmptyState(pageEl.querySelector('.sidebar-panes'), Array.isArray(toc) && toc.length > 0);
}

/**
 * 将旧版纯文本（含 <b>/<i>/<u> 标记）转为 HTML。
 *
 * 修复的问题：
 *  1. CRLF 换行（\r\n\r\n）无法被 \n{2,} 分段 → 改用通用正则
 *  2. \xa0（不换行空格）保留在文字中显示乱 → 统一替换为普通空格
 *  3. 段落内单换行被 join('') 丢弃 → 改用 join(' ') 保留间隔
 *  4. 极短纯字段名（≤10字、无标点）误入普通段落 → 额外识别为小标题
 *  5. 尊重后端/源文给出的双换行，避免前端再次合并标题、署名和目录项
 */
