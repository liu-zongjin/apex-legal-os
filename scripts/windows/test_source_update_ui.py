"""Exercise the Windows browser source update interface with isolated fixtures."""
from pathlib import Path
import json
import os
from playwright.sync_api import sync_playwright

script = Path('frontend/apex-windows-updates.js').read_text(encoding='utf-8')
revision = 'a' * 40
with sync_playwright() as playwright:
    executable = os.environ.get('STELLA_TEST_BROWSER_EXECUTABLE')
    browser = playwright.chromium.launch(headless=True, **({'executable_path': executable} if executable else {}))
    page = browser.new_page()
    page.set_content('<div class="tab-bar-actions"></div>')
    page.evaluate('''revision => {
      window.updateCalls=[];
      window.StellaBrowserUpdates={source:true,browser:true,invoke: async (name, args) => {
        if(name==='check_stella_update') return {source:true,available:true,version:'源码 aaaaaaaa',build:revision};
        window.updateCalls.push({name,args});
      }};
    }''', revision)
    page.add_script_tag(content=script)
    page.get_by_role('button', name='更新至 源码 aaaaaaaa').click()
    assert page.get_by_role('dialog').get_by_text('完成后将重新打开', exact=False).is_visible()
    page.get_by_role('button', name='已保存，前往更新').click()
    page.wait_for_function("window.updateCalls.some(x => x.name === 'update_source')")
    calls = page.evaluate('window.updateCalls')
    assert next(call for call in calls if call['name'] == 'update_source')['args']['expectedRevision'] == revision
    failure = browser.new_page()
    failure.set_content('<div class="tab-bar-actions"></div>')
    failure.evaluate("""() => {
      window.StellaBrowserUpdates={source:true,browser:true,invoke:async () => { throw 'Stella 找不到 Git'; }};
      Object.defineProperty(navigator,'clipboard',{value:{
        writeText: async (value) => { window.copiedPrompt=value; }
      }});
    }""")
    failure.add_script_tag(content=script)
    failure.get_by_role('button', name='重试检查更新').wait_for()
    assert failure.get_by_role('dialog').count() == 0
    failure.get_by_role('button', name='重试检查更新').click()
    dialog = failure.get_by_role('dialog', name='暂时无法检查源码更新')
    assert dialog.get_by_text('Stella 找不到 Git').is_visible()
    dialog.get_by_role('button', name='复制更新指令').click()
    failure.wait_for_function("window.copiedPrompt?.includes('WINDOWS_SOURCE_DEPLOYMENT.md')")
    failure.evaluate("() => { navigator.clipboard.writeText=async()=>{throw Error('denied')}; }")
    dialog.get_by_role('button', name='已复制更新指令').click()
    box = dialog.get_by_role('textbox', name='AI 更新指令')
    assert 'WINDOWS_SOURCE_DEPLOYMENT.md' in box.input_value()
    assert 'stella-stable' in box.input_value()
    box.press('Escape')
    assert dialog.count() == 0

    browser_page = browser.new_page()
    requests = []
    browser_revision = 'b' * 40
    recovery = {'missing': False}
    def fake_service(route):
        request = route.request
        path = request.url.split('stella.invalid', 1)[-1]
        if path == '/':
            route.fulfill(status=200, content_type='text/html', body='<div class="tab-bar-actions"></div>')
        elif path == '/api/source-update/session':
            requests.append(('session', None))
            route.fulfill(status=200, content_type='application/json', body=json.dumps({'enabled': True, 'token': 'fixture-token'}))
        elif path == '/api/source-update/status':
            requests.append(('status', None))
            assert request.headers.get('x-stella-source-token') == 'fixture-token'
            if recovery['missing']:
                route.fulfill(status=200, json={'source': True, 'event': 'repair', 'repairRevision': revision})
                return
            route.fulfill(status=200, content_type='application/json', body=json.dumps({
                'source': True, 'available': True, 'version': '源码 bbbbbbbb', 'build': browser_revision}))
        elif path == '/api/source-update/repair':
            assert request.method == 'POST' and request.headers.get('x-stella-source-token') == 'fixture-token'
            requests.append(('repair', request.post_data_json))
            recovery['missing'] = False
            route.fulfill(status=200, json={'restored': revision})
        elif path == '/api/source-update/install':
            requests.append(('install', request.post_data_json))
            assert request.headers.get('x-stella-source-token') == 'fixture-token'
            route.fulfill(status=200, content_type='application/json', body='{"started":true}')
        else:
            route.fulfill(status=404, body='missing')
    browser_page.route('**/*', fake_service)
    browser_page.goto('http://stella.invalid/')
    browser_page.evaluate("() => { window.StellaPlatformReady=Promise.resolve({platform:'windows',source_revision:'" + 'a' * 40 + "'}); }")
    browser_page.add_script_tag(content=script)
    browser_page.get_by_role('button', name='更新至 源码 bbbbbbbb').click()
    browser_dialog = browser_page.get_by_role('dialog', name='Stella 源码 bbbbbbbb 已可用')
    browser_dialog.wait_for()
    assert browser_dialog.get_by_text('完成后将重新打开', exact=False).is_visible()
    assert browser_dialog.get_by_text('删除后不能再用于回退', exact=False).is_visible()
    assert browser_dialog.get_by_role('button', name='查看更新记录').is_visible()
    browser_dialog.get_by_role('button', name='已保存，前往更新').click()
    browser_page.wait_for_function("document.querySelector('#stella-windows-update-dialog')?.textContent.includes('更新已开始')")
    assert ('install', {'expectedRevision': browser_revision}) in requests
    status_count = sum(1 for kind, _ in requests if kind == 'status')
    browser_page.goto('http://stella.invalid/')
    browser_page.evaluate("() => { window.StellaPlatformReady=Promise.resolve({platform:'windows',source_revision:'" + 'a' * 40 + "'}); }")
    browser_page.add_script_tag(content=script)
    browser_page.get_by_role('button', name='更新至 源码 bbbbbbbb').wait_for()
    browser_page.wait_for_timeout(3500)
    assert sum(1 for kind, _ in requests if kind == 'status') == status_count

    # The last available update can be cached. A manual check must still
    # validate the current checkout before offering to start the updater.
    requests.clear()
    recovery['missing'] = True
    browser_page.get_by_role('button', name='更新至 源码 bbbbbbbb').click()
    repair_dialog = browser_page.get_by_role('dialog', name='源码目录缺少 Git 仓库信息')
    repair_dialog.get_by_role('button', name='稍后').click()
    assert requests == [('status', None)]
    browser_page.goto('http://stella.invalid/')
    browser_page.evaluate("() => { window.StellaPlatformReady=Promise.resolve({platform:'windows'}); }")
    browser_page.add_script_tag(content=script)
    browser_page.get_by_role('button', name='核对并修复版本记录').wait_for()
    assert browser_page.get_by_role('dialog').count() == 0
    assert all(kind in ('session', 'status') for kind, _ in requests)
    browser_page.get_by_role('button', name='核对并修复版本记录').click()
    repair_dialog.get_by_role('button', name='核对并修复').click()
    browser_dialog.wait_for()
    assert requests[-2:] == [('repair', {'expectedRevision': revision}), ('status', None)]
    assert all(kind != 'install' for kind, _ in requests)

    narrow = browser.new_page(viewport={'width': 320, 'height': 640})
    narrow.set_content('<div class="tab-bar-actions"></div>')
    narrow.add_style_tag(content=Path('frontend/apex-system-messages.css').read_text(encoding='utf-8'))
    narrow.evaluate("""revision => {
      window.StellaBrowserUpdates={source:true,browser:true,invoke:async name => name==='check_stella_update'
        ? {source:true,available:true,version:'源码 aaaaaaaa',build:revision} : {}};
    }""", revision)
    narrow.add_script_tag(content=script)
    narrow.get_by_role('button', name='更新至 源码 aaaaaaaa').click()
    bounds = narrow.get_by_role('dialog').evaluate("""dialog => ({
      panel: dialog.getBoundingClientRect().toJSON(),
      buttons: [...dialog.querySelectorAll('.stella-messages-tools button')]
        .map(button => button.getBoundingClientRect().toJSON())
    })""")
    assert len(bounds['buttons']) == 4
    assert all(button['left'] >= bounds['panel']['left'] and button['right'] <= bounds['panel']['right']
               and button['top'] >= bounds['panel']['top'] and button['bottom'] <= bounds['panel']['bottom']
               for button in bounds['buttons']), bounds
    browser.close()
print('Source update user interface: OK')
