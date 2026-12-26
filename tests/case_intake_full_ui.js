const fs=require('fs'), path=require('path'), assert=require('assert');
const {chromium,webkit}=require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const root=path.resolve(__dirname,'..'), engine=process.env.CASE_INTAKE_ENGINE==='webkit'?webkit:chromium;
async function checkLocalCaseEntry(context, errors) {
 const page=await context.newPage();
 page.on('pageerror',e=>errors.push(e.message));
 await page.goto('http://127.0.0.1:17650/case-manager',{waitUntil:'domcontentloaded'});
 await page.waitForFunction(()=>typeof openNewCaseDetail==='function');
 await page.evaluate(()=>openNewCaseDetail());
 const card=page.locator('#caseAutomationPanel [data-wb-quick]');
 await page.locator('#caseIntakeChoose').waitFor();
 assert.equal(await card.count(),0);
 for(const width of [1536,1024,960,505,506,390,320]){
  await page.setViewportSize({width,height:900});
  for(const dark of [false,true]){
   await page.evaluate(dark=>{document.documentElement.classList.toggle('dark-mode',dark);document.body.classList.toggle('dark-mode',dark)},dark);
   const panel=page.locator('#caseAutomationPanel');
   assert(await panel.evaluate(el=>{
    const bounds=el.getBoundingClientRect(),buttons=[...el.querySelectorAll('button')].map(b=>b.getBoundingClientRect());
    const materials=el.querySelector('#caseIntakePanel'), buddy=el.querySelector('[data-wb-quick]');
    return !buddy && Math.abs(bounds.bottom-materials.getBoundingClientRect().bottom)<=2
      && el.scrollWidth<=el.clientWidth+1 && buttons.length===1
      && bounds.bottom<=document.querySelector('.case-manual-start').getBoundingClientRect().top
      && buttons.every(button=>button.width>0 && button.left>=bounds.left && button.right<=Math.min(bounds.right,innerWidth)+1
        && button.top>=bounds.top && button.bottom<=bounds.bottom);
   }),`Single intake entry at ${width}px, dark=${dark}`);
   if(process.env.CASE_INTAKE_LOCAL_PREVIEW) {
    await panel.evaluate(el=>Promise.all([...el.querySelectorAll('img')].map(img=>img.decode())));
    await panel.screenshot({path:`${process.env.CASE_INTAKE_LOCAL_PREVIEW}-${width}-${dark}.png`,animations:'disabled'});
   }
  }
 }
 await page.setViewportSize({width:1440,height:900});
 assert.equal(await page.evaluate(()=>state.editing.intake.files.length),0);
 await page.locator('.case-manual-start').getByRole('button',{name:'添加客户'}).click();
 const draft=page.locator('#case-detail-clients [data-client-name]');
 await draft.fill('未保存的匿名客户');
 await page.locator('#caseIntakeChoose').click();
 await page.locator('.case-intake-files').waitFor();
 assert.equal(await draft.inputValue(),'未保存的匿名客户');
 assert.equal(await card.count(),0);
 await page.evaluate(()=>{state.offlineMode=true;openNewCaseDetail()});
 assert.equal(await card.count(),0);
 await page.evaluate(()=>{state.offlineMode=false});
 await checkUnassignedCaseDetail(page);
 assert.equal(await card.count(),0);
 await page.close();
}

