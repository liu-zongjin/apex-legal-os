// Keep article text and inline formatting independent of web media choices.
function prepareArticleLayoutSource(root, isWebArticle, positions) {
  // Bind verified outline positions before removing spacers. The temporary
  // hints disappear when we build the new blocks and sanitize the result.
  if (positions?.length) {
    const blocks = root.querySelectorAll('p,h1,h2,h3,h4,h5,h6');
    const levels = new Map();
    for (const [index, level, line] of positions) {
      if (!blocks[index]) continue;
      if (!levels.has(index)) levels.set(index, []);
      levels.get(index).push([line ?? 0, level]);
    }
    for (const [index, entries] of levels) blocks[index].dataset.layoutLevels = JSON.stringify(entries);
  }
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
  if (isWebArticle && !root.querySelector('.body-web-import,.body-toc-entry')) markLegacyWebToc(root);
  for (const container of [root, ...root.querySelectorAll('.body-web-import,.body-web-block')]) {
    if (container.closest('table,figure,li,pre,.body-web-table,.body-web-toc')) continue;
    if (container.matches('.body-web-block,.body-web-import')
        && !container.querySelector('div,p,h1,h2,h3,h4,h5,h6,img,ol,ul,hr,figure,pre,table,blockquote,dl')
        && normalizeNoteLocatorText(container.textContent)) {
      const paragraph = document.createElement('p');
      paragraph.append(...container.childNodes);
      container.append(paragraph);
    }
    for (const block of [...container.children]) {
      // Some imports keep an entire illustrated post in a single paragraph.
      // Only detach stand-alone image lines. Embedded icons stay in place.
      if (block.matches('p:not([data-web-anchor],[data-layout-levels],[class*="toc"])') && block.querySelector('br')
          && block.querySelector('img') && normalizeNoteLocatorText(block.textContent)) {
        splitArticleLayoutImageLines(block);
      }
      if (block.matches('p:not([data-web-anchor])') && !normalizeNoteLocatorText(block.textContent)
          && !block.querySelector('img,a,hr,input,[data-web-anchor],table,figure,code,pre,mark')
          && !block.matches('[class*="toc"]')) block.remove();
    }
  }
  if (!isWebArticle) return false;
  return [root, ...root.querySelectorAll('.body-web-import')].map(markArticleLayoutFooter).some(Boolean);
}

function splitArticleLayoutImageLines(block) {
  const lines = [];
  let line = [];
  for (const node of block.childNodes) {
    if (node.nodeName === 'BR') {
      lines.push(line);
      line = [];
    } else line.push(node);
  }
  lines.push(line);
  if (lines.length < 2 || !lines.some(nodes => nodes.some(node => node.nodeName === 'IMG'
      || node.querySelector?.('img')) && !nodes.some(node => node.textContent.trim()))) return;
  for (const nodes of lines) {
    if (!nodes.length) continue;
    const row = block.cloneNode(false);
    row.append(...nodes);
    block.before(row);
  }
  block.remove();
}

