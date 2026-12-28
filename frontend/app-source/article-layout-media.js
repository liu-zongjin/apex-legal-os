// Web layout only. Match occurrences, not URLs: one picture may also be
// embedded in a figure or data table where it must remain untouched.
const layoutProtectedMedia = 'figure,figcaption,caption,a,li,blockquote,pre,code,mark,dl,[data-web-anchor],'
  + '.body-web-toc,.body-web-toc-entry,.body-toc-entry,.pdf-page,.pdf-page-gallery,'
  + '[class*="chart" i],[class*="diagram" i],[class*="legend" i],[class*="caption" i],[class*="graph-" i]';

function articleLayoutPainted(node) {
  const color = node.style.backgroundColor;
  return color && color !== 'transparent' && !/^rgba\(.*,\s*0\)$/.test(color);
}

// A common cover template uses a borderless blank swatch next to one
// photograph. Require the whole pattern, never trim cells out of a data grid.
function articleLayoutCoverTable(table) {
  if (!table.closest('.body-web-import') || table.parentElement.closest('table,' + layoutProtectedMedia)
      || table.rows.length !== 1 || table.rows[0].cells.length !== 2 || table.textContent.trim()
      || table.querySelector('table,th,thead,tfoot,colgroup,[rowspan],[colspan],a,figure,[data-web-anchor],input,hr,mark')
      || table.querySelectorAll('img').length !== 1) return false;
  const cells = [...table.rows[0].cells];
  const blank = cells.find(cell => !cell.querySelector('img'));
  return cells.every(cell => cell.style.borderStyle === 'none')
    && articleLayoutPainted(blank) && !articleLayoutPainted(cells.find(cell => cell !== blank));
}

function articleLayoutMediaPositions(root) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  const images = [];
  let text = '';
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.nodeType === Node.TEXT_NODE) text += normalizeNoteLocatorText(node.data);
    else if (node.nodeName === 'IMG') images.push({image:node, index:images.length, offset:text.length});
  }
  return {text, images};
}

