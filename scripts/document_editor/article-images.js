// Article HTML remains authoritative. Only raster previews are embedded in the
// temporary DOCX. The original URLs and element attributes never enter its XML.
const localImage = /^\/api\/article-images\/article-\d+-[0-9a-f]{32}\.(?:png|jpg|webp|gif)$/;
const maxBytes = 12 * 1024 ** 2;
const maxImages = 150;
const localHost = () => ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
const namespaces = 'http://schemas.openxmlformats.org/';
const relNs = namespaces + 'officeDocument/2006/relationships';
const drawingNs = namespaces + 'drawingml/2006/';
const emuPerPixel = 9525; // 914400 EMU per inch at 96 CSS pixels per inch.
const toEmu = px => Math.round(px * emuPerPixel);

async function localRequest(path, options, timeout) {
  if (!localHost()) throw Error('请在本机 Stella 中处理文章图片。');
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const res = await fetch(path, {...options, mode:'same-origin', redirect:'error', signal:controller.signal});
    if (!res.ok) throw Error('文章图片读写失败，请重试。');
    return options.body ? await res.json() : await res.blob();
  } finally {
    clearTimeout(timer);
  }
}

async function readImage(src, source, deadline) {
  if (/^data:image\/(?:png|jpe?g|webp|gif);base64,/i.test(src)) {
    if (src.length > maxBytes * 4 / 3 + 32) return;
    const decoded = atob(src.slice(src.indexOf(',') + 1));
    if (decoded.length > maxBytes) return;
    const bytes = new Uint8Array(decoded.length);
    for (let i = 0; i < bytes.length; i++) bytes[i] = decoded.charCodeAt(i);
    return createImageBitmap(new Blob([bytes], {type:src.slice(5, src.indexOf(';'))}));
  }
  const url = new URL(source?.url || src, location.origin);
  if (!localHost() || url.origin !== location.origin || url.username || url.password) return;
  // Only Stella's article upload and bounded image proxy are image sources.
  // Never request a remote URL or an arbitrary same-origin article link.
  const proxy = url.pathname === '/proxy/image' && /^https?:\/\//i.test(url.searchParams.get('url'));
  if (!proxy && !localImage.test(url.pathname)) return;
  const image = source?.img;
  if (image?.naturalWidth && image.currentSrc === url.href) return createImageBitmap(image);
  const timeout = deadline - Date.now();
  if (timeout <= 0) return;
  const blob = await localRequest(url.pathname + (proxy ? url.search : ''), {cache:'force-cache'}, Math.min(timeout, 5000));
  if (blob.size <= maxBytes && /^image\/(?:png|jpe?g|webp|gif|avif)$/i.test(blob.type)) return createImageBitmap(blob);
}

async function encodePreview(canvas, width, height, placeholder = false) {
  const png = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
  if (!png) throw Error('图片预览生成失败，请关闭编辑器后重试。');
  return {bytes:new Uint8Array(await png.arrayBuffer()), width, height, placeholder};
}

async function makePreview(img, bounds, imageSources, deadline) {
  const src = img.getAttribute('src') || '';
  const bitmap = await readImage(src, imageSources?.get(src), deadline);
  if (!bitmap) return;
  try {
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    let width, height;
    const w = bitmap.width, h = bitmap.height;
    // Keep an explicit Word display size independent of bitmap resolution.
    // Imported images without an explicit size still use the paper fit.
    const px = value => value.endsWith('px') ? parseFloat(value) : 0;
    const displayWidth = px(img.style.width) || Number(img.getAttribute('width'));
    const displayHeight = px(img.style.height);
    if (Number.isFinite(displayWidth) && displayWidth > 0 && displayHeight > 0) {
      // Fixed CSS sizes from imported web pages can exceed the paper.
      // Fit the preview only; leave the source intact unless resized.
      const scale = Math.min(1, bounds.width / displayWidth, bounds.height / displayHeight);
      width = Math.max(1, displayWidth * scale);
      height = Math.max(1, displayHeight * scale);
    } else {
      const scale = Math.min(1, Math.min(530, bounds.width) / w, Math.min(680, bounds.height) / h,
        displayWidth > 0 ? displayWidth / w : 1);
      width = Math.max(1, Math.round(w * scale));
      height = Math.max(1, Math.round(h * scale));
    }
    canvas.width = Math.min(w, 1060, Math.ceil(width * 2));
    canvas.height = Math.min(h, 1360, Math.ceil(height * 2));
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return encodePreview(canvas, width, height);
  } finally {
    bitmap.close();
  }
}