function markArticleLayoutFooter(root) {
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

const layoutQuestion = /^(?:问题|提问|问|Q)\s*[一二三四五六七八九十百零〇\d]{0,4}\s*[：:、.．]/i;
const layoutAnswer = /^(?:答疑意见|答复意见|答复|答疑|解答|回答|答|A)\s*[一二三四五六七八九十百零〇\d]{0,4}\s*[：:]/i;
const layoutCaseLabel = /^【(?:基本案情|案情简介|裁判要旨|裁判理由|裁判结果|裁判观点|典型意义|争议焦点|相关法条|案例索引|律师评析)】/;
const layoutSentenceEnd = /[。！？!?；;][”’」』）】"']*$/;

function articleLayoutOrdinal(text) {
  const major = text.match(/^([一二三四五六七八九十百千零〇两]{1,6})[、．.]/);
  if (major && !/^[一二三四五六七八九十]+、[一二三四五六七八九十]+(?:审|次|项|条|款|人|个|级|类|方|部分|阶段|方面)/.test(text)) {
    return { kind: 'major', number: cnArticleNumberToInt(major[1]) };
  }
  const statute = text.match(/^第([一二三四五六七八九十百千零〇两\d]{1,6})条(?:之[一二三四五六七八九十\d]+)?(?!规定|所称|第|的)/);
  if (statute) return { kind: 'statute', number: cnArticleNumberToInt(statute[1]) };
  if (/^(?:[（(][一二三四五六七八九十百零〇两\d]{1,3}[）)]|\d{1,3}(?:[、)）]|[.．](?!\d)))/.test(text)) return {kind: 'item'};
  return null;
}

// A hint describes a source line, not every sentence within that line.
function articleLayoutHint(block, text, level, singleLine) {
  if (layoutQuestion.test(text) && (text.length <= 180 || /[？?]/.test(text.slice(0,180)))) return 'question';
  if (layoutAnswer.test(text)) return 'answer';
  if (level) return level === 1 ? 'h2' : 'h3';
  const ordinal = articleLayoutOrdinal(text);
  if (ordinal?.kind === 'statute') return 'clause';
  const explicit = singleLine && block.matches('h1,h2,h3,h4,h5,h6,.body-heading,.body-heading-secondary,.body-label-heading,.body-document-title');
  if (ordinal?.kind === 'item' && !explicit) return 'item';
  if (block.matches('.body-ai-layout.body-list-item')) return 'item';
  if (layoutCaseLabel.test(text)) return 'h3';
  if (text.length > 180) return '';
  if (block.matches('.body-ai-meta')) return 'meta';
  if (layoutSentenceEnd.test(text)) return '';
  const bold = singleLine && (block.style.fontWeight === 'bold' || Number(block.style.fontWeight) >= 600
    || block.querySelector('strong,b')?.textContent.trim() === text);
  const classification = classifyArticleBlockText(text, {explicitHeading: explicit, bold});
  if (classification === 'body-document-meta' || classification === 'body-meta-line' || isWebOutlineNoise(text)) return 'meta';
  if (singleLine && block.matches('h3,h4,h5,h6,.body-heading-secondary,.body-label-heading')) return 'h3';
  if (explicit || classification === 'body-heading') return 'h2';
  if (classification === 'body-label-heading' && !/[：:]$/.test(text)) return 'h3';
  if (/^第[一二三四五六七八九十百零〇\d]+节/.test(text)) return 'h3';
  if (singleLine && (block.style.textAlign === 'center' || block.matches('.body-centered,.body-ai-caption'))) return 'caption';
  if (singleLine && block.style.textAlign === 'right' && text.length < 70) return 'meta';
  return '';
}

function articleLayoutUnits(block) {
  // Keep offsets only for actual text nodes and candidate cuts. A long
  // paragraph must not allocate a DOM point for every code unit.
  const parts = [];
  let text = '';
  const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.nodeType !== Node.TEXT_NODE && node.nodeName !== 'BR') continue;
    const start = text.length;
    text += node.nodeName === 'BR' ? '\n' : node.data;
    parts.push({node, start, end: text.length});
  }
  const units = [];
  const levels = block.dataset.layoutLevels ? new Map(JSON.parse(block.dataset.layoutLevels)) : null;
  let part = 0, start = 0, from = [block, 0], lineEnd = 0;
  function cut(end, hint, boundary) {
    const value = text.slice(start, end).trim();
    if (!value) return false;
    while (parts[part].end < end) part++;
    const {node, start: offset} = parts[part];
    let to = [block, block.childNodes.length];
    if (end < text.length) {
      // An internal link or a footnote must never turn into two links.
      const protectedInline = node.parentElement?.closest('a,sup,sub,code,[data-web-anchor]');
      if (protectedInline && block.contains(protectedInline) && protectedInline !== block) return false;
      to = node.nodeName === 'BR'
        ? [node.parentNode, Array.prototype.indexOf.call(node.parentNode.childNodes, node) + 1]
        : [node, end - offset];
    }
    units.push({block, from, to, text: value, hint, boundary, remaining: lineEnd - start, whole: end >= lineEnd});
    start = end;
    from = to;
    return true;
  }
  const singleLine = !text.trim().includes('\n');
  let line = 0;
  for (const match of text.matchAll(/[^\n]*(?:\n|$)/g)) {
    const raw = match[0];
    const level = levels?.get(line++);
    const value = raw.trim();
    if (!value) continue;
    lineEnd = match.index + raw.trimEnd().length;
    let hint = articleLayoutHint(block, value, level, singleLine);
    let boundary = units.length ? 'line' : 'block';
    // Split at an attached label or answer. A colon in a question, time,
    // quotation or explanation does not by itself introduce a paragraph.
    const label = value.match(layoutCaseLabel)?.[0];
    if (label && value.length > label.length && cut(match.index + raw.indexOf(label) + label.length, 'h3', boundary)) {
      hint = '';
      boundary = 'body';
    }
    const stops = /[。！？；!?;]+[”’」』）】"']*|[.](?=\s)|[：:](?=\s*(?:[（(][一二三四五六七八九十\d]{1,3}[）)]|\d{1,3}[、.．]))|[ \t　](?=[（(][一二三四五六七八九十\d]{1,3}[）)])/gu;
    let quoteDepth = 0;
    let scanned = 0;
    for (const stop of raw.matchAll(stops)) {
      const end = stop.index + stop[0].length;
      if (match.index + end >= lineEnd) break;
      for (const char of raw.slice(scanned, end)) {
        if ('“「『'.includes(char)) quoteDepth++;
        if ('”」』'.includes(char)) quoteDepth = Math.max(0, quoteDepth - 1);
      }
      scanned = end;
      if (quoteDepth || (stop[0] === '.' && /^\s*\d{1,3}\.$/.test(text.slice(start, match.index + end)))) continue;
      const next = raw.slice(end, end + 24).trimStart();
      if (hint === 'question' && !layoutAnswer.test(next) && !layoutQuestion.test(next)) continue;
      if (cut(match.index + end, hint, boundary)) {
        hint = layoutAnswer.test(next) ? 'answer' : layoutQuestion.test(next) ? 'question' : '';
        boundary = '';
      }
    }
    cut(match.index + raw.length, hint, boundary);
  }
  // Include whitespace and empty inline nodes following the final line.
  if (units.length) units.at(-1).to = [block, block.childNodes.length];
  return units;
}

