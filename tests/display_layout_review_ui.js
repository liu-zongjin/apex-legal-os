// Complete production host with anonymous API fixtures. Never force controls visible:
// responsive visibility and the position relative to neighbouring controls matter.
const assert = require('assert'), fs = require('fs'), path = require('path');
module.exports = async function reviewDisplay(page, engine) {
  const output = process.env.STELLA_DISPLAY_QA_OUTPUT || '.tmp/display-review';
  fs.mkdirSync(output, {recursive:true});
  const problems = [], measurements = [];
  const record = (condition, message, data) => { if (!condition) problems.push({message, ...data}); };
  async function checkAction(selector, width, dark) {
    const style=await page.locator(selector).evaluate(el=>{
      const s=getComputedStyle(el);return {color:s.color,background:s.backgroundColor,image:s.backgroundImage,height:el.getBoundingClientRect().height};
    });
    record((style.background!=='rgba(0, 0, 0, 0)'||style.image!=='none')&&style.height>=32,'Action button has lost its component styling',{selector,width,dark,style});
  }
  async function snapshot(name) { await page.screenshot({path:path.join(output, `${engine}-${name}.png`)}); }
  async function checkSurface(selector, label, width, dark) {
    const element = page.locator(selector);
    await element.waitFor({state:'visible'});
    await page.waitForTimeout(350);
    const result = await element.evaluate(root => {
      const r=root.getBoundingClientRect();
      const visible=e=>{const s=getComputedStyle(e),r=e.getBoundingClientRect();return s.visibility!=='hidden'&&s.display!=='none'&&r.width>0&&r.height>0;};
      const clipped=[...root.querySelectorAll('button,input,textarea,[role="tab"]')].filter(visible).filter(e=>{
        // A deliberately scrollable category strip and the closed off-canvas
        // history rail are not unbounded content. Check the selected tab separately.
        if(e.closest('.settings-sidebar, .submit-source-tabs'))return false;
        if(e.closest('.ask-history-sidebar')&&!root.classList.contains('history-open'))return false;
        const r=e.getBoundingClientRect();return r.left< -1||r.right>innerWidth+1;
      }).map(e=>({label:(e.getAttribute('aria-label')||e.textContent).trim().slice(0,40),class:e.className}));
      return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height,
        opacity:parseFloat(getComputedStyle(root).opacity),scrollWidth:root.scrollWidth,clientWidth:root.clientWidth,clipped};
    });
    measurements.push({label,width,dark,...result});
    record(result.left>=-1 && result.right<=width+1, 'Surface exceeds viewport', {label,width,dark,result});
    record(result.scrollWidth<=result.clientWidth+2, 'Surface has horizontal overflow', {label,width,dark,result});
    record(result.clipped.length===0, 'Controls extend beyond viewport', {label,width,dark,result});
    record(result.opacity>=.99,'Surface remains translucent after opening',{label,width,dark,result});
    await snapshot(`${label}-${width}-${dark?'dark':'light'}`);
  }
  // Session recovery can reopen the case tab. Exercise the actual home action.
  await page.evaluate(()=>switchTab('main'));
  await page.locator('#tab-page-main').waitFor({state:'visible'});
  const desktop=process.env.STELLA_QA_DESKTOP_DISPLAY==='1';
  for (const width of (desktop?[960,1440,1920]:[1440,1024,390,320])) for (const dark of [false,true]) {
    await page.setViewportSize({width,height:width<=390?844:900});
    await page.mouse.move(0,0);
    await page.evaluate(dark => setThemeMode(dark ? 'dark' : 'light'), dark);
    await page.evaluate(()=>openToolsMenu());
    await page.waitForTimeout(400);
    const mobile=await page.evaluate(()=>document.getElementById('tools-header').classList.contains('tools-mobile-fullscreen'));
    const head=await page.locator('.tools-popup-head').evaluate(root=>{
      const rect=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,right:r.right,bottom:r.bottom,width:r.width,height:r.height};};
      const actions=root.querySelector('.tools-popup-edit-actions'),close=root.querySelector('.tools-popup-close-mobile');
      const icon=close.querySelector(':scope > i.apex-close-icon[aria-hidden="true"]:only-child');
      return {root:rect(root),heading:rect(root.querySelector('.tools-popup-heading')),actions:rect(actions),
        close:rect(close),closeIcon:icon&&rect(icon),closeDisplay:getComputedStyle(close).display};
    });
    measurements.push({label:'efficiency-header',width,dark,mobile,...head});
    if(!mobile) {
      record(head.closeDisplay==='none','Desktop shows a mobile-only close control',{width,dark,head});
      record(head.root.right-head.actions.right<=20,'Efficiency edit action is not at the right edge',{width,dark,head});
    }
    record(head.actions.x>=head.heading.right-1,'Efficiency title and actions overlap',{width,dark,head});
    if(mobile) {
      const {close,closeIcon:icon}=head;
      record(close.width>=32&&close.height>=32,'Mobile close target is too small',{width,dark,head});
      record(icon&&icon.width===16&&icon.height===16&&
        Math.abs(icon.x+icon.width/2-close.x-close.width/2)<=.5&&
        Math.abs(icon.y+icon.height/2-close.y-close.height/2)<=.5,
        'Mobile close icon is missing, resized or off-center',{width,dark,head});
    }
    await checkSurface('#tools-popup','efficiency',width,dark);
    if(width===1440&&!dark)await page.locator('#tools-popup').screenshot({path:path.join(output,`${engine}-efficiency-popup.png`)});
    await page.getByRole('button', {name:'编辑效率中心入口', exact:true}).click();
    await page.waitForTimeout(150);
    await checkSurface('#tools-popup','efficiency-edit',width,dark);
    await page.locator('#tools-popup-edit-actions button').filter({hasText:'取消'}).click();
    await page.evaluate(()=>closeToolsMenu({lockHover:true}));
    await page.waitForTimeout(400);
    for(const section of ['workspace','appearance','backup']) {
      await page.evaluate(section=>openSettingsModal(section),section);
      await page.waitForTimeout(100);
      if(section==='appearance') {
        const palette=page.locator('#theme-palette');
        if(!(await palette.isVisible()))await page.locator('#settings-section-color .settings-section-head').click();
        const colors=[];
        for(const theme of ['blue','black']) {
          const choice=palette.locator('[data-color-theme="'+theme+'"]');
          await choice.click();
          if (width >= 960) {
            await page.waitForFunction(() => {
              const action = document.querySelector('.topbar-tactile-add');
              const check = document.querySelector('.theme-option.active .theme-option-check');
              return getComputedStyle(action).backgroundColor === getComputedStyle(check).backgroundColor;
            }, null, {timeout:3000});
          }
          assert.equal(await choice.getAttribute('aria-pressed'),'true');
          assert.equal(await palette.locator('[aria-pressed="true"]').count(),1);
          colors.push(await page.evaluate(()=>({
            accent:getComputedStyle(document.querySelector('.theme-option.active .theme-option-check')).backgroundColor,
            surface:getComputedStyle(document.querySelector('.settings-modal')).backgroundColor,
            saved:localStorage.getItem('legal_kb_color_theme'),
          })));
        }
        assert.equal(colors[1].saved,'black');
        assert.notEqual(colors[0].accent, colors[1].accent, 'Accent switch did not update the selected swatch');
        assert.equal(colors[0].surface, colors[1].surface, 'Accent switch changed settings surface');
      }
      await checkSurface('.settings-modal','settings-'+section,width,dark);
      const selected=await page.locator('.settings-nav-item.active').boundingBox();
      const strip=await page.locator('.settings-sidebar').boundingBox();
      record(selected.x>=strip.x-1&&selected.x+selected.width<=strip.x+strip.width+1,
        'Selected settings category is outside its visible strip',{width,dark,section,selected,strip});
      await page.evaluate(()=>closeSettingsModal());
    }
    await page.evaluate(()=>openOfflineCacheManager());
    await checkSurface('.offline-cache-modal','offline-cache',width,dark);
    await checkAction('#offline-cache-refresh-btn',width,dark);
    await page.evaluate(()=>closeOfflineCacheManager());
    await page.evaluate(()=>showUploadFilesModal());
    await checkSurface('.storage-submodal-error','upload-error',width,dark);
    await checkAction('.storage-submodal-error .btn-primary',width,dark);
    await checkAction('.storage-submodal-error .btn-secondary',width,dark);
    await page.evaluate(()=>closeUploadFilesModal());
    await page.evaluate(()=>openPagesOverview());
    await checkSurface('#open-pages-overview','page-overview',width,dark);
    await page.evaluate(()=>closeOpenPagesOverview());
    await page.evaluate(()=>{
      state.currentArticle={id:77,title:'匿名显示检查',tags:[],domains:[],subcategory_ids:[],content:'<p>匿名正文</p>'};
    });
    for(const [open,selector,close] of [
      ['openSubmitModal','#submit-modal-card','closeSubmitModal'],
      ['openEditTagsModal','.article-tags-editor','closeEditTagsModal'],
      ['openDomainClassificationModal','.domain-classification-modal','closeDomainClassificationModal'],
    ]) {
      await page.evaluate(name=>window[name](),open);
      await checkSurface(selector,open,width,dark);
      await page.evaluate(name=>window[name](),close);
    }
    await page.evaluate(()=>openAskPanel());
    await page.waitForTimeout(300);
    await checkSurface('#ask-panel','ai-panel',width,dark);
    await page.evaluate(()=>{askPendingLocalFiles=[{name:'示例案件材料名称_20261117.pdf',pending:false}];renderAskSelectedFiles();});
    await checkSurface('#ask-panel','ai-panel-with-files',width,dark);
    const composer=await page.evaluate(()=>{
      const rect=selector=>{const r=document.querySelector(selector).getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom};};
      return {files:rect('#ask-selected-files'),actions:rect('.ask-file-actions')};
    });
    record(composer.files.bottom<=composer.actions.top+1,'Selected files overlap composer actions',{width,dark,composer});
    const send=await page.locator('#ask-send-btn').boundingBox();
    record(send.x+send.width>=width-65,'Send is displaced from the right edge',{width,dark,send});
    await page.evaluate(()=>{askPendingLocalFiles=[];renderAskSelectedFiles();});
    record(await page.locator('#ask-panel').evaluate((el,width)=>el.classList.contains('history-open')===(width>1100),width),
      'History defaults to an overlay on a narrow panel',{width,dark});
    for(const [button,menu,close,group] of [
      ['#ask-model-picker-btn','#ask-model-menu','closeAskModelMenu'],
      ['#ask-mcp-source-btn','#ask-mcp-source-menu',null,'sources'],
      ['#ask-skill-btn','#ask-skill-menu','closeAskSkillMenu'],
    ]) {
      if(group==='sources')await page.locator('#ask-sources-btn').click();
      await page.locator(button).click();
      await checkSurface(group==='sources'?'#ask-sources-menu':menu,menu.slice(1),width,dark);
      if(menu==='#ask-mcp-source-menu') {
        await page.locator('#ask-mcp-selection-note').click();
        record(await page.locator(menu).isVisible(),'Clicking a source submenu header closes it',{width,dark});
        const item=page.locator(`${menu} [data-mcp-source]`).first();
        const before=await item.getAttribute('aria-checked');
        await item.click();
        record(await item.getAttribute('aria-checked')!==before&&await page.locator(menu).isVisible(),
          'Source multiselect lost its menu state',{width,dark});
        await item.click();
      }
      if(menu==='#ask-model-menu') {
        await page.locator(`${menu} [data-model-value]`).first().click();
        record(!(await page.locator(menu).isVisible()),'Model selection does not dismiss menu',{width,dark});
      }
      if(close)await page.evaluate(name=>window[name](),close);
      if(group)await page.evaluate(name=>closeAskWorkspaceMenu(name),group);
    }
    await page.evaluate(()=>closeAskPanel());
  }
  await page.setViewportSize({width:1440,height:900});
  await page.evaluate(()=>openAskPanel());
  await page.locator('#ask-model-picker-btn').click();
  for(const size of (desktop?[{width:960,height:720},{width:1440,height:900},{width:1920,height:1080}]:[{width:390,height:844},{width:844,height:390},{width:1440,height:900}])) {
    await page.setViewportSize(size);
    await checkSurface('#ask-model-menu','model-menu-resized',size.width,false);
  }
  await page.evaluate(()=>{closeAskModelMenu();closeAskPanel();});
  fs.writeFileSync(path.join(output,`${engine}-measurements.json`),JSON.stringify({problems,measurements},null,2));
  assert.deepEqual(problems,[],JSON.stringify(problems,null,2));
  console.log(`${engine}: production menus, edit state, settings, cache, overview and AI panel passed at ${desktop?3:4} widths in light/dark`);
};
