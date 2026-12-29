// Each sample draws its own chapter treatment. No text from a sample is
// copied into the article, and changing editions never requests a new plan.
const articleLayoutEditions = [
  ['journal', '法学期刊', '宋体 · 朱红标题',
    '<path d="M4 8h8m8 0h8" stroke="currentColor"/><rect x="13" y="5" width="6" height="6" rx="1"/><path d="M7 14h18v2H7z"/>'],
  ['column', '深蓝专栏', '蓝底 · 左对齐',
    '<rect x="4" y="5" width="24" height="8" rx="1"/><path d="M7 9h11" stroke="white" stroke-width="1.5"/><path d="M4 15h13v2H4z"/>'],
  ['study', '要点精读', '分节 · 金色标记',
    '<path d="M4 5h4v5H4zm6 1h15v3H10z"/><path d="M4 13h19v4H4z" fill="var(--edition-mark)"/><path d="M4 14h17v1H4z"/>'],
  ['book', '书卷长读', '暖纸 · 书页留白',
    '<path d="M16 4l2.5 2.5L16 9l-2.5-2.5zM7 12h18v2H7z"/><path d="M11 16h10" stroke="currentColor"/>'],
  ['plain', '简洁', '常规 · 少装饰',
    '<path d="M4 6h18v3H4zm0 6h12v2H4z"/>'],
];

function bindArticleLayoutEditions(strip, style, stored, changed) {
  style.edition = articleLayoutEditions.some(([id]) => id === stored) ? stored : 'journal';
  for (const [id, label, description, sample] of articleLayoutEditions) {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.edition = id;
    button.setAttribute('aria-label', label);
    button.setAttribute('aria-pressed', String(style.edition === id));
    button.title = description;
    button.innerHTML = '<svg aria-hidden="true" viewBox="0 0 32 36" fill="currentColor">' + sample
      + '<path d="M4 21h24M4 24h24M4 27h24M4 30h14" stroke="currentColor" opacity=".5"/></svg>'
      + '<span>' + label + '<small>' + description + '</small></span>';
    button.onclick = () => {
      if (style.edition === id) return;
      style.edition = id;
      for (const item of strip.children) item.setAttribute('aria-pressed', String(item === button));
      changed();
    };
    strip.append(button);
  }
}

function styleArticleLayoutParagraphs(root, {edition, ...style}) {
  for (const block of root.querySelectorAll('.body-ai-layout')) {
    for (const token of [...block.classList]) {
      if (token.startsWith('body-edition-')) block.classList.remove(token);
    }
    block.classList.add('body-edition-' + edition);
    if (block.matches('p.body-ai-paragraph')) Object.assign(block.style, style);
  }
}

// Mark an original leading phrase across split inline runs without moving
// text, splitting a link or disturbing marks, emphasis and source anchors.
function markArticleLayoutCue(block) {
  const text = block.textContent;
  const label = /^【?(?:裁判要旨|裁判观点|裁判规则|争议焦点|核心观点|要旨|摘要|编者按|实务提示|结论|关键词)】?[：:]/;
  const statute = /^第[一二三四五六七八九十百千零〇\d]+条(?:之[一二三四五六七八九十\d]+)?/;
  const point = /^(?:第[一二三四五六七八九十]+(?:层|步|点|方面)?|其[一二三四五六七八九十]|首先|其次|再次|最后|综上所述)[，、：:](?:[^，,。；;！？：:]{3,35}[。；：])?/;
  const cue = text.match(block.matches('.body-ai-clause') ? statute : label)?.[0] || text.match(point)?.[0];
  if (!cue) return;
  const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
  let left = cue.length;
  const nodes = [];
  for (let word = walker.nextNode(); word && left > 0; word = walker.nextNode()) {
    if (!word.length) continue;
    if (word.parentElement.closest('a,code,sup,sub,mark')) return;
    nodes.push([word, Math.min(left, word.length)]);
    left -= word.length;
  }
  for (const [word, length] of nodes) {
    if (word.length > length) word.splitText(length);
    const span = document.createElement('span');
    span.className = 'body-ai-cue';
    word.before(span);
    span.append(word);
  }
}

// Some publishers tag the column label, byline and disclaimer as h2.
// Require the real article title and neighboring credit lines to agree.
function markArticleLayoutFrontMatter(root, title) {
  const blocks = [...root.querySelectorAll('.body-ai-layout')].slice(0, 12);
  const compact = node => normalizeArticleHeadingText(node?.textContent);
  const name = normalizeArticleHeadingText(title);
  let headline = blocks.find(block => block.matches('h2') && compact(block).length >= 8
    && name.includes(compact(block)) && !articleLayoutOrdinal(compact(block)));
  if (!headline) headline = blocks.find(block => block.matches('h2:has(+ .body-ai-caption)')
    && !articleLayoutOrdinal(compact(block)));
  if (!headline) return;
  headline.classList.add('body-ai-title');
  const index = blocks.indexOf(headline);
  const previous = blocks[index - 1];
  function credit(block, role) {
    const line = document.createElement('p');
    line.className = 'body-ai-layout body-ai-meta body-ai-' + role;
    if (block.dataset.webAnchor) line.dataset.webAnchor = block.dataset.webAnchor;
    line.append(...block.childNodes);
    block.replaceWith(line);
    return line;
  }
  if (previous && previous.matches('h2,.body-ai-meta') && compact(previous).length <= 12
      && name.includes('【' + compact(previous) + '】')) credit(previous, 'series');
  for (const block of blocks.slice(0, index)) {
    if (block.matches('.body-ai-paragraph') && index <= 4) block.classList.add('body-ai-preface');
  }
  const author = blocks[index + 1], bio = blocks[index + 2], note = blocks[index + 3];
  if (!author?.matches('h2,.body-ai-meta') || !/^[\u3400-\u9fff·]{2,7}$/.test(compact(author))
      || !name.includes(compact(author)) || !bio?.matches('.body-ai-caption,.body-ai-meta')
      || !/(?:法院|法官|检察|律师|大学|学院|研究员|研究所|教授)/.test(compact(bio))) return;
  const byline = credit(author, 'author');
  const affiliation = credit(bio, 'affiliation');
  const disclaimer = /^[（(]?本文仅代表.{0,12}观点[）)]?$/.test(compact(note)) ? credit(note, 'disclaimer') : null;
  const portrait = byline.previousElementSibling;
  if (!byline.closest('.body-web-import') || !portrait?.matches('p,h1,h2') || portrait.textContent.trim()
      || portrait.querySelectorAll('img').length !== 1 || portrait.querySelector('a,input,table,figure,[data-web-anchor]')
      || byline.nextElementSibling !== affiliation) return;
  const group = document.createElement('div');
  group.className = 'body-web-block body-ai-byline';
  portrait.before(group);
  group.append(portrait, byline, affiliation);
  if (disclaimer && group.nextElementSibling === disclaimer) group.append(disclaimer);
}
