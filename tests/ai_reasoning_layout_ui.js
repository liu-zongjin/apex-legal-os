/* Production composer markup: inputs, attachments and visible controls must stay independently usable. */
const fs = require('fs');
const assert = require('node:assert/strict');
const { chromium } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');

(async () => {
  const html = fs.readFileSync('frontend/index.html', 'utf8');
  const css = ['apex-design-tokens.css', 'style.css']
    .map(file => fs.readFileSync(`frontend/${file}`, 'utf8')).join('\n');
  const start = html.indexOf('    <div class="ask-input-area">');
  const end = html.indexOf('    <div class="ask-preset-menu"', start);
  assert(start >= 0 && end > start, 'composer markup is present');
  const content = html.slice(start, end).replace('id="ask-reasoning-picker" hidden', 'id="ask-reasoning-picker"');
  const browser = await chromium.launch({ headless: true, channel: 'chrome' });
  try {
    for (const width of [320, 375, 600, 601, 760, 761, 800, 1024, 1400]) {
      const page = await browser.newPage({ viewport: { width, height: 800 } });
      await page.setContent(`<style>${css}</style><div id="ask-panel" class="ask-panel open ask-tabbed fullscreen"><div class="ask-chat-area"></div>${content}</div>`);
      for (const attached of [false, true]) {
        const layout = await page.evaluate(attached => {
          const element = selector => document.querySelector(selector);
          if (attached) {
            element('#ask-panel').classList.add('has-selected-files');
            const files = element('#ask-selected-files');
            files.hidden = false;
            files.innerHTML = '<span class="ask-selected-file"><span>示例长文件名称_20261117.pdf</span><button type="button" aria-label="移除文件">×</button></span>';
          }
          const rect = selector => element(selector).getBoundingClientRect().toJSON();
          const controls = ['#ask-sources-btn', '#ask-files-btn', '#ask-preset-btn', '#ask-skill-btn', '#ask-reasoning-btn', '#ask-send-btn'];
          return {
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
        }
        assert(disjoint(reasoning, send) && disjoint(actions, reasoning) && disjoint(actions, send), `toolbar controls overlap at ${context}`);
        for (const region of [actions, reasoning, send, files].filter(Boolean)) {
          assert(disjoint(input, region), `editable text overlaps another region at ${context}`);
        }
        if (files) {
          for (const region of [actions, reasoning, send]) assert(disjoint(files, region), `attachments overlap controls at ${context}`);
        }
        assert(send.right >= card.right - 36, `Send stays at the right edge at ${context}`);
      }
      await page.close();
    }
  } finally {
    await browser.close();
  }
  console.log('Composer controls, text and attachments verified at 9 widths');
})().catch(error => { console.error(error); process.exit(1); });
