/* Native desktop host, real panel transitions and anonymous configured models. */
const fs=require('fs'),path=require('path'),assert=require('node:assert/strict');

// Both source views share a frame and expose the same reachable tab controls.
async function reviewAskMenus(page, engine) {
 const visible = locator => locator.waitFor({state:'visible', timeout:3000});
 const hidden = locator => locator.waitFor({state:'hidden', timeout:3000});
 const focused = locator => locator.evaluate(element => element === document.activeElement);
 const output = process.env.STELLA_DESKTOP_QA_OUTPUT;
 const screenshot = async name => {
  if(!output) return;
  fs.mkdirSync(output,{recursive:true});
  await page.screenshot({path:path.join(output,`${engine}-${name}.png`)});
 };
 const optionsButton = page.locator('#ask-options-btn');
 const options = page.locator('#ask-options-menu');
 const sourceButton = page.locator('#ask-sources-btn');
 const source = page.locator('#ask-sources-menu');
 const overview = source.locator('#ask-sources-overview');
 const overviewTab = source.locator('#ask-sources-overview-btn');
 const mcpTab = source.locator('#ask-mcp-source-btn');
 const mcp = source.locator('#ask-mcp-source-menu');
 let strategyAllowed = await mcp.locator('[data-mcp-source]').evaluateAll(items=>items.map(item=>item.dataset.mcpSource));
 await page.route('**/api/ai-strategies/active', route=>route.fulfill({
  json:{config:{routing:{allowed_sources:strategyAllowed}}},
 }));
 const fitsViewport = async locator => {
  const result = await locator.evaluate(el => {
   const r = el.getBoundingClientRect();
   return {x:r.x, y:r.y, right:r.right, bottom:r.bottom, width:innerWidth, height:innerHeight};
  });
  assert(result.x >= 0 && result.y >= 0 && result.right <= result.width + 1 && result.bottom <= result.height + 1, JSON.stringify(result));
 };
 const checkSourceAnchor = async () => {
  const frame = await source.boundingBox(), trigger = await sourceButton.boundingBox();
  assert(Math.abs(trigger.y - frame.y - frame.height - 8) <= 2, JSON.stringify({frame,trigger}));
 };

 for (const [width,height,showHistory] of [[390,780,false],[761,720,false],[960,720,true],[1440,900,true]]) {
  for (const dark of [false,true]) {
   await page.setViewportSize({width,height});
   await page.evaluate(({dark,showHistory})=>{
    document.body.classList.toggle('dark-mode',dark);
    closeAskPanel();
    openAskPanel();
    toggleAskHistorySidebar(showHistory);
   },{dark,showHistory});
   await optionsButton.focus();
   await page.keyboard.press('Enter');
   await visible(options);
   await fitsViewport(options);
   const memoryGroup = options.locator('[aria-labelledby="ask-options-memory-title"]');
   const referenceGroup = options.locator('[aria-labelledby="ask-options-reference-title"]');
   const temporaryMemory = memoryGroup.getByRole('checkbox',{name:'暂停跨对话记忆'});
   await visible(memoryGroup.locator('#user-memory-btn'));
   await visible(referenceGroup.locator('#ask-context-btn'));
   await visible(referenceGroup.locator('#ask-capability-map-btn'));
   if(width===1440 && !dark) await screenshot('dialogue-settings');
   const previous = await temporaryMemory.isChecked();
   await temporaryMemory.press('Space');
   assert.equal(await temporaryMemory.isChecked(),!previous);
   await temporaryMemory.press('Space');
   await page.keyboard.press('Escape');
   await hidden(options);
   assert(await focused(optionsButton));

   await sourceButton.focus();
   await page.keyboard.press('Enter');
   await visible(overview);
   assert.equal(await overviewTab.getAttribute('aria-selected'),'true');
   const overviewFrame = await source.boundingBox();
   if(width===1440 && !dark) await screenshot('sources-overview');
   await overviewTab.press('ArrowRight');
   await visible(mcp);
   await hidden(overview);
   assert(await focused(mcpTab),'Right arrow should activate and focus the MCP tab');
   assert.equal(await mcpTab.getAttribute('aria-selected'),'true');
   const mcpFrame = await source.boundingBox();
   assert(Math.abs(mcpFrame.x - overviewFrame.x) <= 1 && Math.abs(mcpFrame.width - overviewFrame.width) <= 1 &&
     Math.abs(mcpFrame.y + mcpFrame.height - overviewFrame.y - overviewFrame.height) <= 1, JSON.stringify({mcpFrame,overviewFrame}));
   if(width===1440) assert(mcpFrame.width>=560,'MCP should make use of roomy desktop space');
   if(showHistory) {
    const history = await page.locator('.ask-history-sidebar').boundingBox();
    assert(mcpFrame.x >= history.x + history.width - 1, 'Popover should stay in the AI content pane');
   }
   await checkSourceAnchor();
   await fitsViewport(source);
   assert(!['absolute','fixed'].includes(await mcp.evaluate(el=>getComputedStyle(el).position)), 'MCP must render in the source panel flow');
   const cards = mcp.locator('.ask-mcp-menu-column:visible');
   assert.equal(await cards.count(),4,'The provider groups are visible together');
   const lawGroup = await cards.nth(0).boundingBox(), caseGroup = await cards.nth(1).boundingBox();
   if(width===390) assert(Math.abs(lawGroup.x-caseGroup.x)<=2,'Mobile provider groups should be stacked');
   if(width===1440) assert(caseGroup.x>=lawGroup.x+lawGroup.width-2,'Desktop provider groups should sit side by side');
   if(width===1440 && !dark) await screenshot('mcp-sources');

   const providers = ['national_law','aluris'].map(id=>mcp.locator(`[data-mcp-source="${id}"]`));
   for(const provider of providers) {
    assert.equal(await provider.getAttribute('aria-checked'),'false');
    await provider.press('Space');
    assert.equal(await provider.getAttribute('aria-checked'),'true');
   }
   await mcp.locator('[data-mcp-source="netease_exmail"]').scrollIntoViewIfNeeded();
   const current = await source.boundingBox();
   for(const tab of [overviewTab,mcpTab]) {
    const box = await tab.boundingBox();
    assert(box.y>=current.y-1 && box.y+box.height<=current.y+current.height+1, 'Source tabs should remain in view while scrolling');
   }
   await mcpTab.press('ArrowLeft');
   await visible(overview);
   await hidden(mcp);
   assert(await focused(overviewTab),'Left arrow should activate and focus the overview tab');
   await mcpTab.click();
   await visible(mcp);
   assert.match(await mcp.locator('#ask-mcp-selection-note').textContent(),/已选 2 项/);
   for(const provider of providers) assert.equal(await provider.getAttribute('aria-checked'),'true','Selections should persist between panels');
   if(width===1440 && !dark) {
    await page.setViewportSize({width:1024,height});
    await page.waitForFunction(()=>{
     const frame = document.getElementById('ask-sources-menu').getBoundingClientRect();
     const trigger = document.getElementById('ask-sources-btn').getBoundingClientRect();
     return frame.right<=innerWidth && Math.abs(trigger.top-frame.bottom-8)<=2;
    },{},{timeout:3000});
    await visible(mcp);
    await fitsViewport(source);
   }
   for(const provider of providers) await provider.click();

   await overviewTab.click();
   await visible(overview);
   await hidden(mcp);
   assert(await focused(overviewTab),'Overview click should focus its tab');
   await mcpTab.press('Enter');
   await visible(mcp);
   await page.keyboard.press('Escape');
   await visible(overview);
   await hidden(mcp);
   const active = await page.evaluate(()=>document.activeElement?.id || document.activeElement?.tagName);
   assert.equal(active,'ask-sources-overview-btn',`Escape should restore focus to overview at ${width}px (${dark?'dark':'light'})`);
   await page.keyboard.press('Escape');
   await hidden(source);
   assert(await focused(sourceButton),'Second Escape should close the source panel');

   await sourceButton.click();
   await mcpTab.click();
   await visible(mcp);
   const outside = await source.evaluate(element=>{
    const frame = element.getBoundingClientRect();
    const x = frame.left + frame.width / 2, y = frame.bottom + 4;
    return {x,y,isOutside:!element.contains(document.elementFromPoint(x,y))};
   });
   assert(outside.isOutside,'Click-away point must be outside the source panel');
   await page.mouse.click(outside.x,outside.y);
   await hidden(source);
   await sourceButton.click();
   await visible(overview);
   await hidden(mcp);
   await page.keyboard.press('Escape');
  }
 }
 // The visible choices and bulk selection have to agree with the eventual request route.
 strategyAllowed = ['aluris','qcc_history','qcc_executive'];
 await sourceButton.click();
 await mcpTab.click();
 await visible(mcp);
 const provider = id => mcp.locator(`[data-mcp-source="${id}"]`);
 const selectAll = mcp.locator('#ask-mcp-select-all');
 await page.waitForFunction(()=>document.querySelector('[data-mcp-source="qcc_company"]').disabled);
 assert.equal(await mcp.locator('[data-mcp-source]:visible').count(),17);
 assert(await provider('qcc_company').isDisabled(),'Ordinary ask rejects a provider disabled by the active strategy');
 assert(await provider('qcc_history').isEnabled() && await provider('qcc_executive').isEnabled());
 await selectAll.click();
 assert.deepEqual(await page.evaluate(()=>getSelectedAskMcpSources()),strategyAllowed);
 assert.equal(await page.evaluate(()=>askSourceMode),`mcp:${strategyAllowed.join(',')}`);
 assert.equal(await page.evaluate(()=>askContext),null,'Manually selected ordinary MCPs are the entire request scope');
 strategyAllowed = ['aluris'];
 await overviewTab.click();
 await mcpTab.click();
 await page.waitForFunction(()=>getUnavailableSelectedAskMcpSources().length===2);
 assert(await provider('qcc_history').isEnabled(),'A previously selected provider can still be removed after policy disables it');
 assert.match(await mcp.locator('#ask-mcp-selection-note').textContent(),/部分所选来源不可用/);
 await selectAll.click();
 assert.deepEqual(await page.evaluate(()=>getSelectedAskMcpSources()),[]);
 await sourceButton.click();

 await page.evaluate(()=>openCaseHubKnowledge(7,'匿名测试案件','research'));
 await sourceButton.click();
 await mcpTab.click();
 await visible(mcp);
 assert.equal(await mcp.locator('.ask-mcp-menu-column:visible').count(),2,'Case research may add law and case MCPs only');
 assert.equal(await mcp.locator('[data-mcp-source]:visible').count(),8);
 await selectAll.click();
 const caseScope = await page.evaluate(()=>({kinds:askContext.kinds, mcps:getSelectedAskMcpSources()}));
 assert.deepEqual(caseScope.kinds,['knowledge','files'],'Case research keeps its original sources');
 assert.deepEqual(caseScope.mcps.sort(),[
  'aluris','national_law','pkulaw_case','pkulaw_law','qcc_case','qcc_law','yuandian_case','yuandian_law',
 ]);
 assert.equal(await selectAll.getAttribute('aria-pressed'),'true');
 await selectAll.click();
 assert.deepEqual(await page.evaluate(()=>getSelectedAskMcpSources()),[]);
 console.log(`${engine}: conversation settings and MCP navigation passed at four widths in light and dark`);
}

