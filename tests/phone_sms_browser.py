"""Exercise the send-only page against an in-memory mock, with no real origin."""
from pathlib import Path
import asyncio
import json
import sys

from starlette.requests import Request

from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]/'frontend'
sys.path.insert(0, str(ROOT.parent))
from backend.phone_sms_gateway import SMSChannel


def main():
    channel = SMSChannel(None)
    pages = {}
    for path in ('phone-sms', 'phone-sms.js'):
        request = Request(dict(type='http', method='GET', scheme='https', path='/'+path,
                               query_string=b'', headers=[(b'host', b'sms.invalid')]))
        pages[path] = asyncio.run(channel.gateway(request, False))
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(headless=True)
        try:
            page=browser.new_page(viewport={'width':375,'height':780},is_mobile=True,has_touch=True)
            page.set_default_timeout(5000)
            calls=[]
            device={'workspace':'b'*32,'device':'c'*32}
            def handle(route):
                path=route.request.url.split('sms.invalid/')[-1]
                if path.startswith(('static/color-theme.js?', 'static/apex-design-tokens.css?')):
                    return route.fulfill(path=str(ROOT/path.split('/')[1].split('?')[0]))
                if path in pages:
                    response = pages[path]
                    return route.fulfill(status=response.status_code, body=response.body,
                                         headers=dict(response.headers))
                if path in ('phone-sms/status','phone-sms/pair','phone-sms/test'):
                    return route.fulfill(json=dict(device,test=True))
                if path=='phone-sms/preview':
                    return route.fulfill(json={'text':'模拟法院开庭通知，仅供测试。'})
                if path=='phone-sms/send':
                    body=json.loads(route.request.post_data)
                    calls.append(body)
                    if len(calls)==1:
                        return route.abort()
                    return route.fulfill(json=dict(device,id=body['id'],receipt='a'*32))
                route.abort()
            page.route('**/*',handle)
            page.goto('https://sms.invalid/phone-sms#temporary')
            assert page.evaluate("!!document.querySelector('link[rel=stylesheet]').sheet"), 'shared theme blocked'
            page.locator('#confirm').click()
            page.get_by_text('这台电脑已收到测试通知。').wait_for()
            assert '#' not in page.url
            page.locator('#pictures').set_input_files([dict(name=f'{i}.png',mimeType='image/png',buffer=b'mock') for i in range(2)])
            page.locator('#preview').click()
            page.locator('textarea').nth(1).wait_for()
            page.locator('textarea').first.fill('模拟法院开庭通知，验\u200B证码不可上传')
            page.get_by_text('确认并发送').first.click()
            page.get_by_text('不可包含验证码',exact=False).wait_for()
            assert not calls
            page.get_by_text('确认并发送').last.click()
            page.get_by_text('暂未连上电脑',exact=False).wait_for()
            page.get_by_text('待发 1 条',exact=True).wait_for()
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.reload()
            page.get_by_text('已送达电脑',exact=False).wait_for()
            assert len(calls)==2 and calls[0]==calls[1] and calls[1]['received_at']==''
            page.get_by_text('待发 0 条',exact=True).wait_for()
            print('手机投递页批量预览、验证码拦截、断网重开及回执通过')
        finally:
            browser.close()


if __name__=='__main__':
    main()
