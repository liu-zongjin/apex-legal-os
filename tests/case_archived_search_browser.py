"""Scoped archive-search interaction test using isolated Playwright Chromium."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

source = (Path(__file__).resolve().parents[1] / 'frontend/case-manager.js').read_text()
search = source[source.index('let archivedLoadTimer = null;'):source.index('function toggleCaseSelection', source.index('let archivedLoadTimer = null;'))]
collection = source[source.index('function caseCollectionBlock('):source.index('function captureCaseListPosition(')]

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, executable_path=os.environ.get('PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH'))
    for mobile in (False, True):
        page = browser.new_page()
        page.set_content('<main id="root"></main>')
        page.add_script_tag(content='''
          const state = {archivedQ: '', archivedCases: []};
          let activeTab = 'cases';
          let mobile = %s;
          let calls = [];
          function esc(v) { return String(v || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;'); }
          function isMobileCaseCardMode() { return mobile; }
          function mobileCollectionCard(item) { return '<div>' + esc(item.title) + '</div>'; }
          function dateBlock() { return ''; }
          function isOfflineReadonly() { return false; }
          function toast(message) { throw Error(message); }
          async function api(url) {
            const q = new URL(url, 'http://test').searchParams.get('q') || '';
            calls.push(q);
            await new Promise(resolve => setTimeout(resolve, q === '旧' ? 700 : 10));
            return {items: q ? [{id: 1, title: q, current_stage:'一审'}] : []};
          }
          function toggleCollapsedList(button) { button.closest('.collapsed-list').classList.toggle('open'); }
        ''' % ('true' if mobile else 'false') + search + collection + '''
          document.querySelector('#root').innerHTML = caseCollectionBlock('归档案件列表', [], 'archived');
        ''')
        field = page.locator('.collapsed-search')
        field.focus()
        page.evaluate('''() => {
          const input = document.querySelector('.collapsed-search');
          window.originalInput = input;
          input.dispatchEvent(new CompositionEvent('compositionstart', {bubbles:true}));
          input.value = 'li';
          input.dispatchEvent(new InputEvent('input', {bubbles:true, isComposing:true}));
        }''')
        page.wait_for_timeout(400)
        assert page.evaluate('calls.includes("li")')
        assert page.evaluate('document.activeElement === originalInput')
        page.evaluate('''() => {
          originalInput.value = '李';
          originalInput.dispatchEvent(new CompositionEvent('compositionend', {bubbles:true, data:'李'}));
          originalInput.dispatchEvent(new InputEvent('input', {bubbles:true, data:'李'}));
        }''')
        page.wait_for_timeout(400)
        assert page.evaluate('document.activeElement === originalInput && originalInput.isConnected')
        assert field.input_value() == '李'
        assert page.locator('.collapsed-body').inner_text().find('李') >= 0
        assert page.locator('.collapsed-list').evaluate("e => e.classList.contains('open')")
        field.fill('旧')
        page.wait_for_timeout(300)
        field.fill('新')
        page.wait_for_timeout(1100)
        assert field.input_value() == '新'
        assert '新' in page.locator('.collapsed-body').inner_text()
        assert '旧' not in page.locator('.collapsed-body').inner_text()
        field.fill('')
        page.wait_for_timeout(400)
        assert '暂无数据' in page.locator('.collapsed-body').inner_text()
        assert page.evaluate('document.activeElement === originalInput && originalInput.isConnected')
        page.close()
    browser.close()
print('desktop and mobile archive composition, focus, ordering and clear: passed')
