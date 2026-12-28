"""Opt-in Settings and task composer integration against a fictional, offline catalog."""
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

FRONT = Path(__file__).resolve().parents[1] / 'frontend'
ORIGIN = 'http://127.0.0.1:17798'


def check(browser):
    context = browser.new_context(reduced_motion='reduce', service_workers='block')
    errors, unexpected = [], []
    defaults = {'workbuddy': {}, 'codex': {}}
    catalog = [
        dict(model='large', name='示例长文模型', efforts=['medium','high'], default='medium'),
        dict(model='short', name='示例快速模型', efforts=[], default=''),
    ]

    def handle(route):
        req = route.request
        if not req.url.startswith(ORIGIN + '/'):
            return route.abort()
        path = urlsplit(req.url).path
        if path == '/':
            return route.fulfill(content_type='text/html', body="""<!doctype html><meta charset="utf-8">
                <link rel="stylesheet" href="/static/apex-design-tokens.css">
                <link rel="stylesheet" href="/static/style.min.css">
                <link rel="stylesheet" href="/static/task-center-settings.css">
                <link rel="stylesheet" href="/static/task-model-settings.css">
                <div class="settings-modal" style="width:100%;max-width:640px;margin:auto">
                  <div data-settings-choices><div id="task-center-settings"><div id="panel"></div></div></div>
                </div>
                <script src="/static/ai-task-center.js"></script>
                <script src="/static/workbuddy-quick.js"></script>
                <script src="/static/automation-filing-menus.js"></script>
                <script src="/static/task-model-settings.js"></script>""")
        if path == '/workbuddy-manager':
            return route.fulfill(path=FRONT/'workbuddy-manager.html')
        if path.startswith('/static/'):
            asset = (FRONT / path[8:]).resolve()
            if FRONT in asset.parents and asset.is_file():
                return route.fulfill(path=asset)
            return route.abort()
        if path == '/api/ai-task-center':
            return route.fulfill(json=dict(workbuddy=True,codex=True,kimi=False,harness=False))
        if path.startswith('/api/'):
            _, _, agent, op = path.split('/', 3)
            if op == 'settings' and req.method == 'GET':
                return route.fulfill(json=dict(enabled=agent in defaults, registered=agent in defaults,
                    installed=agent in defaults, permissions={'create_todo':True}, task_handoff=True,
                    model_defaults=defaults.get(agent,{}), handoff_models=catalog, model_preview=catalog,
                    shortcuts=[dict(id='add_todo',title='记一条待办',subtitle='示例',group='日程',scopes=[])]))
            if op == 'check' and agent == 'codex' and req.url.endswith('?models_only=1'):
                return route.fulfill(json=dict(model_options=catalog, signed_in=True))
            if op == 'tasks/model-default' and req.headers.get('x-stella-tasks') == '1':
                data = req.post_data_json
                if data['model'] == 'large':
                    return route.fulfill(status=422, json={'detail':'模拟目录变更'})
                if data['model']:
                    defaults[agent][data['shortcut']] = data['model']
                else:
                    defaults[agent].pop(data['shortcut'],None)
                return route.fulfill(json={'model_defaults':defaults[agent]})
            if req.method != 'GET':
                unexpected.append((agent,op))
        return route.fulfill(json={'items':[]})

    context.route('**/*',handle)
    settings, manager = context.new_page(), context.new_page()
    for page in [settings,manager]:
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.set_default_timeout(5000)
    settings.goto(ORIGIN + '/')
    settings.evaluate("localStorage.setItem('stella.taskAgent','codex')")
    manager.goto(ORIGIN + '/workbuddy-manager')
    monitor = manager.locator('#cx-models')
    expect(monitor).to_contain_text('默认模型')

    def mount(agent):
        settings.evaluate("agent=>{ window.closePanel?.(); window.closePanel=StellaTaskModelSettings.mount(panel,agent) }",agent)

    def choose(label, text):
        settings.get_by_label(label,exact=True).click()
        settings.locator('.settings-choices [role=option]').filter(has_text=text).click()

    mount('codex')
    choose('通用模型','示例长文模型')
    choose('思考强度','高')
    expect(monitor).to_contain_text('示例长文模型')
    expect(monitor).to_contain_text('思考强度 · 高')
    manager.locator('#wb-grid [data-wb-start=add_todo]').click()
    manager.locator('#wb-request').fill('虚构待办')
    choose('专用模型','示例快速模型')
    expect(monitor).to_contain_text('示例快速模型')
    choose('专用模型','示例长文模型')
    expect(settings.locator('.tcp-models .tcp-error')).to_contain_text('模拟目录变更')
    expect(settings.get_by_label('专用模型', exact=True)).to_have_value('short')
    assert defaults['codex'] == {'add_todo':'short'}
    choose('专用模型','沿用通用模型')
    expect(monitor).to_contain_text('示例长文模型')
    expect(manager.locator('#wb-request')).to_have_value('虚构待办')
    assert not defaults['codex']
    manager.locator('#wb-filing-back').click()
    manager.locator('#wb-defaults').click()
    manager.locator('[data-default-model=add_todo]').click()
    manager.locator('#wb-grid .cx-option').filter(has_text='示例快速模型').click()
    expect(settings.get_by_label('专用模型',exact=True)).to_have_value('short')
    manager.locator('#wb-defaults').click()
    choose('专用模型','沿用通用模型')
    expect(monitor).to_contain_text('示例长文模型')
    settings.set_viewport_size(dict(width=360,height=760))
    settings.evaluate("document.body.classList.add('dark-mode')")
    mount('workbuddy')
    choose('从材料建案 · 通用模型','示例快速模型')
    choose('其他任务 · 通用模型','示例长文模型')
    expect(settings.get_by_label('自动化立案 · 通用模型',exact=True)).to_have_value('')
    assert settings.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    manager.locator('.ai-switch[data-agent=workbuddy]').click()
    expect(manager.locator('#wb-models')).to_contain_text('示例长文模型')
    choose('其他任务 · 通用模型','示例快速模型')
    expect(manager.locator('#wb-models')).to_contain_text('示例快速模型')
    mount('kimi')
    expect(settings.locator('.tcp-models')).to_contain_text('请先连接并授权 Kimi')
    assert not settings.locator('.tcp-models select').count()
    mount('codex')
    expect(settings.get_by_label('通用模型', exact=True)).to_have_value('large')
    expect(settings.get_by_label('思考强度', exact=True)).to_have_value('high')
    assert not unexpected, unexpected
    assert not errors, errors
    context.close()


if __name__ == '__main__':
    assert os.getenv('STELLA_RUN_BROWSER_TESTS') == '1'
    engine = os.getenv('WB_ENGINE','chromium')
    assert engine in ('chromium','webkit')
    executable = os.getenv('STELLA_TEST_BROWSER_PATH') if engine == 'webkit' else None
    if executable:
        assert Path(executable).resolve().name == 'pw_run.sh'
    with sync_playwright() as pw, getattr(pw,engine).launch(headless=True,executable_path=executable) as browser:
        check(browser)
    print(engine,'task model defaults and live composer updates passed')
