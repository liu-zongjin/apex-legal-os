"""Browser regression against a disposable anonymous case and real workflow routes."""
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]


def request(url, data=None):
    encoded = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=encoded, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=10) as response:
        return json.load(response)


with tempfile.TemporaryDirectory(prefix='timeline-duplicates-browser-') as directory:
    runtime = Path(directory)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    base = f'http://127.0.0.1:{port}'
    proc = subprocess.Popen([sys.executable, str(root/'scripts/case_workflow_preview.py'),
                             '--port', str(port), '--runtime', str(runtime)], cwd=root,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base + '/case-workflows', timeout=1).close()
                break
            except Exception:
                time.sleep(.1)
        with sqlite3.connect(runtime/'fixture.db') as conn:
            # Bind the current output explicitly so the old copied input stays a separate file.
            conn.execute('UPDATE case_manager_folder_bindings SET subdirs_json=?',
                         (json.dumps({'ai_answer':'stella办案工作成果'}),))
            conn.executemany('INSERT INTO case_manager_parties(case_id,name,role,party_group,sort_order,id) VALUES(?,?,?,?,?,?)',
                             [(1, '甲', '原告', 'client', 0, 1), (1, '乙', '被告', 'other', 1, 2)])
        case = runtime/'匿名材料'
        copied_input = f'#Stella办案成果/{"a" * 32}/inputs/0.pdf'
        source_prefixes = {
            '原告起诉状.pdf': '',
            '被告答辩状.pdf': '付款情况表记载，',
            copied_input: '答辩人的付款情况表载明',
        }
        (case/copied_input).parent.mkdir(parents=True)
        for name in source_prefixes:
            shutil.copyfile(case/'02_付款凭证.pdf', case/name)
        independent = '同日交付记录.txt'
        (case/independent).write_text('2026年1月1日，甲公司向乙公司交付货物。', encoding='utf-8')
        facts = {
            '分期一.txt': ('2026/1/1', '附表记载申请人于2026/1/1支付首款12000.50元至乙公司账户DEMO0001。', '履行付款'),
            '分期二.txt': ('2026 年 1 月 1 日', '附表记载申请人于2026 年 1 月 1 日支付服务费5000元至Demo Bank（分行）账户DEMO0002。', '履行付款'),
            '分期三.txt': ('2026-01-01', '附表记载申请人于2026-01-01支付首款7200元至乙公司账户DEMO0003。', '履行付款'),
            '计息.txt': ('2026年1月1日', '仲裁请求载明以首款12000.50元为本金，自2026年1月1日支付之日起计算资金占用利息。', '履行付款'),
            '期限.txt': ('2026/1/1', '申请人主张2026/1/1尚未付款，双方约定2026/1/10前支付尾款，但利息除外。'
                       '双方在合同编号2026-01-01-02的补充协议中约定，在交接清单经双方授权代表签字确认后办理尾款结算，'
                       '申请人对该交接条件是否已经成就仍有异议。', '合同订立'),
            '按月.txt': ('2026年1月', '2026年1月，工程进场。', '其他'),
            '按年.txt': ('2026年', '2026年，工程竣工。', '其他'),
            '相对日期.txt': ('次日', '次日收到货物。', '其他'),
            '另一相对日期.txt': ('次日', '通知后收回盖章文件。', '其他'),
            '日期范围.txt': ('2026/1/1至2026/1/31', '进行第一轮检查。', '其他'),
            '月份范围.txt': ('2026年1月至2026年1月', '进行第二轮检查。', '其他'),
        }
        for name, (_, description, _) in facts.items():
            (case/name).write_text(description, encoding='utf-8')
        task = request(base + '/api/case-workflows/cases/1/tasks',
                       {'kind': 'timeline', 'paths': [*source_prefixes, independent, *facts]})
        task_url = base + '/api/case-workflows/cases/1/tasks/' + task['id']
        for _ in range(200):
            task = request(task_url)
            if task['status'] not in ('queued', 'running'):
                break
            time.sleep(.05)
        assert task['status'] == 'completed', task
        path = case/'stella办案工作成果'/'过程文件'/task['id']/'task.json'
        saved = json.loads(path.read_text())
        assert len(saved['timeline_events']) == 4 + len(facts)
        # Model an existing task that analyzed a copied input and used different
        # source attributions for the same fact. Keep a separate same-day event.
        saved['timeline_conflicts'] = []
        saved['timeline_issues'] = []
        for row in saved['timeline_events']:
            source_path = row['evidence'][0]['path']
            if source_path == independent:
                continue
            if source_path in facts:
                date, description, category = facts[source_path]
                row.update(date_text=date, description=description, category=category)
                row['original'].update(date_text=date, description=description)
                continue
            # The PDF fixture extracts spaces between year digits; the date
            # remains the exact substring from each cited passage.
            row['date_text'] = '2 0 2 6 年1 月1 日'
            row['original']['date_text'] = row['date_text']
            row['description'] = source_prefixes[source_path] + row['description']
            row['original']['description'] = row['description']
        path.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
        projected = request(task_url)
        assert len(projected['timeline_duplicate_groups']) == 1, projected
        assert len(projected['timeline_duplicate_groups'][0]) == 3

        with sync_playwright() as play:
            webkit = os.environ.get('STELLA_TEST_WEBKIT') == '1'
            engine = play.webkit if webkit else play.chromium
            browser = engine.launch(headless=True, executable_path=os.getenv('STELLA_TEST_WEBKIT_PATH' if webkit else 'STELLA_TEST_CHROMIUM'))
            page = browser.new_page(viewport={'width': 1440, 'height': 900}, reduced_motion='reduce')
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(base + '/case-workflows?case_id=1&restored=1')
            page.locator('.timeline-entry').first.wait_for(timeout=30000)
            assert page.locator('[data-timeline-node]').count() == page.locator('[data-mini-target]').count() == 6
            assert set(page.locator('.timeline-date').all_text_contents()) == {
                '2026年1月1日', '2026年1月', '2026年', '日期不确定', '2026/1/1至2026/1/31', '2026年1月至2026年1月',
            }
            unknown = page.locator('[data-timeline-node="unknown"]')
            assert unknown.locator('.timeline-fact').count() == 2
            assert all('次日' in text for text in unknown.locator('[data-time-event]').all_text_contents())
            group = page.locator('.timeline-fact').filter(has=page.get_by_text('查看 3 条材料记载'))
            assert group.count() == 1
            assert group.locator('.timeline-card-lane').inner_text() == '多方材料'
            group.get_by_text('查看 3 条材料记载').click()
            assert group.locator('[data-time-source]').count() == 4
            for source_path in source_prefixes:
                peer = group.locator('.timeline-comparison-peer').filter(has_text=source_path)
                with page.expect_response('**/material-preview?*') as preview_response:
                    peer.get_by_role('button', name='查看原文').click()
                assert preview_response.value.ok, source_path
                page.locator('#preview[open]').wait_for()
                assert page.locator('#previewPath').inner_text() == source_path
                page.locator('#closePreview').click()
            copied_peer = group.locator('.timeline-comparison-peer').filter(has_text=copied_input)
            copied_event_id = copied_peer.get_by_role('button', name='复核此记录').get_attribute('data-group-review')
            copied_peer.get_by_role('button', name='复核此记录').click()
            page.locator('.timeline-editor:not([hidden])').wait_for()
            assert page.locator('.timeline-editor').get_attribute('data-review-id') == copied_event_id
            page.locator('#closeTimelineReview').click()

            group.get_by_text('查看 3 条材料记载').click()
            copied_peer.locator('[data-material-event]').click()
            assert page.locator('#timelinePartyPath').inner_text() == copied_input
            page.locator('[data-material-party="我方"]').click()
            page.wait_for_function("document.getElementById('toast').textContent.includes('标为')")
            updated = request(task_url)
            original_parties = {row['path']:row['party'] for row in projected['sources']}
            assert {row['path']:row['party'] for row in updated['sources']} == {**original_parties, copied_input:'我方'}
            assert updated['timeline_duplicate_groups'] == projected['timeline_duplicate_groups']

            group.locator('[data-delete-event]').click()
            group.wait_for(state='hidden')
            after = request(task_url)
            assert sum(row['review_status'] == 'excluded' for row in after['timeline_events']) == 3
            remaining = [row for row in after['timeline_events'] if row['review_status'] != 'excluded']
            assert {row['evidence'][0]['path'] for row in remaining} == {independent, *facts}

            page.locator('#refresh').click()
            page.locator('[data-time-category="履行付款"]').click()
            page.locator('#refresh').click()
            node = page.locator('[data-timeline-node]')
            assert node.count() == node.locator('.timeline-entry').count() == 1
            assert node.locator('.timeline-fact').count() == 4
            assert sorted(node.locator('h4').all_text_contents()) == sorted([
                '仲裁请求', '附表记载 · 申请人付至乙公司', '附表记载 · 申请人付至Demo Bank（分行）',
            ])
            assert node.locator('.timeline-source-link:visible').count() == 4
            regular_height = node.bounding_box()['height']
            selected = node.locator('.timeline-fact').filter(has_text='服务费')
            selected.locator('[data-time-select]').check()
            switch = page.get_by_role('button', name='极简模式')
            switch.focus()
            page.keyboard.press('Space')
            assert switch.get_attribute('aria-pressed') == 'true'
            assert selected.locator('[data-time-select]').is_checked()
            assert node.locator('.timeline-source-link,.timeline-event-file,.timeline-card-lane').count() == 0
            assert page.locator('.timeline-legend,.timeline-review-reference').count() == 0
            compact_height = node.bounding_box()['height']
            assert compact_height < regular_height * .75, (compact_height, regular_height)
            assert 'DEMO000' not in node.inner_text() and '附表记载' in node.inner_text()
            assert '首款 12,000.50元' in node.inner_text() and '服务费 5,000元' in node.inner_text()
            assert '首款 7,200元' in node.inner_text()
            assert '仲裁请求以首款12,000.50元为本金' in node.inner_text()
            selected.locator('[data-time-event]').click()
            assert page.locator('.timeline-editor').get_by_label('事件内容', exact=True).input_value() == facts['分期二.txt'][1]
            page.locator('[data-time-field=review_note]').fill('金额待核')
            switch.click()
            selected.locator('[data-time-event]').click()
            assert page.locator('[data-time-field=review_note]').input_value() == '金额待核'
            assert page.locator('.timeline-review-reference [data-time-source]').is_visible()
            page.locator('#restoreTimeline').click()
            page.wait_for_function("!document.querySelector('#timelineUnsaved') || document.querySelector('#timelineUnsaved').hidden")
            switch.click()
            page.reload()
            page.locator('.timeline-compact').wait_for()
            assert switch.get_attribute('aria-pressed') == 'true'
            assert '申请人主张当日尚未付款，双方约定2026/1/10前支付尾款，但利息除外' in page.locator('.timeline-list').inner_text()
            page.set_viewport_size({'width': 390, 'height': 740})
            page.emulate_media(color_scheme='dark')
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            assert page.locator('.timeline-date:visible').count() == 6
            preview = page.locator('.timeline-event-description.is-preview').filter(has_text='合同编号2026-01-01-02')
            assert preview.evaluate('(el) => el.scrollHeight > el.clientHeight && el.clientHeight <= 2 * parseFloat(getComputedStyle(el).lineHeight)')
            preview.click()
            assert page.locator('#timelineReviewDescription').input_value() == facts['期限.txt'][1]
            page.locator('#closeTimelineReview').click()
            switch.click()
            assert page.locator('.timeline-source-link:visible').count() == len(remaining)
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            installment = page.locator('.timeline-fact').filter(has_text='首款 7,200元')
            with page.expect_response(lambda resp: resp.request.method == 'PUT' and resp.url.endswith('/timeline')):
                installment.locator('[data-delete-event]').click()
            installment.wait_for(state='hidden')
            previous = {row['id']: row['review_status'] for row in after['timeline_events']}
            changed = [row for row in request(task_url)['timeline_events'] if row['review_status'] != previous[row['id']]]
            assert [(row['evidence'][0]['path'], row['review_status']) for row in changed] == [('分期三.txt', 'excluded')]
            page.locator('#refresh').click()
            page.locator('[data-time-filter="excluded"]').click()
            page.locator('#refresh').click()
            with page.expect_response(lambda resp: resp.request.method == 'PUT' and resp.url.endswith('/timeline')):
                page.locator('.timeline-fact').filter(has_text='分期三.txt').locator('[data-restore-event]').click()
            assert {row['id']:row['review_status'] for row in request(task_url)['timeline_events']} == previous
            assert not errors, errors
            print(f'Timeline browser check passed. Four filtered facts share one node: {regular_height:.0f}px detailed, {compact_height:.0f}px compact.')
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
