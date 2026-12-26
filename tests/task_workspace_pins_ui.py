"""Opt-in sidebar checks on the anonymous local task fixture. Never dispatch a task."""
import os
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from tests import workbuddy_tasks_ui as ui


def exercise(engine, fixture, origin, launcher):
    assert engine in ('chromium', 'webkit')
    exe = os.getenv('STELLA_TEST_BROWSER_PATH') if engine=='webkit' else None
    if exe:
        assert Path(exe).resolve().name == 'pw_run.sh'
    with sync_playwright() as p:
        browser = getattr(p,engine).launch(headless=True,executable_path=exe)
        page=browser.new_page(viewport={'width':1440,'height':900},reduced_motion='reduce')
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
            el('#wb-pin-order .wb-pin-up').last.click()
            el('#wb-pin-search').fill('')
            shot('editor')
            page.keyboard.press('Escape')
            assert pinned()==['pleadings','create_case','add_todo']
            el('#wb-manage-pins').click()
            el('#wb-pin-search').fill('时间轴')
            el('#wb-pin-options button').click()
            el('#wb-pin-order .wb-pin-up').last.click()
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
            el('body').evaluate("e=>[e,e.parentElement].forEach(n=>n.classList.remove('dark-mode'))")
            page.emulate_media(color_scheme='light')
            for width in (1440,1024,900,850,768,610,390,320):
                page.set_viewport_size({'width':width,'height':800})
                fits()
                if width in (1024,390):
                    shot(str(width))
                el('#wb-manage-pins').click()
                assert el('#wb-pin-editor').evaluate("d=>d.scrollWidth<=d.clientWidth+1")
                if width==390:
                    shot('edit-small')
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
