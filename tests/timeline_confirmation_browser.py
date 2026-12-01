"""Exercise folder recovery and timeline confirmation with anonymous local files."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from docx import Document
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def run():
    with tempfile.TemporaryDirectory(prefix='timeline-confirmation-') as temporary:
        runtime = Path(temporary)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        process = subprocess.Popen([sys.executable, str(ROOT/'scripts/case_workflow_preview.py'),
                                    '--port', str(port), '--runtime', str(runtime)], cwd=ROOT,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        base = f'http://127.0.0.1:{port}'
        try:
            for _ in range(100):
                try:
                    urllib.request.urlopen(base+'/case-workflows', timeout=1).close()
                    break
                except Exception:
                    time.sleep(.1)
            else:
                raise RuntimeError('fixture server did not start')
            folder = runtime/'匿名材料'
            shutil.copyfile(folder/'01_合同.pdf', folder/'原告起诉状.pdf')
            for name in ['被告答辩状.docx', '二审上诉状.docx', '二审答辩状.docx']:
                document = Document()
                document.add_paragraph('2026年1月1日付款10000元。')
                document.save(folder/name)
            with sync_playwright() as play:
                if os.environ.get('STELLA_TEST_WEBKIT') == '1':
                    options = {'headless': True}
                    if os.environ.get('STELLA_TEST_WEBKIT_PATH'):
                        options['executable_path'] = os.environ['STELLA_TEST_WEBKIT_PATH']
                    browser = play.webkit.launch(**options)
                else:
                    try:
                        browser = play.chromium.launch(headless=True)
                    except Exception:
                        browser = play.chromium.launch(headless=True, channel='chrome')
                direct = browser.new_page(viewport={'width': 1024, 'height': 768})
                manual = {'unavailable': True, 'selects': 0, 'paths': []}

                def direct_binding(route):
                    url, method = route.request.url, route.request.method
                    if manual['unavailable'] and url.endswith('/timeline-auto'):
                        route.fulfill(status=409, json={'detail': '尚未绑定案件文件夹'})
                    elif manual['unavailable'] and url.endswith('/folder-binding') and method == 'GET':
                        route.fulfill(json={'bound': False, 'available': False})
                    elif url.endswith('/folder-binding/select'):
                        manual['selects'] += 1
                        route.fulfill(json={'cancelled': True} if manual['selects'] == 1
                                      else {'folder_path': '/匿名/选择的案件文件夹'})
                    elif url.endswith('/folder-binding') and method == 'PUT':
                        manual['paths'].append(route.request.post_data_json['folder_path'])
                        manual['unavailable'] = False
                        route.fulfill(json={'bound': True, 'available': True})
                    else:
                        route.continue_()

                direct.route('**/api/case-*/**', direct_binding)
                direct.goto(base+'/case-workflows?case_id=2')
                direct.get_by_role('heading', name='绑定案件文件夹').wait_for()
                direct.get_by_role('button', name='绑定案件文件夹').click()
                assert manual['selects'] == 1 and not manual['paths']
                direct.get_by_role('button', name='绑定案件文件夹').click()
                direct.get_by_role('heading', name='确认生成时间轴的材料').wait_for()
                assert manual['paths'] == ['/匿名/选择的案件文件夹']
                direct.close()
                page = browser.new_page(viewport={'width': 1440, 'height': 900})
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                simulated = {'unavailable': True, 'recover': None}
                binding = {'bound': True, 'available': False, 'real_path': '/匿名/原目录',
                           'recovery': {'parent_available': True, 'candidates': [
                               {'name': '匿名候选目录', 'path': '/匿名/候选目录', 'reason': '名称相似',
                                'device_id': '10', 'inode': '20'}]}}

                def intercept(route):
                    url, method = route.request.url, route.request.method
                    if simulated['unavailable'] and url.endswith('/timeline-auto'):
                        route.fulfill(status=409, json={'detail': '案件文件夹当前不可访问'})
                    elif simulated['unavailable'] and url.endswith('/folder-binding') and method == 'GET':
                        route.fulfill(json=binding)
                    elif url.endswith('/folder-binding/recover'):
                        simulated['recover'] = route.request.post_data_json
                        simulated['unavailable'] = False
                        route.fulfill(json={'bound': True, 'available': True})
                    else:
                        route.continue_()

                page.route('**/api/case-*/**', intercept)
                page.goto(base+'/case-workflows?case_id=1')
                page.get_by_role('heading', name='绑定案件文件夹').wait_for()
                assert page.get_by_text('匿名候选目录').is_visible()
                assert page.get_by_role('button', name='重新选择文件夹').is_visible()
                page.get_by_role('button', name='确认绑定').click()
                page.get_by_role('heading', name='确认生成时间轴的材料').wait_for()
                assert simulated['recover'] == {'old_path': '/匿名/原目录', 'path': '/匿名/候选目录',
                                                'device_id': '10', 'inode': '20'}
                assert page.locator('#timelineConfirmList input:checked').count() == 4
                assert not page.request.get(base+'/api/case-workflows/cases/1/tasks').json()['items']
                for width, height in [(1440, 900), (1024, 768)]:
                    page.set_viewport_size({'width': width, 'height': height})
                    for dark in (False, True):
                        page.evaluate("dark => document.documentElement.classList.toggle('dark-mode', dark)", dark)
                        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
                        assert page.locator('#timelineConfirmStart').is_visible()
                        if width == 1440 and not dark:
                            page.screenshot(path='/tmp/stella-timeline-confirmation.png')
                page.locator('label.timeline-confirm-row').filter(has_text='二审答辩状.docx').locator('input').uncheck()
                page.locator('label.timeline-confirm-row').filter(has_text='03_草稿.txt').locator('input').check()
                # This file appears after discovery and is selected through the shared file picker.
                (folder/'新发现材料.txt').write_text('2026年1月1日付款10000元。', encoding='utf-8')
                page.locator('#timelineConfirmPickerArea summary').click()
                picker = page.frame_locator('#timelineConfirmPicker')
                picker.locator('.file-row').filter(has_text='新发现材料.txt').click()
                picker.get_by_role('button', name='添加到本次任务').click()
                page.locator('label.timeline-confirm-row').filter(has_text='新发现材料.txt').locator('input:checked').wait_for()
                assert '5 份' in page.locator('#timelineConfirmCount').inner_text()
                assert not page.request.get(base+'/api/case-workflows/cases/1/tasks').json()['items']
                page.locator('#timelineConfirmStart').click()
                page.locator('#timelineDiscovery').wait_for(state='hidden')
                deadline = time.monotonic()+30
                while time.monotonic() < deadline:
                    jobs = page.request.get(base+'/api/case-workflows/cases/1/tasks').json()['items']
                    if jobs and jobs[0]['status'] not in ('queued', 'running'):
                        break
                    time.sleep(.1)
                assert jobs and jobs[0]['status'] == 'completed', jobs
                paths = {row['path'] for row in jobs[0]['sources']}
                assert '二审答辩状.docx' not in paths
                assert {'03_草稿.txt', '新发现材料.txt'} <= paths
                assert page.request.post(base+'/api/case-workflows/cases/1/timeline-auto', data='{}',
                                         headers={'Content-Type': 'application/json'}).json()['created'] is False
                assert not errors, errors
                browser.close()
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == '__main__':
    run()
    print('timeline folder recovery and confirmation browser checks passed')
