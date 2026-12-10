/* Run only against an anonymous, disposable Stella runtime. */
const assert=require('node:assert/strict');
const {chromium,webkit}=require(process.env.STELLA_PLAYWRIGHT_MODULE||'playwright');
const origin=process.env.STELLA_TRIBUNAL_TEST_ORIGIN;
assert.match(origin||'',/^http:\/\/127\.0\.0\.1:\d+$/);
(async()=>{
 const engine=process.env.STELLA_BROWSER_ENGINE==='webkit'?webkit:chromium;
 const browser=await engine.launch(engine===chromium&&process.env.STELLA_CHROME_EXECUTABLE?{executablePath:process.env.STELLA_CHROME_EXECUTABLE}:{});
 const page=await browser.newPage({viewport:{width:1280,height:860},serviceWorkers:'block'});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(10000);
 try{
  for(const route of ['suohan-generator','document-bundle-generator']){
   await page.goto(origin+'/'+route);const input=page.locator('#courtInput');const popup=page.locator('#apex-tribunal-picker');
   await input.click();await popup.getByText(/法院目录/).first().waitFor();
   await popup.getByRole('searchbox').fill('深圳仲裁委员会');
   await popup.locator('.apex-cause-option').filter({hasText:'深圳国际仲裁院'}).first().click();
   assert.equal(await input.inputValue(),'深圳国际仲裁院');
   await page.waitForFunction(()=>document.querySelector('#previewSuohan, #previewDocument')?.textContent.includes('深圳国际仲裁院'));
  }
  const created=await page.request.post(origin+'/api/case-manager/cases',{data:{title:'机构选择匿名测试',parties:[{name:'匿名委托人',party_group:'client'}],case_numbers:[{case_no:'（2026）粤03民初100号',court:'旧机构'}]}});
  assert.ok(created.ok(),await created.text());const id=(await created.json()).id;assert.ok(id);
  await page.goto(origin+'/case-manager');await page.waitForFunction(()=>typeof openDetail==='function'&&typeof editCaseSection==='function');
  await page.evaluate(async id=>{await openDetail('cases',id);await editCaseSection('numbers');},id);
  const field=page.locator('#caseNoRows input[name="court"]').first();await field.waitFor();await field.click();
  const popup=page.locator('#apex-tribunal-picker');await popup.getByText(/法院目录/).first().waitFor();
  await popup.getByRole('searchbox').fill('武汉仲裁委员会');await popup.locator('.apex-cause-option').filter({hasText:'武汉仲裁委员会'}).first().click();
  assert.equal(await field.inputValue(),'武汉仲裁委员会');
  await page.evaluate(()=>saveCaseSection('numbers'));
  await page.waitForTimeout(300);
  const saved=await page.request.get(origin+'/api/case-manager/cases?case_id='+id);assert.ok(saved.ok(),await saved.text());
  const payload=await saved.json();assert.ok((payload.case_numbers||[]).some(x=>x.court==='武汉仲裁委员会'),JSON.stringify(payload.case_numbers));
  await page.evaluate(async id=>{await openDetail('cases',id);await editCaseSection('numbers');},id);
  assert.equal(await page.locator('#caseNoRows input[name="court"]').first().inputValue(),'武汉仲裁委员会');
  await page.evaluate(()=>closeEditor());
  await page.evaluate(async id=>openContractWorkspace(id),id);
  const contract=page.locator('#contractCourt');await contract.waitFor();await contract.click();
  await popup.getByRole('searchbox').fill('佛山仲裁');await popup.locator('.apex-cause-option').filter({hasText:'佛山仲裁委员会'}).first().click();
  assert.equal(await contract.inputValue(),'佛山仲裁委员会');
  await page.evaluate(async()=>{closeEditor();await openSeriesWorkspace(1,'children');await openSeriesChildEditor();});
  const seriesCourt=page.locator('#childNumbers [data-series-lookup="courts"]').first();await seriesCourt.waitFor();
  await seriesCourt.click();await popup.getByRole('searchbox').fill('南京仲裁委员会');
  await popup.locator('.apex-cause-option').filter({hasText:'南京仲裁委员会'}).first().click();
  const childName='匿名仲裁子案 '+Date.now();
  await page.locator('#childFormName').fill(childName);
  await page.evaluate(()=>saveSeriesChild(0));
  const child=await page.evaluate(name=>state.seriesWorkspace.children.find(x=>x.display_name===name),childName);
  assert.ok(child, 'new series child was not saved');
  const childResponse=await page.request.get(`${origin}/api/case-manager/series/1/children/${child.id}`);
  assert.ok(childResponse.ok(),await childResponse.text());
  const childData=await childResponse.json();assert.ok((childData.case_numbers||[]).some(x=>x.court==='南京仲裁委员会'));
  await page.evaluate(()=>toggleSeriesTableEditMode());
  const cell=page.locator(`tr[data-series-child-id="${child.id}"] td[data-series-column-key="court"]`);
  await cell.getByRole('button',{name:'选择机构'}).click();
  await popup.getByRole('searchbox').fill('佛山仲裁委员会');
  await popup.locator('.apex-cause-option').filter({hasText:'佛山仲裁委员会'}).first().click();
  await page.waitForFunction(id=>state.seriesWorkspace.children.find(x=>x.id===id)?.court?.includes('佛山仲裁委员会'),child.id);
  assert.deepEqual(errors,[]);
  console.log('tribunal selector anonymous application checks passed');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