function articleLayoutPhotoContext(images, text, title, item) {
  const {image, index, offset} = item;
  const table = image.closest('table');
  const row = image.closest('p,h1,h2,h3,h4,h5,h6,td,.body-web-block');
  const label = image.alt.trim();
  const source = image.dataset.original || image.getAttribute('src') || '';
  if (image.closest(layoutProtectedMedia) || (table && !articleLayoutCoverTable(table))
      || (row && (row.textContent.trim() || row.querySelectorAll('img').length !== 1 || row.querySelector('[data-web-anchor],a,input')))
      || image.title || !/^(?:图片|图像|image|photo|配图|封面(?:图)?|题图|装饰图|背景图)?$/i.test(label)
      || /(?:\/api\/article-images\/|\/pdf-preview|chart|diagram|figure|screenshot|示意图|图表|截图|[.=/](?:gif|svg)\b)/i.test(source)
      || images[index-1]?.offset === offset || images[index+1]?.offset === offset) return null;

  const before = text.slice(Math.max(0, offset - 120), offset);
  const after = text.slice(offset, offset + 120);
  // Repeated gallery images, captions and references take precedence even
  // when the picture is at the very beginning or end of the article.
  const reference = /(?:[如见附参下上本此该原]图|图[中为示表解例一二三四五六七八九十0-9（(：:－-]|(?:结构|关系|流程|示意|路径|统计|对比|架构|分布|示例|现场|证据|截|实景|实物|时序|趋势|柱状|折线|交易)图|图说|[上如见下]表|表[一二三四五六七八九十0-9]|照片|影印件|扫描件|附件|所示|二维码|图注|图源|数据来源|figure\s*\d|fig\.\d)/i;
  if (reference.test(before) || reference.test(after) || /(?:如下|请看|详见)[：:]?$/.test(before)
      || /(?:摄影|图集|图解|图说|图示|示意图|现场勘查|照片|画册|图片证据)/.test(title)) return null;

  const cover = index === 0 && text.length > 260 && (
    (offset < 140 && (table || /(?:^|[。！？】/])一[、.．]|第一(?:章|节|部分)|引言|前言/.test(after)
      || (after.length >= 12 && title.replace(/\s/g, '').includes(after.slice(0,12)))))
    || (offset < 1800 && offset < text.length * .2 && /目[录次]/.test(text.slice(0, offset))
      && /一[、.．]|第一(?:章|节|部分)|引言/.test(after)));
  const tail = index === images.length - 1 && offset > 240 && text.length - offset < 240
    && (/文章(?:编辑|校对)|责任编辑|素材(?:均)?来源|版权归|如有侵权|编辑[｜|：:]|排版[｜|：:]/.test(after)
      || /免责声明|仅供(?:学习|讨论|交流|参考)|不构成.*意见|版权所有/.test(before));
  if (table && !cover) return null;
  const position = cover ? '篇首配图' : tail ? '文末配图' : /^(?:封面图?|题图|装饰图|背景图)$/.test(label) ? label : '';
  return {before, after, position};
}

// Detect straight, high-contrast axes even over a textured background.
function articleLayoutHasAxes(pixels, width, height) {
  const vertical = new Uint16Array(width);
  const contrast = (i,j) => Math.abs(pixels[i] - pixels[j]) + Math.abs(pixels[i+1] - pixels[j+1])
    + Math.abs(pixels[i+2] - pixels[j+2]) > 160;
  let across = false, down = false;
  for (let y = 1; y < height; y++) {
    let run = 0;
    for (let x = 1; x < width; x++) {
      const i = (y * width + x) * 4;
      run = contrast(i, i - width * 4) ? run + 1 : 0;
      vertical[x] = contrast(i, i - 4) ? vertical[x] + 1 : 0;
      if (run >= width / 5) across = true;
      if (vertical[x] >= height / 5) down = true;
      if (across && down) return true;
    }
  }
  return false;
}

// Flat palettes, pale documents, line art and transparency stay put.
function articleLayoutPhotoSample(image) {
  const width = image.naturalWidth, height = image.naturalHeight;
  if (!image.complete || !width || !height) return null;
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d', {willReadFrequently:true});
  if (!ctx) return null;
  function draw(w, h) {
    canvas.width = w;
    canvas.height = h;
    ctx.drawImage(image, 0, 0, w, h);
    return ctx.getImageData(0, 0, w, h).data;
  }
  try {
    // Use two passes. A single large reduction aliases dense cityscapes
    // into high-contrast edges, with different results in WebKit and Chromium.
    const detail = draw(256, 192);
    if (articleLayoutHasAxes(detail, 256, 192)) return null;
    ctx.globalCompositeOperation = 'copy';
    ctx.drawImage(canvas, 0, 0, 128, 96);
    const pixels = ctx.getImageData(0, 0, 128, 96).data;
    const count = pixels.length / 4;
    const palette = new Uint16Array(4096);
    let peak = 0, colors = 0, white = 0, flat = 0, sharp = 0;
    for (let i = 0; i < pixels.length; i += 4) {
      const r = pixels[i], g = pixels[i+1], b = pixels[i+2];
      if (pixels[i+3] < 250) return null;
      const key = (r >> 4) * 256 + (g >> 4) * 16 + (b >> 4);
      if (!palette[key]) colors++;
      peak = Math.max(peak, ++palette[key]);
      if (Math.min(r,g,b) > 235) white++;
      if (i < 512 || i % 512 === 0) continue;
      const edge = Math.max(Math.abs(r-pixels[i-4]), Math.abs(g-pixels[i-3]), Math.abs(b-pixels[i-2]),
        Math.abs(r-pixels[i-512]), Math.abs(g-pixels[i-511]), Math.abs(b-pixels[i-510]));
      if (edge <= 4) flat++;
      if (edge > 110) sharp++;
    }
    // Check every original pixel before declaring a solid raster. Downsampling
    // alone can erase hairlines and small differences in a diagram.
    const solid = colors === 1 && width * height <= 1500000 && Math.max(width,height) <= 4096
      && draw(width,height).every((value, i, all) => value === all[i % 4]);
    if (!solid && (Math.min(width,height) < 180 || Math.max(width/height,height/width) > 2.4
        || colors < 115 || peak > count * .38 || flat > count * .56
        || white > count * .16 || sharp > count * .055)) return null;
    const scale = Math.min(1, 512 / Math.max(width,height));
    canvas.width = Math.max(1, Math.round(width * scale));
    canvas.height = Math.max(1, Math.round(height * scale));
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
    return {solid, thumbnail:canvas.toDataURL('image/jpeg', .82)};
  } catch (error) {
    // Cross-origin or undecodable images are always retained.
    if (error instanceof DOMException) return null;
    throw error;
  } finally {
    canvas.width = canvas.height = 0;
  }
}

async function prepareArticleLayoutMedia(root, title, stopped, previous) {
  const {text, images} = articleLayoutMediaPositions(root);
  const photos = [];
  const media = {sources:images.map(({image}) => image.getAttribute('src')), photos, decorations:0, trim:previous?.trim ?? true};
  const possible = [];
  for (const item of images) {
    const context = articleLayoutPhotoContext(images, text, title, item);
    if (context && (possible.length < 23 || item.index === images.length - 1)) possible.push({...item, ...context});
  }
  // Reuse the reader's image requests. A slow source must not block layout.
  const loading = possible.filter(({image}) => !image.complete);
  if (loading.length) {
    let timer;
    await Promise.race([
      Promise.allSettled(loading.map(({image}) => image.decode())),
      new Promise(resolve => { timer = setTimeout(resolve, 2000); }),
    ]);
    clearTimeout(timer);
  }
  for (const {image, index, before, after, position} of possible) {
    if (stopped()) break;
    const sample = articleLayoutPhotoSample(image);
    if (!sample) continue;
    const reason = sample.solid ? '纯色图片' : position;
    const choice = previous?.photos.find(item => item.index === index);
    photos.push({index, before, after, ...sample, cover:!!image.closest('table'),
      reason:choice?.reason || reason || '正文配图', remove:choice?.remove ?? !!reason});
  }
  return media;
}

function checkArticleLayoutImages(root, expected) {
  const images = [...root.querySelectorAll('img')];
  if (images.length !== expected.length || images.some((img,i) => img.getAttribute('src') !== expected[i])) {
    throw new Error('无法核对原图顺序，已停止替换');
  }
  return images;
}

function cleanArticleLayoutMedia(root, media) {
  const images = checkArticleLayoutImages(root, media.sources);
  const remove = new Set(media.photos.filter(item => item.remove).map(item => item.index));
  let decorations = 0;
  for (const [index, image] of images.entries()) {
    const table = image.closest('table');
    if (table && media.photos.some(item => item.index === index && item.cover) && articleLayoutCoverTable(table)) {
      decorations++;
      if (media.trim) {
        const paragraph = document.createElement('p');
        paragraph.className = 'body-image';
        paragraph.appendChild(image);
        const wrapper = table.parentElement;
        if (wrapper.matches('.body-web-table') && wrapper.childElementCount === 1 && !wrapper.textContent.trim()) {
          wrapper.replaceWith(paragraph);
        } else table.replaceWith(paragraph);
      }
    }
    if (remove.has(index)) image.remove();
  }
  // Empty color stripes often sit several levels below a wrapper with fixed
  // height or a border. Collapse only whitespace-only branches, inside out.
  const protect = 'table,' + layoutProtectedMedia;
  for (const node of [...root.querySelectorAll('div.body-web-block,p,span')].reverse()) {
    if ((node.childElementCount && node.querySelector(':scope > :not(br)')) || node.textContent.trim()
        || node.closest(protect)) continue;
    const painted = articleLayoutPainted(node) || (node.style.borderStyle && node.style.borderStyle !== 'none');
    // A swatch beside its label, a percentage bar, or a series of adjacent
    // swatches can carry data even without any text inside the node itself.
    if (painted && (node.parentElement.closest('p,h1,h2,h3,h4,h5,h6')
        || (node.matches('span') && node.parentElement.textContent.trim())
        || /%$/.test(node.style.width) && parseFloat(node.style.width) < 100
        || [node.previousElementSibling, node.nextElementSibling].some(sibling =>
          sibling && articleLayoutPainted(sibling) && !sibling.textContent.trim()))) continue;
    if (painted) decorations++;
    if (media.trim || !painted) node.remove();
  }
  media.decorations = decorations;
  media.expected = media.sources.filter((src, i) => !remove.has(i));
}

// Keep choices in the dialog, never on article nodes. Both layout versions
// read the same choices, including while the text model is still working.
function bindArticleLayoutMedia(dialog, media, articleId, changed, stopped) {
  const bar = dialog.querySelector('.layout-media');
  const toggle = bar.querySelector('[data-media-review]');
  const list = bar.querySelector('[data-media-list]');
  const summary = bar.querySelector('[data-media-summary]');
  const items = [];
  const keepAll = bar.querySelector('[data-keep-images]');
  const paint = bar.querySelector('[data-media-paint]');
  const checks = [];
  media.busy = false;
  list.replaceChildren();
  list.hidden = true;
  toggle.setAttribute('aria-expanded','false');
  toggle.onclick = () => {
    list.hidden = !list.hidden;
    toggle.setAttribute('aria-expanded', String(!list.hidden));
    update();
  };
  toggle.textContent = '核对配图';
  toggle.hidden = !media.photos.length;
  paint.hidden = !media.decorations;
  function update() {
    const removed = media.photos.filter(item => item.remove);
    const count = removed.length;
    summary.textContent = [media.decorations && (media.trim ? '已清理装饰色块' : '已保留装饰色块'),
      media.photos.length && (count ? '拟移除 ' + count + ' 张配图' : '配图全部保留')].filter(Boolean).join(' · ');
    paint.textContent = media.trim ? '保留色块' : '清理色块';
    keepAll.hidden = !count || media.photos.length < 2;
    toggle.replaceChildren();
    if (list.hidden) {
      for (const item of removed.slice(0,3)) {
        const thumbnail = document.createElement('img');
        thumbnail.src = item.thumbnail;
        thumbnail.alt = '';
        toggle.append(thumbnail);
      }
    }
    toggle.append(list.hidden ? '核对配图' : '收起配图');
    for (const {item, card, label, button} of items) {
      label.textContent = '图 ' + (item.index + 1) + ' · ' + item.reason;
      card.classList.toggle('will-remove', item.remove);
      button.textContent = item.remove ? '恢复' : '移除';
      button.setAttribute('aria-label', button.textContent + '第 ' + (item.index + 1) + ' 张图');
      card.querySelector('small').textContent = item.remove ? '拟移除' : '保留';
    }
  }
  function change() {
    changed();
    update();
  }
  paint.onclick = () => { media.trim = !media.trim; change(); };
  keepAll.onclick = () => {
    for (const item of media.photos) { item.remove = false; item.manual = true; }
    change();
  };
  const hint = document.createElement('p');
  hint.textContent = '图表和有图注的图片优先保留。点「AI 判断」会将该图的缩略图、标题及相邻文字发送给摘要模型。';
  hint.hidden = media.photos.every(item => item.solid);
  list.appendChild(hint);
  for (const item of media.photos) {
    const card = document.createElement('div');
    card.className = 'layout-photo';
    card.innerHTML = '<img><div><strong></strong><small></small></div><button type="button" data-photo-check>AI 判断</button><button type="button" data-photo-toggle></button>';
    const thumb = card.querySelector('img');
    thumb.src = item.thumbnail;
    thumb.alt = '原文第 ' + (item.index + 1) + ' 张图';
    const label = card.querySelector('strong');
    const button = card.querySelector('[data-photo-toggle]');
    const check = card.querySelector('[data-photo-check]');
    checks.push(check);
    check.hidden = item.solid;
    check.setAttribute('aria-label', 'AI 判断第 ' + (item.index + 1) + ' 张图');
    items.push({item, card, label, button});
    button.onclick = () => {
      item.manual = true;
      item.remove = !item.remove;
      change();
    };
    check.onclick = async () => {
      if (media.busy) return;
      media.busy = true;
      dialog.querySelector('[data-apply]').disabled = true;
      checks.forEach(b => b.disabled = true);
      check.textContent = '判断中…';
      item.manual = false;
      try {
        const {photo_role:role} = await apiFetch('/api/articles/' + articleId + '/layout/preview', {
          ...relationApiOptions({photo:{thumbnail:item.thumbnail, before:item.before, after:item.after}}),
          timeoutMs:60000,
        });
        if (stopped()) return;
        if (!item.manual) {
          item.remove = role === 'decorative';
          item.reason = item.remove ? 'AI 识别为装饰图' : role === 'content' ? 'AI 识别为内容图' : '用途不明';
        }
      } catch (error) {
        if (stopped()) return;
        if (!item.manual) {
          item.remove = false;
          item.reason = error.status === 422 ? '当前模型不支持识图' : '识图失败';
        }
      } finally {
        if (!stopped()) {
          media.busy = false;
          check.textContent = 'AI 判断';
          checks.forEach(b => b.disabled = false);
        }
      }
      change();
    };
    list.appendChild(card);
  }
  update();
}
