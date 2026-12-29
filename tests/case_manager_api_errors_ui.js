const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const source = fs.readFileSync('frontend/case-manager.js', 'utf8');
const start = source.indexOf('async function fetchWithTimeout(');
const end = source.indexOf('\nasync function applyCaseServerConnection', start);
let currentResponse, redirects = [], fallback = 0;
const context = vm.createContext({
  phoneLan: false,
  state: {offlineMode:false, offlineReady:true},
  window: {location:{assign:url=>redirects.push(url)}},
  location:{origin:'http://localhost:8000'},
  fetch:async()=>currentResponse, AbortController, setTimeout, clearTimeout,
  requireOnlineAction:()=>true,
  offlineApi:()=>{fallback++;return {cached:true};},
  updateOfflineStatus:()=>{}, toast:()=>{},
});
vm.runInContext(source.slice(start, end), context);
function response(status, body, contentType = 'application/json', marker = '') {
  return {status, ok:status < 400, text:async () => body,
    headers:{get:name=>name==='content-type'?contentType:name==='x-apex-auth-required'?marker:null}};
}
(async () => {
  for (const status of [400,401,403,404,409,422]) {
    currentResponse=response(status, JSON.stringify({detail:'法院官网会话已过期，请重新登录'}));
    await assert.rejects(context.api('/api/case-manager/court-online/readings/1/detail'),
      e=>e.kind==='server'&&e.status===status&&e.message.includes('法院官网'));
    assert.equal(redirects.length,0);
    assert.equal(fallback,0);
    assert.equal(context.state.serverOnline,true);
  }
  currentResponse=response(401, JSON.stringify({detail:'请先登录官网'}));
  await assert.rejects(context.api('/api/case-manager/court-online/login',{method:'POST'}),e=>e.kind==='server');
  assert.equal(redirects.length,0);
  await assert.rejects(context.parseApiResponse(response(401,'Authentication required','text/plain')),e=>e.kind==='unauthenticated');
  await assert.rejects(context.parseApiResponse(response(401,'{}','application/json','local')),e=>e.kind==='unauthenticated');
  await assert.rejects(context.parseApiResponse(response(200,'<title>登录法律操作系统</title>','text/html')),e=>e.kind==='unauthenticated');
  assert.equal((await context.parseApiResponse(response(200,'{"items":[]}'))).items.length,0);
  // A slow body still belongs to the request after headers have arrived.
  const notice = '/api/case-manager/todos/recognize';
  const form = new FormData();
  form.set('text', '测试通知');
  assert.equal(context.caseManagerApiTimeout('POST', false, notice, form), 30000);
  form.set('text', '文'.repeat(1001));
  assert.equal(context.caseManagerApiTimeout('POST', false, notice, form), 75000);
  form.set('files', '待识别文件');
  assert.equal(context.caseManagerApiTimeout('POST', false, notice, form), 180000);
  const normalTimeout = context.caseManagerApiTimeout;
  context.caseManagerApiTimeout = () => 15;
  context.fetch = async (_, {signal}) => ({...response(200, ''), text: () => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(signal.reason));
    setTimeout(() => resolve('{}'), 150);
  })});
  await assert.rejects(context.api(notice, {method:'POST'}), /超时/);
  context.fetch = async () => ({...response(200, ''), text:async()=>{throw new Error('读取中断');}});
  await assert.rejects(context.api(notice, {method:'POST'}), /读取中断/);
  context.caseManagerApiTimeout = normalTimeout;
  // Actual network failure keeps the existing offline fallback.
  context.fetch=async()=>{throw new TypeError('Failed to fetch');};
  assert.equal((await context.api('/api/case-manager/cases')).cached,true);
  assert.equal(fallback,1);
  // The phone's detail view owns its disconnected store. A rejected read
  // must not signal a disconnect or substitute a local case.
  context.phoneLan = true;
  let disconnected = 0;
  context.window.top = {StellaOffline: {disconnected() { disconnected++; }}};
  context.fetch=async()=>response(403,'{}');
  await assert.rejects(context.api('/api/case-manager/cases?case_id=7'),e=>e.status===403);
  assert.equal(disconnected,0);
  context.fetch=async()=>{throw Object.assign(new Error('offline'), {kind:'offline'});};
  await assert.rejects(context.api('/api/case-manager/cases?case_id=7'),e=>e.kind==='offline');
  assert.equal(disconnected,1);
  assert.equal(fallback,1);
  context.phoneLan = false;
  context.fetch=async()=>response(401,'Authentication required','text/plain','local');
  await assert.rejects(context.api('/api/case-manager/cases'),e=>e.kind==='unauthenticated');
  assert.equal(redirects.length,1);
  assert(redirects[0].startsWith('/login?next='));
  assert.equal(fallback,1);
  console.log('Case API error handling: passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
