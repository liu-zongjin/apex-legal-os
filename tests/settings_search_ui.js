const fs = require('fs'), path = require('path'), assert = require('assert');
const {chromium} = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const acorn = require('acorn');
const root = path.resolve(__dirname, '..');
const html = fs.readFileSync(path.join(root,'frontend/index.html'),'utf8');
const css = ['style.min.css','home-workbench.css','apex-design-tokens.css','apex-appearance.css','navigation-glass.css','settings-accordion.css']
  .map(name => fs.readFileSync(path.join(root, 'frontend', name), 'utf8')).join('\n');
const navigation = fs.readFileSync(path.join(root, 'frontend/navigation-glass.js'), 'utf8');
const accordion = fs.readFileSync(path.join(root, 'frontend/settings-accordion.js'), 'utf8');
const app = fs.readFileSync(path.join(root,'frontend/app.js'),'utf8');
const worker = fs.readFileSync(path.join(root,'frontend/case-manager-sw.js'),'utf8');
for (const file of ['style.min.css','app-bootstrap.js']) { const asset = html.match(new RegExp('/static/' + file.replace('.', '\\.') + '\\?v=[a-zA-Z0-9]+'))?.[0]; assert(asset && worker.includes(asset), `${file} must use the same version in page and offline cache`); }
const tree = acorn.parse(app,{ecmaVersion:'latest'});
const get = name => { const n=tree.body.find(n=>n.type==='FunctionDeclaration' && n.id.name===name); assert(n); return app.slice(n.start,n.end); };
const fragment=html.slice(html.indexOf('  <div class="modal-overlay" id="settings-modal-overlay"'),html.indexOf('  <!-- 储存管理 Modal -->'));
(async()=>{
 const executablePath = process.env.STELLA_CHROME_EXECUTABLE;
 if (executablePath) assert.match(path.basename(fs.realpathSync(executablePath)), /^chrome-headless-shell(?:\.exe)?$/, 'Use Playwright’s bundled headless shell only');
 const browser = await chromium.launch({executablePath,headless:true});
 try { for (const [width, dark] of [[1440,false],[1024,false],[1440,true],[390,false]]) { const page=await browser.newPage({viewport:{width,height:900}, colorScheme:dark ? 'dark' : 'light', reducedMotion:'reduce'}); const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*', route => route.abort());
 await page.setContent(`<!doctype html><style>${css}</style>${fragment}<script>function saveSettingsReloadState(){} function renderShortcutKeyboard(){} function renderCauseDictSettings(){} function loadPerformanceDiagnostics(){} function loadBackupManagement(){} function renderAccessUserSettings(){} function openUserManualFromSettings(){window.manualOpened=true} ${get('selectSettingsSection')} ${get('searchSettings')}</script><script>${accordion}</script><script>${navigation}</script>`);
 await page.locator('#settings-modal-overlay').evaluate(e=>e.classList.add('open'));
 if (dark) await page.evaluate(()=>{document.documentElement.classList.add('dark-mode');document.body.classList.add('dark-mode')});
 if (process.env.STELLA_SETTINGS_SCREENSHOTS) await page.screenshot({path:path.join(process.env.STELLA_SETTINGS_SCREENSHOTS,`stella-settings-review-${width}-${dark}.png`)});
 await page.locator('#settings-search').fill('邮箱');
 assert(await page.locator('#settings-search-results button').filter({hasText:'邮箱配置'}).count()); assert.equal(await page.locator('#settings-section-manage').isVisible(),false); assert((await page.locator('#settings-search').boundingBox()).height >= 40);
 await page.locator('#settings-search-results button').filter({hasText:'邮箱配置'}).first().click();
 assert.equal(await page.locator('[data-settings-section="ai-extensions"]').getAttribute('aria-current'),'page');
 assert.equal(await page.locator('#settings-search').inputValue(),'');
 await page.locator('#settings-search').fill('页面休眠'); assert(await page.locator('#settings-search-results button').filter({hasText:'智能页面休眠'}).count());
 await page.locator('#settings-search').fill('备计');
 assert(await page.locator('#settings-search-results button').filter({hasText:'自动备份计划'}).count());
 await page.locator('#settings-search-results button').filter({hasText:'自动备份计划'}).first().click();
 assert.equal(await page.locator('[data-settings-section="backup"]').getAttribute('aria-current'),'page');
 assert.equal(await page.locator('#settings-section-backup .settings-section-head').getAttribute('aria-expanded'),'true');
 await page.locator('#settings-search').fill('无匹配关键词xyz'); assert.match(await page.locator('#settings-search-results').innerText(),/没有找到/);
 await page.locator('#settings-search').fill(''); assert.equal(await page.locator('#settings-search-results').isVisible(),false);
 await page.getByRole('button',{name:'使用说明书', exact:true}).click();assert(await page.evaluate(()=>window.manualOpened));
 await page.locator('[data-settings-section="workspace"]').click(); assert.equal(await page.locator('.cause-dict-details').getAttribute('open'),null);
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth+1),true);
 assert.deepEqual(errors,[]); await page.close(); }
 console.log('settings search: desktop and narrow viewport passed');
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
