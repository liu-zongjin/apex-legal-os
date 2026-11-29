/* Anonymous fixtures: no live application data or external accounts. */
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const {chromium, webkit} = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(__dirname, '..', 'frontend');
const courts = [
  {id:1,parent_id:null,name:'最高人民法院',court_level:'最高'},
  {id:2,parent_id:1,name:'广东省高级人民法院',province:'广东省',court_level:'高级'},
  {id:3,parent_id:2,name:'深圳市中级人民法院',province:'广东省',city:'深圳市',court_level:'中级'},
  {id:4,parent_id:3,name:'深圳市南山区人民法院',province:'广东省',city:'深圳市',court_level:'基层'}
];
let failCourts = false;
const server = http.createServer((req,res)=>{
  const url = new URL(req.url,'http://localhost');
  if (url.pathname === '/') {
    res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'});
    return res.end('<!doctype html><html><head><link rel="stylesheet" href="/static/apex-design-tokens.css"><link rel="stylesheet" href="/static/apex-cause-picker.css"><link rel="stylesheet" href="/static/apex-tribunal-picker.css"><script src="/static/apex-tribunal-picker.js"></script></head><body><label>机构<input id="a" data-apex-tribunal></label><label>另一个<input id="b" data-apex-tribunal></label><label>受诉法院<input id="filing" data-apex-tribunal="court"></label><script>window.events=[];document.querySelector("#a").addEventListener("change",e=>events.push(e.target.value))</script></body></html>');
  }
  if(url.pathname==='/api/court-directory/courts') {res.writeHead(failCourts?503:200,{'Content-Type':'application/json'});return res.end(JSON.stringify({items:courts}));}
  if(url.pathname==='/api/case-manager/court-options'){res.writeHead(200,{'Content-Type':'application/json'});return res.end(JSON.stringify({items:['旧案例自定义法院']}));}
  if(url.pathname==='/api/suohan/options'){res.writeHead(200,{'Content-Type':'application/json'});return res.end(JSON.stringify({court:[{name:'原有备选仲裁机构'}]}));}
  if(url.pathname.startsWith('/static/')) {
    const file=path.join(root,path.basename(url.pathname));
    if(fs.existsSync(file)){res.writeHead(200,{'Content-Type':file.endsWith('.js')?'text/javascript':file.endsWith('.json')?'application/json':'text/css'});return fs.createReadStream(file).pipe(res);}
  }
  res.writeHead(404);res.end();
});
(async()=>{
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const origin=`http://127.0.0.1:${server.address().port}`;
 const engine=process.env.STELLA_BROWSER_ENGINE==='webkit'?webkit:chromium;
 const browser=await engine.launch(engine===chromium&&process.env.STELLA_CHROME_EXECUTABLE?{executablePath:process.env.STELLA_CHROME_EXECUTABLE}:{ });
 try {
  const page=await browser.newPage({viewport:{width:1100,height:800}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto(origin);const popup=page.locator('#apex-tribunal-picker');
  const open=async field=>{await page.locator(field).click();await popup.waitFor({state:'visible'});await popup.getByText('法院目录（4）').waitFor();};
  const option=name=>popup.locator('.apex-cause-option').filter({hasText:name}).first();
  await open('#a');
  if(process.env.STELLA_TRIBUNAL_SCREENSHOT) await popup.screenshot({path:process.env.STELLA_TRIBUNAL_SCREENSHOT});
  const priority=popup.locator('.apex-tribunal-row .apex-cause-option');
  assert.match(await priority.nth(0).innerText(),/^北京仲裁委员会/);
  assert.match(await priority.nth(1).innerText(),/^中国国际经济贸易仲裁委员会/);
  await popup.getByRole('searchbox').fill('SCIA');
  await option('深圳国际仲裁院').click();
  assert.equal(await page.locator('#a').inputValue(),'深圳国际仲裁院');
  assert.deepEqual(await page.evaluate(()=>events),['深圳国际仲裁院']);
  await open('#a');await popup.getByRole('button',{name:'法院',exact:true}).click();
  await popup.getByRole('button',{name:'展开广东省高级人民法院'}).click();
  await popup.getByRole('button',{name:'展开深圳市中级人民法院'}).click();
  await option('深圳市南山区人民法院').click();
  assert.equal(await page.locator('#a').inputValue(),'深圳市南山区人民法院');
  await open('#a');await popup.getByRole('button',{name:'法院',exact:true}).click();
  await popup.getByRole('searchbox').fill('广东 深圳 南山');
  assert.match(await option('深圳市南山区人民法院').innerText(),/广东省高级人民法院/);
  await popup.getByRole('searchbox').fill('示例仲裁机构');
  await popup.getByRole('button',{name:'全部',exact:true}).click();
  await popup.getByRole('button',{name:'添加自定义仲裁机构：示例仲裁机构'}).click();
  assert.equal(await page.locator('#a').inputValue(),'示例仲裁机构');
  await open('#b');await popup.getByRole('button',{name:'自定义',exact:true}).click();
  await option('示例仲裁机构').click();assert.equal(await page.locator('#b').inputValue(),'示例仲裁机构');
  await open('#a');await popup.getByRole('searchbox').fill('旧案例自定义法院');await option('旧案例自定义法院').click();
  assert.equal(await page.locator('#a').inputValue(),'旧案例自定义法院');
  await open('#filing');assert.equal(await popup.getByRole('button',{name:'仲裁机构',exact:true}).count(),0);
  await popup.getByRole('searchbox').fill('深圳国际仲裁院');assert.equal(await option('深圳国际仲裁院').count(),0);
  await popup.getByRole('searchbox').fill('深圳 南山');await popup.getByRole('searchbox').press('ArrowDown');await page.keyboard.press('Enter');
  assert.equal(await page.locator('#filing').inputValue(),'深圳市南山区人民法院');
  await page.reload();await open('#b');await popup.getByRole('button',{name:'自定义',exact:true}).click();await option('示例仲裁机构').waitFor();
  await page.setViewportSize({width:375,height:700});await page.waitForFunction(()=>{const r=document.querySelector('#apex-tribunal-picker').getBoundingClientRect();return r.left>=0 && r.right<=innerWidth;});const rect=await popup.boundingBox();assert.ok(rect.x>=0 && rect.x+rect.width<=375 && rect.y>=0 && rect.y+rect.height<=700,JSON.stringify(rect));
  await page.keyboard.press('Escape');await popup.waitFor({state:'hidden'});
  assert.deepEqual(errors,[]);
  failCourts=true;const other=await browser.newPage();await other.goto(origin);await other.locator('#a').click();
  const otherPopup=other.locator('#apex-tribunal-picker');await otherPopup.getByText('法院通讯录暂不可用').waitFor();
  await otherPopup.getByRole('searchbox').fill('佛山仲裁');await otherPopup.locator('.apex-cause-option').filter({hasText:'佛山仲裁委员会'}).click();
  assert.equal(await other.locator('#a').inputValue(),'佛山仲裁委员会');
  console.log('tribunal selector browser checks passed');
 } finally {await browser.close();server.close();}
})().catch(error=>{console.error(error);server.close();process.exitCode=1;});
