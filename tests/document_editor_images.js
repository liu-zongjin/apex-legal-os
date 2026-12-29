// Run with node --test tests/document_editor_images.js
const test = require('node:test');
const assert = require('node:assert/strict');
const {articleImages} = require('../scripts/document_editor/article-images.js');

test('repeated image saves reuse only successful uploads of identical bytes for this article', async t => {
  const image = () => ({style: {}, setAttribute(k, v) { this[k] = v; }});
  global.document = {implementation: {createHTMLDocument: () => ({createElement: image})}};
  global.location = {hostname: 'localhost'};
  const fetch = global.fetch;
  t.after(() => { global.fetch = fetch; delete global.document; delete global.location; });
  let count = 0;
  global.fetch = async (url, {body}) => {
    const id = /^\/api\/articles\/(\d+)\/images$/.exec(url)[1];
    assert.equal(body.get('file').size, 3);
    count++;
    if (count === 1) return {ok: false};
    return Response.json({url: '/api/article-images/article-' + id + '-' + String(count).padStart(32, '0') + '.png'});
  };
  const empty = {querySelectorAll: () => []};
  const codec = await articleImages(empty, {}, null, {});
  const drawing = {
    getElementsByTagNameNS(_, tag) {
      if (tag === 'blip') return [{getAttributeNS: () => 'ref'}];
      if (tag === 'extent') return [{getAttribute: () => 9525}];
      return [];
    },
  };
  async function save(id, last) {
    const bytes = Uint8Array.of(8, 1, 2, last, 9).subarray(1, 4);
    const img = codec.restore(drawing, {'word/media/test.png': bytes}, new Map([['ref', 'media/test.png']]));
    const out = {querySelectorAll: () => [img]};
    assert.equal(await codec.upload(out, id), true);
    assert.equal(await codec.upload(out, id), false);
    assert.equal(img.src, img['data-original']);
    return img.src;
  }
  await assert.rejects(save(1, 3), /图片读写失败/);
  const url = await save(1, 3);
  assert.equal(await save(1, 3), url);
  assert.notEqual(await save(1, 4), url);
  assert.notEqual(await save(2, 3), url);
  assert.equal(await save(1, 3), url);
  assert.equal(count, 4);
});

test('bitmap payloads are stored once and DOCX XML is still compressed', () => {
  const {packDocx} = require('../scripts/document_editor/docx-zip.js');
  const {unzipSync} = require('../scripts/document_editor/node_modules/fflate');
  const bitmap = new Uint8Array([12, 23, 34, 45, 56]);
  const parts = {'word/media/preview.PNG': bitmap, 'word/document.xml': new TextEncoder().encode('<p/>'.repeat(50))};
  const compression = {};
  const decoded = unzipSync(packDocx(parts), {filter(entry) {
    compression[entry.name] = entry.compression;
    return true;
  }});
  assert.equal(compression['word/media/preview.PNG'], 0);
  assert.equal(compression['word/document.xml'], 8);
  assert.equal(parts['word/media/preview.PNG'], bitmap);
  assert.deepEqual({...decoded}, parts);
});
