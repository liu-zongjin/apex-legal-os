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
from docx.oxml import OxmlElement
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def check_pending_layout(page):
    page.evaluate('window.scrollTo(0, 0)')
    page.wait_for_timeout(100)
    navigation = page.locator('.case-bar').bounding_box()
    card = page.locator('#timelineDiscovery').bounding_box()
    assert page.locator('#timelineHistory').is_hidden()
    assert 16 <= card['y'] - navigation['y'] - navigation['height'] <= 28, (navigation, card)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')


def check_timeline_history(page, base):
    tasks = base+'/api/case-workflows/cases/1/tasks'
    before = page.request.get(tasks).json()['items']
    first = next(row for row in before if row['status']=='completed')
    second = page.request.post(tasks, data={'kind':'timeline','paths':['03_草稿.txt'],
                                           'regenerate_from_timeline_id':first['id']}).json()
    assert 'id' in second, second
    for _ in range(100):
        job = page.request.get(tasks+'/'+second['id']).json()
        if job['status']=='completed':
            break
        time.sleep(.1)
    assert job['status']=='completed'
    page.goto(base+'/case-workflows?case_id=1&restored=1')
    page.locator('.timeline-workbench').wait_for()
    trigger, menu = page.locator('#timelineMode'), page.locator('#timelineHistory')
    assert not page.locator('#work .history-panel').count()
    trigger.hover()
    menu.locator('[data-job]').nth(1).wait_for(timeout=4000)
    assert menu.locator('[data-job]').count()==len(before)+1
    assert menu.locator('[data-rename-timeline]').count()==2
    menu.locator('[data-rename-timeline="'+first['id']+'"]').click()
    name = page.locator('#timelineName')
    name.fill('庭审准备 · 第一版')
    name.press('Enter')
    page.locator('#timelineRename').wait_for(state='hidden',timeout=5000)
    page.reload()
    page.locator('.timeline-workbench').wait_for()
    trigger.hover()
    renamed = menu.get_by_text('庭审准备 · 第一版',exact=True)
    renamed.wait_for(timeout=4000)
    assert menu.locator('[aria-current]').get_attribute('data-job') == second['id']
    page.screenshot(path='/tmp/stella-timeline-history.png')
    renamed.click()
    menu.wait_for(state='hidden')
    assert '庭审准备' in page.locator('#timelineAuthor').inner_text()
    trigger.press('ArrowDown')
    menu.locator('[aria-current]:focus').wait_for(timeout=3000)
    assert menu.locator('[aria-current]').get_attribute('data-job') == first['id']
    page.keyboard.press('Escape')
    assert menu.is_hidden()
    page.set_viewport_size({'width':390,'height':844})
    trigger.hover()
    menu.wait_for(timeout=3000)
    assert menu.bounding_box()['x'] + menu.bounding_box()['width'] <= 390
    page.mouse.move(380,800)
    menu.wait_for(state='hidden',timeout=3000)
    page.locator('#agentMode').click()
    trigger.hover()
    renamed.wait_for(timeout=4000)
    assert page.locator('#agentMode').get_attribute('aria-pressed')=='true'
    renamed.click()
    page.locator('.timeline-workbench').wait_for(timeout=4000)
    assert len(page.request.get(tasks).json()['items']) == len(before)+1