function collectArticleLayoutRuns(root) {
  const runs = [];
  function visit(container) {
    let run = [];
    for (const block of container.childNodes) {
      if (block.nodeType === Node.TEXT_NODE && !block.textContent.trim()) continue;
      if (block.nodeType !== Node.ELEMENT_NODE || block.matches(
        '[class*="body-toc"],.body-web-toc,.body-web-toc-entry,.body-web-toc-label,.body-web-table,.body-document-meta,.body-meta-line,.body-ai-extra,.body-empty'
      )) {
        run = [];
        continue;
      }
      // Keep each container independent. A plan can never move text across
      // a table, picture, native list, source outline or another container.
      if (block.matches('div.body-web-import,div.body-web-block,blockquote')) {
        visit(block);
        run = [];
        continue;
      }
      if (!block.matches('p,h1,h2,h3,h4,h5,h6') || block.querySelector('img,input,table,figure,pre,ol,ul,hr')
          || !normalizeNoteLocatorText(block.textContent)) {
        run = [];
        continue;
      }
      if (block.hasAttribute('data-web-anchor')) run = [];
      if (!run.length) runs.push(run);
      for (const unit of articleLayoutUnits(block)) run.push(unit);
    }
  }
  visit(root);
  return runs.filter(run => run.length);
}

