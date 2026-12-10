const fs = require('fs'), assert = require('assert'), acorn = require('acorn');
const {chromium} = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const source = fs.readFileSync('frontend/app.js', 'utf8');
const tree = acorn.parse(source, {ecmaVersion:'latest'});
const declarations = ['setAskCitationsExpanded', '_renderOneMessage', 'getWikiCaseSource',
  'openAskWebSource', 'openAskCitationSource', 'openWikiCasePreview'].map(name => {
  const node = tree.body.find(item => item.type === 'FunctionDeclaration' && item.id.name === name);
  assert(node, name);
  return source.slice(node.start, node.end);
}).join('\n');
(async () => {
  const browser = await chromium.launch({headless:true});
  const page = await browser.newPage({viewport:{width:390, height:844}, reducedMotion:'reduce'});
  await page.setContent('<div class="ask-panel open"><div id="chat"></div></div>');
  await page.addStyleTag({content:fs.readFileSync('frontend/style.css','utf8').replace(/@import[^;]+;/g,'')});
  await page.addStyleTag({content:'.ask-panel.open{position:relative;inset:auto;width:100%;max-width:100%;transform:none}'});
  await page.addScriptTag({content:`
    function getAskArtifactPresentation(content) { return {display:content, artifacts:[]}; }
    function renderAskMarkdown() { return '<span class="ask-file-ref" role="button" tabindex="0" data-file-kind="DB" data-file-n="2">依据 2</span><span class="ask-file-ref" role="button" tabindex="0" data-file-kind="DB" data-file-n="3">依据 3</span>'; }
    function renderAskArtifacts() {} function normaliseCaseDatabaseCitation(s) {return s;}
    function escapeHtml(s) {return String(s);}
  ` + declarations});
  await page.evaluate(() => _renderOneMessage(document.querySelector('#chat'), {
    id:'fixture', role:'ai', content:'问题', citedSources:[{title:'首条'}, {title:'第二条'}, {title:'第三条'}]
  }));
  const group = page.locator('.ask-cited-sources');
  const button = group.locator('button.ask-cited-label');
  const more = group.locator('.ask-cited-more');
  assert.equal(await button.getAttribute('aria-expanded'), 'false');
  assert.equal(await more.getAttribute('aria-hidden'), 'true');
  assert.equal(await more.evaluate(el => el.inert), true);
  assert.equal(await more.evaluate(el => Math.round(el.getBoundingClientRect().height)), 36);
  assert.equal(await group.locator(':scope > .ask-cited-card').count(), 1);
  await button.focus(); await page.keyboard.press('Enter');
  assert.equal(await button.getAttribute('aria-expanded'), 'true');
  assert.equal(await more.evaluate(el => el.inert), false);
  assert(await more.evaluate(el => el.getBoundingClientRect().height > 36));
  await button.click();
  await page.locator('.ask-file-ref').last().focus(); await page.keyboard.press('Enter');
  assert.equal(await button.getAttribute('aria-expanded'), 'true');
  assert.equal(await group.locator('[data-cite-index="2"]').evaluate(el => el.classList.contains('ask-cited-flash')), true);
  await button.click();
  await page.emulateMedia({reducedMotion:'no-preference'});
  await page.evaluate(() => {
    const more = document.querySelector('.ask-cited-more');
    const animation = {finished:new Promise(resolve => { window.finishCitationAnimation = resolve; }), cancel() { window.finishCitationAnimation(); }};
    let active = false;
    more.animate = () => { active = true; return animation; };
    more.getAnimations = () => active ? [animation] : [];
    window.citationJumps = [];
    document.querySelectorAll('.ask-cited-card').forEach(card => {
      card.classList.remove('ask-cited-flash');
      card.scrollIntoView = () => window.citationJumps.push(card.dataset.citeIndex);
    });
    const refs = document.querySelectorAll('.ask-file-ref');
    refs[0].click(); refs[1].click();
    window.finishCitationAnimation();
  });
  await page.waitForFunction(() => window.citationJumps.length > 0);
  assert.deepEqual(await page.evaluate(() => window.citationJumps), ['2']);
  await page.evaluate(() => _renderOneMessage(document.querySelector('#chat'), {id:'single',role:'ai',content:'',citedSources:[{title:'唯一依据'}]}));
  assert.equal(await page.locator('[data-msg-id="single"] .ask-cited-card').count(), 1);
  assert.equal(await page.locator('[data-msg-id="single"] button.ask-cited-label').count(), 0);
  await page.evaluate(() => _renderOneMessage(document.querySelector('#chat'), {
    id:'candidate', role:'ai', content:'', citedSources:[{
      title:'匿名裁判', citation_status:'candidate', case_number:'（2025）甲民终12号',
      court:'匿名高级人民法院', judgment_date:'2025-05-03', source_note:'公开存档',
    }]
  }));
  const candidate = page.locator('[data-msg-id="candidate"]');
  assert.equal(await candidate.locator('.ask-cited-label').textContent(), '检索所得材料（1 条）');
  assert((await candidate.locator('.ask-cited-card').textContent()).includes('（2025）甲民终12号'));
  assert((await candidate.locator('.ask-cited-card').textContent()).includes('公开存档'));
  const title = '匿名法院 判决书';
  const wiki = 'https://zh.wikisource.org/wiki/' + encodeURIComponent(title.replace(/ /g, '_'));
  await page.evaluate(url => {
    window.openedSources = [];
    window.cacheRequests = [];
    window.open = href => window.openedSources.push(href);
    window.fetch = async (href, options) => {
      window.cacheRequests.push({href, credentials: options.credentials});
      return window.missingSource ? {ok:false, status:404} : {
        ok:true, json:async () => ({source_text:'匿名裁判全文。<b>原标记</b>', cached_at:'2026-12-10T10:00:00Z'})
      };
    };
    _renderOneMessage(document.querySelector('#chat'), {
      id:'historical-wiki', role:'ai', content:'旧对话',
      citedSources:[{title:'旧引用标题', source_type:'public_web', url, quote:'已保存的节选。'}],
    });
  }, wiki);
  const wikiCard = page.locator('[data-msg-id="historical-wiki"] .ask-cited-card');
  await wikiCard.click();
  const preview = page.getByRole('dialog', {name:'案例来源文本'});
  await preview.getByText('匿名裁判全文。<b>原标记</b>', {exact:true}).waitFor();
  assert.equal(await preview.locator('b').count(), 0);
  assert.equal(await preview.getByRole('link', {name:'打开维基文库原站'}).getAttribute('href'), wiki);
  assert.deepEqual(await page.evaluate(() => window.cacheRequests), [{
    href:'/api/public-case/cached-source?title=' + encodeURIComponent(title), credentials:'same-origin',
  }]);
  assert.deepEqual(await page.evaluate(() => window.openedSources), []);
  await page.keyboard.press('Escape');
  await preview.waitFor({state:'detached'});
  await page.evaluate(() => { window.missingSource = true; });
  await wikiCard.press('Enter');
  await preview.getByText('本机没有缓存这篇文书的全文。', {exact:true}).waitFor();
  assert((await preview.textContent()).includes('已保存的节选。'));
  assert.deepEqual(await page.evaluate(() => window.openedSources), []);
  await preview.getByRole('button', {name:'关闭'}).click();
  const ordinary = 'https://example.org/wiki/ordinary';
  await page.evaluate(url => openAskCitationSource({source_type:'public_web', url}), ordinary);
  assert.deepEqual(await page.evaluate(() => window.openedSources), [ordinary]);
  assert.equal(await page.evaluate(() => getWikiCaseSource('https://zh.wikisource.org.example.org/wiki/test')), null);
  await browser.close();
  console.log('Citation preview, keyboard toggle and reference navigation passed.');
})().catch(error => {console.error(error);process.exit(1);});
