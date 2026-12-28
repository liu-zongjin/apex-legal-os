"""Opt-in sidebar checks on the anonymous local task fixture. Never dispatch a task."""
import os
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from tests import workbuddy_tasks_ui as ui
from tests.test_codex_tasks import Server


def exercise_settings(page, engine, origin, el, errors):
    # A second same-origin page exercises browser storage events in both directions.
    panel = page.context.new_page()
    panel.set_default_timeout(6000)
    panel.set_viewport_size({'width':800,'height':650})
    panel.on('pageerror',lambda error:errors.append(str(error)))
    panel.route('**/*',lambda r:r.continue_() if r.request.url.startswith(origin+'/') else r.abort())
    panel.route(origin+'/pins-settings',lambda r:r.fulfill(content_type='text/html',body="""<!doctype html>
        <meta charset="utf-8">
        <link rel="stylesheet" href="/static/apex-design-tokens.css">
        <link rel="stylesheet" href="/static/style.min.css">
        <link rel="stylesheet" href="/static/color-theme.css">
        <link rel="stylesheet" href="/static/settings-accordion.css">
        <link rel="stylesheet" href="/static/workbuddy-settings.css">
        <link rel="stylesheet" href="/static/apex-reorder.css">
        <link rel="stylesheet" href="/static/task-center-settings.css">
        <link rel="stylesheet" href="/static/task-pin-settings.css">
        <script defer src="/static/ai-task-center.js"></script>
        <script defer src="/static/apex-reorder.js"></script>
        <script defer src="/static/workbuddy-quick.js"></script>
        <script defer src="/static/task-workspace-pins.js"></script>
        <script defer src="/static/task-pin-settings.js"></script>
        <main class="settings-modal"><div id="task-center-settings"></div></main>"""))
    panel.goto(origin+'/pins-settings')
    get=panel.locator
    order=get('#wb-pin-order > div')
    options=get('#wb-pin-options button')
    def mount(agent):
        panel.evaluate("""agent=>{
            window.dispose?.();
            window.dispose=StellaTaskPinSettings.mount(document.querySelector('#task-center-settings'),agent);
        }""",agent)
        get('#wb-pins-shared').wait_for()
    def capture(name):
        if os.getenv('STELLA_UI_CAPTURE'):
            panel.screenshot(path=str(Path(os.environ['STELLA_UI_CAPTURE'])/f'pins-{engine}-panel-{name}.png'))
    try:
        mount('workbuddy')
        expect(order).to_have_count(0)
        options.filter(has_text='工作日晨报').click()
        options.filter(has_text='案件时间轴').click()
        get('#wb-pins-shared').click()
        expect(el('[data-workspace-action]')).to_have_count(2)
        mount('codex')
        expect(order).to_have_text(['案件时间轴'])
        expect(options.filter(has_text='工作日晨报')).to_have_count(0)
        get('#wb-pin-search').fill('起草文书')
        options.click()
        get('#wb-pin-search').clear()
        get('#wb-pin-order .apex-reorder-grip').last.press('Home')
        expect(el('[data-workspace-action]')).to_have_text(['工作日晨报','继续起草','案件时间轴'])
        capture('shared')
        # Exercise the other two local preference keys without checking real installations.
        for agent in ('kimi','harness'):
            panel.route(origin+'/api/'+agent+'/settings',lambda r:r.fulfill(json={'shortcuts':[]}))
            mount(agent)
            expect(order).to_have_text(['起草文书','案件时间轴'])
            get('#wb-pins-shared').click()
            expect(order).to_have_text(['起草文书'])
            options.filter(has_text='案件研究').click()
            assert panel.evaluate("agent=>JSON.parse(localStorage.getItem('stella.workspacePins.'+agent))",agent)==['pleadings','case_research']
            get('#wb-pins-shared').click()
        mount('codex')
        el('#wb-search').fill('今日安排')
        el('[data-pin-action=today]').click()
        expect(order).to_have_text(['起草文书','案件时间轴','今日安排'])
        get('#wb-pins-shared').click()
        expect(order).to_have_count(5)
        expect(el('[data-workspace-action]')).to_have_text(['工作日晨报','案件时间轴'])
        get('#wb-pins-shared').click()
        expect(order).to_have_text(['起草文书','案件时间轴','今日安排'])
        mount('workbuddy')
        expect(order).to_have_count(4)
        el('#wb-search').clear()
        el('#wb-categories [data-group="常用"]').click()
        get('[data-pins-view=cards]').click()
        expect(order).to_have_count(6)
        expect(options.first).to_be_disabled()
        order.last.locator('.wb-pin-minus').click()
        options.filter(has_text='案件时间轴').click()
        get('#wb-pin-order .apex-reorder-grip').last.press('Home')
        expect(el('#wb-grid [data-wb-start]').first).to_have_attribute('data-wb-start','timeline')
        expect(el('[data-workspace-action]')).to_have_count(4)
        panel.evaluate("[document.body,document.documentElement].forEach(e=>e.classList.add('dark-mode'))")
        capture('cards')
        panel.set_viewport_size({'width':350,'height':670})
        assert get('.tcp-pins').evaluate("e=>e.scrollWidth<=e.clientWidth+1")
        assert get('#wb-pin-order').evaluate("e=>e.scrollWidth<=e.clientWidth+1")
        capture('small')
        get('#wb-pins-reset').click()
        expect(el('#wb-grid [data-wb-start]').first).to_have_attribute('data-wb-start','create_case')
        assert page.evaluate("localStorage.getItem('stella.taskPins.workbuddy')") is None
        get('[data-pins-view=sidebar]').click()
        get('#wb-pins-reset').click()
        expect(el('[data-workspace-action]')).to_have_count(1)
        expect(el('#wb-pleadings')).to_be_visible()
    finally:
        panel.close()


