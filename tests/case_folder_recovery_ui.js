const fs = require('fs');
const path = require('path');
const assert = require('node:assert/strict');
const { chromium, webkit } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(__dirname, '..');
const engine = process.env.CASE_FOLDER_ENGINE === 'webkit' ? webkit : chromium;
const candidate = {name:'匿名案例新名称（需要核对）', path:'/匿名父目录/匿名案例新名称（需要核对）', device_id:'14', inode:'99', reason:'名称相近，请核对'};
const cases = {
  41: {bound:true,available:false,status:'replaced',real_path:'/匿名父目录/原案件',recovery:{parent_available:true,candidates:[]}},
  42: {bound:true, available:false, real_path:'/匿名父目录/匿名案例原名称', recovery:{parent_available:true,truncated:false,candidates:[candidate]}},
  43: {bound:true, available:true, real_path:'/新位置/自动恢复的新名称', recovery_notice:{token:'once',old_path:'/匿名父目录/原名称',new_path:'/新位置/自动恢复的新名称'}},
  44: {bound:true, available:false, real_path:'/匿名父目录/匿名案例原名称', recovery:{parent_available:true,truncated:false,candidates:[candidate]}},
  7: {bound:true, available:true, real_path:'/本地文件/示例项目/在办案件/民事诉讼/建设工程施工合同纠纷/甲方工程公司与乙方建设公司'}
};
let confirmations = [], noticeClaims = 0;
async function checkCaseNavigation(page) {
  await page.setViewportSize({width:1440,height:900});
  await page.evaluate(() => openCaseDetailDrawer({
    id:7, title:'甲方工程公司与乙方建设公司建设工程施工合同纠纷', case_type:'建设工程施工合同纠纷', current_stage:'一审',
    created_at:'2026-12-01 10:00:00', updated_at:'2026-12-12 14:30:00',
    parties:[{name:'甲方工程公司',role:'原告',party_group:'client',credit_code:'EXAMPLE00000000001'},{name:'乙方建设公司',role:'被告',party_group:'other'}],
    case_numbers:[
      {number_type:'一审',case_no:'（2026）示例民初 001 号',court:'示例法院',first_filing_at:'2026-12-02'},
      {number_type:'二审',case_no:'（2026）示例民终 002 号',court:'示例中级法院',second_filing_at:'2026-12-08',second_judgment_effective_at:'2026-12-12'},
      {number_type:'执行异议之诉',case_no:'（2026）示例执异 003 号',court:'示例法院'}
    ],
    case_number_display_selection:[['一审','（2026）示例民初 001 号','示例法院'],['二审','（2026）示例民终 002 号','示例中级法院']],
    court_contact:serializeContactGroups({litigation:['李助理','王书记员','林法官','张助理'].map((name,i) => ({
      name, pinned:i < 2, order:i, organization:'示例法院', phone:'020-0000000' + i, department:['助理','书记员','法官','助理'][i]
    }))},'court'),
    hearings:[{id:1,hearing_at:'2026-12-18 09:00:00',location:'第一法庭',court_contact:'匿名经办人',party_contact:'匿名委托人联系方式'}],
    court_online:{cases:[{id:9,case_name:'建设工程施工合同纠纷',business_type:'民事一审案件',stage:'审理中',
      case_number:'（2026）示例民初 001 号',court_name:'示例法院',update_date:'2026-12-12'}]},
    audit_logs:[
      ['开庭地点','第一法庭'],['开庭时间','2026-12-18 09:00'],['当前阶段','一审'],
      ['受理机构','示例法院'],['案号','（2026）示例民初 001 号'],['案件类型','建设工程施工合同纠纷']
    ].map(([label, after], i) => ({
      summary:i < 2 ? '编辑开庭提醒' : '编辑案件信息', action:'updated',
      created_at:`2026-12-${String(12-i*2).padStart(2,'0')} 14:30:00`, changes:[{label,after}]
    }))
  }));
  await page.locator('#caseAutomationPanel .case-folder-status').waitFor();
  const browseFiles = page.locator('#caseAutomationPanel').getByRole('button',{name:'案件文件',exact:true});
  await browseFiles.waitFor();
  assert.deepEqual(await browseFiles.evaluate(button=>{
    const saved=window.openCaseFiles;
    let args;
    try { window.openCaseFiles=(...values)=>args=values; button.click(); } finally { window.openCaseFiles=saved; }
    return args;
  }), [7,'甲方工程公司与乙方建设公司建设工程施工合同纠纷']);
  const openFolder = page.locator('#caseAutomationPanel .case-folder-finder-btn');
  assert.equal(await openFolder.innerText(), '在资源管理器中打开');
  assert(await openFolder.evaluate(button => button.scrollWidth <= button.clientWidth + 1));
  const [request] = await Promise.all([
    page.waitForRequest('**/api/case-manager/cases/7/folder-binding/open'),
    openFolder.click(),
  ]);
  assert.equal(request.method(), 'POST');
  assert.equal(request.postData(), null);
  const nav = page.getByRole('navigation',{name:'案件详情分区'});
  const current = nav.locator('[aria-current="location"]');
  const body = page.locator('#drawerBody');
  const side = body.locator('.case-detail-side');
  await nav.waitFor();
  await current.filter({hasText:'文件夹与文书'}).waitFor();
  if (process.env.CASE_DETAIL_SCREENSHOT) {
    await page.locator('#toast').waitFor({state:'hidden'});
    await page.locator('#drawer').screenshot({path:process.env.CASE_DETAIL_SCREENSHOT});
  }
  const navTop = (await nav.boundingBox()).y;
  assert.equal(await nav.getByRole('button',{name:'数据日志'}).count(),0);
  await side.evaluate(node => { node.scrollTop = 80; });
  await nav.getByRole('button',{name:'案号'}).click();
  await page.waitForFunction(() => document.querySelector('[data-case-inline-section="numbers"]').getBoundingClientRect().top < innerHeight / 2);
  assert.equal(await current.innerText(),'案号');
  const numbers = body.locator('[data-case-inline-section="numbers"] .detail-table-wrap');
  assert.deepEqual((await numbers.locator('thead th').allTextContents()).slice(0,3),['阶段','案号','受理机构']);
  assert.equal(await numbers.locator('tbody tr').count(),2);
  assert(await body.evaluate(el => {
    const rect = el.getBoundingClientRect();
    return rect.top - document.getElementById('caseDetailNav').getBoundingClientRect().bottom >= 8 &&
      document.getElementById('drawerFoot').getBoundingClientRect().top - rect.bottom >= 8;
  }), 'fixed controls have room above and below the scroll viewport');
  const overviewFits = el => {
    const cells = el.querySelector('tr').cells;
    return el.scrollWidth > el.clientWidth && Math.abs(cells[3].getBoundingClientRect().left - el.getBoundingClientRect().right) < 2;
  };
  assert(await numbers.evaluate(overviewFits), 'show just the three overview columns initially');
  const number = numbers.getByText('（2026）示例民初 001 号', {exact:true});
  assert.equal(await number.evaluate(el => plainTextFromDetailField(el)), '（2026）示例民初 001 号');
  const dateButton = body.getByRole('button',{name:'查看日期'});
  const backButton = body.getByRole('button',{name:'返回概览'});
  await dateButton.click();
  await backButton.waitFor({timeout:2500});
  const datesFit = el => {
    const rect = el.getBoundingClientRect();
    const cells = [...el.querySelector('tbody tr').cells].map(td => td.getBoundingClientRect());
    return Math.abs(cells[1].left - rect.left) < 2 && Math.abs(cells[6].right - rect.right) < 2 &&
      cells[1].right <= cells[5].left + 1 && cells[1].top === cells[6].top;
  };
  assert(await numbers.evaluate(datesFit), 'keep number aligned with judgment and filing dates');
  await backButton.click();
  await dateButton.waitFor({timeout:2500});
  assert(await numbers.evaluate(overviewFits));
  await numbers.hover();
  await page.mouse.wheel(650,0);
  await backButton.waitFor({timeout:2500});
  assert(await numbers.evaluate(datesFit), 'horizontal trackpad scrolling reaches all date columns');
  await backButton.press('Enter');
  await dateButton.waitFor({timeout:2500});
  assert.equal(await current.innerText(),'案号');
  assert.equal(await side.evaluate(node => node.scrollTop),80);
  assert.equal((await nav.boundingBox()).y,navTop);
  const numberSection = body.locator('[data-case-inline-section="numbers"]');
  await numberSection.getByRole('button',{name:'展开全部'}).click();
  assert.equal(await numbers.locator('tbody tr').count(),3);
  await numberSection.getByRole('button',{name:'收起'}).click();
  // A manual scroll should keep its offset instead of snapping back to the navigation stop.
  await body.evaluate(node=>{node.scrollTop-=85;});
  const numberTop = (await numberSection.boundingBox()).y;
  await numberSection.getByRole('button',{name:'编辑案号'}).click();
  await numberSection.locator('.detail-edit-table').waitFor({timeout:2500});
  assert.equal(await numberSection.getByRole('columnheader',{name:'阶段',exact:true}).count(),1);
  assert.equal(await numberSection.getByRole('button',{name:'案号阶段'}).first().getAttribute('value'),'一审');
  assert(Math.abs((await numberSection.boundingBox()).y-numberTop)<2,'keep the case numbers in place on edit');
  await numberSection.getByRole('button',{name:'取消'}).click();
  assert(Math.abs((await numberSection.boundingBox()).y-numberTop)<2,'keep the case numbers in place on cancel');
  assert.equal(await numbers.locator('tbody tr').count(),2);
  await page.locator('#caseAutomationPanel .case-folder-status').waitFor();
  await body.locator('[data-case-inline-section="clients"]').evaluate(node => node.scrollIntoView({block:'start'}));
  await current.filter({hasText:'客户信息'}).waitFor();
  await nav.getByRole('button',{name:'开庭提醒'}).press('Enter');
  assert.equal(await body.locator('.record-section-toggle[aria-expanded="true"]').count(),1);
  await body.locator('.record-fields').getByText('第一法庭',{exact:true}).waitFor();
  assert.equal(await current.innerText(),'开庭提醒');
  assert(!/裁判机关经办人联系方式|匿名经办人/.test(await body.locator('.record-fields').innerText()));
  assert.match(await body.locator('.record-fields').innerText(),/匿名委托人联系方式/);
  for (const name of ['财产保全','上诉/异议期','一张网动态']) {
    await nav.getByRole('button',{name}).click();
    await current.filter({hasText:name}).waitFor();
    assert(await current.evaluate(button => {
      const rect = document.getElementById(button.getAttribute('aria-controls')).getBoundingClientRect();
      const bounds = document.querySelector('#drawerBody').getBoundingClientRect();
      return rect.top >= bounds.top && rect.top < bounds.bottom;
    }));
  }
  await page.setViewportSize({width:1024,height:768});
  assert(await nav.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  // The contact guide may land before the folder above it finishes loading.
  let releaseFolder;
  const folderReady = new Promise(resolve => { releaseFolder = resolve; });
  await page.route('**/cases/7/folder-binding', async route => {
    await folderReady;
    await route.fulfill({json:cases[7]});
  }, {times:1});
  await page.evaluate(() => {
    guideContactsPending = true;
    openCaseDetailDrawer(state.editing.item);
  });
  await current.filter({hasText:'联系与备忘'}).waitFor({timeout:3000});
  const contacts = body.locator('[data-case-inline-section="contacts"]');
  const contactTop = (await contacts.boundingBox()).y;
  releaseFolder();
  await page.locator('#caseAutomationPanel .case-folder-status').waitFor();
  await page.waitForFunction(top => Math.abs(document.querySelector('[data-case-inline-section="contacts"]').getBoundingClientRect().top - top) < 2,contactTop,{timeout:2500});
  assert.equal(await current.innerText(),'联系与备忘');
  assert.equal(await contacts.locator('.contact-col-pin, .contact-pin-mark').count(),0);
  const pinned = contacts.locator('.contact-col-name .contact-pin-line');
  assert.equal(await pinned.count(),2);
  assert(await pinned.first().evaluate(el => el.offsetWidth === 2 && el.offsetHeight < el.parentElement.offsetHeight));
  assert.equal(await contacts.locator('.contact-row:not(.is-pinned) .contact-pin-line').count(),0);
  const contactScroll = contacts.locator('.contact-table-wrap');
  await contactScroll.evaluate(el => { el.scrollLeft = el.scrollWidth; });
  assert(await pinned.first().evaluate(el => {
    const wrap = el.closest('.contact-table-wrap').getBoundingClientRect();
    const line = el.getBoundingClientRect();
    return line.left > wrap.left && line.right < wrap.right;
  }));
  await body.getByRole('button',{name:'编辑联系与备忘'}).click();
  const checkContactPosition = async () => {
    await page.locator('#caseAutomationPanel .case-folder-status').waitFor();
    await page.waitForFunction(top => Math.abs(document.getElementById('case-detail-contacts').getBoundingClientRect().top - top) < 2,contactTop,{timeout:2500});
    assert.equal(await current.innerText(),'联系与备忘');
  };
  await checkContactPosition();
  assert.equal(await contacts.getByRole('button',{name:'取消置顶'}).count(),2);
  await contacts.getByRole('button',{name:'取消置顶'}).first().click();
  assert.equal(await contacts.getByRole('button',{name:'取消置顶'}).count(),1);
  await contacts.locator('.case-section-tools').getByText('取消').click();
  await checkContactPosition();
  assert.equal(await pinned.count(),2);
  const original = await page.evaluate(()=>state.editing.item);
  await page.route('**/cases/7', route => route.fulfill({json:{...original, ...route.request().postDataJSON()}}), {times:1});
  await body.getByRole('button',{name:'编辑联系与备忘'}).click();
  await contacts.getByRole('button',{name:'保存',exact:true}).click();
  await body.getByRole('button',{name:'编辑联系与备忘'}).waitFor({timeout:3500});
  await checkContactPosition();
  await nav.getByRole('button',{name:'当事人'}).click();
  assert.equal(await current.innerText(),'当事人');
  await page.setViewportSize({width:390,height:844});
  await page.evaluate(() => setCaseDrawerTitle('匿名建设工程施工合同纠纷'.repeat(12)));
  await nav.getByRole('button',{name:'数据日志'}).waitFor();
  assert(await body.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  assert(await numbers.evaluate(overviewFits));
  await nav.getByRole('button',{name:'案号'}).click();
  await dateButton.click();
  await body.getByRole('button',{name:'二审日期'}).click({timeout:2500});
  await backButton.waitFor({timeout:2500});
  assert(await numbers.evaluate(datesFit));
  await numbers.evaluate(el => { el.scrollLeft = 0; });
  await dateButton.waitFor({timeout:2500});
  assert(await page.locator('#drawerTitle').evaluate(el => el.offsetHeight < 60 && el.querySelector('.case-drawer-title').title.length > 100));
  await body.evaluate(node => { node.scrollTop = node.scrollHeight; });
  await current.filter({hasText:'一张网动态'}).waitFor();
  assert(await current.evaluate(button => button.getBoundingClientRect().right <= innerWidth + 1));
  await body.evaluate(node => { node.scrollTop = 0; });
  await current.filter({hasText:'文件夹与文书'}).waitFor();
  assert(await current.evaluate(button => button.getBoundingClientRect().left >= 0));
  await page.setViewportSize({width:1920,height:2300});
  await page.evaluate(() => openCaseDetailDrawer({id:7,title:'匿名子案'},12));
  await page.locator('#caseAutomationPanel .case-folder-status').waitFor();
  await current.filter({hasText:'文件夹与文书'}).waitFor();
  await nav.getByRole('button',{name:'基础信息'}).click();
  assert.equal(await current.innerText(),'基础信息');
  await page.evaluate(() => openNewCaseDetail());
  assert.equal(await nav.isVisible(),false);
  await page.evaluate(() => closeEditor());
}
(async () => {
  const browser = await engine.launch({headless:true, executablePath:engine === chromium ? process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH : process.env.STELLA_TEST_WEBKIT_PATH});
  const context = await browser.newContext({viewport:{width:1440,height:900}, serviceWorkers:'block', reducedMotion:'reduce'});
  await context.route('**/*', async route => {
    const url = new URL(route.request().url()), pathname = url.pathname;
    if (pathname === '/api/platform-capabilities') return route.fulfill({json:{platform:'windows'}});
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
    if (pathname === '/api/case-manager/cases/7/files') return route.fulfill({json:{items:[
      {category:'court_document',relative_path:'法院文书/示例开庭通知书.pdf',exists:true,created_at:'2026-12-12 14:30:00'}
    ]}});
    if (pathname === '/api/pwa/session-status') return route.fulfill({json:{server_reachable:true,authenticated:true,shell_version:'428'}});
    if (pathname.startsWith('/api/')) return route.fulfill({json:pathname.endsWith('/offline-snapshot') ? {version:1,cases:[],todos:[],hearings:[],preservations:[],appeals:[],options:{}} : {ok:true,items:[],counts:{}}});
    return route.fulfill({status:404,body:''});
  });
  const page = await context.newPage(), errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('http://stella.test/case-manager', {waitUntil:'domcontentloaded'});
  await page.waitForFunction(() => window.__apexCaseManagerInteractive === true && typeof openCaseDetailDrawer === 'function');
  await page.waitForTimeout(500);
  await page.evaluate(() => window.StellaPlatformReady);
  await checkCaseNavigation(page);
  const open = id => page.evaluate(id => openCaseDetailDrawer({id,title:'匿名案件',parties:[],case_numbers:[],todos:[],hearings:[],preservations:[],appeals:[],audit_logs:[]}), id);
  const panel = page.locator('#caseAutomationPanel');
  await open(41);
  await panel.getByText('原路径的文件夹标识已变化', {exact:false}).waitFor();
  assert.equal(await panel.getByRole('button',{name:'确认绑定'}).count(),0);
  assert(await panel.getByRole('button',{name:'手动选择文件夹'}).isVisible());
  await open(42);
  await panel.getByText('以下文件夹可能是原来的案件文件夹', {exact:false}).waitFor();
  await page.waitForTimeout(700);
  assert.equal(await panel.locator('.case-folder-status').innerText(), '待确认');
  assert.equal(await panel.locator('button[onclick^="openCaseFolder("]').count(), 0);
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
  await panel.getByText('Stella 已核对并更新绑定路径', {exact:false}).waitFor();
  assert.equal(noticeClaims,1);
  await panel.getByRole('button',{name:'知道了'}).click();
  await page.evaluate(() => loadCaseAutomationPanel(43));
  assert.equal(await panel.getByText('Stella 已核对并更新绑定路径', {exact:false}).count(),0);
  assert.equal(noticeClaims,1);
  await page.evaluate(() => {state.seriesWorkspace={id:7,title:'匿名系列案',children:[{id:44,title:'匿名子案'}]};openSeriesChildFolder(44)});
  const series = page.locator('#seriesChildFolderPanel');
  await series.getByRole('button',{name:'确认绑定'}).waitFor();
  await series.getByRole('button',{name:'确认绑定'}).click();
  await series.getByText('已连接').waitFor();
  assert(await series.getByRole('button',{name:'在资源管理器中打开'}).isVisible());
  await page.evaluate(async () => {
    window.StellaPlatform = {platform:'darwin'};
    await renderSeriesChildFolderPanel(44);
  });
  assert(await series.getByRole('button',{name:'在 Finder 中打开'}).isVisible());
  assert.equal(confirmations[1].id,44);
  assert.deepEqual(errors,[]);
  await browser.close();
  console.log('case folder recovery browser review passed');
})().catch(error => {console.error(error); process.exit(1);});
