const fs = require('fs'), path = require('path'), assert = require('assert');
const {chromium, webkit} = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const acorn = require('acorn');
const root = path.resolve(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'frontend/index.html'), 'utf8');
const app = fs.readFileSync(path.join(root, 'frontend/app.js'), 'utf8');
const css = ['style.min.css','home-workbench.css','apex-design-tokens.css','apex-appearance.css','navigation-glass.css','settings-accordion.css']
  .map(name => fs.readFileSync(path.join(root, 'frontend', name), 'utf8')).join('\n');
const choices = fs.readFileSync(path.join(root, 'frontend/automation-filing-menus.js'), 'utf8');
const accordion = fs.readFileSync(path.join(root, 'frontend/settings-accordion.js'), 'utf8');
const navigation = fs.readFileSync(path.join(root, 'frontend/navigation-glass.js'), 'utf8');
const tree = acorn.parse(app, {ecmaVersion:'latest'});
const get = name => { const n = tree.body.find(n => n.type === 'FunctionDeclaration' && n.id.name === name); assert(n, name); return app.slice(n.start, n.end); };
const fragment = html.slice(html.indexOf('  <div class="modal-overlay" id="settings-modal-overlay"'), html.indexOf('  <!-- 最近阅读 Modal -->'));
const funcs = ['selectSettingsSection','storageIsInline','openStorageModal','openOfflineCacheManager','selectBulkShortcutModifier','replaceShortcutModifiers','isReservedShortcut',
  'renderShortcutKeyboard','renderShortcutEditor','shortcutKeyLabel','shortcutModifierLabel','formatShortcut','openShortcutEditor','saveShortcutBindings',
  'renderBackupFiles','backupFileKey','backupTimeLabel','escapeHtmlSafe','formatStorageBytes','togglePersonalCenterPasswordForm'];