function placeholderPreview(number) {
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  canvas.width = 300;
  canvas.height = 64;
  ctx.fillStyle = '#f0f2f5';
  ctx.fillRect(0, 0, 300, 64);
  ctx.fillStyle = '#555b66';
  ctx.font = '26px sans-serif';
  ctx.textAlign = 'center';
  ctx.fillText(`原图 ${number} · 阅读时查看`, 150, 41);
  return encodePreview(canvas, 150, 32, true);
}

function imageRun(number, id, name, {width, height}) {
  const size = `cx="${toEmu(width)}" cy="${toEmu(height)}"`;
  return `<w:r><w:drawing><wp:inline xmlns:wp="${drawingNs}wordprocessingDrawing" xmlns:a="${drawingNs}main" xmlns:pic="${drawingNs}picture">
    <wp:extent ${size}/><wp:docPr id="${number}" name="${name}"/>
    <a:graphic><a:graphicData uri="${drawingNs}picture"><pic:pic>
      <pic:nvPicPr><pic:cNvPr id="${number}" name="${name}"/><pic:cNvPicPr/></pic:nvPicPr>
      <pic:blipFill><a:blip r:embed="${id}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
      <pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext ${size}/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>
    </pic:pic></a:graphicData></a:graphic>
  </wp:inline></w:drawing></w:r>`;
}

function equal(a, b) {
  if (a === b) return true;
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
  return true;
}

