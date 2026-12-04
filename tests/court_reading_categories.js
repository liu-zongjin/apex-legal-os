const assert = require('assert/strict');
const fs = require('fs');
const vm = require('vm');
const source = fs.readFileSync('frontend/case-manager.js', 'utf8');
const elements = {courtReadingModalBody: {}, courtReadingCategories: {innerHTML:''}, courtReadingFiles: {innerHTML:'', querySelector: () => null}};
const requests = [];
const files = [
  {remote_id:'a', relative_path:'民事/正卷/正卷一/类别A/一.pdf', category_path:'民事/正卷/正卷一/类别A', size_bytes:null},
  {remote_id:'b', relative_path:'民事/正卷/正卷一/类别A/子目录/二.pdf', category_path:'民事/正卷/正卷一/类别A', size_bytes:null},
  {remote_id:'c', relative_path:'民事/正卷/正卷二/类别A/三.pdf', category_path:'民事/正卷/正卷二/类别A', size_bytes:null},
  {remote_id:'d', relative_path:'民事/正卷/正卷一/封面.pdf', category_path:'', size_bytes:null},
];
const ctx = vm.createContext({
  document:{addEventListener() {}}, $:id=>elements[id], CO_API:'/court',
  esc:value=>String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
  courtReadingModal(){}, courtDownloadProgress(){}, toast(){},
  api: async (url, opts) => { requests.push({url,opts}); return opts ? {id:'job'} : {files}; },
});
vm.runInContext(source.slice(source.indexOf('let courtReadingFiles ='), source.indexOf('async function courtReadingOfficial()')),ctx);
(async()=>{
  await ctx.courtReadingDirectory(7);
  assert.match(elements.courtReadingCategories.innerHTML, /正卷一\/类别A · 2 个文件/);
  assert.match(elements.courtReadingCategories.innerHTML, /正卷二\/类别A · 1 个文件/);
  assert(!elements.courtReadingCategories.innerHTML.includes('封面.pdf'));
  ctx.courtReadingDownloadCategory(0);
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(JSON.parse(requests[1].opts.body),{source:'dossier',category_path:'民事/正卷/正卷一/类别A'});
  console.log('Court reading categories: grouping, order and selection passed');
})().catch(e=>{console.error(e); process.exitCode=1;});
