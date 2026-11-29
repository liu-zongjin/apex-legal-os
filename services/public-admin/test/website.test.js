import {test,before,after} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {Miniflare,convertV4MiniflareOptions} from 'miniflare';
import {websiteIngest,websiteSummary,classifyAgent} from '../src/website.js';
import worker from '../src/worker.js';
let mf,env;
const origin='https://liu-zongjin.github.io';
const event=(extra={})=>({event_id:crypto.randomUUID(),visitor_id:crypto.randomUUID(),session_id:crypto.randomUUID(),kind:'pageview',section:'updates',target:'',referrer:'www.google.com',...extra});
function request(body,headers={}){return new Request('https://admin.test/v1/website-events',{method:'POST',headers:{Origin:origin,'Content-Type':'application/json','User-Agent':'Mozilla/5.0 (Macintosh) Safari/605.1',...headers},body:JSON.stringify(body)});}
const summary=query=>websiteSummary(new Request('https://admin.test/api/website'+query),env);
before(async()=>{
 mf=new Miniflare(convertV4MiniflareOptions({modules:true,script:'export default {fetch(){return new Response("ok")}}',d1Databases:['DB'],compatibilityDate:'2026-10-19'}));
 const DB=await mf.getD1Database('DB');
 const schema=['0003_website.sql','0004_website_channels.sql','0005_website_interactions.sql','0007_website_copy_success.sql'].map(name=>fs.readFileSync(new URL('../migrations/'+name,import.meta.url),'utf8')).join('\n').replace(/^--.*$/gm,'');
 for(const statement of schema.split(';').filter(s=>s.trim()))await DB.prepare(statement).run();
 env={DB,WEBSITE_LIMITER:{limit:async()=>({success:true})}};
});
after(async()=>{await mf?.dispose();});
test('website ingest restricts origin, method, fields, size, rate limits and privacy preferences',async()=>{
 assert.equal((await worker.fetch(new Request('https://admin.test/api/website'),env)).status,401);
 assert.equal((await websiteIngest(request(event(),{Origin:'https://evil.test'}),env)).status,403);
 const preflight=await websiteIngest(new Request('https://admin.test/v1/website-events',{method:'OPTIONS',headers:{Origin:origin}}),env);
 assert.equal(preflight.status,204);assert.equal(preflight.headers.get('Access-Control-Allow-Origin'),origin);
 assert.equal((await websiteIngest(new Request('https://admin.test/v1/website-events',{headers:{Origin:origin}}),env)).status,405);
 for(const extra of [{url:'private'},{referrer:'https://example.com/?secret=x'},{target:'private'},{visitor_id:'user@example.com'},{section:'case-123'}])
  assert.equal((await websiteIngest(request(event(extra)),env)).status,400);
 assert.equal((await websiteIngest(request({extra:'x'.repeat(2200)}),env)).status,413);
 assert.equal((await websiteIngest(request(event()),{...env,WEBSITE_LIMITER:{limit:async()=>({success:false})}})).status,429);
 for(const headers of [{DNT:'1'},{'Sec-GPC':'1'},{'User-Agent':'Googlebot/1.0'}])assert.equal((await websiteIngest(request(event(),headers),env)).status,204);
 assert.equal((await env.DB.prepare('SELECT count(*) AS n FROM website_events').first()).n,0);
});
test('real D1 deduplicates event retries and visitors; dimensions, filters and retention windows are accurate',async()=>{
 const visitor=crypto.randomUUID(),session=crypto.randomUUID(),pv=event({visitor_id:visitor,session_id:session});
 async function send(body){const req=request(body);Object.defineProperty(req,'cf',{value:{country:'CN',regionCode:'SH'}});return websiteIngest(req,env);}
 for(let i=0;i<3;i++)assert.equal((await send(pv)).status,204);
 await send(event({visitor_id:visitor,session_id:session,kind:'download',target:'arm'}));
 await send(event({visitor_id:visitor,session_id:session,kind:'section'}));
 await websiteIngest(request(event({referrer:''}),{'User-Agent':'Mozilla/5.0 (iPhone) Mobile Safari/605.1'}),env);
 const rows=(await env.DB.prepare('SELECT * FROM website_events').all()).results;
 assert.equal(rows.length,4);assert.notEqual(rows[0].visitor,visitor);assert.notEqual(rows[0].session,session);
 assert.ok(!JSON.stringify(rows).includes('Mozilla'));
 const all=await (await summary('?days=7')).json();
 assert.equal(all.pageviews,2);assert.equal(all.visitors,2);assert.equal(all.sessions,2);assert.equal(all.clicks,1);assert.equal(all.download_visitors,1);
 assert.equal(all.downloads[0].label,'arm');assert.equal(all.sections[0].label,'updates');assert.equal(all.countries[0].label,'CN');assert.ok(all.started_at);assert.equal(all.trend.length,1);
 const desktop=await (await summary('?days=1&device=desktop')).json();assert.equal(desktop.pageviews,1);assert.equal(desktop.clicks,1);
 const mobile=await (await summary('?days=30&device=mobile')).json();assert.equal(mobile.pageviews,1);assert.equal(mobile.clicks,0);
 for(const query of ['?days=0','?days=91','?device=unknown',"?device=' OR 1=1"])assert.equal((await summary(query)).status,400);
 await env.DB.prepare('UPDATE website_events SET at=? WHERE id=?').bind(Math.floor(Date.now()/1000)-91*86400,pv.event_id).run();
 assert.equal((await (await summary('?days=90&device=desktop')).json()).pageviews,0);
});
test('browser classification uses coarse categories',()=>{
 assert.deepEqual(classifyAgent('Mozilla/5.0 (iPad) Safari/605.1'),{device:'tablet',os:'iOS',browser:'Safari'});
 assert.deepEqual(classifyAgent('Mozilla/5.0 (Windows NT 10.0) Chrome/130 Edg/130'),{device:'desktop',os:'Windows',browser:'Edge'});
 assert.equal(classifyAgent('Mozilla/5.0 Android Mobile Chrome/130').device,'mobile');
});
test('today uses Shanghai midnight and rolling windows include earlier calendar days',async()=>{
 await env.DB.prepare('DELETE FROM website_events').run();
 const original=Date.now;
 try {
  Date.now=()=>Date.parse('2026-10-20T15:59:59Z');await websiteIngest(request(event()),env);
  Date.now=()=>Date.parse('2026-10-20T16:00:01Z');await websiteIngest(request(event()),env);
  const today=await (await summary('?days=1')).json();assert.equal(today.pageviews,1);assert.equal(today.trend[0].day,'2026-10-21');
  assert.equal(today.start,Date.parse('2026-10-20T16:00:00Z')/1000);
  const week=await (await summary('?days=7')).json();assert.equal(week.pageviews,2);assert.equal(week.trend.length,2);
 }finally{Date.now=original;}
});
test('landings count the first recorded pageview per session in the selected range',async()=>{
 await env.DB.prepare('DELETE FROM website_events').run();
 const visitor=crypto.randomUUID(),session=crypto.randomUUID();
 for(const section of ['home','download-guide','watch'])
  assert.equal((await websiteIngest(request(event({visitor_id:visitor,session_id:session,section})),env)).status,204);
 assert.equal((await websiteIngest(request(event({section:'watch'})),env)).status,204);
 const all=await (await summary('?days=1')).json();
 assert.equal(all.pageviews,4);assert.equal(all.sessions,2);
 assert.deepEqual(Object.fromEntries(all.landings.map(row=>[row.label,row.count])),{home:1,watch:1});
});
test('download targets count package choices rather than browser OS and deduplicate per target',async()=>{
 await env.DB.prepare('DELETE FROM website_events').run();
 const visitor=crypto.randomUUID(),session=crypto.randomUUID();
 for(const target of ['arm','arm','intel','windows'])
  assert.equal((await websiteIngest(request(event({kind:'download',target,visitor_id:visitor,session_id:session})),env)).status,204);
 await websiteIngest(request(event({kind:'download',target:'windows'}),{'User-Agent':'Mozilla/5.0 (iPhone) Mobile Safari/605.1'}),env);
 const all=await (await summary('?days=7')).json();
 assert.equal(all.clicks,5);assert.equal(all.download_visitors,2);
 assert.deepEqual(Object.fromEntries(all.downloads.map(r=>[r.label,[r.count,r.visitors]])),{arm:[2,1],intel:[1,1],windows:[2,2]});
 const desktop=await (await summary('?days=7&device=desktop')).json();
 assert.equal(desktop.clicks,4);assert.equal(desktop.downloads.find(r=>r.label==='windows').count,1);
 const mobile=await (await summary('?days=7&device=mobile')).json();
 assert.deepEqual(mobile.downloads,[{label:'windows',count:1,visitors:1}]);
});
test('new download guide and channels coexist with historical channel-less events',async()=>{
 await env.DB.prepare('DELETE FROM website_events').run();
 await websiteIngest(request(event({section:'download-guide'})),env);
 const visitor=crypto.randomUUID(),session=crypto.randomUUID();
 for(const channel of ['quark','quark','github',undefined]){
  const value=event({kind:'download',target:'windows',section:'download-guide',visitor_id:visitor,session_id:session});
  if(channel)value.channel=channel;
  assert.equal((await websiteIngest(request(value),env)).status,204);
 }
 for(const extra of [{channel:'private'},{channel:null},{channel:'quark',kind:'pageview'}])
  assert.equal((await websiteIngest(request(event(extra)),env)).status,400);
 const all=await (await summary('?days=7')).json();
 assert.equal(all.clicks,4);assert.equal(all.download_visitors,1);
 assert.deepEqual(all.downloads,[{label:'windows',count:4,visitors:1}]);
 assert.deepEqual(Object.fromEntries(all.channels.map(r=>[r.label,[r.count,r.visitors]])),{quark:[2,1],github:[1,1],unknown:[1,1]});
 assert.equal(all.landings[0].label,'download-guide');
 const mobile=await (await summary('?days=7&device=mobile')).json();assert.deepEqual(mobile.channels,[]);
});
test('current video and AI install sections are accepted while unknown sections stay rejected',async()=>{
 await env.DB.prepare('DELETE FROM website_events').run();
 for(const section of ['watch','agent-install','film','chapters','download-guide'])
  assert.equal((await websiteIngest(request(event({section})),env)).status,204);
 for(const section of ['watch','agent-install','film','chapters','download-guide'])
  assert.equal((await websiteIngest(request(event({section,kind:'section'})),env)).status,204);
 for(const section of ['source-install','windows-beta','case-123',''])
  assert.equal((await websiteIngest(request(event({section})),env)).status,400);
 const all=await (await summary('?days=7')).json();
 assert.deepEqual(Object.fromEntries(all.sections.map(row=>[row.label,row.count])),{watch:1,'agent-install':1,film:1,chapters:1,'download-guide':1});
 assert.deepEqual(Object.fromEntries(all.landings.map(row=>[row.label,row.count])),{watch:1,'agent-install':1,film:1,chapters:1,'download-guide':1});
});
test('anonymous interactions are allowlisted, deduplicated and summarized by control',async()=>{
 await env.DB.prepare('DELETE FROM website_interactions').run();
 const visitor=crypto.randomUUID(),session=crypto.randomUUID();
 const interaction=(extra={})=>({event_id:crypto.randomUUID(),visitor_id:visitor,session_id:session,kind:'copy',page:'download-guide',detail:'mac',...extra});
 const allowed=[['copy','download-guide','mac'],['copy','download-guide','windows'],['tab','download-guide','arm'],['tab','download-guide','intel'],['tab','download-guide','windows'],['video','watch','play'],['chapter','watch','00'],['chapter','watch','07'],['chapter','watch','case-timeline'],['assistant','download-guide','workbuddy'],['assistant','download-guide','codex'],['assistant','download-guide','doubao'],['assistant','download-guide','qwen'],['assistant','download-guide','lingma'],['assistant','download-guide','trae']];
 const sent=[];
 for(const [kind,page,detail] of allowed){
  const value=interaction({kind,page,detail});sent.push(value);
  assert.equal((await websiteIngest(request(value),env)).status,204);
 }
 // Retried event IDs write nothing, and every field outside the allowlist is rejected.
 assert.equal((await websiteIngest(request(sent[5]),env)).status,204);
 for(const extra of [{kind:'click'},{kind:'copy',detail:'linux'},{kind:'copy',page:'watch'},{kind:'video',detail:'pause'},
  {kind:'chapter',detail:'08'},{kind:'assistant',detail:'chatgpt'},{kind:'copy',detail:'mac',section:'home'},
  {kind:'copy',detail:'mac',referrer:'evil.example'},{kind:'copy',detail:'mac',target:''},{kind:'copy',detail:''},
  {kind:'copy',detail:'mac',page:'download-guide',url:'https://example.com/case'},{kind:'copy',detail:['mac']}])
  assert.equal((await websiteIngest(request(interaction(extra)),env)).status,400);
 const rows=(await env.DB.prepare('SELECT * FROM website_interactions').all()).results;
 assert.equal(rows.length,15);assert.ok(!JSON.stringify(rows).includes('Mozilla'));
 assert.ok(!JSON.stringify(rows).includes('https://'));
 const all=await (await summary('?days=7')).json();
 assert.equal(all.copies,2);assert.equal(all.tabs,3);assert.equal(all.video_plays,1);assert.equal(all.chapter_seeks,3);assert.equal(all.assistant_clicks,6);
 assert.deepEqual(Object.fromEntries(all.copy_targets.map(row=>[row.label,[row.count,row.visitors]])),{mac:[1,1],windows:[1,1]});
 assert.deepEqual(new Set(all.chapter_targets.map(row=>row.label)),new Set(['00','07','case-timeline']));
 assert.deepEqual(all.tab_targets,[{label:'arm',count:1,visitors:1},{label:'intel',count:1,visitors:1},{label:'windows',count:1,visitors:1}]);
 assert.equal(all.assistant_targets.length,6);
 assert.equal(all.interaction_trend.length,1);assert.equal(all.interaction_trend[0].count,15);
 // Interactions appear only under the same date and device filters as everything else.
 const mobile=await (await summary('?days=7&device=mobile')).json();
 assert.equal(mobile.copies,0);assert.deepEqual(mobile.copy_targets,[]);assert.deepEqual(mobile.chapter_targets,[]);
 await env.DB.prepare('UPDATE website_interactions SET at=?').bind(Math.floor(Date.now()/1000)-91*86400).run();
 const stale=await (await summary('?days=90')).json();assert.equal(stale.copies,0);assert.equal(stale.video_plays,0);
});

test('interaction-only visitors count in UV, sessions, recent and trend; copy success retries deduplicate',async()=>{
 const payload={event_id:crypto.randomUUID(),visitor_id:crypto.randomUUID(),session_id:crypto.randomUUID(),kind:'copy_success',page:'download-guide',detail:'mac'};
 const before=await (await summary('?days=30')).json();
 for(let i=0;i<3;i++)assert.equal((await websiteIngest(request(payload),env)).status,204);
 const after=await (await summary('?days=30')).json();
 assert.equal(after.visitors,before.visitors+1);assert.equal(after.sessions,before.sessions+1);
 assert.equal(after.recent_visitors,before.recent_visitors+1);assert.equal(after.copy_successes,1);
 assert.equal(after.pageviews,before.pageviews);assert.equal(after.copies,before.copies);
 assert.equal(after.trend.reduce((n,r)=>n+r.visitors,0),before.trend.reduce((n,r)=>n+r.visitors,0)+1);
});