async function checkUnassignedCaseDetail(page) {
 // Match get_case_detail after a WorkBuddy creation with client_selection=unassigned.
 const item={
  id:42,case_kind:'ordinary',title:'匿名甲与匿名乙买卖合同纠纷',case_type:'买卖合同纠纷',current_stage:'一审',
  created_at:'2026-12-21 09:00:00',updated_at:'2026-12-21 09:00:00',client_profiles:[],
  parties:[
   {id:21,case_id:42,party_group:'other',role:'原告',name:'匿名甲 & <b>分部</b>',credit_code:'',client_id:null,opponent_id:31},
   {id:22,case_id:42,party_group:'other',role:'被告',name:'匿名乙',credit_code:'',client_id:null,opponent_id:32}
  ],
  case_numbers:[{id:23,case_id:42,number_type:'一审',case_no:'（2026）示例民初42号',court:'示例法院第一法庭'}],
  memo:'单独的备忘',
  party_contact:'【对方及其他方当事人】\n【联系人组】\n姓名：甲某\n电话：020-00000001\n单位：示例机构\n邮箱：a@example.com\n备注：上午联系\n\n【联系人组】\n姓名：乙某\n电话：020-00000002',
  claims:[{id:24,case_id:42,claim_mode:'add',claim_code:'1',claim_text:'支付货款 <b>本金</b> & 利息',
   amount_text:'12,345.60',currency:'人民币',calculation_basis:'100 × 单价',legal_basis:'合同第 3 条',notes:'暂计至交货日'}],
  todos:[],hearings:[],preservations:[],appeals:[],milestones:[],audit_logs:[]
 };
 await page.route(url=>url.pathname==='/api/case-manager/cases' && url.searchParams.get('case_id')==='42',
  route=>route.fulfill({json:item}));
 await page.evaluate(()=>openDetail('cases',42));
 assert.equal(await page.evaluate(()=>hasCaseClient()),false);
 const drawer=page.locator('#drawerBody');
 assert(await drawer.getByRole('button',{name:'添加客户',exact:true}).isEnabled());
 for(const [section,label,values] of [
  ['basic','基础信息',[item.title,item.case_type,item.current_stage]],
  ['parties','当事人',item.parties.flatMap(p=>[p.name,p.role])],
  ['numbers','案号',[item.case_numbers[0].case_no,item.case_numbers[0].court]]
 ]){
  const block=drawer.locator('#case-detail-'+section);
  assert(await block.getByRole('button',{name:'编辑'+label}).isDisabled());
  for(const text of values)assert(await block.getByText(text,{exact:true}).isVisible(),text);
  assert(await block.locator('.detail-list, .detail-table-wrap').evaluate(el=>getComputedStyle(el).pointerEvents!=='none'));
  await page.evaluate(key=>editCaseSection(key),section);
  assert.equal(await page.evaluate(()=>state.editing.inlineSection),'');
 }
 assert.equal(await drawer.locator('section[data-case-nav="诉讼请求"]').count(),0);
 const contacts=drawer.locator('#case-detail-contacts');
 const rows=contacts.locator('[data-contact-row]');
 assert.deepEqual(await rows.locator('.contact-name-text').allTextContents(),['甲某','乙某']);
 assert.deepEqual(await rows.locator('.contact-phone-value').allTextContents(),['020-00000001','020-00000002']);
 assert.equal(await rows.first().locator('.contact-notes-text').textContent(),'上午联系');
 const memo=contacts.locator('.contact-card.memo');
 const text=await memo.textContent();
 const claim=item.claims[0];
 for (const value of [item.memo,'1. '+claim.claim_text,'12,345.60 人民币',claim.calculation_basis,claim.legal_basis,claim.notes]) assert(text.includes(value),text);
 assert(!text.includes('1. 1'));
 assert.equal(await drawer.locator('#case-detail-parties td b, .contact-card.memo b').count(),0);
 assert.equal(await page.evaluate(()=>state.editing.item.memo),item.memo);
 await page.evaluate(async()=>{
  state.editing.item.parties[0].party_group='client';
  await editCaseSection('contacts');
 });
 assert.equal(await contacts.locator('[name=memo]').inputValue(),item.memo);
 assert.equal(await page.evaluate(()=>updatedCaseFromSection('contacts').memo),item.memo);
 await page.evaluate(()=>cancelCaseSectionEdit());
}
(async()=>{
 const browser=await engine.launch({headless:true,...(process.env.STELLA_TEST_BROWSER_PATH?{executablePath:process.env.STELLA_TEST_BROWSER_PATH}:{})});
 const context=await browser.newContext({viewport:{width:1440,height:900},userAgent:'LegalKB-NativeShell Fixture',serviceWorkers:'block',reducedMotion:'reduce'});
 let recognitionMode='normal', releaseRecognition=null, recognitionRequests=[], casePosts=[], folderBindings=[], failSave=false, holdSave=false, releaseSave=null;
 await context.route('**/*',async route=>{
  const url=new URL(route.request().url()), pathname=url.pathname;
  if(pathname==='/case-manager')return route.fulfill({status:200,contentType:'text/html; charset=utf-8',body:fs.readFileSync(path.join(root,'frontend/case-manager.html'))});
  if(pathname==='/api/ai-task-center')return route.fulfill({json:{workbuddy:true,codex:false}});
  if(pathname.startsWith('/static/')){const file=path.join(root,'frontend',pathname.slice(8));if(fs.existsSync(file)){const ext=path.extname(file), mime=ext==='.css'?'text/css':ext==='.js'?'text/javascript':'application/octet-stream';return route.fulfill({status:200,contentType:mime,body:fs.readFileSync(file)});}return route.fulfill({status:404,body:''});}
  if(pathname==='/api/case-manager/cases/42/folder-binding')return route.fulfill({json:{bound:true,available:true,real_path:'/匿名目录/案件'}});
  if(pathname==='/api/case-manager/cases/42/folder-binding/series-options')return route.fulfill({json:{bound:true,real_path:'/匿名目录',folders:[{name:'子案甲',path:'/匿名目录/子案甲'},{name:'子案乙 & 证据',path:'/匿名目录/子案乙 & 证据'}]}});
  if(pathname==='/api/case-manager/intake/folder')return route.fulfill({json:{session:'fixture',folder_path:'/匿名目录/案例材料',files:['合同.pdf','材料/通知书.pdf','材料/证据/附件.pdf','材料/另一份.pdf','材料-其他/文件.pdf']}});
  if(pathname==='/api/case-manager/clients' && route.request().method()==='POST')return route.fulfill({json:{...route.request().postDataJSON(),id:12}});
  if(pathname==='/api/case-manager/opponents' && route.request().method()==='POST')return route.fulfill({json:{...route.request().postDataJSON(),id:13}});
  if(pathname==='/api/case-manager/cases' && route.request().method()==='POST') { const payload=route.request().postDataJSON();casePosts.push(payload);if(holdSave) await new Promise(resolve=>{releaseSave=resolve});return failSave?route.fulfill({status:500,json:{detail:'模拟保存失败'}}):route.fulfill({json:{...payload,id:99}}); }
  if(pathname==='/api/case-manager/cases/99/folder-binding') {folderBindings.push(route.request().postDataJSON());return route.fulfill({json:{bound:true}});}
  if(pathname==='/api/case-manager/intake/recognize'){
   const mode=recognitionMode; recognitionRequests.push(route.request().postDataJSON());
   if(mode==='error') return route.fulfill({status:503,json:{detail:'模拟识别失败'}});
   if(mode.startsWith('hold-')) await new Promise(resolve=>{releaseRecognition=resolve;});
   if(mode==='hold-consent') return route.fulfill({json:{consent_required:['材料/通知书.pdf']}});
   return route.fulfill({json:{parties:[{name:'甲公司',role:'原告',type:'单位',source:'材料/很长的匿名材料名称和识别依据/合同.pdf（第 2 页，模型视觉识别，请核对原件）：原告甲公司'},{name:'匿名自然人',role:'被告',type:'个人',source:'材料/'+('匿名材料'.repeat(35))+'.pdf：被告匿名自然人'},{name:'乙公司',role:'第三人',type:'单位',source:'合同.pdf：第三人乙公司'},{name:' 匿名 自然人 ',role:'答辩人（被告）',type:'个人',source:'答辩材料.pdf：答辩人匿名自然人'}],case_numbers:[{case_no:'（2026）粤0104民初14215号',court:'广州市越秀区人民法院',number_type:'一审',source:'合同.pdf（文字层核对）：（2026）粤0104民初14215号'},{case_no:'（2026）粤0106民初28118号',court:'广州市天河区人民法院',number_type:'一审',source:'合同.pdf（文字层核对）：（2026）粤0106民初28118号'}],questions:[{field:'case_type',question:'本案是否为买卖合同纠纷？',value:'买卖合同纠纷',source:'合同.pdf（文字层核对）：买卖合同'},{field:'current_stage',question:'本案处于何种诉讼阶段？',value:'一审',source:'合同.pdf（文字层核对）：民事起诉状'}]}});
  }
  if(pathname==='/api/pwa/session-status')return route.fulfill({json:{server_reachable:true,authenticated:true,shell_version:'297'}});
  if(pathname.startsWith('/api/'))return route.fulfill({json:pathname.endsWith('/offline-snapshot')?{version:1,cases:[],todos:[],hearings:[],preservations:[],appeals:[],options:{}}:{ok:true,items:[],counts:{}}});
  return route.fulfill({status:404,body:''});
 });
 const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await checkLocalCaseEntry(context,errors);
 assert.deepEqual([casePosts.length,recognitionRequests.length,folderBindings.length],[0,0,0]);
 await page.goto('http://stella.test/case-manager', {waitUntil:'domcontentloaded'});
 await page.waitForFunction(()=>typeof openNewCaseDetail==='function');
 await page.evaluate(()=>showMatterLocalMenu('todos',7,'fixture',[
   {id:1,kind:'file',name:"证据 <副本>.pdf",path:'/示例/证据 <副本>.pdf',exists:true},
   {id:2,kind:'folder',name:'已移走',path:'/示例/已移走',exists:false},
   {id:3,kind:'folder',name:'资料',path:'/示例/资料',exists:true},
 ]));
 const matter=page.locator('#matterLocalMenu');
 assert.equal(await matter.getByText('证据 <副本>.pdf',{exact:true}).count(),1);
 assert(await matter.getByRole('button',{name:/已移走/}).isDisabled());
 await matter.getByRole('button',{name:/证据/}).press('ArrowDown');
 assert(await matter.getByRole('button',{name:/资料/}).evaluate(el=>el===document.activeElement));
 const opened=page.waitForRequest('**/matters/todos/7/local-links/3/open');
 await page.keyboard.press('Enter'); await opened;
 assert(!await matter.isVisible());
 await page.evaluate(()=>openNewCaseDetail());
 await page.locator('#caseIntakePanel').waitFor();
 assert.equal(await page.locator('#caseAutomationPanel [data-wb-quick]').count(),0,'remote visitors cannot launch a local WorkBuddy');
 const manual=page.locator('.case-manual-start');
 assert.match(await page.locator('.intake-welcome').innerText(),/无需先添加客户/);
 assert.equal(await page.locator('#drawerBody [data-case-nav="基础信息"], .new-case-flow-steps').count(),0);
 await page.waitForTimeout(500);
 for(const [w,h] of [[1440,900],[1024,768],[600,850]]){
  await page.setViewportSize({width:w,height:h});
  for(const dark of [false,true]){
   await page.evaluate(dark=>{document.documentElement.classList.toggle('dark-mode',dark);document.body.classList.toggle('dark-mode',dark)},dark);
   const geometry=await page.evaluate(()=>{const card=document.querySelector('#caseAutomationPanel').getBoundingClientRect(), text=document.querySelector('.intake-welcome p').getBoundingClientRect(), button=document.querySelector('#caseIntakeChoose').getBoundingClientRect();return {left:text.left-card.left,button:button.left-card.left,right:card.right-text.right,cardOverflow:document.querySelector('#caseIntakePanel').scrollWidth-document.querySelector('#caseIntakePanel').clientWidth};});
   assert(await manual.evaluate(el=>el.scrollWidth<=el.clientWidth+1 && el.getBoundingClientRect().top>=document.querySelector('#caseAutomationPanel').getBoundingClientRect().bottom));
   assert(geometry.left>=12 && geometry.button>=12 && geometry.right>=12 && geometry.cardOverflow<=1,JSON.stringify(geometry));
  }
 }
 await page.setViewportSize({width:1440,height:900});
 await page.evaluate(()=>{document.documentElement.classList.remove('dark-mode');document.body.classList.remove('dark-mode')});
 if(process.env.CASE_INTAKE_START_SCREENSHOT) await page.locator('.case-detail-main').evaluate(async el=>{
   const a=el.getBoundingClientRect(), b=el.querySelector('.case-manual-start').getBoundingClientRect();
   return {x:a.left-8,y:a.top-8,width:a.width+16,height:b.bottom-a.top+16};
 }).then(clip=>page.screenshot({path:process.env.CASE_INTAKE_START_SCREENSHOT,clip}));
 if(process.env.CASE_INTAKE_FULL_SCREENSHOT) await page.screenshot({path:process.env.CASE_INTAKE_FULL_SCREENSHOT});
 assert.equal(await page.locator('#caseAutomationPanel button').count(),1);
 assert.equal(await page.getByRole('button',{name:'绑定案件文件夹',exact:true}).count(),0);
 assert.equal(await page.getByText('AI 智能立案',{exact:true}).count(),0);
 await manual.getByRole('button',{name:'添加客户'}).click();
 await page.locator('#case-detail-clients [data-client-name]').waitFor({timeout:3000});
 await page.locator('#case-detail-clients').getByRole('button',{name:'取消',exact:true}).click();
 await manual.waitFor();
 assert.equal(await page.evaluate(()=>hasCaseClient()),false);
 await page.getByRole('button',{name:'选择案件材料',exact:true}).click();
 if(process.env.CASE_INTAKE_PICKER_SCREENSHOT) await page.screenshot({path:process.env.CASE_INTAKE_PICKER_SCREENSHOT});
 await page.getByLabel('材料',{exact:true}).check();
 assert.deepEqual((await page.evaluate(()=>state.editing.intake.selected)).sort(),['材料/通知书.pdf','材料/证据/附件.pdf','材料/另一份.pdf'].sort());
 await page.getByRole('button',{name:'展开文件夹 材料',exact:true}).click();
 await page.getByText('通知书.pdf',{exact:true}).click();
 assert.equal(await page.locator('input[data-intake-dir="材料"]').evaluate(el=>el.indeterminate),true);
 assert.equal((await page.evaluate(()=>state.editing.intake.selected)).length,2);
 await page.getByRole('button',{name:'收起文件夹 材料',exact:true}).press('ArrowLeft');
 assert.equal(await page.getByText('通知书.pdf',{exact:true}).count(),0);
 await page.keyboard.press('ArrowRight');
 await page.getByText('通知书.pdf',{exact:true}).waitFor();
 assert.equal(await page.getByLabel('材料',{exact:true}).evaluate(el=>el.indeterminate),true);
 await page.getByRole('button',{name:'选择全部',exact:true}).click();
 recognitionMode='error';
 await page.getByRole('button',{name:'开始识别所选材料',exact:true}).click();
 await page.waitForFunction(()=>!state.editing.intake.busy);
 assert.equal(await page.locator('.summary-generation-glow').count(),0);
 assert.equal((await page.evaluate(()=>state.editing.intake.selected)).length,5);
 await page.emulateMedia({reducedMotion:'no-preference'});
 recognitionMode='hold-consent';
 await page.getByRole('button',{name:'开始识别所选材料',exact:true}).click();
 await page.locator('#caseIntakeProgress .summary-generation-glow.is-visible').waitFor();
 assert.equal(await page.locator('#caseIntakeGlow').getAttribute('aria-busy'),'true');
 assert.equal(await page.locator('#caseIntakePanel fieldset').evaluate(el=>el.disabled),true);
 assert.equal(await page.locator('#caseIntakeProgress canvas').count(),1);
 assert.equal(await page.locator('#caseIntakeProgress').innerText().then(t=>t.includes('%')),false);
 if(process.env.CASE_INTAKE_PROGRESS_SCREENSHOT) { await page.waitForTimeout(1200); await page.screenshot({path:process.env.CASE_INTAKE_PROGRESS_SCREENSHOT}); }
 await page.evaluate(()=>window.postMessage({type:'apex:page-visibility',version:1,active:false},location.origin));
 await page.waitForFunction(()=>!window.ApexLifecycle.active && document.querySelector('#caseIntakeGlow').hidden);
 await page.waitForTimeout(150);
 const pausedCanvas=await page.locator('#caseIntakeGlow canvas').evaluate(el=>el.toDataURL());
 await page.waitForTimeout(200);
 assert.equal(await page.locator('#caseIntakeGlow canvas').evaluate(el=>el.toDataURL()),pausedCanvas);
 await page.evaluate(()=>window.postMessage({type:'apex:page-visibility',version:1,active:true},location.origin));
 await page.waitForFunction(()=>window.ApexLifecycle.active && !document.querySelector('#caseIntakeGlow').hidden);
 await page.waitForFunction(previous=>document.querySelector('#caseIntakeGlow canvas').toDataURL()!==previous,pausedCanvas);
 assert(releaseRecognition); releaseRecognition(); releaseRecognition=null;
 await page.getByRole('button',{name:'同意并继续识别'}).waitFor();
 assert.equal(await page.locator('.summary-generation-glow').count(),0);
 assert.equal(recognitionRequests.at(-1).allow_cloud_ocr,false);
 await page.emulateMedia({reducedMotion:'reduce'});
 recognitionMode='hold-success';
 await page.getByRole('button',{name:'同意并继续识别'}).click();
 await page.locator('#caseIntakeProgress .summary-generation-glow.is-visible').waitFor();
 assert.equal(await page.locator('#caseIntakeProgress .summary-glow-text').evaluate(el=>getComputedStyle(el).animationName),'none');
 assert(releaseRecognition); releaseRecognition(); releaseRecognition=null;
 await page.getByText('模型视觉识别，请核对原件',{exact:false}).first().waitFor({state:'visible'});
 assert.equal(recognitionRequests.at(-1).allow_cloud_ocr,true);
 assert.equal(recognitionRequests.at(-1).paths.length,5);
 assert.equal(await page.locator('.summary-generation-glow').count(),0);
 assert.equal(await page.locator('.case-intake-party').count(),3);
 assert.equal(await page.locator('[data-intake-records] h3').innerText(),'识别记录');
 const titleBox=page.locator('#intakeCaseTitle');
 assert.match(await titleBox.inputValue(),/买卖合同纠纷$/);
 assert.equal(await page.locator('#drawerFoot #confirmCaseTask').count(),1);
 assert.equal(await page.locator('.case-intake-results select').count(),0);
 const grouped=page.locator('.case-intake-party').nth(1);
 assert.match(await grouped.innerText(),/答辩材料.pdf/);
 assert.match(await grouped.innerText(),/被告匿名自然人/);
 assert.equal(await grouped.getByLabel('诉讼地位').inputValue(),'被告');
 assert.equal(await page.locator('.case-intake-number').count(),2);
 for(const [w,h] of [[1440,900],[1024,768],[600,850],[390,810]]) {
  await page.setViewportSize({width:w,height:h});
  for(const dark of [false,true]) {
   await page.evaluate(dark=>{document.documentElement.classList.toggle('dark-mode',dark);document.body.classList.toggle('dark-mode',dark)},dark);
   const bounds=await page.locator('#caseIntakePanel').evaluate(el=>({overflow:el.scrollWidth-el.clientWidth,left:el.getBoundingClientRect().left,right:el.getBoundingClientRect().right}));
   assert(bounds.overflow<=1 && bounds.right<=w+1, JSON.stringify(bounds));
   assert(await page.locator('#intakeParties').evaluate(section=>{
    const cards=[...section.querySelectorAll('.case-intake-party')];
    const group=section.getBoundingClientRect();
    return cards.every((card,i)=>{
     const rect=card.getBoundingClientRect();
     return rect.left>group.left && rect.right<group.right &&
       (!i || rect.top>cards[i-1].getBoundingClientRect().bottom) &&
       getComputedStyle(card).backgroundColor!==getComputedStyle(section).backgroundColor;
    });
   }),`Distinct intake cards at ${w}px dark=${dark}`);
   if(w===390 && dark && process.env.CASE_INTAKE_RESULT_SCREENSHOT) {
    await page.locator('#intakeParties').evaluate(el=>el.scrollIntoView({block:'start',behavior:'instant'}));
    await page.screenshot({path:process.env.CASE_INTAKE_RESULT_SCREENSHOT.replace(/\.png$/, '-narrow.png'),animations:'disabled'});
    await page.locator('#drawerBody').evaluate(el=>el.scrollTop=0);
   }
   assert.deepEqual(await page.locator('.case-intake-question').evaluateAll(cards=>cards.map(card=>card.scrollWidth-card.clientWidth<=1)),[true,true,true,true,true,true,true]);
  }
 }
 await page.setViewportSize({width:1440,height:900});
 await page.evaluate(()=>{document.documentElement.classList.remove('dark-mode');document.body.classList.remove('dark-mode')});
 if(process.env.CASE_INTAKE_RESULT_SCREENSHOT) {
  await page.locator('#drawer').evaluate(async drawer=>{
   await new Promise(resolve=>requestAnimationFrame(resolve));
   await Promise.allSettled(drawer.getAnimations({subtree:true}).filter(a=>a instanceof CSSTransition).map(a=>a.finished));
  });
  await page.screenshot({path:process.env.CASE_INTAKE_RESULT_SCREENSHOT});
 }
 const nav=page.getByRole('navigation',{name:'建案核对分区'});
 const body=page.locator('#drawerBody');
 const fixedTop=async()=>page.locator('#caseIntakeResultsTitle,.case-intake-result-count,#caseIntakeNav').evaluateAll(els=>els.map(el=>el.getBoundingClientRect().top));
 const origin=await fixedTop();
 assert.equal(origin.length,3);
 assert(await page.locator('#drawer').evaluate(el=>el.getBoundingClientRect().top>0 && el.getBoundingClientRect().right<innerWidth));
 async function jump(name) {
  await nav.getByRole('button',{name,exact:true}).click();
  await nav.locator('[aria-current="location"]').filter({hasText:name}).waitFor({timeout:2500});
  assert.deepEqual(await fixedTop(),origin);
  assert(await nav.locator('[aria-current]').evaluate(el=>{
   const rect=document.getElementById(el.getAttribute('aria-controls')).getBoundingClientRect();
   const view=document.getElementById('drawerBody').getBoundingClientRect();
   return rect.top>=view.top-1 && rect.top<view.bottom;
  }),name);
 }
 async function chooseInPlace(key) {
  const target=page.locator('[data-intake-choice="'+key+'"]');
  await target.evaluate(el=>el.scrollIntoView({block:'center',behavior:'instant'}));
  const position=await body.evaluate(el=>el.scrollTop);
  await target.click();
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  assert.equal(await body.evaluate(el=>el.scrollTop),position,key);
  assert.equal(await target.getAttribute('aria-pressed'),'true',key);
  assert.deepEqual(await fixedTop(),origin);
 }
 await jump('案号');
 await jump('其他信息');
 await jump('案件材料');
 await jump('案名与案由');
 await chooseInPlace('party-0-client');
 assert.equal(await page.locator('.case-intake-result-count strong').innerText(),'7');
 if(process.env.CASE_INTAKE_RESULT_SCREENSHOT) {
  await jump('当事人');
  for(const dark of [false,true]) {
   await page.evaluate(dark=>{document.documentElement.classList.toggle('dark-mode',dark);document.body.classList.toggle('dark-mode',dark)},dark);
   await page.screenshot({path:process.env.CASE_INTAKE_RESULT_SCREENSHOT.replace(/\.png$/,dark?'-parties-dark.png':'-parties.png'),animations:'disabled'});
  }
  await page.evaluate(()=>{document.documentElement.classList.remove('dark-mode');document.body.classList.remove('dark-mode')});
 }
 await chooseInPlace('question-0-yes');
 await chooseInPlace('question-0-no');
 recognitionMode='normal';
 await page.locator('#caseIntakePanel .case-intake-actions button').first().click();
 await page.getByRole('button',{name:'开始识别所选材料'}).click();
 await page.locator('#intakeCaseTitle').waitFor();
 await jump('当事人');
 await chooseInPlace('party-2-skip');
 await chooseInPlace('number-1-no');
 await body.evaluate(el=>el.scrollTop=0);
 await nav.locator('[aria-current]').filter({hasText:'案件材料'}).waitFor({timeout:2500});
 const party=page.locator('.case-intake-party').first();
 const skip=party.getByRole('button',{name:'暂不录入'}), client=party.getByRole('button',{name:'委托人',exact:true});
 assert.equal(await skip.getAttribute('aria-pressed'),'true');
 assert.equal(await skip.isEnabled(),true);
 await client.focus(); await client.press('Space');
 assert.equal(await party.getByRole('button',{name:'委托人',exact:true}).getAttribute('aria-pressed'),'true');
 assert.equal(await page.evaluate(()=>document.activeElement?.dataset.intakeChoice),'party-0-client');
 assert.equal(await page.locator('.case-intake-result-count strong').innerText(),'5');
 for(const key of ['party-1-other','party-2-skip','number-0-yes','number-1-no','question-1-yes']){
  assert.equal(await page.locator('[data-intake-choice="'+key+'"]').getAttribute('aria-pressed'),'true',key);
 }
 assert.equal(await page.locator('[data-intake-choice="question-0-yes"]').getAttribute('aria-pressed'),'true');
 await chooseInPlace('number-1-yes');
 await chooseInPlace('party-1-skip');
 await chooseInPlace('party-1-other');
 assert.equal(await page.locator('.case-intake-result-count strong').innerText(),'6');
 assert.equal(await titleBox.inputValue(),'甲公司与匿名自然人买卖合同纠纷');
 assert.deepEqual(await page.evaluate(()=>state.editing.intake.parties.map(p=>p.group)),['client','other','']);
 await page.getByRole('button',{name:'诉讼阶段',exact:true}).click();
 const stageMenu=page.getByRole('dialog',{name:'选择案件阶段'});
 await stageMenu.getByRole('button',{name:'检察监督',exact:true}).click();
 if(process.env.CASE_STAGE_SCREENSHOT) await page.screenshot({path:process.env.CASE_STAGE_SCREENSHOT});
 await stageMenu.getByRole('searchbox').fill('申请检察监督');
 await stageMenu.getByRole('button',{name:/^申请检察监督/}).click();
 assert.equal(await page.evaluate(()=>state.editing.intake.questions.find(q=>q.field==='current_stage').value),'申请检察监督');
 await page.setViewportSize({width:390,height:700});
 await page.evaluate(()=>{document.documentElement.classList.add('dark-mode');document.body.classList.add('dark-mode')});
 await page.getByRole('button',{name:'诉讼阶段',exact:true}).click();
 await stageMenu.getByRole('button',{name:'仲裁司法审查',exact:true}).waitFor();
 const stageBounds=await stageMenu.boundingBox();
 assert(stageBounds.x>=0 && stageBounds.x+stageBounds.width<=391 && stageBounds.y>=0 && stageBounds.y+stageBounds.height<=701,JSON.stringify(stageBounds));
 await page.keyboard.press('Escape');
 await page.setViewportSize({width:1440,height:900});
 await page.evaluate(()=>{document.documentElement.classList.remove('dark-mode');document.body.classList.remove('dark-mode')});
 const causeInput=page.getByLabel('案件类型（案由）');
 await causeInput.click();
 const causeMenu=page.getByRole('dialog',{name:'选择案由或罪名'});
 await causeMenu.getByRole('searchbox').fill('案外人执行异议之诉');
 await causeMenu.locator('.apex-cause-option').filter({hasText:'案外人执行异议之诉'}).first().click();
 assert.equal(await page.evaluate(()=>state.editing.intake.questions.find(q=>q.field==='case_type').value),'案外人执行异议之诉');
 for (const selector of ['.case-intake-question']) {
  const overflow=await page.locator(selector).first().evaluate(el=>el.scrollWidth<=el.clientWidth+1);
  assert(overflow,selector+' overflows');
 }
 await page.getByLabel('当事人名称').first().fill('甲公司修正');
 await page.getByLabel('诉讼地位').first().fill('上诉人');
 await causeInput.fill('合同纠纷');
 assert.equal(await page.evaluate(()=>state.editing.intake.parties[0].name),'甲公司修正');
 assert.equal(await page.evaluate(()=>state.editing.intake.parties[0].role),'上诉人');
 assert.equal(await page.evaluate(()=>state.editing.intake.questions[0].value),'合同纠纷');
 await page.locator('[data-intake-choice="question-0-yes"]').click();
 assert.equal(await titleBox.inputValue(),'甲公司修正与匿名自然人合同纠纷');
 await titleBox.fill('手动案名');
 await page.locator('[data-intake-choice="party-1-skip"]').click();
 assert.equal(await titleBox.inputValue(),'手动案名');
 await page.locator('.intake-title-row button').click();
 assert.equal(await titleBox.inputValue(),'甲公司修正合同纠纷');
 await grouped.getByRole('button',{name:'拆分同名当事人'}).click();
 assert.equal(await page.locator('.case-intake-party').count(),4);
 assert.equal(await page.locator('.case-intake-party').nth(2).getByLabel('诉讼地位').inputValue(),'答辩人（被告）');
 await page.evaluate(()=>{state.editing.item.client_profiles=[{id:1,name:'甲公司'}];state.editing.intake.parties=[];state.editing.intake.questions=[];});
 await page.locator('.case-intake-number').nth(0).getByRole('button',{name:'确认填入'}).click();
 await page.locator('.case-intake-number').nth(1).getByRole('button',{name:'确认填入'}).click();
 await page.getByRole('button',{name:'确认建案'}).click();
 await page.locator('[data-case-inline-section="basic"] .case-section-tools').waitFor();
 assert(!await nav.isVisible());
 assert(await page.locator('#drawerTitle').isVisible());
 await page.waitForFunction(()=>{const section=document.querySelector('[data-case-inline-section="basic"]'), body=document.querySelector('#drawerBody');return section.getBoundingClientRect().top>=body.getBoundingClientRect().top-5 && section.getBoundingClientRect().top<body.getBoundingClientRect().bottom;});
 const stageButton=page.getByRole('button',{name:'当前阶段',exact:true});
 await stageButton.click();
 await stageMenu.getByRole('button',{name:'仲裁司法审查',exact:true}).click();
 await stageMenu.getByRole('searchbox').fill('仲裁协议无效');
 await stageMenu.getByRole('button',{name:/^申请确认仲裁协议无效/}).click();
 assert.equal(await stageButton.evaluate(el=>el.value),'申请确认仲裁协议无效');
 await stageButton.click();
 await stageMenu.getByRole('searchbox').fill('自定义特殊阶段');
 await stageMenu.getByRole('button',{name:'创建自定义阶段：自定义特殊阶段'}).click();
 assert.equal(await stageButton.evaluate(el=>el.value),'自定义特殊阶段');
 assert.deepEqual(await page.evaluate(()=>state.editing.item.case_numbers.map(n=>[n.case_no,n.court,n.number_type])),[['（2026）粤0104民初14215号','广州市越秀区人民法院','一审'],['（2026）粤0106民初28118号','广州市天河区人民法院','一审']]);
 await page.locator('#drawerCloseButton').click();
 await page.getByRole('alertdialog').getByText('案件尚未创建').waitFor();
 await page.getByRole('button',{name:'继续填写'}).click();
 assert.equal(await page.getByRole('alertdialog').count(),0);
 await page.evaluate(()=>{openNewCaseDetail();state.editing.intake={folderPath:'/匿名目录/案例材料',files:[],selected:[],result:{},parties:[{name:'甲公司',role:'原告',type:'单位',group:'client'},{name:'乙公司',role:'被告',type:'单位',group:'other'}],caseNumbers:[{case_no:'（2026）测试1号',accepted:true}],questions:[{field:'case_type',value:'合同纠纷',accepted:true},{field:'current_stage',value:'一审',accepted:true}]};renderOpenCaseDetail();});
 await page.locator('.case-intake-result-footer').scrollIntoViewIfNeeded();
 assert(await page.locator('#drawerBody').evaluate(el=>el.scrollTop)>0);
 holdSave=true;
 await page.getByRole('button',{name:'确认建案'}).click();
 await page.locator('.intake-applying-overlay canvas').waitFor();
 assert.equal(await page.locator('.intake-applying-overlay').innerText().then(t=>t.includes('正在整理案件信息')),true);
 assert.equal(await page.locator('#drawerBody').evaluate(el=>el.inert),true);
 for(let i=0;!releaseSave && i<500;i++) await new Promise(resolve=>setTimeout(resolve,10));
 assert(releaseSave, 'case save did not start');
 holdSave=false; releaseSave();
 await page.waitForFunction(()=>!state.editing.isNew);
 await page.waitForFunction(()=>!document.querySelector('.intake-applying-overlay'));
 assert.equal(await page.locator('#drawerBody').evaluate(el=>el.inert),false);
 assert.equal(await page.locator('#drawerBody').evaluate(el=>el.scrollTop),0);
 assert.equal(casePosts.length,1);
 assert.equal(casePosts[0].title,'甲公司与乙公司合同纠纷');
 assert.equal(casePosts[0].current_stage,'一审');
 assert.equal(casePosts[0].case_numbers[0].case_no,'（2026）测试1号');
 assert.equal(folderBindings[0].folder_path,'/匿名目录/案例材料');
 failSave=true;
 await page.evaluate(()=>{openNewCaseDetail();state.editing.intake={folderPath:'/匿名目录/案例材料',files:[],selected:[],result:{},parties:[{name:'甲公司',material_role:'甲方一',role:'',type:'单位',group:'client'}],caseNumbers:[],questions:[{field:'case_type',value:'合同纠纷',accepted:true}]};renderOpenCaseDetail();});
 await titleBox.fill('人工命名的合同纠纷');
 assert.equal(await page.getByLabel('诉讼地位').inputValue(),'');
 assert.match(await page.locator('.intake-material-role').innerText(),/甲方一/);
 await page.getByRole('button',{name:'确认建案'}).click();
 await page.waitForFunction(()=>!state.editing.intake.busy);
 assert.equal(await page.locator('.intake-applying-overlay').count(),0);
 assert.equal(await page.locator('#drawerBody').evaluate(el=>el.inert),false);
 assert.equal(await page.evaluate(()=>state.editing.isNew),true);
 assert.equal(await page.locator('[data-case-inline-section="basic"] [name="title"]').inputValue(),'人工命名的合同纠纷');
 assert.equal(casePosts[1].parties[0].role,'');
 assert(!('material_role' in casePosts[1].parties[0]));
 failSave=false;
 await page.locator('[data-case-inline-section="basic"] .case-section-tools').getByRole('button',{name:'保存'}).click();
 await page.waitForFunction(()=>!state.editing.isNew);
 assert.equal(await page.locator('#drawerBody').evaluate(el=>el.scrollTop),0);
 assert.equal(casePosts.length,3);
 await page.evaluate(()=>openNewCaseDetail());
 await manual.getByRole('button',{name:'添加客户'}).click();
 await page.locator('#case-detail-clients [data-client-name]').fill('手动录入测试客户');
 await page.locator('#case-detail-clients').getByRole('button',{name:'保存',exact:true}).click();
 await page.getByRole('button',{name:'编辑基础信息',exact:true}).waitFor({timeout:3000});
 assert.equal(await manual.count(),0);
 assert.equal(casePosts.length,3,'saving a client alone must not create a case');
 await page.evaluate(()=>{
  openNewCaseDetail();
  const panel=$('caseAutomationPanel');
  panel.innerHTML='<div id="caseTaskReview" class="task-native"><div class="task-review"></div></div>';
  const parties=['示例一公司','示例二公司','示例三公司','示例自然人','示例施工公司'].map((name,i)=>({
   name,party_type:i===3?'个人':'单位',role:'',material_role:['甲方一（甲方）','甲方二','甲方三','甲方四','乙方'][i]}));
  mountTaskReview({parties,title:'工程款确认书（编号：DEMO-01）',case_type:'建设工程施工合同纠纷',case_type_basis:'乙方承建厂房，甲方确认尚欠工程款。'},
    panel.querySelector('.task-review'),payload=>{window.submitted=payload});
 });
 assert.equal(await titleBox.inputValue(),'示例一公司等与示例施工公司建设工程施工合同纠纷');
 await page.locator('[data-intake-choice="party-2-client"]').click();
 assert.equal(await titleBox.inputValue(),'示例三公司等与示例施工公司建设工程施工合同纠纷');
 assert.deepEqual(await page.getByLabel('诉讼地位').evaluateAll(els=>els.map(el=>el.value)),Array(5).fill(''));
 if(process.env.CASE_INTAKE_RESULT_SCREENSHOT) {
  await page.locator('#drawerBody').evaluate(el=>el.scrollTop=0);
  const clip=await page.locator('.case-intake-results').evaluate(el=>{
   const {x,y,width}=el.getBoundingClientRect();
   return {x,y,width,height:el.querySelector('.case-intake-party').getBoundingClientRect().bottom-y+8};
  });
  await page.screenshot({path:process.env.CASE_INTAKE_RESULT_SCREENSHOT.replace(/\.png$/, '-contract.png'),clip,animations:'disabled'});
 }
 await page.locator('[data-intake-choice="question-0-no"]').click();
 assert.equal(await titleBox.inputValue(),'示例三公司等与示例施工公司');
 await page.locator('[data-intake-choice="question-0-yes"]').click();
 await page.locator('#confirmCaseTask').click();
 await page.waitForFunction(()=>!!window.submitted && !document.querySelector('.intake-applying-overlay'));
 const contract=await page.evaluate(()=>window.submitted);
 assert.deepEqual(contract.clients,[2]);
 assert.equal(contract.reviewed_draft.title,'示例三公司等与示例施工公司建设工程施工合同纠纷');
 assert(!JSON.stringify(contract).includes('甲方'));
 assert(!('case_type_basis' in contract.reviewed_draft));
 await page.evaluate(()=>openNewCaseDetail());
 await page.getByRole('button',{name:'选择案件材料',exact:true}).click();
 await page.getByRole('button',{name:'选择全部',exact:true}).waitFor();
 assert.equal(await page.evaluate(()=>state.editing.intake.folderPath),'/匿名目录/案例材料');
 assert.equal(await page.locator('#caseAutomationPanel h3').innerText(),'案件文件夹与文书');
 await page.evaluate(()=>{state.editing={tab:'cases',mode:'detail',isNew:false,item:{id:42,title:'匿名案件',parties:[],case_numbers:[],todos:[],hearings:[],preservations:[],appeals:[],audit_logs:[]}};renderOpenCaseDetail();});
 await page.locator('#caseAutomationPanel').getByText('案件文件夹与文书').waitFor();
 assert.equal(await page.locator('#caseIntakeChoose').count(),0);
 const menuButton=page.locator('#caseAutomationPanel').getByRole('button',{name:'文书与文件夹工具'});
 await menuButton.scrollIntoViewIfNeeded();
 await page.waitForTimeout(600);
 await page.mouse.move(0,0);
 await menuButton.click();
 const menu=page.getByRole('menu',{name:'文书与文件夹工具'});

 await menu.waitFor({state:'visible',timeout:2000});
 for(const name of ['合同','文书合集','案卷归档','一张网自动化立案','重新绑定文件夹','解绑文件夹']) assert.equal(await menu.getByRole('menuitem',{name,exact:false}).count(),1,name);
 assert.equal(await menuButton.getAttribute('aria-expanded'),'true');
 await page.keyboard.press('Escape');
 assert.equal(await menuButton.getAttribute('aria-expanded'),'false');
 assert.equal(await menuButton.evaluate(el=>document.activeElement===el),true);
 await menuButton.press('ArrowDown');
 assert.equal(await menuButton.getAttribute('aria-expanded'),'true');
 await page.keyboard.press('Escape');
 await page.evaluate(()=>{window.openCaseWorkflows=(id)=>{window.testOpenedCase=id;};});
 await page.locator('#caseAutomationPanel').getByRole('button',{name:'案件中台'}).click();
 assert.equal(await page.evaluate(()=>window.testOpenedCase),42);
 await page.setViewportSize({width:390,height:700});
 await page.evaluate(()=>{closeEditor(); state.seriesWorkspace={id:7}; openSeriesIntake();});
 await page.locator('#seriesIntakeChoose').click();
 await page.locator('#seriesIntakeSearch').fill('证据/附件');
 const seriesPicker=page.locator('#seriesIntakeMaterials');
 await seriesPicker.getByText('附件.pdf',{exact:true}).click();
 assert.equal(await seriesPicker.getByLabel('材料/证据/附件.pdf',{exact:true}).isChecked(),true);
 assert(await seriesPicker.evaluate(el=>el.scrollWidth<=el.clientWidth+1 && el.clientWidth>0));
 assert.deepEqual(await page.evaluate(()=>{const d=currentSeriesIntake();return [...d.selected];}),['材料/证据/附件.pdf']);
 await page.evaluate(()=>{closeSeriesSide();openSeriesFolderDialog({childId:42});});
 await page.locator('#seriesFolderTabExisting').click();
 const folderPicker=page.locator('#seriesFolderOptionList');
 await folderPicker.getByText('子案甲',{exact:true}).waitFor();
 assert(await folderPicker.evaluate(el=>el.scrollWidth<=el.clientWidth+1 && el.clientWidth>0));
 await page.locator('#seriesFolderDialogFilter').fill('证据');
 assert.equal(await folderPicker.getByRole('button').count(),1);
 await folderPicker.getByRole('button',{name:'选择文件夹 子案乙 & 证据'}).click();
 assert.equal(await page.evaluate(()=>state.seriesFolderDialog.selectedFolder),'子案乙 & 证据');
 await page.locator('#seriesFolderTabNew').click();
 await page.locator('#seriesFolderTabExisting').click();
 assert.equal(await page.locator('#confirmSeriesFolderDialogButton').isEnabled(),true);
 await page.locator('#seriesFolderDialogFilter').fill('');
 await folderPicker.getByText('子案甲',{exact:true}).click();
 assert.equal(await folderPicker.getByText('已选择',{exact:true}).count(),1);
 assert.equal(await page.evaluate(()=>state.seriesFolderDialog.selectedFolder),'子案甲');
 const binding=page.waitForRequest('**/cases/42/folder-binding/bind-in-series');
 await page.locator('#confirmSeriesFolderDialogButton').click();
 assert.deepEqual((await binding).postDataJSON(),{name:'子案甲'});
 assert.deepEqual(errors,[]);
 await browser.close();console.log('full case intake drawer browser review passed');
})().catch(error=>{console.error(error);process.exit(1)});
