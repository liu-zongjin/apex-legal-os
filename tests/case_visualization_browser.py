"""Case hub visualization round trip on an anonymous workbench server."""
import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

from PIL import Image
from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]


def check(output=None):
    with tempfile.TemporaryDirectory(prefix='stella-visualization-browser-') as temporary:
        runtime = Path(temporary)
        materials = runtime / '匿名材料'
        materials.mkdir()
        source_file = materials / '可视化核验.txt'
        source_file.write_text('甲公司向乙公司支付货款10000元。', encoding='utf-8')
        Image.new('RGB', (300, 100), 'white').save(materials / '扫描核验.png')
        second = source_file.stat().st_mtime_ns // 1_000_000_000 * 1_000_000_000
        os.utime(source_file, ns=(second, second + 100_000_000))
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
                if os.getenv('STELLA_TEST_WEBKIT') == '1':
                    executable = os.getenv('STELLA_TEST_WEBKIT_PATH')
                    browser = playwright.webkit.launch(**({'executable_path': executable} if executable else {}))
                else:
                    try:
                        browser = playwright.chromium.launch()
                    except Exception:
                        browser = playwright.chromium.launch(channel='chrome')
                page = browser.new_page(viewport={'width': 1440, 'height': 900}, reduced_motion='reduce',
                                        accept_downloads=True)
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.add_init_script('''
                  if (location.pathname === '/case-files') {
                    const BrowserEventSource = window.EventSource;
                    window.activeFileStreams = new Set();
                    window.EventSource = class extends BrowserEventSource {
                      constructor(...args) { super(...args); window.activeFileStreams.add(this); }
                      close() { window.activeFileStreams.delete(this); super.close(); }
                    };
                  }
                ''')
                page.goto(base + '/case-workflows?case_id=1&mode=fact')
                active_streams = "document.getElementById('filePicker').contentWindow.activeFileStreams?.size"
                page.wait_for_function(active_streams + ' === 1')
                page.locator('#visualizationMode').click()
                page.wait_for_function(active_streams + ' === 0')
                view = page.locator('#caseVisualization')
                action = lambda name: view.locator(f'[data-v-action="{name}"]')
                canvas = view.locator('[data-v-part="canvas"]')
                notice = view.locator('[data-v-part="notice"]')
                node = lambda name: canvas.locator(f'[data-diagram-kind="node"][data-diagram-id="{name}"]')
                picker = page.frame_locator('#visualizationFilePicker')
                picker_dialog = page.get_by_role('dialog', name='从案件文件选择材料')
                def choose_material(name):
                    action('choose-files').click()
                    picker_dialog.wait_for()
                    picker.locator('.file-row').filter(has_text=name).click()
                    picker.locator('#archiveAssignBtn').click()
                    picker_dialog.wait_for(state='hidden')
                    view.get_by_role('button', name='移除 ' + name, exact=True).wait_for()
                view.get_by_text('50 种', exact=True).wait_for()
                assert page.locator('#visualizationMode').get_attribute('aria-pressed') == 'true'
                assert page.locator('#work').is_hidden()
                assert not view.get_by_role('checkbox', name='允许对所用扫描材料进行云端 OCR').count()
                if output:
                    output.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(output / 'templates.png'))

                action('recommend').click()
                notice.get_by_text('找到 2 种适合本案的模板').wait_for()
                view.get_by_text('材料记录付款双方和金额，适合标注资金方向。').wait_for()
                view.locator('#cv-instruction').fill('帮我生成资金流向图和付款明细表。')
                action('generate').click()
                notice.get_by_text('已生成 2 份可编辑图稿').wait_for(timeout=20000)
                assert action('draft').count() == 2
                node('payer').click()
                view.get_by_role('button', name='可视化核验.txt').click()
                preview = view.get_by_role('dialog', name='案卷原文')
                preview.locator('pre').get_by_text('甲公司向乙公司支付货款10000元。').wait_for()
                assert preview.locator('.cv-source-changed').is_hidden()
                view.get_by_role('button', name='关闭原文').click()
                source_file.write_text('甲公司向乙公司支付货款20000元。', encoding='utf-8')
                os.utime(source_file, ns=(second, second + 200_000_000))
                view.get_by_role('button', name='可视化核验.txt').click()
                preview.locator('pre').get_by_text('甲公司向乙公司支付货款20000元。').wait_for()
                assert preview.locator('.cv-source-changed').is_visible()
                assert '甲公司向乙公司支付货款10000元。' in preview.locator('blockquote').inner_text()
                view.get_by_role('button', name='关闭原文').click()
                view.locator('[data-v-field="label"]').fill('甲公司（人工校对）')
                node('payer').get_by_text('甲公司（人工校对）', exact=True).wait_for()
                payer = node('payer').bounding_box()
                x, y = payer['x'] + payer['width'] / 2, payer['y'] + payer['height'] / 2
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x - 20, y + 42, steps=7)
                page.mouse.up()
                view.get_by_role('button', name='恢复自动位置').wait_for()
                node('payee').click()
                view.get_by_role('textbox', name='AI 微调指令').fill('将选定节点改为乙公司（收款方）。')
                action('revise').click()
                notice.get_by_text('已保存调整后的图稿').wait_for()
                node('payer').get_by_text('甲公司（人工校对）', exact=True).wait_for()
                node('payee').get_by_text('乙公司（收款方）', exact=True).wait_for()
                saved = page.request.get(base + '/api/case-workflows/cases/1/visualizations').json()['diagrams'][0]
                assert {'x', 'y'} <= set(saved['document']['nodes'][0])

                for width, height, dark in [(1440, 900, False), (1024, 768, True), (390, 844, False)]:
                    page.set_viewport_size({'width': width, 'height': height})
                    page.evaluate('window.scrollTo(0,0)')
                    page.evaluate("dark => window.postMessage({type:'theme',dark},location.origin)", dark)
                    page.wait_for_function("dark => document.documentElement.classList.contains('dark-mode') === dark", arg=dark)
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    if output:
                        page.screenshot(path=str(output / f'editor-{width}.png'))

                page.set_viewport_size({'width': 1440, 'height': 900})
                for format in ['svg', 'png']:
                    with page.expect_download() as downloaded:
                        action(format).click()
                    artifact = downloaded.value
                    assert artifact.suggested_filename.endswith('.' + format)
                    data = Path(artifact.path()).read_bytes()
                    if format == 'svg':
                        assert b'<svg' in data and '乙公司（收款方）'.encode() in data
                    else:
                        assert data.startswith(b'\x89PNG\r\n\x1a\n')
                page.reload()
                node('payer').get_by_text('甲公司（人工校对）', exact=True).wait_for()
                node('payee').get_by_text('乙公司（收款方）', exact=True).wait_for()
                node('payer').click()
                view.locator('[data-v-field="label"]').fill('甲公司（待保存）')
                page.reload()
                notice.get_by_text('已恢复 1 份未保存图稿').wait_for()
                node('payer').get_by_text('甲公司（待保存）', exact=True).wait_for()
                assert action('save').is_enabled()
                edited_elsewhere = saved['document']
                edited_elsewhere['title'] = '另一窗口已保存标题'
                response = page.request.put(base + '/api/case-workflows/cases/1/visualizations/' + saved['id'],
                                            data={'revision': saved['revision'], 'document': edited_elsewhere})
                assert response.ok, response.text()
                action('save').click()
                action('reload-draft').wait_for()
                node('payer').get_by_text('甲公司（待保存）', exact=True).wait_for()
                action('reload-draft').click()
                view.get_by_role('button', name='重新读取', exact=True).click()
                canvas.get_by_role('button', name='另一窗口已保存标题', exact=False).wait_for()
                node('payer').get_by_text('甲公司（人工校对）', exact=True).wait_for()
                action('draft').filter(has_text='付款与抵扣明细表').click()
                canvas.locator('[data-diagram-kind="row"]').get_by_text('货款', exact=True).wait_for()
                action('setup').click()
                choose_material('可视化核验.txt')
                view.locator('#cv-instruction').fill('检查选中的材料。')
                assert action('generate').is_enabled()
                original_file = materials / '可视化核验.txt'
                renamed_file = original_file.rename(materials / '可视化核验（更名）.txt')
                action('generate').click()
                notice.get_by_text('当前范围没有可用于绘图的案卷文字', exact=False).wait_for()
                view.get_by_role('button', name='移除 可视化核验.txt', exact=True).wait_for()
                renamed_file.rename(original_file)
                page.goto(base + '/case-workflows?case_id=2&mode=visualization')
                view.get_by_text('50 种', exact=True).wait_for()
                assert not action('draft').count()
                pending = []
                first_case = base + '/api/case-workflows/cases/1'
                page.route(first_case, lambda route: pending.append(route))
                page.goto(base + '/case-workflows?case_id=1&mode=visualization', wait_until='domcontentloaded')
                page.locator('#caseTitleSwitch').click()
                page.get_by_role('option', name='另案演示（匿名）', exact=False).click()
                page.wait_for_url('**/case-workflows?case_id=2&mode=visualization')
                assert len(pending) == 1
                with page.expect_response(first_case):
                    pending[0].continue_()
                page.evaluate('new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
                assert 'case_id=2' in page.url and not action('draft').count()
                choose_material('扫描核验.png')
                view.locator('#cv-instruction').fill('从这份扫描材料画出资金流向图和付款明细表。')
                action('generate').click()
                notice.get_by_text('已生成 2 份可编辑图稿').wait_for(timeout=20000)
                scan_result = page.request.get(base + '/api/case-workflows/cases/2/visualizations').json()
                assert scan_result['vision_capable']
                assert {source['path'] for source in scan_result['diagrams'][0]['document']['sources']} == {'扫描核验.png'}
                assert scan_result['diagrams'][0]['document']['sources'][0]['vision'] is True
                assert not errors, errors
                browser.close()
        finally:
            server.terminate()
            server.communicate(timeout=12)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path)
    check(parser.parse_args().output)