function refineArticleLayout(runs, groups) {
  const proposals = new Map(groups);
  const roles = new Map();
  const units = runs.flat();
  const ordinals = units.map(unit => articleLayoutOrdinal(unit.text));
  const major = ordinals.flatMap((entry, i) => entry?.kind === 'major' ? [i] : []);
  const clauses = new Set();
  for (let i = 0; i < major.length;) {
    let end = i + 1;
    while (end < major.length && ordinals[major[end]].number === ordinals[major[end - 1]].number + 1) end++;
    const sequence = major.slice(i, end);
    if (sequence.length >= 2 && sequence.some(index => layoutSentenceEnd.test(units[index].text)
        || units[index].text.length > 50)) {
      sequence.forEach(index => clauses.add(index));
    }
    i = end;
  }

  let id = 0;
  for (const run of runs) {
    let length = 0;
    let current = '';
    for (const [index, unit] of run.entries()) {
      const {text, hint, boundary, remaining} = unit;
      const ordinal = ordinals[id];
      const previous = run[index - 1];
      const proposed = proposals.get(++id);
      const afterHeading = ['h2', 'h3', 'question', 'caption', 'meta'].includes(current);
      const complete = previous && layoutSentenceEnd.test(previous.text);
      let role = hint;
      if (clauses.has(id - 1) || ordinal?.kind === 'statute') role = 'clause';
      else if (ordinal?.kind === 'item' && !/^h[23]$/.test(hint)) role = 'item';
      else if (!role && ordinal?.kind === 'major') role = isMajorNumberedArticleHeading(text) ? 'h2' : 'clause';

      if (!role) {
        const bareLabel = previous && [layoutQuestion, layoutAnswer].some(pattern =>
          previous.text.match(pattern)?.[0] === previous.text);
        const continuation = previous && (bareLabel || /^[，,、；;。！？：”’」』）】]/.test(text)
          || (!boundary && /[；;]$/.test(previous.text)));
        const paragraph = !previous || afterHeading || boundary === 'body' || (boundary && complete)
          || (boundary && /[：:]$/.test(previous.text));
        if (continuation) role = '';
        else if (boundary && unit.whole && /^h[23]$/.test(proposed) && text.length <= 70
            && !layoutSentenceEnd.test(text) && !/[，,、：:]$/.test(text) && !isWebOutlineNoise(text)) role = proposed;
        else if (proposed === 'item' && (boundary || complete)) role = 'item';
        else if (paragraph || (boundary === 'block' && !/[，,、：:]$/.test(previous.text)
              && (proposed || previous.block.matches('.body-ai-layout')))) role = 'p';
        else if (complete && /^(?:首先|其次|再次|最后|综上所述|综上|第[一二三四五六七八九十])[，,]/.test(text)) role = 'p';
        else if (complete && remaining >= 45 && length >= 75 && current !== 'clause' && current !== 'item') {
          // Prefer a semantic break. For a very dense line also aim for
          // reasonably even paragraphs without stranding a short last sentence.
          const target = Math.min(180, (length + remaining) / 2);
          if (proposed === 'p' || (length + remaining > 250 && length + text.length / 2 >= target)) role = 'p';
        }
      }
      if (role) {
        roles.set(id, role);
        current = role;
        length = 0;
      }
      length += text.length;
    }
  }
  return roles;
}

function articleLayoutFragment(block, from, to) {
  const range = document.createRange();
  range.setStart(...from);
  range.setEnd(...to);
  const fragment = range.cloneContents();
  // Join broken Chinese lines without inserting an artificial gap. Preserve
  // word boundaries when a Latin word is followed by another Latin word.
  const walker = document.createTreeWalker(fragment, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  const breaks = [];
  let previous = '';
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.nodeName === 'BR') breaks.push(node);
    if (node.nodeType !== Node.TEXT_NODE) continue;
    const value = node.data.replace(/([a-z0-9])\r?\n(?=[a-z0-9])/gi, '$1 ').replace(/[\r\n]+/g, '');
    if (breaks.length && value) {
      if (/[a-z0-9]$/i.test(previous) && /^[a-z0-9]/i.test(value)) breaks[0].before(' ');
      breaks.splice(0).forEach(br => br.remove());
    }
    if (value !== node.data) node.data = value;
    if (value) previous = value;
  }
  breaks.forEach(br => br.remove());
  // cloneContents omits inline ancestors common to both endpoints.
  let inline = range.commonAncestorContainer;
  if (inline.nodeType === Node.TEXT_NODE) inline = inline.parentNode;
  for (; inline !== block; inline = inline.parentNode) {
    const wrapper = inline.cloneNode(false);
    wrapper.append(...fragment.childNodes);
    fragment.appendChild(wrapper);
  }
  // Carry paragraph-level emphasis across a join without copying source
  // widths, line heights or indentation into the new paragraph.
  const {style} = block;
  const emphasis = document.createElement('span');
  if (style.fontWeight === 'bold' || Number(style.fontWeight) >= 600) emphasis.style.fontWeight = style.fontWeight;
  if (style.fontStyle === 'italic') emphasis.style.fontStyle = style.fontStyle;
  if (style.textDecorationLine && style.textDecorationLine !== 'none') emphasis.style.textDecoration = style.textDecoration;
  if (style.backgroundColor) emphasis.style.backgroundColor = style.backgroundColor;
  if (style.color && (style.backgroundColor || !/^(?:black|white|rgb\((?:0, 0, 0|255, 255, 255)\))$/i.test(style.color))) {
    emphasis.style.color = style.color;
  }
  if (emphasis.hasAttribute('style')) {
    emphasis.append(...fragment.childNodes);
    fragment.append(emphasis);
  }
  return fragment;
}

