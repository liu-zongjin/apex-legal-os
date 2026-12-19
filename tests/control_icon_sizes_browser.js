/* Anonymous production markup: popup dismissal glyphs and dynamic tag candidates. */
const fs = require('fs'), path = require('path'), assert = require('assert'), acorn = require('acorn');
const {chromium, webkit} = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(__dirname, '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const fixtures = {
  'index.html': ['#edit-tags-modal .btn-icon', '#domain-classification-modal .btn-icon', '.relations-close',
    '.submit-modal-close', '.editor-close-btn', '.ask-panel-close', '.ask-quark-scope-close',
    '[aria-label="关闭设置"]', '.open-pages-group-close', '#search-clear', '#detail-search-clear'],
  'knowledge-expand.html': ['.modal-close', '.drawer-close, .digest-fullscreen-close'],
  'case-manager.html': ['.mobile-record-action-close'],
  'suohan-generator.html': ['.modal-close'],
  'interest-calculator.html': ['.modal-close'],
  'qq-mail.html': ['#compose-close'],
  'court-directory.html': ['.dialog-close:not(.drawer-close)'],
  'ai-api-manager.html': ['#closeDrawer'],
  'quick-approval.html': ['#closeConnectionButton'],
};
function markup(file) {
  return read(file).replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '')
    .replace(/<link\b[^>]*href=["']([^"']+)["'][^>]*>/gi, (tag, url) => {
      let name = path.basename(url.split('?')[0]);
      if (name === 'style.min.css') name = 'style.css';
      const file = path.join(root, 'frontend', name);
      const media = tag.match(/\smedia=["'][^"']+["']/i)?.[0] || '';
      return name.endsWith('.css') && fs.existsSync(file) ? `<style${media}>${fs.readFileSync(file, 'utf8')}</style>` : '';
    });
}
(async () => {
  const engine = process.env.STELLA_UI_ENGINE === 'webkit' ? webkit : chromium;
  const browser = await engine.launch({headless: true, executablePath: engine === webkit ? process.env.STELLA_TEST_WEBKIT_PATH : undefined});
  try {
    const page = await browser.newPage();
    await page.route('**/*', route => route.abort());
    const source = read('frontend/app.js');
    const declarations = acorn.parse(source, {ecmaVersion: 'latest'}).body.filter(node =>
      (node.type === 'VariableDeclaration' && node.declarations[0].id.name === 'SIDEBAR_ICONS') ||
      (node.type === 'FunctionDeclaration' && node.id.name === 'renderTagSuggestions'))
      .map(node => source.slice(node.start, node.end)).join('\n');
    for (const [width, height] of [[1440,900], [1024,768], [390,844]]) for (const dark of [false, true]) {
      await page.setViewportSize({width, height});
      for (const [file, selectors] of Object.entries(fixtures)) {
        await page.goto('about:blank');
        await page.setContent(markup('frontend/' + file));
        await page.addStyleTag({content: '* { animation: none !important; transition: none !important; }'});
        const buttons = await page.evaluate(({dark, selectors}) => {
          document.body.classList.toggle('dark-mode', dark);
          document.documentElement.classList.toggle('dark-mode', dark);
          document.documentElement.classList.toggle('dark', dark);
          document.body.classList.toggle('dark', dark);
          const drawer = document.getElementById('drawerCloseButton');
          if (drawer) {
            const icon = drawer.querySelector('.apex-close-icon');
            const label = drawer.querySelector('span');
            if (getComputedStyle(icon).display !== 'none' || getComputedStyle(label).display === 'none')
              throw new Error('The default drawer must retain its text action');
            drawer.closest('.drawer').classList.add('show', 'edit-wide');
            if (getComputedStyle(label).display !== 'none')
              throw new Error('The wide editor must show only the icon');
            selectors.push('#drawerCloseButton');
          }
          for (const [pane, maxWidth] of [['.tree-pane', 720], ['.detail-pane', 1180]]) {
            const selector = pane + ' .dialog-close.drawer-close';
            const drawerClose = document.querySelector(selector);
            if (!drawerClose) continue;
            if (innerWidth <= maxWidth) selectors.push(selector);
            else if (getComputedStyle(drawerClose).display !== 'none')
              throw new Error('Desktop must hide the drawer-only control: ' + selector);
          }
          const tools = document.getElementById('tools-header');
          if (tools) {
            const mobile = matchMedia('(max-width: 768px)').matches;
            tools.classList.toggle('tools-mobile-fullscreen', mobile);
            if (mobile) selectors.push('.tools-popup-close-mobile');
            else if (getComputedStyle(tools.querySelector('.tools-popup-close-mobile')).display !== 'none')
              throw new Error('Desktop must hide the mobile efficiency close button');
            document.getElementById('open-pages-overview').dataset.group = 'tools';
            for (const clear of document.querySelectorAll('#search-clear, #detail-search-clear')) clear.style.display = 'flex';
          }
          return selectors.flatMap(selector => {
            const nodes = [...document.querySelectorAll(selector)];
            if (!nodes.length) throw new Error('Missing fixture control: ' + selector);
            return nodes.map(node => {
              // Reveal closed panels, leaving each button's own layout untouched.
              for (let parent = node.parentElement; parent && parent !== document.body; parent = parent.parentElement) {
                if (getComputedStyle(parent).display === 'none') parent.style.setProperty('display', 'block', 'important');
                parent.style.transform = 'none';
              }
              const compact = node.matches('#search-clear, #detail-search-clear');
              const glyph = compact ? 'apex-close-icon-sm' : 'apex-close-icon';
              const icon = node.querySelector(`:scope > i.${glyph}[aria-hidden="true"]`);
              if (!icon || (node !== drawer && (!icon.matches(':only-child') || node.textContent.trim())))
                throw new Error('Expected one close icon: ' + selector);
              const style = getComputedStyle(icon);
              if ((style.maskImage || style.webkitMaskImage) === 'none') throw new Error('Missing close glyph: ' + selector);
              const outer = node.getBoundingClientRect(), inner = icon.getBoundingClientRect();
              return {selector, label: node.getAttribute('aria-label'), compact,
                width: outer.width, height: outer.height, iconWidth: inner.width, iconHeight: inner.height,
                dx: inner.x + inner.width / 2 - outer.x - outer.width / 2,
                dy: inner.y + inner.height / 2 - outer.y - outer.height / 2};
            });
          });
        }, {dark, selectors});
        for (const button of buttons) {
          const context = `${file} ${width}px dark=${dark} ${JSON.stringify(button)}`;
          const size = button.compact ? 12 : 16, hit = button.compact ? 16 : 32;
          assert(button.label, 'Missing accessible name: ' + context);
          assert(button.iconWidth === size && button.iconHeight === size, 'Wrong icon size: ' + context);
          assert(button.width >= hit && button.height >= hit, 'Small target: ' + context);
          assert(Math.abs(button.dx) <= .5 && Math.abs(button.dy) <= .5, 'Off-center icon: ' + context);
        }
        if (file === 'index.html') {
          await page.addScriptTag({content: declarations + `
            const $=id=>document.getElementById(id), currentEditingTags=[];
            let _tagSuggestIndex=-1;
            function escapeHtml(text){const span=document.createElement('span');span.textContent=text;return span.innerHTML;}
            renderTagSuggestions(['匿名测试标签','另一个标签']);
          `});
          const sizes = await page.locator('.tag-suggest-item > svg').evaluateAll(nodes => nodes.map(svg => {
            for (let parent=svg.parentElement;parent && parent!==document.body;parent=parent.parentElement) {
              if(getComputedStyle(parent).display==='none')parent.style.setProperty('display','block','important');
              parent.style.transform='none';
            }
            const rect=svg.getBoundingClientRect();return {width:rect.width,height:rect.height};
          }));
          assert.equal(sizes.length, 2);
          for(const size of sizes) assert(size.width === 14 && size.height === 14, `Unbounded candidate icon: ${JSON.stringify(size)}`);
          if (width === 1440 && !dark) {
            await page.evaluate(() => {
              document.querySelectorAll('.modal-overlay').forEach(node => node.style.setProperty('display', 'none', 'important'));
              const modal = document.getElementById('edit-tags-modal');
              modal.style.setProperty('display', 'flex', 'important');
              modal.classList.add('open');
              document.getElementById('new-tag-input').value = '匿名';
            });
            fs.mkdirSync(path.join(root, '.tmp'), {recursive: true});
            await page.screenshot({path: path.join(root, '.tmp/frequent-workflows-tag-controls.png')});
          }
        }
      }
    }
    console.log(`${engine.name()}: control geometry on ${Object.keys(fixtures).length} pages × 3 widths × light/dark passed`);
  } finally { await browser.close(); }
})().catch(error => {console.error(error);process.exitCode=1;});
