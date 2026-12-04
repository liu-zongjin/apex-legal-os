const assert = require('assert/strict');
const fs = require('fs');
const vm = require('vm');
const elements = {};
for (const id of ['jobs', 'detail', 'task-count', 'previous', 'next', 'task-pagination', 'task-page', 'feedback', 'refresh']) {
  elements[id] = {innerHTML:'', scrollTop:0, addEventListener(){}, querySelector(){return null}, querySelectorAll(){return []}};
}
function item(id) { return {id, title:id, source:'dossier', state:'completed', completed_count:1, file_count:1, files:[],total_bytes:null,downloaded_bytes:0,speed_bytes:0,eta_seconds:null,zip_size_bytes:null,download_percent:null,file_percent:0,failed_count:0,directory:'/tmp/test'}; }
let resolveFirst;
const page1 = Array.from({length:50},(_,i)=>item(`first-${i}`));
const second = item('second');
let page1Calls=0;
const ctx=vm.createContext({document:{getElementById:id=>elements[id],addEventListener(){},createElement:()=>({set textContent(v){this.innerHTML=String(v)}}),querySelector(){return null}},window:{ApexLifecycle:{active:true},parent:null},ApexLifecycle:{onChange(){},interval(){}},location:{search:'',pathname:'/court-online-downloads'},history:{replaceState(){}},CSS:{escape:v=>v},URLSearchParams,
  fetch:async path=>({ok:true,json:()=>path.includes('?page=1') ? (++page1Calls === 1 ? Promise.resolve({items:page1}) : new Promise(resolve=>{resolveFirst=resolve})) : path.includes('?page=2') ? Promise.resolve({items:[second]}) : Promise.resolve(item(path.split('/').pop()))})});
vm.runInContext(fs.readFileSync('frontend/court-online-downloads.js','utf8'),ctx);
const flush=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  await flush(); await flush();
  assert.match(elements.detail.innerHTML,/first-0/);
  elements.refresh.onclick(); await flush();
  elements.next.onclick();
  resolveFirst({items:page1});
  await flush(); await flush(); await flush();
  assert.match(elements.detail.innerHTML,/second/);
  assert.match(elements.jobs.innerHTML,/second/);
  assert.doesNotMatch(elements.detail.innerHTML,/first-0/);
  console.log('Court download pagination: selection and stale page requests passed');
})().catch(e=>{console.error(e);process.exitCode=1});
