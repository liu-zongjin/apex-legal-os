"""Exercise generation loading, focus, failure and navigation on an anonymous fixture."""
from pathlib import Path
import os
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def check():
    with tempfile.TemporaryDirectory(prefix='stella-visualization-loading-') as temporary:
        runtime = Path(temporary)
        materials = runtime / '匿名材料'
        materials.mkdir()
        (materials / '可视化核验.txt').write_text('甲公司向乙公司支付货款10000元。', encoding='utf-8')
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(ROOT / 'scripts/case_workflow_preview.py'),
                                   '--port', str(port), '--runtime', str(runtime), '--vision'], cwd=ROOT,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        base = f'http://127.0.0.1:{port}'
        try:
            for _ in range(150):
                try:
                    urlopen(base + '/case-workflows', timeout=1).close()
                    break
                except OSError:
                    if server.poll() is not None:
                        raise RuntimeError(server.stderr.read().decode())
                    time.sleep(.1)
            else:
                raise RuntimeError('workbench fixture did not start')
            with sync_playwright() as playwright:
                browser_path = os.getenv("STELLA_TEST_CHROMIUM_PATH")
                browser = playwright.chromium.launch(**({"executable_path": browser_path} if browser_path else {}))
                page = browser.new_page(viewport={'width': 1440, 'height': 900}, reduced_motion='no-preference')
                page.add_init_script('''
                  window.dotPaints = 0;
                  const clear = CanvasRenderingContext2D.prototype.clearRect;
                  CanvasRenderingContext2D.prototype.clearRect = function(...args) {
                    if (this.canvas.classList.contains('stella-dot-grid')) window.dotPaints++;
                    return clear.apply(this, args);
                  };
                ''')
                page.goto(base + '/case-workflows?case_id=1&mode=visualization')
                view = page.locator('#caseVisualization')
                view.get_by_text('50 种', exact=True).wait_for()
                view.locator('#cv-instruction').fill('生成资金关系图')
                generate = view.locator('[data-v-action="generate"]')
                overlay = view.locator('[data-v-part="generation-status"]')
                pending = []
                url = '**/cases/1/visualizations/generate'
                page.route(url, lambda route: pending.append(route))
                generate.click()
                expect(overlay).to_be_visible()
                expect(overlay.locator('canvas')).to_have_count(1)
                bounds = overlay.evaluate('''el => {
                  const overlay = el.getBoundingClientRect();
                  return [...el.querySelectorAll('.cv-generation-card, progress, .cv-meta')].map(child => {
                    const rect = child.getBoundingClientRect();
                    return {top: rect.top - overlay.top, bottom: overlay.bottom - rect.bottom};
                  });
                }''')
                assert all(box['top'] >= -1 and box['bottom'] >= -1 for box in bounds), bounds
                assert not overlay.locator('progress').evaluate('(el) => el.hasAttribute("value")')
                assert overlay.evaluate('(el) => el.contains(document.activeElement)')
                assert view.locator('.cv-setup').evaluate('(el) => el.inert')
                expect(generate).to_be_disabled()
                page.locator('#timelineMode').click()
                expect(view).to_be_hidden()
                page.wait_for_timeout(100)
                paused = page.evaluate('window.dotPaints')
                page.wait_for_timeout(160)
                assert page.evaluate('window.dotPaints') == paused
                page.locator('#visualizationMode').click()
                expect(overlay).to_be_visible()
                page.wait_for_function('(count) => window.dotPaints > count', arg=paused)
                assert len(pending) == 1
                pending.pop().continue_()
                expect(overlay).to_have_count(0, timeout=20000)
                expect(view.locator('canvas.stella-dot-grid')).to_have_count(0)
                expect(view.locator('[data-v-part="notice"]')).to_contain_text('已生成')
                page.locator('#visualizationActions [data-v-action="setup"]').click()
                view.locator('#cv-instruction').fill('再次生成')
                generate.click()
                expect(overlay).to_be_visible()
                assert len(pending) == 1
                page.locator('#caseTitleSwitch').click()
                page.get_by_role('option', name='另案演示（匿名）', exact=False).click()
                page.wait_for_url('**/case-workflows?case_id=2&mode=visualization')
                expect(overlay).to_have_count(0)
                page.locator('#caseTitleSwitch').click()
                page.get_by_role('option', name='匿名合同纠纷', exact=False).click()
                page.wait_for_url('**/case-workflows?case_id=1&mode=visualization')
                expect(overlay).to_be_visible()
                overlay.focus()
                pending.pop().fulfill(status=500, json={'detail':'测试生成失败'})
                expect(overlay).to_have_count(0)
                expect(view.locator('[data-v-part="notice"]')).to_have_text('测试生成失败')
                expect(generate).to_be_enabled()
                assert not view.locator('.cv-setup').evaluate('(el) => el.inert')
                assert generate.evaluate('(el) => document.activeElement === el')
                browser.close()
        finally:
            server.terminate()
            server.communicate(timeout=12)


if __name__ == '__main__':
    check()
