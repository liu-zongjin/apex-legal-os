const fs = require('fs'), path = require('path'), http = require('http'), assert = require('assert');
const { chromium } = require('playwright');
(async () => {
  let records = [], requests = [], downloads = [], fail = false;
  const frontend = path.resolve('frontend');
  const json = (res, data, status = 200) => { res.writeHead(status, {'Content-Type':'application/json'}); res.end(JSON.stringify(data)); };
  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url, 'http://fixture');
    if (url.pathname === '/scanner-inbox') { res.writeHead(200, {'Content-Type':'text/html'}); res.end(fs.readFileSync(path.join(frontend, 'scanner-inbox.html'))); return; }
    if (url.pathname.startsWith('/static/')) { const filename = path.join(frontend, path.basename(url.pathname)); if (fs.existsSync(filename)) { res.writeHead(200, {'Content-Type':filename.endsWith('.js')?'application/javascript':'text/css'}); res.end(fs.readFileSync(filename)); return; } }
    if (url.pathname === '/api/scanner-inbox/status') return json(res, {configured:true});
    if (url.pathname === '/api/scanner-inbox/documents') return json(res, {items:[{source_id:'9554',name:'匿名扫描件',pages:3,compression:'JPEG'}]});
    if (url.pathname === '/api/case-manager/case-lookup') return json(res, {items:[{id:1,title:'匿名案件',folder_bound:true},{id:2,title:'离线案件'}],has_more:false});
    if (url.pathname.endsWith('/2/folder-binding')) return json(res, {bound:true,available:false});
    if (url.pathname.endsWith('/folder-binding')) return json(res, {bound:true,available:true,real_path:'/匿名目录/案件',subdirs:{download_material:'#自定义扫描材料'}});
    if (url.pathname === '/api/scanner-inbox/import') {
      let body = ''; for await (const chunk of req) body += chunk;
      const data = JSON.parse(body);
      requests.push(data);
      if (data.destination === 'ai') {
        if (data.model === 'deepseek-chat' && data.allow_cloud_ocr !== true) {
          return json(res, {detail:{code:'OCR_CONSENT_REQUIRED',files:['匿名扫描件']}}, 409);
        }
        return json(res, {ok:true,session_id:'fixture',files:[{id:'0',name:'匿名扫描件'}]});
      }
      await new Promise(resolve => setTimeout(resolve, 250));
      return fail ? json(res, {detail:'案件文件夹当前不可用'}, 409) : json(res, {ok:true,items:[{source_id:'9554',path:'/匿名目录/案件/#自定义扫描材料/扫描.pdf'}]});
    }
    if (url.pathname === '/api/scanner-inbox/download') {
      let body = ''; for await (const chunk of req) body += chunk;
      const data = JSON.parse(body); downloads.push(data);
      await new Promise(resolve => setTimeout(resolve, 600));
      if (fail) return json(res, {detail:'扫描盘连接中断'}, 502);
      if (data.mode === 'files') return json(res, {files:[{name:'匿名扫描.pdf',url:'/api/scanner-inbox/download-file/fixture.pdf'}]});
      res.writeHead(200, {'Content-Type':'application/zip'}); return res.end('anonymous fixture zip');
    }
    if (url.pathname === '/api/download-center/records' && req.method === 'POST') {
      let body = ''; for await (const chunk of req) body += chunk;
      records.push(JSON.parse(body));
      return json(res, {...records.at(-1),id:String(records.length)});
    }
    if (url.pathname.startsWith('/api/download-center/records/')) return json(res, {});
    if (url.pathname === '/api/scanner-inbox/download-file/fixture.pdf') { res.writeHead(200, {'Content-Type':'application/pdf'}); return res.end('%PDF-1.4'); }
    json(res, {}, 404);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  let browser;
  try {
    browser = await chromium.launch({headless:true});
    const page = await browser.newPage({viewport:{width:1440,height:900}}), errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto('http://127.0.0.1:'+server.address().port+'/scanner-inbox');
    await page.locator('input[data-source="9554"]').check();
    await page.click('#import-case');
    assert((await page.textContent('#case-status')).includes('请先搜索并选择案件'));
    assert.equal(requests.length, 0);
    await page.selectOption('#download-mode','files');
    await page.fill('#case-search', '匿名案件');
    await page.locator('#case-results button').filter({hasText:'匿名案件'}).first().click();
    await page.waitForFunction(() => document.querySelector('#case-status').textContent.includes('#自定义扫描材料'));
    await page.click('#download');
    await page.waitForFunction(() => document.querySelector('#transfer-progress').dataset.state === 'done');
    assert.equal(downloads.length, 0, '选案后主按钮不得启动本机下载');
    assert.deepEqual(requests[0], {source_ids:['9554'], destination:'case', case_id:1});
    assert((await page.textContent('#case-status')).includes('已将 1 个 PDF 保存到 匿名案件 的案件文件夹（#自定义扫描材料）'));
    assert(await page.locator('#download-mode').isHidden());
    assert.equal(await page.textContent('#download'), '保存到案件');
    await page.locator('input[data-source="9554"]').check();
    fail = true;
    await page.click('#download');
    assert(await page.locator('#download').isDisabled());
    assert(await page.locator('#transfer-progress').isVisible());
    assert.equal(await page.getAttribute('#transfer-track','aria-valuenow'), null);
    await page.evaluate(() => downloadSelected());
    await page.waitForFunction(() => document.querySelector('#case-status').textContent.includes('案件文件夹当前不可用'));
    assert.equal(requests.length, 2);
    assert.equal(downloads.length, 0);
    assert(!(await page.locator('#download').isDisabled()));
    assert.equal(await page.getAttribute('#transfer-progress','data-state'), 'error');
    fail = false;

    await page.evaluate(() => {
      const model = document.createElement('input');
      model.id = 'ask-model-select';
      model.value = 'deepseek-flash';
      document.body.append(model);
    });
    assert(await page.locator('#ocr-consent').isHidden());
    await page.click('#send-ai');
    await page.waitForFunction(() => document.querySelector('#status').textContent.includes('已发送至 AI 增强'));
    assert.equal(requests.at(-1).model, 'deepseek-flash');
    assert.equal(requests.at(-1).allow_cloud_ocr, false);
    assert(await page.locator('#ocr-consent').isHidden());
    await page.locator('#ask-model-select').fill('deepseek-chat');
    await page.click('#send-ai');
    await page.locator('#ocr-consent').waitFor();
    assert.equal(requests.at(-1).allow_cloud_ocr, false);
    await page.locator('#allow-ocr').check();
    await page.click('#send-ai');
    await page.waitForFunction(() => document.querySelector('#status').textContent.includes('已发送至 AI 增强'));
    assert.equal(requests.at(-1).allow_cloud_ocr, true);
    assert(await page.locator('#ocr-consent').isHidden());

    await page.fill('#case-search','离线');
    assert(await page.locator('#selected-case').isHidden());
    assert(await page.locator('#download').isDisabled());
    await page.locator('#case-results button').filter({hasText:'离线案件'}).first().click();
    await page.locator('#bind-folder').waitFor();
    assert(await page.locator('#download').isDisabled());
    await page.evaluate(() => downloadSelected());
    assert.equal(downloads.length, 0);
    await page.fill('#case-search','');
    assert(await page.locator('#selected-case').isHidden());
    assert.equal(await page.textContent('#download'),'下载到本机');
    assert.equal(await page.inputValue('#download-mode'),'files');
    await page.selectOption('#download-mode','zip');
    await page.click('#download');
    assert(await page.locator('#transfer-progress').isVisible());
    assert.equal(await page.getAttribute('#transfer-progress','aria-busy'), 'true');
    assert((await page.textContent('#transfer-detail')).includes('共 3 页'));
    for (const id of ['download','send-ai','import-case']) assert(await page.locator('#'+id).isDisabled());
    await page.evaluate(() => downloadSelected());
    await page.screenshot({path:'/tmp/scanner-progress-light.png'});
    await page.waitForFunction(() => document.querySelector('#transfer-progress').dataset.state === 'done');
    assert.equal(downloads.length, 1);
    assert((await page.textContent('#transfer-label')).includes('压缩包下载已开始'));
    assert.equal(await page.getAttribute('#transfer-track','aria-valuenow'), '100');
    await page.waitForFunction(() => document.querySelector('#status').textContent.includes('压缩包下载已开始'));
    await page.locator('input[data-source="9554"]').check();
    await page.selectOption('#download-mode','files');
    await page.click('#download');
    await page.waitForFunction(() => document.querySelector('#transfer-progress').dataset.state === 'done' && document.querySelector('#transfer-label').textContent.includes('已开始下载 1 个文件'));
    assert.equal(downloads.length, 2);
    assert.equal(downloads[1].mode, 'files');
    assert.deepEqual(records.map(item => [item.category,item.purpose,item.case_id]),
      [['scanner','other',0],['scanner','other',0]]);
    await page.locator('input[data-source="9554"]').check();
    fail = true;
    await page.setViewportSize({width:1024,height:768});
    await page.evaluate(() => { document.documentElement.classList.add('dark-mode'); document.body.classList.add('dark-mode'); });
    await page.click('#download');
    await page.screenshot({path:'/tmp/scanner-progress-dark.png'});
    await page.waitForFunction(() => document.querySelector('#transfer-progress').dataset.state === 'error');
    assert((await page.textContent('#transfer-label')).includes('扫描盘连接中断'));
    assert(!(await page.locator('#download').isDisabled()));
    assert.equal(await page.getAttribute('#transfer-progress','aria-busy'), 'false');
    await page.emulateMedia({reducedMotion:'reduce'});
    assert.equal(await page.locator('#transfer-track').evaluate(el => getComputedStyle(el,'::after').animationName), 'none');
    await page.evaluate(() => window.postMessage({type:'apex:page-visibility',version:1,active:false},location.origin));
    await page.waitForFunction(() => document.documentElement.classList.contains('apex-page-inactive'));
    assert.deepEqual(errors, []);
    await page.setViewportSize({width:1024,height:768});
    await page.evaluate(() => { document.documentElement.classList.add('dark-mode'); document.body.classList.add('dark-mode'); });
    assert(await page.locator('#case-search').isVisible());
    console.log('Scanner case import UI: passed');
  } finally { if (browser) await browser.close(); await new Promise(resolve => server.close(resolve)); }
})().catch(error => { console.error(error); process.exitCode = 1; });