def check_timeline_intake(page, folder, base):
    extras = folder/'补充证据'
    extras.mkdir()
    for name in ['03_草稿.txt', '收货凭证.txt', '付款记录.txt', '往来邮件.txt', '项目合同.txt', '材料说明'*12+'.txt']:
        (extras/name).write_text('2026年1月2日收到款项。', encoding='utf-8')
    page.set_viewport_size({'width': 1440, 'height': 900})
    page.goto(base+'/case-workflows?case_id=1&restored=1')
    page.locator('.timeline-workbench').wait_for()
    page.locator('#timelineMore').click()
    page.locator('#topTimelineRegenerate').click()
    frame = page.frame_locator('#filePicker')
    rows = page.locator('#sources .timeline-source-choice')
    assert rows.count() == 5
    assert frame.locator('#archiveAssignBtn').is_hidden()
    folder_check = frame.get_by_role('checkbox', name='选中 补充证据', exact=True)
    folder_check.check()
    rows.nth(10).wait_for(timeout=6000)
    assert page.locator('#sourceCount').inner_text() == '11 / 40'
    assert not frame.locator('#hideAnalyzedControl').is_visible()
    for width, height in [(1440, 900), (1024, 768), (790, 750), (390, 844)]:
        page.set_viewport_size({'width': width, 'height': height})
        page.evaluate("dark => document.documentElement.classList.toggle('dark-mode', dark)", width == 1024)
        page.wait_for_timeout(160)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        assert page.locator('#submit').evaluate('el => el.getBoundingClientRect().bottom <= innerHeight + 1')
        assert rows.evaluate_all('rows => rows.every(row => row.scrollWidth <= row.clientWidth + 1)')
        page.screenshot(path=f'/tmp/stella-timeline-materials-{width}.png')
        if width <= 790:
            page.locator('#timelineBrowseFiles').click()
            assert frame.locator('#fileSearch').is_visible()
            page.locator('#timelineReviewFiles').click()
    rows.last.locator('summary').click()
    rows.last.locator('[data-source-party="我方"]').click(timeout=4000)
    assert '我方' in rows.last.locator('summary').inner_text()
    page.set_viewport_size({'width': 1440, 'height': 900})
    page.locator('#timelineUnassigned').click()
    assert 0 < rows.count() < 11
    assert set(rows.locator('summary').all_inner_texts()) == {'待确认'}
    page.locator('#timelineUnassigned').click()
    page.locator('#timelineSourceSearch').fill('03_草稿')
    assert rows.count() == 2
    page.locator('#timelineBatchParty summary').click()
    page.locator('#timelineBatchParty [data-source-party="对方"]').click()
    assert rows.locator('summary').all_inner_texts() == ['对方','对方']
    page.locator('#timelineSourceSearch').fill('补充证据/03_草稿')
    assert rows.count() == 1
    rows.locator('.timeline-confirm-file').click()
    page.frame_locator('#sourcePreview').get_by_text('2026年1月2日收到款项。').wait_for(timeout=5000)
    page.locator('#closePreview').click()
    rows.locator('[data-remove-path]').click()
    frame.locator('.file-row[data-path="补充证据"] input:indeterminate').wait_for()
    assert frame.locator('.file-row[data-path="03_草稿.txt"] input').is_checked()
    page.locator('#timelineUndoSources').click()
    frame.locator('.file-row[data-path="补充证据"] input:checked').wait_for()
    folder_check.uncheck()
    rows.nth(5).wait_for(state='detached')
    assert rows.count() == 5
    page.locator('#timelineClearSources').click()
    assert page.locator('#submit').is_disabled()
    page.locator('#timelineUndoSources').click()
    assert page.locator('#submit').is_enabled()
    page.route('**/timeline-classify', lambda route: route.fulfill(json={
        'items': [{'path': f'补充证据/{i}.txt', 'party': '待确认'} for i in range(36)]
    }))
    folder_check.check()
    page.locator('#timelineDuplicateNotice').filter(has_text='还可选 35 份').wait_for(timeout=5000)
    frame.locator('.file-row[data-path="补充证据"] input:not(:checked)').wait_for()
    assert rows.count() == 5 and page.locator('#submit').is_enabled()
    page.unroute('**/timeline-classify')
    page.locator('#timelineIntakeClose').click()
    assert page.locator('#inputStage').is_hidden()
    assert len(page.request.get(base+'/api/case-workflows/cases/1/tasks').json()['items']) == 1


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
            nested = folder/'庭审材料'
            nested.mkdir()
            for name in ['被告答辩状.docx', '二审上诉状.docx', '二审答辩状.docx']:
                document = Document()
                document.add_paragraph('2026年1月1日付款10000元。')
                document.save((nested if name.startswith('被告') else folder)/name)
            long_name = '补充证据_' + '较长的材料说明' * 10 + '.pdf'
            shutil.copyfile(folder/'01_合同.pdf', nested/long_name)
            with sync_playwright() as play:
                if os.environ.get('STELLA_TEST_WEBKIT') == '1':
                    options = {'headless': True}
                    if os.environ.get('STELLA_TEST_WEBKIT_PATH'):
                        options['executable_path'] = os.environ['STELLA_TEST_WEBKIT_PATH']
                    browser = play.webkit.launch(**options)
                else:
                    browser = play.chromium.launch(headless=True)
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
                for width, height in [(1440, 900), (1024, 768), (600, 850), (390, 844)]:
                    direct.set_viewport_size({'width': width, 'height': height})
                    for dark in (False, True):
                        direct.evaluate("dark => document.documentElement.classList.toggle('dark-mode', dark)", dark)
                        check_pending_layout(direct)
                        if width == 1440 and not dark:
                            direct.screenshot(path='/tmp/stella-timeline-folder-layout.png')
                direct.get_by_role('button', name='绑定案件文件夹').click()
                assert manual['selects'] == 1 and not manual['paths']
                direct.get_by_role('button', name='绑定案件文件夹').click()
                direct.get_by_role('heading', name='确认生成时间轴的材料').wait_for()
                assert manual['paths'] == ['/匿名/选择的案件文件夹']
                direct.close()
                page = browser.new_page(viewport={'width': 1440, 'height': 900})
                if sys.platform in ('darwin', 'win32'):
                    endpoint = base+'/api/case-manager/cases/1/folder-binding'
                    assert page.request.get(endpoint).json()['available']
                    moved = runtime/'新位置'/'材料改名'
                    moved.parent.mkdir()
                    folder = folder.rename(moved)
                    recovered = page.request.get(endpoint).json()
                    assert Path(recovered['real_path']) == moved.resolve()
                    assert recovered['recovery_notice'] and 'native_locator' not in recovered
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
                for width, height in [(1440, 900), (1024, 768), (600, 850), (390, 844)]:
                    page.set_viewport_size({'width': width, 'height': height})
                    for dark in (False, True):
                        page.evaluate("dark => document.documentElement.classList.toggle('dark-mode', dark)", dark)
                        check_pending_layout(page)
                        assert page.locator('#timelineConfirmStart').is_visible()
                        assert page.locator('.timeline-confirm-row').evaluate_all(
                            'rows => rows.every(row => row.scrollWidth <= row.clientWidth + 1)')
                        if width == 1440 and not dark:
                            page.screenshot(path='/tmp/stella-timeline-confirmation.png')
                        if width == 1024 and dark:
                            page.screenshot(path='/tmp/stella-timeline-confirmation-dark.png')
                            assert page.locator('#timelineConfirmSearch').evaluate(
                                "el => getComputedStyle(el).backgroundColor") == 'rgba(0, 0, 0, 0)'
                nested_row = page.locator('label.timeline-confirm-row').filter(has_text='被告答辩状.docx')
                assert nested_row.locator('small').inner_text() == '庭审材料'
                assert nested_row.locator('small').get_attribute('title') == '庭审材料/被告答辩状.docx'
                page.locator('#timelineConfirmSearch').fill('庭审材料')
                assert page.locator('.timeline-confirm-row').count() == 2
                assert page.locator('#timelineConfirmList input:checked').count() == 1
                assert '4 份' in page.locator('#timelineConfirmCount').inner_text()
                page.locator('#timelineConfirmSearch').fill('')
                page.locator('label.timeline-confirm-row').filter(has_text='二审答辩状.docx').locator('input').uncheck()
                page.locator('label.timeline-confirm-row').filter(has_text='03_草稿.txt').locator('input').check()
                # This file appears after discovery and is selected through the shared file picker.
                (folder/'新发现材料.txt').write_text('2026年1月1日付款10000元。', encoding='utf-8')
                page.locator('#timelineConfirmPickerArea summary').click()
                picker = page.frame_locator('#timelineConfirmPicker')
                picker.locator('html.timeline-live-picker').wait_for(state='attached')
                assert picker.locator('.file-row[data-path="03_草稿.txt"] input').is_checked()
                picker.locator('.file-row').filter(has_text='新发现材料.txt').click()
                page.get_by_text('已选择 5 份材料').wait_for()
                page.locator('#timelineConfirmPickerArea summary').click()
                page.locator('#timelineConfirmSelected').click()
                assert page.locator('label.timeline-confirm-row').count() == 5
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
                check_timeline_intake(page, folder, base)
                # A genuine tracked edit stops parsing. A new case can cancel,
                # revisit the record, then submit only the retained input.
                revised = Document()
                revised.add_paragraph('2026年1月1日付款。')._p.append(OxmlElement('w:ins'))
                problem = '补充答辩状.docx'
                revised.save(folder/problem)
                original = (folder/problem).read_bytes()
                tasks = base+'/api/case-workflows/cases/2/tasks'
                created = page.request.post(tasks, data={'kind':'timeline','paths':['01_合同.pdf',problem]})
                assert created.ok, created.text()
                failed_id = created.json()['id']
                page.goto(base+'/case-workflows?case_id=2&restored=1')
                page.locator('.timeline-progress-card[data-status="failed"]').wait_for()
                assert page.locator('#timelineProgressFile').inner_text() == problem
                assert page.locator('#timelineProgressRevision').inner_text() == '0'
                assert page.locator('#previousTimeline').is_hidden()
                assert page.locator('#resumeJob').is_hidden()
                assert page.locator('#cancelJob').inner_text() == '取消任务'
                page.screenshot(path='/tmp/stella-timeline-failed.png')
                page.locator('#reselectTimeline').click()
                page.get_by_role('heading', name='重新选择时间轴材料').wait_for()
                assert page.locator('#detailPanel').is_hidden()
                assert page.locator('#timelineConfirmList input:checked').count() == 2
                assert page.request.get(tasks+'/'+failed_id).json()['status'] == 'failed'
                page.locator('#timelineMode').hover()
                page.locator(f'[data-job="{failed_id}"]').click()
                assert page.locator('#timelineDiscovery').is_hidden()
                page.locator('#cancelJob').click()
                page.get_by_role('heading', name='重新选择时间轴材料').wait_for()
                assert page.request.get(tasks+'/'+failed_id).json()['status'] == 'cancelled'
                page.reload()
                page.get_by_role('heading', name='重新选择时间轴材料').wait_for()
                row = page.locator('label.timeline-confirm-row').filter(has_text=problem)
                assert '未确认修订' in row.inner_text()
                row.locator('input').uncheck()
                page.locator('#refresh').click()
                assert page.locator('#timelineConfirmList input:checked').count() == 1
                page.locator('#timelineConfirmStart').click()
                page.locator('.timeline-workbench').wait_for()
                saved = page.request.get(tasks).json()['items']
                assert len(saved) == 2 and saved[0]['status'] == 'completed'
                assert [item['path'] for item in saved[0]['sources']] == ['01_合同.pdf']
                assert (folder/problem).read_bytes() == original

                # Cancelling a failed automatic append returns to the reviewed parent.
                page.goto(base+'/case-workflows?case_id=1')
                page.locator('.timeline-progress-card[data-status="failed"]').wait_for()
                page.locator('#previousTimeline').click()
                page.locator('.timeline-workbench').wait_for()
                failed_append = page.request.get(base+'/api/case-workflows/cases/1/tasks').json()['items'][0]
                assert failed_append['status'] == 'failed'
                page.locator('#timelineMode').hover()
                page.locator('[data-job="' + failed_append['id'] + '"]').click()
                page.locator('#reselectTimeline').click()
                page.get_by_role('heading', name='重新选择追加材料').wait_for()
                assert page.locator('#timelineConfirmList input:checked').count() == 1
                page.locator('#timelineMode').hover()
                page.locator('[data-job="' + failed_append['id'] + '"]').click()
                page.locator('#cancelJob').click()
                page.locator('.timeline-workbench').wait_for()
                page.reload()
                page.locator('.timeline-workbench').wait_for()
                history = page.request.get(base+'/api/case-workflows/cases/1/tasks').json()['items']
                assert len(history) == 2 and history[0]['status'] == 'cancelled'
                assert history[1]['id'] == jobs[0]['id']
                page.set_viewport_size({'width':1440,'height':900})
                check_timeline_history(page, base)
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