function createArticleLayoutBlock(role, source) {
  const tag = role === 'question' ? 'h3' : /^h[23]$/.test(role) ? role : 'p';
  const node = document.createElement(tag);
  node.classList.add('body-ai-layout');
  if (role === 'item') node.classList.add('body-list-item');
  if (['question','answer','clause','meta','caption'].includes(role)) node.classList.add('body-ai-' + role);
  if (source.dataset.webAnchor) node.dataset.webAnchor = source.dataset.webAnchor;
  return node;
}

function applyArticleLayout(source, groups, media) {
  const root = source.cloneNode(true);
  const runs = collectArticleLayoutRuns(root);
  const roles = refineArticleLayout(runs, groups);
  let id = 0;
  for (const run of runs) {
    const output = document.createDocumentFragment();
    let paragraph;
    for (let index = 0; index < run.length;) {
      const {block, from, text} = run[index];
      const role = roles.get(id + 1);
      if (role) {
        paragraph = createArticleLayoutBlock(role, block);
        if (index && run[index - 1].block === block) paragraph.removeAttribute('data-web-anchor');
        output.appendChild(paragraph);
      } else if (/[a-z0-9]$/i.test(paragraph.textContent) && /^[a-z0-9]/i.test(text)) {
        paragraph.append(' ');
      }
      // Clone once per output range. Splitting on every candidate sentence
      // creates empty links and breaks continuous highlights on repeated runs.
      do { index++; id++; } while (run[index]?.block === block && !roles.has(id + 1));
      const fragment = articleLayoutFragment(block, from, run[index - 1].to);
      paragraph.appendChild(fragment);
    }
    for (let parent = run[0].block.parentElement; parent && parent !== root; parent = parent.parentElement) {
      if (parent.matches('.body-web-import,.body-web-block')) parent.classList.add('body-ai-flow');
    }
    run[0].block.before(output);
    for (const block of new Set(run.map(unit => unit.block))) block.remove();
  }
  for (const answer of root.querySelectorAll('.body-ai-answer')) {
    const first = document.createTreeWalker(answer, NodeFilter.SHOW_TEXT).nextNode();
    const label = first?.data.trimStart().match(layoutAnswer)?.[0];
    if (!label || first.parentElement.closest('strong,b')) continue;
    const lead = document.createElement('strong');
    const end = first.data.indexOf(label) + label.length;
    lead.textContent = first.data.slice(0, end);
    first.replaceWith(lead, first.data.slice(end));
  }
  if (media) cleanArticleLayoutMedia(root, media);
  return root.innerHTML;
}

// Stay below both service limits, prefer whole source paragraphs, and keep
// global fragment IDs independent of the model's per-request numbering.
function articleLayoutBatches(runs) {
  const batches = [];
  let batch, offset = 0;
  for (const run of runs) {
    let row;
    for (let i = 0; i < run.length;) {
      let end = i + 1;
      let size = run[i].text.length;
      while (end < run.length && !run[end].boundary && end - i < 320 && size + run[end].text.length <= 16000) {
        size += run[end++].text.length;
      }
      if (!batch || batch.size + size > 16000 || batch.count + end - i > 320) {
        batch = {offset, runs: [], hints: [], size: 0, count: 0};
        batches.push(batch);
        row = null;
      }
      if (!row) {
        row = [];
        batch.runs.push(row);
      }
      for (; i < end; i++) {
        const {text, hint, boundary} = run[i];
        row.push(text);
        offset++;
        batch.count++;
        if (hint || boundary) batch.hints.push([batch.count, hint || boundary]);
      }
      batch.size += size;
    }
  }
  return batches;
}

