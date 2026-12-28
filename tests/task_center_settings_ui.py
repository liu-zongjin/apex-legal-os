"""Full local settings and task tab, with a temporary account and fictional Word files."""
import os
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from backend.pleading_files import DOCS
from tests import workbuddy_tasks_ui as ui
from tests.test_pleadings import sample
from tests.test_codex_tasks import Server


def check(engine, fixture, origin, launch):
    assert engine in ('chromium','webkit')
    executable=os.getenv('STELLA_TEST_BROWSER_PATH') if engine=='webkit' else None
    if executable:
        assert Path(executable).resolve().name=='pw_run.sh'
    with sync_playwright() as pw, getattr(pw,engine).launch(headless=True,executable_path=executable) as browser:
        page=browser.new_page(viewport=dict(width=1440,height=900), service_workers='block',reduced_motion='reduce')
        page.set_default_timeout(6500)
        errors, tasks = [], []
        disconnected=False
        read_codex_library=False
        granted=fixture.client.put('/api/codex/settings',headers=fixture.headers,json={'knowledge':False})
        assert granted.status_code==200, granted.text
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.add_init_script("if (window===top) localStorage.setItem('stella.welcome.dismissed.v1','1')")

        def route(r):
            req=r.request
            if not req.url.startswith(origin+'/'):
                return r.abort()
            path=urlsplit(req.url).path
            if path=='/':
                return r.fulfill(path=ui.FRONT/'index.html')
            if path.endswith('/tasks') and req.method=='POST':
                tasks.append(path)
                return r.abort()
            if path=='/api/ai-task-center':
                return r.fulfill(json=dict(workbuddy=not disconnected,codex=not disconnected,kimi=False,harness=False))
            if path=='/api/codex/settings':
                return r.fulfill(json=dict(installed=True,enabled=not disconnected,registered=not disconnected,shortcuts=[],permissions={},task_handoff=True))
            if path in ('/api/codex/tasks/pleading-skills','/api/codex/tasks/pleading-presets') and read_codex_library:
                return r.continue_()
            if path=='/api/codex/tasks/pleading-skills':
                client_skill=dict(id='demo',source='Codex',name='本机示例技能')
                saved=dict(stamp='demo-stamp',skill='demo',names=[],auto_apply=True)
                return r.fulfill(json=dict(skills=[client_skill],documents=DOCS,presets=dict(complaint=saved)))
            if path=='/api/codex/check':
                model=dict(name='示例模型',model='fixture',efforts=['medium','high'],default='medium')
                return r.fulfill(json=dict(signed_in=True,model_options=[model]))
            if path.startswith(('/static/','/api/workbuddy/')) or path=='/workbuddy-manager':
                return r.continue_()
            if path in ('/api/domains','/api/authors','/api/tag-categories'):
                return r.fulfill(json=[])
            if path.endswith('/session-status'):
                return r.fulfill(json={'server_reachable':True,'authenticated':True})
            return r.fulfill(json={'items':[],'total':0,'conversations':[],'groups':[]})
        page.route('**/*',route)
        page.goto(origin+'/')
        panel=page.locator('#task-center-settings')
        manager=page.frame_locator('iframe.workbuddy-frame')
        entry=page.locator('#workbuddy-task-btn')

        def open_settings():
            page.wait_for_function("typeof appStartupComplete!=='undefined' && appStartupComplete")
            page.evaluate("openSettingsModal('manage')")
            page.locator('#workbuddy-card').click()
            panel.wait_for()

        def tab(name):
            panel.locator('.tcp-tabs [data-id='+name+']').click()

        def button(label):
            return panel.get_by_role('button',name=label,exact=True)

        def select(label,title):
            panel.get_by_label(label,exact=True).click()
            page.locator('.settings-choices [role=option]').filter(has_text=title).first.click()

        def capture(label,width=1440,anchor=None):
            page.set_viewport_size(dict(width=width,height={390:844,920:768}.get(width,900)))
            if anchor:
                anchor.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
            # Check all control widths, including rows below the fold. For collisions, intersect
            # with each list's scrollport so offscreen rows cannot cover adjacent controls.
            issues=panel.evaluate("""async root=>{
                await new Promise(requestAnimationFrame);
                const issues=[], boxes=[], pane=root.closest('.settings-modal-body');
                for(const el of [pane,root,...root.querySelectorAll('.tcp-card,#wb-pin-order,#wb-pin-options')]) {
                    if(el.scrollWidth>el.clientWidth+1) issues.push(['overflow',el.id||el.className,el.scrollWidth,el.clientWidth]);
                }
                for(const column of ['.tcp-agent-actions .tcp-button','.tcp-connections .settings-switch']) {
                    const cells=Array.from(root.querySelectorAll(column)).filter(el=>el.offsetWidth);
                    if(cells.some(el=>Math.abs(el.getBoundingClientRect().left-cells[0].getBoundingClientRect().left)>1))
                        issues.push(['misaligned',column]);
                }
                const docs=root.querySelector('.tcp-library');
                if(docs) {
                    const columns=getComputedStyle(docs).gridTemplateColumns.split(' ').length;
                    const expected=root.clientWidth>750 ? 3 : root.clientWidth>510 ? 2 : 1;
                    if(columns!==expected) issues.push(['document columns',columns,expected]);
                    if(Array.from(docs.children).some(el=>el.scrollWidth>el.clientWidth+1)) issues.push(['document overflow']);
                }
                const boundary=root.getBoundingClientRect();
                for(const el of root.querySelectorAll('button,input,select,textarea,.tcp-copy,.tcp-file')) {
                    let {left,right,top,bottom}=el.getBoundingClientRect();
                    if(right<=left || bottom<=top || getComputedStyle(el).visibility==='hidden') continue;
                    const name=el.getAttribute('aria-label')||el.id||el.textContent.slice(0,35);
                    if(left<boundary.left-1 || right>boundary.right+1) issues.push(['outside',name,left,right]);
                    for(let p=el.parentElement;p && p!==pane.parentElement;p=p.parentElement) {
                        if(getComputedStyle(p).overflowY==='visible') continue;
                        const clip=p.getBoundingClientRect();
                        top=Math.max(top,clip.top);
                        bottom=Math.min(bottom,clip.bottom);
                    }
                    if(bottom<=top) continue;
                    for(const box of boxes) {
                        if(box.el.contains(el)) continue;
                        const x=Math.min(right,box.right)-Math.max(left,box.left);
                        const y=Math.min(bottom,box.bottom)-Math.max(top,box.top);
                        if(x>1 && y>1) issues.push(['overlap',box.name,name,x,y]);
                    }
                    boxes.push({el,name,left,right,top,bottom});
                }
                return issues;
            }""")
            assert not issues,(engine,label,width,issues)
            if os.getenv('STELLA_UI_CAPTURE'):
                page.locator('.settings-modal').screenshot(path=str(Path(os.environ['STELLA_UI_CAPTURE'])/f'{engine}-settings-{label}.png'))

        def responsive(label,anchor=None):
            for width,suffix in [(920,'-medium'),(390,'-narrow'),(1440,'')]:
                capture(label+suffix,width,anchor)

        try:
            open_settings()
            responsive('main')
            button('只显示 Codex').click()
            expect(entry).to_have_attribute('aria-label','Codex 任务中心')
            expect(entry.locator('img:visible')).to_have_count(1)
            panel.get_by_label('在顶部标签栏显示按钮').click()
            expect(entry).to_be_hidden()
            panel.get_by_label('在顶部标签栏显示按钮').click()
            page.reload()
            open_settings()
            expect(panel.get_by_label('显示 WorkBuddy',exact=True)).to_have_attribute('aria-checked','false')
            tab('tasks')
            select('新任务保存期限','本机 7 天')
            select('默认执行模式','隔离模式')
            panel.get_by_label('显示入门提示').click()
            panel.get_by_label('快捷操作建议').click()
            responsive('codex')
            page.evaluate('closeSettingsModal()')
            entry.click()
            el=manager.locator
            el('body[data-agent=codex]').wait_for()
            expect(el('.ai-switch:visible')).to_have_count(0)
            expect(el('#wb-period')).to_have_text('本机 7 天')
            expect(el('#cx-mode')).to_have_attribute('data-mode','isolated')
            expect(el('#wb-first-use')).to_be_hidden()
            open_settings()
            button('恢复自动显示').click()
            expect(el('.ai-switch:visible')).to_have_count(3)
            pins=panel.locator('.tcp-tabs [data-id=pins]')
            pins.press('Enter')
            expect(pins).to_be_focused()
            expect(panel.locator('.tcp-agents button:visible')).to_have_count(4)
            button('WorkBuddy').click()
            tab('documents')
            button('批量设置').wait_for()
            page.evaluate("[document.body,document.documentElement].forEach(e=>e.classList.add('dark-mode'))")
            responsive('documents-all')
            page.evaluate("[document.body,document.documentElement].forEach(e=>e.classList.remove('dark-mode'))")
            last=panel.locator('.tcp-library button').last
            last.press('Enter')
            button('返回列表').press('Enter')
            expect(last).to_be_focused()
            tab('pins')
            order=panel.locator('#wb-pin-order')
            button('添加到工作区 · 案件时间轴').click()
            button('添加到工作区 · 案件研究').click()
            expect(order).to_contain_text('案件研究')
            responsive('pins-multi')
            common=panel.get_by_label('所有 AI 共用工作区',exact=True)
            common.click()
            button('Codex').click()
            expect(common).to_have_attribute('aria-checked','true')
            expect(order).to_contain_text('案件时间轴')
            capture('pins-shared')
            common.click()
            expect(order).not_to_contain_text('案件时间轴')
            button('常用卡片').click()
            capture('pins-cards',390,order)
            button('左侧工作区').click()
            tab('models')
            select('通用模型','示例模型')
            select('思考强度','高')
            responsive('models-codex')
            tab('display')
            button('只显示 WorkBuddy').click()
            el('body[data-agent=workbuddy]').wait_for()
            expect(el('.ai-switch:visible')).to_have_count(0)
            tab('tasks')
            expect(panel.get_by_label('新任务保存期限')).to_have_value('always')
            select('文书起草方式','先审阅方案')
            select('新任务保存期限','本机 30 天')
            expect(el('#wb-period')).to_have_text('本机 30 天')
            tab('pins')
            panel.locator('#wb-pins-shared').wait_for()
            capture('pins',1440)
            tab('models')
            panel.locator('.tcp-models select').first.wait_for()
            capture('models')
            tab('commands')
            button('新增指令').click()
            expect(panel.locator('.tcp-instructions')).to_be_hidden()
            button('取消').click()
            expect(button('新增指令')).to_be_focused()
            button('新增指令').click()
            panel.get_by_label('指令名称').fill('核对依据')
            panel.get_by_label('指令内容').fill('逐项列明证据来源')
            tab('commands')
            panel.locator('.tcp-agents [aria-pressed=true]').click()
            button('保存指令').click()
            button('编辑').click()
            panel.get_by_label('指令内容').fill('逐项核对证据来源')
            responsive('commands-edit',panel.get_by_label('指令内容'))
            button('保存指令').click()
            capture('commands')
            page.evaluate('closeSettingsModal()')
            el('#wb-templates').click()
            expect(el('#wb-draft-panel')).to_contain_text('逐项核对证据来源')
            el('#wb-templates').click()
            open_settings()
            page.locator('#settings-search').fill('文书范本')
            page.locator('#settings-search-results button').filter(has_text='· 文书范本').click()
            button('批量设置').wait_for()
            responsive('documents')
            button('批量设置').click()
            panel.locator('input[type=file]').set_input_files([
                dict(name='示例中文定稿样本甲.docx',mimeType='application/octet-stream',buffer=sample('虚构样例甲')),
                dict(name='版式乙.docx',mimeType='application/octet-stream',buffer=sample('虚构样例乙'))])
            button('按这份排版').last.click()
            button('民事起诉状').click()
            button('民事答辩状').click()
            page.evaluate("[document.body,document.documentElement].forEach(e=>e.classList.add('dark-mode'))")
            capture('bulk')
            capture('narrow',390)
            page.set_viewport_size(dict(width=1440,height=900))
            button('应用到 2 种文书').click()
            panel.get_by_text('已更新 2 种文书的设置。').wait_for()
            button('设置民事起诉状范本').click()
            expect(button('已选排版')).to_have_count(1)
            button('全选').click()
            button('应用到 15 种文书').click()
            button('确认保存').click()
            panel.get_by_text('已更新 15 种文书的设置。').wait_for()
            expect(panel.locator('.tcp-copy small').filter(has_text='自动应用')).to_have_count(15)
            assert not page.evaluate("JSON.stringify(localStorage).includes('版式乙.docx')")
            page.evaluate('closeSettingsModal()')
            el('#wb-pleadings').click()
            el('[data-goal=complaint]').click()
            expect(el('.pl-heading [aria-pressed=true]')).to_have_text('先审阅方案')
            expect(el('.pl-writing summary')).to_contain_text('2 份范本')
            el('.pl-writing summary').click()
            expect(el('[data-document=complaint]')).to_contain_text('已自动应用')
            expect(el('[data-document=complaint]')).to_contain_text('版式乙.docx')
            open_settings()
            tab('documents')
            shared=panel.get_by_label('所有 AI 共用一套范本')
            shared.click()
            capture('share-first')
            button('沿用 WorkBuddy 的范本').click()
            expect(shared).to_have_attribute('aria-checked','true')
            expect(panel.locator('.tcp-agents')).to_be_hidden()
            expect(el('.pl-writing summary')).to_contain_text('所有 AI 共用')
            expect(panel.locator('.tcp-copy small').filter(has_text='自动应用')).to_have_count(15)
            capture('shared')
            button('设置民事起诉状范本').click()
            responsive('shared-edit',panel.get_by_label('范本用途'))
            select('范本用途','仅仿行文')
            expect(panel.get_by_label('起草时自动应用')).to_be_hidden()
            button('保存设置').click()
            button('确认保存').click()
            panel.get_by_text('已更新 1 种文书的设置。').wait_for()
            page.evaluate('closeSettingsModal()')
            expect(el('[data-document=complaint]')).not_to_contain_text('版式乙.docx')
            open_settings()
            tab('documents')
            shared.click()
            expect(shared).to_have_attribute('aria-checked','false')
            expect(el('[data-document=complaint]')).to_contain_text('版式乙.docx')
            expect(el('.pl-writing summary')).not_to_contain_text('所有 AI 共用')
            shared.click()
            expect(shared).to_have_attribute('aria-checked','true')
            expect(el('[data-document=complaint]')).not_to_contain_text('版式乙.docx')
            page.evaluate('closeSettingsModal()')
            el('[data-document=complaint]').get_by_text('用常用搭配').click()
            expect(el('.pl-warning')).to_contain_text('未脱敏')
            open_settings()
            button('只显示 Codex').click()
            expect(el('#workbuddy-status')).to_contain_text('当前任务保留在原智能体')
            button('Codex · 管理权限').click()
            expect(panel.get_by_role('status')).to_contain_text('未完成的操作')
            page.evaluate('closeSettingsModal()')
            expect(el('body')).to_have_attribute('data-agent','workbuddy')
            expect(el('[data-document=complaint]')).to_contain_text('版式乙.docx')
            expect(el('.ai-switch:visible')).to_have_count(1)
            expect(el('.ai-switch:visible')).to_have_attribute('data-agent','codex')
            page.reload()
            page.wait_for_function("typeof appStartupComplete!=='undefined' && appStartupComplete")
            entry.click()
            el('body[data-agent=codex]').wait_for()
            el('#wb-pleadings').click()
            el('[data-goal=complaint]').click()
            expect(el('.pl-warning')).to_contain_text('默认写作技能在当前环境不可用')
            el('#cx-mode').click()
            el('.cx-mode-picker .cx-option').filter(has_text='原生模式').click()
            expect(el('.pl-warning')).to_have_count(0)
            el('.pl-writing summary').click()
            expect(el('[data-document=complaint]')).to_contain_text('本机示例技能')
            # The Codex account opens the same on-disk library as WorkBuddy.
            read_codex_library=True
            open_settings()
            tab('documents')
            expect(shared).to_have_attribute('aria-checked','true')
            expect(panel.locator('[data-kind=complaint]')).to_contain_text('仅仿行文')
            shared.click()
            expect(shared).to_have_attribute('aria-checked','false')
            expect(panel.locator('[data-kind=complaint]')).not_to_contain_text('仅仿行文')
            shared.click()
            expect(shared).to_have_attribute('aria-checked','true')
            page.evaluate('closeSettingsModal()')
            expect(el('.pl-writing summary')).to_contain_text('所有 AI 共用')
            el('#cx-mode').click()
            el('.cx-mode-picker .cx-option').filter(has_text='隔离模式').click()
            el('[data-document=complaint]').get_by_text('用常用搭配').click()
            expect(el('[data-document=complaint]')).to_contain_text('版式乙.docx')
            expect(el('[data-document=complaint]')).to_contain_text('原文不会发送')
            expect(el('.pl-warning')).to_have_count(0)
            # With no grants and WorkBuddy hidden, open the first selected connection
            # and keep the other selected agent reachable without revealing the rest.
            open_settings()
            panel.get_by_label('显示 Kimi',exact=True).click()
            disconnected=True
            page.goto(origin+'/workbuddy-manager')
            page.locator('body[data-agent=codex] #cx-check').wait_for()
            expect(page.locator('.ai-switch:visible')).to_have_count(1)
            expect(page.locator('.ai-switch:visible')).to_have_attribute('data-agent','kimi')
            expect(page.locator('#ai-welcome')).to_be_hidden()
            assert not launch.called and not tasks
            assert not errors,errors
            print(engine,'OK: visibility, live preference changes, instructions, real local presets and draft use')
        except Exception:
            print('errors',errors,'panel:',panel.inner_text()[:750])
            if os.getenv('STELLA_UI_CAPTURE'):
                page.screenshot(path=str(Path(os.environ['STELLA_UI_CAPTURE'])/f'{engine}-failure.png'))
            raise


if __name__=='__main__':
    with (patch.object(ui,'test_ui',check),patch('backend.pleading_tasks.catalog',return_value={}),
          patch('backend.codex_tasks.AppServer',return_value=Server()),patch('backend.codex_tasks.executable',return_value='fixture')):
        ui.run()