def exercise(engine, fixture, origin, launcher):
    assert engine in ('chromium', 'webkit')
    exe = os.getenv('STELLA_TEST_BROWSER_PATH') if engine=='webkit' else None
    if exe:
        assert Path(exe).resolve().name == 'pw_run.sh'
    with sync_playwright() as p:
        browser = getattr(p,engine).launch(headless=True,executable_path=exe)
        context=browser.new_context(viewport={'width':1440,'height':900},reduced_motion='reduce')
        page=context.new_page()
        errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.route('**/*',lambda r:r.continue_() if r.request.url.startswith(origin+'/') else r.abort())
        page.set_default_timeout(6000)
        page.goto(origin+'/')
        el=page.frame_locator('iframe.workbuddy-frame').locator

        def shot(label):
            if os.getenv('STELLA_UI_CAPTURE'):
                page.screenshot(path=str(Path(os.environ['STELLA_UI_CAPTURE'])/f'pins-{engine}-{label}.png'))

        def pinned():
            return el('[data-workspace-action]').evaluate_all('items=>items.map(b=>b.dataset.workspaceAction)')

        def quick():
            return el('#wb-grid [data-wb-start]').evaluate_all('items=>items.map(b=>b.dataset.wbStart)')

        def select(key):
            el(f'[data-workspace-action="{key}"]').click()

        def pin(key):
            el(f'[data-pin-action="{key}"]').click()

        rows = el('#wb-pin-order > div')
        grips = el('#wb-pin-order .apex-reorder-grip')

        def drag(start, end, by_label=False):
            handle = rows.nth(start).locator('span') if by_label else grips.nth(start)
            handle.hover()
            target = rows.nth(end).bounding_box()
            page.mouse.down()
            page.mouse.move(handle.bounding_box()['x']+8, target['y']+target['height']/2, steps=6)

        def fits():
            assert el('body').evaluate('()=>document.documentElement.scrollWidth<=innerWidth+1')
            assert el('.wb-nav-main').evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            assert el('.wb-nav-help').evaluate("e=>e.scrollWidth<=e.clientWidth+1")

        history = el('.wb-nav-main a[href="#workbuddy-activity-title"]')
        home = el('.wb-nav-main a[href="#wb-quick-title"]')
        try:
            el('#wb-pleadings').wait_for()
            el('#wb-request').wait_for()
            assert pinned()==['pleadings']
            assert el('.wb-nav-help a[href="#wb-phone-title"]').is_visible()
            assert history.bounding_box()['y'] < el('#wb-pleadings').bounding_box()['y']
            defaults=quick()
            before=history.bounding_box()
            pin('create_case')
            pin('add_todo')
            assert quick()==defaults and not page.evaluate("localStorage.getItem('stella.taskPins.workbuddy')")
            assert pinned()==['pleadings','create_case','add_todo']
            assert before==history.bounding_box()
            assert el('#wb-request').input_value()==''
            el('#wb-manage-pins').click()
            el('#wb-pin-search').fill('时间轴')
            el('#wb-pin-options button').click()
            el('#wb-pin-search').fill('')
            assert not el('#wb-pin-order .wb-pin-up, #wb-pin-order .wb-pin-down').count()
            labels = rows.all_text_contents()
            assert len(labels)==4 and grips.count()==4
            shot('editor')
            target = rows.first.bounding_box()
            drag(3,0,by_label=True)
            # The other rows have made room before release. Escape rolls back only this drag.
            el('#wb-pin-order .apex-reorder-active').wait_for()
            rows.first.evaluate('e => new Promise(resolve=>requestAnimationFrame(()=>resolve()))')
            assert rows.first.bounding_box()['y'] > target['y'] + target['height']/2
            assert abs(rows.last.bounding_box()['y']-target['y']) < 2
            shot('drag')
            page.keyboard.press('Escape')
            page.mouse.up()
            assert el('#wb-pin-editor').is_visible() and rows.all_text_contents()==labels
            assert abs(rows.first.bounding_box()['y']-target['y']) < 2
            drag(3,0)
            page.mouse.up()
            assert rows.all_text_contents()==[labels[-1],*labels[:-1]]
            grips.first.press('End')
            expect(grips.last).to_be_focused()
            page.keyboard.press('ArrowUp')
            assert rows.all_text_contents()==[labels[0],labels[1],labels[3],labels[2]]
            rows.nth(2).locator('.wb-pin-minus').click()
            assert rows.all_text_contents()==labels[:3]
            page.keyboard.press('Escape')
            assert pinned()==['pleadings','create_case','add_todo']
            el('#wb-manage-pins').click()
            el('#wb-pin-search').fill('时间轴')
            el('#wb-pin-options button').click()
            drag(3,2)
            page.mouse.up()
            assert pinned()==['pleadings','create_case','add_todo']
            assert el('#wb-pin-search').input_value()=='时间轴'
            el('#wb-pins-save').click()
            page.reload()
            el('#wb-pleadings').wait_for()
            assert pinned()==['pleadings','create_case','timeline','add_todo']
            assert quick()==defaults
            shot('home')
            history.click()
            el('#workbuddy-activity-title').wait_for()
            shot('history')
            select('pleadings')
            el('.pl-heading').wait_for()
            el('#wb-request').fill('写一份民事答辩状')
            select('add_todo')
            el('#wb-ask').filter(has_text='记一条待办').wait_for()
            assert el('#wb-request').input_value()==''
            assert el('#wb-pleadings').inner_text()=='继续起草'
            assert el('[data-workspace-action="add_todo"][aria-current]').is_visible()
            el('#wb-request').fill('提醒核对材料')
            select('timeline')
            el('#wb-draft-choice').get_by_text('保留当前草稿').click()
            assert el('#wb-request').input_value()=='提醒核对材料'
            select('timeline')
            el('#wb-draft-choice').get_by_text('替换草稿').click()
            assert el('[data-workspace-action="timeline"][aria-current]').is_visible()
            select('pleadings')
            el('[data-goal="defence"] input:checked').wait_for()
            assert el('#wb-request').input_value()=='写一份民事答辩状'
            home.click()
            el('#wb-search').fill('今日安排')
            pin('today')
            select('today')
            el('#wb-preview').wait_for()
            assert el('[data-workspace-action="today"][aria-current]').is_visible()
            home.click()
            assert el('#wb-preview').is_hidden()
            el('#wb-search').fill('')
            el('#wb-categories [data-group="全部"]').click()
            for key in quick():
                if key not in pinned():
                    pin(key)
            assert len(pinned())==len(quick())>10
            # A long grid scrolls the page. The sticky navigation keeps history
            # above the pinned list even after reaching the last shortcut.
            assert 0 <= history.bounding_box()['y'] <= before['y']
            history.evaluate('e=>e.ownerDocument.defaultView.scrollTo(0,0)')
            assert history.bounding_box()['y']==before['y']
            assert el('#wb-pinned').evaluate("e=>e.scrollHeight>e.clientHeight")
            history.click()
            el('#workbuddy-activity-title').wait_for()
            assert history.get_attribute('aria-current')=='page'
            home.click()
            el('#wb-categories [data-group="常用"]').click()
            page.emulate_media(color_scheme='dark')
            el('body').evaluate("e=>[e,e.parentElement].forEach(n=>n.classList.add('dark-mode'))")
            shot('dark')
            el('#wb-manage-pins').click()
            shot('edit-dark')
            first = rows.first.text_content()
            box = el('#wb-pin-order').bounding_box()
            grips.first.hover()
            page.mouse.down()
            page.mouse.move(box['x']+18, box['y']+box['height']-4, steps=6)
            el('#wb-pin-order').evaluate("""e => new Promise((resolve,reject)=>{
                let frames=180;
                function check(){
                    if (e.scrollTop + e.clientHeight >= e.scrollHeight-1) return resolve();
                    if (!--frames) return reject(new Error('Drag did not scroll to the end'));
                    requestAnimationFrame(check);
                }
                check();
            })""")
            page.mouse.up()
            assert rows.last.text_content()==first
            el('#wb-pins-cancel').click()
            el('body').evaluate("e=>[e,e.parentElement].forEach(n=>n.classList.remove('dark-mode'))")
            page.emulate_media(color_scheme='light')
            for width in (1440,1024,900,850,768,610,390,320):
                page.set_viewport_size({'width':width,'height':800})
                fits()
                if width in (1024,390):
                    shot(str(width))
                el('#wb-manage-pins').click()
                assert el('#wb-pin-editor').evaluate("d=>d.scrollWidth<=d.clientWidth+1")
                assert el('#wb-pin-order').evaluate("e=>e.scrollWidth<=e.clientWidth+1")
                if width==390:
                    shot('edit-small')
                    if engine=='chromium':
                        touch = page.context.new_cdp_session(page)
                        touch.send('Emulation.setTouchEmulationEnabled', {'enabled':True})
                        first = rows.first.text_content()
                        box = grips.first.bounding_box()
                        x, y = box['x']+box['width']/2, box['y']+box['height']/2
                        for dy in (0,10,25,48,70,84):
                            touch.send('Input.dispatchTouchEvent', {
                                'type':'touchStart' if dy==0 else 'touchMove',
                                'touchPoints':[{'x':x,'y':y+dy}]})
                        touch.send('Input.dispatchTouchEvent', {'type':'touchEnd','touchPoints':[]})
                        expect(rows.nth(2)).to_have_text(first)
                        touch.send('Emulation.setTouchEmulationEnabled', {'enabled':False})
                        touch.detach()
                el('#wb-pins-reset').click()
                el('#wb-pins-cancel').click()
            el('#wb-manage-pins').click()
            el('#wb-pins-reset').click()
            el('#wb-pins-save').click()
            assert pinned()==['pleadings']
            el('#wb-search').fill('起草文书')
            pin('pleadings')
            assert not pinned()
            assert el('#wb-pinned').is_hidden()
            assert el('.wb-nav-main').evaluate("""main => {
                const history = main.querySelector('a[href="#workbuddy-activity-title"]');
                return main.getBoundingClientRect().bottom <= history.getBoundingClientRect().bottom + 1;
            }""")
            el('.wb-nav-main').get_by_role('button',name='编辑工作区').click()
            el('#wb-pin-search').fill('起草文书')
            el('#wb-pin-options button').click()
            el('#wb-pins-save').click()
            assert pinned()==['pleadings']
            pin('pleadings')
            el('[data-wb-start="pleadings"]').click()
            el('[data-goal="defence"] input:checked').wait_for()
            home.click()
            el('#wb-grid').wait_for()
            assert el('#wb-request').input_value()==''
            # The same editor must keep a separate order for Codex.
            with patch('backend.codex_tasks.executable', return_value='fixture'), \
                 patch('backend.codex_tasks.AppServer', return_value=Server()), \
                 patch('backend.codex_history.launch'), patch('backend.codex_history.register'):
                grant = fixture.client.put('/api/codex/settings',json={},headers=fixture.headers)
                assert grant.status_code==200, grant.text
                page.set_viewport_size({'width':1440,'height':900})
                page.evaluate("""localStorage.setItem('stella.workspacePins.codex',
                    JSON.stringify(['pleadings','filing','create_case','pdf_split','case_research']))""")
                el('.ai-switch[data-agent=codex]').click()
                el('[data-workspace-action="case_research"]').wait_for()
                el('#wb-manage-pins').click()
                shot('codex')
                drag(4,0)
                page.mouse.up()
                el('#wb-pins-save').click()
                assert pinned()==['case_research','pleadings','filing','create_case','pdf_split']
                assert page.evaluate("localStorage.getItem('stella.workspacePins.workbuddy')")=='[]'
                el('.ai-switch[data-agent=workbuddy]').click()
                el('body[data-agent=workbuddy]').wait_for()
                assert not pinned()
                exercise_settings(page,engine,origin,el,errors)
            assert not launcher.called
            assert not errors,errors
            print(engine,'workspace pins passed')
        except Exception:
            print(errors)
            shot('failure')
            raise
        finally:
            browser.close()


if __name__=='__main__':
    with patch.object(ui,'test_ui',exercise):
        ui.run()
