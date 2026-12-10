const fs = require('fs'), assert = require('assert'), acorn = require('acorn');
const {chromium} = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const source = fs.readFileSync('frontend/app.js', 'utf8');
const tree = acorn.parse(source, {ecmaVersion:'latest'});
const declarations = ['setAskCitationsExpanded', '_renderOneMessage', 'getWikiCaseSource',
  'getAskCitationClaim', 'findWikiCasePassages', 'openAskWebSource', 'openAskCitationSource',
  'openWikiCasePreview', 'escapeHtml', 'renderAskMarkdown'].map(name => {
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
    function renderAskArtifacts() {} function normaliseCaseDatabaseCitation(s) {return s;}
  ` + declarations});
  await page.evaluate(() => _renderOneMessage(document.querySelector('#chat'), {
    id:'fixture', role:'ai', content:'【依据2】【依据3】', citedSources:[{title:'首条'}, {title:'第二条'}, {title:'第三条'}]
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
        ok:true, json:async () => ({
          source_text:'{{Header/裁判文书}}',
          body_text:['匿名裁判全文。<b>原标记</b>', '未约定保险费，由申请人自担。',
            ...Array(40).fill('其余审理情况。'), '本院认为，以12500.00元为基数，自2022年10月24日起计息。',
            '判决如下：', '一、支付12500.00元及自2022年10月24日起的利息。'].join('\n'),
          case_number:'（2025）甲民初120号', cached_at:'2026-12-10T10:00:00Z',
        })
      };
    };
    _renderOneMessage(document.querySelector('#chat'), {
      id:'historical-wiki', role:'ai',
      content:'判令以12,500元为基数，自2022年10月24日起支付欠款利息。【依据1】\n\n保险费方面，文书写明“未约定保险费，由申请人自担”。【依据1】\n\n本案另涉及并未记载的税务事项。【依据1】',
      citedSources:[{title:'旧引用标题', source_type:'public_web', url, quote:'未约定保险费，由申请人自担。'}],
    });
  }, wiki);
  const wikiCard = page.locator('[data-msg-id="historical-wiki"] .ask-cited-card');
  await wikiCard.click();
  const preview = page.getByRole('dialog', {name:'案例来源文本'});
  await preview.getByText('匿名裁判全文。<b>原标记</b>', {exact:true}).waitFor();
  assert.equal(await preview.locator('mark').textContent(), '未约定保险费，由申请人自担。');
  assert.equal(await preview.getByText('{{Header/裁判文书}}', {exact:true}).count(), 0);
  assert.equal(await preview.locator('b').count(), 0);
  assert.equal(await preview.getByRole('link', {name:'打开维基文库原站'}).getAttribute('href'), wiki);
  assert.deepEqual(await page.evaluate(() => window.cacheRequests), [{
    href:'/api/public-case/cached-source?title=' + encodeURIComponent(title), credentials:'same-origin',
  }]);
  assert.deepEqual(await page.evaluate(() => window.openedSources), []);
  await page.keyboard.press('Escape');
  await preview.waitFor({state:'detached'});
  const wikiRefs = page.locator('[data-msg-id="historical-wiki"] .ask-file-ref');
  await wikiRefs.nth(0).click();
  await preview.getByText('按本处论述相同的日期和金额定位，请核对上下文（1/2）').waitFor();
  assert.equal(await preview.locator('mark').count(), 2);
  const firstInterest = preview.locator('p').filter({hasText:'一、支付12500.00元'});
  assert(await firstInterest.evaluate(node => {
    const body = node.closest('[aria-label="文书正文"]');
    return body.scrollTop > 0 && node.getBoundingClientRect().top < body.getBoundingClientRect().bottom;
  }));
  await preview.getByRole('button', {name:'下一处'}).click();
  await preview.getByText('按本处论述相同的日期和金额定位，请核对上下文（2/2）').waitFor();
  await page.keyboard.press('Escape');
  await wikiRefs.nth(1).press('Enter');
  await preview.getByText('已定位本处引号内的原文').waitFor();
  assert.equal(await preview.locator('mark').textContent(), '未约定保险费，由申请人自担');
  await page.keyboard.press('Escape');
  await wikiRefs.nth(2).click();
  await preview.getByText('本处论述未能定位到明确段落，可查阅文书全文。').waitFor();
  assert.equal(await preview.locator('mark').count(), 0);
  await page.keyboard.press('Escape');
  await page.evaluate(() => { window.missingSource = true; });
  await wikiCard.press('Enter');
  await preview.getByText('本机没有缓存这篇文书的全文。', {exact:true}).waitFor();
  assert(await preview.getByText('未约定保险费，由申请人自担。', {exact:true}).isVisible());
  assert.deepEqual(await page.evaluate(() => window.openedSources), []);
  await preview.getByRole('button', {name:'关闭'}).click();
  const ordinary = 'https://example.org/wiki/ordinary';
  await page.evaluate(url => openAskCitationSource({source_type:'public_web', url}), ordinary);
  assert.deepEqual(await page.evaluate(() => window.openedSources), [ordinary]);
  assert.equal(await page.evaluate(() => getWikiCaseSource('https://zh.wikisource.org.example.org/wiki/test')), null);
  await browser.close();
  console.log('Citation preview, keyboard toggle and reference navigation passed.');
})().catch(error => {console.error(error);process.exit(1);});
