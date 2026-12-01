"""Browser regression against a disposable anonymous case and real workflow routes."""
import copy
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
            conn.execute('CREATE TABLE case_manager_parties(case_id INTEGER,name TEXT,role TEXT,party_group TEXT,sort_order INTEGER,id INTEGER)')
            conn.executemany('INSERT INTO case_manager_parties VALUES(?,?,?,?,?,?)',
                             [(1, '甲', '原告', 'client', 0, 1), (1, '乙', '被告', 'other', 1, 2)])
        case = runtime/'匿名材料'
        for name in ('原告起诉状.pdf', '被告答辩状.pdf'):
            shutil.copyfile(case/'02_付款凭证.pdf', case/name)
        task = request(base + '/api/case-workflows/cases/1/tasks',
                       {'kind': 'timeline', 'paths': ['原告起诉状.pdf', '被告答辩状.pdf']})
        task_url = base + '/api/case-workflows/cases/1/tasks/' + task['id']
        for _ in range(200):
            task = request(task_url)
            if task['status'] not in ('queued', 'running'):
                break
            time.sleep(.05)
        assert task['status'] == 'completed', task
        path = case/'Stella办案成果'/task['id']/'task.json'
        saved = json.loads(path.read_text())
        assert len(saved['timeline_events']) == 2
        # The fixture model marks every pair as a conflict; use an agreed account
        # and add a separate same-day event to exercise the date index as well.
        saved['timeline_conflicts'] = []
        saved['timeline_issues'] = []
        for row in saved['timeline_events']:
            # The PDF fixture extracts spaces between year digits; the date
            # remains the exact substring from each cited passage.
            row['date_text'] = '2 0 2 6 年1 月1 日'
            row['original']['date_text'] = row['date_text']
        separate = copy.deepcopy(saved['timeline_events'][0])
        separate['id'] = 'independent_same_day'
        separate['description'] = '匿名材料记载当日的另一项独立事实'
        separate['original']['description'] = separate['description']
        separate['topic'] = '独立事项'
        saved['timeline_events'].append(separate)
        path.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
        projected = request(task_url)
        assert len(projected['timeline_duplicate_groups']) == 1, projected

        with sync_playwright() as play:
            browser = (play.webkit.launch(headless=True) if os.environ.get('STELLA_TEST_WEBKIT') == '1'
                       else play.chromium.launch(headless=True, channel='chrome'))
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(base + '/case-workflows?case_id=1')
            page.locator('.timeline-entry').first.wait_for(timeout=30000)
            page.wait_for_function("document.querySelectorAll('.timeline-entry').length === 2")
            assert page.locator('.timeline-mini [data-mini-target]').count() == 1
            group = page.locator('.timeline-entry').filter(has=page.get_by_text('查看 2 条材料记载'))
            assert group.count() == 1
            assert group.locator('.timeline-card-lane').inner_text() == '多方材料'
            group.get_by_text('查看 2 条材料记载').click()
            assert group.locator('[data-time-source]').count() == 3
            group.get_by_role('button', name='查看原文').last.click()
            page.locator('#preview[open]').wait_for()
            assert page.locator('#previewPath').inner_text() in ('原告起诉状.pdf', '被告答辩状.pdf')
            page.locator('#closePreview').click()
            group.get_by_role('button', name='复核此记录').last.click()
            page.locator('.timeline-editor:not([hidden])').wait_for()
            assert page.locator('.timeline-editor').get_attribute('data-review-id') in projected['timeline_duplicate_groups'][0]
            page.locator('#closeTimelineReview').click()

            group = page.locator('.timeline-entry').filter(has=page.get_by_text('查看 2 条材料记载'))
            group.locator('[data-delete-event]').click()
            page.wait_for_function("document.querySelectorAll('.timeline-entry').length === 1")
            after = request(task_url)
            assert sum(row['review_status'] == 'excluded' for row in after['timeline_events']) == 2
            assert sum(row['review_status'] != 'excluded' for row in after['timeline_events']) == 1
            assert not errors, errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