export async function articleImages(root, parts, addRelation, bounds, imageSources) {
  const inert = document.implementation.createHTMLDocument('');
  const images = Array.from(root.querySelectorAll('img'));
  const runs = new WeakMap(), originals = new Map(), pending = new WeakMap(), uploaded = new Map();
  // Bound preview work for scans and avoid a timeout per image when disconnected.
  const deadline = Date.now() + 10000;
  let placeholders = 0, remaining = 16 * 1024 ** 2;
  if (images.length > maxImages) throw Error('本文图片超过 150 张，暂不支持编辑。关闭编辑器可返回阅读页。');
  if (images.length) {
    const key = '[Content_Types].xml';
    const types = new TextDecoder().decode(parts[key]);
    if (!/Extension="png"/i.test(types)) {
      parts[key] = new TextEncoder().encode(types.replace('</Types>', '<Default Extension="png" ContentType="image/png"/></Types>'));
    }
  }
  // Limit simultaneous decodes and keep relation IDs in document order.
  for (let start = 0; start < images.length; start += 3) {
    const group = images.slice(start, start + 3);
    // A failed fetch or decode must not prevent the other images from loading.
    const previews = remaining > 0 && Date.now() < deadline
      ? await Promise.allSettled(group.map(img => makePreview(img, bounds, imageSources, deadline))) : [];
    for (const [i, img] of group.entries()) {
      const number = start + i + 1, name = 'stella-article-' + number;
      const picture = previews[i]?.value;
      const preview = picture && picture.bytes.length <= remaining ? picture : await placeholderPreview(number);
      const target = 'media/' + name + '.png';
      if (preview.placeholder) placeholders++;
      remaining -= preview.bytes.length;
      parts['word/' + target] = preview.bytes;
      originals.set(name, {img:inert.importNode(img, true), ...preview});
      runs.set(img, imageRun(number, addRelation('image', target), name, preview));
    }
  }

  function drawing(img) {
    if (!runs.has(img)) throw Error('无法定位原图，请关闭编辑器后重试。');
    return runs.get(img);
  }

  function restore(xmlDrawing, savedParts, rels) {
    const first = tag => xmlDrawing.getElementsByTagNameNS('*', tag)[0];
    const id = first('blip')?.getAttributeNS(relNs, 'embed');
    const target = (rels.get(id) || '').replace(/^\/?word\//, '');
    const bytes = savedParts['word/' + target];
    if (!bytes || !/^media\/[\w. -]+\.(?:png|jpe?g|gif|webp)$/i.test(target)) {
      throw Error('无法还原图片，请撤销图片修改后再保存，或导出 DOCX 保留修改。');
    }
    const name = first('docPr')?.getAttribute('name') || first('cNvPr')?.getAttribute('name');
    let original = originals.get(name) || originals.get(target.slice(6, -4));
    if (!original || !equal(bytes, original.bytes)) {
      // A copied picture may have received a new media name during serialization.
      const matches = Array.from(originals.values()).filter(item => equal(bytes, item.bytes));
      if (matches.length !== 1 && (matches.length || original)) throw Error('无法确定原图，请撤销图片替换后再保存，或导出 DOCX 保留修改。');
      original = matches[0];
    }
    const extent = first('extent');
    const cx = Number(extent?.getAttribute('cx')), cy = Number(extent?.getAttribute('cy'));
    if (![cx, cy].every(value => Number.isSafeInteger(value) && value > 0)) {
      throw Error('无法读取图片尺寸，请撤销图片修改后再保存，或导出 DOCX 保留修改。');
    }
    const img = original ? original.img.cloneNode(true) : inert.createElement('img');
    // Never replace responsive styles with the dimensions of an unchanged preview.
    if (original && cx === toEmu(original.width) && cy === toEmu(original.height)) return img;
    if (original?.placeholder) throw Error('占位图无法还原原图尺寸，请撤销对占位图的缩放后再保存。');
    if (!original) {
      if (!bytes.length || bytes.length > maxBytes) throw Error('新增图片为空或超过 12 MB。');
      img.alt = '正文图片';
      img.className = 'body-image-img';
      pending.set(img, {bytes, ext:target.split('.').pop().toLowerCase()});
    }
    for (const [side, emu] of [['width', cx], ['height', cy]]) {
      const pixels = emu / emuPerPixel;
      img.setAttribute(side, Math.round(pixels));
      img.style[side] = pixels + 'px';
    }
    img.style.maxWidth = '100%';
    img.style.maxHeight = '';
    return img;
  }

  // Call only on explicit save, before serializing the restored HTML tree.
  async function upload(node, articleId) {
    let changed = false;
    for (const img of node.querySelectorAll('img')) {
      const item = pending.get(img);
      if (!item) continue;
      if (!/^[1-9]\d*$/.test(String(articleId))) throw Error('请先创建文章，再插入图片。');
      const {bytes, ext} = item;
      // Repeated saves and the two revision projections share URLs. Retaining
      // every uploaded binary here would also keep deleted images in memory.
      const hash = await crypto.subtle.digest('SHA-256', bytes);
      const key = articleId + ':' + String.fromCharCode(...new Uint8Array(hash));
      let url = uploaded.get(key);
      if (!url) {
        const body = new FormData();
        const type = 'image/' + (ext === 'jpg' ? 'jpeg' : ext);
        body.append('file', new Blob([bytes], {type}), 'image.' + ext);
        const result = await localRequest(`/api/articles/${articleId}/images`, {method:'POST', body}, 45000);
        url = result.url;
        if (!localImage.test(url)) throw Error('文章图片上传结果无效。');
      }
      uploaded.delete(key);
      uploaded.set(key, url);
      if (uploaded.size > maxImages * 2) uploaded.delete(uploaded.keys().next().value);
      img.setAttribute('src', url);
      img.setAttribute('data-original', url);
      pending.delete(img);
      changed = true;
    }
    return changed;
  }
  return {drawing, restore, upload, placeholders};
}
