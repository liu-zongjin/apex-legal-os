/* Production composer markup: inputs, attachments and visible controls must stay independently usable. */
const fs = require('fs');
const assert = require('node:assert/strict');
const { chromium, webkit } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');

(async () => {
  const html = fs.readFileSync('frontend/index.html', 'utf8');
  const css = ['apex-design-tokens.css', 'style.css']
    .map(file => fs.readFileSync(`frontend/${file}`, 'utf8')).join('\n');
  const start = html.indexOf('    <div class="ask-input-area">');
  const end = html.indexOf('    <div class="ask-preset-menu"', start);
  assert(start >= 0 && end > start, 'composer markup is present');
  const content = html.slice(start, end).replace('id="ask-reasoning-picker" hidden', 'id="ask-reasoning-picker"');
  const progress = fs.readFileSync('frontend/app-source/ai-message-progress.js', 'utf8');
  const browser = process.env.STELLA_TEST_WEBKIT_PATH
    ? await webkit.launch({headless: true, executablePath: process.env.STELLA_TEST_WEBKIT_PATH})
    : await chromium.launch({headless: true});
  try {
    for (const width of [320, 375, 600, 601, 760, 761, 800, 1024, 1400]) {
      const page = await browser.newPage({ viewport: { width, height: 800 } });
      await page.setContent(`<style>${css}</style><div id="ask-panel" class="ask-panel open ask-tabbed fullscreen"><div class="ask-chat-area" id="ask-chat-area"></div>${content}</div>`);
      await page.addScriptTag({content:progress});
      await page.evaluate(() => renderAskTaskCost({requests:2, amounts:{CNY:.0023, USD:.01}, prompt_tokens:200, completion_tokens:30, cached_prompt_tokens:22},true,'one'));
      for (const attached of [false, true]) {
        const layout = await page.evaluate(attached => {
          const element = selector => document.querySelector(selector);
          if (attached) {
            element('#ask-panel').classList.add('has-selected-files');
            const presets = element('#ask-case-hub-prompts');
            presets.hidden = false;
            presets.innerHTML = '<button type="button" class="ask-research-trigger">预置问题</button>';
            const files = element('#ask-selected-files');
            files.hidden = false;
            files.innerHTML = '<span class="ask-selected-file"><span>示例长文件名称_20261117.pdf</span><button type="button" aria-label="移除文件">×</button></span>';
          }
          const rect = selector => element(selector).getBoundingClientRect().toJSON();
          const controls = ['#ask-sources-btn', '#ask-files-btn', '#ask-public-cases-btn', '#ask-preset-btn', '#ask-skill-btn', '#ask-task-cost', '#ask-reasoning-btn', '#ask-send-btn'];
          return {
            preset: attached ? rect('.ask-research-trigger') : null,
            card: rect('.ask-composer-card'), input: rect('#ask-input'), actions: rect('.ask-file-actions'),
            reasoning: rect('#ask-reasoning-picker'), send: rect('#ask-send-btn'), files: attached ? rect('#ask-selected-files') : null,
            controls: controls.map(selector => {
              const node = element(selector);
              const bounds = rect(selector);
              const target = document.elementFromPoint(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
              return { selector, bounds, hit: node.contains(target) };
            }),
          };
        }, attached);
        const context = `${width}px, ${attached ? 'with attachment' : 'empty'}`;
        const disjoint = (a, b) => a.right <= b.left + 1 || b.right <= a.left + 1 || a.bottom <= b.top + 1 || b.bottom <= a.top + 1;
        const { card, input, actions, reasoning, send, files, controls } = layout;
        const inside = (a, b) => a.left >= b.left - 1 && a.right <= b.right + 1 && a.top >= b.top - 1 && a.bottom <= b.bottom + 1;
        for (const { selector, bounds, hit } of controls) {
          assert(bounds.width > 0 && bounds.height > 0 && hit, `${selector} is usable at ${context}`);
          assert(inside(bounds, card), `${selector} is clipped by the composer at ${context}`);
          for (const other of controls) if (selector !== other.selector) {
            assert(disjoint(bounds, other.bounds), `${selector} overlaps ${other.selector} at ${context}`);
          }
        }
        assert(disjoint(reasoning, send) && disjoint(actions, reasoning) && disjoint(actions, send), `toolbar controls overlap at ${context}`);
        for (const region of [actions, reasoning, send, files].filter(Boolean)) {
          assert(disjoint(input, region), `editable text overlaps another region at ${context}`);
        }
        if (files) {
          assert(layout.preset.bottom <= card.top && layout.preset.left >= 0 && layout.preset.right <= width,
            'Case presets must appear above the composer at ' + context);
          for (const region of [actions, reasoning, send]) assert(disjoint(files, region), `attachments overlap controls at ${context}`);
        }
        assert(send.right >= card.right - 36, `Send stays at the right edge at ${context}`);
      }
      await page.click('#ask-task-cost');
      assert.match(await page.innerText('#ask-task-cost-detail'), /缓存命中 22/);
      await page.evaluate(() => {
        document.body.classList.add('dark-mode');
        renderAskTaskCost({requests:1, amounts:{USD:0}, subscription:1, list_usd:.012},false,'one');
      });
      assert.match(await page.innerText('#ask-task-cost'), /套餐内/);
      assert.match(await page.innerText('#ask-task-cost-detail'), /折合 \$0.012/);
      await page.evaluate(() => renderAskTaskCost({requests:1, amounts:{}, unpriced:1},false,'two'));
      assert.match(await page.innerText('#ask-task-cost'), /暂无单价/);
      assert(await page.isHidden('#ask-task-cost-detail'));
      await page.evaluate(() => renderAskTaskCost({requests:1, amounts:{CNY:0.000001}},false,'three'));
      assert.match(await page.innerText('#ask-task-cost'), /<¥0.0001/);
      await page.close();
    }
  } finally {
    await browser.close();
  }
  console.log('Composer controls, text and attachments verified at 9 widths');
})().catch(error => { console.error(error); process.exit(1); });