module.exports=async function desktopReview(page,engine){
 if(process.env.STELLA_QA_ASK_MENUS==='1') return reviewAskMenus(page,engine);
 const output=process.env.STELLA_DESKTOP_QA_OUTPUT||'.tmp/desktop-display-review-20261117';fs.mkdirSync(output,{recursive:true});
 const failures=[],measurements=[];
 const sizes=[[761,720],[800,720],[960,720],[1000,760],[1001,760],[1024,768],[1100,800],[1101,800],[1280,800],[1440,900],[1920,1080],[2560,1440]];
 const modes=[{name:'tab-history',drawer:false,history:true},{name:'tab-wide',drawer:false,history:false},{name:'drawer-history',drawer:true,history:true},{name:'drawer',drawer:true,history:false}];
 assert(await page.evaluate(()=>document.documentElement.classList.contains('native-shell')),'fixture must use desktop-shell styles');
 await page.addStyleTag({content:'*,*::before,*::after{transition:none!important;animation:none!important}'});
 for(const [width,height] of sizes)for(const dark of [false,true]){
  await page.setViewportSize({width,height});await page.evaluate(d=>document.body.classList.toggle('dark-mode',d),dark);
  for(const mode of modes){
   await page.evaluate(()=>{closeAskPanel();openAskPanel();});
   await page.waitForFunction(()=>[...document.querySelector('#ask-model-select').options].some(o=>o.value==='deepseek-flash'));
   await page.evaluate(()=>selectAskModel('deepseek-flash'));
   if(mode.drawer)await page.evaluate(()=>toggleAskFullscreen());
   await page.evaluate(on=>toggleAskHistorySidebar(on),mode.history);
   for(const attached of [false,true]){
    await page.evaluate(on=>{askPendingLocalFiles=on?[{name:'示例案件材料_20261117.pdf',pending:false}]:[];renderAskSelectedFiles();const input=document.querySelector('#ask-input');input.value='请核对这份示例材料的重点。\n第二行用于检查桌面输入文字。\n第三行应与附件和按钮保持间隔。';autoResizeAskInput(input);},attached);
    await page.evaluate(()=>new Promise(requestAnimationFrame));
    const result=await page.evaluate(()=>{
     const rect=el=>{const r=el.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height};};
     const el=s=>document.querySelector(s),visible=n=>n&&getComputedStyle(n).display!=='none'&&n.getBoundingClientRect().width>0;
     const panel=el('#ask-panel'),input=el('#ask-input'),history=el('.ask-history-sidebar'),chat=el('#ask-chat-area'),style=getComputedStyle(input),r=rect(input);
     const nodes={actions:el('.ask-file-actions'),reason:el('#ask-reasoning-picker'),send:el('#ask-send-btn'),files:el('#ask-selected-files')};
     const regions=Object.fromEntries(Object.entries(nodes).filter(([k,n])=>visible(n)&&!n.hidden).map(([k,n])=>[k,rect(n)]));
     const buttons=[...el('.ask-file-actions').querySelectorAll('.ask-file-action')].map(n=>({text:n.textContent.trim(),...rect(n)}));
     const text={left:r.left+parseFloat(style.paddingLeft),right:r.right-parseFloat(style.paddingRight),top:r.top+parseFloat(style.paddingTop),bottom:r.bottom-parseFloat(style.paddingBottom)};
     const hit=n=>{const r=n.getBoundingClientRect(),top=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return n===top||n.contains(top);};
     const send=nodes.send;send.disabled=false;const sendHit=hit(send);
     const hint=el('#ask-panel-hint'),hintControls=[...hint.querySelectorAll(':scope > button,:scope > label,:scope > .ask-mcp-source-picker')].map(n=>({text:n.textContent.trim(),...rect(n)}));
     return{panel:rect(panel),input:r,text,regions,buttons,hint:rect(hint),hintControls,fileActionsHit:[...el('.ask-file-actions').querySelectorAll('.ask-file-action')].every(hit),history:visible(history)?rect(history):null,chat:rect(chat),sendHit,inputAreaHeight:el('.ask-input-area').getBoundingClientRect().height,ariaHidden:panel.getAttribute('aria-hidden')};
    });
    const data={engine,width,height,dark,mode:mode.name,attached,...result};measurements.push(data);
    const record=(ok,message)=>{if(!ok)failures.push({...data,message});};
    const disjoint=(a,b)=>!a||!b||a.right<=b.left+1||b.right<=a.left+1||a.bottom<=b.top+1||b.bottom<=a.top+1;
    const inside=(a,b)=>a.left>=b.left-1&&a.right<=b.right+1&&a.top>=b.top-1&&a.bottom<=b.bottom+1;
    record(result.panel.left>=-1&&result.panel.right<=width+1&&result.panel.top>=-1&&result.panel.bottom<=height+1,'panel outside desktop window');
    record(result.buttons.every(b=>inside(b,result.regions.actions)),'file action clipped by its own action strip');
    record(result.fileActionsHit,'file action obscured by another desktop region');
    record(result.hintControls.every(b=>inside(b,result.hint)&&b.height<=40),'hint controls wrap vertically or leave toolbar');
    if(mode.history)record(result.input.left>=result.history.right-1,'history covers desktop composer');
    record(result.text.bottom-result.text.top>=40,'less than two visible text lines');
    for(const [a,b] of [['actions','reason'],['actions','send'],['reason','send'],['files','actions'],['files','reason'],['files','send']])record(disjoint(result.regions[a],result.regions[b]),a+' overlaps '+b);
    for(const [key,rect] of Object.entries(result.regions))record(disjoint(rect,result.text),key+' overlaps editable text');
    record(result.sendHit,'Send is obscured');record(result.ariaHidden!=='true','visible desktop panel hidden from accessibility');
    if(width>=1280)record(result.inputAreaHeight<(attached?260:220),'desktop composer consumes excessive height');
    if(!dark&&attached&&[960,1440,1920].includes(width))await page.screenshot({path:path.join(output,`${engine}-${mode.name}-${width}.png`)});
    if(!dark&&attached&&[960,1440].includes(width))for(const [button,menu,close,group] of [
     ['#ask-preset-btn','#ask-preset-menu','closeAskPresetMenu'],
     ['#ask-skill-btn','#ask-skill-menu','closeAskSkillMenu'],
     ['#ask-reasoning-btn','#ask-reasoning-menu','closeAskReasoningMenu'],
     ['#ask-options-btn','#ask-options-menu',null,'options'],
     ['#ask-files-btn','#ask-files-menu',null,'files'],
     ['#ask-mcp-source-btn','#ask-mcp-source-menu',null,'sources']
    ]){
     if(group==='sources')await page.locator('#ask-sources-btn').click();
     await page.locator(button).click();await page.locator(menu).waitFor({state:'visible'});
     const bounds=await page.locator(group==='sources'?'#ask-sources-menu':menu).evaluate(n=>{const r=n.getBoundingClientRect();return{left:r.left,right:r.right,top:r.top,bottom:r.bottom};});
     record(bounds.left>=-1&&bounds.right<=width+1&&bounds.top>=-1&&bounds.bottom<=height+1,menu+' outside desktop window');
     if(close)await page.evaluate(name=>window[name](),close);
     if(group)await page.evaluate(name=>closeAskWorkspaceMenu(name),group);
    }
   }
  }
 }
 await page.evaluate(()=>{askPendingLocalFiles=[];renderAskSelectedFiles();closeAskPanel();});
 fs.writeFileSync(path.join(output,engine+'-results.json'),JSON.stringify({failures,measurements},null,2));
 assert.deepEqual(failures.map(f=>({width:f.width,mode:f.mode,attached:f.attached,dark:f.dark,message:f.message})),[],'desktop display failures');
 console.log(`${engine}: desktop ${sizes.length} sizes × 4 modes × light/dark × attachment states passed`);
};
