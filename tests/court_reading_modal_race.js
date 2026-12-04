const assert = require('assert/strict');
const fs = require('fs');
const vm = require('vm');
const source = fs.readFileSync('frontend/case-manager.js', 'utf8');
const elements = {courtReadingCategories: {innerHTML: ''}, courtReadingFiles: {innerHTML:'', querySelector: () => null}};
const waiting = new Map();
const ctx = vm.createContext({
  document:{addEventListener() {}}, $:id=>elements[id], CO_API:'/court',
  esc:value=>String(value ?? ''), toast(){}, courtDownloadProgress(){},
  courtReadingModal(){ elements.courtReadingModalBody = {innerHTML:'', textContent:'', querySelector:()=>null}; },
  api:url=>new Promise((resolve,reject)=>waiting.set(url,{resolve,reject})),
});
vm.runInContext(source.slice(source.indexOf('async function courtReadingDetail('), source.indexOf('async function courtReadingOfficial()')), ctx);
(async()=>{
  const old = ctx.courtReadingDirectory(1);
  const latest = ctx.courtReadingDirectory(2);
  waiting.get('/court/readings/2/directory').resolve({files:[{remote_id:'2', category_path:'new',relative_path:'new', size_bytes:null}]});
  await latest;
  const currentBody = elements.courtReadingModalBody;
  assert.match(elements.courtReadingCategories.innerHTML, /new/);
  waiting.get('/court/readings/1/directory').resolve({files:[{remote_id:'1', category_path:'old',relative_path:'old',size_bytes:null}]});
  await old;
  assert.equal(elements.courtReadingModalBody,currentBody);
  assert.match(elements.courtReadingCategories.innerHTML, /new/);
  assert.doesNotMatch(elements.courtReadingCategories.innerHTML, /old/);
  const oldDetail = ctx.courtReadingDetail(1);
  const current = ctx.courtReadingDirectory(2);
  waiting.get('/court/readings/2/directory').resolve({files:[]});
  await current;
  const markup = elements.courtReadingModalBody.innerHTML;
  waiting.get('/court/readings/1/detail').reject(new Error('old error'));
  await oldDetail;
  assert.equal(elements.courtReadingModalBody.innerHTML,markup);
  assert.equal(elements.courtReadingModalBody.textContent,'');
  console.log('Court reading modal: stale results and errors ignored');
})().catch(error=>{console.error(error);process.exitCode=1});
