/* Actual AI workspace, anonymous model discovery, isolated local storage. */
const assert = require('node:assert/strict');
const {chromium, webkit} = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const {origin, catalog, serve} = require('./ai_model_confirmation_ui');
const model = (value, levels, fallback) => ({
  value, label: value, reasoning_levels: levels, reasoning_default: fallback,
});
const full = ['fast', 'low', 'high', 'max'];
const flash = model('deepseek-flash', full, 'fast');
flash.label = 'DeepSeek V4.1 Flash 1214';
const qwen = model('qianwen:qwen3.7-plus', full);
const gateway = model('opencode:sample', ['low','medium','high','xhigh']);
catalog.groups = [
  {provider:'deepseek', label:'DeepSeek', models:[flash, model('deepseek-v4-pro', full, 'high')]},
  {provider:'qianwen', label:'千问 AI 平台', models:[qwen]},
  {provider:'opencode', label:'OpenCode Go', models:[gateway, model('opencode:fixed')]},
];

(async () => {
  const executablePath = process.env.STELLA_TEST_WEBKIT_PATH;
  const browser = await (executablePath ? webkit : chromium).launch({headless:true, executablePath});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:900}, serviceWorkers:'block'});
    const errors = [], sent = [];
    page.on('pageerror', error => errors.push(error.message));
    page.setDefaultTimeout(7000);
    await page.route('**/*', async route => {
      const req = route.request();
      if (new URL(req.url()).pathname === '/api/ask') {
        const body = new Response(req.postDataBuffer(), {headers:{'Content-Type':req.headers()['content-type']}});
        sent.push(Object.fromEntries(await body.formData()));
      }
      await serve(route);
    });
    await page.addInitScript(() => { if (window === window.top) localStorage.setItem('stella.welcome.dismissed.v1','1'); });
    await page.goto(origin + '/?native-shell=1');
    await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
    await page.evaluate(() => openAskPanel());
    await page.waitForFunction(() => document.querySelector('#ask-model-select option[data-levels]'));
    const trigger = page.locator('#ask-reasoning-btn'), menu = page.locator('#ask-reasoning-menu');
    const label = page.locator('#ask-reasoning-label'), slider = page.getByRole('slider',{name:'思考深度'});
    const change = async id => {
      await page.locator('#ask-model-picker-btn').click();
      await page.locator(`[data-model-value="${id}"]`).click();
    };
    assert.equal(await label.innerText(), '快速');
    await trigger.click();
    await slider.press('End');
    assert.equal(await label.innerText(), '最深');
    assert.equal(await slider.getAttribute('aria-valuenow'), '3');
    assert.equal(await page.evaluate(() => localStorage.getItem('ask-reasoning-deepseek-flash')), 'max');
    await slider.press('ArrowLeft');
    assert.equal(await label.innerText(), '深度');
    await slider.press('Home');
    const box = await slider.boundingBox();
    await page.mouse.move(box.x + 12, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width - 12, box.y + box.height / 2, {steps:8});
    await page.mouse.up();
    assert.equal(await label.innerText(), '最深');
    await slider.press('Escape');
    assert(await menu.isHidden());
    assert(await trigger.evaluate(node => node === document.activeElement));
    await change('deepseek-v4-pro');
    assert.equal(await label.innerText(), '深度');
    await change('opencode:fixed');
    assert(await trigger.isHidden());
    await change(qwen.value);
    assert.equal(await label.innerText(), '默认');
    assert.equal(await page.evaluate(() => askReasoningForModel('qianwen:qwen3.7-plus')), '');
    await trigger.click();
    await menu.getByRole('button', {name:'轻度'}).click();
    await page.locator('#ask-input').fill('请梳理材料。');
    await page.locator('#ask-send-btn').click();
    await page.locator('#ask-chat-area').getByText('匿名回答1', {exact:true}).waitFor();
    assert.equal(sent[0].model, qwen.value);
    assert.equal(sent[0].reasoning_effort, 'low');
    await change(gateway.value);
    await page.emulateMedia({reducedMotion:'reduce'});
    await trigger.click();
    await slider.press('End');
    assert.equal(await label.innerText(), '超深');
    assert.equal(await menu.getByRole('button', {name:'快速'}).count(), 0);
    assert.equal(await menu.evaluate(node => node.getAnimations({subtree:true}).length), 0);
    await page.setViewportSize({width:375,height:720});
    await page.evaluate(() => document.body.classList.add('dark-mode'));
    await page.waitForFunction(() => document.querySelector('#ask-reasoning-menu').getBoundingClientRect().right <= innerWidth);
    await menu.getByRole('button', {name:'均衡'}).click();
    assert.equal(await label.innerText(), '均衡');
    await page.setViewportSize({width:1024,height:768});
    await change(qwen.value);
    assert.equal(await label.innerText(), '轻度');
    await trigger.click();
    await slider.press('Home');
    assert.equal(await label.innerText(), '默认');
    await change(flash.value);
    assert.equal(await label.innerText(), '最深');
    gateway.reasoning_levels = ['high','max'];
    await change(gateway.value);
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('apex:ai-models-changed')));
    await page.waitForFunction(() => document.querySelector('#ask-reasoning-label').textContent === '默认');
    await trigger.click();
    assert.equal(await slider.getAttribute('aria-valuemax'), '2');
    // A declared alias can expose the entire vocabulary, even on a small screen.
    gateway.reasoning_levels = ['fast','minimal','low','medium','high','xhigh','max'];
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('apex:ai-models-changed')));
    await page.waitForFunction(() => document.querySelector('#ask-brain-control').getAttribute('aria-valuemax') === '7');
    await slider.press('Escape');
    // History is a separate overlay on phones. Close it as when composing a message.
    const history = page.locator('#ask-history-btn');
    if (await history.getAttribute('aria-expanded') === 'true') await history.click();
    await page.setViewportSize({width:320,height:680});
    await trigger.click();
    await menu.getByRole('button', {name:'极轻'}).click();
    assert.equal(await label.innerText(), '极轻');
    assert(await menu.evaluate(element => {
      const rect = element.getBoundingClientRect();
      const ticks = element.querySelectorAll('.ask-brain-ticks i');
      return rect.x >= 0 && rect.right <= innerWidth && rect.y >= 0 && rect.bottom <= innerHeight
        && Array.from(element.querySelectorAll('.ask-brain-labels button')).every((button,i) => {
          const a = button.getBoundingClientRect(), b = ticks[i].getBoundingClientRect();
          return a.width >= 24 && a.width >= button.scrollWidth - 1
            && Math.abs(a.x + a.width / 2 - b.x - b.width / 2) < 1
            && document.elementFromPoint(a.x + a.width / 2, a.y + a.height / 2) === button;
        });
    }), 'Every label must align with its stop and be clickable');
    await slider.press('End');
    assert.equal(await label.innerText(), '最深');
    await page.locator('#ask-input').click();
    assert(await menu.isHidden());
    assert.deepEqual(errors, []);
    console.log('Reasoning controls, model switch, live capabilities, keyboard, pointer and submission passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
