const fs = require('fs');
const path = require('path');
const assert = require('node:assert/strict');
const { chromium, webkit } = require('playwright');
const root = path.resolve(__dirname, '..');
const engine = process.env.CASE_FOLDER_ENGINE === 'webkit' ? webkit : chromium;
const candidate = {name:'匿名案例新名称（需要核对）', path:'/匿名父目录/匿名案例新名称（需要核对）', device_id:'14', inode:'99', reason:'名称相近，请核对'};
const cases = {
  42: {bound:true, available:false, real_path:'/匿名父目录/匿名案例原名称', recovery:{parent_available:true,truncated:false,candidates:[candidate]}},
  43: {bound:true, available:true, real_path:'/匿名父目录/自动恢复的新名称', recovery_notice:{token:'once',old_path:'/匿名父目录/原名称',new_path:'/匿名父目录/自动恢复的新名称'}},
  44: {bound:true, available:false, real_path:'/匿名父目录/匿名案例原名称', recovery:{parent_available:true,truncated:false,candidates:[candidate]}},
  7: {bound:true, available:true, real_path:'/匿名父目录'}
};
let confirmations = [], noticeClaims = 0;
(async () => {
  const browser = await engine.launch({headless:true, executablePath:engine === chromium ? process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH : undefined});
  const context = await browser.newContext({viewport:{width:1440,height:900}, serviceWorkers:'block', reducedMotion:'reduce'});
  await context.route('**/*', async route => {
    const url = new URL(route.request().url()), pathname = url.pathname;
    if (pathname === '/case-manager') return route.fulfill({contentType:'text/html; charset=utf-8',body:fs.readFileSync(path.join(root,'frontend/case-manager.html'))});
    if (pathname.startsWith('/static/')) {
      const file = path.join(root,'frontend',pathname.slice(8));
      if (!fs.existsSync(file)) return route.fulfill({status:404,body:''});
      const ext = path.extname(file);
      return route.fulfill({contentType:ext === '.css' ? 'text/css' : ext === '.js' ? 'text/javascript' : 'application/octet-stream',body:fs.readFileSync(file)});
    }
    const binding = pathname.match(/^\/api\/case-manager\/cases\/(\d+)\/folder-binding(?:\/(recover|recovery-notice))?$/);
    if (binding) {
      const id = Number(binding[1]), action = binding[2];
      if (action === 'recover') {
        const body = route.request().postDataJSON(); confirmations.push({id,body});
        cases[id] = {bound:true,available:true,real_path:body.path};
        return route.fulfill({json:cases[id]});
      }
      if (action === 'recovery-notice') {
        noticeClaims++;
        const notice = cases[id].recovery_notice;
        delete cases[id].recovery_notice;
        return route.fulfill({json:{notice}});
      }
      return route.fulfill({json:cases[id] || {bound:false,available:false}});
    }
    if (pathname === '/api/pwa/session-status') return route.fulfill({json:{server_reachable:true,authenticated:true,shell_version:'428'}});
    if (pathname.startsWith('/api/')) return route.fulfill({json:pathname.endsWith('/offline-snapshot') ? {version:1,cases:[],todos:[],hearings:[],preservations:[],appeals:[],options:{}} : {ok:true,items:[],counts:{}}});
    return route.fulfill({status:404,body:''});
  });
  const page = await context.newPage(), errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('http://stella.test/case-manager', {waitUntil:'domcontentloaded'});
  await page.waitForFunction(() => window.__apexCaseManagerInteractive === true && typeof openCaseDetailDrawer === 'function');
  await page.waitForTimeout(500);
  const open = id => page.evaluate(id => openCaseDetailDrawer({id,title:'匿名案件',parties:[],case_numbers:[],todos:[],hearings:[],preservations:[],appeals:[],audit_logs:[]}), id);
  await open(42);
  const panel = page.locator('#caseAutomationPanel');
  await panel.getByText('以下文件夹可能是原来的案件文件夹', {exact:false}).waitFor();
  await page.waitForTimeout(700);
  assert.equal(await panel.locator('.case-folder-status').innerText(), '待确认');
  assert.equal(await panel.getByRole('button',{name:'在 Finder 中打开'}).count(), 0);
  for (const [width,height] of [[1440,900],[1024,768],[600,850]]) {
    await page.setViewportSize({width,height});
    await page.waitForTimeout(150);
    for (const dark of [false,true]) {
      await page.evaluate(dark => {document.documentElement.classList.toggle('dark-mode',dark);document.body.classList.toggle('dark-mode',dark)}, dark);
      const size = await panel.locator('.case-folder-recovery').evaluate(el => ({overflow:el.scrollWidth-el.clientWidth, right:el.getBoundingClientRect().right}));
      assert(size.overflow <= 1 && size.right <= width + 1, JSON.stringify(size));
    }
  }
  if (process.env.CASE_FOLDER_SCREENSHOT) await page.screenshot({path:process.env.CASE_FOLDER_SCREENSHOT});
  await panel.getByRole('button',{name:'确认绑定'}).click();
  await panel.getByText('已连接').waitFor();
  assert.deepEqual(confirmations[0], {id:42,body:{old_path:'/匿名父目录/匿名案例原名称',path:candidate.path,device_id:'14',inode:'99'}});
  // The path itself copies the newly bound value. The disclosure only changes its layout.
  await page.evaluate(() => {
    window.copiedPaths = [];
    window.copyPlainText = async value => { window.copiedPaths.push(value); return true; };
  });
  const disclosure = panel.getByRole('button',{name:'完整文件夹路径',exact:true});
  const pathText = panel.getByText(candidate.path,{exact:true});
  await pathText.click();
  assert.equal(await disclosure.getAttribute('aria-expanded'),'false');
  await disclosure.press('Enter');
  assert.equal(await disclosure.getAttribute('aria-expanded'),'true');
  await pathText.press('Space');
  assert.deepEqual(await page.evaluate(() => window.copiedPaths), [candidate.path, candidate.path]);
  await open(43);
  await panel.getByText('Stella 已自动路由至新文件夹', {exact:false}).waitFor();
  assert.equal(noticeClaims,1);
  await panel.getByRole('button',{name:'知道了'}).click();
  await page.evaluate(() => loadCaseAutomationPanel(43));
  assert.equal(await panel.getByText('Stella 已自动路由至新文件夹', {exact:false}).count(),0);
  assert.equal(noticeClaims,1);
  await page.evaluate(() => {state.seriesWorkspace={id:7,title:'匿名系列案',children:[{id:44,title:'匿名子案'}]};openSeriesChildFolder(44)});
  const series = page.locator('#seriesChildFolderPanel');
  await series.getByRole('button',{name:'确认绑定'}).waitFor();
  await series.getByRole('button',{name:'确认绑定'}).click();
  await series.getByText('已连接').waitFor();
  assert.equal(confirmations[1].id,44);
  assert.deepEqual(errors,[]);
  await browser.close();
  console.log('case folder recovery browser review passed');
})().catch(error => {console.error(error); process.exit(1);});