async function planArticleLayout(articleId, runs, retry, progress, stopped) {
  const batches = articleLayoutBatches(runs);
  const groups = [];
  let completed = 0;
  let reason = '';
  for (const [index, batch] of batches.entries()) {
    if (stopped()) return null;
    if (batch.size > 36000) {
      reason = '单个片段过长';
      continue;
    }
    progress(batches.length, index);
    try {
      const result = await apiFetch('/api/articles/' + articleId + '/layout/preview', {
        ...relationApiOptions({runs: batch.runs, hints: batch.hints, retry}), timeoutMs: 120000,
      });
      for (const [id, role] of result.groups) groups.push([batch.offset + id, role]);
      completed++;
    } catch (error) {
      // Unplanned fragments keep their local paragraph and outline rules.
      // Do not keep calling a failing or slow model for every remaining batch.
      reason = error.name === 'AbortError' ? 'AI 排版超时' : (error.message || 'AI 排版暂不可用');
      break;
    }
  }
  return {groups, completed, total: batches.length, reason};
}

function articleLayoutNoteLocations(root, notes) {
  const positions = new Map();
  for (const {note, match} of locateArticleNotes(root, notes).entries) {
    if (match) positions.set(note.id, match.startIndex);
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
    <div class="layout-controls">
      <div role="group" aria-label="对照正文" hidden>
        <button type="button" data-view="original">原文</button>
        <button type="button" data-view="local">本地排版</button>
        <button type="button" data-view="ai" disabled>AI 优化</button>
      </div>
      <p role="status" aria-live="polite"></p>
    </div>
    <section class="layout-media" aria-label="排版图片处理" hidden>
      <div class="layout-media-actions">
        <span data-media-summary></span>
        <button type="button" data-media-paint></button>
        <button type="button" data-keep-images>保留全部配图</button>
        <button type="button" data-media-review aria-controls="layout-media-list" aria-expanded="false">核对配图</button>
      </div>
      <div id="layout-media-list" data-media-list hidden></div>
    </section>
    <div class="case-timeline-modal-body" hidden>
      <div class="tab-article-body-text" tabindex="0" aria-label="排版后的正文"></div>
    </div>
    <footer class="case-timeline-modal-footer">
      <button class="btn-secondary" type="button" data-cancel>取消</button>
      <button class="btn-secondary" type="button" data-retry disabled>重新排版</button>
      <button class="btn-primary" type="button" data-apply disabled>确认替换正文格式</button>
    </footer>`;
  document.body.appendChild(dialog);
  const status = dialog.querySelector('[role="status"]');
  const controls = dialog.querySelector('[role="group"]');
  const mediaBar = dialog.querySelector('.layout-media');
  const modes = [...controls.querySelectorAll('button')];
  const preview = dialog.querySelector('.tab-article-body-text');
  const scroller = preview.parentElement;
  const cancel = dialog.querySelector('[data-cancel]');
  const retry = dialog.querySelector('[data-retry]');
  const apply = dialog.querySelector('[data-apply]');
  let candidate;
  let saving = false;
  let stale = false;
  let versions = {};
  let mode;
  let manual;
  let message;
  let media;
  let mediaBase;
  let generation = 0;

  function checkNotes(original, rendered, notes) {
    const before = articleLayoutNoteLocations(original, notes);
    const after = articleLayoutNoteLocations(rendered, notes);
    if ([...before].some(([id, position]) => after.get(id) !== position)) {
      throw new Error('这份排版会改变已有笔记的位置，请重新排版');
    }
  }

  function showVersion(name) {
    const version = versions[name];
    if (!version || saving) return;
    const scrollRange = scroller.scrollHeight - scroller.clientHeight;
    const progress = scrollRange > 0 ? scroller.scrollTop / scrollRange : 0;
    if (name !== mode || preview.firstElementChild !== version.view) {
      preview.replaceChildren(version.view);
      scroller.hidden = false;
      scroller.scrollTop = progress * (scroller.scrollHeight - scroller.clientHeight);
    }
    mode = name;
    candidate = name === 'original' ? null : version;
    mediaBar.hidden = !candidate || !(media?.photos.length || media?.decorations);
    preview.setAttribute('aria-label', candidate ? '排版后的正文' : '文章原文');
    controls.hidden = false;
    for (const button of modes) {
      button.disabled = !versions[button.dataset.view];
      button.setAttribute('aria-pressed', String(button.dataset.view === mode));
    }
    status.textContent = message || version.summary;
    apply.disabled = !candidate || stale || media?.busy || (!manual && retry.disabled);
  }

  for (const button of modes) button.onclick = () => {
    manual = true;
    showVersion(button.dataset.view);
  };

  async function generate(isRetry) {
    const token = ++generation;
    const stopped = () => token !== generation || !dialog.open;
    candidate = null;
    mode = null;
    manual = stale = false;
    versions = {};
    retry.disabled = apply.disabled = true;
    for (const button of modes) {
      button.disabled = true;
      button.setAttribute('aria-pressed', 'false');
    }
    mediaBar.hidden = controls.hidden = scroller.hidden = true;
    preview.replaceChildren();
    status.textContent = '正在读取正文和笔记…';
    try {
      const article = await apiFetch(`/api/articles/${articleId}`);
      if (stopped()) return;
      dialog.querySelector('header p').textContent = article.title || '';
      const base = article.content || '';
      const source = document.createElement('div');
      source.append(articleBodyTemplate(base, true).content);
      const web = article.source_type === 'url' || !!source.querySelector('.body-web-import');
      const separatedExtras = prepareArticleLayoutSource(source, web, article.toc_positions);
      const runs = collectArticleLayoutRuns(source);
      if (!runs.length) {
        status.textContent = !base || (!normalizeNoteLocatorText(source.textContent) && !source.querySelector('img,table,figure,input')) ? '文章正文为空。'
          : '未找到可调整的正文段落。图片、表格、目录和原生列表保留原格式。';
        return;
      }
      const notes = await apiFetch(`/api/notes/${articleId}`);
      if (stopped()) return;
      const original = document.createElement('div');
      original.append(renderStoredArticleBody(article).fragment);
      const text = normalizeNoteLocatorText(original.textContent);
      if (text !== normalizeNoteLocatorText(source.textContent)) throw new Error('原文与阅读内容不一致，已停止排版');
      if (web && source.querySelector('img')) status.textContent = '正在本机检查配图与装饰色块…';
      const prepared = web ? await prepareArticleLayoutMedia(source, article.title || '', stopped,
        base === mediaBase ? media : null) : null;
      if (stopped()) return;
      media = prepared;
      mediaBase = base;

      function makeView(rendered) {
        const view = rendered.cloneNode(true);
        applyArticleNoteAnchors(view, notes);
        // Previews are read-only. Neither reader controls nor note badges
        // belong in the document sent to the content endpoint.
        view.querySelectorAll('a,[onclick],[data-note-id]').forEach(node => {
          for (const attr of ['href','onclick','role','tabindex']) node.removeAttribute(attr);
        });
        return view;
      }
      function buildVersion(groups) {
        const content = sanitizeBodyHtml(applyArticleLayout(source, groups, media));
        const rendered = document.createElement('div');
        const result = renderStoredArticleBody({content, source_type: article.source_type});
        rendered.append(result.fragment);
        if (media) checkArticleLayoutImages(rendered, media.expected);
        if (text !== normalizeNoteLocatorText(rendered.textContent)) throw new Error('排版未能完整保留原文，已停止替换');
        checkNotes(original, rendered, notes);
        const paragraphs = rendered.querySelectorAll('p.body-ai-layout').length;
        const headings = rendered.querySelectorAll('h2.body-ai-layout,h3.body-ai-layout').length;
        const summary = [headings && headings + ' 个标题', paragraphs && paragraphs + ' 个段落',
          separatedExtras && '已标出网页附带内容', '文字顺序一致'].filter(Boolean).join(' · ');
        return {base, content, original, web, groups, view:makeView(rendered), summary};
      }
      versions.original = {view: makeView(original), summary: '正在对照原文，尚未替换正文'};
      versions.local = buildVersion([]);
      if (media) bindArticleLayoutMedia(dialog, media, articleId, () => {
        try {
          versions.local = buildVersion([]);
          if (versions.ai) versions.ai = buildVersion(versions.ai.groups);
          showVersion(mode);
        } catch (error) {
          stale = apply.disabled = true;
          status.textContent = message = error.message || '配图核对失败，请重新排版';
        }
      }, () => !dialog.open || !mode || media !== prepared || saving);
      message = 'AI 正在排版。点击「本地排版」可直接选用当前版本。';
      showVersion('local');
      const plan = await planArticleLayout(articleId, runs, isRetry, (total, index) => {
        if (total > 1) status.textContent = message = `AI 正在排版 · 第 ${index + 1} / ${total} 部分`;
      }, stopped);
      if (stopped()) return;
      if (plan.completed) versions.ai = buildVersion(plan.groups);
      message = plan.reason ? (plan.completed
        ? `AI 完成 ${plan.completed} / ${plan.total} 部分，其余使用本地排版。${plan.reason}`
        : `${plan.reason}。可选用本地排版，或重新排版。`) : '';
      retry.disabled = false;
      showVersion(manual ? mode : versions.ai ? 'ai' : 'local');
    } catch (error) {
      if (stopped()) return;
      message = error.message || '排版失败，请重试';
      status.textContent = message;
      if (versions.local) {
        retry.disabled = false;
        showVersion(mode);
      }
    } finally {
      if (!stopped()) retry.disabled = false;
    }
  }

  apply.onclick = async () => {
    if (!candidate || saving || stale || media?.busy || _readerFormatSaving) return;
    generation++;
    saving = true;
    mediaBar.inert = true;
    _readerFormatSaving = true;
    modes.forEach(button => button.disabled = true);
    cancel.disabled = retry.disabled = apply.disabled = true;
    status.textContent = '正在保存排版…';
    let saved;
    try {
      const notes = await apiFetch(`/api/notes/${articleId}`);
      const cleanPreview = document.createElement('div');
      cleanPreview.innerHTML = renderBodyContent(candidate.content, candidate.web);
      if (media) checkArticleLayoutImages(cleanPreview, media.expected);
      checkNotes(candidate.original, cleanPreview, notes);
      saved = await apiFetch(`/api/articles/${articleId}/content`, {
        ...relationApiOptions({content: candidate.content, base_content: candidate.base}), method: 'PUT', timeoutMs: 45000,
      });
      _syncReaderArticleContent(articleId, saved.content);
      // The stored outline refers to block indices in the previous revision.
      for (const article of [tab.data?.article, state.currentArticle]) {
        if (Number(article?.id) === articleId) delete article.toc_positions;
      }
      _readerSelectionContext = null;
      const root = $(`tab-detail-body-${tabId}`);
      if (root) {
        _readerFormatHistory.delete(root);
        const result = renderBodyContentWithToc(saved.content, candidate.web);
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
        status.textContent = message = error.message || '保存失败，请重试';
        stale = error.status === 409;
        apply.disabled = stale;
      }
    } finally {
      saving = false;
      mediaBar.inert = false;
      _readerFormatSaving = false;
      cancel.disabled = retry.disabled = false;
      modes.forEach(button => button.disabled = !versions[button.dataset.view]);
    }
  };
  retry.onclick = () => generate(true);
  cancel.onclick = () => dialog.close();
  dialog.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || event.isComposing) return;
    event.preventDefault();
    event.stopPropagation();
    if (!saving) dialog.close();
  });
  dialog.addEventListener('cancel', event => { if (saving) event.preventDefault(); });
  dialog.addEventListener('close', () => { dialog.remove(); trigger?.focus(); }, {once:true});
  dialog.showModal();
  generate(false);
}
