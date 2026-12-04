"""Isolated browser checks for the filing page's court login entry and status."""
import json
import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
COURT = '/api/case-manager/court-online'


def run():
    state = {'active': False, 'status_error': False, 'login_error': False, 'in_progress': False, 'calls': []}

    def route(request):
        path = urlparse(request.request.url).path
        if path.startswith('/api/'):
            state['calls'].append((request.request.method, path))
            status = 200
            if path == COURT + '/status':
                status = 503 if state['status_error'] else 200
                data = {'session_active': state['active'], 'login_in_progress': state['in_progress']}
            elif path == COURT + '/login':
                status = 503 if state['login_error'] else 200
                state['in_progress'] = not state['login_error']
                data = {'detail': '示例登录失败'} if state['login_error'] else {'message': '正在登录'}
            elif path == COURT + '/browser/reveal':
                data = {'ok': True}
            elif path.endswith('/jobs/latest'):
                data = {'job': None}
            elif path.endswith('/jobs'):
                data = {'jobs': []}
            else:
                data = {}
            request.fulfill(status=status, content_type='application/json', body=json.dumps(data, ensure_ascii=False))
            return
        asset = ROOT / 'frontend' / ('automation-filing.html' if path == '/' else
                                    (path[len('/static/'):] if path.startswith('/static/') else path.lstrip('/')))
        if asset.is_file():
            request.fulfill(path=str(asset))
        else:
            request.fulfill(status=404, body='')

    with sync_playwright() as playwright:
        executable = os.environ.get('STELLA_TEST_CHROMIUM')
        browser = playwright.chromium.launch(headless=True, **({'executable_path': executable} if executable else {}))
        page = browser.new_page(viewport={'width': 1440, 'height': 900})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('http://filing.test/**', route)
        page.goto('http://filing.test/')
        page.wait_for_function("document.querySelector('#courtStatus').textContent.includes('未')")
        assert page.locator('#courtLoginBtn').is_visible()
        page.locator('#courtLoginBtn').click()
        page.wait_for_function("document.querySelector('#courtLoginFloat') !== null")
        assert ('POST', COURT + '/login') in state['calls']
        state['active'] = True
        state['in_progress'] = False
        page.wait_for_function("document.querySelector('#courtStatus').textContent.includes('已登录')", timeout=10000)
        page.wait_for_timeout(2000)
        with page.expect_response(lambda response: urlparse(response.url).path == COURT + '/browser/reveal'):
            page.locator('#courtLoginBtn').click()
        assert ('POST', COURT + '/browser/reveal') in state['calls']
        state['status_error'] = True
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        page.wait_for_function("document.querySelector('#courtStatus').textContent.includes('未知')")
        state['status_error'] = False
        state['active'] = False
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        page.wait_for_function("document.querySelector('#courtStatus').textContent.includes('未')")
        state['login_error'] = True
        page.locator('#courtLoginBtn').click()
        page.wait_for_function("document.body.textContent.includes('示例登录失败')")
        assert not errors, errors
        browser.close()
    print('PASS: court login, session refresh, reveal and error handling')


if __name__ == '__main__':
    run()