async function checkSettingsLayout(page, width, height, dark) {
  await page.setViewportSize({width,height});
  await page.emulateMedia({colorScheme:dark ? 'dark' : 'light', reducedMotion:'reduce'});
  await page.evaluate(enabled => {
    document.documentElement.classList.toggle('dark-mode', enabled);
    document.body.classList.toggle('dark-mode', enabled);
  }, dark);
  const failures = [];
  for (const group of ['ai-extensions','workspace','productivity','appearance','security','system','backup']) {
    const nav = page.locator(`[data-settings-section="${group}"]`);
    await nav.click();
    assert.equal(await nav.getAttribute('aria-current'), 'page', group);
    const marker = await nav.evaluate(button => {
      const line = getComputedStyle(button, '::before'), icon = getComputedStyle(button.querySelector('.settings-nav-icon'));
      const title = button.querySelector('strong');
      return {
        singleLine: title.clientHeight <= parseFloat(getComputedStyle(title).lineHeight) + 1,
        shown: line.content !== 'none' && line.opacity === '1' && line.backgroundColor === icon.color,
        vertical: parseFloat(line.height) > parseFloat(line.width),
        plainIcon: icon.backgroundImage === 'none' && icon.backgroundColor === 'rgba(0, 0, 0, 0)'
      };
    });
    assert.deepStrictEqual(marker, {singleLine:true,shown:true,vertical:width>760,plainIcon:true}, group + ' selection at ' + width);
    assert(await page.locator(`[data-settings-group-intro="${group}"]`).isVisible(), group);
    for (const section of await page.locator(`.settings-section[data-settings-group="${group}"]`).all()) {
      const head = section.locator('.settings-section-head');
      const id = await section.getAttribute('id');
      const expandable = await head.count();
      if (expandable) {
        await head.press('Enter');
        assert.equal(await head.getAttribute('aria-expanded'), 'true', id);
        assert(await head.evaluate(el => el.matches(':focus-visible')), `${id}: keyboard focus`);
      }
      if (id === 'settings-section-personal-center') {
        const form = page.locator('#pc-security-password-form');
        if (!(await form.isVisible())) await page.locator('#pc-security-password-btn').click();
        assert(await form.isVisible());
      }
      if (id === 'settings-section-shortcuts') {
        assert.equal(await page.locator('#shortcut-keyboard .shortcut-key').count(),42);
        await page.getByRole('button',{name:'←，未绑定'}).click();
        assert.equal(await page.locator('.shortcut-editor-key').innerText(),'←');
        await page.locator('.shortcut-key.bound').first().click();
        assert(await page.locator('#shortcut-editor').isVisible());
        const action = page.locator('#shortcut-action-select');
        await action.click();
        await page.getByRole('combobox', {name:'搜索执行动作'}).fill('测试动作 9');
        await page.locator('.settings-choices [role=option]').click();
        assert.equal(await action.inputValue(), 'action9');
      }
      if (id === 'settings-section-search') {
        const scope = page.locator('#settings-search-scope-select');
        await scope.scrollIntoViewIfNeeded();
        await scope.press('Enter');
        await page.getByRole('listbox', {name:'默认搜索范围'}).press('Home');
        await page.keyboard.press('ArrowDown');
        await page.keyboard.press('Enter');
        assert.equal(await page.evaluate(() => window.selectedScope), 'title');
        await scope.press('ArrowDown');
        await page.getByRole('listbox', {name:'默认搜索范围'}).press('Escape');
        assert(await scope.evaluate(el => document.activeElement === el && !el.hasAttribute('aria-expanded')));
        assert.equal(await scope.inputValue(), 'title');
      }
      if (id === 'settings-section-storage') {
        const main = page.locator('#storage-settings-host .storage-hero-main');
        await main.waitFor();
        assert(await main.evaluate(el => el.clientWidth > 150 && el.scrollWidth <= el.clientWidth), 'storage total must fit at ' + width);
      }
      const clipped = await section.evaluate(el => {
        const modal = el.closest('.settings-modal');
        // The category strip and shortcut keyboard scroll independently. WebKit may count
        // the vertical scrollbar in the body scrollWidth, so compare against the outer width.
        const panels = [modal, modal.querySelector('.settings-modal-body')];
        const buttons = [...modal.querySelectorAll('.settings-manual-shortcut'), ...el.querySelectorAll('button')];
        return [
          ...panels.filter(panel => panel.scrollWidth > panel.offsetWidth + 1).map(panel => panel.className),
          ...buttons.filter(button => button.getClientRects().length &&
            (button.scrollWidth > button.clientWidth + 1 || (!button.matches('[role=switch]') && button.scrollHeight > button.clientHeight + 1)))
            .map(button => button.id || button.innerText || button.className)
        ];
      });
      if (clipped.length) failures.push({width, dark, id, clipped});
      if (expandable) {
        await head.press('Space');
        assert.equal(await head.getAttribute('aria-expanded'), 'false', id);
      }
    }
  }
  return failures;
}
(async () => {
 const useWebKit = process.argv.includes('--webkit');
 const executablePath = useWebKit ? process.env.STELLA_TEST_WEBKIT_PATH : process.env.STELLA_CHROME_EXECUTABLE;
 if (!useWebKit && executablePath) assert.match(path.basename(fs.realpathSync(executablePath)), /^chrome-headless-shell(?:\.exe)?$/, 'Use Playwright’s bundled headless shell only');
 const browser = await (useWebKit ? webkit : chromium).launch({executablePath,headless:true});
 try {
 const page = await browser.newPage({viewport:{width:1440,height:900}, reducedMotion:'reduce'});
 page.setDefaultTimeout(5500);
 const pageErrors = [];
 page.on('pageerror', error => pageErrors.push(error.message));
 await page.route('**/*', route => route.request().url() === 'http://settings.test/'
   ? route.fulfill({status:200, contentType:'text/html', body:'<!doctype html><html></html>'}) : route.abort());
 await page.goto('http://settings.test/');
 await page.setContent(`<!doctype html><style>${css}</style>${fragment}<script>
 let storageRequestGeneration=0, storageDataCache=null, articleOfflineBrowserCacheBytes=0, shortcutBulkFrom='alt', shortcutBulkTo='meta'; const SHORTCUT_BINDINGS_KEY='test-settings-shortcuts';
 const SHORTCUT_WINDOWS = false;
 ${app.slice(app.indexOf('const SHORTCUT_KEY_ROWS ='),app.indexOf('const DEFAULT_SHORTCUT_BINDINGS ='))}
 let shortcutKeyFilter='all', selectedShortcutKey='';
 function getShortcutActions(){ return [{id:'x',label:'返回首页',category:'知识库'},
   ...Array.from({length:12}, (_,i) => ({id:'action'+i,label:'测试动作 '+i,category:'测试'}))]; }
 function setSearchScopePreference(value){ window.selectedScope = value; }
 function loadShortcutBindings(){ return JSON.parse(localStorage.getItem(SHORTCUT_BINDINGS_KEY)) || {}; }
 function writeWorkspaceValue(key,value){ localStorage.setItem(key,value); }
 const backupFilesCache=[{name:'backup'.repeat(18)+'.sqlite',size:1024}], backupVisibleCount=40, backupSelection=new Set();
 function loadBackupManagement(){ renderBackupFiles(); }
 function renderPersonalCenterSecurity(){}
 function renderAccessUserSettings(){ document.getElementById('access-user-name').textContent='account'.repeat(9)+'@example.test'; }
 function saveSettingsReloadState(){}
 function renderCauseDictSettings(){}
 function loadPerformanceDiagnostics(){}
 function searchSettings(){}
 function renderOfflineCacheManager(){document.getElementById('offline-cache-modal-body').textContent='离线功能内容'}
 function fetchStorageJson(){return Promise.resolve({})}
 function renderStorageInfo(){
   document.getElementById('storage-modal-body').innerHTML = '<div class="storage-hero"><div class="storage-hero-main"><span>储存功能内容</span><div class="storage-hero-value">12.3 GB</div></div><div class="storage-hero-stats">' +
     '<div class="storage-mini-stat">123 MiB</div>'.repeat(3) + '</div></div>';
 }
 function measureArticleOfflineBrowserCacheBytes(){return Promise.resolve(0)}
 function escapeHtml(x){return x}
 ${funcs.map(get).join('\n')}
 document.getElementById('settings-section-storage').addEventListener('settings:opened',()=>openStorageModal(true));document.getElementById('settings-section-offline-cache').addEventListener('settings:opened',()=>openOfflineCacheManager(true));
 </script><script>${choices}</script><script>${accordion}</script><script>${navigation}</script>`);
 await page.locator('#settings-modal-overlay').evaluate(el=>el.classList.add('open'));
 await page.evaluate(()=>selectSettingsSection('ai-extensions',false));
 assert.equal(await page.locator('#settings-section-manage .settings-section-head').count(),0);
 assert(await page.getByRole('button',{name:/AI API 管理/}).isVisible());
 assert(await page.getByRole('button',{name:/搜索引擎 API/}).isVisible());
 await page.evaluate(()=>selectSettingsSection('workspace',false));
 await page.locator('#settings-section-storage .settings-section-head').click();
 await page.getByText('储存功能内容').waitFor();
 assert.equal(await page.locator('#storage-settings-host #storage-modal-body').count(),1);
 assert.equal(await page.locator('#storage-modal-overlay').evaluate(el=>el.style.display),'none');
 await page.evaluate(()=>{document.getElementById('settings-modal-overlay').classList.remove('open'); openStorageModal();});
 assert.equal(await page.locator('#storage-modal-overlay #storage-modal-body').count(),1);
 await page.evaluate(()=>{document.getElementById('storage-modal-overlay').style.display='none'; document.getElementById('settings-modal-overlay').classList.add('open');});
 await page.locator('#settings-section-offline-cache .settings-section-head').click();
 assert.equal(await page.locator('#offline-cache-settings-host #offline-cache-modal-body').innerText(),'离线功能内容');
 await page.emulateMedia({reducedMotion:'no-preference'});
 await page.locator('#settings-section-automated-filing .settings-section-head').click();
 assert(await page.locator('#settings-section-automated-filing').evaluate(el=>el.getAnimations().some(a=>a.playState==='running')));
 await page.evaluate(()=>selectSettingsSection('productivity',false));
 assert.equal(await page.locator('.settings-section.active').first().getAttribute('id'),'settings-section-shortcuts');
 await page.locator('#settings-section-shortcuts .settings-section-head').click();
 await page.waitForTimeout(350);
 const bulk = page.locator('.shortcut-bulk');
 const fromBox=await bulk.locator('.shortcut-bulk-field').first().boundingBox();
 const toBox=await bulk.locator('.shortcut-bulk-field').last().boundingBox();
 assert(Math.abs(fromBox.y-toBox.y)<2 && toBox.x>fromBox.x);
 await page.screenshot({path:'/tmp/stella-shortcuts-layout-desktop.png'});
 await page.setViewportSize({width:600,height:900});
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
 await page.screenshot({path:'/tmp/stella-shortcuts-layout-narrow.png'});
 await page.setViewportSize({width:1440,height:900});
 await page.evaluate(()=>localStorage.setItem(SHORTCUT_BINDINGS_KEY, JSON.stringify({w:{actionId:'x',modifiers:['alt']},r:{actionId:'y',modifiers:['alt']},t:{actionId:'z',modifiers:['alt','shift']}})));
 await page.getByRole('button',{name:'应用替换',exact:true}).click();
 const result = await page.evaluate(()=>JSON.parse(localStorage.getItem(SHORTCUT_BINDINGS_KEY)));
 assert.deepEqual(result.w.modifiers,['meta']); assert.deepEqual(result.t.modifiers,['meta','shift']); assert.deepEqual(result.r.modifiers,['meta']);
 assert.match(await page.locator('#shortcut-bulk-status').innerText(),/已替换 3/);
 const failures = [];
 for (const viewport of [[1440,900,false], [1024,768,true], [761,768,false], [390,844,false], [320,640,true]]) {
   failures.push(...await checkSettingsLayout(page, ...viewport));
 }
 assert.deepStrictEqual(pageErrors, []);
 assert.deepStrictEqual(failures, []);
 console.log('settings sections and bulk shortcuts passed');
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
