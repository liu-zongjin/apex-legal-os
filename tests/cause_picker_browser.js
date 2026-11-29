/* Run against a local Stella server backed by an empty test database. */
const assert = require('node:assert/strict');
const { chromium, webkit } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const origin = process.env.STELLA_CAUSE_TEST_ORIGIN;
assert.match(origin || '', /^http:\/\/127\.0\.0\.1:\d+$/);

async function check(engine) {
  const chrome = process.env.STELLA_CHROME_EXECUTABLE;
  const browser = await engine.launch(chrome && engine === chromium ? { executablePath: chrome } : {});
  try {
    const page = await browser.newPage({ serviceWorkers: 'block', viewport: { width: 1280, height: 860 } });
    await page.addInitScript(() => localStorage.setItem('stella.welcome.dismissed.v1', '1'));
    page.setDefaultTimeout(8000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const popup = page.locator('#apex-cause-picker');
    const search = popup.getByRole('searchbox');
    const input = page.locator('#caseTypeInput');
    const pick = label => popup.locator('.apex-cause-option').filter({ hasText: label }).first();
    const open = async field => {
      await field.click();
      await popup.waitFor({ state: 'visible' });
    };

    await page.goto(origin + '/business-approval-generator');
    await open(input);
    await popup.getByRole('button', { name: '民事', exact: true }).click();
    await popup.getByRole('button', { name: '展开物权纠纷', exact: true }).click();
    await popup.getByRole('button', { name: '展开所有权纠纷', exact: true }).click();
    await popup.getByRole('button', { name: '展开建筑物区分所有权纠纷', exact: true }).click();
    assert.match(await popup.locator('nav').innerText(), /物权纠纷[\s\S]*所有权纠纷[\s\S]*建筑物区分所有权纠纷/);
    const tree = popup.locator('.apex-cause-tree');
    async function labelStart(name) {
      return tree.getByRole('button', { name, exact: true }).evaluate(button =>
        button.getBoundingClientRect().left + parseFloat(getComputedStyle(button).paddingLeft));
    }
    const starts = await Promise.all(['物权纠纷', '所有权纠纷', '建筑物区分所有权纠纷', '车位纠纷'].map(labelStart));
    const steps = starts.slice(1).map((left, index) => left - starts[index]);
    assert.ok(steps[0] > 0 && steps.every(step => Math.abs(step - steps[0]) < 0.5), steps);
    assert.ok(Math.abs(await labelStart('业主撤销权纠纷') - starts[2]) < 0.5);
    assert.equal(await tree.locator('.apex-cause-children').count(), 3);
    assert.equal(await popup.locator('nav [aria-current="location"]').innerText(), '建筑物区分所有权纠纷');
    assert.match(await popup.evaluate(el => getComputedStyle(el).backdropFilter), /blur/);
    if (process.env.STELLA_CAUSE_SCREENSHOT && engine === chromium) {
      await popup.screenshot({ path: process.env.STELLA_CAUSE_SCREENSHOT });
    }
    await popup.getByRole('button', { name: '收起建筑物区分所有权纠纷', exact: true }).click();
    assert.equal(await pick('车位纠纷').count(), 0);
    await search.fill('所有权 车位');
    assert.match(await pick('车位纠纷').innerText(), /物权纠纷 › 所有权纠纷 › 建筑物区分所有权纠纷/);
    assert.equal(await input.inputValue(), '');
    assert.equal(await popup.locator('.apex-cause-tree').count(), 0);
    await search.press('ArrowDown');
    await page.keyboard.press('Enter');
    assert.equal(await input.inputValue(), '车位纠纷');
    await popup.waitFor({ state: 'hidden' });
    await open(input);
    assert.match(await popup.locator('.apex-cause-list').innerText(), /最近使用/);
    await popup.getByRole('button', { name: '清除案由', exact: true }).click();
    assert.equal(await input.inputValue(), '');

    for (const route of ['power-attorney-generator', 'suohan-generator', 'document-bundle-generator']) {
      await page.goto(origin + '/' + route);
      if (route === 'suohan-generator') await page.locator('#stageInput[data-stage-picker-ready="1"]').waitFor();
      await open(input);
      await popup.getByRole('button', { name: '刑事罪名', exact: true }).click();
      await search.fill('盗窃罪');
      assert.match(await pick('盗窃罪').innerText(), /刑事罪名 › 侵犯财产罪/);
      await pick('盗窃罪').click();
      assert.equal(await input.inputValue(), '盗窃罪');
      assert.equal(await page.evaluate(() => ApexCausePicker.documentLabel('盗窃罪')), '盗窃罪');
    }
    await page.goto(origin + '/suohan-generator');
    await page.locator('#stageInput[data-stage-picker-ready="1"]').waitFor();
    await open(input);
    const custom = '本地测试自定义案由（' + engine.name() + ' ' + Date.now() + '）';
    const localTab = popup.getByRole('button', { name: '本地备选', exact: true });
    await localTab.click();
    await search.fill(custom);
    const customSaved = page.waitForResponse(response =>
      response.url().endsWith('/api/suohan/options') && response.request().method() === 'POST');
    await popup.getByRole('button', { name: /使用当前输入/ }).click();
    assert.ok((await customSaved).ok());
    assert.equal(await input.inputValue(), custom);
    const customOptions = await page.request.get(origin + '/api/suohan/options?type=caseType');
    assert.ok((await customOptions.json()).caseType.some(item => item.name === custom));

    await page.reload();
    await page.locator('#stageInput[data-stage-picker-ready="1"]').waitFor();
    await open(input);
    await search.fill(custom);
    for (const name of ['全部', '民事', '行政', '刑事罪名']) {
      await popup.getByRole('button', { name, exact: true }).click();
      assert.equal(await pick(custom).count(), 0);
      assert.equal(await popup.getByRole('button', { name: /使用当前输入/ }).count(), 0);
    }
    await localTab.click();
    await pick(custom).waitFor();
    await search.fill('盗窃罪');
    await popup.getByText('未找到匹配的本地备选', { exact: true }).waitFor();
    assert.equal(await pick('盗窃罪').count(), 0);
    await popup.getByRole('button', { name: '刑事罪名', exact: true }).click();
    await pick('盗窃罪').waitFor();

    await page.goto(origin + '/document-bundle-generator');
    await page.reload();
    await open(input);
    await popup.getByText('最近使用', { exact: true }).waitFor();
    assert.match(await popup.locator('.apex-cause-list').innerText(), /最近使用[\s\S]*盗窃罪/);
    await search.fill('行政许可 建设工程');
    await pick('建设工程规划许可').click();
    assert.equal(await input.inputValue(), '建设工程规划许可');
    assert.equal(await page.evaluate(() => ApexCausePicker.documentLabel('建设工程规划许可')), '建设工程规划许可');

    // The same stage catalog is shared by document tools; 所函 keeps multiple stages.
    await page.goto(origin + '/suohan-generator');
    await page.locator('#stageInput[data-stage-picker-ready="1"]').waitFor();
    const stageInput = page.locator('#stageInput');
    const selectStage = async label => {
      await open(stageInput);
      await search.fill(label);
      await popup.locator('.apex-cause-option').filter({hasText: label}).first().click();
    };
    await selectStage('执行异议之诉');
    await selectStage('申请仲裁');
    assert.deepEqual(await page.evaluate(() => collectSuohanRequestData().stages), ['执行异议之诉', '申请仲裁']);
    assert.match(await page.locator('#previewDocument').innerText(), /执行异议之诉、申请仲裁/);
    const customStage = '文书自定义阶段' + engine.name() + Date.now();
    await open(stageInput);
    await search.fill(customStage);
    const stageSaved = page.waitForResponse(response =>
      response.url().endsWith('/api/suohan/options') && response.request().method() === 'POST');
    await popup.getByRole('button', {name: '创建自定义阶段：' + customStage}).click();
    assert.ok((await stageSaved).ok());
    assert.deepEqual(await page.evaluate(() => collectSuohanRequestData().stages), ['执行异议之诉', '申请仲裁', customStage]);

    // 文书合集 replaces the previous stage and immediately refreshes its preview.
    await page.goto(origin + '/document-bundle-generator');
    await page.locator('#stageInput[data-stage-picker-ready="1"]').waitFor();
    await selectStage(customStage);
    assert.deepEqual(await page.evaluate(() => collectRequestData().stages), [customStage]);
    await selectStage('执行异议之诉');
    assert.deepEqual(await page.evaluate(() => collectRequestData().stages), ['执行异议之诉']);
    assert.match(await page.locator('#previewSuohan').innerText(), /执行异议之诉/);
    await open(stageInput);
    await popup.getByRole('button', {name:'清除阶段',exact:true}).click();
    assert.deepEqual(await page.evaluate(() => collectRequestData().stages), []);

    // Verify the real case panel saves the selected text to the isolated database.
    const fixtureTitle = '案由回归测试（' + engine.name() + '）';
    const created = await page.request.post(origin + '/api/case-manager/cases', {
      data: { title: fixtureTitle, case_type: '旧系统自定义事由', parties: [{ name: '示例委托人', party_group: 'client' }] }
    });
    assert.ok(created.ok(), await created.text());
    const record = await created.json();
    const id = record.id || record.case_id;
    assert.ok(id, JSON.stringify(record));
    await page.goto(origin + '/?workspace=cases');
    const cases = page.frameLocator('iframe[src*="case-manager"][src*="workspace_id="]');
    const caseInput = cases.locator('[name="case_type"]');
    await page.waitForFunction(() => [...document.querySelectorAll('iframe[src*="workspace_id="]')]
      .some(frame => typeof frame.contentWindow.openDetail === 'function'));
    const frame = page.frames().find(frame => frame.url().includes('/case-manager?workspace_id=') ||
      (frame.url().includes('/case-manager?') && frame.url().includes('workspace_id=')));
    assert.ok(frame);
    await cases.locator(`[data-stella-case-id="${id}"]`).waitFor();
    await frame.evaluate(async id => {
      await openDetail('cases', id);
      await editCaseSection('basic');
    }, id);
    assert.equal(await caseInput.inputValue(), '旧系统自定义事由');
    const linkedPopup = cases.locator('#apex-cause-picker');
    await caseInput.click();
    await linkedPopup.getByRole('searchbox').fill('旧系统自定义事由');
    assert.equal(await linkedPopup.getByRole('button', { name: '旧系统自定义事由', exact: true }).count(), 0);
    await linkedPopup.getByRole('button', { name: '本地备选', exact: true }).click();
    await linkedPopup.getByRole('button', { name: '旧系统自定义事由', exact: true }).waitFor();
    await linkedPopup.getByRole('button', { name: '民事', exact: true }).click();
    await linkedPopup.getByRole('searchbox').fill('商品房 销售');
    await linkedPopup.getByRole('button', { name: /^商品房销售合同纠纷/ }).first().click();
    assert.equal(await caseInput.inputValue(), '商品房销售合同纠纷');
    await frame.evaluate(() => saveCaseSection('basic'));
    await frame.evaluate(async id => {
      await openDetail('cases', id);
      await editCaseSection('basic');
    }, id);
    assert.equal(await caseInput.inputValue(), '商品房销售合同纠纷');
    const sharedStage = cases.locator('[name="current_stage"]');
    await sharedStage.click();
    await linkedPopup.getByRole('searchbox').fill(customStage);
    await linkedPopup.getByRole('button', {name: new RegExp('^' + customStage)}).first().click();
    assert.equal(await sharedStage.evaluate(el => el.value), customStage);
    await frame.evaluate(() => saveCaseSection('basic'));
    await frame.evaluate(async id => { await openDetail('cases', id); await editCaseSection('numbers'); }, id);
    await cases.locator('[name="number_type"]').first().click();
    await linkedPopup.getByRole('searchbox').fill('申请执行');
    await linkedPopup.getByRole('button', {name:/^申请执行/}).first().click();
    assert.equal(await cases.locator('[name="number_type"]').first().evaluate(el => el.value), '申请执行');
    await cases.locator('[name="case_no"]').first().fill('（2026）粤0103执1号');
    await frame.evaluate(() => saveCaseSection('numbers'));
    await frame.evaluate(async id => { await openDetail('cases', id); await editCaseSection('numbers'); }, id);
    assert.equal(await cases.locator('[name="number_type"]').first().evaluate(el => el.value), '申请执行');
    await frame.evaluate(() => closeEditor());
    await frame.evaluate(async id => { await openContractWorkspace(id); }, id);
    await cases.locator('#contractStage').click();
    await linkedPopup.getByRole('searchbox').fill('执行异议之诉');
    await linkedPopup.getByRole('button', {name:/^执行异议之诉/}).first().click();
    assert.equal(await cases.locator('#contractStage').evaluate(el => el.value), '执行异议之诉');
    await cases.locator('#contractBackgroundStage').click();
    await linkedPopup.waitFor({state:'visible'});
    await linkedPopup.getByRole('searchbox').fill('申请仲裁');
    await linkedPopup.getByRole('button', {name:/^申请仲裁/}).first().click();
    assert.equal(await cases.locator('#contractBackgroundStage').evaluate(el => el.value), '申请仲裁');
    await cases.locator('input[name="contractFeePlan"][value="staged_fixed"]').check();
    await cases.getByRole('button', {name:'＋ 添加收费阶段'}).click();
    await linkedPopup.waitFor({state:'visible'});
    await linkedPopup.getByRole('searchbox').fill('申请确认仲裁协议无效');
    await linkedPopup.getByRole('button', {name:/^申请确认仲裁协议无效/}).first().click();
    const feeStage = '申请确认仲裁协议无效';
    await cases.locator(`[data-stage-fee-amount][data-stage="${feeStage}"]`).fill('1200');
    assert.ok((await frame.evaluate(() => contractFeeConfigPayload().stage_fees)).some(item => item.stage === feeStage && item.amount === '1200'));
    await frame.evaluate(() => renderContractFeeFields());
    assert.equal(await cases.locator(`[data-stage-fee-amount][data-stage="${feeStage}"]`).inputValue(), '1200');
    assert.equal(await cases.locator(`[data-stage-fee-check][data-stage="${feeStage}"]`).isChecked(), true);
    await frame.evaluate(() => { closeEditor(); openNewSeries(); });
    await cases.locator('#seriesFormCaseType').click();
    await linkedPopup.getByRole('searchbox').fill('买卖合同纠纷');
    await linkedPopup.getByRole('button', { name: /^买卖合同纠纷/ }).first().click();
    await cases.locator('#seriesFormStage').click();
    await linkedPopup.getByRole('searchbox').fill('仲裁');
    await linkedPopup.locator('.apex-cause-option').filter({hasText:/^仲裁/}).first().click();
    assert.equal(await cases.locator('#seriesFormStage').evaluate(el => el.value), '仲裁');
    await cases.locator('#seriesFormTitle').fill('案由系列回归 ' + engine.name() + ' ' + Date.now());
    await frame.evaluate(() => createSeriesFromForm());
    assert.equal(await frame.evaluate(() => state.seriesWorkspace.case_type), '买卖合同纠纷');
    await frame.evaluate(async () => {
      await switchSeriesWorkspaceTab('public');
      openSeriesPublicFieldEditor('case_type');
    });
    await cases.locator('#seriesPublicCaseType').click();
    await linkedPopup.getByRole('searchbox').fill('商品房销售合同纠纷');
    await linkedPopup.getByRole('button', { name: /^商品房销售合同纠纷/ }).first().click();
    await frame.evaluate(() => saveSeriesPublicField('case_type'));
    assert.equal(await frame.evaluate(() => state.seriesWorkspace.case_type), '商品房销售合同纠纷');
    await frame.evaluate(() => openSeriesPublicFieldEditor('current_stage'));
    await cases.locator('#seriesPublicInlineValue').click();
    await linkedPopup.getByRole('searchbox').fill('申请检察监督');
    await linkedPopup.getByRole('button', {name:/^申请检察监督/}).first().click();
    await frame.evaluate(() => saveSeriesPublicField('current_stage'));
    assert.equal(await frame.evaluate(() => state.seriesWorkspace.current_stage), '申请检察监督');

    await frame.evaluate(async () => {
      await switchSeriesWorkspaceTab('children');
      await openSeriesChildEditor();
    });
    const childCause = cases.locator('#childFormType');
    assert.equal(await childCause.inputValue(), '商品房销售合同纠纷');
    await childCause.click();
    await linkedPopup.getByRole('searchbox').fill('使用权 出让');
    await linkedPopup.getByRole('button', { name: /建设用地使用权出让合同纠纷/ }).first().click();
    const childStage = '自定义子案阶段' + engine.name() + Date.now();
    await cases.locator('#childFormStage').click();
    await linkedPopup.getByRole('searchbox').fill(childStage);
    const childStageSaved = page.waitForResponse(response =>
      response.url().endsWith('/api/suohan/options') && response.request().method() === 'POST');
    await linkedPopup.getByRole('button', { name: '创建自定义阶段：' + childStage }).click();
    assert.ok((await childStageSaved).ok());
    const stageOptions = await page.request.get(origin + '/api/suohan/options?type=stage');
    assert.ok((await stageOptions.json()).stage.some(item => item.name === childStage));
    await cases.locator('[data-series-lookup="number_types"]').first().click();
    await linkedPopup.waitFor({state:'visible'});
    await linkedPopup.getByRole('searchbox').fill('财产保全');
    await linkedPopup.getByRole('button', {name:/^财产保全/}).first().click();
    await cases.locator('[data-number-case-no]').first().fill('（2026）粤0103财保1号');
    await cases.locator('#childFormName').fill('示例子案');
    await frame.evaluate(() => saveSeriesChild(0));
    const child = await frame.evaluate(() => state.seriesWorkspace.children[0]);
    assert.equal(child.case_type, '建设用地使用权出让合同纠纷');
    assert.equal(child.current_stage, childStage);
    await frame.evaluate(async id => openSeriesChildEditor(id), child.id);
    assert.equal(await cases.locator('[data-series-lookup="number_types"]').first().evaluate(el => el.value), '财产保全');
    await frame.evaluate(() => closeSeriesSide());
    await frame.evaluate(() => toggleSeriesTableEditMode());
    await cases.locator('td[data-series-column-key="case_type"]').getByRole('button', { name: '选择案由' }).click();
    await linkedPopup.getByRole('searchbox').fill('民间借贷');
    await linkedPopup.getByRole('button', { name: /^民间借贷纠纷/ }).first().click();
    await frame.waitForFunction(() => state.seriesWorkspace.children[0]?.case_type === '民间借贷纠纷');
    await cases.locator('td[data-series-column-key="current_stage"]').getByRole('button', {name:'选择阶段'}).click();
    await linkedPopup.getByRole('searchbox').fill('再审审查');
    await linkedPopup.getByRole('button', {name:/^再审审查/}).first().click();
    await frame.waitForFunction(() => state.seriesWorkspace.children[0]?.current_stage === '再审审查');
    await frame.evaluate(() => { state.seriesSelectedChildIds.add(Number(state.seriesWorkspace.children[0].id)); openSeriesBatchPanel(); });
    await cases.locator('#seriesBatchStage').click();
    await linkedPopup.getByRole('searchbox').fill('恢复执行');
    await linkedPopup.getByRole('button', {name:/^恢复执行/}).first().click();
    await cases.locator('#seriesBatchField').selectOption('memo');
    assert.equal(await cases.locator('#seriesBatchValue').isVisible(), true);
    await cases.locator('#seriesBatchField').selectOption('current_stage');
    assert.equal(await cases.locator('#seriesBatchStage').evaluate(el => el.value), '恢复执行');
    page.once('dialog', dialog => dialog.accept());
    await frame.evaluate(() => runSeriesBatch());
    assert.equal(await frame.evaluate(() => state.seriesWorkspace.children[0].current_stage), '恢复执行');
    await frame.evaluate(() => { state.seriesSelectedChildIds.add(Number(state.seriesWorkspace.children[0].id)); openSeriesBatchPanel(); });
    await cases.locator('#seriesBatchOperation').selectOption('add_milestone');
    await cases.locator('#seriesBatchType').fill('测试节点');
    await cases.locator('#seriesBatchTitle').fill('测试进度');
    await cases.locator('#seriesBatchSyncStage').check();
    await cases.locator('#seriesBatchStage').click();
    await linkedPopup.waitFor({state:'visible'});
    await linkedPopup.getByRole('searchbox').fill('申请仲裁');
    await linkedPopup.getByRole('button', {name:/^申请仲裁/}).first().click();
    page.once('dialog', dialog => dialog.accept());
    await frame.evaluate(() => runSeriesBatch());
    assert.equal(await frame.evaluate(() => state.seriesWorkspace.children[0].current_stage), '申请仲裁');

    await page.route('**/api/automated-filing/jobs/latest', route => route.fulfill({
      json: { job: { id: 'browser-fixture', status: 'review_ready', materials: [],
        facts: { case_type: '民事一审', cause: '原立案案由',
          court_cause_candidates: [{ label: '示例法院候选（虚构）', verified_for_current_court: 'true' }]
        }
      } }
    }));
    await page.goto(origin + '/automation-filing');
    const filing = page.locator('#cause');
    await open(filing);
    assert.equal(await popup.getByRole('button', { name: '刑事罪名', exact: true }).count(), 0);
    await popup.getByRole('button', { name: '民事', exact: true }).click();
    assert.equal(await pick('示例法院候选').count(), 0);
    await popup.getByRole('button', { name: '立案候选', exact: true }).click();
    await pick('示例法院候选').click();
    assert.equal(await filing.inputValue(), '示例法院候选（虚构）');

    await page.setViewportSize({ width: 390, height: 590 });
    await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' });
    await page.goto(origin + '/business-approval-generator');
    await page.evaluate(() => {
      document.documentElement.dataset.theme = 'dark';
      document.body.classList.add('dark-mode');
    });
    await open(input);
    await popup.getByRole('button', { name: '民事', exact: true }).click();
    await popup.getByRole('button', { name: '常用优先', exact: true }).click();
    const personalityBranches = popup.getByRole('button', { name: '展开人格权纠纷', exact: true });
    await personalityBranches.first().click();
    await personalityBranches.first().click();
    await popup.getByRole('button', { name: '展开隐私权、个人信息保护纠纷', exact: true }).click();
    const bounds = await popup.boundingBox();
    assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= 390);
    assert.ok(bounds.y >= 0 && bounds.y + bounds.height <= 590);
    const parentNames = tree.getByRole('button', { name: '人格权纠纷', exact: true });
    const offsets = await parentNames.evaluateAll(buttons => buttons.map(button => button.getBoundingClientRect().left));
    assert.equal(offsets.length, 2);
    assert.equal(offsets[1] - offsets[0], 20);
    assert.equal(await popup.evaluate(el => getComputedStyle(el).getPropertyValue('--apex-surface-solid').trim()), '#191f2a');
    if (process.env.STELLA_CAUSE_DARK_SCREENSHOT && engine === chromium) {
      await popup.screenshot({ path: process.env.STELLA_CAUSE_DARK_SCREENSHOT });
    }
    if (engine === chromium) {
      const cdp = await page.context().newCDPSession(page);
      await cdp.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-transparency', value: 'reduce' }] });
      assert.equal(await popup.evaluate(el => getComputedStyle(el).backdropFilter), 'none');
      await cdp.detach();
    }
    await popup.getByRole('button', { name: '刑事罪名', exact: true }).click();
    await search.fill('盗窃罪');
    await pick('盗窃罪').click();
    assert.equal(await input.inputValue(), '盗窃罪');
    assert.deepEqual(errors, []);
    console.log(engine.name() + ' cause picker passed');
  } finally {
    await browser.close();
  }
}

(async () => {
  for (const engine of [chromium, webkit]) await check(engine);
})().catch(error => { console.error(error); process.exitCode = 1; });
