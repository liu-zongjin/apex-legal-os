const assert = require('assert/strict');
const fs = require('fs');
const vm = require('vm');

async function render(source, state) {
  const elements = {};
  for (const id of ['jobs', 'detail', 'task-count', 'previous', 'next', 'task-pagination', 'task-page', 'feedback', 'refresh']) {
    elements[id] = { innerHTML: '', scrollTop: 0, addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; } };
  }
  const item = { id: 'test', title: '测试', source, state, completed_count: 1, file_count: 1, files: [],
    total_bytes: null, downloaded_bytes: 0, speed_bytes: 0, eta_seconds: null, zip_size_bytes: null,
    download_percent: null, file_percent: 0, failed_count: 0, directory: '/tmp/test' };
  const context = vm.createContext({
    document: { getElementById: id => elements[id], addEventListener() {},
      createElement: () => ({ set textContent(value) { this.innerHTML = String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;'); } }),
      querySelector() { return null; } },
    window: { ApexLifecycle: { active: true }, parent: null },
    ApexLifecycle: { onChange() {}, interval() {} },
    location: { search: '' }, history: {}, CSS: { escape: value => value }, URLSearchParams,
    fetch: async path => ({ ok: true, json: async () => path.includes('?page=') ? {items:[item]} : item }),
  });
  vm.runInContext(fs.readFileSync('frontend/court-online-downloads.js', 'utf8'), context);
  await new Promise(resolve => setImmediate(resolve));
  return elements.detail.innerHTML;
}

(async () => {
  const downloading = await render('dossier', 'downloading');
  assert.match(downloading, /整理后文件\/按文书/);
  assert.match(downloading, /整理后文件\/按类别/);
  assert.match(downloading, /原始文件.*续传/);
  assert.match(await render('dossier-category', 'completed'), /如已生成整理结果/);
  assert.doesNotMatch(await render('dossier-single', 'completed'), /文件整理/);
  assert.doesNotMatch(await render('application-test', 'completed'), /文件整理/);
  console.log('Court download progress: organized output guidance passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
